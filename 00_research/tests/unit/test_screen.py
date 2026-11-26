import csv
from pathlib import Path

import pytest

FIX = Path(__file__).resolve().parents[1] / "fixtures"


def _funding(s):
    out = []
    for item in filter(None, s.split(";")):
        rate, px = item.split("@")
        out.append((float(rate), float(px)))
    return out


@pytest.mark.unit
@pytest.mark.pre
def test_screen_cost_model_handworked_example():
    from deltabot.research.screen import CostModel, price_trade

    rows = list(csv.DictReader(open(FIX / "screen_cost_handworked.csv", encoding="utf-8")))
    assert len(rows) == 10
    cm = CostModel()
    for r in rows:
        res = price_trade(
            side=int(r["side"]), contracts=int(r["contracts"]), contract_value=float(r["cv"]),
            entry_open=float(r["entry_open"]), exit_kind=r["exit_kind"], exit_px=float(r["exit_px"]),
            exit_bar_open=float(r["bar_open"]) if r["bar_open"] else None,
            funding=_funding(r["funding"]), costs=cm,
        )
        for got, col in [(res.entry_price, "exp_entry_price"), (res.exit_price, "exp_exit_price"),
                         (res.gross, "exp_gross"), (res.fees, "exp_fees"),
                         (res.funding, "exp_funding"), (res.net, "exp_net")]:
            assert got == pytest.approx(float(r[col]), rel=1e-9, abs=1e-9), (r["id"], col)


# --------------------------------------------------------------------------- named screen tests
import ast  # noqa: E402
import math  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from deltabot.research.screen import (  # noqa: E402
    CostModel, S1Params, SymbolData, funding_guard_blocks, price_trade, screen_symbol, stop_fill,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "deltabot" / "research"
H = 3600


def _bars(closes, t0=1_700_006_400, res=H, spread=0.002):
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    hi = np.maximum(o, c) * (1 + spread)
    lo = np.minimum(o, c) * (1 - spread)
    return pd.DataFrame({"time": t0 + res * np.arange(len(c)), "open": o, "high": hi, "low": lo, "close": c})


def _agg4h(b1):
    g = (b1["time"] // (4 * H)) * (4 * H)
    a = b1.groupby(g).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
                          n=("close", "size"))
    a = a[a["n"] == 4].drop(columns="n").reset_index(names="time")
    return a


def _symbol(closes, funding_rate=0.0, flags=None):
    b1 = _bars(closes)
    fu = pd.DataFrame({"time": b1["time"], "close": funding_rate})
    return SymbolData("BTCUSD", b1, _agg4h(b1), fu, flags)


SMALL = S1Params(donchian_n=24, pct_window=48, ema_n=10, atr_n=14)


def _trend_series(n=900, seed=3):
    rng = np.random.default_rng(seed)
    r = rng.normal(0, 0.004, n)
    r[300:600] += 0.002  # a long up-trend
    return 50_000 * np.exp(np.cumsum(r))


@pytest.mark.unit
def test_taker_fee_0059pct_per_side():
    cm = CostModel(slippage=0.0)
    res = price_trade(side=1, contracts=10, contract_value=0.001, entry_open=50_000, exit_kind="signal",
                      exit_px=50_000, exit_bar_open=None, funding=[], costs=cm)
    assert res.fees == pytest.approx(2 * 0.00059 * 10 * 0.001 * 50_000)
    assert res.net == pytest.approx(-res.fees)


@pytest.mark.unit
def test_slippage_2bp_per_taker_fill():
    cm = CostModel(taker_fee=0.0)
    res = price_trade(side=-1, contracts=1, contract_value=0.01, entry_open=2000, exit_kind="signal",
                      exit_px=2000, exit_bar_open=None, funding=[], costs=cm)
    assert res.entry_price == pytest.approx(2000 * (1 - 0.0002))
    assert res.exit_price == pytest.approx(2000 * (1 + 0.0002))


@pytest.mark.unit
def test_gap_stop_fills_at_worse_of_stop_and_open_plus_10bp():
    cm = CostModel()
    assert stop_fill(100.0, 95.0, 1, cm) == pytest.approx(95.0 * 0.999)  # long, gapped down
    assert stop_fill(100.0, 101.0, 1, cm) == pytest.approx(100.0 * 0.9998)  # touched intrabar
    assert stop_fill(100.0, 106.0, -1, cm) == pytest.approx(106.0 * 1.001)  # short, gapped up
    assert stop_fill(100.0, 100.0, -1, cm) == pytest.approx(100.0 * 1.0002)  # open == stop: not a gap


@pytest.mark.unit
def test_funding_charged_to_paying_side_only():
    cm = CostModel()
    kw = dict(contracts=10, contract_value=0.001, entry_open=50_000, exit_kind="signal", exit_px=50_000,
              exit_bar_open=None, costs=cm)
    long_pos = price_trade(side=1, funding=[(0.01, 50_000)], **kw)
    short_pos = price_trade(side=-1, funding=[(0.01, 50_000)], **kw)
    assert long_pos.funding == pytest.approx(0.0001 * 10 * 0.001 * 50_000)
    assert short_pos.funding == 0.0  # receiving side is never credited
    assert price_trade(side=-1, funding=[(-0.02, 50_000)], **kw).funding == pytest.approx(0.0002 * 10 * 0.001 * 50_000)


@pytest.mark.unit
def test_integer_contracts_floor():
    d = _symbol(_trend_series())
    led = screen_symbol(d, SMALL)
    assert len(led) > 0
    for _, tr in led.iterrows():
        exact = SMALL.risk_frac * SMALL.equity / (SMALL.stop_k * tr["atr"] * d.cv)
        assert tr["contracts"] == math.floor(exact) and isinstance(tr["contracts"], (int, np.integer))
    # a tiny equity floors to zero contracts -> skipped, never rounded up
    tiny = S1Params(**{**SMALL.to_dict(), "equity": 1.0})
    led0 = screen_symbol(d, tiny)
    assert len(led0) == 0 and led0.attrs["skips_zero_size"] > 0


@pytest.mark.unit
def test_fill_reference_is_next_bar_open_capped_at_entry_price_cap():
    d = _symbol(_trend_series())
    led = screen_symbol(d, SMALL, CostModel())
    t = d.bars1h["time"].to_numpy()
    o = d.bars1h["open"].to_numpy()
    for _, tr in led.iterrows():
        j = int(np.searchsorted(t, tr["entry_time"]))
        assert tr["entry_time"] == tr["decision_time"]  # next bar opens at the decision time
        assert tr["entry_price"] == pytest.approx(o[j] * (1 + tr["side"] * 0.0002))
    # a cap of -inf (cap_k very negative) misses every entry
    never = S1Params(**{**SMALL.to_dict(), "cap_k": -100.0})
    led2 = screen_symbol(d, never)
    assert len(led2) == 0 and led2.attrs["misses"] == led2.attrs["signals"] > 0


@pytest.mark.unit
def test_no_decision_on_flagged_bar():
    closes = _trend_series()
    d = _symbol(closes)
    led = screen_symbol(d, SMALL)
    assert len(led) > 0
    flags = np.zeros(len(closes), bool)
    dec_idx = [int(np.searchsorted(d.bars1h["time"].to_numpy(), x - H)) for x in led["decision_time"]]
    flags[dec_idx] = True
    led2 = screen_symbol(_symbol(closes, flags=flags), SMALL)
    assert not set(led2["decision_time"]) & set(led["decision_time"])


@pytest.mark.unit
def test_funding_guard_10min_before_nfr():
    p = S1Params()
    nfr = 28800 * 1000
    assert funding_guard_blocks(nfr - 600, 1, 0.01, p)  # long pays positive rate, 10 min before
    assert funding_guard_blocks(nfr - 60, 1, 0.01, p)
    assert not funding_guard_blocks(nfr - 601, 1, 0.01, p)  # outside the window
    assert not funding_guard_blocks(nfr - 300, -1, 0.01, p)  # short receives -> allowed
    assert funding_guard_blocks(nfr - 300, -1, -0.01, p)  # short pays a negative rate
    assert not funding_guard_blocks(nfr, 1, 0.01, p)  # at the funding instant the next one is 8h away


@pytest.mark.unit
def test_screen_does_not_import_deltabot_strategy():
    tree = ast.parse((SRC / "screen.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("deltabot.strategy") for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("deltabot.strategy")
