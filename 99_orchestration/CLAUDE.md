# Step 99 — Orchestration: wiring, lifecycle, supervision, integration and acceptance

**Mission.** Assemble every part into one running bot and prove that it survives. This step owns:
- **Runtime wiring** of ports and adapters for three modes: `sim`, `paper` and `live_demo`.
- **The three lifecycle sequences:** startup, reconnect and shutdown.
- **Supervision:** in-process tasks, the loop-lag watchdog, the external supervisor and exit codes, and the Windows signal handling.
- **The integration slices I1–I8**, connected in a fixed order. Each slice has integration, chaos and replay checks.
- **The live-demo protocol.**
- **The M8/M9/M10 acceptance runs**, the milestone dashboard, and the final verdicts.

**Where it sits.** At the top. It imports every package and nothing imports it. It is package `deltabot.runtime`; tests live in `99_orchestration/tests/{integration,chaos,live_demo}`.

## Why this is a separate part

Startup, reconnect, shutdown, supervision and exit codes span every part, and real bots lose money in exactly these places. Two common examples:
- trading starts before reconciliation has finished;
- shutdown happens with orders half-cancelled.

These sequences therefore need one owner and chaos tests (SD-R c6). Neither party's opening proposal had an owner for them.

The sequencer is in `15_engine` (judge change 3). Here we only **wire**.

## Prerequisites

Every step must have passed its gate before the slice that needs it, according to the slice table below. Slices may start as soon as their parts exist. You do not need to wait for step 17.

## What to build (`deltabot.runtime`)

### `Runtime`

`Runtime(settings, mode: Literal["sim","paper","live_demo"], fault_plan: Path | None, chaos_attended: bool)` composes the ports:

| Port | `live_demo` | `paper` | `sim` |
|---|---|---|---|
| Public stream | 05 public | 05 public | `SimStreams` |
| Private stream | 05 private | 05 private | `SimStreams` |
| REST | `DeltaRest` | `DeltaRest` **built without write methods** | `SimRestAdapter` / `SimHttpServer` |
| Executor | `CommandExecutor` | `PaperExecutor` (every place → reject `paper_mode`) | `CommandExecutor` on sim |
| Clock / Sleeper | Real | Real | `ManualClock` / virtual |
| Journal | SQLite `var/journal.db` | SQLite | SQLite (tmp) |

**Fault injection.** The `FaultyRestPort` and `FaultyStream` decorators from testkit are applied only when **both** `--fault-plan` and `--chaos-attended` are given, and only in `sim` or `live_demo` mode. They are refused when `env=live`.

**CLI:**
- `python -m deltabot run --mode paper|live_demo|sim [--fault-plan x.toml --chaos-attended]`
- `python -m deltabot.runtime.supervise`

**Single-instance lock:** `msvcrt.locking` on `var/bot.lock`. A second instance exits immediately.

**Windows signals.**
- Install handlers with `signal.signal(SIGINT)` and `signal.signal(SIGBREAK)`. Each handler calls `loop.call_soon_threadsafe(sequencer.post, ShutdownRequested)`.
- Do not use `loop.add_signal_handler`; it is not supported on Windows.
- Console close relies on the watchdog.

**Background threads:**
- **Loop-lag watchdog:** if `liveness_ns` is older than 2 s, post a stall `HealthSample`. If it is older than 30 s, call `os._exit(1)`.
- **Skew monitor:** runs every 5 min (every 30 s while skew is over 2 s). It measures skew with an uncached `GET /v2/orders`, which returns 401, using the `request-in-time` header.

**Exit codes:**
- `0` clean;
- `1` restartable crash;
- `2` fatal config (auth, IP whitelist, signature, CDN 403) — **never restarted**.

**Supervisor.** `supervise.py` runs the bot as a child process. On exit 1 it restarts with backoff 5, 10, 20 and 60 s. On exit 0 or exit 2 it does not restart, and on exit 2 it alerts.

**Task Scheduler templates** (`ops/*.xml`) run both at user logon:
- the supervisor;
- the watchdog (`python -m deltabot.safety.watchdog`);
- optionally, the read-only dashboard (`ops/dashboard.xml` → `python -m deltabot.dashboard`). It is independent of the bot and never supervised (see I9).

The plan does not change any system settings. The user imports these templates themselves.

## Startup sequence

Any failure before step 12 leaves entries blocked.

1. **Banner and state.** Take the lock and load config. Print a loud banner: `ENV=DEMO`, URLs, key fingerprint, spec/param/config hashes, git SHA, DMS policy, entry tactic, mode. Open the journal and start a new run id (time floor). Load KillState: `LOCKED` stays `LOCKED`.
2. **Skew.** Measure clock skew. If |skew| > 2 s, entries stay blocked and skew is re-measured every 30 s. The Windows Time service is not assumed (U-Q3).
3. **Products.** `GET /v2/products` gives the instruments. Every traded symbol, and the exerciser symbol, must be `live` and `operational`.
4. **Auth check.** A signed `GET /v2/wallet/balances` proves auth, IP and clock in one call. On `FatalConfig`, exit 2 and alert with the IP the exchange saw, recording it in `var/seen_ips.txt` (U-Q2).
5. **DMS.** If the policy is `armed`/`armed_long`, create it if missing and ack immediately, using the stable id. When the policy is `off`, skip this step; `off` is the S1 default.
6. **Positions and warm-up.** Fetch positions per product (`GET /v2/positions?product_id=`) and the open orders. Then warm up from REST candles: 300 × 1h and 300 × 4h per series, sorted ascending, forming bar dropped.
7. **Naked-position sweep** (13), for every non-zero position:
   - confirm exactly one pending, reduce-only, mark stop of the right size;
   - if there is none, re-place it (journaled level, else 2×ATR);
   - if that fails, flatten.

   Wait up to 15 s for confirmation (A2).
8. **Leverage.** Set 5x where the product is flat. If a position is open and leverage differs, do not change it: block entries on that symbol and alert.

   **Margin mode (ruling C4).**
   - Read `margin_mode` from any open position or order.
   - If the account is flat with no orders, get `user_id` from `GET /v2/users/trading_preferences` (or from any order). Then call `PUT /v2/users/margin_mode {"margin_mode":"isolated","subaccount_user_id":<id>}`:
     - `400 same_margin_mode` means confirmed;
     - success means the account was switched; journal it and alert.
   - Anything else keeps the predicate `margin_mode_isolated` red, so entries stay blocked.
   - Never change the margin mode while positions or orders exist.
9. **Private WS.** Connect, enable heartbeat, `key-auth`, then subscribe to `orders`, `positions`, `v2/user_trades`, `margins` and `product_updates`, one per message. The snapshots replace local state.
10. **Reconcile.** Run a REST reconcile:
    - adopt positions and their stops;
    - cancel resting non-protective orders;
    - restore strategy context from the journal (the adopted stop is a floor, A3);
    - send positions with no context to the orphan policy;
    - check deposits (U-Q1).
11. **Public WS.** Subscribe the v1 channels one per message: `ob_l1`, `mark_price` (explicit `MARK:`), `candlestick_1h` (traded and `MARK:`), `funding_rate`, `spot_price` (`.DEXBTUSD`, `.DEETHUSD`) and `system_status`. Wait for the first data per symbol (10 s alarm).
12. **Open for trading.** Run `strategy.warmup`, write the first heartbeat row and start the watchdog-liveness check. Entries open once every J§5.4 predicate is green and KillState is `NORMAL`.

## Reconnect sequence

1. **Drop.** `ConnectionState(DISCONNECTED)`.
   - Private feed down: entries are blocked on all products.
   - Public feed down: entries are blocked on the affected symbols.
   - Exits and amends continue where data and the write path allow. Stops are never touched.
2. **Reconnect.** Back off 1, 2, 4 … 60 s with jitter, within the connect budget (≤ 120 per 5 min). Re-authenticate and resubscribe one channel per message.
3. **Rebuild.** Snapshots replace local state, then `RequestReconcile("reconnect")` runs.
4. **Recover.** Recovery is automatic once the reconcile is clean and all predicates are green. No human is needed.
5. **After `maintenance_finished`:** reset the sequence trackers, run the sweep again, mark the overlapping bars dirty, and wait until the auction has ended plus 2 clean closed bars.

## Shutdown sequence

Each step has a 10 s timeout. If a step hangs, log it and run the next one.

1. On `ShutdownRequested`, block entries (`shutting_down`).
2. Stop feeding bars to the strategy. Cancel resting non-protective orders. **Keep protective stops.**
3. Flatten only if the operator passed `--flatten`.
4. If the DMS is armed and positions remain, send `ttl: 0` **after** the entries are cancelled.
5. Write the "clean stop" heartbeat marker so the watchdog stands down.
6. Close the sockets, drain the executor (10 s), flush the journal, release the lock, and exit 0.

## Supervision and the watchdog

**In process.** An `asyncio.TaskGroup` runs `sequencer`, `executor`, `ws_public`, `ws_private`, `reconcile_timer`, `skew_monitor` and `metrics/health`. Threads: `journal_writer`, `log_listener`, `loop_lag_watchdog`, and `dms_ack` (only when armed).

**Failure handling:**
- **Adapters restart.** A failure becomes a `ConnectionState` event, entries are gated, and the adapter restarts with backoff.
- **The sequencer does not restart.** An exception in `Engine.handle` blocks entries, is logged, and the process exits 1.

**Out of process:**
- **Supervisor:** restarts on exit 1 only.
- **External watchdog:** see `11_safety`. If the heartbeat row is stale for more than 60 s, there is no clean marker, and the bot is dead or hung, it calls `cancel_all(limit=true, stop=false, reduce_only=false)` and alerts. It never touches stops.
- **The bot watches the watchdog:** it alerts when the watchdog row is stale for more than 120 s. Under 12B this also blocks entries.

## Integration order: slices I1–I8

**Universal replay rule.** Every slice, sim run and demo run must replay to the same command-stream SHA-256:

`python -m deltabot.engine.replay --run <id> --verify`

Slices I1 and I2 replay only the records they have.

**Pass to next.** Do not start a slice until the previous slice's "pass" line is met and its artifact is in `reports/slices/I<n>_<UTC>.json`.

### I1 — Skeleton (01, 03, 04; demo)

**Wiring.** Settings → journal run → `DeltaRest`. Startup steps 1–4 only.

**Tests (`tests/integration/test_i1.py`):**
- `test_banner_fields_env_demo_urls_fingerprint_hashes_no_secret`
- `test_skew_measured_on_uncached_call_and_gates`
- `test_products_traded_symbols_live_operational`
- `test_signed_balances_ok`
- `test_wrong_key_exit_2` (a random 30-char key)
- `test_ctrl_break_exit_0` (`CREATE_NEW_PROCESS_GROUP` + `CTRL_BREAK_EVENT`)
- `test_second_instance_lock_exit`
- `test_non_testnet_url_refused_before_any_socket`
- `test_startup_blocks_entries_if_margin_mode_not_isolated` (ruling C4; sim with a `cross` account, and a demo check that `same_margin_mode` is treated as confirmed)
- `test_startup_switches_to_isolated_only_when_flat_no_orders_and_journals_warning` (sim)
- `test_startup_never_calls_set_margin_mode_with_open_position_or_orders` (sim; it reads the field from the position/order instead). Ruling D4: this test is the **safety guard** for the `ASSUMED` sim row. It must be green at I1 and is re-run in the M7 gate.
- `test_startup_margin_mode_other_error_keeps_predicate_red` (sim)

**Chaos:**
- network unreachable at startup → reads are retried, then exit 1 (not 2);
- CDN 403 HTML → exit 2;
- skew +3 s (sim) → entries stay blocked, and skew is re-measured every 30 s.

**Pass:** 5/5 consecutive demo startups; exit codes correct 3/3 for each code; replayable run record.

### I2 — Market observer (+ 05 public, 06, 15 sequencer with an engine holding only market state)

**Tests:**
- `test_market_events_reach_MarketState_via_sequencer`
- `test_conflation_le_1_per_s_per_channel_symbol_in_journal`
- `test_bar_resolution_end_to_end_sim_candles`
- `test_freshness_flips_when_stream_silenced`
- `test_daily_market_segment_rollover`

**Demo:** a 24 h run with the bar parity probe. RSS is sampled every 60 s: growth ≤ 50 MB, and slope over the last 20 h ≤ 2 MB/h. Loop lag p99 ≤ 50 ms.

**Chaos (sim, 20 seeds each):**
- public drop 1006;
- half-open socket (caught in ≤ 15 s);
- reconnect refused 10×;
- duplicate candle ticks;
- wall clock jump +3 s.

**Replay:** the 24 h journal reproduces the same final bars, the same `BarSkipped` list and the same freshness-transition hash.

**Pass:** all of the above.

### I3 — Account observer (+ 05 private, 07, 08, 09; demo read-only)

**Sim:** a scripted 1-contract round trip on `SimExchange`.

**Demo:** the **operator** makes 3 manual round trips in the demo UI: BTCUSD, ETHUSD, and a partial close of a 2-contract position. The bot itself places nothing.

**Tests:**
- `test_account_state_equals_rest_after_round_trip`
- `test_portfolio_equals_wallet_within_1e_6`
- `test_reconcile_clean_within_2_cycles`
- `test_bot_sent_zero_writes`

**Chaos (sim, 20 seeds):**
- fill frames dropped → adopted in ≤ 2 cycles;
- `se` gap → reconcile;
- duplicate fills → no double count;
- WS before snapshot;
- `maintenance_finished` with an `se` reset → no anomaly;
- an injected deposit → `ExternalCashflow`, with HWM and drawdown unchanged.

**Replay:** AccountState and Portfolio at every reconcile are identical.

**Pass:** 3/3 round trips exact; sim chaos 100%; 0 reconcile false positives in a 24 h idle demo run.

### I4 — Guarded idle (+ 10, 11, 17; sim then demo)

**Sim tests:**
- `test_each_permission_predicate_driven_red_by_a_real_fault_and_recovers` (24/24 after rulings C3 and C4 added `margin_mode_isolated` and `liq_buffer_ok`; each must be seen in `HealthSnapshot` **and** `var/health.json`)
- `test_day_stop_by_injected_marks_and_clears_at_00_utc`
- `test_minus_4_flattening_to_LOCKED`
- `test_LOCKED_survives_kill9_restart`
- `test_unlock_via_cli_journal_command`
- `test_bot_sends_zero_place_orders`

**Watchdog across processes:**
- **Sim** uses `SimHttpServer`: kill the bot, and the watchdog cancels limit orders only.
- **Demo:** a helper places one far post-only limit and one 1-contract position with a stop on the exerciser symbol, then kills the bot. The limit must be cancelled ≤ 90 s after the kill, and the stop must still be `pending`.

**Also:** the kill CLI with the bot stopped (demo). Chaos: kill the watchdog → the bot alerts at 120 s.

**Pass:** 24/24 predicates; 100% of KillState transitions seen end to end; watchdog ≤ 90 s with the stop untouched; 0 orders from the bot.

### I5 — Execution with the exerciser (+ 12, 13, 14 exerciser only; sim, then demo at 1 contract)

**Integration:** scenarios S1–S8 from `13_execution`, driven by the exerciser **through the runtime**. Sim: 20 seeds × 8. Demo: 8 × 3.

**Chaos subset:**
- kill -9 with a position open (sim 20 seeds; demo attended 3×; protected ≤ 15 s after restart);
- WS private drop mid-entry (20 s);
- write timeout after accept (sim; demo via `FaultyRestPort`) → UNKNOWN → resolved by cid, no duplicate.
- `test_i5_liq_proximity_gap_flattens_then_locks` (sim, ruling C3). The sim moves the exerciser's `liquidation_price` and mark so the ratio is < 3: entries are blocked. Then < 1.5: FLATTENING, reduce-only IOC flatten, LOCKED. The stop stays pending until flat [INV-4].

**Replay:** every journal, including runs split by kill -9 (each part replays on its own).

**Pass:** sim 160/160; demo 24/24 end flat with 0 orders; max naked time ≤ 5 s; UNKNOWN ≤ 60 s; fees within budget.

### I6 — Full engine in sim (+ 14 S1, 16)

**Tests:**
- `test_runtime_in_sim_equals_backtest_trade_for_trade`: same entry bar, side, size, exit bar, fill prices and fees, over 3 windows of 3 months each (trending, ranging, and the highest-volatility quarter);
- `test_latency_model_does_not_change_decisions` (0 vs 230/100 ms; any difference must be explained);
- `test_runtime_journal_replays_identically`.

**Chaos:** one reconnect mid-window. The dirty bars are fed to the backtest as flags, and the trade lists must still be identical.

**Pass:** 3/3 windows identical.

### I7 — Chaos suite (M7; everything; sim, plus 2 attended demo scenarios)

The matrix runs **in virtual time** (≤ 30 min wall) with 20 seeds per row.

**Phase coverage.** The seeds spread across six phases:
- flat;
- entry in flight;
- position with its stop confirmed;
- trail amend in flight;
- exit in flight;
- naked window.

Each phase must be hit at least twice (`test_chaos_phase_coverage`).

| # | Scenario | Expected (beyond `assert_safe` SAFE-1…SAFE-8) |
|---|---|---|
| C1 | kill -9 while flat | Restart → sweep → entries resume ≤ 120 s |
| C2 | kill -9 with a position | Stop confirmed or re-placed ≤ 15 s after restart; 0 duplicate entries |
| C3 | Hang 45 s | Stall posted at 2 s; entries blocked; reconcile, then entries resume ≤ 120 s; watchdog does not act |
| C4 | Hang 10 min | `os._exit(1)` at 30 s → supervisor restarts. Under a full suspend, the watchdog acts at > 60 s (limit orders only) and the stop stays pending |
| C5 | Public WS drop (1006 + half-open) | Entries blocked on affected symbols; exits continue; reconnect ≤ 10 s; reconcile |
| C6 | Private WS drop during a fill | Fill learned through reconcile; stop confirmed via REST; no duplicate |
| C7 | 5xx storm, 2 min | Reads back off; writes go UNKNOWN and are resolved afterwards; stops untouched; recovery ≤ 120 s |
| C8 | 429 burst, 30 s | Non-emergency lanes frozen for reset + jitter; **0 non-emergency requests sent during the freeze**; A2 re-place uses EMERGENCY |
| C9 | Sequence gap | Reconcile; no LOCK if the gap is explained |
| C10 | Write timeout on entry, amend, exit or stop | Entry: 4-bar cooling-off. Protective path: A2 |
| C11 | Maintenance + auction | Entries blocked 30 min before; exits only where `trading_status` allows (none in `disrupted_cancel_only`, stops only in `disrupted_post_only`); no market orders in the auction; sweep and sequence reset; 2 clean bars before entries resume |
| C12 | Skew +3 s | `expired_signature` → retried once → `ClockSkew` → entries blocked; recovers when skew clears |
| C13 | Laptop sleep 5 min | Stall detected, reconnect, reconcile. A stop triggered during the sleep is adopted as flat and the orphans are cleaned. The watchdog wakes at the same moment and may see a stale heartbeat; its limit-only cancel must be harmless (`test_c13_resume_race_watchdog_and_bot_harmless`) |
| C14 | 20% duplicate private frames | 0 double-counted fills; portfolio == wallet |
| C15 | Out-of-order frames (500 ms) | Converges to the REST state; no false LOCK |
| C16 | Wall clock −60 s | No negative durations; timers fire exactly once; journal order kept |

**G16 variants:** C1–C4 are also run with `entry_tactic=12B` and with `dms=armed`, 20 seeds each. In total, 320 + 160 runs.

**Attended demo scenarios:**
- **(a)** C2 on the exerciser symbol: protected ≤ 15 s after restart.
- **(b)** Suspend the process 90 s with one resting non-protective test order. The watchdog cancels it ≤ 90 s after the bot became stale, and the stop stays untouched.

**Replay:** 100% of all runs.

**Pass (M7):**
- `assert_safe` 100%;
- transient recovery ≤ 120 s in 100% of transient runs;
- watchdog ≤ 90 s with stops intact;
- why-drill ≤ 5 min;
- the matrix takes ≤ 30 min wall time.

### I8 — Paper on demo (everything, paper executor)

**Tests:**
- `test_paper_executor_answers_every_place_with_paper_mode_reject`
- `test_oms_never_believes_it_holds_a_position_in_paper`
- `test_paper_transport_physically_refuses_writes`
- `test_targetrisk_stream_journaled_with_hashes`

**72 h dry run.** It must show:
- daily reports;
- `acceptance --rung M8` computing every metric;
- a parity backtest over the 72 h that agrees.

**Pass:** dry run clean, **and I9 passed** → **the M8 clock starts.** Frozen hashes go to `reports/M8_start.json`.

### I9 — Dashboard observer (+ 18; sim journals, then demo alongside the bot)

**When.** I9 may run as soon as I5 has passed (so there are real trades to show) and `18_dashboard` has passed its gate. It must pass before the M8 clock starts. It can overlap I6–I8.

**Wiring.** None inside the bot.
- The dashboard is a separate process, `python -m deltabot.dashboard --port 8765`.
- It reads `var/journal.db` through `ReadOnlyStore` (`mode=ro`), plus `var/health.json` and `reports/`.
- The runtime and the supervisor never start it, wait for it, or import it.

**Integration tests (`tests/integration/test_i9.py`):**
- `test_dashboard_shows_i5_trades_with_why_chain`: using an I5 sim journal, every trade appears and its TradeWhy chain is complete.
- `test_dashboard_positions_match_rest_and_account_state`: an open exerciser position and its stop match the bot's `AccountState` exactly.
- `test_dashboard_equity_marks_injected_deposit`: deposit marker present; trading index unchanged by the deposit.
- `test_dashboard_daily_pnl_equals_acceptance_numbers`: matches `monitoring.acceptance` to the cent.
- `test_dashboard_health_matches_health_json`: every predicate and the KillState.
- `test_dashboard_has_no_write_route`: POST, PUT, DELETE and PATCH on every route all return 405, and the journal row count is unchanged.

**Isolation chaos** (D-C1…D-C4; sim, with a real SQLite writer):

| ID | Fault | Pass criterion |
|---|---|---|
| D-C1 | Dashboard killed (kill -9) | The bot's `append_durable` p99 ≤ 50 ms; no bot-side error logged |
| D-C2 | Dashboard suspended (psutil) for 120 s mid-request | The writer is never blocked; the WAL checkpoint completes after resume |
| D-C3 | 10 browser tabs polling every page each second for 10 min | Writer p99 ≤ 50 ms; WAL size bounded |
| D-C4 | Corrupt or partial `var/health.json` | The "source unavailable" panel is shown; no 500; the bot is unaffected |

Named tests (`tests/chaos/test_dashboard_isolation.py`, each with a seeded sim bot writing a real journal):
- `test_dc1_dashboard_kill9_writer_unaffected`
- `test_dc2_dashboard_suspended_120s_writer_unblocked_checkpoint_after_resume`
- `test_dc3_ten_tabs_10min_writer_p99_le_50ms_wal_bounded` (WAL ≤ 2× the no-dashboard baseline)
- `test_dc4_corrupt_health_json_panel_no_500_bot_unaffected`

Further I9 tests (`tests/integration/test_i9.py`):
- `test_i9_replay_hash_identical_with_and_without_dashboard`
- `test_runtime_and_supervisor_never_import_or_spawn_dashboard` (AST plus an audit hook during a sim run)
- `test_dashboard_has_no_write_route` returns **405 with `Allow: GET, HEAD`**. A 501 fails the test (see `18_dashboard`, `parse_request` override).

**Demo.** Run the dashboard for 24 h alongside an I5 or M8-style demo run. The operator confirms visually that positions, stops, fills and PnL match the demo exchange's own web UI at 3 moments, and the screenshots are recorded.

**Replay.** The bot's journal command-stream hash is identical with and without the dashboard running, which shows the dashboard has no influence on the bot.

**Pass:** all of the above → artifact `reports/slices/I9_<UTC>.json`.

### Launching the dashboard

- **Manual:** run `python -m deltabot.dashboard`, then open `http://127.0.0.1:8765`.
- **Optional:** a third Task Scheduler entry, `ops/dashboard.xml`, starts it at logon. The user imports it.
- **Independent:** it is never started or supervised by `supervise.py`.
- **When it is down,** nothing changes for the bot.
- **Emergency stop:** the dashboard only *displays* the kill CLI commands. To stop trading, run `python -m deltabot.safety.kill ...` in a terminal.

## Live-demo protocol

**Opt-in.** Live-demo tests run only with all three: the `live_demo` marker, `--live-demo`, and `DELTABOT_LIVE_DEMO=1`. The session uses the testkit `demo_session` fixture:
- preflight (`env=demo`, URLs on `*.testnet.deltaex.org`, lock free, test products flat with 0 orders);
- budgets: fees ≤ $2 per session, ≤ 80 placements, 1 contract, ≤ 3 contracts per symbol, ≤ 5,000 weight per 5 min, ≤ 30 WS connects, balance floor $150;
- `tst` cid prefix;
- six cleanup layers;
- `test_zz_session_left_clean`.

**Bot runtime demo runs** (I5, I7, M9):
- 1-contract cap;
- exerciser only in attended hours;
- the operator is present for every chaos scenario.

**Wallet reloads (U-Q1):**
- **Who and when.** Reloads are an operator action, done only when the bot is stopped or the S1 symbols are flat, and only when the balance is below $99.
- **Logging.** Each reload is logged in `reports/deposits.csv`.
- **If V9 shows reloads don't appear as wallet transactions,** record each one with `python -m deltabot.safety.kill --record-deposit <USD> --reason ...` before restarting. The bot never reloads.
- **V9 probe (test home).** `tests/live_demo/test_V9_reload_visible_as_wallet_transaction` is attended and runs at the operator's **first** reload. It records the wallet transactions before and after, the transaction type, and the amount, then writes the answer into reference §24 and sets the reconciler's expectation.
  - **Until V9 is answered, the operator-recorded deposit path is mandatory for every reload** (fail-closed). Ruling C2: V9 is captured at the first real reload, and no deliberate probe reload is made.

**IP changes (U-Q2).** An IP change ends a run with exit 2. Whitelist the IP recorded in `var/seen_ips.txt`, then restart by hand.

**Drift.** Run `scripts/exchange_drift.py` before every gate that touches the exchange, and weekly during M8–M10. A non-empty diff blocks the gate.

**Spend ledger.** `reports/demo_spend_ledger.csv`.

## Acceptance runs (rungs)

All rungs are computed by `python -m deltabot.monitoring.acceptance --rung <R>` from the journal and REST history. A RED on parity stops the rung: fix the bug, prove the fix by replay, and restart the window. Any change of spec, params, code or config inside a window restarts its clock (A4), unless a replay proves the trade list is unchanged.

**M8 — Paper on demo.**
- **Entry conditions:**
  - R2 verdict is "pass", or the judge's scope ruling (option ii) applies;
  - A10 is armed from `bootstrap_S1.json`;
  - hashes are frozen;
  - slice **I9 (dashboard)** passed;
  - V9 is **not** required (ruling C2). M8 places no orders, so the balance cannot change. Until V9 is answered, the operator-recorded deposit path is mandatory.
- **Gate (≥ 14 consecutive days):**
  - uptime ≥ 95%;
  - **100% decision parity**;
  - skipped bars ≤ 2%;
  - WS/REST mismatches ≤ 3 per day, every day;
  - 0 unresolved diffs;
  - daily reports 14/14;
  - 0 writes;
  - exits ≤ 1 per day on average, and 0 exit-2 of unknown cause.

**M9 — One contract on demo (Verdict A).**
- **Setup.** 1-contract cap; S1 on BTCUSD/ETHUSD with 12A; exerciser on `SOLUSD` in attended hours (12B allowed there only).
- **Gate (≥ 28 days):**
  - ≥ 30 round trips, of which ≥ 15 are S1;
  - protection coverage 100%, and no naked time > 15 s;
  - 0 duplicates;
  - 0 UNKNOWN orders > 60 s;
  - 0 unresolved diffs;
  - cash ledger == wallet within 1e-6 at 28/28 closes;
  - fee ratio in [0.98, 1.02];
  - median stop slippage ≤ model + 5 bp;
  - 0 LOCKED of unknown cause;
  - frozen window;
  - one **attended armed-DMS session** on the exerciser symbol (`reports/dms_armed_session.json`);
  - the power statement is present in the report.

**M10 — Full risk framework at actual capital (redefined by U-Q1).**
- **Entry conditions:**
  - Verdict A held;
  - the 12B decision is taken from the exerciser data plus V1–V5.
- **Setup.** The cap is lifted to the Sizer output, with a hard ceiling of 20.
- **Gate (≥ 8 weeks):**
  - Verdict A conditions keep holding;
  - live mean R inside the 90% bootstrap interval (labelled "falsification only" until n ≥ 50 S1 trades);
  - live/sim ratio in [0.8, 1.2];
  - A10 not breached.

**Live money is not a rung of this plan.**

## Milestone dashboard

`python -m deltabot.testkit.progress` builds `reports/PROGRESS.md`. Its headline shows: current milestone, planned/written/green test counts, open red flags, demo spend, and days elapsed in the current rung.

Status values:
- **NOT STARTED**
- **RED**: tests written, some failing
- **AMBER**: automated tests green; a demo or duration criterion is pending
- **GREEN**: artifact exists, at a clean SHA

A GREEN reverts to RED if a later commit breaks one of its tests.

| M | Steps | Key numbers | Artifact |
|---|---|---|---|
| R1 / R3 | 00 | Datasets + QA + overlap report; holdout sealed / spec frozen | `00_research/reports/R1.json`, `R3.json` |
| M1 | 01–03 | ≥ 10,000 examples per property; fee exact to 8 dp; kill-during-write 100/100; 0 cid collisions; mutation ≥ 90% on critical modules | `reports/gates/M1_*.json` |
| M2 | 04–05 | 0 `UNEXPECTED` codes; 100% payloads decode; library coverage gate; soak 3/3 ≤ 10 s; quirk matrix ≥ 90% | `M2_*.json` |
| M3 | 06–09 + I1–I3 | 24/24 bars × 4 series; portfolio = wallet ≤ 1e-6; reconciler 250/250, 0 false positives | `M3_*.json` |
| M4 | 10–11 + I4 | Trader tables 100%; transitions 100%; 0 stop-cancelling transitions; V6; DMS fires on stall | `M4_*.json` |
| M5 | 12–13 + I5 | 2,000 stateful runs / 0 violations; demo 24/24; naked ≤ 5 s; V1–V8 recorded; quirk matrix 100%; **R2 verdict delivered** | `M5_*.json` |
| M6 | 14–16 + I6 | Parity 100% bars and sides, ≤ 0.1 bp per trade, ≤ 0.5% total; replay 10/10; I6 3/3 | `M6_*.json` |
| M7 | 17, 18 + I7, I9 | `assert_safe` 100% across 480 runs; recovery ≤ 120 s; watchdog ≤ 90 s; drill ≤ 5 min; I9 dashboard passes (D-C1–D-C4, no write route, writer p99 ≤ 50 ms under dashboard load) | `M7_*.json` |
| M8 | I8 + run | M8 table | `M8_*.json` |
| M9 | run | M9 table: Verdict A | `M9_*.json` |
| M10 | run | M10 table: Verdict B evaluation | `M10_*.json` + final report |

## Final definitions (what the project may claim)

**Verdict A — viable execution bot.** Reached when the M9 gate is green and the M7 chaos suite is green. Every order was valid, idempotent and protected. The bot always knew its state, and its costs matched the model.

**Verdict B — viable trading bot.** Verdict A plus all of the following:
1. **Walk-forward out-of-sample results.** These are computed with taker costs and pessimistic fills, on production history (U-Q4):
   - expectancy > 0 with t ≥ 2.0 on ≥ 100 OOS trades, pooled over BTC and ETH with the same parameters;
   - OOS Sharpe ≥ 0.5, and ≥ 50% of in-sample Sharpe;
   - max drawdown ≤ 20% at 0.75% risk.
2. ≥ 70% of the parameter neighbourhood has positive OOS expectancy.
3. The holdout, opened once, shows expectancy > 0.
4. Live consistency: live mean R inside the backtest's 90% bootstrap interval for the same n, and live/sim ratio in [0.8, 1.2].

Further conditions:
- The research pipeline must be admissible: false-positive rate ≤ 5% and power ≥ 80% (G18).
- The trial count N and the Deflated Sharpe Ratio are reported next to every result.

Demo can **falsify** Verdict B but never prove it.

**If A passes and B fails, the final report must say exactly:**

> "A safe, reconciled, protected execution bot. S1 shows no statistically demonstrated edge. Do not allocate real money."

## What to test (summary)

- **Integration:** `tests/integration/test_i1.py` … `test_i9.py`. I9 is the dashboard slice, with isolation chaos D-C1…D-C4 in `tests/chaos/test_dashboard_isolation.py`.
- **Chaos:** `tests/chaos/test_matrix.py`, parametrised by (scenario, seed), plus:
  - `test_chaos_phase_coverage`
  - `test_fault_plan_refused_in_live`
  - `test_fault_plan_refused_without_chaos_attended`
  - `test_c13_resume_race_watchdog_and_bot_harmless`
  - `test_chaos_matrix_wall_time_le_30min`
- **Oracle.** Every chaos run is checked with `testkit.assert_safe` (SAFE-1…SAFE-8), and every journal is replayed with `--verify`.
- **Live demo:** `tests/live_demo/`, attended scenarios.
- **Markers:** `integration`, `chaos`, `replay`, `live_demo`, `slow`.
- **Commands:** `scripts\test.ps1 -Profile chaos`, and `-Profile live-demo -Step 99`.

## Red flags

- Trading starts before the sweep and the reconcile.
- Any stop is cancelled during shutdown while its position is open.
- The supervisor restarts on exit 2.
- Fault decorators are reachable without both flags.
- A slice is started before the previous slice passed.
- An acceptance number is computed by hand.
- A window is not restarted after a parameter change.
- Demo chaos is run unattended.

## Out of scope

- Live (production) trading.
- Changing Windows system settings: the Windows Time service and Task Scheduler imports are done by the user.
- Hosted CI.
- Multi-strategy or multi-venue support.

## References

- `../brainstorm/07_judge_final_plan.md`: §5 (all), §6
- `../brainstorm/08_tester_strategy.md`: §3, §4, §6
- `../brainstorm/10_judge_addendum.md`: G4, G5, G6, G8, G11, G16, G17, §3
- `../brainstorm/09_user_decisions.md`
- `../DELTA_DEMO_BOT_REFERENCE.md`: §3, §11, §14, §15, §18.5, §18.6, §19, §24.3
