"""Timestamp audits: no forming bar, funding ts <= decision, 4h bar only after its close."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from deltabot.research.download import REST_RESOLUTIONS, drop_forming
from deltabot.research.screen import H, H4, S1Params, align_4h_to_decisions, rate_known_at, regime_4h, screen_symbol
from deltabot.research.synth import make_symbol, planted

MANIFESTS = Path(__file__).resolve().parents[2] / "manifests"


@pytest.mark.unit
def test_no_forming_bar_in_dataset():
    # mechanism: a bar whose close is in the future is dropped
    df = pd.DataFrame({"time": [0, 3600, 7200]})
    assert drop_forming(df, 3600, now_s=7200 + 3599)["time"].tolist() == [0, 3600]
    assert drop_forming(df, 3600, now_s=7200 + 3600)["time"].tolist() == [0, 3600, 7200]
    # the committed in-sample manifests end with bars that closed before the holdout cutoff
    seal = json.loads((MANIFESTS / "holdout_seal.json").read_text(encoding="utf-8"))
    n = 0
    for p in sorted(MANIFESTS.glob("prod/*.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        if m["rows"]:
            assert m["end"] + REST_RESOLUTIONS[m["res"]] <= seal["cutoff_s"], p.name
            n += 1
    assert n >= 14


@pytest.mark.unit
def test_funding_applied_with_ts_le_decision():
    ft = np.array([0, 3600, 7200], dtype="int64")
    fr = np.array([1.0, 2.0, 3.0])
    assert rate_known_at(ft, fr, 7200) == 2.0  # the bar opening at 7200 is not closed yet
    assert rate_known_at(ft, fr, 7199) == 1.0
    assert rate_known_at(ft, fr, 3599) == 0.0  # nothing known yet

    d = planted(4000, 0.006, 5, strength=0.15)
    t = d.bars1h["time"].to_numpy("int64")
    p = S1Params()
    settle = (t % p.funding_interval_s) == 0
    # a huge rate on the bar that OPENS at each settlement is only known after it: never charged at T
    future = make_symbol(d.bars1h, funding_rate=0.0)
    future.funding["close"] = np.where(settle, 5.0, 0.0)
    led = screen_symbol(future, p)
    assert len(led) > 0 and led["funding"].abs().sum() == 0.0
    # the same rate on the bar that CLOSES at T is known at T: longs held across T pay it
    known = make_symbol(d.bars1h, funding_rate=0.0)
    known.funding["close"] = np.where(np.isin(t + H, t[settle]), 5.0, 0.0)
    led2 = screen_symbol(known, p)
    longs = led2[(led2["side"] == 1) & (led2["exit_time"] - led2["entry_time"] > p.funding_interval_s)]
    assert len(longs) > 0 and (longs["funding"] > 0).all()
    assert (led2.loc[led2["side"] == -1, "funding"] == 0).all()


@pytest.mark.unit
def test_4h_bar_used_only_after_its_close():
    day = 1_704_067_200  # 00:00 UTC
    b4 = pd.DataFrame({"time": day + H4 * np.arange(60), "close": np.arange(60, dtype=float) + 100.0})
    b4["open"] = b4["close"]
    b4["high"] = b4["close"]
    b4["low"] = b4["close"]
    reg = regime_4h(b4, None, ema_n=3)
    m = align_4h_to_decisions(np.array([day + 13 * H, day + 12 * H, day + 11 * H, day + 4 * H - 1]), reg)
    assert m["time4h"].tolist()[:3] == [day + 8 * H, day + 8 * H, day + 4 * H]  # 13:00 -> the 08:00-12:00 bar
    assert np.isnan(m["time4h"].iloc[3])  # before the first 4h bar closed: no regime
    assert m["regime"].iloc[3] == 0
