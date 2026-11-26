"""Repo bootstrap checks owned by step 01."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.unit


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout


def test_git_repo_exists_and_clean_at_gate() -> None:
    assert _git("rev-parse", "--is-inside-work-tree").strip() == "true"
    assert re.fullmatch(r"[0-9a-f]{40}", _git("rev-parse", "HEAD").strip())
    if os.environ.get("DELTABOT_GATE") == "1":
        assert _git("status", "--porcelain") == "", "tree must be clean at gate time"


def test_constraints_all_pinned_exact() -> None:
    lines = (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
    reqs = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    assert reqs, "constraints.txt is empty"
    names = set()
    for req in reqs:
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9_.+\-]*", req), f"not an exact pin: {req!r}"
        names.add(req.split("==")[0].lower().replace("_", "-"))
    required = {
        "pydantic",
        "httpx",
        "websockets",
        "python-dotenv",
        "pytest",
        "pytest-asyncio",
        "pytest-timeout",
        "pytest-cov",
        "hypothesis",
        "respx",
        "psutil",
        "cosmic-ray",
        "ruff",
        "mypy",
        "import-linter",
        "pyarrow",
        "pandas",
        "numpy",
        "hatchling",
    }
    assert required <= names, f"missing pins: {sorted(required - names)}"
    pins = {r.split("==")[0].lower(): r.split("==")[1] for r in reqs}
    assert pins["httpx"] == "0.28.1"
    assert pins["websockets"] == "17.4"
    assert pins["python-dotenv"] == "1.2.4"


def test_gitignore_covers_var_data_env() -> None:
    patterns = {
        ln.strip()
        for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    }
    for needed in (
        ".env",
        ".venv/",
        "var/",
        "data/",
        ".hypothesis/",
        "reports/gates/*.tmp",
        "exchange_tests/results/",
    ):
        assert needed in patterns, needed
    # and git itself agrees
    for path in (".env", "var/x.db", "data/x.parquet", ".hypothesis/x", "reports/gates/a.tmp"):
        res = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", path], check=False)
        assert res.returncode == 0, f"{path} not ignored"
