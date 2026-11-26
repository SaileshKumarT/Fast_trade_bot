# Step 01 progress
Status: IN_PROGRESS
Last checkpoint: 2026-11-27 (see git log) U9 gate skeleton

## Next action
U10: cosmic-ray smoke on numbers under CPython 3.14/Windows; implement gate._mutation (cosmic-ray init/exec/
report per critical module, score = killed / total), reach >= 90% on numbers, timeutil, ids; extend
testkit/tests/test_gate.py with a fake-runner mutation test. If cosmic-ray cannot run, record the G12 fallback.

## Work units
- [x] U0 plan work units (this file)
- [x] U1 toolchain: constraints.txt, root pyproject.toml, step + testkit pyproject, root conftest.py, dev_install.ps1, .gitignore, tests/repo
- [x] U2 timeutil.py + test_timeutil.py (tests first)
- [x] U3 numbers.py + test_numbers.py (tests first)
- [x] U4 ids.py + test_ids.py (tests first) (commit: see `git log`, "U4 ids")
- [x] U5 clock.py + testkit clocks.py + test_clock.py + testkit self-tests (commit: "U5 clock")
- [x] U6 config.py + config models + config/*.toml + test_config.py (tests first) (commit: "U6 config")
- [x] U7 logging_setup.py + test_logging.py (tests first) (commit: "U7 logging")
- [x] U8 scripts/test.ps1, pre-commit hook script; ruff / mypy --strict / lint-imports at 0 (commit: "U8 tooling")
- [x] U9 testkit gate.py skeleton + self-tests (dirty-tree refusal, artifact fields, testkit self-test result) (commit: "U9 gate")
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

- Pre-commit: no `pre-commit` framework (not in constraints). `scripts/pre-commit.ps1` (protected-path check,
  ruff check + format --check, fast profile) and `scripts/install_hooks.ps1` (writes a sh shim into the COMMON
  git dir's hooks). NOT installed from this worktree because worktrees share main's .git/hooks; the orchestrator
  runs install_hooks.ps1 on main (see shared-file requests).
- test.ps1: fast/full/chaos/research/live-demo/all map to pytest markers over `NN_*/tests` (+ testkit/tests when
  no -Step); exit code 5 (nothing collected) counts as success; gate delegates to deltabot.testkit.gate.

- Gate: all tool calls go through an injectable `Runner` (self-tests use a fake; only the dirty-tree test uses real
  git on a tmp repo). A pytest plugin (`deltabot.testkit.gate_plugin`) records markers/outcomes per test for
  counts-by-marker, pending_fixture accounting and the protected-skip scan. Coverage thresholds from the step's
  `[tool.deltabot.gate]`. The artifact is written even when the gate fails (`passed: false`), never on refusal.
  Quirk traceability is "report mode / not available" until C0 builds the quirk table.

## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")
- Config: URLs and env come only from TOML; `.env` supplies only DELTA_API_KEY / DELTA_API_SECRET (spec says the
  .env holds those two; `.env.example` trimmed accordingly so .env can never redirect the bot to another host).
- `config/research.toml` NOT created here: BUILD_STATE assigns it to 00_research in wave 1.
- `config/strategies/s1.toml` is a placeholder (`spec_version = "unfrozen"`) until S1_SPEC.md is frozen (R3, step 14).

## Requests for shared files (orchestrator merges at the end of the wave)
- After merging wave 1: run `scripts\install_hooks.ps1` once on main to install the pre-commit hook (01 owns
  scripts/ but must not touch main's .git/hooks from a worktree).

## Questions / blockers for the user or the judge
- Q1 (judge, G20): `new_run_id = max(last_run_id + 1, now_s)` cannot prevent cid reuse when BOTH happen: (a) run ids
  have drifted ahead of the wall clock (several restarts within one second, or the clock stepped back) and (b) the
  journal loses its tail. Example: last journaled run R, lost run R+1 (from the +1 branch), next restart in the same
  second gets R+1 again. Implemented as specified (interface frozen). Options: accept (needs sub-second restart loops plus
  a lost fsync), or have the runtime refuse to start while `last_run_id >= now_s` (wait until the clock passes it).
