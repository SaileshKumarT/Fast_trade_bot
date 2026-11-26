# Step 13 — Execution: the OMS (order lifecycle, protection, tactics, unknown outcomes)

**Mission.** Turn approved, sized plans into exchange orders. Keep **every position protected** by exactly one exchange-side stop that is pending, reduce-only and triggered on mark price. Make the third outcome of every write — "I don't know" — boring.

This step owns:
- the order state machine;
- cid write-ahead (the cid is made durable before the send);
- the entry tactic (12A by default, 12B behind a flag) and the exit tactic;
- the StopManager (protection invariant, tighten-only trailing, A2);
- orphan-stop cleanup;
- resolution of unknown outcomes by cid;
- the startup naked-position sweep;
- the async `CommandExecutor`.

**Where it sits in the bot.** The pure `deltabot.execution` is called by the engine (15) after risk and permission. `deltabot.execution.io.executor` runs the commands through `RestPort` and the journal, and posts the outcomes back as events. It is **the only component that sends orders** (single writer, §18.4.3).

## Why this is a separate part

- **It is the most bug-prone component in any trading system** (SD-O Part 09). It deserves its own exhaustive state-transition and stateful tests.
- **"Execute ≠ book-keep"** (QT-R c). The OMS knows its orders; it does not tell us whether we made money. That is step 08.
- **Its test double is the single simulator, `12_sim`** (judge change 1).

## Prerequisites

- 02, 03, 07, 10, 11 and 12 are green; 04 is green for the executor.
- The OMS semantics are already fixed by the plan (ruling D4), so this step does **not** wait for `S1_SPEC.md`:
  - bracket stop-loss only, no take-profit;
  - mark triggers;
  - trail by amend on bar close only, tighten-only;
  - no pyramiding;
  - IOC-at-cap entries;
  - reduce-only exits.

## What to build

### `OrderManager` (pure)

Entry points:
- `on_plan(plan: SizedPlan, perm: Permission, now_ns) -> list[Command]`
- `on_event(ev, now_ns) -> list[Command]`
- `on_tick(now_ns) -> list[Command]`

Order states and transitions:

```
PENDING_NEW → SENT → OPEN / PARTIAL / PENDING_TRIGGER → FILLED | CANCELLED | REJECTED
UNKNOWN (from any SENT, PENDING_AMEND or PENDING_CANCEL)
```

Rules:
- An illegal (state, event) pair is an anomaly. It is never a crash.
- A cid is allocated from `CidGenerator` per order and travels in `PlaceOrder`.
- Orders are keyed by **cid**. A WS event that arrives **before** the REST ack is matched by cid (§24.5).
- A late ack never regresses an order from `FILLED`.
- `open_order_not_found` on a cancel or amend → `ResolveByCid`, then treat it as done (§8.5).
- Batch endpoints are never used.

### `EntryTactic`

**`IocAtCap` (12A, the default for S1 in M8–M9)**
- Payload: IOC limit at `entry_price_cap`, plus `bracket_stop_loss_price` and `bracket_stop_trigger_method: "mark_price"`. No take-profit.
- A miss (HTTP 200, `cancelled`, `order_size_not_available_in_orderbook`) means no position. It is journaled.
- A partial fill is kept. The remainder is **never chased**.

**Fallback if V3 says IOC + bracket is rejected:** config `entry_variant = "gtc_cap_cancel_3s"`. Send a GTC limit at the cap with the bracket attached, then cancel any remainder after 3 s.

**`PostOnlyChase` (12B, behind the flag `entry_tactic="post_only_chase"`, off by default)**
- Post-only at the best bid (or best ask for sells).
- At most 2 reprices by amend, within at most 1 bar.
- Then an IOC at the cap for `target − filled`. The filled amount is computed **from fills**, never from the order size.
- Must handle both V2 branches (a post-only amend that would cross).
- During M9, only the exerciser uses it.

### `ExitTactic`

1. Reduce-only IOC limit at the reference price ∓ 0.5%.
2. If not fully filled, up to 2 more attempts at ∓ 1%.
3. Then reduce-only market.

The remaining size is always computed from the **position**, never from the order. Exits are always `reduce_only`.

### `StopManager` (owns INV-1, INV-2, INV-3)

**Invariant:** exactly one pending, reduce-only, `mark_price`-triggered stop with `size == |position|`.
- Size is enforced from the position feed, whatever the bracket-leg behaviour (G3). It is resized on partial fills.
- **Extra stops:** keep the tightest, cancel the loosest. The cancel is allowed only if the tightest is confirmed pending.

**Trailing**
- Only on bar close, from S1's new `stop_price`.
- Every amend passes `domain.validate_stop_amend` (A3, tighten-only). A loosening attempt is rejected and journaled as `InvariantViolation`.
- Amend with `PUT /v2/orders {id, product_id, size, stop_price}`. This works for stop legs; `PUT /v2/orders/bracket` on a leg fails (§24.5).

**Naked-position rule (A2):** use `safety.NakedPositionRule` with these timings:
- re-place the stop at 5 s, using lane EMERGENCY;
- flatten at 15 s;
- then LOCK.

**Other cases**
- An amend that returns `open_order_not_found` → resolve, then apply the naked rule.
- A stop that triggers and leaves the position flat is handed to `OrphanCleaner`.
- In `disrupted_post_only`, stops are still managed.

### `OrphanCleaner`

- Waits until REST `/v2/positions` confirms flat (authoritative, §10.6). A WS event is not enough.
- Then cancels the bot's own stops and reduce-only orders on that product. Separately placed stops stay pending after a close (§24.5).
- Never cancels while REST shows a position.

### `UnknownResolver`

**Resolution path:** `UNKNOWN` → `ResolveByCid` (`GET /v2/orders/client_order_id/{cid}`; HTTP 400 `order_not_found` means not found) → order history → wait for WS.

| Lookup result | Action |
|---|---|
| Found open or filled | Adopt it |
| Not found after history and the WS window | Treat as unplaced |

**Rules**
- **No new order for that intent while it is UNKNOWN** (INV-5).
- A resend uses a **new** cid (§8.8). A cid is never reused.
- Unresolved after 60 s → escalate per D5.

### `NakedPositionSweep`

Startup routine. For each non-zero position:
- The correct stop exists → confirm it.
- The stop has the wrong size → resize it.
- The stop is missing → place one at the journaled level, else at 2×ATR.
- Placing fails → flatten.

### `io.executor.CommandExecutor`

`CommandExecutor(rest: RestPort, journal: JournalPort, post: Callable[[Event], None], sleeper)`

**Ordering and concurrency**
- FIFO per product: commands for one product run in issue order. Different products run concurrently.

**Durability**
- **`PlaceOrder` awaits `journal.append_durable(cid record)` BEFORE the HTTP send** (INV-6).
- If the journal raises, nothing is sent.

**Outcomes**
- Every outcome is posted back as an event.
- A task cancelled mid-request posts `OrderUnknown`.
- In paper mode it is replaced by `PaperExecutor`:
  - every `PlaceOrder` gets the synthetic reject `paper_mode`;
  - the paper transport is built **without** write methods.

### [VERIFY] items — answer on demo before M5 exits

Run each probe 3×, capture the raw payloads, write the answer into `../DELTA_DEMO_BOT_REFERENCE.md` §24 with the date and payload ids, and set the matching `12_sim` flag to the observed branch.

| Item | Question | Probe | Branch handling |
|---|---|---|---|
| **V1** | Bracket leg size after a partial fill | Least-liquid live perpetual; IOC/GTC at ask with size `a+1` (≤ 3) | StopManager enforces size regardless. If not provokable in 2 sessions: `UNVERIFIED`, accepted only if `OmsMachine` is green in all 3 leg modes |
| **V2** | Post-only amend that would cross | Post-only buy 1 tick below best bid; amend the price to best ask + 1 tick | (a) rejected and the order is kept; (b) the order is cancelled. 12B handles both |
| **V3** | IOC + `bracket_*` accepted? | Flat account; IOC buy at ask + 0.1% with bracket SL 3% below (mark trigger) | (a) use `IocAtCap`; (b) use the `gtc_cap_cancel_3s` variant |
| **V4** | Amend the price of a bracketed entry: are the bracket fields kept? | Resting GTC buy 5% below mark with bracket; amend the price by +1%; `GET /v2/orders/{id}` | If they are dropped, never amend bracketed entries; cancel and re-place with a new cid instead |
| **V5** | Is the SL leg its own order, visible on WS `orders`, amendable via `PUT /v2/orders`? | Bracketed IOC entry fills; watch WS `orders` for the leg id; `PUT /v2/orders {id, product_id, size, stop_price}` tightening by 0.5% | Not visible on WS: confirm via REST within 5 s. Not amendable: **place-new-first, then cancel-old**. This is a protocol change and must go back to the judge |
| **V6** | (owned by 11) | Position + pending stop + resting reduce-only limit + plain far limit → limit-only cancel-all | Recorded |
| **V7** (capture) | Full WS `orders` sequence when a mark-triggered stop triggers and fills | Recorded during scenario 4 | Capture only; it becomes a `sequences/` payload and a 05/07 test fixture |

## How to build

- **Design:**
  - pure state machines, plus an async executor;
  - hypothesis `RuleBasedStateMachine` against `12_sim`;
  - virtual time.
- **Reference sections:**
  - §8.1–§8.8: order fields, recipes, edit, cancel, the unknown-outcome problem
  - §9: states, partial fills
  - §10.5–§10.6: mark-price stops; `/v2/positions` is authoritative
  - §12: error classes and actions
  - §17: server-side stops and brackets
  - §19: Orders checklist
  - §24.5: brackets, legs, orphans, IOC HTTP 200, WS before REST, `id` field
- **Pitfalls:**
  - computing remainders from the order size instead of from fills;
  - a cancel racing a fill;
  - an entry that carries a bracket while a position exists (`bracket_order_position_exists`).

## Interfaces exposed to later steps

`OrderManager`, `EntryTactic` (`IocAtCap`, `PostOnlyChase`), `ExitTactic`, `StopManager`, `OrphanCleaner`, `UnknownResolver`, `NakedPositionSweep`, `io.CommandExecutor` and `io.PaperExecutor`.

## What to test

**Order of work (TDD):**
1. the transition table
2. StopManager invariants
3. UnknownResolver
4. executor ordering
5. `OmsMachine` — written early, kept red, made green last

**[pre]:** `test_transition_table`, `test_durable_before_send`, `test_no_new_order_for_intent_while_unknown`, `test_exactly_one_stop_after_entry`, `OmsMachine`.

### `test_order_state.py`

- Transition table and races:
  - `test_transition_table`
  - `test_ws_event_before_ack_matched_by_cid`
  - `test_late_ack_does_not_regress_FILLED`
  - `test_partial_then_filled`
- Unknown and already-done outcomes:
  - `test_open_order_not_found_on_cancel_resolves_then_done`
  - `test_timeout_marks_UNKNOWN`

### `test_entry_tactic.py`

- 12A (`IocAtCap`):
  - `test_ioc_at_cap_payload_bracket_sl_mark_no_tp`
  - `test_ioc_miss_no_position_journaled`
  - `test_ioc_partial_kept_remainder_never_chased`
- V3 fallback:
  - `test_v3_fallback_gtc_at_cap_remainder_cancelled_after_3s`
- 12B (`PostOnlyChase`):
  - `test_12B_disabled_by_default`
  - `test_12B_two_reprices_max_one_bar_then_ioc_for_target_minus_filled_from_fills`
  - `test_12B_amend_cross_handled_per_V2_answer`
- V4 branches (both stay green until V4 is answered; then the losing branch is removed by a judge-approved change):
  - `test_v4_branch_bracket_kept_amend_in_place`
  - `test_v4_branch_bracket_dropped_cancel_and_replace_new_cid`

### `test_exit_tactic.py`

- `test_ioc_0_5pct_then_two_at_1pct_then_market`
- `test_exits_always_reduce_only`
- `test_partial_exit_remaining_from_position_not_order`

### `test_stop_manager.py`

- Protection invariant:
  - `test_exactly_one_stop_after_entry` [INV-2]
  - `test_resize_on_partial_fill_all_V1_modes`
  - `test_extra_stop_detected_loosest_cancelled_tightest_kept`
- Trailing:
  - `test_trail_only_on_bar_close`
  - `test_trail_uses_put_v2_orders_id_product_id_size_stop_price`
  - `test_loosen_rejected_InvariantViolation_journaled` [INV-3]
- Edge cases:
  - `test_amend_open_order_not_found_triggers_resolve_then_naked_rule`
  - `test_stop_triggered_flat_hands_to_orphan_cleaner`
  - `test_disrupted_post_only_stop_still_managed`

### `test_orphan_cleaner.py`

- `test_waits_for_rest_positions_flat_not_ws`
- `test_cancels_only_own_product_stops_and_reduce_only`
- `test_never_cancels_when_rest_shows_position`

### `test_unknown_resolver.py`

- `test_found_open`
- `test_found_filled`
- `test_not_found_after_history_and_ws_window_treated_unplaced_new_cid`
- `test_no_new_order_for_intent_while_unknown` [INV-5]
- `test_resend_never_reuses_cid`
- `test_unresolved_60s_escalates_per_D5`

### `test_sweep.py`

- `test_existing_correct_stop_confirmed`
- `test_wrong_size_stop_resized`
- `test_missing_stop_from_journal_level`
- `test_missing_stop_2atr`
- `test_replace_fails_flatten`

### `test_executor.py` (component)

- `test_durable_before_send` [INV-6]: an ordered spy log; if the journal raises, nothing is sent
- `test_per_product_fifo`
- `test_products_concurrent`
- `test_every_outcome_posted_as_event`
- `test_executor_cancellation_mid_request_posts_UnknownOutcome`
- `test_paper_executor_rejects_every_place`

### `test_oms_stateful.py` — `OmsMachine(RuleBasedStateMachine)` against `SimExchange`

Rules the machine may fire:
- a new `TargetRisk`
- a mark random walk with gaps
- partial and complete fills
- faults: timeout-after-accept, 5xx, 429, WS drop, duplicate, out-of-order, delay
- bar close (trailing)
- strategy exit
- stop trigger
- `restart` (kill -9: rebuild from the journal, then sweep)

The V1 leg-sizing mode is a parameter. After **every** step the machine checks INV-1…INV-5, and that every position matches REST within 2 reconcile cycles.

### `live_demo/test_demo_scenarios.py`

Scenarios at 1 contract, each run 3×:
1. entry with bracket → fill → stop pending
2. trail amend
3. strategy exit → orphans cleaned → flat via REST
4. stop triggered → flat → orphans cleaned (capture V7)
5. forced write timeout via `FaultyRestPort` → UNKNOWN → resolved by cid, no duplicate
6. kill -9 (`TerminateProcess`) with a position open → restart → the sweep confirms or re-places the stop within 15 s
7. IOC miss (cap below market) → no position, journaled
8. partial-fill handling per V1

Every run ends flat with 0 orders. The `demo_session` budgets apply.

Also `test_v_probes.py`, with the V1–V5 probes.

## Definition of done / exit gate

- **Stateful:** 2,000 runs × ≤ 200 steps, with faults in ≥ 30% of steps, and **0 invariant violations**. No naked position for more than 15 s of sim time, and A2's re-place always issued at exactly 5 s.
  - If V1 is `UNVERIFIED` (G3), this means 2,000 runs **per** leg mode (`filled`, `order`, `on_full`).
  - Otherwise it is 2,000 runs in the verified mode, plus 500 in each other mode as a regression guard (binding, ruling C5).
- **V7:** if capture C0 did not record it, scenario 4 must capture it, and `05`'s `test_stop_trigger_sequence_V7_decodes` must be green at this gate (ruling C7).
- **Demo:** 24/24 runs end flat with 0 orders. Maximum naked time ≤ 5 s. Every UNKNOWN resolved in ≤ 60 s.
- **V1–V6** (plus the V7 and V8 captures) written into reference §24, and the sim flags updated.
- **Mutation** ≥ 90% on `OrderManager`, `StopManager` and `UnknownResolver`.
- **Coverage:** executor ≥ 90%.
- **Quirk matrix** 100% covered (this is M5).
- **Artifact:** `reports/gates/13_<UTC>.json`.

## Red flags

- Stateful runs pass only with faults off, or with the step count cut.
- Scenario 6 is done with a graceful stop instead of `TerminateProcess`.
- Demo scenarios needed manual cleanup between runs.
- Remainders are read from the order size.
- A stop is cancelled while its position is open.
- A cid is reused.
- A write is retried blindly.

## Out of scope

- Signal logic (14).
- Sizing (10).
- Permission decisions (11). This step consumes `Permission`.
- Market making, batch quoting, take-profit legs.

## References

- `../brainstorm/07_judge_final_plan.md` §3.1, §3.2, §3.6 (A2, A3), §3.7.4, §4 "13_execution", §5.1
- `../brainstorm/08_tester_strategy.md` §2.14, §4.2
- `../brainstorm/10_judge_addendum.md` G3, G4
- `../brainstorm/04_software_dev_rebuttal.md` b1, b4
- `../DELTA_DEMO_BOT_REFERENCE.md` §8, §9, §10.5, §10.6, §12, §17, §18.4, §19, §24.5, §24.6
