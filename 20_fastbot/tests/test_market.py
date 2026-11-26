from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import httpx
import pytest

from deltabot.fastbot.dashboard import make_server
from deltabot.fastbot.market import MarketError, MarketFeed, demo_rest_url, validate_base_url

BASE = "https://cdn-ind.testnet.deltaex.org"


class Exchange:
    """A fake Delta demo: records every request, answers from canned payloads."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.status = 200
        self.raw: bytes | None = None
        self.fail: Exception | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if self.fail:
            raise self.fail
        if self.raw is not None:
            return httpx.Response(self.status, content=self.raw)
        path = req.url.path
        if path == "/v2/tickers":
            result: object = [
                {"symbol": "ETHUSD", "close": 1700.5, "mark_price": "1700.4", "open": 1690.0, "high": 1710.0,
                 "low": 5.99e4, "spot_price": "1700.9", "turnover_usd": 123.5, "oi_value_usd": "99",
                 "funding_rate": "0.01", "quotes": {"best_bid": "1700.4", "best_ask": "1700.6"},
                 "tick_size": "0.050000000000000000", "contract_value": "0.01", "product_id": 1699},
                {"symbol": "BTCUSD", "close": 60831.0, "mark_price": "60822.5", "quotes": None},
                {"symbol": "../etc", "close": 1},
            ]
        elif path == "/v2/history/candles":
            result = [
                {"time": 7200, "open": 2, "high": 3, "low": 1, "close": 2.5, "volume": 10},
                {"time": 3600, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": None},
                {"time": 7200, "open": 2, "high": 4, "low": 1, "close": 3, "volume": 11},
                {"time": 10800, "open": "x", "high": 1, "low": 1, "close": 1},
            ]
        elif path.startswith("/v2/l2orderbook/"):
            result = {"buy": [{"price": "100.5", "size": 3}, {"price": "100", "size": 7}],
                      "sell": [{"price": "101", "size": 2}, {"price": "bad", "size": 1}]}
        elif path.startswith("/v2/trades/"):
            result = [{"price": "101", "size": 2, "timestamp": 1_795_730_281_000_000, "buyer_role": "taker"},
                      {"price": "100.5", "size": 5, "timestamp": 1_795_730_219_000, "buyer_role": "maker"}]
        else:
            return httpx.Response(404, json={"success": False})
        return httpx.Response(self.status, json={"success": self.status == 200, "result": result})


@pytest.fixture
def ex() -> Exchange:
    return Exchange()


@pytest.fixture
def clock() -> list[float]:
    return [1000.0]


@pytest.fixture
def feed(ex: Exchange, clock: list[float]) -> MarketFeed:
    f = MarketFeed(BASE, transport=httpx.MockTransport(ex), clock=lambda: clock[0], wall=lambda: 1_795_730_400.0)
    yield f
    f.close()


# ---------------------------------------------------------------------------------------------- URL guard
@pytest.mark.parametrize("url", [
    "https://api.india.delta.exchange", "http://cdn-ind.testnet.deltaex.org", "https://testnet.deltaex.org.evil.com",
    "https://user:pw@cdn-ind.testnet.deltaex.org", "https://evil.com/?x=.testnet.deltaex.org", "ftp://x.testnet.deltaex.org",
])
def test_only_demo_hosts_are_accepted(url: str) -> None:
    with pytest.raises(ValueError):
        validate_base_url(url)


def test_demo_url_comes_from_config_only(tmp_path: Path) -> None:
    cfg = tmp_path / "demo.toml"
    cfg.write_text('rest_url = "https://cdn-ind.testnet.deltaex.org/"\n')
    assert demo_rest_url(cfg) == BASE
    cfg.write_text('rest_url = "https://api.india.delta.exchange"\n')
    with pytest.raises(ValueError):
        demo_rest_url(cfg)


# ---------------------------------------------------------------------------------------------- normalisation
def test_tickers_are_normalised_sorted_and_filtered(feed: MarketFeed, ex: Exchange) -> None:
    t = feed.tickers()["tickers"]
    assert [x["symbol"] for x in t] == ["BTCUSD", "ETHUSD"]  # sorted; "../etc" dropped
    eth = t[1]
    assert eth["last"] == "1700.5" and eth["mark"] == "1700.4" and eth["index"] == "1700.9"
    assert eth["low_24h"] == "59900"  # never exponent notation
    assert eth["tick_size"] == "0.05" and eth["best_bid"] == "1700.4"
    assert t[0]["best_bid"] is None  # quotes missing -> None, not a crash
    assert ex.calls[0].url.params["contract_types"] == "perpetual_futures"
    assert "api-key" not in {k.lower() for k in ex.calls[0].headers}  # public endpoint, no credentials


def test_candles_dedupe_sort_and_series(feed: MarketFeed, ex: Exchange) -> None:
    c = feed.candles("BTCUSD", "1h", "mark")
    assert c["bars"] == [[3600, "1", "2", "0.5", "1.5", "0"], [7200, "2", "4", "1", "3", "11"]]
    q = ex.calls[0].url.params
    assert q["symbol"] == "MARK:BTCUSD" and q["resolution"] == "1h"
    assert int(q["end"]) == 1_795_730_400 and int(q["start"]) == (1_795_730_400 // 3600 - 499) * 3600
    feed.candles("BTCUSD", "5m", "ltp")
    assert ex.calls[1].url.params["symbol"] == "BTCUSD"


@pytest.mark.parametrize(("args", "status"), [
    (("btcusd", "1h"), 400), (("BTC/USD", "1h"), 400), (("BTCUSD", "2h"), 400), (("BTCUSD", "1h", "index"), 400),
])
def test_bad_inputs_never_reach_the_exchange(feed: MarketFeed, ex: Exchange, args: tuple, status: int) -> None:
    with pytest.raises(MarketError) as err:
        feed.candles(*args)
    assert err.value.status == status and ex.calls == []


def test_book_and_trades(feed: MarketFeed) -> None:
    b = feed.book("BTCUSD")
    assert b["bids"] == [["100.5", "3"], ["100", "7"]] and b["asks"] == [["101", "2"]]
    tr = feed.trades("BTCUSD")["trades"]
    assert tr == [[1_795_730_281, "101", "2", "buy"], [1_795_730_219, "100.5", "5", "sell"]]  # µs and ms -> s


# ---------------------------------------------------------------------------------------------- caching + failure
def test_cache_serves_within_ttl_then_refetches(feed: MarketFeed, ex: Exchange, clock: list[float]) -> None:
    feed.tickers()
    feed.tickers()
    assert len(ex.calls) == 1
    clock[0] += 3.5
    feed.tickers()
    assert len(ex.calls) == 2
    feed.book("BTCUSD")
    feed.book("ETHUSD")
    assert len(ex.calls) == 4  # cached per symbol


def test_concurrent_requests_cost_one_upstream_call(feed: MarketFeed, ex: Exchange) -> None:
    threads = [threading.Thread(target=feed.tickers) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ex.calls) == 1


@pytest.mark.parametrize("mode", ["http500", "html", "network"])
def test_upstream_failures_are_502_and_recorded(feed: MarketFeed, ex: Exchange, mode: str) -> None:
    if mode == "http500":
        ex.status = 500
    elif mode == "html":
        ex.raw = b"<html>maintenance</html>"
    else:
        ex.fail = httpx.ConnectError("down")
    with pytest.raises(MarketError) as err:
        feed.tickers()
    assert err.value.status == 502 and feed.status()["last_error"]


def test_failure_is_not_cached(feed: MarketFeed, ex: Exchange) -> None:
    ex.fail = httpx.ConnectError("down")
    with pytest.raises(MarketError):
        feed.tickers()
    ex.fail = None
    assert feed.tickers()["tickers"] and feed.status()["last_error"] is None


# ---------------------------------------------------------------------------------------------- HTTP routes
@pytest.fixture
def server(tmp_path: Path, feed: MarketFeed):  # noqa: ANN201
    srv = make_server(tmp_path, 0, feed)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def get(port: int, path: str, method: str = "GET") -> tuple[int, dict]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    body = r.read()
    return r.status, (json.loads(body) if body and r.getheader("Content-Type", "").startswith("application/json") else {})


def test_market_routes(server: int) -> None:
    status, body = get(server, "/api/v1/market/tickers")
    assert status == 200 and len(body["tickers"]) == 2
    status, body = get(server, "/api/v1/market/candles?symbol=BTCUSD&resolution=15m&series=ltp")
    assert status == 200 and body["resolution"] == "15m"
    assert get(server, "/api/v1/market/book?symbol=ETHUSD")[0] == 200
    assert get(server, "/api/v1/market/trades?symbol=ETHUSD")[0] == 200
    assert get(server, "/api/v1/market/status")[1]["base_url"] == BASE


@pytest.mark.parametrize(("path", "status"), [
    ("/api/v1/market/candles?symbol=..%2Fx&resolution=1h", 400),
    ("/api/v1/market/candles?symbol=BTCUSD&resolution=1y", 400),
    ("/api/v1/market/orders", 404),
    ("/api/v1/market/../snapshot", 404),
])
def test_market_route_validation(server: int, path: str, status: int) -> None:
    assert get(server, path)[0] == status


def test_market_routes_are_get_only(server: int) -> None:
    for m in ("POST", "PUT", "DELETE"):
        assert get(server, "/api/v1/market/tickers", m)[0] == 405


def test_market_off_is_503(tmp_path: Path) -> None:
    srv = make_server(tmp_path, 0, None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert get(srv.server_address[1], "/api/v1/market/tickers")[0] == 503
    finally:
        srv.shutdown()
        srv.server_close()
