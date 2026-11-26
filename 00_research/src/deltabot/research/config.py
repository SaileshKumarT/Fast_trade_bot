"""Research-only configuration loader (U-Q4).

`config/research.toml` is the ONLY place the production history URL lives. Only this module
reads it. Runtime `Settings` (deltabot.foundation.config) must never see it.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

RESEARCH_TOML = Path("config") / "research.toml"


def find_repo_root(start: Path | None = None) -> Path:
    """Walk up from `start` (default: this file) to the folder holding config/research.toml."""
    here = (start or Path(__file__)).resolve()
    for p in [here, *here.parents]:
        if (p / RESEARCH_TOML).is_file():
            return p
    raise FileNotFoundError("config/research.toml not found above " + str(here))


@dataclass(frozen=True)
class ResearchConfig:
    history_base_url: str
    demo_base_url: str
    user_agent: str
    max_weight_per_s: float
    candle_weight: int
    request_timeout_s: float
    max_retries: int
    repo_root: Path

    @property
    def data_dir(self) -> Path:
        return self.repo_root / "data"

    @property
    def step_dir(self) -> Path:
        return self.repo_root / "00_research"

    @property
    def manifests_dir(self) -> Path:
        return self.step_dir / "manifests"

    @property
    def reports_dir(self) -> Path:
        return self.step_dir / "reports"

    def base_url(self, source: str) -> str:
        if source == "prod":
            return self.history_base_url
        if source == "demo":
            return self.demo_base_url
        raise ValueError(f"unknown source {source!r}")


def load_research_config(path: Path | None = None) -> ResearchConfig:
    if path is None:
        root = find_repo_root()
        path = root / RESEARCH_TOML
    else:
        root = path.resolve().parent.parent
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    if raw["max_weight_per_s"] > 20:
        raise ValueError("max_weight_per_s above the 20 weight/s per-IP etiquette cap (U-Q4.6)")
    return ResearchConfig(
        history_base_url=str(raw["history_base_url"]).rstrip("/"),
        demo_base_url=str(raw["demo_base_url"]).rstrip("/"),
        user_agent=str(raw["user_agent"]),
        max_weight_per_s=float(raw["max_weight_per_s"]),
        candle_weight=int(raw["candle_weight"]),
        request_timeout_s=float(raw["request_timeout_s"]),
        max_retries=int(raw["max_retries"]),
        repo_root=root,
    )
