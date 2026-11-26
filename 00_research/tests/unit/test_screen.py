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
