import json

import httpx
import pytest
import respx

from deltabot.research.download import (
    MAX_PER_CALL,
    CandleClient,
    download_candles,
    read_series,
)

BASE = "https://candles.example.test"
H = 3600
T0 = 1_700_000_000 - 1_700_000_000 % H


class FakeServer:
    """Mimics §7.1/§24.2: newest-first, newest 4000 of the range, last bar forming, seconds only."""

    def __init__(self, n_bars, now_s, symbol_ok=lambda s: True, fail_first=0):
        self.bars = [T0 + i * H for i in range(n_bars)]
        self.now = now_s
        self.calls = []
        self.symbol_ok = symbol_ok
        self.fail_first = fail_first

    def __call__(self, request):
        q = dict(request.url.params)
        self.calls.append({"q": q, "headers": dict(request.headers)})
        if self.fail_first > 0:
            self.fail_first -= 1
            raise httpx.ConnectError("reset", request=request)
        start, end = int(q["start"]), int(q["end"])
        assert start < 1e10 and end < 1e10
        lo = max(start, end - MAX_PER_CALL * H)  # observed: time window of 4000 bars ending at `end`
        sel = [t for t in self.bars if lo <= t <= end and t <= self.now][::-1]
        res = []
        for t in sel:
            px = 100 + (t - T0) / H
            vol = None if q["symbol"].startswith(("MARK:", "FUNDING:", ".DE")) else 5.0
            res.append({"time": t, "open": px, "high": px + 1, "low": px - 1, "close": px + 0.5, "volume": vol})
        return httpx.Response(200, text=json.dumps({"success": True, "result": res}))


def _client(**kw):
    return CandleClient(BASE, "ua-test/1", max_weight_per_s=1000, sleep=lambda s: None, clock=lambda: 0.0, **kw)


@pytest.mark.unit
@pytest.mark.ref("§24.2:1")
@respx.mock
def test_pages_backwards_by_end_in_4000_row_windows(tmp_path):
    n = 9500
    srv = FakeServer(n, now_s=T0 + n * H)  # every bar complete
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    m = download_candles(BASE, "BTCUSD", "1h", T0, T0 + n * H, tmp_path / "x.parquet", client=_client(),
                         now_s=T0 + n * H + 1)
    assert m.rows == n
    ends = [int(c["q"]["end"]) for c in srv.calls]
    assert ends[0] == T0 + n * H
    assert ends == sorted(ends, reverse=True) and len(ends) == 3  # windows of 4000 bars, one-bar overlaps
    assert all(int(c["q"]["start"]) == T0 for c in srv.calls)


@pytest.mark.unit
@pytest.mark.ref("§24.2:3")
@respx.mock
def test_sorts_ascending_and_drops_forming_bar(tmp_path):
    n = 50
    now = T0 + (n - 1) * H + 600  # the last bar opened 10 min ago -> forming
    srv = FakeServer(n, now_s=now)
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    download_candles(BASE, "BTCUSD", "1h", T0, int(now), tmp_path / "x.parquet", client=_client(), now_s=now)
    df = read_series(tmp_path / "x.parquet")
    assert list(df["time"]) == sorted(df["time"])
    assert df["time"].max() == T0 + (n - 2) * H
    assert len(df) == n - 1


@pytest.mark.unit
@respx.mock
def test_dedups_overlapping_page_boundaries(tmp_path):
    n = 8001
    srv = FakeServer(n, now_s=T0 + n * H)
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    download_candles(BASE, "BTCUSD", "1h", T0, T0 + n * H, tmp_path / "x.parquet", client=_client(), now_s=T0 + n * H)
    df = read_series(tmp_path / "x.parquet")
    assert df["time"].is_unique and len(df) == n
    assert len(srv.calls) >= 3  # page boundaries overlapped by one bar each


@pytest.mark.unit
@pytest.mark.ref("§24.2:2")
@respx.mock
def test_rejects_12h_resolution_before_request(tmp_path):
    route = respx.get(f"{BASE}/v2/history/candles").mock(return_value=httpx.Response(200, json={"success": True, "result": []}))
    with pytest.raises(ValueError, match="12h"):
        download_candles(BASE, "BTCUSD", "12h", T0, T0 + H, tmp_path / "x.parquet", client=_client(), now_s=T0)
    assert route.call_count == 0


@pytest.mark.unit
@pytest.mark.ref("§24.2:25")
@respx.mock
def test_start_end_are_seconds_not_ms(tmp_path):
    srv = FakeServer(10, now_s=T0 + 10 * H)
    route = respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    with pytest.raises(ValueError, match="seconds"):
        download_candles(BASE, "BTCUSD", "1h", T0 * 1000, T0 * 1000 + H, tmp_path / "x.parquet", client=_client(), now_s=T0)
    assert route.call_count == 0
    download_candles(BASE, "BTCUSD", "1h", T0, T0 + 10 * H, tmp_path / "x.parquet", client=_client(), now_s=T0 + 11 * H)
    q = srv.calls[0]["q"]
    assert int(q["start"]) == T0 and int(q["end"]) == T0 + 10 * H and len(q["start"]) == 10


@pytest.mark.unit
@pytest.mark.parametrize("symbol", ["MARK:BTCUSD", "FUNDING:ETHUSD", ".DEXBTUSD", ".DEETHUSD"])
@respx.mock
def test_mark_funding_and_index_symbols_accepted(tmp_path, symbol):
    srv = FakeServer(20, now_s=T0 + 20 * H)
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    m = download_candles(BASE, symbol, "1h", T0, T0 + 20 * H, tmp_path / "x.parquet", client=_client(), now_s=T0 + 20 * H)
    assert m.rows == 20 and m.series == symbol
    assert srv.calls[0]["q"]["symbol"] == symbol
    df = read_series(tmp_path / "x.parquet")
    assert df["volume"].isna().all() and df["volume_dec"].isna().all()  # null volume kept as null


@pytest.mark.unit
@pytest.mark.ref("§24.2:6")
@respx.mock
def test_user_agent_sent(tmp_path):
    srv = FakeServer(5, now_s=T0 + 5 * H, fail_first=1)  # also exercises the transport-error retry
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    download_candles(BASE, "BTCUSD", "1h", T0, T0 + 5 * H, tmp_path / "x.parquet", client=_client(), now_s=T0 + 5 * H)
    assert srv.calls and all(c["headers"].get("user-agent") == "ua-test/1" for c in srv.calls)
    assert all("api-key" not in c["headers"] and "signature" not in c["headers"] for c in srv.calls)
    with pytest.raises(ValueError):
        CandleClient(BASE, "")


@pytest.mark.unit
@respx.mock
def test_resume_after_partial_download_is_idempotent(tmp_path):
    n = 9000
    now = T0 + n * H
    fresh = FakeServer(n, now_s=now)
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=fresh)
    m_full = download_candles(BASE, "BTCUSD", "1h", T0, now, tmp_path / "full.parquet", client=_client(), now_s=now)

    # partial: crash after the first page (newest 4000 rows written)
    class Crash(Exception):
        pass

    srv = FakeServer(n, now_s=now)
    state = {"k": 0}

    def crashing(req):
        state["k"] += 1
        if state["k"] == 2:
            raise Crash()
        return srv(req)

    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=crashing)
    with pytest.raises(Exception):
        download_candles(BASE, "BTCUSD", "1h", T0, now, tmp_path / "part.parquet", client=_client(), now_s=now)
    assert 0 < len(read_series(tmp_path / "part.parquet")) < n
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=FakeServer(n, now_s=now))
    m_res = download_candles(BASE, "BTCUSD", "1h", T0, now, tmp_path / "part.parquet", client=_client(), now_s=now)
    assert m_res.sha256 == m_full.sha256 and m_res.rows == n
    # a second resume is a no-op
    m_again = download_candles(BASE, "BTCUSD", "1h", T0, now, tmp_path / "part.parquet", client=_client(), now_s=now)
    assert m_again.sha256 == m_full.sha256


@pytest.mark.unit
@respx.mock
def test_gaps_inside_a_page_do_not_stop_the_walk(tmp_path):
    n = 12000
    now = T0 + n * H
    srv = FakeServer(n, now_s=now)
    srv.bars = [t for i, t in enumerate(srv.bars) if not (6000 <= i < 6000 + 4500) and i % 97 != 5]
    respx.get(f"{BASE}/v2/history/candles").mock(side_effect=srv)
    m = download_candles(BASE, "FUNDING:BTCUSD", "1h", T0, now, tmp_path / "x.parquet", client=_client(), now_s=now)
    assert m.rows == len(srv.bars) and m.start == T0
