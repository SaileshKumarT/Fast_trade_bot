# Step 15 — Engine: the deterministic core and the sequencer

**Mission.** Be the **single owner of ordering**. Two parts:
- `Engine.handle(ev) -> list[Command]` is the only entry point into the trading core. It is synchronous and pure. The same object runs live, paper, replay and backtest.
- `io.sequencer.Sequencer` is the one asyncio task that feeds the engine. It:
  - prioritises and conflates inputs;
  - journals every event **before** handling it;
  - hands the resulting commands to the executor;
  - stamps liveness.

**Where it sits.** The engine composes 06, 07, 08, 09 (policy), 10, 11, 13 and 14. The sequencer sits between the adapters (05, executor results, timers, operator commands) and the engine. The runtime (99) wires it.

## Why this is a separate part

- **Ordering needs one owner** (SD-R c4). Without one, these questions are unanswerable races:
  - a fill and a bar close arriving in the same millisecond;
  - the strategy reading account state while a fill is half-applied;
  - a reconcile correction landing mid-decision.

  With a single sequencer, every run is a replayable event sequence (INV-11). That is also what makes 100% paper parity achievable.
- **Rejected alternative:** a pub/sub bus with many listeners, because its ordering is nondeterministic.
- **Judge change 3.** The sequencer lives here, not in 99, so its priority, conflation and journaling rules get their own tests.

## Prerequisites

- 02, 03, 06–11, 13 and 14 green. 12 green (for fuzz streams).
- testkit `event_streams(seed, hostile)` (G19) available.

## What to build

### Pure: `Engine`

**Constructor and entry point**
- Constructor: `Engine(cfg, instruments, market, bar_resolver, account, portfolio, reconcile_policy, sizer, risk, permission, kill, naked_rule, oms, strategies)`.
- Entry point: `handle(ev: Event) -> list[Command]`.

**Clock and side effects**
- No clock reads: time comes **only from events** (`recv_ns`, `Tick.now_ns`).
- No I/O.

**Fixed order of work for every event (J§5.1):**
1. **Update state.** Apply the event to `MarketState`, `ProductStatusBook`, `BarAssembler`/`ClosedBarResolver`, `AccountState` and `Portfolio`. Reconcile results go through `ReconcilePolicy`.
2. **Health.** `HealthAggregator` builds a `HealthSnapshot` from:
   - connection states and heartbeat ages;
   - freshness, skew and loop lag;
   - reconcile age;
   - UNKNOWN orders and cooling-offs;
   - DMS and watchdog status;
   - executor backlog;
   - leverage verification.
3. **Kill.** `KillStateMachine` processes triggers produced in steps 1–2: loss limits from `Portfolio`, mismatches, liquidation/ADL fills, runaway, A10. Then `PermissionEvaluator` computes per-product permissions.
4. **Protection first.** `StopManager` and `NakedPositionRule` run on every account event and every `Tick`, **regardless of permission or KillState**. The only exception is `disrupted_cancel_only`.
5. **Strategy.** Called only on a final `BarClosed` or a position event, and only if KillState ∉ {LOCKED, FLATTENING}. It returns `TargetRisk[]`. The decision is journaled as a `JournalNote` with:
   - indicator values;
   - spec, param, code and config hashes (A4);
   - the strategy context snapshot.
6. **Sizer:** `SizedPlan | Skip`. Every skip is journaled with its reason.
7. **RiskChecks:** `Approved | Rejected`, journaled.
8. **Permission gate.**
   - Entries need `perm.entries and KillState == NORMAL`.
   - Exits need `perm.exits` (allowed in DAY_STOP and FLATTENING).
   - Trailing amends need `perm.amends` and KillState ≠ LOCKED.
9. **OMS:** produces `Command[]`.
10. Return the commands.

**Determinism rules (G10)**
- Never iterate a `set` without `sorted()`.
- Serialise commands only via `canonical_json`.

### Equity points for the dashboard (`brainstorm/12_judge_rulings_dashboard.md`)

`Engine` emits `JournalNote(kind="equity_point", payload={ts_us, equity, cash_ledger, deposits_cum, trading_index, day_pnl_mtm})`:
- on the first `Tick` of every 60 s window;
- after every fill;
- after every `ExternalCashflow`.

The payload values are read from `Portfolio`. Test: `test_equity_point_every_60s_and_on_fill_and_deposit`.

### Pure: `HealthAggregator`

Produces the predicate list used by `11_safety`.

### io: `Sequencer(engine, journal, executor, clock, sleeper)`

**API**
- `async run()`
- `post(ev)` — thread-safe; foreign threads call it through `loop.call_soon_threadsafe`.

**Inputs, in priority order**
1. `control` FIFO: `ShutdownRequested`, `OperatorCommand`.
2. `critical` FIFO: private account events, executor results, fetched bars, `ConnectionState`, `SequenceGap`, `ReconcileResult`, `HealthSample`, `BarRolled`, `system_status`, `product_updates`. The last three are **never conflated**.
3. `timer`: a 1 Hz `Tick`, coalesced so at most one is pending.
4. `market` conflation slots, keyed by `(channel, symbol)`. Each slot holds only the latest event, and slots are journaled at ≤ 1/s per key.

**Drain rule**
- Always take from the highest non-empty priority.
- Market slots drain when priorities 1–3 are empty, and at least once per second regardless (anti-starvation).

**Journaling**
- Every event: `journal.append(event)` **before** `engine.handle`.
- Commands are journaled after `handle`.
- cid durability is the executor's job (13).

**Backpressure, liveness and failure**
- If `critical` has more than 1,000 pending items: raise a `HealthSample(backlog)`, which blocks entries, and alert.
- Stamp `liveness_ns` after every handle. The loop-lag thread, the DMS thread and the heartbeat row (every 5 s) read it.
- If `engine.handle` raises: block entries, log, and exit with code 1 ("let it crash"). The sequencer is never restarted in place.

### io: `replay`

- Call: `replay(journal, run_id, *, verify: bool) -> ReplayResult`.
- It re-feeds the journaled events to a fresh Engine built from the journaled config and instruments.
- It compares the SHA-256 of the canonical command stream.
- It refuses to run if the config hash does not match.
- CLI: `python -m deltabot.engine.replay --run <id> --verify`.

## How to build

- **Engine:** pure Python.
- **Sequencer:** asyncio, with `Sleeper` for waits.
- **Reference sections:**
  - §18.2 and §18.4 (single writer, pure strategy, exchange is truth)
  - §18.6 (block entries while a feed is down)
  - §24.4 (message rates: `ob_l1` about 10/s per symbol, `spot_price` about 4/s, `mark_price` every 2 s)
- **Pitfalls:**
  - Golden journals must be recorded, never regenerated to make a test pass.
  - The engine must never read `Clock`.

## Interfaces exposed to later steps

- `Engine.handle`
- `Sequencer.run` and `Sequencer.post`
- `HealthAggregator`
- `replay` (CLI and API)
- `liveness_ns`

Steps 16, 17 and 99 use these.

## What to test

**Write first:** the handle-order spy test, the replay harness, and the sequencer priority tests.

### `test_engine_order.py`

Call order:
- `test_fixed_order_state_health_kill_protect_strategy_sizer_risk_permission_oms` (a spy records the order)

KillState and permission gating:
- `test_protection_runs_in_LOCKED_and_FLATTENING`
- `test_strategy_not_called_in_LOCKED_FLATTENING`
- `test_entry_needs_perm_and_NORMAL`
- `test_exits_allowed_in_DAY_STOP`
- `test_no_trailing_in_LOCKED`

Journaling of decisions:
- `test_skip_and_reject_journaled_with_reason`
- `test_decision_note_has_indicators_spec_param_code_hashes`

### `test_engine_property.py`

- `test_no_entry_command_unless_NORMAL_and_entries_permitted` [INV-7], over `event_streams()`
- `test_engine_no_exception_1h_fuzz`: every `Event` type, 1 h of sim time, 10 seeds in gate, valid **and** hostile streams

### `test_sequencer.py`

Priority and starvation:
- `test_priority_control_critical_timer_market`
- `test_account_event_never_behind_market_by_more_than_one_handle` [INV-12]
- `test_market_anti_starvation_1s`
- `test_timer_coalesced`

Conflation:
- `test_conflation_keeps_latest_per_channel_symbol`
- property `test_conflation_never_drops_account_or_execution_event` [INV-12]
- `test_BarRolled_and_status_not_conflated`

Journaling:
- `test_journal_before_handle`
- `test_commands_journaled_after_handle`

Backpressure, threads, failure and liveness:
- `test_backpressure_1000_blocks_entries_and_alerts`
- `test_post_threadsafe_from_foreign_thread`
- `test_handle_exception_blocks_entries_exits_1`
- `test_liveness_stamped_each_iteration`

### `test_equity_points.py` (dashboard support)

- `test_equity_point_every_60s_and_on_fill_and_deposit`
- `test_equity_point_timing_from_event_time_not_wall_clock` (it is emitted from `Tick.now_ns`, so replay stays byte-identical)
- `test_equity_point_payload_equals_portfolio_values`
- `test_raise_alert_command_carries_key_for_projection`

### `test_replay.py`

- `test_golden_replay_byte_identical_10_journals` [INV-11]
- `test_replay_hashseed_independent` (subprocess with `PYTHONHASHSEED=0` and `=12345`)
- `test_replay_refuses_mismatched_config_hash`
- `test_journal_completeness`: every input that reaches `handle`, and every source of nondeterminism (clock values, config, instruments), is journaled
- `test_command_canonical_serialisation`

### Markers

`unit`, `property`, `component`, `replay`.

## Definition of done / exit gate

- **Replay.** 10/10 golden journals are byte-identical. They include at least one each with a reconnect, an UNKNOWN, a DAY_STOP and a maintenance window, recorded from sim or demo.
- **Fuzz.** 0 exceptions.
- **Performance:**
  - `handle` p99 ≤ 1 ms for a market event;
  - `handle` p99 ≤ 10 ms for a bar-close decision;
  - the sequencer sustains ≥ 2,000 events/s.
- **Mutation.** ≥ 80% on the composition in `Engine.handle`.
- **Artifact.** `reports/gates/15_<UTC>.json`.

## Red flags

- The replay compares a "close enough" stream.
- Golden journals are regenerated when a test fails.
- The engine reads `Clock`.
- Account events are conflated.
- Any `await` inside `Engine.handle`.

## Out of scope

- Wiring adapters and the process lifecycle (99).
- Backtest harness (16).
- Report generation (17).

## References

- `../brainstorm/07_judge_final_plan.md` §2.4 (change 3), §4 "15_engine", §5.1, §5.2, §5.4
- `../brainstorm/08_tester_strategy.md` §2.16
- `../brainstorm/10_judge_addendum.md` G10, G19
- `../brainstorm/04_software_dev_rebuttal.md` c4
- `../DELTA_DEMO_BOT_REFERENCE.md` §18, §24.4
