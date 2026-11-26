"""Append-only, hash-chained trial log (`trials.jsonl`).

- Each row carries `prev_sha256`, the SHA-256 of the previous line (genesis = 64 zeros).
- A run writes a `started` row BEFORE it runs and a `finished` row after; an orphan `started` row counts.
- Each `started` row holds (spec_hash, param_hash, dataset_hash, git_sha, clean_tree).
- The log is git-committed on every append; runs refuse to start on a dirty tree.
- N (the trial count) = number of distinct (spec_hash, param_hash, dataset_hash) triples over `started` rows.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from deltabot.research._compat import canonical_json, wall_clock_s

GENESIS = "0" * 64


class TrialLogCorrupt(Exception):
    pass


class DirtyTree(Exception):
    pass


class GitPort(Protocol):
    def head_sha(self) -> str: ...
    def is_clean(self) -> bool: ...
    def commit_paths(self, paths: list[Path], message: str) -> None: ...


class Git:
    def __init__(self, repo: Path) -> None:
        self.repo = Path(repo)

    def _run(self, *args: str, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=check)
        return r.stdout

    def head_sha(self) -> str:
        return self._run("rev-parse", "HEAD").strip()

    def is_clean(self) -> bool:
        return self._run("status", "--porcelain").strip() == ""

    def commit_paths(self, paths: list[Path], message: str) -> None:
        ps = [str(p) for p in paths]
        self._run("add", "--", *ps)
        self._run("commit", "-q", "-m", message, "--", *ps)


def param_hash(params: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(params)).hexdigest()


def _line_sha(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


class TrialLog:
    def __init__(self, path: Path, *, git: GitPort, clock: Callable[[], float] = wall_clock_s) -> None:
        self.path = Path(path)
        self.git = git
        self.clock = clock

    # ---------------------------------------------------------------- reading
    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [ln for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def rows(self) -> list[dict[str, Any]]:
        return [json.loads(ln) for ln in self._lines()]

    def verify(self) -> None:
        prev = GENESIS
        for i, ln in enumerate(self._lines()):
            row = json.loads(ln)
            if row.get("prev_sha256") != prev or row.get("seq") != i:
                raise TrialLogCorrupt(f"hash chain broken at row {i}")
            if canonical_json(row).decode() != ln:
                raise TrialLogCorrupt(f"row {i} is not canonical")
            prev = _line_sha(ln)

    # ---------------------------------------------------------------- writing
    def append_many(self, rows: Iterable[dict[str, Any]], message: str = "trial log append") -> list[dict[str, Any]]:
        self.verify()
        lines = self._lines()
        prev = _line_sha(lines[-1]) if lines else GENESIS
        seq = len(lines)
        out = []
        new_lines = []
        ts = dt.datetime.fromtimestamp(self.clock(), dt.UTC).isoformat(timespec="seconds")
        for r in rows:
            row = {**r, "seq": seq, "prev_sha256": prev, "ts": ts}
            ln = canonical_json(row).decode()
            new_lines.append(ln)
            out.append(row)
            prev = _line_sha(ln)
            seq += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            for ln in new_lines:
                fh.write(ln + "\n")
        self.git.commit_paths([self.path], f"step 00: {message} [trial]")
        return out

    def append(self, row: dict[str, Any]) -> dict[str, Any]:
        return self.append_many([row], message=f"trial log {row.get('kind', 'row')}")[0]

    # ---------------------------------------------------------------- runs
    def start(self, runs: list[dict[str, Any]]) -> list[str]:
        """Write one `started` row per run (each: spec_hash, param_hash, dataset_hash, params, ...)."""
        if not self.git.is_clean():
            raise DirtyTree("refusing to run on a dirty git tree")
        sha = self.git.head_sha()
        ids = []
        rows = []
        for r in runs:
            for k in ("spec_hash", "param_hash", "dataset_hash"):
                if not r.get(k):
                    raise ValueError(f"started row needs {k}")
            rid = r.get("run_id") or uuid.uuid4().hex[:16]
            ids.append(rid)
            rows.append({**r, "kind": "started", "run_id": rid, "git_sha": sha, "clean_tree": True})
        self.append_many(rows, message=f"trials started x{len(rows)}")
        return ids

    def finish(self, results: dict[str, dict[str, Any]]) -> None:
        self.append_many([{"kind": "finished", "run_id": rid, "result": res} for rid, res in results.items()],
                         message=f"trials finished x{len(results)}")

    def trial_triples(self) -> set[tuple[str, str, str]]:
        return {(r["spec_hash"], r["param_hash"], r["dataset_hash"]) for r in self.rows() if r.get("kind") == "started"}

    def trial_count(self) -> int:
        return len(self.trial_triples())

    def orphans(self) -> list[str]:
        rows = self.rows()
        done = {r["run_id"] for r in rows if r.get("kind") == "finished"}
        return [r["run_id"] for r in rows if r.get("kind") == "started" and r["run_id"] not in done]
