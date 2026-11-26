"""Walk-forward: rolling 12-month train / 3-month test windows, non-overlapping test windows.

- Windows are anchored on calendar quarters: test = [Q, Q+3m), train = [Q-12m, Q).
- Grid: <= 3 params x <= 3 values (pre-registered in HYPOTHESIS.md: N x trail_k = 9 variants).
- Selection reads train rows only: in `strict` mode every variant is re-run on data truncated at the train end
  (bars that closed by then); only trades that closed before the train end are scored. The Loader logs the row
  ranges it hands out, tagged `select` / `evaluate`.
- OOS trades: the selected variant's trades whose ENTRY falls in the test window, from a run on all in-sample
  data (exits may run past the window end; no parameter decision uses those rows). Data never extends past the
  holdout cutoff because the holdout files are separate.
- Every variant is a trial: `started` rows are written (and committed) before anything runs.
"""

from __future__ import annotations

import datetime as dt
import itertools
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pandas as pd

from deltabot.research.screen import CostModel, S1Params, SymbolData, screen
from deltabot.research.trials import TrialLog, param_hash

GRID: dict[str, list[Any]] = {"donchian_n": [24, 48, 96], "trail_k": [2.5, 3.0, 3.5]}
BASELINE = S1Params()
MIN_TRAIN_TRADES = 20


@dataclass(frozen=True)
class Window:
    train_start: int
    train_end: int  # exclusive; == test_start
    test_start: int
    test_end: int  # exclusive

    def label(self) -> str:
        return dt.datetime.fromtimestamp(self.test_start, dt.UTC).strftime("%Y-%m-%d")


def _add_months(d: dt.datetime, months: int) -> dt.datetime:
    y, m = divmod(d.month - 1 + months, 12)
    return d.replace(year=d.year + y, month=m + 1)


def quarter_windows(data_end_s: int, *, first_test: str = "2025-01-01", train_months: int = 12,
                    test_months: int = 3) -> list[Window]:
    q = dt.datetime.fromisoformat(first_test).replace(tzinfo=dt.UTC)
    if q.month not in (1, 4, 7, 10) or q.day != 1:
        raise ValueError("first_test must be a calendar-quarter start")
    out = []
    while int(q.timestamp()) < data_end_s:
        ts = int(q.timestamp())
        te = min(int(_add_months(q, test_months).timestamp()), data_end_s)
        out.append(Window(int(_add_months(q, -train_months).timestamp()), ts, ts, te))
        q = _add_months(q, test_months)
    return out


def grid_params(grid: dict[str, list[Any]] = GRID, base: S1Params = BASELINE) -> list[S1Params]:
    if len(grid) > 3 or any(len(v) > 3 for v in grid.values()):
        raise ValueError("grid is capped at 3 params x 3 values")
    keys = sorted(grid)
    return [replace(base, **dict(zip(keys, combo, strict=True))) for combo in itertools.product(*(grid[k] for k in keys))]


def variant_key(p: S1Params, grid: dict[str, list[Any]] = GRID) -> tuple[Any, ...]:
    return tuple(getattr(p, k) for k in sorted(grid))


def _grid_distance(p: S1Params, base: S1Params, grid: dict[str, list[Any]]) -> int:
    return sum(abs(grid[k].index(getattr(p, k)) - grid[k].index(getattr(base, k))) for k in grid)


@dataclass
class Loader:
    """Hands out views of the data and logs the row ranges it hands out."""

    data: list[SymbolData]
    log: list[dict[str, Any]] = field(default_factory=list)

    def _view(self, end_s: int, tag: str, window: Window | None) -> list[SymbolData]:
        out = []
        for d in self.data:
            v = d.truncate(end_s)
            t = v.bars1h["time"]
            self.log.append({"tag": tag, "symbol": d.symbol, "first": int(t.min()) if len(t) else None,
                             "last_close": int(t.max()) + 3600 if len(t) else None, "rows": len(t),
                             "window": window.label() if window else None})
            out.append(v)
        return out

    def select_view(self, w: Window) -> list[SymbolData]:
        return self._view(w.train_end, "select", w)

    def evaluate_view(self, end_s: int) -> list[SymbolData]:
        return self._view(end_s, "evaluate", None)


def choose(train_ledgers: dict[tuple[Any, ...], pd.DataFrame], params: dict[tuple[Any, ...], S1Params], w: Window,
           grid: dict[str, list[Any]] = GRID, base: S1Params = BASELINE,
           min_trades: int = MIN_TRAIN_TRADES) -> tuple[tuple[Any, ...], dict[tuple[Any, ...], dict[str, Any]]]:
    """Highest pooled mean net R over train trades closed before train_end, >= min_trades; ties -> baseline-nearest."""
    scores: dict[tuple[Any, ...], dict[str, Any]] = {}
    for k, led in train_ledgers.items():
        tr = led[(led["entry_time"] >= w.train_start) & (led["exit_time"] < w.train_end)]
        scores[k] = {"n": len(tr), "mean_r": float(tr["r"].mean()) if len(tr) else float("nan")}
    eligible = [k for k, s in scores.items() if s["n"] >= min_trades]
    if not eligible:
        best = variant_key(base, grid)
    else:
        best = sorted(eligible, key=lambda k: (-scores[k]["mean_r"], _grid_distance(params[k], base, grid), k))[0]
    return best, scores


@dataclass
class WFResult:
    windows: list[Window]
    selections: dict[str, tuple[Any, ...]]
    train_scores: dict[str, dict[tuple[Any, ...], dict[str, Any]]]
    oos: pd.DataFrame  # selected variant's trades with entry in each test window (+ "window" column)
    is_trades: pd.DataFrame  # selected variant's train trades per window (+ "window")
    variant_oos: dict[tuple[Any, ...], pd.DataFrame]  # every variant's trades entered in any test window
    variant_full: dict[tuple[Any, ...], pd.DataFrame]  # every variant on all in-sample data
    params: dict[tuple[Any, ...], S1Params]
    run_ids: dict[tuple[Any, ...], str]
    loader_log: list[dict[str, Any]]


def in_windows(led: pd.DataFrame, windows: list[Window]) -> pd.DataFrame:
    parts = []
    for w in windows:
        x = led[(led["entry_time"] >= w.test_start) & (led["entry_time"] < w.test_end)].copy()
        x["window"] = w.label()
        parts.append(x)
    return pd.concat(parts, ignore_index=True) if parts else led.iloc[:0].assign(window=[])


def run_walkforward(data: list[SymbolData], *, spec_hash: str, dataset_hash: str, trials: TrialLog | None,
                    costs: CostModel | None = None, grid: dict[str, list[Any]] = GRID, base: S1Params = BASELINE,
                    first_test: str = "2025-01-01", mode: str = "strict", tag: str = "wf",
                    min_trades: int = MIN_TRAIN_TRADES) -> WFResult:
    costs = costs or CostModel()
    variants = grid_params(grid, base)
    params = {variant_key(p, grid): p for p in variants}
    run_ids: dict[tuple[Any, ...], str] = {}
    if trials is not None:  # started rows BEFORE anything runs (refuses on a dirty tree)
        rows = [{"spec_hash": spec_hash, "param_hash": param_hash(p.to_dict()), "dataset_hash": dataset_hash,
                 "params": p.to_dict(), "tag": tag, "cost_mult": costs.mult} for p in variants]
        ids = trials.start(rows)
        run_ids = dict(zip(params, ids, strict=True))
    loader = Loader(data)
    data_end = max(int(d.bars1h["time"].max()) + 3600 for d in data)
    windows = quarter_windows(data_end, first_test=first_test)
    full_view = loader.evaluate_view(data_end)
    full = {k: screen(full_view, p, costs) for k, p in params.items()}

    selections: dict[str, tuple[Any, ...]] = {}
    train_scores: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    oos_parts, is_parts = [], []
    for w in windows:
        if mode == "strict":
            view = loader.select_view(w)
            train = {k: screen(view, p, costs) for k, p in params.items()}
        elif mode == "fast":  # identical by truncation invariance (tested); logs the same select range
            loader.select_view(w)
            train = {k: led[led["exit_time"] < w.train_end] for k, led in full.items()}
        else:
            raise ValueError(mode)
        best, scores = choose(train, params, w, grid, base, min_trades)
        selections[w.label()] = best
        train_scores[w.label()] = scores
        tr = train[best]
        tr = tr[(tr["entry_time"] >= w.train_start) & (tr["exit_time"] < w.train_end)].copy()
        tr["window"] = w.label()
        is_parts.append(tr)
        oos_parts.append(in_windows(full[best], [w]))
    cols = [*next(iter(full.values())).columns, "window"]
    oos = pd.concat(oos_parts, ignore_index=True) if oos_parts else pd.DataFrame(columns=cols)
    is_tr = pd.concat(is_parts, ignore_index=True) if is_parts else pd.DataFrame(columns=cols)
    variant_oos = {k: in_windows(led, windows) for k, led in full.items()}
    if trials is not None:
        res = {}
        for k, rid in run_ids.items():
            v = variant_oos[k]
            res[rid] = {"oos_n": len(v), "oos_mean_r": float(v["r"].mean()) if len(v) else None,
                        "selected_in": [lbl for lbl, s in selections.items() if s == k]}
        trials.finish(res)
    return WFResult(windows, selections, train_scores, oos, is_tr, variant_oos, full, params, run_ids, loader.log)


def summary_frame(res: WFResult) -> pd.DataFrame:
    rows = []
    for w in res.windows:
        lbl = w.label()
        o = res.oos[res.oos["window"] == lbl]
        rows.append({"test_window": lbl, "selected": res.selections[lbl], "oos_n": len(o),
                     "oos_mean_r": float(o["r"].mean()) if len(o) else np.nan})
    return pd.DataFrame(rows)
