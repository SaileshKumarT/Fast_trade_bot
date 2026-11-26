"""Local adapters for helpers owned by other steps.

Every item here is temporary.
TODO(merge): switch to deltabot.foundation.clock (Sleeper/Clock) and deltabot.foundation.numbers
(canonical_json) once 01 is merged; switch fee/contract math to deltabot.domain (02) and metric
definitions to deltabot.portfolio.metrics (08). The final R2 run MUST use the shared definitions.
"""

from __future__ import annotations

import json
import time
from decimal import Decimal
from typing import Any


def wall_clock_s() -> float:
    """TODO(merge): deltabot.foundation.clock.Clock."""
    return time.time()


def real_sleep(s: float) -> None:
    """TODO(merge): deltabot.foundation.clock.Sleeper (time.sleep is banned outside foundation.clock)."""
    time.sleep(s)


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        s = format(o.normalize(), "f")
        return "0" if s in ("-0", "-0.0") else s
    raise TypeError(f"not JSON serialisable: {type(o)!r}")


def canonical_json(obj: Any) -> bytes:
    """TODO(merge): deltabot.foundation.numbers.canonical_json (G10)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default, ensure_ascii=False).encode()


def monotonic_s() -> float:
    """TODO(merge): deltabot.foundation.clock.Clock.monotonic."""
    return time.monotonic()
