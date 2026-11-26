"""Injected time (addendum G7).

``Clock`` and ``Sleeper`` are the only way any deltabot code reads time or waits. ``RealClock`` and
``RealSleeper`` below are the **only** places allowed to call ``time.time_ns``, ``time.monotonic_ns``,
``asyncio.sleep`` or ``asyncio.timeout`` (a ruff banned-API rule and an AST test enforce it).
Virtual-time doubles (``ManualClock``, ``VirtualSleeper``, ``VirtualTimeLoop``) live in ``deltabot.testkit``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol, runtime_checkable

__all__ = ["Clock", "RealClock", "RealSleeper", "Sleeper"]


@runtime_checkable
class Clock(Protocol):
    """Wall time and monotonic time, both in integer nanoseconds."""

    def now_ns(self) -> int:
        """Wall clock, ns since the Unix epoch (UTC). May jump in either direction."""
        ...

    def monotonic_ns(self) -> int:
        """Monotonic clock, ns from an arbitrary origin. Never decreases."""
        ...


@runtime_checkable
class Sleeper(Protocol):
    """Waiting, injected so that tests and replay run in virtual time."""

    async def sleep(self, s: float) -> None:
        """Wait ``s`` seconds (``s >= 0``)."""
        ...

    def timeout(self, s: float) -> AbstractAsyncContextManager[None]:
        """Async context manager raising ``TimeoutError`` if its body runs longer than ``s`` seconds."""
        ...


def _check_seconds(s: float) -> None:
    if not s >= 0:  # also rejects NaN
        raise ValueError(f"seconds must be >= 0, got {s!r}")


class RealClock:
    """The live clock. The only wall-clock reader in the code base."""

    __slots__ = ()

    def now_ns(self) -> int:
        return time.time_ns()

    def monotonic_ns(self) -> int:
        return time.monotonic_ns()


@asynccontextmanager
async def _real_timeout(s: float) -> AsyncIterator[None]:
    async with asyncio.timeout(s):
        yield


class RealSleeper:
    """The live sleeper: ``asyncio.sleep`` / ``asyncio.timeout`` on the running loop's clock."""

    __slots__ = ()

    async def sleep(self, s: float) -> None:
        _check_seconds(s)
        await asyncio.sleep(s)

    def timeout(self, s: float) -> AbstractAsyncContextManager[None]:
        _check_seconds(s)
        return _real_timeout(s)
