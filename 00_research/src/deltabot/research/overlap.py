"""Demo-vs-production overlap report (U-Q4, R1 deliverable `reports/R1_demo_vs_prod.md`).

Rule: a traded-price series may feed S1 signals only if, over the overlap, the 1h log-return correlation is
>= 0.99 AND <= 1% of bars differ by more than 0.1% in close. Otherwise S1 uses the `MARK:` series.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

CORR_MIN = 0.99
DIFF_THRESHOLD = 0.001
DIFF_SHARE_MAX = 0.01


def overlap_metrics(prod: pd.DataFrame, demo: pd.DataFrame, res_s: int = 3600,
                    prod_flags: pd.Series | None = None, demo_flags: pd.Series | None = None) -> dict[str, Any]:
    p = prod[["time", "close"]].drop_duplicates("time").set_index("time")["close"]
    d = demo[["time", "close"]].drop_duplicates("time").set_index("time")["close"]
    common = p.index.intersection(d.index).sort_values()
    out: dict[str, Any] = {"overlap_bars": int(len(common))}
    if len(common) < 3:
        out.update(corr_1h_logret=None, share_diff_gt_0p1pct=None, share_diff_gt_1pct=None,
                   flagged_one_side_only=None, passes_rule=False, start=None, end=None)
        return out
    pc, dc = p.loc[common].to_numpy(float), d.loc[common].to_numpy(float)
    t = np.asarray(common, dtype="int64")
    consecutive = np.diff(t) == res_s
    with np.errstate(divide="ignore", invalid="ignore"):
        rp = np.diff(np.log(pc))[consecutive]
        rd = np.diff(np.log(dc))[consecutive]
        rel = np.abs(dc / pc - 1.0)
    ok = np.isfinite(rp) & np.isfinite(rd)
    corr = float(np.corrcoef(rp[ok], rd[ok])[0, 1]) if ok.sum() > 2 and np.std(rp[ok]) > 0 and np.std(rd[ok]) > 0 else None
    share01 = float(np.mean(rel > DIFF_THRESHOLD))
    share1 = float(np.mean(rel > 0.01))
    one_side = None
    if prod_flags is not None and demo_flags is not None:
        pf = pd.Series(prod_flags.to_numpy(bool), index=prod["time"].to_numpy()).groupby(level=0).any()
        df_ = pd.Series(demo_flags.to_numpy(bool), index=demo["time"].to_numpy()).groupby(level=0).any()
        one_side = int((pf.reindex(common, fill_value=False) ^ df_.reindex(common, fill_value=False)).sum())
    out.update(
        start=int(t[0]), end=int(t[-1]),
        corr_1h_logret=corr,
        share_diff_gt_0p1pct=share01,
        share_diff_gt_1pct=share1,
        flagged_one_side_only=one_side,
        passes_rule=bool(corr is not None and corr >= CORR_MIN and share01 <= DIFF_SHARE_MAX),
    )
    return out
