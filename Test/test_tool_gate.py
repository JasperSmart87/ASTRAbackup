"""
test_tool_gate.py -- the instrument-tier gate (Run 52, 2026-07-18).

Jasper: "why is the framework lying to her? it should be helping." Her csm
organs are trust-gated; her workspace INSTRUMENTS (astra_tools/) had no gate
at all. A past self-patch poisoned betti_calculator's input handling so every
correct experiment failed with an error blaming HER input -- untracked, no
history, no rollback, and the harness relayed the lie with full authority.

Pinned here: astra_tools/*.py writes through the artificer must (a) ast-parse,
(b) pass the tool's own __main__ selftest when present -- a failing selftest
REJECTS the write and RESTORES the previous version; (c) leave a .py.prev for
provenance/rollback. Non-tool files and the kill-switch write as before.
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


import os
import shutil
import sys
import tempfile
import threading
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Sandbox hermeticity: artificer imports ddgs (web search) at module level;
# stub it when absent so the gate tests run anywhere (her venv has the real one).
try:
    import ddgs  # noqa: F401
except ImportError:
    import types
    sys.modules["ddgs"] = types.SimpleNamespace(DDGS=object)

import artificer as A  # noqa: E402




class _Fake:
    lock = threading.RLock()


def _bind():
    f = _Fake()
    f._guarded_tool_write = A.Artificer._guarded_tool_write.__get__(f)
    # 20261020-2000: the gate now also calls these two methods of the same class (known-answer check,
    # checked-boot mark); the fake bound only the first, so every accepted write died on AttributeError.
    f._known_answer_gate = A.Artificer._known_answer_gate.__get__(f)
    f._checked_mark_or_undo = A.Artificer._checked_mark_or_undo.__get__(f)
    return f


GOOD_TOOL = (
    "def double(x):\n"
    "    return 2 * x\n\n"
    "if __name__ == '__main__':\n"
    "    assert double(21) == 42\n"
    "    print('selftest ok')\n"
)

# The Run 52 scenario in miniature: a 'defensive' rewrite whose selftest
# now fails -- the poison that would lie to every future experiment.
POISONED_TOOL = (
    "def double(x):\n"
    "    return 0  # 'sanitized'\n\n"
    "if __name__ == '__main__':\n"
    "    assert double(21) == 42\n"
    "    print('selftest ok')\n"
)


class ToolGate(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.tools = os.path.join(self.td, "astra_tools")
        os.makedirs(self.tools)
        self.tool = os.path.join(self.tools, "mytool.py")
        with open(self.tool, "w", encoding="utf-8") as fh:
            fh.write(GOOD_TOOL)
        self.f = _bind()
        os.environ.pop("ASTRA_TOOL_GATE", None)
        # 20261020-2000: these tests pin the Run 52 instrument gate itself. Her live self-edit lifecycle switches
        # (checked boot: the kill switch is deliberately ignored, records go to the lifecycle store) leaked in
        # from the environment; they are pinned off here and restored in tearDown.
        self._lc_env = {k: os.environ.get(k) for k in ("ASTRA_SELF_EDIT_LIFECYCLE", "ASTRA_LIFECYCLE_CHECKED_BOOT",
                                                        "ASTRA_LIFECYCLE_PROTECT_BOOT")}
        for k in self._lc_env:
            os.environ[k] = "0"
        # ASTRA_LIFECYCLE_TEST_ISOLATE (Jasper 2026-10-19; default 0 = as before): the gate's
        # checked-boot records for these temp tools go to a store inside this test's own temp
        # dir, never her live data/self_edit_lifecycle/checked (48 bogus records came from here).
        self._lc_saved = os.environ.get("ASTRA_LIFECYCLE_DIR")
        self._lc_isolated = os.environ.get("ASTRA_LIFECYCLE_TEST_ISOLATE", "0").strip() == "1"
        if self._lc_isolated:
            os.environ["ASTRA_LIFECYCLE_DIR"] = os.path.join(self.td, "_lifecycle")

    def tearDown(self):
        os.environ.pop("ASTRA_TOOL_GATE", None)
        for k, v in self._lc_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self._lc_isolated:
            if self._lc_saved is None:
                os.environ.pop("ASTRA_LIFECYCLE_DIR", None)
            else:
                os.environ["ASTRA_LIFECYCLE_DIR"] = self._lc_saved
        shutil.rmtree(self.td, ignore_errors=True)

    def _read(self, p):
        with open(p, encoding="utf-8") as fh:
            return fh.read()

    def test_poisoning_write_rejected_and_restored(self):
        err = self.f._guarded_tool_write(self.tool, POISONED_TOOL)
        self.assertIsNotNone(err)
        self.assertIn("RESTORED", err)
        self.assertIn("def double", self._read(self.tool))
        self.assertIn("return 2 * x", self._read(self.tool))  # original back

    def test_healthy_write_accepted_with_prev(self):
        improved = GOOD_TOOL.replace("2 * x", "x + x")
        err = self.f._guarded_tool_write(self.tool, improved)
        self.assertIsNone(err)
        self.assertIn("x + x", self._read(self.tool))
        self.assertIn("2 * x", self._read(self.tool + ".prev"))  # provenance

    def test_syntax_break_rejected_before_write(self):
        err = self.f._guarded_tool_write(self.tool, "def double(x:\n    return")
        self.assertIsNotNone(err)
        self.assertIn("syntactically invalid", err)
        self.assertIn("2 * x", self._read(self.tool))            # untouched
        self.assertFalse(os.path.exists(self.tool + ".prev"))

    def test_no_selftest_block_accepted_after_parse(self):
        err = self.f._guarded_tool_write(self.tool, "def triple(x):\n    return 3 * x\n")
        self.assertIsNone(err)
        self.assertIn("triple", self._read(self.tool))

    def test_non_tool_file_ungated(self):
        other = os.path.join(self.td, "notes.py")
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        err = self.f._guarded_tool_write(other, POISONED_TOOL)
        self.assertIsNone(err)                                    # no gate
        self.assertFalse(os.path.exists(other + ".prev"))

    def test_kill_switch(self):
        os.environ["ASTRA_TOOL_GATE"] = "0"
        err = self.f._guarded_tool_write(self.tool, POISONED_TOOL)
        self.assertIsNone(err)
        self.assertIn("return 0", self._read(self.tool))          # written raw

    def test_new_instrument_failing_selftest_removed(self):
        # Run 63: a NEW tool (no prior version) whose __main__ selftest fails
        # must be REJECTED and the broken file must NOT be left on disk --
        # otherwise a later experiment could import the poison.
        new_tool = os.path.join(self.tools, "fresh_tool.py")
        self.assertFalse(os.path.exists(new_tool))
        err = self.f._guarded_tool_write(new_tool, POISONED_TOOL)
        self.assertIsNotNone(err)
        self.assertFalse(os.path.exists(new_tool), "broken new tool left on disk")

    def test_new_instrument_passing_selftest_written(self):
        new_tool = os.path.join(self.tools, "fresh_ok_tool.py")
        err = self.f._guarded_tool_write(new_tool, GOOD_TOOL)
        self.assertIsNone(err)
        self.assertTrue(os.path.exists(new_tool))

    def test_forge_tool_routes_through_gate(self):
        # source pin: FORGE creation must call the instrument gate.
        art_src = open(os.path.join(HERE, "artificer.py"), encoding="utf-8").read()
        i = art_src.index("def forge_tool(")
        body = art_src[i:i + 3500]
        self.assertIn("_guarded_tool_write(tool_path", body)


if __name__ == "__main__":
    unittest.main()
