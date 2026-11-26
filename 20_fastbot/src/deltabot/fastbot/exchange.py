"""Signed REST client for the Delta Exchange DEMO (fast-track v0).

Sources of truth: DELTA_DEMO_BOT_REFERENCE.md (sections 5, 6, 7, 8, 12, 13 and, above all, the
demo test findings in section 24) and the proven code in ``exchange_tests/common.py``.

Key rules implemented here:

* Signing (section 5.2): ``hex(HMAC_SHA256(secret, METHOD + ts + path + query + body))``. The query
  string and the JSON body are serialised exactly once and the same bytes are signed and sent.
* Every number is ``Decimal`` (JSON is parsed with ``parse_float=Decimal``); contract sizes are ``int``.
* GETs are retried up to 3 times on 429 / 5xx / timeouts / transport errors, honouring
  ``X-RATE-LIMIT-RESET`` (ms) on 429.
* Writes (POST/PUT/DELETE) are NEVER auto-retried. A timeout or 5xx on a write raises
  ``DeltaError(code="unknown_outcome")``; the caller resolves it with :meth:`DeltaRest.find_order_by_cid`.
  The single exception is ``expired_signature`` (HTTP 401): the server provably rejected the request
  before executing it, so it is re-signed once with a clock offset learnt from the error context.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import random
import time
from decimal import Decimal
from typing import Any, Callable
from urllib.parse import quote, urlencode

import httpx

from deltabot.fastbot.types import Candle, Order, Position, Product, Side

log = logging.getLogger(__name__)

RESOLUTION_S: dict[str, int] = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200,
    "4h": 14400, "6h": 21600, "1d": 86400, "1w": 604800,
}
CANDLES_PER_CALL = 2000  # demo allows 4000 (section 24.2 #1); stay well below so a call is never truncated
MAX_GET_RETRIES = 3
HISTORY_PAGES = 4  # pages of /v2/orders/history (50 each) scanned by find_order_by_cid
STOP_TRIGGER = "mark_price"

# Codes that mean "the thing you wanted gone is already gone" (section 12.2, "state already changed").
ALREADY_DONE_CODES = frozenset({"open_order_not_found", "order_already_filled"})


class DeltaError(Exception):
    """Any failed exchange call. ``code`` is the exchange error code (sections 12 and 24.6) or one of
    the client codes: ``unknown_outcome`` (write timed out / 5xx: outcome unknown), ``network``
    (GET failed after retries, or a write that provably never left this machine), ``rate_limited``,
    ``server_error``, ``cdn_forbidden`` (403 HTML), ``not_found`` (404 text), ``bad_response``."""

    def __init__(self, code: str | None, http_status: int = 0, body: object = None, message: str = "") -> None:
        self.code = code
        self.http_status = http_status
        self.body = body
        super().__init__(message or f"{code} (HTTP {http_status}): {str(body)[:300]}")


def _dec(x: Any) -> Decimal | None:
    if x is None or x == "":
        return None
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def _price_str(p: Decimal) -> str:
    """Plain (non-scientific) string for a price sent to the exchange."""
    p = Decimal(p)
    if p <= 0:
        raise ValueError(f"price must be > 0, got {p}")  # section 24.5: "0" is accepted as 0.1 by demo
    s = format(p.normalize(), "f")
    return s


def extract_error_code(body: object) -> str | None:
    """Section 6.1: ``error`` may be an object with ``code`` or a bare string."""
    if not isinstance(body, dict):
        return None
    err = body.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        return str(code) if code is not None else None
    if isinstance(err, str):
        return err
    return None


def _normalise_code(code: str | None) -> str | None:
    if code in ("SignatureExpired", "signature_expired"):
        return "expired_signature"
    return code


def _opposite(side: Side) -> Side:
    return "sell" if side == "buy" else "buy"


def _stop_cid(cid: str) -> str:
    """Derived client id for the protective stop of an entry (<= 32 chars, deterministic)."""
    if len(cid) + 3 <= 32:
        return cid + "-sl"
    return cid[:22] + "-" + hashlib.sha1(cid.encode()).hexdigest()[:6] + "-sl"


def parse_product(r: dict) -> Product:
    return Product(id=int(r["id"]), symbol=str(r["symbol"]), contract_value=_dec(r["contract_value"]),
                   tick_size=_dec(r["tick_size"]))


def parse_order(r: dict) -> Order:
    size = int(r.get("size") or 0)
    unfilled = r.get("unfilled_size")
    return Order(
        id=int(r["id"]),
        client_order_id=r.get("client_order_id"),
        product_id=int(r["product_id"]),
        side=r["side"],
        size=size,
        unfilled_size=int(unfilled) if unfilled is not None else size,
        order_type=str(r.get("order_type") or ""),
        stop_order_type=r.get("stop_order_type"),
        limit_price=_dec(r.get("limit_price")),
        stop_price=_dec(r.get("stop_price")),
        reduce_only=bool(r.get("reduce_only")),
        state=str(r.get("state") or ""),
    )


def parse_position(product_id: int, r: dict | None) -> Position:
    if not r:
        return Position(product_id=product_id, size=0, entry_price=None)
    size = int(r.get("size") or 0)
    entry = _dec(r.get("entry_price")) if size != 0 else None
    return Position(product_id=int(r.get("product_id") or product_id), size=size, entry_price=entry)


def parse_candle(r: dict) -> Candle:
    vol = r.get("volume")
    return Candle(time_s=int(r["time"]), open=_dec(r["open"]), high=_dec(r["high"]), low=_dec(r["low"]),
                  close=_dec(r["close"]), volume=_dec(vol) if vol is not None else Decimal(0))


class DeltaRest:
    def __init__(self, base_url: str, api_key: str, api_secret: str, user_agent: str = "deltabot/0.1",
                 timeout_s: float = 10.0, transport: httpx.BaseTransport | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._key = api_key
        self._secret = api_secret
        self._ua = user_agent or "deltabot/0.1"  # section 5.1: missing UA -> 403 HTML from the CDN
        self._client = httpx.Client(timeout=timeout_s, transport=transport)
        self._ts_offset = 0  # seconds added to local time when signing (learnt from expired_signature)
        self._sleep: Callable[[float], None] = time.sleep
        self._now: Callable[[], float] = time.time

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ low level

    def _sign(self, method: str, ts: str, path: str, query: str, body: str) -> str:
        msg = method + ts + path + query + body
        return hmac.new(self._secret.encode(), msg.encode(), hashlib.sha256).hexdigest()

    def _headers(self, method: str, path: str, query: str, payload: str, auth: bool) -> dict[str, str]:
        h = {"User-Agent": self._ua, "Content-Type": "application/json", "Accept": "application/json"}
        if auth:
            ts = str(int(self._now()) + self._ts_offset)  # fresh timestamp per attempt (section 5.3)
            h.update({"api-key": self._key, "timestamp": ts, "signature": self._sign(method, ts, path, query, payload)})
        return h

    @staticmethod
    def _decode(resp: httpx.Response) -> object:
        try:
            return json.loads(resp.text, parse_float=Decimal)
        except ValueError:
            return resp.text[:500]  # 403 HTML / 404 text (section 24.2 #6-#8)

    def _error_from(self, resp: httpx.Response, body: object) -> DeltaError:
        code = _normalise_code(extract_error_code(body))
        st = resp.status_code
        if code is None:
            if st == 429:
                code = "rate_limited"
            elif st == 403:
                code = "cdn_forbidden"
            elif st == 404:
                code = "not_found"
            elif st >= 500:
                code = "server_error"
            else:
                code = f"http_{st}"
        if code == "bad_schema" and isinstance(body, dict):
            try:
                msgs = [e.get("message") for e in body["error"]["context"]["schema_errors"]]
                log.warning("bad_schema: %s", msgs)
            except (KeyError, TypeError, AttributeError):
                pass
        return DeltaError(code, st, body)

    def _learn_skew(self, body: object) -> None:
        try:
            ctx = body["error"]["context"]  # type: ignore[index]
            self._ts_offset += int(ctx["server_time"]) - int(ctx["request_time"])
            log.warning("expired_signature: clock offset now %+d s", self._ts_offset)
        except (KeyError, TypeError, ValueError):
            pass

    def _backoff(self, attempt: int, resp: httpx.Response | None) -> float:
        if resp is not None and resp.status_code == 429:
            reset = resp.headers.get("X-RATE-LIMIT-RESET") or resp.headers.get("x-rate-limit-reset")
            try:
                return max(0.0, float(reset) / 1000.0) + random.uniform(0, 0.25)
            except (TypeError, ValueError):
                pass
        return 0.5 * (2 ** attempt) + random.uniform(0, 0.1)

    def _request(self, method: str, path: str, params: list[tuple[str, Any]] | dict | None = None,
                 body: dict | None = None, auth: bool = False) -> dict:
        """Send one request; return the decoded envelope (dict with ``result``) or raise DeltaError."""
        method = method.upper()
        items = list(params.items()) if isinstance(params, dict) else list(params or [])
        items = [(k, v) for k, v in items if v is not None]
        query = ("?" + urlencode(items)) if items else ""
        payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
        url = self._base + path + query
        is_get = method == "GET"
        attempt = 0
        resigned = False
        while True:
            headers = self._headers(method, path, query, payload, auth)
            resp: httpx.Response | None = None
            try:
                resp = self._client.request(method, url, content=payload.encode() if payload else None,
                                            headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                # Never connected: nothing reached the exchange, even for a write.
                if is_get and attempt < MAX_GET_RETRIES:
                    self._sleep(self._backoff(attempt, None))
                    attempt += 1
                    continue
                raise DeltaError("network", 0, None, f"{method} {path}: {type(e).__name__}: {e}") from e
            except (httpx.TimeoutException, httpx.TransportError) as e:
                if is_get:
                    if attempt < MAX_GET_RETRIES:
                        self._sleep(self._backoff(attempt, None))
                        attempt += 1
                        continue
                    raise DeltaError("network", 0, None, f"{method} {path}: {type(e).__name__}: {e}") from e
                raise DeltaError("unknown_outcome", 0, None,
                                 f"{method} {path}: {type(e).__name__}; outcome unknown, resolve by client_order_id") from e

            data = self._decode(resp)
            st = resp.status_code
            if st == 200 and isinstance(data, dict) and data.get("success", True) is not False:
                return data
            err = self._error_from(resp, data)
            if err.code == "expired_signature" and auth and not resigned:
                self._learn_skew(data)
                resigned = True
                continue  # rejected before execution, so a re-sign is safe even for writes
            if is_get and (st == 429 or st >= 500) and attempt < MAX_GET_RETRIES:
                self._sleep(self._backoff(attempt, resp))
                attempt += 1
                continue
            if not is_get and st >= 500:
                raise DeltaError("unknown_outcome", st, data,
                                 f"{method} {path}: HTTP {st}; outcome unknown, resolve by client_order_id")
            raise err

    def _get(self, path: str, params=None, auth: bool = False) -> dict:
        return self._request("GET", path, params, None, auth)

    def _write(self, method: str, path: str, body: dict) -> dict:
        return self._request(method, path, None, body, True)

    def _get_paged(self, path: str, params: list[tuple[str, Any]], max_pages: int = 20) -> list[dict]:
        out: list[dict] = []
        after: str | None = None
        for _ in range(max_pages):
            data = self._get(path, params + ([("after", after)] if after else []), auth=True)
            res = data.get("result") or []
            out.extend(res)
            after = (data.get("meta") or {}).get("after")
            if not after:
                break
        return out

    # ------------------------------------------------------------------ public

    def get_product(self, symbol: str) -> Product:
        data = self._get(f"/v2/products/{quote(symbol, safe='')}")
        r = data.get("result")
        if not r:
            raise DeltaError("invalid_contract", 200, data)
        return parse_product(r)

    def get_candles(self, symbol: str, resolution: str, start_s: int, end_s: int) -> list[Candle]:
        """Ascending, de-duplicated candles with ``start_s <= time <= end_s``.

        The API returns newest-first and caps a call (4000 on demo, newest kept; section 24.2), so we
        page backwards from ``end_s`` in chunks of ``CANDLES_PER_CALL`` bars. The newest candle may
        still be forming; callers drop it themselves."""
        if resolution not in RESOLUTION_S:
            raise ValueError(f"unsupported REST resolution {resolution!r}")
        res = RESOLUTION_S[resolution]
        start_s, end_s = int(start_s), int(end_s)
        by_time: dict[int, Candle] = {}
        cur_end = end_s
        for _ in range(500):
            if cur_end < start_s:
                break
            req_start = max(start_s, cur_end - CANDLES_PER_CALL * res)
            data = self._get("/v2/history/candles",
                             [("resolution", resolution), ("symbol", symbol), ("start", req_start), ("end", cur_end)])
            rows = data.get("result") or []
            times = []
            for row in rows:
                c = parse_candle(row)
                times.append(c.time_s)
                if start_s <= c.time_s <= end_s:
                    by_time[c.time_s] = c
            if req_start <= start_s and (not times or min(times) <= req_start + res):
                break
            if times and min(times) > req_start + res:
                nxt = min(times) - 1  # call was truncated (cap) or history starts later: continue below it
            else:
                nxt = req_start - 1
            if nxt >= cur_end:
                break
            cur_end = nxt
        return [by_time[t] for t in sorted(by_time)]

    def get_mark_price(self, symbol: str) -> Decimal:
        """Mark price from REST ticker (may be up to 5 s stale: CDN-cached, section 24.2 #11)."""
        data = self._get(f"/v2/tickers/{quote(symbol, safe='')}")
        r = data.get("result")
        if not r:  # unknown symbol -> 200 with result null (section 24.2 #10)
            raise DeltaError("invalid_contract", 200, data)
        mp = _dec(r.get("mark_price"))
        if mp is None or mp <= 0:
            raise DeltaError("bad_response", 200, data, f"no mark_price for {symbol}")
        return mp

    def server_time_skew_s(self) -> float:
        """Local minus server clock, in seconds (section 24.3): unauthenticated ``GET /v2/orders`` is
        uncached and returns 401 with a ``request-in-time`` header (µs). 0.0 if unavailable."""
        try:
            t0 = self._now()
            resp = self._client.get(self._base + "/v2/orders", headers={"User-Agent": self._ua})
            t1 = self._now()
        except httpx.HTTPError:
            return 0.0
        hdr = resp.headers.get("request-in-time")
        if not hdr:
            return 0.0
        try:
            server_s = float(hdr) / 1e6
        except ValueError:
            return 0.0
        return (t0 + t1) / 2 - server_s

    # ------------------------------------------------------------------ private: reads

    def get_equity_usd(self) -> Decimal:
        """Account equity in USD. Uses ``meta.net_equity`` of ``GET /v2/wallet/balances`` (the
        account-level equity, incl. unrealised PnL); falls back to the USD wallet ``balance``."""
        data = self._get("/v2/wallet/balances", auth=True)
        ne = _dec((data.get("meta") or {}).get("net_equity"))
        if ne is not None:
            return ne
        for w in data.get("result") or []:
            if w.get("asset_symbol") == "USD":
                return _dec(w.get("balance")) or Decimal(0)
        raise DeltaError("bad_response", 200, data, "no USD wallet in balances")

    def get_position(self, product_id: int) -> Position:
        """Real-time position via ``GET /v2/positions?product_id=`` (section 7.3, 24.5)."""
        data = self._get("/v2/positions", [("product_id", product_id)], auth=True)
        return parse_position(product_id, data.get("result"))

    def get_open_orders(self, product_id: int) -> list[Order]:
        """Open and pending orders, so untriggered stops (state ``pending``) are included."""
        rows = self._get_paged("/v2/orders", [("product_ids", product_id), ("states", "open,pending"),
                                              ("page_size", 50)])
        return [parse_order(r) for r in rows if int(r.get("product_id", product_id)) == product_id]

    def find_order_by_cid(self, product_id: int, client_order_id: str) -> Order | None:
        """Resolve an order by client id: open/pending orders first, then the order history
        (closed/cancelled; ``page_size`` 50, the documented live cap)."""
        for o in self.get_open_orders(product_id):
            if o.client_order_id == client_order_id:
                return o
        after: str | None = None
        for _ in range(HISTORY_PAGES):
            params: list[tuple[str, Any]] = [("product_ids", product_id), ("page_size", 50)]
            if after:
                params.append(("after", after))
            data = self._get("/v2/orders/history", params, auth=True)
            for r in data.get("result") or []:
                if r.get("client_order_id") == client_order_id:
                    return parse_order(r)
            after = (data.get("meta") or {}).get("after")
            if not after:
                break
        return None

    # ------------------------------------------------------------------ private: writes (never retried)

    def set_leverage(self, product_id: int, leverage: int) -> None:
        self._write("POST", f"/v2/products/{int(product_id)}/orders/leverage", {"leverage": str(int(leverage))})

    def place_entry(self, product_id: int, side: Side, size: int, limit_price: Decimal,
                    stop_loss_price: Decimal, client_order_id: str) -> Order:
        """IOC limit entry, then an exchange-side reduce-only stop-market (mark trigger) for the filled size.

        Mechanics choice (section 24): an IOC entry *with* an attached bracket (``bracket_*`` fields) was
        never exercised on demo. What section 24.5 does prove is (a) IOC limits work (a miss is HTTP 200
        with ``state: cancelled``), (b) a separately placed reduce-only ``stop_loss_order`` with
        ``stop_trigger_method: mark_price`` works and stays ``pending``, and (c) that stop can be edited
        with ``PUT /v2/orders``. So this method sends the IOC limit (no bracket fields), and if any size
        filled, immediately places the stop via :meth:`place_stop` with client id ``<cid>-sl`` (or a
        hashed variant when too long). The window without a stop is one REST round trip (~0.3 s).

        If placing the stop fails, the error is logged CRITICAL and the entry order is still returned;
        the runner's naked-position rule (every loop) then re-places the stop or closes the position.
        A timeout on the entry itself raises ``DeltaError("unknown_outcome")`` (resolve via
        :meth:`find_order_by_cid`; the stop is then the naked-position rule's job)."""
        if size < 1:
            raise ValueError("size must be >= 1")
        if len(client_order_id) > 32:
            raise ValueError("client_order_id longer than 32 chars")
        limit_price, stop_loss_price = Decimal(limit_price), Decimal(stop_loss_price)
        if side == "buy" and not stop_loss_price < limit_price:
            raise ValueError("long stop must be below the entry price")
        if side == "sell" and not stop_loss_price > limit_price:
            raise ValueError("short stop must be above the entry price")
        body = {"product_id": int(product_id), "size": int(size), "side": side, "order_type": "limit_order",
                "limit_price": _price_str(limit_price), "time_in_force": "ioc",
                "client_order_id": client_order_id}
        entry = parse_order(self._write("POST", "/v2/orders", body)["result"])
        filled = entry.size - entry.unfilled_size
        if filled > 0:
            try:
                self.place_stop(product_id, _opposite(side), filled, stop_loss_price, _stop_cid(client_order_id))
            except (DeltaError, ValueError) as e:
                log.critical("entry %s filled %d but protective stop FAILED: %s", client_order_id, filled, e)
        return entry

    def place_stop(self, product_id: int, side: Side, size: int, stop_price: Decimal,
                   client_order_id: str) -> Order:
        """Reduce-only stop-market, mark-price trigger (recipe in section 8.2, proven in 24.5).
        ``side`` is the side of the stop order itself (sell for a long position)."""
        if size < 1:
            raise ValueError("size must be >= 1")
        if len(client_order_id) > 32:
            raise ValueError("client_order_id longer than 32 chars")
        body = {"product_id": int(product_id), "size": int(size), "side": side, "order_type": "market_order",
                "stop_order_type": "stop_loss_order", "stop_price": _price_str(stop_price),
                "stop_trigger_method": STOP_TRIGGER, "reduce_only": True, "client_order_id": client_order_id}
        return parse_order(self._write("POST", "/v2/orders", body)["result"])

    def edit_stop(self, product_id: int, order_id: int, stop_price: Decimal) -> Order:
        """Move a pending stop with ``PUT /v2/orders {id, product_id, size, stop_price}``.

        Section 24.5: this works both for separately placed stops and for position-bracket legs, whereas
        ``PUT /v2/orders/bracket`` with a leg id fails (``open_order_not_found``). The order keeps its id.
        ``size`` is sent as the current total size, read first with ``GET /v2/orders/{id}``."""
        cur = self._get(f"/v2/orders/{int(order_id)}", auth=True).get("result") or {}
        size = int(cur.get("size") or 0)
        if size < 1:
            raise DeltaError("open_order_not_found", 200, cur, f"order {order_id} has no size")
        body = {"id": int(order_id), "product_id": int(product_id), "size": size,
                "stop_price": _price_str(stop_price)}
        return parse_order(self._write("PUT", "/v2/orders", body)["result"])

    def cancel_order(self, product_id: int, order_id: int) -> None:
        """Cancel one order; ``open_order_not_found`` (already filled/cancelled) counts as success."""
        try:
            self._write("DELETE", "/v2/orders", {"id": int(order_id), "product_id": int(product_id)})
        except DeltaError as e:
            if e.code in ALREADY_DONE_CODES:
                log.info("cancel %s: already gone (%s)", order_id, e.code)
                return
            raise

    def cancel_all(self, product_id: int, *, include_stops: bool = False) -> None:
        """``DELETE /v2/orders/all``. Without ``include_stops`` only plain limit orders go and pending
        stops survive; with it, stops and reduce-only orders go too (section 24.5)."""
        self._write("DELETE", "/v2/orders/all", {"product_id": int(product_id), "cancel_limit_orders": True,
                                                  "cancel_stop_orders": bool(include_stops),
                                                  "cancel_reduce_only_orders": bool(include_stops)})

    def close_position(self, product_id: int, size: int, client_order_id: str) -> Order:
        """Market reduce-only order of the opposite side for ``|size|`` (``size`` is the signed position).
        A reduce-only larger than the position fills only the position (section 24.5). When flat the
        exchange answers ``no_position_for_reduce_only``, raised as DeltaError for the caller to treat
        as done. Separate stops are NOT removed by this; cancel them afterwards (orphan stops, 24.5)."""
        if size == 0:
            raise ValueError("close_position with size 0")
        if len(client_order_id) > 32:
            raise ValueError("client_order_id longer than 32 chars")
        side: Side = "sell" if size > 0 else "buy"
        body = {"product_id": int(product_id), "size": abs(int(size)), "side": side,
                "order_type": "market_order", "reduce_only": True, "client_order_id": client_order_id}
        return parse_order(self._write("POST", "/v2/orders", body)["result"])
