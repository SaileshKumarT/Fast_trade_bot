"""Static leak lint (AST): bans forward-looking pandas idioms in research/backtest decision code.

Banned: shift(-k), merge_asof(direction="forward"|"nearest"), rolling(..., center=True), bfill / backfill,
resample(...).last() without label="left" and closed="left", and .iloc[i + ...].
"""

from __future__ import annotations

import ast
from pathlib import Path


def _is_negative(node: ast.AST) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return True
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and node.value < 0


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    for k in call.keywords:
        if k.arg == name:
            return k.value
    return None


def _const(node: ast.AST | None) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def scan_source(text: str, filename: str = "<src>") -> list[str]:
    tree = ast.parse(text, filename=filename)
    out: list[str] = []

    def hit(node: ast.AST, msg: str) -> None:
        out.append(f"{filename}:{getattr(node, 'lineno', 0)}: {msg}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr == "shift":
                arg = node.args[0] if node.args else _kw(node, "periods")
                if arg is not None and _is_negative(arg):
                    hit(node, "shift(-k) looks into the future")
            elif attr == "merge_asof":
                if _const(_kw(node, "direction")) in ("forward", "nearest"):
                    hit(node, "merge_asof forward/nearest")
            elif attr == "rolling":
                if _const(_kw(node, "center")) is True:
                    hit(node, "rolling(center=True)")
            elif attr in ("bfill", "backfill"):
                hit(node, attr)
            elif attr == "fillna" and _const(_kw(node, "method")) in ("bfill", "backfill"):
                hit(node, "fillna(method=bfill)")
            elif attr == "last" and isinstance(node.func.value, ast.Call):
                inner = node.func.value
                if isinstance(inner.func, ast.Attribute) and inner.func.attr == "resample":
                    if not (_const(_kw(inner, "label")) == "left" and _const(_kw(inner, "closed")) == "left"):
                        hit(node, 'resample().last() without label="left", closed="left"')
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "merge_asof":
            if _const(_kw(node, "direction")) in ("forward", "nearest"):
                hit(node, "merge_asof forward/nearest")
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "iloc":
            sl = node.slice
            parts = sl.elts if isinstance(sl, ast.Tuple) else [sl]
            for p in parts:
                for sub in ast.walk(p):
                    if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Add):
                        hit(node, ".iloc[i + ...] forward index")
                        break
    return out


def scan_paths(paths: list[Path]) -> list[str]:
    out: list[str] = []
    for root in paths:
        files = [root] if root.is_file() else sorted(root.rglob("*.py"))
        for f in files:
            out += scan_source(f.read_text(encoding="utf-8"), str(f))
    return out
