"""Read-only dashboard (20_fastbot/CLAUDE.md): stdlib ``ThreadingHTTPServer`` on 127.0.0.1 only.

* GET/HEAD only: any other method gets 405 (enforced in ``parse_request`` so no handler ever runs).
* Foreign ``Host`` headers get 421 (DNS-rebinding guard).
* SQLite is opened ``mode=ro``; ``health.json`` is read; nothing is ever written or executed.
* Everything rendered is HTML-escaped; the page refreshes every 5 s and draws an inline SVG equity line.
* The kill command is shown as text only.
"""

from __future__ import annotations

import json
import sqlite3
import time
from decimal import Decimal, InvalidOperation
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

__all__ = ["make_server", "render_page", "serve"]

BIND = "127.0.0.1"
KILL_TEXT = "python -m deltabot.fastbot kill --flatten"


HEALTH_STALE_S = 60  # 4 missed 15 s polls


def bot_liveness(health: dict[str, Any], now_s: int) -> str:
    """One-line verdict on whether health.json describes a running bot or a stale snapshot."""
    if not health:
        return "NOT RUNNING (no health.json)"
    try:
        age = now_s - int(health.get("ts", 0))
    except (TypeError, ValueError):
        return "UNKNOWN (bad health.json)"
    if health.get("stopped"):
        note = health.get("note")
        return f"STOPPED {age} s ago" + (f" ({note})" if note else "")
    if age > HEALTH_STALE_S:
        return f"NOT RUNNING: last update {age} s ago (stale snapshot below)"
    return f"RUNNING (updated {age} s ago)"


def e(v: Any) -> str:
    return escape("" if v is None else str(v), quote=True)


def _ro_connect(db: Path) -> sqlite3.Connection | None:
    if not db.exists():
        return None
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)


def _rows(con: sqlite3.Connection | None, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    if con is None:
        return [], []
    try:
        cur = con.execute(sql)
    except sqlite3.Error:
        return [], []
    return [d[0] for d in cur.description], cur.fetchall()


def _table(cols: list[str], rows: list[tuple[Any, ...]]) -> str:
    if not cols:
        return "<p>(no data)</p>"
    head = "".join(f"<th>{e(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{e(v)}</td>" for v in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _svg(points: list[tuple[int, Decimal]]) -> str:
    if len(points) < 2:
        return "<p>(not enough equity points)</p>"
    w, h = 800, 200
    xs = [p[0] for p in points]
    ys = [float(p[1]) for p in points]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    dx = (x1 - x0) or 1
    dy = (y1 - y0) or 1.0
    pts = " ".join(f"{(x - x0) / dx * w:.1f},{h - (y - y0) / dy * h:.1f}" for x, y in zip(xs, ys, strict=True))
    return (
        f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="equity">'
        f'<polyline fill="none" stroke="#2a7" stroke-width="2" points="{e(pts)}"/></svg>'
        f"<p>min {e(f'{y0:.2f}')} / max {e(f'{y1:.2f}')} USD</p>"
    )


def render_page(var_dir: Path) -> str:
    health: dict[str, Any] = {}
    hp = var_dir / "health.json"
    try:
        health = json.loads(hp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        health = {}
    con = _ro_connect(var_dir / "fastbot.db")
    try:
        _, eq_rows = _rows(con, "SELECT ts, equity_usd FROM (SELECT rowid, ts, equity_usd FROM equity "
                                "ORDER BY rowid DESC LIMIT 500) ORDER BY rowid")
        points: list[tuple[int, Decimal]] = []
        for ts, val in eq_rows:
            try:
                points.append((int(ts), Decimal(str(val))))
            except (InvalidOperation, ValueError, TypeError):
                continue
        orders = _rows(con, "SELECT cid, ts, symbol, side, size, kind, limit_price, stop_price, exchange_id, state"
                            " FROM orders ORDER BY rowid DESC LIMIT 30")
        trades = _rows(con, "SELECT * FROM trades ORDER BY id DESC LIMIT 30")
        events = _rows(con, "SELECT ts, level, kind, json FROM events ORDER BY rowid DESC LIMIT 40")
    finally:
        if con is not None:
            con.close()

    status_cols = ["ts", "mode", "strategy", "equity_usd", "kill_state", "kill_flag", "entries_enabled",
                   "stopped", "loops"]
    status = _table(["field", "value"], [(k, health.get(k)) for k in status_cols]) if health else "<p>(no health.json)</p>"
    status = f"<p><b>Bot: {e(bot_liveness(health, int(time.time())))}</b></p>" + status
    syms = health.get("symbols") or {}
    pos_cols = ["symbol", "mark", "position_size", "entry_price", "stop_price", "naked", "open_orders", "last_error"]
    pos_rows = [
        (sym, *(d.get(c) for c in pos_cols[1:])) for sym, d in (syms.items() if isinstance(syms, dict) else [])
        if isinstance(d, dict)
    ]
    return (
        "<!doctype html><html><head><meta charset='utf-8'><meta http-equiv='refresh' content='5'>"
        "<title>fastbot</title><style>body{font-family:sans-serif;margin:16px}table{border-collapse:collapse;"
        "font-size:12px}td,th{border:1px solid #ccc;padding:2px 6px}code{background:#eee;padding:2px}</style>"
        "</head><body><h1>fastbot (read-only)</h1>"
        f"<h2>Status / kill state</h2>{status}"
        f"<p>Emergency stop (run it yourself in a terminal): <code>{e(KILL_TEXT)}</code></p>"
        f"<h2>Positions and stops</h2>{_table(pos_cols, pos_rows)}"
        f"<h2>Equity</h2>{_svg(points)}"
        f"<h2>Recent orders</h2>{_table(*orders)}"
        f"<h2>Trades</h2>{_table(*trades)}"
        f"<h2>Last events</h2>{_table(*events)}"
        "</body></html>"
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "fastbot-dashboard"
    sys_version = ""
    var_dir: Path = Path("var")
    port: int = 8765

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        if self.command not in ("GET", "HEAD"):
            self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)
            return False
        host = (self.headers.get("Host") or "").strip().lower()
        allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if self.port == 80:
            allowed |= {"127.0.0.1", "localhost"}
        if host not in allowed:
            self.send_error(HTTPStatus.MISDIRECTED_REQUEST)
            return False
        return True

    def end_headers(self) -> None:
        if getattr(self, "_status_405", False):
            self.send_header("Allow", "GET, HEAD")
        super().end_headers()

    def send_response(self, code: int, message: str | None = None) -> None:
        self._status_405 = code == HTTPStatus.METHOD_NOT_ALLOWED
        super().send_response(code, message)

    def _respond(self, head_only: bool) -> None:
        if self.path.split("?", 1)[0] not in ("/", "/index.html"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = render_page(self.var_dir).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self._respond(False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._respond(True)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def make_server(var_dir: Path, port: int = 8765) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"var_dir": Path(var_dir), "port": port})
    srv = ThreadingHTTPServer((BIND, port), handler)
    if port == 0:
        handler.port = srv.server_address[1]
    return srv


def serve(var_dir: Path, port: int = 8765) -> None:
    srv = make_server(var_dir, port)
    print(f"fastbot dashboard (read-only): http://127.0.0.1:{srv.server_address[1]}/  Ctrl+C to stop", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
