#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
contract_harness.py — Beyond X2: contract-first patch verification.

A contract is a small pytest/assert module that:
  - must_fail_before  (on pre tree / current tree before accept)
  - must_pass_after   (after the patch)
  - never regresses once accepted into the corpus

Linter rejects tautologies (assert True), files that import nothing from the
target, and tests with no assertion referencing the changed surface.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
CONTRACTS_DIR = _TOOLS / "contracts"
REGISTRY = CONTRACTS_DIR / "registry.json"
PYTHON = sys.executable


def _ensure_dirs() -> None:
    CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    init = CONTRACTS_DIR / "__init__.py"
    if not init.is_file():
        init.write_text("# ASTRA contract corpus (Beyond X2)\n", encoding="utf-8")


def load_registry() -> List[Dict[str, Any]]:
    _ensure_dirs()
    if not REGISTRY.is_file():
        return []
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        return list(data.get("contracts") or [])
    except (OSError, json.JSONDecodeError):
        return []


def save_registry(items: List[Dict[str, Any]]) -> None:
    _ensure_dirs()
    REGISTRY.write_text(
        json.dumps({"version": 1, "contracts": items}, indent=2) + "\n",
        encoding="utf-8",
    )


def lint_contract_source(
    source: str,
    *,
    target_file: str = "",
    symbol: str = "",
) -> Tuple[bool, List[str]]:
    """Return (ok, problems). Rejects tautologies and empty imports of target."""
    problems: List[str] = []
    if not source or not source.strip():
        return False, ["empty contract source"]
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return False, [f"syntax error: {e}"]

    # Collect asserts
    asserts: List[ast.Assert] = [
        n for n in ast.walk(tree) if isinstance(n, ast.Assert)
    ]
    if not asserts:
        # allow pytest style test_ functions without bare assert if they call assert via pytest — still require Assert nodes
        problems.append("no assert statements (need ≥1 real assertion)")

    for node in asserts:
        # reject assert True / assert 1
        t = node.test
        if isinstance(t, ast.Constant) and t.value is True:
            problems.append("tautology: assert True")
        if isinstance(t, ast.Constant) and t.value == 1:
            problems.append("tautology: assert 1")
        if isinstance(t, ast.Name) and t.id in ("True",):
            problems.append("tautology: assert True")

    # Must import or name the target module / symbol
    target = str(target_file or "").replace("\\", "/").replace(".py", "")
    base = Path(target).stem if target else ""
    text = source
    if target_file and base:
        imports_target = (
            base in text
            or target.replace("/", ".") in text
            or f"import {base}" in text
            or f"from {base}" in text
            or (symbol and symbol in text)
        )
        if not imports_target:
            problems.append(
                f"contract never references target {target_file!r} or symbol {symbol!r}"
            )

    # Must not be only pass
    body_nodes = [
        n for n in tree.body
        if not isinstance(n, (ast.Import, ast.ImportFrom, ast.Expr))
    ]
    if not body_nodes and not asserts:
        problems.append("no executable body")

    return (len(problems) == 0, problems)


def run_contract_file(path: Path, *, timeout: int = 60) -> Dict[str, Any]:
    """Run a contract file with pytest or as a script. Returns {ok, rc, out}."""
    if not path.is_file():
        return {"ok": False, "rc": 2, "out": "missing file"}
    # Prefer pytest -q path
    try:
        r = subprocess.run(
            [PYTHON, "-m", "pytest", "-q", "--tb=line", str(path)],
            cwd=str(PROJECT),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (r.stdout or "") + (r.stderr or "")
        # pytest rc 0 = pass, 1 = fail, 5 = no tests collected
        if r.returncode == 5:
            # fall back to exec as script
            r2 = subprocess.run(
                [PYTHON, str(path)],
                cwd=str(PROJECT),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            out2 = (r2.stdout or "") + (r2.stderr or "")
            return {
                "ok": r2.returncode == 0,
                "rc": r2.returncode,
                "out": out2[-2000:],
                "mode": "script",
            }
        return {
            "ok": r.returncode == 0,
            "rc": r.returncode,
            "out": out[-2000:],
            "mode": "pytest",
        }
    except subprocess.TimeoutExpired:
        # no_result: the contract did not run. Distinct from ok=False, which
        # means it ran and failed. must_fail_before treats those opposite ways.
        return {"ok": False, "no_result": True, "rc": -1,
                "out": "timeout after {}s".format(timeout), "mode": "pytest"}
    except Exception as e:
        return {"ok": False, "no_result": True, "rc": -2,
                "out": str(e), "mode": "error"}


def lint_file(path: Path, *, target_file: str = "", symbol: str = "") -> Tuple[bool, List[str]]:
    try:
        src = path.read_text(encoding="utf-8")
    except OSError as e:
        return False, [str(e)]
    return lint_contract_source(src, target_file=target_file, symbol=symbol)


def verify_pre(
    contract_path: str,
    *,
    target_file: str = "",
    symbol: str = "",
    must_fail_before: bool = True,
) -> Dict[str, Any]:
    """X2 step 1: contract must fail on pre tree (if must_fail_before)."""
    path = Path(contract_path)
    if not path.is_file():
        path = PROJECT / contract_path
    ok_lint, problems = lint_file(path, target_file=target_file, symbol=symbol)
    if not ok_lint:
        return {
            "ok": False,
            "stage": "lint",
            "problems": problems,
            "detail": "contract failed linter",
        }
    result = run_contract_file(path)
    if must_fail_before:
        # A contract that never ran has not failed as required. Reading a
        # timeout as "correctly failed" lets a contract that proves nothing
        # through the gate built to catch exactly that -- and the SI machinery
        # then trusts it as evidence the fix was real.
        if result.get("no_result"):
            return {
                "ok": False,
                "stage": "must_fail_before",
                "detail": ("contract did not run ({}), so it has not failed "
                           "as required -- this is an absent result, not a "
                           "passing gate").format(result.get("out", "no result")),
                "run": result,
            }
        # must NOT pass before patch
        if result.get("ok"):
            return {
                "ok": False,
                "stage": "must_fail_before",
                "detail": "contract already passes on pre tree (no-op / tautology)",
                "run": result,
            }
        return {
            "ok": True,
            "stage": "must_fail_before",
            "detail": "contract fails before patch as required",
            "run": result,
        }
    return {"ok": True, "stage": "pre_skip", "run": result}


def verify_post(
    contract_path: str,
    *,
    target_file: str = "",
    symbol: str = "",
    must_pass_after: bool = True,
) -> Dict[str, Any]:
    """X2 step 2: contract must pass after patch."""
    path = Path(contract_path)
    if not path.is_file():
        path = PROJECT / contract_path
    ok_lint, problems = lint_file(path, target_file=target_file, symbol=symbol)
    if not ok_lint:
        return {"ok": False, "stage": "lint", "problems": problems}
    result = run_contract_file(path)
    if must_pass_after and not result.get("ok"):
        return {
            "ok": False,
            "stage": "must_pass_after",
            "detail": "contract still fails after patch",
            "run": result,
        }
    return {
        "ok": True,
        "stage": "must_pass_after",
        "detail": "contract passes after patch",
        "run": result,
    }


def verify_corpus_no_regression(
    *,
    exclude_path: str = "",
    timeout_each: int = 45,
) -> Dict[str, Any]:
    """X2 step 3: all accepted registry contracts still pass."""
    items = load_registry()
    failed = []
    passed = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("status") not in (None, "accepted", "active"):
            continue
        rel = str(item.get("test") or item.get("path") or "")
        if not rel:
            continue
        if exclude_path and rel.replace("\\", "/") == exclude_path.replace("\\", "/"):
            continue
        path = PROJECT / rel if not Path(rel).is_file() else Path(rel)
        if not path.is_file():
            failed.append({"test": rel, "why": "missing"})
            continue
        r = run_contract_file(path, timeout=timeout_each)
        if r.get("ok"):
            passed += 1
        else:
            failed.append({"test": rel, "why": "regressed", "rc": r.get("rc")})
    return {
        "ok": len(failed) == 0,
        "passed": passed,
        "failed": failed,
        "total": passed + len(failed),
    }


def accept_contract(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Append contract to registry after successful post verify."""
    items = load_registry()
    entry = {
        "id": meta.get("id") or f"c_{int(time.time())}",
        "claim": meta.get("claim") or "",
        "kind": meta.get("kind") or "property",
        "test": meta.get("test") or meta.get("path") or "",
        "target_file": meta.get("target_file") or "",
        "symbol": meta.get("symbol") or "",
        "must_fail_before": bool(meta.get("must_fail_before", True)),
        "must_pass_after": bool(meta.get("must_pass_after", True)),
        "status": "accepted",
        "accepted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    # dedupe by test path
    items = [
        i for i in items
        if not (
            isinstance(i, dict)
            and str(i.get("test") or "") == entry["test"]
        )
    ]
    items.append(entry)
    save_registry(items)
    return entry


def run_si_contract_gate(snap: dict) -> Dict[str, Any]:
    """Used by self_checkpoint --post when snap carries contract fields.

    snap keys:
      contract_path / contract_test
      contract_must_fail_before (default True) — only checked at --pre
      contract_must_pass_after (default True)
      skip_corpus (bool)
    """
    rel = (
        snap.get("contract_path")
        or snap.get("contract_test")
        or snap.get("contract")
        or ""
    )
    rel = str(rel).strip()
    if not rel:
        return {"ok": True, "skipped": True, "detail": "no contract on snap"}

    target = str(snap.get("target_file") or "")
    symbol = str(snap.get("symbol") or snap.get("contract_symbol") or "")
    must_pass = bool(snap.get("contract_must_pass_after", True))

    post = verify_post(
        rel, target_file=target, symbol=symbol, must_pass_after=must_pass
    )
    if not post.get("ok"):
        return {"ok": False, "stage": "post", "post": post}

    if not snap.get("skip_corpus"):
        corpus = verify_corpus_no_regression(exclude_path=rel)
        if not corpus.get("ok"):
            return {"ok": False, "stage": "corpus", "corpus": corpus, "post": post}

    # accept into registry
    entry = accept_contract({
        "id": snap.get("contract_id"),
        "claim": snap.get("contract_claim") or snap.get("description") or "",
        "test": rel,
        "target_file": target,
        "symbol": symbol,
        "must_fail_before": snap.get("contract_must_fail_before", True),
        "must_pass_after": must_pass,
    })
    return {"ok": True, "stage": "accepted", "entry": entry, "post": post}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA contract harness (X2)")
    ap.add_argument("--lint", metavar="FILE")
    ap.add_argument("--target", default="")
    ap.add_argument("--symbol", default="")
    ap.add_argument("--pre", metavar="FILE", help="must_fail_before check")
    ap.add_argument("--post", metavar="FILE", help="must_pass_after check")
    ap.add_argument("--corpus", action="store_true", help="run registry regression")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    def out(obj: dict) -> int:
        if args.json:
            print(json.dumps(obj, indent=2))
        else:
            print(obj)
        return 0 if obj.get("ok", True) else 1

    if args.lint:
        ok, problems = lint_file(
            Path(args.lint), target_file=args.target, symbol=args.symbol
        )
        return out({"ok": ok, "problems": problems})
    if args.pre:
        return out(verify_pre(args.pre, target_file=args.target, symbol=args.symbol))
    if args.post:
        return out(verify_post(args.post, target_file=args.target, symbol=args.symbol))
    if args.corpus:
        return out(verify_corpus_no_regression())
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
