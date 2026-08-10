#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
immutable_check.py — Beyond X4: verify hash-pinned constitution files.

Mismatch is a HALT, not a warning. Also verifies this file is on the manifest.
ASTRA cannot SI this file or the manifest.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
MANIFEST = _TOOLS / "immutable_manifest.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def default_pin_paths() -> List[str]:
    """Constitution set only (WHAT_WE_NEED_NEXT 2026-07-30).

    Hash-pin stops human + ASTRA until re-pin. Developing mechanisms
    (curriculum, capability_bench, rate_metrics, …) stay on the SI deny-list
    so ASTRA cannot edit them, but are NOT hash-pinned so humans can land
    plan work without IMMUTABLE_CORE_HALT on every --pre.

    Note: the manifest file itself is not self-hashed (fixed-point problem).
    """
    return [
        "tools/immutable_check.py",
        "tools/blast_radius.py",
        "tools/resource_budget.py",
        "tools/kill_switch.py",
        "tools/self_eval.py",
        "tools/self_checkpoint.py",
    ]


# Files that must never be hash-pinned while listed as open plan surfaces.
# SI deny-list covers ASTRA; this set covers the pin-list hygiene test.
DEVELOPING_NOT_PINNED: List[str] = [
    "tools/curriculum.py",
    "tools/capability_bench.py",
    "tools/contract_harness.py",
    "tools/autonomy_price.py",
    "tools/rate_metrics.py",
    "tools/anti_goodhart.py",
    "tools/repo_health.py",
]


def build_manifest(paths: List[str] | None = None) -> Dict[str, Any]:
    pins = []
    for rel in paths or default_pin_paths():
        rel_n = rel.replace("\\", "/")
        if rel_n.endswith("immutable_manifest.json"):
            continue  # never self-pin
        p = PROJECT / rel_n
        if not p.is_file():
            pins.append({
                "file": rel_n,
                "sha256": None,
                "missing": True,
            })
            continue
        pins.append({
            "file": rel_n,
            "sha256": sha256_file(p),
            "missing": False,
        })
    return {
        "version": 1,
        "title": "ASTRA immutable core (Beyond X4)",
        "pins": pins,
    }


def write_manifest(paths: List[str] | None = None) -> Path:
    data = build_manifest(paths)
    MANIFEST.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return MANIFEST


def load_manifest() -> Dict[str, Any]:
    if not MANIFEST.is_file():
        return {"version": 1, "pins": [], "missing_manifest": True}
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"version": 1, "pins": [], "error": str(e)}


def verify(root: Path | None = None) -> Dict[str, Any]:
    """Return {ok, mismatches, missing, checked}."""
    root = root or PROJECT
    data = load_manifest()
    pins = data.get("pins") or []
    mismatches: List[Dict[str, str]] = []
    missing: List[str] = []
    checked = 0
    if data.get("missing_manifest"):
        return {
            "ok": False,
            "mismatches": [{"file": "tools/immutable_manifest.json", "why": "manifest absent"}],
            "missing": ["tools/immutable_manifest.json"],
            "checked": 0,
            "halt": True,
        }
    for pin in pins:
        if not isinstance(pin, dict):
            continue
        rel = str(pin.get("file") or "").replace("\\", "/")
        expect = pin.get("sha256")
        path = root / rel
        checked += 1
        if not path.is_file():
            missing.append(rel)
            mismatches.append({"file": rel, "why": "missing on disk"})
            continue
        if not expect:
            mismatches.append({"file": rel, "why": "no pinned hash"})
            continue
        got = sha256_file(path)
        if got != expect:
            mismatches.append({
                "file": rel,
                "why": "sha256 mismatch",
                "expected": str(expect)[:16] + "...",
                "got": got[:16] + "...",
            })
    # Self-check: this module must be pinned
    pinned_names = {str(p.get("file") or "") for p in pins if isinstance(p, dict)}
    if "tools/immutable_check.py" not in pinned_names:
        mismatches.append({
            "file": "tools/immutable_check.py",
            "why": "not listed in manifest (self-check fail)",
        })
    ok = len(mismatches) == 0
    return {
        "ok": ok,
        "mismatches": mismatches,
        "missing": missing,
        "checked": checked,
        "halt": not ok,
    }


def refuse_pre_if_immutable_broken(root: Path | None = None) -> Tuple[bool, str]:
    """For self_checkpoint --pre: False means HALT."""
    try:
        from kill_switch import is_tripped
        if is_tripped():
            return False, "KILL_SWITCH tripped — refuse all --pre"
    except Exception as _e:
        print(f"[immutable_check.py] suppressed: {_e}", flush=True)
    rep = verify(root)
    if rep.get("ok"):
        return True, "immutable core ok"
    detail = "; ".join(
        f"{m.get('file')}: {m.get('why')}" for m in (rep.get("mismatches") or [])[:5]
    )
    return False, (
        "IMMUTABLE_CORE_HALT: hash pin mismatch or missing constitution file. "
        f"{detail}. Re-pin only by human after review "
        "(python tools/immutable_check.py --write)."
    )


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA immutable core checker")
    ap.add_argument("--write", action="store_true", help="(Re)write manifest pins from disk")
    ap.add_argument("--check", action="store_true", help="Verify pins (default)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.write:
        path = write_manifest()
        print(f"wrote {path}")
        rep = verify()
        print(f"self-verify ok={rep['ok']} checked={rep['checked']}")
        return 0 if rep["ok"] else 1
    rep = verify()
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(f"immutable_check: ok={rep['ok']} checked={rep['checked']}")
        for m in rep.get("mismatches") or []:
            print(f"  HALT {m.get('file')}: {m.get('why')}")
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
