"""
test_si_target_gate.py -- pins the E-P3-17 SELF_IMPROVE snapshot-time target
gate (audit 2026-07-09).

Live evidence 2026-07-08 19:48-19:50 (cycles 4-5, ASTRA's first NATURAL
SELF_IMPROVE election): the verb handler took a pre-snapshot for
'astra_v4/continuity.py' -- a phantom path neither whitelisted on the current
tree nor present on disk -- so the follow-up patch had nowhere to land and the
orphaned snapshot stayed "in flight" across restarts (rerouting later PATCHes
through the SI path under a wrong description, and leaving a stale pre_commit
that --rollback would hard-reset the tree to).

These tests pin four behaviours:
  1. a non-whitelisted target is BLOCKED prescriptively, and NO snapshot is
     taken (the refusal lists the currently legal targets);
  2. a whitelisted target that does not exist on disk is refused, and NO
     snapshot is taken;
  3. a valid target proceeds to the pre-snapshot with --file <target>;
  4. replacing a stale in-flight snapshot is reported explicitly (auditable).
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
from unittest.mock import MagicMock

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402



DUMMY_CKPT = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    "print('[dummy-checkpoint]', ' '.join(sys.argv[1:]))\n"
    "sys.exit(0)\n"
)


def _make_exec(root):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    return t


class SelfImproveTargetGate(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        # Dummy checkpoint tool: echoes args, exits 0, writes nothing.
        with open(os.path.join(self.td, "tools", "self_checkpoint.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(DUMMY_CKPT)
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_unwhitelisted_target_blocked_and_no_snapshot(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: evil_module.py | expand scope")
        self.assertTrue(out.startswith("BLOCKED"), out)
        self.assertIn("no snapshot taken", out)
        # Refusal must teach: the legal targets are listed.
        self.assertIn("continuity.py", out)
        self.assertFalse(os.path.exists(self.snap))

    def test_whitelisted_but_missing_on_disk_refused(self):
        # 'continuity.py' is in the base whitelist but absent in this temp root
        # -- exactly the phantom-path shape that killed the live election.
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: continuity.py | fix loop")
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("does not exist", out)
        self.assertIn("no snapshot taken", out)
        self.assertFalse(os.path.exists(self.snap))

    def test_valid_target_reaches_pre_snapshot_with_file_arg(self):
        with open(os.path.join(self.td, "continuity.py"), "w", encoding="utf-8") as fh:
            fh.write("# live module\n")
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: continuity.py | fix loop")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("--file continuity.py", out)   # dummy tool echoes argv
        self.assertIn("SELF_IMPROVE: --post", out)

    def test_stale_inflight_snapshot_replacement_is_reported(self):
        with open(os.path.join(self.td, "continuity.py"), "w", encoding="utf-8") as fh:
            fh.write("# live module\n")
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump({
                "description": "Fix logic loop due to detected bug",
                "target_file": "astra_v4/continuity.py",
                "pre_score": 1.0,
                "pre_commit": "b1fa378559e2461feb1fd1a398ce5af8541fbcbf",
                "use_git": True,
                "timestamp": "2026-07-08T19:50:13",
            }, fh)
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: continuity.py | second attempt")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("replaced a previous in-flight session", out)
        self.assertIn("astra_v4/continuity.py", out)


if __name__ == "__main__":
    unittest.main()
