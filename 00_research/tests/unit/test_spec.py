import re

import pytest

from deltabot.research.spec import R3_PATH, SPEC_PATH, recorded_hash, rule_ids, spec_hash, spec_text, spec_version

MANDATORY = {
    "bar source of every input": r"Bar source of every input",
    "MARK series named": r"MARK:<SYM>",
    "entry long (short mirrors)": r"Entry \(long; short mirrors\)",
    "donchian prior N, grid": r"prior\*\* N closed 1h bars.*\{24, 48, 96\}",
    "4h EMA(50) regime": r"EMA\(50\) of 4h closes",
    "ATR percentile gate": r"10th and 90th\s+percentiles",
    "tick-rounded comparisons": r"Tick-rounded comparisons",
    "tie case close == level": r"`close == level` is \*\*not\*\*",
    "initial stop 2.5 ATR mark-triggered": r"2\.5 \* ATR.*\n?.*triggered on mark price",
    "chandelier 3 ATR tighter only, bar close": r"Chandelier trail.*tighter only.*on bar close only",
    "exit opposite donchian N/2": r"Opposite Donchian exit",
    "exit regime flip": r"Regime flip exit",
    "exit max hold 10 days": r"Max hold.*10 days",
    "entry_price_cap 0.25 ATR": r"`entry_price_cap`.*0\.25 \* ATR",
    "no take-profit": r"No take-profit leg",
    "funding guard 10 min nfr": r"Funding guard.*10 minutes before the next funding time",
    "dirty/flagged bar rule": r"Dirty/flagged bar rule.*no entry decision.*last clean",
    "orphan policy": r"Orphan position.*2 x ATR.*24 h.*Block new entries",
    "decision timing and fill rule G9": r"Decision timing.*\n?.*Fill rule.*next bar open \+ 2 bp",
    "EMA seeding rule": r"EMA seeding rule",
    "percentile tie rule": r"percentile tie rule",
    "warm-up length": r"Warm-up.*1441 1h bars",
    "cost hurdle taker entry + taker stop": r"Cost hurdle.*taker entry and a taker stop exit",
    "gap stop rule": r"worse of stop and bar open, plus 0\.1%",
}


@pytest.mark.unit
def test_s1_spec_has_every_mandatory_field():
    text = spec_text()
    flat = re.sub(r"\s+", " ", text)
    missing = [k for k, pat in MANDATORY.items()
               if not (re.search(pat, text, re.S | re.I) or re.search(pat, flat, re.S | re.I))]
    assert not missing, missing
    ids = rule_ids()
    assert len(ids) == len(set(ids)) and len(ids) >= 30
    assert ids == sorted(ids)
    assert re.fullmatch(r"\d+\.\d+\.\d+", spec_version())


@pytest.mark.unit
def test_spec_hash_matches_recorded():
    assert SPEC_PATH.exists() and R3_PATH.exists()
    assert spec_hash() == recorded_hash()
