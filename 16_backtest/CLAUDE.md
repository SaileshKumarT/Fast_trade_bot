# Step 16 — Backtest: event-driven backtest, walk-forward, parity with research

**Mission.** Run the **real** engine (15) with the real S1 (14), Sizer and risk (10), safety (11) and OMS (13) over historical data, using the simulator (12) in `fill_mode="backtest_bar"`.

Prove that this event-driven result matches the independent vectorised research screen (00) **trade for trade**. Produce:
- the walk-forward results;
- the bootstrap distribution that powers the A10 retirement rule and Verdict B criterion 4.

**Where it sits.** Offline. It imports `deltabot.research` (the only package allowed to) for datasets and the screen. Runtime never imports this package.

## Why this is a separate part

**Judge change 2.** The engine fails on ordering and determinism. The backtest fails on data and fill modelling. Their gates differ:
- engine: byte-identical replay;
- backtest: trade-for-trade parity with research.

The parity gate is the Trader's requirement (QT-R b2). Two independent implementations must agree, or one of them has a bug: look-ahead in pandas, or bar construction in the engine.

## Prerequisites

- 12, 14 and 15 are green.
- `00_research` R1 datasets and the screen exist.
- `S1_SPEC.md` is frozen, including the G9 fill rule.

## What to build

Package `deltabot.backtest`.

### `HistoricalEventSource(manifest, series, start, end, qa_flags)`

Synthesises the **same event types** the live bot sees, in the same order:
- At each 1h boundary: `BarRolled`, then `ClosedBarFetched` (complete, with the next bar present).
- `MarkUpdate` at bar open and at bar close.
- `FundingUpdate` every 8 h.
- `Tick` events.
- 4h events only at 00, 04, 08, 12, 16 and 20 UTC.

QA flags become `dirty` bars.

The source must be truncation-invariant: the stream up to time t is identical whether the data ends at t or later.

### `BacktestRunner.run(source, engine_factory, sim) -> BacktestResult`

- **Engine identity.** `engine_factory` must build the **runtime `Engine` class** itself (identity check), not a copy.
- **Result contents:**
  - trade ledger, using `portfolio.TradeRecord`;
  - daily equity curve;
  - skipped-trade log;
  - the provenance tuple: spec hash, param hash, dataset hash, git SHA, clean flag.
- **Refuses to run on a dirty git tree.**
- **Determinism.** Two runs with the same inputs give identical results.

### `WalkForward.run(...)`

Uses the same windows as research: 12-month train, 3-month test.

### `Bootstrap.distribution(ledger, n, seed)`

A seeded bootstrap. It writes `reports/bootstrap_S1.json`, which is hashed and loaded by A10 in step 11.

### `ParityHarness.compare(engine_ledger, screen_ledger) -> ParityReport`

Joins the two ledgers on (symbol, entry bar start) and reports:
1. unmatched trades on each side;
2. side mismatches;
3. per-trade PnL difference in bp of notional;
4. total PnL difference.

Every mismatch is classified:
- indicator;
- bar flag;
- fill reference (G9);
- cost;
- funding timing.

**Holdout.** When the holdout is opened, both implementations run in that single opening, recorded as one trial.

### Reports

- `reports/parity_S1.md`
- `reports/bootstrap_S1.json`
- walk-forward reports carrying provenance

## How to build

**Libraries.** pyarrow (and pandas for reports only) to read the Parquet files. The engine path stays pure Python.

**Funding source (U-Q4).**

| Purpose | Funding used |
|---|---|
| Verdict B runs | Production funding history |
| M8 parity backtests | Demo funding |

M8 parity backtests are fed the **bars the bot journaled**.

**Shared code.** The engine and the screen may share only `domain.fees`, `domain.contracts` and `portfolio.metrics`. An AST test enforces this.

**Reference sections.** §7.1 (candles), §10.3 (fees), §10.4 (funding every 8 h), §16 (demo PnL is optimistic).

**Pitfalls.**
- Widening a tolerance after a failure is forbidden.
- Parity must run on the full non-holdout data, never on a subset.
- If the screen is changed to agree with the engine, the change needs a recorded reason, and the Trader reviews both diffs.

## Interfaces exposed to later steps

- `HistoricalEventSource`
- `BacktestRunner`
- `WalkForward`
- `Bootstrap`
- `ParityHarness`
- `reports/bootstrap_S1.json`, used by A10 in step 11 and by the M9/M10 acceptance in step 17
- A "parity backtest over a live window" entry point that step 17's `acceptance --rung M8` calls

## What to test

**Write first [pre].** `test_parity_harness_detects_injected_mismatch` and `test_source_truncation_invariance` must be green **before the first parity run**, because a harness that cannot fail is not evidence.

**Additional tests (tester review):**
- `test_runner_uses_fill_mode_backtest_bar` (G9: the runner always builds `SimExchange` with `fill_mode="backtest_bar"`)
- `test_holdout_opening_runs_screen_and_engine_as_one_trial` (T§5.1: the single sanctioned opening runs both implementations and writes one trial row)
- `test_m8_parity_backtest_uses_demo_funding` (U-Q4: research uses production funding, while the M8 parity backtest over journaled bars uses demo funding)

### `test_event_source.py`

- `test_same_event_types_as_live`
- `test_bar_rolled_then_fetched_ordering`
- `test_mark_updates_at_open_and_close`
- `test_funding_every_8h`
- `test_qa_flags_become_dirty`
- `test_4h_events_only_at_boundaries`
- property `test_source_truncation_invariance`

### `test_runner.py`

- `test_provenance_tuple_on_every_result`
- `test_dirty_tree_refuses`
- `test_two_runs_identical`
- `test_engine_class_is_runtime_engine`

### `test_parity.py`

- `test_parity_harness_detects_injected_mismatch` — self-test: shift one entry by one bar, flip one side, perturb one PnL by 0.2 bp; each must be flagged
- `test_parity_entry_bars_sides_100pct`
- `test_parity_per_trade_le_0_1bp`
- `test_parity_total_le_0_5pct`
- `test_report_lists_every_mismatch`

### `test_walkforward_bootstrap.py`

- `test_windows_match_research`
- `test_bootstrap_seeded_reproducible`
- `test_bootstrap_90ci_coverage_on_planted_mean` — 1,000 synthetic ledgers; coverage must fall in 87–93%

### Look-ahead suite

Run against the engine path as well:
- `test_truncation_invariance`
- `test_4h_bar_used_only_after_its_close`

### A10 tests

Shared with step 11:
- `test_a10_drawdown_gt_1_5x_p95_LOCKED`
- `test_a10_rolling_50_expectancy_lt_p5_LOCKED`
- `test_a10_rule_b_inactive_below_50_trades_and_reported`
- `test_a10_thresholds_loaded_from_hashed_bootstrap_file`

### Markers

`component`, `stat`, `slow`.

## Definition of done / exit gate (part of M6)

- **Parity** over the full non-holdout data (12A, no chase):
  - 100% identical entry bars and sides;
  - per-trade PnL difference ≤ 0.1 bp of notional;
  - total PnL difference ≤ 0.5%.
- The harness self-test is green.
- 3 years × 2 symbols runs in ≤ 120 s.
- Every report carries provenance.
- Artifacts:
  - `reports/gates/16_<UTC>.json`
  - `reports/parity_S1.md`

## Red flags

- A tolerance widened after a failure.
- Parity run on a subset.
- The screen silently edited.
- The backtest uses a copied or altered engine.
- A result without provenance.
- The holdout opened outside the single sanctioned opening.

## Out of scope

- Parameter search. That is research (00), and every trial is logged there.
- Live trading.
- Report rendering for daily operations (17).

## References

- `../brainstorm/07_judge_final_plan.md` §2.4 (change 2), §4 "16_backtest", §6 (Verdict B, A10)
- `../brainstorm/08_tester_strategy.md` §2.17, §5
- `../brainstorm/10_judge_addendum.md` G9, G17, §3.4
- `../DELTA_DEMO_BOT_REFERENCE.md` §7.1, §10.3, §10.4, §16
