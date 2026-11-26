import type { CandleRow, Guard, Health, SymbolHealth, TradeRow } from "../api/types";
import { num } from "./format";

export interface Bar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

/** Wire candles -> numeric bars, ascending and de-duplicated by open time (last write wins). */
export function toBars(rows: CandleRow[] | undefined): Bar[] {
  if (!rows) return [];
  const byTime = new Map<number, Bar>();
  for (const r of rows) {
    const [t, o, h, l, c, v] = r;
    const open = num(o), high = num(h), low = num(l), close = num(c);
    if (open === null || high === null || low === null || close === null || !Number.isFinite(t)) continue;
    byTime.set(t, { time: t, open, high, low, close, volume: num(v) ?? 0 });
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

/** Aggregate 1h bars into `hours`-hour bars aligned to UTC multiples (00:00, 04:00, ... for 4h). */
export function aggregate(bars: Bar[], hours: number): Bar[] {
  if (hours <= 1) return bars;
  const span = hours * 3600;
  const out: Bar[] = [];
  for (const b of bars) {
    const t = Math.floor(b.time / span) * span;
    const last = out[out.length - 1];
    if (last && last.time === t) {
      last.high = Math.max(last.high, b.high);
      last.low = Math.min(last.low, b.low);
      last.close = b.close;
      last.volume += b.volume;
    } else {
      out.push({ ...b, time: t });
    }
  }
  return out;
}

/** Exponential moving average seeded with the SMA of the first n values (null until warm). */
export function ema(values: number[], n: number): (number | null)[] {
  const out: (number | null)[] = new Array(values.length).fill(null);
  if (n <= 0 || values.length < n) return out;
  const k = 2 / (n + 1);
  let prev = values.slice(0, n).reduce((a, b) => a + b, 0) / n;
  out[n - 1] = prev;
  for (let i = n; i < values.length; i++) {
    prev = values[i]! * k + prev * (1 - k);
    out[i] = prev;
  }
  return out;
}

/** Donchian channel over the n bars BEFORE each bar (the S1 breakout reference excludes the current bar). */
export function donchian(bars: Bar[], n: number): { upper: number | null; lower: number | null }[] {
  return bars.map((_, i) => {
    if (i < n) return { upper: null, lower: null };
    let hi = -Infinity, lo = Infinity;
    for (let j = i - n; j < i; j++) {
      hi = Math.max(hi, bars[j]!.high);
      lo = Math.min(lo, bars[j]!.low);
    }
    return { upper: hi, lower: lo };
  });
}

/** Change of the last close against the close `hours` bars earlier (or the first bar if fewer). */
export function change(bars: Bar[], hours = 24): { abs: number; pct: number; ref: number } | null {
  if (bars.length < 2) return null;
  const last = bars[bars.length - 1]!.close;
  const ref = bars[Math.max(0, bars.length - 1 - hours)]!.close;
  if (!ref) return null;
  return { abs: last - ref, pct: (last - ref) / ref, ref };
}

export function range(bars: Bar[], hours = 24): { high: number; low: number } | null {
  const win = bars.slice(-hours);
  if (!win.length) return null;
  return { high: Math.max(...win.map((b) => b.high)), low: Math.min(...win.map((b) => b.low)) };
}

// ---------------------------------------------------------------------------------------------- positions

export interface PositionView {
  symbol: string;
  side: "long" | "short";
  size: number;
  entry: number | null;
  mark: number | null;
  stop: number | null;
  contractValue: number | null;
  /** Unrealised PnL in USD: (mark - entry) * size * contract_value, signed by position. */
  upnl: number | null;
  upnlPct: number | null;
  /** Distance from mark to stop as a fraction of mark (always >= 0 while the stop is on the right side). */
  stopDistPct: number | null;
  /** USD lost if the stop fills exactly at its price, relative to the current mark. */
  riskToStop: number | null;
  /** USD locked in (positive) or at risk (negative) if the stop fills, relative to entry. */
  stopPnl: number | null;
  naked: boolean;
}

export function positionView(symbol: string, h: SymbolHealth): PositionView | null {
  const size = h.position_size ?? 0;
  if (!size) return null;
  const entry = num(h.entry_price), mark = num(h.mark), stop = num(h.stop_price);
  const cv = num(h.contract_value ?? null);
  const dir = size > 0 ? 1 : -1;
  const qty = Math.abs(size);
  const upnl = entry !== null && mark !== null && cv !== null ? (mark - entry) * size * cv : null;
  const notional = entry !== null && cv !== null ? entry * qty * cv : null;
  return {
    symbol,
    side: dir > 0 ? "long" : "short",
    size: qty,
    entry,
    mark,
    stop,
    contractValue: cv,
    upnl,
    upnlPct: upnl !== null && notional ? upnl / notional : null,
    stopDistPct: stop !== null && mark ? ((mark - stop) * dir) / mark : null,
    riskToStop: stop !== null && mark !== null && cv !== null ? (mark - stop) * dir * qty * cv : null,
    stopPnl: stop !== null && entry !== null && cv !== null ? (stop - entry) * size * cv : null,
    naked: Boolean(h.naked),
  };
}

export function positions(health: Health | null): PositionView[] {
  if (!health?.symbols) return [];
  return Object.keys(health.symbols)
    .sort()
    .map((s) => positionView(s, health.symbols[s]!))
    .filter((p): p is PositionView => p !== null);
}

// ---------------------------------------------------------------------------------------------- equity

export interface EquityPoint {
  time: number;
  value: number;
}

export function equitySeries(rows: [number, string][]): EquityPoint[] {
  const out: EquityPoint[] = [];
  let last = -Infinity;
  for (const [t, v] of rows) {
    const value = num(v);
    if (value === null || t <= last) continue; // charts need strictly ascending time
    out.push({ time: t, value });
    last = t;
  }
  return out;
}

/** Peak-to-trough drawdown series (fractions <= 0) and the worst one. */
export function drawdown(points: EquityPoint[]): { series: EquityPoint[]; max: number; peak: number | null } {
  let peak = -Infinity, max = 0;
  const series = points.map((p) => {
    peak = Math.max(peak, p.value);
    const dd = peak > 0 ? p.value / peak - 1 : 0;
    max = Math.min(max, dd);
    return { time: p.time, value: dd };
  });
  return { series, max, peak: Number.isFinite(peak) ? peak : null };
}

export interface DayStats {
  dayStart: number | null;
  equity: number | null;
  peak: number | null;
  deposits: number;
  dayPnl: number | null;
  dayPnlPct: number | null;
  /** Drawdown of equity from the guard's peak (fraction <= 0). */
  fromPeak: number | null;
}

/** The guard's own view of the day: deposits shift both baselines, so reloads are never counted as PnL. */
export function dayStats(guard: Guard | null, health: Health | null): DayStats {
  const equity = num(health?.equity_usd ?? null) ?? num(guard?.last_equity ?? null);
  const dayStart = num(guard?.day_start_equity ?? null);
  const peak = num(guard?.peak_equity ?? null);
  const deposits = num(guard?.deposits_total ?? null) ?? 0;
  const dayPnl = equity !== null && dayStart !== null ? equity - dayStart : null;
  return {
    dayStart,
    equity,
    peak,
    deposits,
    dayPnl,
    dayPnlPct: dayPnl !== null && dayStart ? dayPnl / dayStart : null,
    fromPeak: equity !== null && peak ? equity / peak - 1 : null,
  };
}

// ---------------------------------------------------------------------------------------------- trades

export interface TradeStats {
  closed: number;
  open: number;
  wins: number;
  losses: number;
  winRate: number | null;
  netPnl: number;
  grossWin: number;
  grossLoss: number;
  profitFactor: number | null;
  expectancy: number | null;
  avgWin: number | null;
  avgLoss: number | null;
  payoff: number | null;
  best: number | null;
  worst: number | null;
  avgHoldS: number | null;
  maxConsecLosses: number;
}

export function tradeStats(trades: TradeRow[]): TradeStats {
  const closed = trades
    .filter((t) => t.exit_ts !== null && num(t.pnl_usd) !== null)
    .sort((a, b) => (a.exit_ts ?? 0) - (b.exit_ts ?? 0));
  const pnls = closed.map((t) => num(t.pnl_usd)!);
  const wins = pnls.filter((p) => p > 0);
  const losses = pnls.filter((p) => p < 0);
  const grossWin = wins.reduce((a, b) => a + b, 0);
  const grossLoss = -losses.reduce((a, b) => a + b, 0);
  let streak = 0, maxStreak = 0;
  for (const p of pnls) {
    streak = p < 0 ? streak + 1 : 0;
    maxStreak = Math.max(maxStreak, streak);
  }
  const holds = closed.map((t) => (t.exit_ts ?? 0) - t.entry_ts).filter((h) => h >= 0);
  const n = pnls.length;
  const avgWin = wins.length ? grossWin / wins.length : null;
  const avgLoss = losses.length ? grossLoss / losses.length : null;
  return {
    closed: n,
    open: trades.filter((t) => t.exit_ts === null).length,
    wins: wins.length,
    losses: losses.length,
    winRate: n ? wins.length / n : null,
    netPnl: grossWin - grossLoss,
    grossWin,
    grossLoss,
    profitFactor: grossLoss > 0 ? grossWin / grossLoss : grossWin > 0 ? Infinity : null,
    expectancy: n ? (grossWin - grossLoss) / n : null,
    avgWin,
    avgLoss,
    payoff: avgWin !== null && avgLoss ? avgWin / avgLoss : null,
    best: n ? Math.max(...pnls) : null,
    worst: n ? Math.min(...pnls) : null,
    avgHoldS: holds.length ? holds.reduce((a, b) => a + b, 0) / holds.length : null,
    maxConsecLosses: maxStreak,
  };
}

/** Realised PnL per calendar day (key from `dayOf`), ascending. */
export function dailyPnl(trades: TradeRow[], dayOf: (ts: number) => string): { day: string; pnl: number; n: number }[] {
  const m = new Map<string, { pnl: number; n: number }>();
  for (const t of trades) {
    const p = num(t.pnl_usd);
    if (t.exit_ts === null || p === null) continue;
    const k = dayOf(t.exit_ts);
    const cur = m.get(k) ?? { pnl: 0, n: 0 };
    cur.pnl += p;
    cur.n += 1;
    m.set(k, cur);
  }
  return [...m.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([day, v]) => ({ day, ...v }));
}

// ---------------------------------------------------------------------------------------------- risk

export interface Gauge {
  key: string;
  label: string;
  /** Current value as a negative-is-bad fraction. */
  value: number | null;
  /** The (negative) limit from config. */
  limit: number | null;
  /** 0 = nowhere near, 1 = at or past the limit. */
  used: number | null;
  consequence: string;
}

export function riskGauges(day: DayStats, health: Health | null): Gauge[] {
  const r = health?.risk ?? {};
  const g = (key: string, label: string, value: number | null, limit: number | null, consequence: string): Gauge => ({
    key,
    label,
    value,
    limit,
    used: value !== null && limit !== null && limit < 0 ? Math.max(0, Math.min(1, value / limit)) : null,
    consequence,
  });
  return [
    g("daily_stop", "Daily loss stop", day.dayPnlPct, num(r.daily_stop ?? null), "no new entries today"),
    g("flatten_at", "Flatten threshold", day.dayPnlPct, num(r.flatten_at ?? null), "LOCKED + flatten all"),
    g("drawdown_lock", "Drawdown lock", day.fromPeak, num(r.drawdown_lock ?? null), "LOCKED + flatten all"),
  ];
}
