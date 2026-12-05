"""
test_state_resilience.py -- pins Run 45: interrupted-write corruption of
state files must be survivable.

Live 2026-07-12: project.json was found half valid JSON, half NUL bytes
(15482 valid + 14696 NULs) after an unclean kill. Two failures compounded:
_atomic_write_json did not fsync before os.replace (so the replace could
promote a temp whose pages never hit disk), and load_project answered ANY
decode error by silently WIPING the project ("returning empty project") --
step 72 and 34 history entries would have vanished at the next boot.

Pinned here: (1) the writer fsyncs; (2) a valid-prefix-plus-garbage file is
SALVAGED for observation without replacing original bytes; (3) an unavailable
existing book refuses mutation instead of manufacturing an empty project.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import state as state_mod  # noqa: E402




class WriterFsyncs(unittest.TestCase):
    def test_atomic_write_json_fsyncs_before_replace(self):
        src = open(os.path.join(HERE, "state.py"), encoding="utf-8").read()
        body_start = src.index("def _atomic_write_json")
        # 2026-08-10: the raw os.replace became _durable_replace (atomic_io's
        # WinError-5 retry). The invariant is unchanged and still pinned:
        # fsync must complete before the temp is promoted.
        body = src[body_start:src.index("_durable_replace(tmp", body_start)]
        self.assertIn("os.fsync(", body,
                      "fsync must happen before the temp is promoted")

    def test_atomic_write_roundtrip(self):
        td = tempfile.mkdtemp()
        try:
            p = os.path.join(td, "x.json")
            state_mod._atomic_write_json(p, {"a": 1})
            self.assertEqual(json.load(open(p)), {"a": 1})
            self.assertEqual([f for f in os.listdir(td) if f != "x.json"], [])
        finally:
            shutil.rmtree(td, ignore_errors=True)


class ProjectSalvage(unittest.TestCase):
    def _mgr(self, td):
        cfg = SimpleNamespace(
            persona=SimpleNamespace(traits_path=os.path.join(td, "traits.json")),
            project=SimpleNamespace(project_path=os.path.join(td, "project.json")),
        )
        return state_mod.StateManager(cfg)

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.proj = {"title": "T", "step": 72,
                     "history": ["Step 71 [PATCH]: x -> y"], "active": True}
        self.path = os.path.join(self.td, "project.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_nul_tail_is_salvaged_not_wiped(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(json.dumps(self.proj, indent=4) + "\x00" * 500)
        got = self._mgr(self.td).load_project()
        self.assertEqual(got["step"], 72)
        self.assertEqual(len(got["history"]), 1)
        # Recovery observes the prefix; the damaged original remains intact.
        with open(self.path, "r", encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("\x00" * 500))
        with self.assertRaises(state_mod.StateStoreUnavailable):
            self._mgr(self.td).save_project(step=73)

    def test_trailing_garbage_is_salvaged(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(json.dumps(self.proj) + '{"half": ')
        got = self._mgr(self.td).load_project()
        self.assertEqual(got["step"], 72)

    def test_unrecoverable_is_unavailable_not_an_empty_project(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\x00\x00 not json at all")
        with self.assertRaises(state_mod.StateStoreUnavailable):
            self._mgr(self.td).load_project()
        with open(self.path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "\x00\x00 not json at all")

    def test_clean_file_loads_normally(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.proj, f)
        self.assertEqual(self._mgr(self.td).load_project()["step"], 72)


if __name__ == "__main__":
    unittest.main()
