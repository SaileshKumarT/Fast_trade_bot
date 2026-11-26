# Step 00 — Research: edge evidence (offline track, day 1)

**Mission.** Answer one question honestly and early: *does S1 have an edge after realistic costs on real price history?* Produce three things:
- the datasets, with QA and provenance;
- the frozen strategy spec `S1_SPEC.md`;
- the verdict `reports/R2_verdict.md`.

This step is the only source of evidence for **Verdict B** ("viable trading bot"). The demo run can only *falsify* an edge, never prove it, because the demo order book is synthetic (reference §16).

**Where it sits in the bot.** It runs offline, in parallel with every other step, and is **never on the order write path**. Runtime code may never import `deltabot.research`. Only `16_backtest` imports it, for the parity harness.

## Why this is a separate part

- **Requirements flow from the strategy.** The research answers fix what the rest of the bot must support (QT-R b1): 1h bars, mark-price stops, trailing by amend, multi-day holds.
- **Early verdict.** If there is no edge, we learn it in week 2, not week 10.
- **Independence is the point.** The screen here is an **independent** vectorised implementation of S1. `16_backtest` compares it trade-for-trade with the production engine. The two must not share signal code, or the cross-check that catches look-ahead and bar-construction bugs is lost. Only `deltabot.domain` fees/contracts and `deltabot.portfolio.metrics` may be shared, because those are definitions, not signal logic.
- **Rejected alternatives.**
  - A standalone backtest engine (QT-O P3), rejected because two strategy code paths drift.
  - "Research as an unofficial notebook hobby" (SD-O), rejected because it produces no admissible evidence.

## Prerequisites

None to start. Use `deltabot.foundation` (01) for HTTP/config helpers and `deltabot.domain` (02) for fee/contract math once they are green. Use `deltabot.portfolio.metrics` (08) once green. Until then, write local helpers and **delete** them before the final R2 run. The final R2 run MUST use the shared definitions.

## User decision that applies (U-Q4, `brainstorm/09_user_decisions.md`)

**Production public candles are allowed for research.**
- **Primary history source:** `https://api.india.delta.exchange` + `/v2/history/candles`. No key, read-only.
- **URL location:** this URL lives in `config/research.toml` (`history_base_url`). Only `deltabot.research` reads that file. It must **never** appear in runtime `Settings`.
- **Demo data:** also download the demo series (`https://cdn-ind.testnet.deltaex.org`) for the overlap period.

## What to build

Package `deltabot.research` in `00_research/src/deltabot/research/`. No `src/deltabot/__init__.py`.

1. `download.py`
   - `download_candles(base_url: str, symbol: str, resolution: str, start_s: int, end_s: int, out: Path) -> DatasetManifest`
   - Public `GET /v2/history/candles` (weight 3).
   - **Required params:** `resolution`, `symbol`, `start`, `end`, all in **Unix seconds**. Values ≥ 1e10 are rejected (§24.2 #25).
   - **Paging:** max **4000 candles per call**. When the range is larger, the newest 4000 are returned (§24.2 #1). Page backwards by moving `end`.
   - **Order:** results come **newest first**, and the newest is the **still-forming** bar (§24.2 #3, §7.1). Sort ascending, drop the forming bar, and de-duplicate across page boundaries.
   - **Resolutions:** `12h` is rejected by REST (§24.2 #2). Refuse it before sending.
   - Always send a `User-Agent` header (§5.1). Keep ≤ 20 weight/s per IP.
   - **Resume:** a resumed download is idempotent.
   - **Series:**
     - `BTCUSD`, `ETHUSD`, `MARK:BTCUSD`, `MARK:ETHUSD`, `.DEXBTUSD`, `.DEETHUSD` at 1h and 4h
     - `FUNDING:BTCUSD`, `FUNDING:ETHUSD` at 1h
     - Get them from production as far back as available, and from demo for the overlap.
     - `MARK:` candles have `volume` null. `OI:` series are empty on demo (§7.1).
   - **Storage:** Parquet via `pyarrow` in `data/<source>/<series>_<res>.parquet`. `data/` is git-ignored.
   - **Numeric parsing:** candle o/h/l/c/v are JSON numbers. Parse them with `Decimal(str(x))` into the stored Decimal string column, and also store a float column for vector math.
2. `qa.py`
   - `qa_report(df) -> QaReport`. Flag columns only, **never corrections**.
   - Flags: missing hours, duplicate timestamps, zero-volume bars, OHLC violations (`high < max(open, close)` or `low > min(open, close)`), jumps > 8σ vs index, traded/index divergence > 1%.
3. `manifest.py`
   - `DatasetManifest(series, source, res, start, end, rows, sha256, qa_summary)`. The SHA-256 is stable across row order (hash the canonical sorted content).
   - **Holdout:**
     - The last 6 months go into separate files, whose hashes are recorded at R1.
     - Opening it requires `--open-holdout --spec-hash=<frozen hash>`. Opening is journaled in `trials.jsonl`.
     - A second opening with another spec hash raises `HoldoutSpent`.
4. `trials.py`
   - `trials.jsonl` is append-only and **hash-chained**: each row carries the SHA-256 of the previous row.
   - Each run writes a `started` row **before** it runs and a `finished` row after. An orphan `started` row counts as a trial.
   - Each row holds (spec hash, param hash, dataset hash, git SHA, clean-tree flag).
   - Commit it to git on every append.
   - **Refuse to run on a dirty git tree.**
5. `screen.py`
   - The vectorised S1 in pandas/numpy, implemented independently from `14_strategy`.
   - **Costs:**
     - taker fee **0.059% per side** (0.05% + 18% GST, §10.3)
     - **2 bp slippage** per taker fill
     - gap stops fill at the **worse of stop and bar open, plus 0.1%**
     - funding charged to the paying side only, from the **production funding history** (positive rate: longs pay)
     - **integer contracts**, floor rounding
     - **demo contract specs:** BTCUSD cv 0.001 BTC, tick 0.1; ETHUSD cv 0.01 ETH, tick 0.05 (§22)
   - **Fill rule (G9, also written in the spec):**
     - Decision at bar close.
     - Entry fill = **next bar open + 2 bp** in the trade direction.
     - **Miss** if that open is beyond `entry_price_cap`.
     - Entries are taker (IOC at cap, ruling D2).
   - **Guards:** no decision on a flagged bar; funding guard (no entry in the 10 min before funding, if the side pays).
6. `walkforward.py`
   - Rolling **12-month train / 3-month test**, with non-overlapping test windows.
   - Grid of ≤ 3 params × 3 values.
   - Selection reads train rows only. The loader logs the row ranges it hands out, tagged `select`/`evaluate`.
   - Every run is appended to `trials.jsonl`.
7. `stats.py`
   - expectancy and t-stat
   - bootstrap
   - Deflated Sharpe Ratio with N trials, plus a Holm/Bonferroni haircut
   - PBO via CSCV (16 partitions)
   - shuffled-time block bootstrap (blocks of 24–168 h)
   - random-walk false-positive rate and planted-edge power (G18)
8. **Documents in this folder:**
   - `HYPOTHESIS.md`, written and committed **before trial 1**.
   - `S1_SPEC.md`, with a semantic version and content hash.
   - `reports/R1.json`, `reports/R1_demo_vs_prod.md`, `reports/R2_verdict.md`.

### `S1_SPEC.md` mandatory contents

Number every rule `S1-R01`, `S1-R02`, …; `14_strategy` tests are traced to these ids.

- **Bar source of every input** (traded vs `MARK:`), chosen by the overlap rule below.
- **Entry (long; short mirrors):**
  - 1h close > highest high of the prior N bars (baseline N = 48; grid {24, 48, 96}), and
  - 4h close > EMA(50) on 4h, and
  - ATR(14,1h)/price between the 10th and 90th percentile of its trailing 60-day distribution.
- **Comparisons** are on tick-rounded Decimal prices. Define the tie case "close == level" explicitly.
- **Initial stop:** entry − 2.5 × ATR(14,1h), mark-triggered.
- **Chandelier trail:** highest high since entry − 3 × ATR, ratcheted **tighter only**, updated on bar close only.
- **Exits:**
  - opposite Donchian of N/2 bars
  - regime flip
  - max hold of 10 days
- **`entry_price_cap`** = breakout level ± 0.25 × ATR(14,1h), unless R2 evidence picks another value *before* the freeze.
- **No take-profit leg.**
- **Funding guard:** no entry in the 10 minutes before `nfr` if that side pays.
- **Dirty/flagged bar rule:** no entry decision on such a bar. Exits and trails use the last clean information.
- **Orphan policy:** keep the existing stop, or place one at 2×ATR. Exit on the next opposite Donchian signal or after 24 h. Block new entries on that symbol.
- **Decision timing and fill rule (G9).**
- **EMA seeding rule, percentile tie rule, warm-up length.**
- **Cost hurdle:** assumes taker entry and taker stop exit.

### Overlap rule (U-Q4)

Use a traded-price series for signals only if, over the demo/prod overlap:
- 1h-return correlation ≥ 0.99, **and**
- ≤ 1% of bars differ by more than 0.1%.

Otherwise S1 signals use `MARK:` series, in research **and** live.

## How to build

- **Language and style.** Python 3.14.7 from `D:\projects\trading_bot\.venv`. Use CLI scripts (`python -m deltabot.research.download ...`). Notebooks are allowed for exploration only and are **inadmissible as evidence**.
- **HTTP.** A sync httpx client with `User-Agent`. Parse JSON with `parse_float=Decimal`.
- **Reference sections:**
  - §2: production vs demo URLs
  - §4.1, §4.4: Decimal and contract math
  - §7.1: candles
  - §10.3: GST-inclusive fees
  - §10.4: funding
  - §16: what demo cannot prove
  - §22: demo contract specs
  - §24.2 #1–3, #25: candle quirks
- **Pitfalls:**
  - Candle `time` is the bar **open** time.
  - The 4h regime at 13:00 must use the 08:00–12:00 bar, not 12:00–16:00.
  - Funding must be applied with a timestamp ≤ the decision time.
  - Never "clean" QA flags.
  - Never look at the holdout before the freeze.
- **Static leak lint** (AST test). In decision code, ban:
  - `shift(-…)`
  - `merge_asof(direction="forward"|"nearest")`
  - `rolling(..., center=True)`
  - `bfill`
  - `resample().last()` without `label="left", closed="left"`
  - `.iloc[i+…]`

## Interfaces exposed to later steps

- `data/` Parquet files plus `DatasetManifest` JSON. These are read by `16_backtest.HistoricalEventSource`.
- `deltabot.research.screen.run_screen(manifest, params, spec) -> TradeLedgerFrame`, used by `16_backtest.ParityHarness`.
- `S1_SPEC.md` (hash), which gates `14_strategy`.
- `reports/R2_verdict.md`, which gates M8.
- `reports/bootstrap_S1.json` inputs, consumed via 16.

## What to test

Use the test names below exactly. Layer L11 tests (`stat` marker) run with `scripts\test.ps1 -Profile research`.

- **Write first [pre]:**
  - `test_holdout_refuses_open_without_spec_hash`
  - `test_trials_log_is_append_only_hash_chain`
  - `test_screen_cost_model_handworked_example` (10 trades hand-computed in a CSV fixture)
  - `test_qa_never_mutates_ohlc`
- **`test_download.py`** (respx, recorded pages):
  - `test_pages_backwards_by_end_in_4000_row_windows`
  - `test_sorts_ascending_and_drops_forming_bar`
  - `test_dedups_overlapping_page_boundaries`
  - `test_rejects_12h_resolution_before_request`
  - `test_start_end_are_seconds_not_ms`
  - `test_mark_funding_and_index_symbols_accepted`
  - `test_user_agent_sent`
  - `test_resume_after_partial_download_is_idempotent`
- **`test_qa.py`:**
  - `test_flags_missing_hours`
  - `test_flags_duplicate_timestamps`
  - `test_flags_zero_volume`
  - `test_flags_ohlc_violation_high_lt_max_open_close`
  - `test_flags_low_gt_min_open_close`
  - `test_flags_8sigma_jump_vs_index`
  - `test_flags_traded_index_divergence_gt_1pct`
  - `test_qa_never_mutates_ohlc` (property)
- **`test_manifest.py`:**
  - `test_sha256_stable_across_runs_and_row_order`
  - `test_holdout_refuses_open_without_spec_hash`
  - `test_holdout_open_writes_trials_entry`
  - `test_holdout_second_open_with_different_spec_hash_raises_HoldoutSpent`
  - `test_holdout_files_hash_unchanged_since_R1`
- **`test_screen.py`:**
  - `test_screen_cost_model_handworked_example`
  - `test_taker_fee_0059pct_per_side`
  - `test_slippage_2bp_per_taker_fill`
  - `test_gap_stop_fills_at_worse_of_stop_and_open_plus_10bp`
  - `test_funding_charged_to_paying_side_only`
  - `test_integer_contracts_floor`
  - `test_fill_reference_is_next_bar_open_capped_at_entry_price_cap`
  - `test_no_decision_on_flagged_bar`
  - `test_funding_guard_10min_before_nfr`
  - `test_screen_does_not_import_deltabot_strategy` (AST)
- **`test_lookahead.py`:**
  - `test_truncation_invariance` (500 cut points per symbol; decisions up to t identical on `data[:t]` and `data[:t+k]`)
  - `test_shifted_signal_degrades` (+1 bar degrades moderately; −1 bar "cheat" improves sharply; honest within 20% of cheat ⇒ suspect leak)
  - `test_random_walk_null_has_no_edge`
- **`test_walkforward.py`:**
  - `test_windows_12m_train_3m_test_non_overlapping_tests`
  - `test_grid_at_most_3_params_by_3_values`
  - `test_every_run_appended_with_spec_param_dataset_git_hashes`
  - `test_dirty_tree_refuses_to_run`
  - `test_selection_never_reads_test_window`
- **`test_spec.py`:**
  - `test_s1_spec_has_every_mandatory_field`
  - `test_spec_hash_matches_recorded`
- **Timestamp audits:**
  - `test_no_forming_bar_in_dataset`
  - `test_funding_applied_with_ts_le_decision`
  - `test_4h_bar_used_only_after_its_close`
- **Addendum (U-Q4):**
  - `test_research_reads_production_url_only_from_research_toml`
  - `test_overlap_report_metrics`
- **Pipeline validation and overfitting (`stat`; T§5.4–§5.6; G18).** These must be green before `R2_verdict.md` may be called admissible.
  - `test_pipeline_false_positive_rate_le_5pct`: 200 zero-drift GBM paths, volatility matched per symbol; t ≥ 2.0 in ≤ 5% (± 3% binomial).
  - `test_pipeline_power_ge_80pct_planted_edge`: 200 planted-continuation series sized for true t ≈ 3 at the expected OOS n; detected (t ≥ 2) in ≥ 80%.
  - `test_shuffled_time_permutation_pvalue_reported`: 200 block bootstraps of log returns, block length 24–168 h. The shuffled expectancy distribution must be centred ≤ 0 after costs, and the real result's percentile is reported as a p-value.
  - `test_leak_lint_bans_forward_looking_ops` (AST over `research` and `backtest`). Bans `shift(-…)`, `merge_asof(direction="forward"|"nearest")`, `rolling(center=True)`, `bfill`, an unlabelled `resample().last()` feeding a decision, and `.iloc[i+…]` in signal code.
  - `test_trials_started_row_written_before_run_orphans_counted`
  - `test_hypothesis_md_predates_first_trial` (git timestamps)
  - `test_dsr_reported_with_trial_count`
  - `test_pbo_cscv_reported`
- **Fixtures.** Small Parquet fixtures (≤ 500 rows) go in `tests/fixtures/`. Never use `data/` in a unit test. Hypothesis OHLC frames must respect `low ≤ min(o,c) ≤ max(o,c) ≤ high`. A separate strategy generates invalid frames for the QA tests.

## Definition of done / exit gates

- **R1:**
  - Manifests exist for 8 series × {1h, 4h} (funding at 1h).
  - QA reports are produced.
  - The holdout is sealed and `test_holdout_files_hash_unchanged_since_R1` is green.
  - The demo-vs-production overlap report exists.
  - Artifact: `reports/R1.json`.
- **R3:**
  - `S1_SPEC.md` is frozen.
  - `test_s1_spec_has_every_mandatory_field` and the hash test are green.
  - Artifact: `reports/R3.json` with the spec hash.
  - This unblocks `14_strategy`.
- **R2:** delivered **before M5 exits**.
  - `R2_verdict.md` states one of "pass", "fail", "insufficient data" or "inadmissible".
  - It carries the trial count N, the provenance tuple, the DSR and the §5 tests.
  - **Admissibility (G18):**
    - false-positive rate ≤ 5% (± 3%) on 200 zero-drift random walks, and
    - power ≥ 80% on 200 planted-edge series.
  - **Pass criteria** (Verdict B 1–3), all after taker costs and pessimistic fills:
    - Out-of-sample expectancy > 0 with **t ≥ 2.0 on ≥ 100 OOS trades**, pooled over BTC and ETH with the same parameters.
    - OOS Sharpe ≥ 0.5 and ≥ 50% of IS Sharpe.
    - Max drawdown ≤ 20% at 0.75% risk.
    - ≥ 70% of grid neighbours have positive OOS expectancy.
    - The holdout, opened once, has expectancy > 0.
  - **SHOULD, reported:**
    - PBO ≤ 0.5
    - OOS > 0 in ≥ 60% of quarters
    - expectancy > 0 at 1.5× costs
    - the same sign for BTC and ETH
  - If DSR probability < 0.95 while t ≥ 2, say so in the first paragraph.
  - **Coverage:** ≥ 90% line on `screen`, `qa` and `manifest`.
  - **Negative or insufficient verdict:** the judge's scope review (J§3.4) applies. Never tune against the holdout.

## Red flags

- A notebook output cited as evidence.
- `trials.jsonl` has fewer rows than there are distinct param hashes in git history.
- The holdout file was accessed after the seal with no open record.
- QA flags were cleaned.
- The screen and `14_strategy` share a helper.
- A result has no dataset hash.
- A verdict has no trial count.
- Production URLs appear in runtime config.
- The screen credits maker fees.
- Shuffled-time runs are consistently positive. Either the cost model is too kind or a leak survives shuffling; investigate before any verdict.
- A verdict is issued without the pipeline FPR and power tests having run.
- The honest result is within 20% of the −1-bar "cheat" result.

## Out of scope

Anything on the order write path. Authenticated calls. Market-making, scalping or funding-carry research (rejected, J§1.2). Any change to runtime code.

## References

- `../brainstorm/07_judge_final_plan.md`: §1.3–§1.4, §3.4, §4 "00_research", §6 Verdict B
- `../brainstorm/08_tester_strategy.md`: §2.1, §5
- `../brainstorm/10_judge_addendum.md`: G9, G18, §3.4
- `../brainstorm/01_quant_trader_opening.md`: §3 S1, §5
- `../brainstorm/06_quant_trader_signoff.md`: §3.2–§3.4
- `../DELTA_DEMO_BOT_REFERENCE.md`: §2, §4, §7.1, §10.3, §10.4, §16, §22, §24.2
