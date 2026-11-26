"""Read-only dashboard (20_fastbot/CLAUDE.md): stdlib ``ThreadingHTTPServer`` on 127.0.0.1 only.

* GET/HEAD only: any other method gets 405 (enforced in ``parse_request`` so no handler ever runs).
* Foreign ``Host`` headers get 421 (DNS-rebinding guard).
* SQLite is opened ``mode=ro``; ``health.json``, the guard file and chart bars are read; nothing is ever written
  or executed.
* Routes:
  - ``/``: the trading terminal UI (``static/``, built from ``20_fastbot/web`` with Vite). Falls back to the lite
    page when no build is present.
  - ``/api/v1/snapshot``: everything the UI shows, as one JSON document with a strong ETag (304 when unchanged).
  - ``/assets/<file>``: hashed, immutable build assets; names are whitelisted, never joined from raw input.
  - ``/lite``: the original server-rendered page (HTML-escaped, 5 s meta refresh, inline SVG equity line).
  - ``/api/v1/market/{status,tickers,candles,book,trades}``: public Delta DEMO market data, proxied and cached by
    :mod:`.market` (no keys, GET only). The browser itself never talks to anything but this server.
* JSON escapes ``<``, ``>`` and ``&`` so it can never be sniffed as markup; a strict CSP allows only same-origin
  scripts and fetches.
* The kill command is shown as text only.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from decimal import Decimal, InvalidOperation
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from .market import MarketError, MarketFeed

__all__ = ["build_snapshot", "liveness", "make_server", "render_page", "serve"]

BIND = "127.0.0.1"
KILL_TEXT = "python -m deltabot.fastbot kill --flatten"
STATIC_DIR = Path(__file__).with_name("static")
SNAPSHOT_SCHEMA = 1
MAX_EQUITY_POINTS = 2000
ASSET_RE = re.compile(r"^/assets/[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")
CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
APP_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
    "img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
LITE_CSP = "default-src 'none'; style-src 'unsafe-inline'"


HEALTH_STALE_S = 60  # 4 missed 15 s polls


def liveness(health: dict[str, Any], now_s: int) -> dict[str, Any]:
    """Machine-readable form of :func:`bot_liveness` for the UI: state, age and the same human label."""
    label = bot_liveness(health, now_s)
    if not health:
        return {"state": "offline", "age_s": None, "label": label}
    try:
        age: int | None = now_s - int(health.get("ts", 0))
    except (TypeError, ValueError):
        return {"state": "unknown", "age_s": None, "label": label}
    if health.get("stopped"):
        state = "stopped"
    elif age is not None and age > HEALTH_STALE_S:
        state = "stale"
    else:
        state = "running"
    return {"state": state, "age_s": age, "label": label}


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


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _dicts(con: sqlite3.Connection | None, sql: str) -> list[dict[str, Any]]:
    cols, rows = _rows(con, sql)
    return [dict(zip(cols, r, strict=True)) for r in rows]


def _thin(points: list[list[Any]], limit: int) -> list[list[Any]]:
    """Keep at most ``limit`` points by even striding, always keeping the newest one."""
    if len(points) <= limit:
        return points
    step = len(points) / limit
    out = [points[int(i * step)] for i in range(limit - 1)]
    out.append(points[-1])
    return out


def _chart(var_dir: Path, symbols: list[str]) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}
    for sym in symbols:
        if not SYMBOL_RE.match(sym):  # symbols come from health.json; never let one become a path
            continue
        rows = _read_json(var_dir / "chart" / f"{sym}_1h.json")
        if isinstance(rows, list):
            out[sym] = [r for r in rows if isinstance(r, list) and len(r) == 6]
    return out


def build_snapshot(var_dir: Path, now_s: int | None = None) -> dict[str, Any]:
    """Everything the UI shows, read in one pass. Decimals stay strings so nothing is rounded on the server."""
    now = int(time.time()) if now_s is None else now_s
    health = _read_json(var_dir / "health.json")
    health = health if isinstance(health, dict) else {}
    guard = _read_json(var_dir / "fastbot_guard.json")
    con = _ro_connect(var_dir / "fastbot.db")
    try:
        _, eq_rows = _rows(con, "SELECT ts, equity_usd FROM equity ORDER BY rowid")
        orders = _dicts(con, "SELECT cid, ts, symbol, side, size, kind, limit_price, stop_price, exchange_id, state"
                             " FROM orders ORDER BY ts DESC, rowid DESC LIMIT 300")
        trades = _dicts(con, "SELECT id, symbol, side, size, entry_ts, entry_price, exit_ts, exit_price, pnl_usd,"
                             " reason FROM trades ORDER BY id DESC LIMIT 500")
        events = _dicts(con, "SELECT ts, level, kind, json FROM events ORDER BY ts DESC, rowid DESC LIMIT 300")
    finally:
        if con is not None:
            con.close()
    for ev in events:
        try:
            ev["data"] = json.loads(ev.pop("json") or "{}")
        except ValueError:
            ev["data"] = {}
    equity = [[int(ts), str(v)] for ts, v in eq_rows if isinstance(ts, int)]
    syms = health.get("symbols")
    symbols = sorted(syms) if isinstance(syms, dict) else []
    return {
        "schema": SNAPSHOT_SCHEMA,
        "server_ts": now,
        "demo": bool(health.get("demo")),
        "liveness": liveness(health, now),
        "health": health or None,
        "guard": guard if isinstance(guard, dict) else None,
        "equity": _thin(equity, MAX_EQUITY_POINTS),
        "orders": orders,
        "trades": trades,
        "events": events,
        "candles": _chart(var_dir, symbols),
        "kill_command": KILL_TEXT,
    }


def _safe_json(obj: Any) -> str:
    text = json.dumps(obj, separators=(",", ":"), default=str, ensure_ascii=False, sort_keys=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def snapshot_bytes(var_dir: Path) -> tuple[bytes, str]:
    """``(body, etag)``. The JSON escapes ``<``, ``>`` and ``&`` so a hostile string can never be sniffed as
    markup. The ETag ignores the ticking clock fields, so an idle bot costs the browser a 304 per poll."""
    snap = build_snapshot(var_dir)
    stable = {k: v for k, v in snap.items() if k not in ("server_ts", "liveness")}
    stable["liveness_state"] = snap["liveness"]["state"]
    etag = '"' + hashlib.sha256(_safe_json(stable).encode("utf-8")).hexdigest()[:32] + '"'
    return _safe_json(snap).encode("utf-8"), etag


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
    market: MarketFeed | None = None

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

    def _send(self, body: bytes, ctype: str, head_only: bool, *, csp: str | None = None,
              cache: str = "no-store", etag: str | None = None) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if etag:
            self.send_header("ETag", etag)
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _respond(self, head_only: bool) -> None:
        path = self.path.split("?", 1)[0]
        index = STATIC_DIR / "index.html"
        if path in ("/", "/index.html") and index.is_file():
            self._send(index.read_bytes(), "text/html; charset=utf-8", head_only, csp=APP_CSP)
        elif path in ("/", "/index.html", "/lite"):
            self._send(render_page(self.var_dir).encode("utf-8"), "text/html; charset=utf-8", head_only,
                       csp=LITE_CSP)
        elif path == "/api/v1/snapshot":
            body, etag = snapshot_bytes(self.var_dir)
            if self.headers.get("If-None-Match") == etag:
                self.send_response(HTTPStatus.NOT_MODIFIED)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            self._send(body, "application/json; charset=utf-8", head_only, cache="no-cache", etag=etag,
                       csp="default-src 'none'")
        elif path.startswith("/api/v1/market/"):
            self._market(path.removeprefix("/api/v1/market/"), head_only)
        elif ASSET_RE.match(path) and (asset := self._asset(path.removeprefix("/assets/"))) is not None:
            ctype = CONTENT_TYPES[asset.suffix]
            self._send(asset.read_bytes(), ctype, head_only, cache="public, max-age=31536000, immutable")
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _json(self, status: int, obj: Any, head_only: bool) -> None:
        body = _safe_json(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _market(self, what: str, head_only: bool) -> None:
        feed = self.market
        if feed is None:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "market data is off (--offline or --demo)"},
                       head_only)
            return
        q = {k: v[0] for k, v in parse_qs(self.path.partition("?")[2], max_num_fields=8).items() if v}
        try:
            if what == "status":
                data: Any = feed.status()
            elif what == "tickers":
                data = feed.tickers()
            elif what == "candles":
                data = feed.candles(q.get("symbol", ""), q.get("resolution", "1h"), q.get("series", "ltp"))
            elif what == "book":
                data = feed.book(q.get("symbol", ""))
            elif what == "trades":
                data = feed.trades(q.get("symbol", ""))
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
        except MarketError as exc:
            self._json(exc.status, {"error": str(exc)}, head_only)
            return
        self._json(HTTPStatus.OK, data, head_only)

    @staticmethod
    def _asset(name: str) -> Path | None:
        """Only files that exist directly in ``static/assets`` with a known type; ``..`` can never match."""
        assets = STATIC_DIR / "assets"
        if not assets.is_dir() or name.startswith("."):
            return None
        for f in assets.iterdir():
            if f.name == name and f.is_file() and f.suffix in CONTENT_TYPES:
                return f
        return None

    def do_GET(self) -> None:  # noqa: N802
        self._respond(False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._respond(True)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def make_server(var_dir: Path, port: int = 8765, market: MarketFeed | None = None) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"var_dir": Path(var_dir), "port": port, "market": market})
    srv = ThreadingHTTPServer((BIND, port), handler)
    if port == 0:
        handler.port = srv.server_address[1]
    return srv


def serve(var_dir: Path, port: int = 8765, market: MarketFeed | None = None) -> None:
    srv = make_server(var_dir, port, market)
    print(f"fastbot dashboard (read-only): http://127.0.0.1:{srv.server_address[1]}/  Ctrl+C to stop", flush=True)
    print(f"  market data: {market.base + ' (public, no keys)' if market else 'off'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if market is not None:
            market.close()
