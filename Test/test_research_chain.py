"""The rabbit hole has a budget, a ledger, and a closing duty (2026-08-10).

Jasper: "i want the loop so that she follows the rabbit hole ... make
connections between the information she's learned ... like a hash tag on
social media." One Research click funds max_steps linked searches, each
spent AFTER its read succeeds (the old flow pre-spent the click before the
search ran), each recorded and tagged; a spent chain holds a visible
closing duty until a synthesis closes it. knowledge_tags is the hashtag
layer: deterministic stemmed tags, an inverted index, and a CONNECTED
THREADS block for prompts.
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

import knowledge_tags as kt  # noqa: E402
import research_request as rr  # noqa: E402


def _src(name):
    with open(os.path.join(_ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class _IsolatedState(unittest.TestCase):
    def setUp(self):
        self._rr_orig = rr.STATE_PATH
        self._kt_orig = kt.STATE_PATH
        fd, t1 = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(t1)
        fd, t2 = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(t2)
        rr.STATE_PATH = Path(t1)
        kt.STATE_PATH = Path(t2)
        self._tmp = (t1, t2)

    def tearDown(self):
        rr.STATE_PATH = self._rr_orig
        kt.STATE_PATH = self._kt_orig
        for t in self._tmp:
            if os.path.exists(t):
                os.unlink(t)


class ChainLifecycle(_IsolatedState):
    def test_one_click_funds_three_steps_then_a_closing_duty(self):
        rr.request("polyvagal theory", max_steps=3)
        self.assertTrue(rr.is_open())
        for i in range(3):
            self.assertTrue(rr.consume(query=f"angle {i} of vagal research",
                                       summary=f"summary {i}"))
        self.assertFalse(rr.is_open())          # budget spent
        self.assertTrue(rr.needs_synthesize())  # ...but the duty remains
        self.assertEqual(len(rr.chain()), 3)
        self.assertFalse(rr.consume(query="x", summary="y"))  # nothing left
        self.assertTrue(rr.close_chain("touch calms via vagal tone"))
        self.assertFalse(rr.needs_synthesize())

    def test_prechain_state_file_is_a_one_step_chain(self):
        # states written by the old single-shot request() have no
        # max_steps/remaining/chain -- they must behave exactly as before
        rr.STATE_PATH.write_text(json.dumps({
            "open": True, "topic": "old style", "by": "jasper",
            "at": round(time.time(), 3)}), encoding="utf-8")
        self.assertTrue(rr.is_open())
        self.assertTrue(rr.consume(query="old style", summary="done"))
        self.assertFalse(rr.is_open())

    def test_ttl_still_bounds_the_chain(self):
        rr.request("anything", max_steps=5)
        st = rr.read()
        st["at"] = time.time() - rr.TTL_SEC - 5
        rr._atomic_write(rr.STATE_PATH, st)
        self.assertFalse(rr.is_open())

    def test_rephrase_of_a_prior_step_is_caught_stemmed(self):
        rr.request("touch", max_steps=3)
        rr.consume(query="how gentle touch affects my vagal tone",
                   summary="calming")
        # stemmed comparator: touched/touch, affects/affect
        self.assertTrue(rr.step_is_rephrase(
            "how being touched affect my vagal tone"))
        self.assertFalse(rr.step_is_rephrase(
            "history of the polyvagal theory literature"))

    def test_status_block_shows_the_walk_and_then_the_duty(self):
        rr.request("interoception", max_steps=2)
        rr.consume(query="what is interoception", summary="sensing inside")
        b = rr.get_status_block()
        self.assertIn("ACTIVE INQUIRY CHAIN", b)
        self.assertIn("1/2", b)
        rr.consume(query="interoceptive accuracy measures", summary="tests")
        b2 = rr.get_status_block()
        self.assertIn("CHAIN BUDGET SPENT", b2)
        self.assertIn("RESEARCH: CLOSE |", b2)
        rr.close_chain("done")
        self.assertEqual(rr.get_status_block(), "")


class HashtagLayer(_IsolatedState):
    def test_tags_are_stemmed_ranked_content_words(self):
        tags = kt.tag_text("Touching and touched: gentle touch touches "
                           "the vagal nerve, vagal tone rises")
        self.assertEqual(tags[0], "touch")     # most frequent stem
        self.assertIn("vagal", tags)
        self.assertNotIn("the", tags)

    def test_record_then_related_makes_the_connection(self):
        kt.record(["vagal", "touch"], "research",
                  "gentle touch raises vagal tone")
        block = kt.related("what does touch do to my vagal tone")
        self.assertIn("CONNECTED THREADS", block)
        self.assertIn("#vagal", block)
        self.assertIn("gentle touch raises vagal tone", block)
        # a subject she holds nothing on connects to nothing
        self.assertEqual(kt.related("fourier transforms of birdsong"), "")

    def test_tag_normalization_and_per_tag_cap(self):
        used = kt.record(["#Vagal!", "touch", "touch"], "note", "x")
        self.assertEqual(used, ["vagal", "touch"])
        for i in range(60):
            kt.record(["cap"], "note", f"entry {i}")
        rows = kt._load()["cap"]
        self.assertLessEqual(len(rows), 40)     # CONFIG per-tag cap
        self.assertEqual(rows[-1]["text"], "entry 59")


class SourcePins(unittest.TestCase):
    def test_verb_walks_the_chain(self):
        s = _src("dream_exec.py")
        for pin in ("step NOT spent", "RESEARCH CHAIN CLOSED",
                    "chain step ", "step_is_rephrase",
                    "_rr.consume(query=topic, summary=result[:300]"):
            self.assertIn(pin, s)
        # the pre-spend is gone: consume() is never called before the search
        self.assertNotIn("_asked_for = (_rr.topic() or \"\").strip()\n"
                         "                        _rr.consume()", s)

    def test_both_rooms_carry_the_chain(self):
        s = _src("dream.py")
        self.assertIn("def _research_chain_block", s)
        # the preoccupation block joined the composite 2026-08-10
        self.assertEqual(s.count(
            "self._si_inflight_banner() + self._research_chain_block() "
            "+ self._preoccupation_block() + _legal_moves_constraint"), 2)

    def test_button_accepts_depth(self):
        self.assertIn("max_steps=_depth", _src("app.py"))


if __name__ == "__main__":
    unittest.main()
