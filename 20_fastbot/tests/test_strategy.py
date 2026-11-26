from __future__ import annotations

from decimal import Decimal as D

import pytest

from deltabot.fastbot import strategy as st
from deltabot.fastbot.strategy import ExerciserParams, S1Params
from deltabot.fastbot.types import Candle

H1, H4 = 3600, 14400
TICK = D("0.1")
# small params so fixtures stay hand-checkable; logic is identical to the baseline
P = S1Params(n=4, atr_n=3, ema_n=3, pct_window=10)
WIDTHS = [1, 2, 3, 4, 5]


def bar(t: int, o, h, lo, c) -> Candle:
    return Candle(t, D(str(o)), D(str(h)), D(str(lo)), D(str(c)), D(0))


def history(n: int = 40) -> list[Candle]:
    """Flat close 100 with ranges cycling 1..5 -> upper_4 = 102.5, lower_4 = 97.5 at the end."""
    out = []
    for i in range(n):
        w = D(WIDTHS[i % 5]) / 2
        out.append(Candle(i * H1, D(100), D(100) + w, D(100) - w, D(100), D(0)))
    return out


def with_last(h: str, lo: str, c: str, n: int = 40) -> list[Candle]:
    return history(n) + [bar(n * H1, 100, h, lo, c)]


def regime_bars(direction: int, n: int = 10) -> list[Candle]:
    """4h bars 0..n-1 (all closed by decision 41h); last close moves the EMA sign; plus a FORMING bar."""
    out = [bar(i * H4, 100, 100, 100, 100) for i in range(n - 1)]
    last = 110 if direction > 0 else (90 if direction < 0 else 100)
    out.append(bar((n - 1) * H4, 100, max(100, last), min(100, last), last))
    # forming bar (closes after the decision) pointing the other way: must be ignored (S1-R03)
    fl = 50 if direction >= 0 else 150
    out.append(bar(n * H4, 100, max(100, fl), min(100, fl), fl))
    return out


# --------------------------------------------------------------------------- entry


def test_bars_needed_baseline():
    assert st.bars_needed(S1Params()) == (1440 + 14, 51)


def test_warmup_returns_none():
    assert st.s1_entry([], regime_bars(1), TICK, P) is None
    # baseline params with only ~41 bars: percentile window / Donchian not warm
    assert st.s1_entry(with_last("102.6", "99", "102.6"), regime_bars(1), TICK, S1Params()) is None
    # 4h EMA not warm
    assert st.s1_entry(with_last("102.6", "99", "102.6"), regime_bars(1)[:2], TICK, P) is None
    # too few bars for the percentile window
    assert st.s1_entry(with_last("102.6", "99", "102.6", n=8), regime_bars(1), TICK, P) is None


def test_long_breakout_one_tick_above_level():
    sig = st.s1_entry(with_last("102.6", "99", "102.6"), regime_bars(1), TICK, P)
    assert sig is not None and sig.side == "buy"
    assert sig.entry_cap > D("102.5") and sig.stop < D("102.6")
    assert sig.entry_cap % TICK == 0 and sig.stop % TICK == 0
    assert isinstance(sig.entry_cap, D) and isinstance(sig.stop, D)


def test_breakout_is_strict_close_equal_level_is_not_entry():
    assert st.s1_entry(with_last("102.5", "99", "102.5"), regime_bars(1), TICK, P) is None


def test_breakout_compared_in_ticks():
    # 102.54 rounds to 102.5 ticks == level -> no breakout; 102.56 rounds to 102.6 -> breakout
    assert st.s1_entry(with_last("102.54", "99", "102.54"), regime_bars(1), TICK, P) is None
    assert st.s1_entry(with_last("102.56", "99", "102.56"), regime_bars(1), TICK, P) is not None


def test_regime_filter_blocks_wrong_side_and_tie():
    bars = with_last("102.6", "99", "102.6")
    assert st.s1_entry(bars, regime_bars(-1), TICK, P) is None
    assert st.s1_entry(bars, regime_bars(0), TICK, P) is None


def test_short_breakout_mirrors():
    bars = with_last("100.6", "97.4", "97.4")
    sig = st.s1_entry(bars, regime_bars(-1), TICK, P)
    assert sig is not None and sig.side == "sell"
    assert sig.entry_cap < D("97.5") and sig.stop > D("97.4")
    assert st.s1_entry(bars, regime_bars(1), TICK, P) is None
    assert st.s1_entry(with_last("100.6", "97.5", "97.5"), regime_bars(-1), TICK, P) is None


def test_vol_gate_blocks_outlier_atr():
    # close 104 breaks out but its own TR blows ATR/close above p90 of the prior window
    assert st.s1_entry(with_last("104", "99", "104"), regime_bars(1), TICK, P) is None
    assert st.s1_entry(with_last("103", "99", "103"), regime_bars(1), TICK, P) is not None


def test_cap_and_stop_formulas():
    bars = with_last("102.6", "99", "102.6")
    from deltabot.fastbot.indicators import wilder_atr

    atr = D(repr(wilder_atr(bars, 3)[-1]))
    sig = st.s1_entry(bars, regime_bars(1), TICK, P)
    assert sig is not None
    assert D("102.5") + D("0.25") * atr - TICK < sig.entry_cap <= D("102.5") + D("0.25") * atr
    assert D("102.6") - D("2.5") * atr - TICK < sig.stop <= D("102.6") - D("2.5") * atr


# --------------------------------------------------------------------------- trail


@pytest.mark.parametrize("current", ["90", "95", "97.3", "99", "101", "102.6"])
def test_trail_long_only_tightens(current):
    bars = history()
    since = [bar(0, 100, 103, 99, 102), bar(H1, 102, 105, 101, 104)]
    cur = D(current)
    new = st.s1_trail_stop("buy", since, bars, cur, TICK, P)
    assert new >= cur
    from deltabot.fastbot.indicators import wilder_atr

    trail = D(105) - D(3) * D(repr(wilder_atr(bars, 3)[-1]))
    assert new == max(cur, (trail / TICK).to_integral_value(rounding="ROUND_FLOOR") * TICK)


@pytest.mark.parametrize("current", ["110", "105", "102", "100", "98"])
def test_trail_short_only_tightens(current):
    bars = history()
    since = [bar(0, 100, 101, 97, 98), bar(H1, 98, 99, 95, 96)]
    cur = D(current)
    new = st.s1_trail_stop("sell", since, bars, cur, TICK, P)
    assert new <= cur


def test_trail_sequence_is_monotone():
    bars = history()
    stop = D("90")
    seen = [stop]
    highs = [101, 104, 102, 108, 103, 100]  # a pullback must never loosen
    since: list[Candle] = []
    for i, hi in enumerate(highs):
        since.append(bar(i * H1, 100, hi, 99, 100))
        stop = st.s1_trail_stop("buy", since, bars, stop, TICK, P)
        seen.append(stop)
    assert seen == sorted(seen)


def test_trail_without_data_keeps_stop():
    assert st.s1_trail_stop("buy", [], history(), D("95"), TICK, P) == D("95")
    assert st.s1_trail_stop("buy", history(2), history(2), D("95"), TICK, P) == D("95")


# --------------------------------------------------------------------------- exits


def test_exit_max_hold():
    bars = history()
    decision = bars[-1].time_s + H1
    entry = decision - 240 * H1
    assert st.s1_exit("buy", bars, regime_bars(1), entry, decision + 30, TICK, P) == "max_hold"
    assert st.s1_exit("buy", bars, regime_bars(1), entry + 1, decision + 30, TICK, P) is None


def test_exit_regime_flip():
    bars = history()
    now = bars[-1].time_s + H1 + 30
    assert st.s1_exit("buy", bars, regime_bars(-1), 0, now, TICK, P) == "regime_flip"
    assert st.s1_exit("sell", bars, regime_bars(1), 0, now, TICK, P) == "regime_flip"
    assert st.s1_exit("buy", bars, regime_bars(0), 0, now, TICK, P) is None


def test_exit_opposite_donchian_strict():
    # N/2 = 2: prior 2 bars of history() end are widths 4,5 -> lower = 97.5, upper = 102.5
    now = 41 * H1 + 30
    assert st.s1_exit("buy", with_last("100", "97.5", "97.5"), regime_bars(1), 0, now, TICK, P) is None
    assert st.s1_exit("buy", with_last("100", "97.4", "97.4"), regime_bars(1), 0, now, TICK, P) == "donchian"
    assert st.s1_exit("sell", with_last("102.5", "100", "102.5"), regime_bars(-1), 0, now, TICK, P) is None
    assert st.s1_exit("sell", with_last("102.6", "100", "102.6"), regime_bars(-1), 0, now, TICK, P) == "donchian"


def test_exit_ignores_forming_bar():
    bars = with_last("100", "97.4", "97.4")
    now = bars[-1].time_s + 10  # last bar still forming
    assert st.s1_exit("buy", bars, regime_bars(1), 0, now, TICK, P) is None


# --------------------------------------------------------------------------- exerciser


def test_exerciser_alternates_and_prices():
    p = ExerciserParams()
    mark = D("100000")
    s1 = st.exerciser_entry(mark, None, TICK, p)
    assert s1.side == "buy" and s1.entry_cap == D("100200.0") and s1.stop == D("99000.0")
    s2 = st.exerciser_entry(mark, s1.side, TICK, p)
    assert s2.side == "sell" and s2.entry_cap == D("99800.0") and s2.stop == D("101000.0")
    assert st.exerciser_entry(mark, s2.side, TICK, p).side == "buy"


def test_exerciser_tick_rounding():
    s = st.exerciser_entry(D("2000.03"), "buy", D("0.05"), ExerciserParams())
    assert s.side == "sell"
    assert s.entry_cap % D("0.05") == 0 and s.stop % D("0.05") == 0
    assert s.stop >= D("2000.03") * D("1.01")
