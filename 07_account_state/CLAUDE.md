# Step 07 — Account state: the exchange's view of us

**Mission.** Hold the exchange's view of our account, built from private WebSocket snapshots and deltas and corrected by REST. That view is:
- orders, with pending stops;
- positions;
- fills;
- wallet balances.

The state must converge to the same result whatever order the events arrive in. Events can arrive **before** the REST reply (§24.5). Gaps are detected, and anomalies are reported as values, never thrown.

**Where it sits.** Pure package. It consumes `OrderUpdate`, `FillEvent`, `PositionUpdate`, `MarginUpdate` and `AccountSnapshot` (from 05 and the REST fetches). Its readers are:
- 08 portfolio
- 09 reconciler
- 10 risk
- 11 safety
- 13 OMS
- 15 engine

## Why this is a separate part

- **Truth ownership.** "The exchange is the source of truth; local state is a cache" (§18.4.1). This package is that cache, written by exactly one component.
- **It is not the books.** Positions as the exchange reports them are a different thing from PnL, equity and R-multiples. Those live in 08, because "execution never marks its own book" (QT-R c).
- **It is not the reconciler either** (09). The reconciler has its own clock, does I/O and is tested by fault injection.

## Prerequisites

- `02_domain` green.
- Recorded §24.5 sequences in `testkit/payloads/sequences/` (e.g. `market_buy_24_5.jsonl`).

## What to build

Package `deltabot.account`.

### `AccountState`

`apply(ev: Event) -> list[Anomaly]`
- A snapshot **replaces** state; a delta **applies** on top.
- An empty snapshot clears all orders.
- Orders are keyed by **cid first**, then by exchange order id. This is what lets an event for an order that has not been acknowledged yet be accepted.

Read methods:

| Method | Notes |
|---|---|
| `position(sym) -> Position` | Signed size and entry price |
| `open_orders(sym=None)` | |
| `pending_stops(sym)` | Only orders that are `pending`, `reduce_only` and stop orders |
| `order_by_cid(cid)` | |
| `balance(asset="USD") -> WalletBalance` | Includes `available_balance`, which is used for sizing (§7.4) |
| `fills_since(ts)` | |
| `snapshot() -> AccountSnapshot` | |

Fills are de-duplicated by fill id (`f` UUID).

**Position source priority (§10.6).** When the sources disagree, trust them in this order:
1. REST `/v2/positions?product_id=` (instant)
2. WS `positions`
3. `po` from `v2/user_trades`

`/v2/positions/margined` may lag about 10 s and is used for liquidation monitoring only.

### `Anomaly` values (never exceptions)

| Anomaly | When |
|---|---|
| fill for an unknown order | |
| position change without a fill | |
| mid-session `se` gap | `se` resets to 1 after `maintenance_finished`, and that reset is **not** an anomaly (§11.7) |
| delete before create | |
| unknown fields | ignored, not reported |

### Known event facts (§24.5)

- **Market-buy sequence:** `orders` create (state `open`) → `v2/user_trades` (fill, `po=1`) → `orders` delete (reason `fill`, state `closed`) → `user_trades` → `positions` create → `margins` ×2.
- **Fills and cancels** both arrive as `delete`. Tell them apart by `state` and `reason`.
- **Position close** arrives as `positions` delete with size 0.

## How to build

- Pure Python and Decimal.
- **Reference sections:** §7.3–§7.5 (positions, wallet, fill objects), §9 (states, partial fills), §10.6, §11.7, §24.5.
- **Pitfalls:**
  - IOC partial fill then cancel of the remainder: the filled quantity must be kept.
  - A bracket entry's SL leg appears as a separate pending order (see V5 in step 13).

## Interfaces exposed to later steps

`AccountState` with the read methods above, `AccountSnapshot` and `Anomaly`. Guarantee: `apply` is deterministic, idempotent for duplicate fills, and order-independent within per-channel order.

## What to test

**[pre]:**
- `test_market_buy_all_causal_orderings_converge`
- `test_duplicate_fill_ignored`
- `test_event_for_unacked_cid_accepted`

**`test_sequences.py`**
- `test_market_buy_ws_before_rest` [ref §24.5:ws_before_rest]
- `test_market_buy_rest_before_ws`
- property `test_market_buy_all_causal_orderings_converge`. Permute the 7 WS events and the REST ack, keeping per-channel order; every permutation must reach the same final state.
- `test_ioc_partial_fill_then_cancel_remainder`
- `test_delete_before_create_out_of_order`
- `test_bracket_entry_sl_leg_visible_as_pending`

**`test_apply.py`**
- `test_event_for_unacked_cid_accepted`
- `test_snapshot_replaces_delta_applies`
- `test_empty_snapshot_clears_orders`
- `test_duplicate_fill_ignored`
- property `test_apply_fills_twice_equals_once`
- `test_position_source_priority_rest_over_ws_over_po`
- `test_positions_delete_size_0_is_flat`
- `test_pending_stops_only_pending_reduce_only_stops`
- `test_unknown_fields_ignored`

**`test_anomalies.py`**
- `test_se_reset_after_maintenance_finished_not_anomaly`
- `test_mid_session_se_gap_is_anomaly`
- `test_fill_for_unknown_order_is_anomaly_not_crash`
- `test_position_change_without_fill_is_anomaly`

**Markers:** `unit`, `property`, `contract`.

## Definition of done / exit gate

- The ordering property passes at 10,000 examples.
- Line coverage ≥ 95%.
- Mutation score ≥ 85% on `apply`.
- Slice I3 later confirms on demo that `AccountState == REST` after manual round trips.
- Artifact: `reports/gates/07_<UTC>.json`.

## Red flags

- State keyed only by exchange order id, so events that arrive before the ack are lost.
- Anomalies raised as exceptions.
- Snapshots merged instead of replaced.
- `size` parsed with `int()` on a string or a float. Use `D`, then int.

## Out of scope

- PnL and equity: step 08.
- REST fetching and repair: step 09.
- Order lifecycle decisions: step 13.

## References

- `../brainstorm/07_judge_final_plan.md` §4 "07_account_state"
- `../brainstorm/08_tester_strategy.md` §2.8
- `../DELTA_DEMO_BOT_REFERENCE.md` §7.3–§7.5, §9, §10.6, §11.7, §18.4, §24.5
