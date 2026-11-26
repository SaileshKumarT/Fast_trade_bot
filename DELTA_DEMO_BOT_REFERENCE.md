# Delta Exchange DEMO Trading Bot — Complete Build Reference

> **Purpose of this file.** This is the single source of truth for building an automated trading bot against the **Delta Exchange Demo (testnet)** at `https://demo.delta.exchange`. It contains everything needed to write the bot: URLs, authentication, every relevant endpoint with input/output formats, WebSocket channels and payloads, error codes and how to handle them, rate limits, rules, the differences from live trading, and a recommended architecture with a build plan.
>
> **Instruction to Claude (or any developer) using this file:** Treat this document as authoritative. You should not need to consult the Delta Exchange website. Where a fact is marked **[VERIFY]**, confirm it with a quick live call against the demo API before relying on it. Facts marked **[LIVE-CHECKED 2026-11-26]** were confirmed by real calls to the demo API on that date.
>
> Sources: official API docs at `docs.delta.exchange` (changelog up to 16.10.2026), plus live calls to the demo REST and WebSocket endpoints on 2026-11-26.
>
> **Test-verified.** A tester ran automated suites against the demo exchange (`exchange_tests/` in this project). Where the official docs and the real demo behaviour disagree, this file now states the **real behaviour**. Read **§24 (Test findings)** first: it lists every surprise and practical difficulty found.

---

## Table of contents

1. [Big picture](#1-big-picture)
2. [Environments and URLs](#2-environments-and-urls)
3. [Account and API key setup (demo)](#3-account-and-api-key-setup-demo)
4. [Data conventions (types, numbers, timestamps, contracts)](#4-data-conventions)
5. [REST authentication and request signing](#5-rest-authentication-and-request-signing)
6. [REST response format and pagination](#6-rest-response-format-and-pagination)
7. [REST endpoint reference](#7-rest-endpoint-reference)
8. [Orders in depth: placing, editing, cancelling](#8-orders-in-depth)
9. [Order lifecycle, states and reasons](#9-order-lifecycle-states-and-reasons)
10. [Positions, leverage, margin, fees, funding, liquidation](#10-positions-leverage-margin-fees-funding-liquidation)
11. [WebSocket API](#11-websocket-api)
12. [Errors: how the exchange reports them, and what the bot should do](#12-errors)
13. [Rate limits](#13-rate-limits)
14. [Dead Man Switch (auto-cancel if the bot dies)](#14-dead-man-switch)
15. [Market status, maintenance and auctions](#15-market-status-maintenance-and-auctions)
16. [Demo vs live trading: differences](#16-demo-vs-live-trading-differences)
17. [Built-in tools and features you can use](#17-built-in-tools-and-features-you-can-use)
18. [Recommended bot architecture](#18-recommended-bot-architecture)
19. [Rules the bot must follow (checklist)](#19-rules-the-bot-must-follow)
20. [Reference code](#20-reference-code)
21. [Step-by-step build plan](#21-step-by-step-build-plan)
22. [Live snapshot of demo contract specs](#22-live-snapshot-of-demo-contract-specs)
23. [Known unknowns](#23-known-unknowns)
24. [Test findings: practical difficulties and new information](#24-test-findings)

---

## 1. Big picture

- **Delta Exchange** is a crypto derivatives exchange (perpetual futures, futures, options, some spot). The API documented here is the **Delta Exchange India** API v2, which is the one that the demo site uses.
- **Demo** (`demo.delta.exchange`) is a full copy of the exchange running on **testnet** infrastructure with **virtual (fake) funds**. It has its own order books, its own users, its own API keys and its own URLs.
- A bot talks to the exchange in two ways:
  1. **REST API (HTTPS + JSON)**: request/response. Used for placing, editing and cancelling orders, setting leverage, and reading products, balances, positions, order history and candles.
  2. **WebSocket API (WSS + JSON)**: persistent, push-based stream. Used for real-time market data (ticker, order book, trades, candles, mark price, funding) and real-time private updates (your orders, fills, positions, margins).
- **Golden rule of architecture:** send *actions* via REST, receive *state* via WebSocket, and periodically *reconcile* via REST.
- There is **no FIX API** documented. There is **no order placement over WebSocket** (the old "WebSocket RPC" was removed from the docs in Feb 2025 and is discouraged). All orders go through REST.

---

## 2. Environments and URLs

| Purpose | DEMO / Testnet (use this) | LIVE / Production (do not use for demo) |
|---|---|---|
| Website | `https://demo.delta.exchange` | `https://www.delta.exchange` (India) |
| REST base URL | **`https://cdn-ind.testnet.deltaex.org`** [LIVE-CHECKED] | `https://api.india.delta.exchange` |
| WebSocket: **public** market data (new endpoint) | **`wss://socket-ind-pub.testnet.deltaex.org`** [LIVE-CHECKED] | `wss://public-socket.india.delta.exchange` |
| WebSocket: **private** channels (orders, positions, fills, margins) | **`wss://socket-ind.testnet.deltaex.org`** [LIVE-CHECKED] | `wss://socket.india.delta.exchange` |
| API key management page | Demo site → Account → API Keys (`https://demo.delta.exchange/app/account/manageapikeys`) [VERIFY exact path] | `https://www.delta.exchange/app/account/manageapikeys` |

Rules:
- All REST paths start with **`/v2`**. Full example: `https://cdn-ind.testnet.deltaex.org/v2/products/BTCUSD`.
- **Demo API keys only work on the demo URLs.** A demo key sent to production returns `invalid_api_key`, and vice versa.
- `https://api.delta.exchange` is **Delta Global**, a different exchange. Never use it here.
- Exchange servers are in **AWS Tokyo**. Latency from India is typically tens of milliseconds.
- Make the base URLs **config values**, never hard-coded, so the same bot can later switch to live by changing config only.

---

## 3. Account and API key setup (demo)

1. Create or log in to a demo account at `https://demo.delta.exchange`. The demo wallet holds virtual funds.
2. Open **API Keys** in the account menu and create a key.
   - Permissions: **Read Data** (market data and account reads) and **Trading** (place/cancel orders, change leverage/margin, close positions). A bot needs **both**.
   - A key with **Trading** permission **requires IP whitelisting**. Add the public IP of the machine running the bot. Comma-separated lists are allowed, and IPv4 and IPv6 are both supported. Watch for IPv4/IPv6 mismatch: if your machine reaches the API over IPv6, whitelist the IPv6 address. The `ip_not_whitelisted_for_api_key` error tells you which IP the server saw.
   - Home internet usually has a **dynamic IP** and the whitelist breaks when it changes. For long-running bots, use a VPS/cloud machine with a static IP.
   - [TESTED, important on Indian mobile / Jio-style networks] The development PC is on an **IPv6 + NAT64** network. DNS returns *synthesized* IPv6 addresses (`64:ff9b::...`) for `cdn-ind.testnet.deltaex.org`, so Python connects over IPv6 and the exchange sees the **carrier's NAT64 IPv4 address** (seen: `<redacted-ip>`). Plain-IPv4 traffic leaves from a **different** address (seen: `<redacted-ip>`), and both are shared carrier-grade-NAT addresses that change on reconnect. Consequences: (a) "what is my IP" websites can show a different IP from the one Delta sees; (b) the whitelist breaks whenever the mobile connection changes. **Reliable way to find the right IP:** make one signed request; if it fails with `ip_not_whitelisted_for_api_key`, the error response contains the IP Delta saw, so whitelist that one. Whitelisting several IPs, comma-separated, is allowed. For unattended runs, use a static-IP server or broadband.
   - After more than 5 wrong OTP/2FA entries, API key creation is blocked for 30 minutes.
3. You get an **API key** and an **API secret**. The secret is shown once, so store it immediately.
4. Store them in a `.env` file that is **git-ignored**:
   ```
   DELTA_ENV=demo
   DELTA_API_KEY=xxxxxxxx
   DELTA_API_SECRET=yyyyyyyy
   DELTA_REST_URL=https://cdn-ind.testnet.deltaex.org
   DELTA_WS_PUBLIC_URL=wss://socket-ind-pub.testnet.deltaex.org
   DELTA_WS_PRIVATE_URL=wss://socket-ind.testnet.deltaex.org
   ```
   Never log, print or commit the secret.
5. Regenerating a key deletes the old one. Any running bot using the old key starts getting `invalid_api_key`.
6. Keep the **system clock synced** (Windows: Windows Time service on with automatic sync; Linux: NTP/chrony). Signatures expire after **5 seconds**.

---

## 4. Data conventions

### 4.1 Numbers
- **Prices, balances, margins, PnL and rates are sent and returned as strings** (BigDecimal), for example `"limit_price": "60647.5"`. Always **send prices as strings**.
- **Order size is an integer number of contracts** (`"size": 10`), not a coin amount.
- **IDs are integers** (`product_id`, `id`), except fill ids, which are UUID strings.
- Parse every numeric string with `decimal.Decimal`, **never `float`**.
- [LIVE-CHECKED] Some numeric strings come back in **scientific notation**, for example `"depth": "9.11E+3"` in the L2 orderbook. `Decimal("9.11E+3")` handles this. Do not use regexes or `int()` on such fields.
- Some WebSocket fields are JSON numbers, not strings (for example the candle `o/h/l/c/v`, trade size `s`, and ticker `ohlc`). Convert with `Decimal(str(x))`.
- `limit_price` must be **> 0**. Values ≤ 0 are rejected (since 15.04.2026). If a price is not needed (market orders), **omit the field or send `null`**. Do not send `"0"`.

### 4.2 Timestamps (mixed units; be careful)
| Where | Unit / format |
|---|---|
| REST auth header `timestamp` and WebSocket `key-auth` timestamp | **Unix seconds** |
| Candle query params `start`, `end` and candle `time` in results | **Unix seconds** |
| Order `created_at` / `updated_at` | **Microseconds**, as a string, e.g. `"1725865012000000"` |
| Order/fill query filters `start_time` / `end_time` | **Microseconds** |
| All WebSocket `ts`, `t`, `timestamp`, `lts` fields | **Microseconds** |
| Product and position `created_at` / `updated_at` | **ISO 8601** strings, e.g. `"2021-04-29T07:25:59Z"` |
| Heartbeat (dead man switch) `ttl` | **Milliseconds** |
| `X-RATE-LIMIT-RESET` header, `remaining_time_in_milliseconds` | **Milliseconds** |

Write one helper module that converts all of these to timezone-aware UTC `datetime` objects.

### 4.3 Products and symbols
- Every tradable contract is a **product**, with an integer `id` and a string `symbol`.
- Perpetual symbols look like `BTCUSD`, `ETHUSD`, `SOLUSD`.
- Options look like `C-BTC-90000-310125`, meaning Call, BTC, strike 90000, expiry 31-01-2025 (`ddMMYY`). Puts start with `P-`.
- Mark price symbol: `MARK:BTCUSD`. Funding series: `FUNDING:BTCUSD`. Open interest series: `OI:BTCUSD`. These are used for candles.
- Index (spot) symbols: `.DE<UNDERLYING><QUOTE>`, for example `.DEETHUSD`. BTC is the exception: it is `.DEXBTUSD`. The `.DE..USDT` variants were discontinued on 18.10.2026; use the `.DE..USD` ones.
- **Product IDs differ between demo and live.** [LIVE-CHECKED] On demo, BTCUSD = **84** and ETHUSD = **1699**. In the production docs, BTCUSD = 27 and ETHUSD = 3136. **Never hard-code product IDs.** Fetch `GET /v2/products` at startup and build a `symbol → product` map.
- Contract types (`contract_type`): `perpetual_futures`, `futures`, `call_options`, `put_options`, `move_options`, `spot`.
- Product `state`: `upcoming`, `live`, `expired`, `settled`. Only trade `live`.
- Product `trading_status`: `operational` (normal), `disrupted_cancel_only` (you may only cancel), `disrupted_post_only` (auction: post-only orders, no matching).

### 4.4 Contract math (vanilla linear perpetuals such as BTCUSD and ETHUSD)
Key product fields: `contract_value` (coin amount per contract), `tick_size` (minimum price increment), `notional_type` (`vanilla` = linear), `settling_asset` (the currency margin and PnL are in; on demo [LIVE-CHECKED] this is `USD` for BTCUSD and ETHUSD).

```
coin_qty        = size_contracts * contract_value
notional (USD)  = size_contracts * contract_value * price
PnL (long)      = size * contract_value * (exit_price - entry_price)
PnL (short)     = size * contract_value * (entry_price - exit_price)
fee             = notional * commission_rate      (taker 0.05%, maker 0.02% on BTCUSD/ETHUSD)
approx margin   = notional / leverage (+ fees reserved for closing)
```
Example on demo: BTCUSD `contract_value = 0.001 BTC`. 10 contracts at 60,000 means a notional of 0.01 BTC, which is **$600**.

**Rounding rules the bot must enforce before sending:**
- Price: round to a multiple of `tick_size` (demo BTCUSD tick is `0.1`, ETHUSD `0.05`). Round **down** for buys and **up** for sells if you want to stay passive, or toward the market if you want to cross.
- Size: integer ≥ 1. Size must also respect `position_size_limit` (max contracts for a position) and any min/max order size (error codes `less_than_order_min_size` / `order_max_size_exceeded`).
- Price must be within the product's **price band** (`price_band` field, and the ticker's `price_band.lower_limit / upper_limit`). Orders outside the band are rejected.

---

## 5. REST authentication and request signing

Public market-data endpoints need no auth (but still send `User-Agent`). Everything account-related needs signed headers.

### 5.1 Required headers on every authenticated request
| Header | Value |
|---|---|
| `api-key` | your API key |
| `timestamp` | current Unix time in **seconds**, as a string, e.g. `"1795693023"` |
| `signature` | hex HMAC-SHA256 (see below) |
| `User-Agent` | **mandatory**, any non-empty string, e.g. `"my-delta-bot/1.0"`. If it is missing you get `403 {"error":"Forbidden","message":"Request blocked by CDN"}`. |
| `Content-Type` | `application/json` |

### 5.2 Signature
```
prehash   = METHOD + timestamp + path + query_string + body
signature = hex( HMAC_SHA256(key=api_secret, msg=prehash) )
```
- `METHOD`: uppercase, `GET` / `POST` / `PUT` / `DELETE`.
- `timestamp`: **exactly** the same string as the `timestamp` header.
- `path`: path **including `/v2`**, without host, e.g. `/v2/orders`.
- `query_string`: **including the leading `?`**, e.g. `?product_id=1&state=open`, or `""` if there is none. It must be **byte-identical** to the query actually sent. Build the query string yourself and append it to the URL; do not let the HTTP library re-encode or re-order it.
- `body`: the **exact JSON string sent** as the request body, or `""` if there is no body. Serialize once (e.g. `json.dumps(payload, separators=(",", ":"))`), then sign and send that same string. Do not let the library re-serialize a dict.
- `DELETE` requests on Delta **have JSON bodies** (e.g. cancel order). Sign the body.

Worked example of a prehash: `GET1542110948/v2/orders?product_id=1&state=open`

### 5.3 Signature validity
- The request must reach the server within **5 seconds** of `timestamp` (documented). [TESTED on demo] the real tolerance is wider: timestamps up to **10 s in the past** and **5 s in the future** are accepted; 12 s past or 8 s future → `401 {"error":{"code":"expired_signature","context":{"request_time":...,"server_time":...}}}`. Design for the documented 5 s anyway.
- [TESTED] A `Signature Mismatch` response includes **the server's own prehash string**: `{"error":{"code":"Signature Mismatch","context":{"signature_data":"GET1795695531/v2/orders?product_ids=84&states=open"}}}`. Compare it with yours to debug signing in seconds.
- [TESTED] Signing mistakes that each produce `Signature Mismatch`: query params in a different order than sent, path without `/v2`, lowercase method, body signed compact but sent with spaces. A timestamp in **milliseconds** produces `expired_signature`.
- Generate a **fresh timestamp for every request**, including every retry. Never reuse a signed request.

### 5.4 Authentication errors
| Response | Meaning | Fix |
|---|---|---|
| `401 {"error":"unauthorized","success":false}` | No or invalid auth headers on a private endpoint [LIVE-CHECKED] | Send signed headers |
| `{"success":false,"error":{"code":"invalid_api_key"}}` | Key does not exist, was regenerated, or belongs to the other environment | Check the key and that you are on the demo URL |
| `{"success":false,"error":{"code":"Signature Mismatch"}}` | Prehash differs from what the server computed | Check method, path incl. `/v2`, `?` query, exact body, secret |
| [TESTED] `401 {"success":false,"error":{"code":"expired_signature","context":{"request_time":1795693889,"server_time":1795693950}}}` | Timestamp outside the window (the docs show the older `{"error":"SignatureExpired"}` form; handle both) | Sync the clock, recompute per request. `server_time - request_time` tells you the skew. |
| `{"error":"UnauthorizedApiAccess","message":"Api Key not authorised to access this endpoint"}` | Key lacks a permission | Enable Trading / Read Data |
| `{"success":false,"error":{"code":"ip_not_whitelisted_for_api_key"}}` | Calling IP not whitelisted (the response contains the seen IP) | Whitelist that IP |
| `403` (on demo [TESTED]: an **HTML** CloudFront error page, not JSON) | Missing/empty `User-Agent`, or the IP is hidden/blocked by the CDN | Add `User-Agent`; avoid anonymizing proxies. The parser must survive non-JSON bodies. |
| [TESTED] `401 {"error":"unauthorized","success":false}` | `api-key` sent without `signature`/`timestamp`, or no auth on a private endpoint | Send all three auth headers |

**Auth errors are fatal configuration errors.** The bot should stop trading and alert, not retry in a loop. The one exception is `SignatureExpired`: retry once with a fresh timestamp, and if it repeats, stop and fix the clock.

---

## 6. REST response format and pagination

### 6.1 Envelope
Success:
```json
{ "success": true, "result": { ... } , "meta": { "after": "cursor", "before": null } }
```
`result` is an object or an array depending on the endpoint. `meta` is present on paginated endpoints.

Error (HTTP 4xx, usually 400):
```json
{ "success": false, "error": { "code": "insufficient_margin", "context": { "additional_margin_required": "0.121" } } }
```
Some gateway-level errors use a different shape: `{"error":"SignatureExpired","message":"..."}` or `{"error":"unauthorized","success":false}`, where `error` is a **string**, not an object. **The error parser must handle both shapes:**
```python
def extract_error_code(body: dict) -> str:
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code", "unknown")
    if isinstance(err, str):
        return err
    return "unknown"
```

### 6.2 HTTP status codes
| Code | Meaning |
|---|---|
| 200 | Success |
| 400 | Bad request: validation or business rejection (body contains `error.code`) |
| 401 | Unauthorized: key or signature wrong |
| 400 `bad_schema` | [TESTED] Parameter validation failed: `{"error":{"code":"bad_schema","context":{"schema_errors":[{"code":"validation_error","message":"maximum 10 symbols allowed","param":"identifier"}]}},"success":false}`. Log `context.schema_errors[].message`, which is human-readable. |
| 403 | Forbidden: blocked by CDN (missing User-Agent / blocked IP). [TESTED] the body is **HTML**, not JSON |
| 404 | Resource not found. [TESTED] an unknown path returns the plain-text body `Not Found` (not JSON) |
| 405 | Wrong HTTP method. [TESTED] on demo an unsupported method (PATCH) returns **403 HTML**, not 405 |
| 406 | Non-JSON format requested |
| 429 | Rate limited. Read the `X-RATE-LIMIT-RESET` header (ms) |
| 500 | Exchange internal error. Retry with backoff, but **reconcile before re-sending orders** |
| 503 | Maintenance. Pause trading |

### 6.3 Pagination (cursor based)
- Used by `/v2/products`, `/v2/orders`, `/v2/orders/history`, `/v2/fills`, `/v2/wallet/transactions`.
- Query params: `page_size`, `after`, `before`. Pass `meta.after` from the previous response as `after` to get the next page. When `meta.after` is `null`, you have reached the last page.
- `/v2/orders/history` and `/v2/fills`: **max `page_size` = 50**. Larger values return 50.
- [LIVE-CHECKED] The products response `meta` also contains `limit` and `total_count`.

---

## 7. REST endpoint reference

All paths are relative to the base URL and start with `/v2`. "Auth" means signed headers are required. "W" is the rate-limit weight (see §13).

### 7.1 Public market data (no auth)
| Method & path | W | Params | Returns |
|---|---|---|---|
| `GET /v2/products` | 3 | `contract_types` (comma list, e.g. `perpetual_futures`), `states` (`live`, ...), `expiry` (YYYY-MM-DD), `page_size` (default 100), `after`, `before` | Array of Product |
| `GET /v2/products/{symbol}` | 3 | — | Product |
| `GET /v2/tickers` | 3 | `contract_types`, `underlying_asset_symbols`, `expiry_date` (DD-MM-YYYY) | Array of Ticker |
| `GET /v2/tickers/{symbol}` | 3 | Symbol, or comma list of **max 10** | Ticker |
| `GET /v2/l2orderbook/{symbol}` | 3 | `depth` (levels per side) | `{"symbol","buy":[{"price","size","depth"}],"sell":[...],"last_updated_at"}`. `size` is in contracts; `depth` is the cumulative size. `buy` is sorted best (highest) first, `sell` best (lowest) first. |
| `GET /v2/trades/{symbol}` | 1 | — | [TESTED] `result` is a **bare list** (docs wrongly say `{"trades":[...]}`) of 50 most recent, newest first: `[{"size":50,"timestamp":1795693962000000,"symbol":"BTCUSD","price":"60709.5","buyer_role":"taker","seller_role":"maker"}]` |
| `GET /v2/history/candles` | 3 | **All required:** `resolution`, `symbol`, `start`, `end` (Unix **seconds**; values ≥ 1e10, i.e. milliseconds, are rejected with `bad_schema`) | `[{"time","open","high","low","close","volume"}]`. [TESTED] max **4000** candles per call (docs say 2000); if the range is larger, the **newest** 4000 are returned |
| `GET /v2/settings` | 1 | — | [TESTED] Undocumented but public: `server_time` (µs), `app_status`, `under_maintenance`, `maintenance_*_time`, `allowed_margin_modes` (`isolated`, `portfolio`, `cross`), `enabled_wallets` (`USD`, `INR`, `BTC`, `ETH`), `signal_trading_automation` (`["tradingview"]`), `fiat_to_usd`. **CDN-cached ~5 s, so never use `server_time` for clock sync.** |
| `GET /v2/history/sparklines` | 1 | `symbols` (e.g. `ETHUSD,MARK:BTCUSD`) | Sparkline data |
| `GET /v2/assets` | 1 | — | Assets |
| `GET /v2/indices` | 1 | — | Indices |
| `GET /v2/stats` | 1 | — | Exchange stats |
| `GET /v2/rate_limits/quota` | 1 | — | `{"current_quota":18,"remaining_time_in_milliseconds":164190}` [LIVE-CHECKED] |

Candle details:
- `resolution` values: `1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 6h, 1d, 1w`. [TESTED] `12h` is **rejected by REST** (400 `bad_schema`) but works on the WebSocket. `7d` is rejected.
- `symbol` may be `BTCUSD` (traded-price candles), `MARK:BTCUSD` (mark-price candles; `volume` is `null`), `FUNDING:BTCUSD` (o/h/l/c = funding rate, e.g. `0.01`), or an index such as `.DEXBTUSD`. [TESTED] `OI:BTCUSD` returns an **empty list** on demo.
- [LIVE-CHECKED] **Candles are returned newest-first.** Sort ascending by `time` before feeding indicators.
- `time` is the candle **open** time in Unix seconds. o/h/l/c/v are JSON numbers. Volume is in contracts.
- To get more than 4000 candles, page backwards by moving `end`.
- The **last candle is still forming** (incomplete). Most strategies should drop it or treat it specially.

**Ticker object fields** (REST) [TESTED on demo]: `close, contract_type, contract_value, description, funding_rate, greeks, high, leverage, low, ltp_change_24h, mark_basis, mark_change_24h, mark_high_24h, mark_low_24h, mark_price, oi, oi_change_usd_6h, oi_contracts, oi_reduce_only_mode, oi_value, oi_value_symbol, oi_value_usd, open, price_band{lower_limit,upper_limit}, product_id, product_trading_status, quotes{best_ask,best_bid,ask_size,bid_size,ask_iv,bid_iv,mark_iv,impact_mid_price}, size, sort_priority, spot_price, symbol, tags, tick_size, time, timestamp, top_tag, turnover, turnover_symbol, turnover_usd, underlying_asset_symbol, volume`.

**REST caching gotcha [TESTED]:** `/v2/tickers*` (and `/v2/settings`) responses are served by CloudFront with `Cache-Control: public,max-age=5`. **A REST ticker can be up to 5 s stale**, and two calls within the same window return the identical `timestamp`. `/v2/l2orderbook` is *not* cached (`max-age=0, private`). For live prices use the WebSocket; use REST tickers only for warm-up and sanity checks.

**Unknown symbol gotcha [TESTED]:** `GET /v2/tickers/NOPEUSD` returns **HTTP 200 with `"result": null`**, not an error. `GET /v2/products/NOPEUSD` and `/v2/l2orderbook/NOPEUSD` return 400 `{"error":{"code":"invalid_contract"}}`. Always null-check ticker results.

**Lookups by numeric id [TESTED]:** `/v2/products/84` and `/v2/l2orderbook/84` both work with the product id instead of the symbol.

**L2 orderbook [TESTED]:** without `depth`, all levels are returned (≈190 bids / 250 asks for BTCUSD). `size` is an int; `depth` (cumulative) is a string that is **often in scientific notation** (`"5.113E+4"`, `"1.43224E+6"`).

**Product object fields:** `id`, `symbol`, `description`, `contract_type`, `state`, `trading_status`, `disruption_reason`, `notional_type`, `contract_value`, `contract_unit_currency`, `tick_size`, `initial_margin`, `maintenance_margin`, `initial_margin_scaling_factor`, `maintenance_margin_scaling_factor`, `default_leverage`, `max_leverage_notional`, `position_size_limit`, `position_notional_limit`, `impact_size`, `impact_notional`, `price_band`, `taker_commission_rate`, `maker_commission_rate`, `liquidation_penalty_factor`, `funding_method`, `annualized_funding`, `basis_factor_max_limit`, `underlying_asset{}`, `quoting_asset{}`, `settling_asset{}`, `spot_index{}`, `product_specs{rate_exchange_interval,...}`, `launch_time`, `settlement_time`, `settlement_price`, `strike_price`, `is_quanto`, `ui_config`, `created_at`, `updated_at`.

### 7.2 Orders (Auth, Trading permission)
| Method & path | W | Purpose |
|---|---|---|
| `POST /v2/orders` | 5 | Place an order (see §8.1) |
| `PUT /v2/orders` | 5 | Edit an open/pending order (see §8.4) |
| `DELETE /v2/orders` | 5 | Cancel one order (see §8.5) |
| `DELETE /v2/orders/all` | 5 | Cancel all orders, with filters |
| `POST /v2/orders/batch` | 25 | Place up to 50 limit orders on one product |
| `PUT /v2/orders/batch` | 25 | Edit up to 50 orders |
| `DELETE /v2/orders/batch` | 25 | Cancel up to 50 orders |
| `POST /v2/orders/bracket` | 5 | Attach TP/SL bracket to an **existing position** |
| `PUT /v2/orders/bracket` | 5 | Edit bracket prices of an order |
| `GET /v2/orders` | 3 | Active orders (open + pending) |
| `GET /v2/orders/{order_id}` | 1 | One order by exchange id |
| `GET /v2/orders/client_order_id/{client_oid}` | 1 | One order by your `client_order_id` |
| `GET /v2/orders/history` | 10 | Closed and cancelled orders |
| `GET /v2/fills` | 10 | Your trade executions |
| `GET /v2/fills/history/download/csv` | — | Fills CSV |
| `POST /v2/products/{product_id}/orders/leverage` | 1 | Set leverage for a product: body `{"leverage": "10"}` |
| `GET /v2/products/{product_id}/orders/leverage` | 1 | Get leverage: `{"leverage":10,"order_margin":"563.2","product_id":84}` |

`GET /v2/orders` query params: `product_ids` (comma list, **max 10**; omitted means all), `states` (`open,pending`), `contract_types`, `order_types` (`market`, `limit`, `stop_market`, `stop_limit`, `all_stop`), `start_time`/`end_time` (µs), `after`, `before`, `page_size`.
`GET /v2/orders/history` and `GET /v2/fills` take the same filters (minus `states`); `page_size` max 50.

### 7.3 Positions (Auth)
| Method & path | W | Purpose |
|---|---|---|
| `GET /v2/positions?product_id=84` or `?underlying_asset_symbol=BTC` | 3 | **Real-time** position: `size`, `entry_price` only. Send exactly one of the two params. |
| `GET /v2/positions/margined` | 3 | All open positions with full fields (margin, liquidation price, PnL). Params: `product_ids` (max 10), `contract_types`. **May lag up to ~10 s after a fill.** |
| `POST /v2/positions/change_margin` | 5 | Body `{"product_id":84,"delta_margin":"25"}`: a positive value adds isolated margin, a negative value removes it |
| `PUT /v2/positions/auto_topup` | 1 | Body `{"product_id":84,"auto_topup":true}` |
| `POST /v2/positions/close_all` | 1 | Body `{"close_all_portfolio":true,"close_all_isolated":true,"user_id":<your id>}`. Closes positions on healthy products. **Does not cancel open orders.** Returns `result.skipped_products[]` with `reason` ∈ `market_disrupted_cancel_only_mode`, `market_disrupted_post_only_mode`, `market_disrupted`. |

**Position object:** `user_id`, `product_id`, `product_symbol`, `size` (**signed**: >0 long, <0 short, 0 flat), `entry_price`, `margin`, `liquidation_price`, `bankruptcy_price` (null until computed), `mark_price`, `adl_level`, `commission`, `realized_pnl`, `realized_funding`, `realized_cashflow`, `unrealized_pnl`, `unrealized_cashflow`, `margin_mode` (`isolated`/`portfolio`), `auto_topup`, `created_at`, `updated_at`, `product` (full product, on margined endpoint).

### 7.4 Wallet and account (Auth)
| Method & path | W | Purpose |
|---|---|---|
| `GET /v2/wallet/balances` | 3 | Array of Wallet objects. `meta` holds `net_equity` and `robo_trading_equity`. |
| `GET /v2/wallet/transactions` | 10 | Ledger: `asset_ids`, `start_time`, `end_time`, `transaction_types`, pagination. Types include `cashflow`, `deposit`, `withdrawal`, `commission`, `conversion`, `funding`, `settlement`, `liquidation_fee`, `spot_trade`, and others. |
| `GET /v2/users/trading_preferences` / `PUT` | 1 | Preferences such as `default_auto_topup` |
| `PUT /v2/users/margin_mode` | 1 | Body `{"margin_mode":"isolated"}` or `"portfolio"` |
| `GET /v2/sub_accounts` | 1 | Sub-accounts |
| `PUT /v2/users/update_mmp`, `PUT /v2/users/reset_mmp` | 1 | Market Maker Protection (market makers only) |

Note: `GET /v2/profile` is **not accessible with API keys** (since 19.08.2026).

**Wallet object:** `asset_id`, `asset_symbol`, `balance` (deposits − withdrawals + realized cashflows), `available_balance` (= balance − blocked margin; **use this for sizing**), `available_balance_for_robo`, `blocked_margin`, `order_margin`, `position_margin`, `commission`, `portfolio_margin`, `cross_order_margin`, `cross_position_margin`, `cross_commission`, `cross_locked_collateral`, `cross_asset_liability`, `interest_credit`, `trading_fee_credit`, `pending_trading_fee_credit`, `pending_referral_bonus`, `unvested_amount`, `id`, `user_id`.

### 7.5 Fill object
`id` (UUID), `order_id`, `product_id`, `product_symbol`, `side`, `size`, `price`, `notional`, `role` (`maker`/`taker`), `commission` (**negative = rebate earned**), `fill_type` (`normal`, `adl`, `liquidation`, `settlement`, `otc`), `settling_asset_id`, `settling_asset_symbol`, `created_at`, `meta_data`.

### 7.6 Heartbeat / Dead Man Switch (Auth)
`POST /v2/heartbeat/create`, `POST /v2/heartbeat`, `GET /v2/heartbeat`. See §14.

---

## 8. Orders in depth

### 8.1 Place order: `POST /v2/orders`

**Request body fields**

| Field | Type | Required | Values / rules |
|---|---|---|---|
| `product_id` | int | one of these two | Product id (demo BTCUSD = 84) |
| `product_symbol` | string | one of these two | e.g. `"BTCUSD"`. **Send only one** of `product_id` / `product_symbol`. |
| `size` | int | **yes** | Number of contracts, ≥ 1 |
| `side` | string | **yes** | `"buy"` or `"sell"` |
| `order_type` | string | **yes** | `"limit_order"` or `"market_order"` |
| `limit_price` | string | for limit orders | > 0 and a multiple of `tick_size`. Omit for market orders. |
| `time_in_force` | string | no (default `gtc`) | `"gtc"` (good till cancel) or `"ioc"` (immediate or cancel). **`fok` is NOT supported** (removed 2024). |
| `post_only` | bool | no | `true` = maker only. Rejected (`immediate_execution_post_only`) if it would cross. |
| `reduce_only` | bool | no | `true` = may only reduce an existing position, never open or flip one |
| `client_order_id` | string | no (strongly recommended) | **Max 32 chars**, must be **unique among your open orders**. Use for idempotency. |
| `stop_order_type` | string | for stops | `"stop_loss_order"` or `"take_profit_order"` (`liquidation_order` is system-only) |
| `stop_price` | string | for stops (unless trailing) | Trigger price |
| `trail_amount` | string | for trailing stop | Trailing distance in price units. Required if `stop_price` is empty. |
| `stop_trigger_method` | string | no | `"mark_price"`, `"last_traded_price"`, `"spot_price"` |
| `bracket_stop_loss_price` | string | no | Attach SL to this entry order (trigger) |
| `bracket_stop_loss_limit_price` | string | no | SL limit price (omit for market SL) |
| `bracket_take_profit_price` | string | no | Attach TP (trigger) |
| `bracket_take_profit_limit_price` | string | no | TP limit price (omit for market TP) |
| `bracket_trail_amount` | string | no | Trailing SL for the bracket |
| `bracket_stop_trigger_method` | string | no | `"mark_price"`, `"last_traded_price"`, `"spot_price"` |
| `mmp` | string | no | `"disabled"` (default) or `"mmp1"`…`"mmp5"` (market makers) |
| `cancel_orders_accepted` | bool | no | `true` = exchange may cancel your other orders on this product to free margin |

**Response:** HTTP 200 with `{"success":true,"result": <Order>}`, or HTTP 400 with `{"success":false,"error":{"code":"...","context":{...}}}`.

**Order object (response):**
```json
{
  "id": 13452112, "user_id": 1, "product_id": 84, "product_symbol": "BTCUSD",
  "size": 10, "unfilled_size": 10, "side": "buy",
  "order_type": "limit_order", "limit_price": "59000", "time_in_force": "gtc",
  "post_only": false, "reduce_only": false, "client_order_id": "b1-ent-000123",
  "state": "open", "average_fill_price": null,
  "stop_order_type": null, "stop_price": null, "trail_amount": null, "stop_trigger_method": null,
  "bracket_order": false, "bracket_stop_loss_price": null, "bracket_stop_loss_limit_price": null,
  "bracket_take_profit_price": null, "bracket_take_profit_limit_price": null, "bracket_trail_amount": null,
  "cancellation_reason": null, "mmp": "disabled",
  "paid_commission": "0", "commission": "0",
  "created_at": "1725865012000000", "updated_at": "1725865012000000"
}
```

### 8.2 Order recipes (request bodies)

**Market buy 5 contracts:**
```json
{"product_symbol":"BTCUSD","size":5,"side":"buy","order_type":"market_order","client_order_id":"mkt-0001"}
```

**Limit sell, GTC:**
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"limit_order","limit_price":"61000.0","time_in_force":"gtc","client_order_id":"lmt-0002"}
```

**Post-only (maker) limit buy:**
```json
{"product_symbol":"BTCUSD","size":5,"side":"buy","order_type":"limit_order","limit_price":"60500.0","post_only":true,"client_order_id":"mkr-0003"}
```

**IOC limit (fill what is possible now, cancel the rest):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"buy","order_type":"limit_order","limit_price":"60700.0","time_in_force":"ioc","client_order_id":"ioc-0004"}
```

**Close a long position of 5 safely (reduce-only market):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"market_order","reduce_only":true,"client_order_id":"cls-0005"}
```

**Stop-loss market (sell 5 if mark price falls to 59,000):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"market_order","stop_order_type":"stop_loss_order","stop_price":"59000.0","stop_trigger_method":"mark_price","reduce_only":true,"client_order_id":"sl-0006"}
```

**Stop-limit (trigger 59,000, limit 58,900):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"limit_order","stop_order_type":"stop_loss_order","stop_price":"59000.0","limit_price":"58900.0","stop_trigger_method":"mark_price","reduce_only":true,"client_order_id":"sl-0007"}
```

**Take-profit market (sell 5 when last price reaches 63,000):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"market_order","stop_order_type":"take_profit_order","stop_price":"63000.0","stop_trigger_method":"last_traded_price","reduce_only":true,"client_order_id":"tp-0008"}
```

**Trailing stop (trail 300 USD below the best price reached).** [TESTED] **`trail_amount` must be NEGATIVE for sell stops** (and positive for buy stops); a positive value on a sell gives `bad_schema` "Trail amount should be negative for sell stop orders". The exchange computes the initial `stop_price` itself (trail −1000 gave stop 59641.36 at mark 60646).
```json
{"product_symbol":"BTCUSD","size":5,"side":"sell","order_type":"market_order","stop_order_type":"stop_loss_order","trail_amount":"-300","stop_trigger_method":"mark_price","reduce_only":true,"client_order_id":"trl-0009"}
```

**Entry order with attached bracket (TP + SL created once the entry fills):**
```json
{"product_symbol":"BTCUSD","size":5,"side":"buy","order_type":"limit_order","limit_price":"60500.0",
 "bracket_stop_loss_price":"59500.0","bracket_take_profit_price":"62500.0",
 "bracket_stop_trigger_method":"mark_price","client_order_id":"brk-0010"}
```

**Bracket on an already-open position, `POST /v2/orders/bracket`** (no size: it covers the whole position; only **one** bracket per open position):
```json
{"product_symbol":"BTCUSD",
 "stop_loss_order":{"order_type":"market_order","stop_price":"59500.0"},
 "take_profit_order":{"order_type":"limit_order","stop_price":"62500.0","limit_price":"62450.0"},
 "bracket_stop_trigger_method":"mark_price"}
```
Response: `{"success": true}`. The error `position_bracket_exist_or_invalid_data` means a bracket already exists or the prices are inconsistent.

Pending (untriggered) stop orders have `state = "pending"`. When triggered they become regular orders (`reason: "stop_trigger"` on the WebSocket orders channel).

### 8.3 Validation checklist before sending any order (client-side)
1. Product exists, `state == "live"` and `trading_status == "operational"`.
2. `size` is an integer ≥ 1, and the resulting position is within `position_size_limit` and your own risk limits.
3. `limit_price` / `stop_price` are rounded to `tick_size` and strings, `> 0`, inside the price band.
4. Stop direction is sane: a long's SL is below current mark, a long's TP above (and the reverse for shorts). Otherwise it triggers immediately.
5. `client_order_id` is ≤ 32 chars and not used by any currently open order.
6. Enough `available_balance` for margin plus fees (or let the exchange reject with `insufficient_margin`).
7. Leverage is set for the product **before** the first order (§10.2).
8. Exits use `reduce_only: true`, so a late exit can never open an opposite position.

### 8.4 Edit order: `PUT /v2/orders`
```json
{"id":13452112,"product_symbol":"BTCUSD","limit_price":"60550.0","size":8}
```
- `id` is required. **`size` is the new TOTAL size**, not a delta. (Docs say `size` is required; [TESTED] an edit without `size` was accepted on demo. Send it anyway.)
- [TESTED] The edit keeps the **same order id**. Editing a cancelled/filled order → `400 open_order_not_found`.
- Editable: `limit_price`, `size`, `post_only`, `stop_price`, `trail_amount`, `mmp`.
- An edit re-runs all risk checks. Errors are the "edit order errors" in §12.4 (e.g. `open_order_not_found` if the order filled or was cancelled meanwhile).
- An edit is cheaper and faster than cancel + new. Prefer it when re-quoting.

### 8.5 Cancel order: `DELETE /v2/orders`
```json
{"id":13452112,"product_id":84}
```
or by client id:
```json
{"client_order_id":"lmt-0002","product_id":84}
```
- Returns the cancelled Order (state `cancelled`, `cancellation_reason` e.g. `"cancelled_by_user"`).
- If the order already filled or was cancelled: [TESTED] `400 {"error":{"code":"open_order_not_found"}}`. **Treat "already gone" as success**, then fetch the order to learn its final state.
- [TESTED] A lookup of an unknown id or client id gives `400 order_not_found` (not 404). Lookup by `client_order_id` keeps working **after** the order is cancelled/filled.
- Cancels are **exempt from the per-product matching-engine rate limit**, but still cost REST weight.

### 8.6 Cancel all: `DELETE /v2/orders/all`
```json
{"product_id":84,"cancel_limit_orders":true,"cancel_stop_orders":true,"cancel_reduce_only_orders":true}
```
- Without `product_id`, `contract_types` (e.g. `"perpetual_futures"`) can be used. If `product_id` is given, `contract_types` is ignored. With neither, **everything** is cancelled.
- Returns `{"success": true}`.
- Use it in the **kill switch** and at bot startup if you want a clean slate.

### 8.7 Batch orders
`POST /v2/orders/batch`:
```json
{"product_symbol":"BTCUSD","orders":[
  {"size":2,"side":"buy","order_type":"limit_order","limit_price":"60400.0","client_order_id":"g-b1"},
  {"size":2,"side":"sell","order_type":"limit_order","limit_price":"60900.0","client_order_id":"g-s1"}
]}
```
- **Max 50 orders** (documented), all on the **same product**. [TESTED] demo accepted batches of **51 and 60** orders: the limit is not enforced there, but it may be on live, so stay ≤ 50.
- [TESTED] A batch is **not atomic**: HTTP 200 even if some items are rejected. Each item comes back as an order object, and a rejected one appears with `state: "cancelled"` and a `cancellation_reason` (e.g. `immediate_execution_post_only`). **The result order is not guaranteed to match the request order**, so match items by `client_order_id`.
- [TESTED] Batch create runs the margin check for the **whole batch first**: 51 orders with too little balance → one `insufficient_margin` for the whole request (`context.required_additional_balance`).
- [TESTED] Account limit: **max 100 open orders** → `max_orders_count_exceeded` with `context.limit: 100`.
- **Limit orders only**, no stop orders, and `ioc` is not allowed (everything is GTC). [TESTED] `ioc` → `bad_schema` "Allowed values are gtc" (`param: orders.0.time_in_force`).
- `PUT /v2/orders/batch`: `orders: [{"id","limit_price","size","post_only","mmp"}]`
- `DELETE /v2/orders/batch`: `orders: [{"id"}]` or `[{"client_order_id"}]`
- Each order in a batch counts as one matching-engine operation (50 orders = 50 ops). REST weight is 25 per batch call.
- A batch can partially succeed. Inspect the result **per order** [VERIFY the exact per-order result shape on demo before relying on it].

### 8.8 Idempotency and the "unknown outcome" problem
When `POST /v2/orders` times out or returns 5xx, **you do not know whether the order was placed.** Never blindly re-send. Instead:
1. Always set a unique `client_order_id` (e.g. `f"{strategy}-{epoch_ms}-{counter}"`, ≤ 32 chars).
2. On timeout or 5xx: `GET /v2/orders/client_order_id/{cid}`.
   - Found: the order exists; adopt it into local state.
   - 404 / not found: check `GET /v2/orders/history` (it may have filled instantly), and also watch the WebSocket `orders` channel. Only then re-send, **with a new `client_order_id`**.

---

## 9. Order lifecycle, states and reasons

**States (`state`)**

| State | Meaning |
|---|---|
| `pending` | Stop / take-profit / trailing order waiting for its trigger |
| `open` | Resting on the order book (possibly partially filled: `unfilled_size < size`) |
| `closed` | Fully filled |
| `cancelled` | Cancelled by the user, IOC remainder, post-only reject, risk, liquidation, etc. `cancellation_reason` says why (e.g. `"cancelled_by_user"`) |

Typical flows:
```
limit gtc :  (accepted) open ──partial fills──▶ open ──last fill──▶ closed
                              └──cancel──▶ cancelled (unfilled_size > 0 possible after partial fills)
market    :  closed (fully filled)  |  cancelled remainder if not enough liquidity
ioc limit :  closed  |  cancelled (unfilled remainder)
stop      :  pending ──trigger──▶ open/closed ──▶ ...  |  pending ──cancel──▶ cancelled
```

**WebSocket `orders` channel `reason` values:** `fill`, `stop_update` (trailing stop moved), `stop_trigger` (stop fired), `stop_cancel`, `liquidation`, `self_trade`, or null.
**`action` values:** `create`, `update`, `delete`, plus `snapshot` on subscribe.

**Partial fills:** `filled = size - unfilled_size`. `average_fill_price` is the VWAP of the fills so far (null if nothing has filled).

**Self-trade protection:** if your new order would match your own resting order on the opposite side, it is rejected (`overlapping_buy_sell_orders`) or cancelled (`reason: self_trade`). Grid and market-making bots must avoid crossing their own quotes.

---

## 10. Positions, leverage, margin, fees, funding, liquidation

### 10.1 Margin modes
- **Isolated** (`isolated`): margin is allocated per position. A loss on one position cannot draw from others. **Recommended for bots** because risk per trade is bounded.
- **Portfolio** (`portfolio`): margin is shared across positions and risk is netted (a cross-style mode). Wallet fields named `cross_*` refer to it.
- Change with `PUT /v2/users/margin_mode` `{"margin_mode":"isolated"}`. Do it before opening positions; switching may be refused with open positions/orders (`trading_not_allowed_on_current_margin_mode`).

### 10.2 Leverage
- Leverage is set **per product**: `POST /v2/products/{product_id}/orders/leverage` with `{"leverage":"10"}`. It applies to new orders on that product, and changes margin on open orders/positions.
- Allowed range: up to roughly `100 / initial_margin` (initial_margin is a percentage). Demo BTCUSD `initial_margin = 0.5` → about 200x max; ETHUSD `1` → about 100x. Effective max leverage **decreases as position notional grows** (`initial_margin_scaling_factor`, leverage brackets).
- Errors: `max_leverage_exceeded`, `min_leverage_exceeded`, `leverage_limit_exceeded` (notional too big for that leverage bracket). [TESTED] The error context gives the allowed range: `{"code":"max_leverage_exceeded","context":{"max_leverage":"200","min_leverage":"0.1"}}`. Fractional leverage (`"2.5"`) and an int (`10`) are both accepted; a non-number gives `bad_schema` "Expected a BigDecimal value". The GET response also has `leverage_type: "contract"`.
- Demo default leverage [LIVE-CHECKED]: BTCUSD 10x, ETHUSD 5x. **Always set leverage explicitly at startup**; never rely on defaults.

### 10.3 Fees [LIVE-CHECKED on demo for BTCUSD/ETHUSD]
- Taker **0.05%** of notional (`taker_commission_rate = 0.0005`); maker **0.02%** (`0.0002`).
- [TESTED] **18% GST is added on top of every fee**, so the effective taker fee is **0.059%** (measured: commission 0.03577878 on notional 60.642). Effective maker fee ≈ 0.0236%. Wallet `commission` transactions show `meta_data.amount_without_gst` and `gst` separately. Use the GST-inclusive rates in PnL and backtests.
- Fees for **closing** a position are reserved (blocked) up front, so margin used slightly exceeds notional/leverage.
- Error `insufficient_commission` means the balance cannot cover fees.
- Many small taker trades are expensive: a round trip costs about 0.1% of notional, which at 10x leverage is about 1% of margin. Strategies must beat this.

### 10.4 Funding (perpetuals)
- Perpetuals exchange funding between longs and shorts periodically. Demo BTCUSD/ETHUSD `product_specs.rate_exchange_interval = 28800` s, i.e. **every 8 hours** [LIVE-CHECKED].
- The WebSocket `funding_rate` channel gives `fr` (rate), `fi` (interval, 28800) and `nfr` (next funding time, µs). The REST ticker gives `funding_rate`. The value `0.01` appears to be a **percentage** per interval (0.01%) [VERIFY].
- Positive rate: longs pay shorts. Funding shows in `realized_funding` on positions and as `funding` wallet transactions.

### 10.5 Liquidation
- Every position has `liquidation_price` and `bankruptcy_price`. Positions are marked using the **mark price** (not last traded price). If mark crosses the liquidation price, the position is liquidated with a penalty.
- `auto_topup` (isolated) automatically adds margin from the wallet to avoid liquidation. Decide deliberately whether the bot wants it.
- ADL (auto-deleveraging) can reduce profitable positions in extreme events. It appears as fills with `fill_type = "adl"` / `reason: "adl"`.
- Bot rule: track the distance of mark from liquidation price. Reduce or close long before liquidation. Stops should use `mark_price` triggers to align with liquidation logic.

### 10.6 Two position endpoints, use both correctly
- `GET /v2/positions?product_id=X` gives **instant**, authoritative `size` and `entry_price`. Use it for decisions.
- `GET /v2/positions/margined` gives full detail but **may lag about 10 s**. Use it for monitoring and liquidation prices.
- Best real-time source: the WebSocket `positions` channel plus the `v2/user_trades` field `po` (position size after each fill).

---

## 11. WebSocket API

### 11.1 Endpoints and limits
| Endpoint (demo) | Use |
|---|---|
| `wss://socket-ind-pub.testnet.deltaex.org` | **Public** market data, new compact channels: `ticker`, `ob_l1`, `ob_l2`, `ob_updates`, `trades`, `mark_price`, `candlestick_<res>`, `spot_price`, `funding_rate`, `system_status` |
| `wss://socket-ind.testnet.deltaex.org` | **Private** channels after `key-auth`: `orders`, `positions`, `margins`, `v2/user_trades`, `user_trades`, `portfolio_margins`, `mmp_trigger`. Also `product_updates`, `spot_30mtwap_price`, and some legacy public channels |

- **Connection rate limit:** 150 new connections per 5 minutes per IP. Exceeding it gives HTTP 429 on connect. Then **wait 5–10 minutes**. Use exponential backoff on reconnect; never reconnect in a tight loop.
- **Idle timeout:** the docs say the server disconnects if there is **no activity within 60 s** after connecting. [TESTED] On demo, idle sockets with no subscription and no heartbeat were **not** dropped within 100 s on either endpoint. Do not rely on that: enable the heartbeat anyway (§11.3).
- **Endpoint/channel matrix [TESTED]:** the two endpoints accept **different channel names**, and the same name can produce **different payload formats**:

| Channel | Public `socket-ind-pub` | Private `socket-ind` |
|---|---|---|
| `ticker`, `ob_l1`, `ob_l2`, `ob_updates`, `trades` | ✅ new compact format | `ticker`, `ob_l1`, ... accepted, but use the public endpoint |
| `mark_price`, `candlestick_<res>`, `spot_price`, `funding_rate`, `system_status` | ✅ new compact format (`p`, `sy`, `ts`...) | ✅ but **legacy verbose format** (`price`, `symbol`, `timestamp`, `candle_start_time`, ...) |
| `v2/ticker`, `l1_orderbook`, `l2_orderbook`, `l2_updates`, `all_trades` (legacy) | ❌ "subscription forbidden on this invalid channel" | ✅ still streaming on 2026-11-26 despite deprecation. **Do not use.** |
| `spot_30mtwap_price` | ❌ invalid channel | ✅ |
| `product_updates` | accepted (no events seen) | ✅ (on subscribe it streamed ~20 messages in 10 s containing **full product objects** for products entering auction; filter by symbol) |
| `orders`, `positions`, `margins`, `v2/user_trades`, `user_trades`, `portfolio_margins`, `mmp_trigger` | ❌ **the whole subscribe message is rejected**: `{"type":"error","message":"Subscription forbidden: Invalid channel array"}` | ✅ after `key-auth` |

  **Rule:** market data on the public endpoint and account data on the private endpoint. Parse by endpoint, because the same channel name has a different schema on each.
- `ob_l2` and `ob_updates`: max **100 symbols per connection**.
- **Deprecations (important as of Nov 2026):** the legacy channels `l1_orderbook`, `l2_orderbook`, `l2_updates`, `v2/ticker`, `all_trades` and `v2/spot_price` on the private endpoint are deprecated (final removal 31 Oct 2026 for the order-book ones; [LIVE-CHECKED] `v2/ticker` and `l1_orderbook` still answered on demo on 2026-11-26, but **do not build on them**). The `announcements` channel is replaced by `system_status`. The old `{"type":"auth"}` WebSocket auth is deprecated; use `key-auth`.

### 11.2 Message framing
All messages are JSON text frames. Client → server messages have a `type`: `subscribe`, `unsubscribe`, `key-auth`, `unauth`, `enable_heartbeat`, `disable_heartbeat`, `ping`. Server → client messages have a `type` equal to the channel name, or `subscriptions`, `heartbeat`, `key-auth`, `pong`.

### 11.3 Keep-alive
**Heartbeat (recommended):**
```json
{"type":"enable_heartbeat"}
```
The server then sends `{"type":"heartbeat","ts_origin":...,"ts_publish":...}`. [TESTED] On demo the heartbeat arrives **every 5 s** on both endpoints (the first one immediately, the second after ~3 s), **not every 30 s** as the docs say. Client logic: keep a watchdog timer, reset it on every heartbeat (or any message). If nothing arrives for 35 s (the documented safe value; 15 s is also fine given the observed 5 s rate), close the socket and reconnect. Disable with `{"type":"disable_heartbeat"}`. There is no reply message to `enable_heartbeat` other than the heartbeats themselves.

**Ping/pong (alternative):** send `{"type":"ping"}` (or a ping frame) about every 30 s; expect `{"type":"pong"}` within 5 s, or reconnect. [TESTED] JSON `{"type":"ping"}` → `{"type":"pong"}` on both endpoints; a WebSocket protocol ping frame → pong frame (opcode 10). Unknown message types and non-JSON text get **no reply at all** (silently ignored).

### 11.4 Authentication (private endpoint only)
```
prehash   = "GET" + timestamp + "/live"
signature = hex(HMAC_SHA256(api_secret, prehash))
```
```json
{"type":"key-auth","payload":{"api-key":"<KEY>","signature":"<SIG>","timestamp":"1795693063"}}
```
- Timestamp in **seconds**. The docs describe it as a number; the official sample sends a string. Either is used; keep it identical to the one in the prehash. Must arrive within 5 s.
- Success: `{"type":"key-auth","success":true,"status_code":200,"status":"authenticated"}`
- Failures (all have `"type":"key-auth","success":false`):

| status_code | status | Meaning |
|---|---|---|
| 400 | `incomplete_payload` | Missing api-key / signature / timestamp |
| 408 | `request_expired` | Timestamp outside the 5 s window |
| 404 | `api_key_not_found` | Wrong key or wrong environment |
| 401 | `invalid_signature` | Bad signature |
| 401 | `ip_not_whitelisted` | IP not whitelisted (message contains your IP) |
| 500 | `internal_server_error` | Server error, retry later |

- **Subscribe to private channels only after receiving the success message.**
- Logout without closing: `{"type":"unauth","payload":{}}`.
- After every reconnect you must **re-auth and re-subscribe**.

### 11.5 Subscribe and unsubscribe
```json
{"type":"subscribe","payload":{"channels":[
  {"name":"ticker","symbols":["BTCUSD","ETHUSD"]},
  {"name":"ob_l1","symbols":["BTCUSD"]},
  {"name":"candlestick_1m","symbols":["BTCUSD","MARK:BTCUSD"]}
]}}
```
Server reply lists **all** current subscriptions:
```json
{"type":"subscriptions","channels":[{"name":"ticker","symbols":["BTCUSD","ETHUSD"]}, ...]}
```
A failed channel appears with an `error` key instead of `symbols`:
```json
{"type":"subscriptions","channels":[{"name":"orders","error":"subscription forbidden on orders. Unauthorized user"}]}
```
**Always check every channel in the `subscriptions` reply for an `error` key.**

[TESTED] Subscription error formats seen on demo:
| Situation | Server reply |
|---|---|
| Unknown channel name | `{"type":"subscriptions","channels":[{"name":"no_such_channel","error":"subscription forbidden on this invalid channel"}]}` |
| Channel needs symbols but none given | `{"name":"ticker","error":"subscription forbidden without symbol array on this channel"}` |
| Private channel before auth (private endpoint) | `{"name":"orders","error":"subscription forbidden on this channel. Unauthorized user"}` |
| Private channel on the **public** endpoint | `{"type":"error","message":"Subscription forbidden: Invalid channel array"}`, and **the entire message is rejected, including the valid channels in it** |
| Unknown symbol (e.g. `NOPEUSD`) | **Accepted silently**: listed in `subscriptions`, then no data. Validate symbols against `/v2/products` yourself. |
| `mark_price` with `["all"]` on the public endpoint | **The server drops the connection** (reproduced 2/2). Subscribe explicit `MARK:<symbol>` lists. |
| `ticker` with `["all"]` or `["perpetual_futures"]` | Accepted but **no data**. List the symbols explicitly. |
| `trades` with `["all"]`, `funding_rate` with `["perpetual_futures"]` | Work |
| Unsubscribe | Reply type is **`unsubscribed`**: `{"type":"unsubscribed","channels":[{"name":"ob_l1"}]}`; data stops immediately |

Because one bad channel can reject a whole message, **send one channel per subscribe message** (or small groups you know are valid), so a single mistake cannot silently kill all your feeds.

Rules:
- Most channels **send nothing if `symbols` is omitted**.
- `["all"]` subscribes to every contract where supported (no snapshots are sent for `"all"`).
- Category names work for several channels: e.g. `["perpetual_futures"]`, `["put_options","futures"]`.
- Option chains: `"BTC-310326"` (ASSET-DDMMYY) for `ticker`, `ob_l1`, `trades`, `mark_price`.
- Unsubscribe uses the same structure with `"type":"unsubscribe"`. Omitting `symbols` unsubscribes from the whole channel.

### 11.6 Public channels (new endpoint): payloads

**`ticker`** (every ~5 s, 24 h rolling). Fields are abbreviated:
```json
{"type":"ticker","sy":"BTCUSD","ts":1795693063000000,"sp":"60669.6",
 "d":[{"s":"BTCUSD","i":84,"m":"60672.83","m24hc":"3.5646",
       "ohlc":[58472.5,61543.0,57272.0,60671.0],
       "oi":["2154555","0.0000"], "pb":["0.1","121348.29"],
       "q":["60672","13064","60671.7","40",null],
       "g":[null,null,null,null,null], "qiv":[null,null,"-0.43"],
       "to":[525372352.1, 525372352.1]}]}
```
Key: `i` product_id, `m` mark price, `m24hc` mark change % 24 h, `ohlc` [open, high, low, close] 24 h, `oi` [OI contracts, OI change 6 h], `pb` [price band lower, upper], `q` [best_ask, ask_size, best_bid, bid_size, impact_mid], `g` greeks [delta, gamma, rho, theta, vega] (options), `qiv` [ask_iv, bid_iv, mark_iv], `to` [turnover, turnover_usd], `sp` spot price, `ts` µs.

**`ob_l1`** (best bid/ask; every 100 ms, or ≤ 5 s if unchanged):
```json
{"type":"ob_l1","sy":"BTCUSD","ap":"60672.0","as":"12080","bp":"60671.0","bs":"17306","lts":1795693062989381,"ts":1795693063126620}
```
`ap/as` = best ask price/size, `bp/bs` = best bid price/size, `lts` = book update time, `ts` = publish time (µs). Price and size are null for an empty side.

**`ob_l2`** (top 15 levels; every 500 ms, or ≤ 10 s if unchanged):
```json
{"type":"ob_l2","sy":"BTCUSD","a":[["68525.0","3313"],["68525.5","3009"]],"b":[["68524.0","2452"],["68523.5","3000"]],"lts":1775038313132415,"ts":1775038313632092}
```
`a` asks ascending, `b` bids descending, `[price, size_in_contracts]`.

**`ob_updates`** (full book: snapshot plus incremental, 100 ms):
```json
{"type":"ob_updates","action":"snapshot","sy":"BTCUSD","a":[["16919.0","1087"],["16919.5","1193"]],"b":[["16918.0","602"]],"seq":6199,"cs":2178756498,"ts":1671140718980723}
{"type":"ob_updates","action":"update","sy":"BTCUSD","a":[["16919.0","0"],["16919.5","710"]],"b":[["16918.5","304"]],"seq":6200,"cs":3409694612,"ts":1671140769059031}
{"type":"ob_updates","action":"error","symbol":"BTCUSD","msg":"Snapshot load failed. Verify if product is live and resubscribe after a few secs."}
```
Local order-book algorithm:
1. On `snapshot`, replace the whole book; store `seq`.
2. On `update`, require `seq == last_seq + 1`. Otherwise the book is corrupt: **unsubscribe and resubscribe** to get a new snapshot.
3. For each `[price, size]`: if `size == "0"`, delete the level; else set the level to the new size (insert or replace).
4. Verify the **checksum**: take the top 10 asks (ascending) and top 10 bids (descending), build `"p:s,p:s,...|p:s,p:s,..."` using the **exact price/size strings as received**, and compute CRC32 (unsigned 32-bit). It must equal `cs`. On mismatch, resubscribe.
   Example: asks `[["100.00","23"],["100.05","34"]]`, bids `[["99.04","87"],["98.65","102"],["98.30","16"]]` → `"100.00:23,100.05:34|99.04:87,98.65:102,98.30:16"`.
5. On `action:"error"`, wait a few seconds and resubscribe.
Does not accept `"all"` or category names; max 100 symbols per connection.

**`trades`** (public prints):
```json
{"type":"trades","sy":"BTCUSD","p":"60672.0","s":104.0,"r":"t","t":1795693066456985,"ts":1795693066502350}
```
`p` price, `s` size (contracts), `r` **buyer role** (`m` = buyer was maker, so the aggressor sold; `t` = buyer was taker, so the aggressor bought), `t` trade time, `ts` publish time.

**`candlestick_<res>`**, res ∈ `1m,3m,5m,15m,30m,1h,2h,4h,6h,12h,1d,1w`:
```json
{"type":"candlestick_1m","sy":"BTCUSD","res":"1m","o":60647.0,"h":60672.0,"l":60647.0,"c":60672.0,"v":546.0,"cst":1795693020000000,"ts":1795693066456985}
```
[LIVE-CHECKED] `cst` = **candle start time** (µs). It is not in the docs but is present on demo. It is the **current, still-forming** candle and is pushed on every change. A candle is final when a message with a **new `cst`** arrives; the previous candle's last message was its final value. `MARK:BTCUSD` gives mark-price candles (no `v`).

**`mark_price`** (every 2 s). Subscribe with the `MARK:` prefix:
```json
{"type":"mark_price","sy":"MARK:BTCUSD","p":"60673.04618874","ts":1795693063756138}
```

**`spot_price`** (index):
```json
{"type":"spot_price","sy":".DEXBTUSD","p":60718.3,"ts":null}
```
[TESTED] On demo `p` is a **JSON number** (not a string as documented) and `ts` is **`null`**. It arrives very often (~85 messages per 20 s). Use your own receive time.

**`funding_rate`**:
```json
{"type":"funding_rate","sy":"BTCUSD","fr":0.01,"fi":28800,"nfr":1775836800000000,"ts":1775817617666383}
```

**`system_status`** (no symbols). Sends a `snapshot` event on subscribe, then events `maintenance_scheduled`, `maintenance_started`, `maintenance_finished`, `maintenance_cancelled`, `app_status_update`. `status` is `live`, `maintenance`, `api_fallback` or `degraded_mode` (treat the last two as live).
```json
{"type":"system_status","status":"maintenance","event":"maintenance_started","maintenance_start_time":1765259301000000,"maintenance_finish_time":1765259450000000,"maintenance_announcement_time":1764720892000000,"timestamp":1765259716000000}
```

**`product_updates`** (private endpoint, no symbols needed): events `market_disruption` (`trading_status: disrupted_cancel_only`), `start_auction` (`disrupted_post_only`), `finish_auction` (`operational`).
```json
{"type":"product_updates","event":"market_disruption","product":{"id":17,"symbol":"XYZUSD","trading_status":"disrupted_cancel_only"},"timestamp":1561634049751430}
```

### 11.7 Private channels (private endpoint, after key-auth)

**`orders`** (snapshot of open/pending orders on subscribe, then create/update/delete). `seq_no` increments per symbol.
```json
{"type":"orders","action":"update","reason":"fill","symbol":"BTCUSD","product_id":84,
 "order_id":1234,"client_order_id":"lmt-0002","size":100,"unfilled_size":55,
 "average_fill_price":"60999.0","limit_price":"61000.0","side":"buy",
 "state":"open","cancellation_reason":null,"stop_order_type":null,"stop_price":null,
 "trigger_price_max_or_min":null,"bracket_order":false,
 "bracket_stop_loss_price":null,"bracket_stop_loss_limit_price":null,
 "bracket_take_profit_price":null,"bracket_take_profit_limit_price":null,"bracket_trail_amount":null,
 "seq_no":12,"timestamp":1594105083998848}
```
Snapshot shape: `{"type":"orders","action":"snapshot","symbol":"BTCUSD","success":true,"meta":{"seq_no":7,"timestamp":...},"result":[<order objects>]}`.

**`positions`** (snapshot, then updates on trades):
```json
{"type":"positions","action":"update","reason":null,"symbol":"BTCUSD","product_id":84,"size":-100,"margin":"0.0121","entry_price":"3500.0","liquidation_price":"3356.0","bankruptcy_price":"3300.0","commission":"0.00001212"}
```
`action` ∈ `create` / `update` / `delete` / `snapshot`; `reason` ∈ null / `auto_topup`. The snapshot comes as `{"type":"positions","action":"snapshot","success":true,"result":[<position objects>]}`.

**`v2/user_trades`** (your fills: fastest, no commission data). **Use this for fills.**
```json
{"type":"v2/user_trades","sy":"BTCUSD","f":"1234-abcd-qwer-3456","R":"normal","u":1998,"o":3283999,"S":"buy","s":190,"p":"17289.2","po":5,"r":"taker","c":"lmt-0002","t":1685794274866438,"se":4}
```
`f` fill id, `R` reason (`normal`/`adl`/`liquidation`), `o` order id, `S` side, `s` size, `p` price, `po` **position size after this fill**, `r` role, `c` client_order_id, `t` time, `se` sequence (per symbol; **resets to 1 after exchange restart/maintenance**). A gap in `se` means messages were missed: reconcile via REST `/v2/fills`.

**`user_trades`** (older, slower, includes commission): `{"type":"user_trades","symbol","fill_id","reason","product_id","user_id","order_id","side","size","price","role","client_order_id","timestamp","seq_no"}`.

**`margins`** (wallet changes, no symbols):
```json
{"type":"margins","action":"update","asset_symbol":"USD","balance":"10000","available_balance":"9385","blocked_margin":"615","order_margin":"100","position_margin":"300","commission":"1","portfolio_margin":"0", "...":"...","timestamp":1719397302569921}
```

**`portfolio_margins`** (portfolio-margin mode only; every 2 s): `liquidation_risk`, `under_liquidation`, `margin_shortfall`, `im_w_ucf`, `mm_w_ucf`, `blocked_margin`, `risk_margin`, and more.

**`mmp_trigger`**: `{"user_id":1,"asset":"BTC","frozen_till":1561634049751430}` (market makers).

---

## 12. Errors

### 12.1 How errors travel between bot and exchange
| Layer | How the error arrives |
|---|---|
| Network | Connection refused, DNS failure, TLS error, timeout. The HTTP client raises an exception and there is no response. **The outcome of a write is unknown** (see §8.8). |
| CDN / gateway | HTTP 403 `{"error":"Forbidden","message":"Request blocked by CDN"}`, 429 (rate limit, header `X-RATE-LIMIT-RESET` in ms), 5xx |
| Auth | HTTP 401 / 4xx with `{"error":"<Name>","message":...}` or `{"success":false,"error":{"code":"invalid_api_key"}}` |
| Business/validation | HTTP **400** with `{"success":false,"error":{"code":"<snake_case_code>","context":{...}}}` |
| WebSocket auth | `{"type":"key-auth","success":false,"status_code":...,"status":"...","message":"..."}` |
| WebSocket subscribe | `{"type":"subscriptions","channels":[{"name":"x","error":"..."}]}` |
| WebSocket stream | `ob_updates` `action:"error"`; sequence gaps (`seq`, `seq_no`, `se`); missing heartbeat; socket close (with code); 429 on connect |
| Asynchronous outcomes | An accepted order can still later be cancelled (IOC remainder, liquidation, self-trade, market disruption). You learn this from the WebSocket `orders` channel (`state:"cancelled"`, `cancellation_reason`) or by polling `GET /v2/orders/{id}` |

### 12.2 Bot error-handling policy
| Class | Examples | Action |
|---|---|---|
| **Fatal config** | `invalid_api_key`, `Signature Mismatch`, `UnauthorizedApiAccess`, `ip_not_whitelisted_for_api_key`, 403 CDN, WS `api_key_not_found`/`invalid_signature`/`ip_not_whitelisted` | Stop trading, alert, exit. Do not retry. |
| **Clock** | `SignatureExpired`, WS `request_expired` | Retry once with a fresh timestamp; if it repeats, stop and fix the clock |
| **Rate limit** | HTTP 429 | Sleep `X-RATE-LIMIT-RESET` ms (+ jitter), then retry. Reduce request rate. |
| **Transient server** | 500, 502, 503, 504, timeouts | Reads: retry with exponential backoff (e.g. 0.5 s, 1 s, 2 s, 4 s; max 5). **Writes: reconcile first** (§8.8). 503 = maintenance, so pause. |
| **Order rejected: fix and maybe retry** | `immediate_execution_post_only` (re-price passively), `out_of_bankruptcy`, `less_than_order_min_size`, `order_max_size_exceeded`, `leverage_limit_exceeded`, `max_leverage_exceeded` | Adjust parameters (price/size/leverage) per strategy rules; do not loop blindly |
| **Order rejected: risk / funds** | `insufficient_margin`, `insufficient_commission`, `risk_limits_breached`, `account_risk_limits_breached`, `immediate_liquidation`, `position_under_liquidation`, `liquidation_risk_limits_breached` | Do **not** retry. Reduce size or skip the signal, log, alert if repeated |
| **Liquidity** | `order_size_exceed_available`, `order_size_not_available_in_orderbook`, `no_liquidity_for_market_order`, `unsupported` | Skip or retry later with a smaller size/limit order |
| **State already changed** | `open_order_not_found`, `order_already_filled`, `no_position_for_reduce_only`, `no_position_left_for_reduce_only`, `close_order_position_unavailable`, `no_open_position` | Treat as "already done". **Re-sync state from REST** |
| **Market mode** | `trading_blocked`, `reduce_only_orders_allowed`, `only_reduce_only_orders_allowed`, `self_matching_disrupted_post_only`, product `trading_status ≠ operational` | Pause new entries on that product; allow only cancels/reduce-only |
| **Unexpected code** | anything not listed | Log the full response, stop trading the product, alert |

### 12.3 Place-order error codes (complete list from docs)
| Code | Meaning |
|---|---|
| `insufficient_margin` | Not enough margin for this order at the selected leverage and size (`context.additional_margin_required` may be present) |
| `close_position_insufficient_margin` | Not enough margin to close/reduce the position at that price/size |
| `insufficient_commission` | Balance cannot cover the commission |
| `order_size_exceed_available` | Not enough book liquidity to fill (e.g. IOC) |
| `order_size_not_available_in_orderbook` | Requested size not available at the given price |
| `close_order_position_unavailable` | No open position to close against this order |
| `risk_limits_breached` | Would breach allowed risk limits |
| `invalid_contract` | Product doesn't exist or has expired |
| `immediate_liquidation` | Order would cause immediate liquidation |
| `out_of_bankruptcy` | Price outside the position's bankruptcy limits |
| `self_matching_disrupted_post_only` | Self matching not allowed during auction |
| `overlapping_buy_sell_orders` | Would cross your own resting opposite-side order (self-trade) |
| `immediate_execution_post_only` | Post-only order would execute immediately |
| `naked_short_restricted` | Would create a naked short beyond the limit |
| `portfolio_risk_limits_breached` | Breaches the portfolio-margin aggregate risk limit |
| `liquidation_risk_limits_breached` | Only reduce-only orders allowed while liquidation risk is elevated |
| `greeks_limits_breached` | Breaches options greeks limits |
| `no_position_for_reduce_only` | Reduce-only with no position |
| `no_position_left_for_reduce_only` | No position left to reduce |
| `max_leverage_exceeded` / `min_leverage_exceeded` | Leverage outside the allowed range |
| `leverage_limit_exceeded` | Notional too large for that leverage bracket |
| `order_already_filled` | Order already completely filled |
| `less_than_order_min_size` / `order_max_size_exceeded` | Size below min / above max |
| `reduce_only_orders_allowed_sell_side` | Only reduce-only sells allowed |
| `reduce_only_orders_allowed` / `only_reduce_only_orders_allowed` | Product/account in reduce-only mode |
| `trading_blocked`, `derivatives_trading_blocked`, `spot_trading_blocked`, `spot_blocked_country` | Trading blocked |
| `kyc_pending` | KYC incomplete |
| `trading_credits_breached` | Trading credit limit breached |
| `account_risk_limits_breached` | Account-level risk limit breached |
| `position_under_liquidation` | Position is being liquidated |
| `position_bracket_exist_or_invalid_data` | Bracket already exists or bracket data invalid |
| `no_open_position` | No open position for this action |
| `stale_order` | Rejected as stale |
| `offset_by_reduce_only` | Could not place full size due to margin; reduce-only/SL/TP flag used to offset |
| `unsupported` | Market order price-impact check impossible (no book data) |
| `no_orders` | Batch with an empty order list |
| `no_liquidity_for_market_order` | Not enough liquidity for the market order |
| `family_position_limit_exceeded` | Linked-account combined position limit exceeded |
| `trading_not_allowed_on_current_margin_mode` | Not allowed in the current margin mode |
| `max_orders_count_exceeded` | Too many open orders on the account |
| `limit_order_not_allowed_for_binary_options`, `stop_orders_not_allowed_for_binary_options`, `not_a_binary_options_product` | Binary options restrictions |
| `invalid_index_symbol` | Unknown index in a portfolio basket order |

### 12.4 Edit-order error codes
Edits re-run every placement check, so all of the codes above can occur, plus `open_order_not_found` (the order is no longer open: filled or cancelled).

### 12.5 Dead man switch error codes
`unauthorized` (auth failed), `rate_limit_exceeded`.

---

## 13. Rate limits

- **REST quota:** **20,000 weight units per fixed 5-minute window** (resets fully every 5 min). Authenticated requests count per user; unauthenticated ones per IP.
- **Weights:**

| Weight | Endpoints |
|---|---|
| 3 | Get Products, Orderbook, Tickers, Open Orders, Open Positions, Balances, OHLC candles |
| 5 | Place / Edit / Delete order, Add position margin |
| 10 | Order history, Fills, Wallet transactions |
| 25 | Batch order APIs |
| 1 | Everything else |

- **Matching-engine limit:** **500 operations per second per product** (place, edit, batch items, leverage changes). Cancels are exempt. Breaching it returns 429 even with REST quota left.
- **On 429:** the response header `X-RATE-LIMIT-RESET` gives the wait in **milliseconds**. Check usage with `GET /v2/rate_limits/quota`.
- **WebSocket:** 150 connections per 5 minutes per IP.
- **Bot budgeting:** 20,000 / 300 s ≈ 66 weight/s. Polling a ticker (3) every second for 5 minutes uses 900, which is fine. Don't poll what the WebSocket already pushes. Implement a client-side **token bucket** (e.g. cap at 50 weight/s) so the bot never hits 429 in normal operation.

---

## 14. Dead Man Switch

Automatically cancels your orders if the bot stops sending heartbeats (crash, network loss, hang). **Every bot should use it.**

1. Create it once at startup:
   `POST /v2/heartbeat/create`
   ```json
   {"heartbeat_id":"mybot-btc-01","impact":"products","product_symbols":["BTCUSD"],"default_ttl":10000,
    "config":[{"action":"cancel_orders","unhealthy_count":1}]}
   ```
   [TESTED] **`default_ttl` (milliseconds) is REQUIRED** even though the docs' example omits it. Without it: `400 bad_schema "default_ttl is required"`, and every later ack quietly returns HTTP 200 `{"message":"Heartbeat details not found","process_enabled":false}`. **Check `process_enabled == true` on every ack**, or you will believe you are protected when you are not.
   - `impact`: `"contracts"` (applies to `contract_types` and optional `underlying_assets`) or `"products"` (applies to the listed `product_symbols`, which are then required).
   - `config[].action`: `"cancel_orders"` (cancel open orders) or `"spreads"` (widen quotes; requires an integer `value`).
   - `unhealthy_count`: how many missed heartbeats before the action fires.
   - Response: `{"success":true,"result":{"heartbeat_id":"mybot-btc-01"}}`. Re-creating an existing `heartbeat_id` [VERIFY]: use a stable id per bot instance.
2. Acknowledge periodically: `POST /v2/heartbeat` `{"heartbeat_id":"mybot-btc-01","ttl":30000}`. `ttl` is in **milliseconds**. Send it every ~25 s with `ttl: 30000` (30 s), so each ack arrives well before expiry.
   Response: `{"success":true,"result":{"heartbeat_timestamp":"<next expiry>","process_enabled":"true"}}`
3. Graceful shutdown: send `ttl: 0` to disable it.
4. Inspect: `GET /v2/heartbeat` (optional `heartbeat_id`).

[TESTED end-to-end on demo] With `default_ttl`/`ttl` 10000 ms: after the last ack, a resting limit order **and a pending stop order** were both cancelled after ~10 s, with `cancellation_reason: "cancelled_due_to_deadman_switch_trigger"`. After expiry, **new orders are still accepted** (trading is not blocked). Re-acking re-arms it. `ttl: 0` → `process_enabled: false` (disabled), but the heartbeat record stays in `GET /v2/heartbeat` (there is no delete endpoint). The ack response's `heartbeat_timestamp` is the next expiry in **milliseconds**. The GET response stores lists as comma strings (`"product_symbols":"BTCUSD"`) and config as an object keyed `"1"`.

Note: the dead man switch cancels **orders**, not positions. Protective stop orders are themselves orders and would be cancelled too. If the bot holds positions, decide whether you prefer losing stops on a crash, or not using `cancel_orders` on stop orders. A common compromise: rely on brackets/stops for positions, and scope the heartbeat with `impact: "products"` to a separate quoting product, or accept the trade-off. [TESTED] It **does** cancel pending stop orders, so after a bot crash, open positions lose their exchange-side stops. Mitigation: use `impact: "products"` only on the products you actively quote, or accept it and alert immediately on disconnect.

---

## 15. Market status, maintenance and auctions

- **Disruption:** the product's `trading_status` becomes `disrupted_cancel_only`. Only cancels are allowed; no matching happens.
- **Auction (re-opening):** `disrupted_post_only`. You can post, cancel and add margin, but there is no matching, and bids/asks may overlap. It lasts about 5–10 minutes after maintenance.
- **Operational:** normal trading.
- Learn about this via WebSocket `product_updates` (events `market_disruption`, `start_auction`, `finish_auction`) and `system_status` (maintenance events), or by polling `GET /v2/products/{symbol}`.
- Bot rules: pause signal-driven entries when not `operational`; never send market orders during an auction; after `maintenance_finished`, **fully re-sync** (orders, positions, balances), resubscribe the WebSocket, and reset sequence-number trackers (they may reset).
- REST 503 means maintenance is in progress.

---

## 16. Demo vs live trading: differences

| Aspect | Demo (testnet) | Live (production) |
|---|---|---|
| Money | Virtual funds; no real profit or loss | Real funds |
| Website | `demo.delta.exchange` | `www.delta.exchange` (India) |
| REST URL | `https://cdn-ind.testnet.deltaex.org` | `https://api.india.delta.exchange` |
| WS URLs | `wss://socket-ind-pub.testnet.deltaex.org` / `wss://socket-ind.testnet.deltaex.org` | `wss://public-socket.india.delta.exchange` / `wss://socket.india.delta.exchange` |
| API keys | Created on the demo site; only work on demo URLs | Created on the live site; only work on live URLs |
| Product IDs | Different, e.g. BTCUSD = 84, ETHUSD = 1699 | e.g. BTCUSD = 27, ETHUSD = 3136 |
| Contract specs | Can differ: demo BTCUSD tick 0.1, default lev 10x, position limit 5,000 contracts, price band 100% (very wide) | Docs example: BTCUSD tick 0.5, default lev 200, price band 2.5%, much larger position limits |
| Product list | [TESTED] On 2026-11-26: 17 live perpetuals (BTC, ETH, SOL, XRP, DOGE, ADA, 1000SHIB, PAXG, XAUT, SILVER, and some tokenized stocks/ETFs), 345 calls, 351 puts, 18 move options, 3 spot pairs, 0 dated futures | Full listing |
| Liquidity & fills | Order books are largely synthetic/thin; spreads and depth can be unrealistic; fills, slippage and queue position **do not reflect reality** | Real participants; real slippage, partial fills and adverse selection |
| Prices | Track real market prices closely (index based), but last-traded price can diverge briefly | Real |
| Fees | Same nominal rates (taker 0.05%, maker 0.02% on BTC/ETH perps) charged in virtual balance | Real fees (fee tiers/discounts may apply) |
| Funding, liquidation | Simulated with the same mechanics | Real |
| KYC / compliance | Not required for demo [VERIFY] | KYC required (`kyc_pending` errors otherwise) |
| Stability | Testnet may have more frequent maintenance or resets, and occasional data gaps | Production SLA |
| Rate limits | Same documented limits assumed | 20,000 / 5 min, 500 ops/s/product |
| Taxes, withdrawals | N/A | Real tax implications in India (TDS etc.), deposits/withdrawals |

Consequences for the bot:
- **Make the environment a single config switch** (`DELTA_ENV=demo|live`) that picks the URLs. Load product specs from the API, never from constants.
- Demo P&L is **optimistic**. Before going live, add pessimistic slippage and fee assumptions, and start live with minimum size.
- Psychology and execution latency are untested on demo.

---

## 17. Built-in tools and features you can use

Exchange-side features (use them rather than re-implementing them):
- **Server-side stop-loss, take-profit and trailing stops** (`stop_order_type`, `trail_amount`). They live on the exchange and work even if the bot is offline.
- **Bracket orders**: attach TP/SL to an entry (`bracket_*` fields) or to an existing position (`POST /v2/orders/bracket`).
- **Reduce-only** and **post-only** flags.
- **IOC** time-in-force.
- **Batch orders** (up to 50) for grids/ladders.
- **Cancel-all** with filters (a kill switch in one call).
- **Close-all positions** endpoint.
- **Dead Man Switch** (heartbeat auto-cancel).
- **Market Maker Protection** (MMP), for market makers.
- **Leverage and margin-mode controls**, **auto top-up**.
- **`client_order_id`** for idempotent order tracking.
- **Historical candles** including mark-price, funding and OI series (`MARK:`, `FUNDING:`, `OI:`), for backtesting and indicators.
- **Full-depth order book with checksum** (`ob_updates`).
- **System status / product updates** streams for maintenance awareness.
- **Rate-limit quota endpoint**.
- **Fills CSV / transaction downloads** for accounting.

Developer tooling:
- **Swagger/OpenAPI spec**: the REST API is Swagger-compliant, so any Swagger client generator works (the docs link the spec JSON).
- **Official REST clients**: Python (`delta-rest-client` on PyPI) and Node.js. Note they may lag behind API changes; this document's raw-HTTP approach is preferred for full control.
- **CCXT**: `ccxt.delta` is the officially endorsed SDK. To use it with demo, override the URLs:
  ```python
  import ccxt
  ex = ccxt.delta({"apiKey": KEY, "secret": SECRET, "enableRateLimit": True,
                   "urls": {"api": {"public": "https://cdn-ind.testnet.deltaex.org",
                                    "private": "https://cdn-ind.testnet.deltaex.org"}}})
  ex.load_markets()
  ```
  [VERIFY that CCXT's internal path handling works with the testnet host.] CCXT is convenient but hides Delta-specific features (brackets, heartbeat, `ob_updates` checksum), so use it only for quick prototypes.
- **Delta Exchange MCP server**: `uvx delta-exchange-mcp`, with env `DELTA_API_KEY`, `DELTA_API_SECRET`, and `DELTA_MCP_MODE=trade` to enable trading tools. It lets an AI assistant query/trade directly. Useful for manual exploration, not for the bot itself. [VERIFY demo support.]
- **Web UI on demo**: TradingView-style charts, order entry, positions and API key management. Use the UI to **visually confirm** what the bot did (orders, positions, fills) during development.

---

## 18. Recommended bot architecture

### 18.1 Technology choice
- **Python 3.11+** with **asyncio**.
- `httpx` (async HTTP client, connection pooling, timeouts) or `aiohttp`.
- `websockets` (asyncio WebSocket client), or `aiohttp` WebSockets.
- `pydantic` for config and typed models; `decimal.Decimal` for all money/price math.
- `python-dotenv` for secrets; `structlog` or the `logging` module with JSON output.
- `pytest` + `pytest-asyncio` + `respx` (HTTP mocking) for tests.
- SQLite (via `sqlite3`/`aiosqlite`) for persisting orders, fills, PnL and bot state.
- `pandas` / `numpy` for indicators and backtesting (optional).

### 18.2 Components
```
                ┌──────────────────── Bot process (asyncio) ────────────────────┐
 Public WS ───▶ │ MarketDataFeed ──▶ MarketState (book, ticker, candles, mark)   │
                │                           │                                     │
                │                           ▼                                     │
                │                     Strategy (pure logic: state ▶ desired)      │
                │                           │ signals / target position           │
                │                           ▼                                     │
                │                     RiskManager (limits, kill switch)           │
                │                           │ approved intents                    │
                │                           ▼                                     │
 REST  ◀──────▶ │ ExecutionEngine (OrderManager: place/edit/cancel, idempotency)  │
                │                           ▲                                     │
 Private WS ──▶ │ AccountFeed ──▶ AccountState (orders, positions, balance, fills)│
                │                           ▲                                     │
 REST (poll) ─▶ │ Reconciler (every 30–60 s + after reconnect/errors)             │
                │ Heartbeat (dead man switch, every 25 s)                         │
                │ Persistence (SQLite), Logging, Alerts (Telegram/email optional) │
                └────────────────────────────────────────────────────────────────┘
```

### 18.3 Suggested project layout
```
trading_bot/
├─ .env                      # secrets (git-ignored)
├─ .env.example
├─ config.yaml               # symbols, leverage, risk limits, strategy params
├─ pyproject.toml / requirements.txt
├─ src/deltabot/
│  ├─ config.py              # load env + yaml, pick demo/live URLs
│  ├─ timeutil.py            # s / µs / ISO conversions
│  ├─ models.py              # Product, Order, Position, Fill, Wallet (Decimal fields)
│  ├─ rest/
│  │  ├─ signer.py           # HMAC signature
│  │  ├─ client.py           # DeltaRestClient: signed requests, rate limiter, retries, error mapping
│  │  └─ errors.py           # exception classes per error class (§12.2)
│  ├─ ws/
│  │  ├─ connection.py       # connect, heartbeat watchdog, backoff reconnect, resubscribe
│  │  ├─ public_feed.py      # ticker / ob_l1 / ob_updates / trades / candles / mark / funding
│  │  ├─ private_feed.py     # key-auth + orders / positions / v2/user_trades / margins
│  │  └─ orderbook.py        # local book + seq check + CRC32 checksum
│  ├─ state/
│  │  ├─ market_state.py
│  │  └─ account_state.py
│  ├─ execution/
│  │  ├─ order_manager.py    # client_order_id, placement, edit, cancel, unknown-outcome handling
│  │  └─ reconciler.py
│  ├─ risk/risk_manager.py   # max position, max loss/day, max orders/min, kill switch
│  ├─ strategy/
│  │  ├─ base.py             # Strategy interface
│  │  └─ example_sma.py      # example only
│  ├─ heartbeat.py           # dead man switch
│  ├─ persistence.py         # SQLite
│  └─ main.py                # wiring, graceful shutdown (SIGINT ▶ cancel all, ttl 0)
├─ scripts/
│  ├─ check_connectivity.py  # public REST + WS sanity
│  ├─ check_auth.py          # signed GET /v2/wallet/balances
│  └─ place_test_order.py    # tiny far-from-market limit order, then cancel
├─ backtest/                 # optional: candle downloader + simple backtester
└─ tests/
```

### 18.4 Key design principles
1. **Exchange is the source of truth.** Local state is a cache, updated from the WebSocket and corrected by the REST reconciler.
2. **Strategy is pure:** input = market/account state, output = desired orders or target position. No I/O inside the strategy, so it is testable and backtestable.
3. **Single writer:** only the ExecutionEngine sends orders. Everything goes through the RiskManager.
4. **Idempotency:** every order has a unique `client_order_id`; unknown outcomes are resolved by lookup, never by blind resend.
5. **Fail safe:** on any unexpected situation (unknown error code, state mismatch, lost WS for longer than N seconds, daily loss limit), **stop new entries, cancel open orders, and alert**. Optionally flatten positions.
6. **Config switch for demo/live**, and the bot prints the environment loudly at startup.
7. **Everything logged** with timestamps: every request (minus secrets), response, order state change and fill, so behaviour can be audited.
8. **Graceful shutdown:** on Ctrl+C, cancel all orders (and optionally close positions), disable the heartbeat, close sockets, flush the DB.

### 18.5 Startup sequence
1. Load config, print the environment (DEMO/LIVE) and the URLs.
2. REST: `GET /v2/products` → build the product map (id, tick_size, contract_value, limits); verify the symbols are `live` and `operational`.
3. REST: signed `GET /v2/wallet/balances` (validates auth, clock, IP whitelist).
4. Set margin mode (optional) and leverage per product.
5. REST: fetch open orders (`GET /v2/orders`) and positions (`GET /v2/positions` per product). Decide: adopt them, or cancel all for a clean start.
6. Create the dead-man-switch heartbeat and start the ack loop.
7. Connect the public WS → enable heartbeat → subscribe market channels. Connect the private WS → key-auth → on success subscribe `orders`, `positions`, `v2/user_trades`, `margins`.
8. Warm up indicators with historical candles (`GET /v2/history/candles`, sorted ascending).
9. Start the strategy loop, the reconciler loop (every 30–60 s) and the risk monitor.

### 18.6 Reconnect sequence (either socket)
Close → wait with backoff (1 s, 2 s, 4 s … max 60 s, plus jitter; respect the 150 connects/5 min limit) → connect → enable heartbeat → (private) key-auth → resubscribe → on snapshots, replace local state → run a REST reconciliation → resume trading. **While a feed is down, block new entries.**

---

## 19. Rules the bot must follow

**Connectivity and auth**
- [ ] Use the demo URLs only; the environment comes from config.
- [ ] Send a `User-Agent` header on every request.
- [ ] Fresh timestamp per request; keep the clock NTP-synced (signature window 5 s).
- [ ] Sign the exact path (with `/v2`), query (with `?`) and body string that is sent.
- [ ] Never log or commit the API secret.
- [ ] Whitelist the bot machine's IP (IPv4 vs IPv6).

**Orders**
- [ ] Never hard-code product IDs or tick sizes; load them from `/v2/products`.
- [ ] Prices are strings rounded to `tick_size`; sizes are integer contracts ≥ 1.
- [ ] `limit_price` > 0, or omitted for market orders.
- [ ] `time_in_force` only `gtc` or `ioc` (no `fok`).
- [ ] Unique `client_order_id` ≤ 32 chars on every order.
- [ ] Exits and stops use `reduce_only: true`.
- [ ] Set leverage explicitly before trading a product.
- [ ] Batch: ≤ 50 orders, one product, limit only, no IOC, no stops.
- [ ] One bracket per position.
- [ ] Do not place orders that cross your own resting orders.
- [ ] On write timeout/5xx, look up by `client_order_id` before re-sending.

**Risk**
- [ ] Max position size per product and total notional cap.
- [ ] Max loss per trade (server-side stop on every position).
- [ ] Max daily loss → kill switch (cancel all, flatten, stop).
- [ ] Max orders per minute (runaway-loop protection).
- [ ] Monitor the liquidation-price distance.
- [ ] Do not trade when `trading_status ≠ operational` or `system_status = maintenance`.
- [ ] Block entries when market data is stale (e.g. no ticker for 10 s) or the private feed is down.

**Rate limits**
- [ ] Client-side token bucket below 20,000 weight / 5 min.
- [ ] Respect `X-RATE-LIMIT-RESET` on 429.
- [ ] Use the WebSocket instead of polling where possible.
- [ ] WebSocket reconnect backoff (≤ 150 connections / 5 min / IP).

**Data**
- [ ] `Decimal` for all numeric strings (including scientific notation like `9.11E+3`).
- [ ] Handle timestamp units: s / µs / ms / ISO.
- [ ] Sort REST candles ascending; ignore the forming candle unless intended.
- [ ] Check sequence numbers (`ob_updates.seq`, `orders.seq_no`, `v2/user_trades.se`); on a gap, resync.
- [ ] Verify the `ob_updates` CRC32 checksum.

**Operations**
- [ ] Dead man switch heartbeat every ~25 s with ttl 30000 ms; ttl 0 on shutdown.
- [ ] Reconcile with REST every 30–60 s and after every reconnect/error.
- [ ] Graceful shutdown cancels orders.
- [ ] Persist orders, fills and PnL to SQLite; log everything.

---

## 20. Reference code

All snippets are tested against the documented formats. The public endpoints and WebSocket formats were [LIVE-CHECKED].

### 20.1 Signer and minimal REST client (sync, `requests`)
```python
import hashlib, hmac, json, time
from urllib.parse import urlencode
import requests

BASE_URL = "https://cdn-ind.testnet.deltaex.org"
USER_AGENT = "deltabot/0.1"

class DeltaAPIError(Exception):
    def __init__(self, status, code, body):
        super().__init__(f"{status} {code}: {body}")
        self.status, self.code, self.body = status, code, body

def sign(secret: str, method: str, timestamp: str, path: str, query: str, body: str) -> str:
    msg = method + timestamp + path + query + body
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()

class DeltaRest:
    def __init__(self, key: str, secret: str, base_url: str = BASE_URL):
        self.key, self.secret, self.base = key, secret, base_url
        self.s = requests.Session()

    def request(self, method: str, path: str, params: dict | None = None,
                body: dict | list | None = None, auth: bool = True):
        method = method.upper()
        query = ("?" + urlencode(params)) if params else ""
        payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
        if auth:
            ts = str(int(time.time()))
            headers.update({"api-key": self.key, "timestamp": ts,
                            "signature": sign(self.secret, method, ts, path, query, payload)})
        r = self.s.request(method, self.base + path + query, data=payload or None,
                           headers=headers, timeout=(3, 10))
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text}
        if r.status_code == 429:
            reset_ms = int(r.headers.get("X-RATE-LIMIT-RESET", "1000"))
            raise DeltaAPIError(429, "rate_limited", {"reset_ms": reset_ms})
        if r.status_code >= 400 or (isinstance(data, dict) and data.get("success") is False):
            err = data.get("error") if isinstance(data, dict) else None
            code = err.get("code") if isinstance(err, dict) else (err or "unknown")
            raise DeltaAPIError(r.status_code, code, data)
        return data

    # convenience
    def products(self):            return self.request("GET", "/v2/products", {"contract_types": "perpetual_futures", "states": "live"}, auth=False)["result"]
    def ticker(self, sym):         return self.request("GET", f"/v2/tickers/{sym}", auth=False)["result"]
    def balances(self):            return self.request("GET", "/v2/wallet/balances")["result"]
    def open_orders(self, pid):    return self.request("GET", "/v2/orders", {"product_ids": pid, "states": "open,pending"})["result"]
    def position(self, pid):       return self.request("GET", "/v2/positions", {"product_id": pid})["result"]
    def set_leverage(self, pid, lev): return self.request("POST", f"/v2/products/{pid}/orders/leverage", body={"leverage": str(lev)})["result"]
    def place(self, **order):      return self.request("POST", "/v2/orders", body=order)["result"]
    def edit(self, **order):       return self.request("PUT", "/v2/orders", body=order)["result"]
    def cancel(self, pid, order_id=None, client_order_id=None):
        b = {"product_id": pid}
        if order_id: b["id"] = order_id
        if client_order_id: b["client_order_id"] = client_order_id
        return self.request("DELETE", "/v2/orders", body=b)["result"]
    def cancel_all(self, pid):     return self.request("DELETE", "/v2/orders/all", body={"product_id": pid, "cancel_limit_orders": True, "cancel_stop_orders": True, "cancel_reduce_only_orders": True})
    def by_client_id(self, cid):   return self.request("GET", f"/v2/orders/client_order_id/{cid}")["result"]
    def candles(self, sym, res, start, end):
        rows = self.request("GET", "/v2/history/candles", {"resolution": res, "symbol": sym, "start": start, "end": end}, auth=False)["result"]
        return sorted(rows, key=lambda c: c["time"])   # API returns newest-first
```

### 20.2 Price and size helpers
```python
from decimal import Decimal, ROUND_DOWN, ROUND_UP

def round_price(price: Decimal, tick: Decimal, side: str, passive: bool = True) -> str:
    # passive: buy rounds down, sell rounds up (never more aggressive than intended)
    mode = (ROUND_DOWN if side == "buy" else ROUND_UP) if passive else (ROUND_UP if side == "buy" else ROUND_DOWN)
    q = (price / tick).to_integral_value(rounding=mode) * tick
    return format(q.normalize(), "f")

def contracts_for_notional(usd: Decimal, price: Decimal, contract_value: Decimal) -> int:
    return int((usd / (price * contract_value)).to_integral_value(rounding=ROUND_DOWN))
```

### 20.3 Smoke test: place a far-away limit order and cancel it
```python
import os, time
from decimal import Decimal
api = DeltaRest(os.environ["DELTA_API_KEY"], os.environ["DELTA_API_SECRET"])
prod = {p["symbol"]: p for p in api.products()}["BTCUSD"]
pid, tick = prod["id"], Decimal(prod["tick_size"])
print("balances:", [(w["asset_symbol"], w["available_balance"]) for w in api.balances()])
api.set_leverage(pid, 5)
mark = Decimal(api.ticker("BTCUSD")["mark_price"])
price = round_price(mark * Decimal("0.90"), tick, "buy")     # 10% below market, won't fill
cid = f"smoke-{int(time.time()*1000)}"
o = api.place(product_id=pid, size=1, side="buy", order_type="limit_order",
              limit_price=price, time_in_force="gtc", post_only=True, client_order_id=cid)
print("placed", o["id"], o["state"])
print("lookup", api.by_client_id(cid)["state"])
print("cancel", api.cancel(pid, order_id=o["id"])["state"])   # expect 'cancelled'
```

### 20.4 WebSocket: public plus private with heartbeat watchdog (asyncio, `websockets`)
```python
import asyncio, hashlib, hmac, json, time, random
import websockets

PUB = "wss://socket-ind-pub.testnet.deltaex.org"
PRIV = "wss://socket-ind.testnet.deltaex.org"

def ws_auth_msg(key, secret):
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ("GET" + ts + "/live").encode(), hashlib.sha256).hexdigest()
    return {"type": "key-auth", "payload": {"api-key": key, "signature": sig, "timestamp": ts}}

async def run_socket(url, channels, on_msg, key=None, secret=None):
    backoff = 1
    while True:
        try:
            async with websockets.connect(url, user_agent_header="deltabot/0.1",
                                          ping_interval=None, max_size=2**23) as ws:
                await ws.send(json.dumps({"type": "enable_heartbeat"}))
                if key:
                    await ws.send(json.dumps(ws_auth_msg(key, secret)))
                else:
                    await ws.send(json.dumps({"type": "subscribe", "payload": {"channels": channels}}))
                backoff = 1
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=35)   # heartbeat watchdog
                    m = json.loads(raw)
                    t = m.get("type")
                    if t == "key-auth":
                        if not m.get("success"):
                            raise SystemExit(f"WS auth failed: {m}")          # fatal: config problem
                        await ws.send(json.dumps({"type": "subscribe", "payload": {"channels": channels}}))
                    elif t == "subscriptions":
                        bad = [c for c in m["channels"] if "error" in c]
                        if bad: raise RuntimeError(f"subscribe errors: {bad}")
                    elif t == "heartbeat":
                        pass
                    else:
                        await on_msg(m)
        except (asyncio.TimeoutError, websockets.ConnectionClosed, OSError) as e:
            print("ws reconnect:", url, repr(e))
        await asyncio.sleep(backoff + random.random())
        backoff = min(backoff * 2, 60)

# usage
async def on_public(m): print(m["type"], m.get("sy"))
async def on_private(m): print("PRIVATE", m.get("type"), m.get("action"), m.get("reason"))

async def main(key, secret):
    await asyncio.gather(
        run_socket(PUB, [{"name": "ticker", "symbols": ["BTCUSD"]},
                         {"name": "ob_l1", "symbols": ["BTCUSD"]},
                         {"name": "candlestick_1m", "symbols": ["BTCUSD"]}], on_public),
        run_socket(PRIV, [{"name": "orders", "symbols": ["all"]},
                          {"name": "positions", "symbols": ["all"]},
                          {"name": "v2/user_trades", "symbols": ["all"]},
                          {"name": "margins"}], on_private, key, secret),
    )
```
(The `user_agent_header` kwarg exists in `websockets` ≥ 14; with older versions use `extra_headers={"User-Agent": ...}`.)

### 20.5 Local order book with checksum (`ob_updates`)
```python
import zlib
from decimal import Decimal

class LocalBook:
    def __init__(self): self.asks, self.bids, self.seq = {}, {}, None   # price_str -> size_str
    def _apply(self, side, levels):
        for p, s in levels:
            if Decimal(s) == 0: side.pop(p, None)
            else: side[p] = s
    def on_msg(self, m) -> bool:
        """Returns False if the book must be resubscribed."""
        if m.get("action") == "snapshot":
            self.asks, self.bids = dict(m["a"]), dict(m["b"]); self.seq = m["seq"]
        elif m.get("action") == "update":
            if self.seq is None or m["seq"] != self.seq + 1: return False
            self._apply(self.asks, m["a"]); self._apply(self.bids, m["b"]); self.seq = m["seq"]
        else:
            return False   # action == "error"
        return self.checksum() == m["cs"]
    def top(self, n=10):
        a = sorted(self.asks.items(), key=lambda x: Decimal(x[0]))[:n]
        b = sorted(self.bids.items(), key=lambda x: Decimal(x[0]), reverse=True)[:n]
        return a, b
    def checksum(self):
        a, b = self.top(10)
        s = ",".join(f"{p}:{q}" for p, q in a) + "|" + ",".join(f"{p}:{q}" for p, q in b)
        return zlib.crc32(s.encode()) & 0xFFFFFFFF
```

### 20.6 Dead man switch loop
```python
import asyncio
async def heartbeat_loop(api: DeltaRest, hb_id="deltabot-01"):
    api.request("POST", "/v2/heartbeat/create", body={
        "heartbeat_id": hb_id, "impact": "products", "product_symbols": ["BTCUSD"],
        "default_ttl": 30000,                                   # REQUIRED (ms), tested
        "config": [{"action": "cancel_orders", "unhealthy_count": 1}]})
    try:
        while True:
            r = api.request("POST", "/v2/heartbeat", body={"heartbeat_id": hb_id, "ttl": 30000})
            if r["result"].get("process_enabled") not in (True, "true"):   # HTTP 200 even when not armed
                raise RuntimeError(f"dead man switch NOT armed: {r}")
            await asyncio.sleep(25)
    finally:
        api.request("POST", "/v2/heartbeat", body={"heartbeat_id": hb_id, "ttl": 0})  # disable on shutdown
```
(In the async bot, run blocking `requests` calls via `asyncio.to_thread`, or use `httpx.AsyncClient`.)

---

## 21. Step-by-step build plan

Each step must be **working and tested on demo** before moving to the next.

1. **Project skeleton**: `pyproject.toml`/`requirements.txt`, `.env.example`, `.gitignore` (with `.env`), config loader with the demo/live switch, logging.
2. **Public REST**: products, tickers, orderbook, candles; product map and `Decimal` models. Script `check_connectivity.py`.
3. **Signed REST**: signer + client + error mapping (§12) + rate limiter + retries. Script `check_auth.py` (wallet balances). Unit-test the signature against the documented prehash example.
4. **Order operations**: place / edit / cancel / cancel-all / lookup by client id / leverage. Script `place_test_order.py` (far-from-market post-only limit, then cancel). Then test a 1-contract market buy and a reduce-only market sell to close.
5. **Stops and brackets**: a 1-contract position with a server-side SL/TP bracket. Verify in the demo UI.
6. **Public WebSocket**: heartbeat watchdog, reconnect, ticker/ob_l1/candles/mark; local `ob_updates` book with seq and checksum.
7. **Private WebSocket**: key-auth, orders/positions/v2/user_trades/margins; build AccountState from snapshots plus updates.
8. **Reconciler**: periodic REST comparison; repair drift; alert on mismatch.
9. **Risk manager and kill switch**, plus the dead man switch.
10. **Strategy interface + example strategy** (paper-signal mode first: log intended orders without sending them).
11. **Persistence**: SQLite tables for orders, fills, positions snapshots, daily PnL.
12. **Run on demo** with small size for days; review logs and PnL against the demo UI; fix discrepancies.
13. (Optional) **Backtester** using `/v2/history/candles`, with fees and slippage modelled.
14. Only after a long, stable demo run: switch `DELTA_ENV=live` with new live keys and minimum size.

---

## 22. Live snapshot of demo contract specs

Fetched from `https://cdn-ind.testnet.deltaex.org/v2/products/...` on **2026-11-26**. These can change; the bot must load them at runtime.

| Field | BTCUSD (demo) | ETHUSD (demo) |
|---|---|---|
| `id` | **84** | **1699** |
| `contract_type` | perpetual_futures | perpetual_futures |
| `notional_type` | vanilla | vanilla |
| `contract_value` | 0.001 BTC | 0.01 ETH |
| `tick_size` | 0.1 | 0.05 |
| `default_leverage` | 10 | 5 |
| `initial_margin` / `maintenance_margin` (%) | 0.5 / 0.25 | 1 / 0.5 |
| taker / maker fee | 0.0005 / 0.0002 | 0.0005 / 0.0002 |
| `position_size_limit` (contracts) | 5000 | 4000 |
| `price_band` (%) | 100 | 100 |
| settling / quoting asset | USD / USD | USD / USD |
| funding interval (`rate_exchange_interval`) | 28800 s (8 h) | 28800 s (8 h) |
| state / trading_status | live / operational | live / operational |

Live perpetuals on demo (17): `BTCUSD, ETHUSD, SOLUSD, XRPUSD, DOGEUSD, ADAUSD, 1000SHIBUSD, PAXGUSD, XAUTUSD, SILVERUSD, DOGSUSD, NVDAXUSD, SPYXUSD, QQQXUSD, SLVONUSD, USOONUSD, SNDKBUSD`.

Sample live values (2026-11-26): BTCUSD mark ≈ 60,647; spread 0.5; top-of-book sizes in the thousands of contracts; demo REST answered unauthenticated `GET /v2/orders` with `401 {"error":"unauthorized","success":false}`.

---

## 23. Known unknowns

These are marked [VERIFY] above. Check each with one quick call during development:
1. Exact demo API-key page path, and whether demo requires IP whitelisting for Trading keys (production does).
2. Units of `funding_rate` (`0.01` = 0.01% per 8 h is assumed).
3. ~~Per-order result shape of batch endpoints on partial failure.~~ **Resolved (§8.7):** HTTP 200; rejected items come back `cancelled` with a `cancellation_reason`; the order of items is not preserved.
4. ~~Whether the dead man switch's `cancel_orders` also removes pending stop/bracket orders.~~ **Resolved (§14):** yes, it cancels pending stops too.
5. Whether `ccxt.delta` and the Delta MCP server work against the testnet host.
6. Whether demo balances can be topped up/reset from the UI (virtual funds).
7. Exact minimum/maximum order size per product. **Partly resolved:** 1 contract works; `size: 0` gives `negative_order_size`; oversize gives `risk_limits_breached` with `context.max_allowed_order_size`.
8. See also §24.7 for what testing could not cover.

---

*End of reference.*

---

## 24. Test findings

The test suites are in `exchange_tests/`, and each one writes JSON results to `exchange_tests/results/`. Re-run them any time the exchange may have changed:
```bash
.venv/Scripts/python exchange_tests/test_public_rest.py     # 32 REST checks, no key needed
.venv/Scripts/python exchange_tests/test_public_ws.py       # 13 WebSocket checks, no key needed (~4 min)
.venv/Scripts/python exchange_tests/test_private.py         # 22 authenticated checks, needs demo key in .env (~3 min)
.venv/Scripts/python exchange_tests/test_private_round2.py  # 8 follow-ups: sig window, odd inputs, trailing/brackets, batch, dead man switch
```

### 24.1 Results without an API key (run 2026-11-26)
- Public REST: **32/32 checks behaved as recorded below.**
- Public WebSocket: **12/13 checks passed**. The one failure is a real exchange quirk: subscribing to `mark_price` with `"all"` drops the connection.

### 24.2 Docs vs reality: corrections (the bot must follow the "Reality" column)
| # | Topic | Docs say | Reality on demo |
|---|---|---|---|
| 1 | Candles per request | max 2000 | **max 4000**; the newest are kept |
| 2 | REST candle resolutions | includes 12h (WS) | REST **rejects `12h`**; WS `candlestick_12h` works |
| 3 | Candle order | not stated | **newest first**, and the newest is the still-forming candle |
| 4 | `GET /v2/trades/{sym}` shape | `{"trades":[...]}` | **bare list**, with `buyer_role` / `seller_role` instead of `side` |
| 5 | Expired signature error | `{"error":"SignatureExpired"}` | `401 {"error":{"code":"expired_signature","context":{"request_time","server_time"}}}` |
| 6 | Missing User-Agent | JSON `Forbidden` | **403 HTML** page from CloudFront |
| 7 | Wrong HTTP method | 405 | **403 HTML** |
| 8 | Unknown path | JSON 404 | 404 plain text `Not Found` |
| 9 | Validation errors | not documented | `400 {"error":{"code":"bad_schema","context":{"schema_errors":[{"message":...}]}}}` |
| 10 | Unknown ticker symbol | error | **200 with `result: null`** |
| 11 | REST ticker freshness | real time | **CDN-cached up to 5 s** (`max-age=5`) |
| 12 | WS heartbeat interval | 30 s | **5 s** |
| 13 | WS idle disconnect | 60 s | not observed within 100 s (still enable the heartbeat) |
| 14 | `spot_price` WS payload | `p` string, `ts` µs | `p` **number**, `ts` **null** |
| 15 | `candlestick_*` WS payload | no start time | has **`cst`** = candle start time (µs) |
| 16 | One invalid channel in a subscribe | per-channel error | per-channel error on the private endpoint, but a private channel on the **public** endpoint rejects the **whole message** |
| 17 | `mark_price` `["all"]` | supported | **drops the connection** on the public endpoint |
| 18 | `ticker` `["all"]` / category | "all" not supported for snapshots | accepted but **no data at all** |
| 19 | Same channel name on both endpoints | not mentioned | **different payload formats** (compact on public, verbose legacy on private) |
| 20 | Legacy channels (`l2_orderbook`, `v2/ticker`, `all_trades`...) | removed 31 Oct 2026 | still streaming on the private endpoint (do not use) |
| 21 | Margin modes | isolated / portfolio | `/v2/settings` also lists **`cross`** |
| 22 | `/v2/settings` | undocumented | public; gives `server_time`, maintenance flags, `signal_trading_automation: ["tradingview"]` (but it is CDN-cached) |
| 23 | Demo products | — | also has **options** (≈700), **move options** and **3 spot pairs** |
| 24 | Ticker list limit | max 10 symbols | confirmed: 11 symbols → `bad_schema` "maximum 10 symbols allowed" |
| 25 | Candle timestamps in ms | — | rejected: "Value should be between 0 and 10000000000" |

### 24.3 Practical difficulties found, and the fix for each
| Difficulty | Evidence | What the bot / you must do |
|---|---|---|
| **IP whitelisting on a mobile/NAT64 network** | Exchange sees `<redacted-ip>` (via IPv6/NAT64) while IPv4 sites show `<redacted-ip>`; both change on reconnect | Find the IP from the `ip_not_whitelisted_for_api_key` error, whitelist all seen IPs, and use a static-IP machine for unattended runs |
| **Windows Time service is stopped** (startup type Manual) | `w32tm /query /status` → "service has not been started" | The clock is currently accurate (−0.08 s vs Delta, −0.01…−0.07 s vs NTP) but will drift. Run once as admin: `Set-Service w32time -StartupType Automatic; Start-Service w32time; w32tm /resync`. In the bot, measure skew at startup (below) and refuse to trade if it exceeds 2 s |
| Measuring clock skew | `request-in-time` response header (µs, origin arrival time) is on uncached responses; `/v2/settings.server_time` is cached and misleading | Skew ≈ `(t_send + t_recv)/2 − request-in-time/1e6` on an uncached call (e.g. unauthenticated `GET /v2/orders` → 401). The `expired_signature` error context also gives `server_time` |
| Latency from this network | REST median ≈ **230 ms** (range 190–370 ms); WS connect 540–810 ms; WS publish→receive ≈ 0.1 s | Keep HTTP connections alive (Session/pool). Never chain many sequential REST calls in a latency-sensitive path. Use a 10 s+ HTTP timeout. |
| Stale REST tickers | Same `timestamp` returned for ~5 s | Use WS `ticker` / `ob_l1` / `mark_price` for decisions |
| Non-JSON error bodies | 403/404 return HTML or plain text | Wrap `response.json()` in try/except and keep the raw text |
| One bad channel kills a subscription batch | §11.5 table | One channel per subscribe message; verify every `subscriptions` reply |
| Silent bad symbols on WS | `NOPEUSD` accepted with no data | Validate symbols against `/v2/products` before subscribing; alarm if no data within 10 s |
| `"all"` subscriptions unreliable | `mark_price` all → disconnect; `ticker` all → nothing | Always pass explicit symbol lists |
| Mixed numeric types | Strings, numbers and scientific notation all occur | `Decimal(str(x))` everywhere |
| Scientific notation | `"depth":"1.43224E+6"` | `Decimal` handles it; never `int(x)` |

### 24.4 Measured message rates (BTCUSD, demo)
| Channel | Rate |
|---|---|
| `ob_l1` | ~10/s (100 ms) |
| `ob_l2` | ~2/s |
| `ob_updates` | ~1.2 updates/s; snapshot ≈ 250 asks / 190 bids; seq gap-free and CRC32 checksum matched **36/36** messages |
| `ticker` | every 5.0 s |
| `mark_price` | every 2 s |
| `spot_price` | ~4/s |
| `candlestick_1m` / `_12h` | on every trade |
| `heartbeat` | every 5 s |
| `trades` | per trade |

### 24.5 Authenticated results (run 2026-11-26 with the user's demo key)
Suites: `test_private.py` (22 tests) + `test_private_round2.py` (8 follow-ups) + a batch-limit recheck. **All ran without connection problems.** Every test ended flat with 0 open orders. Fees cost ≈ $0.38 of virtual balance.

**Connection facts confirmed**
- Demo key + `https://cdn-ind.testnet.deltaex.org` + `wss://socket-ind.testnet.deltaex.org` work together. WebSocket `key-auth` succeeded on the first attempt.
- The exchange recorded the bot's IP as **`<redacted-ip>`** (shown in every order's `meta_data.ip`), exactly the NAT64 address predicted in §3. Orders also carry `meta_data.source: "api"`.
- Demo account: user_id `97895568`, wallets `USD, INR, REF_USD, BTC, ETH`. **The USD balance is only ≈ $198 virtual.** This caps position size: with 10x leverage that is about $1,900 notional, i.e. ~30 BTCUSD contracts. `risk_limits_breached` returned `context.max_allowed_order_size: "4935"` at max leverage. Size strategies accordingly.
- `GET /v2/wallet/balances` `meta` also contains `tracker_equity`.
- `GET /v2/profile` **works** with an API key on demo (the docs say it is blocked since Aug 2026; do not rely on it for live).
- `PUT /v2/users/margin_mode` requires **`subaccount_user_id`** (your own user id works); setting the current mode → `400 same_margin_mode`. The account was already `isolated`.

**Order behaviour (bot must handle)**
| Finding | Detail | Bot rule |
|---|---|---|
| Order timestamps | REST order `created_at`/`updated_at` are **ISO strings** (`"2026-11-26T12:19:05.863539Z"`), not µs strings as the docs show | Parse both formats |
| Extra order fields | `credits_used`, `margin_mode`, `meta_data` (`ip`, `source`, `otc`, `bracket_stop_trigger_method`), `quote_size` | Ignore unknown fields (don't use strict models) |
| `limit_price: "0"` | **Accepted and stored as `"0.1"`** (open order at 0.1). A sell at 0.1 would fill at market immediately | **Client-side: reject price ≤ 0 before sending** |
| Price not on tick | **Silently truncated** down (54586.87 → 54586.8), for buys and sells | Round yourself, in the safe direction |
| `limit_price` as JSON number, `size` as string `"1"` | Both accepted | Still send price as string, size as int |
| `product_id` + mismatching `product_symbol` | **`product_id` wins; the symbol is silently ignored** (a BTCUSD id + `"ETHUSD"` symbol placed a BTCUSD order) | Send only one of them |
| Market order with `limit_price` | Accepted and **executed as a market order** | Never attach a price to market orders |
| Price far outside the market (3× mark) | Accepted (demo price band is 100%) | Enforce your own sanity band (e.g. ±5% of mark) |
| `size: 0` | `400 negative_order_size` | — |
| `size: 1.5` | `bad_schema` "Expected a integer value" | — |
| Duplicate open `client_order_id` | `400 duplicate_client_order_id` (`context.client_order_id`) | Reuse is allowed once the earlier order is closed/cancelled |
| `client_order_id` 33 chars | `bad_schema` "String length must be at most 32" | — |
| Missing/invalid enum fields | `bad_schema`, with messages like "side is required", "Allowed values are buy,sell", "Allowed values are ioc,gtc" (so `fok` is rejected), "Limit price required for limit orders", "Stop price is missing", "Post only flag is only available for gtc limit orders"; **several errors can come back in one response** | Log all `schema_errors` |
| Stop on the wrong side of market | `400 immediate_execution_stop_order` (`context.stop_order_type`) | Validate the stop direction first |
| Post-only that would cross | `400 immediate_execution_post_only` (single order) / `cancelled` item (batch) | Re-price passively |
| Reduce-only when flat | `400 no_position_for_reduce_only` | Treat as already done |
| Reduce-only larger than position (pos 1, order 2) | Accepted; **fills only 1**, position goes to 0, no flip | Safe way to "close everything" |
| IOC far from market | HTTP 200, `state: "cancelled"`, `cancellation_reason: "order_size_not_available_in_orderbook"` | IOC misses are **not** HTTP errors; check state |
| Too large | `400 risk_limits_breached` `context.max_allowed_order_size` | Use the context value to resize |
| Unknown product symbol | `400 invalid_contract` | — |

**Market order round trip (1 contract BTCUSD)**
- REST response in ~560 ms: `state: "closed"`, `average_fill_price` set, `paid_commission` set.
- `GET /v2/positions` showed the position **immediately**. `GET /v2/positions/margined` also did on demo (docs warn of up to 10 s lag; still use `/v2/positions` for decisions).
- **WebSocket events arrive before or together with the REST response**: `positions` create at −9 ms; `orders` create at −2 ms. Sequence for a market buy: `orders` create (state `open`), then `v2/user_trades` (fill, `po`=1), then `orders` **delete** (reason `fill`, state `closed`), then `user_trades` (action `fill`, with commission), then `positions` create, then 2× `margins` update. Because events can beat the REST reply, **the order manager must accept WS events for orders it hasn't recorded yet** (match on `client_order_id`).
- The `orders` channel sends the **full order object** plus `action`, `reason`, `seq_no`, `symbol`, `timestamp`. The order id field is **`id`** (not `order_id` as in the docs sample). Both fills and cancels arrive as **`action: "delete"`**; distinguish them by `state` (`closed` vs `cancelled`) and `reason`.
- Snapshots on subscribe: `{"action":"snapshot","result":[],"type":"orders"}` and `{"action":"snapshot","result":[],"success":true,"type":"positions"}`.
- `v2/user_trades` sample: `{"R":"normal","S":"buy","c":"<client_oid>","f":"<fill uuid>","i":84,"o":2179762750,"p":"60681","po":1,"r":"taker","s":"1","se":1,"sy":"BTCUSD","t":...,"u":97895568}`. Note `s` (size) is a **string** and `i` (product id) is extra.
- `positions` events include `realized_pnl`, `margin_mode` and `user_id`; on close, `action: "delete"` with `size: 0` and `liquidation_price: null`.
- `margins` events are frequent (47 in a ~3 min run).

**Positions, margin, brackets**
- `POST /v2/positions/change_margin` +5 then −2 works; it moves `liquidation_price` accordingly and returns the Position. `PUT /v2/positions/auto_topup` works.
- Isolated 1-contract BTCUSD at 10x: margin 6.07, liquidation ≈ 9.8% below entry.
- `POST /v2/orders/bracket` on a position → returns **both legs** as order objects (`state: "pending"`, `reduce_only: true`, `bracket_order: true`), unlike the docs' `{"success": true}`. A second bracket → `400 bracket_order_exists`.
- **Editing a position-bracket leg:** `PUT /v2/orders/bracket` with the leg id → `open_order_not_found`. **Use `PUT /v2/orders` with `{id, product_id, size, stop_price}` instead**, which works.
- **Entry order with an attached bracket** (`bracket_*` fields): works when flat. With an existing position → `400 bracket_order_position_exists`. Edit its bracket with `PUT /v2/orders/bracket` using the **entry order's id** (works). The entry order shows `bracket_order: null` with `bracket_stop_loss_price`/`bracket_take_profit_price` filled in.
- **Orphan stops:** when the position was closed by a market order, the position-bracket legs were removed, but **separately placed reduce-only stop orders (SL / trailing) stayed `pending`**. The bot must cancel its own stops after a position closes (cancel-all with `cancel_stop_orders: true`).
- `DELETE /v2/orders/all` with `cancel_limit_orders: true` only left the 4 pending stops untouched; adding `cancel_stop_orders` + `cancel_reduce_only_orders` removed them. The response is `{"success":true,"result":{}}`.
- `POST /v2/positions/close_all` needs `user_id` (take it from any order object, or from `/v2/users/trading_preferences`); returns `{"skipped_products":[]}`.

**History, pagination, transactions**
- `GET /v2/orders/history?page_size=100` returned **100**, so the documented cap of 50 is not enforced on demo. Stay ≤ 50 to be safe for live.
- `GET /v2/orders` / `/v2/fills` with 11 product ids → `bad_schema` "maximum 10 product_ids allowed".
- History `cancellation_reason` values seen: `cancelled_by_user`, `immediate_execution_post_only`, `no_position_left_for_reduce_only`, `order_size_not_available_in_orderbook`, `cancelled_due_to_deadman_switch_trigger`, null (filled).
- Wallet transaction types seen: `cashflow` (realized PnL), `commission` (with GST breakdown in `meta_data`). Transactions carry `fund_id`, `uuid` and `meta_data.fill_uuid`.
- `/v2/trading_preferences` shows `vip_level`, `volume_30d`, `default_auto_topup`, `price_alert_assets`, and more.

**Rate limits**
- No rate-limit headers on successful responses. `GET /v2/rate_limits/quota` → `current_quota` counts **up** (weight *used* in the current window): 35 used with 5.7 s left after a burst of ~40 calls. Some calls (CDN cache hits) don't count.
- No 429 was hit during ~250 requests in a few minutes.

### 24.6 New error codes discovered (not in the docs' lists)
| Code | When |
|---|---|
| `bad_schema` | Any parameter validation failure (`context.schema_errors[]` with `message` and `param`) |
| `expired_signature` | Timestamp outside the window (`context.request_time`, `server_time`) |
| `negative_order_size` | `size: 0` |
| `duplicate_client_order_id` | `client_order_id` already used by an open order |
| `order_not_found` | GET by unknown id / client id (HTTP 400, not 404) |
| `open_order_not_found` | Edit/cancel of an order that is no longer open |
| `immediate_execution_stop_order` | Stop trigger is already on the wrong side of the market |
| `bracket_order_exists` | Second bracket on the same position |
| `bracket_order_position_exists` | Entry order with bracket while a position exists |
| `same_margin_mode` | Setting the margin mode you already have |
| `invalid_contract` | Unknown symbol (REST order / products / orderbook) |
| `max_orders_count_exceeded` | > 100 open orders (`context.limit: 100`) |
| `risk_limits_breached` | Order too large (`context.max_allowed_order_size`) |
| `insufficient_margin` | Includes `context.asset_symbol`, `available_balance`, `margin_mode`, `required_additional_balance` |

### 24.7 Remaining unknowns after testing
- Exact behaviour when the IP changes mid-run (`ip_not_whitelisted_for_api_key`). The whitelist was evidently satisfied; whether demo enforces it at all is unconfirmed.
- Liquidation / ADL events (not provoked on purpose).
- Behaviour during real maintenance/auction (`system_status` only showed `live`).
- 429 responses (rate limit was not reached).
