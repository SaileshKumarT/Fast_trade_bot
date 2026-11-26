# Step 09 — Reconciler: local state vs REST truth

**Mission.** Compare local state (07 account, 08 portfolio) with the exchange's REST truth, then decide what to do. The comparison runs every 45 s, and also on these triggers:
- reconnect
- sequence gap
- unknown order outcome
- unexpected error code
- loop stall
- end of maintenance

The pure policy decides whether each difference is:
- a transient race (wait),
- a real drift (adopt the remote state),
- an orphan stop (cancel it),
- an explained wallet change (a deposit),
- or an integrity failure (LOCK).

**Where it sits.** The pure `diff` and `ReconcilePolicy` live in `deltabot.reconciler`. The REST fetcher lives in `deltabot.reconciler.io` and uses `RestPort`. Results become `ReconcileResult` events. Entry permission (11) needs a clean reconcile no older than 120 s.

## Why this is a separate part

- **It has its own clock, its own I/O and its own test method (fault injection)** (QT-O P8).
- **It is the safety net for bugs in 05, 07 and 13.** "Exchange is the source of truth" (§18.4.1) only means something if something checks it.
- **Debate outcome.** The Developer had folded this into account state, and conceded.

## Prerequisites

- 02, 07 and 08 are green.
- 04 is green for the io fetcher. Tests can use respx or `12_sim`.

## What to build

### Pure: `diff`

`diff(local: AccountSnapshot, remote: AccountSnapshot, inflight: Mapping[str, int], now_ns: int) -> ReconcileReport`

In-flight cids younger than **10 s** are ignored, which covers the WS-before-REST race (§24.5).

Drift kinds it detects:

| Drift | Notes |
|---|---|
| missing fill | |
| phantom local order | |
| unknown remote order | |
| position drift | |
| orphan stop | pending reduce-only stop while the position is flat |
| wallet drift | |
| stop size ≠ position size | |
| remote stop looser than the journaled level | raises an alert |

### Pure: `ReconcilePolicy.decide`

`ReconcilePolicy.decide(history: Sequence[ReconcileReport]) -> list[Command | Event]`

Rules:
- A diff counts only if it appears in **2 consecutive reports**.
- **Transient diffs** are repaired by adopting the remote state.
- **Orphan stop with a flat position:** emit `CancelOrder`.
- **Persistent unexplained position mismatch:** emit `KillTrigger(LOCKED, "position_mismatch")`.
- **Wallet changes** are checked against wallet transactions:
  - A change explained by a `deposit` transaction, or by an operator-recorded deposit within 1e-6 USD, emits `ExternalCashflow` (U-Q1).
  - An unexplained wallet jump that persists 2 cycles emits `KillTrigger(LOCKED, "wallet_drift")`.
- It **never** cancels a stop while its position is open (INV-4).
- **An incomplete remote snapshot never triggers repairs.** A failed sub-fetch is not "no orders" (fail-closed).

### io: `fetch_remote`

`async fetch_remote(rest: RestPort, product_ids, cursors) -> AccountSnapshot` with `complete: bool`. It calls:

| Call | Weight |
|---|---|
| `/v2/orders` | 3 |
| `/v2/positions?product_id=` per product | 3 each |
| `/v2/wallet/balances` | 3 |
| `/v2/fills` since cursor | 10 |
| `/v2/wallet/transactions` (deposit, commission, funding) since cursor | weight 10, fetched every 4th cycle or on wallet drift |

**Weight gate (ruling C1, `brainstorm/12_judge_rulings_dashboard.md`).** For 2 products:

| Cycle type | Limit | Expected |
|---|---|---|
| Normal cycle (no wallet-transactions fetch) | ≤ 25 | 3 + 2×3 + 3 + 10 = 22 |
| Amortised mean over any 4 consecutive cycles | ≤ 25 | (3×22 + 32)/4 = 24.5 |
| Peak single cycle | ≤ 35 | 32 |

A wallet-balance jump triggers an **immediate** transactions fetch in the same cycle, before drift counting starts.

**Margin-mode check (ruling C4).** Every `margin_mode` field seen on a remote position or order is passed to `HealthSample(margin_mode)`. A value other than `isolated` turns the predicate `margin_mode_isolated` red.

The fills cursor advances with no double counting. Commission values from `/v2/fills` feed `Portfolio.finalise_fee`.

### Triggers

`ReconcileScheduler` (pure, timer-driven) emits `RequestReconcile` on:
- the 45 s timer
- reconnect
- `SequenceGap`
- `OrderUnknown`
- an `UNEXPECTED` code
- a loop stall
- `maintenance_finished`

## How to build

**Reference sections:**
- §6.3 (pagination)
- §7.2–§7.5
- §10.6 (`/v2/positions` is instant; `margined` lags)
- §11.7 (gaps)
- §13 (weights)
- §18.4
- §19 (reconcile 30–60 s and after every reconnect/error)
- §24.5 (WS before REST; orphan stops; product_ids max 10)

**Pitfalls:**
- Never act on a single report.
- Never treat an incomplete fetch as empty.
- The `se` reset after maintenance is expected.

## Interfaces exposed to later steps

`diff`, `ReconcileReport`, `ReconcilePolicy`, `ReconcileScheduler`, `io.fetch_remote`.

## What to test

**[pre]:**
- the five fault-class tests
- `test_zero_false_positives_1000_interleavings`
- `test_incomplete_remote_snapshot_never_repairs`

**`test_diff.py`**
- `test_missing_fill_detected`
- `test_phantom_local_order_detected`
- `test_unknown_remote_order_detected`
- `test_position_drift_detected`
- `test_orphan_stop_with_flat_position_detected`
- `test_wallet_drift_detected`
- `test_stop_size_ne_position_detected`
- `test_inflight_cid_younger_10s_ignored`
- `test_inflight_cid_older_10s_counted`

**`test_policy.py`**
- `test_acts_only_after_2_consecutive_reports`
- `test_transient_diff_adopts_remote`
- `test_orphan_stop_flat_emits_CancelOrder`
- `test_persistent_position_mismatch_LOCKED`
- `test_never_cancels_stop_while_position_open` [INV-4]
- `test_remote_stop_looser_than_journal_alerts`
- `test_incomplete_remote_snapshot_never_repairs`
- U-Q1:
  - `test_deposit_transaction_explains_wallet_jump`
  - `test_unexplained_wallet_jump_locks_after_2_cycles`
  - `test_operator_recorded_deposit_accepted`

**`test_fault_injection.py`** (with `12_sim`)
- `test_each_fault_class_detected_within_2_cycles`: 5 classes × 50 seeds.

**`test_false_positives.py`**
- property `test_zero_false_positives_1000_interleavings`. The truth comes from `SimExchange`. WS latency is 0–3 s, REST snapshots are taken mid-flight, and in-flight commands sit on both sides of the 10 s window.

**`test_fetcher.py`**
- `test_weight_per_cycle_le_25_for_2_products` (a cycle **without** the wallet-transactions fetch: 22)
- `test_weight_amortised_le_25_over_4_cycles_with_transactions`. A cycle that also fetches `/v2/wallet/transactions` weighs 32. The 4-cycle mean (3 × 22 + 32) / 4 = 24.5 must be ≤ 25, and the peak must be ≤ 35 (ruling C1).
- `test_wallet_jump_triggers_immediate_transactions_fetch_before_lock`. On a balance jump, transactions are fetched in the same cycle (ruling C1), so a genuine deposit never reaches the 2-cycle `wallet_drift` LOCK (false-positive guard).
- `test_margin_mode_field_forwarded_to_health` (ruling C4)
- `test_operator_recorded_deposit_mismatch_gt_1e_6_not_accepted` (ruling C2: while V9 is unverified, only an exact recorded deposit explains a jump)
- `test_peak_cycle_weight_le_35` (ruling C1, third condition: drift-triggered fetch plus the 4th-cycle fetch in the same cycle must not exceed 35)
- `test_fills_cursor_advances_no_double_count`
- `test_partial_failure_marks_incomplete`

**`test_triggers.py`**
- `test_reconcile_requested_on_each_trigger`, parametrised over the trigger list above.

## Definition of done / exit gate

- 250/250 faults detected in ≤ 2 cycles.
- 0 false positives over 1,000 interleavings; this becomes 10,000 at M7.
- REST weight (ruling C1), all three recorded in the gate artifact:
  - normal cycle ≤ 25;
  - amortised mean over any 4 consecutive cycles ≤ 25;
  - peak ≤ 35.
- Mutation score ≥ 90% on `diff` and `ReconcilePolicy`.
- io coverage ≥ 85%.
- Artifact `reports/gates/09_<UTC>.json`.

## Red flags

- The fault generator never produces in-flight orders.
- The policy acts on a single report.
- An incomplete fetch is treated as empty.
- A deposit is reconciled as PnL.

## Out of scope

- Executing commands: step 13 does that.
- KillState transitions: step 11 consumes the `KillTrigger`.
- Leverage and margin-mode management: startup in step 99.

## References

- `../brainstorm/07_judge_final_plan.md` §4 "09_reconciler", §5.3
- `../brainstorm/08_tester_strategy.md` §2.10
- `../brainstorm/10_judge_addendum.md` §3.1
- `../DELTA_DEMO_BOT_REFERENCE.md` §6.3, §7, §10.6, §11.7, §13, §18.4, §19, §24.5
