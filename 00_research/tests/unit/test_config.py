import ast
from pathlib import Path

import pytest

from deltabot.research.config import load_research_config

SRC = Path(__file__).resolve().parents[2] / "src" / "deltabot" / "research"
PROD_HOST = "api.india.delta.exchange"


@pytest.mark.unit
@pytest.mark.ref("U-Q4")
def test_research_reads_production_url_only_from_research_toml():
    cfg = load_research_config()
    assert cfg.history_base_url == "https://" + PROD_HOST
    toml_text = (cfg.repo_root / "config" / "research.toml").read_text(encoding="utf-8")
    assert PROD_HOST in toml_text
    # No source file hard-codes the production host; only config.py names research.toml.
    readers = []
    for py in SRC.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        assert PROD_HOST not in text, f"{py} hard-codes the production host"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "research.toml" in node.value:
                readers.append(py.name)
    assert set(readers) <= {"config.py"}
