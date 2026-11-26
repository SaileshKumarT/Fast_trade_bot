"""Virtual time for tests (G7): ``ManualClock``, ``VirtualSleeper`` and ``VirtualTimeLoop``.

Nothing here reads the real clock or waits for real time.

* ``ManualClock`` satisfies ``deltabot.foundation.clock.Clock``. ``advance`` moves wall and monotonic time
  together; ``jump_wall`` moves only the wall clock (skew fixes, backwards jumps).
* ``VirtualSleeper`` satisfies ``Sleeper``: ``sleep(s)`` advances the clock by ``s`` at once and yields to
  the loop; ``timeout(s)`` fires exactly at its virtual deadline.
* ``VirtualTimeLoop`` is an asyncio event loop whose ``time()`` is the ``ManualClock``. When the loop is idle
  it jumps the clock to the next timer instead of blocking, so ``RealSleeper`` and plain asyncio timers run
  in virtual time.
"""

from __future__ import annotations

import asyncio
import math
import selectors
from collections.abc import Generator, Mapping
from contextlib import AbstractAsyncContextManager
from types import TracebackType
from typing import Any

__all__ = ["DEFAULT_WALL_NS", "ManualClock", "VirtualSleeper", "VirtualTimeLoop"]

DEFAULT_WALL_NS = 1_764_000_000_000_000_000  # 2025-11-24T16:00:00Z
_NS = 1_000_000_000


def _to_ns(s: float) -> int:
    return round(s * _NS)


class ManualClock:
    """A clock that moves only when told to."""

    __slots__ = ("_mono", "_wall")

    def __init__(self, now_ns: int = DEFAULT_WALL_NS, mono_ns: int = 0) -> None:
        if mono_ns < 0:
            raise ValueError(f"mono_ns must be >= 0, got {mono_ns}")
        self._wall = now_ns
        self._mono = mono_ns

    def now_ns(self) -> int:
        return self._wall

    def monotonic_ns(self) -> int:
        return self._mono

    def now_s(self) -> int:
        return self._wall // _NS

    def monotonic_s(self) -> float:
        return self._mono / _NS

    def advance_ns(self, ns: int) -> None:
        """Let ``ns`` nanoseconds pass: wall and monotonic both move forward."""
        if ns < 0:
            raise ValueError(f"time cannot go backwards, got {ns} ns")
        self._wall += ns
        self._mono += ns

    def advance(self, s: float) -> None:
        if not s >= 0:
            raise ValueError(f"time cannot go backwards, got {s!r} s")
        self.advance_ns(_to_ns(s))

    def jump_wall(self, s: float) -> None:
        """Step the wall clock by ``s`` seconds (either sign). Monotonic time is untouched."""
        self._wall += _to_ns(s)

    def set_wall_ns(self, now_ns: int) -> None:
        self._wall = now_ns


class _Yield:
    """Awaitable that gives the event loop one iteration (a bare ``yield`` to the Task)."""

    def __await__(self) -> Generator[None]:
        yield None


class _Expired(Exception):  # noqa: N818 - internal signal, converted to TimeoutError
    def __init__(self, owner: _VirtualTimeout) -> None:
        super().__init__("virtual deadline reached")
        self.owner = owner


class _VirtualTimeout(AbstractAsyncContextManager[None]):
    def __init__(self, sleeper: VirtualSleeper, s: float) -> None:
        self._sleeper = sleeper
        self._s = s
        self.deadline_ns = 0

    async def __aenter__(self) -> None:
        self.deadline_ns = self._sleeper.clock.monotonic_ns() + _to_ns(self._s)
        self._sleeper._deadlines(create=True).append(self)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        self._sleeper._deadlines(create=True).remove(self)
        if isinstance(exc, _Expired) and exc.owner is self:
            raise TimeoutError(f"virtual timeout after {self._s} s") from None
        return False


class VirtualSleeper:
    """``Sleeper`` that advances a ``ManualClock`` instead of waiting."""

    def __init__(self, clock: ManualClock) -> None:
        self.clock = clock
        self.slept: list[float] = []
        self._by_task: dict[asyncio.Task[Any] | None, list[_VirtualTimeout]] = {}

    def _deadlines(self, *, create: bool = False) -> list[_VirtualTimeout]:
        task = asyncio.current_task()
        if create:
            return self._by_task.setdefault(task, [])
        return self._by_task.get(task, [])

    async def sleep(self, s: float) -> None:
        if not s >= 0:
            raise ValueError(f"seconds must be >= 0, got {s!r}")
        self.slept.append(s)
        target = self.clock.monotonic_ns() + _to_ns(s)
        pending = self._deadlines()
        if pending:
            first = min(pending, key=lambda t: t.deadline_ns)
            if first.deadline_ns < target:
                self.clock.advance_ns(max(0, first.deadline_ns - self.clock.monotonic_ns()))
                raise _Expired(first)
        self.clock.advance_ns(target - self.clock.monotonic_ns())
        await _Yield()

    def timeout(self, s: float) -> AbstractAsyncContextManager[None]:
        if not s >= 0:
            raise ValueError(f"seconds must be >= 0, got {s!r}")
        return _VirtualTimeout(self, s)


class _VirtualSelector(selectors.BaseSelector):
    """Never blocks: an idle ``select(timeout)`` advances the clock by ``timeout`` instead."""

    def __init__(self, clock: ManualClock) -> None:
        self._clock = clock
        self._keys: dict[Any, selectors.SelectorKey] = {}

    def register(self, fileobj: Any, events: int, data: Any = None) -> selectors.SelectorKey:
        fd = fileobj if isinstance(fileobj, int) else fileobj.fileno()
        key = selectors.SelectorKey(fileobj, fd, events, data)
        self._keys[fileobj] = key
        return key

    def unregister(self, fileobj: Any) -> selectors.SelectorKey:
        return self._keys.pop(fileobj)

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if timeout is None:
            raise RuntimeError("VirtualTimeLoop would block forever: no timer is scheduled")
        if timeout > 0:
            self._clock.advance_ns(math.ceil(timeout * _NS))
        return []

    def get_map(self) -> Mapping[Any, selectors.SelectorKey]:
        return self._keys

    def close(self) -> None:
        self._keys.clear()


class VirtualTimeLoop(asyncio.SelectorEventLoop):
    """Event loop on a ``ManualClock``: timers fire in virtual time, idle time costs nothing.

    It does no real I/O (the selector never reports readiness), so use it for timer/sleeper logic only.
    """

    def __init__(self, clock: ManualClock) -> None:
        self.vclock = clock
        super().__init__(selector=_VirtualSelector(clock))

    def time(self) -> float:
        return self.vclock.monotonic_ns() / _NS
