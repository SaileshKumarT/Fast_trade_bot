# Step 12 — Sim: the simulated exchange

**Mission.** Build **one** simulator of the Delta demo exchange, faithful enough to serve three roles:
1. **The test double for the OMS** (13). It is used in stateful property tests.
2. **The chaos-test exchange** for the full runtime (99). It runs in virtual time with injectable faults.
3. **The backtest fill engine** (16). It uses a bar-level fill mode identical to the research screen.

It answers with real Delta error codes, models every behaviour recorded in reference §24.5, and is fully deterministic for a given seed.

**Where it sits.** The pure `SimExchange` depends only on 01 and 02. The `io` adapters let the async runtime and separate processes talk to it:
- `SimRestAdapter` implements `RestPort`;
- `SimStreams` implements both stream ports;
- `SimHttpServer` exposes it over loopback HTTP.

## Why this is a separate part

- **Judge change 1 (J§2.4).** The joint proposal had two fakes: a "scripted fake" for the OMS and a later `SimExchange` built after the engine. Two fakes drift apart, and the most bug-prone part would then be validated against the weaker one. One simulator, built early, depends only on the domain contracts.
- **The sim is a hypothesis about the exchange.** Every behaviour is a row in `SIM_FIDELITY.md` with its demo status. Its conformance tests use **recorded demo outcomes** as their oracle, never the sim author's belief (Tester §2.13).

## Prerequisites

- `01_foundation` and `02_domain` must be green.
- The testkit payload library (from capture C0) must exist, because it holds the oracles.
- This step can start right after 02, in parallel with 03–11.

## What to build

Package `deltabot.sim`.

### 1. `SIM_FIDELITY.md` (write first)

One row per behaviour: (behaviour, § citation, demo status `VERIFIED <date>` / `ASSUMED` / `UNKNOWN`, test name).

**Rule:** no safety gate in 13 or 99 may rely on an `ASSUMED` row unless the OMS is also tested under the conservative alternative.

### 2. `SimExchange(instruments, fee_model, fill_model, latency_model, leg_sizing, flags, seed)`

This class is synchronous and deterministic. It uses a seeded `random.Random` and never touches global random state.

**Interface:**
- `submit(cmd: Command, now_ns) -> list[Event]`: acks, rejects and WS-like events, each with a delivery time.
- `on_market(ev, now_ns) -> list[Event]`: triggers stops on **mark** and fills resting orders.
- `on_funding(now_ns) -> list[Event]`: funding every 8 h. A positive rate means longs pay.
- `snapshot() -> AccountSnapshot`
- `wallet_transactions()`: includes `commission` with a GST breakdown, `funding`, and `deposit` (a reload can be injected).

**Price, size and order handling** (§24.5):
- Off-tick prices are **truncated down** on both sides (54586.87 → 54586.8).
- A post-only order that would cross → `immediate_execution_post_only`.
- An IOC far from market → **HTTP 200**, `state:"cancelled"`, `cancellation_reason:"order_size_not_available_in_orderbook"`.
- A reduce-only order larger than the position fills only the position size; the position does not flip.
- Reduce-only when flat → `no_position_for_reduce_only`.
- A duplicate open cid → `duplicate_client_order_id`; reuse is allowed after the earlier order closes.
- A stop on the wrong side of mark → `immediate_execution_stop_order`.
- `max_orders_count_exceeded` at 100 open orders.
- `risk_limits_breached` with `context.max_allowed_order_size`.
- `insufficient_margin` with context fields `asset_symbol`, `available_balance`, `margin_mode`, `required_additional_balance`.

**Brackets and stops:**
- An attached bracket on an entry creates its legs on fill. The leg size follows `leg_sizing ∈ {"filled","order","on_full"}`; V1 decides which is real (G3).
- A bracketed entry while a position exists → `bracket_order_position_exists`.
- A second position bracket → `bracket_order_exists`.
- Amending a leg via `PUT /v2/orders {id, product_id, size, stop_price}` works. Via `PUT /v2/orders/bracket` it gives `open_order_not_found`.
- On a market close, position-bracket legs are removed, but **separately placed reduce-only stops stay pending** (orphans).

**Cancel-all and DMS:**
- `cancel_all` with `limit` only spares stops. Whether it also spares reduce-only limits is the flag `v6_reduce_only_limit_spared`.
- A firing DMS cancels **pending stops too**, with reason `cancelled_due_to_deadman_switch_trigger`.

**Fees and ordering:**
- GST-inclusive fees reproduce commission 0.03577878 on 60.642 notional.
- Event order for a market buy: `orders` create → `v2/user_trades` (with `po`) → `orders` delete (fill) → `user_trades` → `positions` create → `margins` ×2.
- The latency model can deliver WS **before** or **after** the REST ack.

**Flags settable from V-answers:** `ioc_with_bracket_allowed` (V3), `post_only_amend_cross` (V2), `amend_keeps_bracket` (V4), `sl_leg_visible_on_ws` (V5).

### 3. `FillModel` (pessimistic; QT-R b2)

| `fill_mode` | Behaviour |
|---|---|
| `"event"` (OMS and chaos) | Passive limit fills only when price trades **through** it by ≥ 1 tick. Taker slippage is 2 bp. Gap stops fill at the worse of stop and open, plus 0.1% |
| `"backtest_bar"` (G9, matches the screen exactly) | Entry fill = next bar open + 2 bp in the trade direction; a **miss** if that open is beyond `entry_price_cap`. Gap stops at the worse of stop and open, plus 10 bp. Taker 0.059% per side |

### 4. `FaultInjector`

Write and HTTP faults:
- write timeout after accept (the order exists; the caller gets `UnknownOutcome`)
- write timeout before accept (the order is absent)
- 5xx storm windows
- 429 with `X-RATE-LIMIT-RESET`

Stream faults:
- dropped WS message (sequence gap)
- duplicate delivery
- out-of-order delivery inside a window
- feed disconnect, or a half-open (silent) feed

Exchange and clock faults:
- maintenance: `system_status` maintenance → REST 503 → `disrupted_cancel_only` → `disrupted_post_only` (5–10 min) → `operational`, with an `se`/`seq_no` reset
- clock skew producing `expired_signature`
- loop stall, applied through the clock

### 5. io adapters

- `SimRestAdapter`: implements `RestPort` with the **same exceptions** as `DeltaRest`.
- `SimStreams`: implements the stream ports, with latency medians of 230 ms (REST) and 100 ms (WS) (§24.3).
- `SimHttpServer` (G5): a 127.0.0.1-only HTTP and WS front, used when `env="sim"` so separate processes (watchdog, kill CLI, supervisor) can reach the sim.

### 6. Port contract suite

In `testkit.port_contract`: abstract `RestPortContract` and `StreamPortContract` classes, run against **both** `SimRestAdapter` and respx-backed `DeltaRest`.

## How to build

**Rules:**
- Pure Python, seeded RNG, no wall clock.
- Every behaviour cites its § and has a fidelity row.
- After `13_execution` runs its demo scenario suite, run the same scenarios against the sim and compare terminal states.

**Reference sections:** §8 (orders, brackets, cancel-all, batch), §9 (states, self-trade), §10 (margin, fees, funding, liquidation), §11.7 (private events), §12 (codes), §14 (DMS), §15, §24.5 and §24.6 (all rows).

**Pitfalls:**
- A sim that never rejects.
- A sim that always delivers WS after REST.
- A hard-coded leg-sizing mode.
- Changing sim behaviour to make an OMS test pass without updating the fidelity row.

## Interfaces exposed to later steps

`SimExchange`, `FillModel`, `FaultInjector`, `SimRestAdapter`, `SimStreams`, `SimHttpServer`, and the flags listed above. `testkit.event_streams(seed, hostile)` (G19) is built on `SimExchange`.

## What to test

**Write first [pre]:** `test_fidelity_rows_all_have_tests`, the full conformance list, and `test_same_seed_same_event_stream`.

### `test_conformance.py`

Oracles come from `exchange_tests/results` and §24.5. Each test is tagged `ref`.

- **Price and size handling:**
  - `test_off_tick_truncated_down_both_sides`
  - `test_post_only_cross_rejected_immediate_execution_post_only`
  - `test_ioc_far_http200_cancelled_order_size_not_available`
  - `test_reduce_only_larger_than_position_fills_position_no_flip`
  - `test_reduce_only_flat_no_position_for_reduce_only`
- **Client order ids:**
  - `test_duplicate_open_cid_rejected`
  - `test_cid_reusable_after_close`
- **Brackets:**
  - `test_bracket_entry_legs_created_on_fill`
  - `test_bracket_entry_with_position_bracket_order_position_exists`
  - `test_second_position_bracket_bracket_order_exists`
  - `test_amend_leg_via_put_orders_ok`
  - `test_amend_leg_via_put_orders_bracket_open_order_not_found`
  - `test_position_bracket_legs_removed_on_market_close`
  - `test_separate_reduce_only_stops_left_pending_after_market_close`
- **Stops:**
  - `test_stop_wrong_side_immediate_execution_stop_order`
  - `test_stop_triggers_on_mark_not_last`
- **Cancel-all and DMS:**
  - `test_cancel_all_limit_only_spares_stops`
  - `test_cancel_all_limit_only_reduce_only_limit_per_V6_flag`
  - `test_dms_cancels_pending_stops_too`
- **Fees, funding and rejection context:**
  - `test_fee_gst_0_03577878`
  - `test_funding_every_8h_sign`
  - `test_risk_limits_breached_context`
  - `test_insufficient_margin_context_fields`
  - `test_max_orders_100`
  - `test_deposit_transaction_injected`

### `test_event_order.py`

- `test_market_buy_event_sequence_matches_recorded`
- `test_ws_before_rest_ack_by_latency_model`
- `test_rest_before_ws_also_producible`

### `test_fill_model.py`

- `test_passive_fill_only_on_trade_through_1_tick`
- `test_gap_stop_worse_of_stop_and_open_plus_10bp`
- `test_taker_slippage_2bp`
- `test_backtest_entry_fill_reference_equals_screen_rule`

### `test_leg_sizing_modes.py`

- `test_v1_mode_filled_size`
- `test_v1_mode_order_size`
- `test_v1_mode_on_full` (legs appear only when the entry is fully filled; matches `leg_sizing="on_full"`; renamed from `test_v1_mode_no_resize` in the tester review)
- `test_fill_mode_backtest_bar_matches_spec_rule`

### Ruling-driven sim behaviours (needed by 09, 11 and 99 tests; each also gets a `SIM_FIDELITY.md` row)

- `test_position_events_carry_liquidation_price_isolated_5x` (C3: about 19% from entry at 5x; demo BTC at 10x was about 9.8%, per §24.5)
- `test_fault_injector_liquidation_price_shift` (C3: drives the ratio below 3 and below 1.5)
- `test_positions_and_orders_carry_margin_mode_field` (C4)
- `test_cross_account_flag_reports_cross_and_set_margin_mode_switches_when_flat` (C4)
- `test_set_margin_mode_when_isolated_returns_same_margin_mode` (C4)
- `test_set_margin_mode_with_open_position_rejected` (C4; the bot must never rely on this). **Ruling D4:**
  - Its `SIM_FIDELITY.md` row stays **`ASSUMED`**. The sim models the fail-closed branch: the change is rejected with `trading_not_allowed_on_current_margin_mode` (§10.1).
  - **No demo probe.** Probing would mean attempting a margin-mode switch with a live position, and if the exchange accepted it, the account's risk would change mid-position.
  - The safety does not depend on this row. It depends on the guard in 99, `test_startup_never_calls_set_margin_mode_with_open_position_or_orders`, which must be green at I1 and at M7.
  - If the real behaviour is ever observed incidentally, record it in reference §24 and update the row.
- `test_trading_preferences_returns_user_id` (C4) (G9): next open + 2 bp; a miss if the open is beyond the cap; gap stop at worse of stop/open + 10 bp; taker 0.059%

### `test_fault_injector.py`

- **Write and HTTP faults:**
  - `test_write_timeout_after_accept_order_exists_caller_gets_UnknownOutcome`
  - `test_write_timeout_before_accept_order_absent`
  - `test_5xx_storm_window`
  - `test_429_with_reset_header`
- **Stream faults:**
  - `test_dropped_ws_message_produces_seq_gap`
  - `test_duplicate_ws_delivery`
  - `test_out_of_order_ws_delivery`
  - `test_feed_disconnect`
- **Exchange and clock faults:**
  - `test_maintenance_status_events_and_503`
  - `test_auction_post_only_no_matching`
  - `test_clock_skew_produces_expired_signature`
  - `test_loop_stall_via_clock`

### `test_determinism.py`

- `test_same_seed_same_event_stream` (SHA-256 of a 10,000-step run)
- `test_different_seed_differs`
- `test_global_random_state_irrelevant`
- `test_pythonhashseed_0_vs_1_same_hash` (run as a subprocess)

### Other tests

- The port contract suite, green for both adapters.
- `test_adapter_latency.py`: `test_rest_median_230ms_ws_100ms_within_10pct` (seeded, 5,000 samples).
- `test_sim_http_server.py`: `test_loopback_only`, `test_same_behaviour_as_in_process`.
- After 13: `test_demo_sim_parity.py::test_demo_scenarios_terminal_states_equal`.

## Definition of done / exit gate

- Every `SIM_FIDELITY.md` row has a green test and a demo status.
- Determinism tests are green, and the port contract suite is green for both adapters.
- Mutation score ≥ 85% on matching, stop-trigger and bracket logic.
- Speed ≥ 50,000 events/s, so a 3-year backtest runs in seconds.
- Coverage ≥ 95% line on the pure code.
- Artifact: `reports/gates/12_<UTC>.json`.
- When V-answers arrive (step 13, M5), the flags and fidelity rows are updated to `VERIFIED`.

## Red flags

- The sim never rejects.
- The sim always sends WS after REST.
- Leg sizing is hard-coded.
- The sim was edited to make a test pass without updating the fidelity row.
- The sim uses wall time.

## Out of scope

- Order-book microstructure and queue position: demo fills are not realistic anyway (§16).
- Options and batch orders.
- Liquidation and ADL. They are modelled only as injectable fills with `fill_type` `liquidation`/`adl`, so the LOCK can be tested.

## References

- `../brainstorm/07_judge_final_plan.md`: §2.4 (change 1), §4 "12_sim", §5.6
- `../brainstorm/08_tester_strategy.md`: §2.13, §3.1
- `../brainstorm/10_judge_addendum.md`: G3, G5, G9, G19
- `../DELTA_DEMO_BOT_REFERENCE.md`: §8, §9, §10, §11.7, §12, §14, §15, §24.3, §24.5, §24.6
