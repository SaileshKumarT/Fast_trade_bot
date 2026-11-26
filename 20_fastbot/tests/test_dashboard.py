from __future__ import annotations

import http.client
import json
import threading
from decimal import Decimal
from pathlib import Path

import pytest

from deltabot.fastbot.dashboard import STATIC_DIR, build_snapshot, liveness, make_server, render_page
from deltabot.fastbot.journal import Journal

EVIL = "<script>alert(1)</script>"


@pytest.fixture
def server(tmp_path: Path):  # noqa: ANN201
    j = Journal(tmp_path / "fastbot.db")
    j.event(1, "INFO", EVIL, {"x": EVIL})
    j.order_intent("c1", 1, EVIL, "buy", 1, "entry")
    j.equity(1, Decimal("100"))
    j.equity(2, Decimal("101"))
    j.close()
    (tmp_path / "health.json").write_text(json.dumps({"mode": EVIL, "symbols": {EVIL: {"mark": EVIL}}}))
    srv = make_server(tmp_path, 0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield port
    srv.shutdown()
    srv.server_close()


def req(port: int, method: str, host: str | None = None, path: str = "/",
        headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    c.putheader("Host", host or f"127.0.0.1:{port}")
    c.putheader("Content-Length", "0")
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    c.endheaders()
    return c.getresponse()


def test_lite_page_ok_and_escaped(server: int) -> None:
    r = req(server, "GET", path="/lite")
    body = r.read().decode()
    assert r.status == 200
    assert "<script>" not in body and "&lt;script&gt;" in body
    assert "http-equiv='refresh' content='5'" in body and "<svg" in body
    assert "kill --flatten" in body


def test_head_ok(server: int) -> None:
    r = req(server, "HEAD")
    assert r.status == 200 and r.read() == b""


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def test_other_methods_405(server: int, method: str) -> None:
    r = req(server, method)
    assert r.status == 405
    assert r.getheader("Allow") == "GET, HEAD"


@pytest.mark.parametrize("host", ["evil.com", "evil.com:80", "127.0.0.1.nip.io", ""])
def test_foreign_host_421(server: int, host: str) -> None:
    r = req(server, "GET", host or " ")
    assert r.status == 421


def test_localhost_host_ok(server: int) -> None:
    assert req(server, "GET", f"localhost:{server}").status == 200


def test_bound_to_loopback(tmp_path: Path) -> None:
    srv = make_server(tmp_path, 0)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


def test_readonly_db_and_no_db(tmp_path: Path) -> None:
    assert "(no health.json)" in render_page(tmp_path)  # no db, no health: still renders
    assert not (tmp_path / "fastbot.db").exists()


# ---------------------------------------------------------------------------------------------- terminal UI + API
def test_app_shell_served_with_strict_csp(server: int) -> None:
    assert (STATIC_DIR / "index.html").is_file(), "run `npm run build` in 20_fastbot/web"
    r = req(server, "GET")
    body = r.read().decode()
    assert r.status == 200 and '<div id="root">' in body and "/lite" in body  # noscript fallback link
    csp = r.getheader("Content-Security-Policy") or ""
    assert "script-src 'self';" in csp and "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp


def test_snapshot_json_is_escaped_and_complete(server: int) -> None:
    r = req(server, "GET", path="/api/v1/snapshot")
    raw = r.read().decode()
    assert r.status == 200 and r.getheader("Content-Type", "").startswith("application/json")
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert "<" not in raw and ">" not in raw  # a hostile string can never be sniffed as markup
    snap = json.loads(raw)
    assert snap["schema"] == 1 and snap["kill_command"].endswith("kill --flatten")
    assert snap["health"]["mode"] == EVIL  # the value round-trips; the UI escapes it on render
    assert snap["events"][0]["data"] == {"x": EVIL}
    assert snap["equity"] == [[1, "100"], [2, "101"]]  # decimals stay strings
    assert snap["orders"][0]["cid"] == "c1"


def test_snapshot_etag_gives_304(server: int) -> None:
    r1 = req(server, "GET", path="/api/v1/snapshot")
    r1.read()
    etag = r1.getheader("ETag")
    assert etag and etag.startswith('"')
    r2 = req(server, "GET", path="/api/v1/snapshot", headers={"If-None-Match": etag})
    assert r2.status == 304 and r2.read() == b""


@pytest.mark.parametrize("path", [
    "/assets/../dashboard.py", "/assets/..%2fdashboard.py", "/assets/%2e%2e/journal.py", "/static/index.html",
    "/assets/.hidden.js", "/assets/nope.js", "/assets/x.py", "/api/v1/snapshot/../../x", "/api", "//etc/passwd",
])
def test_no_path_escapes(server: int, path: str) -> None:
    assert req(server, "GET", path=path).status == 404


def test_hashed_asset_is_immutable(server: int) -> None:
    js = sorted((STATIC_DIR / "assets").glob("index-*.js"))
    assert js, "run `npm run build` in 20_fastbot/web"
    r = req(server, "GET", path=f"/assets/{js[0].name}")
    assert r.status == 200 and r.read() == js[0].read_bytes()
    assert r.getheader("Content-Type", "").startswith("text/javascript")
    assert "immutable" in (r.getheader("Cache-Control") or "")


@pytest.mark.parametrize("path", ["/api/v1/snapshot", "/assets/favicon.svg", "/lite"])
def test_write_methods_405_on_every_route(server: int, path: str) -> None:
    for method in ("POST", "PUT", "DELETE"):
        assert req(server, method, path=path).status == 405


def test_snapshot_without_anything(tmp_path: Path) -> None:
    snap = build_snapshot(tmp_path, now_s=100)
    assert snap["liveness"]["state"] == "offline" and snap["health"] is None
    assert snap["equity"] == snap["orders"] == snap["trades"] == snap["events"] == [] and snap["candles"] == {}
    assert not (tmp_path / "fastbot.db").exists()  # reading never creates the journal


def test_snapshot_reads_chart_bars_only_for_safe_symbols(tmp_path: Path) -> None:
    (tmp_path / "chart").mkdir()
    (tmp_path / "chart" / "BTCUSD_1h.json").write_text(json.dumps([[0, "1", "2", "0.5", "1.5", "9"], ["bad"]]))
    (tmp_path / "health.json").write_text(json.dumps({"ts": 1, "symbols": {"BTCUSD": {}, "../../etc": {}}}))
    snap = build_snapshot(tmp_path, now_s=2)
    assert snap["candles"] == {"BTCUSD": [[0, "1", "2", "0.5", "1.5", "9"]]}


def test_equity_is_thinned_but_keeps_newest(tmp_path: Path) -> None:
    j = Journal(tmp_path / "fastbot.db")
    for t in range(5000):
        j.equity(t, Decimal(t))
    j.close()
    eq = build_snapshot(tmp_path, now_s=1)["equity"]
    assert len(eq) == 2000 and eq[0] == [0, "0"] and eq[-1] == [4999, "4999"]


def test_liveness_states() -> None:
    assert liveness({}, 100)["state"] == "offline"
    assert liveness({"ts": 90}, 100) == {"state": "running", "age_s": 10, "label": "RUNNING (updated 10 s ago)"}
    assert liveness({"ts": 0}, 100)["state"] == "stale"
    assert liveness({"ts": 99, "stopped": True}, 100)["state"] == "stopped"
    assert liveness({"ts": "x"}, 100)["state"] == "unknown"
