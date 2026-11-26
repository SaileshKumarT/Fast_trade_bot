"""pytest plugin used by the gate: records every selected test's markers, outcome and duration.

Loaded with ``-p deltabot.testkit.gate_plugin``; writes JSON to ``$DELTABOT_GATE_RESULTS`` at session end.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

_ENV = "DELTABOT_GATE_RESULTS"
_records: dict[str, dict[str, Any]] = {}


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    _records.clear()
    for item in items:
        pending = item.get_closest_marker("pending_fixture")
        _records[item.nodeid] = {
            "nodeid": item.nodeid,
            "markers": sorted({m.name for m in item.iter_markers()}),
            "outcome": "notrun",
            "duration": 0.0,
            "pending_until": None if pending is None else str(pending.kwargs.get("until", "?")),
        }


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    rec = _records.get(report.nodeid)
    if rec is None:
        return
    rec["duration"] += report.duration
    if hasattr(report, "wasxfail"):
        rec["outcome"] = "xfailed" if report.skipped else "xpassed"
    elif report.failed:
        rec["outcome"] = "failed"
    elif report.skipped:
        rec["outcome"] = "skipped"
    elif report.when == "call" and rec["outcome"] == "notrun":
        rec["outcome"] = "passed"


def pytest_sessionfinish(session: pytest.Session) -> None:
    target = os.environ.get(_ENV)
    if target:
        Path(target).write_text(json.dumps({"tests": list(_records.values())}, indent=1), encoding="utf-8")
