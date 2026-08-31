#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
blast_radius.py — Beyond X4: static import fan-out for an edit target.

ASTRA cannot SI this file (she must not mark her own changes cheap).
Score is in [0, 1]: 0 = isolated, 1 = hub touching many first-party modules.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent

_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))",
    re.M,
)


def _norm(path: str) -> str:
    return str(path or "").replace("\\", "/").lstrip("./")


def _module_name(rel: str) -> str:
    rel = _norm(rel)
    if rel.endswith(".py"):
        rel = rel[:-3]
    return rel.replace("/", ".")


def _read(rel: str) -> str:
    p = PROJECT / _norm(rel)
    if not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def first_party_modules() -> Set[str]:
    """Shallow first-party module names under project root."""
    out: Set[str] = set()
    for p in PROJECT.glob("*.py"):
        out.add(p.stem)
    for p in PROJECT.glob("astra_v4/*.py"):
        out.add("astra_v4." + p.stem)
    for p in PROJECT.glob("tools/*.py"):
        out.add("tools." + p.stem)
    for p in PROJECT.glob("astra_tools/*.py"):
        out.add("astra_tools." + p.stem)
    return out


def imports_of(rel: str) -> Set[str]:
    """Top-level imports from a file (best-effort AST + regex fallback)."""
    text = _read(rel)
    if not text:
        return set()
    names: Set[str] = set()
    try:
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    names.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    names.add(node.module.split(".")[0])
                    names.add(node.module)
    except SyntaxError:
        for m in _IMPORT_RE.finditer(text):
            raw = m.group(1) or m.group(2) or ""
            if raw:
                names.add(raw.split(".")[0])
                names.add(raw)
    return names


def importers_of(rel: str, *, scan_limit: int = 400) -> List[str]:
    """First-party files that import this module (name match)."""
    rel = _norm(rel)
    mod = _module_name(rel)
    base = Path(rel).stem
    hits: List[str] = []
    scanned = 0
    for p in list(PROJECT.glob("*.py")) + list(PROJECT.glob("astra_v4/*.py")) + list(
        PROJECT.glob("tools/*.py")
    ):
        scanned += 1
        if scanned > scan_limit:
            break
        try:
            r = p.relative_to(PROJECT).as_posix()
        except ValueError:
            continue
        if r == rel:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if base in text or mod in text:
            # cheap filter then import set
            imps = imports_of(r)
            if base in imps or mod in imps or any(
                base == x.split(".")[-1] for x in imps
            ):
                hits.append(r)
    return hits


def score(
    target_file: str,
    *,
    symbol: str = "",
) -> Dict[str, Any]:
    """Return blast_radius in [0,1] plus diagnostics.

    fan_in  = how many first-party files import this module
    fan_out = how many first-party modules this file imports
    """
    rel = _norm(target_file)
    fp = first_party_modules()
    raw_out = imports_of(rel)
    fan_out_mods = sorted(
        m for m in raw_out
        if m in fp or m.split(".")[0] in fp or any(
            m.startswith(x + ".") for x in fp
        )
    )
    # also count simple top-level first-party stems
    stems = {m.split(".")[0] for m in fp}
    fan_out = sorted({m.split(".")[0] for m in raw_out if m.split(".")[0] in stems})
    fan_in = importers_of(rel)

    # Normalise: hubs like dream_exec / continuity score high
    # 0 importers → 0; 20+ → 1
    in_n = len(fan_in)
    out_n = len(fan_out)
    in_s = min(1.0, in_n / 20.0)
    out_s = min(1.0, out_n / 15.0)
    # State files / json always high blast
    high_risk_suffix = (
        rel.endswith(".json")
        or "self_eval" in rel
        or rel.endswith("config.py")
        or "ledger" in rel
    )
    blast = max(in_s * 0.65 + out_s * 0.35, 0.85 if high_risk_suffix else 0.0)
    blast = round(min(1.0, blast), 4)
    return {
        "target_file": rel,
        "symbol": symbol or "",
        "blast_radius": blast,
        "fan_in": in_n,
        "fan_out": out_n,
        "importers_sample": fan_in[:12],
        "imports_sample": fan_out[:12],
        "high_risk_path": high_risk_suffix,
    }


def main() -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Blast radius for a target file")
    ap.add_argument("target", help="repo-relative path e.g. continuity.py")
    ap.add_argument("--symbol", default="")
    args = ap.parse_args()
    print(json.dumps(score(args.target, symbol=args.symbol), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
