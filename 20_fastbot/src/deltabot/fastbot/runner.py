"""Runtime loop of the fast-track bot (20_fastbot/CLAUDE.md, "C: runtime").

Every ``poll_s`` (15 s) per symbol: reconcile -> naked-position rule -> kill guard -> on a new closed 1h bar the
S1 trail / exit / entry (or the exerciser cycle) -> ``health.json`` + equity point.

Safety rules kept here:

* ``dry`` mode (the default) skips **only order writes** (entries, stops, edits, cancels, closes, leverage);
  every read, the journal and the guard still run. A skipped write is still journaled (state ``dry``).
* Every cid is written to the journal **before** its request; writes are never retried. An
  ``unknown_outcome`` error is resolved once with ``find_order_by_cid``.
* A position without a stop gets one; if placing it fails twice or ``naked_flatten_after_s`` passes, the
  position is closed and a CRITICAL is logged.
* Trailing stops are only ever edited when they tighten.
* Ctrl+C (``KeyboardInterrupt``) stops entries and leaves positions and their stops in place.

The strategy and risk functions (builder B) and the REST client (builder A) are injected, so tests use fakes.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

from .journal import Journal, to_jsonable
from .types import Candle, Order, Position, Product, Side

__all__ = ["Runner", "RunnerConfig", "atomic_write_json", "default_strategy_api", "is_protective_stop"]

log = logging.getLogger("deltabot.fastbot.runner")

H1 = 3600
H4 = 4 * 3600
WRITE_KINDS = ("entry", "stop", "edit_stop", "cancel", "cancel_all", "close", "set_leverage")


@dataclass
class RunnerConfig:
    mode: Literal["dry", "live"] = "dry"
    strategy: Literal["s1", "exerciser"] = "s1"
    symbols: tuple[str, ...] = ("BTCUSD", "ETHUSD")
    leverage: int = 5
    risk_frac: Decimal = Decimal("0.0075")
    max_contracts: int = 1
    poll_s: float = 15.0
    bar_close_delay_s: int = 30
    naked_flatten_after_s: float = 15.0
    naked_max_failures: int = 2
    naked_fallback_atr_mult: Decimal = Decimal("2.5")
    naked_fallback_pct: Decimal = Decimal("0.01")
    exerciser_contracts: int = 1
    health_path: Path = Path("var/health.json")
    kill_flag_path: Path = Path("var/kill.flag")
    chart_dir: Path | None = None  # read-only dashboard: last closed 1h bars per symbol (display only)
    chart_bars: int = 500


@dataclass
class SymState:
    symbol: str
    product: Product
    last_bar_open_s: int | None = None
    naked_since: float | None = None
    naked_failures: int = 0
    entry_time_s: int | None = None
    last_entry_s: float | None = None
    last_side: Side | None = None
    last_pos_size: int = 0
    trade_id: int | None = None
    trade_entry_price: Decimal | None = None
    mark: Decimal | None = None
    position: Position | None = None
    stop_order: Order | None = None
    open_orders: list[Order] = field(default_factory=list)
    last_error: str | None = None
    chart_bar_s: int | None = None  # open time of the newest 1h bar written to chart_dir


def default_strategy_api() -> SimpleNamespace:
    """Bind builder B's modules (imported lazily so this module imports without them)."""
    from . import risk, strategy

    return SimpleNamespace(
        S1Params=strategy.S1Params,
        ExerciserParams=strategy.ExerciserParams,
        s1_entry=strategy.s1_entry,
        s1_trail_stop=strategy.s1_trail_stop,
        s1_exit=strategy.s1_exit,
        bars_needed=strategy.bars_needed,
        exerciser_entry=strategy.exerciser_entry,
        size_contracts=risk.size_contracts,
    )


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(to_jsonable(data), indent=1, sort_keys=True), encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: a reader holds the file open for a moment
            if attempt == 4:
                raise
            time.sleep(0.05)


def opposite(side: Side) -> Side:
    return "sell" if side == "buy" else "buy"


def pos_side(size: int) -> Side:
    return "buy" if size > 0 else "sell"


def is_protective_stop(o: Order, position_size: int) -> bool:
    """A stop order on the closing side of the position (bracket SL or reduce-only stop)."""
    if position_size == 0 or o.stop_order_type is None or o.state in ("closed", "cancelled"):
        return False
    return o.side == opposite(pos_side(position_size))


def round_to_tick(price: Decimal, tick: Decimal, *, up: bool) -> Decimal:
    return (price / tick).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * tick


def simple_atr(bars: list[Candle], n: int = 14) -> Decimal | None:
    """Wilder ATR (only used for the naked-position fallback stop)."""
    if len(bars) < n + 1:
        return None
    trs: list[Decimal] = []
    prev = None
    for b in bars:
        tr = b.high - b.low if prev is None else max(b.high - b.low, abs(b.high - prev), abs(b.low - prev))
        trs.append(tr)
        prev = b.close
    atr = sum(trs[:n], Decimal(0)) / n
    for tr in trs[n:]:
        atr = (atr * (n - 1) + tr) / n
    return atr


class Runner:
    def __init__(
        self,
        rest: Any,
        journal: Journal,
        guard: Any,
        cids: Any,
        cfg: RunnerConfig,
        *,
        strat: Any | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        s1_params: Any | None = None,
        ex_params: Any | None = None,
    ) -> None:
        self.rest = rest
        self.journal = journal
        self.guard = guard
        self.cids = cids
        self.cfg = cfg
        self.strat = strat if strat is not None else default_strategy_api()
        self.clock = clock
        self.sleep = sleep
        self.s1p = s1_params if s1_params is not None else self.strat.S1Params()
        self.exp = ex_params if ex_params is not None else self.strat.ExerciserParams()
        self.states: dict[str, SymState] = {}
        self.equity: Decimal | None = None
        self.kill_state: str = "UNKNOWN"
        self.entries_enabled = True
        self.stopping = False
        self.loops = 0

    # ------------------------------------------------------------------ helpers
    @property
    def live(self) -> bool:
        return self.cfg.mode == "live"

    def now_s(self) -> int:
        return int(self.clock())

    def _event(self, level: int, event: str, /, **data: Any) -> None:
        log.log(level, "%s %s", event, json.dumps(to_jsonable(data), sort_keys=True))
        self.journal.event(self.now_s(), logging.getLevelName(level), event, data)

    def _send(
        self,
        kind: str,
        symbol: str,
        fn: Callable[[str], Order | None],
        *,
        side: str | None = None,
        size: int | None = None,
        limit_price: Decimal | None = None,
        stop_price: Decimal | None = None,
        product_id: int | None = None,
        extra: Any = None,
    ) -> tuple[bool, Order | None]:
        """Journal a fresh cid, then (live only) send the write once. Returns (ok, order)."""
        cid = self.cids.next()
        self.journal.order_intent(cid, self.now_s(), symbol, side, size, kind, limit_price, stop_price, extra)
        if not self.live:
            self.journal.order_result(cid, "dry")
            self._event(logging.INFO, "dry_skip", kind=kind, symbol=symbol, cid=cid, side=side, size=size,
                        limit_price=limit_price, stop_price=stop_price)
            return True, None
        try:
            order = fn(cid)
        except Exception as exc:  # no retry of writes, ever
            code = getattr(exc, "code", None)
            if kind == "close" and code == "no_position_for_reduce_only":
                self.journal.order_result(cid, "already_flat", None, {"code": code})
                self._event(logging.INFO, "close_already_flat", symbol=symbol, cid=cid)
                return True, None
            if code == "unknown_outcome" and product_id is not None and kind in ("entry", "stop", "close"):
                try:
                    found = self.rest.find_order_by_cid(product_id, cid)
                except Exception as exc2:
                    found = None
                    self._event(logging.ERROR, "resolve_failed", cid=cid, error=repr(exc2))
                if found is not None:
                    self.journal.order_result(cid, found.state, found.id, found)
                    return True, found
            self.journal.order_result(cid, "error", None, {"error": repr(exc), "code": code})
            self._event(logging.ERROR, "write_failed", kind=kind, symbol=symbol, cid=cid, error=repr(exc),
                        code=code)
            return False, None
        self.journal.order_result(cid, order.state if order else "sent", order.id if order else None, order)
        self._event(logging.INFO, "write_ok", kind=kind, symbol=symbol, cid=cid,
                    exchange_id=order.id if order else None)
        return True, order

    def _write_no_cid(self, kind: str, symbol: str, fn: Callable[[], None], **data: Any) -> bool:
        """Writes without a client order id (cancel, leverage): journaled first, skipped in dry mode."""
        self._event(logging.INFO, f"{kind}_intent", symbol=symbol, dry=not self.live, **data)
        if not self.live:
            return True
        try:
            fn()
        except Exception as exc:
            self._event(logging.ERROR, "write_failed", kind=kind, symbol=symbol, error=repr(exc), **data)
            return False
        return True

    def kill_flag_set(self) -> bool:
        return self.cfg.kill_flag_path.exists()

    # ------------------------------------------------------------------ startup
    def startup(self) -> None:
        self._event(logging.INFO, "startup", mode=self.cfg.mode, strategy=self.cfg.strategy,
                    symbols=list(self.cfg.symbols))
        self.equity = self.rest.get_equity_usd()  # auth check: raises on bad keys
        self.journal.equity(self.now_s(), self.equity)
        for sym in self.cfg.symbols:
            product = self.rest.get_product(sym)
            st = SymState(symbol=sym, product=product)
            self.states[sym] = st
            self._write_no_cid("set_leverage", sym,
                               lambda p=product: self.rest.set_leverage(p.id, self.cfg.leverage),
                               leverage=self.cfg.leverage)
            pos = self.rest.get_position(product.id)
            orders = self.rest.get_open_orders(product.id)
            for o in orders:
                if o.stop_order_type is None and o.state not in ("closed", "cancelled"):
                    self._write_no_cid("cancel", sym, lambda o=o: self.rest.cancel_order(product.id, o.id),
                                       order_id=o.id, reason="stale_on_startup")
            open_trade = self.journal.open_trade_for(sym)
            if pos.size != 0:
                st.entry_time_s = int(open_trade["entry_ts"]) if open_trade else self.now_s()
                st.trade_id = open_trade["id"] if open_trade else self.journal.open_trade(
                    sym, pos_side(pos.size), abs(pos.size), self.now_s(), pos.entry_price)
                st.trade_entry_price = pos.entry_price
                st.last_entry_s = float(st.entry_time_s)
                self._event(logging.WARNING, "adopt_position", symbol=sym, size=pos.size,
                            entry=pos.entry_price)
            elif open_trade:  # closed while we were away
                self.journal.close_trade(open_trade["id"], self.now_s(), None, None, "closed_while_stopped")
            st.last_pos_size = pos.size
            last = self.journal.last_entry_side(sym)
            st.last_side = last if last in ("buy", "sell") else None  # type: ignore[assignment]

    # ------------------------------------------------------------------ loop
    def run(self, max_loops: int | None = None) -> None:
        """Run until Ctrl+C (or ``max_loops``). Ctrl+C leaves positions and stops in place."""
        try:
            self.startup()
            while not self.stopping and (max_loops is None or self.loops < max_loops):
                started = self.clock()
                self.tick()
                self.loops += 1
                if max_loops is not None and self.loops >= max_loops:
                    break
                self.sleep(max(0.0, self.cfg.poll_s - (self.clock() - started)))
        except KeyboardInterrupt:
            self.entries_enabled = False
            self._event(logging.WARNING, "shutdown",
                        note="Ctrl+C: entries stopped; positions and their stops left in place")
            self.write_health(stopped=True)

    def tick(self) -> None:
        now = self.now_s()
        try:
            self.equity = self.rest.get_equity_usd()
            self.kill_state = str(self.guard.update(self.equity, now))
            self.journal.equity(now, self.equity)
        except Exception as exc:
            self._event(logging.ERROR, "equity_failed", error=repr(exc))
        flatten = bool(self.guard.must_flatten())
        for st in self.states.values():
            try:
                self.tick_symbol(st, flatten)
                st.last_error = None
            except Exception as exc:  # one symbol must not stop the others
                st.last_error = repr(exc)
                self._event(logging.ERROR, "tick_failed", symbol=st.symbol, error=repr(exc))
        self.write_health()

    def can_enter(self) -> bool:
        return self.entries_enabled and not self.kill_flag_set() and bool(self.guard.can_enter())

    def reconcile(self, st: SymState) -> None:
        pid = st.product.id
        st.mark = self.rest.get_mark_price(st.symbol)
        st.position = self.rest.get_position(pid)
        st.open_orders = self.rest.get_open_orders(pid)
        size = st.position.size
        stops = [o for o in st.open_orders if is_protective_stop(o, size)]
        st.stop_order = stops[0] if stops else None
        now = self.now_s()
        if size != 0 and st.last_pos_size == 0 and st.trade_id is None:
            st.trade_id = self.journal.open_trade(st.symbol, pos_side(size), abs(size), now,
                                                  st.position.entry_price)
            st.trade_entry_price = st.position.entry_price
            if st.entry_time_s is None:
                st.entry_time_s = now
        if size == 0 and st.last_pos_size != 0:
            self._on_flat(st, "exchange_closed")
        st.last_pos_size = size
        if size != 0 and st.trade_entry_price is None:
            st.trade_entry_price = st.position.entry_price

    def _on_flat(self, st: SymState, reason: str) -> None:
        if st.trade_id is not None:
            pnl = None
            entry = st.trade_entry_price
            if entry is not None and st.mark is not None and st.last_pos_size != 0:
                pnl = (st.mark - entry) * st.last_pos_size * st.product.contract_value
            self.journal.close_trade(st.trade_id, self.now_s(), st.mark, pnl, reason)
        st.trade_id = None
        st.trade_entry_price = None
        st.entry_time_s = None
        st.naked_since = None
        st.naked_failures = 0

    def tick_symbol(self, st: SymState, flatten: bool) -> None:
        self.reconcile(st)
        assert st.position is not None and st.mark is not None
        size = st.position.size

        # 2. naked-position rule
        if size != 0 and st.stop_order is None:
            if self.handle_naked(st):
                return
        else:
            st.naked_since = None
            st.naked_failures = 0

        # leftover stops while flat (stop hit, or closed elsewhere): the exchange leaves them behind
        if size == 0 and any(o.stop_order_type is not None for o in st.open_orders):
            pid = st.product.id
            self._write_no_cid("cancel_all", st.symbol, lambda: self.rest.cancel_all(pid, include_stops=True),
                               include_stops=True, reason="orphan_stops_while_flat")

        # 3. kill guard
        if flatten:
            self.flatten(st, "daily_guard")
            return

        # 4/5. strategy
        if self.cfg.strategy == "exerciser":
            self.exerciser_step(st)
        else:
            self.s1_step(st)

    # ------------------------------------------------------------------ naked rule
    def naked_stop_price(self, st: SymState) -> Decimal:
        assert st.position is not None and st.mark is not None
        size = st.position.size
        ref = st.position.entry_price or st.mark
        long = size > 0
        dist: Decimal | None = None
        if self.cfg.strategy == "s1":
            try:
                now = self.now_s()
                bars = self.rest.get_candles(f"MARK:{st.symbol}", "1h", now - 40 * H1, now)
                atr = simple_atr([b for b in bars if b.time_s + H1 <= now])
                if atr is not None:
                    dist = self.cfg.naked_fallback_atr_mult * atr
            except Exception as exc:
                self._event(logging.ERROR, "naked_atr_failed", symbol=st.symbol, error=repr(exc))
        if dist is None:
            dist = ref * self.cfg.naked_fallback_pct
        stop = ref - dist if long else ref + dist
        # never place a stop that is already through the mark
        min_gap = st.mark * Decimal("0.002")
        stop = min(stop, st.mark - min_gap) if long else max(stop, st.mark + min_gap)
        return round_to_tick(stop, st.product.tick_size, up=not long)

    def handle_naked(self, st: SymState) -> bool:
        """Returns True if the symbol's tick should stop here (position closed or being closed)."""
        assert st.position is not None
        size = st.position.size
        now = self.clock()
        if st.naked_since is None:
            st.naked_since = now
        self._event(logging.CRITICAL, "naked_position", symbol=st.symbol, size=size,
                    failures=st.naked_failures, naked_for_s=now - st.naked_since)
        too_long = now - st.naked_since >= self.cfg.naked_flatten_after_s
        if st.naked_failures < self.cfg.naked_max_failures and not too_long:
            stop = self.naked_stop_price(st)
            ok, _ = self._send(
                "stop", st.symbol,
                lambda cid: self.rest.place_stop(st.product.id, opposite(pos_side(size)), abs(size), stop, cid),
                side=opposite(pos_side(size)), size=abs(size), stop_price=stop, product_id=st.product.id,
                extra={"reason": "naked_position"},
            )
            if ok:
                return False
            st.naked_failures += 1
            if st.naked_failures < self.cfg.naked_max_failures and not (
                self.clock() - st.naked_since >= self.cfg.naked_flatten_after_s
            ):
                return True
        self._event(logging.CRITICAL, "naked_flatten", symbol=st.symbol, size=size,
                    failures=st.naked_failures)
        self.close(st, "naked_position")
        return True

    # ------------------------------------------------------------------ actions
    def close(self, st: SymState, reason: str) -> bool:
        assert st.position is not None
        size = st.position.size
        if size == 0:
            return True
        ok, _ = self._send(
            "close", st.symbol, lambda cid: self.rest.close_position(st.product.id, size, cid),
            side=opposite(pos_side(size)), size=abs(size), product_id=st.product.id, extra={"reason": reason},
        )
        if ok and self.live:
            self._on_flat(st, reason)
            st.last_pos_size = 0
        if ok:  # the exchange does not cancel the separate reduce-only stop: remove leftovers
            pid = st.product.id
            self._write_no_cid("cancel_all", st.symbol, lambda: self.rest.cancel_all(pid, include_stops=True),
                               include_stops=True, reason=f"after_close:{reason}")
        return ok

    def flatten(self, st: SymState, reason: str) -> None:
        assert st.position is not None
        if st.position.size == 0 and not st.open_orders:
            return
        self._event(logging.CRITICAL, "flatten", symbol=st.symbol, reason=reason, size=st.position.size)
        pid = st.product.id
        self._write_no_cid("cancel_all", st.symbol, lambda: self.rest.cancel_all(pid, include_stops=False),
                           include_stops=False)
        self.close(st, reason)  # cancels the stops only once the close went through

    def enter(self, st: SymState, side: Side, size: int, cap: Decimal, stop: Decimal, reason: str) -> bool:
        ok, order = self._send(
            "entry", st.symbol,
            lambda cid: self.rest.place_entry(st.product.id, side, size, cap, stop, cid),
            side=side, size=size, limit_price=cap, stop_price=stop, product_id=st.product.id,
            extra={"reason": reason},
        )
        if ok:
            st.last_side = side
            st.last_entry_s = self.clock()
            st.entry_time_s = self.now_s()
        return ok

    # ------------------------------------------------------------------ S1
    def _closed_bar_due(self, st: SymState) -> int | None:
        now = self.now_s()
        bar_open = (now - self.cfg.bar_close_delay_s) // H1 * H1 - H1
        if st.last_bar_open_s is not None and bar_open <= st.last_bar_open_s:
            return None
        return bar_open

    def s1_step(self, st: SymState) -> None:
        bar_open = self._closed_bar_due(st)
        if bar_open is None:
            return
        assert st.position is not None
        now = self.now_s()
        n1, n4 = self.strat.bars_needed(self.s1p)
        sym = f"MARK:{st.symbol}"
        bars_1h = [b for b in self.rest.get_candles(sym, "1h", now - (n1 + 2) * H1, now) if b.time_s + H1 <= now]
        if not bars_1h or bars_1h[-1].time_s != bar_open:
            self._event(logging.INFO, "bar_not_ready", symbol=st.symbol, want=bar_open,
                        have=bars_1h[-1].time_s if bars_1h else None)
            return
        self.record_chart(st, bars_1h)
        bars_4h = [b for b in self.rest.get_candles(sym, "4h", now - (n4 + 2) * H4, now) if b.time_s + H4 <= now]
        st.last_bar_open_s = bar_open
        tick = st.product.tick_size
        size = st.position.size
        if size != 0:
            side = pos_side(size)
            entry_ts = st.entry_time_s or now
            if st.stop_order is not None and st.stop_order.stop_price is not None:
                cur = st.stop_order.stop_price
                since = [b for b in bars_1h if b.time_s + H1 > entry_ts - H1]
                new = self.strat.s1_trail_stop(side, since, bars_1h, cur, tick, self.s1p)
                tighter = new > cur if side == "buy" else new < cur
                if tighter:
                    so = st.stop_order
                    self._send("edit_stop", st.symbol,
                               lambda cid: self.rest.edit_stop(st.product.id, so.id, new),
                               side=so.side, size=so.size, stop_price=new, product_id=st.product.id,
                               extra={"order_id": so.id, "old_stop": cur})
            reason = self.strat.s1_exit(side, bars_1h, bars_4h, entry_ts, now, tick, self.s1p)
            if reason:
                self._event(logging.INFO, "s1_exit", symbol=st.symbol, reason=reason)
                self.close(st, f"s1:{reason}")
            return
        if not self.can_enter():
            return
        sig = self.strat.s1_entry(bars_1h, bars_4h, tick, self.s1p)
        if sig is None:
            return
        if self.equity is None:
            return
        n = self.strat.size_contracts(self.equity, sig.entry_cap, sig.stop, st.product.contract_value,
                                      self.cfg.risk_frac, self.cfg.max_contracts)
        self._event(logging.INFO, "s1_signal", symbol=st.symbol, signal=sig, size=n)
        if n >= 1:
            self.enter(st, sig.side, n, sig.entry_cap, sig.stop, f"s1:{sig.reason}")

    # ------------------------------------------------------------------ exerciser
    def exerciser_step(self, st: SymState) -> None:
        assert st.position is not None and st.mark is not None
        self.refresh_chart(st)
        hold_s = int(self.exp.hold_minutes) * 60
        now = self.clock()
        if st.position.size != 0:
            started = st.last_entry_s if st.last_entry_s is not None else float(st.entry_time_s or now)
            if st.last_entry_s is None:
                st.last_entry_s = started
            if now - started >= hold_s:
                self._event(logging.INFO, "exerciser_close", symbol=st.symbol, held_s=now - started)
                self.close(st, "exerciser_hold_elapsed")
            return
        if not self.can_enter():
            return
        if st.last_entry_s is not None and now - st.last_entry_s < hold_s:
            return
        sig = self.strat.exerciser_entry(st.mark, st.last_side, st.product.tick_size, self.exp)
        self._event(logging.INFO, "exerciser_signal", symbol=st.symbol, signal=sig)
        self.enter(st, sig.side, self.cfg.exerciser_contracts, sig.entry_cap, sig.stop, f"exerciser:{sig.reason}")

    # ------------------------------------------------------------------ chart (dashboard only)
    def record_chart(self, st: SymState, bars: list[Candle]) -> None:
        """Write the newest closed 1h bars for the dashboard. Display only: a failure never touches trading."""
        if self.cfg.chart_dir is None or not bars:
            return
        rows = [[b.time_s, b.open, b.high, b.low, b.close, b.volume] for b in bars[-self.cfg.chart_bars:]]
        try:
            atomic_write_json(self.cfg.chart_dir / f"{st.symbol}_1h.json", rows)
            st.chart_bar_s = bars[-1].time_s
        except OSError as exc:
            self._event(logging.WARNING, "chart_write_failed", symbol=st.symbol, error=repr(exc))

    def refresh_chart(self, st: SymState) -> None:
        """S1 records bars as it reads them; the exerciser reads none, so fetch them at most once per new bar."""
        if self.cfg.chart_dir is None:
            return
        now = self.now_s()
        want = now // H1 * H1 - H1
        if st.chart_bar_s is not None and st.chart_bar_s >= want:
            return
        st.chart_bar_s = want  # one attempt per bar, even if it fails
        try:
            bars = self.rest.get_candles(f"MARK:{st.symbol}", "1h", now - (self.cfg.chart_bars + 2) * H1, now)
        except Exception as exc:
            self._event(logging.WARNING, "chart_fetch_failed", symbol=st.symbol, error=repr(exc))
            return
        self.record_chart(st, [b for b in bars if b.time_s + H1 <= now])

    # ------------------------------------------------------------------ health
    def write_health(self, *, stopped: bool = False) -> None:
        syms = {}
        for st in self.states.values():
            pos = st.position
            syms[st.symbol] = {
                "product_id": st.product.id,
                "contract_value": st.product.contract_value,
                "tick_size": st.product.tick_size,
                "mark": st.mark,
                "position_size": pos.size if pos else None,
                "entry_price": pos.entry_price if pos else None,
                "stop_price": st.stop_order.stop_price if st.stop_order else None,
                "stop_order_id": st.stop_order.id if st.stop_order else None,
                "open_orders": len(st.open_orders),
                "naked": bool(pos and pos.size != 0 and st.stop_order is None),
                "last_bar_open_s": st.last_bar_open_s,
                "last_error": st.last_error,
            }
        atomic_write_json(self.cfg.health_path, {
            "ts": self.now_s(),
            "mode": self.cfg.mode,
            "strategy": self.cfg.strategy,
            "equity_usd": self.equity,
            "kill_state": self.kill_state,
            "kill_flag": self.kill_flag_set(),
            "entries_enabled": self.entries_enabled and not stopped,
            "stopped": stopped,
            "loops": self.loops,
            "poll_s": self.cfg.poll_s,
            "risk": {
                "risk_frac": self.cfg.risk_frac,
                "max_contracts": self.cfg.max_contracts,
                "leverage": self.cfg.leverage,
                "daily_stop": getattr(self.guard, "daily_stop", None),
                "flatten_at": getattr(self.guard, "flatten_at", None),
                "drawdown_lock": getattr(self.guard, "drawdown_lock", None),
            },
            "symbols": syms,
        })
