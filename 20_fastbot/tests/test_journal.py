from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from deltabot.fastbot.journal import Journal, load_last_run_id, save_last_run_id


def test_schema_wal_and_roundtrip(tmp_path: Path) -> None:
    j = Journal(tmp_path / "fastbot.db")
    assert j._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    j.order_intent("dbt000000a000001", 1, "BTCUSD", "buy", 1, "entry", Decimal("50000.5"), Decimal("49000"))
    assert j.order("dbt000000a000001")["state"] == "intent"
    j.order_result("dbt000000a000001", "closed", 42, {"x": Decimal("1.1")})
    row = j.order("dbt000000a000001")
    assert row["state"] == "closed" and row["exchange_id"] == 42 and row["limit_price"] == "50000.5"
    tid = j.open_trade("BTCUSD", "buy", 1, 10, Decimal("50000"))
    assert j.open_trade_for("BTCUSD")["entry_price"] == Decimal("50000")
    j.close_trade(tid, 20, Decimal("50100"), Decimal("0.1"), "test")
    assert j.open_trade_for("BTCUSD") is None
    j.equity(5, Decimal("10000.25"))
    j.event(5, "INFO", "k", {"a": Decimal("1")})
    assert j.recent("equity")[0]["equity_usd"] == "10000.25"
    assert j.last_entry_side("BTCUSD") == "buy"
    j.close()


def test_duplicate_cid_rejected(tmp_path: Path) -> None:
    j = Journal(tmp_path / "fastbot.db")
    j.order_intent("c1", 1, "BTCUSD", "buy", 1, "entry")
    with pytest.raises(sqlite3.IntegrityError):
        j.order_intent("c1", 2, "BTCUSD", "buy", 1, "entry")
    j.close()


def test_run_id_persistence(tmp_path: Path) -> None:
    assert load_last_run_id(tmp_path) is None
    save_last_run_id(tmp_path, 1234)
    assert load_last_run_id(tmp_path) == 1234
