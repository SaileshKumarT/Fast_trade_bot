# Build protocol: save as you go, resume without starting over

Every build agent follows this protocol. Its purpose is that **running out of tokens, a crash, or the user stopping the session never loses more than one small unit of work**, and that any fresh session can pick up exactly where the last one stopped.

## 1. Where work happens

| Thing | Location |
|---|---|
| Main repo (integration branch `main`) | `D:\projects\trading_bot` |
| One git worktree per step | `D:\projects\trading_bot_wt\<NN_name>` on branch `step/<NN_name>` |
| Python env per worktree | `<worktree>\.venv`, created from `C:\Users\saileshdev\AppData\Local\Programs\Python\Python314\python.exe` (CPython 3.14.7). Never install into another worktree's venv or into the main `.venv` |
| Global build state (owned by the orchestrator only) | `D:\projects\trading_bot\BUILD_STATE.md` on `main` |
| Per-step progress ledger (owned by that step's agent) | `<worktree>\<NN_name>\PROGRESS.md` |

Agents work **only inside their own worktree**. They never `cd` into the main repo or another worktree to edit files. They never run `git merge`, `git rebase` or `git push`, and never touch `main`. The orchestrator merges.

## 2. The PROGRESS.md ledger (create it first, before any code)

Before writing any code, read your step's `CLAUDE.md` and write `PROGRESS.md` with these sections:

```
# Step NN progress
Status: IN_PROGRESS | BLOCKED | GATE_PASSED
Last checkpoint: <UTC timestamp> <short commit hash> <one line>
## Next action
<the single next thing to do, specific enough that a fresh agent can do it without re-reading this conversation>
## Work units
- [x] U1 <unit> (commit abc1234)
- [ ] U2 <unit>
...
## Decisions made (and why)
## Deviations from CLAUDE.md (each needs a reason; anything large goes under "Questions")
## Requests for shared files (orchestrator merges at the end of the wave)
## Questions / blockers for the user or the judge
```

A **work unit** is small: one module and its named tests, or one script. It should take no more than roughly 20–40 minutes of agent work. Break larger items down.

Commit this initial `PROGRESS.md` straight away: `step NN: plan work units [checkpoint]`.

## 3. Checkpoint after every work unit (mandatory)

After each work unit:
1. Run that unit's tests (and `fast` tests for the step if they exist yet).
2. Tick the unit in `PROGRESS.md` and update `Last checkpoint` and `Next action`.
3. Commit everything in the worktree:
   `git add -A` then `git commit -m "step NN: <unit> [checkpoint]"`.
   Red tests are allowed in a checkpoint commit, but say so in `Next action` (e.g. "fix test_x failing on Y").
4. Never hold more than one work unit of uncommitted changes. If your context is getting long, checkpoint immediately and write a precise `Next action`.

Never `git add` `.env`, `var/`, `data/`, `.venv/` or `exchange_tests/results/` (all are git-ignored; do not force-add them).

## 4. Resuming

A resumed agent's first actions, always:
1. `git -C <worktree> log --oneline -15` and `git -C <worktree> status`.
2. Read `PROGRESS.md`, then the step's `CLAUDE.md`.
3. If the tree is dirty (the previous agent died mid-unit), inspect the diff. Keep it if it is coherent, otherwise `git restore` / `git clean` **only inside your own step folder**. Then checkpoint.
4. Run the step's existing tests to confirm the state matches the ledger.
5. Continue from `Next action`. Never redo ticked units.

## 5. Shared-file ownership

Files outside your step folder (root `pyproject.toml`, `constraints.txt`, `scripts/`, `.gitignore`, root `CLAUDE.md`, `testkit/`) have **one owner per wave**, listed in `BUILD_STATE.md`. If you are not the owner and need a change, do not make it. Write the exact change under "Requests for shared files" in `PROGRESS.md`. The orchestrator applies it when the wave ends.

## 6. Finishing a step

1. Run the step's gate as defined in its `CLAUDE.md` (and the root "Universal gate").
2. Set `Status: GATE_PASSED`, record the gate artifact path, and commit `step NN: gate passed [checkpoint]`.
3. Report back to the orchestrator with: the final commit hash, the gate result, the deviations, the shared-file requests, and open questions.

If a gate item cannot pass for a reason outside the step (e.g. a needed tool has no Windows wheel), set `Status: BLOCKED`, explain it in "Questions / blockers", commit, and report. Do not weaken a gate to make it pass.

## 7. Safety rules (always)

- Never open, read, print or commit `.env`.
- Never run `live_demo` tests or place any order on the exchange. Those need the user present and are run only by the orchestrator with the user's go-ahead.
- `00_research` may call Delta's **production public** candle/product endpoints (read-only, no API key; user decision Q4). No other step makes network calls to an exchange in wave 1.
