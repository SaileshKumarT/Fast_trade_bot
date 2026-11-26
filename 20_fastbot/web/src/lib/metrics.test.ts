// Expected values are hand-computed, never derived from the functions under test (oracle independence).
import { describe, expect, it } from "vitest";
import type { Guard, Health, SymbolHealth, TradeRow } from "../api/types";
import {
  aggregate, change, dailyPnl, dayStats, donchian, drawdown, ema, equitySeries, positionView, riskGauges, toBars, tradeStats,
} from "./metrics";

const sym = (o: Partial<SymbolHealth>): SymbolHealth => ({
  product_id: 1, mark: null, position_size: 0, entry_price: null, stop_price: null, stop_order_id: null,
  open_orders: 0, naked: false, last_bar_open_s: null, last_error: null, ...o,
});

const trade = (id: number, pnl: string | null, entry: number, exit: number | null): TradeRow => ({
  id, symbol: "BTCUSD", side: "buy", size: 1, entry_ts: entry, entry_price: "100", exit_ts: exit, exit_price: null,
  pnl_usd: pnl, reason: null,
});

describe("toBars", () => {
  it("parses decimal strings, sorts, de-duplicates and drops garbage", () => {
    const bars = toBars([
      [7200, "2", "3", "1", "2.5", "10"],
      [3600, "1", "2", "0.5", "1.5", "5"],
      [7200, "2", "4", "1", "3", "11"],
      [10800, "x", "1", "1", "1", "1"],
    ]);
    expect(bars.map((b) => b.time)).toEqual([3600, 7200]);
    expect(bars[1]).toEqual({ time: 7200, open: 2, high: 4, low: 1, close: 3, volume: 11 });
  });
});

describe("aggregate", () => {
  it("builds UTC-aligned 4h bars", () => {
    const h = (i: number, o: number, hi: number, lo: number, c: number) => ({ time: i * 3600, open: o, high: hi, low: lo, close: c, volume: 1 });
    const out = aggregate([h(3, 10, 11, 9, 10), h(4, 10, 12, 8, 11), h(5, 11, 15, 10, 14), h(7, 14, 14, 13, 13), h(8, 13, 13, 12, 12)], 4);
    expect(out).toEqual([
      { time: 0, open: 10, high: 11, low: 9, close: 10, volume: 1 },
      { time: 14400, open: 10, high: 15, low: 8, close: 13, volume: 3 },
      { time: 28800, open: 13, high: 13, low: 12, close: 12, volume: 1 },
    ]);
  });
});

describe("indicators", () => {
  it("ema seeds with the SMA", () => {
    // n=3, k=0.5: seed (1+2+3)/3=2; then 4*0.5+2*0.5=3; then 8*0.5+3*0.5=5.5
    expect(ema([1, 2, 3, 4, 8], 3)).toEqual([null, null, 2, 3, 5.5]);
  });
  it("donchian excludes the current bar", () => {
    const b = (h: number, l: number) => ({ time: 0, open: 0, high: h, low: l, close: 0, volume: 0 });
    const out = donchian([b(5, 1), b(7, 2), b(100, -100), b(1, 1)], 2);
    expect(out[2]).toEqual({ upper: 7, lower: 1 });
    expect(out[3]).toEqual({ upper: 100, lower: -100 });
  });
  it("change compares with the close `hours` bars ago", () => {
    const b = (c: number) => ({ time: 0, open: c, high: c, low: c, close: c, volume: 0 });
    expect(change([b(100), b(90), b(110)], 2)).toEqual({ abs: 10, pct: 0.1, ref: 100 });
    expect(change([b(1)])).toBeNull();
  });
});

describe("positionView", () => {
  it("long: upnl, stop distance and risk to stop", () => {
    // 2 contracts x 0.001 BTC; entry 60000, mark 61000, stop 59000
    const p = positionView("BTCUSD", sym({ position_size: 2, entry_price: "60000", mark: "61000", stop_price: "59000", contract_value: "0.001" }))!;
    expect(p.side).toBe("long");
    expect(p.upnl).toBeCloseTo(2.0, 10); // 1000 * 2 * 0.001
    expect(p.riskToStop).toBeCloseTo(4.0, 10); // (61000-59000) * 2 * 0.001
    expect(p.stopPnl).toBeCloseTo(-2.0, 10); // (59000-60000) * 2 * 0.001
    expect(p.stopDistPct).toBeCloseTo(2000 / 61000, 12);
  });
  it("short: signs flip", () => {
    const p = positionView("ETHUSD", sym({ position_size: -1, entry_price: "2000", mark: "1900", stop_price: "2100", contract_value: "0.01" }))!;
    expect(p.side).toBe("short");
    expect(p.upnl).toBeCloseTo(1.0, 10); // (1900-2000) * -1 * 0.01
    expect(p.riskToStop).toBeCloseTo(2.0, 10); // (1900-2100) * -1 * 0.01
    expect(p.stopDistPct).toBeCloseTo(200 / 1900, 12);
  });
  it("flat is no position; unknown contract value gives no PnL rather than a wrong one", () => {
    expect(positionView("X", sym({ position_size: 0 }))).toBeNull();
    const p = positionView("X", sym({ position_size: 1, entry_price: "1", mark: "2" }))!;
    expect(p.upnl).toBeNull();
  });
});

describe("equity", () => {
  it("keeps strictly ascending points only", () => {
    expect(equitySeries([[1, "10"], [1, "11"], [3, "bad"], [2, "12"]])).toEqual([{ time: 1, value: 10 }, { time: 2, value: 12 }]);
  });
  it("drawdown is measured from the running peak", () => {
    const dd = drawdown([{ time: 1, value: 100 }, { time: 2, value: 120 }, { time: 3, value: 90 }, { time: 4, value: 130 }]);
    expect(dd.max).toBeCloseTo(-0.25, 12); // 90/120 - 1
    expect(dd.series.map((p) => p.value)).toEqual([0, 0, 90 / 120 - 1, 0]);
    expect(dd.peak).toBe(130);
  });
});

describe("tradeStats", () => {
  it("hand-computed table", () => {
    const s = tradeStats([
      trade(1, "3", 0, 100),
      trade(2, "-1", 0, 200),
      trade(3, "-2", 0, 300),
      trade(4, "6", 0, 400),
      trade(5, null, 0, null), // open
    ]);
    expect(s.closed).toBe(4);
    expect(s.open).toBe(1);
    expect(s.winRate).toBe(0.5);
    expect(s.netPnl).toBe(6);
    expect(s.profitFactor).toBe(3); // 9 / 3
    expect(s.expectancy).toBe(1.5);
    expect(s.payoff).toBe(3); // 4.5 / 1.5
    expect(s.maxConsecLosses).toBe(2);
    expect(s.avgHoldS).toBe(250);
    expect([s.best, s.worst]).toEqual([6, -2]);
  });
  it("empty history has no ratios", () => {
    const s = tradeStats([]);
    expect([s.winRate, s.profitFactor, s.expectancy]).toEqual([null, null, null]);
  });
  it("daily buckets", () => {
    const out = dailyPnl([trade(1, "1", 0, 10), trade(2, "2", 0, 20), trade(3, "-4", 0, 90000)], (t) => (t < 86400 ? "d1" : "d2"));
    expect(out).toEqual([{ day: "d1", pnl: 3, n: 2 }, { day: "d2", pnl: -4, n: 1 }]);
  });
});

describe("risk", () => {
  const guard: Guard = { state: "NORMAL", day: "d", day_start_equity: "200", peak_equity: "250", last_equity: "195", deposits_total: "0", reason: null, flatten: false };
  const health = { equity_usd: "195", risk: { daily_stop: "-0.025", flatten_at: "-0.04", drawdown_lock: "-0.12" } } as unknown as Health;
  it("day stats come from the guard baselines", () => {
    const d = dayStats(guard, health);
    expect(d.dayPnl).toBe(-5);
    expect(d.dayPnlPct).toBe(-0.025);
    expect(d.fromPeak).toBeCloseTo(-0.22, 12); // 195/250 - 1
  });
  it("gauges report how much of each limit is used", () => {
    const [daily, flat, dd] = riskGauges(dayStats(guard, health), health);
    expect(daily!.used).toBe(1); // -2.5% of -2.5%
    expect(flat!.used).toBeCloseTo(0.625, 12); // -2.5% of -4%
    expect(dd!.used).toBe(1); // -22% is past -12%: clamped
  });
  it("a profit uses none of a loss limit", () => {
    const up = dayStats({ ...guard, day_start_equity: "190" }, health);
    expect(riskGauges(up, health)[0]!.used).toBe(0);
  });
});
