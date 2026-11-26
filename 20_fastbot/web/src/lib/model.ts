import type { Ticker } from "../api/market";
import type { Snapshot, SymbolHealth } from "../api/types";
import { num } from "./format";
import { type Bar, change, positionView, type PositionView, range, toBars } from "./metrics";

export interface SymbolModel {
  symbol: string;
  /** Traded by fastbot (present in its health.json). */
  bot: boolean;
  /** The bot's view; absent for symbols the bot doesn't trade. */
  health: SymbolHealth | null;
  /** Live public ticker from the exchange; absent when market data is off or unreachable. */
  ticker: Ticker | null;
  /** The bot's own closed 1h MARK bars (fallback chart when market data is off). */
  bars: Bar[];
  last: number | null;
  mark: number | null;
  tick: string | number | null;
  change24: { abs: number; pct: number } | null;
  range24: { high: number; low: number } | null;
  spark: number[];
  position: PositionView | null;
}

/**
 * One pass that every panel shares. Live exchange tickers drive prices and 24h stats; the bot's health drives
 * positions and stops. Bot symbols come first, then every other perpetual on the demo exchange.
 */
export function symbolModels(s: Snapshot | null, tickers: Ticker[] | null = null): SymbolModel[] {
  const syms = s?.health?.symbols ?? {};
  const byTicker = new Map((tickers ?? []).map((t) => [t.symbol, t]));
  const botSyms = Object.keys(syms).sort();
  const others = [...byTicker.keys()].filter((k) => !(k in syms)).sort();
  return [...botSyms, ...others].map((symbol) => {
    const health = syms[symbol] ?? null;
    const ticker = byTicker.get(symbol) ?? null;
    const bars = toBars(s?.candles[symbol]);
    // The ticker is fresher than health.json (3 s vs 15 s); positions are re-marked to it.
    const mark = num(ticker?.mark ?? null) ?? num(health?.mark ?? null);
    const last = num(ticker?.last ?? null) ?? mark;
    let change24: SymbolModel["change24"] = null;
    let range24: SymbolModel["range24"] = null;
    const open = num(ticker?.open_24h ?? null);
    if (ticker && open && last !== null) {
      change24 = { abs: last - open, pct: (last - open) / open };
      const hi = num(ticker.high_24h), lo = num(ticker.low_24h);
      range24 = hi !== null && lo !== null ? { high: hi, low: lo } : null;
    } else {
      const withMark = mark !== null && bars.length ? [...bars.slice(0, -1), { ...bars[bars.length - 1]!, close: mark }] : bars;
      const c = change(withMark, 24);
      change24 = c ? { abs: c.abs, pct: c.pct } : null;
      range24 = range(bars, 24);
    }
    const tick = ticker?.tick_size ?? health?.tick_size ?? null;
    const position = health
      ? positionView(symbol, { ...health, mark: mark ?? health.mark, contract_value: health.contract_value ?? ticker?.contract_value ?? null })
      : null;
    return {
      symbol, bot: health !== null, health, ticker, bars, last, mark, tick, change24, range24,
      spark: bars.slice(-48).map((b) => b.close), position,
    };
  });
}

/** lightweight-charts draws UTC. To show local wall-clock times we shift timestamps by the zone offset. */
export function chartTime(ts: number, tz: "local" | "utc"): number {
  if (tz === "utc") return ts;
  return ts - new Date(ts * 1000).getTimezoneOffset() * 60;
}

export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

export function withAlpha(color: string, alpha: number): string {
  const hex = color.replace("#", "");
  if (/^[0-9a-f]{6}$/i.test(hex)) {
    const n = parseInt(hex, 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }
  return color;
}

export interface ChartPalette {
  text: string;
  muted: string;
  line: string;
  grid: string;
  up: string;
  down: string;
  accent: string;
  warn: string;
  info: string;
  panel: string;
  font: string;
}

export function chartPalette(): ChartPalette {
  return {
    text: cssVar("--text-2"),
    muted: cssVar("--muted"),
    line: cssVar("--line"),
    grid: cssVar("--grid"),
    up: cssVar("--up"),
    down: cssVar("--down"),
    accent: cssVar("--accent"),
    warn: cssVar("--warn"),
    info: cssVar("--info"),
    panel: cssVar("--panel"),
    font: cssVar("--font"),
  };
}
