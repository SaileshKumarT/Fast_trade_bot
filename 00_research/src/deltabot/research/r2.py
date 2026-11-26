"""Preliminary R2: walk-forward on in-sample (non-holdout) data, statistics, reports/R2_preliminary.{md,json}.

The holdout stays sealed. Local metric helpers are used (TODO(merge): 02 fees/contracts, 08 metrics); the
final R2_verdict.md must be re-run on the shared definitions and after 16 parity.

CLI: python -m deltabot.research.r2   (refuses on a dirty git tree; appends to trials.jsonl and commits it)
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from deltabot.research import stats as S
from deltabot.research.config import load_research_config
from deltabot.research.manifest import DatasetManifest, HoldoutSeal, combined_hash, frame_sha256, verify_seal
from deltabot.research.screen import CostModel, S1Params, load_symbol
from deltabot.research.spec import recorded_hash, spec_hash
from deltabot.research.trials import Git, TrialLog
from deltabot.research.walkforward import GRID, BASELINE, WFResult, run_walkforward, variant_key

SYMBOLS = ("BTCUSD", "ETHUSD")
INPUTS = [("MARK_{s}_1h", "MARK:{s}", "1h"), ("MARK_{s}_4h", "MARK:{s}", "4h"), ("FUNDING_{s}_1h", "FUNDING:{s}", "1h")]


def _iso(s: int) -> str:
    return dt.datetime.fromtimestamp(int(s), dt.UTC).strftime("%Y-%m-%d %H:%M")


def dataset_provenance(manifests_dir: Path, data_dir: Path) -> tuple[str, dict[str, str]]:
    from deltabot.research.download import read_series

    hashes: dict[str, str] = {}
    for sym in SYMBOLS:
        for fname, _series, _res in INPUTS:
            name = fname.format(s=sym)
            m = DatasetManifest.from_json((manifests_dir / "prod" / f"{name}.json").read_text(encoding="utf-8"))
            got = frame_sha256(read_series(data_dir / "prod" / f"{name}.parquet"))
            if got != m.sha256:
                raise SystemExit(f"{name}: data does not match its manifest hash")
            hashes[name] = m.sha256
    return combined_hash(list(hashes.values())), hashes


def neighbours(key: tuple[Any, ...]) -> list[tuple[Any, ...]]:
    ks = sorted(GRID)
    out = []
    for i, k in enumerate(ks):
        vals = GRID[k]
        j = vals.index(key[i])
        for dj in (-1, 1):
            if 0 <= j + dj < len(vals):
                nk = list(key)
                nk[i] = vals[j + dj]
                out.append(tuple(nk))
    return out


def metrics(res: WFResult, *, n_trials: int, data: list[Any]) -> dict[str, Any]:
    oos = res.oos
    r = oos["r"].to_numpy(float)
    w0, w1 = res.windows[0], res.windows[-1]
    t = S.t_stat(r)
    daily_oos = S.daily_returns(oos, w0.test_start, w1.test_end)
    is_sharpes = []
    for w in res.windows:
        tr = res.is_trades[res.is_trades["window"] == w.label()]
        is_sharpes.append(S.sharpe_annual(S.daily_returns(tr, w.train_start, w.train_end)))
    trial_srs = []
    for k, v in res.variant_oos.items():
        x = v["r"].to_numpy(float)
        if len(x) > 2 and np.std(x, ddof=1) > 0:
            trial_srs.append(float(np.mean(x) / np.std(x, ddof=1)))
    dsr = S.deflated_sharpe(r, n_trials=n_trials, trial_srs=np.asarray(trial_srs))
    modal = Counter(res.selections.values()).most_common(1)[0][0]
    nb = neighbours(modal)
    nb_pos = {str(k): float(res.variant_oos[k]["r"].mean()) for k in nb}
    per_q = {lbl: float(g["r"].mean()) for lbl, g in oos.groupby("window")}
    span0 = res.windows[0].train_start
    m = np.column_stack([S.daily_returns(res.variant_full[k][res.variant_full[k]["entry_time"] >= span0], span0,
                                         w1.test_end).to_numpy() for k in sorted(res.variant_full)])
    pbo = S.pbo_cscv(m, 16)
    p_vals = [S.one_sided_p(S.t_stat(res.variant_oos[k]["r"].to_numpy(float)), len(res.variant_oos[k]))
              for k in sorted(res.variant_oos)]
    per_sym = {s: {"n": int((oos["symbol"] == s).sum()),
                   "mean_r": float(oos.loc[oos["symbol"] == s, "r"].mean()) if (oos["symbol"] == s).any() else None,
                   "t": S.t_stat(oos.loc[oos["symbol"] == s, "r"].to_numpy(float))} for s in SYMBOLS}
    is_sh = float(np.nanmean(is_sharpes)) if any(np.isfinite(is_sharpes)) else float("nan")
    oos_sh = S.sharpe_annual(daily_oos)
    return {
        "oos_n": len(r), "oos_mean_r": float(r.mean()) if len(r) else None, "oos_t": t,
        "oos_p_one_sided": S.one_sided_p(t, len(r)), "bootstrap_mean_r_90ci": S.bootstrap_mean(r, seed=7),
        "oos_sharpe_annual": oos_sh, "is_sharpe_annual_mean": is_sh, "is_sharpe_by_window": is_sharpes,
        "oos_over_is_sharpe": (oos_sh / is_sh) if is_sh and np.isfinite(is_sh) and is_sh > 0 else None,
        "max_drawdown_at_0p75pct": S.max_drawdown(oos), "per_symbol": per_sym, "per_quarter_mean_r": per_q,
        "share_quarters_positive": float(np.mean([v > 0 for v in per_q.values()])) if per_q else None,
        "modal_selection": list(modal), "neighbours_oos_mean_r": nb_pos,
        "share_neighbours_positive": float(np.mean([v > 0 for v in nb_pos.values()])) if nb_pos else None,
        "dsr": dsr, "pbo": pbo,
        "variant_oos": {str(k): {"n": len(v), "mean_r": float(v["r"].mean()) if len(v) else None,
                                 "t": S.t_stat(v["r"].to_numpy(float))} for k, v in sorted(res.variant_oos.items())},
        "holm_adjusted_p_variants": dict(zip([str(k) for k in sorted(res.variant_oos)], S.holm(p_vals), strict=True)),
        "bonferroni_adjusted_p_variants": dict(zip([str(k) for k in sorted(res.variant_oos)],
                                                   S.bonferroni(p_vals), strict=True)),
        "selections": {k: list(v) for k, v in res.selections.items()},
        "counters": {k: int(res.variant_full[modal].attrs.get(k, 0)) for k in
                     ("signals", "misses", "skips_zero_size", "funding_guard", "skips_cost_hurdle")},
        "windows": [{"label": w.label(), "train": [_iso(w.train_start), _iso(w.train_end)],
                     "test": [_iso(w.test_start), _iso(w.test_end)]} for w in res.windows],
    }


def verdict(m: dict[str, Any], m15: dict[str, Any], stat: dict[str, Any]) -> tuple[str, list[str]]:
    notes = []
    fpr = stat.get("pipeline_fpr", {}).get("fpr")
    pw = stat.get("pipeline_power", {}).get("power")
    if fpr is None or pw is None:
        return "inadmissible", ["pipeline FPR/power tests have not run"]
    if fpr > 0.08 or pw < 0.80:
        return "inadmissible", [f"pipeline FPR {fpr:.3f} / power {pw:.3f} outside G18"]
    if m["oos_n"] < 100:
        return "insufficient data", [f"only {m['oos_n']} OOS trades (< 100)"]
    t = m["oos_t"]
    mean = m["oos_mean_r"] or 0.0
    must = {
        "expectancy > 0 with t >= 2.0 on >= 100 OOS trades": mean > 0 and t >= 2.0,
        "OOS Sharpe >= 0.5": (m["oos_sharpe_annual"] or -9) >= 0.5,
        "OOS Sharpe >= 50% of IS Sharpe": (m["oos_over_is_sharpe"] or -9) >= 0.5,
        "max drawdown <= 20% at 0.75% risk": m["max_drawdown_at_0p75pct"] <= 0.20,
        ">= 70% of grid neighbours OOS mean R > 0": (m["share_neighbours_positive"] or 0) >= 0.70,
    }
    for k, ok in must.items():
        notes.append(f"{'PASS' if ok else 'FAIL'}: {k}")
    notes.append("NOT RUN: holdout expectancy > 0 (holdout sealed until the final R2)")
    should = {
        "PBO <= 0.5": m["pbo"]["pbo"] <= 0.5,
        "OOS > 0 in >= 60% of quarters": (m["share_quarters_positive"] or 0) >= 0.6,
        "expectancy > 0 at 1.5x costs": (m15["oos_mean_r"] or -1) > 0,
        "same sign BTC and ETH": all((v["mean_r"] or 0) > 0 for v in m["per_symbol"].values())
        or all((v["mean_r"] or 0) < 0 for v in m["per_symbol"].values()),
    }
    for k, ok in should.items():
        notes.append(f"SHOULD {'PASS' if ok else 'FAIL'}: {k}")
    return ("pass (preliminary)" if all(must.values()) else "fail"), notes


def main(argv: list[str] | None = None) -> int:
    cfg = load_research_config()
    step = cfg.step_dir
    sh = spec_hash()
    if sh != recorded_hash():
        raise SystemExit("S1_SPEC.md hash differs from reports/R3.json")
    verify_seal(HoldoutSeal.load(cfg.manifests_dir / "holdout_seal.json", cfg.data_dir))  # untouched, unread
    ds_hash, ds_parts = dataset_provenance(cfg.manifests_dir, cfg.data_dir)
    data = [load_symbol(cfg.data_dir, s) for s in SYMBOLS]
    git = Git(cfg.repo_root)
    head = git.head_sha()
    log = TrialLog(step / "trials.jsonl", git=git)
    res = run_walkforward(data, spec_hash=sh, dataset_hash=ds_hash, trials=log, mode="strict", tag="wf_costs_1.0")
    res15 = run_walkforward(data, spec_hash=sh, dataset_hash=ds_hash, trials=log, mode="strict",
                            costs=CostModel(mult=1.5), tag="wf_costs_1.5")
    n_trials = log.trial_count()
    m = metrics(res, n_trials=n_trials, data=data)
    m15 = metrics(res15, n_trials=n_trials, data=data)
    modal = tuple(m["modal_selection"])
    shuffled = S.shuffled_pvalue(data, res.params[modal], n=200, seed=11)
    stat_path = cfg.reports_dir / "stat_tests.json"
    stat = json.loads(stat_path.read_text(encoding="utf-8")) if stat_path.exists() else {}
    v, notes = verdict(m, m15, stat)
    out = {
        "artifact": "R2_preliminary", "generated_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "verdict": v, "notes": notes, "final": False,
        "provenance": {"spec_hash": sh, "spec_version": "1.0.0", "dataset_hash": ds_hash, "datasets": ds_parts,
                       "git_sha_at_start": head, "trials_log": "00_research/trials.jsonl", "n_trials": n_trials,
                       "trial_rows_started": sum(1 for r in log.rows() if r["kind"] == "started"),
                       "orphans": log.orphans(), "source": "production public candles (MARK:/FUNDING:)",
                       "holdout": "sealed, not opened"},
        "costs_1.0": m, "costs_1.5": {k: m15[k] for k in ("oos_n", "oos_mean_r", "oos_t", "oos_sharpe_annual")},
        "shuffled_time": shuffled, "pipeline_validation": stat,
        "params_modal": res.params[modal].to_dict(),
    }
    (cfg.reports_dir / "R2_preliminary.json").write_text(json.dumps(out, indent=2, sort_keys=True, default=str) + "\n",
                                                         encoding="utf-8", newline="\n")
    res.oos.to_csv(cfg.reports_dir / "R2_oos_trades.csv", index=False, lineterminator="\n")
    print(json.dumps({"verdict": v, "notes": notes, "oos_n": m["oos_n"], "mean_r": m["oos_mean_r"], "t": m["oos_t"]},
                     indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
