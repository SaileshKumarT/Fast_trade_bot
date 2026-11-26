# Step 01 progress
Status: IN_PROGRESS
Last checkpoint: 2026-11-27 (see git log) U7 logging

## Next action
U8: write scripts/test.ps1 (profiles fast/full/chaos/research/gate/live-demo/all, -Step NN; PS 5.1, no &&),
a pre-commit hook script (scripts/pre-commit.ps1 + .pre-commit-config.yaml or a git hook installer) running the
fast profile; get `ruff check`, `ruff format --check`, `mypy` (strict) and `lint-imports` to 0 errors.

## Work units
- [x] U0 plan work units (this file)
- [x] U1 toolchain: constraints.txt, root pyproject.toml, step + testkit pyproject, root conftest.py, dev_install.ps1, .gitignore, tests/repo
- [x] U2 timeutil.py + test_timeutil.py (tests first)
- [x] U3 numbers.py + test_numbers.py (tests first)
- [x] U4 ids.py + test_ids.py (tests first) (commit: see `git log`, "U4 ids")
- [x] U5 clock.py + testkit clocks.py + test_clock.py + testkit self-tests (commit: "U5 clock")
- [x] U6 config.py + config models + config/*.toml + test_config.py (tests first) (commit: "U6 config")
- [x] U7 logging_setup.py + test_logging.py (tests first) (commit: "U7 logging")
- [ ] U8 scripts/test.ps1, pre-commit hook script; ruff / mypy --strict / lint-imports at 0
- [ ] U9 testkit gate.py skeleton + self-tests (dirty-tree refusal, artifact fields, testkit self-test result)
- [ ] U10 cosmic-ray smoke + mutation >= 90% on numbers, timeutil, ids
- [ ] U11 dev_install.ps1 on a clean venv (< 5 min), gate run, artifact reports/gates/01_<UTC>.json

## Decisions made (and why)
- Venv: own worktree venv at `<worktree>\.venv` (BUILD_PROTOCOL §1), not the main repo venv named in root CLAUDE.md.
- Toolchain resolved with `pip install --uploaded-prior-to 2026-11-13T00:00:00Z --only-binary=:all:` so every pin is >= 2 weeks old
  and has a CPython 3.14 Windows wheel. cosmic-ray installed in a second pass because its transitive dep `yattag` is sdist-only.
- ruff: `known-first-party = ["deltabot"]` (isort), `format.line-ending = "lf"`, and `*.md` excluded (ruff 0.17 would
  otherwise reformat python blocks inside CLAUDE.md files). Python on Windows writes CRLF; the repo is LF.
- cids: `test_cid_unique_across_1000_restarts` runs two regimes (500 restarts each): A) intact journal with wall-clock
  jumps back <= 30 s and same-second restarts; B) journal-tail loss with a forward-only clock (restart >= 1 s). The
  first draft mixed both and found a real collision, see Questions Q1.

- VirtualTimeLoop = SelectorEventLoop with a selector that never blocks: idle `select(timeout)` advances the
  ManualClock by `timeout`; `select(None)` raises (would block forever). So RealSleeper/asyncio timers run in
  virtual time. VirtualSleeper.sleep advances instantly and yields once via a bare-yield awaitable (no asyncio.sleep).
- Root conftest gains `manual_clock` and `sleeper` fixtures (testkit "Root fixtures"), importing testkit lazily.

- Config models: every number is StrictInt or Decimal; TOML is parsed with `parse_float=Decimal` and a
  BeforeValidator refuses float/bool, so no float can reach a limit. Models are frozen + extra="forbid".
  `ConfigError(Exception)` (not ValueError) so it propagates out of pydantic validators unchanged. The URL guard is
  a Settings model validator, so even a directly constructed Settings is guarded; env=live additionally needs a
  validation context that only load_settings(live_flag=True, live.toml) sets. Relative paths resolve against
  the parent of the TOML file's folder (the project root). Ordering invariants (bands, loss limits, skew,
  naked timers, DMS ack < ttl) are validated. Extra limits taken from J3.1/3.5/3.6/3.7 (naked A2, unknown-code D5,
  watchdog, DMS intervals, exit tactic) are in demo.toml and the hand-written oracle table.
- `exerciser_hours_utc = [4, 16]` is a placeholder for "attended hours" (no value in the spec).

- Logging: records are redacted by a filter on the root QueueHandler BEFORE enqueueing (message formatted with
  args, extras deep-redacted, exception/stack text rendered and redacted, exc_info dropped), so every sink sees
  only redacted data; each sink also carries the filter. configure_logging gains keyword-only extras
  (`secrets=`, `extra_handlers=`, `console=`) plus `register_secret`, `redact_text`, `shutdown_logging`; the frozen
  positional signature is unchanged. The leak test was verified to fail with the filter disabled.

## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")
- Config: URLs and env come only from TOML; `.env` supplies only DELTA_API_KEY / DELTA_API_SECRET (spec says the
  .env holds those two; `.env.example` trimmed accordingly so .env can never redirect the bot to another host).
- `config/research.toml` NOT created here: BUILD_STATE assigns it to 00_research in wave 1.
- `config/strategies/s1.toml` is a placeholder (`spec_version = "unfrozen"`) until S1_SPEC.md is frozen (R3, step 14).

## Requests for shared files (orchestrator merges at the end of the wave)

## Questions / blockers for the user or the judge
- Q1 (judge, G20): `new_run_id = max(last_run_id + 1, now_s)` cannot prevent cid reuse when BOTH happen: (a) run ids
  have drifted ahead of the wall clock (several restarts within one second, or the clock stepped back) and (b) the
  journal loses its tail. Example: last journaled run R, lost run R+1 (from the +1 branch), next restart in the same
  second gets R+1 again. Implemented as specified (interface frozen). Options: accept (needs sub-second restart loops plus
  a lost fsync), or have the runtime refuse to start while `last_run_id >= now_s` (wait until the clock passes it).
