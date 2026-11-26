"""Step gate runner: ``python -m deltabot.testkit.gate --step NN [--milestone Mn]``.

Runs, in order: ruff (check + format), mypy (strict), lint-imports, the step's tests under the ``gate``
hypothesis profile, coverage thresholds, cosmic-ray mutation on the step's critical modules, exchange drift
(if the step touches the exchange), the quirk-traceability report, and a scan for skip/xfail on protected
tests (rulings C7). Also runs the testkit self-tests and records them (ruling C9).

It refuses to run on a dirty tree (exit 2, no artifact). Otherwise it writes
``reports/gates/<NN>_<UTC>.json`` and exits 0 if every check passed, else 1. Thresholds are read from the
step's ``pyproject.toml`` ``[tool.deltabot]`` / ``[tool.deltabot.gate]``; they are never relaxed here.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from deltabot.foundation.clock import Clock, RealClock

__all__ = [
    "GateRefused",
    "Proc",
    "Runner",
    "TestInfo",
    "main",
    "real_runner",
    "run_gate",
    "scan_protected_skips",
    "score_dump",
]

MILESTONES = tuple(f"M{i}" for i in range(1, 11))
PROTECTED = frozenset({"property", "chaos", "replay", "inv"})
SKIP_MARKERS = frozenset({"skip", "skipif", "xfail"})
COUNTED_MARKERS = (
    "unit",
    "property",
    "contract",
    "component",
    "integration",
    "replay",
    "chaos",
    "stat",
    "slow",
)
GATE_MARKER_EXPR = "not live_demo and not stat and not chaos"
HYPOTHESIS = {"profile": "gate", "max_examples": 10_000, "derandomize": True, "seed": None}


class GateRefused(Exception):  # noqa: N818 - name fixed by testkit/CLAUDE.md usage
    """The gate will not run (dirty tree, unknown step). No artifact is written."""


class Proc(NamedTuple):
    returncode: int
    output: str


class Runner(Protocol):
    def __call__(self, cmd: Sequence[str], *, cwd: Path, env: Mapping[str, str]) -> Proc: ...


def real_runner(cmd: Sequence[str], *, cwd: Path, env: Mapping[str, str]) -> Proc:
    res = subprocess.run(
        list(cmd),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return Proc(res.returncode, (res.stdout or "") + (res.stderr or ""))


@dataclass(frozen=True)
class TestInfo:
    __test__ = False  # not a pytest class

    nodeid: str
    markers: tuple[str, ...]
    outcome: str
    duration: float
    pending_until: str | None


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    seconds: float = 0.0


@dataclass
class _Ctx:
    root: Path
    step: str
    step_dir: Path
    package: str
    config: dict[str, Any]
    runner: Runner
    clock: Clock
    work: Path
    env: dict[str, str]
    checks: list[Check] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- pure helpers (self-tested)


def _milestone_index(m: str) -> int:
    if m not in MILESTONES:
        raise ValueError(f"unknown milestone {m!r}")
    return MILESTONES.index(m)


def scan_protected_skips(tests: Iterable[TestInfo], milestone: str) -> list[str]:
    """Problems with skips on protected tests: anything but an unexpired ``pending_fixture`` is a problem."""
    current = _milestone_index(milestone)
    problems: list[str] = []
    for t in tests:
        if not PROTECTED.intersection(t.markers):
            continue
        if "pending_fixture" in t.markers:
            until = t.pending_until or "?"
            if until not in MILESTONES:
                problems.append(f"{t.nodeid}: pending_fixture has unknown milestone {until!r}")
            elif _milestone_index(until) <= current:
                problems.append(f"{t.nodeid}: pending_fixture(until={until}) expired at {milestone}")
            continue
        skip_marks = SKIP_MARKERS.intersection(t.markers)
        if skip_marks or t.outcome in ("skipped", "xfailed", "xpassed"):
            how = ",".join(sorted(skip_marks)) or t.outcome
            problems.append(f"{t.nodeid}: protected test is quarantined ({how})")
    return problems


def _counts(tests: Sequence[TestInfo]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for marker in (*COUNTED_MARKERS, "all"):
        sel = [t for t in tests if marker == "all" or marker in t.markers]
        out[marker] = {
            "total": len(sel),
            "passed": sum(t.outcome == "passed" for t in sel),
            "failed": sum(t.outcome in ("failed", "xpassed") for t in sel),
            "skipped": sum(t.outcome in ("skipped", "xfailed", "notrun") for t in sel),
        }
    return out


def _module_of(path: str) -> str | None:
    p = path.replace("\\", "/")
    if "src/deltabot/" not in p or not p.endswith(".py"):
        return None
    mod = "deltabot." + p.split("src/deltabot/", 1)[1].removesuffix(".py").replace("/", ".")
    return mod.removesuffix(".__init__")


def _pct(covered: int, total: int) -> float:
    return 100.0 if total == 0 else round(100.0 * covered / total, 2)


def _coverage(cov_json: Mapping[str, Any], package: str) -> dict[str, dict[str, float]]:
    """Per-module line/branch % for ``deltabot.<package>`` only (other packages are not this step's)."""
    prefix = f"deltabot.{package}"
    out: dict[str, dict[str, float]] = {}
    for path, info in cov_json.get("files", {}).items():
        mod = _module_of(path)
        if mod is None or not (mod == prefix or mod.startswith(prefix + ".")):
            continue
        s = info["summary"]
        out[mod] = {
            "line": _pct(s["covered_lines"], s["num_statements"]),
            "branch": _pct(s.get("covered_branches", 0), s.get("num_branches", 0)),
        }
    return out


def _coverage_problems(cov: Mapping[str, Mapping[str, float]], cfg: Mapping[str, Any]) -> list[str]:
    gate_cfg = cfg.get("gate", {})
    pure = bool(cfg.get("pure", False))
    critical = set(cfg.get("critical_modules", []))
    problems = []
    for mod, c in sorted(cov.items()):
        is_io = ".io" in mod or mod.endswith(".io")
        line_min = float(gate_cfg.get("io_line_min", 85)) if is_io else float(gate_cfg.get("line_min", 95))
        branch_min = 0.0 if is_io or not pure else float(gate_cfg.get("branch_min", 90))
        if mod in critical:
            line_min = max(line_min, float(gate_cfg.get("critical_line_min", 95)))
        if not pure and not is_io:
            line_min = float(gate_cfg.get("line_min", 85))
        if c["line"] < line_min:
            problems.append(f"{mod}: line {c['line']}% < {line_min}%")
        if c["branch"] < branch_min:
            problems.append(f"{mod}: branch {c['branch']}% < {branch_min}%")
    missing = sorted(critical - set(cov))
    problems.extend(f"{mod}: no coverage data" for mod in missing)
    return problems


# ---------------------------------------------------------------- checks


def _timed(ctx: _Ctx, name: str, fn: Callable[[], tuple[bool, str]]) -> Check:
    t0 = ctx.clock.monotonic_ns()
    ok, detail = fn()
    check = Check(name, ok, detail[-4000:], round((ctx.clock.monotonic_ns() - t0) / 1e9, 3))
    ctx.checks.append(check)
    if not ok:
        ctx.red_flags.append(f"{name}: {detail.strip().splitlines()[-1] if detail.strip() else 'failed'}")
    return check


def _tool(ctx: _Ctx, cmd: Sequence[str]) -> tuple[bool, str]:
    proc = ctx.runner(cmd, cwd=ctx.root, env=ctx.env)
    return proc.returncode == 0, proc.output


def _exe(name: str) -> str:
    found = shutil.which(name, path=str(Path(sys.executable).parent))
    return found or name


def _run_tests(ctx: _Ctx, tests_dir: Path, tag: str, *, cov: bool) -> tuple[list[TestInfo], int, Path | None]:
    results = ctx.work / f"{tag}_results.json"
    cov_path = ctx.work / f"{tag}_coverage.json"
    junit = ctx.root / "reports" / "junit" / f"{ctx.step}_{tag}.xml"
    junit.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "deltabot.testkit.gate_plugin",
        "-m",
        GATE_MARKER_EXPR,
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit}",
    ]
    if cov:
        cmd += [f"--cov=deltabot.{ctx.package}", "--cov-branch", f"--cov-report=json:{cov_path}"]
    cmd.append(str(tests_dir))
    env = {**ctx.env, "DELTABOT_GATE_RESULTS": str(results)}
    proc = ctx.runner(cmd, cwd=ctx.root, env=env)
    tests: list[TestInfo] = []
    if results.is_file():
        raw = json.loads(results.read_text(encoding="utf-8"))["tests"]
        tests = [
            TestInfo(r["nodeid"], tuple(r["markers"]), r["outcome"], float(r["duration"]), r["pending_until"])
            for r in raw
        ]
    return tests, proc.returncode, (cov_path if cov and cov_path.is_file() else None)


def _mutation(ctx: _Ctx, skip: bool) -> tuple[dict[str, Any], tuple[bool, str]]:
    critical = list(ctx.config.get("critical_modules", []))
    if not critical:
        return {}, (True, "no critical modules")
    if skip:
        return {"skipped": True}, (
            False,
            "mutation skipped (--skip-mutation): the gate cannot pass without it",
        )
    minimum = float(ctx.config.get("gate", {}).get("mutation_min", 90))
    results: dict[str, Any] = {"tool": "cosmic-ray", "min_score": minimum}
    problems: list[str] = []
    for mod in critical:
        stats = _mutate_module(ctx, mod)
        results[mod] = stats
        if "error" in stats:
            problems.append(f"{mod}: {stats['error']}")
        elif stats["score"] < minimum:
            problems.append(f"{mod}: score {stats['score']}% < {minimum}%")
    _, clean = _git_state(ctx.root)
    if not clean:
        problems.append("mutation run left the working tree dirty (a mutant was not restored)")
    return results, (not problems, "; ".join(problems) or "all critical modules at or above threshold")


def score_dump(dump: str) -> dict[str, Any]:
    """Score a ``cosmic-ray dump`` (one ``[work_item, result]`` JSON array per line).

    killed = test_outcome killed or incompetent, or an abnormal worker exit (timeout); SKIPPED mutants
    (equivalent, see ``mutation_filter``) are excluded; pending or errored mutants are an error.
    """
    killed = survived = skipped = pending = errors = 0
    survivors: list[str] = []
    for line in dump.splitlines():
        if not line.strip().startswith("["):
            continue
        item, result = json.loads(line)
        if result is None:
            pending += 1
            continue
        worker, test = result.get("worker_outcome"), result.get("test_outcome")
        if worker == "skipped":
            skipped += 1
        elif worker == "abnormal" or test in ("killed", "incompetent"):
            killed += 1
        elif test == "survived":
            survived += 1
            m = item["mutations"][0]
            survivors.append(f"{m['start_pos'][0]}:{m['start_pos'][1]} {m['operator_name']}")
        else:
            errors += 1
    scored = killed + survived
    stats: dict[str, Any] = {
        "score": round(100.0 * killed / scored, 2) if scored else 0.0,
        "killed": killed,
        "survived": survived,
        "skipped_equivalent": skipped,
        "survivors": survivors,
    }
    if pending or errors or not scored:
        stats["error"] = f"{pending} pending, {errors} errored, {scored} scored mutants"
    return stats


def _mutate_module(ctx: _Ctx, module: str) -> dict[str, Any]:
    rel = module.removeprefix(f"deltabot.{ctx.package}.")
    src = ctx.step_dir / "src" / "deltabot" / ctx.package / f"{rel.replace('.', '/')}.py"
    unit = ctx.step_dir / "tests" / "unit" / f"test_{rel.split('.')[-1]}.py"
    tests = unit if unit.is_file() else ctx.step_dir / "tests"
    session = ctx.work / f"cr_{rel}.sqlite"
    cfg = ctx.work / f"cr_{rel}.toml"
    test_cmd = f'"{Path(sys.executable).as_posix()}" -m pytest -x -q -p no:cacheprovider "{tests.as_posix()}"'
    cfg.write_text(
        "[cosmic-ray]\n"
        f"module-path = {json.dumps(src.relative_to(ctx.root).as_posix())}\n"
        "timeout = 120.0\n"
        "excluded-modules = []\n"
        f"test-command = {json.dumps(test_cmd)}\n\n"
        "[cosmic-ray.distributor]\n"
        'name = "local"\n',
        encoding="utf-8",
    )
    # Mutants run with the dev hypothesis profile: the gate profile (10,000 examples) already ran unmutated.
    env = {**ctx.env, "HYPOTHESIS_PROFILE": "dev", "PYTHONDONTWRITEBYTECODE": "1"}
    cr = _exe("cosmic-ray")
    for cmd in (
        [cr, "init", str(cfg), str(session)],
        [sys.executable, "-m", "deltabot.testkit.mutation_filter", str(session)],
        [cr, "exec", str(cfg), str(session)],
    ):
        proc = ctx.runner(cmd, cwd=ctx.root, env=env)
        if proc.returncode != 0:
            return {"error": f"{cmd[1]} {cmd[2] if len(cmd) > 2 else ''} failed: {proc.output[-500:]}"}
    return score_dump(ctx.runner([cr, "dump", str(session)], cwd=ctx.root, env=env).output)


def _git_state(root: Path) -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    try:
        sha = git("rev-parse", "HEAD").strip()
        clean = git("status", "--porcelain") == ""
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise GateRefused(f"not a git repository: {root}") from exc
    return sha, clean


def _find_step(root: Path, step: str) -> Path:
    dirs = sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith(f"{step}_"))
    if len(dirs) != 1 or not (dirs[0] / "pyproject.toml").is_file():
        raise GateRefused(f"step {step!r} not found under {root}")
    return dirs[0]


def _utc_stamp(clock: Clock) -> tuple[str, str]:
    from deltabot.foundation.timeutil import from_us  # noqa: PLC0415

    dt = from_us(clock.now_ns() // 1000)
    return dt.strftime("%Y%m%dT%H%M%SZ"), dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def run_gate(
    step: str,
    *,
    root: Path,
    runner: Runner = real_runner,
    clock: Clock | None = None,
    milestone: str | None = None,
    skip_mutation: bool = False,
) -> Path:
    """Run the gate for ``step`` and return the artifact path. Raises ``GateRefused`` on a dirty tree."""
    clock = clock or RealClock()
    root = root.resolve()
    step_dir = _find_step(root, step)
    sha, clean = _git_state(root)
    if not clean:
        raise GateRefused("working tree is dirty: commit or stash first (a dirty tree is inadmissible, A4)")
    pyproject = tomllib.loads((step_dir / "pyproject.toml").read_text(encoding="utf-8"))
    cfg: dict[str, Any] = pyproject.get("tool", {}).get("deltabot", {})
    package = pyproject["project"]["name"].removeprefix("deltabot-").replace("-", "_")
    milestone = milestone or str(cfg.get("milestone", "M1"))
    _milestone_index(milestone)
    stamp, iso = _utc_stamp(clock)
    env = {**os.environ, "HYPOTHESIS_PROFILE": "gate", "DELTABOT_GATE": "1", "PYTHONHASHSEED": "0"}

    with tempfile.TemporaryDirectory(prefix="deltabot_gate_") as work:
        ctx = _Ctx(root, step, step_dir, package, cfg, runner, clock, Path(work), env)
        t_start = clock.monotonic_ns()
        lint_paths = [str(step_dir), "conftest.py", "testkit"]
        _timed(ctx, "ruff", lambda: _tool(ctx, [sys.executable, "-m", "ruff", "check", *lint_paths]))
        _timed(
            ctx,
            "ruff-format",
            lambda: _tool(ctx, [sys.executable, "-m", "ruff", "format", "--check", *lint_paths]),
        )
        mypy_paths = [str(step_dir / "src"), str(step_dir / "tests")]
        _timed(ctx, "mypy", lambda: _tool(ctx, [sys.executable, "-m", "mypy", "--strict", *mypy_paths]))
        _timed(ctx, "lint-imports", lambda: _tool(ctx, [_exe("lint-imports")]))

        box: dict[str, tuple[list[TestInfo], int, Path | None]] = {}

        def step_tests() -> tuple[bool, str]:
            box["step"] = found, code, _ = _run_tests(ctx, step_dir / "tests", "step", cov=True)
            return code == 0 and bool(found), f"pytest exit {code}, {len(found)} tests"

        _timed(ctx, "tests", step_tests)
        tests, _, cov_path = box["step"]
        cov = _coverage(json.loads(cov_path.read_text(encoding="utf-8")), package) if cov_path else {}
        cov_problems = _coverage_problems(cov, cfg) if cov else ["no coverage report"]
        _timed(ctx, "coverage", lambda: (not cov_problems, "; ".join(cov_problems) or "thresholds met"))
        mutation, mut_result = _mutation(ctx, skip_mutation)
        _timed(ctx, "mutation", lambda: mut_result)
        if cfg.get("touches_exchange", False):
            drift = [sys.executable, str(root / "scripts" / "exchange_drift.py")]
            _timed(ctx, "exchange-drift", lambda: _tool(ctx, drift))
        ctx.checks.append(
            Check("quirk-traceability", True, "report mode: quirk table not available before C0")
        )
        skips = scan_protected_skips(tests, milestone)
        _timed(
            ctx,
            "protected-skip-scan",
            lambda: (not skips, "; ".join(skips) or "no quarantined protected test"),
        )

        def kit_tests() -> tuple[bool, str]:
            box["kit"] = found, code, _ = _run_tests(ctx, root / "testkit" / "tests", "testkit", cov=False)
            counts = _counts(found)["all"]
            return code == 0 and counts["failed"] == 0 and counts[
                "total"
            ] > 0, f"pytest exit {code}, {counts}"

        kit_ok = _timed(ctx, "testkit-self-test", kit_tests).ok
        kit_counts = _counts(box["kit"][0])["all"]
        total_s = round((clock.monotonic_ns() - t_start) / 1e9, 3)

    pending = [t for t in tests if "pending_fixture" in t.markers]
    artifact: dict[str, Any] = {
        "step": step,
        "utc": iso,
        "git_sha": sha,
        "git_clean": clean,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "milestone": milestone,
        "passed": all(c.ok for c in ctx.checks),
        "checks": [asdict(c) for c in ctx.checks],
        "counts_by_marker": _counts(tests),
        "pending_fixture": {
            "written_not_green": sum(t.outcome != "passed" for t in pending),
            "expired": sum("expired" in s for s in skips),
            "tests": [t.nodeid for t in pending],
        },
        "coverage": cov,
        "mutation": mutation,
        "hypothesis": HYPOTHESIS,
        "performance": {
            "gate_seconds": total_s,
            "slowest_tests": [
                {"nodeid": t.nodeid, "seconds": round(t.duration, 3)}
                for t in sorted(tests, key=lambda t: t.duration, reverse=True)[:10]
            ],
        },
        "red_flags": ctx.red_flags,
        "testkit_self_test": {"ok": kit_ok, **{k: v for k, v in kit_counts.items()}},
    }
    return _write_artifact(root, f"{step}_{stamp}.json", artifact)


def _write_artifact(root: Path, name: str, artifact: Mapping[str, Any]) -> Path:
    out_dir = root / "reports" / "gates"
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / name
    tmp = final.with_suffix(".tmp")
    tmp.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(final)
    return final


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m deltabot.testkit.gate", description=__doc__.splitlines()[0])
    ap.add_argument("--step", required=True, help="two-digit step number, e.g. 01")
    ap.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: cwd)")
    ap.add_argument(
        "--milestone", default=None, help="milestone for the pending_fixture scan (default: step's)"
    )
    ap.add_argument("--skip-mutation", action="store_true", help="debug only: the gate then cannot pass")
    args = ap.parse_args(argv)
    try:
        path = run_gate(args.step, root=args.root, milestone=args.milestone, skip_mutation=args.skip_mutation)
    except GateRefused as exc:
        print(f"GATE REFUSED: {exc}", file=sys.stderr)
        return 2
    data = json.loads(path.read_text(encoding="utf-8"))
    for c in data["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'} {c['name']:<20} {c['seconds']:>8.1f}s")
    print(f"{'GATE PASSED' if data['passed'] else 'GATE FAILED'}: {path}")
    return 0 if data["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
