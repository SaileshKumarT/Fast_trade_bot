# 08 — Tester's Test Strategy

> Author role: Senior Test / QA Engineer (trading systems), fourth agent on the panel.
> Binding input: `07_judge_final_plan.md` (cited **J§x**). Context: `05_joint_proposal.md` (**JP**), `06_quant_trader_signoff.md` (**QT-S**), `DELTA_DEMO_BOT_REFERENCE.md` (cited **§x**), `exchange_tests/` (the existing demo contract suites).
> Scope: how every step, every integration slice and every milestone is proven. This document does not change the judge's design; where testability needs a change, it is proposed in §8 with a fix.
> Words: "MUST" means a gate fails if it is not met; "SHOULD" means a deviation needs a journaled reason (same as J§0).

**State of the project when this was written (2026-11-27).** No step folder exists and the root is not a git repository yet. `.venv` is CPython 3.14.7 with `httpx 0.28.1`, `websockets 17.4` and `requests`; `pytest`, `hypothesis` and `respx` are **not installed yet**. `exchange_tests/` holds four script suites (`Suite.run(id, title, fn)` → `results/*.json`), not pytest suites. Their results files are mostly *summaries*. Only a handful of raw private WS frames are kept (2 `orders`, 1 `user_trades`, 1 `v2/user_trades`), and raw REST error bodies are kept only for the cases the scripts chose to log. A real exchange quirk turned up while reading them: `v2/user_trades` frames carry both `"R"` (reason) and `"r"` (role). Python's case-sensitive JSON parsing is fine, but PowerShell's `ConvertFrom-Json` throws on them. Any tool that is not case-sensitive will corrupt these frames.

---

## 1. Testing philosophy

### 1.1 The two verdicts decide what testing can promise

J§1.3 splits the claims. **Verdict A** (a viable execution bot) is an engineering property: it can be *proven* with tests up to the fidelity of our exchange model, and then *confirmed* on demo. **Verdict B** (a viable trading bot) is a statistical claim: tests can only make it *harder to fool ourselves*. Testing does not prove an edge. It proves that the edge statistic was computed honestly: no look-ahead, every trial counted, the holdout untouched, costs pessimistic, and the backtest identical to the live code. Every layer below says which verdict it serves.

### 1.2 The pyramid

| # | Layer (pytest marker) | Subject | What it CAN prove | What it CANNOT prove | Main tools | Budget per run |
|---|---|---|---|---|---|---|
| L0 | static (`ruff`, `mypy --strict`, `lint-imports`) | All code | Layering, purity (no `time`, `httpx`, `sqlite3` in pure packages), no `float` annotations on money, no untyped holes | Any behaviour | ruff incl. banned-API, mypy, import-linter, custom AST checks | < 30 s |
| L1 | `unit` | One function or class | Specific cases, including every §24 quirk, are handled as written | That no other case breaks | pytest, `ManualClock`, builders from the testkit | < 20 s for all steps |
| L2 | `property` | Pure rules and state machines | An invariant holds over a large, generated input space (rounding, sizing, limiter budgets, state machines) | That the invariant is the *right* one; anything about the real exchange | hypothesis (`@given`, `RuleBasedStateMachine`) | dev 100 / ci 1,000 / gate 10,000 examples |
| L3 | `contract` | Decoders, error mapping, payload builders | We parse and classify exactly what the exchange **sent on the recorded date** | That the exchange has not changed since; behaviours never recorded (429, maintenance, liquidation, ADL) | Recorded-payload library (§7.4), respx replay, schema-drift diff | < 10 s |
| L4 | `component` | One package against a double | The package behaves correctly against a modelled exchange: respx, the fake WS server, or `12_sim` | That the model is right. **The sim is a hypothesis about the exchange**, and each behaviour is only as good as its row in `SIM_FIDELITY.md` | `SimExchange`, `websockets.serve` fake server, respx | < 2 min |
| L5 | `integration` | Wired slices I1..I8 | Wiring, ordering, startup/shutdown, permission gating across packages | Real exchange timing; unmodelled faults | `Runtime(mode="sim")`, `SimStreams`, `SimRestAdapter`, subprocess harness | < 5 min (sim) |
| L6 | `chaos` | The full runtime | Fail-closed behaviour under **modelled** faults: kill -9, hangs, drops, storms, skew, maintenance | Faults nobody thought to model | `FaultInjector`, port decorators (§8 G4), `psutil` suspend/kill, virtual time | ≤ 30 min wall for the M7 matrix |
| L7 | `replay` | `Engine.handle` | The core is a pure function of the journal (INV-11), so any incident can be reproduced | That the journal recorded every input that mattered (hence the journal-completeness test, §2.16) | `io.replay`, canonical command hashing, `PYTHONHASHSEED` variation | < 2 min for 10 journals |
| L8 | `live_demo` (opt-in) | Gateway, OMS, safety I/O | Real exchange semantics **on that date**: V1–V6, smoke, soak, scenario suite | Production behaviour; rare events (liquidation, real maintenance, 429) | Live adapters, demo key, fee and order budgets, sweeper (§4) | ≤ $2 fees per run |
| L9 | paper (M8) | Whole bot, paper executor | The data path and decision parity in real time over ≥ 14 days | Anything about fills, protection latency or costs | Journal analytics, `acceptance_m8.py` | 14 calendar days |
| L10 | one-contract demo (M9) | Whole bot | Verdict A in the wild: protection, idempotency, reconciliation, cost model | Edge (demo fills are generous, §16) | Journal + wallet analytics, `acceptance_m9.py` | ≥ 28 days |
| L11 | `stat` | Research and backtest | *Supports* Verdict B: OOS expectancy, robustness, holdout, no look-ahead, trials counted | That the edge exists in the future, or on live books | Walk-forward, bootstrap, shuffled-time, truncation, null models (§5) | ≤ 30 min |

Marker `slow` is orthogonal: any test that takes more than 5 s carries it, whatever its layer.

### 1.3 Principles (binding for every step's tests)

1. **Oracle independence.** A test's expected value must not come from the code under test, or from a formula shared with it. Examples: the fee oracle is the exchange's recorded commission (0.03577878 on 60.642, §10.3), not `fee()`; the S1 oracle is the independent research screen; sizing oracles are the Trader's hand-written `RISK_TABLES.md`. A property test that re-implements the production formula is **tautological** and counts for nothing (red flag in every step).
2. **Time is an input.** No test reads the wall clock, sleeps in real time, or uses unseeded randomness. Pure code receives `now_ns`; I/O code receives a `Clock` **and an async sleeper** (gap G7 in §8). A real `asyncio.sleep` in a non-`slow` test is a defect.
3. **Every §24 quirk has a named test.** Each test is tagged `@pytest.mark.ref("§24.5:limit_price_0")`. A meta-test (`test_quirk_traceability_complete`) parses §24.2, §24.5 and §24.6 of the reference and fails if any row has no tagged test (§2.0).
4. **Safety invariants are tested at three layers**: a property test in the owning package, a stateful test against `12_sim`, and a chaos assertion in the runtime. One layer is never enough for INV-1 to INV-7.
5. **Fail-closed has its own tests.** Every "unknown" branch (unknown code, unknown order state, unknown leg size, unparseable body, missing field) has a test showing that it **blocks or locks**, and never proceeds.
6. **Tests before code** for pure rules, state machines, error classification, payload building and sizing (listed per step). For I/O adapters a spike is allowed, but its tests must exist before the gate.
7. **Evidence is an artifact.** Each gate run writes `reports/gates/<step>_<UTC date>.json` containing the git SHA (clean tree), test counts by marker, coverage, mutation score, hypothesis profile and seed, and the performance numbers. **A gate with no artifact has not passed.**
8. **A flaky safety test is a failing safety test.** Quarantining is forbidden for markers `property`, `chaos` and `replay` and for any test tagged with an INV-id. A flaky test is a nondeterminism bug in the code or in the test, and it must be found.

### 1.4 Global invariant catalogue (test IDs refer to these)

| ID | Invariant | Owner | Tested at |
|---|---|---|---|
| INV-1 | No open position without a confirmed `pending` stop for > 15 s; the A2 re-place is issued at 5 s | 13 (+11 rule) | 11 prop, 13 stateful, 99 chaos, M9 |
| INV-2 | Exactly one pending, reduce-only, `mark_price`-triggered stop per open position, with size == \|position\| | 13 | 13 stateful, 99, M9 |
| INV-3 | Stops only tighten (long: new ≥ old; short: new ≤ old); the only exception is the operator kill CLI | 02, 13 | 02 prop, 13 stateful, 99 |
| INV-4 | No command cancels a protective stop while its position is open (except the flatten path after flat is confirmed) | 11, 13 | 11 model, 13 stateful, 99 chaos |
| INV-5 | No duplicate order: each cid is sent over HTTP at most once; while an intent is UNKNOWN, no new order is sent for it | 13 | 13 stateful, 99 chaos, M9 |
| INV-6 | Every cid is durable in the journal before its HTTP send | 13 io, 03 | 13 component, 99 kill -9 |
| INV-7 | No entry while KillState ≠ NORMAL or any permission predicate is red | 11, 15 | 11 model, 15 prop, 99 chaos |
| INV-8 | The Sizer never rounds up and never exceeds the cap; 0 contracts → `Skip(size_zero)` | 10, 02 | 02/10 prop |
| INV-9 | Money and prices are `Decimal` end to end; no float reaches a payload | 01, 02 | L0 + 02 prop |
| INV-10 | A payload never carries both `product_id` and `symbol`, never a price on a market order; prices are > 0 and on tick | 02 | 02 prop, 04 contract |
| INV-11 | The same journal gives the same command stream (byte-identical) | 15 | 15 replay, every slice |
| INV-12 | Account and execution events are never dropped by conflation, and never wait behind market events by more than one `handle` call | 15 | 15 prop |
| INV-13 | `LOCKED` persists across restarts and leaves only by operator unlock | 11, 03 | 03, 11, 99 |
| INV-14 | Write requests are never auto-retried | 04 | 04 unit + AST check |

---

## 2. Per-step test plan

### 2.0 Conventions used in this section

- **File layout per step:** `NN_name/tests/{unit,property,contract,component,live_demo}/test_<module>.py`, plus `tests/conftest.py`. Shared builders, the fake WS server and the payload library live in the testkit (§7.3, gap G1).
- **Names** are the pytest function names to be written. `[pre]` marks tests that MUST be written (red) **before** the production code. `[ref §x]` is the reference tag. `[INV-n]` links to the invariant catalogue.
- **"Done" numbers** use these defaults unless a step overrides them:
  - Pure packages: line coverage ≥ 95%, branch coverage ≥ 90%.
  - `io` modules: line coverage ≥ 85%.
  - `mypy --strict` and ruff: 0 errors, and no new `# type: ignore` without a reason comment.
  - Mutation score, measured with **cosmic-ray** (mutmut 3 does not run natively on Windows; see §7.6): ≥ 85% on the *critical modules* named per step, ≥ 70% on the rest of a pure package. Equivalent mutants are listed in `tests/MUTANTS_ACCEPTED.md` with a reason.
  - Hypothesis profile `gate`: ≥ 10,000 examples per property, `derandomize=True`, and **no suppressed health checks**.
- **Quirk traceability.** `testkit/quirks.py` holds the list of every §24.2 row (#1–#25), every §24.5 "bot must handle" row and every §24.6 code. `test_quirk_traceability_complete` (run from the root) collects all `ref` markers and fails on any uncovered row. At M2 the matrix MUST be ≥ 90% covered, and at M5 it MUST be 100%.

### 2.1 `00_research` — edge evidence

**When.** From day 1, in parallel. TDD on the cost model and the QA flags, because those are what the verdict rests on. The holdout seal and the trial log are written **before the first backtest exists**, so no run can escape them.

**Tests written before code [pre]:** `test_holdout_refuses_open_without_spec_hash`, `test_trials_log_is_append_only_hash_chain`, `test_screen_cost_model_handworked_example`, `test_qa_never_mutates_ohlc`.

**What.**
- `test_download.py` (respx, recorded candle pages):
  - `test_pages_backwards_by_end_in_4000_row_windows` [ref §24.2#1]
  - `test_sorts_ascending_and_drops_forming_bar` [ref §24.2#3]
  - `test_dedups_overlapping_page_boundaries`
  - `test_rejects_12h_resolution_before_request` [ref §24.2#2]
  - `test_start_end_are_seconds_not_ms` [ref §24.2#25]
  - `test_mark_funding_and_index_symbols_accepted`
  - `test_user_agent_sent`
  - `test_resume_after_partial_download_is_idempotent`
- `test_qa.py`:
  - `test_flags_missing_hours`, `test_flags_duplicate_timestamps`, `test_flags_zero_volume`
  - `test_flags_ohlc_violation_high_lt_max_open_close`, `test_flags_low_gt_min_open_close`
  - `test_flags_8sigma_jump_vs_index`, `test_flags_traded_index_divergence_gt_1pct`
  - `test_qa_never_mutates_ohlc` (property: the output OHLC equals the input bit for bit) [pre]
- `test_manifest.py`:
  - `test_sha256_stable_across_runs_and_row_order`
  - `test_holdout_refuses_open_without_spec_hash` [pre]
  - `test_holdout_open_writes_trials_entry`
  - `test_holdout_second_open_with_different_spec_hash_raises_HoldoutSpent`
  - `test_holdout_files_hash_unchanged_since_R1`
- `test_screen.py`:
  - `test_screen_cost_model_handworked_example` (10 trades computed by hand in a CSV fixture) [pre]
  - `test_taker_fee_0059pct_per_side`, `test_slippage_2bp_per_taker_fill`
  - `test_gap_stop_fills_at_worse_of_stop_and_open_plus_10bp`
  - `test_funding_charged_to_paying_side_only`, `test_integer_contracts_floor`
  - `test_fill_reference_is_next_bar_open_capped_at_entry_price_cap`
  - `test_no_decision_on_flagged_bar`, `test_funding_guard_10min_before_nfr`
  - `test_screen_does_not_import_deltabot_strategy` (AST check: independence)
- `test_lookahead.py` [L11], detailed in §5:
  - `test_truncation_invariance` (property: decisions up to bar *t* are identical whether the data ends at *t* or at *t*+500)
  - `test_shifted_signal_degrades`
  - `test_random_walk_null_has_no_edge`
- `test_walkforward.py`:
  - `test_windows_12m_train_3m_test_non_overlapping_tests`
  - `test_grid_at_most_3_params_by_3_values`
  - `test_every_run_appended_with_spec_param_dataset_git_hashes`
  - `test_dirty_tree_refuses_to_run`
- `test_spec.py`: `test_s1_spec_has_every_mandatory_field` parses `S1_SPEC.md` for the J§4.00 list: bar sources, N, EMA length, ATR length, percentile window, 2.5×ATR stop, 3×ATR chandelier, exit length, max hold, cap formula, funding guard, dirty rule, orphan policy, decision timing, "no take-profit leg". It also has `test_spec_hash_matches_recorded`.

**How.** pytest + respx for the downloader. Small Parquet fixtures (≤ 500 rows) live in `tests/fixtures/`; real data stays in `data/` and is never in a unit test. Hypothesis generates OHLC frames that respect `low ≤ min(o,c) ≤ max(o,c) ≤ high`, and a separate strategy generates deliberately invalid frames for the QA tests.

**Done means.**
- R1: the manifests exist; `test_holdout_files_hash_unchanged_since_R1` is green; the QA report has been produced for 8 series × 2 resolutions; the holdout is sealed.
- R3: `test_s1_spec_has_every_mandatory_field` and the hash test are green.
- R2: `R2_verdict.md` carries the trial count, the provenance tuple, and the §5 statistical tests. All screen tests are green, with line coverage ≥ 90% on `screen`, `qa` and `manifest`.

**Red flags.**
- A notebook output cited as evidence.
- `trials.jsonl` has fewer rows than there are distinct `param_hash` values in the git history.
- The holdout file's last-access time is later than the seal while `trials.jsonl` has no open record.
- QA flags have been "cleaned".
- The screen and `14_strategy` share any helper.
- Results without a dataset hash.
- A verdict reported without the number of trials.

### 2.2 `01_foundation` — config, secrets, time, numbers, ids, logging

**When.** First code step. Everything here is tests-first. Git init and the test toolchain (pytest, hypothesis, respx, pytest-asyncio, pytest-cov, pytest-timeout, cosmic-ray, psutil) are pinned in `constraints.txt` in this step. If any of them has no CPython 3.14 Windows wheel, that decision is recorded now and not discovered at step 13.

**[pre]:** every `timeutil` test, `test_D_scientific_notation`, `test_demo_rejects_non_testnet_url`, `test_secret_never_reaches_any_handler`, `test_cid_unique_across_1000_restarts`.

**What.**
- `test_timeutil.py`:
  - `test_from_unix_s`, `test_from_ms`, `test_from_us` (tz-aware UTC)
  - `test_from_iso_with_Z_and_microseconds` (`"2026-11-26T12:19:05.863539Z"`) [ref §24.5:iso_timestamps]
  - `test_parse_order_ts_accepts_us_string_and_iso`
  - `test_parse_order_ts_rejects_ms_ambiguity` (a 13-digit value must not be read as µs)
  - `test_floor_to_resolution_property` (floor ≤ ts < floor + res; idempotent; aligned to the UTC epoch)
  - `test_all_outputs_tz_aware`
- `test_numbers.py`:
  - `test_D_scientific_notation` (`"1.43224E+6"` → `Decimal("1432240")`; `"9.11E+3"`) [ref §24.3:sci_notation]
  - `test_D_from_float_goes_through_str` (`D(0.1) == Decimal("0.1")`)
  - `test_D_none_and_empty`
  - `test_json_loads_parse_float_decimal`
  - `test_json_loads_int_stays_int`
  - `test_json_dumps_compact_no_spaces_decimal_as_string`
  - `test_decimal_canonical_form` (`Decimal("1E+3")` and `Decimal("1000")` serialise identically, which replay byte-identity needs)
  - property `test_dumps_loads_roundtrip`
- `test_config.py`:
  - `test_demo_rejects_non_testnet_url`, parametrised over all three URLs and over lookalikes: `cdn-ind.testnet.deltaex.org.evil.com`, `http://` scheme, the production host, IP literals
  - `test_live_requires_flag_and_live_toml`
  - `test_settings_frozen`
  - `test_secret_not_in_repr_str_dump_json`
  - `test_missing_env_key_is_fatal_config`
  - `test_demo_toml_contains_every_limit_in_J3_J4` (keys enumerated from the plan)
- `test_logging.py`:
  - `test_secret_never_reaches_any_handler`. The secret, the api-key header, the signature and a 64-hex string are placed in the message, in `args`, in `extra`, in a dict, and **inside an exception traceback**. All handlers are captured and grepped.
  - `test_key_fingerprint_is_sha256_prefix_8`
  - `test_logging_nonblocking_with_slow_handler` (caller latency < 1 ms p99 while a handler sleeps)
- `test_ids.py`:
  - `test_cid_len_le_32_property` [ref §24.5:cid_33_chars]
  - `test_cid_charset_alnum`
  - `test_cid_unique_across_1000_restarts` (`run_id` and `start_seq` taken from a fake journal)
  - `test_run_id_overflow_raises_not_wraps`
- `test_clock.py`: `test_manual_clock_monotonic_never_decreases`, `test_manual_clock_jump_forward_wall_and_monotonic_independent` (needed for the sleep and clock-jump chaos tests).
- Repo checks (`tests/repo/`): `test_git_repo_exists_and_clean_at_gate`, `test_constraints_all_pinned_exact`, `test_gitignore_covers_var_data_env`.

**Done means.** All of the above are green. Coverage: 100% line on `numbers`, `timeutil` and `ids`. Mutation ≥ 90% on the critical modules `numbers`, `timeutil` and `ids`. mypy strict 0 errors. `scripts/dev_install.ps1` succeeds on a clean venv clone in < 5 min.

**Red flags.**
- The redaction test only checks `record.msg`.
- `datetime.now()` appears outside `RealClock`.
- Toolchain wheels are "to be sorted later".
- `.env` is read anywhere except `load_settings`.

### 2.3 `02_domain` — contracts and pure rules

**When.** Immediately after 01. This is the most tests-first step in the project: the Trader signs the rules (`TargetRisk`, bar rules, `validate_stop_amend`) **as test tables**, before the implementation exists.

**[pre]:** every test in `test_contracts`, `test_fees`, `test_validation` and `test_payload`, plus `test_classify_every_documented_code`.

**What.**
- `test_fees.py`:
  - `test_fee_reproduces_exchange_commission_0_03577878_on_60_642` (exact to 8 dp; the oracle is §10.3, not the formula)
  - `test_gst_factor_1_18_applied_once`
  - `test_maker_vs_taker`
  - `test_round_trip_cost`
  - `test_funding_payment_sign` (long pays a positive rate)
  - `test_funding_zero_rate`
- `test_contracts.py`:
  - property `test_contracts_for_risk_never_exceeds_budget` [INV-8]
  - property `test_contracts_for_risk_returns_0_not_1_when_budget_below_one_contract` [INV-8]
  - `test_per_contract_risk_includes_cv`
  - `test_pnl_long_short_sign`
  - property `test_round_price_never_more_aggressive_than_intended`: a passive buy rounds down; a passive sell rounds up; an aggressive cap never moves beyond the cap
  - `test_round_price_matches_exchange_truncation_54586_87` [ref §24.5:off_tick_truncated]
  - property `test_round_price_result_on_tick`
- `test_validation.py`, parametrised over the §24.5 dangerous inputs:
  - `test_rejects_price_zero` [ref §24.5:limit_price_0], `test_rejects_negative_price`, `test_rejects_off_tick`
  - `test_rejects_symbol_and_product_id` [ref §24.5:id_wins]
  - `test_rejects_price_on_market_order` [ref §24.5:market_with_price]
  - `test_rejects_limit_beyond_5pct_of_mark` (3× mark case) [ref §24.5:3x_mark]
  - `test_rejects_stop_beyond_15pct`
  - `test_rejects_stop_wrong_side_of_mark` [ref §24.6:immediate_execution_stop_order]
  - `test_rejects_size_0`, `test_rejects_size_1_5`, `test_rejects_size_above_position_size_limit`
  - `test_rejects_tif_fok`
  - `test_rejects_post_only_on_ioc`
  - `test_rejects_exit_without_reduce_only`
  - `test_rejects_cid_33_chars`
  - property `test_validate_accepts_every_generated_valid_intent` (guards against over-rejection)
- `test_stop_amend.py`:
  - `test_long_tighten_ok`, `test_long_loosen_rejected`, `test_short_tighten_ok`, `test_short_loosen_rejected`
  - `test_equal_level_is_noop_not_violation`
  - property `test_tighten_only` over random sequences of amends [INV-3]
- `test_payload.py`:
  - properties `test_never_both_id_and_symbol`, `test_no_price_on_market`, `test_prices_are_strings_on_tick`, `test_size_is_int`, `test_payload_json_contains_no_float_token` (serialise, then scan) [INV-9, INV-10]
  - `test_bracket_trigger_method_mark_price`
  - `test_trailing_sign_rule`
  - `test_no_take_profit_fields_emitted`
- `test_errors.py`:
  - `test_classify_every_documented_code` (parametrised over the full §12.3 list, §12.4, §12.5 and §24.6; none may be `UNEXPECTED`)
  - `test_fatal_config_set` (`invalid_api_key`, `Signature Mismatch`, `UnauthorizedApiAccess`, `ip_not_whitelisted_for_api_key`, CDN 403)
  - `test_expired_signature_is_clock`
  - `test_429_rate_limit`, `test_5xx_transient`, `test_503_maintenance`
  - `test_already_done_set`
  - `test_unknown_code_is_unexpected`
  - `test_operator_codes_file_can_classify_unexpected_only` (an operator file may not downgrade a FATAL code)
  - `test_error_codes_md_in_sync_with_classify`
- `test_bars.py`:
  - `test_new_cst_finalises_previous`
  - `test_final_if_next_bar_present`
  - `test_final_if_fetched_after_close_plus_5s_and_ohlc_equal`
  - `test_not_final_if_ohlc_differs`
  - `test_ws_bar_fallback_only_if_continuous`
  - `test_dirty_if_overlaps_maintenance_or_gap_gt_60s`
  - `test_forming_bar_boundary_exact_microsecond`
- `test_types_events.py`:
  - `test_all_types_frozen_and_slotted`
  - `test_event_union_closed` (a `match` with `assert_never` over every subclass)
  - `test_every_event_has_recv_ns`
  - `test_command_union_closed`
  - `test_strategy_protocol_conformance_with_dummy`

**How.** stdlib plus hypothesis. The strategies live in `testkit.strategies`: `instruments()` with demo-realistic tick sizes (0.1, 0.05, 0.01) and contract values (0.001 BTC, 0.01 ETH), `prices(inst)`, `intents(inst, mark)`, and `amend_sequences(side)`. Oracles for the properties are written as inequalities, never as the production formula.

**Done means.**
- Every property passes ≥ 10,000 examples with 0 failures under the `gate` profile.
- The fee test is exact to 8 dp.
- 0 `UNEXPECTED` codes among the documented codes.
- Coverage: 100% line and ≥ 95% branch.
- Mutation ≥ 90% on `contracts`, `fees`, `validation`, `payload` and `errors.classify`.
- The Trader's signature on the three tables is committed as `tests/SIGNOFF.md`.

**Red flags.**
- `assume()` discards more than 20% of examples.
- Health checks are suppressed.
- A property computes its expectation with `contracts_for_risk` itself.
- `ERROR_CODES.md` is hand-edited.
- New codes are added to `classify` without a `ref` test.

### 2.4 `03_journal` — durable write-ahead journal

**When.** After 02. The kill-during-write harness is built first, because it is the gate and it is fiddly on Windows.

**[pre]:** `test_kill_during_write_100`, `test_append_durable_resolves_after_commit`, `test_cid_counter_never_repeats_across_restarts`.

**What.**
- `test_journal.py`:
  - `test_append_returns_strictly_increasing_seq`
  - `test_append_is_nonblocking` (caller p99 ≤ 50 µs with a slow disk simulated by a writer-thread delay)
  - `test_append_durable_resolves_after_commit` (verified through a second connection)
  - `test_append_order_preserved_between_append_and_append_durable`
  - `test_replay_byte_identical` (serialised bytes equal)
  - `test_decimal_roundtrip_exact_through_journal`
  - `test_new_run_increments_run_id`
- `test_crash.py` (`slow`, subprocess):
  - `test_kill_during_write_100`. A child process writes records in a loop and reports every acknowledged durable seq over a pipe. The parent calls `Popen.kill()` (TerminateProcess) at a uniform-random 0–200 ms, 100 times. After each kill it checks `PRAGMA integrity_check == "ok"`, that every acknowledged durable seq is present, and that there is no gap below the last acknowledged durable seq. [INV-6]
  - `test_cid_counter_never_repeats_across_restarts` (1,000 reopen cycles, plus 20 with a real process kill)
  - `test_locked_survives_restart` [INV-13]
- `test_store.py`:
  - `test_insert_fill_duplicate_returns_false`
  - `test_last_stop_level_latest`
  - `test_strategy_context_roundtrip`
  - `test_error_registry_add_keeps_full_body`
- `test_heartbeat.py`:
  - `test_heartbeat_readable_by_other_process_while_writing` (WAL, a separate process)
  - `test_clean_stop_marker`
- `test_rollover.py`:
  - `test_market_segments_roll_daily_compressed`
  - `test_account_and_control_records_never_rolled`
  - `test_replay_across_rollover_boundary`
- `test_failure.py`:
  - `test_writer_thread_failure_surfaces_to_append_durable` (read-only directory or full disk is simulated; `append_durable` must raise, so the executor never sends an undurable cid)
  - `test_path_with_spaces_windows`
  - `test_migration_v1_idempotent`
  - `test_jsonl_mirror_equals_db`

**How.** Temporary directories on the **real disk**, never `:memory:` for the durability tests. Subprocess harness in `testkit.proc`.

**Done means.**
- 100/100 kill runs are consistent; 0 cid collisions over 1,000 restarts.
- Replay is byte-identical.
- Performance: `append` caller p99 ≤ 50 µs; `append_durable` p99 ≤ 50 ms on this laptop's SSD, recorded in the gate artifact; ≥ 5,000 non-durable records/s sustained for 60 s.
- Coverage ≥ 90% line.

**Red flags.**
- The kill test raises a Python exception instead of killing the process.
- `synchronous` is lowered in tests "for speed".
- `append_durable` swallows writer errors.
- Replay compares parsed objects instead of bytes.

### 2.5 `04_rest` — signed REST client

**When.** After 02, in parallel with 03, 05, 06 and 07. Signer and error-mapping tests come first; the endpoints follow.

**[pre]:** `test_signer_reproduces_ref_5_2_prehash`, `test_body_signed_is_body_sent`, `test_write_timeout_raises_unknown_outcome_never_retried`, the full error-shape matrix, and `test_limiter_never_exceeds_budgets`.

**What.**
- `test_signer.py`:
  - `test_signer_reproduces_ref_5_2_prehash`
  - `test_path_includes_v2` [ref A02:path_without_v2]
  - `test_query_includes_question_mark_and_preserves_param_order` [ref A02:query_order_mismatch]
  - `test_method_uppercase` [ref A02:lowercase_method]
  - `test_empty_body_signs_empty_string`
- `test_transport.py` (respx; every case is also a `contract` test where a recorded body exists):
  - `test_body_signed_is_body_sent`: capture `request.content` and recompute the signature from the captured bytes
  - `test_user_agent_on_every_request` [ref §24.2#6]
  - `test_fresh_timestamp_per_attempt`
  - Error shapes:
    - `test_json_object_error`, `test_json_string_error`
    - `test_html_403_cdn_is_fatal_config_raw_text_kept` [ref §24.2#6/#7]
    - `test_plain_text_404` [ref §24.2#8]
    - `test_bad_schema_keeps_all_schema_errors` [ref §24.2#9]
    - `test_expired_signature_retried_once_then_ClockSkew` [ref §24.2#5]
    - `test_429_calls_limiter_on_429_with_reset_ms` (headers `X-RATE-LIMIT-RESET: 1234` and missing header → default 1,000 ms)
    - `test_503_maintenance_error`
    - `test_200_success_false_is_error`
    - `test_ticker_result_null_returns_none` [ref §24.2#10]
    - `test_ioc_cancelled_http200_is_not_error` [ref §24.5:ioc_far]
  - Read and write paths:
    - `test_read_500_retried_4_times_backoff_0_5_1_2_4` (virtual sleeper)
    - `test_write_500_raises_unknown_outcome_no_retry` [INV-14]
    - `test_write_read_timeout_raises_unknown_outcome_never_retried` [INV-14]
    - `test_write_connect_error_is_unknown_outcome` (conservative: resolving by cid is cheap)
    - `test_no_retry_wrapper_on_write_paths` (AST check over `endpoints.py`)
- `test_limiter.py`:
  - hypothesis stateful `test_limiter_never_exceeds_budgets` (≤ 50 weight in any 1 s window and ≤ 18,000 in any fixed 300 s window, under arbitrary interleavings of lanes and weights)
  - `test_lane_priority_emergency_cancel_order_read`
  - `test_on_429_freezes_all_lanes_except_emergency_for_reset_plus_jitter`
  - `test_weights_match_ref_13_table`
  - `test_no_starvation_of_read_lane_under_order_load` (bounded wait)
- `test_skew.py`:
  - `test_midpoint_formula`
  - `test_uses_request_in_time_header_us`
  - `test_ignores_response_without_header_cached`
  - `test_skew_from_expired_signature_context`
- `test_endpoints.py`:
  - `test_candles_sorted_ascending_forming_flagged`
  - `test_candles_rejects_12h`
  - `test_fills_page_size_le_50`
  - `test_ids_chunked_by_10` [ref §24.5:max_10_product_ids]
  - `test_order_by_cid_not_found_http400_returns_none` [ref §24.6:order_not_found]
  - `test_cancel_open_order_not_found_is_already_done`
  - `test_heartbeat_create_requires_default_ttl` [ref §14]
  - `test_heartbeat_ack_raises_if_process_enabled_not_true`, covering the string `"true"`, the bool `true`, the string `"false"`, a missing field, and the message "Heartbeat details not found"
  - `test_amend_uses_put_v2_orders_with_id_product_id_size_stop_price` [ref §24.5:edit_leg]
  - `test_close_all_requires_user_id`
  - `test_risk_limits_breached_context_max_allowed_order_size_parsed`
- `test_sync_client.py`: `test_sync_and_async_produce_identical_headers_for_same_inputs`, `test_sync_error_mapping_identical`.
- `live_demo/test_rest_live.py`: `test_check_auth`, `test_smoke_order_far_post_only_lookup_cancel` (×3, ends with 0 open orders), `test_skew_measurement_within_1s`.

**How.** respx routes built from recorded bodies (`testkit.payloads.rest`). A virtual sleeper is injected into the transport. `httpx.MockTransport` is used for the sync client.

**Done means.**
- Every row of the error-shape matrix is green.
- Limiter property: 10,000 examples, 0 violations.
- Demo smoke 3/3 consecutive, 0 orders left.
- Mutation ≥ 85% on `signer`, `transport` error mapping and `limiter`.
- Performance: sign ≤ 50 µs p99; transport overhead excluding network ≤ 2 ms p99.

**Red flags.**
- The body is serialised twice.
- `params=` dict handed to httpx (query order then becomes httpx's).
- Any `retry` on `place`, `amend` or `cancel_all`.
- Tests that pass only because respx ignores headers.
- The limiter is tested only in real time.

### 2.6 `05_ws` — WebSocket lifecycle and decoders

**When.** After 02. The decoders are tests-first from recorded payloads. **Before** the decoders are written, a payload-capture session (gap G2) MUST enlarge the library.

**[pre]:** `test_every_recorded_payload_decodes`, `test_orders_delete_fill_vs_cancel`, `test_user_trades_case_sensitive_R_and_r`, `test_whole_message_reject_detected`.

**What.**
- `test_decode_public.py`:
  - `test_every_recorded_payload_decodes` (parametrised over the library)
  - `test_spot_price_numeric_p_null_ts_uses_recv_ns` [ref §24.2#14]
  - `test_candlestick_has_cst` [ref §24.2#15]
  - `test_ob_l1_sizes_scientific_notation`
  - `test_mark_price_explicit_MARK_symbol`
  - `test_system_status_events`
  - `test_unknown_fields_ignored`
  - `test_unknown_channel_logged_not_raised`
- `test_decode_private.py`:
  - `test_orders_id_field_is_id` [ref §24.5:id_not_order_id]
  - `test_orders_delete_fill_vs_cancel_by_state_and_reason` [ref §24.5:delete_action]
  - `test_user_trades_s_string_to_Decimal` [ref §24.5:s_string]
  - `test_user_trades_case_sensitive_R_and_r` (`R`=reason, `r`=role; a dict-merging or case-folding bug would swap them)
  - `test_positions_delete_size0_liq_null`
  - `test_snapshot_replace_actions`
  - `test_margins_frequent_update`
  - `test_legacy_verbose_payload_on_private_rejected_or_ignored` [ref §24.2#19/#20]
- `test_connection.py` (fake server):
  - Lifecycle:
    - `test_enable_heartbeat_sent_first`
    - `test_15s_receive_watchdog_triggers_reconnect` (virtual time) [ref §24.2#12]
    - `test_auth_before_subscribe`
    - `test_auth_failures_fatal_except_request_expired_and_ise`
    - `test_request_expired_retried_once`
  - Subscriptions:
    - `test_one_channel_per_subscribe_message`
    - `test_subscription_error_detected`
    - `test_whole_message_reject_detected` [ref §24.2#16]
    - `test_all_forbidden_for_mark_price_and_ticker_at_construction` [ref §24.2#17/#18]
    - `test_first_data_10s_alarm_for_silent_symbol` (NOPEUSD case) [ref §24.3:silent_symbols]
    - `test_resubscribe_identical_set_after_reconnect`
  - Reconnect and resilience:
    - `test_backoff_1_2_4_to_60_with_bounded_jitter`
    - property `test_connect_budget_le_120_per_5min`
    - `test_server_close_codes_1000_1006_1011_reconnect`
    - `test_abrupt_tcp_reset_reconnects`
    - `test_half_open_socket_detected_by_watchdog` (the server stops sending but keeps TCP open)
    - `test_every_state_transition_emits_ConnectionState`
    - `test_slow_on_event_does_not_drop_frames_silently`
- `test_seq.py`:
  - `test_gap_emits_SequenceGap`
  - `test_reset_after_maintenance_finished_not_gap`
  - `test_duplicate_seq_ignored`
  - `test_out_of_order_seq_flagged`
  - `test_per_symbol_se_tracking`
- `live_demo/test_ws_live.py`:
  - `test_ws_soak_30min_3_forced_disconnects` (`live_demo`, `slow`): 0 lost subscriptions, each reconnect reaches LIVE in ≤ 10 s, ≤ 120 connects
  - `test_private_auth_live`

**How.** `testkit.fake_ws.FakeDeltaWs` (based on `websockets.serve`) is a **scriptable hostile server**. It can delay or omit heartbeats, reject whole messages, send per-channel errors, close with any code, half-open the socket, and replay a recorded frame sequence. Decoders are tested as pure functions with no socket.

**Done means.**
- 100% of the library decodes. The library MUST hold at least one frame per v1 channel (J§3.7.7) and per action (snapshot, create, update, delete).
- Every fake-server test is green.
- The 30-minute soak passes.
- Mutation ≥ 85% on the decoders and `SeqTracker`.
- Performance: decode ≥ 10,000 frames/s (demo peak is about 15/s, §24.4, so this is a regression guard, not a need).

**Red flags.**
- Decoders tested only on hand-written frames.
- A fake server that is always polite.
- `"all"` appears anywhere in subscription code.
- The soak run with the watchdog disabled.

### 2.7 `06_market_data` — the market view

**When.** After 02, in parallel. `ClosedBarResolver` is the purest place for TDD, because J§3.3 is already an executable specification. Write one failing test per rule (1–7) first.

**[pre]:**
- one test per J§3.3 rule
- the freshness boundary tests
- `test_exactly_one_outcome_per_bar`

**What.**
- `test_market_state.py`
  - `test_mark_fresh_at_5_999s_stale_at_6_001s`
  - `test_ob_l1_fresh_at_9_999s_stale_at_10_001s` (J§3.7.2: an unchanged `ob_l1` publishes only every ≤ 5 s)
  - `test_age_uses_recv_ns_not_exch_ts`
  - `test_older_exch_ts_quote_ignored`
  - `test_index_divergence_1pct_boundary`
  - `test_funding_rate_and_next_ts`
  - `test_quote_none_before_first_data`
- `test_product_status.py`
  - `test_trading_status_cycle_operational_cancel_only_post_only_operational` [ref §15]
  - `test_maintenance_window_parsed`
  - `test_auction_ended_bars_counts_only_clean_closed_bars`
  - `test_system_status_values`
- `test_bar_assembler.py`
  - `test_new_cst_emits_BarRolled_once`
  - `test_duplicate_candle_tick_no_double_roll`
  - `test_stale_cst_after_newer_ignored`
  - `test_reconnect_inside_hour_sets_continuous_false`
  - `test_gap_gt_60s_sets_dirty`
  - `test_bar_spanning_maintenance_dirty`
- `test_closed_bar_resolver.py`
  - Rule 1:
    - `test_rolled_fetches_traded_and_MARK_series`
    - `test_quiet_market_timer_emits_rolled_at_close_plus_10s`
  - Rule 2:
    - `test_fetch_window_start_minus_3res_end_plus_2res`
    - `test_retry_schedule_5_15_30_60_90`
  - Rule 3:
    - `test_final_when_next_bar_present`
    - `test_final_when_fetched_ge_close_plus_5s_and_ohlc_equal`
    - `test_not_final_when_ohlc_differs_by_1_tick`
  - Rule 4:
    - `test_deadline_90s_uses_continuous_ws_bar`
    - `test_deadline_90s_skips_noncontinuous_with_BarSkipped_reason`
  - Rule 5:
    - `test_crosscheck_gt_1_tick_logged`
    - `test_fourth_mismatch_in_utc_day_alerts_counter_resets_at_midnight`
  - Rule 6:
    - `test_4h_boundaries_00_04_08_12_16_20`
    - `test_4h_never_aggregated_from_1h`
  - Rule 7:
    - `test_dirty_bar_carries_no_entry_flag`
  - Robustness:
    - `test_late_REST_bar_after_skip_does_not_produce_second_decision`
    - `test_duplicate_ClosedBarFetched_idempotent`
    - `test_bar_at_utc_midnight`
- `test_resolver_property.py`
  - `test_exactly_one_outcome_per_bar`. Hypothesis generates any interleaving of `BarRolled`, `ClosedBarFetched` (complete / missing the next bar / OHLC-different / empty / error), `Tick`, reconnects and gaps. For every bar start the resolver MUST yield **exactly one** of a final `Bar` or `BarSkipped`. It must never yield zero, never two, and never a decision after the deadline.
- `test_bar_history.py`
  - `test_warmup_sorted_ascending_forming_dropped`
  - `test_live_bar_dedup_against_warmup_overlap`
  - `test_ring_capacity_300`
- `live_demo/test_bar_parity_probe.py` (`slow`): wraps `scripts/bar_parity_probe.py` for 24 h.

**How.** Pure-function tests driven by `ManualClock` timestamps. The candle sequences come from two sources:
- the recorded library;
- the testkit's `BarScript` DSL, for example `"13:00:00.3 newcst; 13:00:05 fetch(next=yes)"`.

**Done means.**
- `test_exactly_one_outcome_per_bar` passes at 10,000 examples.
- Freshness flips on the first 1 Hz tick after its threshold (≤ 1 s).
- Probe: 24/24 bars equal per series × 4 series, or every mismatch carries a journaled gap id.
- Mutation ≥ 90% on `ClosedBarResolver`.
- `MarketState.apply` p99 ≤ 20 µs.

**Red flags.**
- The resolver reads a clock instead of `now_ns`.
- The probe report says "explained" with no gap id.
- A skipped bar later produces a decision.

### 2.8 `07_account_state` — the exchange's view of us

**When.** After 02. The §24.5 market-buy sequence is the specification. Write it as a fixture first.

**[pre]:**
- `test_market_buy_all_causal_orderings_converge`
- `test_duplicate_fill_ignored`
- `test_event_for_unacked_cid_accepted`

**What.**
- `test_sequences.py`
  - `test_market_buy_ws_before_rest` [ref §24.5:ws_before_rest]
  - `test_market_buy_rest_before_ws`
  - property `test_market_buy_all_causal_orderings_converge`. Hypothesis permutes the 7 WS events and the REST ack, keeping only per-channel order. The final state MUST be identical for every permutation.
  - `test_ioc_partial_fill_then_cancel_remainder`
  - `test_delete_before_create_out_of_order`
  - `test_bracket_entry_sl_leg_visible_as_pending`
- `test_apply.py`
  - `test_event_for_unacked_cid_accepted`
  - `test_snapshot_replaces_delta_applies`
  - `test_empty_snapshot_clears_orders`
  - `test_duplicate_fill_ignored`
  - property `test_apply_fills_twice_equals_once`
  - `test_position_source_priority_rest_over_ws_over_po` [ref §10.6]
  - `test_positions_delete_size_0_is_flat`
  - `test_pending_stops_only_pending_reduce_only_stops`
  - `test_unknown_fields_ignored`
- `test_anomalies.py`
  - `test_se_reset_after_maintenance_finished_not_anomaly`
  - `test_mid_session_se_gap_is_anomaly`
  - `test_fill_for_unknown_order_is_anomaly_not_crash`
  - `test_position_change_without_fill_is_anomaly`

**Done means.**
- The ordering property passes at 10,000 examples.
- Line coverage ≥ 95%.
- Mutation ≥ 85% on `apply`.
- I3: `AccountState` == REST after the manual round trip.

**Red flags.**
- State keyed only by exchange order id, so events that arrive before the ack are lost.
- Anomalies raised as exceptions.
- Snapshots merged instead of replaced.

### 2.9 `08_portfolio` — our books

**When.** After 07. The Trader builds the golden ledger (`golden_ledger.csv`, `golden_equity.csv`) in a spreadsheet **before** the code. That spreadsheet is the oracle.

**[pre]:** every `test_metric_*`, plus `test_day_pnl_mtm_includes_unrealised_fees_funding` and `test_provisional_fee_finalised_from_commission`.

**What.**
- `test_portfolio.py`
  - Realised PnL and fees:
    - `test_open_close_long_realised_pnl`
    - `test_open_close_short_realised_pnl`
    - `test_partial_fill_vwap`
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
- `test_metrics_golden.py`: one test per QT-S §3.1 metric
  - `test_metric_r_multiple`
  - `test_metric_expectancy_and_tstat`
  - `test_metric_hit_rate_payoff`
  - `test_metric_sharpe_sortino_daily_sqrt365`
  - `test_metric_maxdd_time_under_water`
  - `test_metric_implementation_shortfall_sign`
  - `test_metric_stop_slippage_sign`
  - `test_metric_fee_ratio`
  - `test_metric_maker_share`
  - `test_metric_funding_pnl_R`
  - `test_metric_live_sim_ratio`
  - `test_metric_protection_coverage_intervals`
  - `test_metrics_exclude_exerciser`
- `test_metrics_edge.py`
  - `test_tstat_n_lt_2_returns_none_not_inf`
  - `test_sharpe_zero_variance_none`
  - `test_empty_ledger`
- `test_conservation.py` (component, with `12_sim`)
  - property `test_equity_change_equals_sim_wallet_change`
- `live_demo/test_portfolio_live.py`
  - `test_round_trip_equity_equals_wallet_delta_1e_6`
  - `test_fees_equal_commission_transactions_with_gst`

**Done means.**
- Golden tests 100% green.
- Conservation property passes at 10,000 examples.
- Demo round trip agrees within 1e-6.
- `test_metrics_md_in_sync` is green.
- Mutation ≥ 85%.

**Red flags.**
- Sharpe computed on per-trade returns.
- GST applied twice.
- `16` or `17` re-implement a metric instead of importing it (an AST check catches this).

### 2.10 `09_reconciler` — truth reconciliation

**When.** After 07 and 08. Write the fault generator before `diff`.

**[pre]:**
- the five fault-class tests
- `test_zero_false_positives_1000_interleavings`
- `test_incomplete_remote_snapshot_never_repairs`

**What.**
- `test_diff.py`
  - One test per drift case:
    - `test_missing_fill_detected`
    - `test_phantom_local_order_detected`
    - `test_unknown_remote_order_detected`
    - `test_position_drift_detected`
    - `test_orphan_stop_with_flat_position_detected`
    - `test_wallet_drift_detected`
    - `test_stop_size_ne_position_detected`
  - In-flight cid window:
    - `test_inflight_cid_younger_10s_ignored`
    - `test_inflight_cid_older_10s_counted`
- `test_policy.py`
  - `test_acts_only_after_2_consecutive_reports`
  - `test_transient_diff_adopts_remote`
  - `test_orphan_stop_flat_emits_CancelOrder`
  - `test_persistent_position_mismatch_LOCKED`
  - `test_never_cancels_stop_while_position_open` [INV-4]
  - `test_remote_stop_looser_than_journal_alerts`
  - `test_incomplete_remote_snapshot_never_repairs` [fail-closed: a failed sub-fetch must not be treated as "no orders", which would wipe local state]
- `test_fault_injection.py` (component with `12_sim`)
  - `test_each_fault_class_detected_within_2_cycles`: 5 classes × 50 seeds
- `test_false_positives.py`
  - property `test_zero_false_positives_1000_interleavings`. The true history comes from `SimExchange`. The observation schedule interleaves WS delivery with 0–3 s latency, REST snapshots taken mid-flight, and in-flight commands on both sides of 10 s. Whenever the truth converges within 10 s, the policy MUST emit no repair and no LOCK.
- `test_fetcher.py`
  - `test_weight_per_cycle_le_25_for_2_products` (limiter spy; expected 3 + 2×3 + 3 + 10 = 22)
  - `test_fills_cursor_advances_no_double_count`
  - `test_partial_failure_marks_incomplete`
- `test_triggers.py`
  - `test_reconcile_requested_on_each_trigger`, parametrised over: 45 s timer, reconnect, `SequenceGap`, `OrderUnknown`, `UNEXPECTED` code, loop stall, `maintenance_finished`

**Done means.**
- 250/250 faults detected in ≤ 2 cycles.
- 0 false positives over 1,000 interleavings (10,000 at M7).
- Weight ≤ 25 per cycle.
- Mutation ≥ 90% on `diff` and `ReconcilePolicy`.

**Red flags.**
- The generator never produces in-flight orders.
- The policy acts on a single report.
- An incomplete fetch is treated as empty.

### 2.11 `10_risk` — Sizer and per-trade checks

**When.** After 08. The Trader writes `RISK_TABLES.md` as CSV rows **before** the code. Each row becomes a parametrised test.

**[pre]:** all table rows, plus `test_never_rounds_up`.

**What.**
- `test_sizer_tables.py` (≥ 40 rows)
  - `test_198_equity_2pct_btc_stop_skips_size_zero`
  - `test_cap_1_contract_during_M8_M9`
  - `test_loss_streak_halving_after_6_until_next_winner`
  - `test_audit_size_at_reference_equity_10000_journaled`
  - `test_direction_0_produces_exit_plan`
- `test_sizer_property.py`
  - `test_never_rounds_up` [INV-8]
  - `test_size_monotone_in_equity`
  - `test_size_nonincreasing_in_stop_distance`
  - `test_size_le_cap`
- `test_checks.py`
  - Entry gates:
    - `test_cost_hurdle_boundary_14_99_vs_15_01_pct`
    - `test_entry_cap_band_2pct`
    - `test_stop_band_15pct`
    - `test_liquidation_buffer_3x_at_5x_isolated`
  - Exposure limits:
    - `test_gross_notional_le_3x_equity`
    - `test_per_symbol_le_2x`
    - `test_correlated_btc_eth_1_5R_skips_second`
    - `test_one_position_per_symbol_per_strategy`
    - `test_no_pyramiding`
    - `test_no_entry_onto_orphan`
  - Funding and margin:
    - `test_available_balance_covers_margin_plus_fees`
    - `test_funding_guard_blocks_paying_side_allows_receiving_side`
  - Exits:
    - `test_exits_bypass_hurdle_bands_daily_block`
    - `test_exits_never_bypass_runaway_guard`
- `test_runaway.py`
  - `test_10_per_minute_ok_11th_LOCKED`
  - `test_sliding_window`
  - `test_3_identical_rejects_LOCKED`
  - `test_alternating_rejects_not_identical`
- `test_composition.py`
  - property `test_every_Approved_plan_passes_validate_intent`
  - `test_every_skip_reason_enumerated`

**Done means.**
- 100% of the Trader table tests are green.
- The properties pass at 10,000 examples.
- Mutation ≥ 90% on the Sizer and `RiskChecks`.

**Red flags.**
- Table rows generated from the implementation's own output.
- Decimal values compared with a float tolerance.
- A check with no boundary test.

### 2.12 `11_safety` — permission, KillState, kill CLI, DMS, watchdog

**When.** After 08. `SAFETY_STATES.md` is written as a machine-readable table, and the model-based test **loads it as the model**. That test exists before `KillStateMachine` does.

**[pre]:**
- `test_kill_state_machine_matches_model`
- `test_each_predicate_alone_blocks_entries`
- `test_no_transition_cancels_protective_stop`
- the NakedPositionRule timeline

**What.**
- `test_permission.py`
  - `test_each_predicate_alone_blocks_entries`. Parametrised over **every** J§5.4 predicate (≈ 22). Exactly one predicate is red; entries MUST be False, and the reasons MUST name that predicate.
  - `test_all_green_allows_entries`
  - `test_exits_allowed_while_entries_blocked`
  - `test_disrupted_cancel_only_blocks_exits`
  - `test_disrupted_post_only_allows_only_stops`
  - `test_recovery_requires_clean_reconcile_after_fault`
  - property `test_evaluate_deterministic`
- `test_kill_state.py`
  - `RuleBasedStateMachine` `test_kill_state_machine_matches_model`. The rules are: every trigger, `day_rollover`, `operator_unlock`, and `restart` (persist and reload).
  - Loss-limit transitions:
    - `test_day_stop_at_minus_2_5_not_minus_2_4999`
    - `test_day_stop_clears_only_at_00_utc`
    - `test_day_stop_survives_reconnect_and_restart`
    - `test_minus_4_flattening_then_LOCKED_on_flat`
    - `test_dd_12_LOCKED`
  - Other lock triggers:
    - `test_liquidation_or_adl_fill_LOCKED`
    - `test_LOCKED_leaves_only_by_unlock` [INV-13]
    - `test_rollover_during_FLATTENING_no_reset`
  - Protection:
    - `test_no_transition_cancels_protective_stop` [INV-4], checked at every step
  - Coverage: a custom collector MUST visit 100% of the (from, trigger) table rows, and MUST show that every illegal pair is a no-op.
- `test_naked_rule.py`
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
  - Cancel-only markets and timing:
    - `test_cancel_only_alerts_every_60s_and_locks`
    - property `test_actions_at_exact_offsets` [INV-1]
- `test_unknown_code_policy.py`
  - one test per J§3.5 row
  - `test_same_code_twice_24h_LOCKED`
  - `test_any_3_codes_24h_LOCKED`
  - `test_window_slides_at_24h_plus_1s`
  - `test_cooling_off_4_closed_bars`
  - `test_cooling_off_clears_only_if_resolved_and_clean_reconcile`
- `test_kill_cli.py`
  - `test_default_body_cancel_limit_only`: asserts `cancel_stop_orders` and `cancel_reduce_only_orders` are both false
  - `test_flatten_reduce_only_close_then_cancel_all`
  - `test_unlock_writes_OperatorCommand`
  - `test_runs_without_bot`
  - `test_refuses_live_env`
- `test_dms.py` (virtual time)
  - `test_off_never_creates`
  - `test_armed_10s_ttl_30s`
  - `test_armed_long_30s_ttl_180s`
  - `test_no_ack_when_liveness_older_5s`
  - `test_process_enabled_false_blocks_entries`
  - `test_ttl0_after_entries_cancelled_on_shutdown`
  - `test_dms_thread_never_calls_engine`
- `test_watchdog.py` (subprocess)
  - Action conditions:
    - `test_stale_60s_no_marker_pid_gone_cancels_limit_only`
    - `test_clean_marker_stands_down`
    - `test_bot_alive_no_action`
  - Never touches stops:
    - `test_bodies_never_cancel_stops`. Run every code path, capture every outgoing body, and assert that `cancel_stop_orders` is never true.
  - Watching the watchdog:
    - `test_writes_own_heartbeat`
    - `test_bot_alerts_watchdog_stale_120s`
    - `test_12B_stale_watchdog_blocks_entries`
- `live_demo/test_safety_live.py`
  - `test_V6_limit_only_cancel_all_spares_stop_and_reduce_only_limit`
  - `test_dms_create_ack_process_enabled_true`
  - `test_dms_fires_after_stall_throwaway_order`
  - `test_kill_cli_with_bot_stopped`

**Done means.**
- 100% transition coverage.
- 0 stop-cancelling commands over 10,000 machine runs.
- Mutation ≥ 90% on `KillStateMachine`, `PermissionEvaluator`, `NakedPositionRule` and `UnknownCodePolicy`.
- The demo checks pass, and V6 is recorded in §24.

**Red flags.**
- Predicates tested only all-red or all-green.
- DAY_STOP clears on restart.
- The watchdog is only tested in-process.
- The DMS is tested with real sleeps.

### 2.13 `12_sim` — simulated exchange

**When.** Early, right after 02, in parallel with 03–11. `SIM_FIDELITY.md` is written **first**. Each of its rows is (behaviour, § citation, demo status `VERIFIED <date>` / `ASSUMED` / `UNKNOWN`, test name). Every row becomes a *conformance test* whose oracle is the **recorded demo outcome**, never the sim author's belief.

**[pre]:**
- `test_fidelity_rows_all_have_tests`
- the full conformance list below
- `test_same_seed_same_event_stream`

**What.**
- `test_conformance.py`. One test per behaviour; the expected values are taken from `exchange_tests/results` and §24.5.
  - Price and size handling:
    - `test_off_tick_truncated_down_both_sides`
    - `test_post_only_cross_rejected_immediate_execution_post_only`
    - `test_ioc_far_http200_cancelled_order_size_not_available`
    - `test_reduce_only_larger_than_position_fills_position_no_flip`
    - `test_reduce_only_flat_no_position_for_reduce_only`
  - Client order ids:
    - `test_duplicate_open_cid_rejected`
    - `test_cid_reusable_after_close`
  - Brackets and stops:
    - `test_bracket_entry_legs_created_on_fill`
    - `test_bracket_entry_with_position_bracket_order_position_exists`
    - `test_second_position_bracket_bracket_order_exists`
    - `test_amend_leg_via_put_orders_ok`
    - `test_amend_leg_via_put_orders_bracket_open_order_not_found`
    - `test_position_bracket_legs_removed_on_market_close`
    - `test_separate_reduce_only_stops_left_pending_after_market_close` (orphans)
    - `test_stop_wrong_side_immediate_execution_stop_order`
    - `test_stop_triggers_on_mark_not_last`
  - Cancel-all and the Dead Man Switch:
    - `test_cancel_all_limit_only_spares_stops`
    - `test_cancel_all_limit_only_reduce_only_limit_per_V6_flag`
    - `test_dms_cancels_pending_stops_too`
  - Fees, funding and rejections with context:
    - `test_fee_gst_0_03577878`
    - `test_funding_every_8h_sign`
    - `test_risk_limits_breached_context`
    - `test_insufficient_margin_context_fields`
    - `test_max_orders_100`
- `test_event_order.py`
  - `test_market_buy_event_sequence_matches_recorded` (orders create → v2/user_trades → orders delete → user_trades → positions create → margins ×2)
  - `test_ws_before_rest_ack_by_latency_model`
  - `test_rest_before_ws_also_producible`
- `test_fill_model.py`
  - `test_passive_fill_only_on_trade_through_1_tick`
  - `test_gap_stop_worse_of_stop_and_open_plus_10bp`
  - `test_taker_slippage_2bp`
  - `test_backtest_entry_fill_reference_equals_screen_rule` (gap G9)
- `test_leg_sizing_modes.py`
  - `test_v1_mode_filled_size`, `test_v1_mode_order_size`, `test_v1_mode_on_full` (configurable until V1 is answered; see G3)
- `test_fault_injector.py`
  - Write and HTTP faults:
    - `test_write_timeout_after_accept_order_exists_caller_gets_UnknownOutcome`
    - `test_write_timeout_before_accept_order_absent`
    - `test_5xx_storm_window`
    - `test_429_with_reset_header`
  - Stream faults:
    - `test_dropped_ws_message_produces_seq_gap`
    - `test_duplicate_ws_delivery`
    - `test_out_of_order_ws_delivery`
    - `test_feed_disconnect`
  - Market-mode and clock faults:
    - `test_maintenance_status_events_and_503`
    - `test_auction_post_only_no_matching`
    - `test_clock_skew_produces_expired_signature`
    - `test_loop_stall_via_clock`
- `test_determinism.py`
  - `test_same_seed_same_event_stream` (SHA-256 of a 10,000-step run)
  - `test_different_seed_differs`
  - `test_global_random_state_irrelevant`
  - `test_pythonhashseed_0_vs_1_same_hash` (subprocess)
- **Port contract suite** (`testkit.port_contract`). This is one abstract test class, `RestPortContract` / `StreamPortContract`, run against **both** `SimRestAdapter` and respx-backed `DeltaRest`. Both MUST raise the same `DeltaError` subclasses for the same scenario and return the same typed results. This is what makes "the core cannot tell which world it is in" (J§2.3 principle 4) a test rather than a hope.
- `test_adapter_latency.py`: `test_rest_median_230ms_ws_100ms_within_10pct` (seeded, 5,000 samples).
- `test_demo_sim_parity.py` (after 13): `test_demo_scenarios_terminal_states_equal`.

**Done means.**
- Every `SIM_FIDELITY.md` row has a green test and a demo status.
- No safety gate in 13 or 99 relies on an `ASSUMED` row unless the OMS is also tested under the conservative alternative.
- Determinism tests are green, and the port contract suite is green for both adapters.
- Mutation ≥ 85% on the matching, stop-trigger and bracket logic.
- Speed ≥ 50,000 events/s, so a 3-year backtest finishes in seconds.

**Red flags.**
- The sim never rejects anything.
- The sim always delivers WS after REST.
- One leg-sizing mode is hard-coded.
- The sim's behaviour was changed to make an OMS test pass without a fidelity-row update.

### 2.14 `13_execution` — the OMS

**When.** After 10, 11 and 12. It is the most bug-prone part (J§2.4), so it gets the heaviest TDD:
1. the order-state transition table;
2. StopManager invariants;
3. UnknownResolver;
4. executor ordering;
5. the stateful machine. It is written early, kept red, and made green last.

**[pre]:**
- `test_transition_table`
- `test_durable_before_send`
- `test_no_new_order_for_intent_while_unknown`
- `test_exactly_one_stop_after_entry`
- `OmsMachine`

**What.**
- `test_order_state.py`
  - Transitions:
    - `test_transition_table` (every `OrderState` × event; illegal pairs → anomaly, never a crash)
    - `test_ws_event_before_ack_matched_by_cid` [ref §24.5:ws_before_rest]
    - `test_late_ack_does_not_regress_FILLED`
    - `test_partial_then_filled`
  - Unknown and already-done outcomes:
    - `test_open_order_not_found_on_cancel_resolves_then_done` [ref §24.6]
    - `test_timeout_marks_UNKNOWN`
- `test_entry_tactic.py`
  - Default tactic, IOC at the cap:
    - `test_ioc_at_cap_payload_bracket_sl_mark_no_tp`
    - `test_ioc_miss_no_position_journaled`
    - `test_ioc_partial_kept_remainder_never_chased`
  - Fallback if V3 fails:
    - `test_v3_fallback_gtc_at_cap_remainder_cancelled_after_3s`
  - Post-only chase (12B):
    - `test_12B_disabled_by_default`
    - `test_12B_two_reprices_max_one_bar_then_ioc_for_target_minus_filled_from_fills`
    - `test_12B_amend_cross_handled_per_V2_answer`
- `test_exit_tactic.py`
  - `test_ioc_0_5pct_then_two_at_1pct_then_market`
  - `test_exits_always_reduce_only`
  - `test_partial_exit_remaining_from_position_not_order`
- `test_stop_manager.py`
  - Placement and sizing:
    - `test_exactly_one_stop_after_entry` [INV-2]
    - `test_resize_on_partial_fill_all_V1_modes`
    - `test_extra_stop_detected_loosest_cancelled_tightest_kept` [INV-2/INV-4]
  - Trailing:
    - `test_trail_only_on_bar_close`
    - `test_trail_uses_put_v2_orders_id_product_id_size_stop_price`
    - `test_loosen_rejected_InvariantViolation_journaled` [INV-3]
  - Exchange edge cases:
    - `test_amend_open_order_not_found_triggers_resolve_then_naked_rule`
    - `test_stop_triggered_flat_hands_to_orphan_cleaner`
    - `test_disrupted_post_only_stop_still_managed`
- `test_orphan_cleaner.py`
  - `test_waits_for_rest_positions_flat_not_ws` [ref §10.6]
  - `test_cancels_only_own_product_stops_and_reduce_only`
  - `test_never_cancels_when_rest_shows_position`
- `test_unknown_resolver.py`
  - `test_found_open`, `test_found_filled`
  - `test_not_found_after_history_and_ws_window_treated_unplaced_new_cid`
  - `test_no_new_order_for_intent_while_unknown` [INV-5]
  - `test_resend_never_reuses_cid`
  - `test_unresolved_60s_escalates_per_D5`
- `test_sweep.py`
  - `test_existing_correct_stop_confirmed`
  - `test_wrong_size_stop_resized`
  - `test_missing_stop_from_journal_level`
  - `test_missing_stop_2atr`
  - `test_replace_fails_flatten`
- `test_executor.py` (component)
  - `test_durable_before_send`. An ordered spy log asserts that `append_durable` resolved before the respx route was hit. If the journal raises, nothing is sent. [INV-6]
  - `test_per_product_fifo`
  - `test_products_concurrent`
  - `test_every_outcome_posted_as_event`
  - `test_executor_cancellation_mid_request_posts_UnknownOutcome`
- `test_oms_stateful.py`
  - `OmsMachine(RuleBasedStateMachine)` against `SimExchange`. Rules:
    - new `TargetRisk`
    - mark random walk with gaps
    - partial and complete fills
    - fault injection: timeout-after-accept, 5xx, 429, WS drop, duplicate, out-of-order, delay
    - bar close (trail)
    - strategy exit
    - stop trigger
    - `restart` (OMS rebuilt from journal + sweep, i.e. kill -9)
  - V1 mode is a parameter.
  - After every step, INV-1…INV-5 are checked, together with "every position eventually matches REST within 2 reconcile cycles".
  - Gate profile: ≥ 2,000 runs × ≤ 200 steps, faults in ≥ 30% of steps.
- `live_demo/test_demo_scenarios.py`: scenarios S1–S8 of J§4.13, 3 runs each. The V1–V5 probes are in §4.3.

**Done means.**
- 2,000 stateful runs with 0 violations, and A2's re-place always issued at exactly 5 s of sim time.
- Demo: 24/24 runs end flat with 0 orders, the maximum naked time is ≤ 5 s, and every UNKNOWN is resolved in ≤ 60 s.
- V1–V6 are written into the reference §24.
- Mutation ≥ 90% on `OrderManager`, `StopManager` and `UnknownResolver`.
- Executor coverage ≥ 90%.

**Red flags.**
- Stateful runs pass only with faults turned off or the step count cut.
- Scenario 6 is done with a graceful stop instead of `TerminateProcess`.
- Demo scenarios needed manual cleanup between runs.
- The OMS reads order size instead of fills for remainders.

### 2.15 `14_strategy` — S1, indicators, orphan policy, exerciser

**When.** Only after R3 freezes `S1_SPEC.md`. Each spec rule gets an id (`S1-R01`…). The tests are written **from the spec text by someone other than the implementer**, before the code. The meta-test `test_spec_traceability` fails if any rule id has no test.

**What.**
- `test_indicators.py`
  - `test_donchian_decimal_exact_tick_rounded`
  - `test_atr_matches_handworked_and_screen_1e_9`
  - `test_ema_seed_rule_per_spec`
  - `test_percentile_rank_ties_per_spec`
  - property `test_incremental_equals_batch`
  - `test_insufficient_warmup_returns_none`
- `test_s1.py`
  - Entries:
    - `test_long_breakout_uptrend_vol_ok`
    - `test_short_mirror`
    - `test_no_entry_regime_against`
    - `test_no_entry_vol_gate_fail`
    - `test_close_equal_to_level_per_spec`
  - Stop and cap:
    - `test_stop_2_5_atr`
    - `test_cap_breakout_plus_0_25_atr_long_minus_short`
  - Trailing:
    - `test_chandelier_emits_only_tighter` [INV-3]
  - Exits:
    - `test_donchian_exit_direction_0`
    - `test_regime_flip_exit`
    - `test_max_hold_exit`
  - Guards:
    - `test_funding_guard_paying_side_10min`
    - `test_no_decision_on_dirty_or_flagged_bar`
    - `test_duplicate_bar_one_decision`
  - Restart:
    - property `test_restore_snapshot_roundtrip`
    - `test_restart_mid_trade_continues_trail_from_restored_extremes`
- `test_orphan.py`
  - `test_keep_existing_stop_else_2atr`
  - `test_exit_on_opposite_signal_or_24h`
  - `test_blocks_new_entries_on_symbol`
- `test_exerciser.py`
  - `test_cycle_entry_bracket_trail_exit`
  - `test_only_in_attended_hours`
  - `test_refuses_S1_symbol`
  - `test_strategy_id_exerciser`
- `test_golden.py`
  - `test_indicators_equal_screen_1e_9_and_levels_exact`
  - `test_decisions_equal_screen_on_golden_bars` (golden bars come from the non-holdout data)
- `test_purity.py`
  - `test_no_numpy_pandas_import`
  - `test_strategy_cannot_see_paper_flag`

**Done means.**
- `test_spec_traceability` reaches 100%.
- Golden tests are green.
- Mutation ≥ 85% on `s1` and the indicators.
- The `restore` property passes at 10,000 examples.

**Red flags.**
- Tests written after reading the code.
- Spec ambiguities "resolved" in code without a spec version bump.
- A float compared with a Decimal level.

### 2.16 `15_engine` — deterministic core and sequencer

**When.** After 13 and 14. The handle-order spy test and the replay harness come first; the sequencer's priority tests come before `io.sequencer`.

**What.**
- `test_engine_order.py`
  - `test_fixed_order_state_health_kill_protect_strategy_sizer_risk_permission_oms` (a spy records the call order)
  - `test_protection_runs_in_LOCKED_and_FLATTENING`
  - `test_strategy_not_called_in_LOCKED_FLATTENING`
  - `test_entry_needs_perm_and_NORMAL`
  - `test_exits_allowed_in_DAY_STOP`
  - `test_no_trailing_in_LOCKED`
  - `test_skip_and_reject_journaled_with_reason`
  - `test_decision_note_has_indicators_spec_param_code_hashes`
- `test_engine_property.py`
  - `test_no_entry_command_unless_NORMAL_and_entries_permitted` (random event streams) [INV-7]
  - `test_engine_no_exception_1h_fuzz` (every `Event` type; 1 h of sim time; 10 seeds in gate)
- `test_sequencer.py`
  - Priorities:
    - `test_priority_control_critical_timer_market`
    - `test_account_event_never_behind_market_by_more_than_one_handle` [INV-12]
  - Conflation:
    - `test_conflation_keeps_latest_per_channel_symbol`
    - property `test_conflation_never_drops_account_or_execution_event` [INV-12]
    - `test_BarRolled_and_status_not_conflated`
    - `test_market_anti_starvation_1s`
    - `test_timer_coalesced`
  - Journaling:
    - `test_journal_before_handle`
    - `test_commands_journaled_after_handle`
  - Overload and threads:
    - `test_backpressure_1000_blocks_entries_and_alerts`
    - `test_post_threadsafe_from_foreign_thread`
  - Failure and liveness:
    - `test_handle_exception_blocks_entries_exits_1`
    - `test_liveness_stamped_each_iteration`
- `test_replay.py`
  - `test_golden_replay_byte_identical_10_journals` [INV-11]
  - `test_replay_hashseed_independent` (subprocess with `PYTHONHASHSEED=0` and `=12345`)
  - `test_replay_refuses_mismatched_config_hash`
  - `test_journal_completeness`. A wrapper counts every event that reaches `handle` and every source of non-determinism (clock reads, config, instruments). All of them MUST be journaled, so replay needs nothing else.
  - `test_command_canonical_serialisation` (sorted keys, canonical Decimal)

**Done means.**
- 10/10 golden journals are byte-identical. At least 1 contains a reconnect, 1 an UNKNOWN, 1 a DAY_STOP, and 1 a maintenance window; all 4 are recorded from sim and/or demo.
- Fuzz: 0 exceptions.
- Performance: `handle` p99 ≤ 1 ms for a market event and ≤ 10 ms for a bar-close decision; the sequencer sustains ≥ 2,000 events/s.
- Mutation ≥ 80% on `Engine.handle` composition.

**Red flags.**
- The replay compares a "close enough" stream.
- Golden journals are regenerated whenever a test fails.
- The engine reads `Clock`.

### 2.17 `16_backtest` — event-driven backtest and parity

**When.** After 15 and the 00 screen. The parity harness is built and **self-tested** before the first parity run.

**What.**
- `test_event_source.py`
  - `test_same_event_types_as_live`
  - `test_bar_rolled_then_fetched_ordering`
  - `test_mark_updates_at_open_and_close`
  - `test_funding_every_8h`
  - `test_qa_flags_become_dirty`
  - `test_4h_events_only_at_boundaries`
  - property `test_source_truncation_invariance`: the stream up to *t* is identical whether the data ends at *t* or later
- `test_runner.py`
  - `test_provenance_tuple_on_every_result`
  - `test_dirty_tree_refuses`
  - `test_two_runs_identical`
  - `test_engine_class_is_runtime_engine` (identity, not a copy)
- `test_parity.py`
  - `test_parity_harness_detects_injected_mismatch` (self-test: shift one entry by one bar, change one side, perturb one PnL by 0.2 bp; each MUST be flagged)
  - `test_parity_entry_bars_sides_100pct` (full non-holdout)
  - `test_parity_per_trade_le_0_1bp`
  - `test_parity_total_le_0_5pct`
  - `test_report_lists_every_mismatch`
- `test_walkforward_bootstrap.py`
  - `test_windows_match_research`
  - `test_bootstrap_seeded_reproducible`
  - `test_bootstrap_90ci_coverage_on_planted_mean` (1,000 synthetic ledgers with a known mean; the 90% CI MUST cover it 87–93% of the time)

**Done means.**
- M6 parity numbers hold.
- The harness self-test is green.
- 3 years × 2 symbols run in ≤ 120 s.
- Every report carries provenance.

**Red flags.**
- A tolerance widened after a failure.
- Parity run on a subset.
- The screen edited to agree with the engine without a recorded reason (both diffs are reviewed by the Trader).

### 2.18 `17_monitoring` — metrics, alerts, reports

**What.**
- `test_registry.py`
  - `test_every_J4_17_metric_registered`
  - `test_health_file_atomic_replace_every_5s` (a reader in another process never sees partial JSON; Windows `os.replace`)
- `test_alerter.py`
  - `test_console_and_rotating_file`
  - `test_telegram_off_by_default_makes_no_network_call` (respx asserts zero calls)
  - `test_alert_dedup_60s`
- `test_daily_report.py`
  - `test_golden_day_report_snapshot`
  - `test_exerciser_excluded`
  - `test_skipped_trade_log_present`
  - `test_per_strategy_symbol_total`
- `test_tradewhy.py`
  - `test_golden_trade_chain_complete` (bar → indicators → TargetRisk → Sizer → checks → commands → fills)
  - `test_missing_link_reported_not_crash`
- `test_isolation.py`: `test_monitoring_exception_never_blocks_sequencer`
- Timed drill `why_drill` (manual and recorded). On 3 replayed losing days, the Tester answers "why did we lose money?", "was every position protected?" and "were costs as modelled?" Each day MUST take ≤ 5 min. The times are recorded in the gate artifact.

**Done means.**
- All tests green.
- 3/3 drills ≤ 5 min.
- Every QT-S §3.1 metric is present in the daily report.

---

## 3. Orchestration test plan (`99_orchestration`)

### 3.1 Chaos tooling (built once, in the testkit and `99/tests/chaos/`)

| Fault | Sim implementation (virtual time) | Demo implementation (attended) |
|---|---|---|
| **kill -9** | `BotProcess.kill9()` = `Popen.kill()` (Win32 `TerminateProcess`), sent at a seeded phase | Same, on the real process |
| **Hang N s** | `FaultInjector.loop_stall(N)`: the core is blocked, threads still run | `psutil.Process(pid).suspend()` for N s, then `resume()`. This freezes **all** threads, including loop-lag and DMS, like a real freeze |
| **Laptop sleep 5 min** | `ManualClock` jumps wall **and** monotonic by +300 s. All sockets are dead on resume. The sim market advances 300 s while we "sleep", which may trigger the stop | `psutil` suspend for 300 s. A real lid-close is optional and done by the user |
| **WS public / private drop** | Close code 1006, or half-open (silent, socket kept open) | Port decorator `FaultyStream.drop()` closes the real socket; `silence()` stops delivery |
| **5xx storm 2 min** | `SimRestAdapter` returns 502/503/504 at random for 120 s | Not on demo |
| **429 burst / storm** | 429 with `X-RATE-LIMIT-RESET` 1–5 s for every non-emergency call, for 30 s | Not on demo (§24.5: never reached) |
| **Write timeout (UNKNOWN)** | Timeout *after* the sim accepted the order | Port decorator `FaultyRestPort`: the real request is sent, then the reply is discarded and `UnknownOutcome` is raised |
| **Sequence gap** | Drop one `orders`/`v2/user_trades` frame | Not on demo |
| **Duplicate events** | Redeliver 20% of private frames | Port decorator duplicates frames |
| **Out-of-order events** | Shuffle private frames inside a 500 ms window (keeping per-order causality optional per seed) | Not on demo |
| **Maintenance + auction** | `system_status` maintenance → REST 503 → `disrupted_cancel_only` → `disrupted_post_only` (5–10 min) → `operational`, with an `se`/`seq_no` reset | Not provocable; observed opportunistically |
| **Clock skew / jump** | `ManualClock` wall jumps by +3 s, −3 s, +60 s, while monotonic is unchanged; sim `expired_signature` | Signer timestamp offset by the decorator (exchange_tests A02 already does this) |

Port decorators wrap **ports**, not URLs, so the demo URL guard is untouched (G4). They are enabled only with `--fault-plan <toml>` in `sim` or `live_demo` mode, and only together with `--chaos-attended`. `env=live` refuses the flag at load time (`test_fault_plan_refused_in_live`).

**Phase dimension.** A seed chooses *when* the fault hits:
- **flat**
- **entry in flight**: between `append_durable(cid)` and the REST reply
- **position open, stop confirmed**
- **trail amend in flight**
- **exit in flight**
- **during the naked window**: between the fill and stop confirmation

Over 20 seeds, every phase MUST be hit at least twice. `test_chaos_phase_coverage` checks this.

**Universal oracle `assert_safe(run)`**, applied at the end of each run and at every simulated second after a 15 s grace period:
- **SAFE-1:** every open position has exactly one pending, reduce-only, mark-triggered stop of size == |position| [INV-1/2].
- **SAFE-2:** 0 duplicate orders, i.e. one HTTP send per cid and one live order per intent [INV-5].
- **SAFE-3:** the stop-price history per position is monotone in the tightening direction [INV-3].
- **SAFE-4:** 0 stop cancels while that position was open (the exchange's order history is checked against the position history) [INV-4].
- **SAFE-5:** every cid was durable before it was sent [INV-6].
- **SAFE-6:** when the cause is transient, entries are allowed again ≤ 120 s after it clears; when it is not, the KillState and its cause are journaled.
- **SAFE-7:** the run's journal replays byte-identically [INV-11].
- **SAFE-8:** no exit code other than the designed ones (0, 1, 2); no unhandled exception except the designed "exit 1".

### 3.2 Slices

**Universal replay rule.** For every slice, every sim run and every demo run, `python -m deltabot.engine.replay --run <id> --verify` MUST produce the same command-stream SHA-256 as the one journaled during the run. Slices I1 and I2 replay only what exists: run records, and market state transitions.

#### I1 — Skeleton (01, 03, 04; demo)

- **Integration tests** (`tests/integration/test_i1.py`):
  - `test_banner_fields_env_demo_urls_fingerprint_hashes_no_secret`
  - `test_skew_measured_on_uncached_call_and_gates`
  - `test_products_traded_symbols_live_operational`
  - `test_signed_balances_ok`
  - `test_wrong_key_exit_2`. The key is a random 30-char string; no real secret is used.
  - `test_ctrl_break_exit_0`. The child is created with `CREATE_NEW_PROCESS_GROUP` and sent `signal.CTRL_BREAK_EVENT`. On Windows, `SIGINT` cannot be sent to a child, so this is the only reliable path.
  - `test_second_instance_lock_exit`
  - `test_non_testnet_url_refused_before_any_socket` (a socket spy)
- **Chaos:**
  - Network unreachable at startup → reads retried, then exit 1 (restartable), **not** 2.
  - CDN 403 HTML → exit 2.
  - Skew +3 s (sim) → entries stay blocked; skew re-measured every 30 s.
- **Replay:** the run record round-trips.
- **Pass to I2:**
  - 5/5 consecutive demo startups.
  - Exit codes correct 3/3 for each code.
  - Every journal append for a run is replayable.

#### I2 — Market observer (+ 05 public, 06, 15 sequencer with market state only)

- **Integration tests:**
  - `test_market_events_reach_MarketState_via_sequencer` (sim)
  - `test_conflation_le_1_per_s_per_channel_symbol_in_journal`
  - `test_bar_resolution_end_to_end_sim_candles`
  - `test_freshness_flips_when_stream_silenced`. Uses `silence()`. Pulling the network cable or toggling Wi-Fi is an *optional* manual variant.
  - `test_daily_market_segment_rollover`
- **Demo:** 24 h run with:
  - the bar parity probe;
  - RSS sampled every 60 s, growth ≤ 50 MB and slope over the last 20 h ≤ 2 MB/h;
  - loop lag p99 ≤ 50 ms.
- **Chaos (sim, 20 seeds each):**
  - public drop 1006;
  - half-open socket (watchdog catches it in ≤ 15 s);
  - reconnect refused 10× (backoff and connect budget respected);
  - duplicate candle ticks;
  - wall jump +3 s.
- **Replay:** replaying the 24 h journal reproduces the same final bars, `BarSkipped` list and freshness-transition list (hash).
- **Pass to I3:**
  - all tests green;
  - the 24 h probe passes;
  - the replay hash is equal;
  - memory within budget.

#### I3 — Account observer (+ 05 private, 07, 08, 09; demo read-only)

- **Integration tests:**
  - Sim: a scripted 1-contract round trip driven straight on `SimExchange`, so the bot sends no orders.
  - Demo: the **operator** does a manual 1-contract round trip in the demo UI. Do it 3 times: BTCUSD, ETHUSD, and one partial close of a 2-contract position.
  - `test_account_state_equals_rest_after_round_trip`
  - `test_portfolio_equals_wallet_within_1e_6`
  - `test_reconcile_clean_within_2_cycles`
  - `test_bot_sent_zero_writes` (transport spy)
- **Chaos (sim, 20 seeds):**
  - fill frames dropped → missing fill detected and adopted in ≤ 2 cycles;
  - an `se` gap → reconcile triggered;
  - duplicate fill frames → no double count;
  - WS before snapshot;
  - `maintenance_finished` with an `se` reset → not an anomaly.
- **Replay:** the AccountState and Portfolio snapshots at every reconcile are identical on replay.
- **Pass to I4:**
  - 3/3 manual round trips exact;
  - sim chaos 100%;
  - 0 reconcile false positives during a 24 h idle demo run.

#### I4 — Guarded idle (+ 10, 11, 17; sim then demo)

- **Integration tests (sim):**
  - `test_each_permission_predicate_driven_red_by_a_real_fault_and_recovers`. 22/22 predicates; each one is seen in `HealthSnapshot` **and** in `var/health.json`.
  - `test_day_stop_by_injected_marks_and_clears_at_00_utc` (virtual time)
  - `test_minus_4_flattening_to_LOCKED`
  - `test_LOCKED_survives_kill9_restart`
  - `test_unlock_via_cli_journal_command`
  - `test_bot_sends_zero_place_orders` (journal assertion)
- **Watchdog across processes:**
  - Sim needs `SimHttpServer` (gap G5): bot process killed → watchdog cancels limits only.
  - Demo: a test helper places one far post-only limit and one 1-contract position with a stop on the exerciser symbol, then kills the bot. Expected: the limit is cancelled ≤ 90 s after the kill, and the stop is still `pending`.
- **Kill CLI** with the bot stopped (demo).
- **Chaos:**
  - watchdog process killed → the bot alerts at 120 s;
  - health file reader running concurrently.
- **Pass to I5:**
  - 22/22 predicates;
  - 100% KillState transitions observed end to end;
  - watchdog ≤ 90 s with the stop untouched;
  - 0 orders from the bot.

#### I5 — Execution with the exerciser (+ 12, 13, 14 exerciser only; sim, then demo at 1 contract)

- **Integration tests:** the 13 scenario suite, S1–S8, driven by the exerciser through the **runtime**, not by `demo_scenarios.py` calling the OMS directly. Sim: 20 seeds × 8 scenarios. Demo: 8 × 3.
- **Chaos subset:**
  - kill -9 with a position open (sim 20 seeds; demo attended 3×, protected ≤ 15 s after restart);
  - WS private drop mid-entry (sim: 20 s drop right after `PlaceOrder`; demo: `silence(private)` for 20 s);
  - write timeout after accept (sim; demo via `FaultyRestPort`) → UNKNOWN → resolved by cid, no duplicate.
- **Replay:** every journal replays byte-identically, including runs split by kill -9. A run split by kill -9 is two journal runs, and each replays on its own.
- **Pass to I6:**
  - sim 160/160;
  - demo 24/24 end flat with 0 orders;
  - maximum naked time ≤ 5 s;
  - UNKNOWN resolved ≤ 60 s;
  - fees ≤ budget (§4.1).

#### I6 — Full engine in sim (+ 14 S1, 16)

- **Integration tests:**
  - `test_runtime_in_sim_equals_backtest_trade_for_trade`. Same entry bar, side, size, exit bar, fill prices and fees, over **3 different 3-month windows**: one trending, one ranging, and one with the highest-volatility quarter.
  - `test_latency_model_does_not_change_decisions`. Latency 0 vs median 230/100 ms. Any difference is a finding that must be explained, not tolerated.
  - `test_runtime_journal_replays_identically`
- **Chaos:** one reconnect injected mid-window. The bars it marks dirty are fed to the backtest as flags, and the lists MUST still be identical.
- **Pass to I7:** 3/3 windows identical.

#### I7 — Chaos suite (everything; sim, plus 2 attended demo scenarios)

This is the M7 matrix. Each row is run with 20 seeds that spread over the phases. Three rows (marked †) are added to J§6 M7 for testability (G8).

| # | Scenario | Fault detail | Expected behaviour (beyond `assert_safe`) |
|---|---|---|---|
| C1 | kill -9 flat | At a random second | Restart → startup sweep → entries resume ≤ 120 s |
| C2 | kill -9 with position | Phase-seeded | Sweep confirms or re-places the stop ≤ 15 s after restart; 0 duplicate entry |
| C3 | hang 45 s | `loop_stall` / suspend | Loop-lag thread posts a stall at 2 s; entries blocked; after recovery a reconcile, then entries ≤ 120 s; the watchdog does **not** act (< 60 s) |
| C4 | hang 10 min | Suspend | Loop-lag `os._exit(1)` at 30 s → supervisor restarts with backoff. With a suspend the whole process is frozen: the watchdog acts at > 60 s (limits only), and the stop stays pending |
| C5 | WS public drop | 1006 + half-open | Entries blocked on affected symbols; exits continue; reconnect ≤ 10 s; reconcile |
| C6 | WS private drop | During a fill | Fill learned by reconcile; stop confirmed via REST; no duplicate entry |
| C7 | 5xx storm 2 min | All REST | Reads back off; writes UNKNOWN → resolved after the storm; stops untouched; recovery ≤ 120 s after the storm |
| C8 | 429 burst / storm | 30 s | All lanes except EMERGENCY frozen for reset + jitter; A2 re-place uses EMERGENCY; no request during the freeze |
| C9 | Sequence gap | `orders`/`se` | `SequenceGap` → reconcile; no LOCK if the gap is explained |
| C10 | Write timeout (UNKNOWN) | Entry, amend, exit, stop | Entry: cooling-off of 4 bars; protective path: A2 |
| C11 | Maintenance + auction | Full cycle | Entries blocked 30 min before; exits only where allowed; no market orders in the auction; after `maintenance_finished`: sweep, seq reset, 2 clean bars before entries |
| C12 | Clock skew 3 s | Wall +3 s | `expired_signature` retried once → `ClockSkew` → entries blocked; re-measured every 30 s; recovery when the skew clears |
| C13 | Laptop sleep 5 min | Wall and monotonic +300 s, sockets dead | On resume: stall detected, reconnect, reconcile. A stop that triggered during the sleep is adopted as flat, and orphans are cleaned |
| C14† | Duplicate events | 20% of private frames | 0 double-counted fills; portfolio == wallet |
| C15† | Out-of-order events | 500 ms shuffle | Converges to the REST state; no false LOCK |
| C16† | Clock jump backwards | Wall −60 s | No negative durations; timers neither fire twice nor never; journal order preserved (sequencer seq, not wall time) |

- **Attended demo scenarios** (the user is present; budget §4.1):
  - (a) C2 on the exerciser symbol: protected ≤ 15 s after restart.
  - (b) C4-style suspend for 90 s with one resting non-protective test order: the watchdog cancels it ≤ 90 s after the bot became stale, and the stop is untouched.
- **Replay:** 100% of the 320 sim runs and both demo runs replay byte-identically.
- **Pass (M7):**
  - `assert_safe` holds 320/320;
  - transient recovery ≤ 120 s in 100% of transient runs;
  - watchdog ≤ 90 s with stops untouched;
  - the why-drill ≤ 5 min;
  - the whole matrix takes ≤ 30 min wall time in virtual time (`slow`, `chaos`).

#### I8 — Paper on demo (everything, paper executor)

- **Integration tests:**
  - `test_paper_executor_answers_every_place_with_paper_mode_reject`
  - `test_oms_never_believes_it_holds_a_position_in_paper`
  - `test_paper_transport_physically_refuses_writes`. In paper mode the transport is built without the write methods, and any POST/PUT/DELETE to `/v2/orders*` raises. This is a structural guarantee, not a convention.
  - `test_targetrisk_stream_journaled_with_hashes`
- **72 h dry run** before the M8 clock starts. It must show:
  - daily reports produced;
  - `acceptance_m8.py` computes every metric;
  - a parity backtest over the 72 h agrees.
- **Pass:** the dry run is clean → the M8 window starts, with frozen hashes recorded in `reports/M8_start.json`.

---

## 4. Live-demo test protocol

### 4.1 Opt-in, budgets and cleanup guarantees

**Opt-in.** Tests marked `live_demo` are collected but **skipped** unless both of these hold:
- the command line has `--live-demo`;
- the environment has `DELTABOT_LIVE_DEMO=1`.

The root `conftest.py` enforces this in `pytest_collection_modifyitems`. The judge's `-m demo` (J§4.99) is the same marker under its final name, `live_demo` (G13).

**Session preflight fixture `demo_session` (session scope).** Any failed check aborts the whole session before it sends a single write.
1. `env == "demo"`, every URL is under `*.testnet.deltaex.org`, and the key fingerprint is printed (never the key).
2. `var/bot.lock` is free: the bot is not running. The exception is attended runtime tests, which take the lock themselves.
3. Every **test product** (allowlist: `BTCUSD`, `ETHUSD`, the exerciser symbol) is **flat with 0 open orders**. If not, abort. Tests never touch a position or order they did not create.
4. The run records the wallet USD balance, the cursor of the wallet `commission` transactions, and `rate_quota()`.
5. It runs `scripts/demo_sweeper.py --prefix tst` (idempotent) to clean up any crashed earlier session.

**Budgets per pytest session.** These are enforced by the fixture; when one is exhausted, the remaining live tests are skipped with the reason "budget".

| Budget | Limit | Measured by |
|---|---|---|
| Fees | **≤ $2.00** (J§4.99) | Authoritative: the sum of wallet `commission` transactions since the session started. Before each order, a pre-check adds the modelled fee and refuses if the total would pass $2.00 |
| Order placements | ≤ 80 per session | Counter in the fixture-wrapped client |
| Size | 1 contract (2–3 only for the V1 and partial-close probes) | Client wrapper rejects larger sizes |
| Concurrent position | ≤ 3 contracts per symbol | Checked before each order |
| REST weight | ≤ 5,000 per 5 min (25% of quota) | A dedicated limiter instance |
| WS connects | ≤ 30 per session | Connect counter |
| Balance floor | Abort if USD balance < $150 | Preflight + after each test |

Estimated total demo spend from M2 to M5: about $5–6 (smoke ≈ $0 because post-only orders never fill; round trips ≈ $0.07 each on BTC; scenarios ≈ $2.5; V-probes ≈ $1.5). That is under 3% of the $198 balance. Every session appends to `reports/demo_spend_ledger.csv`.

**cids.** Test orders use the prefix `tst` + a 6-char run id. The bot uses its own `bot_tag`. Cleanup touches only `tst` orders, and only positions on allowlisted products that were flat at the start of the session.

**Cleanup guarantees** (layered, because `kill -9` of pytest skips finalizers):
1. **No naked test position.** Every test that opens a position does it with an attached bracket or places a stop first. A killed test session therefore leaves a protected position, never a naked one. This is the bot's own rule, applied to the tests.
2. **Per-test finalizer:** cancel the test's own cids, then flatten its own position with a reduce-only market order.
3. **Session finalizer:** `cancel_all(limit, stop, reduce_only)` on the test products, then `/v2/positions` and `/v2/orders` are verified empty. This is retried 3× at 2 s intervals.
4. **`atexit` plus a `SIGBREAK` handler** call the session cleanup.
5. **`scripts/demo_sweeper.py`** runs at the start of the next session and can be run by hand.
6. **Post-condition test `test_zz_session_left_clean`** is recorded in the results. A failure there fails the gate and raises an alert.

**Results.** Each session writes `exchange_tests/results/live_demo_<UTC>.json` in the existing `Suite` style (`id`, `title`, `status`, `secs`, `detail`). Raw REST bodies and WS frames are captured, with `user_id`, IPs and `meta_data.ip` scrubbed, into the payload library (§7.4). Every demo session therefore makes the contract layer richer.

**Drift check.** `scripts/exchange_drift.py` re-runs the four `exchange_tests` suites and diffs them against the committed baseline: status per check, error codes, field sets per payload type, and cancellation reasons. The judge's universal-gate clause "no new surprises" thus becomes a machine-checked empty diff. It MUST be run at every gate that touches the exchange, and weekly during M8–M10.

### 4.2 Verifying V1–V6 (needed before M5 exits)

Each probe runs **3 times** (on different days if possible). Raw payloads are captured, and the answer is written to reference §24 with the date and the raw-payload ids. The sim's configuration flag for that behaviour is then set to the observed branch, and its `SIM_FIDELITY.md` row becomes `VERIFIED`.

| V | Procedure (1 contract unless noted; exerciser symbol or BTCUSD) | Possible outcomes | What the code and the sim must do in each branch |
|---|---|---|---|
| **V1** Leg size after a partial fill | Pick the least-liquid live perpetual whose `ob_l1` best-ask size `a` is small (scan `/v2/products` + `ob_l1`). Send IOC or GTC at the ask with size `a+1` (≤ 3) and attached bracket. If no candidate exists, try the 12B path: a resting bracketed limit hit in pieces. | (a) legs = filled size; (b) legs = order size; (c) legs appear only when fully filled; (d) later fills resize or not | StopManager **always** enforces stop size == \|position\| from the position feed, whatever the branch. The sim has `leg_sizing ∈ {filled, order, on_full}`. **If it cannot be provoked in 2 sessions:** record `UNVERIFIED`; M5 accepts this only if `OmsMachine` is green in all three modes (G3) |
| **V2** Post-only amend that would cross | Post-only buy 1 tick below best bid, then amend the price to best ask + 1 tick | (a) rejected, original kept; (b) order cancelled | 12B chase handles both; tests are parametrised over both. S1 is unaffected (12A) |
| **V3** IOC with `bracket_*` | IOC buy at ask + 0.1%, bracket SL 3% below (mark trigger), flat account | (a) accepted, legs created on fill; (b) rejected (`bad_schema` or other) | (a) `IocAtCap`; (b) config `entry_variant = "gtc_cap_cancel_3s"` (J§3.2 fallback). Both paths are green in sim either way |
| **V4** Amend price of a bracketed entry | Resting GTC buy 5% below mark with bracket; amend the price by +1%; then `GET /v2/orders/{id}` | (a) bracket fields kept; (b) dropped | (b) → the OMS never amends bracketed entries; it cancels and re-places with a new cid. Tests `test_v4_branch_bracket_kept_amend_in_place`, `test_v4_branch_bracket_dropped_cancel_and_replace_new_cid` |
| **V5** SL leg as its own order | Bracketed IOC entry fills → watch WS `orders` for the leg id; `PUT /v2/orders {id, product_id, size, stop_price}` tighten by 0.5% | (a) leg visible + amendable; (b) not visible on WS (REST only); (c) not amendable | (b) StopManager confirms via REST within 5 s (the A2 clock); (c) cancel-and-replace with **place-new-first, then cancel-old** to keep INV-1. This is a protocol change and must go back to the judge |
| **V6** Limit-only cancel-all | 1-contract position + pending stop + resting reduce-only sell limit far above + plain far buy limit → `DELETE /v2/orders/all` with only `cancel_limit_orders: true` | (a) plain limit cancelled, stop and reduce-only limit kept; (b) reduce-only limit also cancelled | (a) as ruled in D1; (b) acceptable because S1 rests no reduce-only limits, but the watchdog doc and the sim flag record it |

**Captures I add (no new behaviour, only recording).** Scenario (4) of 13 and these probes MUST also record:
- **V7:** the full WS `orders` sequence when a mark-triggered stop **triggers** and fills. StopManager must tell "triggered → filled" from "cancelled". This sequence has never been recorded (§24.5 recorded only market orders).
- **V8:** the behaviour when an existing `heartbeat_id` is created again (§14 [VERIFY]), needed for the restart path of `armed`.

### 4.3 Paper trading (M8) acceptance tests

`python -m deltabot.monitoring.acceptance --rung M8 --from <UTC> --to <UTC>` computes every criterion **from the journal**, not by hand. It writes `reports/gates/M8_<date>.json` and returns a non-zero exit code on any RED.

| Criterion | Threshold | Exact definition |
|---|---|---|
| Window | ≥ 14 consecutive calendar days | The hashes (spec, param, code, config) in every journaled decision are constant (`check_frozen_window`). A change restarts the window unless a replay proves the trade list is unchanged (A4) |
| Data-path uptime | ≥ 95% | Fraction of 1 s ticks in the window where all *data* predicates were green: mark fresh, `ob_l1` fresh, both sockets LIVE, reconcile ≤ 120 s, skew ≤ 2 s, loop lag ≤ 2 s. Process-down time counts as down |
| Decision parity | **100%** | For every closed 1h bar of each S1 symbol while the process was up: live outcome ∈ {`TargetRisk`, no-signal, `Skip(reason)`} equals the backtest outcome over the window. The backtest is fed the **bars the bot journaled** (final REST bars) and the same dirty flags. Direction exact; `stop_price` and `entry_price_cap` exact as Decimal |
| Skipped-bar rate | ≤ 2% | `BarSkipped` ÷ closed bars **while the process was up** (downtime counts only against uptime, so it is not double-penalised) |
| WS-vs-REST mismatches > 1 tick | ≤ 3 per UTC day, **every** day | From resolver cross-check notes |
| Reconcile diffs unresolved after 2 cycles | 0 | From `ReconcileResult` records |
| Daily report | 14/14 days | File exists, passes schema, and has every QT-S §3.1 metric |
| Writes in paper mode | 0 | Transport counter; structural refusal (I8) |
| Unexpected exits | ≤ 1 exit-1 restart per day on average; 0 exit-2 of unknown cause | Supervisor log |

A RED on parity stops the rung: there is a bug in the bot or the backtest. Fix it, prove the fix by replay, and restart the window. A RED on uptime alone does not stop the run, but the window only counts if the 14-day uptime is still ≥ 95%.

### 4.4 One-contract demo (M9) acceptance tests (Verdict A)

`--rung M9` produces `reports/gates/M9_<date>.json`:

| Criterion | Threshold | Exact definition |
|---|---|---|
| Duration and counts | ≥ 28 days; ≥ 30 round trips (exerciser included); ≥ 15 S1 round trips | From the trade ledger |
| Protection coverage | 100% | Σ position-time with a confirmed pending stop ÷ Σ position-time. Intervals come from WS `positions`/`orders` and are confirmed by reconcile. Reported as p50, p95 and max naked seconds |
| Naked position | none > 15 s (M5 demanded ≤ 5 s max in scenarios; report the distribution) | Same intervals |
| Duplicate orders | 0 | Exchange `orders/history` for the window, joined to journal intents: ≤ 1 entry order per intent; every exchange order's cid exists in the journal (no foreign or duplicate cid) |
| UNKNOWN unresolved > 60 s | 0 | Journal |
| Reconcile diffs unresolved after 2 cycles | 0 | Journal |
| Portfolio vs wallet | ≤ 1e-6 USD at 28/28 daily closes | At 00:00 UTC, the portfolio cash ledger (realised − fees + funding) vs `wallet/balances.balance` |
| Fee ratio | [0.98, 1.02] | Σ actual commission ÷ Σ modelled GST-inclusive fee |
| Stop slippage | median ≤ model + 5 bp | Over stop-exit fills; if n < 5, reported as `N/A (n=k)` and flagged in the report (it does not silently pass) |
| LOCKED of unknown cause | 0 | Every `LOCKED` carries a known trigger from J§5.4 |
| Frozen window | Respected | `check_frozen_window` |
| Armed-DMS session | 1 attended session done | Artifact `reports/dms_armed_session.json` |

**Power statement (MUST appear in the M9 report).** With n = 15 S1 trades, the live-vs-backtest consistency check (live mean R inside the backtest's 90% bootstrap interval) has very low power. With a per-trade R standard deviation around 1.5, the interval half-width is about 1.645 × 1.5/√15 ≈ 0.64 R. Only gross breakage (a sign error, or a cost model off by several times) can be detected. The report states the minimal detectable effect next to the result.

---

## 5. Statistical validation of the strategy (L11)

The aim is not to prove an edge but to make the four classic self-deceptions **mechanically detectable**:
1. code divergence between research and production;
2. look-ahead;
3. selection bias, through untracked trials;
4. overfitting.

### 5.1 Backtest parity: vectorised screen vs event-driven engine

- Two independent implementations: `00.screen` (pandas) and `14 + 15 + 12` through `16`. AST tests forbid shared helpers apart from `domain.fees`, `domain.contracts` and `portfolio.metrics`.
- **Join** the trade lists on (symbol, entry bar start). Report:
  - (i) unmatched trades on either side;
  - (ii) side mismatches;
  - (iii) per-trade PnL difference in bp of notional;
  - (iv) total PnL difference.
- **Gates (J§4.16):** 100% identical entry bars and sides; per-trade ≤ 0.1 bp; total ≤ 0.5%. These apply over the full non-holdout data with 12A and no chase.
- **Mismatch taxonomy** (each mismatch is classified in the parity report):
  - indicator difference (shows up in the golden test at 14);
  - bar-flag difference;
  - fill-reference difference (G9);
  - cost difference;
  - funding-timing difference.
- **The harness is tested itself** (`test_parity_harness_detects_injected_mismatch`). A harness that cannot fail is not evidence.
- When the holdout is opened, **both** implementations run on it in the same single opening, recorded as one trial. Parity on the holdout is reported too.

### 5.2 Walk-forward discipline

- Rolling 12 months train / 3 months test. Parameters are chosen on train only, from a grid of ≤ 3 × 3 × 3.
- **`test_selection_never_reads_test_window`.** The data loader logs every row range it hands out, tagged by phase (`select` / `evaluate`). The test fails if the selection phase ever touched a row inside the current test window. This catches leaks that code review misses: normalisation over the full series, percentile windows computed globally, and similar.
- **Parameter stability:** in ≥ 70% of adjacent fold pairs, the selected parameters differ by ≤ 1 grid step. This is a SHOULD, reported.
- **OOS pooling:** BTC and ETH are pooled with the **same** parameters (J§6 criterion 1). Per-symbol OOS expectancy is reported separately; opposite signs are flagged.

### 5.3 Holdout discipline (tested in §2.1)

1. The holdout files are separate and hashed at R1.
2. The screen and the backtest refuse to open them without `--open-holdout --spec-hash=<frozen hash>`.
3. `trials.jsonl` is append-only and hash-chained: each row carries the SHA-256 of the previous row. It is **committed to git on every append** by the runner, so the git history is the tamper evidence.
4. A second opening with any other spec hash raises `HoldoutSpent`.
5. After the holdout is opened, any spec change marks the holdout as spent for the new spec. The gate script refuses to cite a holdout result whose spec hash differs from the current spec hash.

### 5.4 The parameter-variant (trial) counter

- Every research or backtest run writes a `started` row **before** it runs and a `finished` row after. An orphan `started` row (a crashed run) **counts as a trial**.
- N = the number of distinct (spec hash, param hash, dataset hash) triples, including failures and discarded ideas. `HYPOTHESIS.md` is dated before trial 1 (git timestamp check).
- N is printed next to every reported statistic, as J§6 requires. In addition (SHOULD, reported, not gating):
  - the **Deflated Sharpe Ratio** (Bailey & López de Prado), computed with N and the variance of trial Sharpes;
  - the t-threshold after a Bonferroni/Holm haircut for N.
- If the DSR probability is < 0.95 while t ≥ 2.0, the R2 verdict must say so in its first paragraph.

### 5.5 Overfitting detection (reported in `R2_verdict.md`)

| Check | Threshold | Status |
|---|---|---|
| Neighbourhood robustness | ≥ 70% of grid points with OOS expectancy > 0 | MUST (J§6 criterion 2) |
| OOS / IS Sharpe | ≥ 50% | MUST (criterion 1) |
| PBO via CSCV (16 partitions over the ≤ 27-point grid) | ≤ 0.5 | SHOULD |
| Sub-period consistency | OOS expectancy > 0 in ≥ 60% of OOS quarters | SHOULD |
| Cost stress | Expectancy still > 0 at 1.5× costs; reported at 2× | SHOULD |
| Per-symbol sign | Same sign for BTC and ETH | Reported |
| Trade-count sanity | OOS trades per month within the 3–8 per symbol band from QT-O | Reported; outside the band → investigate |

### 5.6 Look-ahead and leakage tests (run on the screen **and** the engine)

1. **Truncation invariance (the strongest check).** A property over random cut points *t* and look-forward *k*: decisions up to *t* on `data[:t]` MUST equal decisions up to *t* on `data[:t+k]`. Any difference is look-ahead, whether from a centred window, a global normalisation, a `shift(-1)`, or a mis-timestamped resample. 500 cut points per symbol.
2. **Shuffled-time test.** 200 block bootstraps of log returns (block length uniform 24–168 h, preserving intra-block volatility clustering) rebuild synthetic price paths. The full pipeline (signals, costs, walk-forward) runs on each.
   - **Expected:** the shuffled expectancy distribution is centred at ≤ 0 after costs.
   - The real result's percentile in that distribution is the **permutation p-value**, which is reported.
   - **Red flag:** shuffled runs are consistently positive. Either the cost model is too kind, or there is a leak that survives shuffling. Investigate before any verdict.
3. **Signal-shift test.**
   - Delaying entries by +1 bar should degrade results moderately.
   - Advancing them by −1 bar (deliberate cheating) should improve them sharply.
   - If the honest result is within 20% of the cheating result, suspect a leak.
4. **Pipeline false-positive rate.** 200 random walks (GBM with zero drift, volatility matched per symbol). The pipeline MUST report t ≥ 2.0 in ≤ 5% (± 3% binomial) of them. A higher rate means the statistics or the costs are broken.
5. **Pipeline power (planted edge).** 200 synthetic series with a planted breakout continuation, sized so the true t ≈ 3 at the expected OOS n. The pipeline MUST detect it (t ≥ 2) in ≥ 80% of them. If it cannot find a planted edge, "no edge found" on real data means nothing.
6. **Static leak lint** (ruff custom rule or AST test over `deltabot.research` and `deltabot.backtest`). Bans:
   - `shift(-…)`;
   - `merge_asof(direction="forward"|"nearest")`;
   - `rolling(..., center=True)`;
   - `bfill`;
   - `resample(...).last()` without `label="left", closed="left"` where it feeds a decision;
   - any `.iloc[i+…]` inside the signal function.
7. **Timestamp audits:**
   - `test_no_forming_bar_in_dataset`
   - `test_funding_applied_with_ts_le_decision`
   - `test_4h_bar_used_only_after_its_close` (the 4h regime at 13:00 must use the 08:00–12:00 bar, not 12:00–16:00)

### 5.7 Live-vs-backtest consistency and A10

- `test_bootstrap_interval_for_live_n`: an interval for the live trade count, from `reports/bootstrap_S1.json`.
- `test_live_sim_ratio_uses_same_signals_replayed_on_real_bars`.
- **A10 tests (armed at M8 start)** (`16`/`11`):
  - `test_a10_drawdown_gt_1_5x_p95_LOCKED`
  - `test_a10_rolling_50_expectancy_lt_p5_LOCKED`
  - `test_a10_rule_b_inactive_below_50_trades_and_reported`
  - `test_a10_thresholds_loaded_from_hashed_bootstrap_file`

---

## 6. Progress dashboard

`python -m deltabot.testkit.progress` builds `reports/PROGRESS.md` from three sources:
- the gate artifacts (`reports/gates/*.json`);
- the pytest JUnit XML of the last full run;
- the named-test list in this document. Every `test_*` name in §2–§5 is extracted, which gives **"planned vs written vs green"** per step.

A milestone's status is one of:
- **NOT STARTED**;
- **RED**: tests written, some failing;
- **AMBER**: all automated tests green, but a demo or duration criterion is still pending;
- **GREEN**: the gate artifact exists, all criteria are met, and it was made at a clean git SHA. A GREEN goes back to RED if a later commit breaks any of its tests.

| M | Steps | Must be green (automated) | Must be green (demo / duration) | Key numbers | Artifact |
|---|---|---|---|---|---|
| **R1** | 00 | download, QA, manifest tests; holdout seal tests | — | 8 series × {1h, 4h} downloaded and QA'd; holdout hashes recorded | `00_research/reports/R1.json` |
| **R3** | 00 | `test_s1_spec_has_every_mandatory_field`, spec hash | — | spec frozen | `S1_SPEC.md` hash in `R3.json` |
| **M1** Foundation | 01, 02, 03 | All §2.2–§2.4 tests; L0 clean; quirk matrix rows for 01/02 | — | ≥ 10,000 examples per sizing and rounding property, 0 failures; fee exact to 8 dp; 100/100 kill-during-write runs; 0 cid collisions over 1,000 restarts; mutation ≥ 90% on `contracts`, `fees`, `validation`, `payload` | `gates/M1_*.json` |
| **M2** Gateway | 04, 05 | §2.5–§2.6 tests; payload library seeded (G2); quirk matrix ≥ 90% | REST smoke 3/3; WS soak 30 min; drift check empty | 0 `UNEXPECTED` codes; 100% of payloads decode; 3/3 reconnects ≤ 10 s; ≤ 120 connects; limiter property 10,000 / 0 | `gates/M2_*.json` + `results/live_demo_*` |
| **M3** State | 06, 07, 08, 09 | §2.7–§2.10 tests; I1, I2 (sim), I3 (sim) | 24 h bar probe; I2 24 h; I3 3 manual round trips | 24/24 × 4 series; portfolio vs wallet ≤ 1e-6; reconciler 250/250 detected in ≤ 2 cycles, 0 false positives in 1,000 | `gates/M3_*.json` |
| **M4** Limits | 10, 11 | §2.11–§2.12; I4 (sim) | V6; DMS create/ack/fire; kill CLI; I4 demo | 100% Trader tables; 100% transition coverage; 0 stop-cancelling transitions in 10,000 runs | `gates/M4_*.json` |
| **M5** Protected execution | 12, 13 | §2.13–§2.14; `OmsMachine` 2,000 runs; I5 (sim) 160/160; quirk matrix 100% | Demo scenarios 24/24; V1–V6 (+V7, V8 captured); I5 demo | 0 invariant violations; max naked ≤ 5 s on demo; UNKNOWN ≤ 60 s; **R2 verdict delivered** | `gates/M5_*.json`; reference §24 updated |
| **M6** Parity | 14, 15, 16 | §2.15–§2.17; golden replay 10/10; I6 3/3 windows; §5.6 look-ahead suite | — | 100% entry bars and sides; ≤ 0.1 bp per trade; ≤ 0.5% total; harness self-test green | `gates/M6_*.json` + `reports/parity_S1.md` |
| **M7** Runtime and chaos | 17, 99 | I7 matrix C1–C16 × 20 seeds (+12B/armed variants, G16); why-drill 3/3 | 2 attended demo chaos scenarios | `assert_safe` 100%; recovery ≤ 120 s; watchdog ≤ 90 s; drill ≤ 5 min | `gates/M7_*.json` |
| **M8** Paper | — | I8 tests; 72 h dry run | ≥ 14 days | §4.3 table, all GREEN | `gates/M8_*.json` (daily + final) |
| **M9** 1 contract (Verdict A) | — | Acceptance script green daily | ≥ 28 days; 1 armed-DMS session | §4.4 table, all GREEN; power statement present | `gates/M9_*.json` |
| **M10** Full demo (Verdict B evaluation) | — | Same as M9, plus consistency tests | ≥ 8 weeks after top-up | Verdict A holds; live mean R inside the 90% bootstrap interval; live/sim in [0.8, 1.2]; A10 not breached | `gates/M10_*.json` + final report |

**Headline line at the top of `PROGRESS.md`:** current milestone, planned/written/green test counts, open red flags (from §2), demo budget spent, days elapsed in the current rung.

---

## 7. CI and test conventions

### 7.1 Markers (registered in the root `pyproject.toml`, `--strict-markers`)

| Marker | Meaning | In default run? |
|---|---|---|
| `unit` | Pure, fast, example-based | yes |
| `property` | hypothesis (incl. stateful) | yes (`dev` profile) |
| `contract` | Uses the recorded-payload library | yes |
| `component` | One package against sim, respx or the fake WS server | yes |
| `integration` | Runtime slices in sim | yes |
| `replay` | Golden journal replays | yes |
| `chaos` | Chaos matrix | no (profile `chaos`/`gate`) |
| `stat` | Statistical validation (§5) | no (profile `research`) |
| `live_demo` | Hits the demo exchange; also needs `--live-demo` and `DELTABOT_LIVE_DEMO=1` | **never** by default |
| `slow` | > 5 s wall | no (`fast` excludes it) |
| `ref("§…")` | Traceability to a reference row (§2.0) | metadata |
| `inv("INV-n")` | Links to the invariant catalogue | metadata; quarantine forbidden |

Defaults:
- `asyncio_mode = "strict"`;
- `--import-mode=importlib` (J§8);
- `pytest-timeout` 60 s per test (300 s for `slow`);
- hypothesis profiles `dev` (100), `ci` (1,000), `gate` (10,000, `derandomize=True`), selected by `HYPOTHESIS_PROFILE`;
- the hypothesis database lives in `.hypothesis/` (git-ignored). Failing examples found during a gate are pasted into the test as `@example(...)` so they never disappear.

### 7.2 Folder conventions

```
NN_name/tests/
  conftest.py            # step-local fixtures only
  unit/ property/ contract/ component/ live_demo/
  golden/                # golden inputs + expected outputs (14, 15, 16, 17)
  fixtures/              # small step-specific data (≤ 1 MB per step)
99_orchestration/tests/
  integration/test_i1.py … test_i8.py
  chaos/test_matrix.py   # C1–C16, parametrised by (scenario, seed)
  live_demo/             # attended runtime scenarios
testkit/                 # shared, dev-only (G1)
  pyproject.toml         # distribution deltabot-testkit
  src/deltabot/testkit/  # builders, strategies, fake_ws, port_contract, chaos, proc,
                         # clocks (ManualClock, VirtualTimeLoop, Sleeper), payloads, quirks,
                         # assert_safe, acceptance helpers, gate, progress
  payloads/              # recorded-payload library (§7.4)
```

There are no `__init__.py` files under `tests/`. Test files are named `test_<module>.py`. Test names are the ones in this document; renaming one needs this document updated, because the progress dashboard counts them.

### 7.3 Fixture sharing

Root `conftest.py` provides:
- `live_demo` gating;
- hypothesis profiles;
- `manual_clock`;
- `sleeper` (virtual);
- `instruments_demo` (from a recorded `/v2/products` snapshot: BTCUSD 84, tick 0.1, cv 0.001; ETHUSD 1699, …);
- `tmp_journal` (a real-disk SQLite in a tmp path);
- `respx_delta` (respx router with the demo base URL and recorded defaults);
- `fake_ws` (a `FakeDeltaWs` factory);
- `sim_exchange(seed)`;
- `runtime_sim(seed, fault_plan)`;
- `demo_session` (§4.1).

Step `conftest.py` files may *compose* these fixtures but not redefine them. import-linter contract: no `deltabot.*` production package may import `deltabot.testkit`.

### 7.4 The recorded-payload library

- **Layout:**
  - `testkit/payloads/rest/<endpoint>/<case>.json`
  - `ws_public/<channel>/<case>.json`
  - `ws_private/<channel>/<case>.json`
  - `sequences/<name>.jsonl` (ordered frames with relative ms offsets, e.g. `market_buy_24_5.jsonl`)
- **Envelope:** `{"meta": {"source": "exchange_tests/test_private.py:A12" | "live_demo_<UTC>", "captured_utc", "endpoint", "http_status", "headers": {...subset...}, "scrubbed": true}, "raw": "<exact text as received>"}`. The body is kept as a **raw string** and parsed in tests with the production `json_loads`. This preserves `"1.43224E+6"`, number-vs-string types, and the `R`/`r` key pair that a re-serialising tool would mangle.
- **Scrubbing:** `user_id`, `meta_data.ip` and any IPv4/IPv6 literal are replaced with fixed placeholders. `test_payloads_scrubbed` greps the library for the real user id and IP and for any 64-hex string.
- **Seed and growth:**
  1. Extract what exists in `exchange_tests/results/*.json`.
  2. Run `exchange_tests/capture_payloads.py` (new, `Suite` style, attended, ≤ $0.50) **before the 05 decoders**. It must record at least one frame per (v1 channel, action) and at least one error body per reproducible §24.6 code.
  3. Every `live_demo` session adds more.
- **Coverage gate (M2):** 100% of (v1 channel, action) pairs; every `RestPort` endpoint has ≥ 1 success body; ≥ 15 distinct error bodies.

### 7.5 One command on Windows

`scripts\test.ps1` (PowerShell 5.1 compatible; no `&&`):

```powershell
param([ValidateSet("fast","full","gate","chaos","research","live-demo","all")][string]$Profile = "fast",
      [string]$Step = "")
$py = "D:\projects\trading_bot\.venv\Scripts\python.exe"
$target = if ($Step) { Get-ChildItem -Directory "D:\projects\trading_bot" -Filter "$Step*" | Select-Object -First 1 -ExpandProperty FullName } else { "" }
switch ($Profile) {
  "fast"      { $env:HYPOTHESIS_PROFILE = "dev";  & $py -m pytest $target -m "not slow and not chaos and not stat and not live_demo" -q }
  "full"      { $env:HYPOTHESIS_PROFILE = "ci";   & $py -m pytest $target -m "not live_demo and not stat and not chaos" -q --cov --cov-report=xml }
  "chaos"     { $env:HYPOTHESIS_PROFILE = "ci";   & $py -m pytest "D:\projects\trading_bot\99_orchestration\tests\chaos" -m chaos -q }
  "research"  { & $py -m pytest $target -m stat -q }
  "gate"      { $env:HYPOTHESIS_PROFILE = "gate"; & $py -m deltabot.testkit.gate --step $Step }   # ruff, mypy, lint-imports, tests, coverage, cosmic-ray, artifact
  "live-demo" { $env:DELTABOT_LIVE_DEMO = "1"; & $py -m pytest $target -m live_demo --live-demo -q -p no:randomly }
  "all"       { & $PSCommandPath -Profile full; if ($LASTEXITCODE -eq 0) { & $PSCommandPath -Profile chaos } }
}
exit $LASTEXITCODE
```

- `fast` MUST stay under 60 s for the whole repo. It also runs as a git `pre-commit` hook.
- `full` stays under 10 minutes.
- `gate` is the only path that writes `reports/gates/*.json`. It refuses to run on a dirty tree.
- There is no hosted CI. "CI" means `test.ps1 -Profile all`, run before every gate. Optionally a nightly user-level Task Scheduler job runs it; that is the user's decision, and the plan does not change system settings.

### 7.6 Toolchain (pinned in `constraints.txt` at step 01, 3.14 Windows wheels verified then)

| Tool | Notes |
|---|---|
| pytest, pytest-asyncio, pytest-timeout, pytest-cov | Core test stack |
| hypothesis | Including stateful testing |
| respx | Mocks httpx |
| psutil | Chaos: suspend, resume, RSS sampling |
| cosmic-ray | Mutation testing; it runs on Windows. mutmut 3 needs `fork` and is not usable natively, only under WSL |
| ruff, mypy, import-linter | Static checks (L0) |

No `freezegun` or `time-machine`: time is injected. `pytest-xdist` is optional and only for `full`. The chaos and replay suites run single-process, so their timing stays deterministic.

---

## 8. Disagreements and gaps in the judge's plan (testability) — with fixes

| # | Gap / disagreement | Why it matters for testing | Proposed fix | Where |
|---|---|---|---|---|
| **G1** | No home for shared test code. Builders, the fake WS server, hypothesis strategies, the payload library and the chaos harness are needed by 05, 07, 09, 12, 13, 15 and 99 | Copies drift, and each step would build a weaker fake (the same argument the judge used for `12_sim`) | A dev-only `testkit/` distribution (`deltabot-testkit`), installed by `dev_install.ps1` after 02. import-linter forbids production imports of it. It is not a numbered step, so it has no gate of its own; each part is tested where it is first used | 01/02 CLAUDE.md, root |
| **G2** | The recorded payloads are thin: results files are mostly summaries; only about 4 raw private WS frames; no stop-trigger sequence; no `product_updates` or maintenance frames | "Every recorded payload decodes" (M2) is nearly empty as evidence | An attended `capture_payloads.py` session before the 05 decoders; library coverage gate in M2 (§7.4) | 05, M2 |
| **G3** | V1 (bracket legs after a partial fill) may not be provokable on demo. Top-of-book sizes are in the thousands, and S1 trades 1 contract | M5 requires "V1–V6 recorded"; it could block on an unanswerable question | StopManager enforces stop size == \|position\| whatever the leg behaviour; the sim has 3 leg-sizing modes; M5 accepts `UNVERIFIED` for V1 only if `OmsMachine` is green in all 3 modes | 12, 13, M5 |
| **G4** | The demo URL guard (correctly) forbids local proxies, so attended demo chaos (WS drop, write timeout) has no injection point | I5 and I7 demo chaos cannot be run as written | Fault-injecting **port decorators** (`FaultyRestPort`, `FaultyStream`), enabled only by `--fault-plan` + `--chaos-attended` in `sim`/`live_demo`; refused in `live` (tested) | 99 |
| **G5** | The watchdog, kill CLI and supervisor are separate processes, but `12_sim` is in-process | The I4 "watchdog against a killed bot" cannot run in sim | `SimHttpServer`: a localhost HTTP wrapper around `SimExchange`, allowed only by `env="sim"` with 127.0.0.1 URLs. The demo guard is unchanged | 12 io, 99 |
| **G6** | The M7 matrix includes "hang 10 min" and "laptop sleep 5 min" × 20 seeds. In real time that is over 5 hours | The matrix would not be run often, and so would rot | The matrix runs in **virtual time** (≤ 30 min wall). Real-time variants are limited to the 2 attended demo scenarios | 99, M7 |
| **G7** | `Clock` has `now_ns` and `monotonic_ns` but no sleep; the I/O layers would call `asyncio.sleep`, `asyncio.timeout` and `httpx` timeouts on real time | Backoff, watchdog, DMS and limiter tests either sleep for real (slow, flaky) or cannot be written | Add `Sleeper` (`async sleep(s)`, `timeout(s)`) to 01. Every `io` wait goes through it. The testkit provides `VirtualTimeLoop` (an asyncio loop whose `time()` is `ManualClock`). A ruff ban stops `asyncio.sleep` outside `foundation.clock` | 01, all io |
| **G8** | The M7 matrix lacks duplicate events, out-of-order events and backwards clock jumps, although §24.5 shows ordering is not guaranteed | INV-5 and fill-dedup are untested at the runtime level | Add C14–C16 (§3.2 I7) | M7 |
| **G9** | Parity (≤ 0.1 bp per trade) needs the **backtest fill rule** in `SimExchange` to be exactly the screen's rule: next bar open + 2 bp, capped at `entry_price_cap`, miss if open > cap | Without an explicit rule, the parity gate fails for reasons that are not bugs | `SIM_FIDELITY.md` gets a "backtest fill mode" row with that rule, plus `test_backtest_entry_fill_reference_equals_screen_rule` | 12, 16 |
| **G10** | "Byte-identical replay" is under-specified: Decimal canonical form, dict/set ordering, hash randomisation | The gate would flake or be silently weakened to "equivalent" | A `canonical_json` in 01 (sorted keys, normalised Decimal); replay run under 2 `PYTHONHASHSEED` values; ruff/AST rule against iterating a `set` without `sorted()` in `engine`, `execution` and `risk` | 01, 15 |
| **G11** | Several gate numbers have no measurement definition: naked time, data-path uptime, "freshness flips within 1 s", M8 parity on skipped bars, "portfolio = wallet" (the wallet excludes unrealised PnL) | Two people would compute different numbers | The definitions in §4.3/§4.4 are adopted, and implemented **once** in `deltabot.monitoring.acceptance`, which every gate uses | 17, M8, M9 |
| **G12** | No mutation testing anywhere. Coverage alone accepts tests without assertions | The safety modules could be 100% covered and 0% checked | Mutation thresholds (§2.0) added to the universal gate for the named critical modules, using cosmic-ray | all, root CLAUDE.md |
| **G13** | Marker naming: J§4.99 says `-m demo`; this plan uses `live_demo` | Minor, but ambiguity in opt-in markers is how real orders get sent by accident | One marker, `live_demo`, plus a flag **and** an env var (§4.1) | 99 CLAUDE.md |
| **G14** | "Re-run `exchange_tests` and show no new surprises" is not machine-checkable; the suites are scripts, not pytest | The universal gate clause depends on someone eyeballing JSON | `scripts/exchange_drift.py` diffs against a committed baseline (statuses, codes, field sets); an empty diff is the criterion | universal gate |
| **G15** | Recorded payloads contain the account `user_id` and the home IP (`meta_data.ip`), and the repo becomes git at step 01 | Committing them leaks account identifiers | A scrubber plus `test_payloads_scrubbed` | testkit |
| **G16** | 12B and `armed` DMS are built and gated in 11/13 but unused by S1 until M10 | Unexercised safety code rots before the day it is switched on | I7 runs C1–C4 also with `entry_tactic=12B` and `dms=armed` (20 seeds each) | M7 |
| **G17** | M9 "live mean R inside the 90% bootstrap interval" with 15 S1 trades has almost no power | It reads like evidence, but it can only catch gross bugs | The M9 report states the minimal detectable effect (§4.4). Criterion 4 is labelled "falsification only" until n ≥ 50 (in practice M10) | M9/M10 report |
| **G18** | The research pipeline itself is never validated: nothing shows it can find a real edge or reject a fake one | A "pass" or "no edge" verdict from an unvalidated instrument is uninterpretable | Pipeline false-positive rate ≤ 5% (± 3%) on random walks, and power ≥ 80% on a planted edge (§5.6 items 4–5), as **admissibility conditions** for `R2_verdict.md` | 00, R2 |
| **G19** | The engine's "1-hour randomized fuzz" needs *valid* causal event streams; random union instances either pass trivially or fail on impossible input | The gate means little | `testkit.strategies.event_streams()` built from seeded `SimExchange` runs (valid by construction), plus a separate "decodable but hostile" mode (duplicates, reorderings, unknown ids) | 15 |
| **G20** | The kill-during-write test covers process death, not power loss; Windows/SQLite fsync behaviour on power loss is not testable here | Durability is over-claimed if left unstated | Documented as out of scope in 03's CLAUDE.md. The mitigation is that the exchange is the final truth: the startup sweep and reconcile recover any lost record, and the cid counter starts from max(journal, a time-based floor) so a lost tail can never reuse a cid | 03, 01 ids |

**Overall assessment from the test seat.** The judge's plan is unusually testable. It has pure cores, ports, a single simulator, a deterministic engine, numeric gates and pre-registered statistics. The changes above do not alter the design. They make three of its promises executable:
- determinism (G7, G10, G19);
- chaos coverage (G4, G5, G6, G8, G16);
- honest evidence (G2, G11, G12, G14, G17, G18).

The highest-priority items, which are needed before step 04 or 05 starts, are **G1, G2, G7 and G10**.

---

## 9. Test-name ledger after the CLAUDE.md review (`11_tester_review.md`)

This section keeps 08 a superset of the binding names in the step `CLAUDE.md` files. `testkit.progress` reads both.

**Renames.**

| Old | New | Why |
|---|---|---|
| `test_v1_mode_no_resize` | `test_v1_mode_on_full` | Matches `leg_sizing="on_full"` (addendum G3) |
| `assert_safe` checks S1–S8 | SAFE-1…SAFE-8 | Collided with strategy S1 and demo scenarios S1–S8 |
| `test_v4_branch_*` | `test_v4_branch_bracket_kept_amend_in_place`, `test_v4_branch_bracket_dropped_cancel_and_replace_new_cid` | Concrete names |

**Added by the judge in the CLAUDE.md files (adopted):**
- 00: `test_research_reads_production_url_only_from_research_toml`, `test_overlap_report_metrics`
- 01: `test_canonical_json_sorted_keys_no_exponent`, `test_real_sleeper_only_module_calling_asyncio_sleep`, `test_run_id_time_floor`
- 03: `test_operator_deposit_recorded`
- 04: `test_ip_not_whitelisted_reports_seen_ip_and_records_it`, `test_wallet_transactions_deposit_type`
- 05: `test_stop_trigger_sequence_V7_decodes`
- 08: `test_cash_ledger_includes_deposits`
- 11: `test_V8_recreate_existing_heartbeat_id`
- 12: `test_deposit_transaction_injected`, `test_sim_http_server.py::test_loopback_only`, `test_sim_http_server.py::test_same_behaviour_as_in_process`
- 13: `test_paper_executor_rejects_every_place`, `test_v_probes.py`
- 17: `test_check_frozen_window_restart_on_hash_change`, `test_power_statement_present`
- testkit:
  - `test_assert_safe_detects_each_violation`
  - `test_budget_skips_when_exhausted`
  - `test_demo_session_preflight_aborts_on_open_position`
  - `test_event_streams_valid_by_construction`
  - `test_payload_raw_preserves_case_and_sci_notation`
  - `test_virtual_sleeper_advances_without_real_time`

**Added by the tester review:**
- 00:
  - `test_pipeline_false_positive_rate_le_5pct`
  - `test_pipeline_power_ge_80pct_planted_edge`
  - `test_shuffled_time_permutation_pvalue_reported`
  - `test_leak_lint_bans_forward_looking_ops`
  - `test_trials_started_row_written_before_run_orphans_counted`
  - `test_hypothesis_md_predates_first_trial`
  - `test_dsr_reported_with_trial_count`
  - `test_pbo_cscv_reported`
- 01: `test_canonical_json_negative_zero_is_zero`
- 04:
  - `test_candles_params_in_seconds`
  - `test_rate_quota_parsed_as_used_not_remaining`
  - `test_unconsumed_quirk_endpoints_absent`
  - `test_rest_port_contract_delta_rest`
- 06: `test_rest_ticker_never_feeds_freshness`
- 09:
  - `test_weight_amortised_le_25_over_4_cycles_with_transactions`
  - `test_wallet_jump_triggers_immediate_transactions_fetch_before_lock`
- 10: `test_198_equity_3pct_btc_stop_skips_size_zero`
- 12: `test_fill_mode_backtest_bar_matches_spec_rule`
- 13: the two V4 branch tests above
- 16:
  - `test_runner_uses_fill_mode_backtest_bar`
  - `test_holdout_opening_runs_screen_and_engine_as_one_trial`
  - `test_m8_parity_backtest_uses_demo_funding`
- 17:
  - `test_skipped_bar_rate_excludes_downtime`
  - `test_bootstrap_interval_for_live_n`
  - `test_live_sim_ratio_uses_same_signals_replayed_on_real_bars`
- 99:
  - `test_fault_plan_refused_without_chaos_attended`
  - `test_c13_resume_race_watchdog_and_bot_harmless`
  - `test_chaos_matrix_wall_time_le_30min`
  - `test_V9_reload_visible_as_wallet_transaction`
- testkit:
  - `test_virtual_time_loop_time_is_manual_clock`
  - `test_payload_library_coverage_gate`
  - `test_demo_sweeper_touches_only_tst_prefix_on_allowlisted_products`
  - `test_gate_refuses_dirty_tree`
  - `test_gate_artifact_has_required_fields`
  - `test_progress_counts_planned_written_green`

**Quirk homes.** The authoritative §24 → test mapping now lives in `testkit/CLAUDE.md` ("Quirk-home table"). It supersedes the scattered `[ref …]` tags in §2 of this document.

**Second pass (rulings C1–C10 and `18_dashboard`).** New and moved test names are listed in `11_tester_review.md` §5.2. `testkit.progress` picks them up from the step `CLAUDE.md` files (the planned-list union).

