"""
tool_hygiene.py -- Run 88: stdlib-only static checks for self-authored tools.

Kept separate from artificer.py (which imports heavy deps like ddgs) so the
checks are importable and unit-testable on their own.
"""
from __future__ import annotations

import ast
import re

# Well-known library aliases. If a tool's body LOADS one of these but the file
# never imports/defines it, the module imports fine yet NameErrors the moment a
# function is CALLED -- a trap the import-time tool-gate cannot see.
TOOL_LIB_ALIASES = {
    "np": "numpy", "pd": "pandas", "plt": "matplotlib.pyplot",
    "nx": "networkx", "tf": "tensorflow", "torch": "torch", "sns": "seaborn",
}


def tool_ghost_lib_error(content, filename="this instrument"):
    """Live 2026-07-22 11:21-11:44: I wrote
    `def compute_fractal_time(points): return np.array(points)` with no
    `import numpy as np`. It imported clean, passed the tool-gate, then every
    experiment that called it died with NameError INSIDE the tool -- and I
    spent ~25 min patching the caller instead of the tool. Reject a tool whose
    body loads a known library alias the file never imports/defines, naming the
    exact fix. Returns an error string or None. Never raises."""
    try:
        tree = ast.parse(content or "")
    except SyntaxError:
        return None
    except Exception:  # noqa: BLE001
        return None
    import builtins as _bi
    defined = set(dir(_bi))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
    ghosts = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                and node.id in TOOL_LIB_ALIASES and node.id not in defined
                and node.id not in ghosts):
            ghosts.append(node.id)
    if not ghosts:
        return None
    fix = "; ".join((f"import {TOOL_LIB_ALIASES[g]} as {g}"
                     if TOOL_LIB_ALIASES[g] != g else f"import {g}")
                    for g in ghosts)
    shown = ", ".join(repr(g) for g in ghosts)
    return (f"ERROR: the INSTRUMENT {filename} uses {shown} but never imports it "
            f"in this file -- it will import fine yet crash with NameError the "
            f"moment a function is CALLED. Not written; the tool is unchanged. "
            f"Add at the TOP of the file: {fix}.")



def _name_of_call_func(node: ast.AST):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def tool_toplevel_side_effect_error(content, filename="this instrument"):
    """Live 2026-08-01: forged fractals.py ran sierpinski() at import time.

    Reject top-level Calls to local FunctionDefs unless under
    ``if __name__ == '__main__'``. Returns error string or None.
    """
    try:
        tree = ast.parse(content or "")
    except SyntaxError:
        return None
    except Exception:  # noqa: BLE001
        return None

    local_defs = {
        n.name for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if not local_defs:
        return None

    def is_name_main_guard(node: ast.AST) -> bool:
        if not isinstance(node, ast.If):
            return False
        test = node.test
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
            left, comps = test.left, test.comparators
            if len(comps) != 1:
                return False
            names = []
            for part in (left, comps[0]):
                if isinstance(part, ast.Name):
                    names.append(part.id)
                elif isinstance(part, ast.Constant) and isinstance(part.value, str):
                    names.append(part.value)
            return "__name__" in names and "__main__" in names
        return False

    offenders = []

    def scan_stmts(stmts):
        for stmt in stmts:
            if is_name_main_guard(stmt):
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(stmt, ast.If):
                scan_stmts(stmt.body)
                scan_stmts(stmt.orelse)
                continue
            if isinstance(stmt, (ast.For, ast.While, ast.With, ast.Try, ast.AsyncWith, ast.AsyncFor)):
                for sub in ast.walk(stmt):
                    if isinstance(sub, ast.Call):
                        nm = _name_of_call_func(sub.func)
                        if nm in local_defs and nm not in offenders:
                            offenders.append(nm)
                continue
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call):
                    nm = _name_of_call_func(sub.func)
                    if nm in local_defs and nm not in offenders:
                        offenders.append(nm)

    scan_stmts(tree.body)
    if not offenders:
        return None
    shown = ", ".join(repr(n) for n in offenders)
    return (
        f"ERROR: the INSTRUMENT {filename} calls local function(s) {shown} at "
        f"module import time. That runs on every import and will crash EXPERIMENT "
        f"before any print. Not written; the tool is unchanged. Move those calls "
        f"under `if __name__ == '__main__':` (self-test only)."
    )


_STUB_MARK = re.compile(
    r"#[^\n]*(?:placeholder|dummy output|replace with (?:the )?actual|"
    r"not (?:yet )?implemented|implement (?:the )?(?:actual|real))", re.I)
_ZERO_ARRAY = {"zeros", "empty", "array", "asarray", "ones"}


def _stub_shape(node, src_lines):
    """Why this def is a placeholder, or None. Read from its AST and its own
    comment lines only."""
    body = list(node.body)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(getattr(body[0], "value", None), ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    if not body:
        return "is only a docstring"

    def _nothing(st):
        if isinstance(st, ast.Pass):
            return True
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) \
                and st.value.value is Ellipsis:
            return True
        if isinstance(st, ast.Raise) and st.exc is not None:
            ex = st.exc.func if isinstance(st.exc, ast.Call) else st.exc
            return isinstance(ex, ast.Name) and ex.id == "NotImplementedError"
        return False
    if all(_nothing(st) for st in body):
        return "does nothing (pass / ... / raise NotImplementedError)"
    if len(body) == 1 and isinstance(body[0], ast.Return):
        v = body[0].value
        if v is None or (isinstance(v, ast.Constant) and v.value is None):
            return "only returns None"
        if isinstance(v, (ast.List, ast.Tuple, ast.Set)) and not v.elts:
            return "only returns an empty container"
        if isinstance(v, ast.Dict) and not v.keys:
            return "only returns an empty container"
        if isinstance(v, ast.Call):
            fn = v.func.attr if isinstance(v.func, ast.Attribute) else getattr(v.func, "id", "")
            if fn in _ZERO_ARRAY and v.args:
                a0 = v.args[0]
                first = a0.elts[0] if isinstance(a0, (ast.Tuple, ast.List)) and a0.elts else a0
                if isinstance(a0, (ast.List, ast.Tuple)) and not a0.elts:
                    return f"only returns an empty array ({fn} of [])"
                if isinstance(first, ast.Constant) and first.value == 0:
                    return f"only returns a zero-length array ({ast.unparse(v)})"
    seg = "\n".join(src_lines[node.lineno - 1:node.end_lineno])
    m = _STUB_MARK.search(seg)
    if m:
        return f"is marked unfinished by its own comment {m.group(0).strip()[:80]!r}"
    return None


def tool_stub_def_error(content, prev=None, filename="this instrument"):
    """ASTRA_TOOL_STUB_GUARD (default 1; 0 = no check). Live 2026-10-15
    00:37: a FORGE merged `generate_menger_sponge` whose body was
    `return np.zeros((0, 3))  # Temporary placeholder` into menger_sponge.py.
    Its selftest exited 0, so the gate accepted it, the six sponge_*.npy files
    were written with 0 points, and the forge counted as a real result.
    Only defs this write ADDS or CHANGES (against prev) are judged, so an old
    unfinished def never blocks an unrelated forge. Error string or None."""
    import os as _os
    if _os.environ.get("ASTRA_TOOL_STUB_GUARD", "1") == "0":
        return None
    try:
        tree = ast.parse(content or "")
    except SyntaxError:
        return None
    old = {}
    if prev:
        try:
            for n in ast.parse(prev).body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    old[n.name] = ast.dump(n, include_attributes=False)
        except SyntaxError:
            old = {}
    lines = (content or "").splitlines()
    bad = []
    for n in tree.body:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) or n.name.startswith("_"):
            continue
        if old.get(n.name) == ast.dump(n, include_attributes=False):
            continue
        why = _stub_shape(n, lines)
        if why:
            bad.append(f"{n.name}() at line {n.lineno} {why}")
    if not bad:
        return None
    return (f"ERROR: this write to the INSTRUMENT {filename} would install "
            f"unfinished code: {'; '.join(bad)}. Every experiment calling it would "
            f"get no real result. Not written; the tool is unchanged. Write the real "
            f"computation in that def and FORGE again.")


def tool_hygiene_errors(content, filename="this instrument"):
    """Run all instrument gates; return first error string or None."""
    # ASTRA_FORGE_MODULE_RUNS (her-choice-runs item 2b; 0 = as before): no guess about top-level calls. The real
    # selftest (artificer._guarded_tool_write runs the written file) decides, with the real error if it fails.
    if __import__("choice_runs").on("ASTRA_FORGE_MODULE_RUNS"):
        return tool_ghost_lib_error(content, filename)
    return (
        tool_ghost_lib_error(content, filename)
        or tool_toplevel_side_effect_error(content, filename)
    )
