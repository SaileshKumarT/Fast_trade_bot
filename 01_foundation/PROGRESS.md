# Step 01 progress
Status: IN_PROGRESS
Last checkpoint: 2026-11-26T19:50Z (prev commit 9c58cac) U2 timeutil

## Next action
U3: write 01_foundation/tests/unit/test_numbers.py (red), then src/deltabot/foundation/numbers.py.

## Work units
- [x] U0 plan work units (this file)
- [x] U1 toolchain: constraints.txt, root pyproject.toml, step + testkit pyproject, root conftest.py, dev_install.ps1, .gitignore, tests/repo
- [x] U2 timeutil.py + test_timeutil.py (tests first)
- [ ] U3 numbers.py + test_numbers.py (tests first)
- [ ] U4 ids.py + test_ids.py (tests first)
- [ ] U5 clock.py + testkit clocks.py + test_clock.py + testkit self-tests
- [ ] U6 config.py + config models + config/*.toml + test_config.py (tests first)
- [ ] U7 logging_setup.py + test_logging.py (tests first)
- [ ] U8 scripts/test.ps1, pre-commit hook script; ruff / mypy --strict / lint-imports at 0
- [ ] U9 testkit gate.py skeleton + self-tests (dirty-tree refusal, artifact fields, testkit self-test result)
- [ ] U10 cosmic-ray smoke + mutation >= 90% on numbers, timeutil, ids
- [ ] U11 dev_install.ps1 on a clean venv (< 5 min), gate run, artifact reports/gates/01_<UTC>.json

## Decisions made (and why)
- Venv: own worktree venv at `<worktree>\.venv` (BUILD_PROTOCOL §1), not the main repo venv named in root CLAUDE.md.
- Toolchain resolved with `pip install --uploaded-prior-to 2026-11-13T00:00:00Z --only-binary=:all:` so every pin is >= 2 weeks old
  and has a CPython 3.14 Windows wheel. cosmic-ray installed in a second pass because its transitive dep `yattag` is sdist-only.

## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")

## Requests for shared files (orchestrator merges at the end of the wave)

## Questions / blockers for the user or the judge
