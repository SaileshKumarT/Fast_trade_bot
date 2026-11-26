"""Self-tests for the equivalent-mutant filter used by the gate's cosmic-ray run."""

from __future__ import annotations

import pytest

from deltabot.testkit.mutation_filter import annotation_spans, in_spans, pragma_lines

pytestmark = pytest.mark.unit

SRC = """from __future__ import annotations

X: int | None = None


def f(a: str | int, *args: float, b: dict[str, int] | None = None, **kw: bytes) -> list[int] | None:
    return [a | 1]  # pragma: no mutate (reason)
"""


def test_annotation_spans_cover_every_annotation_and_nothing_else() -> None:
    spans = annotation_spans(SRC)
    assert len(spans) == 6  # X, a, *args, b, **kw, return
    line = SRC.splitlines()[5]
    a_col = line.index("str | int")
    assert in_spans((6, a_col + 4), (6, a_col + 5), spans)  # the "|" inside "str | int"
    ret_col = line.index("list[int] | None")
    assert in_spans((6, ret_col + 10), (6, ret_col + 11), spans)
    assert in_spans((3, 7), (3, 8), spans)  # module-level AnnAssign
    body = SRC.splitlines()[6]
    assert not in_spans((7, body.index("|")), (7, body.index("|") + 1), spans)  # runtime code is mutated
    assert not in_spans((6, 0), (6, 3), spans)  # "def"


def test_pragma_lines() -> None:
    assert pragma_lines(SRC) == {7}
