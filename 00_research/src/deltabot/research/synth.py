"""Synthetic price paths for pipeline validation (G18) and the look-ahead suite. Never used as evidence."""

from __future__ import annotations

import numpy as np
import pandas as pd

from deltabot.research.screen import H, H4, SymbolData

T0 = 1_704_067_200  # 2024-01-01 00:00 UTC (a 4h and 8h boundary)


def bars_from_logret(r: np.ndarray, *, p0: float, seed: int, t0: int = T0, wick: float | None = None) -> pd.DataFrame:
    """1h OHLC bars from close-to-close log returns; wicks are random but respect low <= min(o,c) <= max(o,c) <= high."""
    rng = np.random.default_rng(seed + 7919)
    c = p0 * np.exp(np.cumsum(r))
    o = np.r_[p0, c[:-1]]
    w = float(np.std(r)) if wick is None else wick
    up = np.abs(rng.normal(0, 0.6 * w, len(r)))
    dn = np.abs(rng.normal(0, 0.6 * w, len(r)))
    hi = np.maximum(o, c) * np.exp(up)
    lo = np.minimum(o, c) * np.exp(-dn)
    return pd.DataFrame({"time": t0 + H * np.arange(len(r), dtype="int64"), "open": o, "high": hi, "low": lo,
                         "close": c})


def agg_4h(b1: pd.DataFrame) -> pd.DataFrame:
    """Complete 4h bars from 1h bars, labelled by their OPEN time (left label, left closed)."""
    g = (b1["time"].to_numpy("int64") // H4) * H4
    a = b1.assign(_g=g).groupby("_g").agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                         close=("close", "last"), n=("close", "size"))
    a = a[a["n"] == 4].drop(columns="n").reset_index(names="time")
    a["time"] = a["time"].astype("int64")
    return a


def make_symbol(b1: pd.DataFrame, symbol: str = "BTCUSD", funding_rate: float = 0.01) -> SymbolData:
    fu = pd.DataFrame({"time": b1["time"].to_numpy("int64"), "close": float(funding_rate)})
    return SymbolData(symbol, b1.reset_index(drop=True), agg_4h(b1), fu, None, None)


def gbm(n: int, sigma: float, seed: int, *, p0: float = 50_000.0, symbol: str = "BTCUSD",
        funding_rate: float = 0.01) -> SymbolData:
    """Zero-drift (martingale in log price up to the -sigma^2/2 term) random walk."""
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0, sigma, n)
    return make_symbol(bars_from_logret(r, p0=p0, seed=seed), symbol, funding_rate)


def planted(n: int, sigma: float, seed: int, *, strength: float, phi: float = 0.998, p0: float = 50_000.0,
            symbol: str = "BTCUSD", funding_rate: float = 0.01) -> SymbolData:
    """Random walk plus a persistent AR(1) drift (trend continuation) that a breakout system can harvest.

    drift_t = phi * drift_{t-1} + eta_t, with stationary sd(drift) = strength * sigma.
    """
    rng = np.random.default_rng(seed)
    eta_sd = strength * sigma * np.sqrt(1 - phi * phi)
    eta = rng.normal(0.0, eta_sd, n)
    drift = np.empty(n)
    d = rng.normal(0.0, strength * sigma)
    for i in range(n):
        d = phi * d + eta[i]
        drift[i] = d
    r = drift + rng.normal(0.0, sigma, n)
    return make_symbol(bars_from_logret(r, p0=p0, seed=seed), symbol, funding_rate)
