from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from deltabot.fastbot import cli
from deltabot.fastbot.types import Order, Position, Product


def test_defaults_dry_and_s1() -> None:
    a = cli.build_parser().parse_args(["run"])
    assert a.mode == "dry" and a.strategy == "s1"
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["run", "--mode", "yolo"])


def test_test_trade_requires_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a):  # noqa: ANN002, ANN202
        raise AssertionError("must not load settings or touch REST without --yes")

    monkeypatch.setattr(cli, "_load", boom)
    monkeypatch.setattr(cli, "_make_rest", boom)
    assert cli.main(["test-trade", "--symbol", "SOLUSD"]) == 2


class Guard:
    def __init__(self) -> None:
        self.state = "LOCKED"
        self.deposits: list[Decimal] = []
        self.unlocked: list[str] = []
        self.locked: list[str] = []

    def lock(self, reason: str) -> None:
        self.locked.append(reason)
        self.state = "LOCKED"

    def record_deposit(self, amt: Decimal) -> None:
        self.deposits.append(amt)

    def unlock(self, reason: str) -> None:
        self.unlocked.append(reason)
        self.state = "NORMAL"


class Rest:
    def __init__(self) -> None:
        self.pos = {1: Position(1, 2, Decimal("100")), 2: Position(2, 0, None), 3: Position(3, 0, None)}
        self.calls: list[tuple] = []

    def close(self) -> None: ...
    def get_product(self, sym: str) -> Product:
        return Product({"BTCUSD": 1, "ETHUSD": 2, "SOLUSD": 3}[sym], sym, Decimal("0.001"), Decimal("0.1"))

    def get_position(self, pid: int) -> Position:
        return self.pos[pid]

    def get_mark_price(self, sym: str) -> Decimal:
        return Decimal("110")

    def cancel_all(self, pid: int, *, include_stops: bool = False) -> None:
        self.calls.append(("cancel_all", pid, include_stops))

    def close_position(self, pid: int, size: int, cid: str) -> Order:
        self.calls.append(("close", pid, size, cid))
        self.pos[pid] = Position(pid, 0, None)
        return Order(9, cid, pid, "sell", 2, 0, "market_order", None, None, None, True, "closed")


@pytest.fixture
def wired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    settings = SimpleNamespace(paths=SimpleNamespace(var_dir=tmp_path), symbols=("BTCUSD", "ETHUSD"),
                               exerciser_symbol="SOLUSD", bot_tag="dbt")
    guard, rest = Guard(), Rest()
    monkeypatch.setattr(cli, "_load", lambda cfg: settings)
    monkeypatch.setattr(cli, "_make_guard", lambda s: guard)
    monkeypatch.setattr(cli, "_make_rest", lambda s: rest)
    return SimpleNamespace(tmp=tmp_path, guard=guard, rest=rest)


def test_kill_flatten_works_with_bot_stopped(wired) -> None:  # noqa: ANN001
    assert cli.main(["kill", "--flatten"]) == 0
    assert (wired.tmp / "kill.flag").exists()
    closes = [c for c in wired.rest.calls if c[0] == "close"]
    assert len(closes) == 1 and closes[0][1:3] == (1, 2)
    btc = [c for c in wired.rest.calls if c[1] == 1]
    assert btc[0] == ("cancel_all", 1, False) and btc[-1] == ("cancel_all", 1, True)
    from deltabot.fastbot.journal import Journal

    j = Journal(wired.tmp / "fastbot.db")
    assert j.order(closes[0][3])["state"] == "closed"  # cid journaled
    j.close()


def test_kill_unlock_and_deposit(wired) -> None:  # noqa: ANN001
    (wired.tmp / "kill.flag").write_text("x")
    assert cli.main(["kill", "--unlock"]) == 2
    assert cli.main(["kill", "--unlock", "--reason", "reload"]) == 0
    assert wired.guard.unlocked == ["reload"] and not (wired.tmp / "kill.flag").exists()
    assert cli.main(["kill", "--record-deposit", "500"]) == 0
    assert wired.guard.deposits == [Decimal("500")]
    assert wired.rest.calls == []


def test_kill_flatten_locks_marks_health_stopped_and_closes_journal_trade(wired) -> None:  # noqa: ANN001
    import json

    from deltabot.fastbot.journal import Journal

    j = Journal(wired.tmp / "fastbot.db")
    tid = j.open_trade("BTCUSD", "buy", 2, 1000, Decimal("100"))
    j.close()
    (wired.tmp / "health.json").write_text(json.dumps({"ts": 1, "stopped": False, "entries_enabled": True}))
    assert cli.main(["kill", "--flatten"]) == 0
    assert wired.guard.locked == ["kill --flatten"]
    h = json.loads((wired.tmp / "health.json").read_text())
    assert h["stopped"] is True and h["entries_enabled"] is False and h["note"] == "kill --flatten"
    j = Journal(wired.tmp / "fastbot.db")
    row = [t for t in j.recent("trades", 5) if t["id"] == tid][0]
    j.close()
    assert Decimal(row["exit_price"]) == Decimal("110") and row["reason"] == "kill_flatten"
    assert Decimal(row["pnl_usd"]) == (Decimal("110") - Decimal("100")) * 2 * Decimal("0.001")


def test_plain_kill_does_not_lock(wired) -> None:  # noqa: ANN001
    assert cli.main(["kill"]) == 0
    assert wired.guard.locked == []


def test_bot_liveness_verdicts() -> None:
    from deltabot.fastbot.dashboard import bot_liveness

    assert bot_liveness({}, 100).startswith("NOT RUNNING")
    assert bot_liveness({"ts": 90, "stopped": False}, 100).startswith("RUNNING")
    assert bot_liveness({"ts": 0, "stopped": False}, 100).startswith("NOT RUNNING: last update 100 s ago")
    assert bot_liveness({"ts": 90, "stopped": True, "note": "kill"}, 100) == "STOPPED 10 s ago (kill)"
