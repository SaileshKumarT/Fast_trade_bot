# Step 17 — Monitoring: metrics, alerts, health file, reports, acceptance

**Mission.** Make the bot observable to two audiences.

- **Operators** get system health:
  - metrics: loop lag, queue depths, WS msgs/s, staleness, REST weight, order latency, reconcile diffs, and permission/KillState transitions;
  - alerts;
  - an atomic `var/health.json`.
- **The judge** gets trading evaluation:
  - the daily report, built on `portfolio.metrics`;
  - `TradeWhy`, which traces any trade from bar to fill;
  - the **acceptance engine** (`deltabot.monitoring.acceptance`). It is the single implementation of every M8/M9/M10 gate definition (G11).

**Where it sits.** It reads the journal (03), the portfolio (08) and engine events (15). The runtime (99) runs metrics and health as tasks. Monitoring must never block the sequencer.

## Why this is a separate part

- **Trading metrics and system metrics are different things** (QT-R c rule 4). Ops metrics such as latency and queue depths cannot tell whether S1 lives. The evaluation report can.
- **The trader's test** (QT-O P10): "why did we lose money yesterday?" must be answerable from the journal in under 5 minutes.
- **One implementation of the gate numbers (G11).** Without it, two people compute two different answers.

## Prerequisites

- 02, 03 and 08 green.
- 15 green for live event hooks.
- 16 green for the parity backtest used by M8 acceptance and for `bootstrap_S1.json`.
- This step can start in parallel with 15 and 16 once 03 and 08 exist.

## What to build

Package `deltabot.monitoring`.

### `MetricsRegistry`

Counters, gauges and histograms for every J§4.17 metric:
- loop lag
- queue depths per priority
- WS msgs/s per channel
- data staleness per symbol and feed
- REST weight used vs budget, and `rate_quota`
- order round-trip latency
- reconcile diffs
- permission reasons
- KillState
- unknown orders
- demo spend

### `Alerter`

- Channels:
  - console;
  - rotating file `var/logs/alerts.log`;
  - optional Telegram, which is **off by default** and makes zero network calls unless configured.
- Dedup window: 60 s.
- Levels: info, warn, critical.
- Critical alerts include:
  - a naked position;
  - LOCKED;
  - `FatalConfig` with the IP the exchange saw (U-Q2);
  - a stale watchdog;
  - DMS `process_enabled` false;
  - a wallet jump that cannot be explained.

### `HealthFile`

Writes `var/health.json` every 5 s with an atomic replace (Windows `os.replace`). Contents:
- every permission predicate
- KillState
- positions and stops
- last reconcile
- skew
- loop lag

### `DailyReport`

`python -m deltabot.monitoring.daily --date YYYY-MM-DD` → `reports/daily/<date>.md` + `.json`.

- **Metrics:** every QT-S §3.1 metric via `deltabot.portfolio.metrics` (never re-implemented), per strategy, per symbol and in total.
- **Exclusions:** exerciser trades are excluded.
- **Trade activity:**
  - skipped-trade log with reasons
  - bars skipped
- **Integrity and cost:**
  - protection-coverage intervals
  - fee ratio
  - deposits (U-Q1)

### `TradeWhy`

`python -m deltabot.monitoring.why --trade <id>` prints the full chain:

bar → indicators → `TargetRisk` → Sizer → checks → permission → commands → acks → fills → stop confirmations → exit → R-multiple.

A missing link is reported, never a crash.

**Dashboard support (`brainstorm/12_judge_rulings_dashboard.md`).** Two modules are designed for `18_dashboard` to import. Both must import nothing from `rest`, `ws`, `safety`, `execution`, httpx or the journal writer, so the dashboard's import contract holds.

- **`deltabot.monitoring.why`** holds the pure builder `build_why_chain(store: ReadOnlyStore, trade_id) -> WhyChain`. The CLI and the dashboard share it.
- **`deltabot.monitoring.readers`** reads files written by other steps:
  - `read_daily_report(path) -> DailyReportData`. The daily-report JSON schema is frozen and versioned (`schema_version`).
  - `read_health(path) -> HealthData`
  - `read_gate_artifacts(dir)`
  - `read_progress_md(path)`

**Tests:**
- `test_why_and_readers_import_contract`
- `test_daily_report_schema_versioned`

### `acceptance.py`

`python -m deltabot.monitoring.acceptance --rung M8|M9|M10 --from <UTC> --to <UTC>` writes `reports/gates/<rung>_<date>.json` and exits non-zero on any RED. Every criterion is computed **from the journal and REST history**.

**M8 (paper):**

| Criterion | Definition |
|---|---|
| Window | ≥ 14 consecutive days with constant spec/param/code/config hashes (`check_frozen_window`) |
| Data-path uptime | ≥ 95%: share of 1 s ticks with all data predicates green (mark fresh, `ob_l1` fresh, both sockets LIVE, reconcile ≤ 120 s, skew ≤ 2 s, loop lag ≤ 2 s). Process downtime counts as down |
| Decision parity | **100%**: for every closed 1h bar of each S1 symbol while up, the live outcome (`TargetRisk` / no-signal / `Skip(reason)`) equals the backtest fed the **journaled bars** and the same dirty flags. Direction exact; stop and cap exact as Decimal |
| Skipped-bar rate | ≤ 2% of bars while up |
| WS-vs-REST mismatches | > 1 tick: ≤ 3 per UTC day, **every** day |
| Reconcile diffs | 0 unresolved after 2 cycles |
| Daily reports | 14/14 |
| Writes in paper mode | 0 |
| Exits | ≤ 1 exit-1 restart per day on average; 0 exit-2 of unknown cause |

**M9 (one contract; Verdict A):**

| Criterion | Definition |
|---|---|
| Duration | ≥ 28 days |
| Round trips | ≥ 30 including the exerciser; ≥ 15 S1 |
| Protection coverage | 100%; report p50, p95 and max naked seconds |
| Naked time | None > 15 s |
| Duplicate orders | 0. Exchange `orders/history` is joined to journal intents: ≤ 1 entry order per intent, and no foreign or duplicate cid |
| Unknown orders | 0 UNKNOWN > 60 s |
| Reconcile diffs | 0 unresolved after 2 cycles |
| Cash ledger | Deposits + realised − fees + funding equals `wallet.balance` within 1e-6 USD at 28/28 00:00 UTC closes |
| Fee ratio | In [0.98, 1.02] |
| Stop slippage | Median ≤ model + 5 bp (if n < 5: `N/A (n=k)` and flagged) |
| LOCKED events | 0 of unknown cause |
| Frozen window | Respected |
| Armed-DMS session | Artifact `reports/dms_armed_session.json` exists |
| **Power statement** | The minimal detectable effect for live mean R vs the bootstrap interval, e.g. ±1.645 × sd/√n |

**M10:** the M9 criteria, plus:
- live mean R inside the 90% bootstrap interval for the same n (labelled "falsification only" until n ≥ 50);
- live/sim ratio in [0.8, 1.2];
- A10 not breached.

### Dashboard support

The dashboard is built **only** by `deltabot.testkit.progress`. It needs JUnit XML and test-name lists, and production code may not import testkit. Step 17 contributes the acceptance artifacts (`reports/gates/M8|M9|M10_*.json`) that `progress` reads. There is no `deltabot.monitoring.progress`.

## How to build

- **Libraries:** stdlib `logging` with a JSON formatter, `sqlite3` read connections, and httpx for optional Telegram.
- **Reference sections:** §18.4.7 (log everything), §19 Operations, §16 (demo PnL optimistic; say so in reports).
- **Pitfalls:**
  - Monitoring exceptions must never reach the sequencer.
  - The health file must never be partially written.
  - Never re-implement a metric.

## Interfaces exposed to later steps

- `MetricsRegistry`
- `Alerter`
- `HealthFile`
- `DailyReport`
- `TradeWhy`
- the `acceptance` CLI and API used by 99 for M8, M9 and M10

## What to test

### `test_registry.py`

- `test_every_J4_17_metric_registered`
- `test_health_file_atomic_replace_every_5s` (a reader in another process never sees partial JSON)

### `test_alerter.py`

- `test_console_and_rotating_file`
- `test_telegram_off_by_default_makes_no_network_call` (respx asserts zero calls)
- `test_alert_dedup_60s`

### `test_daily_report.py`

- `test_golden_day_report_snapshot`
- `test_exerciser_excluded`
- `test_skipped_trade_log_present`
- `test_per_strategy_symbol_total`

### `test_tradewhy.py`

- `test_golden_trade_chain_complete`
- `test_missing_link_reported_not_crash`

### `test_why_readers.py` (dashboard support)

- `test_why_and_readers_import_contract`
- `test_daily_report_schema_versioned`
- `test_build_why_chain_is_pure_over_readonly_store` (the same chain from a writer-side store and from `ReadOnlyStore` on the same DB; no writes)
- `test_why_cli_and_builder_identical`
- `test_read_health_missing_empty_corrupt_partial_returns_unavailable` (typed "unavailable" results, never an exception)
- `test_read_daily_report_rejects_unknown_schema_version`

### `test_isolation.py`

- `test_monitoring_exception_never_blocks_sequencer`

### `test_acceptance.py`

**[pre]:** the M8/M9 tables are the specification. One test per row of the M8 and M9 tables on synthetic journals is written **before** `acceptance.py`, with hand-computed expected values (oracle independence). Plus:
- `test_check_frozen_window_restart_on_hash_change`
- `test_acceptance_cash_ledger_includes_deposits`
- `test_power_statement_present`
- `test_skipped_bar_rate_excludes_downtime` (downtime counts only against uptime)
- M10 rows:
  - `test_bootstrap_interval_for_live_n` (the interval computed from `bootstrap_S1.json` for the live trade count)
  - `test_live_sim_ratio_uses_same_signals_replayed_on_real_bars`

### Timed drill `why_drill`

Manual, with results recorded. On 3 replayed losing days, answer each of these in ≤ 5 min per day:
- "why did we lose money?"
- "was every position protected?"
- "were costs as modelled?"

## Definition of done / exit gate

- All tests green.
- 3/3 drills ≤ 5 min, with times recorded in the artifact.
- Every QT-S §3.1 metric present.
- The acceptance engine reproduces hand-computed numbers on 2 synthetic journals.
- Artifact: `reports/gates/17_<UTC>.json`.

## Red flags

- Metrics computed in two places.
- An acceptance criterion computed by hand.
- Telegram enabled by default.
- Report numbers that include exerciser trades or deposits as PnL.

## Out of scope

- Any trading decision.
- Changing alerts into actions; safety (11) owns actions.

## References

- `../brainstorm/07_judge_final_plan.md` §4 "17_monitoring", §6
- `../brainstorm/06_quant_trader_signoff.md` §3.1, §3.4
- `../brainstorm/08_tester_strategy.md` §2.18, §4.3, §4.4, §6
- `../brainstorm/10_judge_addendum.md` G11, G17, §3.1, §3.2
- `../DELTA_DEMO_BOT_REFERENCE.md` §16, §18.4, §19
