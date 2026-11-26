# Step 00 progress
Status: IN_PROGRESS
Last checkpoint: 2026-11-27 (initial) — plan written
## Next action
U1: create `00_research/pyproject.toml`, package skeleton `src/deltabot/research/` (no `src/deltabot/__init__.py`), `tests/conftest.py`, `config/research.toml`, `research/config.py` + `test_research_reads_production_url_only_from_research_toml`.

## Work units
- [ ] U1 skeleton: pyproject, venv, conftest (markers), `config/research.toml`, `config.py` + its test
- [ ] U2 [pre] tests written red: holdout-refuses, trials hash chain, screen hand-worked cost example (CSV), qa-never-mutates
- [ ] U3 `download.py` + `test_download.py` (respx)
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

## Questions / blockers for the user or the judge
