import datetime as dt

import numpy as np
import pandas as pd
import pytest

from deltabot.research.screen import S1Params
from deltabot.research.synth import T0, planted
from deltabot.research.trials import DirtyTree, TrialLog
from deltabot.research.walkforward import GRID, grid_params, quarter_windows, run_walkforward

DAY = 86400


def _s(d):
    return int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.UTC).timestamp())


@pytest.fixture(scope="module")
def data():
    n = (_s("2025-07-01") - T0) // 3600  # 2024-01-01 .. 2025-06-30: two test quarters
    return [planted(n, 0.006, 21, strength=0.1, symbol="BTCUSD"),
            planted(n, 0.008, 22, strength=0.1, symbol="ETHUSD", p0=3000.0)]


@pytest.mark.unit
def test_windows_12m_train_3m_test_non_overlapping_tests():
    ws = quarter_windows(_s("2026-05-26"))
    assert [w.label() for w in ws] == ["2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01", "2026-01-01",
                                       "2026-04-01"]
    for w in ws:
        assert w.train_end == w.test_start
        start = dt.datetime.fromtimestamp(w.train_start, dt.UTC)
        test = dt.datetime.fromtimestamp(w.test_start, dt.UTC)
        assert (test.year - start.year) * 12 + test.month - start.month == 12
    for a, b in zip(ws, ws[1:]):
        assert a.test_end == b.test_start  # contiguous, non-overlapping
        assert a.test_end - a.test_start <= 92 * DAY
    assert ws[-1].test_end == _s("2026-05-26")  # clipped at the holdout cutoff
    with pytest.raises(ValueError):
        quarter_windows(_s("2026-01-01"), first_test="2025-02-01")


@pytest.mark.unit
def test_grid_at_most_3_params_by_3_values():
    ps = grid_params()
    assert len(ps) == 9 and len(GRID) <= 3 and all(len(v) <= 3 for v in GRID.values())
    assert len({(p.donchian_n, p.trail_k) for p in ps}) == 9
    with pytest.raises(ValueError):
        grid_params({"donchian_n": [12, 24, 48, 96]})
    with pytest.raises(ValueError):
        grid_params({"a": [1], "b": [1], "c": [1], "d": [1]})


@pytest.mark.unit
def test_every_run_appended_with_spec_param_dataset_git_hashes(tmp_path, fake_git, data):
    log = TrialLog(tmp_path / "trials.jsonl", git=fake_git)
    res = run_walkforward(data, spec_hash="s" * 64, dataset_hash="d" * 64, trials=log, mode="fast")
    rows = log.rows()
    started = [r for r in rows if r["kind"] == "started"]
    finished = [r for r in rows if r["kind"] == "finished"]
    assert len(started) == 9 and len(finished) == 9 and log.trial_count() == 9
    for r in started:
        assert r["spec_hash"] == "s" * 64 and r["dataset_hash"] == "d" * 64
        assert len(r["param_hash"]) == 64 and r["git_sha"] == "f" * 40 and r["clean_tree"] is True
    assert rows.index(started[-1]) < rows.index(finished[0])  # started rows precede any result
    log.verify()
    assert not log.orphans()
    assert len(res.oos) > 0


@pytest.mark.unit
def test_dirty_tree_refuses_to_run(tmp_path, data, monkeypatch):
    class Dirty:
        def head_sha(self):
            return "f" * 40

        def is_clean(self):
            return False

        def commit_paths(self, paths, message):
            raise AssertionError("must not write")

    import deltabot.research.walkforward as wf

    called = []
    monkeypatch.setattr(wf, "screen", lambda *a, **k: called.append(1))
    log = TrialLog(tmp_path / "trials.jsonl", git=Dirty())
    with pytest.raises(DirtyTree):
        run_walkforward(data, spec_hash="s" * 64, dataset_hash="d" * 64, trials=log)
    assert not called and not (tmp_path / "trials.jsonl").exists()


@pytest.mark.unit
def test_selection_never_reads_test_window(data):
    res = run_walkforward(data, spec_hash="s" * 64, dataset_hash="d" * 64, trials=None, mode="strict")
    for w in res.windows:
        sel = [e for e in res.loader_log if e["tag"] == "select" and e["window"] == w.label()]
        assert sel and all(e["last_close"] <= w.train_end for e in sel)
    # perturbing everything after the first train end changes nothing about the first selection
    w0 = res.windows[0]
    wild = []
    for d in data:
        b = d.bars1h.copy()
        after = b["time"] >= w0.train_end
        rng = np.random.default_rng(0)
        scale = np.exp(np.cumsum(rng.normal(0, 0.02, after.sum())))
        for c in ("open", "high", "low", "close"):
            b.loc[after, c] = b.loc[after, c].to_numpy() * scale
        from deltabot.research.synth import make_symbol

        wild.append(make_symbol(b, d.symbol))
    res2 = run_walkforward(wild, spec_hash="s" * 64, dataset_hash="d" * 64, trials=None, mode="strict")
    assert res2.selections[w0.label()] == res.selections[w0.label()]
    assert res2.train_scores[w0.label()] == res.train_scores[w0.label()]
    # fast mode (used by the stat tests) is identical to strict mode
    fast = run_walkforward(data, spec_hash="s" * 64, dataset_hash="d" * 64, trials=None, mode="fast")
    assert fast.selections == res.selections
    pd.testing.assert_frame_equal(fast.oos, res.oos)
    assert fast.train_scores == res.train_scores
