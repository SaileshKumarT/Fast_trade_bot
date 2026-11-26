# 10 — Judge's Addendum: Tester gaps G1–G20 and user decisions

> Binding amendment to `07_judge_final_plan.md` (**J§x**). Inputs: `08_tester_strategy.md` (**T§x**) and `09_user_decisions.md` (**U-Qn**).
> Where this addendum and J differ, this addendum wins. The per-folder `CLAUDE.md` files already include everything below.

---

## 1. Overall ruling

I adopt the Tester's strategy (T§1–§7) **in full** as the test plan of record. That covers the layer pyramid L0–L11, the invariant catalogue INV-1…INV-14, every named test, the markers, the live-demo protocol and budgets, the acceptance-table definitions, and the dashboard. Named tests in T§2–§5 are **binding names**: the progress dashboard counts them, so renaming one requires editing T and the step's `CLAUDE.md` together.

The design in J is unchanged, apart from the additions below.

---

## 2. Rulings on G1–G20

| # | Ruling | Consequence |
|---|---|---|
| **G1** Shared test code | **Accepted.** A new **unnumbered** folder `testkit/` (distribution `deltabot-testkit`, package `deltabot.testkit`) at the project root. It is dev-only: import-linter forbids any production `deltabot.*` package from importing it. It is built **incrementally**, not as one step: <br>• clocks/sleeper doubles and builders with 01/02 <br>• hypothesis strategies with 02 <br>• payload library and scrubber with the capture session (G2) <br>• `fake_ws` with 05 <br>• `port_contract` with 12 <br>• `chaos`, `proc`, `assert_safe`, `acceptance` helpers, `gate`, `progress` with 99 <br>Each part's own self-tests must be green before the step that first uses it may pass its gate. It is not numbered because it has no production responsibility and so no trading gate (J§2.3: a boundary needs a trading or failure-isolation reason; testkit's reason is reuse). | `testkit/CLAUDE.md` exists; `scripts/dev_install.ps1` installs it right after 02. |
| **G2** Thin payload library | **Accepted.** A **payload capture session C0** is a mandatory prerequisite of the `05_ws` decoders and of the M2 gate. <br>• Script: `exchange_tests/capture_payloads.py` (Suite style, attended, ≤ $0.50 fees). It reuses the verified `exchange_tests/common.py` signer, so it does not wait for `04_rest`. <br>• Output: the scrubbed `testkit/payloads/` library. <br>• Coverage gate (M2): 100% of (v1 channel, action) pairs; ≥ 1 success body per `RestPort` endpoint; ≥ 15 distinct error bodies. <br>• It is a sub-step owned by `testkit/`, **not** a numbered folder. Its only code is the capture script and the scrubber, and renumbering would break the J step references that everyone now uses. | Schedule: after 01 (scrubber, `canonical_json`) and before the 05 decoders are written. |
| **G3** V1 may be unprovokable | **Accepted.** StopManager always enforces stop size == \|position\| from the position feed, whatever the bracket-leg behaviour. `12_sim` has `leg_sizing ∈ {filled, order, on_full}`. M5 may accept V1 = `UNVERIFIED` **only if** `OmsMachine` is green in all three modes. | 12, 13, M5 gate. |
| **G4** No injection point for demo chaos | **Accepted.** Port decorators `FaultyRestPort` and `FaultyStream`: <br>• live in `testkit.chaos`, and are wired by the runtime **only** with both `--fault-plan <toml>` and `--chaos-attended`, in mode `sim` or `live_demo`; <br>• are refused at config load when `env=live` (`test_fault_plan_refused_in_live`). <br>They wrap ports, not URLs, so the demo URL guard is untouched. | 99, testkit. |
| **G5** Separate processes cannot reach the in-process sim | **Accepted.** `SimHttpServer` (in `12_sim/io`) is a 127.0.0.1 HTTP front for `SimExchange`. To support it, `Settings.env` becomes `Literal["demo","live","sim"]`. Under `env="sim"`, **only** `http://127.0.0.1:<port>` / `ws://127.0.0.1:<port>` URLs are accepted, and under `env="demo"` only `*.testnet.deltaex.org`. Tests: `test_sim_env_accepts_only_loopback`, `test_demo_rejects_loopback`. | 01, 12, 99. |
| **G6** Real-time chaos too slow | **Accepted.** The M7 matrix runs in **virtual time** (≤ 30 min wall). Real-time runs are only the two attended demo scenarios. | 99, M7. |
| **G7** No sleep abstraction | **Accepted.** `01_foundation.clock` adds `class Sleeper(Protocol): async def sleep(self, s: float) -> None; def timeout(self, s: float) -> AsyncContextManager[None]`, with `RealSleeper` as the live implementation. Every `io` wait (backoff, watchdog, DMS ack interval, limiter, retry schedules) goes through it. The testkit gives `VirtualSleeper` and `VirtualTimeLoop`. A ruff banned-API rule forbids `asyncio.sleep`, `asyncio.timeout` and `time.sleep` outside `deltabot.foundation.clock`. httpx timeouts stay real, and are tested with respx side effects that raise `httpx.ReadTimeout`. | 01 and every io module. |
| **G8** Missing chaos rows | **Accepted.** C14 duplicate events, C15 out-of-order events, C16 backwards clock jump are added to M7. | M7 now has 16 rows × 20 seeds = 320 runs. |
| **G9** Parity needs an explicit backtest fill rule | **Accepted.** `SimExchange` gets `fill_mode="backtest_bar"` with exactly the screen's rule: <br>• entry fill price = next bar open + 2 bp in the trade direction; <br>• if that open is beyond `entry_price_cap`, the entry is a **miss**; <br>• gap stops fill at the worse of the stop and the open, plus 0.1% (10 bp); <br>• taker fee 0.059% per side. <br>The same rule is written in `S1_SPEC.md`, so the backtest fill rule is part of the spec. | 00, 12, 16. |
| **G10** Byte-identical replay under-specified | **Accepted.** `01_foundation.numbers.canonical_json(obj) -> bytes` (sorted keys, compact separators, Decimals normalised with `format(d.normalize(), "f")` but never in exponent form, `-0` → `0`). Commands are serialised only through it. Replay is tested under `PYTHONHASHSEED=0` and `=12345`. An AST rule forbids iterating a `set`/`frozenset` without `sorted()` in `engine`, `execution`, `risk`, `safety` and `reconciler`. | 01, 15. |
| **G11** Gate numbers without definitions | **Accepted.** The definitions in T§4.3/§4.4 are adopted. They are implemented **once**, in `deltabot.monitoring.acceptance`, which every gate uses (`python -m deltabot.monitoring.acceptance --rung M8|M9|M10`). "Portfolio = wallet" compares the portfolio **cash ledger** (deposits + realised − fees + funding) with `wallet.balance`, not equity. | 17, M8, M9, M10. |
| **G12** No mutation testing | **Accepted.** The mutation thresholds in T§2.0 and per step are part of the universal gate, run with cosmic-ray. If cosmic-ray cannot run on CPython 3.14 / Windows at step 01, the fallback is decided and recorded in 01: cosmic-ray under the oldest Python that runs the pure packages, or mutmut under WSL. The thresholds do not drop. | All steps, root `CLAUDE.md`. |
| **G13** Marker name | **Accepted.** One marker, `live_demo`, requiring both `--live-demo` **and** `DELTABOT_LIVE_DEMO=1`. The name `demo` is not used anywhere. | Root conftest, all steps. |
| **G14** "No new surprises" not machine-checkable | **Accepted.** `scripts/exchange_drift.py` re-runs the four `exchange_tests` suites and diffs them against a committed baseline (`exchange_tests/baseline/`). An empty diff is the universal-gate criterion for any step touching the exchange, and it is run weekly during M8–M10. A non-empty diff blocks the gate until the reference §24 and `SIM_FIDELITY.md` are updated. | Universal gate. |
| **G15** Payloads leak identifiers | **Accepted.** The scrubber replaces `user_id`, `meta_data.ip`, every IPv4/IPv6 literal and the key fingerprint with fixed placeholders. `test_payloads_scrubbed` is part of the `fast` profile and of the git pre-commit hook. | testkit. |
| **G16** 12B / armed DMS rot | **Accepted.** I7 also runs C1–C4 with `entry_tactic=12B` and with `dms=armed`, 20 seeds each (160 extra runs). | M7. |
| **G17** M9 consistency check has low power | **Accepted.** The M9 report states the minimal detectable effect. Verdict B criterion 4 is labelled "falsification only" until n ≥ 50 S1 trades. Given U-Q1, that n is realistically reached only in M10. | M9/M10 reports. |
| **G18** Research pipeline not validated | **Accepted as admissibility conditions** for `R2_verdict.md`: <br>• false-positive rate ≤ 5% (± 3%) on 200 zero-drift random walks; <br>• power ≥ 80% on 200 planted-edge series. <br>A verdict produced by a pipeline that fails either is "inadmissible", not "fail". | 00, R2. |
| **G19** Fuzz needs valid causal streams | **Accepted.** `testkit.strategies.event_streams(seed, hostile: bool)` is built from seeded `SimExchange` runs, which are valid by construction. It also has a hostile mode with duplicates, reorderings and unknown ids. | testkit, 15. |
| **G20** Power-loss durability untestable | **Accepted.** It is out of scope in 03's `CLAUDE.md`. Mitigation: <br>• the exchange is the final truth (sweep + reconcile); <br>• the **run id has a time floor**: `run_id = max(journal.last_run_id + 1, int(unix_seconds))`. Base36 of 10 digits is ≤ 7 chars, so the cid format becomes `{bot_tag:3}{run_id b36:7}{seq b36:≥6}` ≤ 32 chars. A journal tail lost to power failure can therefore never cause a cid to be reused. | 01 ids, 03. |

Additional captures accepted from T§4.2: **V7** (the WS sequence of a mark-triggered stop that triggers and fills) and **V8** (re-creating an existing `heartbeat_id`) are recorded during M5. **V9** is added in §3.1 below.

---

## 3. How the user decisions change the plan

### 3.1 U-Q1 — the wallet may be reloaded when it falls below $99

This changes **accounting and gating**, not sizing.

1. **A reload is an external deposit, never PnL.**
   - `08_portfolio` gets `on_external_cashflow(amount, ts, source)`.
   - A deposit:
     - raises `cash` and `equity`;
     - **raises the high-water mark by the same amount**, so drawdown is unchanged;
     - raises start-of-day equity by the same amount if it occurs intra-day, so day PnL is unchanged.
   - All performance statistics (R-multiples, expectancy, Sharpe, drawdown, A10 retirement statistics, Verdict B) are computed on **trading PnL**, i.e. on a deposit-neutral equity index (time-weighted: equity_t / (equity_{t−} + deposit)). A reload therefore never resets or improves any statistic.
2. **Detection.**
   - The reconciler reads `GET /v2/wallet/transactions` (`transaction_types=deposit`, §7.4) every cycle.
   - A matched deposit becomes an `ExternalCashflow` event.
   - A wallet balance change explained by neither fills, fees, funding nor a deposit transaction is wallet drift: after 2 cycles it triggers `LOCKED`.
3. **V9 [VERIFY on demo, before M8].** Does a demo reload appear as a `deposit` (or other) wallet transaction?
   - If it does not, the operator **must** record it before the bot next runs: `python -m deltabot.safety.kill --record-deposit <USD> --reason "<text>"`. This writes an `OperatorCommand(ExternalCashflow)` to the journal.
   - The reconciler then accepts the balance jump only if it equals a recorded operator deposit within 1e-6 USD.
4. **Operational rule.**
   - The bot never reloads.
   - The operator reloads only when the bot is stopped **or** all S1 symbols are flat.
   - Each reload is logged in `reports/deposits.csv` (UTC time, amount, reason, balance before and after).
5. **Sizing is unchanged.** It is strict floor, no round-up, cap 1 contract in M8–M9. At $100–$200 the result is mostly "1 contract or skip".
6. **M10 is reachable again, but redefined.** M10 no longer means a $10k account. It means "full risk framework at the actual capital". The 1-contract cap is lifted to the Sizer's output, with a hard ceiling of 20. M10 runs ≥ 8 weeks, and its main value is to reach **n ≥ 50 S1 trades** so Verdict B criterion 4 stops being "falsification only" (G17). Entry condition: Verdict A held at M9 close.
7. **Live-demo test budget.** The `demo_session` balance floor stays at **$150**. Tests never trigger a reload. If the balance falls below $150, live tests stop and the operator decides.
8. **New tests**, binding names:
   - `08`: `test_deposit_raises_hwm_drawdown_unchanged`, `test_intraday_deposit_day_pnl_unchanged`, `test_metrics_deposit_neutral`
   - `09`: `test_deposit_transaction_explains_wallet_jump`, `test_unexplained_wallet_jump_locks_after_2_cycles`, `test_operator_recorded_deposit_accepted`
   - `11`: `test_kill_cli_record_deposit_writes_operator_command`
   - `17`: `test_acceptance_cash_ledger_includes_deposits`

### 3.2 U-Q2 — no static IP

J's default stands, with these specifics:
- `ip_not_whitelisted_for_api_key` → `FatalConfig` → exit 2, no restart. The alert shows the IP the exchange saw, extracted from the error body.
- All IPs ever seen are recorded in `var/seen_ips.txt`, so the user can whitelist them all (§3, §24.3).
- Exchange stops stay in place. Under 12A nothing rests.
- M8 and M9 count calendar days but require data-path uptime ≥ 95% (M8). Runs are expected to be mostly attended or promptly restarted after an IP change.

### 3.3 U-Q3 — Windows Time service not answered

J's default stands:
- Skew is measured at startup and every 5 min.
- Warn when skew > 1 s; block entries when skew > 2 s.
- `expired_signature` is retried once, then entries are blocked (§5.3, §24.3).
- The panel never changes system settings.

### 3.4 U-Q4 — production public candles allowed for research

1. **Primary research source** = production public REST `https://api.india.delta.exchange/v2/history/candles`, with no key and read-only access.
   - The URL lives in `config/research.toml` (key `history_base_url`). Only `deltabot.research` reads that file.
   - Runtime `Settings` never contains a production URL. The URL guard is unchanged, and `test_runtime_settings_never_contain_production_host` is added to 01.
2. **Series**: `BTCUSD`, `ETHUSD`, `MARK:BTCUSD`, `MARK:ETHUSD`, `.DEXBTUSD`, `.DEETHUSD` at 1h and 4h; `FUNDING:BTCUSD`, `FUNDING:ETHUSD` at 1h. All are taken from production, as far back as available. Demo series are also downloaded for the overlap period.
3. **Demo-vs-production overlap report** (new R1 deliverable, `reports/R1_demo_vs_prod.md`). For each series over the overlap:
   - correlation of 1h log returns;
   - the share of bars with |close difference| > 0.1% and > 1%;
   - the count of bars flagged on one source but not the other.
   - **Rule:** S1's signal inputs must come from series whose demo and production versions agree (1h-return correlation ≥ 0.99 and ≤ 1% of bars differing by more than 0.1%). If the traded-price series fails this, the spec uses `MARK:` (index-based) for signals, in research **and** live.
4. **Production funding is real and variable** (unlike demo's pinned 0.01%). The screen applies the production funding history. This is the more pessimistic and more realistic choice for Verdict B. The M8 parity backtest, which runs on the bars the bot journaled, applies **demo** funding.
5. **Production product specs** (tick size, contract value) may differ from demo (§16, §22). Research sizing and costs use the **demo** contract specs, because the bot trades demo, applied to production prices.
6. **Rate etiquette.** The downloader keeps ≤ 20 weight/s per IP and sends the same `User-Agent`. Results are cached in `data/`, so a dataset is downloaded once.
7. **Verdict B power.** With production history (BTCUSD and ETHUSD perpetuals on Delta India go back several years), the "insufficient data" outcome becomes unlikely. If production history is still shorter than about 3 years per symbol, the J§1.4 rule applies as written.

---

## 4. Folder list after this addendum

`00_research`, `01_foundation`, `02_domain`, `03_journal`, `04_rest`, `05_ws`, `06_market_data`, `07_account_state`, `08_portfolio`, `09_reconciler`, `10_risk`, `11_safety`, `12_sim`, `13_execution`, `14_strategy`, `15_engine`, `16_backtest`, `17_monitoring`, `99_orchestration`, plus the unnumbered dev-only `testkit/`.

The schedule changes in only three ways:
- testkit is built alongside its first consumers;
- capture session C0 runs before the 05 decoders;
- V9 is checked before M8.
