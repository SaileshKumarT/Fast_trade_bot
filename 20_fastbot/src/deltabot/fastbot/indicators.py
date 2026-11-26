"""S1 indicators (S1_SPEC.md v1.0.0, rules R10-R14), ported from the research screen without importing it.

Prices come in and go out as ``Decimal``. ATR and EMA are computed in floats internally (S1-R12 allows it);
every price *comparison* is done on integer tick counts (S1-R14).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal

from deltabot.fastbot.types import Candle

H1 = 3600
H4 = 14400


# --------------------------------------------------------------------------- tick math (S1-R14)


def to_ticks(price: Decimal, tick: Decimal) -> int:
    """Integer tick count of ``price``: ``round_half_even(price / tick)`` (S1-R14)."""
    if tick <= 0:
        raise ValueError("tick must be > 0")
    return int((Decimal(price) / tick).to_integral_value(rounding=ROUND_HALF_EVEN))


def round_to_tick(price: Decimal, tick: Decimal, rounding: str = ROUND_HALF_EVEN) -> Decimal:
    """Round ``price`` to a multiple of ``tick`` with the given Decimal rounding mode."""
    if tick <= 0:
        raise ValueError("tick must be > 0")
    n = (Decimal(price) / tick).to_integral_value(rounding=rounding)
    return n * tick


def floor_to_tick(price: Decimal, tick: Decimal) -> Decimal:
    return round_to_tick(price, tick, ROUND_FLOOR)


def ceil_to_tick(price: Decimal, tick: Decimal) -> Decimal:
    return round_to_tick(price, tick, ROUND_CEILING)


def to_decimal(x: float) -> Decimal:
    """Float indicator value back to Decimal at the boundary (shortest repr, no binary noise)."""
    return Decimal(repr(float(x)))


# --------------------------------------------------------------------------- ATR (S1-R12)


def true_ranges(bars: Sequence[Candle]) -> list[float]:
    """TR = max(H-L, |H-prevC|, |L-prevC|); the first bar is H-L."""
    out: list[float] = []
    prev_c: float | None = None
    for b in bars:
        h, lo, c = float(b.high), float(b.low), float(b.close)
        tr = h - lo if prev_c is None else max(h - lo, abs(h - prev_c), abs(lo - prev_c))
        out.append(tr)
        prev_c = c
    return out


def wilder_atr(bars: Sequence[Candle], n: int = 14) -> list[float | None]:
    """Wilder ATR, seeded with the mean of the first n TRs (defined from index n-1), then (a*(n-1)+TR)/n."""
    tr = true_ranges(bars)
    out: list[float | None] = [None] * len(tr)
    if n <= 0 or len(tr) < n:
        return out
    a = sum(tr[:n]) / n
    out[n - 1] = a
    for i in range(n, len(tr)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


# --------------------------------------------------------------------------- EMA (S1-R11)


def ema_sma_seeded(values: Sequence[float], n: int = 50) -> list[float | None]:
    """EMA seeded with the SMA of the first n values (defined from index n-1), alpha = 2/(n+1)."""
    xs = [float(v) for v in values]
    out: list[float | None] = [None] * len(xs)
    if n <= 0 or len(xs) < n:
        return out
    alpha = 2.0 / (n + 1)
    e = sum(xs[:n]) / n
    out[n - 1] = e
    for i in range(n, len(xs)):
        e = alpha * xs[i] + (1 - alpha) * e
        out[i] = e
    return out


def closed_4h(bars_4h: Sequence[Candle], decision_s: int) -> list[Candle]:
    """S1-R03: only 4h bars that have closed at decision time (``b + 14400 <= d``)."""
    return [b for b in bars_4h if b.time_s + H4 <= decision_s]


def regime(bars_4h: Sequence[Candle], decision_s: int, ema_n: int = 50) -> int:
    """S1-R11/R03: sign(close_4h - EMA(50)) of the latest closed 4h bar; 0 on tie or warm-up."""
    bars = closed_4h(bars_4h, decision_s)
    if len(bars) < ema_n:
        return 0
    ema = ema_sma_seeded([float(b.close) for b in bars], ema_n)[-1]
    if ema is None:
        return 0
    c = float(bars[-1].close)
    if c > ema:
        return 1
    if c < ema:
        return -1
    return 0


# --------------------------------------------------------------------------- Donchian (S1-R10)


def donchian_upper(bars: Sequence[Candle], n: int) -> Decimal | None:
    """Highest high of the n bars BEFORE the last bar (the decision bar is excluded)."""
    if n <= 0 or len(bars) < n + 1:
        return None
    return max(b.high for b in bars[-n - 1 : -1])


def donchian_lower(bars: Sequence[Candle], n: int) -> Decimal | None:
    """Lowest low of the n bars BEFORE the last bar (the decision bar is excluded)."""
    if n <= 0 or len(bars) < n + 1:
        return None
    return min(b.low for b in bars[-n - 1 : -1])


# --------------------------------------------------------------------------- percentile (S1-R13)


def percentile_linear(values: Sequence[float], q: float) -> float:
    """Percentile with linear interpolation between order statistics (numpy/pandas 'linear', type 7)."""
    if not values:
        raise ValueError("percentile of empty sequence")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be in [0, 1]")
    xs = sorted(float(v) for v in values)
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    frac = pos - lo
    return xs[lo] + (xs[hi] - xs[lo]) * frac


def vol_gate(x_now: float, x_prior: Sequence[float], q_lo: float = 0.10, q_hi: float = 0.90) -> bool:
    """S1-R13: ``p10 <= x <= p90`` inclusive over the prior window (current bar excluded by the caller)."""
    if not x_prior:
        return False
    return percentile_linear(x_prior, q_lo) <= x_now <= percentile_linear(x_prior, q_hi)
