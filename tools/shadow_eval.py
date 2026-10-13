#!/usr/bin/env python3
"""
shadow_eval.py -- Targeted A/B shadow eval for SELF_IMPROVE patches.

Called by self_checkpoint.py --post BEFORE committing a self-modification.
Takes the patched file and the old/new text from the active snapshot, infers
which function was changed, then runs only the test files most likely to cover
that function -- a fast targeted check on top of the global eval.

Why this matters: the global self_eval.py scores 180 tests but a change can
pass all 180 while silently breaking an edge case in a function that isn't
directly exercised by those tests. Shadow eval finds this by:
  1. Parsing the function name from the PATCH context in the snapshot.
  2. Grepping the test suite for tests referencing that function.
  3. Running only those targeted tests and reporting pass/fail.

Usage (called programmatically from self_checkpoint.py):
  from tools.shadow_eval import run_shadow_eval
  result = run_shadow_eval(target_file, description)
  # result = {"targeted_tests": N, "passed": N, "failed": N, "ok": bool}

Or standalone for debugging:
  python3 tools/shadow_eval.py --file dream_exec.py --desc "fix X"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

PROJECT = Path(__file__).parent.parent
SNAP_FILE = Path("tools/.self_mod_snapshot.json")

_FUNC_RE   = re.compile(r"\bdef\s+([a-zA-Z_]\w*)\s*\(")
_IMPORT_RE = re.compile(r"(?:from\s+\S+\s+import|import)\s+([a-zA-Z_][\w, ]+)")


def _snap_description() -> str:
    """Read description from active snapshot (empty string if absent)."""
    try:
        p = PROJECT / SNAP_FILE
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8")).get("description", "")
    except Exception as _e:
        print(f"[shadow_eval.py] suppressed: {_e}", flush=True)
    return ""


def _infer_function_names(target_file: str, description: str) -> List[str]:
    """Extract candidate function names from the target file + description.

    Strategy:
      1. Grep the target file for 'def ' lines — those are all its functions.
      2. Split description on spaces and look for words matching snake_case function names.
      3. Return the intersection (functions mentioned in description) or all (fallback).
    """
    file_path = PROJECT / target_file
    all_funcs: List[str] = []
    if file_path.exists():
        try:
            src = file_path.read_text(encoding="utf-8", errors="replace")
            all_funcs = _FUNC_RE.findall(src)
        except OSError as _e:
            print(f"[shadow_eval.py] suppressed: {_e}", flush=True)

    # Words in description that look like function names
    desc_words = set(re.findall(r"\b[a-z_][a-z0-9_]{2,}\b", (description or "").lower()))
    mentioned = [f for f in all_funcs if f.lower() in desc_words]
    return mentioned if mentioned else all_funcs[:5]  # fallback: first 5 from file


def _find_test_files(func_names: List[str], target_file: str) -> List[Path]:
    """Return test files that reference any of the given function names or the target module."""
    test_files: List[Path] = []
    target_module = Path(target_file).stem  # e.g. "dream_exec" from "dream_exec.py"
    seen: set = set()

    all_tests = sorted(PROJECT.glob("test_*.py"))
    # Never nest the full golden-path harness under shadow (recursion bomb).
    _exclude = {"test_golden_path.py"}
    for tf in all_tests:
        if tf.name in _exclude:
            continue
        if tf in seen:
            continue
        try:
            content = tf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Match if test file imports or references the module or any function
        if target_module in content:
            test_files.append(tf)
            seen.add(tf)
            continue
        for fn in func_names:
            if fn in content:
                test_files.append(tf)
                seen.add(tf)
                break

    return test_files[:6]  # cap at 6 test files to keep it fast


def _run_tests(test_files: List[Path]) -> Dict:
    """Report a complete pytest measurement, selection absence, or UNKNOWN.

    Exit status is part of the measurement. Collection errors, interruptions,
    timeout and missing summaries cannot masquerade as zero-failure passes.
    """
    if not test_files:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                "status": "NOT_SELECTED", "measured": False, "incomplete": False}
    cmd = [sys.executable, "-m", "pytest"] + [str(f) for f in test_files] + ["-q", "--tb=no"]
    env = dict(os.environ)
    # Nested SI must not re-enter golden/slow integration tests.
    env["ASTRA_IN_FAST_EVAL"] = "1"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           cwd=str(PROJECT), env=env, timeout=120)
    except (subprocess.TimeoutExpired, OSError) as error:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                "status": "UNKNOWN", "measured": False, "incomplete": True,
                "timed_out": isinstance(error, subprocess.TimeoutExpired),
                "error": f"{type(error).__name__}: {error}"[:500]}
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0,
              "xfailed": 0, "xpassed": 0}
    summary_found = False
    for line in r.stdout.splitlines():
        if not re.search(r"\bin\s+\d+(?:\.\d+)?s\b", line):
            continue
        matches = re.findall(r"\b(\d+)\s+(passed|failed|errors?|skipped|xfailed|xpassed)\b", line)
        if matches:
            counts = dict.fromkeys(counts, 0)
            for number, kind in matches:
                counts["errors" if kind == "error" else kind] = int(number)
            summary_found = True
    measured = counts["passed"] + counts["failed"] + counts["xpassed"]
    if r.returncode == 0 and summary_found and counts["failed"] == counts["errors"] == 0:
        status = "PASS" if measured else "NOT_SELECTED"
    elif r.returncode == 1 and summary_found and counts["failed"] > 0 and counts["errors"] == 0:
        status = "FAIL"
    elif r.returncode == 5 and not summary_found and "no tests ran" in r.stdout.lower():
        status = "NOT_SELECTED"
    else:
        status = "UNKNOWN"
    return {**counts, "status": status, "measured": status in ("PASS", "FAIL"),
            "incomplete": status == "UNKNOWN", "returncode": r.returncode,
            "error": (r.stderr or "Targeted pytest did not complete a valid measurement")[:500]
                     if status == "UNKNOWN" else None}


def run_shadow_eval(target_file: str, description: str = "") -> Dict:
    """Main entry point: run shadow eval for target_file + description.

    Returns dict with keys: targeted_tests, passed, failed, ok, test_files.
    """
    func_names = _infer_function_names(target_file, description)
    test_files = _find_test_files(func_names, target_file)

    if not test_files:
        return {
            "targeted_tests": 0,
            "passed": 0,
            "failed": 0,
            "ok": True,  # no targeted tests = vacuous pass
            "status": "NOT_SELECTED",
            "measured": False,
            "incomplete": False,
            "test_files": [],
            "note": "No targeted test files found; relying on global eval only.",
        }

    counts = _run_tests(test_files)
    total = sum(counts.get(kind, 0) for kind in
                ("passed", "failed", "errors", "skipped", "xfailed", "xpassed"))
    ok = counts["status"] in ("PASS", "NOT_SELECTED")

    return {
        "targeted_tests": total,
        "passed":         counts["passed"],
        "failed":         counts["failed"] + counts["errors"],
        "ok":             ok,
        "test_files":     [str(f.relative_to(PROJECT)) for f in test_files],
        "functions_checked": func_names[:5],
        "status": counts["status"],
        "measured": counts["measured"],
        "incomplete": counts["incomplete"],
        "skipped": counts.get("skipped", 0),
        "timed_out": counts.get("timed_out", False),
        "error": counts.get("error"),
        "returncode": counts.get("returncode"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ASTRA shadow A/B eval")
    ap.add_argument("--file", required=True, help="Target file that was patched")
    ap.add_argument("--desc", default="",    help="Description of the change")
    args = ap.parse_args()

    result = run_shadow_eval(args.file, args.desc)
    print("[shadow_eval] Target file:  {}".format(args.file))
    print("[shadow_eval] Test files:   {}".format(", ".join(result["test_files"]) or "none"))
    print("[shadow_eval] Functions:    {}".format(", ".join(result.get("functions_checked", [])) or "n/a"))
    print("[shadow_eval] Result:       {}/{} passed  {}".format(
        result["passed"], result["targeted_tests"],
        result["status"]))
    if result.get("note"):
        print("[shadow_eval] Note: {}".format(result["note"]))
    return 3 if result["status"] == "UNKNOWN" else (0 if result["ok"] else 1)


if __name__ == "__main__":
    sys.exit(main())
