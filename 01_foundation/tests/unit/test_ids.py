"""Client order ids (§8.1, §24.5 cid_33_chars, G20). Decoding uses stdlib int(s, 36) as the oracle."""

from __future__ import annotations

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deltabot.foundation.ids import CidGenerator, CidOverflowError, new_run_id

pytestmark = pytest.mark.unit

MAX_RUN = 36**7 - 1  # 7 base36 chars


@pytest.mark.property
@pytest.mark.ref("§24.5:cid_33_chars")
@given(
    tag=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=3, max_size=3
    ),
    run_id=st.integers(min_value=0, max_value=MAX_RUN),
    seq=st.integers(min_value=0, max_value=36**22 - 2),
)
def test_cid_len_le_32_property(tag: str, run_id: int, seq: int) -> None:
    gen = CidGenerator(tag, run_id, seq)
    cid = gen.next()
    assert len(cid) <= 32
    assert cid[:3] == tag
    assert int(cid[3:10], 36) == run_id
    assert int(cid[10:], 36) == seq
    assert len(cid[10:]) >= 6
    assert int(gen.next()[10:], 36) == seq + 1


def test_cid_examples() -> None:
    gen = CidGenerator("dbt", 1764000000, 0)
    first = gen.next()
    assert first[:3] == "dbt" and len(first) == 16
    assert int(first[3:10], 36) == 1764000000 and first[10:] == "000000"
    assert gen.next()[10:] == "000001"
    assert CidGenerator("abc", 0, 35).next() == "abc" + "0000000" + "00000z"
    assert CidGenerator("abc", 1, 36**6).next() == "abc" + "0000001" + "1000000"


def test_cid_charset_alnum() -> None:
    gen = CidGenerator("X9z", 78364164095, 10**12)
    for _ in range(500):
        cid = gen.next()
        assert cid.isascii() and cid.isalnum()
    for bad in ("ab", "abcd", "a-b", "ab ", "äbc", ""):
        with pytest.raises(ValueError):
            CidGenerator(bad, 1, 0)
    for bad_seq in (-1,):
        with pytest.raises(ValueError):
            CidGenerator("abc", 1, bad_seq)


@pytest.mark.inv("INV-5")
def test_cid_unique_across_1000_restarts() -> None:
    """1000 restarts in two regimes that G20 covers.

    Phase A (500): the journal is intact, but the wall clock sometimes jumps back by up to 30 s and
    several restarts can fall inside the same second; ``last_run_id + 1`` keeps ids unique.
    Phase B (500): the journal can lose its tail (power cut); a restart takes >= 1 s and the clock
    never goes back, so the wall-clock floor keeps ids unique. (Both at once is not covered by the
    frozen formula; see PROGRESS.md "Questions".)
    """
    rng = random.Random(20261127)
    seen: set[str] = set()

    def run(run_id: int, restart: int) -> int:
        gen = CidGenerator("dbt", run_id, 0)
        n = rng.randint(0, 25)
        for _ in range(n):
            cid = gen.next()
            assert cid not in seen, f"collision {cid} at restart {restart}"
            seen.add(cid)
        return n

    journal: list[int] = []  # durable run_ids of a fake journal
    now_s = 1_764_000_000
    for restart in range(500):
        now_s += rng.choice([0, 0, 1, 2, 60]) if restart % 7 else -rng.randint(1, 30)
        run_id = new_run_id(journal[-1] if journal else None, now_s)
        run(run_id, restart)
        journal.append(run_id)

    now_s = max(now_s, journal[-1]) + 1  # phase B starts once the clock has caught up
    lost = 0
    for restart in range(500, 1000):
        now_s += rng.choice([1, 2, 5, 60, 3600])
        run_id = new_run_id(journal[-1] if journal else None, now_s)
        assert run_id == now_s  # clock floor dominates once the clock is ahead of the journal
        run(run_id, restart)
        journal.append(run_id)
        if rng.random() < 0.2:  # the journal tail with this run is lost
            journal.pop()
            lost += 1
    assert lost > 50
    assert len(seen) > 10_000


def test_run_id_overflow_raises_not_wraps() -> None:
    with pytest.raises(CidOverflowError):
        CidGenerator("abc", MAX_RUN + 1, 0)
    with pytest.raises(ValueError):
        CidGenerator("abc", -1, 0)
    with pytest.raises(CidOverflowError):
        new_run_id(MAX_RUN, 0)
    with pytest.raises(CidOverflowError):
        new_run_id(None, MAX_RUN + 1)
    assert new_run_id(MAX_RUN - 1, 0) == MAX_RUN
    # sequence overflow at 22 base36 chars (3 + 7 + 22 = 32)
    gen = CidGenerator("abc", 1, 36**22 - 1)
    last = gen.next()
    assert len(last) == 32
    with pytest.raises(CidOverflowError):
        gen.next()
    with pytest.raises(CidOverflowError):
        CidGenerator("abc", 1, 36**22)
    with pytest.raises(CidOverflowError):  # keeps refusing, never wraps
        gen.next()


def test_run_id_time_floor() -> None:
    assert new_run_id(None, 1_764_000_000) == 1_764_000_000
    assert new_run_id(5, 1_764_000_000) == 1_764_000_000
    assert new_run_id(1_764_000_005, 1_764_000_000) == 1_764_000_006
    assert new_run_id(1_764_000_000, 1_764_000_000) == 1_764_000_001
    assert new_run_id(0, 0) == 1
    with pytest.raises(ValueError):
        new_run_id(None, -1)
    with pytest.raises(ValueError):
        new_run_id(-5, 10)
