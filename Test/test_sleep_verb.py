"""
test_sleep_verb.py -- pins the SLEEP verb + sleep ledger (Jasper, 2026-07-09):
ASTRA's ability to restart herself with the memory of what just happened.

The contract:
  - SLEEP: <note> writes the note into the continuity channel (first thing she
    reads on waking), appends a "sleep" event to sleep_ledger.jsonl, and arms
    `_sleep_requested` (app.py exits 42; run_astra.bat wakes her again). The
    VERB never kills the process -- it is flag-based, so it is test-safe.
  - A reasonless SLEEP is refused prescriptively; nothing is written.
  - Sleeps are rate-limited (ASTRA_SLEEP_MIN_INTERVAL, default 600s).
  - A pending continuity note is APPENDED to, never clobbered.
  - A valid in-flight SELF_IMPROVE session is described in the waking note
    with the complete/rollback fork spelled out.
  - sleep_ledger.wake() classifies the previous end (first_boot /
    chosen_sleep / unclean) and an unclean end leaves a self-diagnosis note
    pointing at SELF_IMPROVE: --rollback.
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

import sleep_ledger  # noqa: E402
from dream_exec import ChainExecutorMixin  # noqa: E402




def _make_exec(root):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    return t


class SleepVerb(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.note = os.path.join(self.td, "continuity_note.txt")
        self.ledger = os.path.join(self.td, sleep_ledger.LEDGER_NAME)
        os.environ["ASTRA_CONTINUITY_NOTE_PATH"] = self.note
        os.environ.pop("ASTRA_SLEEP_MIN_INTERVAL", None)

    def tearDown(self):
        os.environ.pop("ASTRA_CONTINUITY_NOTE_PATH", None)
        os.environ.pop("ASTRA_SLEEP_MIN_INTERVAL", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def _ledger_events(self):
        return sleep_ledger.read_tail(self.td, 50)

    def test_reasonless_sleep_refused_and_nothing_written(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command("SLEEP:")
        self.assertTrue(out.startswith("ERROR"), out)
        # Her emitted copy was rewritten into the first person ("a note
        # to your waking self" -> "...to my waking self").  The invariant
        # is that the refusal names the missing thing -- a note addressed
        # to whoever wakes up -- so match the shape, not the pronoun.
        self.assertRegex(out, r"note to (?:my|your) waking self")
        self.assertFalse(os.path.exists(self.note))
        self.assertFalse(os.path.exists(self.ledger))
        self.assertFalse(getattr(t, "_sleep_requested", False))

    def test_sleep_writes_note_ledger_and_arms_flag(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command(
            "SLEEP: adopted the new arbiter weld; verify FORGE runs on waking")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("exit 42", out)
        self.assertTrue(t._sleep_requested)
        with open(self.note, encoding="utf-8") as fh:
            note = fh.read()
        self.assertIn("choosing sleep", note)
        self.assertIn("adopted the new arbiter weld", note)
        events = self._ledger_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "sleep")
        self.assertEqual(events[0]["initiated_by"], "self")
        self.assertIn("arbiter weld", events[0]["reason"])

    def test_sleep_rate_limited_with_prescriptive_refusal(self):
        sleep_ledger.append_event(self.td, "sleep", initiated_by="self",
                                  reason="just now")
        t = _make_exec(self.td)
        out = t._execute_architect_command("SLEEP: again immediately")
        self.assertTrue(out.startswith("BLOCKED"), out)
        self.assertIn("minimum interval", out)
        self.assertFalse(getattr(t, "_sleep_requested", False))
        self.assertFalse(os.path.exists(self.note))
        # Interval override unlocks it (used natively for drills/tests).
        os.environ["ASTRA_SLEEP_MIN_INTERVAL"] = "0"
        out2 = t._execute_architect_command("SLEEP: now permitted")
        self.assertTrue(out2.startswith("SUCCESS"), out2)

    def test_pending_note_is_appended_not_clobbered(self):
        with open(self.note, "w", encoding="utf-8") as fh:
            fh.write("Jasper left you this.\n")
        t = _make_exec(self.td)
        out = t._execute_architect_command("SLEEP: restarting to adopt changes")
        self.assertTrue(out.startswith("SUCCESS"), out)
        with open(self.note, encoding="utf-8") as fh:
            note = fh.read()
        self.assertIn("Jasper left you this.", note)
        self.assertIn("restarting to adopt changes", note)
        self.assertLess(note.index("Jasper left you this."),
                        note.index("restarting to adopt changes"))

    def test_inflight_self_improve_session_described_in_note(self):
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# live module\n")
        snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        with open(snap, "w", encoding="utf-8") as fh:
            json.dump({"description": "fix loop", "target_file": "continuity.py",
                       "pre_score": 1.0, "pre_commit": "abc",
                       "timestamp": __import__("datetime").datetime.now().isoformat(timespec="seconds")}, fh)
        t = _make_exec(self.td)
        out = t._execute_architect_command("SLEEP: patch applied, adopting now")
        self.assertTrue(out.startswith("SUCCESS"), out)
        with open(self.note, encoding="utf-8") as fh:
            note = fh.read()
        self.assertIn("SELF-IMPROVE SESSION IN FLIGHT", note)
        self.assertIn("continuity.py", note)
        self.assertIn("--rollback", note)
        events = self._ledger_events()
        self.assertEqual(events[-1].get("inflight_si"), "continuity.py")
        # The snapshot itself is untouched -- the session survives sleep.
        self.assertTrue(os.path.exists(snap))


class SleepLedgerWake(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.note = os.path.join(self.td, "continuity_note.txt")
        os.environ["ASTRA_CONTINUITY_NOTE_PATH"] = self.note

    def tearDown(self):
        os.environ.pop("ASTRA_CONTINUITY_NOTE_PATH", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def test_wake_classifies_previous_end(self):
        e1 = sleep_ledger.wake(self.td)
        self.assertEqual(e1["prev_end"], "first_boot")
        sleep_ledger.append_event(self.td, "sleep", initiated_by="self",
                                  reason="chosen")
        e2 = sleep_ledger.wake(self.td)
        self.assertEqual(e2["prev_end"], "chosen_sleep")
        # No sleep between two wakes = the session died unchosen.
        e3 = sleep_ledger.wake(self.td)
        self.assertEqual(e3["prev_end"], "unclean")

    def test_unclean_wake_leaves_rollback_note_without_clobbering(self):
        sleep_ledger.wake(self.td)              # first_boot; ledger now ends in wake
        os.environ["ASTRA_CONTINUITY_NOTE_PATH"] = self.note
        e = sleep_ledger.wake(self.td)          # unclean
        self.assertEqual(e["prev_end"], "unclean")
        with open(self.note, encoding="utf-8") as fh:
            note = fh.read()
        self.assertIn("--rollback", note)
        self.assertIn("without a chosen sleep", note)
        # A pending note is never overwritten by the crash diagnosis.
        with open(self.note, "w", encoding="utf-8") as fh:
            fh.write("precious pending note")
        e2 = sleep_ledger.wake(self.td)         # unclean again
        self.assertEqual(e2["prev_end"], "unclean")
        with open(self.note, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "precious pending note")


if __name__ == "__main__":
    unittest.main()


class ExecutorMarkdownDebris(unittest.TestCase):
    """Live 2026-07-09 13:52: '**RESEARCH: ...**' passed preflight (whose
    parser strips decoration) then died in the EXECUTOR's own parser as an
    unrecognized format. Both parsers must sanitize identically."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.note = os.path.join(self.td, "continuity_note.txt")
        os.environ["ASTRA_CONTINUITY_NOTE_PATH"] = self.note

    def tearDown(self):
        os.environ.pop("ASTRA_CONTINUITY_NOTE_PATH", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def test_bold_wrapped_command_executes(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command("**SLEEP: adopting changes now**")
        self.assertTrue(out.startswith("SUCCESS"), out)
        with open(self.note, encoding="utf-8") as fh:
            note = fh.read()
        self.assertIn("adopting changes now", note)
        self.assertNotIn("now**", note)  # trailing decoration stripped


class BareDebugTeaches(unittest.TestCase):
    """Live 2026-07-09 17:48: bare 'DEBUG' resolved the empty string against
    her code surface and returned a baffling "'' not found"."""

    def test_bare_debug_returns_usage_not_empty_lookup(self):
        import tempfile as _tf
        td = _tf.mkdtemp()
        t = _make_exec(td)
        out = t._execute_architect_command("DEBUG:")
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("DEBUG: <path>", out)
        self.assertNotIn("'' not found", out)
