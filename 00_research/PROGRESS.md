# Step 00 progress
Status: BLOCKED
Last checkpoint: 2026-11-27 (hash: see git log) U16 preliminary R2 = FAIL (OOS n 151, mean R +0.005, t 0.04, DSR 0.24, N=9); BLOCKED
## Next action
BLOCKED on 02_domain (fees/contracts), 08_portfolio (metrics) and 16_backtest (parity). When they are merged:
(1) replace the _compat.py / screen.CONTRACTS / stats Sharpe+MDD local helpers with the shared definitions and delete them;
(2) re-run `python -m deltabot.research.r2` (new trials rows; N grows);
(3) after 16 parity, open the holdout ONCE (open_holdout with spec hash 4a05a047...) and write reports/R2_verdict.md.
Also: install pytest-cov (when constraints are merged) and confirm >= 90% line coverage on screen/qa/manifest.

## Work units
- [x] U1 skeleton: pyproject, venv, conftest (markers), `config/research.toml`, `config.py` + its test
- [x] U2 [pre] tests written red: holdout-refuses, trials hash chain, screen hand-worked cost example (CSV), qa-never-mutates
- [x] U3 `download.py` + `test_download.py` (respx)
- [x] U4 `qa.py` + `test_qa.py`
- [x] U5 `manifest.py` (manifest, sha256, holdout seal/open, HoldoutSpent) + `test_manifest.py`
- [x] U6 `trials.py` (hash-chained jsonl, started/finished, dirty-tree refusal) + tests
- [x] U7 download production series (8 series × 1h/4h, funding 1h), one checkpoint per series (manifests committed, data not)
- [x] U8 download demo series for the overlap; `reports/R1_demo_vs_prod.md` + `test_overlap_report_metrics`
- [x] U9 QA reports, holdout seal (last 6 months split), `reports/R1.json`; R1 gate
- [x] U10 `HYPOTHESIS.md` committed (before trial 1)
- [x] U11 `screen.py` indicators + signals + cost model; `test_screen.py`
- [x] U12 look-ahead suite + leak lint + timestamp audits
- [x] U13 `S1_SPEC.md` frozen + `test_spec.py` + `reports/R3.json` (R3 gate)
- [x] U14 `walkforward.py` + `test_walkforward.py`
- [x] U15 `stats.py` (t, bootstrap, DSR, Holm, PBO/CSCV, block bootstrap) + stat tests (FPR, power, shuffled)
- [x] U16 preliminary R2: walk-forward on non-holdout data, trial log, `reports/R2_preliminary.md`; then BLOCKED (final R2 needs shared 02/08 definitions + 16 parity; holdout stays sealed)

## Decisions made (and why)
- G18 pipeline validation: GBM paths vol/length-matched to prod MARK 1h (BTC sigma 0.005145 n 21349; ETH 0.007246 n 20174), full walk-forward incl. grid selection. Planted edge = AR(1) drift (phi 0.998), strength 0.09 calibrated on separate seeds to mean OOS t ~ 3 (n ~ 220).
- Coverage not measured: pytest-cov is not installed in the worktree venv and this session may not reach PyPI (network limited to Delta public GETs).
- Walk-forward OOS = selected variant's trades whose ENTRY is in the test quarter, from one run on all in-sample data (exits may run past the quarter end; no selection uses those rows). Selection (strict mode) re-runs every variant on data truncated at the train end and scores only trades closed before it. 'fast' mode (stat tests) is proven identical to strict in test_selection_never_reads_test_window.
- R3: S1_SPEC.md v1.0.0 frozen, hash in reports/R3.json. Added S1-R40 cost hurdle as a filter (skip if round-trip taker cost > 0.5 R); implemented in screen before any trial.
- Funding: charged at each 8h settlement T with entry_time < T <= exit_time, rate = latest FUNDING 1h bar closed by T (bar open T-1h), price = MARK close of that bar. The FUNDING candle value changes exactly at 00/08/16 UTC; whether it is the rate settled at T or the next one is [VERIFY] (see Questions).
- Stop exit time = bar open on a gap (funding at that instant charged, pessimistic), else open+1s. Signal exits are decided at the bar close and filled at the next open; no entry decision while a position is open (flat-only entries).
- Sizing uses fixed research equity $10,000 at 0.75% risk (non-compounding) so R is not distorted by floor rounding; per-trade R = net / (contracts*cv*2.5*ATR).
- Grid pre-registered in HYPOTHESIS.md: N {24,48,96} x trail k {2.5,3.0,3.5} = 9 variants (2 params, within the <=3x3 cap) to keep N small for the DSR.
- Fills are priced on MARK bars too (prod traded book is thin/divergent; demo traded book is synthetic).
- Data coverage (prod, as far back as the API serves; requested from 2023-01-01): MARK:BTCUSD/FUNDING:BTCUSD from 2023-12-18, BTCUSD from 2023-12-29, ETH series from 2024-02-05/06; end 2026-11-26 (fixed). Holdout = bars opening >= 2026-05-26 00:00 UTC (last 6 months), sealed in manifests/holdout_seal.json for prod AND demo.
- Overlap (in-sample, 1772 bars 2026-03-13..2026-05-25): traded BTCUSD corr 0.121, ETHUSD 0.003 (demo traded book is synthetic); MARK corr 0.963/0.966 -> rule FAILS for traded => S1 signals use MARK:BTCUSD / MARK:ETHUSD (rule's prescribed fallback). MARK itself also misses the 0.99 bar (see Questions).
- QA: prod BTCUSD 1h has 849 zero-volume bars and 511 bars >1% from index (thin early book); another reason to signal on MARK. Flags are never cleaned.
- r1.py provenance string no longer names the toml file (test_research_reads_production_url_only_from_research_toml).

## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")
- Grid uses 2 params x 3 values (9 variants), not 3x3: keeps N small for the DSR; still within the "<= 3 x 3" cap.
- Research fills reference MARK bars (not traded): the traded prod book is thin and divergent; the U-Q4 rule moved signals to MARK.
- Added S1-R40 cost-hurdle filter (skip if round-trip taker cost > 0.5 R); it never bound in the run.
- Coverage >= 90% not yet measured (no pytest-cov in the venv; no PyPI access this session).
- The stat tests also write reports/stat_tests.json, so that R2 can cite the measured FPR and power.

## Requests for shared files (orchestrator merges at the end of the wave)
- `constraints.txt`: add research deps (versions installed in this worktree's venv): pandas==3.1.1, numpy==2.5.5, pyarrow==26.0.1, scipy==1.18.1, httpx==0.29.0; test-only: respx==0.23.1, hypothesis==6.170.17, pytest==9.2.0, pytest-timeout==2.4.0.
- `scripts/dev_install.ps1`: `pip install --no-deps -e 00_research` (distribution `deltabot-research`).
- root `pyproject.toml`: allow pandas/numpy/pyarrow/scipy imports in `deltabot.research` (and `backtest`); import-linter contract "only backtest may import research"; register markers `stat`, `pre` (00_research/pyproject.toml carries a local copy of the pytest config until merge; delete it then).
- `.gitignore`: already ignores `data/` (OK). Nothing else needed.

## Questions / blockers for the user or the judge
- PRELIMINARY R2 = FAIL. J§3.4 scope review applies. Observation (not acted on): entry_price_cap = level + 0.25 ATR made 72% of signals misses. Any cap change is a new hypothesis, and its trials add to N.
- FUNDING: candle semantics are [VERIFY]: is the value posted at T the rate settled at T or at T+8h? The screen uses the value known by T. It only affects costs.
- The production /v2/products call (to confirm the prod funding interval) failed with a connection reset; 8h is assumed, per §10.4.
- Demo MARK vs prod MARK 1h-return corr is 0.963/0.966 (< 0.99). The rule only prescribes MARK as the fallback; even MARK differs between demo and prod. Live (demo) signals will therefore not match research bars exactly; judge to confirm MARK is still the right choice.
- In-sample prod history is ~2.4 years (< ~3 years of J§1.4); an "insufficient data" verdict is possible.
