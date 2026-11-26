"""Public market data from the Delta Exchange DEMO for the read-only dashboard.

The dashboard process proxies a handful of **public, unauthenticated GET** endpoints so the browser can show the
real demo market (tickers, candles, L2 book, recent trades) next to the bot's own state:

* no API key, no signing and no ``.env``. Nothing here can place, cancel or change anything;
* only ``https://*.testnet.deltaex.org`` is accepted, so a typo can never point the terminal at production;
* every response is cached per key with a short TTL and fetched single-flight, so many browser tabs cost the
  exchange one request per TTL;
* inputs are whitelisted (symbol regex, resolution and series sets). Prices leave as decimal strings.

Endpoints (DELTA_DEMO_BOT_REFERENCE.md): ``/v2/tickers``, ``/v2/history/candles``, ``/v2/l2orderbook/{symbol}``,
``/v2/trades/{symbol}``.
"""

from __future__ import annotations

import json
import re
import threading
import time
import tomllib
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

__all__ = ["MarketError", "MarketFeed", "RESOLUTIONS", "demo_rest_url", "validate_base_url"]

SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")
RESOLUTIONS: dict[str, int] = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
SERIES = ("ltp", "mark")
MAX_BARS = 500
TTL_S = {"tickers": 3.0, "book": 2.0, "trades": 3.0, "candles_fast": 10.0, "candles": 30.0}
ALLOWED_HOST_SUFFIX = ".testnet.deltaex.org"


class MarketError(Exception):
    """Upstream unavailable or answered with something unusable. ``status`` is what the proxy returns."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def validate_base_url(url: str) -> str:
    """Demo only: https and a ``*.testnet.deltaex.org`` host, or it refuses (same rule as foundation's guard)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host.endswith(ALLOWED_HOST_SUFFIX) or parts.username or parts.password:
        raise ValueError(f"market data must come from https://*{ALLOWED_HOST_SUFFIX}, got {url!r}")
    return f"https://{host}"


def demo_rest_url(config_path: Path) -> str:
    """``rest_url`` from the demo TOML. Reads only that file (never ``.env``)."""
    with config_path.open("rb") as f:
        return validate_base_url(str(tomllib.load(f)["rest_url"]))


def _s(v: Any) -> str | None:
    """Exchange numbers (floats or strings) -> exact decimal strings; garbage -> None."""
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v))
    except ArithmeticError:
        return None
    if not d.is_finite():
        return None
    t = format(d, "f")  # never exponent notation
    return t.rstrip("0").rstrip(".") if "." in t else t


class MarketFeed:
    def __init__(self, base_url: str, *, transport: httpx.BaseTransport | None = None,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 timeout_s: float = 6.0) -> None:
        self.base = validate_base_url(base_url)
        self._client = httpx.Client(timeout=timeout_s, transport=transport,
                                    headers={"User-Agent": "deltabot-dashboard/0.2", "Accept": "application/json"})
        self._clock = clock
        self._wall = wall
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self.last_ok: float | None = None
        self.last_error: str | None = None
        self.last_latency_ms: float | None = None

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ plumbing
    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        started = time.perf_counter()
        try:
            resp = self._client.get(self.base + path, params=params)
        except httpx.HTTPError as exc:
            self.last_error = type(exc).__name__
            raise MarketError(f"exchange unreachable ({type(exc).__name__})") from exc
        self.last_latency_ms = (time.perf_counter() - started) * 1000
        try:
            body = json.loads(resp.text, parse_float=Decimal)
        except ValueError as exc:
            self.last_error = f"HTTP {resp.status_code} non-JSON"
            raise MarketError(f"exchange answered HTTP {resp.status_code} with non-JSON") from exc
        if resp.status_code != 200 or not isinstance(body, dict) or body.get("success") is False:
            self.last_error = f"HTTP {resp.status_code}"
            raise MarketError(f"exchange answered HTTP {resp.status_code}")
        self.last_ok = self._wall()
        self.last_error = None
        return body.get("result")

    def _cached(self, key: str, ttl: float, fetch: Callable[[], Any]) -> Any:
        """TTL cache with one in-flight fetch per key; a failed refresh serves nothing stale (fail visible)."""
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            hit = self._cache.get(key)
            if hit is not None and self._clock() - hit[0] < ttl:
                return hit[1]
            value = fetch()
            self._cache[key] = (self._clock(), value)
            return value

    @staticmethod
    def _symbol(symbol: str) -> str:
        if not SYMBOL_RE.match(symbol or ""):
            raise MarketError("bad symbol", 400)
        return symbol

    # ------------------------------------------------------------------ endpoints
    def status(self) -> dict[str, Any]:
        return {"base_url": self.base, "last_ok": self.last_ok, "last_error": self.last_error,
                "latency_ms": None if self.last_latency_ms is None else round(self.last_latency_ms, 1)}

    def tickers(self) -> dict[str, Any]:
        def fetch() -> dict[str, Any]:
            rows = self._get("/v2/tickers", {"contract_types": "perpetual_futures"})
            if not isinstance(rows, list):
                raise MarketError("unexpected tickers payload")
            out = []
            for r in rows:
                if not isinstance(r, dict) or not SYMBOL_RE.match(str(r.get("symbol", ""))):
                    continue
                q = r.get("quotes") if isinstance(r.get("quotes"), dict) else {}
                out.append({
                    "symbol": r["symbol"], "product_id": r.get("product_id"),
                    "description": str(r.get("description") or "")[:80],
                    "underlying": str(r.get("underlying_asset_symbol") or "")[:12],
                    "last": _s(r.get("close")), "mark": _s(r.get("mark_price")), "index": _s(r.get("spot_price")),
                    "open_24h": _s(r.get("open")), "high_24h": _s(r.get("high")), "low_24h": _s(r.get("low")),
                    "mark_change_24h_pct": _s(r.get("mark_change_24h")),
                    "ltp_change_24h_pct": _s(r.get("ltp_change_24h")),
                    "volume_24h": _s(r.get("volume")), "turnover_usd_24h": _s(r.get("turnover_usd")),
                    "oi_usd": _s(r.get("oi_value_usd")), "oi_contracts": _s(r.get("oi_contracts")),
                    "funding_rate_pct": _s(r.get("funding_rate")),
                    "best_bid": _s(q.get("best_bid")), "best_ask": _s(q.get("best_ask")),
                    "tick_size": _s(r.get("tick_size")), "contract_value": _s(r.get("contract_value")),
                    "status": str(r.get("product_trading_status") or "")[:24],
                })
            out.sort(key=lambda t: t["symbol"])
            return {"ts": self._wall(), "tickers": out}
        return self._cached("tickers", TTL_S["tickers"], fetch)

    def candles(self, symbol: str, resolution: str, series: str = "ltp") -> dict[str, Any]:
        sym = self._symbol(symbol)
        if resolution not in RESOLUTIONS:
            raise MarketError("bad resolution", 400)
        if series not in SERIES:
            raise MarketError("bad series", 400)
        res_s = RESOLUTIONS[resolution]

        def fetch() -> dict[str, Any]:
            now = int(self._wall())
            start = (now // res_s - MAX_BARS + 1) * res_s
            rows = self._get("/v2/history/candles", {
                "resolution": resolution, "symbol": f"MARK:{sym}" if series == "mark" else sym,
                "start": start, "end": now})
            if not isinstance(rows, list):
                raise MarketError("unexpected candles payload")
            bars: dict[int, list[Any]] = {}
            for r in rows:
                if not isinstance(r, dict) or not isinstance(r.get("time"), int):
                    continue
                o, h, lo, c = (_s(r.get(k)) for k in ("open", "high", "low", "close"))
                if None in (o, h, lo, c):
                    continue
                bars[r["time"]] = [r["time"], o, h, lo, c, _s(r.get("volume")) or "0"]
            # The newest bar is still forming: the UI draws it live and marks it as such.
            return {"symbol": sym, "resolution": resolution, "series": series, "ts": now,
                    "bars": [bars[t] for t in sorted(bars)][-MAX_BARS:]}
        ttl = TTL_S["candles_fast"] if res_s <= 900 else TTL_S["candles"]
        return self._cached(f"candles:{sym}:{resolution}:{series}", ttl, fetch)

    def book(self, symbol: str, depth: int = 20) -> dict[str, Any]:
        sym = self._symbol(symbol)

        def fetch() -> dict[str, Any]:
            r = self._get(f"/v2/l2orderbook/{sym}", {"depth": depth})
            if not isinstance(r, dict):
                raise MarketError("unexpected book payload")

            def side(rows: Any) -> list[list[str]]:
                out = []
                for lv in rows if isinstance(rows, list) else []:
                    p, s = _s(lv.get("price")), _s(lv.get("size"))
                    if p is not None and s is not None:
                        out.append([p, s])
                return out[:depth]
            return {"symbol": sym, "ts": self._wall(), "bids": side(r.get("buy")), "asks": side(r.get("sell"))}
        return self._cached(f"book:{sym}", TTL_S["book"], fetch)

    def trades(self, symbol: str) -> dict[str, Any]:
        sym = self._symbol(symbol)

        def fetch() -> dict[str, Any]:
            rows = self._get(f"/v2/trades/{sym}")
            if isinstance(rows, dict):  # some deployments wrap the list
                rows = rows.get("trades")
            if not isinstance(rows, list):
                raise MarketError("unexpected trades payload")
            out = []
            for t in rows[:60]:
                p, s, ts = _s(t.get("price")), _s(t.get("size")), t.get("timestamp")
                if p is None or s is None or not isinstance(ts, int):
                    continue
                side = "buy" if t.get("buyer_role") == "taker" else "sell"  # the taker is the aggressor
                sec = ts // 1_000_000 if ts > 10**14 else ts // 1000 if ts > 10**11 else ts  # µs, ms or s
                out.append([sec, p, s, side])
            return {"symbol": sym, "ts": self._wall(), "trades": out}
        return self._cached(f"trades:{sym}", TTL_S["trades"], fetch)
