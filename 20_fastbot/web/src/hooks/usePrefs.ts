import { useCallback, useEffect, useState } from "react";
import type { Resolution, Series } from "../api/market";
import type { TimeZoneMode } from "../lib/format";

export type Theme = "dark" | "light";
export type Timeframe = Resolution;
export type Tab = "positions" | "orders" | "trades" | "journal";

export interface Prefs {
  theme: Theme;
  tz: TimeZoneMode;
  timeframe: Timeframe;
  series: Series;
  overlays: boolean;
  symbol: string | null;
  tab: Tab;
  sound: boolean;
}

const KEY = "fastbot.prefs.v1";
const DEFAULTS: Prefs = { theme: "dark", tz: "local", timeframe: "1h", series: "ltp", overlays: true, symbol: null, tab: "positions", sound: false };

/** `?theme=light&tab=trades&tf=4H&symbol=ETHUSD&tz=utc` deep-links a view; unknown values are ignored. */
export function fromQuery(search: string): Partial<Prefs> {
  const q = new URLSearchParams(search);
  const out: Partial<Prefs> = {};
  const pick = <T extends string>(key: string, allowed: readonly T[]): T | undefined => {
    const v = q.get(key);
    return v !== null && (allowed as readonly string[]).includes(v) ? (v as T) : undefined;
  };
  const theme = pick("theme", ["dark", "light"] as const);
  const tab = pick("tab", ["positions", "orders", "trades", "journal"] as const);
  const tf = pick("tf", ["1m", "5m", "15m", "1h", "4h", "1d"] as const) ?? LEGACY_TF[q.get("tf") ?? ""];
  const series = pick("series", ["ltp", "mark"] as const);
  const tz = pick("tz", ["local", "utc"] as const);
  const symbol = q.get("symbol");
  if (theme) out.theme = theme;
  if (tab) out.tab = tab;
  if (tf) out.timeframe = tf;
  if (tz) out.tz = tz;
  if (series) out.series = series;
  if (symbol && /^[A-Z0-9]{2,20}$/.test(symbol)) out.symbol = symbol;
  return out;
}

const LEGACY_TF: Record<string, Timeframe> = { "1H": "1h", "4H": "4h", "1D": "1d" }; // v1 saved values

function load(): Prefs {
  let stored: Partial<Prefs> = {};
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw) stored = JSON.parse(raw) as Partial<Prefs>;
  } catch {
    /* private mode, blocked storage or a corrupt value: defaults are always safe */
  }
  if (stored.timeframe && LEGACY_TF[stored.timeframe]) stored.timeframe = LEGACY_TF[stored.timeframe];
  return { ...DEFAULTS, ...stored, ...fromQuery(window.location.search) };
}

/** UI preferences, remembered per browser. Purely cosmetic; nothing here can reach the bot. */
export function usePrefs(): [Prefs, <K extends keyof Prefs>(k: K, v: Prefs[K]) => void] {
  const [prefs, setPrefs] = useState<Prefs>(load);

  useEffect(() => {
    document.documentElement.dataset.theme = prefs.theme;
    try {
      window.localStorage.setItem(KEY, JSON.stringify(prefs));
    } catch {
      /* storage unavailable: preferences just won't persist */
    }
  }, [prefs]);

  const set = useCallback(<K extends keyof Prefs>(k: K, v: Prefs[K]) => setPrefs((p) => ({ ...p, [k]: v })), []);
  return [prefs, set];
}

/** Re-render every `ms` so relative times ("12s ago") stay honest between polls. */
export function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return now;
}
