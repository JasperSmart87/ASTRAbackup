#!/usr/bin/env python3
"""
verify_invariants.py — mechanically pin cross-file invariants to source-of-truth.

RFE-Core2-inspired (their tests/doc_accuracy/verify_docs.py): some facts are
duplicated across files and MUST stay in lockstep, but nothing enforces it, so
they drift silently. The drift that motivated this guard: the project-rotation
"placeholder title" set is hard-coded in THREE places (dream.py ×2, omega_bridge.py
×1). If they diverge, project synthesis / rotation breaks with no error — exactly
the latent class of bug found during the bridge work.

Each check returns (ok, message). Exit 0 = all hold, 1 = at least one violated.
Greppable + AST-based; no imports of the project (so a broken module elsewhere
can't stop the guard running). Invoked by .githooks/pre-commit.

Add a check whenever you hard-code a fact in two places that must agree.
"""
from __future__ import annotations
import ast
import re
import sys

# The canonical placeholder-title set. dream.py's synthesis branch and the
# bridge's completion detector both compare titles against this; they must match.
CANONICAL_PLACEHOLDERS = {"", "None", "none", "Unnamed_Project", "Untitled", "untitled"}


def _read(path: str) -> str:
    try:
        return open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return ""


def _placeholder_sets(src: str, varnames):
    """Extract every assignment `<varname> = (...tuple of str...)` as a set."""
    found = []
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id in varnames:
                    if isinstance(node.value, (ast.Tuple, ast.List, ast.Set)):
                        vals = set()
                        ok = True
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                vals.add(elt.value)
                            else:
                                ok = False
                        if ok:
                            found.append((tgt.id, node.lineno, vals))
    return found


def check_placeholder_sets_agree():
    """All placeholder-title sets across dream.py + omega_bridge.py must equal
    CANONICAL_PLACEHOLDERS exactly."""
    sites = []
    sites += [("dream.py", *t) for t in _placeholder_sets(_read("dream.py"), {"_placeholder_titles"})]
    sites += [("omega_bridge.py", *t) for t in _placeholder_sets(_read("omega_bridge.py"), {"placeholders", "_ph"})]
    # omega_bridge.py also has placeholder-CONTENT rejection tuples (continuity
    # evidence sentinels like "ACTUAL RESULT") that happen to use the variable
    # name `placeholders`. Only sets sharing >=2 members with the canonical
    # TITLE set are title sets; >=2 (not >=1) so a half-drifted title set is
    # still flagged rather than silently reclassified as a content set.
    sites = [s for s in sites if len(s[3] & CANONICAL_PLACEHOLDERS) >= 2]
    if not sites:
        return False, "no placeholder-title sets found — did the variable get renamed?"
    bad = [f"{f}:{ln} {var}={sorted(vals)}" for (f, var, ln, vals) in sites
           if vals != CANONICAL_PLACEHOLDERS]
    if bad:
        return False, ("placeholder-title sets disagree with canonical "
                       f"{sorted(CANONICAL_PLACEHOLDERS)}: " + "; ".join(bad))
    return True, f"{len(sites)} placeholder-title set(s) all match canonical"


def check_bridge_reset_is_a_placeholder():
    """The completion detector must reset the title to a value INSIDE the
    placeholder set, or dream.py won't re-synthesise. (The legacy dream.py
    PROJECT COMPLETE path resets to 'Synthesizing next grand design...', which is
    NOT a placeholder — a known latent bug; the bridge must not repeat it.)"""
    src = _read("omega_bridge.py")
    m = re.search(r'save_project\(\s*title\s*=\s*"([^"]*)"', src)
    if not m:
        return False, "could not find the bridge's save_project(title=...) reset call"
    reset_title = m.group(1)
    if reset_title not in CANONICAL_PLACEHOLDERS:
        return False, (f"bridge resets title to {reset_title!r}, which is NOT in the "
                       f"placeholder set — project synthesis will not re-fire")
    return True, f"bridge reset title {reset_title!r} is a valid placeholder"


def check_stagnation_window_consistent():
    """_STAGNATION_WINDOW is referenced in the slice, the length guard, and the
    reason string. Just assert the constant exists and is a sane int."""
    src = _read("omega_bridge.py")
    m = re.search(r"_STAGNATION_WINDOW\s*=\s*(\d+)", src)
    if not m:
        return False, "_STAGNATION_WINDOW constant not found"
    w = int(m.group(1))
    if not (2 <= w <= 50):
        return False, f"_STAGNATION_WINDOW={w} outside sane band [2,50]"
    return True, f"_STAGNATION_WINDOW={w} present and sane"


def check_boredom_threshold_sane():
    """_BOREDOM_ROTATE_THRESHOLD must be a float in (0,1]; oracle.boredom() returns [0,1]."""
    src = _read("omega_bridge.py")
    m = re.search(r"_BOREDOM_ROTATE_THRESHOLD\s*=\s*([0-9.]+)", src)
    if not m:
        return False, "_BOREDOM_ROTATE_THRESHOLD not found"
    t = float(m.group(1))
    if not (0.0 < t <= 1.0):
        return False, f"_BOREDOM_ROTATE_THRESHOLD={t} not in (0,1]"
    if not re.search(r"def boredom\(", _read("oracle.py")):
        return False, "oracle.boredom() missing but bridge relies on it"
    return True, f"_BOREDOM_ROTATE_THRESHOLD={t} sane and oracle.boredom() exists"


def check_dream_project_complete_reset():
    """dream.py's legacy PROJECT COMPLETE handler must reset to a placeholder title
    (it historically used 'Synthesizing next grand design...', which is NOT one, so
    the path was inert). Pin it so it can't regress."""
    src = _read("dream.py")
    m = re.search(r'PROJECT COMPLETE.*?save_project\(\s*"([^"]*)"', src, re.S)
    if not m:
        return False, "could not find PROJECT COMPLETE save_project reset in dream.py"
    val = m.group(1)
    if val not in CANONICAL_PLACEHOLDERS:
        return False, (f"dream.py PROJECT COMPLETE resets to {val!r}, not a placeholder "
                       f"-> synthesis won't re-fire (the latent inert-reset bug)")
    return True, f"dream.py PROJECT COMPLETE reset {val!r} is a valid placeholder"


CHECKS = [
    check_placeholder_sets_agree,
    check_bridge_reset_is_a_placeholder,
    check_stagnation_window_consistent,
    check_boredom_threshold_sane,
    check_dream_project_complete_reset,
]


def main() -> int:
    bad = 0
    for chk in CHECKS:
        try:
            ok, msg = chk()
        except Exception as e:  # a check crashing is itself a failure
            ok, msg = False, f"check raised {type(e).__name__}: {e}"
        mark = "ok" if ok else "x "
        print(f"  {mark} {chk.__name__}: {msg}")
        if not ok:
            bad += 1
    if bad:
        print(f"\n[verify_invariants] {bad}/{len(CHECKS)} invariant(s) VIOLATED.")
        return 1
    print(f"[verify_invariants] all {len(CHECKS)} invariants hold.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
