# 11 — Tester review of the per-folder CLAUDE.md files

> Reviewer: Tester (author of `08_tester_strategy.md`, **T**). Inputs: the judge's `CLAUDE.md` files (root, `00`–`17`, `99`, `testkit`), `10_judge_addendum.md` (**A**).
> Scope: test-related sections only ("What to test", "Definition of done", "Red flags", TDD order, dashboards, the live-demo protocol, the chaos matrix). No build design or ruling was changed. Where I disagree with a ruling, it is listed under §3 "Remaining concerns" and not edited.

## 1. Method and overall result

**How I checked.** I used two mechanical cross-checks (scripts in my scratchpad), plus a manual read of every test section.

1. **Plan → CLAUDE.md.** Every `test_*` name in T §2 (per step), §3, §4 and §5, plus the addendum's names, was looked up in the owning step's `CLAUDE.md`.
   - Before the review: 808 names planned, **3 missing**:
     - `test_bootstrap_interval_for_live_n`;
     - `test_live_sim_ratio_uses_same_signals_replayed_on_real_bars`;
     - the wildcard `test_v4_branch_*`.
   - After the review: **809 planned, 0 missing**.
2. **CLAUDE.md → plan.** Names in the CLAUDE.md files that are not in T or A.
   - Before the review: **26 judge-added names**. All are good additions, but the dashboard would never have counted them as "planned".
   - After the review: 0. The one hit left, `test_acceptance`, is a file name, not a test.
3. **§24 quirk homes.** Every §24.2, §24.3 and §24.5 row and every §24.6 code was checked.
   - Only about 20 rows carried a `ref` tag in the CLAUDE.md files.
   - Rows #4, #7, #8, #11, #13, #18, #20–#25 of §24.2 and about 15 §24.5 findings had no explicit home. Some of these gaps were already in my own T.
   - After the review, every row has a home in the new **quirk-home table** in `testkit/CLAUDE.md`.

**Verdict.** The judge's transcription is very faithful:
- named tests, markers, numeric thresholds, red flags and the `[pre]` lists match T almost everywhere;
- the addendum (G1–G20, U-Q1..Q4) is consistently reflected;
- slices I1–I8 and the chaos matrix C1–C16 match T §3 (C14–C16 and the G16 variants are present, and the 480-run total is right).

The changes below are completions and consistency fixes, plus one conflict found in the addendum (C1).

## 2. Changes made, per file

### Root `CLAUDE.md`

1. **Tests → Rules.** Added four rules from T §1.3 / §7.1 that were missing:
   - no quarantine for `property`, `chaos`, `replay` or `inv`-tagged tests (the root only mentioned `inv`);
   - the `@example` rule for failing hypothesis cases;
   - oracle independence;
   - "fail-closed has its own tests".
2. **Tests → Quirk traceability.** New paragraph:
   - it points to the testkit quirk-home table;
   - it requires `ref("§24.x:<id>")` tags;
   - it states the thresholds: ≥ 90% at M2, 100% at M5.
3. **Profiles.** `full` now excludes `chaos`. Previously `all` (= `full` + `chaos`) ran chaos twice, and `full` could not meet its < 10 min budget with a 30 min chaos matrix. This bug came from my own T §7.5, which is fixed too.
4. **Dashboard, made consistent with `99_orchestration`:**
   - **M1:** added mutation ≥ 90% on critical modules.
   - **M2:** added 100% decode, limiter property 10,000/0, soak 3/3 reconnects ≤ 10 s and ≤ 120 connects, empty drift diff, quirk matrix ≥ 90%.
   - **M5:** added all-3-leg-modes when V1 is `UNVERIFIED`, max naked ≤ 5 s, UNKNOWN ≤ 60 s, quirk matrix 100%.
   - **M6:** added ≤ 0.5% total, parity-harness self-test, look-ahead suite, I6 3/3.
   - **M7:** "480 runs" (matching 99), plus the why-drill.

### `testkit/CLAUDE.md`

1. **Oracle rename.** The `assert_safe` checks S1–S8 are now **SAFE-1…SAFE-8**. "S1" collided with strategy S1 and with demo scenarios S1–S8, which are referenced in the same 99 sections. This was my naming error in T §3.1; fixed there too. SAFE-8 now also says "no unhandled exception except the designed exit 1", as in T.
2. **`progress.py` planned list.** It is now the union of the step CLAUDE.md "What to test" names, T §2–§5 and §9, and the addendum. Names found only in T or A are reported as a documentation defect. Prefix names (`_*`) are handled. Without this, the 26 judge-added names would never count.
3. **Gate runner.** Added:
   - step 8: quirk traceability, report mode for every step, enforcing at the M2 and M5 gates;
   - step 9: a scan that fails on skip/xfail of protected tests.
4. **New self-tests:**
   - `test_virtual_time_loop_time_is_manual_clock`
   - `test_payload_library_coverage_gate`
   - `test_demo_sweeper_touches_only_tst_prefix_on_allowlisted_products`. This one is safety-critical: the sweeper must never touch the bot's or the user's orders.
   - `test_gate_refuses_dirty_tree`
   - `test_gate_artifact_has_required_fields`
   - `test_progress_counts_planned_written_green`
5. **New section "Quirk-home table".** It gives every §24.2 row (#1–#25), every §24.3 row, every §24.5 finding (by id) and every §24.6 code an owning step and a named test.
   - Features not consumed in v1 (`/v2/trades`, `/v2/profile`, margin-mode endpoints, multi-symbol tickers) are marked N/C.
   - Their coverage comes from a new AST test in 04 that proves the bot never calls them.

### `00_research/CLAUDE.md`

1. Added the T §5.4–§5.6 tests that had no names in the CLAUDE.md, although G18 makes two of them **admissibility conditions** for R2:
   - `test_pipeline_false_positive_rate_le_5pct`
   - `test_pipeline_power_ge_80pct_planted_edge`
   - `test_shuffled_time_permutation_pvalue_reported`
   - `test_leak_lint_bans_forward_looking_ops`
   - `test_trials_started_row_written_before_run_orphans_counted`
   - `test_hypothesis_md_predates_first_trial`
   - `test_dsr_reported_with_trial_count`
   - `test_pbo_cscv_reported`
2. **Red flags added:**
   - shuffled-time runs are consistently positive;
   - a verdict is issued without the FPR and power tests;
   - the honest result is within 20% of the −1-bar cheat.

### `01_foundation/CLAUDE.md`

1. Added `test_canonical_json_negative_zero_is_zero`. A G10 requires `-0` → `0`, and only "sorted keys, no exponent" was tested.
2. **Definition of done:**
   - Added the G12 step: a cosmic-ray smoke on 3.14/Windows, or a fallback recorded in "Decisions". A says this is decided in 01, but the DoD did not require it.
   - Added that the testkit `clocks.py` and `gate.py` skeleton self-tests are green, since the 01 artifact is written by `gate.py`.

### `04_rest/CLAUDE.md`

1. **New tests:**
   - `test_candles_params_in_seconds` (§24.2 #25)
   - `test_rate_quota_parsed_as_used_not_remaining` (§24.5: the quota counts **up**)
   - `test_unconsumed_quirk_endpoints_absent` (AST; the home for the N/C quirk rows)
2. **Quirk-tag instruction.** The 403-HTML test is parametrised over both recorded bodies, missing UA (#6) and wrong method (#7). #7 previously had no home.
3. **Port contract.** `test_rest_port_contract_delta_rest` runs against respx-backed `DeltaRest`, and must be green before the 12 and 13 gates. testkit listed 04 as a consumer, but 04's test list did not mention it.

### `06_market_data/CLAUDE.md`

Added `test_rest_ticker_never_feeds_freshness` (§24.2 #11 / §24.3 "stale REST tickers"). These rows had no test anywhere.

### `09_reconciler/CLAUDE.md`

1. **New tests:**
   - `test_weight_amortised_le_25_over_4_cycles_with_transactions`
   - `test_wallet_jump_triggers_immediate_transactions_fetch_before_lock`. This is a false-positive guard: a real deposit must never reach the 2-cycle `wallet_drift` LOCK.
2. The existing weight test is clarified as "a cycle without the transactions fetch".
3. A **conflict note** was added under the weight gate (see C1). The gate itself is unchanged.

### `10_risk/CLAUDE.md`

Added `test_198_equity_3pct_btc_stop_skips_size_zero`, a deterministic skip row, with the arithmetic shown. It also explains why J's 2% example now sizes 1 contract (see C6). The existing test name is unchanged.

### `12_sim/CLAUDE.md`

1. Renamed `test_v1_mode_no_resize` to **`test_v1_mode_on_full`**, matching `leg_sizing ∈ {filled, order, on_full}` in the same file and in A G3. The mismatch came from my T §2.13.
2. Added `test_fill_mode_backtest_bar_matches_spec_rule`. The G9 `fill_mode="backtest_bar"` previously had only the older generic test.

### `13_execution/CLAUDE.md`

1. **[VERIFY] table.** Filled in the "Probe" column for V2–V7, which was "—", with the exact procedures from T §4.2. A probe without a procedure is not repeatable 3×.
2. **V4 branch tests:**
   - `test_v4_branch_bracket_kept_amend_in_place`
   - `test_v4_branch_bracket_dropped_cancel_and_replace_new_cid`
   They replace the wildcard in T.
3. **Definition of done.** Made A G3 explicit:
   - if V1 is `UNVERIFIED`: 2,000 stateful runs **per** leg mode;
   - otherwise: 2,000 in the verified mode, plus 500 in each other mode as a regression guard. The 500 is my number; see C5.

### `14_strategy/CLAUDE.md`

Added an explicit **[pre]** block to "What to test": spec-derived tests are written by a non-implementer and must be red first, and each test is tagged with `ref("S1_SPEC:S1-Rnn")`. The rule existed only under "Prerequisites".

### `16_backtest/CLAUDE.md`

1. Added **[pre]**: the harness self-test and the source truncation property must be green before the first parity run.
2. **New tests:**
   - `test_runner_uses_fill_mode_backtest_bar` (G9)
   - `test_holdout_opening_runs_screen_and_engine_as_one_trial` (T §5.1)
   - `test_m8_parity_backtest_uses_demo_funding` (U-Q4 point 4: production funding in research, demo funding in M8 parity; this was untested)

### `17_monitoring/CLAUDE.md`

1. **Acceptance tests are [pre].** They use hand-computed oracles.
2. **New tests:**
   - `test_skipped_bar_rate_excludes_downtime`
   - `test_bootstrap_interval_for_live_n` (M10)
   - `test_live_sim_ratio_uses_same_signals_replayed_on_real_bars` (M10)
3. **"Dashboard support" ambiguity fixed.** It said "`monitoring.progress` (or `testkit.progress`)". Production code may not import testkit, and progress needs JUnit XML, so only `testkit.progress` exists. Step 17 supplies the acceptance artifacts.

### `99_orchestration/CLAUDE.md`

1. **Chaos matrix:**
   - header now says SAFE-1…SAFE-8;
   - C8 adds "0 non-emergency requests during the freeze" (from T);
   - C11 adds "exits only where `trading_status` allows" (from T);
   - C13 adds the resume race between the watchdog and the bot, with `test_c13_resume_race_watchdog_and_bot_harmless`. Both wake at the same moment after a sleep, and the watchdog may legitimately fire.
2. **V9 test home.**
   - `tests/live_demo/test_V9_reload_visible_as_wallet_transaction` (attended, at the first reload).
   - Until V9 is answered, the operator-recorded deposit path is mandatory (fail-closed).
   - The M8 entry condition "V9 is answered" is **unchanged**; see C2.
3. **"What to test (summary)":**
   - added `test_fault_plan_refused_without_chaos_attended` (A G4 requires both flags, but only the live refusal was tested);
   - added `test_c13_…` and `test_chaos_matrix_wall_time_le_30min`;
   - stated that `assert_safe` and `--verify` replay apply to every chaos run.

### `brainstorm/08_tester_strategy.md` (my own document)

1. Renamed S1–S8 to SAFE-1…8, `test_v1_mode_no_resize` to `test_v1_mode_on_full`, and the V4 wildcard to concrete names.
2. `full` profile now excludes chaos.
3. New **§9 test-name ledger**: renames, judge-added names, review-added names, and a pointer to the quirk-home table.

**Files reviewed with no change needed:** `02_domain`, `03_journal`, `05_ws`, `07_account_state`, `08_portfolio`, `11_safety`, `15_engine`. Their test sections match T and A exactly, including `[pre]` lists, thresholds and red flags.

## 3. Remaining concerns (not edited: rulings or design)

| # | Concern | Why it matters for testing | Proposed resolution (judge to rule) |
|---|---|---|---|
| **C1** | **09 REST weight gate vs the U-Q1 deposit fetch.** A adds `/v2/wallet/transactions` (weight 10) every 4th cycle and on drift. That cycle weighs 22 + 10 = **32**, while the J/M3 gate says "≤ 25 per cycle" | As written, the M3 gate fails by construction every 4th cycle | Restate the gate as "≤ 25 on normal cycles and ≤ 25 amortised over any 4 consecutive cycles; peak ≤ 35". Alternatively, fetch transactions only on a balance jump. Both measurements are already tested |
| **C2** | **V9 timing.** M8 entry requires V9 answered, but U-Q1 allows a reload only when the balance is **< $99**, and the demo_session floor is $150. V9 may therefore be impossible to observe before M8 | M8 could be blocked indefinitely by an unobservable fact | Allow M8 to start with V9 = `UNVERIFIED`, provided the operator-recorded deposit path is mandatory (I added that fail-closed rule to 99) and V9 is captured at the first real reload. Or permit one deliberate small V9 probe reload |
| **C3** | **`change_margin` trigger is untestable.** The KillState row "liquidation buffer < 3× stop distance **and `change_margin` failed** → FLATTENING" (J§5.4, 11) has no `AddMargin` command in the 02 `Command` union and no `change_margin` endpoint in 04 `RestPort` | A trigger with no producer can never fire; a test can only show it is dead code | Either add `AddMargin` + `positions/change_margin` (§24.5 shows it works), or redefine the trigger as "liquidation buffer < 3× stop distance" alone |
| **C4** | **Margin mode is never verified.** The 10 liquidation-buffer check assumes isolated 5x, but §24.2 #21 shows `cross` exists, and startup (J§5.3) checks leverage only | If the account were in cross or portfolio margin, the buffer check would silently be wrong (priority 1, never die) | Add a startup predicate: `margin_mode == isolated` from a position or order `margin_mode` field, or from `/v2/users/trading_preferences`; otherwise block entries. Test `test_startup_blocks_entries_if_margin_mode_not_isolated` (99/I1) |
| **C5** | The "500 runs per other leg mode" regression guard in 13 is my number, not the judge's | It is a new threshold | Accept, or drop it. Without it, two code paths of StopManager go untested once V1 is verified |
| **C6** | **J§4.10 example arithmetic.** "$198 equity with a 2% BTC stop → `Skip(size_zero)`" is false at the current mark (~60,647): 0.75% × 198 = $1.485 > 1.21 + 0.07 = $1.28, so the Sizer returns 1 contract. The judge already softened the test text; its name still says "skips" | A test whose name contradicts its oracle invites someone to "fix" the Sizer to make it skip | Rename to `test_198_equity_2pct_btc_stop_per_table`. I added the deterministic 3% skip row |
| **C7** | **V7 capture feasibility within C0's ≤ $0.50.** A mark-triggered stop must actually trigger. A stop placed close to mark risks `immediate_execution_stop_order`; one placed further away may take a long time to trigger | C0 is a prerequisite of the 05 decoders | Let C0 capture V7 opportunistically. If it is not captured within 30 min, the V7 sequence is captured during the 13 scenario 4 and the 05 decoder test for it stays marked "pending fixture" until M5 (not blocking M2) |
| **C8** | **Inline quirk tags.** The CLAUDE.md files carry only ~20 `[ref …]` tags inline. I did not re-tag every test line in every file; the testkit table is authoritative | An implementer reading only a step file may forget the tag | `test_quirk_traceability_complete` catches it at the M2/M5 gates. Step owners should read the table for their step (root rule added) |
| **C9** | **testkit has no gate artifact of its own.** Its self-tests appear only inside consumers' artifacts | A testkit regression after a consumer's gate is invisible until the next gate | Make `testkit/tests` part of the `fast` profile and the pre-commit hook. That is already true via a root `pytest` run; no change needed if the hook runs from the root |
| **C10** | **Power of M9 criterion 4** (G17). Labelled correctly in 17/99. Repeated here only because U-Q1 makes M10 reachable, which is now the first point where Verdict B criterion 4 is more than falsification-only | — | None; noted for the final report |

## 4. Consistency checks run after the edits

- **Plan → CLAUDE.md:** 809 names, 0 missing.
- **CLAUDE.md → plan (T + A):** 0 unexplained names. The only hit is `test_acceptance`, a file name.
- **No leftovers:** no "S1–S8" oracle references remain (only demo-scenario references), and no `monitoring.progress` or `test_v1_mode_no_resize`.
- **Chaos matrix:** C1–C16, the G16 variants and the totals (320 + 160 = 480) are identical in the root dashboard, 99, and T §3.2.

---

## 5. Second pass: verification of rulings C1–C10 and the `18_dashboard` tests

Input: `12_judge_rulings_dashboard.md` (**JR**). Scope as before: test sections only. No ruling or design was changed.

### 5.1 Verification of the rulings across the CLAUDE.md files

| Ruling | Check | Result |
|---|---|---|
| **C1** three-part weight gate | 09 states normal ≤ 25 (22), amortised over 4 cycles ≤ 25 (24.5), peak ≤ 35 (32); the immediate fetch on a balance jump is tested | **Consistent.** The third condition (peak) had no test of its own; added below |
| **C2** V9 not required for M8 | Root dashboard, 99 M8 entry, 99 live-demo protocol | **Consistent.** Added a 09 test for the fail-closed recorded-deposit match |
| **C3** two-tier liquidation-distance rule | 11 (`liq_buffer_ok` predicate, `liq_proximity` trigger), 10 (pre-trade check plus a pointer to 11), 02 (no `change_margin`), 04 (AST lists `change_margin` as absent), testkit (N/C row) | **Consistent.** Missing: boundary at exactly 1.5, the flatten mechanics, fail-closed handling of a missing `liquidation_price`, the data-source preference, a sim model of `liquidation_price`, and an end-to-end slice test. All added |
| **C4** margin-mode startup step | 99 startup step + I1 test; 04 `set_margin_mode` / `trading_preferences`; 02 `same_margin_mode` → `ALREADY_DONE`; 09 field forwarding; 11 predicate; testkit rows #21, `margin_mode_subaccount`, `same_margin_mode` moved from N/C | **Consistent.** Missing: the 02 classification test, a 04 `trading_preferences` test, the startup branches (switch only when flat, never with a position, other error stays red), "unknown = red" in 11, and sim support. All added |
| **C5** | 13 DoD: 2,000 per mode if V1 is unverified, else 2,000 + 500 + 500 | Consistent; no change |
| **C6** | 10 rename to `test_198_equity_2pct_btc_stop_per_table` + the 3% skip row | Consistent; no change |
| **C7** `pending_fixture` | Root rule, 05 V7 test, testkit marker section | **Consistent.** The marker was missing from the root marker table, and the gate-scan behaviour had no self-tests. Both added |
| **C8** | Testkit quirk table authoritative | Consistent |
| **C9** | Testkit: pre-commit from root; artifact records the testkit result | Consistent; added `test_gate_artifact_records_testkit_self_test_result` |
| **Predicates = 24** | 11 `test_each_predicate_alone_blocks_entries` ("all 24"); 99 I4 "24/24" (both pass line and test); 18 health page | **Consistent.** No stale "22" remains anywhere. The 18 health test now says "all 24" explicitly |

### 5.2 Changes made, per file

- **Root `CLAUDE.md`:** added a `pending_fixture(until="Mn")` row to the marker table.
- **`02_domain`:**
  - `test_same_margin_mode_is_already_done`
  - `test_command_union_has_no_add_margin`
- **`03_journal`:** moved the dashboard-support tests from the build text into "What to test" as `test_readonly.py`, and added:
  - `test_readonly_uses_mode_ro_uri_query_only_busy_timeout_200`
  - `test_readonly_methods_are_select_only` (AST)
  - `test_readonly_open_on_missing_db_raises_clean_error`
  - `test_equity_points_trading_index_continuous_across_deposit`
  - `test_alert_cleared_ts_set_on_clear`
- **`04_rest`:**
  - `test_trading_preferences_returns_user_id`
  - `test_set_margin_mode_other_error_raises_not_already_done`
- **`09_reconciler`:**
  - `test_operator_recorded_deposit_mismatch_gt_1e_6_not_accepted` (C2)
  - `test_peak_cycle_weight_le_35` (C1 third condition)
- **`11_safety`:**
  - `test_liq_buffer_ok_green_when_flat`
  - `test_liq_buffer_missing_liquidation_price_is_red` (fail-closed)
  - `test_liq_ratio_prefers_ws_positions_falls_back_to_rest_margined`
  - `test_margin_mode_predicate_red_until_confirmed_at_startup`
  - `test_liq_proximity_at_exactly_1_5_not_triggered`
  - `test_liq_proximity_flatten_reduce_only_ioc_mark_1pct_3_attempts`
  - `test_liq_proximity_flatten_keeps_stop_until_flat` [INV-4]
- **`12_sim`:** new block "Ruling-driven sim behaviours". Each also needs a `SIM_FIDELITY.md` row:
  - `test_position_events_carry_liquidation_price_isolated_5x`
  - `test_fault_injector_liquidation_price_shift`
  - `test_positions_and_orders_carry_margin_mode_field`
  - `test_cross_account_flag_reports_cross_and_set_margin_mode_switches_when_flat`
  - `test_set_margin_mode_when_isolated_returns_same_margin_mode`
  - `test_set_margin_mode_with_open_position_rejected`
  - `test_trading_preferences_returns_user_id`

  Without these, the C3/C4 tests in 11 and 99 have nothing to run against.
- **`15_engine`:** new `test_equity_points.py`. It holds the existing equity-point test, moved from the build text, plus:
  - `test_equity_point_timing_from_event_time_not_wall_clock` (keeps replay byte-identical)
  - `test_equity_point_payload_equals_portfolio_values`
  - `test_raise_alert_command_carries_key_for_projection`
- **`17_monitoring`:** new `test_why_readers.py`. It holds the two existing tests, moved from the build text, plus:
  - `test_build_why_chain_is_pure_over_readonly_store`
  - `test_why_cli_and_builder_identical`
  - `test_read_health_missing_empty_corrupt_partial_returns_unavailable`
  - `test_read_daily_report_rejects_unknown_schema_version`
- **`18_dashboard`:** "What to test" and "Definition of done" rewritten and finalised (draft markers removed).
  - **Ground rules:** testkit journal fixtures, an injected `now_ns`, and a golden-snapshot update discipline.
  - **[pre]:** the read-only proofs and XSS escaping.
  - **`test_readonly_proof.py`:**
    - AST: only `do_GET`/`do_HEAD`;
    - route-table scan (no forms or buttons);
    - 405 + `Allow` for POST/PUT/DELETE/PATCH/OPTIONS/TRACE/unknown verbs on every route;
    - a query/path fuzz with unchanged state hashes;
    - lint-imports;
    - an AST plus audit-hook proof of **no subprocess/exec/kill-CLI invocation**;
    - `mode=ro` connect only, with writes raising.
  - **`test_isolation.py`:**
    - writer `append_durable` p99 ≤ 50 ms under a request flood (10 clients at 100 ms + 50-request bursts), and within 10 ms of baseline;
    - WAL checkpoint completes ≤ 2 s after load, with WAL ≤ 2× baseline;
    - a suspended dashboard never blocks the writer;
    - kill -9 has no effect;
    - the cache limits DB reads.
  - **Rendering:**
    - golden HTML per route and golden SVG equity/PnL from `golden_journal_7d`;
    - frozen JSON view-model schema;
    - deposit markers with an unchanged trading index;
    - HWM and drawdown unaffected by deposits;
    - TradeWhy complete, missing links marked, identical to the CLI, unknown id → 404;
    - all 24 predicates shown.
  - **`test_degraded_sources.py`:** `health.json` missing, empty, corrupt or partial, or stale; empty journal; missing journal; locked DB answering within `busy_timeout` + 100 ms; schema mismatch. Never a 500, never a hang.
  - **`test_security.py`:**
    - loopback-only bind, verified by `getsockname`;
    - `.env` never opened (audit hook plus canary);
    - XSS: examples plus a hypothesis property parsed with `html.parser`; PROGRESS.md renderer;
    - path traversal (encoded, backslash, NUL, absolute) → 404 with no out-of-tree opens;
    - security headers on 404/405;
    - no external assets.
  - **Performance:** `test_page_render_le_300ms_on_30day_journal`: every route p95 ≤ 200 ms (the judge's draft) **and** max ≤ 300 ms (the coordinator's budget) on `journal_30d`.
  - The DoD restates all of these as numeric criteria, plus coverage, mutation ≥ 80% on `views` **and `render`** (escaping), the manual light/dark check, and I9 before M8.
  - Added 3 red flags: snapshot regeneration without review, wall-clock reads in views, isolation tests on `:memory:`.
  - Binding constraint 1 corrected; see D1 below.
- **`99_orchestration`:**
  - I1: three margin-mode startup branch tests.
  - I5: `test_i5_liq_proximity_gap_flattens_then_locks`.
  - I9: named tests for D-C1…D-C4:
    - `test_dc1_dashboard_kill9_writer_unaffected`
    - `test_dc2_dashboard_suspended_120s_writer_unblocked_checkpoint_after_resume`
    - `test_dc3_ten_tabs_10min_writer_p99_le_50ms_wal_bounded`
    - `test_dc4_corrupt_health_json_panel_no_500_bot_unaffected`
  - I9: `test_i9_replay_hash_identical_with_and_without_dashboard` and `test_runtime_and_supervisor_never_import_or_spawn_dashboard`.
  - I9: 405 + `Allow` made explicit in `test_dashboard_has_no_write_route`.
  - The M7 dashboard row now includes "writer p99 ≤ 50 ms under dashboard load", as in the root.
- **`testkit`:**
  - new piece `journals.py` (`build_journal`, fixtures `golden_journal_7d`, `journal_30d`, `empty_journal`), built with 15 and used by 17, 18 and I9;
  - self-tests:
    - `test_pending_fixture_counts_written_not_green`
    - `test_gate_fails_when_pending_fixture_expired`
    - `test_pending_fixture_is_only_skip_allowed_on_protected_tests`
    - `test_gate_artifact_records_testkit_self_test_result`
    - `test_build_journal_deterministic_for_seed`
    - `test_golden_journal_7d_has_required_episodes`

### 5.3 New concerns from this pass

| # | Concern | Resolution taken / proposed |
|---|---|---|
| **D1** | The 18 draft said non-GET methods "get a 405 from the base class". stdlib `BaseHTTPRequestHandler` actually answers an undefined `do_<VERB>` with **501 Unsupported method**. The required "405 on POST/PUT/DELETE" test would fail against the design as written. Defining `do_POST` to return 405 would break the AST rule | **Fixed in 18's test section and binding constraint 1.** `parse_request()` is overridden to answer 405 with `Allow: GET, HEAD` for any verb other than GET/HEAD, before dispatch. The AST rule stays intact. The judge should confirm this one-line design clarification |
| **D2** | Performance budget: the judge's draft says p95 ≤ 200 ms; the coordinator asked for ≤ 300 ms | Both are kept: p95 ≤ 200 ms and max ≤ 300 ms. The stricter p95 is retained because it is cheap with the 2 s cache |
| **D3** | DNS rebinding. A loopback server can be read by a malicious web page through DNS rebinding. The dashboard is read-only and the data is demo, so the risk is low, but it exposes positions and the account's PnL | Proposal (design, not edited): reject requests whose `Host` header is not `127.0.0.1:<port>` or `localhost:<port>` (HTTP 421), with test `test_rejects_foreign_host_header`. Judge to rule |
| **D4** | The new sim behaviour `test_set_margin_mode_with_open_position_rejected` is **ASSUMED**; real demo behaviour is unrecorded | Its `SIM_FIDELITY.md` row is `ASSUMED`. The bot never relies on it (it never calls `set_margin_mode` with a position open, as tested in 99), so no safety gate depends on it |
| **D5** | `liq_buffer_ok` depends on `liquidation_price`, which REST `/v2/positions/margined` may report about 10 s late (§7.3). WS `positions` is preferred | Covered by `test_liq_ratio_prefers_ws_positions_falls_back_to_rest_margined` and the fail-closed "missing = red" test. No further action |
