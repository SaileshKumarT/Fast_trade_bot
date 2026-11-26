"""Look-ahead suite (T§5, CLAUDE.md 'test_lookahead.py') and the static leak lint."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from deltabot.research.leaklint import scan_paths, scan_source
from deltabot.research.screen import H, CostModel, S1Params, compute_signals, screen_symbol
from deltabot.research.synth import gbm, planted

SRC = Path(__file__).resolve().parents[2] / "src" / "deltabot" / "research"
REPO = Path(__file__).resolve().parents[3]
NOCOST = CostModel(taker_fee=0.0, slippage=0.0, gap_extra=0.0)
FAST = S1Params(pct_window=240)  # shorter vol window so 500 truncations stay fast; rules unchanged
DECISION_COLS = ["long_sig", "short_sig", "exit_long", "exit_short", "regime", "vol_ok", "clean"]


@pytest.mark.unit
@pytest.mark.parametrize("symbol,seed,sigma", [("BTCUSD", 11, 0.006), ("ETHUSD", 12, 0.008)])
def test_truncation_invariance(symbol, seed, sigma):
    d = planted(1400, sigma, seed, strength=0.1, symbol=symbol, p0=50_000.0 if symbol == "BTCUSD" else 3000.0)
    full = compute_signals(d, FAST)
    full_led = screen_symbol(d, FAST)
    t = d.bars1h["time"].to_numpy()
    rng = np.random.default_rng(seed)
    cuts = np.sort(rng.choice(np.arange(300, len(t) - 1), size=500, replace=False))
    for k, cut in enumerate(cuts):
        end_s = int(t[cut]) + H  # data available up to the close of bar `cut`
        part = d.truncate(end_s)
        sig = compute_signals(part, FAST)
        pd.testing.assert_frame_equal(sig[DECISION_COLS], full[DECISION_COLS].iloc[: len(sig)], check_dtype=False)
        if k % 25 == 0:  # trades fully closed before the cut are identical
            led = screen_symbol(part, FAST)
            a = led[led["exit_time"] < int(t[cut])].reset_index(drop=True)
            b = full_led[full_led["exit_time"] < int(t[cut])].reset_index(drop=True)
            pd.testing.assert_frame_equal(a, b)


@pytest.mark.unit
def test_shifted_signal_degrades():
    p = S1Params()

    def mean_r(offset):
        rs = [screen_symbol(planted(6000, 0.006, s, strength=0.1), p, NOCOST, fill_offset=offset)["r"].to_numpy()
              for s in range(4)]
        return float(np.concatenate(rs).mean())

    honest, late, cheat = mean_r(1), mean_r(2), mean_r(0)
    assert cheat > 0 and honest > 0
    assert late < honest  # one bar late degrades
    assert late > 0.5 * honest  # ... moderately
    assert honest <= 0.8 * cheat, "honest result within 20% of the -1-bar cheat: suspect a leak"


@pytest.mark.unit
def test_random_walk_null_has_no_edge():
    p = S1Params()
    gross, net = [], []
    for s in range(8):
        d = gbm(8000, 0.006, 100 + s)
        gross.append(screen_symbol(d, p, NOCOST)["r"].to_numpy())
        net.append(screen_symbol(d, p, CostModel())["r"].to_numpy())
    g, n = np.concatenate(gross), np.concatenate(net)
    t_g = g.mean() / g.std(ddof=1) * np.sqrt(len(g))
    assert abs(t_g) < 3.0, f"cost-free random walk shows t={t_g:.2f}"
    assert n.mean() < g.mean() and n.mean() < 0.05


@pytest.mark.unit
def test_leak_lint_bans_forward_looking_ops():
    bad = {
        "s.shift(-1)": "shift",
        "s.shift(periods=-2)": "shift",
        "pd.merge_asof(a, b, on='t', direction='forward')": "merge_asof",
        "pd.merge_asof(a, b, on='t', direction='nearest')": "merge_asof",
        "s.rolling(5, center=True).mean()": "rolling",
        "s.bfill()": "bfill",
        "s.fillna(method='bfill')": "fillna",
        "s.resample('4h').last()": "resample",
        "df.iloc[i + 1]": "iloc",
    }
    for code, what in bad.items():
        assert scan_source(code), f"lint missed {what}: {code}"
    good = ["s.shift(1)", "pd.merge_asof(a, b, on='t', direction='backward')", "s.rolling(5).max()",
            "s.ffill()", "s.resample('4h', label='left', closed='left').last()", "df.iloc[i]", "df.iloc[: n]"]
    for code in good:
        assert not scan_source(code), code
    roots = [SRC]
    bt = REPO / "16_backtest" / "src" / "deltabot" / "backtest"
    if bt.exists():
        roots.append(bt)
    assert scan_paths(roots) == []
