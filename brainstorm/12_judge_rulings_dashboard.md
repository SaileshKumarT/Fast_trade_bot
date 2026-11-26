# 12 — Judge's rulings on the Tester review (C1–C10) and the read-only dashboard step

> Binding. Amends `07_judge_final_plan.md` (**J**) and `10_judge_addendum.md` (**A**). Inputs: `11_tester_review.md` (**R**) and the user's request for a dashboard.
> The affected `CLAUDE.md` files have been edited to match this document. Where this document and an older one differ, this one wins.

---

## Part 1 — Rulings on the Tester's open concerns

I accept every edit the Tester made in R §2. That covers the SAFE-1…SAFE-8 rename, the quirk-home table, the `full` profile excluding chaos, the progress planned-list union, the V-probe procedures, and the added test names. R §3 lists ten concerns. I rule on each below.

### C1 — 09 REST weight gate vs the deposit fetch

**Ruling: accepted, using an amortised gate plus an event-driven fetch.**

The reconciler weight gate becomes three conditions:
1. **Normal cycle:** ≤ 25. The expected value is 22.
2. **Amortised mean** over any 4 consecutive cycles: ≤ 25. The expected value is (3×22 + 32)/4 = 24.5.
3. **Peak single cycle:** ≤ 35.

In addition, a wallet-balance jump triggers an **immediate** `/v2/wallet/transactions` fetch in the same cycle, before any drift counting starts. The test for this is `test_wallet_jump_triggers_immediate_transactions_fetch_before_lock`.

*Why.* The quota is 20,000 weight per 5 minutes (§13). Our whole budget is about 22 weight every 45 s, which is about 150 per 5 minutes, or less than 1% of the quota. The literal "≤ 25 per cycle" was a proxy for "the reconciler is cheap". Amortisation preserves that intent and removes a gate that would fail by construction. The immediate fetch is the real safety point. Without it, a legitimate reload could race the 2-cycle wallet-drift LOCK, and a false LOCK stops trading for nothing (priority 2: know your state).

### C2 — V9 timing

**Ruling: accepted.** V9 is **removed from the M8 entry conditions**.

- M8 and M9 may start with V9 = `UNVERIFIED`.
- Until V9 is answered, the **operator-recorded deposit path is mandatory for every reload** (fail-closed). The reconciler accepts a balance jump only if it equals a recorded deposit within 1e-6 USD. Otherwise it LOCKs after 2 cycles.
- V9 is captured at the first real reload (`tests/live_demo/test_V9_reload_visible_as_wallet_transaction`).
- **No deliberate probe reload.** Draining the wallet below $99 on purpose would distort Verdict A statistics for no gain.

*Why.* M8 is paper trading. It places no orders, so the balance cannot change, and V9 is irrelevant to it. An unobservable precondition must never block a rung. Fail-closed handling makes the unknown harmless.

### C3 — The `change_margin` trigger is dead code

**Ruling: accepted.** v1 does **not** add margin. The trigger is redefined, and the `change_margin` path is removed from v1.

The liquidation-buffer rule is now two-tier, using **`ratio = |mark − liquidation_price| / |mark − stop_price|`**:

| Condition | Action |
|---|---|
| `ratio < 3` | Permission predicate `liq_buffer_ok` goes red: **entries blocked on that product**, plus a warning alert. Recovers automatically when ratio ≥ 3. |
| `ratio < 1.5` | KillState trigger `liq_proximity` → **FLATTENING** → LOCKED (A2-style flatten: reduce-only IOC at mark ∓ 1%, 3 attempts). |

`liquidation_price` comes from WS `positions` or from REST `/v2/positions/margined`. The margined endpoint may lag about 10 s, which is acceptable at these distances.

*Why.* With isolated margin at 5x, liquidation sits about 19% away and stops sit at most about 6% away, so ratio ≥ 3 holds by construction. Only a gap or a mis-set margin mode can break it. Adding margin automatically is a new write path with its own failure modes (it moves the liquidation price while a stop is pending). That is the wrong trade-off for a 1-contract demo bot (priority 1: fewer moving parts). Flattening a position whose stop is within 1.5× of its liquidation distance is the conservative action. `auto_topup` remains off.

### C4 — Margin mode is never verified

**Ruling: accepted.** There is a new startup step and a new permission predicate, `margin_mode_isolated`.

- **Source of truth.** Read `margin_mode` from any open position or order (both carry it, §24.5). When the account is flat with no orders, call **`PUT /v2/users/margin_mode {"margin_mode":"isolated","subaccount_user_id":<user_id>}`**:
  - `400 same_margin_mode` means **confirmed isolated**, and nothing changed.
  - Success means the account was not isolated and has now been switched. That is allowed only when flat with no orders. The bot journals it and raises a warning alert.
  - Any other error means the predicate stays red.
  - `user_id` comes from `/v2/users/trading_preferences` or from any order (§24.5).
- **Re-check.** The predicate is re-checked on every reconcile cycle, from any position or order `margin_mode` field seen. A value other than `isolated` turns it red.
- **Code changes.** `RestPort` gains `trading_preferences()` and `set_margin_mode(mode, user_id)`. `same_margin_mode` is classified as `ALREADY_DONE`. The 04 AST test no longer lists `/v2/users/margin_mode` as absent. The testkit quirk-home rows #21 (`cross` exists) and `margin_mode_subaccount` / `same_margin_mode` move from N/C to 04 and 99.
- **Tests:**
  - `test_startup_blocks_entries_if_margin_mode_not_isolated` (99, I1)
  - `test_same_margin_mode_means_confirmed` (04)
  - `test_margin_mode_predicate_red_on_non_isolated_field` (11)

*Why.* The liquidation-buffer logic and the 1R loss bound both assume isolated margin (§10.1). An unverified assumption that, if wrong, could let a loss drain the wallet is a priority-1 hole. The confirming call is idempotent and safe.

### C5 — Regression guard of 500 runs per non-verified leg mode

**Ruling: accepted as written.**

- If V1 is `UNVERIFIED`: 2,000 stateful runs **per** leg mode.
- If V1 is verified: 2,000 runs in the verified mode, plus 500 in each of the other two modes.

*Why.* The extra modes are cheap in virtual time. They keep the StopManager resize paths alive, and the exchange behaviour behind them could change silently, which the drift check would catch first.

### C6 — Contradictory test name

**Ruling: accepted.**
- Rename `test_198_equity_2pct_btc_stop_skips_size_zero` → `test_198_equity_2pct_btc_stop_per_table`.
- The deterministic skip row is `test_198_equity_3pct_btc_stop_skips_size_zero`.
- J§4.10's example is corrected: at $198 equity, 1R = $1.485.
  - A 2% BTC stop sizes **1** contract: the per-contract risk is about $1.21 + $0.07 fees.
  - A 3% stop **skips**: per-contract risk is about $1.82 + fees, which exceeds the budget.
- The Trader's table is the oracle. The Sizer is never changed to match a test name.

### C7 — V7 capture within C0

**Ruling: accepted.**
- C0 attempts V7 opportunistically. It places the stop about 0.3% from mark on the exerciser symbol, and gives up after 30 minutes.
- If V7 is not captured, it is captured in `13` demo scenario 4. Until then, the `05` test `test_stop_trigger_sequence_V7_decodes` is marked `pending_fixture`:
  - it is skipped with that reason;
  - it is counted as "written, not green" on the dashboard;
  - it **does not block M2**;
  - it **must be green at M5**.
- `pending_fixture` is the only skip reason allowed on a protected test. Its expiry milestone is recorded in the test (`@pytest.mark.pending_fixture(until="M5")`), and the gate scan fails if the expiry milestone has been reached.

### C8 — Inline quirk tags

**Ruling: accepted, no further edits.** The testkit quirk-home table is authoritative, and `test_quirk_traceability_complete` enforces it at M2 and M5. The root rule "read your step's rows in the quirk-home table" stands.

### C9 — testkit has no artifact

**Ruling: accepted, with one addition.**
- The pre-commit hook runs `scripts\test.ps1 -Profile fast` **from the root**, so `testkit/tests` is always included.
- Every step gate artifact also records the testkit self-test result.

### C10 — Power of criterion 4

Noted. The final report states that M10 is the first rung at which criterion 4 is more than falsification-only, and only if n ≥ 50 S1 trades is reached.

---

## Part 2 — New step `18_dashboard`: read-only local web dashboard

### What the user asked for

A local web page that shows:
- open positions with their stops;
- recent orders and fills;
- trades, each with its TradeWhy chain;
- the deposit-neutral equity curve, with reloads marked as deposits;
- daily PnL after fees and GST;
- health, permission predicates and KillState;
- active alerts;
- milestone progress.

### Binding constraints (from the user)

- **Strictly read-only.** There is no code path that places, cancels or amends an order, changes KillState, or unlocks. This is enforced structurally (below).
- **A separate process.** A dashboard crash can never affect trading. It binds to **127.0.0.1 only**, has no auth secrets, and **never reads `.env`**.
- **It never blocks the bot's SQLite writer.** It uses read-only WAL readers with a short `busy_timeout` and short transactions.
- **The emergency stop remains the kill CLI.** The dashboard *displays* the exact command and never runs it.

### Technology ruling: stdlib server, server-rendered HTML, server-side SVG charts

| Option | Verdict | Reason |
|---|---|---|
| **stdlib `http.server.ThreadingHTTPServer`, server-rendered HTML, server-side SVG charts** | **Chosen** | Zero new dependencies. Only `do_GET`/`do_HEAD` exist, so the write surface is structurally absent. The HTML and SVG output can be tested in pure Python with no browser. There is no JavaScript supply chain. `<meta http-equiv="refresh" content="5">` gives the 5 s auto-refresh. |
| Starlette/FastAPI + uvicorn | Rejected | Adds 3–5 packages. Its routing makes adding a POST route a one-line accident. Async does not help at 1 user and 5 s refresh. |
| Chart.js (vendored or CDN) | Rejected | A CDN means a network dependency and no pinned integrity. A vendored minified JS file is ~200 KB of unreviewable code. The charts needed are an equity line with deposit markers and daily PnL bars, which take about 150 lines of Python SVG. |
| Streamlit / Dash / Grafana | Rejected | Heavy dependencies or a separate server. Streamlit is designed for interactivity, which here is a risk. |

Charts are rendered by `deltabot.dashboard.svg`:
- `line_chart(points, markers)` and `bar_chart(bars)`;
- pure functions from data to an SVG string;
- styled by a small inline CSS that supports light and dark (`prefers-color-scheme`).

There are no external assets. Every page is self-contained HTML.

### Where it sits

- **Package:** `deltabot.dashboard`, folder `18_dashboard/`.
- **Depends on:**
  - `01` (numbers and timeutil only, **not** `config`);
  - `02` (types);
  - `03` (a new **`deltabot.journal.readonly.ReadOnlyStore`**);
  - `08` (`portfolio.metrics`, pure);
  - `17` (the pure TradeWhy chain builder and the report readers).
- **Build order:** it can start once 03, 08 and 17's reader APIs are frozen, alongside 15–17. Its gate requires 17 to be green.
- **Milestone:** M7, alongside 17.
- **Integration slice:** a new slice **I9 — Dashboard observer**. It runs after I5 passes, so there are real trades to show, and it **must pass before the M8 clock starts**, so the user has the dashboard for the whole of M8 to M10. I9 does not change the 480-run chaos matrix. Its isolation chaos tests (D-C1…D-C4) are its own.

### Supporting changes in other steps

- **03 journal.**
  - New module `readonly.py` with `ReadOnlyStore(path)`:
    - opens `file:<path>?mode=ro` with `uri=True`;
    - sets `PRAGMA query_only=ON` and `busy_timeout=200`;
    - uses one short connection per request;
    - exposes only `SELECT`-backed read methods.
  - New projection table `equity_points(ts_us, equity, cash_ledger, deposits_cum, trading_index, day_pnl_mtm)`.
  - New projection table `alerts(ts_us, level, msg, key, cleared_ts_us)`.
- **15 engine.** On a `Tick`, it emits `JournalNote(kind="equity_point")` every 60 s and on every fill or deposit. `RaiseAlert` commands are projected into `alerts`.
- **17 monitoring.** `TradeWhy` exposes a pure builder, `build_why_chain(store: ReadOnlyStore, trade_id) -> WhyChain`, used by both the CLI and the dashboard. The daily report JSON schema is frozen, and the dashboard reads it.

### Import rules (import-linter, root `pyproject.toml`)

- `deltabot.dashboard` may import **only** these deltabot modules: `deltabot.foundation.numbers`, `deltabot.foundation.timeutil`, `deltabot.domain`, `deltabot.journal.readonly`, `deltabot.portfolio.metrics`, `deltabot.monitoring.why`, `deltabot.monitoring.readers`.
- **Forbidden imports:**
  - deltabot packages: `deltabot.execution`, `deltabot.safety` (all of it), `deltabot.rest`, `deltabot.ws`, `deltabot.sim`, `deltabot.engine`, `deltabot.runtime`, `deltabot.risk`, `deltabot.reconciler`, `deltabot.strategy`, `deltabot.foundation.config`, and the journal writer `deltabot.journal.journal`;
  - third-party: `httpx`, `websockets`, `dotenv`, `subprocess`.
- **Nothing imports `deltabot.dashboard`.**
- **AST tests:**
  - every `sqlite3.connect` in the package uses a `mode=ro` URI;
  - no `do_POST`, `do_PUT`, `do_DELETE` or `do_PATCH` is defined;
  - no `os.system`, `subprocess` or `exec`.

### How it is launched

- `python -m deltabot.dashboard [--port 8765] [--var var] [--reports reports]`.
- Configuration comes from CLI flags or `config/dashboard.toml` (read with `tomllib`), and never from `.env` or `Settings`.
- It is started by the operator, or by an optional third Task Scheduler entry.
- The runtime and the supervisor **never** start it or depend on it.
- If it is down, the bot is unaffected. It holds no lock.

---

## Part 3 — Files changed by this document

- `09_reconciler`: C1.
- `11_safety`: C3, C4.
- `02_domain`: C3, C4.
- `04_rest`: C4.
- `10_risk`: C3, C6.
- `13_execution`: C5 confirmed.
- `05_ws`: C7.
- `testkit`: C4, C7, C9.
- `03_journal`, `15_engine`, `17_monitoring`: dashboard support.
- `99_orchestration`: C2, C4, I9, launch.
- Root `CLAUDE.md`: step map, graph, import rules, dashboard, operator commands, `pending_fixture`.
- New `18_dashboard/CLAUDE.md`.

---

## Part 4 — Rulings on the Tester's dashboard concerns (`11_tester_review.md` §5.3)

### D1 — 501 vs 405

**Ruling: confirmed.** The Tester is right: stdlib `BaseHTTPRequestHandler` answers an undefined verb with 501.

The handler overrides `parse_request()`. Any method other than GET or HEAD gets **405** with `Allow: GET, HEAD`, before dispatch. No `do_POST`, `do_PUT`, `do_DELETE` or other write handler is defined, so the AST rule holds.

Tests: `test_non_get_head_methods_return_405_with_allow_header` and `test_only_get_and_head_defined`, both [pre].

### D3 — DNS rebinding

**Ruling: accepted.** A malicious page can point a hostname at 127.0.0.1 and read loopback pages. Positions and PnL are private data, and the fix costs a few lines.

- In `parse_request()`, before the method check and before any data source is touched, a request is answered **421 Misdirected Request** unless its `Host` header is exactly `127.0.0.1:<port>` or `localhost:<port>`.
- The comparison ignores case, and the port must equal the bound port.
- A missing, empty or duplicated `Host` header also gets 421.
- The dashboard never sends CORS headers.
- Order of checks: base parse, then Host → 421, then method → 405, then dispatch.

Tests:
- `test_rejects_foreign_host_header` [pre]
- `test_accepts_loopback_host_headers`
- `test_host_check_precedes_method_check`
- `test_no_cors_headers_ever`

Gate entry: every route returns 421 for foreign or missing Host headers, with 0 source reads.

### D4 — An `ASSUMED` sim row for a margin-mode change with a position open

**Ruling: the row stays `ASSUMED`, and there is no demo probe.**

- The sim models the fail-closed branch: it rejects the change with `trading_not_allowed_on_current_margin_mode` (§10.1).
- We do not probe this on demo. The probe would try to switch margin mode while a position is open. If the exchange accepted it, the account's risk would change mid-position. That violates priority 1.
- Safety does not rest on the sim row. It rests on the guard `test_startup_never_calls_set_margin_mode_with_open_position_or_orders` (99), which is required at I1 and re-run at the M7 gate.
- Under J's `ASSUMED` rule, no safety gate depends on this row.
- If the real behaviour is ever observed incidentally, record it in reference §24 and update the row.

### D2 and D5

Accepted as resolved by the Tester:
- **D2:** p95 ≤ 200 ms **and** max ≤ 300 ms.
- **D5:** WS `positions` is preferred for the liquidation price, and a missing value means the predicate is red.

Applied to `18_dashboard/CLAUDE.md`, `12_sim/CLAUDE.md` and `99_orchestration/CLAUDE.md`.
