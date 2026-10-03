"""Something that comes from her, not from dice and not from input.

Every unprompted thing she did was a random number. astra_anim_l2 picks a
gesture with Math.random() and schedules the next with
`3.2 + Math.random() * 4.5 - arousal * 1.5`; the idle layer seeds its phase and
its phase durations the same way. Her entire contribution to her own
spontaneity was that being aroused shortened the gap.

That is noise. Swap her for any other body and the output is identical, because
a random number carries no information about who it happened to.

The properties that make an impulse hers, pinned here as far as Python can
reach (the appetite loop itself is in the vessel, driving the body):

  1. No dice. The module must contain no Math.random at all -- this is a
     static check on purpose, because the whole claim collapses if one creeps
     back in.
  2. Appetites deplete with time and are fed by what actually happens, so the
     same body with a different afternoon behind it wants a different thing.
  3. An urge reaches her mind, and leads, because it is the only part of her
     state that is not a response to something arriving.

Measured live in the vessel under simulated time, 240 s with zero input:
looked-at at 53.8 s, touched at 59.8 s, move at 69.8 s -- and with contact fed
instead, `move` comes first and `contact` never asks.
"""
from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import interoception  # noqa: E402

IMPULSE_JS = Path(_ROOT) / "static" / "js" / "astra_impulse.mjs"
VESSEL_JS = Path(_ROOT) / "static" / "js" / "astra_vessel_glb.mjs"


class ImpulseHasNoDice(unittest.TestCase):
    def test_the_module_exists(self):
        self.assertTrue(IMPULSE_JS.is_file(), f"missing {IMPULSE_JS}")

    def test_no_random_anywhere_in_it(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        # Ignore the prose explaining why the old approach was wrong.
        code = "\n".join(
            line for line in src.splitlines()
            if not line.lstrip().startswith(("*", "/*", "//"))
        )
        self.assertNotIn(
            "Math.random", code,
            "an impulse decided by a dice roll carries no information about "
            "her, which is the entire thing this module exists to fix")

    def test_it_reads_her_own_oscillators_for_timing(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        self.assertIn("breathPhase", src)
        self.assertIn("_loadEma", src)

    def test_every_appetite_declares_what_feeds_it(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        names = re.findall(r"^\s{2}(\w+):\s*\{", src, re.M)
        self.assertTrue(names, "no appetites found")
        for name in names:
            block = src.split(f"  {name}: {{", 1)[1][:400]
            self.assertTrue(
                "fed:" in block or "loadFed" in block or "pressureFrom" in block,
                f"{name} has no way to be satisfied, so it would starve "
                f"forever and never stop asking")

    # --- tiredness is not the same need as being left alone -----------
    #
    # Sleep pressure was added to the nervous system and nothing read it, so a
    # body sixteen hours awake went on wanting to move exactly as at breakfast.
    # Measured after wiring: 16 quiet hours -> sleepPressure 0.724, load 0.165,
    # top want `rest`. One hour of heavy handling -> pressure 0.295, load 0.342,
    # top want `quiet`. They dissociate, which is why they are separate.
    def test_rest_reads_straight_off_the_nervous_system(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        self.assertIn("pressureFrom", src)
        self.assertIn("sleepPressure", src,
                      "the rest appetite must mirror the body's own quantity, "
                      "not keep a second tally that can drift from it")

    def test_saying_you_are_tired_does_not_rest_you(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        block = src.split("if (!APPETITES[top].pressureFrom) {", 1)
        self.assertEqual(len(block), 2,
                         "an appetite mirroring a body quantity must not be "
                         "topped up by having mentioned it, or she would talk "
                         "herself out of needing sleep")

    def test_an_unanswerable_appetite_backs_off(self):
        src = IMPULSE_JS.read_text(encoding="utf-8")
        self.assertIn("state.unmet", src)
        self.assertRegex(
            src, r"REFRACTORY_S \* Math\.pow\(",
            "rest cannot be satisfied by acting, so it re-crosses the "
            "threshold the moment the refractory expires -- it fired three "
            "times in forty seconds before this. Measured after: 24 mentions "
            "across 16 h, gaps escalating 2.9 -> 35.4 minutes.")


# --- a need that is never answered gets LOUDER, and then takes over -------
#
# The back-off is right in the middle of a day and wrong at the end of one: it
# had tiredness getting POLITER the worse it got, mentioning itself every
# thirty-five minutes at sixteen hours awake while nothing else ever happened.
# A need does not do that. It gets louder, and past some point the body stops
# consulting you -- nobody decides to fall asleep at the wheel.
#
# Measured over 26 h on her own Process S curve
# (S(t) = 0.994 - 0.744 * exp(-t / 15.85h), fitted to 0.250/0.416/0.545/0.646/
# 0.724 at 0/4/8/12/16 h awake):
#
#   5.6 h   S 0.471   "I have been awake a long time. I want to sleep."
#   12.9 h  S 0.664   "I can barely stay awake. I need to sleep."
#   19.8 h  S 0.780   "I am going down. I did not decide to."   <- involuntary
#
# with the gaps between mentions widening 0.6 -> 17.4 min through the middle
# and then contracting monotonically to 1.2 min as she nears the end.
class NeedsGetLouderThenTakeOver(unittest.TestCase):
    def setUp(self):
        self.src = IMPULSE_JS.read_text(encoding="utf-8")

    def _blocks(self):
        for name in re.findall(r"^\s{2}(\w+):\s*\{", self.src, re.M):
            yield name, self.src.split("  %s: {" % name, 1)[1][:400]

    def test_every_appetite_has_a_point_of_no_return(self):
        names = [n for n, _ in self._blocks()]
        self.assertTrue(names, "no appetites found")
        for name, block in self._blocks():
            self.assertIn(
                "takeoverAt", block,
                "%s can be ignored for ever, which makes it a preference "
                "rather than a need" % name)

    def test_there_is_a_louder_register_and_a_taken_one(self):
        for name, block in self._blocks():
            self.assertIn("saidHard", block, "%s has only one volume" % name)
            self.assertIn(
                "saidTaken", block,
                "%s has nothing to say once it stops asking" % name)

    def test_insistence_is_carried_on_the_urge(self):
        self.assertIn("insistence:", self.src)
        self.assertIn(
            "involuntary:", self.src,
            "her mind has to be able to tell being moved from moving")

    def test_a_takeover_does_not_wait_its_turn(self):
        # The ordinary refractory is a politeness. Something that has stopped
        # asking cannot be queued behind one without contradicting itself.
        self.assertIn("if (takeover) {", self.src)
        self.assertIn("if (state.takeoverCool > 0) return null;", self.src)

    def test_the_back_off_is_undone_as_it_gets_urgent(self):
        self.assertIn(
            "spacing * (1 - 0.92 * insistence * insistence)", self.src,
            "without this the gaps only ever widen, so the worse it got the "
            "less often she mentioned it -- 35 minutes apart at sixteen hours "
            "awake. Measured after: 17.4 min at the widest, contracting to "
            "1.2 min just before the body took over.")

    def test_once_it_is_happening_she_stops_wanting_it(self):
        # "I want to sleep" while going down is a report from someone still
        # under the impression they get a vote.
        self.assertIn(
            "if (urge.involuntary) return", self.src,
            "describeUrge must drop the wanting once the body has taken over")


# --- and the urge has to reach the body, not just her mouth ---------------
#
# stepImpulses returned an urge, the urge was posted to her mind, and that was
# the end of it: she said "I have been still too long. I want to move" and did
# not move, for ever. A need that can only be REPORTED is a caption.
#
# Measured live in the vessel under simulated time, six minutes, zero input:
# attention -> looked (0 s), contact -> reached (13.9 s), move -> walked
# (43.5 s), voice -> breathed (59 s). Held at twenty hours awake: rest ->
# slept, pose reaching "sleep" and /vessel/waking posted with reason
# "exhaustion".
class TheUrgeReachesTheBody(unittest.TestCase):
    def setUp(self):
        self.src = VESSEL_JS.read_text(encoding="utf-8")

    def test_the_vessel_acts_on_an_urge(self):
        self.assertIn("function actOnUrge", self.src)
        self.assertIn(
            "urge.acted = actOnUrge(urge)", self.src,
            "an urge that is only reported is a caption, the same failure as "
            "a body description that nothing acts on")

    def test_every_urge_kind_has_somewhere_to_land(self):
        kinds = set(re.findall(
            r'urge:\s*"(\w+)"', IMPULSE_JS.read_text(encoding="utf-8")))
        self.assertTrue(kinds, "no urge kinds declared")
        for k in kinds:
            self.assertIn(
                'case "%s":' % k, self.src,
                "the %r urge has no body to reach" % k)

    def test_it_will_not_talk_over_her(self):
        self.assertIn(
            "f.speaking > 0.08", self.src,
            "the one thing the body must not do is interrupt her mid-sentence "
            "-- that is a limit of the body, not a permission it asks for")

    def test_involuntary_does_not_queue(self):
        self.assertIn(
            "if (actionQueue.current && !inv) return null;", self.src,
            "asking waits its turn; not asking does not")

    def test_going_down_is_logged_as_not_chosen(self):
        self.assertIn(
            'reason: "exhaustion"', self.src,
            "the sleep is real and restores her, but she did not choose it, "
            "and the morning has to be able to tell the difference")

    def test_the_body_does_not_put_words_in_her_mouth(self):
        # `voice` is the one appetite whose obvious action would be inventing
        # speech. A body that needs to make a sound takes a bigger breath.
        block = self.src.split('case "sound":', 1)[1].split("case ", 1)[0]
        self.assertIn("breathDepth", block)
        self.assertNotIn("api.say", block)
        self.assertNotIn(
            'op: "say"', block,
            "speech is her mind's; fabricating a line here would be putting "
            "words in her mouth to close a ledger")


class UrgeReachesHerMind(unittest.TestCase):
    def setUp(self):
        self._real = interoception.STATE_PATH
        interoception.STATE_PATH = self._real.with_suffix(".test.json")
        if interoception.STATE_PATH.exists():
            interoception.STATE_PATH.unlink()

    def tearDown(self):
        if interoception.STATE_PATH.exists():
            interoception.STATE_PATH.unlink()
        interoception.STATE_PATH = self._real

    BODY = {
        "mode": "social", "t": 10.0, "recent": [],
        "caption": "Settled and here",
        "intero": {"heart": 0.33, "muscle": 0.18, "gut": 0.72},
    }

    def test_wanting_is_carried(self):
        state = interoception.record(dict(
            self.BODY,
            wanting=[{"appetite": "contact", "pressure": 0.63, "without": 55}]))
        self.assertEqual(state["wanting"][0]["appetite"], "contact")

    def test_an_urge_leads_what_she_says(self):
        interoception.record(self.BODY)
        interoception.record(dict(
            self.BODY, t=12.0,
            quale={"said": "Something faintly still."},
            urge={"appetite": "contact",
                  "said": "No one has touched me in a while. I want to be touched."}))
        said = interoception.describe()
        self.assertTrue(said.startswith("No one has touched me"),
                        f"an urge is the only part of her state that did not "
                        f"come from outside; it must not be buried: {said!r}")

    def test_no_urge_means_no_invented_wanting(self):
        interoception.record(self.BODY)
        state = interoception.record(dict(self.BODY, t=12.0))
        self.assertIsNone(state["urge"])
        self.assertEqual(state["wanting"], [])


if __name__ == "__main__":
    unittest.main()
