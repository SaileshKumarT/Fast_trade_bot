"""§4.2 timestamp units. Expected values are hand-computed (oracle independence)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deltabot.foundation import timeutil as tu

pytestmark = pytest.mark.unit

# 2024-09-09T06:56:52Z == 1725865012 s (hand-checked: docs example "1725865012000000" µs)
DT_2024 = datetime(2024, 9, 9, 6, 56, 52, tzinfo=UTC)


def test_from_unix_s() -> None:
    assert tu.from_unix_s(1725865012) == DT_2024
    assert tu.from_unix_s("1725865012") == DT_2024
    assert tu.from_unix_s(0) == datetime(1970, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        tu.from_unix_s("1725865012.5")
    with pytest.raises(ValueError):
        tu.from_unix_s("")
    with pytest.raises(TypeError):
        tu.from_unix_s(True)
    with pytest.raises(TypeError):
        tu.from_unix_s(1.5)  # type: ignore[arg-type]


def test_from_ms() -> None:
    assert tu.from_ms(1725865012123) == DT_2024.replace(microsecond=123000)
    assert tu.from_ms("1725865012001") == DT_2024.replace(microsecond=1000)
    assert tu.from_ms(-1) == datetime(1969, 12, 31, 23, 59, 59, 999000, tzinfo=UTC)
    with pytest.raises(TypeError):
        tu.from_ms(False)


def test_from_us() -> None:
    assert tu.from_us("1725865012000000") == DT_2024
    assert tu.from_us(1725865012000001) == DT_2024.replace(microsecond=1)
    # exact: no float rounding even far from the epoch
    assert tu.from_us(4102444799999999) == datetime(2099, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
    with pytest.raises(ValueError):
        tu.from_us(" 12")


@pytest.mark.ref("§24.5:iso_timestamps")
def test_from_iso_with_Z_and_microseconds() -> None:
    got = tu.from_iso("2026-11-26T12:19:05.863539Z")
    assert got == datetime(2026, 11, 26, 12, 19, 5, 863539, tzinfo=UTC)
    assert got.utcoffset() == timedelta(0)
    assert tu.from_iso("2021-04-29T07:25:59Z") == datetime(2021, 4, 29, 7, 25, 59, tzinfo=UTC)
    # non-UTC offsets are converted to UTC
    got2 = tu.from_iso("2026-11-26T17:49:05+05:30")
    assert got2 == datetime(2026, 11, 26, 12, 19, 5, tzinfo=UTC)
    assert got2.tzinfo is UTC
    # naive strings are refused rather than guessed
    with pytest.raises(ValueError):
        tu.from_iso("2026-11-26T12:19:05")
    with pytest.raises(ValueError):
        tu.from_iso("not a date")


def test_parse_order_ts_accepts_us_string_and_iso() -> None:
    assert tu.parse_order_ts("1725865012000000") == DT_2024
    assert tu.parse_order_ts("2026-11-26T12:19:05.863539Z") == datetime(
        2026, 11, 26, 12, 19, 5, 863539, tzinfo=UTC
    )


def test_parse_order_ts_rejects_ms_ambiguity() -> None:
    with pytest.raises(ValueError, match="13-digit"):
        tu.parse_order_ts("1725865012000")
    # seconds and other digit lengths are also refused, never guessed
    for bad in ("1725865012", "172586501200000", "17258650120000000", ""):
        with pytest.raises(ValueError):
            tu.parse_order_ts(bad)


@pytest.mark.property
@given(
    ts=st.integers(min_value=-(10**17), max_value=10**17),
    res=st.sampled_from([1, 60, 300, 900, 3600, 14400, 86400]),
)
def test_floor_to_resolution_property(ts: int, res: int) -> None:
    f = tu.floor_to_resolution(ts, res)
    step = res * 1_000_000
    assert f <= ts < f + step
    assert f % step == 0  # aligned to the UTC epoch
    assert tu.floor_to_resolution(f, res) == f  # idempotent


def test_floor_to_resolution_examples_and_errors() -> None:
    # 2024-09-09T06:56:52Z floored to 1h -> 06:00:00 (1725861600 s)
    assert tu.floor_to_resolution(1725865012_000_000, 3600) == 1725861600_000_000
    assert tu.floor_to_resolution(1725865012_000_000, 14400) == 1725854400_000_000
    for bad in (0, -60):
        with pytest.raises(ValueError):
            tu.floor_to_resolution(1, bad)


def test_to_us() -> None:
    assert tu.to_us(DT_2024) == 1725865012000000
    assert (
        tu.to_us(datetime(2024, 9, 9, 12, 26, 52, 7, tzinfo=timezone(timedelta(hours=5, minutes=30))))
        == 1725865012000007
    )
    with pytest.raises(ValueError):
        tu.to_us(datetime(2024, 9, 9))  # noqa: DTZ001 - naive on purpose


def test_all_outputs_tz_aware() -> None:
    outs = [
        tu.from_unix_s(1),
        tu.from_ms(1),
        tu.from_us(1),
        tu.from_iso("2026-11-26T12:19:05.863539Z"),
        tu.from_iso("2026-11-26T12:19:05-04:00"),
        tu.parse_order_ts("1725865012000000"),
        tu.parse_order_ts("2026-11-26T12:19:05Z"),
    ]
    for o in outs:
        assert o.tzinfo is UTC
        assert o.utcoffset() == timedelta(0)
