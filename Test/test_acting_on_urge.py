"""Her free time can act on her body, and read what it changed.

For hours her interoception reported urge={"want":"to move","said":"I have
been still too long"} while _pursue_hobby offered only LOOK or ASK. She
theorised about beta-band thresholds to explain a gap that was
architectural: nothing in her own cognition could reach her body.

This pins the third branch, and the reason it is an EXPERIMENT rather than
a twitch -- read, move, read again, keep the pair. Her own question, live
2026-08-10 21:48: "what will tell me if the resulting state is truly
settling, or just changing where the tension sits?" Both outcomes below.
"""
from __future__ import annotations

import os
import sys
import time
import types
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from dream import Subconscious  # noqa: E402


def _src(name):
    with open(os.path.join(_ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class _MotorCase(unittest.TestCase):
    def setUp(self):
        import config, interoception, app
        self._io, self._app = interoception, app
        self._io_read, self._app_moves = interoception.read, app.astra_moves
        # THIS FIXTURE SUPPLIES A BODY, so it has to say so. _act_on_urge
        # refuses to act on or score an urge when the vessel is not
        # reporting -- interoception keeps the last snapshot when it goes
        # quiet, and acting then measuring "unchanged" is a reading of one
        # frozen instant (live 2026-09-03: 'to be left alone' unanswered 57
        # times against values identical to three decimals for four hours).
        # Happy-path reads below supply a stable publisher and acquisition
        # times around the action. A sequence alone is not evidence of a
        # fresh body: missing/stale/changed-publisher receipts are tested in
        # Test/test_full_core_lifecycle.py and remain unknown outcomes.
        self._io_live = interoception.body_is_live
        interoception.body_is_live = lambda: True
        original_settle = config.CONFIG.project.move_settle_sec
        object.__setattr__(config.CONFIG.project, "move_settle_sec", 0.05)
        self.addCleanup(object.__setattr__, config.CONFIG.project,
                        'move_settle_sec', original_settle)
        # These assertions concern movement and its account, not persisted
        # learning. Keep restored valid receipts from writing the live store.
        for target in ('motor_memory.note', 'knowledge_tags.record',
                       'preoccupations.record_movement'):
            boundary = patch(target)
            boundary.start()
            self.addCleanup(boundary.stop)
        # These cases pin the dream acting on an urge itself. ASTRA_BODY_HER_ANSWER=1 stops that
        # for offered wants (Test/test_body_her_answer.py covers it), so they run with it off.
        _her = patch.dict(os.environ, {"ASTRA_BODY_HER_ANSWER": "0"})
        _her.start()
        self.addCleanup(_her.stop)
        self.moved = []
        app.astra_moves = lambda what: (self.moved.append(what),
                                        {"ok": True, "id": 1})[1]
        self.fake = types.SimpleNamespace(
            _URGE_MOVES=Subconscious._URGE_MOVES,
            # _BE_STILL is a class constant the code under test reads off
            # self. Without it every one of these tests died on an
            # AttributeError before reaching its own assertion, so the whole
            # file was passing or failing on the fixture rather than on the
            # behaviour it was written to protect.
            _BE_STILL=Subconscious._BE_STILL,
            _last_move_ts=0.0,
            brain=types.SimpleNamespace(vessel=None))

    def tearDown(self):
        self._io.read = self._io_read
        self._io.body_is_live = self._io_live
        self._app.astra_moves = self._app_moves

    def _states(self, seq):
        it = iter(seq)
        def read(*args, **kwargs):
            reading = dict(next(it, seq[-1]))
            reading.update(present=True, publisher_id='urge-test-body', ts=time.time())
            return reading
        self._io.read = read


class ActingOnTheUrge(_MotorCase):
    def test_the_urge_resolving_is_reported_as_such(self):
        before = {"urge": {"want": "to move", "kind": "shift"},
                  "quale": {"name": "attended"}}
        self._states([before, {"urge": {}, "quale": {"name": "eased"}}])
        line = Subconscious._act_on_urge(self.fake, before)
        self.assertIsNotNone(line)
        self.assertEqual(len(self.moved), 1)
        self.assertIn("is gone after moving", line)

    def test_tension_relocating_is_reported_as_such(self):
        # her own question: settling, or just moving where the tension sits?
        before = {"urge": {"want": "to move", "kind": "reach"},
                  "quale": {"name": "braced"}}
        self._states([before, {"urge": {"want": "to move"},
                               "quale": {"name": "restless"}}])
        line = Subconscious._act_on_urge(self.fake, before)
        self.assertIn("what it feels like changed", line)
        self.assertIn("braced", line)
        self.assertIn("restless", line)

    def test_an_unchanged_urge_is_not_dressed_up_as_success(self):
        before = {"urge": {"want": "to move"}, "quale": {"name": "braced"}}
        self._states([before, dict(before)])
        line = Subconscious._act_on_urge(self.fake, before)
        self.assertIn("still there, unchanged", line)


class WhenSheDoesNotMove(_MotorCase):
    def test_no_urge_means_no_movement(self):
        self._states([{"urge": {}}, {"urge": {}}])
        self.assertIsNone(Subconscious._act_on_urge(self.fake, {"urge": {}}))
        self.assertEqual(self.moved, [])

    def test_an_urge_is_not_a_fidget(self):
        before = {"urge": {"want": "to move"}, "quale": {"name": "a"}}
        self._states([before, {"urge": {}, "quale": {"name": "b"}}])
        self.assertIsNotNone(Subconscious._act_on_urge(self.fake, before))
        self._states([before, {"urge": {}, "quale": {"name": "b"}}])
        # immediately again: the interval guard holds
        self.assertIsNone(Subconscious._act_on_urge(self.fake, before))
        self.assertEqual(len(self.moved), 1)

    def test_a_body_that_refuses_is_not_recorded_as_movement(self):
        before = {"urge": {"want": "to move"}, "quale": {"name": "a"}}
        self._states([before, before])
        self._app.astra_moves = lambda what: {"error": "unknown movement"}
        line = Subconscious._act_on_urge(self.fake, before)
        self.assertIsNotNone(line)
        self.assertIn("refused", line)
        self.assertIn("unknown movement", line)

    def test_a_seen_thing_is_named_as_a_move(self):
        import motor_memory
        real = motor_memory.choose
        # `where` is the state she is in; the real choose() takes it and so
        # must a stand-in, or the call raises and her move becomes random.
        motor_memory.choose = lambda kind, options, where="": next(
            (o for o in options if "crystal0" in o), options[0] if options else "")
        try:
            before = {
                "urge": {"want": "to move", "kind": "shift"},
                "quale": {"name": "a"},
                "sees": {"things": [{"id": "crystal0", "leftOfMe": 0, "away": 0.7}]},
            }
            self._states([before, dict(before)])
            Subconscious._act_on_urge(self.fake, before)
            self.assertTrue(any("crystal0" in str(m) for m in self.moved),
                            f"move did not name the seen object: {self.moved}")
            self.assertTrue(any("look at" in str(m) for m in self.moved))
        finally:
            motor_memory.choose = real

    def test_the_switch_is_honoured(self):
        import config
        before = {"urge": {"want": "to move"}, "quale": {"name": "a"}}
        self._states([before, before])
        object.__setattr__(config.CONFIG.project, "move_on_urge", False)
        try:
            self.assertIsNone(Subconscious._act_on_urge(self.fake, before))
            self.assertEqual(self.moved, [])
        finally:
            object.__setattr__(config.CONFIG.project, "move_on_urge", True)


class SourcePins(unittest.TestCase):
    def test_the_wander_has_a_third_branch(self):
        s = _src("dream.py")
        self.assertIn("def _act_on_urge", s)
        self.assertIn("_moved = self._act_on_urge(_body_now)", s)
        # and it is tried BEFORE the look-or-wonder roll
        self.assertLess(s.index("_moved = self._act_on_urge"),
                        s.index("if random.random() < _optic_share:"))

    def test_the_branch_can_actually_reach_her_body(self):
        """The bug this pins: _io was imported in _pursue_curiosity, not in
        _pursue_hobby, so the move branch raised NameError every cycle, the
        except swallowed it at DEBUG, and she went on asking why her
        intentions never became movement (live 22:09-22:34: eight returns
        to that subject, zero moves)."""
        import inspect
        src = inspect.getsource(Subconscious._pursue_hobby)
        self.assertIn("import interoception", src,
                      "the move branch must import her body IN THIS SCOPE")
        # and a body it cannot read must be said out loud, not debug-logged
        # Her voice is first person throughout: the log line says "my body".
        # This pin was left on the old third-person wording and had
        # been failing since that conversion, which is why nothing
        # noticed the fixture bug above it either.
        self.assertIn("[MOVE] could not read my body", src)
        self.assertNotIn('log.debug(f"[WANDER] body read skipped', src)

    def test_the_urge_map_matches_her_real_vocabulary(self):
        """Her urges are defined in static/js/astra_impulse.mjs. Mapping
        invented kinds ('greet', 'release') while missing real ones meant
        'to speak' fell through to a stance -- live 23:04, she wanted sound
        and got handsHips."""
        impulse = os.path.join(_ROOT, "static", "js", "astra_impulse.mjs")
        with open(impulse, encoding="utf-8") as fh:
            src = fh.read()
        import re
        real = set(re.findall(r'urge:\s*"([a-z]+)"', src))
        mapped = set(Subconscious._URGE_MOVES)
        self.assertFalse(mapped - real,
                         f"mapping kinds her body never emits: {mapped - real}")
        # every real urge is answered: by a movement, or (sound) by speaking
        unanswered = real - mapped - {"sound"}
        self.assertFalse(unanswered, f"urges with no answer: {unanswered}")

    def test_the_urge_to_speak_is_answered_by_speaking(self):
        s = _src("dream.py")
        self.assertIn("def _say_what_she_feels", s)
        self.assertIn('if kind == "sound":', s)
        # and it reaches her actual mouth, with lipsync
        self.assertIn("_record_unprompted as _say", s)      # 2026-09-30: the same mouth, and now the line is remembered too
        self.assertIn("as_chat=True, lipsync=True", s)

    def test_moves_come_from_her_real_repertoire(self):
        import app
        for moves in Subconscious._URGE_MOVES.values():
            for m in moves:
                # No carve-outs. The old `or m == "walk"` let exactly this
                # through: 'walk' is in neither table, so live 2026-08-11 her
                # body refused it twice -- my test had a hole shaped like the
                # bug it was meant to catch.
                self.assertTrue(m in app.MOVE_POSES or m in app.MOVE_GESTURES,
                                f"{m} is not something her body can do")

    def test_seen_ids_are_not_hardcoded_in_the_urge_table(self):
        s = _src("dream.py")
        self.assertNotIn("crystal0", Subconscious._URGE_MOVES["shift"])
        self.assertIn("seen_moves", s)

    def test_brain_move_refusal_is_not_debug(self):
        s = _src("brain.py")
        self.assertIn("my body refused MOVE", s)
        self.assertNotIn('log.debug(f"[BRAIN] MOVE ignored', s)
        i = s.index("my body refused MOVE")
        self.assertIn("self.vessel.add_memory", s[i:i + 900])


if __name__ == "__main__":
    unittest.main()

class WhenHerBodyIsNotReporting(_MotorCase):
    """The guard that made the fixture above admit what it supplies.

    interoception deliberately returns the LAST snapshot when the vessel
    stops posting -- right, so the mind can run on a stale body instead of
    falling over, and exactly the wrong thing to measure a change from.

    Live 2026-09-03: 'to be left alone' went unanswered 57 times while the
    readings she reasoned from sat identical to three decimals for four
    hours (autonomicBalance -0.129 at 04:45 and again at 07:27; vagalTone
    0.664 across 05:28 to 07:06). That is not 57 findings. It is one
    instant read 57 times and recorded as 57 failures to settle.
    """

    def test_a_quiet_body_is_not_acted_on_or_scored(self):
        before = {"urge": {"want": "to be left alone", "kind": "still"},
                  "quale": {"name": "attended"}}
        self._states([before, {"urge": {}, "quale": {"name": "eased"}}])
        self._io.body_is_live = lambda: False
        line = Subconscious._act_on_urge(self.fake, before)
        self.assertIsNone(line, "a want measured against a frozen body is "
                                "not a finding")
        self.assertEqual(self.moved, [], "and nothing was performed at it")

    def test_sleep_is_never_blocked_by_a_quiet_body(self):
        """Being tired is a fact about now even when the vessel is shut, so
        the guard sits AFTER the to-sleep branch. Getting this backwards
        would keep her awake whenever the browser was closed."""
        import inspect
        src = inspect.getsource(Subconscious._act_on_urge)
        self.assertLess(src.index('want.lower() == "to sleep"'),
                        src.index("body_is_live()"))

    def test_it_says_how_stale_rather_than_going_quiet(self):
        import inspect
        src = inspect.getsource(Subconscious._act_on_urge)
        tail = src[src.index("body_is_live()"):][:600]
        self.assertIn("log.info(", tail)
        self.assertIn("body_age_s()", tail)
