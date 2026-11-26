"""SQLite journal (``var/fastbot.db``, WAL) for the fast-track bot.

Tables (20_fastbot/CLAUDE.md): ``events``, ``orders``, ``trades``, ``equity``. Every ``client_order_id`` is
written to ``orders`` (state ``intent``) **before** the request is sent; the caller then updates the row with
the outcome. Decimals are stored as TEXT so they round-trip exactly. Also persists the last run id under
``var/`` so cids stay unique across restarts.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, is_dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

__all__ = ["Journal", "load_last_run_id", "save_last_run_id", "to_jsonable"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events(ts INTEGER NOT NULL, level TEXT NOT NULL, kind TEXT NOT NULL, json TEXT);
CREATE TABLE IF NOT EXISTS orders(
    cid TEXT PRIMARY KEY, ts INTEGER NOT NULL, symbol TEXT NOT NULL, side TEXT, size INTEGER, kind TEXT NOT NULL,
    limit_price TEXT, stop_price TEXT, exchange_id INTEGER, state TEXT NOT NULL, json TEXT);
CREATE TABLE IF NOT EXISTS trades(
    id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, side TEXT NOT NULL, size INTEGER NOT NULL,
    entry_ts INTEGER NOT NULL, entry_price TEXT, exit_ts INTEGER, exit_price TEXT, pnl_usd TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS equity(ts INTEGER NOT NULL, equity_usd TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS orders_ts ON orders(ts);
CREATE INDEX IF NOT EXISTS equity_ts ON equity(ts);
"""


def to_jsonable(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return to_jsonable(asdict(obj))
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [to_jsonable(v) for v in obj]
    if obj is None or isinstance(obj, str | int | float | bool):
        return obj
    return str(obj)


def _dumps(obj: Any) -> str:
    return json.dumps(to_jsonable(obj), ensure_ascii=False, sort_keys=True)


def _dec(v: Decimal | None) -> str | None:
    return None if v is None else str(v)


class Journal:
    """Single-writer journal. Each call commits immediately (autocommit)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    # ------------------------------------------------------------------ writes
    def event(self, ts: int, level: str, kind: str, data: Any = None) -> None:
        self._db.execute(
            "INSERT INTO events(ts, level, kind, json) VALUES (?,?,?,?)", (ts, level, kind, _dumps(data or {}))
        )

    def order_intent(
        self,
        cid: str,
        ts: int,
        symbol: str,
        side: str | None,
        size: int | None,
        kind: str,
        limit_price: Decimal | None = None,
        stop_price: Decimal | None = None,
        extra: Any = None,
    ) -> None:
        """Record a cid BEFORE its request is sent. A duplicate cid raises (cids are never reused)."""
        self._db.execute(
            "INSERT INTO orders(cid, ts, symbol, side, size, kind, limit_price, stop_price, exchange_id, state, json)"
            " VALUES (?,?,?,?,?,?,?,?,NULL,'intent',?)",
            (cid, ts, symbol, side, size, kind, _dec(limit_price), _dec(stop_price), _dumps(extra or {})),
        )

    def order_result(self, cid: str, state: str, exchange_id: int | None = None, data: Any = None) -> None:
        self._db.execute(
            "UPDATE orders SET state=?, exchange_id=COALESCE(?, exchange_id), json=? WHERE cid=?",
            (state, exchange_id, _dumps(data or {}), cid),
        )

    def open_trade(self, symbol: str, side: str, size: int, entry_ts: int, entry_price: Decimal | None) -> int:
        cur = self._db.execute(
            "INSERT INTO trades(symbol, side, size, entry_ts, entry_price) VALUES (?,?,?,?,?)",
            (symbol, side, size, entry_ts, _dec(entry_price)),
        )
        return int(cur.lastrowid or 0)

    def close_trade(
        self, trade_id: int, exit_ts: int, exit_price: Decimal | None, pnl_usd: Decimal | None, reason: str
    ) -> None:
        self._db.execute(
            "UPDATE trades SET exit_ts=?, exit_price=?, pnl_usd=?, reason=? WHERE id=?",
            (exit_ts, _dec(exit_price), _dec(pnl_usd), reason, trade_id),
        )

    def equity(self, ts: int, equity_usd: Decimal) -> None:
        self._db.execute("INSERT INTO equity(ts, equity_usd) VALUES (?,?)", (ts, str(equity_usd)))

    # ------------------------------------------------------------------ reads
    def open_trade_for(self, symbol: str) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT id, side, size, entry_ts, entry_price FROM trades WHERE symbol=? AND exit_ts IS NULL"
            " ORDER BY id DESC LIMIT 1",
            (symbol,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "side": row[1],
            "size": row[2],
            "entry_ts": row[3],
            "entry_price": None if row[4] is None else Decimal(row[4]),
        }

    def last_entry_side(self, symbol: str) -> str | None:
        row = self._db.execute(
            "SELECT side FROM orders WHERE symbol=? AND kind='entry' ORDER BY ts DESC, rowid DESC LIMIT 1",
            (symbol,),
        ).fetchone()
        return None if row is None else str(row[0])

    def order(self, cid: str) -> dict[str, Any] | None:
        cur = self._db.execute("SELECT * FROM orders WHERE cid=?", (cid,))
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([d[0] for d in cur.description], row, strict=True))

    def recent(self, table: str, limit: int = 20) -> list[dict[str, Any]]:
        if table not in {"events", "orders", "trades", "equity"}:
            raise ValueError(table)
        cur = self._db.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?", (limit,))  # noqa: S608
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def load_last_run_id(var_dir: Path) -> int | None:
    p = var_dir / "fastbot_run_id"
    try:
        return int(p.read_text(encoding="ascii").strip())
    except (FileNotFoundError, ValueError):
        return None


def save_last_run_id(var_dir: Path, run_id: int) -> None:
    var_dir.mkdir(parents=True, exist_ok=True)
    p = var_dir / "fastbot_run_id"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(str(run_id), encoding="ascii")
    tmp.replace(p)
