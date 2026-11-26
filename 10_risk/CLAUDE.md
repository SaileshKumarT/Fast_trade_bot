# Step 10 — Risk: the Sizer and per-trade checks

**Mission.** Turn a strategy's `TargetRisk` into a plan sized in whole contracts, or refuse it with a stated reason. The Sizer:
- converts the risk budget into contracts, **always rounding down**;
- **skips** the trade when the result is 0;
- applies the size cap.

The per-trade checks enforce the cost hurdle, the price bands, the liquidation buffer, the exposure caps, the correlated-risk cap, one position per symbol, no pyramiding, no entry onto an orphan, margin sufficiency and the funding guard. The runaway guard stops a looping strategy.

**Where it sits.** A pure package, called by the engine (15) after the strategy and before the permission gate and the OMS. It reads 06 (mark), 07 (balance, positions) and 08 (equity, open risk, loss streak).

## Why this is a separate part

- **Decide ≠ size.** A strategy that sizes itself over-sizes when it feels "sure" (QT-R b7). With about $100–200 of equity and 1-contract granularity, the rounding logic is subtle and must live in exactly one place.
- **Size ≠ permit.** This step says "not this trade". Bot-level permission and the KillState ("not today", "not until a human looks") belong to step 11 because they fail differently (QT-O P5/P9). The Developer conceded both splits.

## Prerequisites

- 02, 06, 07 and 08 are green.
- **Before any code:** the Trader writes `RISK_TABLES.md`, about 40 rows, as CSV-style tables. Each row becomes one parametrised test. The tables are the oracle.

## What to build

Package `deltabot.risk`. Pure Decimal.

### `Sizer`

```python
Sizer.size(t: TargetRisk, inst: Instrument, equity: Decimal, acct: AccountView, mkt: MarketView,
           streak: LossStreak, cfg: RiskLimits) -> SizedPlan | Skip
```

The steps, in order:

1. **Budget.** `budget = 0.0075 × equity × t.risk_fraction × streak_multiplier`.
   - `streak_multiplier` is 0.5 after 6 consecutive losing trades, until the next winner. Otherwise it is 1.
2. **Entry reference.** `entry_ref = t.entry_price_cap` for entries.
3. **Risk per contract.** `per_contract = |entry_ref − t.stop_price| × contract_value + round-trip taker fees per contract`.
   - Taker fee is 0.059% per side, GST included (§10.3).
4. **Contracts.** `contracts = floor(budget / per_contract)`.
   - If `contracts == 0`, return `Skip("size_zero")`. **Never round up** (INV-8).
5. **Cap.** Apply `min(contracts, cfg.max_contracts_per_position)`.
   - The cap is **1 during M8–M9**.
   - At M10 it is lifted to the Sizer's own output, with a hard ceiling of 20.
6. **Audit size.** Fill `audit_size_at_reference_equity`, the size this trade would get at $10,000 equity. It is journaled.
7. **Exits.** `direction == 0` produces an exit plan that targets position 0.
8. **Trails.** The same direction with a new stop produces a trail plan with no size change.

### `RiskChecks`

```python
RiskChecks.check(plan, acct, portfolio, mkt, now_ns, cfg) -> Approved | Rejected(reasons: tuple[str, ...])
```

These checks apply to **entries**:

| Check | Rule |
|---|---|
| Cost hurdle | Round-trip taker cost (entry taker + stop exit taker + 2×2 bp slippage) ≤ **15% of 1R** |
| Entry band | `entry_price_cap` within **±2% of mark** |
| Stop band | Stop within **±15%** of mark |
| Liquidation buffer | At 5x isolated, `|entry − est_liq| ≥ 3 × |entry − stop|`. Estimated liquidation is about 19% away at 5x; demo BTC at 10x is about 9.8% (§24.5). This pre-trade check assumes isolated margin, which `11_safety` verifies with the `margin_mode_isolated` predicate (ruling C4). Once a position is open, the buffer is monitored in 11 with **actual** `liquidation_price`: below 3× entries are blocked, below 1.5× the position is flattened (ruling C3). v1 never adds margin. |
| Gross notional | ≤ **3× equity** |
| Per-symbol notional | ≤ **2× equity** |
| Correlated cap | Same-direction open risk BTC + ETH ≤ **1.5R** |
| One position | One position per symbol per strategy; no pyramiding |
| Orphan | No entry onto an orphan position |
| Margin | `available_balance` ≥ margin (notional / 5) + fees (§7.4) |
| Funding guard (A7) | No entry in the 10 min before `nfr` if this side pays funding. A positive rate means longs pay; receiving sides are allowed |

**Exits and trails** bypass the cost hurdle, the entry bands and the daily block. They **never** bypass the runaway guard.

### `RunawayGuard`

- More than **10 placements per minute per symbol** (sliding window) triggers `KillTrigger(LOCKED, "runaway")`.
- More than **3 consecutive identical rejects** also triggers it.
- Alternating rejects are not "identical".

### Skip reasons

The enumerated skip reasons, each journaled with values:
`size_zero`, `cost_hurdle`, `band`, `stop_band`, `liq_buffer`, `gross_cap`, `symbol_cap`, `correlated_cap`, `one_position`, `orphan`, `balance`, `funding_guard`.

## How to build

- **Reference sections:**
  - §4.4: contract math; at demo BTC prices, 1 BTCUSD contract is about $60 notional.
  - §7.4: `available_balance`.
  - §10.1–§10.5: isolated margin, leverage 5x, fees, funding, liquidation.
  - §24.5: `risk_limits_breached` carries `max_allowed_order_size`.
- **Worked case to remember.** Equity $198, 1R = $1.485. A BTC stop 2% away at $60,000 costs about $1.20 plus fees per contract, so the Sizer gives 1 contract. With a 3% stop it gives 0, and the trade is skipped. Skips are the **normal** path at this capital.
- **Pitfalls:**
  - Compare Decimals exactly. Never use a float tolerance.
  - Every check needs a boundary test.

## Interfaces exposed to later steps

`Sizer`, `RiskChecks`, `RunawayGuard`, `SizedPlan` / `Skip` / `Approved` / `Rejected`, and the enumerated skip reasons.

Guarantee: every `Approved` plan passes `domain.validate_intent`.

## What to test

**[pre]:** all `RISK_TABLES.md` rows, plus `test_never_rounds_up`.

**`test_sizer_tables.py`** (≥ 40 rows from the Trader):
- `test_198_equity_2pct_btc_stop_per_table` (renamed by ruling C6). The oracle is the Trader's table row. At mark 60,647 the expected result is **1 contract**: per-contract risk is ≈ $1.21 + $0.07 fees = $1.28 < budget $1.485. Never change the Sizer to match a test name.
- `test_198_equity_3pct_btc_stop_skips_size_zero` [ref §24.5:balance_198]. A deterministic skip row: per-contract risk is ≈ 3% × 60,647 × 0.001 + fees ≈ $1.89 > $1.485, so the result is `Skip(size_zero)`.
- `test_cap_1_contract_during_M8_M9`
- `test_loss_streak_halving_after_6_until_next_winner`
- `test_audit_size_at_reference_equity_10000_journaled`
- `test_direction_0_produces_exit_plan`

**`test_sizer_property.py`:**
- `test_never_rounds_up` [INV-8]
- `test_size_monotone_in_equity`
- `test_size_nonincreasing_in_stop_distance`
- `test_size_le_cap`

**`test_checks.py`:**
- Hurdle and bands:
  - `test_cost_hurdle_boundary_14_99_vs_15_01_pct`
  - `test_entry_cap_band_2pct`
  - `test_stop_band_15pct`
- Margin and liquidation:
  - `test_liquidation_buffer_3x_at_5x_isolated`
  - `test_available_balance_covers_margin_plus_fees`
- Exposure caps:
  - `test_gross_notional_le_3x_equity`
  - `test_per_symbol_le_2x`
  - `test_correlated_btc_eth_1_5R_skips_second`
- Position rules:
  - `test_one_position_per_symbol_per_strategy`
  - `test_no_pyramiding`
  - `test_no_entry_onto_orphan`
- Funding guard:
  - `test_funding_guard_blocks_paying_side_allows_receiving_side`
- Exits:
  - `test_exits_bypass_hurdle_bands_daily_block`
  - `test_exits_never_bypass_runaway_guard`

**`test_runaway.py`:**
- `test_10_per_minute_ok_11th_LOCKED`
- `test_sliding_window`
- `test_3_identical_rejects_LOCKED`
- `test_alternating_rejects_not_identical`

**`test_composition.py`:**
- property `test_every_Approved_plan_passes_validate_intent`
- `test_every_skip_reason_enumerated`

## Definition of done / exit gate

- 100% of the Trader table tests are green.
- The properties pass with 10,000 examples.
- Mutation score ≥ 90% on `Sizer` and `RiskChecks`.
- Coverage: 100% line, ≥ 95% branch.
- Artifact: `reports/gates/10_<UTC>.json`.

## Red flags

- Table rows generated from the implementation's own output.
- A float tolerance on Decimals.
- A check with no boundary test.
- Any path that rounds up "because 1 contract is close enough".

## Out of scope

- Bot-level permission and KillState (11).
- Order tactics (13).
- Computing equity (08).

## References

- `../brainstorm/07_judge_final_plan.md` §3.7.1, §4 "10_risk"
- `../brainstorm/01_quant_trader_opening.md` §4
- `../brainstorm/05_joint_proposal.md` §0 (risk numbers)
- `../brainstorm/08_tester_strategy.md` §2.11
- `../brainstorm/10_judge_addendum.md` §3.1 (M10 cap)
- `../DELTA_DEMO_BOT_REFERENCE.md` §4.4, §7.4, §10, §24.5
