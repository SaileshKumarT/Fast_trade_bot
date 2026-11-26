import subprocess
from pathlib import Path

import numpy as np
import pytest

from deltabot.research import stats as S
from deltabot.research.trials import TrialLog

STEP = Path(__file__).resolve().parents[2]


@pytest.mark.unit
def test_dsr_reported_with_trial_count():
    rng = np.random.default_rng(0)
    x = rng.normal(0.08, 1.0, 300)
    one = S.deflated_sharpe(x, n_trials=1)
    many = S.deflated_sharpe(x, n_trials=9)
    lots = S.deflated_sharpe(x, n_trials=1000)
    for d in (one, many, lots):
        assert {"dsr", "sr", "sr0", "n_trials", "T"} <= set(d)
    assert many["n_trials"] == 9 and one["sr0"] == 0.0
    assert one["dsr"] > many["dsr"] > lots["dsr"]  # more trials, more deflation
    assert S.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert S.bonferroni([0.01, 0.5]) == [0.02, 1.0]


@pytest.mark.unit
def test_pbo_cscv_reported():
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 1, (1600, 9))
    r = S.pbo_cscv(noise, 16)
    assert r["n_partitions"] == 16 and r["n_combinations"] == 12870 and r["n_variants"] == 9
    assert 0.25 <= r["pbo"] <= 0.75  # pure noise: selection is a coin flip
    good = noise.copy()
    good[:, 4] += 0.3  # one variant truly better everywhere
    assert S.pbo_cscv(good, 16)["pbo"] < 0.05


@pytest.mark.unit
def test_trials_started_row_written_before_run_orphans_counted(tmp_path, fake_git):
    log = TrialLog(tmp_path / "trials.jsonl", git=fake_git)
    ids = log.start([{"spec_hash": "s", "param_hash": "p1", "dataset_hash": "d"},
                     {"spec_hash": "s", "param_hash": "p2", "dataset_hash": "d"}])
    # the run "crashes" before finishing p2: its started row still counts
    log.finish({ids[0]: {"ok": True}})
    assert log.orphans() == [ids[1]]
    assert log.trial_count() == 2
    log.verify()


@pytest.mark.unit
def test_hypothesis_md_predates_first_trial():
    def first_commit_ts(path):
        out = subprocess.run(["git", "-C", str(STEP), "log", "--format=%ct", "--diff-filter=A", "--", path],
                             capture_output=True, text=True, check=True).stdout.split()
        return int(out[-1]) if out else None

    hyp = first_commit_ts("HYPOTHESIS.md")
    assert hyp is not None, "HYPOTHESIS.md is not committed"
    trials = first_commit_ts("trials.jsonl")
    if trials is not None:
        assert hyp <= trials
    log = STEP / "trials.jsonl"
    if log.exists():
        import json

        first = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
        ts = subprocess.run(["git", "-C", str(STEP), "log", "-1", "--format=%ct", first["git_sha"]],
                            capture_output=True, text=True, check=True).stdout.strip()
        assert hyp <= int(ts)  # the first trial ran on a commit that already contained HYPOTHESIS.md
        assert subprocess.run(["git", "-C", str(STEP), "merge-base", "--is-ancestor",
                               subprocess.run(["git", "-C", str(STEP), "log", "-1", "--format=%H", "--diff-filter=A",
                                               "--", "HYPOTHESIS.md"], capture_output=True, text=True,
                                              check=True).stdout.strip(), first["git_sha"]]).returncode == 0
