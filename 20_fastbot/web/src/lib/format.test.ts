import { describe, expect, it } from "vitest";
import { fmtDuration, fmtPct, fmtPrice, fmtUsd, num, shortCid, tickDecimals } from "./format";
import { nextDelay } from "../api/client";

describe("format", () => {
  it("num never yields NaN", () => {
    expect([num("1.5"), num(null), num(""), num("abc"), num(2)]).toEqual([1.5, null, null, null, 2]);
  });
  it("tick decimals", () => {
    expect([tickDecimals("0.5"), tickDecimals("0.05"), tickDecimals("1"), tickDecimals("0.0010"), tickDecimals(null)]).toEqual([1, 2, 0, 3, 2]);
  });
  it("prices follow the tick", () => {
    expect(fmtPrice("60748.25", "0.5")).toBe("60,748.3");
    expect(fmtPrice(null, "0.5")).toBe("—");
  });
  it("usd uses a real minus and optional plus", () => {
    expect(fmtUsd("-1.234", 2)).toBe("−$1.23");
    expect(fmtUsd(2, 2, true)).toBe("+$2.00");
    expect(fmtUsd(0, 2, true)).toBe("$0.00");
  });
  it("percent", () => {
    expect(fmtPct(0.0123)).toBe("+1.23%");
    expect(fmtPct(-0.5, 1)).toBe("-50.0%");
    expect(fmtPct(null)).toBe("—");
  });
  it("durations", () => {
    expect([fmtDuration(5), fmtDuration(75), fmtDuration(3700), fmtDuration(90000)]).toEqual(["5s", "1m 15s", "1h 1m", "1d 1h"]);
  });
  it("cid shortening keeps the unique tail", () => {
    expect(shortCid("dbt0tp4mtd000000")).toBe("dbt0…000000");
  });
});

describe("poll backoff", () => {
  it("fast when visible, slow when hidden, capped exponential on failure", () => {
    expect(nextDelay(0, false)).toBe(2000);
    expect(nextDelay(0, true)).toBe(15000);
    expect([1, 2, 3, 4, 9].map((f) => nextDelay(f, false))).toEqual([4000, 8000, 16000, 30000, 30000]);
  });
});

import { fromQuery } from "../hooks/usePrefs";

describe("deep links", () => {
  it("accepts known values and ignores the rest", () => {
    expect(fromQuery("?theme=light&tab=trades&tf=15m&series=mark&symbol=ETHUSD&tz=utc")).toEqual({ theme: "light", tab: "trades", timeframe: "15m", series: "mark", symbol: "ETHUSD", tz: "utc" });
    expect(fromQuery("?tf=4H")).toEqual({ timeframe: "4h" }); // v1 links keep working
    expect(fromQuery("?theme=pink&tab=<x>&symbol=../etc")).toEqual({});
  });
});
