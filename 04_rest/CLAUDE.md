# Step 04 — REST: signed client, rate limiter, skew, typed endpoints

**Mission.** This is the only code that speaks HTTP to Delta. It:
- signs every request byte-exactly;
- budgets request weight so the bot never sees a 429 in normal running;
- measures clock skew;
- turns every response shape (JSON object, JSON string error, CloudFront HTML, plain text) into either typed domain results or a typed `DeltaError` in the `02_domain` taxonomy.

**Writes are never retried automatically.** A write that times out or gets a 5xx becomes `UnknownOutcome`, which the OMS resolves by cid.

**Where it sits in the bot.** It is an I/O adapter implementing `RestPort` (from `02_domain.ports`). The order executor (13), reconciler fetcher (09), safety services (11), startup (99) and the research downloader use it. A sync twin of the client is used by the DMS thread, the watchdog and the kill CLI.

## Why this is a separate part

REST and WebSocket fail in different ways (SD-R c1):
- **REST** fails as request/response. A write can end with an unknown outcome. Other failures are 429s, CDN HTML pages, clock skew and signature mismatch.
- **WebSocket** fails as a stream lifecycle.

They also need different test doubles: respx here, a fake WS server in 05. The Trader wanted one "gateway" part and conceded. The two remain one milestone, M2.

## Prerequisites

- `01_foundation` green: settings, `json_dumps_compact`, `Clock`, `Sleeper`, logging.
- `02_domain` green: `RestPort`, `errors.classify`, the types and the payload builder.
- testkit payload library seeded from the existing results. The full capture session C0 is not required for this step, but every REST error body captured so far is used.

## What to build

Package `deltabot.rest`.

### `signer.py` (§5.2)

`sign(secret: bytes, method: str, ts: str, path: str, query: str, body: str) -> str`

- The prehash is `METHOD + timestamp + path + query_string + body`. The worked example is `GET1542110948/v2/orders?product_id=1&state=open`.
- `path` includes `/v2`.
- `query` includes the leading `?`, or is `""` when there are no parameters.
- `body` is the exact JSON string that is sent, or `""` when there is no body. DELETE requests have JSON bodies, and those bodies are signed too.

### `transport.py`

`RestTransport(settings, limiter, skew, clock, sleeper)` provides:

```python
async def request(self, method, path, *, params: list[tuple[str, str]] | None, body: dict | list | None,
                  auth: bool, weight: int, lane: Lane, idempotent: bool) -> RestResult
```

Request building:
- Build the query string yourself, preserving parameter order. Never pass a `params=` dict to httpx.
- Serialise the body **once** with `json_dumps_compact` and send it as `content=` bytes.
- Take a fresh timestamp (Unix **seconds** string) for every attempt.
- Headers on every request: `api-key`, `timestamp`, `signature`, `User-Agent`, `Content-Type: application/json`. A missing `User-Agent` produces a **403 HTML** CDN page (§24.2 #6).

Response parsing:
- Try JSON first, using the Decimal parser. Otherwise keep the raw text. 403/405 come back as HTML and 404 as plain text `Not Found` (§24.2 #6–#8).
- Map errors with `classify`. The error field has two shapes (§6.1): `error` may be an object `{code, context}` or a string.
- An HTTP 200 with `success: false` is an error.

Error handling:

| Response | Action |
|---|---|
| `bad_schema` | Keep every `context.schema_errors[].message` (§24.2 #9) |
| `expired_signature` (§24.2 #5) | Retry **once** with a fresh timestamp; if it repeats, raise `ClockSkew`. Feed `context.server_time - request_time` to the skew estimator |
| 429 | Call `limiter.on_429(reset_ms)`, using the `X-RATE-LIMIT-RESET` header in ms, default 1000; raise `RateLimited` |
| Reads: 5xx or timeout | Retry with the sleeper at 0.5, 1, 2, 4 s (max 4) |
| Writes: 5xx, read timeout, connect error or cancellation mid-request | Raise `UnknownOutcome`, **never retried** (INV-14) |
| 503 | Raise `MaintenanceError` |
| `ip_not_whitelisted_for_api_key` | Raise `FatalConfig`; put the IP the server saw in the message (U-Q2) and append it to `var/seen_ips.txt` |
| `Signature Mismatch` | Raise `FatalConfig`; log our prehash next to the server's `context.signature_data` (never the secret) |

### `limiter.py` (§13)

`WeightLimiter(clock, sleeper)`:
- A token bucket of **50 weight/s**, plus a fixed window of **18,000 per 300 s**. That is 10% headroom on the 20,000 per 5 min quota.
- Lanes: `EMERGENCY > CANCEL > ORDER > READ`.
- `async acquire(weight, lane)`.
- `on_429(reset_ms)` freezes every lane except EMERGENCY for reset + jitter.
- The read lane must not starve; its wait is bounded.

Weights (§13):

| Weight | Endpoints |
|---|---|
| 3 | products, orderbook, tickers, open orders, positions, balances, candles |
| 5 | place, edit, delete order, change margin |
| 10 | order history, fills, wallet transactions |
| 25 | batch (unused in v1) |
| 1 | everything else |

### `skew.py`

`SkewEstimator` with `update(t_send_ns, t_recv_ns, request_in_time_us)` and a `skew_s` property.
- Formula: `skew ≈ (t_send + t_recv)/2 − request_in_time` (§24.3).
- Measure it on an **unauthenticated `GET /v2/orders`**. That returns a 401 that is uncached and carries the `request-in-time` header.
- Never use `/v2/settings.server_time`; it is CDN-cached for 5 s.
- Also accept the `expired_signature` context.

### `endpoints.py`

`DeltaRest(transport)` implements `RestPort`. Endpoints, methods and paths:

| Method | Call | Notes |
|---|---|---|
| `products()` | `GET /v2/products?contract_types=perpetual_futures&states=live` | Paginated → `list[Instrument]` with GST fees |
| `product(symbol)` | | |
| `candles(symbol, res, start_s, end_s)` | | Rejects `12h`; sorts ascending; flags the forming bar |
| `ticker(symbol)` | | Returns `None` on HTTP 200 with `result: null` (§24.2 #10). REST tickers are CDN-cached for 5 s, so use them only for warm-up and sanity checks |
| `balances()` | | |
| `wallet_transactions(types, after)` | | Includes `deposit`, for U-Q1 |
| `positions(product_id)` | `GET /v2/positions?product_id=` | Instant and authoritative (§10.6) |
| `positions_margined()` | | May lag ~10 s; monitoring only |
| `open_orders(product_ids)` | | Product ids chunked by **≤ 10** (§24.5); `states=open,pending` |
| `order_by_cid(cid)` | | Returns `None` on HTTP 400 `order_not_found` (§24.6) |
| `order_by_id(id)` | | |
| `orders_history(...)` | | `page_size` ≤ 50 |
| `fills(...)` | | `page_size` ≤ 50; cursor `after` |
| `place(payload)` | `POST /v2/orders` | |
| `amend(payload)` | `PUT /v2/orders` | Body `{id, product_id, size, stop_price \| limit_price}`. This also works for stop legs (§24.5); `PUT /v2/orders/bracket` on a leg gives `open_order_not_found` |
| `cancel(product_id, id \| cid)` | `DELETE /v2/orders` | `open_order_not_found` → returns an `ALREADY_DONE` result (§8.5) |
| `cancel_all(product_id, limit, stop, reduce_only)` | | |
| `set_leverage(product_id, lev)` / `get_leverage` | | |
| `heartbeat_create(id, product_symbols, default_ttl_ms, config)` | | `default_ttl` is **required** (§14) |
| `heartbeat_ack(id, ttl_ms) -> HeartbeatAck` | | Raises unless `process_enabled` is `true` / `"true"`. HTTP 200 `"Heartbeat details not found"` is the classic silent failure |
| `close_all(user_id)` | | `user_id` taken from any order object |
| `trading_preferences()` | `GET /v2/users/trading_preferences` | Source of `user_id` and `default_auto_topup` (§24.5). Ruling C4 |
| `set_margin_mode(mode, user_id)` | `PUT /v2/users/margin_mode {"margin_mode":"isolated","subaccount_user_id":<id>}` | `400 same_margin_mode` → returns `ALREADY_DONE`, meaning "confirmed isolated" (§24.5). Called only by startup, only when flat with no open orders. Ruling C4 |
| `rate_quota()` | | `current_quota` counts **up** |
| `measure_skew()` | | |

**Order results.** Order objects use ISO `created_at` (§24.5). Unknown fields are ignored. An IOC that misses returns **HTTP 200** with `state: "cancelled"` and `cancellation_reason: "order_size_not_available_in_orderbook"`. That is a result, not an error.

### `sync_client.py`

`DeltaRestSync` uses the same signer, error mapping and limiter semantics, built on the httpx sync client. It must produce identical headers for identical inputs.

### Scripts

- `scripts/check_auth.py`: signed balances, then prints the key fingerprint.
- `scripts/smoke_order.py` (§20.3), in this order:
  1. Post-only buy at 10% below mark, 1 contract, cid prefix `tst`.
  2. Look it up by cid.
  3. Cancel it.
  4. Check 0 open orders.

## How to build

**Libraries.** httpx 0.28.1: `AsyncClient` with HTTP/1.1 keep-alive, connect timeout 5 s and read timeout 10 s, plus the sync `Client`. Mocks use respx for async and `httpx.MockTransport` for sync. Port the **verified** signing and calling logic in `../exchange_tests/common.py`.

**Reference sections.** §2, §5 (all), §6, §7, §8.4–§8.8, §10.6, §12, §13, §14, §20.1, §24.2, §24.3, §24.5, §24.6.

**Pitfalls.**
- The signing mistakes that each produce `Signature Mismatch`:
  - a different parameter order;
  - a path without `/v2`;
  - a lowercase method;
  - a body signed compact but sent with spaces.
- A millisecond timestamp produces `expired_signature`.
- Never cache auth headers.
- `GET /v2/profile` is not available with API keys on live, so do not use it.

## Interfaces exposed to later steps

- `DeltaRest` and `DeltaRestSync` (implementing `RestPort`).
- `WeightLimiter`, `Lane` and `SkewEstimator`.
- Every exception is a `deltabot.domain.errors.DeltaError` subclass.

Guarantees:
- **(a)** Writes are never auto-retried.
- **(b)** An unknown write outcome is always `UnknownOutcome`.
- **(c)** `FatalConfig` is raised for auth, IP, signature and CDN errors.
- **(d)** Every request goes through the limiter.

## What to test

**Write first [pre]:**
- `test_signer_reproduces_ref_5_2_prehash`
- `test_body_signed_is_body_sent`
- `test_write_timeout_raises_unknown_outcome_never_retried`
- the full error-shape matrix
- `test_limiter_never_exceeds_budgets`

### `test_signer.py`

- `test_signer_reproduces_ref_5_2_prehash`
- `test_path_includes_v2`
- `test_query_includes_question_mark_and_preserves_param_order`
- `test_method_uppercase`
- `test_empty_body_signs_empty_string`

### `test_transport.py` (respx; contract tests where a recorded body exists)

Request building:
- `test_body_signed_is_body_sent`
- `test_user_agent_on_every_request` [ref §24.2#6]
- `test_fresh_timestamp_per_attempt`

Error shapes:
- `test_json_object_error`
- `test_json_string_error`
- `test_html_403_cdn_is_fatal_config_raw_text_kept`
- `test_plain_text_404`
- `test_bad_schema_keeps_all_schema_errors`
- `test_expired_signature_retried_once_then_ClockSkew`
- `test_429_calls_limiter_on_429_with_reset_ms` (header 1234, and missing header → 1000)
- `test_503_maintenance_error`
- `test_200_success_false_is_error`
- `test_ticker_result_null_returns_none`
- `test_ioc_cancelled_http200_is_not_error`
- `test_ip_not_whitelisted_reports_seen_ip_and_records_it`

Retry rules:
- `test_read_500_retried_4_times_backoff_0_5_1_2_4` (virtual sleeper)
- `test_write_500_raises_unknown_outcome_no_retry` [INV-14]
- `test_write_read_timeout_raises_unknown_outcome_never_retried` [INV-14]
- `test_write_connect_error_is_unknown_outcome`
- `test_no_retry_wrapper_on_write_paths` (AST check)

### `test_limiter.py`

- stateful `test_limiter_never_exceeds_budgets` (≤ 50 in any 1 s window; ≤ 18,000 in any 300 s window)
- `test_lane_priority_emergency_cancel_order_read`
- `test_on_429_freezes_all_lanes_except_emergency_for_reset_plus_jitter`
- `test_weights_match_ref_13_table`
- `test_no_starvation_of_read_lane_under_order_load`

### `test_skew.py`

- `test_midpoint_formula`
- `test_uses_request_in_time_header_us`
- `test_ignores_response_without_header_cached`
- `test_skew_from_expired_signature_context`

### `test_endpoints.py`

- `test_candles_sorted_ascending_forming_flagged`
- `test_candles_rejects_12h`
- `test_fills_page_size_le_50`
- `test_ids_chunked_by_10`
- `test_order_by_cid_not_found_http400_returns_none`
- `test_cancel_open_order_not_found_is_already_done`
- `test_heartbeat_create_requires_default_ttl`
- `test_heartbeat_ack_raises_if_process_enabled_not_true` (string `"true"`, bool `true`, `"false"`, missing field, `"Heartbeat details not found"`)
- `test_amend_uses_put_v2_orders_with_id_product_id_size_stop_price`
- `test_close_all_requires_user_id`
- `test_same_margin_mode_means_confirmed` (ruling C4)
- `test_set_margin_mode_sends_subaccount_user_id` (ruling C4)
- `test_trading_preferences_returns_user_id` (ruling C4)
- `test_set_margin_mode_other_error_raises_not_already_done` (ruling C4: only `same_margin_mode` means "confirmed")
- `test_risk_limits_breached_context_max_allowed_order_size_parsed`
- `test_wallet_transactions_deposit_type`
- `test_candles_params_in_seconds` [ref §24.2#25]
- `test_rate_quota_parsed_as_used_not_remaining` [ref §24.5:quota_counts_up]: `current_quota` counts **up**
- `test_unconsumed_quirk_endpoints_absent` (AST over `endpoints.py`: no `/v2/trades`, `/v2/profile`, `/v2/positions/change_margin` (ruling C3), or multi-symbol `/v2/tickers`; homes for the N/C rows of the testkit quirk-home table)

**Quirk tags.** Tag the tests listed for 04 in the quirk-home table (`testkit/CLAUDE.md`) with `ref`. `test_html_403_cdn_is_fatal_config_raw_text_kept` is parametrised over **both** recorded 403 bodies: missing User-Agent (§24.2 #6) and wrong method (§24.2 #7).

**Port contract (after 12).** `testkit.port_contract.RestPortContract` runs against respx-backed `DeltaRest`: `test_rest_port_contract_delta_rest`. It must be green before the 12 gate and the 13 gate.

### `test_sync_client.py`

- `test_sync_and_async_produce_identical_headers_for_same_inputs`
- `test_sync_error_mapping_identical`

### `live_demo/test_rest_live.py`

These carry the `live_demo` marker and need `--live-demo` plus `DELTABOT_LIVE_DEMO=1`.
- `test_check_auth`
- `test_smoke_order_far_post_only_lookup_cancel` (×3, ends with 0 orders)
- `test_skew_measurement_within_1s`

All live tests use the `demo_session` fixture (budgets: fees ≤ $2, ≤ 80 placements, 1 contract, balance floor $150).

## Definition of done / exit gate

- Every row of the error-shape matrix is green.
- The limiter property passes at 10,000 examples with 0 violations.
- Demo smoke passes 3/3 consecutive runs with 0 orders left.
- Mutation score ≥ 85% on `signer`, the transport error mapping and `limiter`.
- Performance: signing ≤ 50 µs p99; transport overhead excluding network ≤ 2 ms p99.
- `scripts/exchange_drift.py` shows an empty diff.
- Coverage ≥ 85% line (io).
- Universal gate green. Artifact: `reports/gates/04_<UTC>.json`.

## Red flags

- The body is serialised twice.
- A `params=` dict is passed to httpx.
- Any retry on `place`, `amend` or `cancel_all`.
- Tests pass only because respx ignores headers.
- The limiter is tested only in real time.
- The secret appears in any log line.

## Out of scope

- WebSocket (05).
- Deciding what to do after an `UnknownOutcome` (13).
- Batch orders: unused in v1.
- ccxt or `delta-rest-client`: rejected (§17).

## References

- `../brainstorm/07_judge_final_plan.md`: §4 "04_rest"
- `../brainstorm/08_tester_strategy.md`: §2.5, §4.1
- `../brainstorm/10_judge_addendum.md`: G7, G13, G14, U-Q1, U-Q2
- `../DELTA_DEMO_BOT_REFERENCE.md`: §2, §5, §6, §7, §8, §10.6, §12, §13, §14, §20.1, §20.3, §24
- `../exchange_tests/common.py`: verified signer
