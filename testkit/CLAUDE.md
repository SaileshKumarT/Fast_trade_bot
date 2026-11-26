# testkit — shared, dev-only test infrastructure (unnumbered)

**Mission.** One home for all test code that more than one step needs. Without it, copies drift and every step builds its own, weaker fake (addendum G1). It holds:
- virtual clocks and sleepers;
- builders and hypothesis strategies;
- the recorded-payload library and its scrubber;
- the hostile fake WebSocket server;
- the port contract suite;
- causal event streams;
- the chaos tooling, `assert_safe`, and the gate and progress runners.

**Where it sits.** Package `deltabot.testkit` in distribution `deltabot-testkit`, at `testkit/src/deltabot/testkit/`. `scripts/dev_install.ps1` installs it right after `02_domain`. **No production `deltabot.*` package may import it**; import-linter enforces this.

## Why this is a separate part (and why it is unnumbered)

The rule for a numbered step (J§2.3) is that it owns a trading risk or isolates a failure domain. testkit owns neither. Its reason to exist is reuse. So it gets no trading gate and no number. It is built **incrementally**, alongside its first consumer. The self-tests of each piece must be green before the consuming step can pass its own gate.

## Build schedule (piece → built with → first consumer)

| Piece | Module | Built with | Used by |
|---|---|---|---|
| Virtual time | `clocks.py`: `ManualClock(now_ns, mono_ns)` with `advance(s)`, `jump_wall(s)`; `VirtualSleeper`; `VirtualTimeLoop` (asyncio loop whose `time()` is the `ManualClock`) | 01 | 03, 04, 05, 11, 13, 15, 99 |
| Builders | `builders.py`: `make_instrument`, `make_order`, `make_fill`, `make_bar`, `make_target_risk`, `BarScript` DSL (`"13:00:00.3 newcst; 13:00:05 fetch(next=yes)"`) | 02 | all |
| Hypothesis strategies | `strategies.py`: `instruments()` (ticks 0.1/0.05/0.01; cv 0.001 BTC / 0.01 ETH), `prices(inst)`, `intents(inst, mark)`, `amend_sequences(side)`, `ohlc_frames(valid=True)` | 02 | 02, 06, 10, 13 |
| Recorded payloads | `payloads/` library + `payloads.py` loader + `scrubber.py` + `quirks.py` (list of every §24.2 row #1–#25, every §24.5 "bot must handle" row and every §24.6 code) | capture session C0 (after 01, before 05 decoders) | 04, 05, 07, 12 |
| Fake WS server | `fake_ws.py`: `FakeDeltaWs` (scriptable hostile server on `websockets.serve`) | 05 | 05, 99 |
| Process harness | `proc.py`: spawn and kill (`Popen.kill` = TerminateProcess), pipes, `CREATE_NEW_PROCESS_GROUP` + `CTRL_BREAK_EVENT` | 03 | 03, 11, 99 |
| Port contract | `port_contract.py`: abstract `RestPortContract`, `StreamPortContract` run against `SimRestAdapter` **and** respx-backed `DeltaRest` | 12 | 12, 04 |
| Causal streams | `event_streams(seed, hostile: bool)`, built from seeded `SimExchange` runs (G19) | 12 | 15 |
| Journal fixtures | `journals.py`: `build_journal(days, seed, *, deposits, naked_episode, broken_why_link) -> Path`. It runs a seeded `SimExchange` through the real engine into a real on-disk journal. Named fixtures: `golden_journal_7d` (seed 7), `journal_30d` (seed 30), `empty_journal` | 15 | 17, 18, 99 (I9) |
| Chaos | `chaos.py`: `FaultyRestPort`, `FaultyStream` (`drop()`, `silence()`, duplicate, reorder, delay), fault-plan TOML loader, `BotProcess.kill9()`, `psutil` suspend/resume, phase seeding | 99 | 99 |
| Oracles | `assert_safe.py` (SAFE-1…SAFE-8, see below), `acceptance_helpers.py` | 99 | 99, 17 |
| Gate and progress | `gate.py` (`python -m deltabot.testkit.gate --step NN`), `progress.py` (`python -m deltabot.testkit.progress`) | 01 (skeleton), grows | all |
| Live-demo session | `demo_session.py` fixture + `scripts/demo_sweeper.py` | 04 | 04, 05, 08, 11, 13, 99 |

## What to build (details)

### Payload library (G2, G15)

**Layout**
- `testkit/payloads/rest/<endpoint>/<case>.json`
- `ws_public/<channel>/<case>.json`
- `ws_private/<channel>/<case>.json`
- `sequences/<name>.jsonl`: ordered frames with relative ms offsets, e.g. `market_buy_24_5.jsonl`

**Envelope**
```json
{"meta": {"source", "captured_utc", "endpoint", "http_status", "headers": {...}, "scrubbed": true},
 "raw": "<exact text received>"}
```
The body is stored as a **raw string** and parsed only by the production `json_loads`. This preserves `"1.43224E+6"`, number-vs-string types, and the case-distinct keys `R` and `r` in `v2/user_trades`.

**Scrubber**
Replaces with fixed placeholders:
- `user_id` (the demo account id)
- `meta_data.ip`
- every IPv4/IPv6 literal
- key fingerprints

`test_payloads_scrubbed` runs in the `fast` profile and in the pre-commit hook.

**Ruling C9.**
- The pre-commit hook runs `scripts\test.ps1 -Profile fast` **from the root**, so `testkit/tests` always runs.
- Every step gate artifact also records the testkit self-test result.

**Capture session C0**

Script `exchange_tests/capture_payloads.py`, in the existing `Suite` style:
- Reuses the verified `exchange_tests/common.py` signer.
- Attended, ≤ $0.50 fees, 1 contract.
- Must record:
  - at least one frame per (v1 channel, action) — snapshot, create, update, delete;
  - at least one error body per reproducible §24.6 code;
  - the §24.5 market-buy sequence;
  - a mark-triggered stop trigger-and-fill sequence (V7), **attempted opportunistically** (ruling C7):
    - place the stop about 0.3% from mark on the exerciser symbol;
    - give up after 30 min;
    - if it is not captured, 13 demo scenario 4 captures it before M5.

**Marker `pending_fixture(until="Mn")` (ruling C7).**
- It is the only skip reason allowed on a protected test.
- The test is counted as "written, not green".
- The gate scan fails once milestone `Mn` has been reached.

Every later `live_demo` session also appends scrubbed captures.

**Coverage gate (M2)**
- 100% of (v1 channel, action) pairs
- ≥ 1 success body per `RestPort` endpoint
- ≥ 15 distinct error bodies

### `FakeDeltaWs`

Scriptable per test. It can:
- delay or omit heartbeats (5 s cadence by default);
- reply to `key-auth` with any failure code;
- per-channel subscription errors;
- the whole-message reject `{"type":"error","message":"Subscription forbidden: Invalid channel array"}`;
- close with 1000, 1006 or 1011;
- abruptly reset TCP;
- go half-open (keep the socket open, send nothing);
- replay a recorded sequence with its timing;
- count connects.

### `assert_safe(run)`

The universal chaos oracle. It is checked at the end of a run and at every simulated second after a 15 s grace period.

The checks are named **SAFE-1…SAFE-8**. They were called S1–S8 in early drafts, which collided with strategy S1 and demo scenarios S1–S8; never use that form.

| Check | Condition | Invariant |
|---|---|---|
| SAFE-1 | Every open position has exactly one pending, reduce-only, mark-triggered stop, with size == \|position\| | INV-1/2 |
| SAFE-2 | 0 duplicate orders: one HTTP send per cid, one live order per intent | INV-5 |
| SAFE-3 | The stop-price history per position is monotone in the tightening direction | INV-3 |
| SAFE-4 | 0 stop cancels while that position was open | INV-4 |
| SAFE-5 | Every cid was durable before it was sent | INV-6 |
| SAFE-6 | Transient causes: entries allowed again ≤ 120 s after the cause clears. Non-transient causes: KillState and cause are journaled | — |
| SAFE-7 | The journal replays byte-identically | INV-11 |
| SAFE-8 | Only designed exit codes (0, 1, 2); no unhandled exception except the designed exit 1 | — |

### Root fixtures

Provided via the root `conftest.py`, which imports from testkit:
- `manual_clock`
- `sleeper`
- `instruments_demo`: BTCUSD 84 (tick 0.1, cv 0.001), ETHUSD 1699 (tick 0.05, cv 0.01), from a recorded `/v2/products` snapshot
- `tmp_journal`: real-disk SQLite
- `respx_delta`
- `fake_ws`
- `sim_exchange(seed)`
- `runtime_sim(seed, fault_plan)`
- `demo_session`

Step conftests may compose these fixtures but not redefine them.

### `demo_session` (live-demo safety)

**Opt-in.** Needs `-m live_demo` **and** `--live-demo` **and** `DELTABOT_LIVE_DEMO=1`.

**Preflight** — any failure aborts the session before a single write:
- `env == "demo"`, and every URL is on `*.testnet.deltaex.org`;
- the key fingerprint is printed, never the key;
- `var/bot.lock` is free;
- every test product (BTCUSD, ETHUSD, exerciser symbol) is flat with 0 orders;
- the wallet balance, commission cursor and `rate_quota` are recorded;
- the sweeper has run.

**Budgets** — when one is exhausted, the remaining live tests are skipped with reason "budget":

| Budget | Limit |
|---|---|
| Fees (summed from wallet `commission` transactions since session start; checked before each order) | ≤ $2.00 |
| Order placements | ≤ 80 |
| Size | 1 contract (2–3 only for V1 / partial-close probes) |
| Concurrent position | ≤ 3 contracts per symbol |
| REST weight | ≤ 5,000 per 5 min |
| WS connects | ≤ 30 |
| USD balance | Abort if < $150. Tests never trigger a wallet reload (U-Q1) |

**Test cids** use the prefix `tst` + a 6-char run id.

**Cleanup layers**
1. No naked test position, ever: a bracket or a stop is placed first.
2. Per-test finalizer.
3. Session finalizer: `cancel_all(limit, stop, reduce_only)` on test products, then verify empty, retried 3× at 2 s intervals.
4. `atexit` plus a `SIGBREAK` handler.
5. `scripts/demo_sweeper.py --prefix tst`.
6. `test_zz_session_left_clean`.

**Records**
- Spend is appended to `reports/demo_spend_ledger.csv`.
- Results go to `exchange_tests/results/live_demo_<UTC>.json`.

### Gate runner `gate.py`

Runs, in order:
1. ruff
2. mypy (strict on pure packages)
3. lint-imports
4. step tests with the `gate` hypothesis profile (10,000 examples, `derandomize=True`)
5. coverage
6. cosmic-ray on the step's critical modules
7. `scripts/exchange_drift.py` (if the step touches the exchange)
8. `test_quirk_traceability_complete`, in report mode for every step and enforcing at the M2 gate (≥ 90%) and the M5 gate (100%)
9. a scan for skip/xfail markers on `property`, `chaos`, `replay` or `inv`-tagged tests; any found fails the gate

It refuses to run on a dirty tree. It writes `reports/gates/<step>_<UTC>.json` with:
- git SHA
- test counts by marker
- coverage
- mutation score
- hypothesis profile and seed
- performance numbers
- red flags

### `progress.py`

Builds `reports/PROGRESS.md` from:
- the gate artifacts;
- the JUnit XML;
- the **planned** named-test list.

**Planned list.** It is the union of every `test_*` name in:
- each step's `CLAUDE.md` "What to test" section (the binding list per step);
- `brainstorm/08_tester_strategy.md` §2–§5 and §9;
- `brainstorm/10_judge_addendum.md`.

Each name is attributed to the step whose `CLAUDE.md` lists it. A name found only in 08 or the addendum is reported as **"planned but not in any CLAUDE.md"**. That is a documentation defect and is shown in the headline.

Names ending in `_*` are prefixes; any test with that prefix counts.

**Output.** Planned vs written vs green per step, and the milestone status NOT STARTED / RED / AMBER / GREEN.

### Quirk-home table (authoritative input for `quirks.py`)

**How it works.**
- Every row of reference §24 has a home: an owning step plus the test that carries `ref("§24.x:<id>")`.
- `N/C` means **not consumed in v1**. Its "test" is the AST check proving that no runtime code uses the feature, so the row is still covered.
- When a step's test list names a test below, that test must carry the tag.

**§24.2 Docs vs reality**

| Row | Quirk | Home (step: test) |
|---|---|---|
| #1 | Candles max 4000, newest kept | 00: `test_pages_backwards_by_end_in_4000_row_windows` |
| #2 | REST rejects `12h` | 00: `test_rejects_12h_resolution_before_request`; 04: `test_candles_rejects_12h` |
| #3 | Newest first, forming candle included | 00: `test_sorts_ascending_and_drops_forming_bar`; 04: `test_candles_sorted_ascending_forming_flagged`; 06: `test_warmup_sorted_ascending_forming_dropped` |
| #4 | `/v2/trades` bare list | N/C: 04 `test_unconsumed_quirk_endpoints_absent` |
| #5 | `expired_signature` shape | 04: `test_expired_signature_retried_once_then_ClockSkew`, `test_skew_from_expired_signature_context` |
| #6 | Missing UA → 403 HTML | 04: `test_user_agent_on_every_request`, `test_html_403_cdn_is_fatal_config_raw_text_kept` |
| #7 | Wrong method → 403 HTML | 04: `test_html_403_cdn_is_fatal_config_raw_text_kept` (parametrised over the recorded UA-missing and wrong-method bodies) |
| #8 | 404 plain text | 04: `test_plain_text_404` |
| #9 | `bad_schema` with `schema_errors` | 04: `test_bad_schema_keeps_all_schema_errors`; 02: `test_classify_every_documented_code` |
| #10 | Unknown ticker → 200 `result: null` | 04: `test_ticker_result_null_returns_none` |
| #11 | REST ticker CDN-cached 5 s | 06: `test_rest_ticker_never_feeds_freshness` |
| #12 | WS heartbeat every 5 s | 05: `test_15s_receive_watchdog_triggers_reconnect` |
| #13 | Idle disconnect not observed | 05: `test_enable_heartbeat_sent_first` |
| #14 | `spot_price` number `p`, null `ts` | 05: `test_spot_price_numeric_p_null_ts_uses_recv_ns` |
| #15 | `candlestick` has `cst` | 05: `test_candlestick_has_cst`; 06: `test_new_cst_emits_BarRolled_once` |
| #16 | Private channel on public endpoint → whole-message reject | 05: `test_whole_message_reject_detected` |
| #17 | `mark_price` `"all"` drops connection | 05: `test_all_forbidden_for_mark_price_and_ticker_at_construction` |
| #18 | `ticker` `"all"` streams nothing | 05: same test as #17 |
| #19 | Same channel, different schema per endpoint | 05: `test_legacy_verbose_payload_on_private_rejected_or_ignored` |
| #20 | Legacy channels still stream | 05: same test as #19 |
| #21 | `cross` margin mode exists | Ruling C4: 11 `test_margin_mode_predicate_red_on_non_isolated_field`; 99 `test_startup_blocks_entries_if_margin_mode_not_isolated` |
| #22 | `/v2/settings` CDN-cached | 04: `test_uses_request_in_time_header_us`, `test_ignores_response_without_header_cached` |
| #23 | Demo has options, move options, spot | 99/I1: `test_products_traded_symbols_live_operational` |
| #24 | Ticker list ≤ 10 symbols | N/C: no multi-symbol ticker call; 04 `test_ids_chunked_by_10` covers the same 10-limit pattern for product ids |
| #25 | Candle timestamps must be seconds | 00: `test_start_end_are_seconds_not_ms`; 04: `test_candles_params_in_seconds` |

**§24.3 Practical difficulties**

| Row | Home |
|---|---|
| IP whitelisting / NAT64 | 04: `test_ip_not_whitelisted_reports_seen_ip_and_records_it`; 02: `test_fatal_config_set` |
| Windows Time stopped / skew | 04: `test_midpoint_formula`; 99: C12 |
| Skew from `request-in-time` on an uncached call | 04: `test_uses_request_in_time_header_us` |
| Latency 230 ms / 100 ms | 12: `test_rest_median_230ms_ws_100ms_within_10pct` |
| Stale REST tickers | 06: `test_rest_ticker_never_feeds_freshness` |
| Non-JSON error bodies | 04: `test_plain_text_404`, `test_html_403_cdn_is_fatal_config_raw_text_kept` |
| One bad channel kills a batch | 05: `test_one_channel_per_subscribe_message`, `test_subscription_error_detected` |
| Silent bad symbols | 05: `test_first_data_10s_alarm_for_silent_symbol` |
| `"all"` unreliable | 05: `test_all_forbidden_for_mark_price_and_ticker_at_construction` |
| Mixed numeric types | 01: `test_D_from_float_goes_through_str`; 05: `test_user_trades_s_string_to_Decimal` |
| Scientific notation | 01: `test_D_scientific_notation`; 05: `test_ob_l1_sizes_scientific_notation` |

**§24.5 Authenticated findings**

| Finding (id) | Home |
|---|---|
| `iso_timestamps` | 01: `test_from_iso_with_Z_and_microseconds` |
| `extra_fields` | 05/07: `test_unknown_fields_ignored` |
| `limit_price_0` | 02: `test_rejects_price_zero` |
| `off_tick_truncated` | 02: `test_round_price_matches_exchange_truncation_54586_87`; 12: `test_off_tick_truncated_down_both_sides` |
| `number_price_string_size` | 02: `test_prices_are_strings_on_tick`, `test_size_is_int` |
| `id_wins` | 02: `test_rejects_symbol_and_product_id`, `test_never_both_id_and_symbol` |
| `market_with_price` | 02: `test_rejects_price_on_market_order` |
| `3x_mark` | 02: `test_rejects_limit_beyond_5pct_of_mark` |
| `size_0` | 02: `test_rejects_size_0` |
| `size_1_5` | 02: `test_rejects_size_1_5` |
| `duplicate_cid` | 12: `test_duplicate_open_cid_rejected`, `test_cid_reusable_after_close` |
| `cid_33_chars` | 01: `test_cid_len_le_32_property`; 02: `test_rejects_cid_33_chars` |
| `enum_bad_schema` (fok, post-only only on gtc, several errors) | 02: `test_rejects_tif_fok`, `test_rejects_post_only_on_ioc`; 04: `test_bad_schema_keeps_all_schema_errors` |
| `stop_wrong_side` | 02: `test_rejects_stop_wrong_side_of_mark`; 12: `test_stop_wrong_side_immediate_execution_stop_order` |
| `post_only_cross` | 12: `test_post_only_cross_rejected_immediate_execution_post_only` |
| `reduce_only_flat` | 12: `test_reduce_only_flat_no_position_for_reduce_only` |
| `reduce_only_oversize` | 12: `test_reduce_only_larger_than_position_fills_position_no_flip` |
| `ioc_far` | 04: `test_ioc_cancelled_http200_is_not_error`; 12: `test_ioc_far_http200_cancelled_order_size_not_available` |
| `too_large` | 04: `test_risk_limits_breached_context_max_allowed_order_size_parsed`; 12: `test_risk_limits_breached_context` |
| `ws_before_rest` | 07: `test_market_buy_ws_before_rest`; 12: `test_ws_before_rest_ack_by_latency_model`; 13: `test_ws_event_before_ack_matched_by_cid` |
| `market_buy_sequence` | 07: `test_market_buy_all_causal_orderings_converge`; 12: `test_market_buy_event_sequence_matches_recorded` |
| `id_not_order_id`, `delete_action` | 05: `test_orders_id_field_is_id`, `test_orders_delete_fill_vs_cancel_by_state_and_reason` |
| `snapshots` | 05: `test_snapshot_replace_actions`; 07: `test_snapshot_replaces_delta_applies` |
| `user_trades_fields` (`s` string, `i`, `R`/`r`) | 05: `test_user_trades_s_string_to_Decimal`, `test_user_trades_case_sensitive_R_and_r`; testkit: `test_payload_raw_preserves_case_and_sci_notation` |
| `positions_delete` | 05: `test_positions_delete_size0_liq_null`; 07: `test_positions_delete_size_0_is_flat` |
| `margins_frequent` | 05: `test_margins_frequent_update` |
| `bracket_on_position_both_legs`, `bracket_order_exists` | 12: `test_second_position_bracket_bracket_order_exists` |
| `edit_leg` | 04: `test_amend_uses_put_v2_orders_with_id_product_id_size_stop_price`; 12: `test_amend_leg_via_put_orders_ok`, `test_amend_leg_via_put_orders_bracket_open_order_not_found`; 13: `test_trail_uses_put_v2_orders_id_product_id_size_stop_price` |
| `bracket_entry_with_position` | 12: `test_bracket_entry_with_position_bracket_order_position_exists` |
| `orphan_stops` | 12: `test_separate_reduce_only_stops_left_pending_after_market_close`; 13: `test_waits_for_rest_positions_flat_not_ws` |
| `cancel_all_filters` | 12: `test_cancel_all_limit_only_spares_stops`; 11: `test_default_body_cancel_limit_only`, `test_V6_limit_only_cancel_all_spares_stop_and_reduce_only_limit` |
| `close_all_user_id` | 04: `test_close_all_requires_user_id` |
| `page_size_50` | 04: `test_fills_page_size_le_50` |
| `max_10_product_ids` | 04: `test_ids_chunked_by_10` |
| `cancellation_reasons` (incl. DMS) | 05: `test_orders_delete_fill_vs_cancel_by_state_and_reason`; 12: `test_dms_cancels_pending_stops_too` |
| `wallet_tx_types` (commission + GST meta, deposit) | 08: `test_fees_equal_commission_transactions_with_gst`; 04: `test_wallet_transactions_deposit_type` |
| `quota_counts_up` | 04: `test_rate_quota_parsed_as_used_not_remaining` |
| `no_429_seen` | 04: `test_429_calls_limiter_on_429_with_reset_ms` (respx-only; 429 never recorded live) |
| `ip_in_meta` | testkit: `test_payloads_scrubbed` |
| `balance_198` | 10: `test_198_equity_3pct_btc_stop_skips_size_zero` |
| `change_margin` | N/C in v1 by ruling C3 (v1 never adds margin); 04 `test_unconsumed_quirk_endpoints_absent` |
| `margin_mode_subaccount` | 04 `test_set_margin_mode_sends_subaccount_user_id` (ruling C4) |
| `profile_works`, `tracker_equity` | N/C: 04 `test_unconsumed_quirk_endpoints_absent` |
| `positions_immediate` (`/v2/positions` authoritative) | 13: `test_waits_for_rest_positions_flat_not_ws`; 07: `test_position_source_priority_rest_over_ws_over_po` |

**§24.6 New error codes**

Every code is covered by 02 `test_classify_every_documented_code`. Behavioural homes:

| Code | Behavioural home |
|---|---|
| `bad_schema` | 04 `test_bad_schema_keeps_all_schema_errors` |
| `expired_signature` | 04 `test_expired_signature_retried_once_then_ClockSkew` |
| `negative_order_size` | 02 `test_rejects_size_0` |
| `duplicate_client_order_id` | 12 `test_duplicate_open_cid_rejected` |
| `order_not_found` | 04 `test_order_by_cid_not_found_http400_returns_none` |
| `open_order_not_found` | 04 `test_cancel_open_order_not_found_is_already_done`; 13 `test_open_order_not_found_on_cancel_resolves_then_done` |
| `immediate_execution_stop_order` | 02 `test_rejects_stop_wrong_side_of_mark` |
| `bracket_order_exists` | 12 `test_second_position_bracket_bracket_order_exists` |
| `bracket_order_position_exists` | 12 `test_bracket_entry_with_position_bracket_order_position_exists` |
| `same_margin_mode` | 04 `test_same_margin_mode_means_confirmed` (ruling C4; classified `ALREADY_DONE`) |
| `invalid_contract` | 02 only |
| `max_orders_count_exceeded` | 12 `test_max_orders_100` |
| `risk_limits_breached` | 04 `test_risk_limits_breached_context_max_allowed_order_size_parsed` |
| `insufficient_margin` | 12 `test_insufficient_margin_context_fields` |

## How to build

**Tools:** pytest, pytest-asyncio (strict mode), hypothesis, respx, psutil, websockets. Same Python as the bot: 3.14.7.

**Test layout rules:** no `__init__.py` under `tests/`; `--import-mode=importlib`.

**Pitfalls**
- A fake that is always polite proves nothing.
- Never parse payloads with a tool that case-folds keys. PowerShell `ConvertFrom-Json` breaks on `R`/`r`.

## Interfaces exposed

Everything in the table above. Production packages never import any of it.

## What to test

Each module has self-tests in `testkit/tests/`:
- `test_manual_clock_*`
- `test_virtual_sleeper_advances_without_real_time`
- `test_payloads_scrubbed`
- `test_payload_raw_preserves_case_and_sci_notation`
- `test_fake_ws_*` (each hostile behaviour)
- `test_event_streams_valid_by_construction`
- `test_assert_safe_detects_each_violation` (feed a synthetic run that violates each of SAFE-1…SAFE-8; every one must be caught)
- `test_virtual_time_loop_time_is_manual_clock`
- `test_payload_library_coverage_gate` (the M2 coverage numbers above, computed from the library index)
- `test_demo_sweeper_touches_only_tst_prefix_on_allowlisted_products` (respx; a non-`tst` order and a non-allowlisted product must be left untouched)
- `test_gate_refuses_dirty_tree`
- `test_gate_artifact_has_required_fields` (git SHA, counts by marker, coverage, mutation, hypothesis profile and seed, performance, red flags)
- `test_progress_counts_planned_written_green` (on a fixture repo, including the "planned but not in any CLAUDE.md" defect line)
- `test_pending_fixture_counts_written_not_green` (ruling C7)
- `test_gate_fails_when_pending_fixture_expired` (a test marked `until="M2"` fails the M2 gate scan; `until="M5"` passes M2 and fails M5)
- `test_pending_fixture_is_only_skip_allowed_on_protected_tests` (any other skip/xfail on a `property`/`chaos`/`replay`/`inv` test fails the gate)
- `test_gate_artifact_records_testkit_self_test_result` (ruling C9)
- `test_build_journal_deterministic_for_seed` (same seed → identical DB content hash; required for 18's golden snapshots)
- `test_golden_journal_7d_has_required_episodes` (≥ 1 deposit, ≥ 1 naked window, ≥ 1 broken TradeWhy link, exerciser and S1 trades)
- `test_quirk_traceability_complete` (run from the root; fails on any §24 row without a `ref`-tagged test; ≥ 90% at M2, 100% at M5)
- `test_fault_plan_refused_in_live`
- `test_demo_session_preflight_aborts_on_open_position`
- `test_budget_skips_when_exhausted`

## Definition of done

Each piece's self-tests are green before its first consumer's gate. There is no separate artifact: testkit results appear in each consuming step's gate artifact.

## Red flags

- A production import of `deltabot.testkit`.
- A fixture redefined in a step conftest.
- Payloads committed unscrubbed.
- `assert_safe` that cannot fail.
- `live_demo` tests that run without the env var.

## References

- `../brainstorm/08_tester_strategy.md` §3.1, §4.1, §7
- `../brainstorm/10_judge_addendum.md` G1, G2, G4, G7, G15, G19
- `../DELTA_DEMO_BOT_REFERENCE.md` §11, §24
