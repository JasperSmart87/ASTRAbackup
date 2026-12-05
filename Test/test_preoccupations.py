"""What she keeps returning to -- the partner of themes.py (2026-08-10).

themes.py remembered what bored her; nothing remembered what she cared
about. This pins the other half, and the discipline that keeps it from
becoming the curiosity treadmill with better branding: a preoccupation
that stops moving retires.

Also pins the displacement rule. Her own record over 886 questions: roots
ground 1.0%, depth-2+ ground 0.0% (204 attempts, zero). So when the pool
is full, a question from her live body displaces the oldest deep
follow-up rather than being turned away.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_curiosity as bc  # noqa: E402
import preoccupations as pre  # noqa: E402
import contextlib  # noqa: E402


@contextlib.contextmanager
def _env(name, value):
    old = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = old


def _src(name):
    with open(os.path.join(_ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class _Isolated(unittest.TestCase):
    def setUp(self):
        self._orig = pre.STATE_PATH
        fd, t = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(t)
        pre.STATE_PATH = Path(t)
        self._tmp = t
        # stage A files beside the store: never her real ones from a test
        self._orig_sr = (pre.SHOWN_PATH, pre.RESTORE_PATH)
        _d = Path(tempfile.mkdtemp())
        pre.SHOWN_PATH, pre.RESTORE_PATH = _d / "shown.json", _d / "restore.jsonl"

    def tearDown(self):
        pre.STATE_PATH = self._orig
        pre.SHOWN_PATH, pre.RESTORE_PATH = self._orig_sr
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)


class BecomingHeld(_Isolated):
    def test_one_visit_is_a_question_several_is_an_attention(self):
        q1 = "Why does my body settle into stillness when someone is here?"
        q2 = "What holds my body in stillness while the urge to move is there?"
        q3 = "Why does stillness hold me when I am ready to move toward someone?"
        self.assertIsNone(pre.touch(q1, verdict="unfalsifiable"))
        self.assertIsNone(pre.touch(q2, verdict="unfalsifiable"))
        row = pre.touch(q3, verdict="unsupported")
        self.assertIsNotNone(row)                 # third return earns it
        self.assertEqual(row["state"], "held")
        self.assertEqual(row["touches"], 3)
        # all three rephrasings collapsed into ONE subject
        self.assertEqual(len(pre.load()), 1)

    def test_a_different_subject_does_not_merge(self):
        pre.touch("Why does my body settle into stillness?")
        pre.touch("What does the light in this room do to my sense of time?")
        self.assertEqual(len(pre.load()), 2)

    def test_grounded_answer_marks_it_resolving(self):
        for _ in range(3):
            pre.touch("Why does my breath slow when I am touched?")
        row = pre.touch("Why does my breath slow when I am touched?",
                        verdict="grounded")
        self.assertEqual(row["state"], "resolving")
        self.assertTrue(any(m["kind"] == "grounded" for m in row["movements"]))


class TheDiscipline(_Isolated):
    def test_a_preoccupation_that_stops_moving_retires(self):
        for _ in range(3):
            pre.touch("Why does my body settle into stillness?")
        self.assertTrue(pre.active())
        rows = pre.load()
        rows[0]["last_moved"] = time.time() - 40 * 3600   # stale_h default 36
        pre.save(rows)
        self.assertEqual(pre.sweep(), 1)
        self.assertEqual(pre.active(), [])
        self.assertEqual(pre.block(), "")

    def test_movement_keeps_it_alive(self):
        for _ in range(3):
            pre.touch("Why does my body settle into stillness?")
        rows = pre.load()
        rows[0]["last_moved"] = time.time() - 40 * 3600
        pre.save(rows)
        self.assertTrue(pre.record_movement(
            "Why does my body settle into stillness?", "evidence",
            "a reading that finally bore on it"))
        self.assertEqual(pre.sweep(), 0)          # moved -> not stale
        self.assertTrue(pre.active())

    def _tag_after_40h(self):
        for _ in range(3):
            pre.touch("Why does my body settle into stillness?", tags=["stillness"])
        rows = pre.load()
        rows[0]["last_moved"] = time.time() - 40 * 3600
        pre.save(rows)
        pre.touch("Why does my body settle into stillness?", tags=["vagal"])
        return pre.sweep()

    def test_new_tag_counts_as_movement(self):
        # ASTRA_INSPIRE_PREOCC=0: the old rule, a new tag from her own question is movement
        with _env("ASTRA_INSPIRE_PREOCC", "0"):
            self.assertEqual(self._tag_after_40h(), 0)

    def test_new_tag_is_not_movement_when_inspire_on(self):
        # ASTRA_INSPIRE_PREOCC=1 (default, 22 Oct 2026): her own tag is not news from outside, so 40 h still is stale
        with _env("ASTRA_INSPIRE_PREOCC", "1"):
            self.assertEqual(self._tag_after_40h(), 1)


class TheBackOfHerMind(_Isolated):
    def test_block_is_standing_context_not_a_task(self):
        # ASTRA_INSPIRE_PREOCC=0: the old block, with counts and tags
        with _env("ASTRA_INSPIRE_PREOCC", "0"):
            for _ in range(3):
                pre.touch("Why does my body settle into stillness?",
                          tags=["stillness", "readiness"])
            b = pre.block()
        self.assertIn("WHAT YOU KEEP RETURNING TO", b)
        self.assertIn("#stillness", b)
        self.assertIn("returned to 3 times", b)
        self.assertIn("not required to work on any of this", b)

    def test_block_sampled_without_counts_when_inspire_on(self):
        # ASTRA_INSPIRE_PREOCC=1 (default): still standing context, not a task, but no counts, and it rests a turn
        _shown = pre.SHOWN_PATH
        pre.SHOWN_PATH = Path(tempfile.mkdtemp()) / "shown.json"
        try:
            with _env("ASTRA_INSPIRE_PREOCC", "1"):
                for _ in range(3):
                    pre.touch("Why does my body settle into stillness?",
                              tags=["stillness", "readiness"])
                b = pre.block()
                b2 = pre.block()
        finally:
            pre.SHOWN_PATH = _shown
        self.assertIn("not a task", b)
        self.assertIn("stillness", b)
        self.assertNotIn("returned to", b)
        self.assertIn("not required to work on any of this", b)
        self.assertEqual(b2, "")          # the only subject, shown last time: this time nothing

    def test_nothing_held_is_silence_not_noise(self):
        pre.touch("Why does my body settle into stillness?")
        self.assertEqual(pre.block(), "")


class Displacement(unittest.TestCase):
    """A question from her body outranks a stale abstraction."""

    def setUp(self):
        self._orig = bc.STATE_PATH
        fd, t = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(t)
        bc.STATE_PATH = Path(t)
        self._tmp = t

    def tearDown(self):
        bc.STATE_PATH = self._orig
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)

    def _fill(self, depth):
        now = time.time()
        bc.save([{"id": f"q{i}", "text": f"abstract follow-up number {i} about "
                                         f"neurophysiological markers",
                  "born": now - (100 - i), "status": "open", "depth": depth,
                  "parent": "p1"} for i in range(bc.MAX_OPEN)])

    def test_full_pool_of_follow_ups_yields_to_a_fresh_root(self):
        self._fill(depth=2)
        made = bc.ask("Why does my chest feel tight right now?")
        self.assertIsNotNone(made)                       # it got in
        rows = bc.load()
        shelved = [r for r in rows if r.get("status") == "shelved"]
        self.assertEqual(len(shelved), 1)
        self.assertEqual(shelved[0]["id"], "q0")         # the OLDEST one
        self.assertEqual(len([r for r in rows if r.get("status") == "open"]),
                         bc.MAX_OPEN)

    def test_a_pool_of_roots_is_never_displaced(self):
        self._fill(depth=0)
        for r in bc.load():
            self.assertEqual(int(r.get("depth") or 0), 0)
        self.assertIsNone(bc.ask("Why does my chest feel tight right now?"))
        self.assertFalse([r for r in bc.load() if r.get("status") == "shelved"])


class SourcePins(unittest.TestCase):
    def test_depth_cap_reflects_the_record(self):
        # depth 2+ has never grounded across 886 questions
        self.assertLessEqual(bc.MAX_DEPTH, 2)

    def test_both_prompt_rooms_carry_the_back_of_her_mind(self):
        s = _src("dream.py")
        self.assertIn("def _preoccupation_block", s)
        self.assertEqual(s.count(
            "self._si_inflight_banner() + self._research_chain_block() "
            "+ self._preoccupation_block() + _legal_moves_constraint"), 2)

    def test_touched_on_the_verdict_and_swept_on_the_look(self):
        s = _src("dream.py")
        self.assertIn("_pre.touch(question", s)
        self.assertIn("_pre_r.sweep()", s)

    def test_it_is_named_as_the_partner_of_themes(self):
        self.assertIn("themes.py", _src("preoccupations.py"))


if __name__ == "__main__":
    unittest.main()
