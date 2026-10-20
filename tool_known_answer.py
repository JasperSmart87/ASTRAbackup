"""tool_known_answer.py - ASTRA_TOOL_KNOWN_ANSWER (default 1; 0 = the tool gate
as before: ast-parse, hygiene, stub guard and selftest only).

Live 2026-10-15 03:38: a FORGE replaced box_count_dimension in
astra_tools/fractals.py with a version whose box size is width/scale (never
smaller than the whole cloud) and which never uses epsilon, so it returns
about -0.3 for every point cloud. The same write added a sierpinski_carpet
that crashes on its own defaults (n_points=1e6 is a float). The selftest
exited 0, so the gate accepted it. Four runs then printed box_dim=-0.3, were
salvaged as measured evidence, and C9 was settled 'supported' on them.

A selftest only proves the code runs. This gate also gives every ADDED or
CHANGED public def (against the previous version) inputs whose answer is
known before it runs, chosen from what kind of tool the def is:

  dimension estimator   (its name says dimension / box count / hausdorff ...)
      a straight line of 4000 points            -> about 1.0  (0.85 - 1.15)
      a chaos-game Sierpinski triangle, 8000 pts -> log3/log2 = 1.585 (1.4 - 1.7)
      refused when both inputs give the same number, when a value is below 0
      or above the dimension of the space the points live in, or when either
      answer is missed.
  component counter     (betti / components / clusters in its name)
      one 20x20 grid at spacing 0.01             -> 1
      the same grid twice, 100 apart             -> 2
  generator             (any other def that returns an array of points when
                         called with its own defaults, or a small order/size)
      must return at least one point, all coordinates finite, and must not
      crash on its own default arguments.

The inputs are built here from fixed seeds; nothing is read from her data.
The defs run in a child process whose working directory is a fresh temp
folder, so a def that writes files cannot write into her folders, and a def
that hangs cannot stall the gate (it is refused with the timeout as fact).
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

SWITCH = "ASTRA_TOOL_KNOWN_ANSWER"
_MARK = "KNOWN_ANSWER_JSON:"

_DIMENSION = re.compile(r"dimension|box_?count|boxcount|hausdorff|minkowski|(?:^|_)dim(?:_|$)", re.I)
_COMPONENTS = re.compile(r"betti|(?:^|_)b_?0(?:_|$)|components?|clusters?", re.I)
_NOT_CALLED = re.compile(
    r"^(?:save|write|plot|load|read|export|import|delete|remove|run|main|train|show|"
    r"draw|print|test|selftest|demo|download|upload|send|open|play|record)(?:_|$)", re.I)
_ORDER_NAMES = {"order", "depth", "level", "levels", "iterations", "iteration", "n_iter",
                "n_iterations", "iters", "iter", "n", "k", "o"}
_SIZE_NAMES = {"n_points", "num_points", "npoints", "npts", "n_pts", "size", "n_samples",
               "samples", "count", "points_count"}
_CRASH_TYPES = ("TypeError", "ValueError", "IndexError", "ZeroDivisionError", "NameError",
                "AttributeError", "KeyError", "UnboundLocalError")


def on() -> bool:
    return os.environ.get(SWITCH, "1") != "0"


def changed_public_defs(content: str, prev: Optional[str]) -> List[str]:
    """Top-level public defs this write adds or changes (AST compared)."""
    tree = ast.parse(content or "")
    old: Dict[str, str] = {}
    if prev:
        try:
            for n in ast.parse(prev).body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    old[n.name] = ast.dump(n, include_attributes=False)
        except SyntaxError:
            old = {}
    out = []
    for n in tree.body:
        if not isinstance(n, ast.FunctionDef) or n.name.startswith("_"):
            continue
        if old.get(n.name) == ast.dump(n, include_attributes=False):
            continue
        if n.name not in out:
            out.append(n.name)
    return out


def kind_of(name: str) -> str:
    if _DIMENSION.search(name):
        return "dimension"
    if _COMPONENTS.search(name):
        return "components"
    if _NOT_CALLED.search(name):
        return ""
    return "generator"


def check(file_path: str, prev: Optional[str], timeout: float = 60.0,
          python: Optional[str] = None) -> Tuple[Optional[str], List[str]]:
    """(error to bounce, notes). error None = accepted by this gate.

    notes says what was checked and what could not be, so nothing passes
    silently."""
    if not on():
        return None, []
    with open(file_path, "r", encoding="utf-8") as fh:
        content = fh.read()
    names = changed_public_defs(content, prev)
    targets = [(n, kind_of(n)) for n in names]
    targets = [(n, k) for n, k in targets if k]
    base = os.path.basename(file_path)
    if not targets:
        return None, [f"{base}: no added/changed def to check against a known answer"]
    results, why = _run_child(file_path, targets, timeout, python)
    if results is None:
        if why.startswith("timeout"):
            return (f"ERROR: the known-answer check of the INSTRUMENT {base} did not finish "
                    f"within {int(timeout)} s on its test inputs (defs checked: "
                    f"{', '.join(n for n, _ in targets)}), so the tool is unverified. "
                    f"The previous version is kept. Make it finish on a few thousand points "
                    f"and FORGE again."), []
        return (f"ERROR: the known-answer check of the INSTRUMENT {base} could not run "
                f"{why}. The tool is unverified; the previous version is kept."), []
    notes, bad = [], []
    for r in results:
        notes.append(f"{base}:{r['def']} [{r['kind']}] {r['verdict']}: {r['facts']}")
        if r["verdict"] == "refused":
            bad.append(f"{r['def']}() {r['facts']}")
    if not bad:
        return None, notes
    return (f"ERROR: my change to the INSTRUMENT {base} gives wrong answers on inputs whose "
            f"answer is known: {'; '.join(bad)}. A measuring tool that returns these would "
            f"put false numbers into every experiment that calls it, so the write is "
            f"refused and the previous version is kept. Fix the computation and FORGE "
            f"again."), notes


def _run_child(file_path: str, targets, timeout: float, python: Optional[str]):
    """(results, '') or (None, why). The defs run in a fresh temp folder."""
    work = tempfile.mkdtemp(prefix="astra_known_answer_")
    try:
        try:
            proc = subprocess.run(
                [python or sys.executable, os.path.abspath(__file__), "--run",
                 os.path.abspath(file_path), json.dumps(targets)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, cwd=work)
        except subprocess.TimeoutExpired:
            return None, f"timeout after {int(timeout)} s"
    finally:
        shutil.rmtree(work, ignore_errors=True)
    line = next((ln for ln in reversed((proc.stdout or "").splitlines())
                 if ln.startswith(_MARK)), "")
    if not line:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip()[-400:]
        return None, f"(exit {proc.returncode}): {tail}"
    return json.loads(line[len(_MARK):]), ""


_REPORT_CACHE: Dict[Tuple[str, str, str], List[str]] = {}


def report(file_path: str, defs: List[str], timeout: float = 60.0,
           python: Optional[str] = None) -> List[str]:
    """Known-answer results for the named measuring defs of the tool as it is
    on disk now, one PREFLIGHT line per def. Run once per tool version (sha)."""
    import hashlib
    with open(file_path, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    targets = [(d, kind_of(d)) for d in defs]
    targets = [(d, k) for d, k in targets if k in ("dimension", "components")]
    if not targets:
        return []
    key = (os.path.abspath(file_path), sha, json.dumps(targets))
    if key in _REPORT_CACHE:
        return list(_REPORT_CACHE[key])
    base = os.path.basename(file_path)
    results, why = _run_child(file_path, targets, timeout, python)
    if results is None:
        lines = [f"PREFLIGHT instrument check {base} (sha {sha[:8]}): could not run its "
                 f"known-answer check {why}; treat numbers from {', '.join(d for d, _ in targets)} "
                 f"as unverified."]
    else:
        lines = []
        for r in results:
            verdict = {"passed": "OK", "refused": "WRONG", "skipped": "not checked"}.get(
                r["verdict"], r["verdict"])
            tail = ("" if r["verdict"] == "passed" else
                    " - numbers this run prints from it are not trustworthy"
                    if r["verdict"] == "refused" else "")
            lines.append(f"PREFLIGHT instrument check {base}:{r['def']} (sha {sha[:8]}): "
                         f"{r['facts']} -> {verdict}{tail}")
    _REPORT_CACHE[key] = lines
    return list(lines)


# ----------------------------------------------------------------- child side
def _inputs():
    import numpy as np
    line = np.column_stack([np.linspace(0.0, 1.0, 4000), np.linspace(0.0, 0.5, 4000)])
    rng = np.random.default_rng(0)
    verts = np.array([[0.0, 0.0], [1.0, 0.0], [0.5, np.sqrt(3.0) / 2.0]])
    p = np.array([0.25, 0.25])
    for _ in range(32):
        p = (p + verts[int(rng.integers(0, 3))]) / 2.0
    tri = np.empty((8000, 2))
    for i in range(8000):
        p = (p + verts[int(rng.integers(0, 3))]) / 2.0
        tri[i] = p
    g = np.arange(20) * 0.01
    grid = np.array([(x, y) for x in g for y in g])
    two = np.vstack([grid, grid + 100.0])
    return line, tri, grid, two


def _number(v):
    import numpy as np
    if isinstance(v, (tuple, list)) and v and not isinstance(v[0], (list, tuple, np.ndarray)):
        v = v[0]
    if isinstance(v, dict):
        return None
    try:
        return float(np.asarray(v, dtype=float).reshape(-1)[0]) if np.ndim(v) else float(v)
    except (TypeError, ValueError, IndexError):
        return None


def _count(v):
    if isinstance(v, dict):
        for k, x in v.items():
            if re.search(r"b_?0|betti_?0|n_?components|components", str(k), re.I):
                return _number(x)
        return None
    return _number(v)


def _call_points(fn, pts):
    """fn(points); a 2D input refused for its shape is retried embedded in 3D."""
    import numpy as np
    try:
        return fn(pts), pts.shape[1], None
    except TypeError as e:
        return None, 0, e
    except Exception as e2:  # noqa: BLE001 - reported as a fact, retried in 3D
        pts3 = np.column_stack([pts, np.zeros(len(pts))])
        try:
            return fn(pts3), 3, None
        except Exception as e3:  # noqa: BLE001
            return None, 0, RuntimeError(f"2D: {type(e2).__name__}: {e2}; 3D: {type(e3).__name__}: {e3}")


def _check_dimension(fn, data):
    import math
    line, tri, _g, _t = data
    out = {}
    for label, pts, lo, hi in (("straight line", line, 0.85, 1.15),
                               ("Sierpinski triangle (8000 pts)", tri, 1.4, 1.7)):
        r, amb, err = _call_points(fn, pts)
        if err is not None:
            if isinstance(err, TypeError) and "required positional" in str(err):
                return "skipped", f"needs more than a point cloud to run ({err})"
            return "refused", f"raised on a {label}: {type(err).__name__}: {err}"
        v = _number(r)
        if v is None or not math.isfinite(v):
            return "refused", f"returned {r!r} for a {label}, not a finite number"
        if v < 0 or v > amb + 1e-9:
            return "refused", (f"returned {v:.4f} for a {label}; a dimension of points in "
                               f"{amb}D space lies between 0 and {amb}")
        out[label] = (v, lo, hi)
    vals = [x[0] for x in out.values()]
    if abs(vals[0] - vals[1]) < 1e-6:
        return "refused", (f"returned the same value {vals[0]:.4f} for a straight line and a "
                           f"Sierpinski triangle, so it does not depend on its input")
    miss = [f"{k} gave {v:.4f}, known answer {lo}-{hi}" for k, (v, lo, hi) in out.items()
            if not lo <= v <= hi]
    if miss:
        return "refused", "; ".join(miss)
    return "passed", "; ".join(f"{k} gives {v:.4f}, expected {lo}-{hi}"
                               + (" (theory log3/log2 = 1.585)" if "Sierpinski" in k else "")
                               for k, (v, lo, hi) in out.items())


def _check_components(fn, data):
    _l, _tr, grid, two = data
    got = {}
    for label, pts, want in (("one 20x20 grid", grid, 1), ("two grids 100 apart", two, 2)):
        r, _amb, err = _call_points(fn, pts)
        if err is not None:
            if isinstance(err, TypeError) and "required positional" in str(err):
                return "skipped", f"needs more than a point cloud to run ({err})"
            return "refused", f"raised on {label}: {type(err).__name__}: {err}"
        v = _count(r)
        if v is None:
            return "skipped", f"returned {type(r).__name__}; no component count could be read from it"
        got[label] = (v, want)
    miss = [f"{k} gave {v:g}, known answer {w}" for k, (v, w) in got.items() if v != w]
    if miss:
        return "refused", "; ".join(miss)
    return "passed", "; ".join(f"{k} gives {v:g}, expected {w}" for k, (v, w) in got.items())


def _check_generator(fn):
    import inspect
    import math
    import numpy as np
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError) as e:
        return "skipped", f"signature unreadable ({e})"
    kwargs = {}
    for p in sig.parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) or p.default is not p.empty:
            continue
        if p.name.lower() in _ORDER_NAMES:
            kwargs[p.name] = 3
        elif p.name.lower() in _SIZE_NAMES:
            kwargs[p.name] = 500
        else:
            return "skipped", f"needs '{p.name}', which has no default"
    call = ", ".join(f"{k}={v}" for k, v in kwargs.items()) or "its defaults"
    try:
        r = fn(**kwargs)
    except Exception as e:  # noqa: BLE001 - the crash is the fact reported
        if type(e).__name__ in _CRASH_TYPES:
            return "refused", f"crashed when called with {call}: {type(e).__name__}: {e}"
        return "skipped", f"called with {call} it raised {type(e).__name__}: {e} (not judged)"
    if not isinstance(r, (np.ndarray, list, tuple)):
        return "skipped", f"returned {type(r).__name__}, not a point array"
    try:
        arr = np.asarray(r, dtype=float)
    except (TypeError, ValueError):
        return "skipped", f"returned a {type(r).__name__} that is not numeric points"
    if arr.ndim == 0:
        return "skipped", "returned a single number, not a point array"
    if arr.shape[0] == 0:
        return "refused", f"returned 0 points when called with {call} (shape {arr.shape})"
    if not all(math.isfinite(x) for x in arr.reshape(-1).tolist()):
        return "refused", f"returned non-finite coordinates when called with {call}"
    return "passed", f"called with {call} -> {arr.shape[0]} points, shape {arr.shape}"


def _child(path: str, targets) -> None:
    import contextlib
    import importlib.util
    import io
    real_stdout = sys.stdout
    results = []
    sink = io.StringIO()
    tool_dir = os.path.dirname(path)
    for p in (os.path.dirname(tool_dir), tool_dir):
        if p not in sys.path:
            sys.path.insert(0, p)
    with contextlib.redirect_stdout(sink):
        spec = importlib.util.spec_from_file_location("_known_answer_target", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        data = _inputs()
        for name, kind in targets:
            fn = getattr(mod, name, None)
            if not callable(fn):
                results.append({"def": name, "kind": kind, "verdict": "skipped",
                                "facts": "not callable after import"})
                continue
            if kind == "dimension":
                verdict, facts = _check_dimension(fn, data)
            elif kind == "components":
                verdict, facts = _check_components(fn, data)
            else:
                verdict, facts = _check_generator(fn)
            results.append({"def": name, "kind": kind, "verdict": verdict, "facts": facts})
    real_stdout.write(_MARK + json.dumps(results) + "\n")


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--run":
    _child(sys.argv[2], json.loads(sys.argv[3]))
