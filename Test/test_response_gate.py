"""Mic-turn gating against recent playback, without a model or live stores."""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from participant import Participant  # noqa: E402


class ResponseGate(unittest.TestCase):
    def setUp(self):
        self.clock = patch('participant.time.time', return_value=100.0)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.p = Participant()

    def test_matched_direct_address_in_video_is_not_an_address(self):
        line = 'Astra, can you explain this chart?'
        self.assertEqual(self.p.should_respond(
            line, playback=[{'text': line, 'at': 98.0, 'kind': 'transcript'}]), 'NO')

    def test_direct_address_without_match_still_passes(self):
        self.assertEqual(self.p.should_respond(
            'Astra, can you explain this chart?',
            playback=[{'text': 'The narrator is describing a forest.', 'at': 99.0}]), 'YES')

    def test_ordinary_followup_needs_no_wake_word(self):
        self.assertEqual(self.p.should_respond('Can you explain that part?'), 'YES')

    def test_recent_video_audio_is_not_an_address(self):
        line = 'Welcome back to the channel, today we will explore the forest.'
        self.assertEqual(self.p.should_respond(
            line, playback=[{'text': line, 'at': 98.0, 'kind': 'transcript'}]), 'NO')

    def test_delayed_watch_caption_is_still_echo_evidence(self):
        line = 'Welcome back to the channel, today we will explore the forest.'
        self.assertEqual(self.p.should_respond(
            line, watch_active=True,
            playback=[{'text': line, 'at': 75.0, 'kind': 'transcript'}]), 'NO')
        self.assertEqual(self.p.should_respond(
            line, watch_active=False,
            playback=[{'text': line, 'at': 75.0, 'kind': 'transcript'}]), 'YES')

    def test_video_signoff_cannot_exit(self):
        line = 'Goodbye everybody and thanks for watching.'
        self.assertEqual(self.p.should_respond(
            line, playback=[{'text': line, 'at': 98.0, 'kind': 'transcript'}]), 'NO')
        # Even if Watch missed it, incidental goodbye is never shutdown.
        self.assertEqual(self.p.should_respond(line), 'YES')

    def test_own_tts_echo_after_cooldown_is_not_an_address(self):
        line = 'I can tell you what I noticed in the room.'
        self.assertEqual(self.p.should_respond(
            line, own_speech=[{'text': line, 'at': 97.0}]), 'NO')

    def test_short_played_tts_line_is_filtered_but_distinct_barge_in_passes(self):
        self.p.note_own_playback('I am here', at=99.0)
        self.assertEqual(self.p.should_respond('I am here'), 'NO')
        self.assertEqual(self.p.should_respond('Astra, please explain that'), 'YES')

    def test_long_played_tts_line_survives_extended_playback_delay(self):
        line = 'I can tell you what I noticed in the room.'
        self.p.note_own_playback(line, at=80.0)
        self.assertEqual(self.p.should_respond(line), 'NO')

    def test_stale_or_unrelated_playback_does_not_suppress_speech(self):
        line = 'Can you explain that part?'
        for reference in ({'text': line, 'at': 80.0},
                          {'text': 'The weather looks entirely different today.', 'at': 99.0}):
            with self.subTest(reference=reference):
                self.assertEqual(self.p.should_respond(line, playback=[reference]), 'YES')

    def test_short_common_phrase_is_not_confident_echo(self):
        self.assertEqual(self.p.should_respond(
            'Can you help?', playback=[{'text': 'Can you help?', 'at': 99.0}]), 'YES')

    def test_exit_must_be_standalone_command(self):
        for line in ('Astra, goodbye', 'Astra, please go to sleep', 'Astra stop'):
            with self.subTest(line=line):
                self.assertEqual(self.p.should_respond(line), 'EXIT')
        for line in ('goodbye', 'please stop', 'please stop the video',
                     'Astra, stop the video', 'She said goodbye to her friend.',
                     'I want to stop and think about that'):
            with self.subTest(line=line):
                self.assertEqual(self.p.should_respond(line), 'YES')

    def test_short_video_phrase_inside_long_request_does_not_suppress(self):
        self.assertEqual(self.p.should_respond(
            'The video says welcome to the channel but can you explain the chart?',
            playback=[{'text': 'welcome to the channel but can', 'at': 99.0}]), 'YES')

    def test_matched_video_exit_command_cannot_exit(self):
        line = 'Astra, please go to sleep'
        self.assertEqual(self.p.should_respond(
            line, playback=[{'text': line, 'at': 99.0}]), 'NO')

    def test_short_matched_video_exit_cannot_exit(self):
        self.assertEqual(self.p.should_respond(
            'Astra stop', playback=[{'text': 'Astra stop', 'at': 99.0}]), 'NO')

    def test_watch_active_withholds_exit_even_if_audio_match_is_missing(self):
        self.assertEqual(self.p.should_respond('Astra stop', watch_active=True), 'NO')

    def test_quoting_video_then_asking_a_new_question_is_not_echo(self):
        self.assertEqual(self.p.should_respond(
            'The video said Astra can you explain this chart, but what does the next graph show?',
            playback=[{'text': 'Astra can you explain this chart', 'at': 99.0}]), 'YES')

    def test_exit_address_follows_configured_name(self):
        p = Participant(wake_name='Nova')
        self.assertEqual(p.should_respond('Nova, please stop'), 'EXIT')
        self.assertEqual(p.should_respond('Astra, please stop'), 'YES')

    def test_recent_heard_evidence_is_bounded_read_only(self):
        import watch_memory
        session = {'heard': [{'text': 'first', 'at': 98.0, 'kind': 'transcript'},
                             {'text': 'second', 'at': 99.0, 'kind': 'transcript'}]}
        with patch.object(watch_memory, '_session', session):
            self.assertEqual(watch_memory.recent_heard_evidence(limit=1),
                             [{'text': 'second', 'at': 99.0, 'kind': 'transcript'}])
        self.assertEqual(session['heard'][1]['text'], 'second')


if __name__ == '__main__':
    unittest.main()
