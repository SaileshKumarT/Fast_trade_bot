import numpy as np
import pandas as pd
import pytest

from deltabot.research.qa import qa_report

H = 3600
T0 = 1_700_000_000 - 1_700_000_000 % H


def frame(n=200, seed=0, vol=1.0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) * 1.001
    lo = np.minimum(o, c) * 0.999
    return pd.DataFrame({"time": T0 + H * np.arange(n), "open": o, "high": h, "low": lo, "close": c,
                         "volume": np.full(n, vol)})


@pytest.mark.unit
def test_flags_missing_hours():
    df = frame().drop(index=[50, 51, 52]).reset_index(drop=True)
    rep = qa_report(df, H)
    assert rep.summary["missing_bars"] == 3
    assert rep.flags["gap_before"].sum() == 1
    assert rep.flags.loc[rep.flags["gap_before"], "time"].iloc[0] == T0 + 53 * H


@pytest.mark.unit
def test_flags_duplicate_timestamps():
    df = frame()
    df = pd.concat([df, df.iloc[[10]].assign(close=df["close"].iloc[10] + 1)], ignore_index=True)
    rep = qa_report(df, H)
    assert rep.flags["dup_ts"].sum() == 2


@pytest.mark.unit
def test_flags_zero_volume():
    df = frame()
    df.loc[7, "volume"] = 0.0
    df.loc[8, "volume"] = np.nan  # null volume (MARK/index) is not "zero volume"
    rep = qa_report(df, H)
    assert list(rep.flags.index[rep.flags["zero_volume"]]) == [7]


@pytest.mark.unit
def test_flags_ohlc_violation_high_lt_max_open_close():
    df = frame()
    df.loc[20, "high"] = max(df.loc[20, "open"], df.loc[20, "close"]) - 0.01
    rep = qa_report(df, H)
    assert list(rep.flags.index[rep.flags["ohlc_high_violation"]]) == [20]


@pytest.mark.unit
def test_flags_low_gt_min_open_close():
    df = frame()
    df.loc[30, "low"] = min(df.loc[30, "open"], df.loc[30, "close"]) + 0.01
    rep = qa_report(df, H)
    assert list(rep.flags.index[rep.flags["ohlc_low_violation"]]) == [30]


@pytest.mark.unit
def test_flags_8sigma_jump_vs_index():
    df = frame(300)
    idx = df[["time", "close"]].copy()
    # traded spikes 5% on bar 200 while the index does not -> jump vs index
    df.loc[200, "close"] *= 1.05
    df.loc[200, "high"] = max(df.loc[200, "high"], df.loc[200, "close"])
    rep = qa_report(df, H, index=idx)
    assert 200 in set(rep.flags.index[rep.flags["jump_8sigma"]])
    # the same move confirmed by the index is NOT a jump vs index
    idx2 = df[["time", "close"]].copy()
    rep2 = qa_report(df, H, index=idx2)
    assert not rep2.flags["jump_8sigma"].any()


@pytest.mark.unit
def test_flags_traded_index_divergence_gt_1pct():
    df = frame()
    idx = df[["time", "close"]].copy()
    idx.loc[40, "close"] *= 1.02
    idx.loc[41, "close"] *= 1.005
    rep = qa_report(df, H, index=idx)
    assert list(rep.flags.index[rep.flags["index_divergence"]]) == [40]
