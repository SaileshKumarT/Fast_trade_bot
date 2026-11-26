# Step 11 — Safety: permission, KillState, naked-position rule, kill CLI, DMS, watchdog

**Mission.** Decide whether the bot may trade at all, and protect it from outside the process.

Pure policy lives in `deltabot.safety`:

| Component | Job |
|---|---|
| `PermissionEvaluator` | Per product, from health: may it enter, exit, amend? |
| `KillStateMachine` | `NORMAL / DAY_STOP / FLATTENING / LOCKED`, persisted |
| `NakedPositionRule` (A2) | Re-place the stop at 5 s, flatten at 15 s, then LOCK |
| `UnknownCodePolicy` (D5) | What to do when the exchange returns an error code we do not know |

I/O services live in `deltabot.safety.io`:

| Service | Job |
|---|---|
| Kill CLI | Works with the bot dead; also unlocks and records deposits |
| Dead Man Switch service | Built and tested, but **off** for S1 |
| External watchdog process | Cancels only non-protective limit orders when the bot is dead or hung |

**Where it sits.** The engine (15) consults Permission and KillState on every event. 13 consumes `NakedPositionRule`. 09 and 10 emit `KillTrigger`s. The CLI, DMS and watchdog use `DeltaRestSync` (04) and the journal (03).

## Why this is a separate part

- Per-trade risk (10) says "not this trade". Safety says "not now", "not today", or "not until a human looks". These fail differently and use different state machines (QT-O P9).
- A loss limit is a decision about the day, not about health. So the daily stop is latched in KillState (A1) and cannot clear just because a reconnect made health green again.
- Policy is pure and replayable. The DMS, CLI and watchdog are I/O behind ports, so the policy stays unit-testable.

## Rulings that bind this step

- **D1.** DMS `policy = "off"` for bracket-only strategies (S1) in every phase. The DMS is armed once, in a single attended M9 session on the exerciser symbol, to exercise it. `armed` is mandatory for any strategy that rests orders without an attached bracket.
- **D5.** The unknown-code table below.
- **A1.** `DAY_STOP` latches until 00:00 UTC.
- **A2.** The naked-position action.
- **A11.** The error-code registry.
- **U-Q1.** Deposits are recorded by the operator via the CLI.

## Prerequisites

- 02, 03, 06, 07 and 08 are green.
- 04 is green for the io services.
- **Write `SAFETY_STATES.md` first**, as a machine-readable transition table. The model-based test loads it as the model.

## What to build

### Pure `PermissionEvaluator`

```python
PermissionEvaluator.evaluate(health: HealthSnapshot, status: ProductStatusBook, kill: KillState, now_ns) -> Mapping[str, Permission]
Permission(entries: bool, exits: bool, amends: bool, reasons: tuple[str, ...])
```

**Entries on product P require every predicate below (J§5.4).** Each red predicate is named in `reasons`.

KillState and product status:
- `KillState == NORMAL`
- P is `live` and `operational`
- `system_status ∈ {live, api_fallback, degraded_mode}`
- not within 30 min before scheduled maintenance
- ≥ 2 clean closed bars since the last auction or maintenance

Data freshness and connectivity:
- mark age ≤ 6 s
- `ob_l1` age ≤ 10 s
- both sockets `LIVE`, with heartbeat age ≤ 15 s
- last clean reconcile ≤ 120 s ago
- |skew| ≤ 2 s
- loop lag ≤ 2 s

Order and position state:
- no `UNKNOWN` order on P
- no D5 cooling-off on P
- no orphan position on P
- index divergence ≤ 1%
- leverage verified
- `margin_mode_isolated`: confirmed at startup and by every `margin_mode` field seen (ruling C4)
- `liq_buffer_ok`: for an open position on P, `|mark − liq| / |mark − stop| ≥ 3` (ruling C3). Recovers automatically.

Runtime:
- executor critical backlog < 1,000
- not shutting down

Conditional:
- under 12B only: watchdog heartbeat ≤ 120 s
- when DMS is armed: the last ack had `process_enabled == true`

**Exits** need `trading_status != disrupted_cancel_only` and a working write path. In `disrupted_post_only` (auction) only exchange stops act: no IOC and no market orders.

**Amends** need exits allowed and `KillState != LOCKED`.

**Recovery hysteresis.** After any feed or skew fault, entries come back only after a clean reconcile.

### Pure `KillStateMachine`

- `on_trigger(trigger, now_ns)`, `on_day_rollover(now_ns)`, `on_operator_unlock(reason)`, `on_restart(persisted)`.
- Each transition emits `JournalNote` (persisted via `append_durable`) and `RaiseAlert`.

| From | Trigger | To | Exit |
|---|---|---|---|
| NORMAL | day MTM PnL ≤ −2.5% of 00:00 UTC equity (deposit-neutral) | DAY_STOP | automatic at 00:00 UTC |
| NORMAL, DAY_STOP | day ≤ −4%; `liq_proximity`: `|mark − liq| / |mark − stop| < 1.5` (ruling C3; v1 never adds margin); A2 step 2 | FLATTENING | flat confirmed by REST → LOCKED |
| any | drawdown ≤ −12% from HWM; liquidation or ADL fill (§10.5); reconcile position or wallet mismatch for 2 cycles; D5 repeat; runaway guard; A2 step 3; A10 retirement rule | LOCKED | operator `--unlock --reason` only |

Behaviour per state:
- `DAY_STOP` survives reconnect **and** restart.
- A rollover during `FLATTENING` does not reset it.
- `LOCKED` means protection only: A2 stays active, but there are no strategy actions, no trailing and no entries.
- **No transition ever emits a command that cancels a protective stop while its position is open (INV-4).**

### Pure `NakedPositionRule` (A2)

The clock starts at the WS `positions` create event, not at the REST reply.

| Time | Condition | Action |
|---|---|---|
| < 5 s | stop confirmed `pending` | none |
| 5 s | no confirmed stop | re-place: mark-triggered, reduce-only, at the journaled stop level, else 2×ATR(14,1h) from mark. Uses lane `EMERGENCY` |
| 15 s | still unconfirmed | flatten with reduce-only IOC limit at mark −1% (sell) or +1% (buy), up to 3 attempts 2 s apart |
| after the attempts | position still open | `LOCKED` + alert |

If the product is `disrupted_cancel_only`, it can neither flatten nor place a stop. Alert every 60 s and LOCK.

### Pure `UnknownCodePolicy` (D5)

| Where the unknown code appears | Action |
|---|---|
| read (GET) | Transient: retry 0.5/1/2/4 s; log; add to registry; no block |
| entry write | `UNKNOWN` → resolve by cid; block entries on P for **4 closed 1h bars**; alert; clear only if the cid is resolved **and** the next reconcile is clean |
| cancel of a non-protective order | Resolve by cid lookup and reconcile; if still unresolved after 60 s, treat as an entry write |
| protective path (stop place/amend, exit, flatten) | Apply A2 immediately |
| same code twice in 24 h, or any 3 unknown codes in 24 h (sliding) | LOCKED; the operator classifies the code into `config/error_codes.toml` (A11) |

### io: `kill_cli`

`python -m deltabot.safety.kill [--product SYM] [--flatten] [--unlock --reason TEXT] [--record-deposit USD --reason TEXT]`

| Mode | Behaviour |
|---|---|
| Default | `DELETE /v2/orders/all` with `cancel_limit_orders:true, cancel_stop_orders:false, cancel_reduce_only_orders:false` per product. This cancels non-protective orders only |
| `--flatten` | Reduce-only close, confirm flat via `/v2/positions`, then `cancel_all` including stops (§8.6, §24.5 orphan stops) |
| `--unlock` | Writes `OperatorCommand(unlock)` to the journal; the running bot reads it |
| `--record-deposit` | Writes `OperatorCommand(ExternalCashflow)` (U-Q1) |

It works with the bot **not running**: it uses the sync client and does not take the lock. It refuses `env=live`.

### io: `dms`

`DmsService(policy, rest_sync, liveness: Callable[[], int], sleeper)` runs on a **separate thread**.

| Policy | Behaviour |
|---|---|
| `off` | Never creates the switch |
| `armed` | Create with a stable `heartbeat_id` and `default_ttl` (**required**, §14), `impact: "products"`, `config:[{"action":"cancel_orders","unhealthy_count":1}]`. Ack every **10 s** with ttl **30 s** |
| `armed_long` | Ack every 30 s with ttl 180 s |

- It acks **only** if the core liveness timestamp is less than 5 s old. A stalled core therefore deliberately stops the acks.
- Every ack must have `process_enabled == true`. Otherwise it emits a health sample that blocks entries.
- On clean shutdown with positions left open, it sends `ttl: 0` **after** the entries have been cancelled.
- Never call the engine from the DMS thread.
- **The exchange DMS cancels pending stops too** (§14, tested). That is why it is off for S1.

### io: `watchdog`

A separate process: `python -m deltabot.safety.watchdog`, started by Task Scheduler.

- Every 10 s it reads the bot heartbeat row from the journal DB.
- **Acts when all of these hold:**
  - the row is older than 60 s;
  - there is no "clean stop" marker;
  - the bot PID is gone **or** its liveness is stale.
- **Action:** for each configured product, call `cancel_all(limit=true, stop=false, reduce_only=false)`, then alert.
- It writes its own heartbeat row.
- **It never touches stops.** S1 has no take-profit limit legs, so no protective order is a plain limit order.
- The bot alerts if the watchdog row is stale for more than 120 s. Under 12B, a stale watchdog row also blocks entries.

### `SAFETY_STATES.md`

The machine-readable transition tables above, used as the test model.

## How to build

- **Pure code:** state machines are plain classes with no clocks; time comes in as `now_ns`.
- **DMS:** `threading`, with the sync httpx client from 04.
- **Watchdog:** a separate process using the 03 heartbeat API.
- **Reference sections:**
  - §8.6 (cancel-all filters)
  - §10.5 (liquidation, ADL)
  - §14 (DMS: `default_ttl` required, `process_enabled` check, ttl in ms, ack HTTP 200 lie, cancels stops)
  - §15 (maintenance/auction)
  - §18.4 (fail safe)
  - §19
  - §24.5 (limit-only cancel-all spared 4 pending stops)
- **Pitfalls:**
  - DAY_STOP must not clear on restart.
  - The DMS must never be tested with real sleeps.
  - The watchdog must be tested as a real separate process.
  - V6: confirm on demo that a resting **reduce-only limit** also survives a limit-only cancel-all.
  - V8: re-creating an existing `heartbeat_id`.

## Interfaces exposed to later steps

- The pure policies: `PermissionEvaluator`, `Permission`, `KillStateMachine`, `KillState`, `NakedPositionRule`, `UnknownCodePolicy`.
- `HealthSnapshot` field list (shared with 15).
- The CLIs: `deltabot.safety.kill` and `deltabot.safety.watchdog`.
- `DmsService`.

## What to test

**Write first [pre]:**
- `test_kill_state_machine_matches_model`
- `test_each_predicate_alone_blocks_entries`
- `test_no_transition_cancels_protective_stop`
- the NakedPositionRule timeline

### `test_permission.py`

- `test_each_predicate_alone_blocks_entries` (parametrised over all 24 predicates; exactly one red; its name must appear in `reasons`)
- `test_margin_mode_predicate_red_on_non_isolated_field` (ruling C4)
- `test_liq_buffer_lt_3_blocks_entries_recovers_at_3` (ruling C3)
- `test_liq_buffer_ok_green_when_flat`
- `test_liq_buffer_missing_liquidation_price_is_red` (fail-closed: no `liquidation_price` from WS `positions` or REST `/v2/positions/margined` → red, never assumed safe)
- `test_liq_ratio_prefers_ws_positions_falls_back_to_rest_margined`
- `test_margin_mode_predicate_red_until_confirmed_at_startup` (ruling C4: unknown counts as red)
- `test_all_green_allows_entries`
- `test_exits_allowed_while_entries_blocked`
- `test_disrupted_cancel_only_blocks_exits`
- `test_disrupted_post_only_allows_only_stops`
- `test_recovery_requires_clean_reconcile_after_fault`
- property `test_evaluate_deterministic`

### `test_kill_state.py`

`RuleBasedStateMachine` `test_kill_state_machine_matches_model`, with rules for every trigger, `day_rollover`, `operator_unlock` and `restart`. Example tests:
- Loss limits:
  - `test_day_stop_at_minus_2_5_not_minus_2_4999`
  - `test_day_stop_clears_only_at_00_utc`
  - `test_day_stop_survives_reconnect_and_restart`
  - `test_minus_4_flattening_then_LOCKED_on_flat`
  - `test_dd_12_LOCKED`
  - `test_rollover_during_FLATTENING_no_reset`
- Lock and protection:
  - `test_liquidation_or_adl_fill_LOCKED`
  - `test_liq_proximity_lt_1_5_flattening_then_LOCKED` (ruling C3)
  - `test_liq_proximity_at_exactly_1_5_not_triggered`
  - `test_liq_proximity_flatten_reduce_only_ioc_mark_1pct_3_attempts` (A2-style)
  - `test_liq_proximity_flatten_keeps_stop_until_flat` [INV-4]
  - `test_LOCKED_leaves_only_by_unlock` [INV-13]
  - `test_no_transition_cancels_protective_stop` [INV-4]

A custom collector requires 100% coverage of (from, trigger) rows, and that every illegal pair is a no-op.

### `test_naked_rule.py`

- Detection:
  - `test_clock_starts_at_ws_positions_create`
  - `test_confirmed_at_4_9s_no_action`
- Re-place at 5 s:
  - `test_replace_at_5s_journal_level`
  - `test_replace_at_5s_2atr_without_journal_level`
- Flatten from 15 s:
  - `test_flatten_at_15s_sell_ioc_mark_minus_1pct`
  - `test_flatten_buy_plus_1pct`
  - `test_3_attempts_2s_apart_then_LOCKED`
- Cancel-only markets:
  - `test_cancel_only_alerts_every_60s_and_locks`
- Timing:
  - property `test_actions_at_exact_offsets` [INV-1]

### `test_unknown_code_policy.py`

One test per row of the table, plus:
- `test_same_code_twice_24h_LOCKED`
- `test_any_3_codes_24h_LOCKED`
- `test_window_slides_at_24h_plus_1s`
- `test_cooling_off_4_closed_bars`
- `test_cooling_off_clears_only_if_resolved_and_clean_reconcile`

### `test_kill_cli.py`

- `test_default_body_cancel_limit_only` (asserts `cancel_stop_orders` and `cancel_reduce_only_orders` are false)
- `test_flatten_reduce_only_close_then_cancel_all`
- `test_unlock_writes_OperatorCommand`
- `test_kill_cli_record_deposit_writes_operator_command`
- `test_runs_without_bot`
- `test_refuses_live_env`

### `test_dms.py` (virtual time)

- `test_off_never_creates`
- `test_armed_10s_ttl_30s`
- `test_armed_long_30s_ttl_180s`
- `test_no_ack_when_liveness_older_5s`
- `test_process_enabled_false_blocks_entries`
- `test_ttl0_after_entries_cancelled_on_shutdown`
- `test_dms_thread_never_calls_engine`

### `test_watchdog.py` (subprocess)

- When to act:
  - `test_stale_60s_no_marker_pid_gone_cancels_limit_only`
  - `test_clean_marker_stands_down`
  - `test_bot_alive_no_action`
- Never touches stops:
  - `test_bodies_never_cancel_stops` (every code path; capture every body)
- Watchdog's own liveness:
  - `test_writes_own_heartbeat`
  - `test_bot_alerts_watchdog_stale_120s`
  - `test_12B_stale_watchdog_blocks_entries`

### `live_demo/test_safety_live.py`

- `test_V6_limit_only_cancel_all_spares_stop_and_reduce_only_limit`
- `test_dms_create_ack_process_enabled_true`
- `test_dms_fires_after_stall_throwaway_order`
- `test_kill_cli_with_bot_stopped`
- `test_V8_recreate_existing_heartbeat_id`

## Definition of done / exit gate

- 100% transition coverage.
- 0 stop-cancelling commands over 10,000 machine runs.
- Mutation score ≥ 90% on `KillStateMachine`, `PermissionEvaluator`, `NakedPositionRule` and `UnknownCodePolicy`.
- io coverage ≥ 85%.
- Demo checks pass. V6 and V8 are recorded in reference §24.
- Gate artifact: `reports/gates/11_<UTC>.json`.

## Red flags

- Predicates tested only all-red or all-green.
- DAY_STOP clears on restart.
- The watchdog is only tested in-process.
- The DMS is tested with real sleeps.
- Any default CLI path sends `cancel_stop_orders: true` while a position is open.

## Out of scope

- Sizing (10).
- Executing orders (13). The rules here emit commands, and 13 runs them.
- Health aggregation (15 builds `HealthSnapshot`).

## References

- `../brainstorm/07_judge_final_plan.md`: §3.1 (D1), §3.5 (D5), §3.6 (A1, A2, A10, A11), §4 "11_safety", §5.4, §5.5
- `../brainstorm/08_tester_strategy.md`: §2.12
- `../brainstorm/10_judge_addendum.md`: §3.1
- `../brainstorm/06_quant_trader_signoff.md`: A1, A2, D1, D5
- `../DELTA_DEMO_BOT_REFERENCE.md`: §8.6, §10.5, §14, §15, §18.4, §19, §24.5
