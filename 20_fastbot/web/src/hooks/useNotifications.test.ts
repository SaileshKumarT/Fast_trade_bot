import { describe, expect, it } from "vitest";
import type { Snapshot, TradeRow } from "../api/types";
import { diffSnapshots } from "./useNotifications";

const trade = (o: Partial<TradeRow>): TradeRow => ({ id: 1, symbol: "BTCUSD", side: "buy", size: 1, entry_ts: 10, entry_price: "100", exit_ts: null, exit_price: null, pnl_usd: null, reason: null, ...o });
const snap = (o: Partial<Snapshot>): Snapshot => ({
  schema: 1, server_ts: 0, demo: false, liveness: { state: "running", age_s: 1, label: "RUNNING" }, health: null, guard: null,
  equity: [], orders: [], trades: [], events: [], candles: {}, kill_command: "", ...o,
});

describe("diffSnapshots", () => {
  it("announces opens, closes with PnL, new errors and kill-state changes", () => {
    const a = snap({ trades: [trade({ id: 1 })], events: [{ ts: 5, level: "INFO", kind: "startup", data: {} }] });
    const b = snap({
      trades: [trade({ id: 2, symbol: "ETHUSD", side: "sell" }), trade({ id: 1, exit_ts: 20, pnl_usd: "-0.5", reason: "stop_hit" })],
      events: [{ ts: 9, level: "ERROR", kind: "write_failed", data: { symbol: "ETHUSD" } }, { ts: 5, level: "INFO", kind: "startup", data: {} }],
      health: { kill_state: "DAY_STOP" } as Snapshot["health"],
    });
    const out = diffSnapshots({ ...a, health: { kill_state: "NORMAL" } as Snapshot["health"] }, b);
    expect(out.map((t) => [t.tone, t.title])).toEqual([
      ["info", "Short ETHUSD opened"],
      ["down", "BTCUSD closed −$0.500"],
      ["down", "ERROR: write_failed"],
      ["warn", "Kill state NORMAL → DAY_STOP"],
    ]);
  });
  it("is quiet when nothing changed", () => {
    const a = snap({ trades: [trade({})] });
    expect(diffSnapshots(a, a)).toEqual([]);
  });
  it("warns when the bot goes stale", () => {
    const out = diffSnapshots(snap({}), snap({ liveness: { state: "stale", age_s: 90, label: "NOT RUNNING" } }));
    expect(out[0]?.title).toBe("Bot stale");
  });
});
