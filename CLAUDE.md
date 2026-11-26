# deltabot — master index

A trading bot for the **Delta Exchange DEMO (testnet)**. It is designed by a four-agent panel (Quant Trader, Software Developer, Tester, Judge) and built step by step from the folders listed below. Every step folder has its own `CLAUDE.md`, which is self-sufficient for building that step.

**Authoritative exchange reference:** `DELTA_DEMO_BOT_REFERENCE.md`. Read §24 (test findings) first, then the sections your step cites.

**Binding plan:** `brainstorm/07_judge_final_plan.md`, as amended by `brainstorm/10_judge_addendum.md` and `brainstorm/12_judge_rulings_dashboard.md`. The user's answers to the open questions are in `brainstorm/09_user_decisions.md`. The test plan of record is `brainstorm/08_tester_strategy.md`.

## Building: save and resume

All build work follows `BUILD_PROTOCOL.md`: one git worktree per step, a `PROGRESS.md` ledger per step, and a commit after every small work unit. Global status lives in `BUILD_STATE.md`. If a session stops for any reason, resume from those two files rather than starting over.

## Philosophy

**What this bot is.** A single-process, deterministic, fail-closed **execution system** for the demo exchange:
- REST sends actions, WebSocket brings state, and REST reconciles the two (§1, §18.4).
- **One pure core.** `Engine.handle(event) -> commands`. The same code runs live, paper, replay and backtest.
- **One sender.** Only the OMS (13) sends orders.
- **Every order is idempotent.** Its `client_order_id` is durable in the journal before the send, and it is never reused.
- **Every position is protected.** It has exactly one exchange-side stop that is reduce-only and triggered on mark price.

**The v1 strategy is S1:**
- 1h Donchian breakout;
- 4h EMA regime filter;
- ATR-percentile volatility gate;
- BTCUSD and ETHUSD;
- IOC-at-cap entries with an attached stop.

A tagged exerciser runs on `SOLUSD` to prove the mechanics.

**Priority order** (use it to break every tie):
1. never die;
2. know your state;
3. control costs;
4. then edge.

**Two separate verdicts. Never blur them.**

| Verdict | Means | How it is shown |
|---|---|---|
| A, *viable execution bot* | An engineering property | Proven on demo and in chaos tests (M5, M7, M9) |
| B, *viable trading bot* | A statistical claim | Supported only by out-of-sample walk-forward on real (production) price history, with pessimistic costs. The demo can falsify it but never prove it, because its order book is synthetic (§16) |

If A passes and B fails, the honest deliverable is: *"A safe, reconciled, protected execution bot. S1 shows no statistically demonstrated edge. Do not allocate real money."*

**Not in scope:** live money, market making, scalping, funding carry, multiple venues.

## Step map

| Folder | Package `deltabot.*` | Owns | Depends on |
|---|---|---|---|
| `00_research/` | `research` | Edge evidence, datasets, `S1_SPEC.md`, R2 verdict (offline) | — (uses 01/02/08 when ready) |
| `01_foundation/` | `foundation` | Config + URL guard, time units, Decimal, `canonical_json`, cids, Clock/Sleeper, redacting logs, git + toolchain | — |
| `02_domain/` | `domain` | Types, Event/Command unions, ports, error taxonomy, contract math, GST fees, validation, payloads, bar rules, Strategy protocol | 01 |
| `testkit/` (unnumbered, dev-only) | `testkit` | Shared test code: clocks, builders, strategies, payload library, fake WS, port contract, chaos, `assert_safe`, gate, progress | 01, 02 (grows with consumers) |
| `03_journal/` | `journal` | Write-ahead journal, SQLite projections, heartbeat rows, replay | 01, 02 |
| `04_rest/` | `rest` | Signed REST, limiter, skew, typed endpoints, sync client | 01, 02 |
| `05_ws/` | `ws` | WS lifecycle, decoders, sequence tracking | 01, 02, capture C0 |
| `06_market_data/` | `market_data` | Market view, freshness, ClosedBarResolver | 02 |
| `07_account_state/` | `account` | Exchange's view of orders, positions, fills, balances | 02 |
| `08_portfolio/` | `portfolio` | PnL, equity, HWM, deposits, trade ledger, metric definitions | 02, 07 |
| `09_reconciler/` | `reconciler` | Local vs REST diff and repair policy | 02, 07, 08 (04 via io) |
| `10_risk/` | `risk` | Sizer (floor, skip at 0), per-trade checks, runaway guard | 02, 06, 07, 08 |
| `11_safety/` | `safety` | Permission, KillState, naked-position rule, unknown-code policy, kill CLI, DMS, watchdog | 02, 03, 06, 07, 08 (04 via io) |
| `12_sim/` | `sim` | Simulated exchange (OMS double, chaos, backtest fills) | 01, 02 |
| `13_execution/` | `execution` | OMS, StopManager, tactics, unknown outcomes, sweep, executor | 02, 03, 07, 10, 11, 12 (04 via io) |
| `14_strategy/` | `strategy` | S1, indicators, orphan policy, exerciser | 02, 06, `S1_SPEC.md` |
| `15_engine/` | `engine` | `Engine.handle`, HealthAggregator, sequencer, replay | 02, 03, 06–11, 13, 14 |
| `16_backtest/` | `backtest` | Event-driven backtest, walk-forward, bootstrap, parity | 12, 14, 15, 00 |
| `17_monitoring/` | `monitoring` | Metrics, alerts, health file, reports, TradeWhy, acceptance engine | 02, 03, 08, 15, 16 |
| `18_dashboard/` | `dashboard` | **Read-only** local web dashboard. A separate process on 127.0.0.1:8765. Shows positions and stops, orders, fills, trades with TradeWhy, the deposit-neutral equity curve, daily PnL, health/KillState, alerts and progress | 01 (numbers, timeutil), 02, 03 (`readonly`), 08 (`metrics`), 17 (`why`, `readers`) |
| `99_orchestration/` | `runtime` | Wiring, lifecycle, supervision, slices I1–I9, acceptance runs | everything except 18 (the dashboard is never wired into the bot) |

### Parallelism graph

```
Day 1 ─► 00_research (R1 → R3 → R2; R2 must be delivered before M5 exits) ───────────────┐
         01 ─► 02 ─┬─► testkit (grows alongside)                                          │
                   ├─► 03 ───────────────┐                                                │
                   ├─► 04 ───────────────┤      capture C0 (after 01) ─► 05 decoders      │
                   ├─► 05 ───────────────┤                                                │
                   ├─► 06 ───────────────┤                                                │
                   ├─► 07 ─► 08 ─┬─► 09 ─┤                                                │
                   │             ├─► 10 ─┤                                                │
                   │             └─► 11 ─┤                                                │
                   └─► 12 ───────────────┴─► 13 ─┐                                        │
                          R3 (S1_SPEC frozen) ─► 14 ─┴─► 15 ─► 16 ◄────────────────────────┘
                                                        └─► 17 ─► 18_dashboard (read-only; build alongside 15–17)
                99_orchestration slices I1..I9 start as soon as their parts pass their gates
                (I9 = dashboard: after I5 and 18; must pass before the M8 clock starts)
```

Things that can run at the same time:
- 03, 04, 05, 06, 07 and 12 run in parallel after 02.
- 09, 10 and 11 run in parallel after 08.
- 13 and 14 run in parallel once 13's prerequisites are green and R3 exists.
- 17 runs alongside 15 and 16.
- 18 can be built alongside 15–17 once the `journal.readonly`, `portfolio.metrics` and `monitoring.why`/`readers` interfaces are frozen. Its gate needs 17 to be green.

## Shared conventions

### Python and environment

- **Python:** CPython **3.14.7**, from the existing `D:\projects\trading_bot\.venv` (GIL build).
- **Run commands with:** `D:\projects\trading_bot\.venv\Scripts\python.exe`.
- **Shell:** PowerShell 5.1. It has no `&&`; use `; if ($?) { ... }`.

### The `deltabot` namespace package (PEP 420)

- Each step folder is its own distribution, `deltabot-<pkg>`, with sources at `NN_name/src/deltabot/<pkg>/`.
- **No step ever ships `src/deltabot/__init__.py`.**
- `scripts/dev_install.ps1` installs the third-party packages with `-c constraints.txt`, then each step with `pip install --no-deps -e` in numeric order. `testkit` is installed right after `02_domain`.
- Import by absolute name only, e.g. `from deltabot.domain import TargetRisk`. No relative imports across steps, and no `sys.path` hacks.
- Inter-step dependencies are declared in each `pyproject.toml` under `[tool.deltabot] depends_on = [...]`.

### Import rules (enforced by import-linter and ruff, configured in the root `pyproject.toml`)

**Layering.** A higher layer may import a lower one, never the reverse:

`runtime` → `monitoring`, `backtest` → `engine` → `strategy`, `execution` → `safety`, `risk`, `reconciler` → `portfolio` → `account`, `market_data` → `rest`, `ws`, `journal`, `sim` → `domain` → `foundation`

**Pure packages:**
- These are `domain`, `market_data`, `account`, `portfolio`, `risk`, `strategy`, and the non-`io` modules of `reconciler`, `safety`, `sim`, `execution` and `engine`.
- They must not import `deltabot.rest`, `deltabot.ws`, `deltabot.journal`, `httpx`, `websockets`, `sqlite3`, `asyncio` or `threading`.
- They must not call `time.time`, `time.monotonic` or `datetime.now`, and must not use unseeded `random`.
- I/O lives only in `deltabot.<pkg>.io`.

**Restricted imports:**
- `asyncio.sleep`, `asyncio.timeout` and `time.sleep` are allowed only in `deltabot.foundation.clock`. Everything else uses `Sleeper`.
- `pandas`, `numpy` and `pyarrow` are allowed only in `research` and `backtest`.
- `sim` may be imported by production code only in `backtest` and `runtime` (sim mode).
- `research` may be imported only by `backtest`.
- **No production package may import `deltabot.testkit`.**

**Dashboard contract `dashboard-readonly` (ruling in `brainstorm/12`):**
- `deltabot.dashboard` may import **only**: `foundation.numbers`, `foundation.timeutil`, `domain`, `journal.readonly`, `portfolio.metrics`, `monitoring.why`, `monitoring.readers`.
- It is forbidden to import:
  - from deltabot: `execution`, `safety`, `rest`, `ws`, `sim`, `engine`, `runtime`, `risk`, `reconciler`, `strategy`, `foundation.config`, `journal.journal`;
  - third-party and stdlib: `httpx`, `websockets`, `dotenv`, `subprocess`.
- Nothing imports `deltabot.dashboard`.
- `monitoring.why` and `monitoring.readers` must themselves stay free of `rest`, `ws`, `safety`, `execution`, httpx and the journal writer.

**Determinism:**
- Never iterate a set without `sorted()` in `engine`, `execution`, `risk`, `safety` or `reconciler`.
- Commands are serialised only via `canonical_json`.

### Numbers and time

- Money and prices are `Decimal` everywhere; JSON is parsed with `parse_float=Decimal`.
- Floats are allowed only inside smoothing indicators (ATR, EMA) and in research code.
- Timestamps follow §4.2: seconds, ms, µs and ISO all occur. Convert them only through `deltabot.foundation.timeutil`.

### Tests

**Layout.** Tests live in `NN_name/tests/{unit,property,contract,component,live_demo}/test_<module>.py`, with no `__init__.py` files and `--import-mode=importlib`.

**Named tests.** The test names in each step's `CLAUDE.md` are binding, because the progress dashboard counts them.

**Markers** (`--strict-markers`):

| Marker | Default run? | Notes |
|---|---|---|
| `unit`, `property`, `contract`, `component`, `integration`, `replay` | yes | |
| `chaos` | no | |
| `stat` | no | |
| `live_demo` | **never** | Needs `--live-demo` **and** `DELTABOT_LIVE_DEMO=1` |
| `slow` | no | Any test > 5 s |
| `ref("§…")` | — | Metadata: trace to a reference row |
| `inv("INV-n")` | — | Metadata: invariant id. Quarantine is forbidden |
| `pending_fixture(until="Mn")` | — | The only allowed skip on a protected test (ruling C7). Counted "written, not green"; fails the gate scan at `Mn` |

**Hypothesis profiles:** `dev` (100), `ci` (1,000), `gate` (10,000, `derandomize=True`), selected with `HYPOTHESIS_PROFILE`.

**Timeouts:** `pytest-timeout` is 60 s per test, or 300 s for `slow`. `asyncio_mode = "strict"`.

**Rules:**
- No test reads the wall clock or sleeps in real time.
- A flaky safety test counts as a failing test.
- **No quarantine** (skip or xfail) is ever allowed for markers `property`, `chaos` or `replay`, or for any test tagged `inv(...)`.
- A failing hypothesis example found during a gate is pasted into the test as `@example(...)`, so it can never disappear.
- **Oracle independence.** A test's expected value never comes from the code under test or from a formula shared with it. Examples: recorded exchange outcomes, hand-computed tables, the independent research screen. A property that re-implements the production formula counts for nothing.
- **The only allowed skip on a protected test is `@pytest.mark.pending_fixture(until="Mn")`** (ruling C7). It counts as "written, not green", and the gate scan fails once milestone `Mn` is reached.
- **Fail-closed has its own tests.** Every "unknown" branch (unknown code, unknown order state, unknown leg size, unparseable body, missing field, incomplete snapshot) has a test showing it **blocks or locks**, never proceeds.

**Quirk traceability (every §24 row has a home).**
- The authoritative mapping is the **quirk-home table in `testkit/CLAUDE.md`**. It maps every §24.2 row, §24.3 row, §24.5 finding and §24.6 code to an owning step and a named test, or marks it `not consumed in v1` with the AST test that proves it.
- Each listed test carries `@pytest.mark.ref("§24.x:<id>")`.
- `test_quirk_traceability_complete` fails on any row without a tagged test. It must be ≥ 90% covered at M2 and 100% at M5.

**Invariants INV-1…INV-14** are catalogued in `brainstorm/08_tester_strategy.md` §1.4:
- protection, one stop per position, stops only tighten, no stop cancels while a position is open;
- no duplicate orders, cid durable before send, no entry unless permitted;
- the Sizer never rounds up, Decimal end to end, payload rules;
- byte-identical replay, no dropped account events, LOCKED persists, writes never auto-retried.

### `scripts\test.ps1 -Profile <p> [-Step NN]`

| Profile | What it runs | Budget |
|---|---|---|
| `fast` | Not slow, chaos, stat or live_demo; also the pre-commit hook | < 60 s |
| `full` | Everything except live_demo, stat and chaos (slow tests included), with coverage | < 10 min |
| `chaos` | The 99 chaos matrix | |
| `research` | `stat` tests | |
| `gate` | `python -m deltabot.testkit.gate --step NN`: ruff, mypy, lint-imports, tests, coverage, cosmic-ray mutation, exchange drift, then writes `reports/gates/NN_<UTC>.json`. Refuses on a dirty tree | |
| `live-demo` | Sets the env var and passes `--live-demo` | |
| `all` | `full` then `chaos` | |

There is no hosted CI. `-Profile all` is the CI.

### Universal gate (every step)

- All of the step's tests are green.
- ruff, `mypy --strict` (pure packages), and lint-imports report 0 errors.
- Coverage: pure packages ≥ 95% line and ≥ 90% branch; `io` modules ≥ 85% line.
- Mutation thresholds as stated per step.
- The public interface is frozen in the step's `CLAUDE.md`, and reviewed by the other signatory:
  - the Trader reviews 02, 08, 10, 11, 13, 14 and 16;
  - the Developer reviews the rest;
  - the Tester reviews every gate.
- If the step touches the exchange, `scripts/exchange_drift.py` shows an empty diff.
- The git tree is clean.
- **A gate with no artifact has not passed.**

### Secrets and safety rules

- **Never read, print, log or commit `.env`.** Only `deltabot.foundation.config.load_settings` reads it at runtime. Agents and tools must not open it.
- Log only key fingerprints (sha256[:8]). Never log the secret, `api-key` or `signature`.
- Recorded payloads are scrubbed: `user_id`, IPs and key fingerprints are removed.
- Demo URLs only, enforced by the guard in 01:
  - `env=demo` accepts only `*.testnet.deltaex.org`;
  - `env=sim` accepts only loopback;
  - `env=live` is not used in this project.
  - Production public candles are read **only** by `00_research`, via `config/research.toml` (U-Q4).
- Live-demo tests have budgets: fees ≤ $2 per session, 1 contract, balance floor $150. They use the `tst` cid prefix and leave everything flat.
- Wallet reloads (allowed below $99, U-Q1) are an **operator** action. They are journaled as external deposits and are never counted as PnL. The bot never reloads.
- Never change Windows system settings. The Windows Time service is not assumed; the bot measures clock skew and blocks entries above 2 s. There is no static IP: an IP change ends the run with exit 2.
- Make no exchange calls outside opt-in `live_demo` tests, the capture session, smoke scripts and attended runs.
- The dashboard is **read-only**:
  - it binds 127.0.0.1 only;
  - it reads the journal only through `mode=ro` SQLite;
  - it never reads `.env`;
  - it never runs any command.
- The emergency stop is **always** the kill CLI.

## Operator commands

| Command | Purpose |
|---|---|
| `python -m deltabot run --mode paper\|live_demo\|sim` | Run the bot (normally under the supervisor) |
| `python -m deltabot.runtime.supervise` | Supervisor: restarts on exit 1, never on exit 2 |
| `python -m deltabot.safety.watchdog` | External watchdog: cancels only non-protective limit orders if the bot dies |
| `python -m deltabot.safety.kill [--product SYM] [--flatten]` | **Emergency stop.** Default cancels non-protective orders only; `--flatten` closes positions, then cancels everything. Works with the bot stopped |
| `python -m deltabot.safety.kill --unlock --reason "..."` | Clear `LOCKED` (journaled) |
| `python -m deltabot.safety.kill --record-deposit <USD> --reason "..."` | Record a wallet reload as an external deposit (U-Q1) |
| `python -m deltabot.dashboard [--port 8765]` | **Read-only** web dashboard at `http://127.0.0.1:8765`. It cannot trade or stop trading |
| `python -m deltabot.monitoring.daily --date YYYY-MM-DD` | Daily report |
| `python -m deltabot.monitoring.why --trade <id>` | TradeWhy chain for one trade |
| `python -m deltabot.monitoring.acceptance --rung M8\|M9\|M10` | Compute a rung's gate |
| `python -m deltabot.engine.replay --run <id> --verify` | Byte-identical replay check |
| `python -m deltabot.testkit.progress` | Rebuild `reports/PROGRESS.md` |

## How to start a step

1. **Check prerequisites.** Read the step's `CLAUDE.md` "Prerequisites" and confirm each prerequisite's gate artifact exists in `reports/gates/`.
2. **Read context.** Read the step's cited reference sections (`DELTA_DEMO_BOT_REFERENCE.md`), §24 first.
3. **Write the `[pre]` tests first.** They must fail (red) before the implementation exists. Use the exact names listed.
4. **Implement**, honouring the interface, invariants and import rules.
5. **Run tests.** Use `scripts\test.ps1 -Profile fast -Step NN` while iterating, then `-Profile full`.
6. **Run live-demo tests** only if the step has them and the user is present: `-Profile live-demo -Step NN`.
7. **Run the gate:** `scripts\test.ps1 -Profile gate -Step NN`. It writes the artifact.
8. **Record decisions.** Note any decision or deviation in the step's `CLAUDE.md` "Decisions" section. Interface changes need the judge's approval and an update to every dependent step's `CLAUDE.md`.

## Milestone dashboard

Run `python -m deltabot.testkit.progress` to produce `reports/PROGRESS.md`. Status values:
- **NOT STARTED**
- **RED:** tests written, some failing
- **AMBER:** automated tests green, a demo or duration criterion pending
- **GREEN:** artifact exists at a clean SHA

| M | Steps / slices | Gate (summary) |
|---|---|---|
| R1 / R3 | 00 | Datasets, QA, demo-vs-prod overlap, holdout sealed / `S1_SPEC.md` frozen |
| M1 Foundation | 01, 02, 03 | Properties at 10,000 with 0 failures; fee exact to 8 dp; kill-during-write 100/100; 0 cid collisions; mutation ≥ 90% on critical modules |
| M2 Gateway | 04, 05 (+ C0) | 0 `UNEXPECTED` codes; payload library coverage; 100% of payloads decode; limiter property 10,000 / 0; demo smoke 3/3; WS soak 30 min (3/3 reconnects ≤ 10 s, ≤ 120 connects); drift diff empty; quirk matrix ≥ 90% |
| M3 State | 06–09, I1–I3 | 24/24 bars × 4 series; portfolio = wallet ≤ 1e-6; reconciler 250/250, 0 false positives |
| M4 Limits | 10, 11, I4 | Trader tables 100%; transitions 100%; no stop-cancelling transition; V6 |
| M5 Protected execution | 12, 13, I5 | 2,000 stateful runs with 0 violations (all 3 leg modes if V1 is `UNVERIFIED`); demo 24/24; max naked ≤ 5 s; UNKNOWN ≤ 60 s; V1–V8; quirk matrix 100%; **R2 verdict delivered** |
| M6 Parity | 14, 15, 16, I6 | 100% bars and sides; ≤ 0.1 bp per trade; ≤ 0.5% total; parity-harness self-test; look-ahead suite; replay 10/10; I6 3/3 |
| M7 Runtime and chaos | 17, 18, I7, I9 | `assert_safe` 100% over 480 runs (C1–C16 × 20 seeds + G16 variants); recovery ≤ 120 s; watchdog ≤ 90 s; why-drill ≤ 5 min; I9 dashboard: no write route, writer p99 ≤ 50 ms under dashboard load, D-C1–D-C4 pass |
| M8 Paper | I8 (+ I9 passed) + 14 days | 100% decision parity; uptime ≥ 95%; V9 not required (ruling C2) |
| M9 One contract (Verdict A) | 28+ days | ≥ 30 round trips (≥ 15 S1); 100% protection; 0 duplicates; ledger = wallet; fee ratio in [0.98, 1.02] |
| M10 Full framework at actual capital (Verdict B evaluation) | 8+ weeks | Verdict A holds; live R inside the bootstrap 90% CI; live/sim in [0.8, 1.2]; A10 not breached |

Full details are in `99_orchestration/CLAUDE.md`.

## Brainstorm documents

| Document | Contents |
|---|---|
| `brainstorm/01_quant_trader_opening.md` | Trader: philosophy, S1–S4, risk framework, validation ladder |
| `brainstorm/02_software_dev_opening.md` | Developer: deterministic core, layers, failure modes |
| `brainstorm/03_quant_trader_rebuttal.md` | Trader rebuttal |
| `brainstorm/04_software_dev_rebuttal.md` | Developer rebuttal |
| `brainstorm/05_joint_proposal.md` | Joint proposal |
| `brainstorm/06_quant_trader_signoff.md` | Trader sign-off: A1–A11, metric definitions, Verdicts A/B |
| `brainstorm/07_judge_final_plan.md` | **Binding plan** |
| `brainstorm/08_tester_strategy.md` | **Test plan of record** |
| `brainstorm/09_user_decisions.md` | User answers Q1–Q4 |
| `brainstorm/10_judge_addendum.md` | **Binding amendments:** G1–G20, user-decision consequences |
| `brainstorm/11_tester_review.md` | Tester review of all CLAUDE.md files; concerns C1–C10 |
| `brainstorm/12_judge_rulings_dashboard.md` | **Binding:** rulings C1–C10, plus the read-only dashboard step (18) |
