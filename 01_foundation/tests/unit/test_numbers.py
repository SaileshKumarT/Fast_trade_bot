"""Decimal parsing and JSON serialisation (§4.1, §5.2, §24.3, G10). Expected values are literal."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deltabot.foundation.numbers import D, canonical_json, json_dumps_compact, json_loads

pytestmark = pytest.mark.unit


@pytest.mark.ref("§24.3:sci_notation")
def test_D_scientific_notation() -> None:
    assert D("1.43224E+6") == Decimal("1432240")
    assert D("9.11E+3") == Decimal("9110")
    assert D("5.113E+4") == Decimal("51130")
    assert D("1e-3") == Decimal("0.001")
    assert isinstance(D("9.11E+3"), Decimal)


@pytest.mark.ref("§24.3:mixed_numeric_types")
def test_D_from_float_goes_through_str() -> None:
    assert D(0.1) == Decimal("0.1")
    assert D(0.1) != Decimal(0.1)  # noqa: RUF032 - the float path is the point
    assert D(60647.5) == Decimal("60647.5")
    assert D(7) == Decimal(7)
    assert D("60647.5") == Decimal("60647.5")
    assert D(Decimal("1.50")) == Decimal("1.50")
    assert str(D("1.50")) == "1.50"  # no silent normalisation of exchange strings


def test_D_none_and_empty() -> None:
    assert D(None) is None
    assert D("") is None


def test_D_rejects_garbage_bool_and_non_finite() -> None:
    for bad in ("abc", "1.2.3", " ", "NaN", "Infinity", "-inf", float("nan"), float("inf")):
        with pytest.raises(ValueError):
            D(bad)
    with pytest.raises(TypeError):
        D(True)
    with pytest.raises(TypeError):
        D([1])  # type: ignore[arg-type]


def test_json_loads_parse_float_decimal() -> None:
    got = json_loads('{"c":60647.5,"o":"60647.5","v":1.43224E+6,"n":[0.1,-2.50]}')
    assert got == {
        "c": Decimal("60647.5"),
        "o": "60647.5",
        "v": Decimal("1432240"),
        "n": [Decimal("0.1"), Decimal("-2.50")],
    }
    assert type(got["c"]) is Decimal
    assert type(got["n"][1]) is Decimal
    # NaN / Infinity would become float: refused
    for bad in ('{"x":NaN}', '{"x":Infinity}', "[-Infinity]"):
        with pytest.raises(ValueError):
            json_loads(bad)


def test_json_loads_int_stays_int() -> None:
    got = json_loads('{"size":10,"product_id":84,"neg":-3,"t":1725865012000000}')
    assert got == {"size": 10, "product_id": 84, "neg": -3, "t": 1725865012000000}
    for v in got.values():
        assert type(v) is int


def test_json_dumps_compact_no_spaces_decimal_as_string() -> None:
    body = {
        "product_id": 84,
        "size": 1,
        "side": "buy",
        "limit_price": Decimal("60647.5"),
        "stop_price": Decimal("6.0E+4"),
        "reduce_only": False,
        "x": None,
    }
    assert json_dumps_compact(body) == (
        '{"product_id":84,"size":1,"side":"buy","limit_price":"60647.5",'
        '"stop_price":"60000","reduce_only":false,"x":null}'
    )
    assert json_dumps_compact([]) == "[]"
    with pytest.raises(TypeError):
        json_dumps_compact({"x": object()})
    with pytest.raises(ValueError):
        json_dumps_compact({"x": Decimal("NaN")})


def test_decimal_canonical_form() -> None:
    assert canonical_json(Decimal("1E+3")) == canonical_json(Decimal("1000")) == b'"1000"'
    assert canonical_json(Decimal("1000.000")) == b'"1000"'
    assert canonical_json(Decimal("0.000001")) == b'"0.000001"'
    assert canonical_json(Decimal("1.43224E+6")) == b'"1432240"'
    assert canonical_json(Decimal("60647.50")) == b'"60647.5"'
    assert canonical_json(Decimal("-12.340")) == b'"-12.34"'


def test_canonical_json_sorted_keys_no_exponent() -> None:
    obj = {"b": [Decimal("1E+5"), 2, "s", None, True], "a": {"z": Decimal("1E-7"), "y": (1, 2)}}
    out = canonical_json(obj)
    assert out == b'{"a":{"y":[1,2],"z":"0.0000001"},"b":["100000",2,"s",null,true]}'
    assert b"E" not in out and b"e+" not in out
    assert canonical_json({"k": chr(0xE9)}) == b'{"k":"' + bytes([92]) + b'u00e9"}'
    # determinism hazards are refused rather than serialised
    for bad in (
        {"x": 0.1},
        {"x": {1, 2}},
        {1: "int key"},
        {"x": object()},
        {"x": Decimal("sNaN")},
        {"x": Decimal("Infinity")},
    ):
        with pytest.raises((TypeError, ValueError)):
            canonical_json(bad)


def test_canonical_json_negative_zero_is_zero() -> None:
    assert canonical_json(Decimal("-0")) == b'"0"'
    assert canonical_json(Decimal("-0.000")) == b'"0"'
    assert canonical_json(Decimal("0E+3")) == b'"0"'
    assert canonical_json(Decimal("1E+3")) == canonical_json(Decimal("1000.0"))
    assert canonical_json({"q": Decimal("-0")}) == canonical_json({"q": Decimal("0")})


_decimals = st.decimals(
    allow_nan=False, allow_infinity=False, places=None, min_value=Decimal("-1e12"), max_value=Decimal("1e12")
)
_leaves = st.none() | st.booleans() | st.integers() | st.text(max_size=8) | _decimals
_json = st.recursive(
    _leaves,
    lambda kids: st.lists(kids, max_size=4) | st.dictionaries(st.text(max_size=5), kids, max_size=4),
    max_leaves=15,
)


def _check_leaf_roundtrip(orig: Any, back: Any) -> None:
    if isinstance(orig, Decimal):
        assert isinstance(back, str)
        assert "E" not in back.upper()
        assert Decimal(back) == orig
    elif isinstance(orig, list):
        assert isinstance(back, list) and len(back) == len(orig)
        for o, b in zip(orig, back, strict=True):
            _check_leaf_roundtrip(o, b)
    elif isinstance(orig, dict):
        assert isinstance(back, dict) and back.keys() == orig.keys()
        for k in orig:
            _check_leaf_roundtrip(orig[k], back[k])
    else:
        assert back == orig and type(back) is type(orig)


@pytest.mark.property
@given(obj=_json)
def test_dumps_loads_roundtrip(obj: Any) -> None:
    _check_leaf_roundtrip(obj, json_loads(json_dumps_compact(obj)))
    once = canonical_json(obj)
    assert canonical_json(json_loads(once)) == once  # canonical bytes are a fixed point


def test_json_dumps_compact_refuses_float_nan_and_inf() -> None:
    for bad in (float("nan"), float("inf"), -float("inf")):
        with pytest.raises(ValueError):
            json_dumps_compact({"x": bad})
    assert json_dumps_compact({"x": 1.5}) == '{"x":1.5}'  # finite floats pass (callers should not send them)
