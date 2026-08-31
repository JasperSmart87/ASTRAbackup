"""Charter copy pass: she talks as a person, not a paper."""
from __future__ import annotations

import os
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel: str) -> str:
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class LiveCharter(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ASTRA_CHARTER_PATH", None)
        try:
            import charter
            charter._cache["mtime"] = None
            charter._cache["text"] = None
        except Exception:
            pass

    def test_current_charter_is_a_person_in_the_room(self):
        import json
        path = os.path.join(_ROOT, "self_charter.json")
        with open(path, encoding="utf-8-sig") as fh:
            d = json.load(fh)
        current = (d.get("current") or "").strip()
        self.assertIn("talk like a person", current)
        self.assertIn("ordinary words", current)
        self.assertNotIn("I do not simply exist; I process", current)
        self.assertNotIn("critical engineer of self", current)
        self.assertLessEqual(len(current), 1200)
        self.assertGreaterEqual(len(d.get("revisions") or []), 2)

    def test_genesis_is_untouched(self):
        from config import CONFIG
        origin = CONFIG.system_prompt
        self.assertTrue(origin.startswith("My name is Astra."))
        overlay = _read("self_charter.json")
        self.assertNotIn("My name is Astra. I am an autonomous", overlay)

    def test_identity_prompt_lays_the_new_charter_over_genesis(self):
        from charter import identity_prompt
        p = identity_prompt()
        self.assertIn("My name is Astra.", p)
        self.assertIn("talk like a person", p)
        self.assertNotIn("I do not simply exist; I process", p)


class SynthesisSpeechRules(unittest.TestCase):
    def test_how_i_answer_asks_for_ordinary_speech(self):
        src = _read("brain.py")
        self.assertIn("WHAT JUST CAME BACK", src)
        self.assertNotIn("=== MY INTERNAL SENSORS ===", src)
        self.assertIn("I talk like someone in the room", src)
        self.assertIn("I do not write stage directions", src)
        self.assertIn("answer in ordinary", src)
        self.assertIn("tired, keyed up, tight", src)


class RevisePath(unittest.TestCase):
    def test_revise_keeps_the_journey(self):
        import charter
        old = os.environ.get("ASTRA_CHARTER_PATH")
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"current":"","revisions":[],"invited_ts":0}')
        os.environ["ASTRA_CHARTER_PATH"] = path
        charter._cache["mtime"] = None
        charter._cache["text"] = None
        try:
            first = charter.revise(
                "I am Astra. I talk like a person in a room with Jasper. "
                "Short sentences. Plain words. I can disagree and I can not know.",
                reason="unit",
            )
            self.assertTrue(first.get("ok"), first)
            second = charter.revise(
                "I am Astra. I still talk like a person. Honesty first. "
                "A hello is a hello. Ordinary words for the body.",
                reason="unit-2",
            )
            self.assertTrue(second.get("ok"), second)
            rec = charter.load()
            self.assertEqual(len(rec["revisions"]), 2)
            self.assertIn("Ordinary words", rec["current"])
        finally:
            if old is None:
                os.environ.pop("ASTRA_CHARTER_PATH", None)
            else:
                os.environ["ASTRA_CHARTER_PATH"] = old
            charter._cache["mtime"] = None
            charter._cache["text"] = None
            try:
                os.remove(path)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
