// Public Delta DEMO market data, proxied by the dashboard server (20_fastbot/src/deltabot/fastbot/market.py).
// The browser never talks to the exchange directly: CSP allows same-origin fetches only.

export type Resolution = "1m" | "5m" | "15m" | "1h" | "4h" | "1d";
export type Series = "ltp" | "mark";

export const RESOLUTION_S: Record<Resolution, number> = { "1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400 };

export interface Ticker {
  symbol: string;
  product_id: number | null;
  description: string;
  underlying: string;
  last: string | null;
  mark: string | null;
  index: string | null;
  open_24h: string | null;
  high_24h: string | null;
  low_24h: string | null;
  mark_change_24h_pct: string | null;
  ltp_change_24h_pct: string | null;
  volume_24h: string | null;
  turnover_usd_24h: string | null;
  oi_usd: string | null;
  oi_contracts: string | null;
  funding_rate_pct: string | null;
  best_bid: string | null;
  best_ask: string | null;
  tick_size: string | null;
  contract_value: string | null;
  status: string;
}

export interface Tickers { ts: number; tickers: Ticker[] }
export interface Candles { symbol: string; resolution: Resolution; series: Series; ts: number; bars: [number, string, string, string, string, string][] }
export interface Book { symbol: string; ts: number; bids: [string, string][]; asks: [string, string][] }
export interface Trades { symbol: string; ts: number; trades: [number, string, string, "buy" | "sell"][] }
export interface MarketStatus { base_url: string; last_ok: number | null; last_error: string | null; latency_ms: number | null }

export class MarketOff extends Error {}

export async function getMarket<T>(what: string, params: Record<string, string> = {}, signal?: AbortSignal): Promise<T> {
  const qs = new URLSearchParams(params).toString();
  const res = await fetch(`/api/v1/market/${what}${qs ? `?${qs}` : ""}`, { headers: { Accept: "application/json" }, cache: "no-store", signal });
  if (res.status === 503) throw new MarketOff("market data is off");
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      msg = ((await res.json()) as { error?: string }).error ?? msg;
    } catch {
      /* keep the status text */
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}
