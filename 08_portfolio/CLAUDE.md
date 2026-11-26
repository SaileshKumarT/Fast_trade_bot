# Step 08 — Portfolio: our books, equity, loss-limit inputs, metric definitions

**Mission.** Keep the bot's own books, separate from the exchange's view. The books cover:
- realised and unrealised PnL, including GST-inclusive fees and funding;
- equity, start-of-day equity, high-water mark and drawdown (the inputs to every loss limit);
- open risk in R;
- the per-trade ledger with R-multiples and attribution data;
- **external cashflows** (wallet reloads, U-Q1), which are deposits and never PnL.

This step also owns `metrics.py`: the single definition of every performance metric. Research (00), backtest (16) and monitoring (17) all import it.

**Where it sits.** A pure package fed by 07 (fills, positions), 06 (marks, funding) and 09 (fee finalisation, deposits). Its readers are 10 (Sizer: equity and open risk), 11 (KillState: day PnL and drawdown), 16 and 17.

## Why this is a separate part

- **Who executes must not mark the book.** This is the Trader's requirement (QT-R c). The Developer's original split had no PnL owner, so the loss limits had nothing correct to read. He conceded.
- **A broken PnL means a broken kill switch.** The daily stop at −2.5%, the flatten at −4% and the −12% drawdown lock all read this package.
- **One definition per metric** keeps live, backtest and research numbers comparable. Re-implementing a metric anywhere else is forbidden.

## Prerequisites

- `02_domain` green (fees, contracts, types) and `07_account_state` green.
- **Before any code**, the Trader prepares the golden oracle as a spreadsheet: `tests/golden/golden_ledger.csv` and `golden_equity.csv`.

## What to build

Package `deltabot.portfolio`. Pure Decimal throughout.

### The `Portfolio` class

**Inputs**

| Method | What it does |
|---|---|
| `on_fill(f: Fill, inst: Instrument)` | Books a **provisional** fee from the GST model (§10.3) |
| `finalise_fee(fill_id, commission: Decimal)` | Applies the authoritative commission from `/v2/fills`, via the reconcile cycle. A difference above 1e-6 USD raises an alert |
| `on_funding(sym, amount)` | Positive rate means longs pay (§10.4). Funding is every 8 h |
| `on_mark(sym, mark)` | Updates unrealised PnL |
| `on_external_cashflow(amount, ts_us, source)` | Records a wallet reload (U-Q1). Never PnL |
| `on_day_rollover(now_us)` | At 00:00 UTC, snapshots `sod_equity` |

**Readers**

| Method | Definition |
|---|---|
| `equity() -> Decimal` | USD wallet `balance` plus unrealised PnL |
| `cash_ledger() -> Decimal` | Deposits + realised − fees + funding. Compared with `wallet.balance` by acceptance (G11) |
| `sod_equity()` | Equity snapshot at 00:00 UTC |
| `day_pnl_mtm()` | Mark-to-market (realised + unrealised, after fees and funding), net of deposits, against equity at 00:00 UTC (A1) |
| `hwm()`, `drawdown()` | **Deposit-neutral** |
| `open_risk(direction) -> Decimal` | In R units |
| `trading_index()` | Time-weighted, deposit-neutral equity index |
| `trade_ledger() -> list[TradeRecord]` | See the field list below |

**Deposit handling.** A deposit:
- raises cash and equity;
- raises the HWM by the same amount;
- raises SOD equity by the same amount if it happens intra-day.

So a deposit changes neither drawdown nor day PnL. All performance statistics are computed on `trading_index()`, which divides out deposits: equity_t / (equity_{t−} + deposit). A reload therefore never resets or improves any statistic.

**`TradeRecord` fields**
- `strategy_id`, `symbol`, `exerciser: bool`
- `entry_ts`, `exit_ts`, `entry_vwap`, `exit_vwap`
- `size`, `initial_R_usd`
- `fees`, `funding`
- `r_multiple`
- `signal_bar_close`, `arrival_mark`
- `stop_fills`
- `spec_hash`, `param_hash`

### `metrics.py` (the definitions; QT-S §3.1)

Pure functions on a ledger and on the daily equity curve:

| Function | Definition |
|---|---|
| `r_multiple(trade)` | Net PnL after fees and funding ÷ initial 1R USD |
| `expectancy(ledger) -> (mean, tstat)` | t = mean / (sd/√n). Returns `None` when n < 2 |
| `hit_rate_payoff` | |
| `sharpe_sortino(daily_returns)` | Daily mark-to-market returns of the deposit-neutral index, annualised by √365. **Never** computed on per-trade returns. Returns `None` on zero variance |
| `max_drawdown_time_under_water` | |
| `implementation_shortfall_bp` | (fill VWAP − signal-bar close) × side, in bp, separately for entries and exits |
| `stop_slippage_bp` | (stop fill − trigger) × side |
| `fee_ratio` | Actual fees ÷ modelled GST-inclusive fees |
| `maker_share` | |
| `funding_pnl_R` | |
| `live_sim_ratio` | |
| `protection_coverage(intervals)` | Seconds with a confirmed pending stop ÷ position-time |

Every metric excludes exerciser trades and is reported per strategy, per symbol and in total.

### `METRICS.md`

Generated from the docstrings. `test_metrics_md_in_sync` checks it stays in sync.

## How to build

- Pure Decimal. No numpy (research may wrap these functions for speed, but must call them for reported numbers).
- **Reference sections:** §4.4 (PnL formulas), §7.4 (wallet fields and transaction types `cashflow`, `commission`, `funding`, `deposit`), §10.3 (GST: commission 0.03577878 on notional 60.642), §10.4 (funding), §24.5 (commission transactions carry `meta_data.amount_without_gst` and `gst`).
- **Pitfalls:**
  - Do not apply GST twice.
  - The wallet `balance` excludes unrealised PnL.
  - Funding sign.
  - Partial-fill VWAP.

## Interfaces exposed to later steps

`Portfolio` (all methods above), `TradeRecord`, and `deltabot.portfolio.metrics`. Steps 16 and 17 must **import** metrics; an AST check forbids re-implementing them.

## What to test

### [pre] tests, written first

- every `test_metric_*`
- `test_day_pnl_mtm_includes_unrealised_fees_funding`
- `test_provisional_fee_finalised_from_commission`

### `test_portfolio.py`

- Realised PnL:
  - `test_open_close_long_realised_pnl`
  - `test_open_close_short_realised_pnl`
  - `test_partial_fill_vwap`
- Fees and funding:
  - `test_provisional_fee_finalised_from_commission`
  - `test_fee_diff_gt_1e_6_alerts`
  - `test_funding_booked`
- Equity and loss-limit inputs:
  - `test_equity_is_wallet_plus_unrealised`
  - `test_sod_equity_snapshot_at_00_utc`
  - `test_day_pnl_mtm_includes_unrealised_fees_funding`
  - `test_hwm_and_drawdown`
  - `test_open_risk_in_R_by_direction`
- Ledger:
  - `test_trade_ledger_has_every_field`
  - `test_exerciser_trades_flagged`
- Deposits (U-Q1):
  - `test_deposit_raises_hwm_drawdown_unchanged`
  - `test_intraday_deposit_day_pnl_unchanged`
  - `test_metrics_deposit_neutral`
  - `test_cash_ledger_includes_deposits`

### `test_metrics_golden.py`

- Per-trade metrics:
  - `test_metric_r_multiple`
  - `test_metric_expectancy_and_tstat`
  - `test_metric_hit_rate_payoff`
- Equity-curve metrics:
  - `test_metric_sharpe_sortino_daily_sqrt365`
  - `test_metric_maxdd_time_under_water`
- Execution metrics:
  - `test_metric_implementation_shortfall_sign`
  - `test_metric_stop_slippage_sign`
  - `test_metric_fee_ratio`
  - `test_metric_maker_share`
- Funding, model and protection:
  - `test_metric_funding_pnl_R`
  - `test_metric_live_sim_ratio`
  - `test_metric_protection_coverage_intervals`
- Exclusions:
  - `test_metrics_exclude_exerciser`

### `test_metrics_edge.py`

- `test_tstat_n_lt_2_returns_none_not_inf`
- `test_sharpe_zero_variance_none`
- `test_empty_ledger`

### Other tests

- `test_conservation.py` (component, with `12_sim`): property `test_equity_change_equals_sim_wallet_change`.
- `live_demo/test_portfolio_live.py`:
  - `test_round_trip_equity_equals_wallet_delta_1e_6`
  - `test_fees_equal_commission_transactions_with_gst`

## Definition of done / exit gate

- Golden tests: 100% green.
- Conservation property: 10,000 examples.
- Demo 1-contract round trip: equity change equals the `wallet/balances` change within **1e-6 USD**; fees equal the wallet `commission` transactions within 1e-6.
- `test_metrics_md_in_sync` green.
- Mutation score ≥ 85%.
- Artifact `reports/gates/08_<UTC>.json`.

## Red flags

- Sharpe computed on per-trade returns.
- GST applied twice.
- A deposit counted as PnL, or a deposit that resets the HWM.
- Steps 16 or 17 re-implement a metric.
- Floats anywhere.

## Out of scope

- Deciding limits: steps 10 and 11.
- Fetching fills or transactions: step 09.
- Report rendering: step 17.

## References

- `../brainstorm/07_judge_final_plan.md` §3.6 (A1), §3.7.6, §4 "08_portfolio"
- `../brainstorm/06_quant_trader_signoff.md` §3.1
- `../brainstorm/08_tester_strategy.md` §2.9
- `../brainstorm/10_judge_addendum.md` G11, §3.1 (U-Q1)
- `../DELTA_DEMO_BOT_REFERENCE.md` §4.4, §7.4, §10.3, §10.4, §24.5
