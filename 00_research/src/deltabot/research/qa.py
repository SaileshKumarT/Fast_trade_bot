"""Data QA: flag columns only, NEVER corrections.

`qa_report(df, res_s, index=None, kind="price")` returns a `QaReport` whose `flags` frame has one row per
input row (same order), the `time` column and boolean flag columns. The input frame is never modified.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

import numpy as np
import pandas as pd

JUMP_SIGMA = 8.0
JUMP_WINDOW = 720  # bars of trailing history for sigma (30 days at 1h)
JUMP_MIN_PERIODS = 48
DIVERGENCE = 0.01


@dataclass
class QaReport:
    flags: pd.DataFrame
    summary: dict[str, Any] = field(default_factory=dict)

    FLAG_COLUMNS: ClassVar[list[str]] = [
        "dup_ts", "gap_before", "zero_volume", "ohlc_high_violation", "ohlc_low_violation",
        "nan_price", "jump_8sigma", "index_divergence",
    ]

    @property
    def any_flag(self) -> pd.Series:
        return self.flags[self.FLAG_COLUMNS].any(axis=1)


def qa_report(df: pd.DataFrame, res_s: int, index: pd.DataFrame | None = None, kind: str = "price") -> QaReport:
    n = len(df)
    t = df["time"].to_numpy(dtype="int64")
    o = df["open"].to_numpy(dtype="float64")
    h = df["high"].to_numpy(dtype="float64")
    lo = df["low"].to_numpy(dtype="float64")
    c = df["close"].to_numpy(dtype="float64")
    v = df["volume"].to_numpy(dtype="float64") if "volume" in df else np.full(n, np.nan)

    flags = pd.DataFrame({"time": df["time"].to_numpy(copy=True)})
    s = pd.Series(t)
    flags["dup_ts"] = s.duplicated(keep=False).to_numpy()

    # gaps: for each row, is the previous distinct timestamp more than one bar earlier?
    uniq = np.unique(t)
    prev = {}
    for i in range(1, len(uniq)):
        prev[int(uniq[i])] = int(uniq[i - 1])
    flags["gap_before"] = np.array([(int(x) in prev and int(x) - prev[int(x)] > res_s) for x in t], dtype=bool)
    if len(uniq):
        expected = np.arange(uniq[0], uniq[-1] + 1, res_s, dtype="int64")
        missing = np.setdiff1d(expected, uniq)
    else:
        missing = np.array([], dtype="int64")

    with np.errstate(invalid="ignore"):
        flags["zero_volume"] = (v == 0) & ~np.isnan(v)
        flags["ohlc_high_violation"] = h < np.maximum(o, c)
        flags["ohlc_low_violation"] = lo > np.minimum(o, c)
    flags["nan_price"] = np.isnan(o) | np.isnan(h) | np.isnan(lo) | np.isnan(c)

    jump = np.zeros(n, dtype=bool)
    div = np.zeros(n, dtype=bool)
    if kind == "price" and n > 1:
        order = np.argsort(t, kind="mergesort")
        ts, cs = t[order], c[order]
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.full(n, np.nan)
            consecutive = np.diff(ts) == res_s
            r[1:] = np.where(consecutive, np.diff(np.log(cs)), np.nan)
            x = r.copy()
            if index is not None and len(index):
                imap = pd.Series(index["close"].to_numpy(dtype="float64"), index=index["time"].to_numpy(dtype="int64"))
                imap = imap[~imap.index.duplicated(keep="first")]
                ic = imap.reindex(ts).to_numpy()
                ir = np.full(n, np.nan)
                ir[1:] = np.where(consecutive, np.diff(np.log(ic)), np.nan)
                x = r - ir
                div_sorted = np.abs(cs / ic - 1.0) > DIVERGENCE
                div[order] = np.nan_to_num(div_sorted, nan=False).astype(bool)
            sigma = pd.Series(x).rolling(JUMP_WINDOW, min_periods=JUMP_MIN_PERIODS).std().shift(1).to_numpy()
            j_sorted = np.abs(x) > JUMP_SIGMA * sigma
        jump[order] = np.nan_to_num(j_sorted, nan=False).astype(bool)
    flags["jump_8sigma"] = jump
    flags["index_divergence"] = div
    for col in QaReport.FLAG_COLUMNS:
        flags[col] = flags[col].astype(bool)

    summary: dict[str, Any] = {
        "rows": int(n),
        "missing_bars": int(len(missing)),
        "missing_first": [int(x) for x in missing[:20]],
        **{col: int(flags[col].sum()) for col in QaReport.FLAG_COLUMNS},
        "flagged_rows": int(flags[QaReport.FLAG_COLUMNS].any(axis=1).sum()),
    }
    return QaReport(flags=flags, summary=summary)
