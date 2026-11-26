# Step 05 — WS: WebSocket lifecycle and decoders

**Mission.** Keep the two Delta WebSocket connections alive and honest, and turn every frame into a domain `Event`:
- **public**: `wss://socket-ind-pub.testnet.deltaex.org`, for market data;
- **private**: `wss://socket-ind.testnet.deltaex.org`, for account data after `key-auth`.

This part owns connection lifecycle, the heartbeat watchdog, auth, one-channel-per-message subscriptions, subscription-error detection, backoff, the connect budget, sequence tracking, and the schema-per-endpoint decoders. It never decides what a message *means* for trading.

**Where it sits in the bot.** It is an I/O adapter implementing `PublicStreamPort` and `PrivateStreamPort` from `02_domain`. Its events flow to the sequencer (15).

## Why this is a separate part

- **The WS failure domain is a stream lifecycle, not request/response** (SD-R c1). The failure modes are:
  - silent stalls and half-open sockets;
  - a single bad channel rejecting the whole subscribe message;
  - the same channel name producing different schemas on each endpoint;
  - silent bad symbols;
  - sequence gaps;
  - the 150-connects-per-5-min limit.
- **Its test double differs from REST.** It is a scriptable hostile fake WS server plus recorded frames, not respx.
- **Debate outcome.** The Trader's single "gateway" part was split; he conceded.

## Prerequisites

- `01_foundation` green: `json_loads` (Decimal), `Clock`, `Sleeper`, logging.
- `02_domain` green: `Event` types, `SequenceGap`, `ConnectionState`.
- **Payload capture session C0 done (G2).** `exchange_tests/capture_payloads.py` has filled `testkit/payloads/ws_public` and `ws_private` with at least one raw frame per (v1 channel, action): snapshot, create, update, delete. This includes the full §24.5 market-buy sequence. C0 also attempts the mark-triggered stop trigger-and-fill sequence (V7) opportunistically, for at most 30 min; ruling C7 says it is not required for M2. The decoders are written **against these frames**, not hand-written ones.
- `testkit.fake_ws.FakeDeltaWs` is built in this step if it does not exist yet; it lives in `testkit/`.

## What to build

Package `deltabot.ws`.

### `connection.py`

**Constructor and state**

```python
WsConnection(url, *, name: Literal["public", "private"], auth: WsAuth | None,
             subscriptions: list[ChannelSub], on_event: Callable[[Event], None],
             budget: ConnectBudget, clock: Clock, sleeper: Sleeper)
```

- `async run_forever() -> NoReturn`
- `state ∈ {DISCONNECTED, CONNECTING, AUTHENTICATING, SUBSCRIBING, LIVE}`. Every transition emits `ConnectionState`.

**Connect, heartbeat and auth**
- **Heartbeat.** Send `{"type":"enable_heartbeat"}` first. Demo heartbeats arrive **every 5 s**, not 30 s (§24.2 #12). Run a **15 s receive watchdog**: any message resets it, and expiry closes the socket and reconnects. This also catches half-open sockets.
- **Private auth.** Prehash `"GET" + ts + "/live"`, HMAC-SHA256 with the secret, `ts` in seconds (§11.4). Send `{"type":"key-auth","payload":{"api-key","signature","timestamp"}}` and subscribe only after `success: true`.
- **Auth failures** (`api_key_not_found` 404, `invalid_signature` 401, `ip_not_whitelisted` 401, `incomplete_payload` 400): raise `FatalConfig`.
  - Exception: `request_expired` 408 is retried once with a fresh timestamp.
  - Exception: `internal_server_error` 500 uses backoff.

**Subscriptions**
- Send **one channel per subscribe message** (§11.5).
- Check every channel in each `subscriptions` reply for an `error` key.
- Detect the whole-message reject `{"type":"error","message":"Subscription forbidden: Invalid channel array"}`, which happens when a private channel is sent to the public endpoint (§24.2 #16).
- `"all"` is **refused at construction** for `mark_price` and `ticker`. On the public endpoint, `mark_price` with `"all"` drops the connection, and `ticker` with `"all"` streams nothing (§24.2 #17–18).
- **Per-symbol first-data alarm.** Raise it if no data arrives for a symbol within 10 s. An unknown symbol such as `NOPEUSD` is accepted silently and then sends nothing (§24.3).
- After a reconnect, resubscribe the identical set.

**Reconnect and limits**
- Backoff 1, 2, 4 … 60 s with bounded jitter, through the `Sleeper`.
- `ConnectBudget` allows ≤ **120 connects per 5 min** per IP. The exchange limit is 150 (§11.1); exceeding it gives a 429 on connect and needs a 5–10 min wait.
- Use `websockets.connect(url, user_agent_header=..., ping_interval=None, max_size=2**23)`.

**v1 subscriptions (J§3.7.7)**
- **Public:** `ob_l1`, `mark_price` (explicit `MARK:BTCUSD`, `MARK:ETHUSD`, and the exerciser's), `candlestick_1h` (traded and `MARK:` symbols), `funding_rate`, `spot_price` (`.DEXBTUSD`, `.DEETHUSD`), `system_status`.
- **Private:** `orders`, `positions`, `v2/user_trades`, `margins`, `product_updates`.
- **Not used:** `ob_updates`, `ob_l2`, `trades`, `user_trades`, and every legacy channel (`v2/ticker`, `l1_orderbook`, `l2_orderbook`, `l2_updates`, `all_trades`).

### `decode_public.py` and `decode_private.py`

Decoders are pure functions keyed by `(endpoint, channel)`, because the same channel name has different schemas on the two endpoints (§24.2 #19). Use `json_loads` (Decimal). Unknown fields are ignored. An unknown channel is logged, never raised.

**Public frames:**
- `ob_l1`: `ap`, `as`, `bp`, `bs`, `lts`, `ts`. A side may be null. Sizes may be strings or scientific notation.
- `mark_price`: `sy` = `MARK:..`, `p`, `ts`.
- `candlestick_1h`: `o`, `h`, `l`, `c`, `v` are JSON numbers. **`cst`** is the candle start in µs (§24.2 #15). A new `cst` means the previous candle is final. Emit `CandleTick`.
- `funding_rate`: `fr`, `fi`, `nfr`.
- `spot_price`: `p` is a **number** and `ts` is **null**, so use `recv_ns` (§24.2 #14).
- `system_status`: `snapshot` plus `maintenance_*` and `app_status_update` events. `status` is one of `live`, `maintenance`, `api_fallback`, `degraded_mode`.

**Private frames:**
- `orders` (§24.5):
  - It is the full order object plus `action`, `reason`, `seq_no`, `symbol`, `timestamp`.
  - The id field is **`id`**, not `order_id`.
  - Fills **and** cancels both arrive as `action: "delete"`. Tell them apart by `state` (`closed` vs `cancelled`) and `reason`.
  - Snapshots look like `{"action":"snapshot","result":[...]}`.
- `positions`:
  - It has a snapshot form.
  - `delete` arrives with `size 0` and `liquidation_price: null`.
- `v2/user_trades`:
  - Fields are `f` (fill id), `R` (**reason**), `r` (**role**), `o`, `S`, `s` (size, **may be a string**), `p`, `po` (position after the fill), `c` (cid), `t`, `se`, `i`, `sy`, `u`.
  - Keys are **case-sensitive**. Never case-fold them or merge them into a dict through a tool that does.
- `margins`: frequent wallet updates.
- `product_updates`: `market_disruption`, `start_auction`, `finish_auction`, with full product objects. Filter by symbol.
- Legacy verbose payloads on the private endpoint are ignored.

### `seq.py`

`SeqTracker` tracks `v2/user_trades.se` and `orders.seq_no` per symbol.
- A gap emits a `SequenceGap` event.
- A reset to 1 right after `maintenance_finished` is **expected**, not a gap (§11.7).
- Duplicates are ignored.
- Out-of-order frames are flagged.

### Scripts

`scripts/ws_soak.py`: run 30 minutes with 3 forced disconnects.

## How to build

- **Library:** `websockets` 17.4. Tests use a `websockets.serve`-based `testkit.fake_ws.FakeDeltaWs`, a scriptable hostile server that can:
  - delay or omit heartbeats;
  - reject whole messages;
  - send per-channel errors;
  - close with any code (1000, 1006, 1011);
  - half-open the socket;
  - replay recorded sequences with timing.
- **Decoders** are tested as pure functions with no socket.
- **Reference sections:** §11 (all), §15, §20.4, §24.2 #12–#20, §24.3, §24.4, §24.5.
- **Pitfalls:**
  - Never call `asyncio.sleep` directly; use `Sleeper`.
  - A slow `on_event` handler must not cause silent frame loss. Hand frames to the sequencer immediately.

## Interfaces exposed to later steps

- `WsConnection`, `ChannelSub`, `WsAuth`, `ConnectBudget`.
- `decode_public(raw: dict, recv_ns) -> Event | None` and `decode_private(raw: dict, recv_ns) -> Event | None`.
- `SeqTracker`.
- Two adapters implementing the stream ports.

Guarantees:
- **(a)** Every state transition is reported.
- **(b)** Auth failures are fatal.
- **(c)** Subscription failures are never silent.
- **(d)** Every decoded event carries `recv_ns`.

## What to test

**Write first [pre]:**
- `test_every_recorded_payload_decodes`
- `test_orders_delete_fill_vs_cancel_by_state_and_reason`
- `test_user_trades_case_sensitive_R_and_r`
- `test_whole_message_reject_detected`

### `test_decode_public.py`

- `test_every_recorded_payload_decodes`
- `test_spot_price_numeric_p_null_ts_uses_recv_ns` [ref §24.2#14]
- `test_candlestick_has_cst` [ref §24.2#15]
- `test_ob_l1_sizes_scientific_notation`
- `test_mark_price_explicit_MARK_symbol`
- `test_system_status_events`
- `test_unknown_fields_ignored`
- `test_unknown_channel_logged_not_raised`

### `test_decode_private.py`

- `test_orders_id_field_is_id` [ref §24.5:id_not_order_id]
- `test_orders_delete_fill_vs_cancel_by_state_and_reason` [ref §24.5:delete_action]
- `test_user_trades_s_string_to_Decimal`
- `test_user_trades_case_sensitive_R_and_r`
- `test_positions_delete_size0_liq_null`
- `test_snapshot_replace_actions`
- `test_margins_frequent_update`
- `test_legacy_verbose_payload_on_private_rejected_or_ignored`
- `test_stop_trigger_sequence_V7_decodes`. Ruling C7: if capture C0 did not record V7 within its 30 min attempt, mark this test `@pytest.mark.pending_fixture(until="M5")`. It then does **not** block M2, but it must be green at the 13/M5 gate, with the fixture captured in 13 demo scenario 4.

### `test_connection.py` (fake server, virtual time)

Lifecycle:
- `test_enable_heartbeat_sent_first`
- `test_15s_receive_watchdog_triggers_reconnect`
- `test_auth_before_subscribe`
- `test_auth_failures_fatal_except_request_expired_and_ise`
- `test_request_expired_retried_once`

Subscriptions:
- `test_one_channel_per_subscribe_message`
- `test_subscription_error_detected`
- `test_whole_message_reject_detected`
- `test_all_forbidden_for_mark_price_and_ticker_at_construction`
- `test_first_data_10s_alarm_for_silent_symbol`
- `test_resubscribe_identical_set_after_reconnect`

Reconnect and resilience:
- `test_backoff_1_2_4_to_60_with_bounded_jitter`
- property `test_connect_budget_le_120_per_5min`
- `test_server_close_codes_1000_1006_1011_reconnect`
- `test_abrupt_tcp_reset_reconnects`
- `test_half_open_socket_detected_by_watchdog`
- `test_every_state_transition_emits_ConnectionState`
- `test_slow_on_event_does_not_drop_frames_silently`

### `test_seq.py`

- `test_gap_emits_SequenceGap`
- `test_reset_after_maintenance_finished_not_gap`
- `test_duplicate_seq_ignored`
- `test_out_of_order_seq_flagged`
- `test_per_symbol_se_tracking`

### `live_demo/test_ws_live.py`

- `test_ws_soak_30min_3_forced_disconnects` (`live_demo`, `slow`)
- `test_private_auth_live`

## Definition of done / exit gate

- **Payload library coverage (M2 gate):**
  - 100% of (v1 channel, action) pairs;
  - ≥ 1 success body per `RestPort` endpoint;
  - ≥ 15 distinct error bodies.
- 100% of the library decodes.
- Every fake-server test is green.
- **Demo soak:** 30 min, 3 forced disconnects, 0 lost subscriptions, each reconnect reaches LIVE in ≤ 10 s, ≤ 120 connects.
- Mutation score ≥ 85% on the decoders and `SeqTracker`.
- Decode speed ≥ 10,000 frames/s. This is a regression guard; demo peak is about 15/s.
- The quirk-traceability matrix is ≥ 90% covered at M2.
- Universal gate green. Artifact: `reports/gates/05_<UTC>.json`.

## Red flags

- Decoders tested only on hand-written frames.
- A fake server that is always polite.
- `"all"` appears anywhere in subscription code.
- The soak was run with the watchdog disabled.
- Any tool that case-folds JSON keys is used on private frames. PowerShell `ConvertFrom-Json` breaks on `R`/`r`.

## Out of scope

- Meaning and state: market state is step 06, account state step 07.
- The `ob_updates` L2 book with CRC32 checksums: deferred, not used in v1 (J§2.4 change 4).
- Order placement over WS: not supported (§1).

## References

- `../brainstorm/07_judge_final_plan.md`: §2.4, §3.7.7, §4 "05_ws"
- `../brainstorm/08_tester_strategy.md`: §2.6, §7.4
- `../brainstorm/10_judge_addendum.md`: G2, G7, G15
- `../DELTA_DEMO_BOT_REFERENCE.md`: §11, §15, §20.4, §24.2, §24.3, §24.4, §24.5
