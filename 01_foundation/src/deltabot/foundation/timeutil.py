"""Timestamp conversions (reference §4.2, §24.5). Every output is a tz-aware UTC datetime.

The exchange mixes seconds, milliseconds, microseconds and ISO-8601 strings. All conversion goes
through this module; arithmetic is exact (integer microseconds, never float).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

__all__ = [
    "floor_to_resolution",
    "from_iso",
    "from_ms",
    "from_unix_s",
    "from_us",
    "parse_order_ts",
    "to_us",
]

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_US_DIGITS = 16  # µs since epoch, years 2001..2286
_MS_DIGITS = 13


def _as_int(x: int | str) -> int:
    if isinstance(x, bool) or not isinstance(x, (int, str)):
        raise TypeError(f"expected int or str, got {type(x).__name__}")
    if isinstance(x, int):
        return x
    s = x.lstrip("-")
    if not s.isascii() or not s.isdigit() or len(x) - len(s) > 1:
        raise ValueError(f"not an integer timestamp: {x!r}")
    return int(x)


def from_us(x: int | str) -> datetime:
    """Microseconds since the Unix epoch -> UTC datetime."""
    return _EPOCH + timedelta(microseconds=_as_int(x))


def from_ms(x: int | str) -> datetime:
    """Milliseconds since the Unix epoch -> UTC datetime."""
    return _EPOCH + timedelta(milliseconds=_as_int(x))


def from_unix_s(x: int | str) -> datetime:
    """Seconds since the Unix epoch -> UTC datetime."""
    return _EPOCH + timedelta(seconds=_as_int(x))


def from_iso(x: str) -> datetime:
    """ISO-8601 with an explicit offset (``Z`` accepted) -> UTC datetime. Naive strings are refused."""
    dt = datetime.fromisoformat(x)
    if dt.tzinfo is None:
        raise ValueError(f"ISO timestamp without a UTC offset: {x!r}")
    return dt.astimezone(UTC)


def parse_order_ts(x: str) -> datetime:
    """Order ``created_at``/``updated_at``: a 16-digit µs string (docs) or ISO (reality, §24.5).

    A 13-digit value is refused (ms/µs ambiguity), as is any other all-digit length.
    """
    if x.isascii() and x.isdigit():
        if len(x) == _US_DIGITS:
            return from_us(x)
        if len(x) == _MS_DIGITS:
            raise ValueError(f"13-digit order timestamp is ambiguous (ms?), refusing: {x!r}")
        raise ValueError(f"order timestamp is not a 16-digit µs value: {x!r}")
    if not x:
        raise ValueError("empty order timestamp")
    return from_iso(x)


def to_us(dt: datetime) -> int:
    """tz-aware datetime -> integer microseconds since the Unix epoch (exact)."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime refused")
    return (dt - _EPOCH) // timedelta(microseconds=1)


def floor_to_resolution(ts_us: int, res_s: int) -> int:
    """Floor a µs timestamp to a bar boundary of ``res_s`` seconds, aligned to the UTC epoch."""
    if res_s <= 0:
        raise ValueError(f"resolution must be positive, got {res_s}")
    step = res_s * 1_000_000
    return ts_us - ts_us % step
