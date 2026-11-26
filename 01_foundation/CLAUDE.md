# Step 01 — Foundation: config, secrets, time, numbers, ids, clocks, logging

**Mission.** Build the small, stable base that every other step imports. It knows nothing about orders, strategies or the exchange's business rules. It knows:
- how to load configuration safely, and that only demo URLs are legal for `env=demo`;
- how to convert every timestamp unit the exchange uses;
- how to parse numbers into `Decimal` and serialise them canonically;
- how to generate unique client order ids;
- how to inject time and sleeping;
- how to log without ever leaking a secret.

This step also turns the project into a git repository and pins the toolchain.

**Where it sits in the bot.** It is the bottom layer. Everything imports it and it imports nothing from `deltabot`.

## Why this is a separate part

- **Blast radius.** A change here ripples everywhere, so it must be small, frozen early and exhaustively tested (SD-O Part 01).
- **Whole classes of bugs die here, once:**
  - floats in money, because JSON numbers become `Decimal`;
  - µs/ms/s/ISO mix-ups (§4.2, §24.5 ISO order timestamps);
  - cid collisions across restarts;
  - secrets in logs.
- **Determinism needs injected time** (G7, G10). Replay and virtual-time chaos depend on `Clock`, `Sleeper` and `canonical_json` being defined here and nowhere else.

## Prerequisites

None. This is the first code step. It runs in parallel with `00_research`.

## What to build

Package `deltabot.foundation` in `01_foundation/src/deltabot/foundation/`. There is **no** `src/deltabot/__init__.py` (PEP 420 namespace).

### `config.py`

- `class Settings(BaseModel, frozen=True)` with these fields:
  - `env: Literal["demo","live","sim"]`
  - `rest_url: str`, `ws_public_url: str`, `ws_private_url: str`
  - `api_key: SecretStr`, `api_secret: SecretStr`
  - `user_agent: str = "deltabot/0.1"`
  - `bot_tag: str` (3 alnum chars)
  - `symbols: tuple[str, ...] = ("BTCUSD","ETHUSD")`, `exerciser_symbol: str = "SOLUSD"`
  - `risk: RiskLimits`, `safety: SafetyConfig`, `dms: DmsConfig`, `execution: ExecutionConfig`, `paths: Paths`
  - `strategy_params_path: Path`, `error_codes_path: Path`
- `load_settings(toml_path: Path, env_file: Path | None, *, live_flag: bool = False) -> Settings`
  - **URL guard:**
    - `env="demo"`: every URL must be `https://` or `wss://` on a host ending in `.testnet.deltaex.org`. The demo hosts are `cdn-ind.testnet.deltaex.org`, `socket-ind-pub.testnet.deltaex.org` and `socket-ind.testnet.deltaex.org` (§2). Reject lookalikes (`...testnet.deltaex.org.evil.com`), `http://`, IP literals, production hosts and loopback.
    - `env="sim"`: **only** `http://127.0.0.1:<port>` / `ws://127.0.0.1:<port>` (G5).
    - `env="live"`: requires `live_flag=True` **and** `config/live.toml`. Neither is used in this project.
  - Any violation raises `FatalConfig` (defined locally as `ConfigError`; `02_domain` maps it).
- `.env` is read **only here**, with python-dotenv: `DELTA_API_KEY`, `DELTA_API_SECRET`. A missing key is a fatal config error.
- **Never** print, log, `repr` or serialise the secret.
- `config/research.toml` is **not** loaded here. Only `deltabot.research` reads it (U-Q4).
- `test_runtime_settings_never_contain_production_host` guards this.

### `timeutil.py` (§4.2)

- Functions, all returning tz-aware UTC:
  - `from_unix_s(x: int | str) -> datetime`
  - `from_ms(x: int | str) -> datetime`
  - `from_us(x: int | str) -> datetime`
  - `from_iso(x: str) -> datetime`, which accepts `"2026-11-26T12:19:05.863539Z"`
  - `parse_order_ts(x: str) -> datetime`, which accepts a µs string **or** ISO (§24.5)
  - `to_us(dt) -> int`
  - `floor_to_resolution(ts_us: int, res_s: int) -> int`
- `parse_order_ts` refuses a 13-digit value (ms ambiguity) instead of guessing.

### `numbers.py`

- `D(x: str | int | float | Decimal | None) -> Decimal | None` returns `Decimal(str(x))`.
  - It handles scientific notation: `"9.11E+3"` and `"1.43224E+6"` (§4.1, §24.3).
  - It returns `None` for `None` or `""`.
- `json_loads = functools.partial(json.loads, parse_float=Decimal)`, so JSON numbers never become float. Ints stay int.
- `json_dumps_compact(obj) -> str`
  - Uses `separators=(",",":")`.
  - Decimal is written as a string.
  - Used for request bodies; sign the exact string that is sent (§5.2).
- `canonical_json(obj) -> bytes` (G10)
  - sorted keys, compact separators;
  - Decimal written as `format(d.normalize(), "f")`, never in exponent form;
  - `-0` becomes `0`;
  - `Decimal("1E+3")` and `Decimal("1000")` serialise identically;
  - used for every journaled command and replay hash.

### `clock.py` (G7)

- `class Clock(Protocol)` with `now_ns() -> int` (wall) and `monotonic_ns() -> int`.
- `class Sleeper(Protocol)` with `async def sleep(self, s: float) -> None` and `def timeout(self, s: float) -> AbstractAsyncContextManager[None]`.
- Live implementations `RealClock` and `RealSleeper`. These are the **only** places allowed to call `time.time_ns`, `time.monotonic_ns`, `asyncio.sleep` or `asyncio.timeout`. A ruff banned-API rule enforces this everywhere else.
- Test doubles (`ManualClock`, `VirtualSleeper`, `VirtualTimeLoop`) live in `testkit/`.

### `ids.py`

- `CidGenerator(bot_tag: str, run_id: int, start_seq: int)` with `next() -> str`.
- Format `{bot_tag:3}{run_id base36:7}{seq base36:≥6}`:
  - always ≤ 32 chars (§8.1; 33 chars → `bad_schema`, §24.5);
  - alphanumeric only;
  - **never reused**.
- `new_run_id(last_run_id: int | None, now_s: int) -> int` returns `max(last_run_id + 1, now_s)`. This time floor (G20) means a lost journal tail can never reuse a cid.
- Overflow raises an error; it never wraps.

### `logging_setup.py`

- `configure_logging(level: str, json: bool, log_dir: Path) -> None`
  - Uses `QueueHandler` + `QueueListener` (non-blocking), a JSON formatter and rotating files.
  - Adds a **redaction filter**. It removes `api-key` and `signature` header values, any 64-hex string, and the literal secret and key values.
  - Redaction applies wherever they appear: `msg`, `args`, `extra`, nested dicts, **exception tracebacks**.
- `key_fingerprint(key: str) -> str` returns `sha256(key)[:8]`.

### Config models

`RiskLimits`, `SafetyConfig`, `DmsConfig`, `ExecutionConfig` and `Paths` are pydantic frozen models. They hold every number of J§3 and §4 `10_risk`/`11_safety`, listed under "Config files" below.

### Repo bootstrap (this step owns it)

- `git init` at the project root. There is no remote.
- `.gitignore` adds `var/`, `data/`, `.hypothesis/`, `reports/gates/*.tmp`, and keeps `.env`.
- Root `pyproject.toml` holds tool config only: pytest markers, ruff, mypy and import-linter contracts. It is not a distribution.
- `constraints.txt` pins exact versions released at least 2 weeks ago, each with a **CPython 3.14 Windows wheel**:
  - runtime: `pydantic`, `httpx` (installed 0.28.1), `websockets` (installed 17.4), `python-dotenv` (installed 1.2.4)
  - test: `pytest`, `pytest-asyncio`, `pytest-timeout`, `pytest-cov`, `hypothesis`, `respx`, `psutil`, `cosmic-ray`
  - static: `ruff`, `mypy`, `import-linter`
  - research only: `pyarrow`, `pandas`, `numpy`
  - build: `hatchling`
- **Fallbacks.** If any package lacks a 3.14 wheel, record the decision in this file's "Decisions" section **now**:
  - pydantic → dataclasses plus manual validation;
  - cosmic-ray → the oldest Python that can run it on the pure packages, or mutmut under WSL (G12).
- `scripts/dev_install.ps1` (PowerShell 5.1, no `&&`):
  1. `pip install -c constraints.txt <third-party>`;
  2. then `pip install --no-deps -e` for each step **in numeric order**, with `testkit` right after `02_domain`.
- `scripts/test.ps1` uses the profiles from the root `CLAUDE.md`.

### Config files

**`config/demo.toml`** holds every limit, with these values:

| Group | Setting | Value |
|---|---|---|
| Risk sizing | risk per trade | 0.75% |
| | cost hurdle | 15% of R |
| | entry band | ±2% of mark |
| | hard limit band | ±5% |
| | stop band | ±15% |
| Leverage and margin | leverage | 5 |
| | margin | isolated |
| | `auto_topup` | false |
| | liquidation buffer | 3× |
| Exposure | gross | ≤ 3× equity |
| | per symbol | ≤ 2× equity |
| | correlated | ≤ 1.5R |
| Loss limits | daily stop | −2.5% |
| | flatten | −4% |
| | drawdown lock | −12% |
| Throttles | loss streak | halve size after 6 losers |
| | runaway guard | > 10 placements/min/symbol, or > 3 identical rejects |
| Freshness | mark | 6 s |
| | `ob_l1` | 10 s |
| | heartbeat | 15 s |
| | reconcile age | 120 s |
| | skew | warn 1 s, block 2 s |
| | loop lag | 2 s |
| Guards | index divergence | 1% |
| | maintenance lead | 30 min |
| | post-auction | 2 clean bars |
| | funding guard | 10 min |
| Size caps | `max_contracts_per_position` | 1 (M8–M9) |
| | M10 hard ceiling | 20 |
| Policies | DMS policy | `"off"` |
| | entry tactic | `"ioc_at_cap"` |
| | exerciser | `SOLUSD`, attended hours |
| Timers | reconcile interval | 45 s |
| | heartbeat row | 5 s |

**Other config files:**
- `config/strategies/s1.toml`, which is hashed.
- `config/error_codes.toml`, which starts empty.
- `config/research.toml`, holding `history_base_url = "https://api.india.delta.exchange"` and the demo URL for overlap.

## How to build

- **Libraries.** pydantic v2 for settings only; domain types use dataclasses in step 02. `tomllib`, python-dotenv, stdlib `logging`, `decimal`, `json`, `hashlib`.
- **Reference sections:**
  - §2 (URLs)
  - §3 (`.env`; never log the secret; clock sync)
  - §4.1 (Decimal, scientific notation)
  - §4.2 (timestamp units table)
  - §5.2 (sign exact body string)
  - §8.1 (cid ≤ 32)
  - §16 (env switch)
  - §24.3 (skew, Windows Time stopped)
  - §24.5 (ISO order timestamps, cid 33 → `bad_schema`)
- **Pitfalls:**
  - `json.dumps` of Decimal fails by default, so supply a `default` handler.
  - `Decimal.normalize()` produces an exponent for `1000`; use `format(..., "f")`.
  - On Windows, the default `asyncio` loop is Proactor; that is fine.
  - Never call `datetime.now()` outside `RealClock`.

## Interfaces exposed to later steps

Frozen: everything listed under "What to build". Every other step relies on these:
- `Settings` and `load_settings`;
- the `timeutil` functions;
- `D`, `json_loads`, `json_dumps_compact`, `canonical_json`;
- `Clock` and `Sleeper`;
- `CidGenerator` and `new_run_id`;
- `configure_logging` and `key_fingerprint`.

## What to test

Every test file here is written tests-first. Names are binding (T§2.2).

- **Written first [pre]:**
  - every timeutil test
  - `test_D_scientific_notation`
  - `test_demo_rejects_non_testnet_url`
  - `test_secret_never_reaches_any_handler`
  - `test_cid_unique_across_1000_restarts`
- **`test_timeutil.py`:**
  - `test_from_unix_s`
  - `test_from_ms`
  - `test_from_us`
  - `test_from_iso_with_Z_and_microseconds` [ref §24.5:iso_timestamps]
  - `test_parse_order_ts_accepts_us_string_and_iso`
  - `test_parse_order_ts_rejects_ms_ambiguity`
  - `test_floor_to_resolution_property`
  - `test_all_outputs_tz_aware`
- **`test_numbers.py`:**
  - `test_D_scientific_notation` [ref §24.3:sci_notation]
  - `test_D_from_float_goes_through_str`
  - `test_D_none_and_empty`
  - `test_json_loads_parse_float_decimal`
  - `test_json_loads_int_stays_int`
  - `test_json_dumps_compact_no_spaces_decimal_as_string`
  - `test_decimal_canonical_form`
  - property `test_dumps_loads_roundtrip`
  - `test_canonical_json_sorted_keys_no_exponent`
  - `test_canonical_json_negative_zero_is_zero` (G10: `-0` → `0`; `Decimal("1E+3")` and `Decimal("1000.0")` give identical bytes)
- **`test_config.py`:**
  - `test_demo_rejects_non_testnet_url`, parametrised over all 3 URLs × {lookalike `cdn-ind.testnet.deltaex.org.evil.com`, `http://`, production host, IP literal, loopback}
  - `test_sim_env_accepts_only_loopback`
  - `test_demo_rejects_loopback`
  - `test_live_requires_flag_and_live_toml`
  - `test_settings_frozen`
  - `test_secret_not_in_repr_str_dump_json`
  - `test_missing_env_key_is_fatal_config`
  - `test_demo_toml_contains_every_limit_in_J3_J4`
  - `test_runtime_settings_never_contain_production_host`
- **`test_logging.py`:**
  - `test_secret_never_reaches_any_handler`. Put the secret, the api-key header, the signature and a 64-hex string into the message, into `args`, into `extra`, into a dict and inside an exception traceback. Capture all handlers and grep them.
  - `test_key_fingerprint_is_sha256_prefix_8`
  - `test_logging_nonblocking_with_slow_handler` (caller p99 < 1 ms)
- **`test_ids.py`:**
  - `test_cid_len_le_32_property` [ref §24.5:cid_33_chars]
  - `test_cid_charset_alnum`
  - `test_cid_unique_across_1000_restarts`
  - `test_run_id_overflow_raises_not_wraps`
  - `test_run_id_time_floor`
- **`test_clock.py`:**
  - `test_manual_clock_monotonic_never_decreases`
  - `test_manual_clock_jump_forward_wall_and_monotonic_independent`
  - `test_real_sleeper_only_module_calling_asyncio_sleep` (AST)
- **`tests/repo/`:**
  - `test_git_repo_exists_and_clean_at_gate`
  - `test_constraints_all_pinned_exact`
  - `test_gitignore_covers_var_data_env`
- **Markers.** `unit` and `property`. Run with `scripts\test.ps1 -Profile fast -Step 01`.

## Definition of done / exit gate

- All tests above are green.
- Coverage is **100% line** on `numbers`, `timeutil` and `ids`.
- Mutation score ≥ 90% (cosmic-ray) on `numbers`, `timeutil` and `ids`.
- `mypy --strict`, ruff and lint-imports report 0 errors.
- `scripts/dev_install.ps1` succeeds on a clean venv in < 5 min.
- **Mutation tooling proven here (G12).** Run a cosmic-ray smoke on `numbers` under CPython 3.14 / Windows. If it does not run, record the fallback in "Decisions": cosmic-ray under the oldest Python that runs the pure packages, or mutmut under WSL. Thresholds do not drop.
- The testkit pieces built with 01 have green self-tests: `clocks.py` and the `gate.py` skeleton, which writes this step's artifact.
- The git repo exists and the tree is clean.
- Gate artifact: `reports/gates/01_<UTC>.json`.
- Progress means: the toolchain decisions are recorded, and no later step finds a missing wheel.

## Red flags

- The redaction test checks only `record.msg`.
- `datetime.now()` or `time.time()` appears outside `RealClock`.
- Toolchain wheels are "to be sorted later".
- `.env` is read anywhere except `load_settings`.
- A float in any config money field.
- Loopback is accepted under `env=demo`.

## Out of scope

- Domain types and error taxonomy (02).
- HTTP and WebSocket clients (04, 05).
- Any exchange call.
- Changing Windows system settings: the Windows Time service is not touched (U-Q3).

## Decisions

Record toolchain fallbacks here at gate time.

## References

- `../brainstorm/07_judge_final_plan.md`: §4 "01_foundation", §3.7, §7, §8
- `../brainstorm/10_judge_addendum.md`: G5, G7, G10, G12, G20, §3.4
- `../brainstorm/08_tester_strategy.md`: §2.2, §7
- `../DELTA_DEMO_BOT_REFERENCE.md`: §2, §3, §4.1, §4.2, §5.2, §8.1, §16, §24.3, §24.5
