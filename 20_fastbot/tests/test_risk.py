from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from deltabot.fastbot.risk import DailyGuard, KillState, size_contracts


def ts(y, m, d, hh=0, mm=0, ss=0) -> int:
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=UTC).timestamp())


# --------------------------------------------------------------------------- sizer


def test_size_floor_handworked():
    # risk = 10000 * 0.0075 = 75 USD; per contract = 2500 * 0.001 = 2.5 -> 30 contracts
    assert size_contracts(D(10000), D(100000), D(97500), D("0.001"), D("0.0075"), 100) == 30
    # 74.99 / 2.5 = 29.996 -> floor 29 (never rounds up)
    assert size_contracts(D("9999"), D(100000), D(97500), D("0.001"), D("0.0075"), 100) == 29
    # short side: distance is absolute
    assert size_contracts(D(10000), D(97500), D(100000), D("0.001"), D("0.0075"), 100) == 30


def test_size_capped_by_max_contracts():
    assert size_contracts(D(10000), D(100000), D(97500), D("0.001"), D("0.0075"), 1) == 1


def test_size_zero_means_skip():
    # risk 75 USD but one contract risks 100 USD -> 0
    assert size_contracts(D(10000), D(200000), D(100000), D("0.001"), D("0.0075"), 10) == 0
    assert size_contracts(D(10000), D(100), D(100), D("0.001"), D("0.0075"), 10) == 0  # zero distance
    assert size_contracts(D(0), D(100), D(90), D("0.001"), D("0.0075"), 10) == 0
    assert size_contracts(D(-5), D(100), D(90), D("0.001"), D("0.0075"), 10) == 0
    assert size_contracts(D(10000), D(100), D(90), D("0.001"), D("0.0075"), 0) == 0


# --------------------------------------------------------------------------- guard


def guard(tmp_path):
    return DailyGuard(tmp_path / "guard.json", D("-0.025"), D("-0.04"), D("-0.12"))


def test_guard_normal_then_day_stop_then_day_roll(tmp_path):
    g = guard(tmp_path)
    t0 = ts(2026, 11, 26, 10)
    assert g.update(D(10000), t0) is KillState.NORMAL and g.can_enter() and not g.must_flatten()
    assert g.update(D(9800), t0 + 60) is KillState.NORMAL  # -2%
    assert g.update(D(9750), t0 + 120) is KillState.DAY_STOP  # -2.5% inclusive
    assert not g.can_enter() and not g.must_flatten()
    assert g.update(D(9900), t0 + 180) is KillState.DAY_STOP  # sticky within the day
    assert g.update(D(9900), ts(2026, 11, 26, 23, 59, 59)) is KillState.DAY_STOP
    # 00:00 UTC: new day, new baseline
    assert g.update(D(9900), ts(2026, 11, 27, 0, 0, 0)) is KillState.NORMAL
    assert g.can_enter()
    assert g.update(D(9700), ts(2026, 11, 27, 1)) is KillState.NORMAL  # -2.02% vs 9900


def test_guard_flatten_locks_and_survives_restart_and_day_roll(tmp_path):
    g = guard(tmp_path)
    t0 = ts(2026, 11, 26, 10)
    g.update(D(10000), t0)
    assert g.update(D(9600), t0 + 60) is KillState.LOCKED  # -4%
    assert g.must_flatten() and not g.can_enter()
    data = json.loads((tmp_path / "guard.json").read_text())
    assert data["state"] == "LOCKED"
    g2 = guard(tmp_path)  # restart
    assert g2.state is KillState.LOCKED and g2.must_flatten()
    assert g2.update(D(10500), ts(2026, 11, 28, 1)) is KillState.LOCKED  # day roll does not clear it
    g2.unlock("manual review")
    assert g2.state is KillState.NORMAL and g2.can_enter() and not g2.must_flatten()
    g3 = guard(tmp_path)
    assert g3.state is KillState.NORMAL
    assert g3.update(D(10500), ts(2026, 11, 28, 2)) is KillState.NORMAL


def test_guard_drawdown_lock_across_days(tmp_path):
    g = guard(tmp_path)
    eq = D(10000)
    day = ts(2026, 11, 1, 12)
    g.update(eq, day)
    # lose 2% a day (never a day stop... -2% > -2.5%) until the 12% drawdown from the peak locks
    states = []
    for i in range(1, 8):
        eq = eq * D("0.98")
        states.append(g.update(eq, day + i * 86400))
    assert KillState.LOCKED in states
    first = states.index(KillState.LOCKED)
    assert all(s is KillState.NORMAL for s in states[:first])
    assert first == 6  # 0.98**6 = -11.4% (no lock), 0.98**7 = -13.2% (lock)


def test_deposit_is_not_pnl(tmp_path):
    g = guard(tmp_path)
    t0 = ts(2026, 11, 26, 10)
    g.update(D(1000), t0)
    g.record_deposit(D(9000))  # demo reload recorded before it lands
    assert g.update(D(10000), t0 + 60) is KillState.NORMAL
    # a 2.5% loss is now measured on 10000, not on 1000 (where +900% would hide it)
    assert g.update(D(9750), t0 + 120) is KillState.DAY_STOP
    g2 = guard(tmp_path)
    assert json.loads((tmp_path / "guard.json").read_text())["deposits_total"] == "9000"
    assert g2.state is KillState.DAY_STOP


def test_deposit_does_not_hide_drawdown_or_create_profit(tmp_path):
    g = guard(tmp_path)
    t0 = ts(2026, 11, 26, 10)
    g.update(D(10000), t0)
    g.record_deposit(D(5000))
    # equity 15000 after the deposit is flat, not +50%; losing 600 (-4%) of the 15000 base locks
    assert g.update(D(15000), t0 + 60) is KillState.NORMAL
    assert g.update(D(14400), t0 + 120) is KillState.LOCKED


def test_guard_rejects_positive_thresholds(tmp_path):
    with pytest.raises(ValueError):
        DailyGuard(tmp_path / "g.json", D("0.025"), D("-0.04"), D("-0.12"))


def test_guard_state_file_written_atomically(tmp_path):
    g = guard(tmp_path)
    g.update(D(10000), ts(2026, 11, 26))
    assert [p.name for p in tmp_path.iterdir()] == ["guard.json"]  # no temp leftovers


def test_manual_lock_persists_and_needs_unlock(tmp_path) -> None:  # noqa: ANN001
    from decimal import Decimal as D

    from deltabot.fastbot.risk import DailyGuard, KillState

    path = tmp_path / "guard.json"
    g = DailyGuard(path, D("-0.025"), D("-0.04"), D("-0.12"))
    g.update(D("200"), 1_000)
    g.lock("kill --flatten")
    assert g.state is KillState.LOCKED and g.must_flatten() and not g.can_enter()
    g2 = DailyGuard(path, D("-0.025"), D("-0.04"), D("-0.12"))
    assert g2.state is KillState.LOCKED
    g2.unlock("reviewed")
    assert g2.state is KillState.NORMAL and g2.can_enter()
