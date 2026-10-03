"""Watch looks are one event, not forty loose lines."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import watch_memory as wm  # noqa: E402


class WatchEvents(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = (wm.EVENTS_PATH, wm.LIVE_PATH, wm._session)
        wm.EVENTS_PATH = os.path.join(self.td, "watch_events.jsonl")
        wm.LIVE_PATH = os.path.join(self.td, "watch_session.json")
        wm._session = None

    def tearDown(self):
        wm.EVENTS_PATH, wm.LIVE_PATH, wm._session = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_looks_stay_in_one_event(self):
        wm.start("Neuro-sama - YouTube")
        self.assertTrue(wm.note("An anime streamer talks to chat."))
        self.assertTrue(wm.note("The frog-hood character answers a question."))
        ev = wm.stop()
        self.assertIsNotNone(ev)
        self.assertEqual(ev["n_looks"], 2)
        self.assertEqual(len(ev["looks"]), 2)
        text = wm.format_event(ev)
        self.assertIn("WATCH EVENT", text)
        self.assertIn("Neuro-sama", text)
        self.assertIn("1. ", text)
        self.assertIn("2. ", text)
        with open(wm.EVENTS_PATH, encoding="utf-8") as fh:
            rows = [ln for ln in fh if ln.strip()]
        self.assertEqual(len(rows), 1)
        self.assertIn("streamer", str(ev.get("picture") or "").lower())

    def test_open_sitting_keeps_a_picture(self):
        wm.start("A video")
        wm.note("A streamer talks to chat.")
        self.assertIn("streamer", wm.picture().lower())
        wm.set_picture("She is still talking, now laughing.")
        self.assertIn("laughing", wm.picture())
        prior = wm.recent_looks(4)
        self.assertEqual(len(prior), 1)
        wm.stop()

    def test_near_copy_is_not_a_new_look(self):
        wm.start("YouTube")
        a = "This is a screenshot from an animated video stream. A character talks."
        self.assertTrue(wm.note(a))
        self.assertFalse(wm.note(a))
        ev = wm.stop()
        self.assertEqual(ev["n_looks"], 1)

    def test_search_finds_the_title(self):
        wm.start("Self-Aware AI Neuro-Sama")
        wm.note("A virtual streamer talks about identity.")
        wm.stop()
        hits = wm.search("neuro", limit=3)
        self.assertTrue(hits)
        self.assertIn("Neuro-Sama", hits[0]["title"])

    def test_answer_folds_into_the_sitting(self):
        wm.start("A video")
        wm.note_question("Is that the same streamer?")
        self.assertTrue(wm.note_answer("Yes, Neuro-sama."))
        ev = wm.stop()
        text = wm.format_event(ev)
        self.assertIn("Talk:", text)
        self.assertIn("Neuro-sama", text)
        self.assertIn("Jasper", text)

    def test_parse_say_and_clip(self):
        p = wm.parse_watch_out("SAME")
        self.assertTrue(p["same"])
        p = wm.parse_watch_out(
            "SAY: She just looked at chat.\nPICTURE: A VTuber talks to chat."
        )
        self.assertFalse(p["same"])
        self.assertIn("chat", p["say"].lower())
        self.assertLessEqual(len(wm.clip_say("x" * 400, 220)), 220)
        self.assertLessEqual(len(wm.clip_say("x" * 400, wm.WATCH_SAY_LIMIT)),
                             wm.WATCH_SAY_LIMIT)
        self.assertLessEqual(wm.WATCH_SAY_LIMIT, 48)

    def test_own_voice_is_not_the_film(self):
        wm.start("YouTube")
        wm.note_said("Look at these detailed controls for the object")
        self.assertTrue(wm.is_own_line(
            "Look at these detailed controls for the object. It's wild"))
        self.assertFalse(wm.is_own_line(
            "The MHD Faraday cage serves a dual purpose"))
        wm.stop()

    def test_weak_stt_is_not_spoken(self):
        self.assertTrue(wm.is_weak_heard("I'm happy I'm happy I'm happy I'm happy"))
        self.assertTrue(wm.is_weak_heard("Okay okay yeah yeah wow"))
        self.assertTrue(wm.is_weak_heard("Tunk."))
        self.assertFalse(wm.is_weak_heard(
            "They are now pursued by the AI known as Evil"))

    def test_conversation_echo_fragments_expire_and_do_not_cross_sessions(self):
        from unittest.mock import patch
        wm.start('YouTube')
        with patch.object(wm.time, 'time', return_value=1000):
            wm.note_spoken('The image is static and does not include real-time interaction or audio capture.')
            wm.note_spoken('I can describe the visible thumbnails on the page.')
        self.assertTrue(wm.is_own_line(
            'The image is static and does not include real time interaction.', captured_at=1005))
        self.assertTrue(wm.is_own_line('visible thumbnails on the page', captured_at=1005))
        self.assertFalse(wm.is_own_line('The image shows a person playing a guitar.', captured_at=1005))
        self.assertFalse(wm.is_own_line('on the page', captured_at=1005))
        self.assertFalse(wm.is_own_line('visible thumbnails on the page', captured_at=999))
        self.assertFalse(wm.is_own_line('visible thumbnails on the page', captured_at=1121))
        wm.start('Another video')
        self.assertFalse(wm.is_own_line('visible thumbnails on the page', captured_at=1005))
        self.assertTrue(wm.is_worth_speaking(
            "They are now pursued by the AI known as Evil"))
        self.assertFalse(wm.is_worth_speaking("Yeah okay wow dude"))

    def test_heard_does_not_wipe_picture(self):
        wm.start("YouTube")
        wm.set_picture("A spinner wheel on a dark stage.")
        wm.note_heard("They put fuel in the tank")
        self.assertIn("spinner", wm.picture().lower())
        self.assertNotIn("fuel", wm.picture().lower())
        live = wm.live_now()
        self.assertIn("SOUNDTRACK", live)
        self.assertIn("fuel", live.lower())
        wm.stop()

    def test_audio_gap_is_saved_as_uncertain_timeline_evidence(self):
        wm.start("YouTube")
        sid = wm.session_id()
        self.assertTrue(wm.note_audio_gap(
            10, 14,
            "The soundtrack segment was dropped before transcription.",
            expected_session=sid))
        rows = __import__('watch_timeline').all_events(sid)
        self.assertEqual(rows[0]['kind'], 'audio_gap')
        self.assertEqual(rows[0]['duration_s'], 4.0)
        self.assertIn('dropped', rows[0]['reason'])
        ev = wm.stop()
        self.assertEqual(ev['audio_gap_count'], 1)
        self.assertEqual(ev['audio_gap_seconds'], 4.0)

    def test_repeated_video_updates_one_grouped_entry_and_recall(self):
        wm.start("River Lanterns - YouTube")
        wm.note("A woman walks toward the river after the storm.")
        first = wm.stop()
        wm.start("River Lanterns - YouTube")
        wm.note("The woman returns and opens the lantern case.")
        second = wm.stop()

        self.assertEqual(first['video_key'], 'river lanterns')
        self.assertEqual(second['video_key'], 'river lanterns')
        self.assertEqual(second['watch_count'], 2)
        entry = wm.video_entries()[0]
        self.assertEqual(entry['watch_count'], 2)
        self.assertEqual(entry['session_ids'], [first['id'], second['id']])
        self.assertEqual(len(entry['viewings']), 2)

        history = wm.read_history(question='Tell me about the River Lanterns video')
        self.assertEqual(history['viewing_count'], 2)
        text = ' '.join(row.get('text', '') for row in history['narrative']['timeline'])
        self.assertIn('walks toward the river', text)
        self.assertIn('opens the lantern case', text)


class WatchRecall(unittest.TestCase):
    def test_lookup_has_a_watch_book(self):
        from lookup import BOOKS, parse
        self.assertIn("watch", BOOKS)
        p, err = parse("book=watch | about=youtube | limit=2")
        self.assertEqual(err, "")
        self.assertEqual(p["book"], "watch")

    def test_probe_and_store_are_wired(self):
        with open(os.path.join(_ROOT, "brain.py"), encoding="utf-8") as fh:
            brain = fh.read()
        self.assertIn("what (?:did you|were you) watch", brain)
        self.assertIn('("watch",', brain)
        self.assertIn("[WATCH events", brain)
        self.assertIn("WATCH HIT IS A FACT", brain)
        self.assertIn("live_now", brain)
        self.assertIn("Answer from SOUNDTRACK", brain)
        self.assertIn("I do not deny a sitting", brain)
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            app = fh.read()
        self.assertIn("ev = _wm.stop()", app)
        self.assertIn("_wm.set_picture(nxt, expected_session=session_id,", app)
        self.assertIn("_wm.start(", app)
        self.assertIn("parse_watch_out", app)
        self.assertIn("[WATCH] folded:", app)
        self.assertIn("[WATCH] heard:", app)
        self.assertIn("def _watch_heard_talk", app)
        self.assertIn("watch_law", app)
        self.assertIn("set_heard_hook", app)
        self.assertIn("jpeg silent; soundtrack owns the mouth", app)
        self.assertNotIn("_deliver_reply(say, vocal=True, lipsync=True)",
                         app.split("def _watch_vl_job")[1].split("def watch_watcher")[0])
        self.assertIn("watch_hear", app)
        with open(os.path.join(_ROOT, "artificer.py"), encoding="utf-8") as fh:
            art = fh.read()
        self.assertIn("HARD LIMIT: 220 characters for SAY", art)
        self.assertIn("Jasper is watching WITH me", art)
        self.assertIn("exactly: SAME", art)


if __name__ == "__main__":
    unittest.main()


class WatchShape(unittest.TestCase):
    """A sitting keeps its beginning, not just its tail (2026-08-23)."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = (wm.EVENTS_PATH, wm.LIVE_PATH, wm._session)
        wm.EVENTS_PATH = os.path.join(self.td, "watch_events.jsonl")
        wm.LIVE_PATH = os.path.join(self.td, "watch_session.json")
        wm._session = None

    def tearDown(self):
        wm.EVENTS_PATH, wm.LIVE_PATH, wm._session = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_heard_keeps_head_and_tail(self):
        wm.start("Cozy Minecraft - YouTube")
        for i in range(60):
            wm.note_heard("heard line number " + str(i))
        ev = wm.stop()
        self.assertEqual(ev.get("n_heard"), 60)
        kept = [h["text"] for h in ev["heard"]]
        self.assertEqual(len(kept), wm.HEARD_KEEP_HEAD + wm.HEARD_KEEP_TAIL)
        self.assertIn("number 0", kept[0])       # the first act survives
        self.assertIn("number 7", kept[7])
        self.assertIn("number 59", kept[-1])     # the tail still rolls
        joined = " | ".join(kept)
        self.assertNotIn("number 8 ", joined + " ")  # middle was evicted

    def test_format_event_states_totals(self):
        wm.start("Cozy - YouTube")
        for i in range(30):
            wm.note_heard("spoken sentence number " + str(i))
        ev = wm.stop()
        text = wm.format_event(ev)
        self.assertIn("Heard: kept 30 of 30", text)
        self.assertIn("spoken sentence number 0", text)   # head sampled
        self.assertIn("... 19 more ...", text)            # gap named
        self.assertIn("spoken sentence number 29", text)  # tail sampled

    def test_looks_keep_head_when_rolling(self):
        wm.start("Cozy - YouTube")
        a = "The red fox crosses the frozen yard at dusk, step "
        b = "A copper kettle sings beside the open window, beat "
        for i in range(50):
            wm.note((a if i % 2 == 0 else b) + str(i))
        ev = wm.stop()
        kept = [lk["text"] for lk in ev["looks"]]
        self.assertEqual(len(kept), wm.MAX_LOOKS)
        self.assertIn("step 0", kept[0])      # the first look survives
        self.assertIn("beat 49", kept[-1])    # newest still arrives
