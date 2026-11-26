"""Statistics for the R2 verdict (T§5.4-§5.6, G18).

TODO(merge): Sharpe / drawdown definitions move to deltabot.portfolio.metrics (08) before the final R2 run.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from deltabot.research.screen import H, CostModel, S1Params, SymbolData, screen
from deltabot.research.synth import agg_4h, gbm, planted

DAY = 86400
RISK_FRAC = 0.0075


# --------------------------------------------------------------------------- basic


def t_stat(x: np.ndarray) -> float:
    x = np.asarray(x, float)
    if len(x) < 2 or np.std(x, ddof=1) == 0:
        return float("nan")
    return float(np.mean(x) / (np.std(x, ddof=1) / math.sqrt(len(x))))


def bootstrap_mean(x: np.ndarray, *, n_boot: int = 10_000, seed: int = 0, ci: float = 0.90) -> dict[str, float]:
    x = np.asarray(x, float)
    if len(x) == 0:
        return {"lo": float("nan"), "hi": float("nan"), "p_le_0": float("nan")}
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), (n_boot, len(x)))].mean(axis=1)
    a = (1 - ci) / 2
    return {"lo": float(np.quantile(means, a)), "hi": float(np.quantile(means, 1 - a)),
            "p_le_0": float(np.mean(means <= 0))}


def daily_returns(trades: pd.DataFrame, start_s: int, end_s: int, risk_frac: float = RISK_FRAC) -> pd.Series:
    """Fixed-fractional return booked on the exit day (risk_frac * R); zero on days without exits."""
    days = np.arange(start_s // DAY, (end_s - 1) // DAY + 1)
    s = pd.Series(0.0, index=days)
    if len(trades):
        d = (trades["exit_time"].to_numpy("int64") // DAY)
        g = pd.Series(risk_frac * trades["r"].to_numpy(float), index=d).groupby(level=0).sum()
        g = g[(g.index >= days[0]) & (g.index <= days[-1])]
        s.loc[g.index] += g.to_numpy()
    return s


def sharpe_annual(daily: pd.Series) -> float:
    x = np.asarray(daily, float)
    if len(x) < 2 or np.std(x, ddof=1) == 0:
        return float("nan")
    return float(np.mean(x) / np.std(x, ddof=1) * math.sqrt(365))


def max_drawdown(trades: pd.DataFrame, risk_frac: float = RISK_FRAC) -> float:
    if not len(trades):
        return 0.0
    r = trades.sort_values("exit_time", kind="mergesort")["r"].to_numpy(float)
    eq = np.cumprod(1 + risk_frac * r)
    peak = np.maximum.accumulate(np.r_[1.0, eq])[1:]
    return float(np.max(1 - eq / peak))


# --------------------------------------------------------------------------- multiple testing


def deflated_sharpe(returns: np.ndarray, *, n_trials: int, trial_srs: np.ndarray | None = None,
                    sr_var: float | None = None) -> dict[str, Any]:
    """Deflated Sharpe Ratio (Bailey & Lopez de Prado 2014) on per-period (non-annualised) returns.

    The expected max SR under the null of N trials uses the variance of the trials' SRs (`trial_srs`), or the
    analytic per-period null variance 1/T when it is not available.
    """
    x = np.asarray(returns, float)
    n = len(x)
    if n < 3 or np.std(x, ddof=1) == 0:
        return {"dsr": float("nan"), "sr": float("nan"), "sr0": float("nan"), "n_trials": int(n_trials), "T": n}
    sr = float(np.mean(x) / np.std(x, ddof=1))
    skew = float(sps.skew(x))
    kurt = float(sps.kurtosis(x, fisher=False))
    if sr_var is None:
        if trial_srs is not None and len(trial_srs) > 1:
            sr_var = float(np.var(np.asarray(trial_srs, float), ddof=1))
        else:
            sr_var = 1.0 / n
    g = 0.5772156649015329
    if n_trials > 1:
        z1 = sps.norm.ppf(1 - 1.0 / n_trials)
        z2 = sps.norm.ppf(1 - 1.0 / (n_trials * math.e))
        sr0 = math.sqrt(sr_var) * ((1 - g) * z1 + g * z2)
    else:
        sr0 = 0.0
    denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr * sr))
    dsr = float(sps.norm.cdf((sr - sr0) * math.sqrt(n - 1) / denom))
    return {"dsr": dsr, "sr": sr, "sr0": float(sr0), "n_trials": int(n_trials), "T": n, "skew": skew,
            "kurtosis": kurt, "sr_var": float(sr_var)}


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = np.argsort(pvals)
    adj = np.empty(m)
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (m - rank) * pvals[i]))
        adj[i] = run
    return adj.tolist()


def bonferroni(pvals: list[float]) -> list[float]:
    return [min(1.0, p * len(pvals)) for p in pvals]


def one_sided_p(t: float, n: int) -> float:
    if not np.isfinite(t) or n < 2:
        return float("nan")
    return float(sps.t.sf(t, n - 1))


def pbo_cscv(m: np.ndarray, n_partitions: int = 16) -> dict[str, Any]:
    """Probability of backtest overfitting via CSCV. `m`: T x N matrix (rows: time, cols: variants)."""
    m = np.asarray(m, float)
    t, n = m.shape
    s = n_partitions
    rows = t - t % s
    blocks = np.array_split(m[:rows], s)
    bsum = np.array([b.sum(axis=0) for b in blocks])
    bsq = np.array([(b * b).sum(axis=0) for b in blocks])
    bn = np.array([len(b) for b in blocks], float)
    logits = []
    for combo in itertools.combinations(range(s), s // 2):
        is_mask = np.zeros(s, bool)
        is_mask[list(combo)] = True

        def perf(mask: np.ndarray) -> np.ndarray:
            k = bn[mask].sum()
            mu = bsum[mask].sum(axis=0) / k
            var = bsq[mask].sum(axis=0) / k - mu * mu
            return mu / np.sqrt(np.maximum(var, 1e-18))

        p_is, p_oos = perf(is_mask), perf(~is_mask)
        best = int(np.argmax(p_is))
        rank = 1 + int(np.sum(p_oos < p_oos[best])) + 0.5 * (int(np.sum(p_oos == p_oos[best])) - 1)
        w = rank / (n + 1)
        logits.append(math.log(w / (1 - w)))
    lg = np.asarray(logits)
    return {"pbo": float(np.mean(lg <= 0)), "n_partitions": s, "n_combinations": len(lg), "n_variants": n,
            "median_logit": float(np.median(lg))}


# --------------------------------------------------------------------------- shuffled time


def block_shuffle(d: SymbolData, seed: int, min_block: int = 24, max_block: int = 168) -> SymbolData:
    """Shuffled-time series: 1h bars re-assembled from random blocks (24-168 h) of bar-relative log moves."""
    rng = np.random.default_rng(seed)
    b = d.bars1h.reset_index(drop=True)
    c = b["close"].to_numpy(float)
    pc = np.r_[b["open"].to_numpy(float)[0], c[:-1]]
    rel = np.log(np.column_stack([b[k].to_numpy(float) for k in ("open", "high", "low", "close")]) / pc[:, None])
    fu = d.funding.drop_duplicates("time").set_index("time")["close"]
    frate = fu.reindex(b["time"].to_numpy()).ffill().fillna(0.0).to_numpy(float)
    n = len(b)
    idx: list[int] = []
    while len(idx) < n:
        L = int(rng.integers(min_block, max_block + 1))
        s0 = int(rng.integers(0, max(1, n - L)))
        idx.extend(range(s0, min(n, s0 + L)))
    ix = np.asarray(idx[:n])
    r = rel[ix]
    close = c[0] * np.exp(np.cumsum(r[:, 3]))
    prev = np.r_[c[0], close[:-1]]
    o, hi, lo = prev * np.exp(r[:, 0]), prev * np.exp(r[:, 1]), prev * np.exp(r[:, 2])
    t = b["time"].to_numpy("int64")
    nb = pd.DataFrame({"time": t, "open": o, "high": np.maximum.reduce([hi, o, close]),
                       "low": np.minimum.reduce([lo, o, close]), "close": close})
    return SymbolData(d.symbol, nb, agg_4h(nb), pd.DataFrame({"time": t, "close": frate[ix]}), None, None)


def shuffled_pvalue(data: list[SymbolData], params: S1Params, *, n: int = 200, seed: int = 0,
                    costs: CostModel | None = None) -> dict[str, Any]:
    real = screen(data, params, costs)
    real_mean = float(real["r"].mean()) if len(real) else float("nan")
    dist = []
    for i in range(n):
        sh = [block_shuffle(d, seed * 100_003 + i * 7 + k) for k, d in enumerate(data)]
        led = screen(sh, params, costs)
        dist.append(float(led["r"].mean()) if len(led) else 0.0)
    a = np.asarray(dist)
    return {"real_mean_r": real_mean, "real_n": len(real), "shuffled_mean": float(a.mean()),
            "shuffled_median": float(np.median(a)), "shuffled_sd": float(a.std(ddof=1)), "n": n,
            "p_value": float((1 + np.sum(a >= real_mean)) / (1 + n)), "share_positive": float(np.mean(a > 0))}


# --------------------------------------------------------------------------- pipeline validation (G18)

# volatility and length matched to the in-sample production MARK 1h series (R1)
MATCH = {"BTCUSD": {"sigma": 0.005145, "n": 21349, "p0": 41355.7},
         "ETHUSD": {"sigma": 0.007246, "n": 20174, "p0": 2325.54}}
HOLDOUT_CUTOFF = 1_779_753_600  # 2026-05-26 00:00 UTC (R1 seal)
PLANTED_STRENGTH = 0.09  # calibrated (seeds 5000+, 30 paths): pipeline OOS t ~ 3.0 at n ~ 225 trades


def _pipeline_t(make: Callable[[str, int], SymbolData], seed: int) -> dict[str, float]:
    from deltabot.research.walkforward import run_walkforward

    data = []
    for k, sym in enumerate(("BTCUSD", "ETHUSD")):
        d = make(sym, seed * 2 + k)
        shift = HOLDOUT_CUTOFF - (int(d.bars1h["time"].iloc[-1]) + H)  # every path ends at the holdout cutoff
        b1 = d.bars1h.assign(time=d.bars1h["time"] + shift)  # ETH starts later, both end together
        data.append(SymbolData(sym, b1, d.bars4h.assign(time=d.bars4h["time"] + shift),
                               d.funding.assign(time=d.funding["time"] + shift), None, None))
    res = run_walkforward(data, spec_hash="0" * 64, dataset_hash="0" * 64, trials=None, mode="fast")
    r = res.oos["r"].to_numpy(float)
    return {"t": t_stat(r), "n": len(r), "mean_r": float(r.mean()) if len(r) else float("nan")}


def pipeline_fpr(n_paths: int = 200, seed: int = 0) -> dict[str, Any]:
    def make(sym: str, s: int) -> SymbolData:
        m = MATCH[sym]
        return gbm(int(m["n"]), m["sigma"], 1_000_000 * (seed + 1) + s, p0=m["p0"], symbol=sym)

    ts = [_pipeline_t(make, i) for i in range(n_paths)]
    hits = sum(1 for x in ts if np.isfinite(x["t"]) and x["t"] >= 2.0)
    return {"n_paths": n_paths, "false_positives": hits, "fpr": hits / n_paths,
            "mean_t": float(np.nanmean([x["t"] for x in ts])), "mean_oos_n": float(np.mean([x["n"] for x in ts]))}


def pipeline_power(n_paths: int = 200, seed: int = 0, strength: float = PLANTED_STRENGTH) -> dict[str, Any]:
    def make(sym: str, s: int) -> SymbolData:
        m = MATCH[sym]
        return planted(int(m["n"]), m["sigma"], 2_000_000 * (seed + 1) + s, strength=strength, p0=m["p0"],
                       symbol=sym)

    ts = [_pipeline_t(make, i) for i in range(n_paths)]
    hits = sum(1 for x in ts if np.isfinite(x["t"]) and x["t"] >= 2.0)
    return {"n_paths": n_paths, "detected": hits, "power": hits / n_paths, "strength": strength,
            "mean_t": float(np.nanmean([x["t"] for x in ts])), "mean_oos_n": float(np.mean([x["n"] for x in ts]))}
