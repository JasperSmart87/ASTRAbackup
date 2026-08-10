"""
tool_hygiene.py -- Run 88: stdlib-only static checks for self-authored tools.

Kept separate from artificer.py (which imports heavy deps like ddgs) so the
checks are importable and unit-testable on their own.
"""
from __future__ import annotations

import ast

# Well-known library aliases. If a tool's body LOADS one of these but the file
# never imports/defines it, the module imports fine yet NameErrors the moment a
# function is CALLED -- a trap the import-time tool-gate cannot see.
TOOL_LIB_ALIASES = {
    "np": "numpy", "pd": "pandas", "plt": "matplotlib.pyplot",
    "nx": "networkx", "tf": "tensorflow", "torch": "torch", "sns": "seaborn",
}


def tool_ghost_lib_error(content, filename="this instrument"):
    """Live 2026-07-22 11:21-11:44: she wrote
    `def compute_fractal_time(points): return np.array(points)` with no
    `import numpy as np`. It imported clean, passed the tool-gate, then every
    experiment that called it died with NameError INSIDE the tool -- and she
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


def tool_hygiene_errors(content, filename="this instrument"):
    """Run all instrument gates; return first error string or None."""
    return (
        tool_ghost_lib_error(content, filename)
        or tool_toplevel_side_effect_error(content, filename)
    )
