import json

import pytest


class FakeGit:
    def __init__(self, clean=True):
        self.clean = clean
        self.commits = []

    def head_sha(self):
        return "f" * 40

    def is_clean(self):
        return self.clean

    def commit_paths(self, paths, message):
        self.commits.append((tuple(str(p) for p in paths), message))


@pytest.mark.unit
@pytest.mark.pre
def test_trials_log_is_append_only_hash_chain(tmp_path):
    from deltabot.research.trials import TrialLog, TrialLogCorrupt

    path = tmp_path / "trials.jsonl"
    git = FakeGit()
    log = TrialLog(path, git=git)
    for i in range(3):
        log.append({"kind": "note", "i": i})
    rows = log.rows()
    assert [r["i"] for r in rows] == [0, 1, 2]
    assert rows[0]["prev_sha256"] == "0" * 64
    assert rows[1]["prev_sha256"] != rows[2]["prev_sha256"]
    log.verify()
    assert len(git.commits) == 3  # committed on every append
    # tamper with the middle row -> chain breaks
    lines = path.read_text(encoding="utf-8").splitlines()
    d = json.loads(lines[1]); d["i"] = 99
    lines[1] = json.dumps(d, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(TrialLogCorrupt):
        TrialLog(path, git=git).verify()


@pytest.mark.unit
def test_trials_started_row_written_before_run_orphans_counted(tmp_path):
    from deltabot.research.trials import TrialLog

    log = TrialLog(tmp_path / "t.jsonl", git=FakeGit())
    base = {"spec_hash": "s" * 64, "dataset_hash": "d" * 64}
    (r1,) = log.start([{**base, "param_hash": "p1"}])
    assert log.rows()[-1]["kind"] == "started"  # written before the run does anything
    log.finish({r1: {"t": 1.0}})
    (r2,) = log.start([{**base, "param_hash": "p2"}])  # crashes: never finished
    assert log.orphans() == [r2]
    assert log.trial_count() == 2
    log.start([{**base, "param_hash": "p1"}])  # same triple again is not a new trial
    assert log.trial_count() == 2
    for r in log.rows():
        if r["kind"] == "started":
            assert {"spec_hash", "param_hash", "dataset_hash", "git_sha", "clean_tree"} <= set(r)


@pytest.mark.unit
def test_trials_refuse_dirty_tree(tmp_path):
    from deltabot.research.trials import DirtyTree, TrialLog

    log = TrialLog(tmp_path / "t.jsonl", git=FakeGit(clean=False))
    with pytest.raises(DirtyTree):
        log.start([{"spec_hash": "s", "param_hash": "p", "dataset_hash": "d"}])
    assert log.rows() == []
