"""ASTRA_EXP_AUTO_REPAIR (round 4, 29 Nov 2026): a mechanical slip in an EXPERIMENT body is repaired, not refused.

Seen in 7 days: 11 EXPERIMENTs were refused before running for `for`/`while` after `;` (4), a module or name used without its
import (math, np, body, pd, astra_tools: 5) and 2 syntax slips. The refusal for the first two was a round trip that cost a
whole cycle, and the executor already knew how to fix the `;` shape (_expand_semicolon_body) after the preflight had refused it.

Only repairs that cannot change what the code means are made:
  * a `;` straight before for/while/def/class/if/with/try becomes a newline (the same split the executor already does);
  * a name used as `name.attr` that is undefined gets its import when it is a known module (numpy as np, a stdlib module from a
    short list, an astra_tools module) AND the module really has every attribute used and is installed.
A repaired body is accepted only when the full static check then finds nothing; otherwise the original refusal stands, word for
word. The body gets a first comment line saying what was added, so the file shows it. Nothing else is touched.
"""
import importlib.util
import os
import re
import ast

_COMPOUND = re.compile(r";[ \t]*(?=(?:async\s+def|def|class|for|while|if|with|try)\b)")
_UNDEF = re.compile(r"^'(\w+)' is (?:undefined|not imported)")
_ALIAS = {'np': ('numpy', 'import numpy as np'), 'pd': ('pandas', 'import pandas as pd'),
          'plt': ('matplotlib.pyplot', 'import matplotlib.pyplot as plt')}
_STDLIB = frozenset({'math', 'cmath', 'random', 'json', 're', 'time', 'statistics', 'itertools', 'collections', 'datetime',
                     'functools', 'string', 'heapq', 'bisect', 'fractions', 'decimal', 'operator', 'os', 'sys', 'textwrap',
                     'copy', 'csv'})


def on():
    return os.environ.get('ASTRA_EXP_AUTO_REPAIR', '0').strip() == '1'


def _installed(mod):
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def not_installed(name):
    """Package a conventional alias stands for when it is NOT installed here, else ''."""
    pkg = _ALIAS.get(name)
    return pkg[0] if pkg and not _installed(pkg[0].split('.')[0]) else ''


def _attrs(body, name):
    return set(re.findall(r'(?<![\w.])' + re.escape(name) + r'\.(\w+)', body))


def _top_names(path):
    try:
        tree = ast.parse(open(path, 'rb').read().decode('utf-8', 'replace'))
    except (OSError, SyntaxError, ValueError):
        return set()
    out = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Assign):
            out.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out.update((a.asname or a.name).split('.')[0] for a in n.names)
    return out


def import_line(name, body):
    """The import line that gives `name` meaning, or '' when there is no safe one."""
    used = _attrs(body, name)
    if not used:
        return ''
    if name in _ALIAS:
        pkg, line = _ALIAS[name]
        return line if _installed(pkg.split('.')[0]) else ''
    if name in _STDLIB:
        try:
            mod = __import__(name)
        except Exception:  # noqa: BLE001
            return ''
        return f'import {name}' if all(hasattr(mod, a) for a in used) else ''
    try:
        spec = importlib.util.find_spec('astra_tools.' + name)
    except (ImportError, ValueError):
        spec = None
    if spec and spec.origin and used <= _top_names(spec.origin):
        return f'from astra_tools import {name}'
    return ''


def repair(body, collect):
    """(new_body, notes). notes == [] means nothing was changed (original refusal stands). `collect` is the static checker."""
    if not on() or not body or not str(body).strip():
        return body, []
    b = str(body)
    notes = []
    if _COMPOUND.search(b):
        b = _COMPOUND.sub('\n', b)
        notes.append('a loop/def/if began after `;`, so it now starts its own line')
    try:
        issues = collect(b)
    except Exception:  # noqa: BLE001
        return body, []
    lines = []
    for iss in issues:
        m = _UNDEF.match(str(iss))
        if not m:
            continue
        ln = import_line(m.group(1), b)
        if ln and ln not in lines:
            lines.append(ln)
    if lines:
        b = '\n'.join(lines) + '\n' + b
        notes.append('added ' + ', '.join('`' + x + '`' for x in lines) + ' (used without being imported)')
    if not notes:
        return body, []
    try:
        if collect(b):
            return body, []
    except Exception:  # noqa: BLE001
        return body, []
    return '# auto-repaired before running: ' + '; '.join(notes) + '\n' + b, notes