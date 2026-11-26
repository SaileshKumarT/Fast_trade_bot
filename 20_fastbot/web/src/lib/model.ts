import type { Snapshot, SymbolHealth } from "../api/types";
import { num } from "./format";
import { type Bar, change, positionView, type PositionView, range, toBars } from "./metrics";

export interface SymbolModel {
  symbol: string;
  health: SymbolHealth;
  bars: Bar[];
  mark: number | null;
  tick: string | number | null;
  change24: { abs: number; pct: number } | null;
  range24: { high: number; low: number } | null;
  spark: number[];
  position: PositionView | null;
}

/** One pass over the snapshot that every panel shares, so no component re-derives the same numbers. */
export function symbolModels(s: Snapshot | null): SymbolModel[] {
  const syms = s?.health?.symbols ?? {};
  return Object.keys(syms)
    .sort()
    .map((symbol) => {
      const health = syms[symbol]!;
      const bars = toBars(s?.candles[symbol]);
      const mark = num(health.mark);
      // Measure the 24h change against the live mark when we have one, so the ticker moves between bars.
      const withMark = mark !== null && bars.length ? [...bars.slice(0, -1), { ...bars[bars.length - 1]!, close: mark }] : bars;
      const c = change(withMark, 24);
      return {
        symbol,
        health,
        bars,
        mark,
        tick: health.tick_size ?? null,
        change24: c ? { abs: c.abs, pct: c.pct } : null,
        range24: range(bars, 24),
        spark: withMark.slice(-48).map((b) => b.close),
        position: positionView(symbol, health),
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
