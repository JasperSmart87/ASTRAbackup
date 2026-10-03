"""Find the _os bug's siblings: names used in one function, bound in another.

The sighting failure was a NameError on `_os` inside _land_being_seen,
because `_os` is imported inside look_at_room -- a different method of the
same class. It fired on every recognised face for days and was swallowed
by a debug handler.

That shape is statically detectable, so this looks for the rest of them.

Deliberately conservative -- a false alarm here costs more than a miss,
because a wrong "bug" sends someone editing working code. So a name is
only reported when it is loaded in a function and bound NOWHERE that could
reach it: not in that function, not in any enclosing function, not at
module level, not on the class body, not a builtin, and not declared
global/nonlocal. Star-imports disable the whole file, since anything could
come from them.
"""
import ast
import builtins
import os
import sys
from pathlib import Path

# This tree, derived -- not pinned to a path that dies on every move.
ROOT = Path(__file__).resolve().parent.parent
BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__",
                                 "__spec__", "__loader__", "__builtins__"}


def bound_names(node):
    """Every name this scope binds, without descending into nested scopes."""
    out = set()

    class V(ast.NodeVisitor):
        def visit_Name(self, n):
            if isinstance(n.ctx, (ast.Store, ast.Del)):
                out.add(n.id)
        def visit_arg(self, n):
            out.add(n.arg)
        def visit_Import(self, n):
            for a in n.names:
                out.add((a.asname or a.name).split(".")[0])
        def visit_ImportFrom(self, n):
            for a in n.names:
                out.add(a.asname or a.name)
        def visit_FunctionDef(self, n):
            out.add(n.name)                      # bind, do not descend
        def visit_AsyncFunctionDef(self, n):
            out.add(n.name)
        def visit_ClassDef(self, n):
            out.add(n.name)
        def visit_Lambda(self, n):
            pass
        def visit_ExceptHandler(self, n):
            if n.name:
                out.add(n.name)
            self.generic_visit(n)
        def visit_Global(self, n):
            out.update(n.names)
        def visit_Nonlocal(self, n):
            out.update(n.names)

    v = V()
    for child in ast.iter_child_nodes(node):
        v.visit(child)
    # arguments live on the node itself for functions
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        a = node.args
        for grp in (a.posonlyargs, a.args, a.kwonlyargs):
            for x in grp:
                out.add(x.arg)
        if a.vararg:
            out.add(a.vararg.arg)
        if a.kwarg:
            out.add(a.kwarg.arg)
    return out


def loaded_names(node, lazy_annotations=False):
    """Names read in this scope, not descending into nested function scopes.

    With `from __future__ import annotations` (PEP 563) every annotation is
    stored as a string and never evaluated, so a name that appears ONLY in
    an annotation cannot raise. Counting those produced five false alarms
    on this codebase -- Any, Optional, torch -- and a checker that cries
    wolf five times is a checker nobody runs.
    """
    out = []

    class V(ast.NodeVisitor):
        def visit_Name(self, n):
            if isinstance(n.ctx, ast.Load):
                out.append((n.id, n.lineno))
        def visit_FunctionDef(self, n):
            for d in n.decorator_list:
                self.visit(d)
        visit_AsyncFunctionDef = visit_FunctionDef
        def visit_AnnAssign(self, n):
            if not lazy_annotations and n.annotation is not None:
                self.visit(n.annotation)
            if n.value is not None:
                self.visit(n.value)
            self.visit(n.target)
        def visit_Lambda(self, n):
            pass
        def visit_ClassDef(self, n):
            for d in n.decorator_list:
                self.visit(d)

    v = V()
    for child in ast.iter_child_nodes(node):
        # a function's own signature annotations are not executed under PEP 563
        if lazy_annotations and isinstance(child, ast.arguments):
            continue
        if lazy_annotations and isinstance(node, (ast.FunctionDef,
                                                 ast.AsyncFunctionDef))                 and child is node.returns:
            continue
        v.visit(child)
    if lazy_annotations:
        return out
    return out


def check(path):
    src = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [("SYNTAX", e.lineno, str(e))]
    # a star-import means we cannot know what is defined; skip the file
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names):
            return []
    lazy = any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
               and any(a.name == "annotations" for a in n.names)
               for n in ast.walk(tree))
    module_scope = bound_names(tree) | BUILTINS
    hits = []

    def walk(node, enclosing, class_names):
        here = bound_names(node)
        visible = enclosing | here | class_names
        for name, line in loaded_names(node, lazy):
            if name not in visible:
                hits.append((name, line, None))
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # comprehension/lambda scopes are ignored; functions recurse
                walk(child, visible, set())
            elif isinstance(child, ast.ClassDef):
                cls = bound_names(child)
                for gk in ast.iter_child_nodes(child):
                    if isinstance(gk, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        # methods do NOT see class-body names, but do see module
                        walk(gk, visible, set())
                _ = cls
    walk(tree, module_scope, set())
    return hits


def main():
    os.chdir(ROOT)
    files = sorted(p for p in ROOT.glob("*.py"))
    total = 0
    for f in files:
        hits = check(f)
        real = [h for h in hits if h[0] != "SYNTAX"]
        if real:
            # group, and show the first occurrence of each name
            seen = {}
            for name, line, _ in real:
                seen.setdefault(name, line)
            print(f"\n{f.name}")
            for name, line in sorted(seen.items(), key=lambda kv: kv[1]):
                print(f"   line {line:>5}  {name}")
                total += 1
    print(f"\n  candidate undefined names: {total}")


main()
