"""
test_import_hygiene.py — E13 fork-quarantine invariant (audit 2026-07-08, Run 3/4).

Live evidence (E-P3-10): the drifted fork astra_v4/honesty.py — an OLDER copy
missing the circular-check branches — shadowed root honesty.py purely by pytest
collection order, because one test file inserted astra_v4/ at sys.path[0]. That
proved the stale sibling copies inside astra_v4/ (and anything under Backup/)
change RUNTIME behaviour, not just search noise: the self-mod path could resolve
a fork too. The injection site was fixed; this file makes the whole failure
class loud and permanent:

  1. STATIC: no root/tools/astra_v4 python file may put astra_v4/ or Backup/
     on sys.path (comments stripped before matching, so docs may discuss it).
  2. RUNTIME: at test time, sys.path must not contain those directories.
  3. RESOLUTION: bare imports of every dual-copy module name must resolve to
     the csm ROOT file (find_spec only — nothing heavy is executed).

If you deliberately need a fork module, import it package-qualified
(`from astra_v4 import x`) — never by polluting sys.path.
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import unittest


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Module names that exist BOTH at root and inside astra_v4/ (the shadowable set).
# 'app'/'activate'/'arbiter' are dual too but are imported package-qualified by
# design; bare imports of them must still bind root.
DUAL_COPY_MODULES = [
    "honesty", "sanitizer", "deliberator", "families",
    "foresight", "v4_state", "arbiter", "activate",
]

QUARANTINED_BASENAMES = {"astra_v4", "Backup"}

_POLLUTION_RE = re.compile(r"sys\.path.*?(astra_v4|Backup)|(astra_v4|Backup).*?sys\.path")


def _code_lines(path):
    """Yield (lineno, line) with comments stripped (naive '#' split is fine:
    a real sys.path.insert can't live inside a comment)."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, 1):
            yield i, line.split("#", 1)[0]


class StaticNoPathPollution(unittest.TestCase):
    def test_no_file_puts_quarantined_dirs_on_sys_path(self):
        roots = [HERE, os.path.join(HERE, "tools"), os.path.join(HERE, "astra_v4")]
        offenders = []
        for d in roots:
            if not os.path.isdir(d):
                continue
            for name in sorted(os.listdir(d)):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(d, name)
                if os.path.abspath(path) == os.path.abspath(__file__):
                    continue  # this file names the dirs in its own assertions
                for lineno, code in _code_lines(path):
                    if _POLLUTION_RE.search(code):
                        offenders.append(f"{os.path.relpath(path, HERE)}:{lineno}: {code.strip()}")
        self.assertEqual(
            offenders, [],
            "sys.path pollution with quarantined dirs (E13). Import forks "
            "package-qualified instead:\n" + "\n".join(offenders))


class RuntimePathClean(unittest.TestCase):
    def test_sys_path_has_no_quarantined_dirs(self):
        bad = [p for p in sys.path
               if os.path.basename(os.path.normpath(p)) in QUARANTINED_BASENAMES]
        self.assertEqual(
            bad, [],
            f"quarantined dirs found on sys.path at test time (E13): {bad} — "
            "some earlier-collected module re-introduced the injection.")


class BareImportsBindRoot(unittest.TestCase):
    def test_dual_copy_modules_resolve_to_root(self):
        wrong = []
        for mod in DUAL_COPY_MODULES:
            root_file = os.path.join(HERE, mod + ".py")
            if not os.path.exists(root_file):
                continue  # copy set may shrink; static+runtime checks still hold
            spec = importlib.util.find_spec(mod)  # resolves, does NOT execute
            origin = getattr(spec, "origin", None) if spec else None
            if origin is None or not os.path.samefile(origin, root_file):
                wrong.append(f"{mod} -> {origin}")
        self.assertEqual(
            wrong, [],
            "bare import would bind a NON-ROOT copy (fork shadowing, E13): "
            + "; ".join(wrong))


if __name__ == "__main__":
    unittest.main()
