"""Client order ids (reference §8.1, §24.5; addendum G20).

Format: ``{bot_tag:3}{run_id base36, 7 chars}{seq base36, >= 6 chars}``, at most 32 characters,
ASCII alphanumeric only, never reused. ``run_id`` has a wall-clock floor so a lost journal tail can
never make a new run reuse an old prefix. Overflow raises; nothing ever wraps.
"""

from __future__ import annotations

__all__ = ["CID_MAX_LEN", "CidGenerator", "CidOverflowError", "new_run_id"]

CID_MAX_LEN = 32
_TAG_LEN = 3
_RUN_LEN = 7
_SEQ_MIN_LEN = 6
_SEQ_MAX_LEN = CID_MAX_LEN - _TAG_LEN - _RUN_LEN  # 22
_RUN_LIMIT = 36**_RUN_LEN  # exclusive
_SEQ_LIMIT = 36**_SEQ_MAX_LEN  # exclusive
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


class CidOverflowError(ValueError):
    """run_id or seq no longer fits the 32-char cid format."""


def _b36(n: int, width: int) -> str:
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = _DIGITS[r] + out
    return out.rjust(width, "0")


def _check_run_id(run_id: int) -> None:
    if run_id < 0:
        raise ValueError(f"run_id must be >= 0, got {run_id}")
    if run_id >= _RUN_LIMIT:
        raise CidOverflowError(f"run_id {run_id} exceeds {_RUN_LEN} base36 chars")


def new_run_id(last_run_id: int | None, now_s: int) -> int:
    """``max(last_run_id + 1, now_s)``: strictly after the journal, and never below wall-clock seconds."""
    if now_s < 0:
        raise ValueError(f"now_s must be >= 0, got {now_s}")
    if last_run_id is not None and last_run_id < 0:
        raise ValueError(f"last_run_id must be >= 0, got {last_run_id}")
    run_id = now_s if last_run_id is None else max(last_run_id + 1, now_s)
    _check_run_id(run_id)
    return run_id


class CidGenerator:
    """Generates unique cids for one run. ``start_seq`` comes from the journal on restart."""

    __slots__ = ("_prefix", "_seq")

    def __init__(self, bot_tag: str, run_id: int, start_seq: int) -> None:
        if len(bot_tag) != _TAG_LEN or not (bot_tag.isascii() and bot_tag.isalnum()):
            raise ValueError(f"bot_tag must be {_TAG_LEN} ASCII alphanumeric chars, got {bot_tag!r}")
        _check_run_id(run_id)
        if start_seq < 0:
            raise ValueError(f"start_seq must be >= 0, got {start_seq}")
        if start_seq >= _SEQ_LIMIT:
            raise CidOverflowError(f"start_seq {start_seq} exceeds {_SEQ_MAX_LEN} base36 chars")
        self._prefix = bot_tag + _b36(run_id, _RUN_LEN)
        self._seq = start_seq

    def next(self) -> str:
        """Return the next cid. Raises ``CidOverflowError`` once the sequence space is exhausted."""
        if self._seq >= _SEQ_LIMIT:
            raise CidOverflowError("cid sequence exhausted for this run")
        cid = self._prefix + _b36(self._seq, _SEQ_MIN_LEN)
        self._seq += 1
        return cid
