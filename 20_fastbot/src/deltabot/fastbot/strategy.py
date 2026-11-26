"""S1 Donchian breakout (S1_SPEC.md v1.0.0, R10-R24, R31; baseline params R60) and the order-path exerciser.

Inputs are MARK candles (S1-R02), ascending by open time. ``bars_1h`` must contain CLOSED bars only; its last
element is the decision bar t, and the decision time is ``t.time_s + 3600`` (S1-R03). 4h bars that have not
closed at the decision time are ignored here, so callers may pass the forming 4h bar safely.

Not implemented in v0 (see TODO comments): the dirty/flagged-bar rule (R26), funding guard (R35) and cost
hurdle (R40). Sizing (R36) lives in ``risk.size_contracts``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from deltabot.fastbot.indicators import (
    H1,
    ceil_to_tick,
    donchian_lower,
    donchian_upper,
    floor_to_tick,
    regime,
    round_to_tick,
    to_decimal,
    to_ticks,
    vol_gate,
    wilder_atr,
)
from deltabot.fastbot.types import Candle, Side, Signal

# The vol-gate window may fall back to the bars available (20_fastbot/CLAUDE.md), but never below this many
# prior ATR/close values: a percentile over a handful of points is meaningless.
MIN_PCT_BARS = 168


@dataclass(frozen=True)
class S1Params:
    n: int = 48
    k_trail: Decimal = Decimal("3.0")
    stop_atr: Decimal = Decimal("2.5")
    cap_atr: Decimal = Decimal("0.25")
    atr_n: int = 14
    ema_n: int = 50
    pct_window: int = 1440
    max_hold_h: int = 240


def bars_needed(p: S1Params) -> tuple[int, int]:
    """(1h bars, 4h bars) to fetch so every S1 input is fully warm (S1-R16) with the full percentile window.

    x(t) = ATR/close exists from index atr_n-1, and the gate needs pct_window prior x values plus the current
    bar. Add one extra 4h bar because the newest fetched 4h bar may still be forming.
    """
    n1 = max(p.pct_window + p.atr_n, p.n + 1, p.n // 2 + 1)
    return n1, p.ema_n + 1


def _atr_series(bars: list[Candle], p: S1Params) -> list[float | None]:
    return wilder_atr(bars, p.atr_n)


def s1_entry(bars_1h: list[Candle], bars_4h: list[Candle], tick: Decimal, p: S1Params) -> Signal | None:
    """Entry signal at the close of the last bar in ``bars_1h`` (S1-R17), or None.

    Long: close > upper_N strictly in ticks (R10, R14, R15), regime +1 (R11, R03), vol gate (R13).
    Short mirrors. Returns None during warm-up (R16).
    ``entry_cap`` = level +/- 0.25 ATR (R31), rounded to the tick on the conservative side.
    ``stop`` = close(t) -/+ 2.5 ATR (R20 with the next open estimated by the decision close), rounded away
    from the position. The runner should re-base it on the real fill if it can.
    """
    if not bars_1h:
        return None
    t = bars_1h[-1]
    decision_s = t.time_s + H1
    atr = _atr_series(bars_1h, p)
    atr_t = atr[-1]
    upper = donchian_upper(bars_1h, p.n)
    lower = donchian_lower(bars_1h, p.n)
    if atr_t is None or upper is None or lower is None:
        return None

    # S1-R13: x = ATR/close over the previous pct_window bars (current excluded), fallback to what exists.
    xs: list[float] = []
    for b, a in zip(bars_1h, atr, strict=True):
        if a is not None and b.close > 0:
            xs.append(a / float(b.close))
    x_now = xs[-1]
    prior = xs[:-1][-p.pct_window :]
    if len(prior) < min(MIN_PCT_BARS, p.pct_window):
        return None

    reg = regime(bars_4h, decision_s, p.ema_n)
    if reg == 0:
        return None

    # TODO(v0): S1-R26 dirty/flagged bar rule (QA flags on the 1h bar or its 4h regime bar) is not applied.
    # TODO(v0): S1-R35 funding guard (no entry 10 min before nfr if this side pays) is skipped.
    # TODO(v0): S1-R40 cost hurdle (cost_R > 0.5 -> skip) is skipped.

    if not vol_gate(x_now, prior):
        return None

    atr_d = to_decimal(atr_t)
    c_ticks = to_ticks(t.close, tick)
    if reg == 1 and c_ticks > to_ticks(upper, tick):
        cap = floor_to_tick(upper + p.cap_atr * atr_d, tick)
        stop = floor_to_tick(t.close - p.stop_atr * atr_d, tick)
        return Signal("buy", cap, stop, f"s1 long breakout close={t.close} > upper{p.n}={upper} atr={atr_d}")
    if reg == -1 and c_ticks < to_ticks(lower, tick):
        cap = ceil_to_tick(lower - p.cap_atr * atr_d, tick)
        stop = ceil_to_tick(t.close + p.stop_atr * atr_d, tick)
        return Signal("sell", cap, stop, f"s1 short breakout close={t.close} < lower{p.n}={lower} atr={atr_d}")
    return None


def s1_trail_stop(side: Side, bars_since_entry_1h: list[Candle], bars_1h: list[Candle], current_stop: Decimal,
                  tick: Decimal, p: S1Params) -> Decimal:
    """Chandelier trail (S1-R21): HH since entry (incl. entry bar) - k*ATR(close bar); only ever tightens.

    Long: ``max(current_stop, floor_tick(HH - k*ATR))``; short: ``min(current_stop, ceil_tick(LL + k*ATR))``.
    Returns ``current_stop`` unchanged when there is no data or ATR is not yet defined.
    """
    if not bars_since_entry_1h or not bars_1h:
        return current_stop
    atr_t = _atr_series(bars_1h, p)[-1]
    if atr_t is None:
        return current_stop
    k_atr = p.k_trail * to_decimal(atr_t)
    if side == "buy":
        hh = max(b.high for b in bars_since_entry_1h)
        trail = round_to_tick(hh - k_atr, tick, ROUND_FLOOR)
        return trail if to_ticks(trail, tick) > to_ticks(current_stop, tick) else current_stop
    ll = min(b.low for b in bars_since_entry_1h)
    trail = round_to_tick(ll + k_atr, tick, ROUND_CEILING)
    return trail if to_ticks(trail, tick) < to_ticks(current_stop, tick) else current_stop


def s1_exit(side: Side, bars_1h: list[Candle], bars_4h: list[Candle], entry_time_s: int, now_s: int,
            tick: Decimal, p: S1Params) -> str | None:
    """Signal exits at the close of the last closed 1h bar: "max_hold" (R24), "regime_flip" (R23),
    "donchian" (R22, close beyond the opposite N/2 channel, strict, in ticks). None if no exit.

    1h bars that are still forming at ``now_s`` are ignored.
    """
    bars = [b for b in bars_1h if b.time_s + H1 <= now_s]
    decision_s = bars[-1].time_s + H1 if bars else now_s
    if decision_s - entry_time_s >= p.max_hold_h * H1:
        return "max_hold"
    if not bars:
        return None
    reg = regime(bars_4h, decision_s, p.ema_n)
    if (side == "buy" and reg == -1) or (side == "sell" and reg == 1):
        return "regime_flip"
    n2 = max(1, p.n // 2)
    c_ticks = to_ticks(bars[-1].close, tick)
    if side == "buy":
        lvl = donchian_lower(bars, n2)
        if lvl is not None and c_ticks < to_ticks(lvl, tick):
            return "donchian"
    else:
        lvl = donchian_upper(bars, n2)
        if lvl is not None and c_ticks > to_ticks(lvl, tick):
            return "donchian"
    return None


# --------------------------------------------------------------------------- exerciser


@dataclass(frozen=True)
class ExerciserParams:
    stop_pct: Decimal = Decimal("0.01")
    hold_minutes: int = 15


EXERCISER_CAP_PCT = Decimal("0.002")


def exerciser_entry(mark: Decimal, last_side: Side | None, tick: Decimal, p: ExerciserParams) -> Signal:
    """Proves the order path on demo; NOT a profit strategy. Alternates buy/sell (first is buy).

    cap = mark +/- 0.2% (rounded to tick), stop = mark -/+ stop_pct (rounded away from the position).
    """
    side: Side = "sell" if last_side == "buy" else "buy"
    if side == "buy":
        cap = round_to_tick(mark * (1 + EXERCISER_CAP_PCT), tick)
        stop = floor_to_tick(mark * (1 - p.stop_pct), tick)
    else:
        cap = round_to_tick(mark * (1 - EXERCISER_CAP_PCT), tick)
        stop = ceil_to_tick(mark * (1 + p.stop_pct), tick)
    return Signal(side, cap, stop, f"exerciser {side} mark={mark}")
