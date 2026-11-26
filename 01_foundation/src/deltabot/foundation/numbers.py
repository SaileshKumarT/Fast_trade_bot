"""Numbers and JSON (reference §4.1, §5.2, §24.3; addendum G10).

* ``D`` turns every exchange number into ``Decimal`` (scientific notation included), never float.
* ``json_loads`` parses JSON floats as ``Decimal``; ints stay ``int``; NaN/Infinity are refused.
* ``json_dumps_compact`` produces the exact request-body string to sign and send.
* ``canonical_json`` produces the byte-stable form used for every journaled command and replay hash.
"""

from __future__ import annotations

import functools
import json
from decimal import Decimal, InvalidOperation
from typing import Any

__all__ = ["D", "canonical_json", "json_dumps_compact", "json_loads"]


def D(x: str | int | float | Decimal | None) -> Decimal | None:
    """Parse to Decimal via ``str`` (so ``D(0.1) == Decimal("0.1")``). ``None``/``""`` -> ``None``.

    Non-finite values and garbage raise ``ValueError``; ``bool`` and other types raise ``TypeError``.
    """
    if x is None or (isinstance(x, str) and not x):
        return None
    if isinstance(x, bool) or not isinstance(x, (str, int, float, Decimal)):
        raise TypeError(f"cannot convert {type(x).__name__} to Decimal")
    try:
        d = Decimal(str(x))
    except InvalidOperation:
        raise ValueError(f"not a number: {x!r}") from None
    if not d.is_finite():
        raise ValueError(f"non-finite number refused: {x!r}")
    return d


def _reject_constant(name: str) -> Any:
    raise ValueError(f"JSON constant {name} refused (would become float)")


json_loads = functools.partial(json.loads, parse_float=Decimal, parse_constant=_reject_constant)
"""``json.loads`` with ``parse_float=Decimal``: JSON numbers never become float."""


def _finite(d: Decimal) -> Decimal:
    if not d.is_finite():
        raise ValueError(f"non-finite Decimal refused: {d!r}")
    return d


def _body_default(o: object) -> str:
    if isinstance(o, Decimal):
        return format(_finite(o), "f")
    raise TypeError(f"not JSON serialisable: {type(o).__name__}")


def json_dumps_compact(obj: Any) -> str:
    """Compact JSON (``separators=(",", ":")``), Decimal written as a plain string. Sign exactly this."""
    return json.dumps(obj, separators=(",", ":"), default=_body_default, allow_nan=False)


def _canonical_decimal(d: Decimal) -> str:
    _finite(d)
    if d.is_zero():
        return "0"
    return format(d.normalize(), "f")


def _canon(o: Any) -> Any:
    if o is None or isinstance(o, (bool, int, str)):
        return o
    if isinstance(o, Decimal):
        return _canonical_decimal(o)
    if isinstance(o, (list, tuple)):
        return [_canon(v) for v in o]
    if isinstance(o, dict):
        out: dict[str, Any] = {}
        for k, v in o.items():
            if not isinstance(k, str):
                raise TypeError(f"canonical_json needs str keys, got {type(k).__name__}")
            out[k] = _canon(v)
        return out
    raise TypeError(f"canonical_json refuses {type(o).__name__} (float/set/other are not deterministic)")


def canonical_json(obj: Any) -> bytes:
    """Byte-stable JSON: sorted keys, compact, ASCII, Decimals normalised without exponent, -0 -> 0."""
    return json.dumps(
        _canon(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,  # pragma: no mutate (floats never reach here: _canon refuses them)
    ).encode("ascii")
