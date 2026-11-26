import { useEffect, useRef, useState } from "react";
import { type Book, type Candles, getMarket, MarketOff, type Resolution, RESOLUTION_S, type Series, type Tickers, type Trades } from "../api/market";

export type MarketState = "connecting" | "live" | "degraded" | "off";

export interface Market {
  state: MarketState;
  error: string | null;
  tickers: Tickers | null;
  candles: Candles | null;
  book: Book | null;
  trades: Trades | null;
  latencyMs: number | null;
}

/** Re-run `fn` every `ms` while the tab is visible; aborts the in-flight call when inputs change. */
function usePoll(fn: (signal: AbortSignal) => Promise<void>, ms: number, deps: unknown[]) {
  const saved = useRef(fn);
  saved.current = fn;
  useEffect(() => {
    let timer: number | undefined;
    let ctl = new AbortController();
    let alive = true;
    const run = async () => {
      window.clearTimeout(timer);
      if (!document.hidden) {
        ctl = new AbortController();
        try {
          await saved.current(ctl.signal);
        } catch {
          /* each poller records its own error state */
        }
      }
      if (alive) timer = window.setTimeout(run, ms);
    };
    void run();
    const onVis = () => !document.hidden && void run();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      alive = false;
      ctl.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ms, ...deps]);
}

/**
 * Live public market data for the selected symbol. Cadence matches the server-side cache:
 * tickers 3 s, book 2 s, trades 3 s, candles 10 s (intraday) or 30 s.
 */
export function useMarket(symbol: string | null, resolution: Resolution, series: Series): Market {
  const [m, setM] = useState<Market>({ state: "connecting", error: null, tickers: null, candles: null, book: null, trades: null, latencyMs: null });
  const fails = useRef(0);

  const record = (patch: Partial<Market>, ok: boolean, err?: unknown, started?: number) => {
    if (err instanceof MarketOff) {
      setM((s) => ({ ...s, state: "off", error: null }));
      return;
    }
    fails.current = ok ? 0 : fails.current + 1;
    setM((s) => ({
      ...s,
      ...patch,
      state: ok ? "live" : fails.current >= 2 ? "degraded" : s.state,
      error: ok ? null : err instanceof Error ? err.message : String(err),
      latencyMs: ok && started !== undefined ? performance.now() - started : s.latencyMs,
    }));
  };

  const call = async <T,>(what: string, params: Record<string, string>, signal: AbortSignal, key: keyof Market) => {
    const t0 = performance.now();
    try {
      const data = await getMarket<T>(what, params, signal);
      record({ [key]: data } as Partial<Market>, true, undefined, t0);
    } catch (e) {
      if (!signal.aborted) record({}, false, e);
    }
  };

  usePoll((signal) => call<Tickers>("tickers", {}, signal, "tickers"), 3000, []);
  usePoll(async (signal) => {
    if (symbol) await call<Candles>("candles", { symbol, resolution, series }, signal, "candles");
  }, RESOLUTION_S[resolution] <= 900 ? 10_000 : 30_000, [symbol, resolution, series]);
  usePoll(async (signal) => {
    if (symbol) await call<Book>("book", { symbol }, signal, "book");
  }, 2000, [symbol]);
  usePoll(async (signal) => {
    if (symbol) await call<Trades>("trades", { symbol }, signal, "trades");
  }, 3000, [symbol]);

  // drop data that belongs to the previous selection so the chart never shows the wrong symbol
  const candles = m.candles && m.candles.symbol === symbol && m.candles.resolution === resolution && m.candles.series === series ? m.candles : null;
  const book = m.book && m.book.symbol === symbol ? m.book : null;
  const trades = m.trades && m.trades.symbol === symbol ? m.trades : null;
  return { ...m, candles, book, trades };
}
