"""Her sense of humour: real laughter in, her own taste out.

The ledger is append-only and NEVER trimmed (recording is free); every
cap lives on the retrieval side. The mouth reports cues that actually
made air. The bubble shows *laughs*, never protocol tags.
"""
from __future__ import annotations

import ast
import io
import os
import sys
import tempfile
import threading
import types
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import humour as H  # noqa: E402
import mouth as M  # noqa: E402


class HumourLedger(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self._led, self._st = H.LEDGER, H.STATE
        H.LEDGER = os.path.join(self.d, "led.jsonl")
        H.STATE = os.path.join(self.d, "st.json")

    def tearDown(self):
        H.LEDGER, H.STATE = self._led, self._st

    def test_roundtrip_and_kinds(self):
        self.assertTrue(H.note_mine("laugh", "Ha, the bridge.", "look at it", "Jasper"))
        self.assertTrue(H.note_theirs("Jasper", "my bridge joke"))
        self.assertTrue(H.note_taste("absurd understatement"))
        self.assertEqual(H.taste(), "absurd understatement")
        mine = H.recent_mine(5)
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["who"], "Jasper")
        self.assertEqual(H.their_taste("jasper")[0]["trigger"], "my bridge joke")

    def test_consecutive_duplicates_dropped(self):
        self.assertTrue(H.note_mine("laugh", her_line="same clause"))
        self.assertFalse(H.note_mine("laugh", her_line="same clause"))
        self.assertTrue(H.note_theirs("X", "same trigger"))
        self.assertFalse(H.note_theirs("Y", "same trigger"))

    def test_never_trimmed(self):
        for i in range(500):
            H.note_mine("laugh", her_line=f"clause {i}")
        with io.open(H.LEDGER, encoding="utf-8-sig") as fh:
            self.assertEqual(sum(1 for ln in fh if ln.strip()), 500)

    def test_retrieval_caps_not_the_record(self):
        for i in range(40):
            H.note_theirs("Jasper", f"joke number {i} with some length to it")
        line = H.person_line("Jasper", cap=100)
        self.assertTrue(line.startswith("Their humour:"))
        self.assertLessEqual(len(line), 100)
        self.assertEqual(H.person_line("Nobody"), "")
        H.note_taste("x" * 500)
        self.assertLessEqual(len(H.digest(cap=200)), 200)

    def test_reflection_gate(self):
        self.assertFalse(H.reflection_due())  # no laughs yet
        for i in range(6):
            H.note_mine("laugh", her_line=f"c{i}")
        self.assertTrue(H.reflection_due())   # never reflected, 6 laughs
        H.mark_reflected()
        self.assertFalse(H.reflection_due())  # cooldown holds


class MouthReportsCues(unittest.TestCase):
    def setUp(self):
        self.m = object.__new__(M.AstraMouth)
        self.m._lock = threading.Lock()
        self.m._sound_cache = {}
        self._sd = os.environ.get("ASTRA_SOUND_DIR")
        os.environ["ASTRA_SOUND_DIR"] = os.path.join(
            tempfile.gettempdir(), "astra-no-sound-assets")

    def tearDown(self):
        if self._sd is None:
            os.environ.pop("ASTRA_SOUND_DIR", None)
        else:
            os.environ["ASTRA_SOUND_DIR"] = self._sd

    def test_played_cue_fires_hook_once(self):
        calls = []
        self.m._play_sound = types.MethodType(lambda s, n: 0.9, self.m)
        self.m.on_sound = lambda cue, line: calls.append((cue, line))
        d = self.m.speak("[[SOUND: laugh]]")
        self.assertAlmostEqual(d, 0.9)
        self.assertEqual(calls, [("laugh", "")])
        self.assertEqual(self.m.last_cues, ["laugh"])

    def test_silent_cue_fires_nothing(self):
        calls = []
        self.m._play_sound = types.MethodType(lambda s, n: 0.0, self.m)
        self.m.on_sound = lambda cue, line: calls.append(cue)
        self.m.speak("[[SOUND: laugh]]")
        self.assertEqual(calls, [])
        self.assertEqual(self.m.last_cues, [])

    def test_no_hook_no_crash_and_duration_sums(self):
        self.m._play_sound = types.MethodType(lambda s, n: 0.5, self.m)
        self.m._speak_locked = types.MethodType(lambda s, t: 1.0, self.m)
        d = self.m.speak("[[SOUND: giggle]] Oh, stop it.")
        self.assertAlmostEqual(d, 1.5)  # cue air time + words


def _load_chat_display():
    """Extract app._chat_display + _SOUND_VERBS without importing app
    (tests never import app; they stub it)."""
    src = io.open(os.path.join(_ROOT, "app.py"), encoding="utf-8-sig").read()
    tree = ast.parse(src)
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name == "_chat_display")
            or (isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "_SOUND_VERBS")]
    assert len(keep) == 2, "app._chat_display or _SOUND_VERBS missing"
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app.py", "exec"), ns)
    return ns["_chat_display"]


class ChatDisplay(unittest.TestCase):
    def test_sounds_become_directions_tags_vanish(self):
        f = _load_chat_display()
        self.assertEqual(f("[[SOUND: laugh]] Good one."), "*laughs* Good one.")
        self.assertEqual(f("[[SOUND: giggle]]Oh no."), "*giggles*Oh no.")
        self.assertEqual(f("[[TONE: warm, slow]] Hello."), "Hello.")
        self.assertEqual(f("Plain words stay plain."),
                         "Plain words stay plain.")


class HumourBook(unittest.TestCase):
    def test_book_reads_the_ledger(self):
        d = tempfile.mkdtemp()
        led, st = H.LEDGER, H.STATE
        H.LEDGER = os.path.join(d, "led.jsonl")
        H.STATE = os.path.join(d, "st.json")
        try:
            H.note_mine("laugh", her_line="the fog again")
            H.note_taste("weather with a grudge")
            import lookup as L
            rows, lines, n = L._BOOKS["humour"]("", 5)
            self.assertTrue(rows)
            self.assertIn("weather with a grudge", lines)
            self.assertIn("humour", L.BOOKS)
        finally:
            H.LEDGER, H.STATE = led, st


if __name__ == "__main__":
    unittest.main()
