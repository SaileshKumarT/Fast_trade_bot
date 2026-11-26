from __future__ import annotations

from decimal import Decimal as D

import pytest

from deltabot.fastbot import indicators as ind
from deltabot.fastbot.types import Candle


def c(t: int, o: str, h: str, lo: str, cl: str) -> Candle:
    return Candle(t, D(o), D(h), D(lo), D(cl), D(0))


def test_to_ticks_round_half_even():
    assert ind.to_ticks(D("100.05"), D("0.1")) == 1000  # 1000.5 -> 1000 (even)
    assert ind.to_ticks(D("100.15"), D("0.1")) == 1002  # 1001.5 -> 1002 (even)
    assert ind.to_ticks(D("2000.025"), D("0.05")) == 40000  # 40000.5 -> 40000
    assert ind.round_to_tick(D("100.07"), D("0.05")) == D("100.05")
    assert ind.floor_to_tick(D("100.09"), D("0.05")) == D("100.05")
    assert ind.ceil_to_tick(D("100.01"), D("0.05")) == D("100.05")


def test_true_range_and_wilder_atr_handworked():
    bars = [
        c(0, "10", "12", "9", "11"),   # TR = 3 (first bar H-L)
        c(1, "11", "13", "10", "12"),  # max(3, |13-11|=2, |10-11|=1) = 3
        c(2, "12", "12", "8", "9"),    # max(4, 0, 4) = 4
        c(3, "9", "15", "14", "14"),   # max(1, |15-9|=6, |14-9|=5) = 6
        c(4, "14", "14", "13", "13"),  # max(1, 0, 1) = 1
    ]
    assert ind.true_ranges(bars) == [3, 3, 4, 6, 1]
    atr = ind.wilder_atr(bars, 3)
    assert atr[:2] == [None, None]
    assert atr[2] == pytest.approx(10 / 3)  # seed: mean(3, 3, 4)
    assert atr[3] == pytest.approx((10 / 3 * 2 + 6) / 3)  # 4.2222
    assert atr[4] == pytest.approx(((10 / 3 * 2 + 6) / 3 * 2 + 1) / 3)


def test_atr_warmup_none():
    bars = [c(i, "1", "2", "1", "1") for i in range(13)]
    assert ind.wilder_atr(bars, 14) == [None] * 13


def test_ema_sma_seeded_handworked():
    e = ind.ema_sma_seeded([1, 2, 3, 4, 10], 3)
    assert e[:2] == [None, None]
    assert e[2] == pytest.approx(2.0)  # SMA(1,2,3)
    assert e[3] == pytest.approx(0.5 * 4 + 0.5 * 2)  # alpha = 2/4 -> 3.0
    assert e[4] == pytest.approx(0.5 * 10 + 0.5 * 3)  # 6.5


def test_regime_uses_only_closed_4h_bars_and_sign():
    h4 = 14400
    bars = [c(i * h4, "100", "100", "100", "100") for i in range(3)]
    bars.append(c(3 * h4, "100", "200", "100", "200"))  # bar 3 opens at 3*h4, closes at 4*h4
    # decision just before bar 3 closes: only flat bars -> exact tie -> 0
    assert ind.regime(bars, 4 * h4 - 1, ema_n=3) == 0
    # after bar 3 closes: close 200 > ema -> +1
    assert ind.regime(bars, 4 * h4, ema_n=3) == 1
    down = bars[:3] + [c(3 * h4, "100", "100", "50", "50")]
    assert ind.regime(down, 4 * h4, ema_n=3) == -1
    # warm-up: fewer than ema_n closed bars
    assert ind.regime(bars[:2], 10 * h4, ema_n=3) == 0


def test_donchian_excludes_decision_bar():
    bars = [c(0, "1", "5", "1", "2"), c(1, "1", "7", "0", "2"), c(2, "1", "6", "2", "3"),
            c(3, "1", "99", "-5", "3")]
    assert ind.donchian_upper(bars, 2) == D("7")  # bars 1,2; bar 3 (high 99) excluded
    assert ind.donchian_lower(bars, 2) == D("0")
    assert ind.donchian_upper(bars, 3) == D("7")
    assert ind.donchian_upper(bars, 4) is None  # needs n prior bars + the decision bar


def test_percentile_linear_matches_numpy_type7():
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    assert ind.percentile_linear(xs, 0.10) == pytest.approx(1.9)  # pos 0.9
    assert ind.percentile_linear(xs, 0.90) == pytest.approx(9.1)  # pos 8.1
    assert ind.percentile_linear([5.0], 0.9) == 5.0
    assert ind.percentile_linear([3.0, 1.0, 2.0], 0.5) == 2.0


def test_vol_gate_inclusive_bounds():
    prior = [float(i) for i in range(11)]  # p10 = 1.0, p90 = 9.0 exactly
    assert ind.vol_gate(1.0, prior)
    assert ind.vol_gate(9.0, prior)
    assert ind.vol_gate(5.0, prior)
    assert not ind.vol_gate(0.999, prior)
    assert not ind.vol_gate(9.001, prior)
    assert not ind.vol_gate(5.0, [])
