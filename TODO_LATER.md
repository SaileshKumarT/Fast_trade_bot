# TODO later: skipped for the 06:00 IST deadline (2026-11-27)

To meet the deadline, the project switched at 01:52 IST to a **fast-track bot** (`20_fastbot/`). It is a smaller bot that works and trades on the Delta demo exchange. This file lists everything from the full plan that was skipped, so it can be done later. The full plan stays intact in the numbered step folders and `brainstorm/`. Resume it with `BUILD_STATE.md` and `BUILD_PROTOCOL.md`.

## Strategy / research (most important)

- [ ] **S1 has no demonstrated edge.** The preliminary R2 failed: 151 out-of-sample trades, mean +0.005R, t = 0.04 (`00_research/reports/R2_preliminary.md`). The fast-track bot runs S1 only as a working demo strategy. **Do not expect profit, and do not use real money.**
- [ ] Judge scope review (J§3.4) on the negative R2. Candidate next hypotheses, each to be pre-registered and counted in `trials.jsonl`:
  - a looser `entry_price_cap` (72% of signals were missed at 0.25 ATR);
  - other strategy families.
- [ ] Final R2 verdict: swap the local helpers for the shared 02/08 definitions, run 16 parity, open the holdout once, write `R2_verdict.md`.
- [ ] Settle the MARK series' 0.963 overlap with production (below the 0.99 rule), and the FUNDING timestamp semantics.
- [ ] S1 rules skipped in v0: R26 dirty-bar QA flags, R35 funding guard, R40 cost hurdle, R50 orphan policy (v0 adopts any position and protects it).

## Engineering steps skipped or shortened

- [ ] 01_foundation U10–U11: cosmic-ray mutation testing (≥ 90%), clean-venv `dev_install` timing, gate artifact.
- [ ] 02_domain: the full typed domain, event/command unions, ports, payload validation. v0 uses `20_fastbot/types.py`.
- [ ] 03_journal: a write-ahead journal with replay and byte-identical determinism. v0 uses a simple SQLite log.
- [ ] 05_ws: WebSocket feeds. **v0 polls REST every 15 s**, so fills and stop triggers are seen with up to 15 s delay.
- [ ] 06_market_data: order book, freshness predicates, ClosedBarResolver with WS fallback.
- [ ] 07/08/09: separate account state, portfolio (GST fees, funding, R-multiples, deposit-neutral equity index) and reconciler with repair policy.
- [ ] 10_risk: full checks (exposure, liquidation distance, runaway guard, loss-streak throttle). v0 has the sizer and daily guard only.
- [ ] 11_safety: the 24-predicate permission evaluator, the unknown-error-code policy, the DMS, and the separate watchdog process.
- [ ] 12_sim: the simulated exchange, and every test that runs against it.
- [ ] 13_execution: the full OMS state machine, UNKNOWN-outcome handling, the StopManager, and the post-only chase.
- [ ] 15_engine: the deterministic core and sequencer, and replay.
- [ ] 16_backtest: event-driven backtest, parity with the research screen, bootstrap.
- [ ] 17_monitoring: metrics registry, alerts with Telegram, daily reports, TradeWhy, the acceptance engine.
- [ ] 18_dashboard: the full spec. v0 has a simpler read-only page with the key safety properties (loopback only, GET/HEAD, read-only DB, Host check).
- [ ] 99_orchestration: integration slices I1–I9, chaos matrix C1–C16, supervisor, Task Scheduler.
- [ ] Wave 2 C0 payload capture session (needs the user present).
- [ ] Milestone trials: M8 paper (14 d), M9 one contract (28 d), M10 full demo size.

## Hygiene

- [x] (done 2026-11-27) Home IPs in `DELTA_DEMO_BOT_REFERENCE.md` were replaced with RFC 5737 documentation addresses, and `main`'s history was rewritten before the first push.
- [ ] That history rewrite changed every commit hash. `00_research`'s trial-log provenance test (`git merge-base --is-ancestor <old hash> ...`) now fails: map the old hashes from branch `step/00_research` (local only) to the new ones, or re-anchor the trial log.
- [ ] `01_foundation`'s repo-wide lint `test_real_sleeper_only_module_calling_asyncio_sleep` flags direct clock calls in `00_research` and the `20_fastbot` prototype. Scope the lint to the full-architecture packages, or port fastbot to `Clock`/`Sleeper`.
- [ ] Merge 00_research's shared-file requests (constraints, `dev_install`, import-linter contract, markers).

## Found while running on demo (2026-11-27)

- [x] (fixed) `var/health.json` keeps the last running state after the bot stops, so `status` shows a stale snapshot. Mark it `stopped` on shutdown or kill, and show its age in `status` and on the dashboard.
- [x] (fixed: `kill --flatten` now sets LOCKED; plain `kill` only blocks entries) `kill --flatten` sets `kill.flag` (blocks entries) but leaves `kill_state` NORMAL. Decide whether a manual flatten should also set LOCKED, as the full plan's KillState does.
- [x] (fixed for future flattens; the one existing open row from the 02:13 run stays as-is) The trade journal does not record the exit of a trade closed by `kill --flatten` (the `trades` row keeps exit = None).
