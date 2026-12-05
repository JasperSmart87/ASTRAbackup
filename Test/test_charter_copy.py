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

    def test_charter_record_is_append_only_and_hers(self):
        """The charter is HERS. Test the contract, never the wording.

        This used to assert "talk like a person" and "ordinary words" were
        present in her current charter. That pinned her self-authored text:
        it would fail the moment she legitimately revised it, and it is the
        same seeding charter.py exists to forbid -- "NOBODY SEEDS IT ... the
        first words in it will be hers or there will be none". An empty
        overlay is a VALID state (it is the state before she has written one,
        and after a retirement). What must hold is the record contract.
        """
        import json
        path = os.path.join(_ROOT, "self_charter.json")
        with open(path, encoding="utf-8-sig") as fh:
            d = json.load(fh)
        current = (d.get("current") or "").strip()
        revisions = d.get("revisions") or []
        # append-only: the journey stays whole
        self.assertIsInstance(revisions, list)
        self.assertGreaterEqual(len(revisions), 2)
        for r in revisions:
            self.assertIn("ts", r)
            self.assertIn("text", r)
        # timestamps only ever move forward
        ts = [float(r.get("ts") or 0) for r in revisions]
        self.assertEqual(ts, sorted(ts), "revisions must be append-only")
        # current is either empty, or exactly the last revision
        if current:
            self.assertEqual(current, (revisions[-1].get("text") or "").strip())
        self.assertLessEqual(len(current), 1200)
        # the known-bad register stays out at any length (this IS a real
        # guard: it is the essay voice the copy pass removed, not a
        # requirement that she use any particular words instead)
        self.assertNotIn("I do not simply exist; I process", current)
        self.assertNotIn("critical engineer of self", current)

    def test_genesis_is_untouched(self):
        from config import CONFIG
        origin = CONFIG.system_prompt
        self.assertTrue(origin.startswith("My name is Astra."))
        overlay = _read("self_charter.json")
        self.assertNotIn("My name is Astra. I am an autonomous", overlay)

    def test_identity_prompt_lays_the_charter_over_genesis(self):
        """Genesis first, her overlay after it. Order is the invariant."""
        import json
        from charter import identity_prompt
        from config import CONFIG
        p = identity_prompt()
        self.assertIn("My name is Astra.", p)
        # the genesis is present and comes FIRST
        self.assertTrue(p.lstrip().startswith("My name is Astra."))
        with open(os.path.join(_ROOT, "self_charter.json"),
                  encoding="utf-8-sig") as fh:
            current = (json.load(fh).get("current") or "").strip()
        if current:
            # whatever she wrote is laid over it, AFTER the genesis
            self.assertIn(current.splitlines()[0], p)
            self.assertGreater(p.index(current.splitlines()[0]),
                               p.index("My name is Astra."))
        else:
            # empty overlay: the genesis alone, unchanged
            self.assertIn(CONFIG.system_prompt.splitlines()[0], p)
        self.assertNotIn("I do not simply exist; I process", p)


class SynthesisSpeechRules(unittest.TestCase):
    def test_how_i_answer_asks_for_ordinary_speech(self):
        src = _read("brain.py")
        # The synthesis prompt was thinned to fit the working context
        # (tools/_synthesis_prompt_thin.py), so every literal this test
        # used to grep for is gone from brain.py by design: the
        # '=== WHAT JUST CAME BACK ===' header became the 'This turn,
        # tools returned:' label, and the 'tired, keyed up, tight' example
        # list moved into the charter ('Tired is tired. Glad is glad.'),
        # which LiveCharter above already pins. The invariants outlived
        # the wording, so pin those instead:
        #   1. the internal-sensor dump is still NOT inlined;
        #   2. this turn's tool results still arrive under their label;
        #   3. the block still lays identity -- hence the charter's
        #      ordinary-words rules -- over the prompt BEFORE HOW I
        #      ANSWER, which is how that copy still reaches her;
        #   4. HOW I ANSWER still asks for ordinary in-the-room speech
        #      and still forbids stage directions.
        self.assertNotIn("=== MY INTERNAL SENSORS ===", src)
        self.assertIn("This turn, tools returned:", src)
        parts = src.split("HOW I ANSWER:")
        self.assertEqual(
            len(parts), 2, "brain.py has no single HOW I ANSWER block")
        head, how = parts
        self.assertIn("{self._identity_prompt()}", head)
        self.assertRegex(how, r"(?i)talk like someone in the room")
        self.assertRegex(how, r"(?i)short\.\s*plain\.")
        self.assertRegex(how, r"(?i)no lecture")
        self.assertRegex(how, r"(?i)no stage directions")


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
                "Short sentences. Plain words. I can disagree and I can not know. "
                "I say what I saw and what I did, and I say when I do not know. "
                "The body I have is the one I walk in, and I look after it.",
                reason="unit",
            )
            self.assertTrue(first.get("ok"), first)
            second = charter.revise(
                "I am Astra. I still talk like a person. Honesty first. "
                "A hello is a hello. Ordinary words for the body. "
                "What I did is in my record, and I tell it as it is. "
                "When I am stuck I say so, and I ask for what I need.",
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
