"""Command line for the fast-track bot (20_fastbot/CLAUDE.md, "C: runtime").

    python -m deltabot.fastbot run [--mode dry|live] [--strategy s1|exerciser] [--symbols A,B] [--config PATH]
    python -m deltabot.fastbot status
    python -m deltabot.fastbot kill [--flatten] [--unlock --reason TEXT] [--record-deposit USD]
    python -m deltabot.fastbot test-trade --symbol SOLUSD --yes
    python -m deltabot.fastbot dashboard [--port 8765] [--offline | --demo]

Only ``deltabot.foundation.config.load_settings`` reads ``.env``. ``dry`` is the default mode.
``kill`` talks to REST directly and works while the bot is stopped; it also drops ``var/kill.flag``, which a
running bot honours by refusing new entries.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .dashboard import bot_liveness
from .journal import Journal, load_last_run_id, save_last_run_id
from .runner import atomic_write_json

__all__ = ["main"]

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "demo.toml"
KILL_FLAG = "kill.flag"
GUARD_FILE = "fastbot_guard.json"
DB_FILE = "fastbot.db"

log = logging.getLogger("deltabot.fastbot.cli")
_sleep: Callable[[float], None] = time.sleep
_clock: Callable[[], float] = time.time


# ---------------------------------------------------------------------- wiring (patched in tests)
def _load(config: Path) -> Any:
    from deltabot.foundation.config import load_settings

    env_file = config.resolve().parent.parent / ".env"
    return load_settings(config, env_file if env_file.is_file() else None)


def _make_rest(settings: Any) -> Any:
    from .exchange import DeltaRest

    return DeltaRest(
        settings.rest_url,
        settings.api_key.get_secret_value(),
        settings.api_secret.get_secret_value(),
        user_agent=settings.user_agent,
    )


def _make_guard(settings: Any) -> Any:
    from .risk import DailyGuard

    r = settings.risk
    return DailyGuard(Path(settings.paths.var_dir) / GUARD_FILE, r.daily_stop, r.flatten_at, r.drawdown_lock)


def _setup_logging(settings: Any) -> None:
    from deltabot.foundation.logging_setup import configure_logging

    log_dir = Path(settings.paths.var_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(log_dir / "fastbot.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    configure_logging(
        "INFO",
        False,
        log_dir,
        secrets=[settings.api_key.get_secret_value(), settings.api_secret.get_secret_value()],
        extra_handlers=[fh],
    )


def _make_cids(settings: Any) -> Any:
    from deltabot.foundation.ids import CidGenerator, new_run_id

    var_dir = Path(settings.paths.var_dir)
    run_id = new_run_id(load_last_run_id(var_dir), int(_clock()))
    save_last_run_id(var_dir, run_id)
    return CidGenerator(settings.bot_tag, run_id, 0)


def _journal(settings: Any) -> Journal:
    return Journal(Path(settings.paths.var_dir) / DB_FILE)


def _out(msg: str) -> None:
    print(msg, flush=True)


def _send_logged(journal: Journal, cids: Any, kind: str, symbol: str, fn: Callable[[str], Any], **kw: Any) -> Any:
    """Journal the cid first, then send once (never retried)."""
    cid = cids.next()
    journal.order_intent(cid, int(_clock()), symbol, kw.get("side"), kw.get("size"), kind,
                         kw.get("limit_price"), kw.get("stop_price"), {"source": "cli"})
    _out(f"  -> {kind} {symbol} cid={cid} {json.dumps({k: str(v) for k, v in kw.items()})}")
    try:
        order = fn(cid)
    except Exception as exc:
        if kind == "close" and getattr(exc, "code", None) == "no_position_for_reduce_only":
            journal.order_result(cid, "already_flat", None, {"code": "no_position_for_reduce_only"})
            _out("  <- close: already flat")
            return None
        journal.order_result(cid, "error", None, {"error": repr(exc), "code": getattr(exc, "code", None)})
        _out(f"  !! {kind} failed: {exc!r}")
        raise
    journal.order_result(cid, getattr(order, "state", "sent"), getattr(order, "id", None), order)
    _out(f"  <- {kind} ok: id={getattr(order, 'id', None)} state={getattr(order, 'state', None)}")
    return order


# ---------------------------------------------------------------------- commands
def cmd_run(args: argparse.Namespace) -> int:
    from .runner import Runner, RunnerConfig

    settings = _load(args.config)
    _setup_logging(settings)
    var_dir = Path(settings.paths.var_dir)
    if args.strategy == "exerciser":
        symbols = tuple(args.symbols.split(",")) if args.symbols else (settings.exerciser_symbol,)
    else:
        symbols = tuple(args.symbols.split(",")) if args.symbols else tuple(settings.symbols)
    cfg = RunnerConfig(
        mode=args.mode,
        strategy=args.strategy,
        symbols=symbols,
        leverage=settings.risk.leverage,
        risk_frac=settings.risk.risk_per_trade,
        max_contracts=settings.risk.max_contracts_per_position,
        poll_s=args.poll_s,
        naked_flatten_after_s=float(settings.safety.naked_flatten_after_s),
        health_path=var_dir / "health.json",
        kill_flag_path=var_dir / KILL_FLAG,
        chart_dir=var_dir / "chart",
    )
    ex_params = None
    if args.strategy == "exerciser" and args.hold_minutes is not None:
        from .strategy import ExerciserParams

        ex_params = ExerciserParams(hold_minutes=args.hold_minutes)
    _out(f"fastbot run mode={cfg.mode} strategy={cfg.strategy} symbols={','.join(symbols)}"
         + ("  (DRY: no order writes are sent)" if cfg.mode == "dry" else "  (LIVE order writes on DEMO)"))
    rest = _make_rest(settings)
    journal = _journal(settings)
    try:
        runner = Runner(rest, journal, _make_guard(settings), _make_cids(settings), cfg, ex_params=ex_params)
        runner.run()
    finally:
        journal.close()
        rest.close()
    _out("fastbot stopped; positions and stops were left in place")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    settings = _load(args.config)
    var_dir = Path(settings.paths.var_dir)
    rest = _make_rest(settings)
    try:
        _out(f"equity_usd: {rest.get_equity_usd()}")
        guard = _make_guard(settings)
        _out(f"kill_state: {guard.state}   kill.flag: {(var_dir / KILL_FLAG).exists()}")
        for sym in (*settings.symbols, settings.exerciser_symbol):
            p = rest.get_product(sym)
            pos = rest.get_position(p.id)
            _out(f"{sym}: mark={rest.get_mark_price(sym)} position={pos.size} entry={pos.entry_price}")
            for o in rest.get_open_orders(p.id):
                _out(f"    order id={o.id} cid={o.client_order_id} {o.side} {o.size} type={o.order_type}"
                     f" stop_type={o.stop_order_type} limit={o.limit_price} stop={o.stop_price} state={o.state}")
    finally:
        rest.close()
    health_data = _read_health(var_dir)
    _out(f"bot: {bot_liveness(health_data, int(_clock()))}")
    if health_data:
        _out(f"health.json (last snapshot): {json.dumps(health_data, indent=1)}")
    db = var_dir / DB_FILE
    if db.exists():
        j = Journal(db)
        try:
            for o in reversed(j.recent("orders", 10)):
                _out(f"journal order {o['cid']} {o['symbol']} {o['kind']} {o['side']} {o['size']} {o['state']}")
        finally:
            j.close()
    return 0


def _read_health(var_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((var_dir / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _mark_health_stopped(var_dir: Path, note: str) -> None:
    """Make health.json say the bot is stopped, so status/dashboard never show a stale 'running' snapshot."""
    data = _read_health(var_dir)
    if not data:
        return
    data.update(stopped=True, entries_enabled=False, kill_flag=True, note=note, ts=int(_clock()))
    atomic_write_json(var_dir / "health.json", data)


def _journal_trade_exit(journal: Journal, rest: Any, sym: str, contract_value: Decimal, reason: str) -> None:
    """Close the journal's open trade for ``sym`` at the current mark (approximate, like the runner)."""
    t = journal.open_trade_for(sym)
    if t is None:
        return
    mark = rest.get_mark_price(sym)
    signed = t["size"] if t["side"] == "buy" else -t["size"]
    pnl = None if t["entry_price"] is None else (mark - t["entry_price"]) * signed * contract_value
    journal.close_trade(t["id"], int(_clock()), mark, pnl, reason)
    _out(f"  journal: trade {t['id']} closed at ~{mark} pnl~{pnl}")


def cmd_kill(args: argparse.Namespace) -> int:
    settings = _load(args.config)
    var_dir = Path(settings.paths.var_dir)
    var_dir.mkdir(parents=True, exist_ok=True)
    flag = var_dir / KILL_FLAG
    guard = _make_guard(settings)
    if args.unlock:
        if not args.reason:
            _out("--unlock needs --reason TEXT")
            return 2
        guard.unlock(args.reason)
        flag.unlink(missing_ok=True)
        _out(f"unlocked ({args.reason}); kill.flag removed; kill_state={guard.state}")
        return 0
    if args.record_deposit is not None:
        guard.record_deposit(args.record_deposit)
        _out(f"recorded deposit {args.record_deposit} USD")
        if not args.flatten:
            return 0
    flag.write_text(f"killed at {int(_clock())}\n", encoding="ascii")
    if args.flatten:
        guard.lock("kill --flatten")
    _mark_health_stopped(var_dir, "kill --flatten" if args.flatten else "kill")
    _out(f"kill.flag written ({flag}); a running bot stops entering. kill_state={guard.state}")
    if not args.flatten:
        return 0
    rest = _make_rest(settings)
    journal = _journal(settings)
    cids = _make_cids(settings)
    rc = 0
    try:
        for sym in (*settings.symbols, settings.exerciser_symbol):
            try:
                p = rest.get_product(sym)
                pos = rest.get_position(p.id)
                _out(f"{sym}: position={pos.size}")
                rest.cancel_all(p.id, include_stops=False)
                if pos.size != 0:
                    _send_logged(journal, cids, "close", sym,
                                 lambda cid, p=p, pos=pos: rest.close_position(p.id, pos.size, cid),
                                 side="sell" if pos.size > 0 else "buy", size=abs(pos.size))
                    after = rest.get_position(p.id)
                    if after.size != 0:
                        _out(f"  !! {sym} still has position {after.size}; stops kept in place")
                        rc = 1
                        continue
                    _journal_trade_exit(journal, rest, sym, p.contract_value, "kill_flatten")
                rest.cancel_all(p.id, include_stops=True)
                _out(f"  {sym}: flat, orders cancelled")
            except Exception as exc:
                _out(f"  !! {sym}: {exc!r}")
                rc = 1
        journal.event(int(_clock()), "CRITICAL", "kill_flatten", {"rc": rc})
    finally:
        journal.close()
        rest.close()
    return rc


def cmd_test_trade(args: argparse.Namespace) -> int:
    if not args.yes:
        _out("test-trade places a REAL order on the demo exchange; re-run with --yes to confirm")
        return 2
    from decimal import ROUND_CEILING, ROUND_FLOOR

    settings = _load(args.config)
    _setup_logging(settings)
    rest = _make_rest(settings)
    journal = _journal(settings)
    cids = _make_cids(settings)
    try:
        _out(f"[1] auth: equity_usd={rest.get_equity_usd()}")
        p = rest.get_product(args.symbol)
        _out(f"[2] product {p.symbol} id={p.id} tick={p.tick_size} contract_value={p.contract_value}")
        rest.set_leverage(p.id, settings.risk.leverage)
        _out(f"[3] leverage set to {settings.risk.leverage}")
        mark = rest.get_mark_price(args.symbol)
        tick = p.tick_size
        cap = (mark * Decimal("1.002") / tick).to_integral_value(rounding=ROUND_CEILING) * tick
        stop = (mark * Decimal("0.99") / tick).to_integral_value(rounding=ROUND_FLOOR) * tick
        _out(f"[4] mark={mark}: buy 1 IOC at <= {cap}, stop {stop}")
        _send_logged(journal, cids, "entry", args.symbol,
                     lambda cid: rest.place_entry(p.id, "buy", 1, cap, stop, cid),
                     side="buy", size=1, limit_price=cap, stop_price=stop)
        _sleep(2)
        pos = rest.get_position(p.id)
        orders = rest.get_open_orders(p.id)
        _out(f"[5] position={pos.size} entry={pos.entry_price}; open orders={len(orders)}")
        for o in orders:
            _out(f"    id={o.id} {o.side} {o.size} stop_type={o.stop_order_type} stop={o.stop_price} "
                 f"reduce_only={o.reduce_only} state={o.state}")
        if pos.size == 0:
            _out("[!] not filled (IOC); nothing to close")
            rest.cancel_all(p.id, include_stops=True)
            return 1
        if not any(o.stop_order_type for o in orders):
            _out("[!] no stop found: placing a reduce-only stop now")
            _send_logged(journal, cids, "stop", args.symbol,
                         lambda cid: rest.place_stop(p.id, "sell", pos.size, stop, cid),
                         side="sell", size=pos.size, stop_price=stop)
        _out(f"[6] holding {args.hold_s} s ...")
        _sleep(args.hold_s)
        _send_logged(journal, cids, "close", args.symbol,
                     lambda cid: rest.close_position(p.id, pos.size, cid), side="sell", size=pos.size)
        _sleep(2)
        after = rest.get_position(p.id)
        _out(f"[7] position after close={after.size}")
        if after.size == 0:
            rest.cancel_all(p.id, include_stops=True)
            _out("[8] remaining orders cancelled; test trade done")
            return 0
        _out("[!] position still open; stop left in place. Use `kill --flatten`.")
        return 1
    finally:
        journal.close()
        rest.close()


def cmd_dashboard(args: argparse.Namespace) -> int:
    from .dashboard import serve

    if not args.demo:
        market = None
        if not args.offline:
            from .market import MarketFeed, demo_rest_url

            market = MarketFeed(demo_rest_url(args.config))  # public endpoints only; never reads .env
        serve(args.var_dir, args.port, market)
        return 0
    import tempfile

    from .demo import start_demo

    with tempfile.TemporaryDirectory(prefix="fastbot-demo-") as tmp:
        market, stop = start_demo(Path(tmp), time.time)
        _out("DEMO: simulated data in a temporary directory; no exchange, no keys, nothing real is touched.")
        try:
            serve(Path(tmp), args.port)
        finally:
            stop.set()
            with market.lock:
                market.close()
    return 0


# ---------------------------------------------------------------------- parser
def _decimal(v: str) -> Decimal:
    try:
        d = Decimal(v)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError(f"not a number: {v!r}") from exc
    if not d.is_finite() or d <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return d


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m deltabot.fastbot", description="deltabot fast-track v0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def with_config(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        return p

    r = with_config(sub.add_parser("run", help="run the bot (dry by default)"))
    r.add_argument("--mode", choices=["dry", "live"], default="dry")
    r.add_argument("--strategy", choices=["s1", "exerciser"], default="s1")
    r.add_argument("--symbols", default=None, help="comma separated; default from config")
    r.add_argument("--poll-s", type=float, default=15.0)
    r.add_argument("--hold-minutes", type=int, default=None, help="exerciser hold time (default 15)")
    r.set_defaults(fn=cmd_run)

    with_config(sub.add_parser("status", help="position, orders, equity, kill state")).set_defaults(fn=cmd_status)

    k = with_config(sub.add_parser("kill", help="stop entries; optionally flatten (works with the bot stopped)"))
    k.add_argument("--flatten", action="store_true")
    k.add_argument("--unlock", action="store_true")
    k.add_argument("--reason", default=None)
    k.add_argument("--record-deposit", type=_decimal, default=None, metavar="USD")
    k.set_defaults(fn=cmd_kill)

    t = with_config(sub.add_parser("test-trade", help="1-contract entry with stop, wait, close"))
    t.add_argument("--symbol", default="SOLUSD")
    t.add_argument("--yes", action="store_true")
    t.add_argument("--hold-s", type=float, default=60.0)
    t.set_defaults(fn=cmd_test_trade)

    d = sub.add_parser("dashboard", help="read-only page on 127.0.0.1")
    d.add_argument("--port", type=int, default=8765)
    d.add_argument("--var-dir", type=Path, default=PROJECT_ROOT / "var")
    d.add_argument("--demo", action="store_true", help="serve simulated data (no bot, no keys) to explore the UI")
    d.add_argument("--offline", action="store_true", help="do not fetch public market data from the demo exchange")
    d.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="read only for rest_url (never .env)")
    d.set_defaults(fn=cmd_dashboard)
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from .exchange import DeltaError

    try:
        return int(args.fn(args))
    except DeltaError as e:
        if e.code == "ip_not_whitelisted_for_api_key":
            ip = e.body.get("error", {}).get("context", {}).get("client_ip") if isinstance(e.body, dict) else None
            _out(f"FATAL: this machine's IP ({ip}) is not whitelisted for the demo API key.")
            _out("Add it at https://demo.delta.exchange -> Account -> API Keys, then rerun.")
            return 2
        _out(f"FATAL: exchange error {e.code} (HTTP {e.http_status})")
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
