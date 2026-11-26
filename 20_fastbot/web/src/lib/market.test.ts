// Hand-computed expectations only (oracle independence).
import { describe, expect, it } from "vitest";
import type { Candles, Ticker } from "../api/market";
import type { Snapshot, SymbolHealth } from "../api/types";
import { levels } from "../components/OrderBook";
import { liveBars } from "../components/PriceChart";
import { symbolModels } from "./model";

const candles = (bars: Candles["bars"], resolution: Candles["resolution"] = "1h"): Candles => ({ symbol: "BTCUSD", resolution, series: "ltp", ts: 0, bars });

describe("liveBars", () => {
  const base: Candles["bars"] = [[0, "10", "12", "9", "11", "5"], [3600, "11", "13", "10", "12", "6"]];
  it("updates the forming bar with the live price, widening high/low", () => {
    const out = liveBars(candles(base), 14, 3600 + 100);
    expect(out[1]).toEqual({ time: 3600, open: 11, high: 14, low: 10, close: 14, volume: 6 });
    expect(liveBars(candles(base), 9.5, 3700)[1]).toEqual({ time: 3600, open: 11, high: 13, low: 9.5, close: 9.5, volume: 6 });
  });
  it("opens a new bar when the clock has moved into the next bucket", () => {
    const out = liveBars(candles(base), 12.5, 7200 + 5);
    expect(out).toHaveLength(3);
    expect(out[2]).toEqual({ time: 7200, open: 12, high: 12.5, low: 12, close: 12.5, volume: 0 });
  });
  it("never touches closed history and tolerates no price", () => {
    expect(liveBars(candles(base), 99, 3700)[0]).toEqual({ time: 0, open: 10, high: 12, low: 9, close: 11, volume: 5 });
    expect(liveBars(candles(base), null, 3700)[1]!.close).toBe(12);
    expect(liveBars(null, 5, 0)).toEqual([]);
  });
});

describe("order book levels", () => {
  it("accumulates depth from the touch and skips garbage", () => {
    expect(levels([["100", "3"], ["bad", "1"], ["99.5", "7"], ["99", "1"]], 2)).toEqual([
      { price: 100, size: 3, total: 3 },
      { price: 99.5, size: 7, total: 10 },
    ]);
    expect(levels(undefined, 5)).toEqual([]);
  });
});

describe("symbolModels with live tickers", () => {
  const health: SymbolHealth = {
    product_id: 84, contract_value: "0.001", tick_size: "0.5", mark: "60000", position_size: 1, entry_price: "59000",
    stop_price: "58000", stop_order_id: 7, open_orders: 1, naked: false, last_bar_open_s: null, last_error: null,
  };
  const snap = { health: { symbols: { BTCUSD: health } }, candles: {} } as unknown as Snapshot;
  const tk = (symbol: string, o: Partial<Ticker> = {}): Ticker => ({
    symbol, product_id: null, description: "", underlying: "", last: "61000", mark: "61010", index: null, open_24h: "60000",
    high_24h: "62000", low_24h: "59000", mark_change_24h_pct: null, ltp_change_24h_pct: null, volume_24h: null,
    turnover_usd_24h: null, oi_usd: null, oi_contracts: null, funding_rate_pct: null, best_bid: null, best_ask: null,
    tick_size: "0.5", contract_value: "0.001", status: "operational", ...o,
  });

  it("puts bot symbols first, then every other perpetual", () => {
    const ms = symbolModels(snap, [tk("ADAUSD"), tk("BTCUSD"), tk("ETHUSD")]);
    expect(ms.map((m) => [m.symbol, m.bot])).toEqual([["BTCUSD", true], ["ADAUSD", false], ["ETHUSD", false]]);
  });
  it("prices from the ticker and re-marks the bot's position to it", () => {
    const btc = symbolModels(snap, [tk("BTCUSD")])[0]!;
    expect([btc.last, btc.mark]).toEqual([61000, 61010]);
    expect(btc.change24!.pct).toBeCloseTo(1000 / 60000, 12);
    expect(btc.range24).toEqual({ high: 62000, low: 59000 });
    expect(btc.position!.upnl).toBeCloseTo((61010 - 59000) * 0.001, 12); // ticker mark, not the stale health mark
  });
  it("without market data it falls back to the bot's own mark", () => {
    const btc = symbolModels(snap, null)[0]!;
    expect([btc.mark, btc.last, btc.ticker]).toEqual([60000, 60000, null]);
    expect(btc.position!.upnl).toBeCloseTo(1, 12);
  });
});
