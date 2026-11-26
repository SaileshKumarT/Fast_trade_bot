"""Clock / Sleeper (G7). The wall clock is never read for real: RealClock is checked with patched sources."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from deltabot.foundation.clock import Clock, RealClock, RealSleeper, Sleeper
from deltabot.testkit.clocks import ManualClock, VirtualSleeper, VirtualTimeLoop

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]

# (module, attribute) pairs that only deltabot.foundation.clock may touch (G7, root CLAUDE.md).
_BANNED = {
    ("asyncio", "sleep"),
    ("asyncio", "timeout"),
    ("time", "sleep"),
    ("time", "time"),
    ("time", "time_ns"),
    ("time", "monotonic"),
    ("time", "monotonic_ns"),
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
}


def _banned_uses(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            base = node.value
            name = (
                base.id
                if isinstance(base, ast.Name)
                else base.attr
                if isinstance(base, ast.Attribute)
                else None
            )
            if name is not None and (name, node.attr) in _BANNED:
                found.append(f"{name}.{node.attr}@{node.lineno}")
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            mod = node.module.split(".")[-1]
            for alias in node.names:
                if (mod, alias.name) in _BANNED:
                    found.append(f"from {node.module} import {alias.name}@{node.lineno}")
    return found


def _sources() -> list[Path]:
    return sorted(p for p in ROOT.glob("*/src/deltabot/**/*.py") if ".venv" not in p.parts)


def _is_clock_module(path: Path) -> bool:
    return path.name == "clock.py" and path.parent.name == "foundation"


def test_manual_clock_monotonic_never_decreases() -> None:
    c = ManualClock(now_ns=1_764_000_000_000_000_000, mono_ns=5)
    seen = [c.monotonic_ns()]
    for step in (0.0, 0.5, 1e-9, 3600.0, 0.0):
        c.advance(step)
        seen.append(c.monotonic_ns())
    c.jump_wall(-120.0)  # the wall clock jumps back; monotonic must not
    seen.append(c.monotonic_ns())
    assert seen == sorted(seen)
    assert seen[-1] == 5 + 3_600_500_000_001
    with pytest.raises(ValueError):
        c.advance(-0.001)
    assert c.monotonic_ns() == seen[-1]


def test_manual_clock_jump_forward_wall_and_monotonic_independent() -> None:
    c = ManualClock(now_ns=1_000_000_000_000, mono_ns=0)
    c.jump_wall(30.0)
    assert (c.now_ns(), c.monotonic_ns()) == (1_030_000_000_000, 0)
    c.jump_wall(-45.5)
    assert (c.now_ns(), c.monotonic_ns()) == (984_500_000_000, 0)
    c.advance(2.25)
    assert (c.now_ns(), c.monotonic_ns()) == (986_750_000_000, 2_250_000_000)
    c.advance_ns(7)
    assert (c.now_ns(), c.monotonic_ns()) == (986_750_000_007, 2_250_000_007)
    with pytest.raises(ValueError):
        c.advance_ns(-1)
    with pytest.raises(ValueError):
        ManualClock(now_ns=0, mono_ns=-1)


def test_real_sleeper_only_module_calling_asyncio_sleep() -> None:
    sources = _sources()
    assert any(_is_clock_module(p) for p in sources)
    offenders: dict[str, list[str]] = {}
    for path in sources:
        uses = _banned_uses(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        if _is_clock_module(path):
            assert uses, "clock.py must be where the real time sources live"
        elif uses:
            offenders[str(path.relative_to(ROOT))] = uses
    assert offenders == {}


def test_banned_use_detector_catches_each_form() -> None:
    src = (
        "import asyncio, time, datetime\n"
        "from asyncio import sleep\n"
        "from time import monotonic_ns\n"
        "async def f():\n"
        "    await asyncio.sleep(1)\n"
        "    async with asyncio.timeout(1): pass\n"
        "    time.sleep(1); time.time(); time.time_ns(); time.monotonic()\n"
        "    datetime.datetime.now(); datetime.datetime.utcnow()\n"
        "    asyncio.gather(); f().x.y\n"
    )
    uses = _banned_uses(ast.parse(src))
    assert len(uses) == 10
    assert not any("gather" in u for u in uses)


def test_protocols_are_satisfied() -> None:
    clocks: list[Clock] = [RealClock(), ManualClock(now_ns=0, mono_ns=0)]
    sleepers: list[Sleeper] = [RealSleeper(), VirtualSleeper(ManualClock(now_ns=0, mono_ns=0))]
    assert len(clocks) == len(sleepers) == 2
    assert inspect.iscoroutinefunction(RealSleeper.sleep)


def test_real_clock_reads_time_ns_and_monotonic_ns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deltabot.foundation.clock.time.time_ns", lambda: 1_764_000_000_123_456_789)
    monkeypatch.setattr("deltabot.foundation.clock.time.monotonic_ns", lambda: 42)
    c = RealClock()
    assert c.now_ns() == 1_764_000_000_123_456_789
    assert c.monotonic_ns() == 42


def test_real_sleeper_runs_in_virtual_time() -> None:
    """RealSleeper uses asyncio.sleep/timeout, so on a VirtualTimeLoop it costs no real time."""
    clk = ManualClock(now_ns=0, mono_ns=0)
    loop = VirtualTimeLoop(clk)
    s = RealSleeper()

    async def body() -> str:
        await s.sleep(3600.0)
        try:
            async with s.timeout(5.0):
                await s.sleep(10.0)
        except TimeoutError:
            return "timed out"
        return "no timeout"  # pragma: no cover

    try:
        assert loop.run_until_complete(body()) == "timed out"
    finally:
        loop.close()
    assert 3605.0 <= clk.monotonic_ns() / 1e9 < 3605.1


def test_real_sleeper_rejects_negative() -> None:
    loop = VirtualTimeLoop(ManualClock(now_ns=0, mono_ns=0))
    try:
        with pytest.raises(ValueError):
            loop.run_until_complete(RealSleeper().sleep(-1.0))
        with pytest.raises(ValueError):
            RealSleeper().timeout(-1.0)
    finally:
        loop.close()
