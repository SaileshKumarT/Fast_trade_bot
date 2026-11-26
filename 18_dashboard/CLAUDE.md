# Step 18 — Dashboard: read-only local web view of the bot

**Mission.** Give the user a local web page (`http://127.0.0.1:8765`) that shows what the bot is doing and has done:
- open positions with their stops;
- recent orders and fills;
- trades, each with its full TradeWhy chain;
- the deposit-neutral equity curve, with wallet reloads marked as deposits;
- daily PnL after fees and GST;
- health, permission predicates and KillState;
- active alerts;
- milestone progress.

The dashboard is **strictly read-only**. It has no endpoint, button or code path that can place, cancel or amend an order, change KillState, or unlock. The emergency stop is still the kill CLI. The dashboard shows the exact command to run, but never runs it.

**Where it sits.** It is a separate process, `python -m deltabot.dashboard`, independent of the bot. It reads:
- the journal, through `deltabot.journal.readonly.ReadOnlyStore` (SQLite `mode=ro`, WAL reader);
- `var/health.json`;
- `reports/` (daily reports, gate artifacts, `PROGRESS.md`).

Nothing in the bot imports it, starts it or depends on it. If the dashboard crashes, hangs or is never started, trading is unaffected.

## Why this is a separate part

- **Failure isolation (J§2.3, principle 1).** A UI is the most likely component to be changed casually and to crash. In its own process with read-only access, the worst it can do is show stale data.
- **Single responsibility.** It owns presentation only. It owns no trading risk. Its numbers come from the single metric definitions (`portfolio.metrics`), the single TradeWhy builder (`monitoring.why`) and the persisted reports, so it can never disagree with the acceptance engine.
- **Structural read-only-ness.** Read-only is enforced by what the package *cannot* import or define, not by convention. This step is the user's addition to the plan, ruled in `brainstorm/12_judge_rulings_dashboard.md`.

## Prerequisites

| Step | What must be green |
|---|---|
| `01_foundation` | `numbers`, `timeutil` |
| `02_domain` | types |
| `03_journal` | **`readonly.ReadOnlyStore`**, plus the `equity_points` and `alerts` projections |
| `08_portfolio` | `metrics` |
| `17_monitoring` | `monitoring.why.build_why_chain`, `monitoring.readers`, the frozen daily-report schema |
| `15_engine` | emits `equity_point` notes |

Build work can start once those interfaces are frozen, alongside 15–17. The **gate** needs 17 green.

## Binding constraints

1. **Read-only.** Only `do_GET` and `do_HEAD` are defined. Any other method gets `405` with `Allow: GET, HEAD` from an overridden `parse_request()` (the stdlib base class alone would answer 501). There are no forms and no query parameter that triggers an action. Every SQLite connection uses `file:...?mode=ro` with `PRAGMA query_only=ON`.
2. **Separate process, loopback only.** It binds `127.0.0.1` only and refuses any other bind address at startup. It has no auth secrets and **never reads `.env`** or `deltabot.foundation.config`.
3. **Never block the writer.** It is a WAL reader with `busy_timeout=200` ms. Each request uses one short read transaction and closes its connection. A SQLite progress handler aborts any read that runs longer than 1 s, so a long-running reader can never starve the WAL checkpoint. Results are cached for 2 s, so 5 s auto-refresh × N tabs does not multiply load.
2a. **Host-header allow-list, against DNS rebinding (ruling D3).** Any request whose `Host` header is not exactly `127.0.0.1:<port>` or `localhost:<port>` is answered **421 Misdirected Request**, with no body data. Case does not matter; the port must match the bound port. A missing or duplicated `Host` header also gets 421. The check runs in the overridden `parse_request()` **before** routing and before any data source is touched. There is no CORS: the dashboard never sends `Access-Control-Allow-*`.
4. **Emergency stop.** It is displayed as text only, e.g. `python -m deltabot.safety.kill --product BTCUSD`, plus a `--flatten` variant with a warning. There is no `subprocess`, `os.system`, `exec` or shell.

## Technology (ruled; see `12_judge_rulings_dashboard.md`)

- **Server:** stdlib `http.server.ThreadingHTTPServer` with one `BaseHTTPRequestHandler` subclass.
- **HTML:** server-rendered from small Python functions (`html.escape` on every value). There is no template engine.
- **Charts:** server-side **SVG** from `deltabot.dashboard.svg`. There is no JavaScript library, no CDN and no vendored JS.
- **Auto-refresh:** `<meta http-equiv="refresh" content="5">`.
- **Theme:** inline CSS with light and dark themes (`prefers-color-scheme`).
- **New dependencies:** none.

## What to build

Package `deltabot.dashboard` at `18_dashboard/src/deltabot/dashboard/`.

### `__main__.py`

```
python -m deltabot.dashboard [--host 127.0.0.1] [--port 8765] [--var var] [--reports reports] [--config config/dashboard.toml]
```

- `--host` must be `127.0.0.1` or `localhost`. Any other value exits 2.
- The config is read with `tomllib`. It never reads `.env`.
- The process prints the URL and a "READ-ONLY" banner.

### `server.py`

`make_server(cfg: DashboardConfig, sources: DataSources) -> ThreadingHTTPServer`, with the handler `DashboardHandler(BaseHTTPRequestHandler)`. It implements only `do_GET` and `do_HEAD`.

Every HTML page includes `?format=json`, which returns the same view-model as JSON for tests and scripts.

| Route | Page |
|---|---|
| `/` | Overview |
| `/positions` | Open positions + stops |
| `/orders` | Recent orders |
| `/fills` | Recent fills |
| `/trades` | Trade list |
| `/trades/<id>` | One trade's TradeWhy chain |
| `/equity` | Equity curve |
| `/pnl` | Daily PnL |
| `/health` | Health, predicates, KillState |
| `/alerts` | Alerts |
| `/progress` | Milestones |

Security headers on every response:
- `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:`
- `X-Content-Type-Options: nosniff`
- `Cache-Control: no-store`

### `sources.py` — `DataSources`

Holds `ReadOnlyStore(var/journal.db)`, `read_health(var/health.json)`, `read_daily_report(reports/daily/*.json)`, `read_gate_artifacts(reports/gates)` and `read_progress_md(reports/PROGRESS.md)`.

Rules:
- Results are TTL-cached for 2 s.
- A failure in any source is shown as a "source unavailable" panel. It is never a 500 and never a crash.
- A file older than 15 s shows a **STALE** badge. For example, if `health.json` is older than 15 s, the bot is down or hung.

### `views.py` — pure view-model builders

Each builder turns data into a frozen dataclass:

**`overview(...)`**
- KillState badge: NORMAL green; DAY_STOP amber; FLATTENING and LOCKED red.
- Per-product entries/exits permission.
- Count of open positions, each with its stop status.
- Today's PnL, active alert count, current milestone.

**`positions(...)`**
- Fields: symbol, side, size, entry, mark, unrealised PnL, stop price, stop age/confirmation, distance to stop in % and in R, liquidation price and the buffer ratio `|mark−liq|/|mark−stop|`.
- **A position without a confirmed pending stop is shown in red, with the naked seconds.**

**`orders` / `fills`**
- Fields: cid, exchange id, state, type, price, stop, size, filled, reduce-only, time, reason, and role/commission for fills.
- Exerciser rows are tagged.

**`trades(...)`**
- Fields: strategy, symbol, entry/exit, R-multiple, fees (GST incl.), funding, net.
- Links to `/trades/<id>`.

**`trade_why(id)`**
- Renders `build_why_chain` as an ordered timeline. Missing links are marked "missing".

**`equity(...)`**
- Two SVG lines from `equity_points`: equity (USD), and the deposit-neutral trading index.
- **Deposit markers** come from `deposits()` (U-Q1). Each shows the amount and the "deposit — not PnL" label.
- The HWM line and the current drawdown % are drawn too.

**`pnl(...)`**
- A daily bar chart of MTM PnL after fees (GST incl.) and funding, net of deposits.
- A table per day: realised, unrealised change, fees, funding, deposits (separate column), net.

**`health(...)`**
- Every permission predicate per product, green or red, with its reason.
- KillState plus its cause and time.
- Feed ages, skew, loop lag, last reconcile age.
- DMS policy, watchdog heartbeat age, mode (paper / live_demo), run id, hashes.

**`alerts(...)`**
- Active (uncleared) alerts first, by severity, then the last 100.

**`progress(...)`**
- `PROGRESS.md` rendered (tables and headings only, with a tiny safe renderer).
- The latest gate artifact per step/milestone and the current rung's day count.

**Footer on every page:** the emergency-stop panel with the kill CLI commands as copyable text, and the note: "The dashboard cannot trade or stop trading. Run this in a terminal."

### `svg.py`

Pure functions:
- `line_chart(series: list[Series], markers: list[Marker], *, width, height) -> str`
- `bar_chart(bars: list[Bar], *, width, height) -> str`

Rules:
- Decimal values are converted to float **only for pixel coordinates**. Labels use the Decimal string.
- Axes and ticks are drawn.
- Every chart has an empty-data rendering.
- Every chart has a `<title>` for accessibility.

### `render.py`

`page(title, body_html) -> bytes` and the table, badge and panel helpers. Every dynamic value goes through `html.escape`.

### `config/dashboard.toml` (new file at the root `config/`)

`host = "127.0.0.1"`, `port = 8765`, `var_dir`, `reports_dir`, `refresh_s = 5`, `cache_ttl_s = 2`, `kill_cli_products = ["BTCUSD","ETHUSD","SOLUSD"]`.

## How to build

- **Python and libraries:** Python 3.14.7. Stdlib only: `http.server`, `sqlite3` (through `ReadOnlyStore` only), `html`, `json`, `tomllib`, `dataclasses`, `decimal`, `threading`.
- **Patterns:**
  - pure view builders, so the logic is testable without a server;
  - a thin handler that only routes and renders;
  - caching and fault tolerance in `sources`.
- **Reference sections:**
  - §7.3–§7.5: the position, wallet and fill fields to display;
  - §10.3: GST-inclusive fees;
  - §10.5: liquidation price;
  - §18.4.7: "use the UI to visually confirm what the bot did". The demo exchange's own UI remains the external cross-check.
- **Pitfalls:**
  - Don't open SQLite without `mode=ro`.
  - Don't hold a connection across requests.
  - Don't render unescaped strings: cids and alert messages come from data.
  - Don't bind `0.0.0.0`.
  - Don't compute metrics locally; import `portfolio.metrics`.
  - Don't show the equity curve with deposits as gains.
  - On Windows, `ThreadingHTTPServer` must use daemon threads so Ctrl+C exits cleanly.

## Import rules (import-linter contract `dashboard-readonly`, root `pyproject.toml`)

**Allowed deltabot imports, and only these:**
- `deltabot.foundation.numbers`
- `deltabot.foundation.timeutil`
- `deltabot.domain`
- `deltabot.journal.readonly`
- `deltabot.portfolio.metrics`
- `deltabot.monitoring.why`
- `deltabot.monitoring.readers`

**Forbidden:**
- deltabot packages: `deltabot.execution`, `deltabot.safety` (entire package, including the kill CLI), `deltabot.rest`, `deltabot.ws`, `deltabot.sim`, `deltabot.engine`, `deltabot.runtime`, `deltabot.risk`, `deltabot.reconciler`, `deltabot.strategy`, `deltabot.foundation.config`, and the journal writer `deltabot.journal.journal`;
- other modules: `httpx`, `websockets`, `dotenv`, `subprocess`.

**No package may import `deltabot.dashboard`.**

**ruff banned-API rules in this package:** `os.system`, `subprocess`, `exec`, `eval`, `sqlite3.connect` (must go through `ReadOnlyStore`).

## Interfaces exposed to later steps

- The CLI `python -m deltabot.dashboard`.
- The route list above, and its `?format=json` view-models, which are frozen for the 99 I9 slice tests.
- The dashboard exposes nothing importable.

## What to test

### Ground rules

**Fixtures.** Every test uses journals built by **`testkit.journals`** (see `testkit/CLAUDE.md`). They are produced from seeded `SimExchange` runs through the real engine, so their content is valid by construction:
- `golden_journal_7d` (seed 7): 2 S1 symbols plus the exerciser; at least 1 deposit; at least 1 naked-window episode; at least 1 trade whose TradeWhy chain lacks a link.
- `journal_30d` (seed 30): the performance fixture, with `equity_points` every 60 s, about 43,200 rows.
- `empty_journal` (schema v1, no rows).

**Time.** Views receive `now_ns` (`ManualClock`), never the wall clock, so snapshots and staleness are deterministic.

**Snapshots.** Golden HTML/SVG files live in `18_dashboard/tests/golden/`. They are regenerated **only** with `--update-golden` plus a reviewed diff. Regenerating to make a red test green is a red flag.

**Implementation note for the 405 tests.** `BaseHTTPRequestHandler` answers an undefined method with **501**, not 405. To get 405 **without** defining `do_POST` and the other write handlers, the handler overrides `parse_request()`. Any `self.command` not in {GET, HEAD} gets `405` with `Allow: GET, HEAD`, before dispatch. The AST rule "only `do_GET`/`do_HEAD` defined" still holds. This design is **confirmed by ruling D1**.

The same `parse_request()` override applies the Host allow-list (ruling D3), in this order:
1. the base parse;
2. the Host check → 421;
3. the method check → 405;
4. dispatch.

### [pre] — write these first (red before any server code)

- `test_only_get_and_head_defined` (AST: no `do_*` other than `do_GET` and `do_HEAD` in any class)
- `test_non_get_head_methods_return_405_with_allow_header`. A live server on an ephemeral port receives POST, PUT, DELETE, PATCH, OPTIONS, TRACE and an unknown verb on **every** route. Each MUST answer 405 with `Allow: GET, HEAD`. The journal row count and file hashes are unchanged.
- `test_import_contract_dashboard_readonly` (lint-imports contract `dashboard-readonly`)
- `test_every_sqlite_connect_is_readonly_store_mode_ro` (AST: the only `sqlite3.connect` reachable from the package is in `journal.readonly`, with a `mode=ro` URI)
- `test_refuses_non_loopback_bind`
- `test_every_dynamic_value_escaped`
- `test_rejects_foreign_host_header` (ruling D3)

### `test_readonly_proof.py` — read-only, structurally

- `test_only_get_and_head_defined`
- `test_route_table_scan_get_head_only`. The router table is scanned; every route maps to a pure view builder, and there are no forms and no `<button>`/`<form>` elements in any rendered page.
- `test_non_get_head_methods_return_405_with_allow_header`
- `test_query_params_never_mutate_state`. Hypothesis fuzzes the query strings and paths of every route (200 examples per route). A SHA-256 of `journal.db`, `-wal`, `health.json` and `reports/` MUST be identical before and after.
- `test_import_contract_dashboard_readonly`
- `test_no_subprocess_exec_or_kill_cli_invocation`. Two parts:
  - AST: no `subprocess`, `os.system`, `os.exec*`, `os.spawn*`, `os.startfile`, `exec`, `eval`, `runpy`, or import of `deltabot.safety`;
  - runtime: a `sys.addaudithook` records `subprocess.Popen`, `os.system`, `os.exec`, `os.spawn` and `os.startfile` events during a full crawl of every route, and MUST record **zero**.
- `test_kill_command_displayed_as_text_only` (the command appears as escaped text in a `<code>`/`<pre>` block; no link, form or handler)
- `test_every_sqlite_connect_is_readonly_store_mode_ro`
- `test_readonly_store_write_raises` (INSERT, UPDATE, DELETE, CREATE and `PRAGMA journal_mode=DELETE` all raise `sqlite3.OperationalError`; complements 03's `test_readonly_store_cannot_write`)
- `test_query_only_pragma_set`
- `test_connection_closed_after_request` (no connection held across requests; checked via an open-handle counter)
- `test_long_read_aborted_after_1s` (progress handler)

### `test_isolation.py` (component, `slow`; real SQLite WAL on the real disk; real bot-style writer in a subprocess)

- `test_writer_p99_le_50ms_under_request_flood`. The writer subprocess runs `append_durable` at 20/s. Meanwhile:
  - (a) 10 clients poll every route every 100 ms for 60 s;
  - (b) a burst of 50 concurrent requests is sent every 5 s.
  The writer's `append_durable` p99 MUST be ≤ 50 ms and within 10 ms of the same run without the dashboard.
- `test_wal_checkpoint_not_blocked`. Under the same load, `PRAGMA wal_checkpoint(PASSIVE)` from the writer side reports all frames checkpointed within 2 s of load stopping. During load, the `-wal` size stays ≤ 2× its size in the no-dashboard baseline.
- `test_suspended_dashboard_never_blocks_writer`. The dashboard is suspended (psutil) for 120 s mid-request while holding a read transaction. The writer p99 stays ≤ 50 ms, and a full checkpoint completes within 2 s of resume. This is the unit-level twin of I9 D-C2.
- `test_dashboard_kill9_no_effect_on_writer`
- `test_cache_ttl_2s_limits_db_reads` (N tabs at 5 s refresh cause ≤ 1 DB read per source per 2 s)

### `test_views.py` and `test_golden.py` — rendering (pure; golden journal)

Golden snapshots:
- `test_golden_html_snapshot_per_route` (all 11 routes plus `/trades/<id>` for 2 ids, from `golden_journal_7d`)
- `test_golden_svg_equity_and_pnl_snapshots`
- `test_json_view_models_schema_frozen` (`?format=json` per route matches the frozen schema used by I9)

Positions:
- `test_positions_show_stop_and_distance_in_R`
- `test_naked_position_rendered_red_with_seconds`
- `test_liq_buffer_ratio_displayed` (ratio `|mark−liq|/|mark−stop|`; amber < 3, red < 1.5, the same thresholds as rulings C3/11)

Equity and PnL (deposit-neutral):
- `test_equity_curve_deposit_markers_and_neutral_index` (a marker at each deposit's `ts_us` with the amount and the label "deposit — not PnL"; the trading index is continuous across the deposit, i.e. unchanged by it)
- `test_deposit_not_shown_as_pnl` (daily PnL bar and table: the deposit only in its own column)
- `test_hwm_and_drawdown_unchanged_by_deposit`
- `test_daily_pnl_after_fees_gst_and_funding_matches_daily_report` (to the cent; the oracle is the frozen daily-report JSON from 17)
- `test_metrics_imported_not_recomputed` (AST: no arithmetic metric definitions in `views`; values come from `portfolio.metrics`)

TradeWhy:
- `test_trade_why_chain_complete`
- `test_trade_why_matches_monitoring_why_cli` (the same `build_why_chain` output as `python -m deltabot.monitoring.why` for every trade in the fixture)
- `test_trade_why_missing_link_marked` (shown as "missing", never a 500)
- `test_trade_why_unknown_id_404`
- `test_exerciser_rows_tagged`

Health and alerts:
- `test_health_lists_every_permission_predicate` (all 24 per product, including `margin_mode_isolated` and `liq_buffer_ok`)
- `test_killstate_badge_colours`
- `test_alerts_active_first_by_severity`

Progress:
- `test_progress_md_rendered_tables_only`

### `test_degraded_sources.py` — never a 500, never a hang

- `test_health_json_missing_shows_unavailable_panel`
- `test_health_json_empty_shows_unavailable_panel`
- `test_health_json_corrupt_or_partial_shows_unavailable_panel` (truncated JSON, wrong types, BOM)
- `test_stale_health_file_badge_after_15s`
- `test_empty_journal_every_route_renders_empty_state` (`empty_journal`; each chart has its empty rendering)
- `test_missing_journal_file_shows_unavailable_panel`
- `test_locked_db_returns_within_busy_timeout_with_panel`. A second process holds the DB in a state that makes reads fail (an exclusive-mode connection, or a checkpoint in `RESTART`/`TRUNCATE`). Every route answers in ≤ `busy_timeout` + 100 ms with the "source unavailable" panel, never a 500 and never a hang.
- `test_schema_version_mismatch_shows_unavailable_panel`
- `test_source_unavailable_panel_not_500` (any exception in any source → panel; the HTTP status is 200 and the panel is marked)

### `test_security.py`

Binding:
- `test_refuses_non_loopback_bind` (`0.0.0.0`, `::`, `""`, the LAN IP, a hostname that resolves elsewhere → exit 2 before binding)
- `test_server_socket_bound_to_127_0_0_1` (`getsockname()` after start)

DNS rebinding (ruling D3):
- `test_rejects_foreign_host_header`. Every route returns **421**, and no source is read (open-handle counter and audit hook), for these `Host` values:
  - `evil.example:8765`
  - `127.0.0.1.evil.example:8765`
  - `localhost:9999` (wrong port)
  - `[::1]:8765`
  - the LAN IP
  - an empty `Host`
  - a missing `Host`
  - two `Host` headers
- `test_accepts_loopback_host_headers` (`127.0.0.1:<port>`, `localhost:<port>`, `LOCALHOST:<port>` → 200)
- `test_host_check_precedes_method_check` (POST with a foreign Host → 421, not 405)
- `test_no_cors_headers_ever`

Secrets:
- `test_never_reads_env_file`. A canary `.env` sits in the working directory and in the repo root of a temp copy. A `sys.addaudithook` `open` monitor during startup and a full crawl records **zero** opens of any `.env`, and the canary value never appears in any response.

XSS:
- `test_every_dynamic_value_escaped` (inject `<script>`, `"><img onerror=…>`, `javascript:` and `</title>` into a cid, a symbol, an alert message, a skip reason, and PROGRESS.md)
- `test_xss_property_journal_strings_escaped`. Hypothesis puts arbitrary text from `<>&"'` plus unicode into every string field of the golden journal (200 examples) and renders every route. `html.parser` MUST find no element or attribute that originated from data: no `script`, no `on*` attribute, no `href`/`src` with a scheme. SVG `<title>` and label text are escaped too.
- `test_progress_renderer_drops_raw_html_and_links`

Paths and headers:
- `test_path_traversal_blocked`. Paths include `/trades/../../.env`, `/%2e%2e/%2e%2e/.env`, `/trades/..%5c..%5c.env`, `//etc/passwd`, absolute Windows paths, and a NUL byte. Each gives 404, and the audit hook shows no file opened outside `var/` and `reports/`.
- `test_trade_id_must_match_pattern`
- `test_csp_nosniff_no_store_headers_on_every_response` (including 404 and 405)
- `test_no_external_assets` (no `http://` or `https://` in any `src`/`href`/`url()`; CSP `default-src 'none'`)
- `test_meta_refresh_5s`

### `test_svg.py`

- `test_line_chart_empty_and_single_point`
- `test_marker_positions_monotone_in_time`
- `test_labels_use_decimal_strings`
- `test_svg_well_formed_xml`
- property `test_svg_coordinates_within_viewbox` (any series, including negative, flat and huge values)

### `test_performance.py` (`slow`)

- `test_page_render_le_300ms_on_30day_journal`. Server-side time from request receipt to the last byte, for every route, using `journal_30d` on the real disk with a cold cache. Over 50 renders per route: **p95 ≤ 200 ms and max ≤ 300 ms**. The numbers go into the gate artifact.

### Markers

- `unit`: views, svg, render, security static checks.
- `property`: svg scaling, XSS, query fuzz.
- `component`: live server, isolation, degraded sources.
- `slow`: isolation and performance.

None of them is `live_demo`. The dashboard never talks to Delta.

## Definition of done / exit gate

- **All tests above are green.** That includes the `[pre]` read-only proofs, which MUST have been red before `server.py` existed; the git history shows this.
- **Read-only proof:**
  - `lint-imports` (contract `dashboard-readonly`) and the ruff banned-API checks report 0 violations;
  - every route answers 405 to every non-GET/HEAD method;
  - the audit hook records 0 process spawns and 0 `.env` opens over a full crawl;
  - state hashes are unchanged after the query fuzz.
- **Isolation:**
  - writer `append_durable` p99 ≤ 50 ms under the request flood, and within 10 ms of the no-dashboard baseline;
  - the WAL checkpoint completes within 2 s of load stopping;
  - the `-wal` size stays ≤ 2× baseline;
  - a suspended dashboard never blocks the writer.
- **Rendering:**
  - golden HTML/SVG snapshots green for every route;
  - every degraded-source test shows a panel, with 0 HTTP 500s and 0 hangs.
- **Security:**
  - loopback-only bind verified by socket;
  - every foreign or missing `Host` header gets 421 on every route, with 0 source reads (ruling D3);
  - 0 unescaped data in the XSS property;
  - all traversal attempts give 404 with no out-of-tree opens.
- **Performance:** every route p95 ≤ 200 ms and max ≤ 300 ms on `journal_30d`.
- **Coverage:** ≥ 95% line on `views`, `svg` and `render`; ≥ 85% on `server` and `sources`.
- **Mutation:** ≥ 80% on `views` and `render` (escaping) with cosmic-ray.
- **Manual check:** every page renders in a browser in light and dark mode, including the empty states. Screenshots are referenced in the gate artifact.
- **Artifact:** `reports/gates/18_<UTC>.json`.
- **Slice I9** in `99_orchestration` passes before the M8 clock starts.

## Red flags

- Any non-GET handler.
- Any form, button or JS that targets a write action.
- A `subprocess` import.
- `sqlite3.connect` without `mode=ro`.
- A bind to `0.0.0.0`.
- `.env` read.
- A metric computed locally instead of imported.
- Deposits drawn as profit.
- A dashboard error that propagates to the bot.
- The runtime or supervisor starting or awaiting the dashboard.
- A CDN or external asset.
- Golden snapshots regenerated to turn a red test green without a reviewed diff.
- A view that reads the wall clock instead of the injected `now_ns`.
- An isolation test run on `:memory:` or a RAM disk instead of the real disk.

## Out of scope

- Any control action. That includes kill, unlock, flatten, parameter changes and deposit recording; those stay in the kill CLI (`11_safety`).
- Remote access and authentication: it is loopback only.
- Mobile push notifications.
- Live exchange queries: the dashboard never talks to Delta. The demo exchange's own web UI is the independent cross-check.

## References

- `../brainstorm/12_judge_rulings_dashboard.md` (Part 2)
- `../brainstorm/07_judge_final_plan.md` §2.3, §5.5
- `../brainstorm/10_judge_addendum.md` §3.1 (deposits)
- `../03_journal/CLAUDE.md` (`ReadOnlyStore`)
- `../17_monitoring/CLAUDE.md` (`why`, `readers`)
- `../DELTA_DEMO_BOT_REFERENCE.md` §7.3–§7.5, §10.3, §10.5, §18.4
