"""cosmic-ray session filter for the gate: ``python -m deltabot.testkit.mutation_filter <session>``.

Marks as SKIPPED (so they do not count towards the score) only mutants that are equivalent by construction:

* mutants inside **type annotations**. deltabot requires CPython >= 3.14, where annotations are
  deferred (PEP 649), and the foundation modules also use ``from __future__ import annotations``;
  they are never evaluated at runtime, so ``str | int`` -> ``str + int`` cannot change behaviour.
  Do not mutation-test modules whose annotations are introspected at runtime (pydantic models,
  dataclass field types) with this filter;
* mutants whose last line carries ``# pragma: no mutate`` (each use needs a reason in the comment).

It also deletes the target modules' ``__pycache__`` entries so no stale bytecode can mask a mutant.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Sequence
from pathlib import Path

__all__ = ["annotation_spans", "in_spans", "main", "pragma_lines"]

Pos = tuple[int, int]  # (1-based line, 0-based column), as cosmic-ray reports positions


def annotation_spans(source: str) -> list[tuple[Pos, Pos]]:
    """Source spans of every annotation (deferred on CPython >= 3.14, PEP 649, so never evaluated here)."""
    tree = ast.parse(source)
    nodes: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            a = node.args
            for arg in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg):
                if arg is not None and arg.annotation is not None:
                    nodes.append(arg.annotation)
            if node.returns is not None:
                nodes.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            nodes.append(node.annotation)
    spans: list[tuple[Pos, Pos]] = []
    for n in nodes:
        end_line = n.end_lineno if n.end_lineno is not None else n.lineno
        end_col = n.end_col_offset if n.end_col_offset is not None else n.col_offset
        spans.append(((n.lineno, n.col_offset), (end_line, end_col)))
    return spans


def in_spans(start: Pos, end: Pos, spans: Sequence[tuple[Pos, Pos]]) -> bool:
    """True if the mutated region [start, end] lies entirely inside one span."""
    return any(s <= start and end <= e for s, e in spans)


def pragma_lines(source: str) -> set[int]:
    return {i for i, line in enumerate(source.splitlines(), start=1) if "pragma: no mutate" in line}


def _purge_bytecode(module_path: Path) -> None:
    cache = module_path.parent / "__pycache__"
    if cache.is_dir():
        for pyc in cache.glob(f"{module_path.stem}.*.pyc"):
            pyc.unlink()


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - exercised by the real gate run
    from cosmic_ray.work_db import use_db  # noqa: PLC0415 - dev tool, imported only when run
    from cosmic_ray.work_item import WorkerOutcome, WorkResult  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="python -m deltabot.testkit.mutation_filter")
    ap.add_argument("session")
    args = ap.parse_args(argv)
    cache: dict[Path, tuple[list[tuple[Pos, Pos]], set[int]]] = {}
    skipped = 0
    with use_db(args.session) as db:
        for item in db.work_items:
            for m in item.mutations:
                path = Path(m.module_path)
                if path not in cache:
                    text = path.read_text(encoding="utf-8")
                    cache[path] = (annotation_spans(text), pragma_lines(text))
                    _purge_bytecode(path)
                spans, pragmas = cache[path]
                start, end = tuple(m.start_pos), tuple(m.end_pos)
                last_line = end[0] - 1 if end[1] == 0 else end[0]
                if in_spans((start[0], start[1]), (end[0], end[1]), spans) or last_line in pragmas:
                    db.set_result(
                        item.job_id,
                        WorkResult(
                            output=None, test_outcome=None, diff=None, worker_outcome=WorkerOutcome.SKIPPED
                        ),
                    )
                    skipped += 1
    print(f"mutation_filter: skipped {skipped} equivalent mutants")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
