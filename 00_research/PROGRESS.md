# Step 00 progress
Status: IN_PROGRESS
Last checkpoint: 2026-11-26T19:48Z (hash: see git log) U3 download.py + named tests
## Next action
U4: qa.py + tests/unit/test_qa.py (missing hours, dups, zero vol, OHLC violations, 8 sigma vs index, divergence > 1%). Prod download was started in background (re-run 'python -m deltabot.research.download --source prod --start 2023-01-01' to resume; it is idempotent).

## Work units
- [x] U1 skeleton: pyproject, venv, conftest (markers), `config/research.toml`, `config.py` + its test
- [x] U2 [pre] tests written red: holdout-refuses, trials hash chain, screen hand-worked cost example (CSV), qa-never-mutates
- [x] U3 `download.py` + `test_download.py` (respx)
- [ ] U4 `qa.py` + `test_qa.py`
- [ ] U5 `manifest.py` (manifest, sha256, holdout seal/open, HoldoutSpent) + `test_manifest.py`
- [ ] U6 `trials.py` (hash-chained jsonl, started/finished, dirty-tree refusal) + tests
- [ ] U7 download production series (8 series × 1h/4h, funding 1h), one checkpoint per series (manifests committed, data not)
- [ ] U8 download demo series for the overlap; `reports/R1_demo_vs_prod.md` + `test_overlap_report_metrics`
- [ ] U9 QA reports, holdout seal (last 6 months split), `reports/R1.json`; R1 gate
- [ ] U10 `HYPOTHESIS.md` committed (before trial 1)
- [ ] U11 `screen.py` indicators + signals + cost model; `test_screen.py`
- [ ] U12 look-ahead suite + leak lint + timestamp audits
- [ ] U13 `S1_SPEC.md` frozen + `test_spec.py` + `reports/R3.json` (R3 gate)
- [ ] U14 `walkforward.py` + `test_walkforward.py`
- [ ] U15 `stats.py` (t, bootstrap, DSR, Holm, PBO/CSCV, block bootstrap) + stat tests (FPR, power, shuffled)
- [ ] U16 preliminary R2: walk-forward on non-holdout data, trial log, `reports/R2_preliminary.md`; then BLOCKED (final R2 needs shared 02/08 definitions + 16 parity; holdout stays sealed)

## Decisions made (and why)

## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")

## Requests for shared files (orchestrator merges at the end of the wave)
- `constraints.txt`: add research deps (versions installed in this worktree's venv): pandas==3.1.1, numpy==2.5.5, pyarrow==26.0.1, scipy==1.18.1, httpx==0.29.0; test-only: respx==0.23.1, hypothesis==6.170.17, pytest==9.2.0, pytest-timeout==2.4.0.
- `scripts/dev_install.ps1`: `pip install --no-deps -e 00_research` (distribution `deltabot-research`).
- root `pyproject.toml`: allow pandas/numpy/pyarrow/scipy imports in `deltabot.research` (and `backtest`); import-linter contract "only backtest may import research"; register markers `stat`, `pre` (00_research/pyproject.toml carries a local copy of the pytest config until merge; delete it then).
- `.gitignore`: already ignores `data/` (OK). Nothing else needed.

## Questions / blockers for the user or the judge
