"""Vectorised S1 screen (independent of deltabot.strategy; never share signal code with 14).

Rule ids refer to `00_research/S1_SPEC.md`. Signals are vectorised (pandas/numpy); only the position
bookkeeping is a forward loop over bars (it carries state: stop, trail, pending exit).

Costs (S1-R40..R46): taker 0.059%/side, 2 bp slippage per taker fill, gap stops at open -/+ 0.1%, funding on the
paying side only (never credited), integer contracts (floor), demo contract specs.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# demo contract specs (§22) — TODO(merge): deltabot.domain contract specs
CONTRACTS: dict[str, dict[str, float]] = {
    "BTCUSD": {"cv": 0.001, "tick": 0.1},
    "ETHUSD": {"cv": 0.01, "tick": 0.05},
}
H = 3600
H4 = 4 * H

LEDGER_COLUMNS = [
    "symbol", "side", "decision_time", "entry_time", "entry_price", "exit_time", "exit_price", "exit_kind",
    "contracts", "stop0", "atr", "gross", "fees", "funding", "net", "risk_usd", "r",
]


# --------------------------------------------------------------------------- costs


@dataclass(frozen=True)
class CostModel:
    """Pessimistic taker cost model. `mult` scales every cost (1.5x cost sensitivity report)."""

    taker_fee: float = 0.00059  # 0.05% + 18% GST (§10.3)
    slippage: float = 0.0002  # 2 bp per taker fill
    gap_extra: float = 0.001  # gap stop: open -/+ 0.1%
    mult: float = 1.0

    @property
    def fee(self) -> float:
        return self.taker_fee * self.mult

    @property
    def slip(self) -> float:
        return self.slippage * self.mult

    @property
    def gap(self) -> float:
        return self.gap_extra * self.mult


@dataclass(frozen=True)
class TradeCost:
    entry_price: float
    exit_price: float
    gross: float
    fees: float
    funding: float
    net: float


def entry_fill(open_px: float, side: int, costs: CostModel) -> float:
    """S1-R30: next bar open + 2 bp in the trade direction."""
    return open_px * (1.0 + side * costs.slip)


def signal_exit_fill(px: float, side: int, costs: CostModel) -> float:
    return px * (1.0 - side * costs.slip)


def is_gap(stop: float, bar_open: float, side: int) -> bool:
    """The bar opened beyond the stop (strictly)."""
    return (side == 1 and bar_open < stop) or (side == -1 and bar_open > stop)


def stop_fill(stop: float, bar_open: float, side: int, costs: CostModel) -> float:
    """S1-R33: gap stop fills at the (worse) open -/+ 0.1%; otherwise at the stop with 2 bp slippage."""
    if is_gap(stop, bar_open, side):
        return bar_open * (1.0 - side * costs.gap)
    return stop * (1.0 - side * costs.slip)


def funding_cost(side: int, contracts: int, contract_value: float, events: list[tuple[float, float]]) -> float:
    """S1-R44: events are (rate in % per interval, price). Positive rate: longs pay. Only paying is charged."""
    total = 0.0
    for rate, px in events:
        paid = side * rate / 100.0
        if paid > 0:
            total += paid * contracts * contract_value * px
    return total


def price_trade(*, side: int, contracts: int, contract_value: float, entry_open: float, exit_kind: str,
                exit_px: float, exit_bar_open: float | None, funding: list[tuple[float, float]],
                costs: CostModel) -> TradeCost:
    entry = entry_fill(entry_open, side, costs)
    if exit_kind == "stop":
        if exit_bar_open is None:
            raise ValueError("stop exit needs the bar open")
        exit_ = stop_fill(exit_px, exit_bar_open, side, costs)
    else:
        exit_ = signal_exit_fill(exit_px, side, costs)
    qty = contracts * contract_value
    gross = side * qty * (exit_ - entry)
    fees = costs.fee * qty * (entry + exit_)
    fund = funding_cost(side, contracts, contract_value, funding)
    return TradeCost(entry, exit_, gross, fees, fund, gross - fees - fund)


# --------------------------------------------------------------------------- params / data


@dataclass(frozen=True)
class S1Params:
    donchian_n: int = 48  # S1-R10 (grid {24, 48, 96})
    trail_k: float = 3.0  # S1-R21 (grid {2.5, 3.0, 3.5})
    stop_k: float = 2.5  # S1-R20
    cap_k: float = 0.25  # S1-R31
    atr_n: int = 14  # S1-R12
    ema_n: int = 50  # S1-R11
    pct_window: int = 1440  # S1-R13: 60 days of 1h bars
    pct_lo: float = 0.10
    pct_hi: float = 0.90
    max_hold_s: int = 10 * 86400  # S1-R24
    risk_frac: float = 0.0075  # sizing at 0.75% risk
    equity: float = 10_000.0  # fixed research equity (non-compounding sizing)
    funding_interval_s: int = 28800
    funding_guard_s: int = 600  # S1-R35
    max_cost_r: float = 0.5  # S1-R40: skip if round-trip taker cost > 0.5 R

    def grid_key(self) -> dict[str, Any]:
        return {"donchian_n": self.donchian_n, "trail_k": self.trail_k}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SymbolData:
    symbol: str  # traded symbol, e.g. "BTCUSD"
    bars1h: pd.DataFrame  # time, open, high, low, close (signal series, MARK:)
    bars4h: pd.DataFrame
    funding: pd.DataFrame  # time, close (= rate in % per interval)
    flags1h: np.ndarray | None = None  # bool per 1h row: no entry decision on it
    flags4h: np.ndarray | None = None
    cv: float = 0.0
    tick: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        spec = CONTRACTS.get(self.symbol, {})
        if not self.cv:
            self.cv = spec.get("cv", 0.0)
        if not self.tick:
            self.tick = spec.get("tick", 0.0)
        if self.cv <= 0 or self.tick <= 0:
            raise ValueError(f"no contract spec for {self.symbol}")

    def truncate(self, end_s: int) -> SymbolData:
        """Only bars that CLOSED at or before end_s (1h: t+1h <= end; 4h: t+4h <= end)."""
        b1 = self.bars1h["time"].to_numpy() + H <= end_s
        b4 = self.bars4h["time"].to_numpy() + H4 <= end_s
        fu = self.funding["time"].to_numpy() + H <= end_s
        return replace(
            self, bars1h=self.bars1h[b1].reset_index(drop=True), bars4h=self.bars4h[b4].reset_index(drop=True),
            funding=self.funding[fu].reset_index(drop=True),
            flags1h=None if self.flags1h is None else self.flags1h[b1],
            flags4h=None if self.flags4h is None else self.flags4h[b4],
        )


def load_symbol(data_dir: Path, symbol: str, source: str = "prod") -> SymbolData:
    """In-sample files only (holdout files live under data/<source>/holdout and are never read here)."""
    from deltabot.research.download import read_series
    from deltabot.research.qa import qa_report

    base = Path(data_dir) / source
    b1 = read_series(base / f"MARK_{symbol}_1h.parquet")
    b4 = read_series(base / f"MARK_{symbol}_4h.parquet")
    fu = read_series(base / f"FUNDING_{symbol}_1h.parquet")
    f1 = qa_report(b1, H).any_flag.to_numpy()
    f4 = qa_report(b4, H4).any_flag.to_numpy()
    return SymbolData(symbol, b1, b4, fu, f1, f4)


# --------------------------------------------------------------------------- indicators (causal only)


def wilder_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int) -> np.ndarray:
    """S1-R12: TR (first bar: high-low); ATR seeded with the SMA of the first n TRs, then Wilder smoothing."""
    m = len(close)
    tr = np.empty(m)
    if m == 0:
        return tr
    tr[0] = high[0] - low[0]
    pc = close[:-1]
    tr[1:] = np.maximum.reduce([high[1:] - low[1:], np.abs(high[1:] - pc), np.abs(low[1:] - pc)])
    atr = np.full(m, np.nan)
    if m < n:
        return atr
    a = float(np.mean(tr[:n]))
    atr[n - 1] = a
    for i in range(n, m):
        a = (a * (n - 1) + tr[i]) / n
        atr[i] = a
    return atr


def ema_sma_seeded(x: np.ndarray, n: int) -> np.ndarray:
    """S1-R11: EMA seeded with the SMA of the first n values, alpha = 2/(n+1)."""
    m = len(x)
    out = np.full(m, np.nan)
    if m < n:
        return out
    alpha = 2.0 / (n + 1)
    e = float(np.mean(x[:n]))
    out[n - 1] = e
    for i in range(n, m):
        e = alpha * x[i] + (1 - alpha) * e
        out[i] = e
    return out


def to_ticks(px: np.ndarray, tick: float) -> np.ndarray:
    """S1-R14: prices compared as integer tick counts (round half to even)."""
    with np.errstate(invalid="ignore"):
        return np.round(px / tick)


def regime_4h(bars4h: pd.DataFrame, flags4h: np.ndarray | None, ema_n: int) -> pd.DataFrame:
    """Per 4h bar: available_at = open + 4h (its close), regime = sign(close - EMA) (0 on tie / warm-up / flag)."""
    c = bars4h["close"].to_numpy(float)
    ema = ema_sma_seeded(c, ema_n)
    with np.errstate(invalid="ignore"):
        reg = np.where(np.isnan(ema), 0, np.sign(c - ema)).astype(int)
    if flags4h is not None:
        reg = np.where(flags4h, 0, reg)
    return pd.DataFrame({"available_at": bars4h["time"].to_numpy("int64") + H4, "regime": reg, "ema4h": ema,
                         "close4h": c, "time4h": bars4h["time"].to_numpy("int64")})


def align_4h_to_decisions(decision_times: np.ndarray, reg: pd.DataFrame) -> pd.DataFrame:
    """S1-R11/R03: for decision time d use the latest 4h bar with close <= d (backward as-of on close time)."""
    left = pd.DataFrame({"d": np.asarray(decision_times, dtype="int64")})
    left["_i"] = np.arange(len(left))
    right = reg.sort_values("available_at")
    m = pd.merge_asof(left.sort_values("d"), right, left_on="d", right_on="available_at", direction="backward")
    m = m.sort_values("_i").reset_index(drop=True)
    m["regime"] = m["regime"].fillna(0).astype(int)
    return m


def compute_signals(d: SymbolData, p: S1Params) -> pd.DataFrame:
    """Vectorised, causal signal frame: one row per 1h bar; decisions are at the bar CLOSE (time + 1h)."""
    b = d.bars1h
    t = b["time"].to_numpy("int64")
    o = b["open"].to_numpy(float)
    h = b["high"].to_numpy(float)
    lo = b["low"].to_numpy(float)
    c = b["close"].to_numpy(float)
    atr = wilder_atr(h, lo, c, p.atr_n)
    hs, ls = pd.Series(h), pd.Series(lo)
    n2 = max(1, p.donchian_n // 2)
    upper = hs.rolling(p.donchian_n).max().shift(1).to_numpy()  # S1-R10: prior N bars, current excluded
    lower = ls.rolling(p.donchian_n).min().shift(1).to_numpy()
    x_upper = hs.rolling(n2).max().shift(1).to_numpy()  # S1-R22 exit channel N/2
    x_lower = ls.rolling(n2).min().shift(1).to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        vol = atr / c
    prior = pd.Series(vol).shift(1).rolling(p.pct_window, min_periods=p.pct_window)
    q_lo = prior.quantile(p.pct_lo, interpolation="linear").to_numpy()
    q_hi = prior.quantile(p.pct_hi, interpolation="linear").to_numpy()
    with np.errstate(invalid="ignore"):
        vol_ok = (vol >= q_lo) & (vol <= q_hi)  # S1-R13: inclusive bounds
    dec_t = t + H
    reg = align_4h_to_decisions(dec_t, regime_4h(d.bars4h, d.flags4h, p.ema_n))
    regime = reg["regime"].to_numpy(int)
    ct, ut, lt = to_ticks(c, d.tick), to_ticks(upper, d.tick), to_ticks(lower, d.tick)
    xut, xlt = to_ticks(x_upper, d.tick), to_ticks(x_lower, d.tick)
    flags = np.zeros(len(t), bool) if d.flags1h is None else np.asarray(d.flags1h, bool)
    warm = ~(np.isnan(atr) | np.isnan(upper) | np.isnan(lower) | np.isnan(q_lo) | np.isnan(q_hi))
    clean = warm & ~flags
    with np.errstate(invalid="ignore"):
        long_sig = clean & vol_ok & (regime == 1) & (ct > ut)  # S1-R15: close == level is NOT a breakout
        short_sig = clean & vol_ok & (regime == -1) & (ct < lt)
        exit_long = (ct < xlt) | (regime == -1)  # S1-R22/R23
        exit_short = (ct > xut) | (regime == 1)
    return pd.DataFrame({
        "time": t, "decision_time": dec_t, "open": o, "high": h, "low": lo, "close": c, "atr": atr,
        "upper": upper, "lower": lower, "x_upper": x_upper, "x_lower": x_lower, "vol": vol, "q_lo": q_lo,
        "q_hi": q_hi, "vol_ok": vol_ok, "regime": regime, "regime_bar": reg["time4h"].to_numpy(),
        "flagged": flags, "clean": clean, "long_sig": long_sig, "short_sig": short_sig,
        "exit_long": exit_long, "exit_short": exit_short,
    })


# --------------------------------------------------------------------------- funding helpers


def _funding_lookup(funding: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    f = funding[["time", "close"]].dropna().drop_duplicates("time").sort_values("time")
    return f["time"].to_numpy("int64"), f["close"].to_numpy(float)


def rate_known_at(ft: np.ndarray, fr: np.ndarray, ts: int) -> float:
    """Latest funding rate whose 1h bar CLOSED at or before ts (S1-R44: ts <= decision)."""
    k = int(np.searchsorted(ft, ts - H, side="right")) - 1
    return float(fr[k]) if k >= 0 else 0.0


def funding_guard_blocks(decision_s: int, side: int, rate: float, p: S1Params) -> bool:
    """S1-R35: no entry within funding_guard_s before the next funding time if this side pays."""
    iv = p.funding_interval_s
    nxt = (decision_s // iv + 1) * iv
    return 0 < nxt - decision_s <= p.funding_guard_s and side * rate > 0


def cost_in_r(price: float, atr: float, p: S1Params, costs: CostModel) -> float:
    """S1-R40: round-trip taker cost (2 fees + 2 slippages, taker entry and taker stop exit) in R units."""
    return (2 * costs.fee + 2 * costs.slip) * price / (p.stop_k * atr)


# --------------------------------------------------------------------------- the screen


def screen_symbol(d: SymbolData, p: S1Params, costs: CostModel | None = None, *,
                  fill_offset: int = 1) -> pd.DataFrame:
    """Run S1 on one symbol. Returns the trade ledger (LEDGER_COLUMNS); counters in `.attrs`.

    `fill_offset` exists only for the look-ahead tests: 1 = honest (decide at close i, fill at open i+1),
    2 = one bar late, 0 = the cheat (fill at the open of the signal bar itself).
    """
    costs = costs or CostModel()
    sig = compute_signals(d, p)
    t = sig["time"].to_numpy("int64")
    o, h, lo, c = (sig[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr = sig["atr"].to_numpy(float)
    upper, lower = sig["upper"].to_numpy(float), sig["lower"].to_numpy(float)
    long_sig, short_sig = sig["long_sig"].to_numpy(bool), sig["short_sig"].to_numpy(bool)
    ex_l, ex_s = sig["exit_long"].to_numpy(bool), sig["exit_short"].to_numpy(bool)
    flagged = sig["flagged"].to_numpy(bool)
    ft, fr = _funding_lookup(d.funding)
    n = len(t)
    trades: list[dict[str, Any]] = []
    counters = {"signals": 0, "misses": 0, "skips_zero_size": 0, "funding_guard": 0, "skips_cost_hurdle": 0}

    pos: dict[str, Any] | None = None
    pending_exit = False

    def close_pos(i: int, kind: str, ref_px: float, bar_open: float | None, exit_time: int) -> None:
        nonlocal pos
        assert pos is not None
        side = pos["side"]
        events = []
        iv = p.funding_interval_s
        tt = (pos["entry_time"] // iv + 1) * iv
        while tt <= exit_time:  # entry_time < T <= exit_time
            rate = rate_known_at(ft, fr, tt)
            k = int(np.searchsorted(t, tt - H, side="right")) - 1
            events.append((rate, float(c[k]) if k >= 0 else pos["entry_open"]))
            tt += iv
        tc = price_trade(side=side, contracts=pos["contracts"], contract_value=d.cv, entry_open=pos["entry_open"],
                         exit_kind=kind if kind == "stop" else "signal", exit_px=ref_px, exit_bar_open=bar_open,
                         funding=events, costs=costs)
        risk = pos["contracts"] * d.cv * p.stop_k * pos["atr"]
        trades.append({
            "symbol": d.symbol, "side": side, "decision_time": pos["decision_time"], "entry_time": pos["entry_time"],
            "entry_price": tc.entry_price, "exit_time": exit_time, "exit_price": tc.exit_price, "exit_kind": kind,
            "contracts": pos["contracts"], "stop0": pos["stop0"], "atr": pos["atr"], "gross": tc.gross,
            "fees": tc.fees, "funding": tc.funding, "net": tc.net, "risk_usd": risk, "r": tc.net / risk,
        })
        pos = None

    for i in range(n):
        # ---- manage an open position on bar i (it was entered at or before the open of bar i)
        if pos is not None and pos["entry_idx"] <= i:
            side = pos["side"]
            if pending_exit:
                pending_exit = False
                if is_gap(pos["stop"], o[i], side):
                    close_pos(i, "stop", pos["stop"], o[i], int(t[i]))
                else:
                    close_pos(i, pos["exit_reason"], o[i], None, int(t[i]))
            elif (side == 1 and lo[i] <= pos["stop"]) or (side == -1 and h[i] >= pos["stop"]):
                gap = is_gap(pos["stop"], o[i], side)
                close_pos(i, "stop", pos["stop"], o[i], int(t[i]) if gap else int(t[i]) + 1)
            else:
                # bar i closes with the position open: trail and exit decisions (clean bars only, S1-R26)
                pos["hh"] = max(pos["hh"], h[i]) if side == 1 else min(pos["hh"], lo[i])
                if not flagged[i] and not math.isnan(atr[i]):
                    trail = pos["hh"] - side * p.trail_k * atr[i]
                    pos["stop"] = max(pos["stop"], trail) if side == 1 else min(pos["stop"], trail)  # S1-R21
                reason = None
                if int(t[i]) + H - pos["entry_time"] >= p.max_hold_s:
                    reason = "max_hold"
                elif not flagged[i] and (ex_l[i] if side == 1 else ex_s[i]):
                    reason = "signal"
                if reason is not None:
                    if i + 1 < n:
                        pending_exit = True
                        pos["exit_reason"] = reason
                    else:
                        close_pos(i, "eod", c[i], None, int(t[i]) + H)
                elif i + 1 >= n:
                    close_pos(i, "eod", c[i], None, int(t[i]) + H)
                continue
        if pos is not None:
            continue
        # ---- flat at the close of bar i: entry decision (S1-R15..R35)
        side = 1 if long_sig[i] else (-1 if short_sig[i] else 0)
        if side == 0:
            continue
        counters["signals"] += 1
        j = i + fill_offset
        if j >= n or j < 0:
            continue
        dec = int(t[i]) + H
        if funding_guard_blocks(dec, side, rate_known_at(ft, fr, dec), p):
            counters["funding_guard"] += 1
            continue
        level = upper[i] if side == 1 else lower[i]
        cap = level + side * p.cap_k * atr[i]
        if side * (o[j] - cap) > 0:  # S1-R31: open beyond entry_price_cap -> miss
            counters["misses"] += 1
            continue
        if cost_in_r(o[j], atr[i], p, costs) > p.max_cost_r:
            counters["skips_cost_hurdle"] += 1
            continue
        contracts = int(math.floor(p.risk_frac * p.equity / (p.stop_k * atr[i] * d.cv)))
        if contracts <= 0:
            counters["skips_zero_size"] += 1
            continue
        ep = entry_fill(o[j], side, costs)
        stop0 = ep - side * p.stop_k * atr[i]
        pos = {"side": side, "entry_idx": j, "entry_time": int(t[j]), "decision_time": dec, "entry_open": o[j],
               "contracts": contracts, "atr": atr[i], "stop0": stop0, "stop": stop0,
               "hh": h[j] if side == 1 else lo[j]}
        pending_exit = False
        if j <= i:  # cheat path (fill_offset 0): manage from bar j forwards is impossible; treat bar i as filled
            pos["entry_idx"] = i + 1
    if pos is not None:  # entered on the last bar's next open that does not exist / still open
        k = n - 1
        close_pos(k, "eod", c[k], None, int(t[k]) + H)
    out = pd.DataFrame(trades, columns=LEDGER_COLUMNS)
    out.attrs.update(counters)
    out.attrs["params"] = p.to_dict()
    return out


def screen(data: list[SymbolData], p: S1Params, costs: CostModel | None = None, **kw: Any) -> pd.DataFrame:
    frames = [screen_symbol(d, p, costs, **kw) for d in data]
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=LEDGER_COLUMNS)
    out = out.sort_values(["exit_time", "symbol"], kind="mergesort").reset_index(drop=True)
    for k in ("signals", "misses", "skips_zero_size", "funding_guard", "skips_cost_hurdle"):
        out.attrs[k] = int(sum(f.attrs.get(k, 0) for f in frames))
    return out


def run_screen(manifest: Any, params: S1Params, spec: str | None = None, *,
               data_dir: Path | None = None, costs: CostModel | None = None) -> pd.DataFrame:
    """Interface for 16_backtest.ParityHarness: manifest -> trade ledger (TradeLedgerFrame).

    `manifest` is a DatasetManifest of a signal series (e.g. MARK:BTCUSD 1h); its symbol picks the data.
    """
    from deltabot.research.config import load_research_config

    series = manifest.series
    sym = series.split(":", 1)[1] if ":" in series else series
    base = Path(data_dir) if data_dir else load_research_config().data_dir
    led = screen([load_symbol(base, sym, manifest.source)], params, costs)
    led.attrs["spec_hash"] = spec
    led.attrs["dataset_sha256"] = manifest.sha256
    return led
