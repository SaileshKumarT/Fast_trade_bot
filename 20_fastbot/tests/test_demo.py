from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from deltabot.fastbot.dashboard import build_snapshot
from deltabot.fastbot.demo import seed_demo

NOW = 1_795_728_000


def test_demo_is_labelled_and_self_consistent(tmp_path: Path) -> None:
    m = seed_demo(tmp_path, NOW)
    try:
        for i in range(1, 60):
            m.step(NOW + 3 * i)
    finally:
        m.close()
    snap = build_snapshot(tmp_path, now_s=NOW + 180)
    assert snap["demo"] is True and snap["liveness"]["state"] == "running"
    assert set(snap["candles"]) == {"BTCUSD", "ETHUSD"} and len(snap["candles"]["BTCUSD"]) == 500
    assert snap["trades"] and snap["orders"] and snap["events"] and len(snap["equity"]) > 100
    cids = [o["cid"] for o in snap["orders"]]
    assert len(cids) == len(set(cids))  # cids are never reused, even in the simulator
    for sym, h in snap["health"]["symbols"].items():
        if h["position_size"]:
            assert h["stop_price"] is not None and h["naked"] is False, sym  # every position is protected
    assert all(t["pnl_usd"] is not None for t in snap["trades"] if t["exit_ts"] is not None)


def test_demo_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        seed_demo(d, NOW).close()
    bars = [json.loads((d / "chart" / "BTCUSD_1h.json").read_text()) for d in (a, b)]
    assert bars[0] == bars[1]
    pnl = [[t["pnl_usd"] for t in build_snapshot(d, now_s=NOW)["trades"]] for d in (a, b)]
    assert pnl[0] == pnl[1]
    assert Decimal(build_snapshot(a, now_s=NOW)["health"]["equity_usd"]) > 0


def test_demo_writes_only_inside_its_directory(tmp_path: Path) -> None:
    d = tmp_path / "demo"
    seed_demo(d, NOW).close()
    outside = {p for p in tmp_path.iterdir() if p != d}
    assert outside == set()
    assert {p.name for p in d.iterdir()} >= {"fastbot.db", "health.json", "fastbot_guard.json", "chart"}
