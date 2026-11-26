"""Pipeline validation and overfitting (stat marker; T§5.4-§5.6, G18). Run: pytest -m stat tests/stat.

Each test records its measured numbers in reports/stat_tests.json (deterministic seeds) for R2 admissibility.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from deltabot.research import stats as S
from deltabot.research.screen import S1Params
from deltabot.research.synth import planted

OUT = Path(__file__).resolve().parents[2] / "reports" / "stat_tests.json"


def _record(name, payload):
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d[name] = payload
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


@pytest.mark.stat
@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_pipeline_false_positive_rate_le_5pct():
    res = S.pipeline_fpr(200, seed=0)
    _record("pipeline_fpr", res)
    assert res["fpr"] <= 0.05 + 0.03, res


@pytest.mark.stat
@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_pipeline_power_ge_80pct_planted_edge():
    res = S.pipeline_power(200, seed=0)
    _record("pipeline_power", res)
    assert res["power"] >= 0.80, res


@pytest.mark.stat
@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_shuffled_time_permutation_pvalue_reported():
    data = [planted(8000, 0.005, 31, strength=0.0, symbol="BTCUSD", p0=40_000.0),
            planted(8000, 0.007, 32, strength=0.0, symbol="ETHUSD", p0=2_300.0)]
    res = S.shuffled_pvalue(data, S1Params(), n=200, seed=1)
    _record("shuffled_time_synthetic", res)
    assert res["n"] == 200 and 0.0 < res["p_value"] <= 1.0
    assert res["shuffled_median"] <= 0.0, "shuffled-time expectancy after costs must centre <= 0"
    assert np.isfinite(res["real_mean_r"])
