"""Dataset manifests (content hash, provenance) and the holdout seal.

The holdout is the last 6 months of every series. At R1 those rows are moved to separate files under
`data/<source>/holdout/` and their hashes recorded in `manifests/holdout_seal.json` (committed). They can
only be read through `open_holdout(..., open_flag=True, spec_hash=<frozen S1_SPEC hash>)`, which journals
the opening in `trials.jsonl`. A second opening under a different spec hash raises `HoldoutSpent`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

if TYPE_CHECKING:
    from deltabot.research.trials import TrialLog

DEC_COLS = ["open_dec", "high_dec", "low_dec", "close_dec", "volume_dec"]


def frame_sha256(df: pd.DataFrame) -> str:
    """SHA-256 of the canonical content: rows sorted by (time, decimal strings); stable across row order."""
    cols = ["time", *[c for c in DEC_COLS if c in df.columns]]
    canon = pd.DataFrame({"time": df["time"].astype("int64").astype(str)})
    for c in cols[1:]:
        canon[c] = [("" if (x is None or (isinstance(x, float) and x != x)) else str(x)) for x in df[c]]
    canon = canon.sort_values(cols, kind="mergesort")
    h = hashlib.sha256()
    h.update(("|".join(cols) + "\n").encode())
    for row in canon.itertuples(index=False):
        h.update(("|".join(row) + "\n").encode())
    return h.hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass(frozen=True)
class DatasetManifest:
    series: str
    source: str
    res: str
    start: int  # first bar open time, unix s
    end: int  # last bar open time, unix s
    rows: int
    sha256: str
    qa_summary: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> DatasetManifest:
        return cls(**json.loads(text))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json(), encoding="utf-8", newline="\n")


def manifest_for(df: pd.DataFrame, *, series: str, source: str, res: str,
                 qa_summary: dict[str, Any] | None = None) -> DatasetManifest:
    t = df["time"].astype("int64")
    return DatasetManifest(
        series=series, source=source, res=res,
        start=int(t.min()) if len(t) else 0, end=int(t.max()) if len(t) else 0,
        rows=len(df), sha256=frame_sha256(df), qa_summary=dict(qa_summary or {}),
    )


def combined_hash(hashes: list[str]) -> str:
    """Dataset hash for a set of series (order-independent)."""
    return hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()


# --------------------------------------------------------------------------- holdout


class HoldoutLocked(Exception):
    """Opening the holdout needs --open-holdout and --spec-hash=<frozen hash>."""


class HoldoutSpent(Exception):
    """The holdout was already opened under another spec hash."""


class HoldoutTampered(Exception):
    """A holdout file's hash differs from the R1 seal."""


@dataclass(frozen=True)
class HoldoutSeal:
    cutoff_s: int  # bars with open time >= cutoff_s are holdout
    files: dict[str, str]  # path relative to data_dir -> sha256 of the file bytes
    content: dict[str, str]  # same key -> frame_sha256 of the rows
    data_dir: str = ""

    def save(self, path: Path) -> None:
        d = asdict(self)
        d.pop("data_dir")  # machine-specific; not committed
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")

    @classmethod
    def load(cls, path: Path, data_dir: Path | None = None) -> HoldoutSeal:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        d["data_dir"] = str(data_dir or "")
        return cls(**d)


def seal_holdout(data_dir: Path, *, cutoff_s: int, seal_path: Path,
                 sources: tuple[str, ...] = ("prod",)) -> HoldoutSeal:
    """Move rows with time >= cutoff_s of every series parquet into data/<source>/holdout/ and hash them.

    Idempotent: if a holdout file already exists, the in-sample file must already be free of holdout rows.
    """
    from deltabot.research.download import read_series, write_series

    data_dir = Path(data_dir)
    files: dict[str, str] = {}
    content: dict[str, str] = {}
    for source in sources:
        src_dir = data_dir / source
        hold_dir = src_dir / "holdout"
        for p in sorted(src_dir.glob("*.parquet")):
            df = read_series(p)
            ins = df[df["time"] < cutoff_s]
            hold = df[df["time"] >= cutoff_s]
            hp = hold_dir / p.name
            if hp.exists():
                if len(hold):
                    raise HoldoutTampered(f"{p} still holds holdout rows although {hp} exists")
            else:
                hold_dir.mkdir(parents=True, exist_ok=True)
                write_series(hold, hp)
                write_series(ins, p)
            rel = hp.relative_to(data_dir).as_posix()
            files[rel] = file_sha256(hp)
            content[rel] = frame_sha256(read_series(hp))
    seal = HoldoutSeal(cutoff_s=int(cutoff_s), files=files, content=content, data_dir=str(data_dir))
    seal.save(seal_path)
    return seal


def verify_seal(seal: HoldoutSeal, data_dir: Path | None = None) -> None:
    base = Path(data_dir or seal.data_dir)
    for rel, sha in seal.files.items():
        p = base / rel
        if not p.exists() or file_sha256(p) != sha:
            raise HoldoutTampered(rel)


def open_holdout(seal: HoldoutSeal, *, trials: TrialLog, open_flag: bool, spec_hash: str | None,
                 data_dir: Path | None = None) -> dict[str, pd.DataFrame]:
    """The ONLY reader of holdout files. Journals the opening (and commits it) before reading."""
    from deltabot.research.download import read_series

    if not open_flag or not spec_hash:
        raise HoldoutLocked("holdout requires --open-holdout --spec-hash=<frozen S1_SPEC hash>")
    for r in trials.rows():
        if r.get("kind") == "holdout_open" and r["spec_hash"] != spec_hash:
            raise HoldoutSpent(f"holdout already opened under spec {r['spec_hash'][:12]}")
    verify_seal(seal, data_dir)
    trials.append({"kind": "holdout_open", "spec_hash": spec_hash, "seal_files": seal.files})
    base = Path(data_dir or seal.data_dir)
    return {rel: read_series(base / rel) for rel in sorted(seal.files)}
