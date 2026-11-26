# Step 20: fastbot (fast-track v0)

**Why this exists.** The user must submit a *working bot that trades on the Delta demo exchange* by 06:00 IST on 2026-11-27. The full plan (steps 02–18 and 99) takes weeks, so this step builds a deliberately smaller bot that is safe and actually works. It reuses `deltabot.foundation` (step 01) and the frozen `00_research/S1_SPEC.md`. Everything skipped is listed in `/TODO_LATER.md`.

**Non-negotiable safety rules, kept even in v0:**
- Every position has an exchange-side reduce-only stop.
- Only order writes are skipped in `dry` mode; everything else runs.
- No auto-retry of order writes.
- Unique `client_order_id`s.
- A daily loss stop.
- A kill CLI that works without the bot running.
- Nothing reads `.env` except `deltabot.foundation.config.load_settings` at runtime. Builders must never open `.env`.
- Tests never touch the network: use `respx`.

## Package layout (`20_fastbot/src/deltabot/fastbot/`)

| File | Owner (builder agent) | Purpose |
|---|---|---|
| `types.py` | orchestrator (frozen; do not edit) | `Candle`, `Product`, `Position`, `Order`, `Signal`, `Side` |
| `exchange.py` | **A** | Signed REST client for Delta demo |
| `strategy.py`, `indicators.py` | **B** | S1 per `S1_SPEC.md`, plus the exerciser strategy |
| `risk.py` | **B** | Sizer and daily guard / kill state |
| `journal.py`, `runner.py`, `cli.py`, `__main__.py`, `dashboard.py` | **C** | Runtime loop, persistence, CLI, read-only dashboard |
| `tests/test_<module>.py` | each owner for its own modules | pytest, no network |

All prices and sizes are `Decimal` (contracts are `int`). Parse JSON with `json.loads(text, parse_float=Decimal)`.

## Interfaces (binding; code against these exactly)

### A: `exchange.py`

```python
class DeltaError(Exception):
    code: str | None; http_status: int; body: object

class DeltaRest:
    def __init__(self, base_url: str, api_key: str, api_secret: str, user_agent: str = "deltabot/0.1",
                 timeout_s: float = 10.0, transport: httpx.BaseTransport | None = None) -> None: ...
    def close(self) -> None: ...
    # public
    def get_product(self, symbol: str) -> Product: ...
    def get_candles(self, symbol: str, resolution: str, start_s: int, end_s: int) -> list[Candle]: ...  # ascending, de-duplicated, pages as needed; symbol may be "MARK:BTCUSD"
    def get_mark_price(self, symbol: str) -> Decimal: ...
    def server_time_skew_s(self) -> float: ...  # local minus server, if the API exposes server time; else 0.0
    # private (signed per reference §5)
    def get_equity_usd(self) -> Decimal: ...  # USD (or settling asset) wallet balance incl. unrealised, per §7 wallet
    def get_position(self, product_id: int) -> Position: ...
    def get_open_orders(self, product_id: int) -> list[Order]: ...  # includes untriggered stop orders
    def set_leverage(self, product_id: int, leverage: int) -> None: ...
    def place_entry(self, product_id: int, side: Side, size: int, limit_price: Decimal,
                    stop_loss_price: Decimal, client_order_id: str) -> Order: ...
        # IOC limit at limit_price WITH an attached bracket stop-loss (mark-price trigger) per §8 / §24.
        # If the demo rejects IOC+bracket, fall back per the reference's documented behaviour, and say how in the docstring.
    def place_stop(self, product_id: int, side: Side, size: int, stop_price: Decimal,
                   client_order_id: str) -> Order: ...  # reduce-only stop-market, mark-price trigger
    def edit_stop(self, product_id: int, order_id: int, stop_price: Decimal) -> Order: ...
        # or edit the bracket stop of a position: choose the method the reference says works on demo
    def cancel_order(self, product_id: int, order_id: int) -> None: ...
    def cancel_all(self, product_id: int, *, include_stops: bool = False) -> None: ...
    def close_position(self, product_id: int, size: int, client_order_id: str) -> Order: ...
        # market reduce_only order of opposite side for |size|
    def find_order_by_cid(self, product_id: int, client_order_id: str) -> Order | None: ...
```

- **GETs:** retry up to 3× on 429/5xx/timeouts, with backoff that honours rate-limit reset headers (§13).
- **Writes (POST/PUT/DELETE):** **never auto-retried**. On a timeout, raise `DeltaError(code="unknown_outcome")`; the caller resolves the outcome with `find_order_by_cid`.
- **Errors:** map exchange error codes (§12, §24.6) into `DeltaError.code`.
- **Signing:** handle clock skew and signature-expiry quirks (§5, §24).

### B: `indicators.py`, `strategy.py`, `risk.py`

```python
# strategy.py
@dataclass(frozen=True) class S1Params: n: int = 48; k_trail: Decimal = Decimal("3.0"); stop_atr: Decimal = Decimal("2.5"); cap_atr: Decimal = Decimal("0.25"); atr_n: int = 14; ema_n: int = 50; pct_window: int = 1440; max_hold_h: int = 240
def s1_entry(bars_1h: list[Candle], bars_4h: list[Candle], tick: Decimal, p: S1Params) -> Signal | None
def s1_trail_stop(side: Side, bars_since_entry_1h: list[Candle], bars_1h: list[Candle], current_stop: Decimal, tick: Decimal, p: S1Params) -> Decimal   # only ever tightens
def s1_exit(side: Side, bars_1h: list[Candle], bars_4h: list[Candle], entry_time_s: int, now_s: int, tick: Decimal, p: S1Params) -> str | None  # reason or None (R22-R24)
def bars_needed(p: S1Params) -> tuple[int, int]  # (1h bars, 4h bars) to fetch for warm-up
# exerciser: proves the order path on demo; it is NOT a profit strategy
@dataclass(frozen=True) class ExerciserParams: stop_pct: Decimal = Decimal("0.01"); hold_minutes: int = 15
def exerciser_entry(mark: Decimal, last_side: Side | None, tick: Decimal, p: ExerciserParams) -> Signal   # alternates buy/sell; cap = mark ± 0.2%, stop = mark ∓ stop_pct
```

```python
# risk.py
def size_contracts(equity_usd: Decimal, entry: Decimal, stop: Decimal, contract_value: Decimal,
                   risk_frac: Decimal, max_contracts: int) -> int   # floor; 0 means skip; never rounds up
class KillState(StrEnum): NORMAL; DAY_STOP; LOCKED
class DailyGuard:
    def __init__(self, state_path: Path, daily_stop: Decimal, flatten_at: Decimal, drawdown_lock: Decimal) -> None
    def update(self, equity_usd: Decimal, now_s: int) -> KillState   # rolls the day at 00:00 UTC; persists JSON; LOCKED survives restarts
    def record_deposit(self, amount_usd: Decimal) -> None             # reloads are not PnL
    def must_flatten(self) -> bool
    def can_enter(self) -> bool
    def unlock(self, reason: str) -> None
    @property state -> KillState
```

S1 must follow `00_research/S1_SPEC.md` exactly: rules R10–R24 and R31. The input series is MARK candles (R02). The vol-gate percentile window may fall back to the bars available. Skip the funding guard and cost hurdle in v0, but put a TODO comment at each.

### C: runtime

```
python -m deltabot.fastbot run [--mode dry|live] [--strategy s1|exerciser] [--symbols BTCUSD,ETHUSD] [--config config/demo.toml]
python -m deltabot.fastbot status            # prints position, orders, equity, kill state from REST + journal
python -m deltabot.fastbot kill [--flatten] [--unlock --reason TEXT] [--record-deposit USD]
python -m deltabot.fastbot test-trade --symbol SOLUSD --yes    # 1-contract entry with stop, waits 60 s, closes; prints every step
python -m deltabot.fastbot dashboard [--port 8765]             # read-only page, 127.0.0.1 only
```

**Defaults:**
- `--mode dry` is the default. `live` requires an explicit flag.
- Defaults are `--strategy s1` and the symbols from config. The exerciser defaults to `exerciser_symbol` from config.

**Loop (`runner.py`), every 15 s per symbol:**
1. **Reconcile.** Fetch the mark, position and open orders from REST.
2. **Naked-position rule.** If a position has no reduce-only stop, place one at the strategy's stop (or entry ∓ 2.5 ATR / 1% for exerciser). If that fails twice or 15 s pass, close the position. Log CRITICAL.
3. **Kill guard.** `DailyGuard.update(equity)`. If `must_flatten`: cancel orders, close positions, stop entries.
4. **On a new closed 1h bar** (wait until close + 30 s; take the closed bar from REST MARK candles):
   - if in a position: compute the trail and `edit_stop` only if it tightens; check `s1_exit`, and close if it fires;
   - if flat and `can_enter`: compute `s1_entry`. If there's a signal, size it; if size ≥ 1, `place_entry` with a fresh cid.
5. **Exerciser.** When flat, enter every `hold_minutes`. When in a position for ≥ `hold_minutes`, close it.
6. **Health and dashboard data.** Write `var/health.json` (atomic `os.replace`) and journal equity points.

**Other runtime rules:**
- **Startup:** load settings, check auth with `get_equity_usd`, then `set_leverage` from config. Adopt existing positions; if one has no stop, the naked-position rule applies. Cancel stale non-stop open orders.
- **Shutdown** (Ctrl+C): stop entries and leave positions **and their stops** in place, then log.
- **`journal.py`:** SQLite `var/fastbot.db`, WAL. Tables: `events(ts, level, kind, json)`, `orders(cid, ts, symbol, side, size, kind, limit_price, stop_price, exchange_id, state, json)`, `trades(id, symbol, side, size, entry_ts, entry_price, exit_ts, exit_price, pnl_usd, reason)`, `equity(ts, equity_usd)`. Every cid is written to `orders` **before** the request is sent.
- **`dashboard.py`:**
  - stdlib `ThreadingHTTPServer`, bound to 127.0.0.1, GET/HEAD only;
  - read-only SQLite (`mode=ro`) plus `health.json`;
  - HTML rendered on the server with a 5 s meta refresh, everything HTML-escaped, and an inline SVG equity line;
  - sections: status/kill state, positions with stops, recent orders, trades, equity, last events;
  - it shows the kill command as text and never runs it;
  - it rejects foreign `Host` headers with 421.
  - **v2 (trading terminal):** `/` serves a React + TypeScript UI built from `20_fastbot/web` into `fastbot/static/` (committed, so no Node is needed at runtime). It reads `GET /api/v1/snapshot` (JSON with `<`, `>` and `&` escaped, ETag/304) and `/assets/*` (name-whitelisted, immutable). The original server-rendered page lives on at `/lite`. CSP: same-origin scripts and fetches only.
  - `dashboard --demo` serves a seeded simulation from a temporary directory, labelled SIMULATED, with no exchange and no keys.
  - **Live market data (decision, user request 2026-11-27):** by default the dashboard also proxies **public, unauthenticated GET** endpoints of the Delta demo (`/v2/tickers`, `/v2/history/candles`, `/v2/l2orderbook/{sym}`, `/v2/trades/{sym}`) through `market.py` at `/api/v1/market/*`. The base URL comes from `config/demo.toml` (`rest_url`, never `.env`) and must be `https://*.testnet.deltaex.org`. Responses are cached 2–30 s with single-flight fetches, and inputs are whitelisted. No keys or signing are involved, so the dashboard still cannot trade. `--offline` turns it off. The bot's own state still comes only from `var/`. The step-18 rule that "the dashboard imports no httpx" applies to `deltabot.dashboard`, not to this fast-track page.
  - The runner writes the last 500 closed 1h MARK bars to `var/chart/<SYM>_1h.json` for the chart (`RunnerConfig.chart_dir`). S1 reuses the bars it already fetched; the exerciser fetches at most once per bar. A failure is logged and never affects trading. `health.json` also carries `contract_value`, `tick_size`, `poll_s` and the `risk` limits.
- **Logs:** use `deltabot.foundation.logging_setup` (redacting) and write `var/logs/fastbot.log`.

## Running tests

```
D:\projects\trading_bot\.venv\Scripts\python.exe -m pytest 20_fastbot/tests -q
```

The deps are already installed in the main `.venv`, and so are `deltabot.foundation` and `deltabot.fastbot` (editable).

## Git while building (three builders share this checkout)

- Commit only your own files: `git add <your paths>`, then `git commit -m "fastbot: <unit> [checkpoint]" -- <your paths>`.
- If `index.lock` exists, wait 5 s and retry.
- Commit after every unit of work. Never commit `.env`, `var/` or `data/`.
