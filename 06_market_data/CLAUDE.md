# Step 06 — Market data: the market view, freshness and closed bars

**Mission.** Give the strategy and risk layers one picture of the market for each symbol. That picture must be consistent, aware of how fresh each feed is, and built only from bars whose quality is known:
- quotes (L1), mark, index and funding;
- product trading status and system/maintenance status;
- freshness clocks;
- the price-integrity (index divergence) guard;
- the **ClosedBarResolver**, which decides for every closed 1h/4h bar whether it is final and usable, or skipped.

**Where it sits.** This is a pure package. It consumes decoded market events from step 05, emits `FetchClosedBar` commands that the executor (13) runs, and receives `ClosedBarFetched` results back. It is read by 10, 11, 13, 14 and 15.

## Why this is a separate part

- **The trading decision depends on bar quality.** Ruling D3: decisions use the REST-fetched closed bar, which is the same source the backtest uses, so parity holds by construction. The WS-built bar serves as the trigger and a cross-check.
- **Its failure mode is distinct:** stale data and forming-bar confusion. It is pure and property-testable.
- **Debate outcome:**
  - The Trader originally wanted WS-built bars to drive decisions. He conceded D3 with three conditions, made exact below.
  - The full `ob_updates` order book was **removed from v1** (J§2.4 change 4), because S1 has no consumer for it.

## Prerequisites

- `02_domain` green: `Bar`, the events, `bars.py` rules, `FetchClosedBar`.
- Recorded candle and `ob_l1` frames in `testkit/payloads`.

## What to build

Package `deltabot.market_data`. It is pure: no clock reads, so every method takes `now_ns`.

### `MarketState`

- `apply(ev: Event) -> None`. It ignores a quote whose `exch_ts` is older than the one already held.
- Readers:
  - `quote(sym) -> Quote | None`, which is `None` before the first data arrives.
  - `mark(sym)`
  - `index(sym)`
  - `funding(sym) -> (rate, next_funding_ts_us)`
- `age_s(sym, feed, now_ns)` measures age from `recv_ns`, **not** the exchange timestamp.
- `is_fresh(sym, now_ns) -> bool` uses these thresholds (J§3.7.2):
  - mark ≤ 6 s (mark is published every 2 s);
  - `ob_l1` ≤ 10 s, because an unchanged `ob_l1` publishes only every ≤ 5 s (§11.6).
- `index_divergence(sym) -> Decimal`, computed as |last traded − index| / index. Entries are blocked when it is > 1%.

### `ProductStatusBook`

- `trading_status(sym)`: one of `operational`, `disrupted_cancel_only`, `disrupted_post_only`.
- `system_status()`: `live`, `maintenance`, `api_fallback` or `degraded_mode`. The last two are treated as live.
- `maintenance_window() -> (start_us, finish_us) | None`
- `minutes_to_maintenance(now_ns)`, used for the 30-minute block.
- `auction_ended_clean_bars(sym) -> int`, which counts only clean closed bars since the last auction or maintenance. Entries need ≥ 2 (§15).

### `BarAssembler`

- `on_candle_tick(ev) -> list[Event]` emits `BarRolled` exactly once per new `cst`, together with the WS-built `Bar`.
- WS-built bar flags:
  - `continuous=False` if a reconnect or a gap of more than 15 s happened inside the hour;
  - `dirty=True` if there was a gap of more than 60 s, or the bar overlaps a maintenance window or an auction.
- Duplicate ticks are ignored, and so is a stale `cst` that arrives after a newer one.

### `ClosedBarResolver`

This is J§3.3 implemented exactly.

1. **Trigger.**
   - A new `cst` for a traded symbol produces `BarRolled`.
   - If no rollover is seen by close + 10 s (a quiet market), the 1 Hz `Tick` produces it.
2. **Fetch.**
   - Issue `FetchClosedBar` for each needed series (`BTCUSD`, `MARK:BTCUSD`, `ETHUSD`, `MARK:ETHUSD`).
   - Window: `start = bar_start − 3×res`, `end = bar_start + 2×res`, so the forming bar is included.
   - Retries at close + 5, 15, 30, 60 and 90 s.
3. **Finality.** A fetched bar is final if the response contains the next bar (time = bar_start + res). It is also final if it was fetched at ≥ close + 5 s **and** its OHLC equals the WS-built bar exactly.
4. **Deadline at close + 90 s.**
   - Use the WS-built bar **only if** it is `continuous` and not `dirty`.
   - Otherwise emit `BarSkipped(reason)`.
5. **Cross-check.**
   - A WS vs REST difference of more than 1 tick in any OHLC value is logged.
   - More than 3 such differences in one UTC day raise an alert. The counter resets at 00:00 UTC.
6. **4h bars.**
   - Fetched the same way, at the 00, 04, 08, 12, 16 and 20 UTC boundaries.
   - **Never aggregated locally from 1h bars.**
7. **Dirty bars** carry a no-entry flag. Exits and trailing still run.

**Exactly one outcome per bar.** Each bar start produces exactly one final `BarClosed` or one `BarSkipped`. A REST bar that arrives after the skip never produces a second decision.

### `BarHistory`

- Ring buffers per (series, res), capacity 300.
- Warm-up from REST is sorted ascending, with the forming bar dropped (§7.1, §24.2 #3).
- Live bars are de-duplicated against the warm-up overlap.

### Scripts

`scripts/bar_parity_probe.py`, which runs against demo for 24 h and compares the WS-built and REST bars for 4 series.

## How to build

- Pure Python with `bisect`. No numpy.
- Use the `BarScript` DSL from testkit, for example `"13:00:00.3 newcst; 13:00:05 fetch(next=yes)"`.
- **Reference sections:**
  - §7.1: candles (newest-first, forming bar, `time` = open time in seconds)
  - §11.6: `ob_l1`, `mark_price`, `candlestick` (`cst`), `funding_rate`, `spot_price`, `system_status`, `product_updates`
  - §15: maintenance and auctions
  - §24.2 #1–#3, #11 (REST tickers cached 5 s), #14, #15
- **Pitfalls:**
  - Bar `start_us` is in µs; REST `time` is in seconds.
  - The bar at UTC midnight.
  - Never treat the forming bar as final.

## Interfaces exposed to later steps

- `MarketState`, `ProductStatusBook`, `BarAssembler`, `ClosedBarResolver`, `BarHistory`.
- The resolver API:
  - `on_rolled(ev, now_ns) -> list[Command]`
  - `on_fetched(ev, now_ns) -> list[Event]`
  - `on_tick(now_ns) -> list[Command | Event]`

## What to test

**[pre]:** one test per J§3.3 rule, the freshness boundary tests, and `test_exactly_one_outcome_per_bar`.

### `test_market_state.py`

- `test_mark_fresh_at_5_999s_stale_at_6_001s`
- `test_ob_l1_fresh_at_9_999s_stale_at_10_001s`
- `test_age_uses_recv_ns_not_exch_ts`
- `test_older_exch_ts_quote_ignored`
- `test_index_divergence_1pct_boundary`
- `test_funding_rate_and_next_ts`
- `test_quote_none_before_first_data`
- `test_rest_ticker_never_feeds_freshness` [ref §24.2#11]: a REST ticker value, CDN-cached up to 5 s, never resets any freshness age; only WS events do

### `test_product_status.py`

- `test_trading_status_cycle_operational_cancel_only_post_only_operational`
- `test_maintenance_window_parsed`
- `test_auction_ended_bars_counts_only_clean_closed_bars`
- `test_system_status_values`

### `test_bar_assembler.py`

- `test_new_cst_emits_BarRolled_once`
- `test_duplicate_candle_tick_no_double_roll`
- `test_stale_cst_after_newer_ignored`
- `test_reconnect_inside_hour_sets_continuous_false`
- `test_gap_gt_60s_sets_dirty`
- `test_bar_spanning_maintenance_dirty`

### `test_closed_bar_resolver.py`

- Rule 1:
  - `test_rolled_fetches_traded_and_MARK_series`
  - `test_quiet_market_timer_emits_rolled_at_close_plus_10s`
- Rule 2:
  - `test_fetch_window_start_minus_3res_end_plus_2res`
  - `test_retry_schedule_5_15_30_60_90`
- Rule 3:
  - `test_final_when_next_bar_present`
  - `test_final_when_fetched_ge_close_plus_5s_and_ohlc_equal`
  - `test_not_final_when_ohlc_differs_by_1_tick`
- Rule 4:
  - `test_deadline_90s_uses_continuous_ws_bar`
  - `test_deadline_90s_skips_noncontinuous_with_BarSkipped_reason`
- Rule 5:
  - `test_crosscheck_gt_1_tick_logged`
  - `test_fourth_mismatch_in_utc_day_alerts_counter_resets_at_midnight`
- Rule 6:
  - `test_4h_boundaries_00_04_08_12_16_20`
  - `test_4h_never_aggregated_from_1h`
- Rule 7:
  - `test_dirty_bar_carries_no_entry_flag`
- Robustness:
  - `test_late_REST_bar_after_skip_does_not_produce_second_decision`
  - `test_duplicate_ClosedBarFetched_idempotent`
  - `test_bar_at_utc_midnight`

### `test_resolver_property.py`

`test_exactly_one_outcome_per_bar`. Hypothesis generates arbitrary interleavings of:
- `BarRolled`;
- `ClosedBarFetched`, which may be complete, missing the next bar, have different OHLC, be empty, or be an error;
- `Tick`;
- reconnects and gaps.

The resolver must produce exactly one outcome per bar, and never a decision after the deadline.

### `test_bar_history.py`

- `test_warmup_sorted_ascending_forming_dropped`
- `test_live_bar_dedup_against_warmup_overlap`
- `test_ring_capacity_300`

### `live_demo/test_bar_parity_probe.py`

Marked `slow` and `live_demo`; runs for 24 h.

## Definition of done / exit gate

- `test_exactly_one_outcome_per_bar` passes at 10,000 examples.
- Freshness flags flip on the first 1 Hz tick after the threshold, i.e. within ≤ 1 s.
- **24 h probe:** 24/24 bars are equal for each of the 4 series (traded and MARK, for BTC and ETH). Any mismatch must carry a journaled gap id.
- Mutation score ≥ 90% on `ClosedBarResolver`.
- `MarketState.apply` p99 ≤ 20 µs.
- Line coverage ≥ 95%, branch ≥ 90%.
- Artifact: `reports/gates/06_<UTC>.json`.

## Red flags

- The resolver reads a clock instead of taking `now_ns`.
- The probe report says "explained" with no gap id.
- A skipped bar later produces a decision.
- The freshness threshold uses the exchange timestamp.
- 4h bars are aggregated from 1h bars.

## Out of scope

- Order book depth: `ob_updates` and `ob_l2` are not used in v1.
- Trades prints.
- Indicators: step 14.
- Running the REST fetch: the executor (13) and the reconciler/fetch io do that.

## References

- `../brainstorm/07_judge_final_plan.md`: §3.3 (D3), §3.7.2–§3.7.3, §4 "06_market_data", §5.4
- `../brainstorm/08_tester_strategy.md`: §2.7
- `../brainstorm/06_quant_trader_signoff.md`: D3
- `../DELTA_DEMO_BOT_REFERENCE.md`: §7.1, §11.6, §15, §19 (Data), §24.2
