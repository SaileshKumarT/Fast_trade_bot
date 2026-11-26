import numpy as np
import pandas as pd
import pytest

from deltabot.research.overlap import overlap_metrics

H = 3600


@pytest.mark.unit
@pytest.mark.ref("U-Q4")
def test_overlap_report_metrics():
    n = 1000
    rng = np.random.default_rng(1)
    t = H * np.arange(n)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    prod = pd.DataFrame({"time": t, "close": c})
    # identical demo -> corr 1, 0 diffs, passes
    m = overlap_metrics(prod, prod.copy())
    assert m["overlap_bars"] == n and m["corr_1h_logret"] == pytest.approx(1.0)
    assert m["share_diff_gt_0p1pct"] == 0.0 and m["passes_rule"]
    # 2% of bars off by 0.5% -> share 0.02 > 1% -> fails; 3 of those also > 1%
    demo = prod.copy()
    idx = np.arange(0, n, 50)  # 20 bars = 2%
    demo.loc[idx, "close"] *= 1.005
    demo.loc[idx[:3], "close"] *= 1.01
    m = overlap_metrics(prod, demo)
    assert m["share_diff_gt_0p1pct"] == pytest.approx(0.02)
    assert m["share_diff_gt_1pct"] == pytest.approx(0.003)
    assert not m["passes_rule"]
    # only the overlapping window counts; flags on one side only are counted
    demo2 = prod.iloc[500:].copy()
    pf = pd.Series(np.zeros(n, bool)); pf.iloc[600] = True; pf.iloc[100] = True  # 100 is outside overlap
    dfl = pd.Series(np.zeros(len(demo2), bool)); dfl.iloc[0] = True  # time 500
    m = overlap_metrics(prod, demo2, prod_flags=pf, demo_flags=dfl)
    assert m["overlap_bars"] == 500 and m["start"] == 500 * H
    assert m["flagged_one_side_only"] == 2
    # uncorrelated demo returns -> corr well below 0.99
    demo3 = prod.copy(); demo3["close"] = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    assert not overlap_metrics(prod, demo3)["passes_rule"]
