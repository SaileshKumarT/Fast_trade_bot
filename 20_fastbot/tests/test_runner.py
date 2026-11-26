"""Runner tests with a FakeRest, fake guard, fake strategy API and a fake clock. No network."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from deltabot.fastbot.journal import Journal
from deltabot.fastbot.runner import Runner, RunnerConfig
from deltabot.fastbot.types import Candle, Order, Position, Product, Signal

T0 = 1_700_000_000 // 3600 * 3600 + 3600 + 60  # 60 s after an hour boundary -> a closed bar is due
D = Decimal


class FakeError(Exception):
    def __init__(self, code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = 400
        self.body = None


class FakeRest:
    def __init__(self, clock: list[float]) -> None:
        self.clock = clock
        self.product = Product(7, "BTCUSD", D("0.001"), D("0.5"))
        self.pos = Position(7, 0, None)
        self.orders: list[Order] = []
        self.mark = D("50000")
        self.equity = D("10000")
        self.writes: list[tuple] = []
        self.fail_stop = False
        self.journal: Journal | None = None
        self._id = 100

    # --- helpers
    def _check_cid(self, cid: str) -> None:
        if self.journal is not None:
            row = self.journal.order(cid)
            assert row is not None and row["state"] == "intent", "cid must be journaled before the send"

    def _new_id(self) -> int:
        self._id += 1
        return self._id

    def candles(self, res_s: int) -> list[Candle]:
        now = int(self.clock[0])
        end = now // res_s * res_s
        return [
            Candle(t, self.mark, self.mark + 10, self.mark - 10, self.mark, D(1))
            for t in range(end - 60 * res_s, end + 1, res_s)  # includes the forming bar on purpose
        ]

    # --- public / private reads
    def close(self) -> None: ...
    def get_product(self, symbol: str) -> Product:
        return self.product

    def get_candles(self, symbol: str, resolution: str, start_s: int, end_s: int) -> list[Candle]:
        assert symbol.startswith("MARK:")
        return self.candles(3600 if resolution == "1h" else 14400)

    def get_mark_price(self, symbol: str) -> Decimal:
        return self.mark

    def get_equity_usd(self) -> Decimal:
        return self.equity

    def get_position(self, product_id: int) -> Position:
        return self.pos

    def get_open_orders(self, product_id: int) -> list[Order]:
        return list(self.orders)

    def find_order_by_cid(self, product_id: int, cid: str) -> Order | None:
        return None

    # --- writes
    def set_leverage(self, product_id: int, leverage: int) -> None:
        self.writes.append(("set_leverage", leverage))

    def place_entry(self, pid, side, size, limit_price, stop_loss_price, cid):  # noqa: ANN001, ANN201
        self._check_cid(cid)
        self.writes.append(("entry", side, size, limit_price, stop_loss_price, cid))
        self.pos = Position(pid, size if side == "buy" else -size, self.mark)
        self.add_stop("sell" if side == "buy" else "buy", size, stop_loss_price)
        return Order(self._new_id(), cid, pid, side, size, 0, "limit_order", None, limit_price, None, False, "closed")

    def add_stop(self, side, size, price) -> Order:  # noqa: ANN001
        o = Order(self._new_id(), None, 7, side, size, size, "market_order", "stop_loss_order", None, price, True,
                  "pending")
        self.orders.append(o)
        return o

    def place_stop(self, pid, side, size, stop_price, cid):  # noqa: ANN001, ANN201
        self._check_cid(cid)
        self.writes.append(("stop", side, size, stop_price, cid))
        if self.fail_stop:
            raise FakeError("rejected")
        return self.add_stop(side, size, stop_price)

    def edit_stop(self, pid, order_id, stop_price):  # noqa: ANN001, ANN201
        self.writes.append(("edit_stop", order_id, stop_price))
        for i, o in enumerate(self.orders):
            if o.id == order_id:
                self.orders[i] = Order(o.id, o.client_order_id, o.product_id, o.side, o.size, o.unfilled_size,
                                       o.order_type, o.stop_order_type, o.limit_price, stop_price, o.reduce_only,
                                       o.state)
                return self.orders[i]
        raise FakeError("not_found")

    def cancel_order(self, pid, order_id) -> None:  # noqa: ANN001
        self.writes.append(("cancel", order_id))
        self.orders = [o for o in self.orders if o.id != order_id]

    def cancel_all(self, pid, *, include_stops: bool = False) -> None:  # noqa: ANN001
        self.writes.append(("cancel_all", include_stops))
        self.orders = [o for o in self.orders if o.stop_order_type is not None and not include_stops]

    def close_position(self, pid, size, cid):  # noqa: ANN001, ANN201
        self._check_cid(cid)
        self.writes.append(("close", size, cid))
        self.pos = Position(pid, 0, None)
        self.orders = []
        return Order(self._new_id(), cid, pid, "sell" if size > 0 else "buy", abs(size), 0, "market_order", None,
                     None, None, True, "closed")

    def kinds(self) -> list[str]:
        return [w[0] for w in self.writes]


class FakeGuard:
    def __init__(self) -> None:
        self.state = "NORMAL"
        self.flatten = False
        self.updates: list[tuple[Decimal, int]] = []

    def update(self, equity_usd: Decimal, now_s: int) -> str:
        self.updates.append((equity_usd, now_s))
        return self.state

    def must_flatten(self) -> bool:
        return self.flatten

    def can_enter(self) -> bool:
        return not self.flatten and self.state == "NORMAL"


class FakeCids:
    def __init__(self) -> None:
        self.n = 0

    def next(self) -> str:
        self.n += 1
        return f"dbtrun{self.n:06d}"


def fake_strat(**over):  # noqa: ANN003, ANN201
    def exerciser_entry(mark, last_side, tick, p):  # noqa: ANN001, ANN202
        side = "sell" if last_side == "buy" else "buy"
        k = D(1) if side == "buy" else D(-1)
        return Signal(side, mark * (1 + k * D("0.002")), mark * (1 - k * p.stop_pct), "exercise")

    ns = SimpleNamespace(
        S1Params=lambda: SimpleNamespace(),
        ExerciserParams=lambda: SimpleNamespace(stop_pct=D("0.01"), hold_minutes=15),
        bars_needed=lambda p: (60, 60),
        s1_entry=lambda b1, b4, tick, p: None,
        s1_trail_stop=lambda side, since, b1, cur, tick, p: cur,
        s1_exit=lambda side, b1, b4, entry_ts, now_s, tick, p: None,
        exerciser_entry=exerciser_entry,
        size_contracts=lambda eq, entry, stop, cv, rf, mx: 1,
    )
    for k, v in over.items():
        setattr(ns, k, v)
    return ns


@pytest.fixture
def env(tmp_path: Path):  # noqa: ANN201
    clock = [float(T0)]
    rest = FakeRest(clock)
    journal = Journal(tmp_path / "fastbot.db")
    rest.journal = journal
    guard = FakeGuard()

    def make(mode: str = "live", strategy: str = "s1", chart: bool = False, **strat_over) -> Runner:  # noqa: ANN003
        cfg = RunnerConfig(mode=mode, strategy=strategy, symbols=("BTCUSD",),
                           health_path=tmp_path / "health.json", kill_flag_path=tmp_path / "kill.flag",
                           chart_dir=tmp_path / "chart" if chart else None)
        return Runner(rest, journal, guard, FakeCids(), cfg, strat=fake_strat(**strat_over),
                      clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))

    yield SimpleNamespace(clock=clock, rest=rest, journal=journal, guard=guard, make=make, tmp=tmp_path)
    journal.close()


LONG_SIG = Signal("buy", D("50100"), D("49000"), "breakout")


def test_dry_mode_sends_no_writes(env) -> None:  # noqa: ANN001
    r = env.make(mode="dry", s1_entry=lambda *a: LONG_SIG)
    r.run(max_loops=3)
    assert env.rest.writes == []
    rows = env.journal.recent("orders")
    assert rows and all(o["state"] == "dry" for o in rows)
    assert any(o["kind"] == "entry" for o in rows)
    assert any(e["kind"] == "dry_skip" for e in env.journal.recent("events", 50))


def test_entry_flow_places_entry_with_stop_and_journals_cid_first(env) -> None:  # noqa: ANN001
    r = env.make(s1_entry=lambda *a: LONG_SIG)
    r.startup()
    r.tick()
    entries = [w for w in env.rest.writes if w[0] == "entry"]
    assert len(entries) == 1
    _, side, size, cap, stop, cid = entries[0]
    assert (side, size, cap, stop) == ("buy", 1, D("50100"), D("49000"))
    row = env.journal.order(cid)
    assert row["kind"] == "entry" and row["state"] == "closed" and row["stop_price"] == "49000"
    # next tick: position has its bracket stop -> no naked handling, no second entry in the same bar
    env.clock[0] += 15
    r.tick()
    assert env.rest.kinds().count("entry") == 1
    assert "stop" not in env.rest.kinds()
    health = json.loads((env.tmp / "health.json").read_text())
    assert health["symbols"]["BTCUSD"]["position_size"] == 1
    assert health["symbols"]["BTCUSD"]["stop_price"] == "49000"


def test_no_entry_when_size_zero_or_guard_blocks(env) -> None:  # noqa: ANN001
    r = env.make(s1_entry=lambda *a: LONG_SIG, size_contracts=lambda *a: 0)
    r.startup()
    r.tick()
    assert "entry" not in env.rest.kinds()
    env.guard.state = "DAY_STOP"
    r2 = env.make(s1_entry=lambda *a: LONG_SIG)
    r2.startup()
    r2.tick()
    assert "entry" not in env.rest.kinds()


def test_naked_position_gets_stop(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 2, D("50000"))
    r = env.make(strategy="exerciser")
    r.startup()
    r.tick()
    stops = [w for w in env.rest.writes if w[0] == "stop"]
    assert len(stops) == 1
    _, side, size, price, _ = stops[0]
    assert side == "sell" and size == 2 and price < env.rest.mark
    assert "close" not in env.rest.kinds()
    assert any(e["level"] == "CRITICAL" for e in env.journal.recent("events", 50))


def test_naked_position_flattened_after_repeated_failure(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, -1, D("50000"))
    env.rest.fail_stop = True
    r = env.make()
    r.startup()
    r.tick()
    assert env.rest.kinds().count("stop") == 1
    assert "close" not in env.rest.kinds()
    env.clock[0] += 15
    r.tick()
    assert "close" in env.rest.kinds()
    assert env.rest.pos.size == 0
    assert any(e["kind"] == "naked_flatten" and e["level"] == "CRITICAL"
               for e in env.journal.recent("events", 50))


def test_naked_two_failures_flatten_before_timeout(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    env.rest.fail_stop = True
    r = env.make()
    r.cfg.naked_flatten_after_s = 999
    r.startup()
    r.tick()
    env.clock[0] += 1
    r.tick()
    assert env.rest.kinds().count("stop") == 2
    assert "close" in env.rest.kinds()


def test_guard_flatten(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    env.rest.add_stop("sell", 1, D("49000"))
    r = env.make(s1_entry=lambda *a: LONG_SIG)
    r.startup()
    env.guard.flatten = True
    r.tick()
    k = env.rest.kinds()
    assert k[-3:] == ["cancel_all", "close", "cancel_all"]
    assert env.rest.writes[-3][1] is False and env.rest.writes[-1][1] is True
    assert env.rest.pos.size == 0
    assert "entry" not in k
    # next tick: nothing left to flatten, no entries
    env.clock[0] += 15
    n = len(env.rest.writes)
    r.tick()
    assert len(env.rest.writes) == n


def test_trail_only_tightens(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    stop = env.rest.add_stop("sell", 1, D("49000"))
    proposals = iter([D("49500"), D("49200"), D("49800")])
    r = env.make(s1_trail_stop=lambda side, since, b1, cur, tick, p: next(proposals))
    r.startup()
    r.tick()  # bar 1: 49500 > 49000 -> edit
    assert env.rest.writes[-1] == ("edit_stop", stop.id, D("49500"))
    env.clock[0] += 3600
    r.tick()  # bar 2: 49200 < 49500 -> looser, no edit
    assert [w for w in env.rest.writes if w[0] == "edit_stop"] == [("edit_stop", stop.id, D("49500"))]
    env.clock[0] += 15
    r.tick()  # same bar: no new decision at all
    env.clock[0] += 3600
    r.tick()  # bar 3: 49800 -> edit
    assert env.rest.writes[-1] == ("edit_stop", stop.id, D("49800"))


def test_trail_short_tightens_downward(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, -1, D("50000"))
    env.rest.add_stop("buy", 1, D("51000"))
    r = env.make(s1_trail_stop=lambda *a: D("51200"))
    r.startup()
    r.tick()
    assert "edit_stop" not in env.rest.kinds()


def test_s1_exit_closes(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    env.rest.add_stop("sell", 1, D("49000"))
    r = env.make(s1_exit=lambda *a: "regime_flip")
    r.startup()
    r.tick()
    assert "close" in env.rest.kinds()
    trades = env.journal.recent("trades")
    assert trades[0]["reason"] == "s1:regime_flip"


def test_exerciser_cycles_hold_and_close(env) -> None:  # noqa: ANN001
    r = env.make(strategy="exerciser")
    r.startup()
    r.tick()
    assert env.rest.writes[-1][:3] == ("entry", "buy", 1)
    env.clock[0] += 5 * 60
    r.tick()
    assert env.rest.kinds().count("entry") == 1 and "close" not in env.rest.kinds()
    env.clock[0] += 10 * 60
    r.tick()  # held 15 min -> close, then leftover stops cancelled
    assert env.rest.kinds()[-2:] == ["close", "cancel_all"]
    env.clock[0] += 15
    r.tick()  # flat and >= hold since the last entry -> new entry, alternating side
    assert env.rest.writes[-1][:3] == ("entry", "sell", 1)
    env.clock[0] += 15
    r.tick()  # the fill is seen on the next reconcile and journaled as a trade
    trades = env.journal.recent("trades")
    assert len(trades) == 2 and trades[1]["reason"] == "exerciser_hold_elapsed"


def test_kill_flag_blocks_entries(env) -> None:  # noqa: ANN001
    (env.tmp / "kill.flag").write_text("x")
    r = env.make(strategy="exerciser")
    r.startup()
    r.tick()
    assert "entry" not in env.rest.kinds()


def test_ctrl_c_leaves_positions_and_stops(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    env.rest.add_stop("sell", 1, D("49000"))
    r = env.make()

    def boom(s: float) -> None:
        raise KeyboardInterrupt

    r.sleep = boom
    r.run()
    assert env.rest.kinds() == ["set_leverage"]
    assert env.rest.pos.size == 1 and len(env.rest.orders) == 1
    health = json.loads((env.tmp / "health.json").read_text())
    assert health["stopped"] is True and health["entries_enabled"] is False
    assert any(e["kind"] == "shutdown" for e in env.journal.recent("events", 50))


def test_startup_cancels_stale_non_stop_orders(env) -> None:  # noqa: ANN001
    env.rest.orders.append(Order(55, None, 7, "buy", 1, 1, "limit_order", None, D("1"), None, False, "open"))
    stop = env.rest.add_stop("sell", 1, D("49000"))
    env.rest.pos = Position(7, 1, D("50000"))
    r = env.make()
    r.startup()
    assert ("cancel", 55) in env.rest.writes
    assert ("cancel", stop.id) not in env.rest.writes


def test_unknown_outcome_resolved_once_without_retry(env) -> None:  # noqa: ANN001
    calls = []

    def place_entry(*a):  # noqa: ANN002, ANN202
        calls.append(a)
        raise FakeError("unknown_outcome")

    env.rest.place_entry = place_entry
    r = env.make(s1_entry=lambda *a: LONG_SIG)
    r.startup()
    r.tick()
    assert len(calls) == 1
    assert env.journal.recent("orders")[0]["state"] == "error"


def test_health_json_written(env) -> None:  # noqa: ANN001
    r = env.make()
    r.run(max_loops=1)
    h = json.loads((env.tmp / "health.json").read_text())
    assert h["mode"] == "live" and h["equity_usd"] == "10000" and h["kill_state"] == "NORMAL"
    assert not list(env.tmp.glob("*.tmp"))


def test_close_when_already_flat_is_done_and_orphan_stops_cancelled(env) -> None:  # noqa: ANN001
    env.rest.pos = Position(7, 1, D("50000"))
    env.rest.add_stop("sell", 1, D("49000"))
    r = env.make(s1_exit=lambda *a: "donchian")

    def close_position(pid, size, cid):  # noqa: ANN001, ANN202
        env.rest.writes.append(("close", size, cid))
        raise FakeError("no_position_for_reduce_only")

    env.rest.close_position = close_position
    r.startup()
    r.tick()
    assert env.rest.kinds()[-2:] == ["close", "cancel_all"]
    assert env.rest.writes[-1] == ("cancel_all", True)
    # a flat symbol with a leftover stop gets it cancelled on the next poll
    env.rest.pos = Position(7, 0, None)
    env.rest.add_stop("sell", 1, D("49000"))
    env.clock[0] += 15
    r.tick()
    assert env.rest.writes[-1] == ("cancel_all", True) and env.rest.orders == []


# ---------------------------------------------------------------------------------------------- chart bars (dashboard)
def test_s1_writes_closed_chart_bars(env) -> None:  # noqa: ANN001
    r = env.make(chart=True)
    r.startup()
    r.tick()
    rows = json.loads((env.tmp / "chart" / "BTCUSD_1h.json").read_text())
    now = int(env.clock[0])
    assert rows and all(row[0] + 3600 <= now for row in rows)  # the forming bar is never written
    assert rows[-1][4] == "50000" and len(rows[0]) == 6  # decimals stay strings


def test_exerciser_fetches_chart_once_per_bar(env) -> None:  # noqa: ANN001
    calls = []
    real = env.rest.get_candles
    env.rest.get_candles = lambda *a: calls.append(a) or real(*a)
    r = env.make(strategy="exerciser", chart=True)
    r.startup()
    r.tick()
    env.clock[0] += 15
    r.tick()
    assert len(calls) == 1 and (env.tmp / "chart" / "BTCUSD_1h.json").exists()
    env.clock[0] += 3600
    r.tick()
    assert len(calls) == 2


def test_chart_failure_never_blocks_trading(env) -> None:  # noqa: ANN001
    def boom(*a):  # noqa: ANN002, ANN202
        raise FakeError("candles down")

    env.rest.get_candles = boom
    r = env.make(strategy="exerciser", chart=True)
    r.startup()
    r.tick()
    assert "entry" in env.rest.kinds()
    assert any(e["kind"] == "chart_fetch_failed" for e in env.journal.recent("events", 50))


def test_no_chart_dir_writes_nothing(env) -> None:  # noqa: ANN001
    r = env.make()
    r.startup()
    r.tick()
    assert not (env.tmp / "chart").exists()


def test_health_carries_risk_limits_and_contract_value(env) -> None:  # noqa: ANN001
    r = env.make()
    r.run(max_loops=1)
    h = json.loads((env.tmp / "health.json").read_text())
    assert h["symbols"]["BTCUSD"]["contract_value"] == "0.001" and h["symbols"]["BTCUSD"]["tick_size"] == "0.5"
    assert h["risk"]["max_contracts"] == 1 and "daily_stop" in h["risk"]
