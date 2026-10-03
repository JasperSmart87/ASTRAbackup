#!/usr/bin/env python3
"""
check_truncation.py — guard against SILENT file truncation and NUL corruption.

The editor (and the agent's own workspace writes) intermittently truncate files
on write (see CLAUDE.md). Two dangerous variants:

  - A truncation that STILL COMPILES: a function left ending on a bare name, or
    a file cut at a clean block boundary. py_compile passes; the loss is silent.
  - A NON-ATOMIC write interrupted mid-stream, leaving the file partial and (on
    some Windows/driver combos) back-filled with NUL bytes. Python can't even
    parse such a file ("source code string cannot contain null bytes") — that is
    what wedged the Aurora project loop until the file was de-NUL'd.

Scans .py files in the project root AND the agent's runtime dirs
(astra_workspace/, astra_tools/), since those are .gitignored — the pre-commit
hook never covered them, yet that is exactly where the agent's writes land.

Flags:
  1. NUL-BYTES - file contains a null byte. Almost always a partial write.
  2. SYNTAX    - file does not parse.
  3. DANGLING  - last real line ends in a continuation/opening token.
  4. BARE-NAME - a function whose final statement is a lone name (truncated body).

Exit 0 = clean, 1 = suspicious. Invoked by .githooks/pre-commit.
"""
from __future__ import annotations
import ast
import os
import sys

CONT = (",", "(", "[", "{", "\\", "+", "-", "=", ">>", "|", ":")
EXTRA_DIRS = ("astra_workspace", "astra_tools")
SKIP_DIRS = {".venv", "venv", "env", "__pycache__", ".git"}


def iter_py_files():
    """Yield project .py files: top-level (non #-backup) plus EXTRA_DIRS recursively."""
    for name in sorted(os.listdir(".")):
        if name.endswith(".py") and not name.startswith("#") and os.path.isfile(name):
            yield name
    for base in EXTRA_DIRS:
        if not os.path.isdir(base):
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in sorted(files):
                if fn.endswith(".py") and not fn.startswith("#"):
                    yield os.path.join(root, fn)


def last_code_line(src: str) -> str:
    for line in reversed(src.splitlines()):
        s = line.strip()
        if s and not s.startswith("#"):
            return line.rstrip()
    return ""


def bare_name_endings(tree):
    """Functions whose last statement (descending trailing blocks) is a bare Name."""
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stmt = node.body[-1] if node.body else None
            while isinstance(stmt, (ast.For, ast.While, ast.If, ast.With, ast.Try)):
                body = getattr(stmt, "body", [])
                stmt = body[-1] if body else None
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Name):
                hits.append(f"{node.name}() ends on bare name '{stmt.value.id}'")
    return hits


def main() -> int:
    bad = 0
    n = 0
    for f in iter_py_files():
        n += 1
        raw = open(f, "rb").read()
        # 1) NUL bytes — check before decode; ast.parse raises ValueError on NULs.
        if b"\x00" in raw:
            print(f"  x NUL-BYTES  {f}: {raw.count(chr(0).encode())} null byte(s) "
                  f"-- partial/interrupted write")
            bad += 1
            continue
        src = raw.decode("utf-8", errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            print(f"  x SYNTAX     {f}: {e.msg} (line {e.lineno})")
            bad += 1
            continue
        last = last_code_line(src)
        if last.endswith(CONT):
            print(f"  x DANGLING   {f}: last code line looks cut off:")
            print(f"                {last!r}")
            bad += 1
        for h in bare_name_endings(tree):
            print(f"  x BARE-NAME  {f}: {h}")
            bad += 1
    if bad:
        print(f"\n[check_truncation] {bad} suspicious finding(s) across {n} files "
              f"-- likely a truncated/corrupted write.")
        return 1
    print(f"[check_truncation] clean ({n} files scanned)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
