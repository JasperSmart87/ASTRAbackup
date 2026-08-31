"""Find names that exist only if nothing went wrong.

The shape: a name is bound INSIDE a try body, the except swallows the error
and carries on, and the name is read AFTER the try. On the happy path it works
for ever. On the day the call inside the try raises, the read is a NameError --
which the next handler out swallows too, so the failure arrives as a silently
missing section rather than as a crash.

Found live 2026-08-16 in dream.py._history_digest: `_cols` was pre-initialised
against exactly this and `_ev`, four lines below it, was not. One transient
body_log read error cost her the ENTIRE body-log digest -- 1854 characters of
her own measured past plus the NOT-CHANNELS guidance -- gone from the prompt
she answers her own questions from, with nothing in the log but a debug line.

This is the sibling of tools/undefined_names.py: that one finds names that
never exist, this one finds names that exist only when the weather is good.

NOT REPORTED (these are correct, not bugs):
  * every handler ends in return/raise/continue/break, so reaching the code
    after the try proves the body finished
  * the name is already bound before the try
  * every handler binds the name too

Run:  python tools/unbound_after_try.py [files...]
"""
from __future__ import annotations

import ast
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules",
             "astra_workspace", "astra_memories", "runs", "Test", "probes"}


def _assigned(nodes) -> set:
    """Names bound by these statements, at any depth."""
    out = set()
    for n in nodes:
        for x in ast.walk(n):
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                out.add(x.id)
            elif isinstance(x, (ast.Import, ast.ImportFrom)):
                for a in x.names:
                    out.add((a.asname or a.name).split(".")[0])
            elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef)):
                out.add(x.name)
            elif isinstance(x, ast.ExceptHandler) and x.name:
                out.add(x.name)
    return out


def _loaded(nodes) -> dict:
    """Names read by these statements -> the first line that reads one."""
    out = {}
    for n in nodes:
        for x in ast.walk(n):
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                out.setdefault(x.id, x.lineno)
    return out


def _never_rebound(stmts, name: str) -> bool:
    """Is `name` never assigned again, anywhere, after the try?

    THE PRECISION RULE, and the reason this tool is worth running.

    Without it the raw shape "bound in a try, read later" produced fifty
    findings on this repo and a hand-checked sample was three-for-three
    FALSE -- loop targets rebound each iteration, a name assigned one line
    above its own use inside a later handler, a value computed two lines
    before it is read. A checker that cries wolf fifty times is worse than no
    checker: it launders noise as authority, and it is the same
    dead-instrument failure it was written to find.

    So the claim is narrowed to the one thing that is genuinely dangerous and
    genuinely decidable without full reaching-definitions analysis:

        the name is bound ONLY inside the try body,
        it is NEVER assigned again anywhere afterwards,
        and it IS read afterwards.

    That is exactly the shape of `_ev` in dream.py._history_digest. Anything
    reassigned later can look after itself.
    """
    return name not in _assigned(stmts)


def _terminates(handler: ast.ExceptHandler) -> bool:
    """Does this handler always leave, so the code after the try is
    reachable only when the body succeeded?"""
    for stmt in reversed(handler.body):
        if isinstance(stmt, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(stmt, ast.Pass):
            continue
        return False
    return False


def _scan_block(stmts, safe: set, out: list, fname: str, func: str) -> set:
    """Walk one block in order, carrying the set of already-bound names."""
    for i, stmt in enumerate(stmts):
        if isinstance(stmt, ast.Try):
            body_binds = _assigned(stmt.body) | _assigned(stmt.orelse)
            # A try whose every handler leaves cannot strand a name of its
            # own -- but it can still CONTAIN one, and the descent below is
            # therefore unconditional.
            #
            # It was not, at first. This function `continue`d here, and
            # _history_digest -- the very bug this tool was written for --
            # sits inside a try whose handler ends `return ""`. So the tool
            # skipped the whole function and reported a clean zero on a file
            # I had already proved was broken. Caught only by testing it
            # against the known case, which is the entire reason to have one.
            # What is known-bound going INTO this try, kept separate from
            # what is known-bound after it. Conflating the two was the second
            # bug in this file: `safe |= body_binds` marks every name the try
            # binds AT ANY DEPTH as safe, and the descent then inherited it --
            # so a name bound inside a NESTED try was pre-declared safe before
            # that nested try was ever examined. `_ev` in _history_digest is
            # exactly that: nested one level down, inside an outer try whose
            # handler returns. The tool reported clean on the file it was
            # written to indict, twice, for two different reasons.
            safe_in = set(safe)
            # A try with NO except handler swallows nothing: the exception
            # propagates and everything after it is unreachable on failure.
            # try/finally is a cleanup idiom, not a suppression one, and
            # reporting it confuses the two -- astra_v4/foresight.py:155 is
            # exactly this and was flagged twice.
            if (not stmt.handlers) or all(_terminates(h) for h in stmt.handlers):
                safe = safe | body_binds | _assigned(stmt.finalbody)
            else:
                # bound by EVERY handler is still safe
                per = [_assigned(h.body) for h in stmt.handlers]
                in_all = set.intersection(*per) if per else set()
                risky = body_binds - safe_in - in_all - _assigned(stmt.finalbody)
                later = _loaded(stmts[i + 1:])
                rest = stmts[i + 1:]
                for name in sorted(risky & set(later)):
                    if name.startswith("__"):
                        continue
                    if not _never_rebound(rest, name):
                        continue
                    out.append({
                        "file": fname, "func": func,
                        "name": name, "bound": stmt.lineno,
                        "read": later[name],
                    })
                safe = safe | in_all | _assigned(stmt.finalbody)
            # ALWAYS descend, and with what was bound BEFORE this try -- never
            # with what it is about to bind.
            _scan_block(stmt.body, set(safe_in), out, fname, func)
            _scan_block(stmt.orelse, set(safe_in) | body_binds, out, fname, func)
            for h in stmt.handlers:
                _scan_block(h.body, set(safe_in), out, fname, func)
            _scan_block(stmt.finalbody, set(safe_in), out, fname, func)
        else:
            # A nested def or class is its OWN scope with its own parameters,
            # and scan_file already visits it independently. Descending into
            # it from here scanned it carrying the OUTER function's bindings,
            # so every parameter of the inner function looked unbound --
            # `actual` in activate.py._wrap_efficacy is a parameter of the
            # nested v4_resolve, reported as stranded twice over.
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                safe.add(stmt.name)
                continue
            # A statement's OWN targets are bound before its body runs: the
            # loop variable, and `with ... as x`. Without this, `e` in
            # `for e in entries:` looked unbound inside the loop the moment
            # the body reassigned it inside a try.
            own = set()
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                own = {x.id for x in ast.walk(stmt.target)
                       if isinstance(x, ast.Name)}
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for _it in stmt.items:
                    if _it.optional_vars is not None:
                        own |= {x.id for x in ast.walk(_it.optional_vars)
                                if isinstance(x, ast.Name)}
            for sub in ("body", "orelse", "finalbody"):
                inner = getattr(stmt, sub, None)
                if isinstance(inner, list) and inner:
                    _scan_block(inner, set(safe) | own, out, fname, func)
            safe |= _assigned([stmt])
    return safe


UNREADABLE: list = []


def scan_file(path: str) -> list:
    """Scan one file. A file that cannot be read is RECORDED, never skipped.

    utf-8-sig, not utf-8: four files in this repo carry a byte-order mark --
    dream.py among them, the largest in the codebase at 7500 lines -- and
    ast.parse rejects a leading U+FEFF outright. The first version of this
    read them as plain utf-8 and swallowed the SyntaxError into `return []`,
    so the one file most worth checking reported perfectly clean while never
    having been parsed at all.

    A tool for finding silent failures that fails silently is the joke this
    whole repository keeps telling. Unreadable files are counted and printed.
    """
    try:
        src = io.open(path, encoding="utf-8-sig", errors="replace").read()
    except OSError as _e:
        UNREADABLE.append((path, f"unreadable: {_e}"))
        return []
    try:
        tree = ast.parse(src)
    except SyntaxError as _e:
        UNREADABLE.append((path, f"could not parse: {_e}"))
        return []
    out = []
    rel = os.path.relpath(path, ROOT)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = {a.arg for a in node.args.args + node.args.kwonlyargs}
            if node.args.vararg:
                args.add(node.args.vararg.arg)
            if node.args.kwarg:
                args.add(node.args.kwarg.arg)
            _scan_block(node.body, set(args), out, rel, node.name)
    return out


def main() -> int:
    targets = sys.argv[1:]
    files = []
    if targets:
        files = [t if os.path.isabs(t) else os.path.join(ROOT, t)
                 for t in targets]
    else:
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                           and not d.startswith(".")]
            for f in filenames:
                if f.endswith(".py"):
                    files.append(os.path.join(dirpath, f))
    hits = []
    for f in files:
        hits += scan_file(f)
    if UNREADABLE:
        print(f"  {len(UNREADABLE)} file(s) COULD NOT BE CHECKED -- a clean "
              f"result below does not cover them:")
        for path, why in UNREADABLE:
            print(f"    {os.path.relpath(path, ROOT)}: {why}")
        print()
    seen = set()
    uniq = []
    for h in hits:
        k = (h["file"], h["func"], h["name"], h["read"])
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    uniq.sort(key=lambda h: (h["file"], h["read"]))
    for h in uniq:
        print(f"  {h['file']}:{h['read']}  {h['name']!r} in {h['func']}() "
              f"-- bound only inside the try at line {h['bound']}")
    print(f"\n  names that exist only if nothing went wrong: {len(uniq)}"
          f"   (checked {len(files) - len(UNREADABLE)} of {len(files)} files)")
    return 1 if (uniq or UNREADABLE) else 0


if __name__ == "__main__":
    raise SystemExit(main())
