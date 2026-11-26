# Step 03 — Journal: durable write-ahead log, projections, replay

**Mission.** Record everything that happens to the bot, in order, crash-safely:
- every inbound event, and every command;
- every `client_order_id` (cid), made durable **before** its HTTP send;
- strategy context, KillState and permission transitions.

Also:
- provide SQLite projections for queries (orders, fills, strategy context, kill state, last stop levels, error registry);
- provide heartbeat rows that the external watchdog reads from another process;
- provide replay of a run, for golden tests and post-mortems.

**Where it sits.** An I/O adapter above `02_domain`. It implements the `JournalPort` port, and it is used by:
- the sequencer (15), which journals every event before handling it;
- the executor (13), which makes cids durable;
- safety (11), which persists LOCKED and reads operator commands;
- monitoring (17), which reads the journal for reports.

## Why this is a separate part

- **Durable cids are on the crash-recovery critical path.** Persisting a cid before sending it is what makes "unknown outcome" resolvable after a crash (§8.8; SD-R c3). It is not observability.
- **Debate outcome.** The Trader first put the journal under "Monitoring" (QT-O P10) and conceded. If the journal were built last, the order manager would ship without durable idempotency.
- **Replay determinism (INV-11) and the parameter-freezing evidence (A4) live here.** A4 means every decision journals its spec, parameter and code hashes.

## Prerequisites

- `01_foundation` green, for `canonical_json`, `Clock`, `new_run_id` and the redacting logger.
- `02_domain` green, for event and command types.

## What to build

Package `deltabot.journal`.

### `Journal(path: Path, clock: Clock)`

- `new_run() -> RunInfo`. The run id is `max(last+1, unix_seconds)` (G20). The run record holds config hash, spec hash, param hash, git SHA and start time.
- `append(rec: JournalRecord) -> int`
  - Non-blocking. Enqueues to the single writer thread.
  - Returns a strictly increasing `seq`.
  - Preserves order with `append_durable`.
- `async append_durable(rec) -> int`
  - Resolves only **after** the record is committed with `PRAGMA synchronous=FULL`.
  - Raises if the writer failed (disk full, read-only), so the executor never sends an undurable cid.
- `replay(run_id: int | None) -> Iterator[JournalRecord]` yields the records exactly as written, as `canonical_json` bytes plus their kind.
- `JournalRecord(kind, run_id, seq, recv_ns, payload_bytes)`. The payload is produced by `canonical_json` (01).

### `Store` (read projections, separate read connections)

- `upsert_order(o)`
- `insert_fill(f) -> bool`: returns `False` if the fill id is a duplicate.
- `strategy_context(strategy_id, symbol) -> dict | None`
- `kill_state() -> KillStateRecord`, persisted (INV-13).
- `last_stop_level(symbol) -> Decimal | None`
- `error_registry_add(code, raw_body)` (A11)
- `cid_counter(run_id) -> int`
- `operator_commands_since(seq)`, used for unlock and `record-deposit`.
- `deposits()` (U-Q1)

### `Heartbeat`

- `write(component: str, now_ns: int, status: str)` and `read(component) -> HeartbeatRow`.
- The bot writes its row every 5 s; the watchdog writes its own every 10 s.
- A "clean stop" marker tells the watchdog to stand down.
- Another process must be able to read the rows while the writer is active.

### `readonly.py`: `ReadOnlyStore(path: Path)`, used by the 18 dashboard

This is a read-only view of the journal for `18_dashboard`. See `brainstorm/12_judge_rulings_dashboard.md`.

**Connection rules**
- Each call opens a **short-lived** connection with `sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.2)`.
- On every connection, set `PRAGMA query_only=ON` and `PRAGMA busy_timeout=200`.
- One read transaction per call. Close the connection after the call.
- Never use `immutable=1`: it would read stale data and ignore the WAL.

**Read methods** (`SELECT` only)
- `positions_with_stops()`
- `recent_orders(limit)`
- `recent_fills(limit)`
- `trades(limit)`
- `equity_points(since_us)`
- `deposits()`
- `daily_pnl(days)`
- `active_alerts()`
- `kill_state()`
- `last_permissions()`

**Two new projection tables**, written by the single writer thread from `JournalNote` kinds and `RaiseAlert` commands:
- `equity_points(ts_us, equity, cash_ledger, deposits_cum, trading_index, day_pnl_mtm)`
- `alerts(ts_us, level, msg, key, cleared_ts_us)`

**Tests**
- `test_readonly_store_cannot_write`: any write raises `sqlite3.OperationalError`.
- `test_readonly_reader_does_not_block_writer`: `append_durable` p99 stays ≤ 50 ms while 10 reader threads poll every 100 ms.
- `test_readonly_sees_committed_wal_data`
- `test_equity_points_and_alerts_projected`

### Rollover

Market-event segments roll daily into compressed files (`var/journal/market_<date>.jsonl.gz`). Account, execution, command and control records are never rolled. Replay works across the rollover boundary.

### Other pieces

- Schema migration v1, idempotent.
- A JSONL mirror of the DB for grep-ability.
- CLI `python -m deltabot.journal.dump --run <id> [--kind ...]`.

## How to build

- `sqlite3` in **WAL** mode.
- **One writer thread** fed by `queue.Queue`. Readers use separate connections.
- Async callers get a `Future` resolved through `loop.call_soon_threadsafe`.
- The DB lives in `var/journal.db` (git-ignored, outside any synced folder).
- **Pitfalls:**
  - Never lower `synchronous` "for speed", including in tests.
  - Compare replays as **bytes**, not parsed objects.
  - Windows paths with spaces must work.
  - Never use `:memory:` for the durability tests.

### Limits (G20)

The kill-during-write test covers **process death, not power loss**. Power-loss durability on Windows/SQLite is out of scope. The mitigations are:
- the exchange is the final truth, recovered by the startup sweep and reconcile;
- the run-id time floor in 01 means a lost journal tail can never reuse a cid.

## Interfaces exposed to later steps

The `Journal`, `Store` and `Heartbeat` APIs above, and the `JournalPort` implementation. Later steps rely on these guarantees:
- **(a)** A returned `append_durable` means the record is on disk.
- **(b)** `seq` order is the processing order.
- **(c)** Replay is byte-identical.
- **(d)** `kill_state()` survives restarts.

## What to test

### Written first [pre]

- `test_kill_during_write_100`
- `test_append_durable_resolves_after_commit`
- `test_cid_counter_never_repeats_across_restarts`

### `test_journal.py`

- `test_append_returns_strictly_increasing_seq`
- `test_append_is_nonblocking` (caller p99 ≤ 50 µs with a simulated slow writer)
- `test_append_durable_resolves_after_commit` (verified through a second connection)
- `test_append_order_preserved_between_append_and_append_durable`
- `test_replay_byte_identical`
- `test_decimal_roundtrip_exact_through_journal`
- `test_new_run_increments_run_id`

### `test_crash.py` (`slow`, subprocess via `testkit.proc`)

- `test_kill_during_write_100`
  - A child process writes in a loop and reports each acknowledged durable seq over a pipe.
  - The parent calls `Popen.kill()` (TerminateProcess) at a uniform-random 0–200 ms, 100 times.
  - After each kill, check:
    - `PRAGMA integrity_check == "ok"`;
    - every acknowledged durable seq is present;
    - there is no gap below the last acknowledged seq.
  - [INV-6]
- `test_cid_counter_never_repeats_across_restarts`: 1,000 reopen cycles, plus 20 with a real process kill.
- `test_locked_survives_restart` [INV-13]

### `test_store.py`

- `test_insert_fill_duplicate_returns_false`
- `test_last_stop_level_latest`
- `test_strategy_context_roundtrip`
- `test_error_registry_add_keeps_full_body`
- `test_operator_deposit_recorded` (U-Q1)

### `test_heartbeat.py`

- `test_heartbeat_readable_by_other_process_while_writing`
- `test_clean_stop_marker`

### `test_rollover.py`

- `test_market_segments_roll_daily_compressed`
- `test_account_and_control_records_never_rolled`
- `test_replay_across_rollover_boundary`

### `test_failure.py`

- `test_writer_thread_failure_surfaces_to_append_durable`
- `test_path_with_spaces_windows`
- `test_migration_v1_idempotent`
- `test_jsonl_mirror_equals_db`

### `test_readonly.py` (dashboard support; ruling 12 Part 2)

- `test_readonly_store_cannot_write` (any write, DDL or `PRAGMA journal_mode` change raises `sqlite3.OperationalError`)
- `test_readonly_uses_mode_ro_uri_query_only_busy_timeout_200`
- `test_readonly_methods_are_select_only` (AST: every public method of `ReadOnlyStore` issues only `SELECT`/`PRAGMA` reads)
- `test_readonly_reader_does_not_block_writer` (`slow`): `append_durable` p99 ≤ 50 ms while 10 reader threads poll every 100 ms
- `test_readonly_sees_committed_wal_data`
- `test_readonly_open_on_missing_db_raises_clean_error` (no file is created; the dashboard shows a panel)
- `test_equity_points_and_alerts_projected`
- `test_equity_points_trading_index_continuous_across_deposit` (U-Q1: a deposit raises `equity` and `deposits_cum`, but not `trading_index`)
- `test_alert_cleared_ts_set_on_clear`

### Test setup

- Use temp directories on the **real disk**.
- Markers: `unit`, `component`, `slow`.

## Definition of done / exit gate

- 100/100 kill runs leave the DB consistent.
- 0 cid collisions over 1,000 restarts.
- Replay is byte-identical.
- Performance, recorded in the gate artifact:
  - `append` caller p99 ≤ 50 µs;
  - `append_durable` p99 ≤ 50 ms on this laptop's SSD;
  - ≥ 5,000 non-durable records/s sustained for 60 s.
- Line coverage ≥ 90%.
- Universal gate green; artifact `reports/gates/03_<UTC>.json`.

## Red flags

- The "kill" test raises an exception instead of terminating the process.
- `synchronous` is lowered.
- `append_durable` swallows writer errors.
- Replay compares parsed objects.
- The journal stores auth headers or secrets. Requests are journaled **without** auth headers.

## Out of scope

- Power-loss durability.
- Report generation (17).
- Deciding what to journal: the sequencer (15) and the executor (13) do that.

## References

- `../brainstorm/07_judge_final_plan.md`: §4 "03_journal", §3.7.8, §5.2
- `../brainstorm/08_tester_strategy.md`: §2.4
- `../brainstorm/10_judge_addendum.md`: G10, G20, §3.1
- `../brainstorm/02_software_dev_opening.md`: Part 03
- `../DELTA_DEMO_BOT_REFERENCE.md`: §8.8, §18.4, §19 (Operations)
