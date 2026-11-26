"""Self-tests for deltabot.testkit.clocks (virtual time, G7)."""

from __future__ import annotations

import asyncio

import pytest

from deltabot.foundation.clock import RealSleeper
from deltabot.testkit.clocks import ManualClock, VirtualSleeper, VirtualTimeLoop

pytestmark = pytest.mark.unit


def test_manual_clock_defaults_and_seconds() -> None:
    c = ManualClock()
    assert (c.now_ns(), c.monotonic_ns()) == (1_764_000_000_000_000_000, 0)
    c.advance(1.5)
    assert c.now_s() == 1_764_000_001
    assert c.monotonic_s() == 1.5


def test_manual_clock_set_wall() -> None:
    c = ManualClock(now_ns=10, mono_ns=3)
    c.set_wall_ns(7)
    assert (c.now_ns(), c.monotonic_ns()) == (7, 3)


def test_virtual_sleeper_advances_without_real_time() -> None:
    clk = ManualClock(now_ns=0, mono_ns=0)
    s = VirtualSleeper(clk)
    order: list[str] = []

    async def worker(name: str, delay: float) -> None:
        await s.sleep(delay)
        order.append(name)

    async def main() -> None:
        await s.sleep(0)
        await asyncio.gather(worker("a", 0.5), worker("b", 0.25))

    asyncio.run(main())
    assert clk.monotonic_ns() == 750_000_000  # each sleep advances virtual time; nothing waits for real
    assert sorted(order) == ["a", "b"]
    assert s.slept == [0.0, 0.5, 0.25]
    with pytest.raises(ValueError):
        asyncio.run(s.sleep(-0.1))


def test_virtual_sleeper_timeout_fires_at_deadline() -> None:
    clk = ManualClock(now_ns=0, mono_ns=0)
    s = VirtualSleeper(clk)

    async def main() -> bool:
        hit = False
        try:
            async with s.timeout(2.0):
                await s.sleep(1.0)
                await s.sleep(5.0)
        except TimeoutError:
            hit = True
        async with s.timeout(10.0):
            async with s.timeout(1.0):
                await s.sleep(0.5)
            await s.sleep(3.0)
        return hit

    assert asyncio.run(main()) is True
    assert clk.monotonic_ns() == 2_000_000_000 + 3_500_000_000
    with pytest.raises(ValueError):
        s.timeout(-1.0)


def test_virtual_sleeper_nested_timeout_inner_fires_first() -> None:
    clk = ManualClock(now_ns=0, mono_ns=0)
    s = VirtualSleeper(clk)

    async def main() -> str:
        async with s.timeout(10.0):
            try:
                async with s.timeout(1.0):
                    await s.sleep(4.0)
            except TimeoutError:
                return "inner"
        return "none"  # pragma: no cover

    assert asyncio.run(main()) == "inner"
    assert clk.monotonic_ns() == 1_000_000_000


def test_virtual_sleeper_outer_timeout_passes_through_inner() -> None:
    clk = ManualClock(now_ns=0, mono_ns=0)
    s = VirtualSleeper(clk)

    async def main() -> str:
        try:
            async with s.timeout(1.0), s.timeout(10.0):
                await s.sleep(4.0)
        except TimeoutError:
            return "outer"
        return "none"  # pragma: no cover

    assert asyncio.run(main()) == "outer"
    assert clk.monotonic_ns() == 1_000_000_000


def test_virtual_sleeper_timeout_other_exception_passes() -> None:
    s = VirtualSleeper(ManualClock(now_ns=0, mono_ns=0))

    async def main() -> None:
        async with s.timeout(1.0):
            raise KeyError("x")

    with pytest.raises(KeyError):
        asyncio.run(main())


def test_virtual_time_loop_time_is_manual_clock() -> None:
    clk = ManualClock(now_ns=0, mono_ns=123_000_000_000)
    loop = VirtualTimeLoop(clk)
    try:
        assert loop.time() == 123.0
        s = RealSleeper()
        fired: list[float] = []

        async def main() -> None:
            loop.call_later(30.0, lambda: fired.append(loop.time()))
            await s.sleep(86_400.0)

        loop.run_until_complete(main())
        assert fired == [153.0]
        assert clk.monotonic_ns() == 123_000_000_000 + 86_400_000_000_000
        assert clk.now_ns() == 86_400_000_000_000  # wall advances with monotonic
    finally:
        loop.close()


def test_virtual_time_loop_refuses_to_block_forever() -> None:
    loop = VirtualTimeLoop(ManualClock(now_ns=0, mono_ns=0))
    try:

        async def main() -> None:
            await loop.create_future()  # nothing will ever resolve it

        with pytest.raises(RuntimeError, match="block forever"):
            loop.run_until_complete(main())
    finally:
        loop.close()


def test_root_fixtures_share_one_clock(manual_clock: ManualClock, sleeper: VirtualSleeper) -> None:
    asyncio.run(sleeper.sleep(2.0))
    assert manual_clock.monotonic_ns() == 2 * 10**9
