import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st


@st.composite
def any_frames(draw):
    """Possibly-invalid OHLC frames (QA must flag, never fix)."""
    n = draw(st.integers(1, 60))
    vals = st.floats(1.0, 1e6, allow_nan=False)
    o = draw(st.lists(vals, min_size=n, max_size=n))
    h = draw(st.lists(vals, min_size=n, max_size=n))
    lo = draw(st.lists(vals, min_size=n, max_size=n))
    c = draw(st.lists(vals, min_size=n, max_size=n))
    v = draw(st.lists(st.floats(0, 1e6), min_size=n, max_size=n))
    steps = draw(st.lists(st.sampled_from([0, 3600, 3600, 3600, 7200]), min_size=n, max_size=n))
    t = 1_700_000_000 - 1_700_000_000 % 3600 + np.cumsum(steps).astype("int64")
    return pd.DataFrame({"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": v})


@pytest.mark.property
@pytest.mark.pre
@given(any_frames())
def test_qa_never_mutates_ohlc(df):
    from deltabot.research.qa import qa_report

    before = df.copy(deep=True)
    rep = qa_report(df, res_s=3600)
    pd.testing.assert_frame_equal(df, before)
    # the report carries flags only: time + boolean columns, never price columns
    assert set(rep.flags.columns) - {"time"} <= set(rep.FLAG_COLUMNS)
    assert all(rep.flags[c].dtype == bool for c in rep.FLAG_COLUMNS)
    pd.testing.assert_series_equal(rep.flags["time"].reset_index(drop=True), before["time"].reset_index(drop=True))
