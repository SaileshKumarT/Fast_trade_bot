"""Root pytest configuration shared by every step.

Steps may compose these fixtures in their own conftest.py but must not redefine them.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from hypothesis import HealthCheck, settings

if TYPE_CHECKING:
    from deltabot.testkit.clocks import ManualClock, VirtualSleeper

# ---------------------------------------------------------------- hypothesis profiles
settings.register_profile("dev", max_examples=100, deadline=None)
settings.register_profile(
    "ci", max_examples=1_000, deadline=None, suppress_health_check=[HealthCheck.too_slow]
)
settings.register_profile(
    "gate",
    max_examples=10_000,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


# ---------------------------------------------------------------- options and markers
def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live-demo",
        action="store_true",
        default=False,
        help="Allow live_demo tests (also needs DELTABOT_LIVE_DEMO=1).",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    live_ok = bool(config.getoption("--live-demo")) and os.environ.get("DELTABOT_LIVE_DEMO") == "1"
    for item in items:
        if item.get_closest_marker("live_demo") is not None and not live_ok:
            item.add_marker(pytest.mark.skip(reason="live_demo needs --live-demo AND DELTABOT_LIVE_DEMO=1"))
        if item.get_closest_marker("slow") is not None and item.get_closest_marker("timeout") is None:
            item.add_marker(pytest.mark.timeout(300))
        pending = item.get_closest_marker("pending_fixture")
        if pending is not None:
            until = pending.kwargs.get("until", "?")
            item.add_marker(pytest.mark.skip(reason=f"pending_fixture(until={until})"))


# ---------------------------------------------------------------- shared fixtures
# testkit is imported lazily so a venv without deltabot-testkit still collects tests that do not use them.
@pytest.fixture
def manual_clock() -> ManualClock:
    from deltabot.testkit.clocks import ManualClock

    return ManualClock()


@pytest.fixture
def sleeper(manual_clock: ManualClock) -> VirtualSleeper:
    from deltabot.testkit.clocks import VirtualSleeper

    return VirtualSleeper(manual_clock)
