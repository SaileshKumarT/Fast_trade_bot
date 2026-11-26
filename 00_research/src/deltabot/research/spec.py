"""S1_SPEC.md content hash and R3 artifact.

CLI: python -m deltabot.research.spec --write-r3
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

STEP_DIR = Path(__file__).resolve().parents[3]
SPEC_PATH = STEP_DIR / "S1_SPEC.md"
R3_PATH = STEP_DIR / "reports" / "R3.json"


def spec_text(path: Path = SPEC_PATH) -> str:
    return Path(path).read_bytes().decode("utf-8").replace("\r\n", "\n")


def spec_hash(path: Path = SPEC_PATH) -> str:
    """SHA-256 of S1_SPEC.md with LF line endings."""
    return hashlib.sha256(spec_text(path).encode("utf-8")).hexdigest()


def spec_version(path: Path = SPEC_PATH) -> str:
    m = re.search(r"\*\*Version:\*\*\s*([0-9]+\.[0-9]+\.[0-9]+)", spec_text(path))
    if not m:
        raise ValueError("S1_SPEC.md has no semantic version")
    return m.group(1)


def rule_ids(path: Path = SPEC_PATH) -> list[str]:
    return re.findall(r"\*\*(S1-R\d{2})\b", spec_text(path))


def recorded_hash(path: Path = R3_PATH) -> str:
    return str(json.loads(Path(path).read_text(encoding="utf-8"))["spec_hash"])


def write_r3(path: Path = R3_PATH) -> dict[str, object]:
    r3 = {
        "artifact": "R3", "generated_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "spec": "00_research/S1_SPEC.md", "spec_version": spec_version(), "spec_hash": spec_hash(),
        "rule_ids": rule_ids(), "status": "frozen",
        "gate": ["test_s1_spec_has_every_mandatory_field", "test_spec_hash_matches_recorded"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(r3, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return r3


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="deltabot.research.spec")
    ap.add_argument("--write-r3", action="store_true")
    a = ap.parse_args(argv)
    if a.write_r3:
        if R3_PATH.exists():
            raise SystemExit("R3 already written: the spec is frozen (new version => new R3 by hand)")
        print(json.dumps(write_r3(), indent=1))
    else:
        print(spec_hash())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
