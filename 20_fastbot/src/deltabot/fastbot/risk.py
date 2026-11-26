"""Position sizing (S1-R36) and the daily loss guard / kill state.

Thresholds come from config ``[risk]`` as negative fractions of equity:
- ``daily_stop``    (e.g. -0.025): day PnL / day-start equity at or below it -> DAY_STOP (no entries until the
  next UTC day; positions are kept with their stops);
- ``flatten_at``    (e.g. -0.04): day PnL at or below it -> LOCKED and flatten;
- ``drawdown_lock`` (e.g. -0.12): equity vs the peak at or below it -> LOCKED and flatten.
LOCKED is persisted and survives restarts and day rolls; only ``unlock`` clears it.
Deposits (demo reloads) shift the day-start and peak baselines, so they are never counted as PnL.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from decimal import ROUND_FLOOR, Decimal
from enum import StrEnum
from pathlib import Path


def size_contracts(equity_usd: Decimal, entry: Decimal, stop: Decimal, contract_value: Decimal,
                   risk_frac: Decimal, max_contracts: int) -> int:
    """``floor(equity * risk_frac / (|entry - stop| * contract_value))``, capped at ``max_contracts``.

    Never rounds up. 0 means skip (also for non-positive equity, risk, distance or contract value).
    """
    dist = abs(Decimal(entry) - Decimal(stop))
    risk_usd = Decimal(equity_usd) * Decimal(risk_frac)
    cv = Decimal(contract_value)
    if dist <= 0 or cv <= 0 or risk_usd <= 0 or max_contracts <= 0:
        return 0
    n = int((risk_usd / (dist * cv)).to_integral_value(rounding=ROUND_FLOOR))
    return max(0, min(n, int(max_contracts)))


class KillState(StrEnum):
    NORMAL = "NORMAL"
    DAY_STOP = "DAY_STOP"
    LOCKED = "LOCKED"


def _utc_day(now_s: int) -> str:
    return datetime.fromtimestamp(now_s, UTC).strftime("%Y-%m-%d")


def _dec(v: object) -> Decimal | None:
    return None if v is None else Decimal(str(v))


class DailyGuard:
    def __init__(self, state_path: Path, daily_stop: Decimal, flatten_at: Decimal, drawdown_lock: Decimal) -> None:
        self.path = Path(state_path)
        self.daily_stop = Decimal(str(daily_stop))
        self.flatten_at = Decimal(str(flatten_at))
        self.drawdown_lock = Decimal(str(drawdown_lock))
        for name, v in (("daily_stop", self.daily_stop), ("flatten_at", self.flatten_at),
                        ("drawdown_lock", self.drawdown_lock)):
            if v >= 0:
                raise ValueError(f"{name} must be a negative fraction, got {v}")
        self._state = KillState.NORMAL
        self._day: str | None = None
        self._day_start: Decimal | None = None
        self._peak: Decimal | None = None
        self._last_equity: Decimal | None = None
        self._deposits_total = Decimal(0)
        self._reason: str | None = None
        self._flatten = False
        self._load()

    # ------------------------------------------------------------------ persistence

    def _load(self) -> None:
        if not self.path.exists():
            return
        d = json.loads(self.path.read_text(encoding="utf-8"), parse_float=Decimal)
        self._state = KillState(d.get("state", KillState.NORMAL))
        self._day = d.get("day")
        self._day_start = _dec(d.get("day_start_equity"))
        self._peak = _dec(d.get("peak_equity"))
        self._last_equity = _dec(d.get("last_equity"))
        self._deposits_total = _dec(d.get("deposits_total")) or Decimal(0)
        self._reason = d.get("reason")
        self._flatten = bool(d.get("flatten", False)) or self._state is KillState.LOCKED

    def _save(self) -> None:
        d = {
            "state": str(self._state),
            "day": self._day,
            "day_start_equity": None if self._day_start is None else str(self._day_start),
            "peak_equity": None if self._peak is None else str(self._peak),
            "last_equity": None if self._last_equity is None else str(self._last_equity),
            "deposits_total": str(self._deposits_total),
            "reason": self._reason,
            "flatten": self._flatten,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # ------------------------------------------------------------------ API

    @property
    def state(self) -> KillState:
        return self._state

    @property
    def reason(self) -> str | None:
        return self._reason

    def update(self, equity_usd: Decimal, now_s: int) -> KillState:
        eq = Decimal(equity_usd)
        day = _utc_day(now_s)
        if self._day != day or self._day_start is None:
            self._day = day
            self._day_start = eq
            if self._state is KillState.DAY_STOP:
                self._state = KillState.NORMAL
                self._reason = None
        if self._peak is None or eq > self._peak:
            self._peak = eq
        self._last_equity = eq

        if self._state is not KillState.LOCKED:
            day_ret = (eq - self._day_start) / self._day_start if self._day_start > 0 else Decimal(0)
            dd = (eq - self._peak) / self._peak if self._peak > 0 else Decimal(0)
            if dd <= self.drawdown_lock:
                self._lock(f"drawdown {dd:.4%} <= {self.drawdown_lock}")
            elif day_ret <= self.flatten_at:
                self._lock(f"day pnl {day_ret:.4%} <= flatten_at {self.flatten_at}")
            elif day_ret <= self.daily_stop and self._state is KillState.NORMAL:
                self._state = KillState.DAY_STOP
                self._reason = f"day pnl {day_ret:.4%} <= daily_stop {self.daily_stop}"
        self._save()
        return self._state

    def _lock(self, reason: str) -> None:
        self._state = KillState.LOCKED
        self._flatten = True
        self._reason = reason

    def lock(self, reason: str) -> None:
        """Manual lock (kill CLI): LOCKED + flatten, persisted; only ``unlock`` clears it."""
        self._lock(f"manual: {reason}")
        self._save()

    def record_deposit(self, amount_usd: Decimal) -> None:
        """A reload/deposit is not PnL: shift the day-start and peak baselines by the amount."""
        amt = Decimal(amount_usd)
        self._deposits_total += amt
        if self._day_start is not None:
            self._day_start += amt
        if self._peak is not None:
            self._peak += amt
        self._save()

    def must_flatten(self) -> bool:
        return self._state is KillState.LOCKED and self._flatten

    def can_enter(self) -> bool:
        return self._state is KillState.NORMAL

    def unlock(self, reason: str) -> None:
        """Manual unlock: back to NORMAL; baselines reset to the last equity so the lock does not re-fire."""
        self._state = KillState.NORMAL
        self._flatten = False
        self._reason = f"unlocked: {reason}"
        if self._last_equity is not None:
            self._day_start = self._last_equity
            self._peak = self._last_equity
        self._save()
