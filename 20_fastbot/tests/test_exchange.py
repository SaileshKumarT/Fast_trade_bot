"""Tests for deltabot.fastbot.exchange. No network: every request goes to an httpx.MockTransport."""

from __future__ import annotations

import hashlib
import hmac
import json
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from deltabot.fastbot.exchange import DeltaError, DeltaRest, _stop_cid

BASE = "https://cdn-ind.testnet.deltaex.org"
KEY, SECRET = "test-key", "test-secret"
NOW = 1795693023


def order_json(**kw) -> dict:
    o = {"id": 1001, "client_order_id": "c1", "product_id": 84, "side": "buy", "size": 2, "unfilled_size": 0,
         "order_type": "limit_order", "stop_order_type": None, "limit_price": "60500.5", "stop_price": None,
         "reduce_only": False, "state": "closed", "time_in_force": "ioc", "created_at": "2026-11-26T12:19:05.863539Z",
         "meta_data": {"source": "api"}}
    o.update(kw)
    return o


def ok(result, meta=None, status=200, headers=None) -> httpx.Response:
    body = {"success": True, "result": result}
    if meta is not None:
        body["meta"] = meta
    return httpx.Response(status, text=json.dumps(body), headers=headers)


def err(code, status=400, context=None) -> httpx.Response:
    e = {"code": code}
    if context is not None:
        e["context"] = context
    return httpx.Response(status, text=json.dumps({"success": False, "error": e}))


class Recorder:
    """Routes (method, path) to a queue of responses / exceptions and records requests."""

    def __init__(self, routes: dict):
        self.routes = {k: (list(v) if isinstance(v, list) else v) for k, v in routes.items()}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, request.url.path)
        r = self.routes[key]
        if callable(r) and not isinstance(r, list):
            r = r(request)
        elif isinstance(r, list):
            r = r.pop(0) if len(r) > 1 else r[0]
        if isinstance(r, Exception):
            raise r
        return r

    def calls(self, method, path):
        return [q for q in self.requests if q.method == method and q.url.path == path]


def make(routes: dict) -> tuple[DeltaRest, Recorder]:
    rec = Recorder(routes)
    c = DeltaRest(BASE, KEY, SECRET, user_agent="ua-test/1", transport=httpx.MockTransport(rec))
    c._sleep = lambda s: None
    c._now = lambda: float(NOW)
    return c, rec


def body_of(req: httpx.Request) -> dict:
    return json.loads(req.content.decode())


# ------------------------------------------------------------------ signing

def expected_sig(method, ts, path, query, body):
    return hmac.new(SECRET.encode(), (method + ts + path + query + body).encode(), hashlib.sha256).hexdigest()


def test_signing_get_headers_and_signature():
    c, rec = make({("GET", "/v2/orders"): ok([], meta={"after": None})})
    c.get_open_orders(84)
    req = rec.requests[0]
    assert req.headers["api-key"] == KEY
    assert req.headers["timestamp"] == str(NOW)
    assert req.headers["User-Agent"] == "ua-test/1"
    query = "?" + req.url.query.decode()
    assert query == "?product_ids=84&states=open%2Cpending&page_size=50"
    assert req.headers["signature"] == expected_sig("GET", str(NOW), "/v2/orders", query, "")


def test_signing_matches_reference_worked_example():
    c, _ = make({})
    # section 5.2 worked prehash: GET1542110948/v2/orders?product_id=1&state=open
    assert c._sign("GET", "1542110948", "/v2/orders", "?product_id=1&state=open", "") == expected_sig(
        "GET", "1542110948", "/v2/orders", "?product_id=1&state=open", "")


def test_signing_post_body_compact_and_identical():
    c, rec = make({("POST", "/v2/orders"): ok(order_json(stop_order_type="stop_loss_order", state="pending",
                                                         order_type="market_order", side="sell", size=1,
                                                         unfilled_size=1, stop_price="59000", reduce_only=True))})
    c.place_stop(84, "sell", 1, Decimal("59000.0"), "s1")
    req = rec.requests[0]
    raw = req.content.decode()
    assert " " not in raw
    assert req.headers["signature"] == expected_sig("POST", str(NOW), "/v2/orders", "", raw)
    b = json.loads(raw)
    assert b == {"product_id": 84, "size": 1, "side": "sell", "order_type": "market_order",
                 "stop_order_type": "stop_loss_order", "stop_price": "59000", "stop_trigger_method": "mark_price",
                 "reduce_only": True, "client_order_id": "s1"}


def test_public_get_unsigned_but_has_user_agent():
    c, rec = make({("GET", "/v2/products/BTCUSD"): ok({"id": 84, "symbol": "BTCUSD", "contract_value": "0.001",
                                                       "tick_size": "0.5"})})
    p = c.get_product("BTCUSD")
    assert p.id == 84 and p.contract_value == Decimal("0.001") and p.tick_size == Decimal("0.5")
    assert "api-key" not in rec.requests[0].headers
    assert rec.requests[0].headers["User-Agent"] == "ua-test/1"


def test_expired_signature_resigns_once_with_offset():
    expired = err("expired_signature", 401, {"request_time": NOW, "server_time": NOW + 30})
    c, rec = make({("POST", "/v2/orders"): [expired, ok(order_json())]})
    c.close_position(84, 2, "cl1")
    reqs = rec.calls("POST", "/v2/orders")
    assert len(reqs) == 2
    assert reqs[1].headers["timestamp"] == str(NOW + 30)


def test_expired_signature_twice_raises():
    expired = err("expired_signature", 401, {"request_time": NOW, "server_time": NOW + 30})
    c, rec = make({("GET", "/v2/wallet/balances"): [expired]})
    with pytest.raises(DeltaError) as ei:
        c.get_equity_usd()
    assert ei.value.code == "expired_signature"
    assert len(rec.requests) == 2


# ------------------------------------------------------------------ candles

def candle(t, px="100.5", vol=None):
    return {"time": t, "open": float(px), "high": float(px) + 1, "low": float(px) - 1, "close": float(px), "volume": vol}


def test_candles_pages_backwards_dedups_and_sorts():
    res = 3600
    end = 10_000 * res
    start = end - 3000 * res  # needs two calls of 2000 bars

    def handler(req: httpx.Request):
        q = dict(parse_qsl(urlsplit(str(req.url)).query))
        s, e = int(q["start"]), int(q["end"])
        assert q["symbol"] == "MARK:BTCUSD" and q["resolution"] == "1h"
        first = (s // res) * res
        if first < s:
            first += res
        times = list(range(first, e + 1, res))
        times.append(end + res)  # one bar outside the window -> must be filtered
        if s > start:
            times.append(s - res)  # overlap with next page -> must be de-duplicated
        return ok([candle(t) for t in reversed(times)])  # newest first, like the API

    c, rec = make({("GET", "/v2/history/candles"): handler})
    out = c.get_candles("MARK:BTCUSD", "1h", start, end)
    assert len(rec.requests) == 2
    ts = [x.time_s for x in out]
    assert ts == sorted(set(ts))
    assert ts[0] == start and ts[-1] == end
    assert len(ts) == 3001
    assert out[0].volume == Decimal(0)  # MARK candles have null volume
    assert isinstance(out[0].close, Decimal) and out[0].close == Decimal("100.5")


def test_candles_truncated_response_continues_below_oldest():
    res = 60
    start, end = 0, 100 * res

    def handler(req):
        q = dict(parse_qsl(urlsplit(str(req.url)).query))
        s, e = int(q["start"]), int(q["end"])
        times = [t for t in range(0, e + 1, res) if t >= s][-40:]  # server keeps only newest 40
        return ok([candle(t) for t in reversed(times)])

    c, rec = make({("GET", "/v2/history/candles"): handler})
    out = c.get_candles("BTCUSD", "1m", start, end)
    assert [x.time_s for x in out] == list(range(0, end + 1, res))
    assert len(rec.requests) == 3


def test_candles_empty_history_stops():
    c, rec = make({("GET", "/v2/history/candles"): ok([])})
    assert c.get_candles("BTCUSD", "1h", 0, 3600 * 100) == []
    assert len(rec.requests) == 1


# ------------------------------------------------------------------ parsing

def test_parse_position_wallet_mark():
    c, _ = make({
        ("GET", "/v2/positions"): ok({"size": -3, "entry_price": "60699.50000000"}),
        ("GET", "/v2/wallet/balances"): ok([{"asset_symbol": "USD", "balance": "197.85"}],
                                           meta={"net_equity": "197.8508111"}),
        ("GET", "/v2/tickers/BTCUSD"): ok({"mark_price": "60712.3", "symbol": "BTCUSD"}),
    })
    p = c.get_position(84)
    assert p.size == -3 and p.entry_price == Decimal("60699.50000000") and p.product_id == 84
    assert c.get_equity_usd() == Decimal("197.8508111")
    assert c.get_mark_price("BTCUSD") == Decimal("60712.3")


def test_flat_position_and_wallet_fallback():
    c, _ = make({
        ("GET", "/v2/positions"): ok({"size": 0, "entry_price": None}),
        ("GET", "/v2/wallet/balances"): ok([{"asset_symbol": "INR", "balance": "5"},
                                            {"asset_symbol": "USD", "balance": "150.25"}]),
    })
    p = c.get_position(84)
    assert p.size == 0 and p.entry_price is None
    assert c.get_equity_usd() == Decimal("150.25")


def test_unknown_ticker_null_result():
    c, _ = make({("GET", "/v2/tickers/NOPEUSD"): ok(None)})
    with pytest.raises(DeltaError) as ei:
        c.get_mark_price("NOPEUSD")
    assert ei.value.code == "invalid_contract"


def test_open_orders_paginates_and_parses_stops():
    page1 = ok([order_json(id=1, state="open", unfilled_size=2)], meta={"after": "CUR1"})
    page2 = ok([order_json(id=2, client_order_id=None, side="sell", size=1, unfilled_size=1, state="pending",
                           order_type="market_order", stop_order_type="stop_loss_order", limit_price=None,
                           stop_price="54617.4", reduce_only=True)], meta={"after": None})
    c, rec = make({("GET", "/v2/orders"): [page1, page2]})
    orders = c.get_open_orders(84)
    assert [o.id for o in orders] == [1, 2]
    assert "after=CUR1" in rec.requests[1].url.query.decode()
    s = orders[1]
    assert s.stop_order_type == "stop_loss_order" and s.stop_price == Decimal("54617.4")
    assert s.limit_price is None and s.reduce_only and s.state == "pending" and s.client_order_id is None


# ------------------------------------------------------------------ errors

@pytest.mark.parametrize("resp,code,status", [
    (err("insufficient_margin", 400, {"available_balance": "1"}), "insufficient_margin", 400),
    (httpx.Response(401, text='{"error":"SignatureExpired","message":"x"}'), "expired_signature", 401),
    (httpx.Response(401, text='{"error":"unauthorized","success":false}'), "unauthorized", 401),
    (httpx.Response(403, text="<html>CloudFront</html>"), "cdn_forbidden", 403),
    (httpx.Response(404, text="Not Found"), "not_found", 404),
    (err("bad_schema", 400, {"schema_errors": [{"message": "side is required", "param": ""}]}), "bad_schema", 400),
    (err("duplicate_client_order_id", 400, {"client_order_id": "x"}), "duplicate_client_order_id", 400),
])
def test_error_mapping_on_write(resp, code, status):
    c, rec = make({("POST", "/v2/orders"): [resp, resp]})
    with pytest.raises(DeltaError) as ei:
        c.place_stop(84, "sell", 1, Decimal("59000"), "s1")
    assert ei.value.code == code and ei.value.http_status == status


def test_cancel_already_gone_is_success():
    c, _ = make({("DELETE", "/v2/orders"): err("open_order_not_found")})
    c.cancel_order(84, 5)  # no raise


def test_cancel_all_flags():
    c, rec = make({("DELETE", "/v2/orders/all"): ok({})})
    c.cancel_all(84)
    c.cancel_all(84, include_stops=True)
    b1, b2 = (body_of(r) for r in rec.requests)
    assert b1 == {"product_id": 84, "cancel_limit_orders": True, "cancel_stop_orders": False,
                  "cancel_reduce_only_orders": False}
    assert b2["cancel_stop_orders"] is True and b2["cancel_reduce_only_orders"] is True
    assert rec.requests[0].headers["signature"] == expected_sig("DELETE", str(NOW), "/v2/orders/all", "",
                                                               rec.requests[0].content.decode())


# ------------------------------------------------------------------ retries

def test_get_retries_on_429_and_5xx_and_timeout():
    sleeps = []
    c, rec = make({("GET", "/v2/positions"): [
        httpx.Response(429, text="", headers={"X-RATE-LIMIT-RESET": "1500"}),
        httpx.Response(502, text="bad gateway"),
        httpx.ReadTimeout("slow"),
        ok({"size": 1, "entry_price": "100"}),
    ]})
    c._sleep = sleeps.append
    assert c.get_position(84).size == 1
    assert len(rec.requests) == 4
    assert 1.5 <= sleeps[0] <= 1.75  # honours the reset header (ms)
    # a fresh timestamp/signature is computed per attempt
    assert all("signature" in r.headers for r in rec.requests)


def test_get_gives_up_after_three_retries():
    c, rec = make({("GET", "/v2/positions"): [httpx.Response(503, text="maint")]})
    with pytest.raises(DeltaError) as ei:
        c.get_position(84)
    assert ei.value.code == "server_error" and ei.value.http_status == 503
    assert len(rec.requests) == 4


def test_post_not_retried_on_5xx():
    c, rec = make({("POST", "/v2/orders"): [httpx.Response(502, text="bad gateway"), ok(order_json())]})
    with pytest.raises(DeltaError) as ei:
        c.close_position(84, 1, "cl1")
    assert ei.value.code == "unknown_outcome" and ei.value.http_status == 502
    assert len(rec.requests) == 1


def test_post_not_retried_on_429():
    c, rec = make({("POST", "/v2/orders"): [httpx.Response(429, text=""), ok(order_json())]})
    with pytest.raises(DeltaError) as ei:
        c.close_position(84, 1, "cl1")
    assert ei.value.code == "rate_limited"
    assert len(rec.requests) == 1


def test_write_timeout_is_unknown_outcome_then_resolved_by_cid():
    hist = ok([order_json(id=7, client_order_id="other"), order_json(id=8, client_order_id="ent-1")],
              meta={"after": None})
    c, rec = make({
        ("POST", "/v2/orders"): [httpx.ReadTimeout("timed out"), ok(order_json())],
        ("GET", "/v2/orders"): ok([order_json(id=6, client_order_id="zzz", state="open")], meta={"after": None}),
        ("GET", "/v2/orders/history"): hist,
    })
    with pytest.raises(DeltaError) as ei:
        c.place_entry(84, "buy", 2, Decimal("60500"), Decimal("59000"), "ent-1")
    assert ei.value.code == "unknown_outcome"
    assert len(rec.calls("POST", "/v2/orders")) == 1  # never re-sent
    found = c.find_order_by_cid(84, "ent-1")
    assert found is not None and found.id == 8
    assert len(rec.calls("GET", "/v2/orders")) == 1 and len(rec.calls("GET", "/v2/orders/history")) == 1


def test_find_order_by_cid_open_first_and_none():
    c, rec = make({
        ("GET", "/v2/orders"): ok([order_json(id=6, client_order_id="abc", state="open")], meta={"after": None}),
        ("GET", "/v2/orders/history"): ok([], meta={"after": None}),
    })
    assert c.find_order_by_cid(84, "abc").id == 6
    assert rec.calls("GET", "/v2/orders/history") == []
    assert c.find_order_by_cid(84, "nope") is None


def test_connect_error_on_write_is_network_not_unknown():
    c, rec = make({("POST", "/v2/orders"): [httpx.ConnectError("refused")]})
    with pytest.raises(DeltaError) as ei:
        c.close_position(84, -1, "cl2")
    assert ei.value.code == "network"
    assert len(rec.requests) == 1


# ------------------------------------------------------------------ order mechanics

def test_place_entry_ioc_then_reduce_only_stop_for_filled_size():
    entry = order_json(id=10, client_order_id="ent-2", size=3, unfilled_size=1, state="cancelled")
    stop = order_json(id=11, client_order_id="ent-2-sl", side="sell", size=2, unfilled_size=2, state="pending",
                      order_type="market_order", stop_order_type="stop_loss_order", stop_price="59000",
                      reduce_only=True, limit_price=None)
    c, rec = make({("POST", "/v2/orders"): [ok(entry), ok(stop)]})
    o = c.place_entry(84, "buy", 3, Decimal("60500.50"), Decimal("59000"), "ent-2")
    assert o.id == 10 and o.size - o.unfilled_size == 2
    b_entry, b_stop = (body_of(r) for r in rec.calls("POST", "/v2/orders"))
    assert b_entry == {"product_id": 84, "size": 3, "side": "buy", "order_type": "limit_order",
                       "limit_price": "60500.5", "time_in_force": "ioc", "client_order_id": "ent-2"}
    assert b_stop["side"] == "sell" and b_stop["size"] == 2 and b_stop["reduce_only"] is True
    assert b_stop["stop_trigger_method"] == "mark_price" and b_stop["client_order_id"] == "ent-2-sl"


def test_place_entry_ioc_miss_places_no_stop():
    entry = order_json(id=12, size=1, unfilled_size=1, state="cancelled",
                       cancellation_reason="order_size_not_available_in_orderbook")
    c, rec = make({("POST", "/v2/orders"): [ok(entry)]})
    o = c.place_entry(84, "sell", 1, Decimal("60000"), Decimal("61000"), "ent-3")
    assert o.state == "cancelled"
    assert len(rec.requests) == 1


def test_place_entry_stop_failure_returns_entry(caplog):
    entry = order_json(id=13, size=1, unfilled_size=0)
    c, rec = make({("POST", "/v2/orders"): [ok(entry), err("immediate_execution_stop_order")]})
    o = c.place_entry(84, "buy", 1, Decimal("60000"), Decimal("59000"), "ent-4")
    assert o.id == 13
    assert any(r.levelname == "CRITICAL" for r in caplog.records)


def test_place_entry_validates_inputs():
    c, rec = make({})
    with pytest.raises(ValueError):
        c.place_entry(84, "buy", 1, Decimal("60000"), Decimal("61000"), "x")
    with pytest.raises(ValueError):
        c.place_entry(84, "buy", 1, Decimal("0"), Decimal("-1"), "x")
    with pytest.raises(ValueError):
        c.place_entry(84, "buy", 1, Decimal("60000"), Decimal("59000"), "x" * 33)
    assert rec.requests == []


def test_edit_stop_uses_put_orders_with_current_size():
    cur = order_json(id=20, size=2, unfilled_size=2, state="pending", stop_order_type="stop_loss_order",
                     stop_price="59000", order_type="market_order", limit_price=None, reduce_only=True)
    edited = dict(cur, stop_price="59500")
    c, rec = make({("GET", "/v2/orders/20"): ok(cur), ("PUT", "/v2/orders"): ok(edited)})
    o = c.edit_stop(84, 20, Decimal("59500.0"))
    assert o.stop_price == Decimal("59500")
    assert body_of(rec.calls("PUT", "/v2/orders")[0]) == {"id": 20, "product_id": 84, "size": 2,
                                                           "stop_price": "59500"}


def test_close_position_side_and_size():
    c, rec = make({("POST", "/v2/orders"): ok(order_json())})
    c.close_position(84, -3, "cl3")
    b = body_of(rec.requests[0])
    assert b == {"product_id": 84, "size": 3, "side": "buy", "order_type": "market_order", "reduce_only": True,
                 "client_order_id": "cl3"}
    assert "limit_price" not in b


def test_set_leverage_body():
    c, rec = make({("POST", "/v2/products/84/orders/leverage"): ok({"leverage": "10"})})
    c.set_leverage(84, 10)
    assert body_of(rec.requests[0]) == {"leverage": "10"}


def test_server_time_skew_from_request_in_time_header():
    c, _ = make({("GET", "/v2/orders"): httpx.Response(401, text='{"error":"unauthorized"}',
                                                       headers={"request-in-time": str((NOW - 2) * 1_000_000)})})
    assert c.server_time_skew_s() == pytest.approx(2.0)


def test_server_time_skew_missing_header_is_zero():
    c, _ = make({("GET", "/v2/orders"): httpx.Response(401, text="{}")})
    assert c.server_time_skew_s() == 0.0


def test_stop_cid_length():
    assert _stop_cid("abc") == "abc-sl"
    long = "x" * 32
    s = _stop_cid(long)
    assert len(s) <= 32 and s != _stop_cid("x" * 31 + "y")
