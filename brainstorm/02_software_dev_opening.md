# 02 — Senior Software Developer: Opening Position

Author role: Senior Software Developer (low-latency, fault-tolerant trading systems).
Inputs read: `DELTA_DEMO_BOT_REFERENCE.md` (all sections, §24 in full), `exchange_tests/common.py`, `test_*.py`, `results/*.json` (75 checks; all PASS except PW07, which *is* the documented `mark_price ["all"]` disconnect quirk).
Environment facts: `.venv` is **CPython 3.14.7** on Windows 11; already installed: `httpx 0.28.1`, `websockets 17.4`, `python-dotenv 1.2.4`, `requests`, `websocket-client`.

---

## 0. The one-paragraph thesis

A trading bot is not a strategy with some plumbing attached. It is a **distributed-state reconciliation system** where one of the nodes (the exchange) is authoritative, partially observable, rate-limited, sometimes lies by omission (silent bad symbols, `result: null`, `process_enabled: false` with HTTP 200), and where every write has three outcomes: *yes*, *no*, and *I don't know*. The engineering job is to make the third outcome boring. Everything below follows from that: a **deterministic, single-threaded core** that sees the world only through **journaled events**, emits **commands** that adapters execute, and is **fail-closed** by default. Strategy alpha on demo is close to meaningless (synthetic books, §16), so the demo phase exists to prove the *machinery*. I will optimise for that.

---

## 1. Engineering philosophy

### 1.1 Correctness over speed — and we can afford it
Measured REST median is ~230 ms, WS publish→receive ~0.1 s, WS connect 540–810 ms (§24.3). Any microsecond-level optimisation inside Python is noise compared with the network. We will therefore never trade correctness for latency inside the process. The only latency rules that matter: keep HTTP connections alive, never chain sequential REST calls on a decision path, and never let a slow handler block the event loop (§24.3).

### 1.2 "Actions via REST, state via WebSocket, reconcile via REST" (§1, §18.4)
I take this literally and make it structural:
- **Only one component can write** to the exchange: the OMS's command executor (§18.4.3).
- **Local state is a cache**, never a truth. It is built from WS snapshots + deltas and **corrected** by REST.
- **Reconciliation is not a cron job; it is a mode.** It runs every 30–60 s *and* is triggered by: reconnect, sequence gap (`se`, `seq_no`, `seq`), unknown write outcome, unexpected error code, loop stall, maintenance end (§15, §19).
- WS events can **arrive before the REST reply** (measured −2 ms / −9 ms, §24.5). The OMS must accept events for orders it has not yet seen acknowledged, matched on `client_order_id`. This kills the naive "REST response creates the order record" design.

### 1.3 Idempotency
- Every order gets a `client_order_id` generated **before** sending and **persisted before sending** (write-ahead). Format (≤ 32 chars, §8.1, §24.5): `{bot_tag:3}{run_id_b36:6}{seq_b36:≥6}`, e.g. `db1k3x9a2000004f`. `run_id` comes from the journal so restarts never collide.
- **Never reuse a cid**, even though the exchange allows reuse after close (§24.5), because lookup by cid keeps working after cancel/fill (§8.5) — reuse would make that lookup ambiguous.
- Write timeout / 5xx → state `UNKNOWN` → resolve via `GET /v2/orders/client_order_id/{cid}`, then history + WS, and only then re-send with a **new** cid (§8.8). Writes are **never** auto-retried by the transport.
- Fills are deduped by fill id (`f` UUID); cancels returning `open_order_not_found` are treated as success-then-verify (§8.5, §12.2 "State already changed").

### 1.4 Fail-safe (fail-closed) defaults
- The global **TradingMode** starts at `HALTED` and is only promoted to `RUNNING` when every health predicate is green (auth OK, skew < 2 s, products live+operational, both WS feeds authenticated/subscribed and fresh, DMS armed with `process_enabled == true` (§14), reconcile clean).
- Any doubt demotes the mode: `RUNNING → REDUCE_ONLY → HALTED → FLATTEN`. Unknown error code ⇒ halt the product and alert (§12.2 last row).
- Client-side validation is **stricter than the exchange**, because the exchange is permissive in dangerous ways: `limit_price "0"` is accepted and becomes `0.1`; off-tick prices are silently truncated; `product_id` silently overrides a mismatched symbol; a market order with a price is executed as market; 3× mark is accepted because the demo band is 100% (§24.5). Every one of those becomes a hard client-side reject.

### 1.5 Determinism and replayability
- The core takes **no wall-clock reads, no randomness, no I/O**. Time arrives inside events (`recv_ts` stamped by the adapter; exchange `ts` kept separately). IDs come from a counter seeded from the journal.
- Every inbound event (WS message, REST response, timer tick, operator command) is appended to a **journal** before the core processes it. Replaying the journal through the same core must produce a byte-identical command stream. This gives us: post-mortems, golden-file regression tests, and a backtester that is the *same code* as live (§18.4.2 "strategy is pure", taken one level higher: *the whole core is pure*).

### 1.6 Config-driven environments
- One switch `DELTA_ENV=demo|live` selects URLs (§2, §16). Demo URLs are **allow-listed**: in `demo` mode, any URL not matching `*.testnet.deltaex.org` is a fatal config error. `live` additionally requires a separate config file *and* a CLI flag (`--live-i-understand`). Defence in depth even though a demo key fails on live (§2).
- Product ids, tick sizes, contract values, limits: **always** loaded from `/v2/products` at startup (§4.3, §19) — demo BTCUSD = 84, live = 27.
- Config format: **TOML via stdlib `tomllib`** (no PyYAML dependency), validated by pydantic. Secrets only from `.env`/environment.

### 1.7 Secrets
- `.env` is read in exactly one place (`foundation.config`). Secret held as `SecretStr`; the signer is the only consumer.
- A logging **redaction filter** drops `api-key`, `signature`, and any 64-hex string; the journal stores requests **without auth headers**. We log a key *fingerprint* (sha256[:8]) so we can tell which key is in use (regeneration kills the old key, §3.5).
- `.gitignore` already covers `.env`; we add a pre-commit secret scan.

### 1.8 Observability
Three tiers: (1) **structured JSON logs** with correlation by cid/order id; (2) **metrics** — loop lag, queue depths, WS msgs/s per channel, data staleness per symbol, REST weight used vs budget, order round-trip latency, reconcile diffs, mode transitions; (3) the **journal** for exact replay. A localhost-only health endpoint (or a health JSON file on Windows if we want zero network surface) plus an alert sink (console + optional Telegram). Loud environment banner at startup (§18.4.6).

---

## 2. Decomposition into parts

Layering rule (enforced by `import-linter` contracts): **foundation → domain → (journal, adapters) → state/logic → engine → runtime**. Lower layers never import higher ones. The pure core (domain, market data, account state, risk, OMS logic, strategy, engine) imports **no** `httpx`, `websockets`, `asyncio` networking or `time.time()`.

### Part 01 — `foundation`: config, secrets, time, numbers, ids, logging
- **Purpose:** everything every other part needs and nothing domain-specific.
- **Interface:**
```python
class Settings(BaseModel):               # pydantic, frozen
    env: Literal["demo", "live"]
    rest_url: HttpUrl; ws_public_url: str; ws_private_url: str
    api_key: SecretStr; api_secret: SecretStr
    user_agent: str = "deltabot/0.1"
    symbols: tuple[str, ...]; risk: RiskLimits; strategy: dict[str, Any]
def load_settings(toml_path: Path, env_file: Path | None) -> Settings   # enforces demo URL allow-list

# timeutil (§4.2 — the one module that knows units)
def from_unix_s(x: int | str) -> datetime; def from_us(x: int | str) -> datetime
def from_ms(x: int | str) -> datetime;     def from_iso(x: str) -> datetime
def parse_order_ts(x: str) -> datetime      # accepts µs string OR ISO (§24.5 says REST returns ISO)

# numbers
def D(x: str | int | float | None) -> Decimal | None   # Decimal(str(x)); handles "9.11E+3"
json_loads = functools.partial(json.loads, parse_float=Decimal)  # JSON numbers never become float

class Clock(Protocol):  def now_ns(self) -> int        # injected; RealClock / ReplayClock
class CidGenerator:     def next(self) -> str          # ≤32 chars, persisted counter
def configure_logging(level, json: bool) -> None        # QueueHandler + redaction filter
```
- **Why separate:** it is the stable base; changes here ripple everywhere, so it must be small and done first. `json.loads(parse_float=Decimal)` alone eliminates an entire class of bug (candle `o/h/l/c`, trade `s`, `spot_price.p` are JSON numbers, §4.1, §24.2#14).

### Part 02 — `domain`: types, contract math, validation
- **Purpose:** immutable value types and pure rules.
- **Interface:**
```python
@dataclass(frozen=True, slots=True)
class Instrument:
    product_id: int; symbol: str; tick_size: Decimal; contract_value: Decimal
    position_size_limit: int; maker_fee: Decimal; taker_fee: Decimal  # GST applied (§10.3: ×1.18)
    state: str; trading_status: str; price_band: tuple[Decimal, Decimal] | None

class Side(StrEnum): BUY="buy"; SELL="sell"
class OrderState(StrEnum): PENDING_NEW, SENT, OPEN, PARTIAL, PENDING_CANCEL, PENDING_EDIT,
                           PENDING_TRIGGER, FILLED, CANCELLED, REJECTED, UNKNOWN

@dataclass(frozen=True, slots=True)
class OrderIntent:   # what the strategy/risk wants; no ids yet
    symbol: str; side: Side; size: int; kind: Literal["limit","market","stop_market","stop_limit","trailing"]
    limit_price: Decimal | None = None; stop_price: Decimal | None = None
    trail_amount: Decimal | None = None; tif: Literal["gtc","ioc"] = "gtc"
    post_only: bool = False; reduce_only: bool = False; tag: str = ""

@dataclass(frozen=True, slots=True)
class Fill: fill_id: str; order_id: int; cid: str | None; symbol: str; side: Side
            size: int; price: Decimal; role: str; position_after: int | None; ts: datetime; reason: str

def round_price(p: Decimal, tick: Decimal, side: Side, passive: bool) -> Decimal   # §20.2
def contracts_for_notional(usd: Decimal, price: Decimal, cv: Decimal) -> int
def validate_intent(i: OrderIntent, inst: Instrument, mark: Decimal, cfg: ValidationCfg) -> list[str]
     # §8.3 + §24.5: price>0, on-tick, inside own sanity band (±5% mark), stop side vs mark,
     # size int ≥1, no price on market orders, tif∈{gtc,ioc}, post_only only for gtc limit
def to_order_payload(i: OrderIntent, inst: Instrument, cid: str) -> dict   # product_id only, never symbol too
```
- **Why separate:** pure, heavily property-testable (hypothesis on rounding, payload invariants). Domain types are the *lingua franca* of live, sim, and backtest.

### Part 03 — `journal`: event log + persistence
- **Purpose:** write-ahead journal (append-only), SQLite projection (orders, fills, positions snapshots, daily PnL, mode transitions), replay reader.
- **Interface:**
```python
class Journal(Protocol):
    def append(self, rec: JournalRecord) -> int          # returns seq; durable on commit
    def replay(self, run_id: str | None = None) -> Iterator[JournalRecord]
class Store(Protocol):
    def upsert_order(self, o: OrderRecord) -> None; def insert_fill(self, f: Fill) -> bool  # False = dup
    def daily_pnl(self, day: date) -> Decimal; def last_run(self) -> RunInfo | None
```
- SQLite in **WAL mode**, owned by a **single writer thread** fed by a queue (sqlite3 is blocking; keeps the loop free). JSONL mirror for grep-ability. DB lives outside any OneDrive/AV-scanned folder.
- **Why separate and early:** the OMS's write-ahead cid persistence and the replay-based test strategy both depend on it.

### Part 04 — `rest`: signed REST client, rate limiter, error taxonomy
- **Purpose:** the only place that speaks HTTP.
- **Interface:**
```python
def sign(secret: bytes, method: str, ts: str, path: str, query: str, body: str) -> str  # §5.2

class RestTransport:   # httpx.AsyncClient, HTTP/1.1 keep-alive, timeouts connect=5 read=10 (§24.3)
    async def request(self, method: str, path: str, *, params: list[tuple[str,str]] | None = None,
                      body: dict | list | None = None, auth: bool, weight: int,
                      lane: Lane = Lane.NORMAL, idempotent: bool) -> RestResult
        # builds query string itself (byte-identical, §5.2), serialises body once,
        # fresh timestamp per attempt, survives HTML/plain-text bodies (§24.2#6–8)

class WeightLimiter:   # token bucket 50 w/s AND fixed-window 20_000/300 s with 10% headroom (§13)
    async def acquire(self, weight: int, lane: Lane) -> None   # lanes: EMERGENCY > CANCEL > ORDER > READ
    def on_429(self, reset_ms: int) -> None

class SkewEstimator:   # from `request-in-time` header on uncached calls (§24.3); expired_signature context
    def update(self, t_send: float, t_recv: float, server_us: int) -> None; skew_s: float

class DeltaRest:       # typed endpoints; returns domain types
    async def products(self) -> list[Instrument]; async def place(self, payload: dict) -> OrderSnapshot
    async def edit(...); async def cancel(...); async def cancel_all(product_id: int, stops: bool)
    async def order_by_cid(self, cid: str) -> OrderSnapshot | None; async def positions(pid) ...
    async def heartbeat_create(...); async def heartbeat_ack(hb_id, ttl_ms) -> HeartbeatAck  # checks process_enabled
```
- **Error taxonomy** (exceptions, mapped 1:1 from §12.2 and §24.6):
```python
class DeltaError(Exception): code: str; http: int; context: dict; raw: str
class FatalConfig(DeltaError)      # invalid_api_key, Signature Mismatch (log server's signature_data!), ip_not_whitelisted, 403 HTML
class ClockSkew(DeltaError)        # expired_signature → one retry with fresh ts, then fatal
class RateLimited(DeltaError)      # 429 + reset_ms
class Transient(DeltaError)        # 5xx, timeouts → READS retry w/ backoff; WRITES → UnknownOutcome
class UnknownOutcome(DeltaError)   # write whose effect is unknown; never retried by transport
class MaintenanceError(Transient)  # 503
class Rejected(DeltaError): category: Literal["FIXABLE","RISK","LIQUIDITY","ALREADY_DONE","MARKET_MODE","SCHEMA","UNEXPECTED"]
```
- **Why separate:** signing, byte-exact query/body, CDN quirks and rate budgeting are a self-contained, testable unit (respx + the documented prehash example, §5.2). Reuses the proven logic in `exchange_tests/common.py` (signing and `call()` are verified against demo) but async and typed.

### Part 05 — `ws`: resilient WebSocket connections
- **Purpose:** connection lifecycle, not message meaning.
- **Interface:**
```python
class WsConnection:
    def __init__(self, url: str, *, name: str, auth: WsAuth | None, subscriptions: list[ChannelSub],
                 on_message: Callable[[RawWsMsg], None], budget: ConnectBudget, clock: Clock)
    async def run_forever(self) -> NoReturn
    state: Literal["DISCONNECTED","CONNECTING","AUTHENTICATING","SUBSCRIBING","LIVE"]
# behaviours:
#  - enable_heartbeat; watchdog 15 s (heartbeats come every 5 s, §24.2#12); ping as secondary
#  - key-auth then subscribe only after success (§11.4); WS auth failure codes → FatalConfig
#  - ONE channel per subscribe message (§11.5) and verify every `subscriptions` reply for `error`
#  - per-symbol "first data within 10 s" alarm (silent bad symbols, §24.3)
#  - never "all" for mark_price/ticker (§24.2#17–18)
#  - backoff 1,2,4..60 s + jitter, ConnectBudget ≤ 120 connects / 5 min / IP (limit 150, §11.1)
#  - emits ConnectionStateChanged events so the core can gate trading (§18.6)
def decode_public(raw: dict) -> MarketEvent | None     # compact format only
def decode_private(raw: dict) -> AccountEvent | None   # verbose format; order id field is `id` (§24.5)
```
- **Why separate:** the endpoint/channel matrix (§11.1, §24.2#16, #19) is a minefield; the same channel name has different schemas per endpoint. Decoders are keyed by `(endpoint, channel)` and tested against the recorded payloads in `results/*.json`.

### Part 06 — `market_data`: books, candles, mark/funding, staleness
```python
class L2Book:                              # ob_updates: seq check + CRC32 on exact strings (§11.6, §20.5)
    def apply(self, ev: ObUpdate) -> BookStatus   # OK | GAP | CHECKSUM_FAIL | ERROR → resubscribe
    def top(self, n: int) -> tuple[list[Level], list[Level]]
class CandleBuilder:                       # WS candlestick: finalise on new `cst` (§11.6); REST warm-up sorted asc, drop forming (§7.1)
    def on_ws(self, ev: CandleTick) -> Candle | None; def warmup(self, rows: list[dict]) -> None
class MarketState:
    def l1(self, sym) -> Quote | None; def mark(self, sym) -> Decimal | None
    def is_fresh(self, sym, now_ns, max_age_s) -> bool     # §19 "no ticker for 10 s"
```
- Price-level keys are kept as **received strings** for checksum fidelity; Decimal views computed lazily. A sorted container (`sortedcontainers` or bisect-on-list) avoids sorting 250 levels per update.
- **Why separate:** pure, high-rate, property-testable (hypothesis: random update sequences vs a reference book).

### Part 07 — `account_state`: orders, positions, fills, balances, reconciliation diff
```python
class AccountState:
    def on_event(self, ev: AccountEvent) -> list[StateAnomaly]   # snapshot replaces; delta applies
    # gap detection: v2/user_trades `se` per symbol (resets after maintenance, §11.7), orders `seq_no`
    def position(self, sym) -> PositionView; def open_orders(self, sym=None) -> list[OrderView]
    def available_balance(self, asset="USD") -> Decimal
def diff(local: AccountSnapshot, remote: AccountSnapshot, inflight: set[str], now_ns: int) -> ReconcileReport
    # ignores cids with in-flight commands younger than grace (race with WS-before-REST, §24.5)
    # a diff must persist across 2 consecutive reconciles before corrective action
```
- Sources of truth for position, in order: REST `/v2/positions?product_id=` (instant, §10.6) > WS `positions` > `po` from fills. `/positions/margined` only for liquidation-price monitoring (may lag ~10 s).
- **Why separate:** this is where the "exchange is truth" principle lives. The diff is pure; the REST fetching is done by the runtime.

### Part 08 — `risk`: pre-trade checks, trading mode, kill switch policy
```python
class TradingMode(StrEnum): HALTED, REDUCE_ONLY, RUNNING, FLATTEN
class RiskEngine:
    def check(self, intent: OrderIntent, acct: AccountView, mkt: MarketView, now_ns: int) -> Decision
        # max position/notional per product & total, max orders/min, max daily loss, liquidation distance,
        # trading_status/system_status, feed freshness, leverage set, balance (~$198 demo, §24.5!)
    def evaluate_mode(self, health: HealthSnapshot) -> TradingMode     # pure function of health predicates
```
- **Why separate:** the risk engine must be independently reviewable and testable by the quant and tester; it must not depend on the OMS (the OMS depends on it).

### Part 09 — `oms`: order state machine and execution
```python
class OrderManager:   # pure state machine; emits commands, consumes events
    def submit(self, intent: OrderIntent, now_ns: int) -> list[Command]   # risk-checked → PlaceOrder(cid,payload)
    def cancel(self, cid: str) -> list[Command]; def amend(self, cid: str, price=None, size=None) -> list[Command]
    def on_event(self, ev: ExecEvent) -> list[Command]
        # OrderAck / OrderRejected(category) / UnknownOutcome → ResolveByCid / WS order update (even before ack)
        # Fill → position; position→0 ⇒ CancelOrphanStops (§24.5 "orphan stops")
    def reconcile_targets(self, desired: list[OrderIntent]) -> list[Command]  # declarative diff → edit > cancel+new (§8.4)
class CommandExecutor:   # async adapter: runs Commands via DeltaRest concurrently, posts results as events
```
- Handles: edit keeps id (§8.4), `open_order_not_found` = verify-then-success, batch non-atomic and unordered (match by cid, §8.7), bracket rules (one per position; entry-bracket fails with existing position; position-bracket legs edited via `PUT /v2/orders`, §24.5), trailing sign rule (negative for sells, §8.2), reduce-only for all exits.
- **Why separate:** it is the most bug-prone component in every trading system I have shipped; it deserves its own exhaustive state-transition tests (hypothesis stateful testing against a fake exchange).

### Part 10 — `strategy_sdk`: strategy interface + example + paper mode
```python
class Strategy(Protocol):
    name: str
    def warmup(self, history: Mapping[str, Sequence[Candle]]) -> None
    def on_event(self, ev: MarketEvent | AccountEvent | Timer, ctx: StrategyContext) -> StrategyOutput | None
@dataclass(frozen=True)
class StrategyOutput:
    target_positions: Mapping[str, int] | None = None   # level 1: "be long 3 BTCUSD"
    desired_orders: Sequence[OrderIntent] | None = None # level 2: explicit working orders
    protective: Mapping[str, StopSpec] | None = None    # stop/TP the OMS must keep in place
```
- `StrategyContext` is **read-only** views + config + clock. No I/O, no exchange handle. Indicators may use float/numpy internally; anything crossing into `OrderIntent` is Decimal.
- **Paper mode** = same pipeline, `CommandExecutor` swapped for a logger (§21 step 10).

### Part 11 — `engine`: the deterministic core (sequencer)
```python
class Engine:
    def __init__(self, cfg, instruments, strategy, risk, oms, market, account, clock): ...
    def handle(self, ev: Event) -> list[Command]    # the ONLY entry point; synchronous; no I/O
```
- Order per event: update market/account state → recompute health & mode → (if allowed) call strategy → translate output to intents → risk → OMS → commands. Protective-stop invariant check on every account event: **"no open position without an exchange-side stop"** unless config says otherwise.
- **Why separate:** this is the thing that is shared, byte-for-byte, by live, paper, replay and backtest.

### Part 12 — `sim`: simulated exchange + backtester
```python
class SimExchange:   # implements the same ports as DeltaRest + private WS feed
    def submit(self, cmd: Command, now_ns: int) -> list[Event]   # acks, fills, rejects with real Delta codes
    # models: tick truncation, post-only reject, IOC remainder cancel, reduce-only clipping,
    # GST-inclusive fees, mark-price stops, latency (230 ms default), WS-before-REST ordering, funding every 8 h
class Backtest:
    def run(self, data: EventSource, engine: Engine, sim: SimExchange) -> BacktestReport
```
- Driven by historical candles (`/v2/history/candles`, 4000/call, page by `end`, §7.1) or recorded WS journals. Also doubles as the **fake exchange** for integration tests and chaos tests (inject 5xx, timeouts, gaps, disconnects).

### Part 13 — `ops`: dead-man switch, kill switch, metrics, alerts, health
```python
class DeadManSwitch:  # stable heartbeat_id per bot instance; default_ttl REQUIRED (§14); ack every 10 s with ttl 30 s;
    async def run(self) -> NoReturn   # raises → mode HALT if process_enabled != true
class KillSwitch: async def trigger(self, reason: str, flatten: bool) -> None  # cancel_all(stops per policy) → optional close
class Metrics; class Alerter(Protocol): async def send(self, level, msg) -> None; class HealthServer
```
- Kill switch is also exposed as a CLI (`python -m deltabot.ops.kill --flatten`) that works **without** the bot running.

### Part 99 — `orchestration`: runtime wiring, lifecycle, supervision, E2E tests
- `Runtime` composes adapters + engine; implements §18.5 startup, §18.6 reconnect, graceful shutdown; supervises tasks; owns the single-instance lock. Contains end-to-end tests against `SimExchange` and gated (`-m demo`) tests against the real demo.

**Build order:** 01 → 02 → 03 → 04 → 05 → 06 → 07 → 08 → 09 → 10 → 11 → 12 → 13 → 99. Parallelisable after 02: {03, 04, 05, 06} ; after 07: {08, 10}; 12 can start as soon as 09's command/event types are frozen.

---

## 3. Tech stack

| Concern | Choice | Why |
|---|---|---|
| Runtime | **CPython 3.14.7** (existing venv), GIL build | Stable; `asyncio.TaskGroup`/`asyncio.timeout` for structured concurrency; 3.14 adds `python -m asyncio ps/pstree <pid>` to inspect a hung live process — genuinely useful for a bot. No free-threading: we want single-threaded determinism. |
| Concurrency | **asyncio, one event loop, single-threaded core**; threads only for blocking sqlite writes and log I/O | Workload is I/O-bound with ~15 msgs/s (§24.4). Threads would add races to exactly the state we most need to be correct. |
| HTTP | **httpx 0.28** AsyncClient (installed) | Async, pooling, explicit timeouts; `respx` mocking. We build query strings ourselves (signature exactness, §5.2) and pass `content=` bytes, never `json=`. |
| WebSocket | **websockets 17** (installed) | asyncio-native; `user_agent_header` supported (§20.4); `ping_interval=None` since we use app heartbeats. |
| JSON | stdlib `json` with `parse_float=Decimal` | Correctness first; at ~15 msg/s, orjson's speed is irrelevant and it can't emit Decimal. |
| Models | **frozen `dataclasses(slots=True)`** for domain; **pydantic v2** only for config/settings | Domain objects are created at high rate in the core and must be trivially hashable/comparable; validation happens in decoders. Ignore unknown fields (§24.5 "don't use strict models"). |
| Money | `decimal.Decimal` everywhere in core | §4.1. Indicators may be float in strategy internals. |
| Config | TOML (`tomllib`) + `.env` (`python-dotenv`) | Zero new deps for parsing; env-switch rule §16. |
| Persistence | **SQLite (WAL)** for state/journal; **Parquet** (pyarrow) only for research datasets | Single file, transactional, inspectable; no server on Windows. |
| Logging | stdlib `logging` + `QueueHandler` + JSON formatter + redaction filter | No blocking I/O on the loop; fewer deps. (structlog is fine if the team prefers — not a hill.) |
| Testing | `pytest`, `pytest-asyncio`, `respx`, `hypothesis` (incl. stateful), `import-linter`, golden journal replays | Covers the five risky areas: signing, decoding, book, OMS transitions, determinism. |
| Packaging | `pyproject.toml` per step, `hatchling`, editable installs into the shared `.venv` | See §5. |
| Avoid | `ccxt`, `delta-rest-client`, pandas in the core | They hide Delta-specific features (brackets, DMS, checksum) or lag the API (§17). |

**Windows specifics:**
- Default `ProactorEventLoop` is fine for httpx/websockets. `loop.add_signal_handler` is **not supported** on Windows: install `signal.signal(SIGINT/SIGBREAK)` handlers that `call_soon_threadsafe` a `ShutdownRequested` event; also handle console-close via `SetConsoleCtrlHandler` (pywin32 optional) or accept that hard close relies on the DMS.
- **Windows Time service is stopped** on this PC (§24.3). Startup measures skew from `request-in-time`; refuse to trade if |skew| > 2 s; re-measure every 5 min.
- Laptop sleep/hibernate: a **loop-lag watchdog** (expected tick vs `time.monotonic()`) detects stalls > 2 s ⇒ treat all feeds as stale, mode `HALTED`, full reconcile.
- NAT64 / dynamic IP (§3, §24.3): `ip_not_whitelisted_for_api_key` is fatal and the error contains the seen IP — surface it in the alert verbatim. Recommend a static-IP VPS for unattended runs.

**How live and backtest share code — ports & adapters:**
```
             ┌──────────── pure core (sync, deterministic) ────────────┐
 Events ───▶ │ Engine.handle(ev) → MarketState / AccountState → Strategy │ ───▶ Commands
             │ → Risk → OMS                                              │
             └───────────────────────────────────────────────────────────┘
 Live adapters:  WsConnection+decoders, DeltaRest, CommandExecutor, RealClock, SQLite journal
 Sim adapters:   recorded/historical EventSource, SimExchange, ReplayClock, in-memory journal
```
**Event bus design:** not a pub/sub web of listeners. A **single sequencer**: one consumer task pulls from (a) a FIFO `asyncio.Queue` for must-not-drop events (account, exec results, control, timers) and (b) **conflating slots** for high-rate market data (latest `ob_l1`/mark per symbol; book deltas are applied in the adapter so the core sees consistent book versions). Account/control events are prioritised over market data. Every event is journaled, then `Engine.handle` runs, then commands are handed to the executor, whose results come back as events. Deterministic ordering, natural backpressure, trivially replayable.

---

## 4. Failure modes and how the architecture handles them

| Failure (ref) | Detection | Handling |
|---|---|---|
| **429 / quota** (§13) | 429 + `X-RATE-LIMIT-RESET` | Client-side weight bucket keeps us below 66 w/s (cap 50); lanes reserve budget for cancels/kill switch; on 429 freeze the bucket for reset_ms + jitter; mode → REDUCE_ONLY if sustained. Poll `/v2/rate_limits/quota` (counts *up*, §24.5) in metrics. |
| **Signature mismatch** (§5.3) | `Signature Mismatch` + server `signature_data` | Fatal; log ours vs server prehash side by side (minus secret). Prevention: query built once, body serialised once, both signed and sent as bytes. |
| **Clock skew** (§5.3, §24.3) | Skew estimator; `expired_signature` with `server_time` | Startup gate ±2 s; one retry with fresh ts; repeated ⇒ HALT + alert "fix w32time". |
| **Auth/IP/CDN 403** (§5.4) | FatalConfig | HALT, alert with seen IP, exit non-zero (supervisor will not restart-loop: exit code distinguishes fatal config). |
| **WS disconnect / silent stall** (§11.3, §18.6) | Heartbeat watchdog 15 s; socket close | Mode gate: private feed down ⇒ no new entries (§18.6); reconnect with backoff + ConnectBudget; on resubscribe snapshots *replace* state; REST reconcile before `RUNNING`. |
| **Subscription silently wrong** (§11.5, §24.3) | `subscriptions` reply errors; no data in 10 s | One channel per message; per-symbol first-data alarm; whole-message reject on public endpoint detected via `type:error`. |
| **Book corruption** (§11.6) | seq gap, CRC32 mismatch, `action:error` | Mark symbol book STALE (no decisions using it), unsubscribe/resubscribe, rate-limit resubscriptions. |
| **Missed private events** (§11.7) | `se` / `seq_no` gaps | Trigger reconcile (fills via `/v2/fills`, orders via `/v2/orders`); `se` reset after maintenance is expected, not an anomaly. |
| **Unknown write outcome** (§8.8, §12.1) | Timeout / 5xx on POST/PUT/DELETE | Order → UNKNOWN; ResolveByCid; meanwhile WS may already have told us. No new orders for that intent until resolved; resend only with new cid. |
| **WS before REST** (§24.5) | — | OMS keyed by cid from PENDING_NEW; events for SENT orders accepted. |
| **Partial fills** (§9) | `unfilled_size < size`, fills | Position derived from fills, cross-checked with `po` and REST; cancel of a partial treated as terminal with filled qty preserved; protective stop sized to *actual* position, amended on each fill. |
| **IOC/batch "200 but cancelled"** (§8.7, §24.5) | `state == cancelled` in body | Never infer success from HTTP 200; inspect state and `cancellation_reason` per item, matched by cid. |
| **Orphan stops** (§24.5) | position → 0 with pending reduce-only stops | OMS emits cancel for own stops on flat; reconcile flags any pending stop without a position. |
| **Stale data** (§7.1, §19) | per-symbol freshness, REST tickers cached 5 s | Decisions only on WS data; staleness > threshold ⇒ no new entries on that symbol. |
| **Maintenance / auction** (§15) | `system_status`, `product_updates`, 503 | Mode per product: `disrupted_cancel_only` ⇒ only cancels; `disrupted_post_only` ⇒ no market orders; on `maintenance_finished` full resync + reset seq trackers. |
| **Duplicate orders** | `duplicate_client_order_id`; single-instance lock | cid write-ahead; single writer; file lock prevents two bot processes; DMS id is per instance. |
| **Crash / kill -9** (§14) | Process gone | DMS cancels resting orders after TTL. Restart path: lock → auth → **ack DMS first** (same `heartbeat_id`, so if we are back within TTL nothing is cancelled) → load journal → WS snapshots → REST reconcile → enforce protective-stop invariant → RUNNING. |
| **DMS not actually armed** (§14) | `process_enabled != true` on ack | HALT entries + alert; this is the "HTTP 200 lie". |
| **Unexpected code** (§12.2) | `Rejected(category=UNEXPECTED)` | Halt that product, alert with full body. |
| **Runaway strategy loop** | orders/min counter | Risk cap; breach ⇒ HALTED + kill switch. |

---

## 5. Project folder layout

```
D:\projects\trading_bot\
├─ DELTA_DEMO_BOT_REFERENCE.md   # source of truth (read-only)
├─ CLAUDE.md                     # root rules: layering, Decimal, no secrets, how to run tests, step order
├─ .env / .env.example / .gitignore
├─ config\demo.toml              # symbols, leverage, risk limits, strategy params
├─ pyproject.toml                # workspace-level: pytest config, import-linter contracts, ruff, mypy
├─ exchange_tests\               # keep as-is: the exchange "contract tests"; re-run before each phase
├─ brainstorm\
├─ 01_foundation\
│  ├─ CLAUDE.md                  # purpose, public API, invariants, acceptance criteria, "do not" list
│  ├─ pyproject.toml             # name = "deltabot-foundation"
│  ├─ src\deltabot\foundation\...# NOTE: no src\deltabot\__init__.py (PEP 420 namespace)
│  └─ tests\
├─ 02_domain\        src\deltabot\domain\
├─ 03_journal\       src\deltabot\journal\
├─ 04_rest\          src\deltabot\rest\       + scripts\check_auth.py
├─ 05_ws\            src\deltabot\ws\         + tests\fixtures\ (payloads from results\*.json)
├─ 06_market_data\   src\deltabot\market_data\
├─ 07_account_state\ src\deltabot\account\
├─ 08_risk\          src\deltabot\risk\
├─ 09_oms\           src\deltabot\oms\
├─ 10_strategy_sdk\  src\deltabot\strategy\
├─ 11_engine\        src\deltabot\engine\
├─ 12_sim\           src\deltabot\sim\
├─ 13_ops\           src\deltabot\ops\
└─ 99_orchestration\
   ├─ CLAUDE.md
   ├─ src\deltabot\runtime\      # wiring, lifecycle, supervisor, __main__
   └─ tests\  e2e_sim\  chaos\  demo\ (marker -m demo, opt-in, tiny sizes)
```
**Shared-package import mechanism:** every step is a separate distribution contributing a sub-package to the **`deltabot` namespace package** (PEP 420). Each is installed editable into the one `.venv`: `pip install -e 01_foundation -e 02_domain ...` (a `scripts\dev_install.ps1` does it in order). Code imports `from deltabot.domain import OrderIntent` regardless of folder. Each step's `pyproject.toml` declares its dependencies on earlier steps, and the root `import-linter` contract enforces the layer order, so step N can never import step N+k. Each step's `CLAUDE.md` contains: purpose, frozen public interface, invariants, reference sections it implements, acceptance tests, and "out of scope". A step is "done" only when its tests pass and (for adapters) its demo smoke script passes.

---

## 6. Orchestration: one harmonious runtime

**Process model:** one process, one event loop, `asyncio.TaskGroup` at the top, an external supervisor (Windows Task Scheduler "restart on failure" or NSSM service) for process-level restarts. Exit codes: `0` clean, `2` fatal config (do **not** restart), `1` crash (restart with backoff).

**Tasks:** `sequencer` (engine), `executor`, `ws_public`, `ws_private`, `dms`, `reconciler_timer`, `metrics`, `loop_lag_watchdog`, `journal_writer` (thread). Supervision policy: adapters are **restartable** (they fail → state event → engine gates trading → restart with backoff); the sequencer is **not** — if the core raises, we halt, attempt kill switch per policy, and exit 1 ("let it crash", recover from journal + exchange).

**Startup (§18.5, hardened):**
1. Acquire single-instance file lock; load config; print loud banner `ENV=DEMO`, URLs, key fingerprint.
2. Skew check (uncached call, `request-in-time`) → gate ±2 s.
3. `GET /v2/products` → instruments; verify symbols `live` + `operational`.
4. Signed `GET /v2/wallet/balances` (auth/IP/clock proof). Record `user_id` from any order/preferences (needed by `close_all`, §24.5).
5. **DMS: create-if-missing, then ack immediately** (stable id; `default_ttl` set; assert `process_enabled`). Doing this *before* any reconciliation means a fast restart never lets the DMS fire.
6. Leverage per product explicitly (§10.2); margin mode check (needs `subaccount_user_id`, `same_margin_mode` = OK, §24.5).
7. Private WS: connect → heartbeat → key-auth → subscribe `orders`, `positions`, `v2/user_trades`, `margins` (one per message) → snapshots become the base state; events buffer from here on.
8. REST reconcile: `/v2/orders`, `/v2/positions?product_id=`, recent `/v2/fills`; compare with journal + WS snapshot. Policy for leftovers: **cancel non-protective open orders, keep/adopt stops, adopt positions**; enforce "every position has a stop".
9. Public WS: subscribe market channels; wait for first data per symbol; build books.
10. Candle warm-up (REST, sorted asc, forming candle dropped) → `strategy.warmup`.
11. Health all green ⇒ mode `RUNNING`.

**Reconnect (§18.6):** feed down → event → mode demotion (private down ⇒ REDUCE_ONLY/HALTED; public down ⇒ no new entries on affected symbols) → backoff + budget → re-auth/resubscribe → snapshots replace → REST reconcile → re-promote.

**Shutdown:** `ShutdownRequested` → mode HALTED → stop strategy → cancel all non-protective orders → (policy) keep exchange stops for open positions **or** flatten → DMS `ttl:0` only if we are leaving protective stops we *want* to survive (otherwise leave armed so it cleans up if we hang mid-shutdown) → close sockets → flush journal → release lock. Every step has a timeout; a hung step escalates to the next.

---

## 7. Where I expect the Quant Trader to disagree (and my arguments up front)

1. **"Get to the strategy/backtest faster."** Building 13 parts before a single trade feels slow. *My answer:* demo order books are synthetic and thin (§16), so demo P&L proves nothing about alpha; what demo *can* prove is that the machinery is safe. Offer: the quant runs a **parallel research track** (notebooks, pandas, Parquet of `/v2/history/candles`) that touches no exchange write path, while production plumbing is built. A strategy is promoted only by implementing `Strategy` and passing the event-driven backtest.
2. **Vectorised vs event-driven backtesting.** The trader will want fast pandas backtests. *Answer:* fine for screening; but the **promotion gate** is the event-driven `SimExchange` run through the real `Engine`, with GST-inclusive fees (0.059% taker, §10.3), latency, post-only rejects and partial fills. Research/production parity bugs are where money is lost.
3. **Dead-man switch vs protective stops (§14).** The DMS cancels pending stops too, so a crash leaves positions naked. The trader may want DMS off. *Answer:* keep DMS on (stale resting entries filling while we're dead is the larger, unbounded risk), with three mitigations: ack DMS first on restart (fast restarts never trigger it), TTL 30 s plus supervisor restart well within it, and the "no position without a stop" invariant re-placing stops on recovery; plus an immediate alert on process death. If the strategy is purely directional with few resting orders, I'll accept `impact: "products"` scoping or a longer TTL — as config, not code.
4. **Latency / "Python is too slow."** *Answer:* 230 ms REST median and 100 ms WS lag dominate; we are not market making against HFTs on a testnet. Python with a single-threaded core is the right trade-off for correctness and iteration speed.
5. **Strategy API granularity.** The trader may want the strategy to place/cancel orders imperatively. *Answer:* declarative outputs (`target_positions` or `desired_orders` + `protective`) let the OMS own idempotency, edits vs cancel/replace (§8.4), self-trade avoidance (§9) and orphan cleanup. Imperative order calls inside strategies are how duplicate orders happen. I'll offer the two-level API so precise execution logic is still expressible.
6. **Halting too eagerly.** The trader will say fail-closed gates (stale data, seq gaps, reconcile diffs) cost trades. *Answer:* yes, deliberately; on demo a missed trade costs nothing and an undiagnosed state bug costs everything later on live. Thresholds are config; we will tune them with data from the journal, not opinion.
7. **Startup policy: adopt vs cancel.** Trader may want to adopt open orders across restarts. *Answer:* adopt positions and protective stops; cancel resting entry orders (their signal context is gone). Configurable.
8. **Floats.** *Concession:* indicators may use float/numpy; the Decimal boundary is at `OrderIntent` and accounting.
9. **Account size.** ~$198 virtual USD (§24.5) means ~30 BTCUSD contracts at 10x; I want hard risk limits set conservatively (e.g. max 5 contracts, leverage ≤ 5x) until the OMS has run for days without reconcile diffs.

---

## 8. Summary of parts (ordered)

01 foundation · 02 domain · 03 journal · 04 rest · 05 ws · 06 market_data · 07 account_state · 08 risk · 09 oms · 10 strategy_sdk · 11 engine · 12 sim/backtest · 13 ops (DMS, kill switch, metrics, alerts) · 99 orchestration (runtime, lifecycle, supervision, E2E/chaos/demo tests).
