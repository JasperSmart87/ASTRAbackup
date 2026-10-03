"""
test_patch_rewrite.py -- the full-file REWRITE affordance (2026-07-14).

A small model cannot reliably reproduce a file's exact old bytes for a surgical PATCH;
"PATCH old_text is NOT in the file" was the single largest failure class in her repair
loops. Fix: `PATCH: file | ALL | <entire new file>` replaces the whole file, no byte
matching. Guarded so a big working tool can't be clobbered by a stub. Both the
pre-execution precheck (astra_v4.deliberator) and the artificer honour the sentinel.
"""
from __future__ import annotations

import os
import sys
import tempfile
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


def _artificer():
    from artificer import Artificer

    class _LLM:
        def query(self, *a, **k): return ""

    class _Vessel:
        def add_memory(self, *a, **k): return "id"

    class _State:
        pass

    class _Eyes:
        def capture(self, *a, **k): return ""
        def see(self, *a, **k): return ""

    return Artificer(_LLM(), _Vessel(), _State(), eyes=_Eyes())


def _run_patch(contents: str, search: str, replacement: str) -> str:
    art = _artificer()
    os.makedirs(art.workspace, exist_ok=True)
    fpath = os.path.join(art.workspace, "exp.py")
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(contents)
    try:
        msg = art.patch_document("exp.py", search, replacement)
        with open(fpath, "r", encoding="utf-8") as f:
            after = f.read()
        return msg, after
    finally:
        try:
            os.remove(fpath)
        except OSError:
            pass


class RewriteSentinel(unittest.TestCase):
    def test_all_rewrites_a_small_file_wholesale(self):
        new = "import numpy as np\nprint(np.arange(3).sum())\n"
        for sentinel in ("ALL", "all", "*", "FULL", "entire file"):
            msg, after = _run_patch("x = 1  # broken stub\n", sentinel, new)
            self.assertIn("SUCCESS", msg, f"{sentinel!r}: {msg}")
            self.assertEqual(after.strip(), new.strip(), sentinel)
            self.assertNotIn("broken stub", after, sentinel)

    def test_rewrite_refuses_to_shrink_a_substantive_tool(self):
        big = "import numpy as np\n\n" + "".join(
            f"def helper_{i}(x):\n    a = x + {i}\n    b = a * 2\n    return b\n\n"
            for i in range(8)
        )
        msg, after = _run_patch(big, "ALL", "def f(): return 0\n")
        self.assertIn("BLOCKED", msg)
        self.assertEqual(after, big, "a blocked rewrite must not touch the file")

    def test_empty_rewrite_is_rejected_not_a_wipe(self):
        msg, after = _run_patch("x = 1\n", "ALL", "   ")
        self.assertIn("ERROR", msg)
        self.assertEqual(after, "x = 1\n")

    def test_small_file_patch_miss_teaches_the_rewrite_path(self):
        msg, _ = _run_patch("x = 1\ny = 2\n", "z = 3", "z = 4")
        self.assertIn("ALL", msg)
        self.assertIn("PATCH: exp.py | ALL", msg)
        # The example must be CONCRETE code, not a <placeholder> she'll echo verbatim
        # (which the placeholder-guard then aborts). Regression for 2026-07-14 16:18.
        self.assertNotIn("<the entire", msg)
        self.assertIn("import numpy", msg)


class PrecheckHonoursSentinel(unittest.TestCase):
    def _precheck(self, contents, command):
        from astra_v4.deliberator import precheck_patch
        ws = tempfile.mkdtemp()
        with open(os.path.join(ws, "exp.py"), "w", encoding="utf-8") as f:
            f.write(contents)
        return precheck_patch(ws, command)

    def test_all_sentinel_passes_precheck(self):
        out = self._precheck("x = 1\n",
                             "PATCH: exp.py | ALL | import numpy as np\nprint(1)")
        self.assertIsNone(out, "the ALL sentinel must reach the artificer, not be aborted")

    def test_real_mismatch_still_teaches_and_offers_rewrite(self):
        out = self._precheck("x = 1\ny = 2\n", "PATCH: exp.py | z = 3 | z = 4")
        self.assertIsNotNone(out)
        self.assertIn("ENTIRE actual content", out)   # existing teaching preserved
        self.assertIn("| ALL |", out)                 # + the new rewrite escape


if __name__ == "__main__":
    unittest.main()
