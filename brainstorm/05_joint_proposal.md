# 05 — Joint Proposal (Senior Software Developer + Senior Quant Trader)

> Drafted by the Software Developer from `01_quant_trader_opening.md` (**QT-O**), `02_software_dev_opening.md` (**SD-O**), `03_quant_trader_rebuttal.md` (**QT-R**) and `04_software_dev_rebuttal.md` (**SD-R**). Reference sections are cited as **§x**.
> We could both sign everything outside the last section. The last section lists the points where we have **not** converged, with each position stated as its owner would state it.

---

## 0. What we agree the bot is

- **What it is.** It is a safe, deterministic execution bot for the Delta Exchange **demo**. In v1 it runs one slow strategy (**S1**: 1h Donchian/ATR breakout with a 4h EMA regime filter and a volatility gate, on BTCUSD and ETHUSD).
- **What demo can and cannot prove.** Demo proves the mechanics and the costs. Real price history proves the edge (§16). Neither of us treats demo PnL as evidence of alpha.
- **Priority order:** never die → know your state → control costs → edge (QT-O §1.4).

**Architecture rules we both sign:**
- **One pure core.** A deterministic, single-threaded engine is fed only by journaled events and emits commands. Live, paper, replay and backtest all run this same core.
- **One sender.** Only the execution component (OMS) sends orders.
- **Idempotent orders.** Every `client_order_id` (cid) is written to the journal *before* the order is sent, and a cid is never reused. An order whose outcome is unknown is resolved by looking it up by cid, never by re-sending.
- **Stricter than the exchange.** Client-side validation rejects inputs the exchange would accept (the cases in §24.5).
- **Hard invariant:** *no open position without exactly one exchange-side, reduce-only, mark-triggered stop.* A position with no stop for more than 5 s (counted from the WS `positions` event) is a severity-1 event.
- **No mode ever cancels a protective stop while its position is open.** A stop is removed only:
  - by **amending** it (to tighten it), or
  - **after** the position is confirmed flat (orphan cleanup, §24.5).

  Shutdown, ENTRIES_BLOCKED, REDUCE_ONLY, FLATTENING and LOCKED all leave stops in place. The one exception is the exchange's own Dead Man Switch, which is exactly why its policy is disputed (see D1).
- **Two state machines** (QT-R b4; this refines SD-O §1.4):
  - **TradingPermission** = `ENTRIES_BLOCKED | RUNNING | REDUCE_ONLY`. Automatic and recoverable, driven by health: feed freshness, auth, clock skew under 2 s, `trading_status`, `system_status`, maintenance windows, reconcile status, loop lag. It starts at `ENTRIES_BLOCKED`.
  - **KillState** = `NORMAL | FLATTENING | LOCKED`. Driven only by loss limits and integrity failures. `LOCKED` is **persisted across restarts** and is cleared only by a journaled operator command.
  - **Data and connectivity faults never flatten.** Only loss limits, liquidation proximity, or an *unresolvable* position-integrity failure trigger FLATTENING.
- **Strategy output and sizing:**
  - The strategy outputs **risk, not contracts**: `TargetRisk(symbol, direction, risk_fraction, stop_price, take_profit?, max_hold, entry_price_cap)`.
  - One **Sizer** turns that into integer contracts. It always rounds down and skips the trade if the result is 0.
  - Pipeline: **strategy → sizer → risk checks → OMS**.
- **Startup adoption:** adopt existing positions and protective stops; cancel resting entry orders; restore the strategy's context (entry time, initial R, highest high, current stop) from the journal. The adopted exchange stop is a **floor**: the strategy may only tighten it. Positions with no context fall under the **orphan policy**: keep the existing stop, or place one at 2×ATR, then exit on the next opposite Donchian signal or after 24 h.
- **Numbers:**
  - Decimal at the order boundary and in all accounting.
  - Float only for smoothing indicators (ATR, EMA). Breakout comparisons are done on tick-rounded Decimal prices.
  - Hard validation band: limit within ±5% of mark. Risk-layer entry band: ±2%. Stops: ±15%.
- **Risk numbers (QT-O §4):**
  - Per trade: 1R = 0.75% of equity, fees included. Cost hurdle: cost ≤ 15% of 1R.
  - Leverage and margin: 5x isolated, `auto_topup` off; liquidation distance ≥ 3× stop distance.
  - Exposure caps: gross ≤ 3× equity, per symbol ≤ 2×, correlated BTC+ETH ≤ 1.5R; one position per symbol; no pyramiding.
  - Loss limits: daily −2.5% → REDUCE_ONLY; daily −4% → FLATTENING → LOCKED; drawdown −12% → LOCKED.
  - Throttles: halve size after 6 losers in a row; runaway guard at > 10 placements/min/symbol or > 3 identical rejects.
  - Limits cannot be changed while the bot runs.
- **Account size.** At ~$198 virtual (§24.5) the bot trades 1 contract or skips. The risk engine runs in audit mode, logging what it *would* have sized. Whether the balance can be topped up is a question for the user (§23.6), not a dispute between us.
- **Stack:**
  - Python 3.14.7 (existing `.venv`), asyncio, `httpx` 0.28, `websockets` 17.
  - stdlib `json` with `parse_float=Decimal`; frozen slotted dataclasses for the domain; pydantic for config only; TOML via `tomllib`.
  - SQLite (WAL) for the journal and state; Parquet for research data.
  - Testing: pytest, pytest-asyncio, respx, hypothesis, import-linter.
  - No ccxt.

---

## 1. Final list of parts / build steps

**How the code is laid out.**
- Each numbered folder is one installable distribution contributing a sub-package to the **`deltabot` namespace package** (PEP 420). Each is installed editable into the shared `.venv`, and code imports `from deltabot.<part> import …` (SD-O §5).
- Each folder has a `CLAUDE.md` (purpose, frozen interface, invariants, cited §, acceptance tests, out of scope), a `pyproject.toml` and `tests/`.
- **import-linter** enforces the layering. The pure parts never import network or wall-clock code.

**Two levels of gating** (this merges SD-R (d) and QT-R (d)):
- Every **step** has an engineering exit gate.
- Steps are grouped into **milestones (M)** with a trading gate. The judge gates on milestones.

**Universal gate for every step:** all tests green; import-linter green; interface frozen and reviewed by the other signatory; the relevant `exchange_tests/` suites re-run with no new surprises if the step touches the exchange.

### Research track R (parallel from day 1, offline, never on the write path)

| | |
|---|---|
| **Folder** | `research/` (R1 data, R2 screen, R3 spec) |
| **Purpose** | Answer "is there an edge worth building?" early, and produce the frozen S1 spec |
| **Key outputs** | Parquet of traded, `MARK:` and `.DEXBTUSD` 1h/4h candles (paged 4000-row windows, sorted ascending, forming bar dropped, §7.1/§24.2); vectorised S1 screen; robustness grid; walk-forward; holdout (last 6 months) locked and hashed; **`S1_SPEC.md`** (parameters, bar source, stop/trail rules, R-sizing) |
| **Depends on** | nothing (public REST only) |
| **Tech** | pandas, numpy, pyarrow, Jupyter; may reuse `deltabot.domain` fee/contract math once 02 exists |
| **Exit gates** | **R3 (written spec) before step 12 starts.** **R2 (walk-forward out-of-sample Sharpe ≥ 50% of in-sample; profitable neighbourhood; positive after pessimistic costs; holdout untouched)**: *timing disputed, see D4* |

### M1 — Foundation

**01_foundation**
- **Purpose:** config and secrets, environment switch with an allow-list of demo URLs, time-unit conversion (s/ms/µs/ISO; order timestamps come back as ISO, §24.5), `D()` and Decimal JSON parsing, the cid generator (≤ 32 chars), an injected `Clock`, logging with a redaction filter.
- **Interfaces:** `load_settings(toml, env) -> Settings`; `from_us/from_ms/from_unix_s/from_iso/parse_order_ts`; `json_loads`; `Clock.now_ns()`; `CidGenerator.next()`; `configure_logging()`.
- **Depends on:** none.
- **Tech:** pydantic v2, python-dotenv, `tomllib`, `logging` with `QueueHandler`.
- **Exit gate:** unit tests for every timestamp unit; `Decimal("1.43224E+6")` parses; demo config **refuses** non-testnet URLs; a redaction test proves the key and secret never reach the logs; cids are unique across simulated restarts.

**02_domain**
- **Purpose:** the shared types every other part speaks, plus pure rules.
  - Types: `Instrument`, `OrderIntent`, `StopSpec`, `TargetRisk`, `Order`/`OrderState` (includes `UNKNOWN`), `Fill`, `Position`, `Bar`, `Event`/`Command` unions.
  - Rules: contract math, GST-inclusive fee model, `round_price`, `validate_intent`, `to_order_payload`, the **bar-close rule** (a new `cst` finalises the previous bar), and the `Strategy` protocol.
- **Depends on:** 01.
- **Tech:** stdlib dataclasses, decimal; hypothesis.
- **Exit gate:**
  - Property tests: rounding is never more aggressive than intended; R → contracts always rounds down and skips at 0.
  - Validation rejects every dangerous §24.5 input: `"0"` price, off-tick price, symbol and id together, a market order with a price, 3× mark.
  - The fee model reproduces the measured commission of 0.03577878 on 60.642 notional (§10.3).
  - **The trader signs off `TargetRisk` and the bar rules.**

**03_journal**
- **Purpose:**
  - An append-only, write-ahead journal of every inbound event, every command, every cid (written before the order is sent), strategy context, and TradingPermission/KillState transitions.
  - A SQLite projection of orders, fills, positions and PnL.
  - A replay reader, and a heartbeat row for the watchdog.
- **Interfaces:** `Journal.append(rec) -> seq`, `Journal.replay(run_id)`, `Store.upsert_order`, `Store.insert_fill -> bool` (dedupe), `Store.strategy_context(symbol)`, `Store.kill_state()`.
- **Depends on:** 01, 02.
- **Tech:** `sqlite3` in WAL mode, owned by a single writer thread fed by a queue; a JSONL mirror.
- **Exit gate:** killing the process mid-write leaves the DB consistent; replay is byte-identical; the cid counter never repeats; a persisted `LOCKED` survives a restart.

**M1 trading gate:** nothing can be mis-sized by a float or by a µs/ms mix-up (QT-R d M1).

### M2 — Gateway

**04_rest**
- **Purpose:** signed REST access to the exchange.
  - The signer (byte-exact query and body, §5.2), an async transport, and a weight token bucket (50 w/s and 20,000 per 5 min with headroom; priority lanes EMERGENCY > CANCEL > ORDER > READ).
  - A clock-skew estimator (from `request-in-time`, §24.3).
  - An error taxonomy: `FatalConfig`, `ClockSkew`, `RateLimited`, `Transient`, `MaintenanceError`, `UnknownOutcome`, and `Rejected(category)` covering every code in §12.2 and §24.6.
  - Typed endpoints: products, orders (place/edit/cancel/cancel_all with filters, lookup by cid), positions, balances, fills, leverage, heartbeat, candles.
- **Depends on:** 01, 02.
- **Tech:** httpx AsyncClient (keep-alive, connect timeout 5 s, read timeout 10 s) plus a small **sync** httpx client for the DMS thread and the watchdog; respx for tests.
- **Exit gate:**
  - The signer matches the §5.2 example.
  - respx tests cover every error shape: JSON object, string error, HTML 403, plain-text 404, `bad_schema`, `expired_signature`.
  - Writes are never retried automatically.
  - A property test shows the limiter stays within budget.
  - **Demo smoke test:** signed balances; place a far post-only order; look it up by cid; cancel it.

**05_ws**
- **Purpose:** WebSocket connections and message decoding.
  - Connection lifecycle: `enable_heartbeat` with a 15 s watchdog, key-auth (all failures fatal), **one channel per subscribe**, a check of every `subscriptions` reply, detection of the whole-message reject, a per-symbol alarm if no data arrives within 10 s, backoff with jitter, and a connect budget of ≤ 120 per 5 min.
  - Decoders keyed by `(endpoint, channel)`, because the same channel name has a different schema on each endpoint (§11.1, §24.2 #16/#19).
- **Depends on:** 01, 02.
- **Tech:** `websockets` 17 (`ping_interval=None`); a fake WS server for tests.
- **Exit gate:** every payload in `exchange_tests/results/*.json` decodes; fake-server tests cover reconnect, auth-fatal and subscribe errors; a **30-minute demo soak with 3 forced disconnects** loses no subscriptions.

**M2 trading gate:** every exchange quirk becomes a typed event or a typed error.

### M3 — Market, book and portfolio state

**06_market_data**
- **Purpose:** the market view the strategy and risk layers read.
  - Quotes: L1, mark price, funding, `system_status` and `product_updates`.
  - Order book: `ob_updates` with seq checks and CRC32 on the exact received strings (§11.6).
  - Bars: a candle builder and a fetcher for closed bars from REST.
  - Freshness: staleness tracking and "dirty" flags on bars that span maintenance.
- **Interfaces:** `L2Book.apply(ev) -> BookStatus`, `CandleBuilder.on_ws(ev) -> Bar | None`, `MarketState.l1/mark/is_fresh/is_tradeable`.
- **Depends on:** 02.
- **Tech:** pure Python, `zlib.crc32`, `bisect`.
- **Exit gate:** a book property test against a reference model; **live-built 1h MARK and traded bars equal REST history bar-for-bar for 24 h**; staleness flags flip within their thresholds. *(Which bar is the signal source is disputed: D3.)*

**07_account_state**
- **Purpose:** the exchange's view of our orders, positions, fills and balances, built from WS snapshots and deltas. Gap detection on `se`/`seq_no` (a reset of `se` after maintenance is expected). Accepts events that arrive before the REST reply (§24.5).
- **Depends on:** 02.
- **Tech:** pure Python.
- **Exit gate:** the scripted §24.5 event sequences (market buy round trip; WS before REST) produce the correct state; fills are deduplicated by fill id.

**08_portfolio** *(the trader's requirement, QT-R c)*
- **Purpose:** our own books, separate from the exchange's view.
  - Realised and unrealised PnL including GST fees and funding.
  - Equity curve, high-water mark and start-of-day equity (the inputs to the loss limits).
  - R-multiple per trade and PnL attribution (signal / execution / fees / funding).
- **Interfaces:** `Portfolio.on_fill/on_funding/on_mark`, `equity()`, `day_pnl()`, `drawdown()`, `trade_ledger()`.
- **Depends on:** 02, 07.
- **Tech:** pure Decimal.
- **Exit gate:** after a scripted 1-contract round trip on demo, **portfolio PnL including GST equals the change in `wallet/balances` to 1e-6 USD**, and fees and funding match the wallet `commission`/`funding` transactions.

**09_reconciler**
- **Purpose:** check our state against REST and repair it.
  - Runs every 30–60 s, plus on triggers (reconnect, sequence gap, `UnknownOutcome`, unexpected code, loop stall, end of maintenance).
  - A pure `diff(local, remote, inflight)` that gives in-flight cids a grace period.
  - A diff must persist across **2 consecutive** snapshots before it counts.
  - Repair policy: transient diffs auto-repair; a **persistent unexplained position mismatch → KillState LOCKED** (QT-R b4).
- **Depends on:** 04 (through a port), 07, 08.
- **Tech:** pure diff plus an async fetcher.
- **Exit gate:** fault-injection tests (missing fill, phantom order, position drift, orphan stop) are each detected; there are no false positives on in-flight orders.

**M3 trading gate:** we know the market and we know the book (QT-R d M3).

### M4 — Limits

**10_risk**
- **Purpose:**
  - The **Sizer**: `TargetRisk` → integer contracts plus `StopSpec`; rounds down, skips at 0, includes fees in R; audit mode at $198.
  - Per-trade checks: caps, cost hurdle, liquidation buffer, correlated cap, entry band, loss-streak throttle, runaway guard.
- **Interfaces:** `Sizer.size(t: TargetRisk, acct, mkt) -> SizedPlan | Skip`, `RiskChecks.check(plan, acct, portfolio, mkt) -> Decision`.
- **Depends on:** 02, 06, 07, 08.
- **Tech:** pure Decimal.
- **Exit gate:** table tests written by the trader on every QT-O §4 limit, including the $198 case (size 0 → skip, never round up).

**11_safety**
- **Purpose:**
  - The **TradingPermission** machine (automatic) and the **KillState** machine (persisted LOCKED), plus the market-status guard (§15; no entries within 30 min of scheduled maintenance; 2 closed bars after an auction).
  - **Kill-switch CLI** (works with the bot dead; `--flatten` optional; never cancels stops on positions that stay open).
  - **DMS service** with policy `armed | armed_long | off`. Its ack runs on a **separate thread** and acks only if the core's liveness timestamp is fresh (< 5 s). A *stalled* core therefore deliberately stops the acks; a merely slow one does not. Every ack checks `process_enabled == true` (§14).
  - **External watchdog process** (Task Scheduler or NSSM). It reads the heartbeat row. If the row is stale for 60 s and the bot is dead or hung, it alerts and calls `cancel_all(cancel_limit_orders=true, cancel_stop_orders=false, cancel_reduce_only_orders=false)`. That call leaves stops alone (shown in §24.5).
- **Depends on:** 02, 03, 04 (DMS, watchdog and CLI only, through ports), 06, 07, 08.
- **Tech:** pure state machines; `threading` plus the sync httpx client for the DMS; a separate small process for the watchdog.
- **Exit gate:**
  - State-machine tests: data faults → ENTRIES_BLOCKED → auto-recover; loss limits → FLATTENING → LOCKED; LOCKED survives a restart; **no transition cancels a protective stop**.
  - Demo checks:
    - The limit-only cancel-all spares stops and reduce-only orders (re-verifying §24.5).
    - The DMS arms and acks with `process_enabled` true, and fires after a simulated core stall.
    - The kill CLI works with the bot not running.

**M4 trading gate:** we know our limits; no mode can remove a protective stop.

### M5 — Protected execution

**12_execution** (OMS)
- **Purpose:** turn sized plans into exchange orders and keep positions protected.
  - The order state machine: `PENDING_NEW → SENT → OPEN/PARTIAL → FILLED | CANCELLED | REJECTED`, plus `UNKNOWN`, which is resolved by cid (§8.8).
  - cids written to the journal before sending; entries with **attached brackets** when flat; trailing-stop edits via `PUT /v2/orders` on the stop leg (§24.5); stop sizing kept in line with the actual filled size.
  - Orphan-stop cleanup only after flat is confirmed; batch results matched by cid; `open_order_not_found` treated as "check, then it's done".
  - A `CommandExecutor` (async adapter) runs commands concurrently and posts the results back as events.
  - Entry tactics: **12A** IOC limit at `entry_price_cap` with an attached bracket; **12B** post-only chase (≤ 2 reprices, ≤ 1 bar, then IOC limit at the cap for the *filled-adjusted* remainder) behind a flag. *(Which is the v1 default is disputed: D2.)*
  - A **naked-position sweep** callable at startup (QT-R b3b).
- **Depends on:** 02, 03, 04, 07, 10, 11.
- **Tech:** pure state machine plus an async executor; hypothesis stateful tests against a scripted fake exchange.
- **Exit gate:**
  - Stateful property tests pass.
  - **Demo scenario suite at 1 contract:** entry with bracket → fill → stop present; trail edit; exit → orphan stops cancelled; forced timeout → UNKNOWN → resolved with no duplicate; kill -9 → restart → sweep re-protects within N s. Every scenario ends flat with 0 orders.
  - **Four [VERIFY] items answered and recorded in §24** (SD-R b1/b4): bracket-leg size after a partial fill; a post-only edit that would cross; whether editing a bracketed entry keeps its bracket; IOC combined with `bracket_*` fields.

**M5 trading gate:** every order is protected and nothing is ever duplicated.

### M6 — Same code for backtest, replay and live

**13_strategy**
- **Purpose:** the S1 strategy as specified in R3 (pure); shared indicators (Decimal breakouts, float ATR/EMA); strategy context written to the journal; the orphan policy; paper mode.
- **Interfaces:** `S1.warmup(history)`, `S1.on_event(ev, ctx) -> StrategyOutput(target_risk | desired_orders)`.
- **Depends on:** 02, 06; R3.
- **Tech:** pure Python; numpy optional only behind a golden-value test.
- **Exit gate:** unit tests derived from `S1_SPEC.md`; a golden test shows indicator values identical to the R2 screen's on the same bars.

**14_engine**
- **Purpose:** the deterministic core. A single `Engine.handle(ev) -> list[Command]`, composing 06–13.
  - The order of work for each event is fixed: update state → recompute health, TradingPermission and KillState → strategy (only when allowed) → Sizer → risk → OMS.
  - The stop invariant is checked on every account event.
- **Depends on:** 06–13.
- **Tech:** pure Python, no I/O.
- **Exit gate:** a golden replay of a recorded journal produces a byte-identical command stream.

**15_sim**
- **Purpose:** a simulated exchange plus an event-driven backtest runner.
  - **SimExchange** implements the same ports as the live adapters: real Delta error codes, tick truncation, post-only reject, IOC remainder cancel, reduce-only clipping, GST fees, funding every 8 h, mark-triggered stops, latency, WS-before-REST ordering, and injectable faults.
  - **Pessimistic fill rules** (QT-R b2): a passive order fills only if price trades through it by at least 1 tick; on a gap, a stop fills at the worse of the stop price and the open, plus 0.1%.
  - A parity harness against the R2 vectorised screen.
- **Depends on:** 02, 04 (port interfaces), 14; reads R1 Parquet.
- **Tech:** pure Python, pyarrow.
- **Exit gate:**
  - **The event-driven run and the R2 screen agree trade-for-trade on S1.** That means identical entry bars and sides with the chase disabled, and PnL within the modelled execution differences.
  - The OMS demo scenario suite gives the same outcomes against SimExchange as on demo.

**M6 trading gate:** the same code drives backtest, replay and live, and the two backtesters agree.

### M7 — Runtime and chaos

**16_monitoring**
- **Purpose:**
  - System metrics: loop lag, queue depths, WS messages/s, staleness, REST weight, order round-trip latency.
  - Alerts: console, plus Telegram as an option.
  - The **trading evaluation report**: expectancy in R against the backtest, maker share, slippage against arrival price, stop slippage, live-vs-sim PnL ratio, percentage of position-time protected by a stop. Produced daily.
- **Depends on:** 03, 08, 14.
- **Tech:** `logging` with a JSON formatter, SQLite queries, httpx for alerts.
- **Exit gate:** "why did we lose money yesterday?" can be answered from the journal alone in under 5 minutes, on a replayed day.

**99_orchestration**
- **Purpose:** wire everything into one running bot.
  - Runtime wiring; startup, reconnect and shutdown (§3 below); supervision and exit codes.
  - Single-instance lock; Windows signals (`signal.signal` for SIGINT and SIGBREAK, then `call_soon_threadsafe`); loop-lag watchdog; skew gate.
  - E2E tests: `tests/e2e_sim`, `tests/chaos`, `tests/demo` (opt-in `-m demo`, with a fee budget).
- **Depends on:** everything.
- **Tech:** asyncio `TaskGroup`, `msvcrt` file lock.
- **Exit gate — chaos suite on SimExchange:** kill -9, WS drop, a 5xx storm, a sequence gap, fake maintenance and auction, clock skew, loop stall / laptop sleep. **In 100% of runs** the bot ends safe, with every position stopped (unless the DMS policy under test says otherwise), and transient causes recover to RUNNING. **The results feed the DMS-policy ruling (D1).**

**M7 trading gate:** the bot runs and survives.

### Release rungs (the trader's validation ladder, adopted by both)

- **M8 Paper on demo:** ≥ 2 weeks; 100% signal parity with a sim run over the same window; no unresolved reconcile diffs; the daily evaluation report is produced.
- **M9 One contract on demo:** ≥ 4 weeks *and* ≥ 30 round trips; 100% of position-time protected; costs within tolerance of the model; live/sim PnL ratio ≈ 1; no LOCKED events of unknown cause.
- **M10 Full demo size:** after the user's balance decision. Live money is discussed only after this (§21.14).

**What can run in parallel:**
- R from day 1.
- After 02: steps 03, 04, 05, 06, 07.
- After 08: steps 09, 10, 11.
- Step 13 once R3 exists.
- Step 15 after 14.
- Step 16 alongside 99.

---

## 2. Why this decomposition

**The principles we used to draw boundaries:**
1. **Failure isolation:** a part is separate when it fails differently. REST fails with unknown write outcomes; WebSocket fails as streams that stall or skip. Per-trade risk says "not this trade"; KillState says "not until a human looks". Execution acts; portfolio marks the book. Each boundary is drawn so that a bug shows up in exactly one place.
2. **Independent testability:** each step has a done-condition that does not depend on later steps (respx, a fake WS server, recorded payloads, stateful property tests, a scripted fake exchange, replay). The pure parts never import network or clock code, and import-linter enforces it.
3. **Ownership of a trading responsibility** (the trader's lens): decide ≠ size ≠ permit ≠ execute ≠ keep the books ≠ evaluate. When money is lost, the journal points to one owner.
4. **Swappable between sim and live:** everything that touches the outside world (REST, WS, clock, journal storage, the order executor) sits behind a port with a live adapter and a sim/replay adapter. The engine cannot tell which one it is running on.
5. **Contracts first:** shared types (02) and the write-ahead journal (03) come before anything that uses them. That makes backtest/live parity and crash-safe idempotency possible in the first place.

**Alternatives we rejected:**
- **The ten-part split by trading role alone** (QT-O P1–P10). It bundled REST and WS together, put the write-ahead journal under "monitoring", had no shared-types part, no owner of event ordering (the sequencer) and no owner of the runtime lifecycle. Those are exactly the places where races and restart bugs live.
- **The pure layer split** (SD-O). It had no portfolio/PnL owner, so the loss limits had nothing correct to read. It put sizing inside the strategy and mixed per-trade risk with the bot-mode machine.
- **A standalone backtest engine** (QT-O P3). Two code paths drift apart. Replaced by the shared engine plus `15_sim`, with the vectorised screen kept for research **and** tied to the engine by a trade-for-trade parity gate.
- **A layered library such as ccxt, or the official REST client.** Rejected because it hides brackets, the DMS and the book checksum (§17).
- **Threads or multiple processes for the core.** Rejected because they bring races into exactly the state that must be correct. Threads are used only for SQLite writes, logging and the liveness-gated DMS ack.
- **A pub/sub event bus with many listeners.** Rejected: ordering cannot be determined, so it cannot be replayed. Replaced by a single sequencer.
- **One gate per package.** It adds ceremony the judge cannot evaluate. Replaced by per-step engineering gates grouped under milestone trading gates.

---

## 3. Orchestration design

### 3.1 Event flow and sequencer
```
 Public WS ─┐                                   ┌─▶ CommandExecutor ─▶ REST (04)
 Private WS ┼─▶ decoders (05) ─▶ ┌───────────┐  │        │ results as events
 REST results / Reconciler ─────▶│ SEQUENCER │──┘        ▼
 Timers, operator cmds ─────────▶│ (one task)│◀──────────┘
                                 └─────┬─────┘
           journal.append(ev) ─────────┤  (write-ahead)
                                       ▼
   Engine.handle(ev):  06 market ▸ 07 account ▸ 08 portfolio ▸ health
        ▸ 11 TradingPermission / KillState ▸ [13 strategy ▸ 10 Sizer ▸ 10 checks] ▸ 12 OMS ▸ Commands
```
- **Inputs.** A FIFO `asyncio.Queue` carries events that must never be dropped (account, execution results, control, timers). **Conflating slots** carry high-rate market data: the latest L1 and mark per symbol; book deltas are applied in the adapter, so the core always sees a consistent book version. Account and control events take priority.
- **Commands.** Commands are executed concurrently by the executor. Their outcomes come back as events. The core never awaits I/O.
- **Liveness.** The sequencer stamps a liveness timestamp on every iteration. The DMS thread and the loop-lag watchdog both read it.

### 3.2 Startup (§18.5, hardened by both of us)
1. Take the single-instance lock. Load config. Print a loud `ENV=DEMO` banner with the URLs and the key fingerprint. Load the journal; if KillState is `LOCKED`, stay locked.
2. Check clock skew on an uncached call; refuse to trade if |skew| > 2 s.
3. `GET /v2/products` → instruments; check every symbol is `live` and `operational`.
4. Signed `GET /v2/wallet/balances`. This proves auth, IP whitelist and clock together.
5. **DMS:** if the policy is `armed` or `armed_long`, create the switch if missing and **ack immediately** with the stable id.
6. **Naked-position sweep:** `GET /v2/positions` per product. For each position with no pending reduce-only stop, re-place the stop from the journal's last stop level, else from the orphan policy (2×ATR), else flatten.
7. Set leverage explicitly (5x); check margin mode.
8. Private WS: connect → heartbeat → key-auth → subscribe `orders`, `positions`, `v2/user_trades`, `margins` one at a time. The snapshots become the base state.
9. REST reconcile. Adopt positions and stops; cancel resting entries; restore strategy context; check the stop invariant.
10. Public WS: subscribe; wait for first data on each symbol; build the books.
11. Candle warm-up; `strategy.warmup`.
12. TradingPermission moves from `ENTRIES_BLOCKED` to `RUNNING` once health is green, the reconcile is clean and KillState is `NORMAL`.

### 3.3 Reconnect (§18.6)
1. A feed drop is posted as an event.
2. TradingPermission changes: private feed down → `ENTRIES_BLOCKED`; public feed down → entries blocked on the affected symbols. Exits and stop amendments are still allowed where the data supports them; stops are never touched.
3. Reconnect with backoff, jitter and the connect budget; re-auth; resubscribe; snapshots replace local state.
4. Reconcile via REST.
5. Recover automatically to `RUNNING`. No human is needed.
6. After `maintenance_finished`: reset the sequence trackers, run the sweep again, and wait for the auction to end plus 2 closed bars before taking signals.

### 3.4 Shutdown
1. `ShutdownRequested` arrives (signal, operator, or a fatal error) → `ENTRIES_BLOCKED`.
2. Stop the strategy; cancel resting entry orders; **keep the protective stops**.
3. Flatten only if the operator explicitly asks.
4. If any position stays open and the DMS is armed, send DMS `ttl: 0` *after* the entries are cancelled. Otherwise the DMS would later cancel the stops we chose to keep.
5. Mark the heartbeat row "clean stop" so the watchdog stands down.
6. Close the sockets, flush the journal, release the lock.

Every step has a timeout and escalates if it hangs.

### 3.5 Supervision
- **Inside the process:** a `TaskGroup` runs the sequencer, executor, `ws_public`, `ws_private`, reconciler timer, metrics and loop-lag watchdog. Threads: the journal writer and the DMS ack (liveness-gated).
- **Adapters can be restarted:** a failure becomes a state event, entries are gated, and the adapter restarts with backoff.
- **The sequencer cannot be restarted in place:** if the core raises, the bot exits with code 1. A loop stall longer than the threshold makes the watchdog kill the process deliberately.
- **Outside the process:**
  - The supervisor (Task Scheduler or NSSM) restarts on exit code 1 and **never** on exit code 2 (fatal config: auth, IP, signature, CDN 403).
  - The external watchdog cancels only entry orders and alerts.
- **On restart** the bot runs the startup sequence above. The DMS ack (step 5) and the sweep (step 6) both happen before anything else trades.

### 3.6 How sim and live share the engine

| Port | Live adapter | Sim / replay adapter |
|---|---|---|
| Event source | WS connections + REST results | Historical bars (R1 Parquet) / a recorded journal |
| Order executor | `CommandExecutor` → `04_rest` | `SimExchange` (15) |
| Clock | `RealClock` | `ReplayClock` (time comes from events) |
| Journal | SQLite (WAL) | in-memory or SQLite |

`14_engine` plus 06–13 are the same objects in every mode. Paper mode is live adapters with the executor swapped for a logging stub.

---

## 4. OPEN DISPUTES FOR THE JUDGE

**D1. Dead Man Switch policy for S1** (our positions have crossed since the openings).

**Both of us agree on:**
- The DMS is a config policy: `armed | armed_long | off`.
- The ack runs on a separate thread and stops when the core stalls.
- The naked-position sweep runs first on every restart.
- The external watchdog that cancels only entry orders (stops are spared, §24.5) is built in every case.
- `armed` is mandatory for any strategy that rests orders **without** attached brackets (S2, any quoting).
- The chaos results from 99 are the evidence.

**What is still open:** the default for bracket-only S1.
- **Trader:** `armed` (ttl 30 s) by default in the attended phases (M8/M9). For unattended runs, `armed_long` (120–300 s) if the chaos tests show hangs are detected and restarted well inside the TTL; otherwise `off`. The trader's reason is that stale entries filling while the bot is dead are the risk the reference says every bot should guard against, and the attended phases should exercise the mechanism.
- **Developer:** `off` for any bracket-only strategy in every phase, with the entry-only watchdog as the replacement. The developer's reasons:
  - Any exchange-DMS firing removes **all** stops at the moment the bot cannot re-place them. A liveness-gated ack makes this *more* likely on a hang, not less.
  - A stale bracketed entry is bounded at 1R.
  - The watchdog's limit-only cancel-all removes the stale-entry risk without touching stops.
  - The developer would still arm the DMS in one attended M9 session purely to test the mechanism.

**D2. Entry style in v1.**
- **Trader:** post-only entry with a bounded chase (≤ 2 ticks or 2 reprices, ≤ 1 bar), then IOC, from the start. The maker fee saving (~0.035% per entry, §10.3) is real even on demo, and execution quality should be measured from day one.
- **Developer:** ship **12A** (IOC limit at `entry_price_cap`, with an attached bracket) as the M9 default. Enable **12B** (the chase) behind a flag only after the four [VERIFY] behaviours are confirmed on demo and the sim models the chase identically. The chase hides unverified bracket and edit semantics and two races (cancel against fill; partial fill against the remainder), while at S1's 3–8 trades a month on $198 the saving is cents.
- **Common ground:** both tactics get built; `entry_price_cap` means neither ever calls back into the strategy; the fallback is an IOC *limit*, never a market order.

**D3. Source of the signal bar.**
- **Trader:** WS-built closed bars (finalised when a new `cst` arrives), with the bar-for-bar comparison against REST history as an acceptance test. Decisions should not depend on a REST call at bar close.
- **Developer:** the **REST-fetched closed bar** (`/v2/history/candles` for the just-closed hour, retried until it is final). It is the same source the backtest and research use, so parity holds *by construction*. The WS rollover is the trigger and a cross-check, and a few seconds of delay is irrelevant on 1h bars.
- **Common ground:** both are built; a mismatch is logged and alerted; the 06 gate requires 24 h of bar-for-bar equality either way.

**D4. When the research verdict gates the infrastructure.**
- **Trader:** R1–R3, *including* a passing walk-forward, must finish before M5 (the OMS) starts, so we know what the OMS is built for and stop early if there is no edge.
- **Developer:** the R3 *written spec* is enough to start step 12, since it fixes the bracket and trail semantics the OMS needs. The R2 *edge verdict* should gate **M8** (strategy promotion), not M5, because a protected, idempotent OMS is needed even for an honest "execution-only, no proven edge" deliverable, and blocking it on research only serialises work.

**D5. How an unknown error code is handled.**
- **Developer:** on the first occurrence, block entries on that product and **hold the block until an operator acknowledges it**, because the right policy for an unknown code is, by definition, unknown.
- **Trader:** the first occurrence blocks entries but auto-recovers like other transient faults. Only a *repeated* unknown code (≥ 3 in a window) escalates to KillState `LOCKED`. An overnight unattended run should not stall on a single odd response.

**Questions for the judge to put to the user (not disputes between us):**
- Can the demo balance be topped up or reset to roughly $5–10k before M10 (§23.6)?
- Is a static-IP machine available for unattended runs, given the NAT64 whitelist problem (§3, §24.3)?
- Should the Windows Time service be enabled (§24.3)?
