from __future__ import annotations

import http.client
import json
import threading
from decimal import Decimal
from pathlib import Path

import pytest

from deltabot.fastbot.dashboard import make_server, render_page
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


def req(port: int, method: str, host: str | None = None) -> http.client.HTTPResponse:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest(method, "/", skip_host=True)
    c.putheader("Host", host or f"127.0.0.1:{port}")
    c.putheader("Content-Length", "0")
    c.endheaders()
    return c.getresponse()


def test_get_ok_and_escaped(server: int) -> None:
    r = req(server, "GET")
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
