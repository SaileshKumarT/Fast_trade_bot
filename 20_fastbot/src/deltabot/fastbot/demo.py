"""Simulated data for the read-only dashboard: ``python -m deltabot.fastbot dashboard --demo``.

It writes a throwaway ``var`` directory (journal, ``health.json``, guard file, chart bars) in the same formats the
runner uses, then keeps it moving from a background thread so the UI can be explored without API keys or a running
bot. ``health.json`` carries ``"demo": true`` and the UI labels every screen SIMULATED. Nothing here touches the
network, the real ``var/`` directory or ``.env``. Prices are a seeded random walk, not market data.
"""

from __future__ import annotations

import random
import threading
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .journal import Journal
from .runner import atomic_write_json

__all__ = ["DemoMarket", "seed_demo", "start_demo"]

H1 = 3600
START_EQUITY = Decimal("200")


@dataclass
class _Sym:
    symbol: str
    product_id: int
    contract_value: Decimal
    tick: Decimal
    vol_h: float  # hourly log-return stdev
    bars: list[list[Any]] = field(default_factory=list)
    mark: Decimal = Decimal(0)
    position: int = 0
    entry: Decimal | None = None
    stop: Decimal | None = None
    stop_id: int | None = None
    trade_id: int | None = None
    entry_ts: int = 0


def _q(v: float | Decimal, tick: Decimal) -> Decimal:
    return (Decimal(str(v)) / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick


class DemoMarket:
    """A deterministic little world: two symbols, a seeded random walk and an S1-like trade history."""

    def __init__(self, var_dir: Path, now_s: int, seed: int = 8) -> None:
        self.var_dir = Path(var_dir)
        self.rng = random.Random(seed)
        self.now = now_s
        self.seq = 0
        self.exch_id = 2_179_900_000
        self.equity_realised = START_EQUITY
        self.peak = START_EQUITY
        self.loops = 0
        self.day_start: Decimal | None = None
        self.syms = {
            "BTCUSD": _Sym("BTCUSD", 84, Decimal("0.001"), Decimal("0.5"), 0.0042),
            "ETHUSD": _Sym("ETHUSD", 1699, Decimal("0.01"), Decimal("0.05"), 0.0055),
        }
        self.journal = Journal(self.var_dir / "fastbot.db")
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _cid(self) -> str:
        self.seq += 1
        return f"dmo{self.now:x}{self.seq:06d}"[-16:]

    def _order(self, ts: int, s: _Sym, side: str, kind: str, size: int, *, limit: Decimal | None = None,
               stop: Decimal | None = None, state: str = "closed") -> int:
        cid = self._cid()
        self.exch_id += self.rng.randint(1, 40)
        self.journal.order_intent(cid, ts, s.symbol, side, size, kind, limit, stop, {"demo": True})
        self.journal.order_result(cid, state, self.exch_id, {"client_order_id": cid, "id": self.exch_id,
                                                              "state": state, "demo": True})
        self.journal.event(ts, "INFO", "write_ok", {"kind": kind, "symbol": s.symbol, "cid": cid,
                                                    "exchange_id": self.exch_id})
        return self.exch_id

    def _walk(self, s: _Sym, start: float, n: int, t0: int) -> None:
        px = start
        for i in range(n):
            o = px
            drift = 0.00012 * (1 if (i // 120) % 2 == 0 else -0.8)  # alternate trending regimes
            path = [o]
            for _ in range(4):
                path.append(path[-1] * (1 + self.rng.gauss(drift / 4, s.vol_h / 2)))
            c = path[-1]
            hi = max(path) * (1 + abs(self.rng.gauss(0, s.vol_h / 3)))
            lo = min(path) * (1 - abs(self.rng.gauss(0, s.vol_h / 3)))
            vol = abs(self.rng.gauss(1, 0.45)) * (1 + 6 * abs(c - o) / o / s.vol_h) * 1000
            s.bars.append([t0 + i * H1, _q(o, s.tick), _q(hi, s.tick), _q(lo, s.tick), _q(c, s.tick),
                           Decimal(int(vol))])
            px = c
        s.mark = s.bars[-1][4]

    def _pnl(self, s: _Sym, exit_px: Decimal) -> Decimal:
        assert s.entry is not None
        return ((exit_px - s.entry) * s.position * s.contract_value).quantize(Decimal("0.00000001"))

    def _atr(self, s: _Sym, upto: int) -> Decimal:
        win = s.bars[max(0, upto - 14):upto + 1]
        return sum((b[2] - b[3] for b in win), Decimal(0)) / len(win)

    # ------------------------------------------------------------------ trades
    def _open(self, s: _Sym, ts: int, side: str, price: Decimal, atr: Decimal) -> None:
        dist = _q(atr * Decimal("2.5"), s.tick)
        stop = price - dist if side == "buy" else price + dist
        cap = price + _q(atr / 4, s.tick) if side == "buy" else price - _q(atr / 4, s.tick)
        self.journal.event(ts, "INFO", "s1_signal", {"symbol": s.symbol, "size": 1, "signal": {
            "side": side, "entry_cap": str(cap), "stop": str(stop), "reason": "donchian_breakout"}})
        self._order(ts, s, side, "entry", 1, limit=cap, stop=stop)
        s.stop_id = self.exch_id + 1
        self.exch_id += 1
        s.position = 1 if side == "buy" else -1
        s.entry, s.stop, s.entry_ts = price, stop, ts
        s.trade_id = self.journal.open_trade(s.symbol, side, 1, ts, price)

    def _close(self, s: _Sym, ts: int, price: Decimal, reason: str) -> Decimal:
        side = "sell" if s.position > 0 else "buy"
        self._order(ts, s, side, "close", 1)
        pnl = self._pnl(s, price)
        assert s.trade_id is not None
        self.journal.close_trade(s.trade_id, ts, price, pnl, reason)
        self.journal.event(ts, "INFO", "s1_exit", {"symbol": s.symbol, "reason": reason, "pnl_usd": str(pnl)})
        self.equity_realised += pnl
        s.position, s.entry, s.stop, s.stop_id, s.trade_id = 0, None, None, None, None
        return pnl

    def _trail(self, s: _Sym, ts: int, i: int) -> None:
        if s.position == 0 or s.stop is None:
            return
        c = s.bars[i][4]
        dist = _q(self._atr(s, i) * 3, s.tick)
        new = c - dist if s.position > 0 else c + dist
        if (s.position > 0 and new > s.stop) or (s.position < 0 and new < s.stop):
            side = "sell" if s.position > 0 else "buy"
            self._order(ts, s, side, "edit_stop", 1, stop=new, state="pending")
            s.stop = new

    def _history(self, s: _Sym, n: int) -> None:
        """Replay a breakout system over the walk so the history has real-looking entries, stops and exits."""
        look = 48
        for i in range(look, n):
            ts = s.bars[i][0] + H1 + 31
            hi = max(b[2] for b in s.bars[i - look:i])
            lo = min(b[3] for b in s.bars[i - look:i])
            b = s.bars[i]
            if s.position != 0:
                assert s.stop is not None
                hit = b[3] <= s.stop if s.position > 0 else b[2] >= s.stop
                if hit:
                    self._close(s, ts, s.stop, "stop_hit")
                    continue
                if ts - s.entry_ts > 72 * H1:
                    self._close(s, ts, b[4], "max_hold")
                    continue
                self._trail(s, ts, i)
            elif i < n - 2 and (b[4] > hi or b[4] < lo):
                self._open(s, ts, "buy" if b[4] > hi else "sell", b[4], self._atr(s, i))

    # ------------------------------------------------------------------ seeding
    def seed(self) -> None:
        n = 500
        t0 = (self.now // H1 - n) * H1
        self._walk(self.syms["BTCUSD"], 60750.0 * 0.93, n, t0)
        self._walk(self.syms["ETHUSD"], 1704.0 * 0.95, n, t0)
        first = t0 + 48 * H1
        self.journal.event(first - 120, "INFO", "startup", {"mode": "live", "strategy": "s1",
                                                           "symbols": sorted(self.syms), "demo": True})
        for s in self.syms.values():
            self.journal.event(first - 110, "INFO", "set_leverage_intent", {"symbol": s.symbol, "leverage": 5,
                                                                             "dry": False})
        for s in self.syms.values():
            self._history(s, n)
        btc = self.syms["BTCUSD"]
        if btc.position == 0:  # always show one protected position
            self._open(btc, btc.bars[-6][0] + H1 + 31, "buy", btc.bars[-6][4], self._atr(btc, n - 6))
        self._equity_history(t0 + 48 * H1)
        self.write_health()
        self._write_chart()

    def _equity_history(self, start: int) -> None:
        """Equity every 15 min: realised PnL of closed trades plus open trades marked to the last closed bar."""
        rows = self.journal._db.execute(
            "SELECT symbol, side, size, entry_ts, entry_price, exit_ts, pnl_usd FROM trades").fetchall()
        closes = {s.symbol: {b[0]: b[4] for b in s.bars} for s in self.syms.values()}
        t = start
        realised = START_EQUITY
        while t <= self.now:
            realised = START_EQUITY
            unreal = Decimal(0)
            for sym, side, size, ets, epx, xts, pnl in rows:
                if xts is not None and xts <= t:
                    realised += Decimal(pnl)
                elif ets <= t:
                    px = closes[sym].get(t // H1 * H1 - H1)
                    if px is not None:
                        d = 1 if side == "buy" else -1
                        unreal += (px - Decimal(epx)) * d * size * self.syms[sym].contract_value
            noise = Decimal(str(round(self.rng.gauss(0, 0.015), 4)))
            self.journal.equity(t, realised + unreal + noise)
            if t // 86400 == self.now // 86400 and self.day_start is None:
                self.day_start = realised + unreal  # the guard's UTC day-start baseline
            self.peak = max(self.peak, realised + unreal)
            t += 900
        self.equity_realised = realised

    def _write_chart(self) -> None:
        for s in self.syms.values():
            atomic_write_json(self.var_dir / "chart" / f"{s.symbol}_1h.json", s.bars[-500:])

    # ------------------------------------------------------------------ live loop
    def equity(self) -> Decimal:
        unreal = sum((self._pnl(s, s.mark) for s in self.syms.values() if s.position), Decimal(0))
        return self.equity_realised + unreal

    def write_health(self) -> None:
        eq = self.equity()
        self.peak = max(self.peak, eq)
        day_start = self.day_start if self.day_start is not None else START_EQUITY
        atomic_write_json(self.var_dir / "fastbot_guard.json", {
            "state": "NORMAL", "day": "demo-day", "day_start_equity": str(day_start), "peak_equity": str(self.peak),
            "last_equity": str(eq), "deposits_total": "0", "reason": None, "flatten": False})
        atomic_write_json(self.var_dir / "health.json", {
            "demo": True, "ts": self.now, "mode": "live", "strategy": "s1", "equity_usd": eq,
            "kill_state": "NORMAL", "kill_flag": False, "entries_enabled": True, "stopped": False,
            "loops": self.loops, "poll_s": 15,
            "risk": {"risk_frac": "0.0075", "max_contracts": 1, "leverage": 5, "daily_stop": "-0.025",
                     "flatten_at": "-0.04", "drawdown_lock": "-0.12"},
            "symbols": {s.symbol: {
                "product_id": s.product_id, "contract_value": s.contract_value, "tick_size": s.tick,
                "mark": s.mark, "position_size": s.position, "entry_price": s.entry, "stop_price": s.stop,
                "stop_order_id": s.stop_id, "open_orders": 1 if s.position else 0, "naked": False,
                "last_bar_open_s": s.bars[-1][0], "last_error": None,
            } for s in self.syms.values()},
        })

    def step(self, now_s: int) -> None:
        """One poll: move the marks, sometimes trade the ETH book, journal equity and rewrite health."""
        with self.lock:
            self.now = now_s
            self.loops += 1
            for s in self.syms.values():
                drift = float(s.mark) * self.rng.gauss(0, s.vol_h / 12)
                s.mark = _q(float(s.mark) + drift, s.tick)
                last = s.bars[-1]
                if now_s >= last[0] + 2 * H1:  # roll a new closed bar
                    o = last[4]
                    s.bars.append([last[0] + H1, o, max(o, s.mark), min(o, s.mark), s.mark, Decimal(900)])
                    self._write_chart()
                if s.position and s.stop is not None:
                    hit = s.mark <= s.stop if s.position > 0 else s.mark >= s.stop
                    if hit:
                        self._close(s, now_s, s.mark, "stop_hit")
            eth = self.syms["ETHUSD"]
            if eth.position == 0 and self.loops % 20 == 5:
                self._open(eth, now_s, self.rng.choice(["buy", "sell"]), eth.mark, self._atr(eth, len(eth.bars) - 1))
            elif eth.position and now_s - eth.entry_ts > 90:
                self._close(eth, now_s, eth.mark, "s1:trail_exit")
            elif eth.position and self.loops % 6 == 0:
                self._trail(eth, now_s, len(eth.bars) - 1)
            self.journal.equity(now_s, self.equity())
            self.write_health()

    def close(self) -> None:
        self.journal.close()


def seed_demo(var_dir: Path, now_s: int, seed: int = 8) -> DemoMarket:
    market = DemoMarket(var_dir, now_s, seed)
    market.seed()
    return market


def start_demo(var_dir: Path, clock: Any, interval_s: float = 3.0) -> tuple[DemoMarket, threading.Event]:
    """Seed ``var_dir`` and keep it ticking from a daemon thread until the returned event is set."""
    market = seed_demo(var_dir, int(clock()))
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(interval_s):
            market.step(int(clock()))

    threading.Thread(target=loop, name="fastbot-demo", daemon=True).start()
    return market, stop
