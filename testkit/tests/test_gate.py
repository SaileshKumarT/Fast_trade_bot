"""Self-tests for the gate runner (testkit/CLAUDE.md "Gate runner", rulings C7 and C9).

Tool invocations go through an injected runner, so these tests need no ruff/mypy/pytest subprocesses.
Only the dirty-tree test uses real git, on a throw-away repository under tmp_path.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from deltabot.testkit import gate
from deltabot.testkit.gate import GateRefused, Proc, TestInfo, run_gate, scan_protected_skips, score_dump

pytestmark = pytest.mark.unit

REQUIRED_FIELDS = {
    "step",
    "utc",
    "git_sha",
    "git_clean",
    "python",
    "platform",
    "milestone",
    "passed",
    "checks",
    "counts_by_marker",
    "pending_fixture",
    "coverage",
    "mutation",
    "hypothesis",
    "performance",
    "red_flags",
    "testkit_self_test",
}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _fake_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    step = root / "01_foundation"
    (step / "src" / "deltabot" / "foundation").mkdir(parents=True)
    (step / "tests" / "unit").mkdir(parents=True)
    (root / "testkit" / "tests").mkdir(parents=True)
    (step / "pyproject.toml").write_text(
        '[project]\nname = "deltabot-foundation"\n'
        '[tool.deltabot]\npure = true\nmilestone = "M1"\n'
        'critical_modules = ["deltabot.foundation.numbers"]\n'
        "[tool.deltabot.gate]\ncritical_line_min = 100\nmutation_min = 90\n",
        encoding="utf-8",
    )
    (step / "src" / "deltabot" / "foundation" / "numbers.py").write_text("X = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("reports/junit/\nreports/gates/*.tmp\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def _tests_json(results: list[dict[str, object]]) -> str:
    return json.dumps({"tests": results})


STEP_RESULTS: list[dict[str, object]] = [
    {"nodeid": "t::a", "markers": ["unit"], "outcome": "passed", "duration": 0.01, "pending_until": None},
    {
        "nodeid": "t::b",
        "markers": ["property", "unit"],
        "outcome": "passed",
        "duration": 2.5,
        "pending_until": None,
    },
    {
        "nodeid": "t::c",
        "markers": ["inv", "pending_fixture", "skip", "unit"],
        "outcome": "skipped",
        "duration": 0.0,
        "pending_until": "M5",
    },
]
TESTKIT_RESULTS: list[dict[str, object]] = [
    {"nodeid": "k::a", "markers": ["unit"], "outcome": "passed", "duration": 0.01, "pending_until": None},
    {"nodeid": "k::b", "markers": ["unit"], "outcome": "failed", "duration": 0.01, "pending_until": None},
]
COVERAGE = {
    "files": {
        "01_foundation/src/deltabot/foundation/numbers.py": {
            "summary": {"num_statements": 10, "covered_lines": 10, "num_branches": 4, "covered_branches": 4}
        },
        r"testkit\src\deltabot\testkit\clocks.py": {  # another package: ignored
            "summary": {"num_statements": 10, "covered_lines": 1, "num_branches": 4, "covered_branches": 0}
        },
        "01_foundation/src/deltabot/foundation/io.py": {
            "summary": {"num_statements": 100, "covered_lines": 86, "num_branches": 0, "covered_branches": 0}
        },
    }
}


def _dump_line(outcome: str | None, worker: str = "normal", line: int = 5) -> str:
    mutation = {"operator_name": "core/X", "start_pos": [line, 4], "end_pos": [line, 5]}
    item = {"job_id": "j", "mutations": [mutation]}
    result = None if outcome == "pending" else {"worker_outcome": worker, "test_outcome": outcome}
    return json.dumps([item, result])


DUMP = "\n".join(
    [_dump_line("killed")] * 18
    + [_dump_line("incompetent"), _dump_line(None, "abnormal"), _dump_line("survived", line=9)]
    + [_dump_line(None, "skipped")] * 5
)


class FakeRunner:
    def __init__(self, testkit_results: list[dict[str, object]] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.testkit_results = TESTKIT_RESULTS if testkit_results is None else testkit_results
        self.dump = DUMP

    def __call__(self, cmd: Sequence[str], *, cwd: Path, env: Mapping[str, str]) -> Proc:
        self.calls.append(list(cmd))
        if "pytest" in cmd:
            results = Path(env["DELTABOT_GATE_RESULTS"])
            is_testkit = any(str(c).replace("\\", "/").endswith("testkit/tests") for c in cmd)
            results.write_text(
                _tests_json(self.testkit_results if is_testkit else STEP_RESULTS), encoding="utf-8"
            )
            for c in cmd:
                if c.startswith("--cov-report=json:"):
                    Path(c.removeprefix("--cov-report=json:")).write_text(
                        json.dumps(COVERAGE), encoding="utf-8"
                    )
            assert env.get("HYPOTHESIS_PROFILE") == "gate"
            assert env.get("DELTABOT_GATE") == "1"
            return Proc(0, "3 passed")
        if "dump" in cmd:
            return Proc(0, self.dump)
        return Proc(0, "ok")


def test_gate_refuses_dirty_tree(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    (root / "stray.txt").write_text("uncommitted", encoding="utf-8")
    runner = FakeRunner()
    with pytest.raises(GateRefused, match="dirty"):
        run_gate("01", root=root, runner=runner)
    assert runner.calls == []  # nothing ran
    assert not (root / "reports" / "gates").exists() or not list((root / "reports" / "gates").iterdir())
    assert gate.main(["--step", "01", "--root", str(root)]) == 2


def test_gate_artifact_has_required_fields(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    artifact = run_gate(
        "01", root=root, runner=FakeRunner(testkit_results=TESTKIT_RESULTS[:1]), skip_mutation=True
    )
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert set(data) >= REQUIRED_FIELDS
    assert artifact.parent == root / "reports" / "gates"
    assert artifact.name.startswith("01_") and artifact.name.endswith("Z.json")
    assert data["git_sha"] == _git(root, "rev-parse", "HEAD").strip()
    assert data["git_clean"] is True
    assert data["hypothesis"] == {
        "profile": "gate",
        "max_examples": 10_000,
        "derandomize": True,
        "seed": None,
    }
    assert data["counts_by_marker"]["property"] == {"total": 1, "passed": 1, "failed": 0, "skipped": 0}
    assert data["counts_by_marker"]["unit"]["total"] == 3
    assert data["coverage"]["deltabot.foundation.numbers"]["line"] == 100.0
    assert set(data["coverage"]) == {"deltabot.foundation.numbers", "deltabot.foundation.io"}
    assert not any(c["name"] == "coverage" and not c["ok"] for c in data["checks"])  # io needs only 85% line
    assert data["performance"]["slowest_tests"][0]["nodeid"] == "t::b"
    assert {c["name"] for c in data["checks"]} >= {
        "ruff",
        "ruff-format",
        "mypy",
        "lint-imports",
        "tests",
        "coverage",
        "mutation",
        "protected-skip-scan",
    }
    # mutation was skipped, so the gate cannot pass and says why (thresholds never drop)
    assert data["passed"] is False
    assert any("mutation" in f for f in data["red_flags"])
    # the artifact is the only file the gate adds to the tree (junit + tmp are git-ignored)
    assert _git(root, "status", "--porcelain", "-uall").strip() == f"?? reports/gates/{artifact.name}"


def test_gate_artifact_records_testkit_self_test_result(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    artifact = run_gate("01", root=root, runner=FakeRunner(), skip_mutation=True)
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert data["testkit_self_test"] == {"ok": False, "total": 2, "passed": 1, "failed": 1, "skipped": 0}
    assert any("testkit" in f for f in data["red_flags"])


def _ti(markers: Sequence[str], outcome: str = "passed", until: str | None = None) -> TestInfo:
    return TestInfo(
        nodeid="x::" + "_".join(markers),
        markers=tuple(markers),
        outcome=outcome,
        duration=0.0,
        pending_until=until,
    )


def test_pending_fixture_is_only_skip_allowed_on_protected_tests() -> None:
    allowed = [
        _ti(["unit", "skip"], "skipped"),  # not protected: a plain skip is fine
        _ti(["property", "pending_fixture", "skip"], "skipped", until="M5"),
        _ti(["inv", "unit"]),
        _ti(["chaos"]),
    ]
    assert scan_protected_skips(allowed, "M1") == []
    for bad in (
        _ti(["property", "skip"], "skipped"),
        _ti(["chaos", "skipif"], "skipped"),
        _ti(["replay", "xfail"], "xfailed"),
        _ti(["inv", "unit"], "skipped"),  # runtime pytest.skip() inside a protected test
        _ti(["inv", "unit"], "xfailed"),
    ):
        problems = scan_protected_skips([*allowed, bad], "M1")
        assert len(problems) == 1, bad
        assert bad.nodeid in problems[0]


def test_gate_fails_when_pending_fixture_expired() -> None:
    t2 = _ti(["inv", "pending_fixture", "skip"], "skipped", until="M2")
    t5 = _ti(["property", "pending_fixture", "skip"], "skipped", until="M5")
    assert scan_protected_skips([t2, t5], "M1") == []
    m2 = scan_protected_skips([t2, t5], "M2")
    assert len(m2) == 1 and t2.nodeid in m2[0] and "expired" in m2[0]
    assert len(scan_protected_skips([t2, t5], "M5")) == 2
    assert len(scan_protected_skips([t2, t5], "M10")) == 2
    bogus = _ti(["inv", "pending_fixture", "skip"], "skipped", until="soon")
    assert "unknown milestone" in scan_protected_skips([bogus], "M1")[0]
    with pytest.raises(ValueError):
        scan_protected_skips([], "M11")


def test_pending_fixture_counts_written_not_green(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    artifact = run_gate("01", root=root, runner=FakeRunner(), skip_mutation=True)
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert data["pending_fixture"] == {"written_not_green": 1, "expired": 0, "tests": ["t::c"]}


def test_gate_unknown_step_is_refused(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    with pytest.raises(GateRefused, match="step"):
        run_gate("42", root=root, runner=FakeRunner())


def test_score_dump_counts() -> None:
    stats = score_dump("cosmic-ray noise\n" + DUMP)
    assert stats == {
        "score": 95.24,  # 20 killed / 21 scored; skipped (equivalent) excluded
        "killed": 20,
        "survived": 1,
        "skipped_equivalent": 5,
        "survivors": ["9:4 core/X"],
    }
    assert "error" in score_dump(DUMP + "\n" + _dump_line("pending"))
    assert "error" in score_dump(_dump_line(None, "exception"))
    assert score_dump("")["error"].endswith("0 scored mutants")


def test_gate_mutation_pass_and_fail(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    runner = FakeRunner(testkit_results=TESTKIT_RESULTS[:1])
    data = json.loads(run_gate("01", root=root, runner=runner).read_text(encoding="utf-8"))
    assert data["mutation"]["deltabot.foundation.numbers"]["score"] == 95.24
    assert data["passed"] is True, data["red_flags"]
    cr_cmds = [c for c in runner.calls if any("cosmic" in str(x) or "mutation_filter" in str(x) for x in c)]
    assert [c[1] if "cosmic" in c[0] else "filter" for c in cr_cmds] == ["init", "filter", "exec", "dump"]
    for gen in root.glob("reports/gates/*.json"):
        gen.unlink()  # the artifact is untracked; remove it so the next run sees a clean tree
    runner.dump = "\n".join([_dump_line("killed")] * 8 + [_dump_line("survived")] * 2)
    data = json.loads(run_gate("01", root=root, runner=runner).read_text(encoding="utf-8"))
    assert data["passed"] is False
    assert any("score 80.0% < 90.0%" in f for f in data["red_flags"])
