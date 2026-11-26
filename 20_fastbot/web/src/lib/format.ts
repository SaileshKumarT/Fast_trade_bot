import type { Dec } from "../api/types";

/** Decimal string -> number for display only. null/""/garbage -> null (never NaN on screen). */
export function num(v: Dec | undefined): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

/** Number of decimals implied by a tick size such as "0.05" -> 2, "0.5" -> 1, "1" -> 0. */
export function tickDecimals(tick: Dec | undefined, fallback = 2): number {
  if (tick === null || tick === undefined) return fallback;
  const s = String(tick);
  if (!/^\d+(\.\d+)?$/.test(s)) return fallback;
  const frac = s.split(".")[1];
  return frac ? frac.replace(/0+$/, "").length : 0;
}

const cache = new Map<string, Intl.NumberFormat>();
function nf(min: number, max: number, sign = false): Intl.NumberFormat {
  const key = `${min}:${max}:${sign}`;
  let f = cache.get(key);
  if (!f) {
    f = new Intl.NumberFormat("en-US", {
      minimumFractionDigits: min,
      maximumFractionDigits: max,
      signDisplay: sign ? "exceptZero" : "auto",
    });
    cache.set(key, f);
  }
  return f;
}

export const DASH = "—";

export function fmtNum(v: Dec | undefined, dp = 2): string {
  const n = num(v);
  return n === null ? DASH : nf(dp, dp).format(n);
}

export function fmtPrice(v: Dec | undefined, tick?: Dec): string {
  return fmtNum(v, tickDecimals(tick, 2));
}

export function fmtUsd(v: Dec | undefined, dp = 2, signed = false): string {
  const n = num(v);
  if (n === null) return DASH;
  const body = nf(dp, dp).format(Math.abs(n));
  const sign = n < 0 ? "−" : signed && n > 0 ? "+" : "";
  return `${sign}$${body}`;
}

/** Fraction -> percent, e.g. 0.0123 -> "+1.23%". */
export function fmtPct(frac: number | null | undefined, dp = 2, signed = true): string {
  if (frac === null || frac === undefined || !Number.isFinite(frac)) return DASH;
  return `${nf(dp, dp, signed).format(frac * 100)}%`;
}

export function sign(n: number | null | undefined): "up" | "down" | "flat" {
  if (n === null || n === undefined || !Number.isFinite(n) || n === 0) return "flat";
  return n > 0 ? "up" : "down";
}

export type TimeZoneMode = "local" | "utc";

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

function parts(ts: number, tz: TimeZoneMode) {
  const d = new Date(ts * 1000);
  return tz === "utc"
    ? { y: d.getUTCFullYear(), mo: d.getUTCMonth(), d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes(), s: d.getUTCSeconds() }
    : { y: d.getFullYear(), mo: d.getMonth(), d: d.getDate(), h: d.getHours(), mi: d.getMinutes(), s: d.getSeconds() };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function fmtTime(ts: number | null | undefined, tz: TimeZoneMode = "local"): string {
  if (!ts) return DASH;
  const p = parts(ts, tz);
  return `${pad(p.h)}:${pad(p.mi)}:${pad(p.s)}`;
}

export function fmtDateTime(ts: number | null | undefined, tz: TimeZoneMode = "local"): string {
  if (!ts) return DASH;
  const p = parts(ts, tz);
  return `${pad(p.d)} ${MONTHS[p.mo]} ${pad(p.h)}:${pad(p.mi)}`;
}

export function fmtDay(ts: number, tz: TimeZoneMode = "local"): string {
  const p = parts(ts, tz);
  return `${p.y}-${pad(p.mo + 1)}-${pad(p.d)}`;
}

/** 0 -> "0s", 75 -> "1m 15s", 3700 -> "1h 1m", 90000 -> "1d 1h". */
export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return DASH;
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

export function fmtAgo(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return DASH;
  if (seconds < 2) return "just now";
  return `${fmtDuration(seconds)} ago`;
}

export function shortCid(cid: string): string {
  return cid.length > 10 ? `${cid.slice(0, 4)}…${cid.slice(-6)}` : cid;
}

export function compact(n: number | null): string {
  if (n === null) return DASH;
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n);
}
