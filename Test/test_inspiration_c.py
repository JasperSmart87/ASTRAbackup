"""Inspiration stage C (22 Oct 2026): notebook-step facts and parking, held questions resting, satiation topics, solo
titles into the topic store. Everything runs on temp paths; nothing here touches her files."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import activities  # noqa: E402
import body_curiosity  # noqa: E402
import inspiration_steps  # noqa: E402
import inspiration_topics  # noqa: E402
import questions_rest  # noqa: E402
import solo_choice  # noqa: E402

BANNED = re.compile(r"\bI want\b|true for me|\byou should\b|^(?:Go|Do|Try|Paint|Write|Pick|Choose)\b", re.I | re.M)
NOW = time.mktime((2026, 10, 22, 18, 0, 0, 0, 0, -1))


def _row(at, ref, rev, ok=True):
    return {'at': at, 'origin': solo_choice.CONT, '_ref': ref, '_rev': rev,
            'receipts': [{'tool': 'activity', 'success': ok}]}


def _parse(row):
    return {'at': row['at'], 'kind': 'cont', 'ref': row.get('_ref'), 'rev': row.get('_rev'), 'title': '', 'family': None}


ITEM = {'id': 'act-1', 'title': 'gradient study', 'revision': 4, 'next_step': 'blend the top band'}


class _Temp(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(solo_choice, 'parse_turn', _parse),
                  mock.patch.object(activities, 'PARK_PATH', type(activities.PARK_PATH)(self.d / 'park.json')),
                  mock.patch.object(inspiration_steps, 'RESTORE_PATH', self.d / 'park_restore.jsonl'),
                  mock.patch.dict(os.environ, {'ASTRA_ACTIVITY_PARK': '1'})]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()


class TestSteps(_Temp):
    def test_three_acted_turns_give_a_fact(self):
        rows = [_row(NOW - 600 * k, 'act-1', 4) for k in range(1, 4)]
        line = inspiration_steps.fact_line(ITEM, NOW, rows)
        self.assertIn('acted on in 3 quiet turns', line)
        self.assertIn('revision 4', line)
        self.assertFalse(BANNED.search(line))

    def test_two_turns_or_failed_receipts_give_nothing(self):
        rows = [_row(NOW - 600, 'act-1', 4), _row(NOW - 1200, 'act-1', 4), _row(NOW - 1800, 'act-1', 4, ok=False)]
        self.assertEqual(inspiration_steps.fact_line(ITEM, NOW, rows), '')
        self.assertEqual(inspiration_steps.facts_block([ITEM], NOW, rows), '')

    def test_another_revision_breaks_the_run(self):
        rows = [_row(NOW - 600, 'act-1', 4), _row(NOW - 1200, 'act-1', 4), _row(NOW - 1800, 'act-1', 3),
                _row(NOW - 2400, 'act-1', 4), _row(NOW - 3000, 'act-1', 4)]
        self.assertEqual(inspiration_steps.acted(ITEM, NOW, rows)[0], 2)

    def test_other_activities_in_between_do_not_break_it(self):
        rows = [_row(NOW - 600 * k, 'act-1' if k % 2 else 'act-2', 4) for k in range(1, 8)]
        self.assertEqual(inspiration_steps.acted(ITEM, NOW, rows)[0], 4)

    def test_switch_off_gives_old_behaviour(self):
        rows = [_row(NOW - 600 * k, 'act-1', 4) for k in range(1, 9)]
        with mock.patch.dict(os.environ, {'ASTRA_INSPIRE_STEPS': '0'}):
            self.assertEqual(inspiration_steps.facts_block([ITEM], NOW, rows), '')
            self.assertEqual(inspiration_steps.park_unmoved([ITEM], NOW, rows), [])
        self.assertFalse(activities.PARK_PATH.exists())

    def test_park_needs_activity_park(self):
        rows = [_row(NOW - 600 * k, 'act-1', 4) for k in range(1, 9)]
        with mock.patch.dict(os.environ, {'ASTRA_ACTIVITY_PARK': '0'}):
            self.assertEqual(inspiration_steps.park_unmoved([ITEM], NOW, rows), [])

    def test_park_sets_aside_restorably_and_never_edits(self):
        item = dict(ITEM)
        before = json.dumps(item, sort_keys=True)
        rows = [_row(NOW - 600 * k, 'act-1', 4) for k in range(1, 6)]
        self.assertEqual(inspiration_steps.park_unmoved([item], NOW, rows), ['act-1'])
        self.assertEqual(json.dumps(item, sort_keys=True), before)
        book = activities.park_book()
        self.assertTrue(activities.is_parked(item, book))
        self.assertEqual(book['act-1']['by'], 'ASTRA_INSPIRE_STEPS')
        note = json.loads(inspiration_steps.RESTORE_PATH.read_text().splitlines()[0])
        self.assertEqual(note['id'], 'act-1')
        self.assertIsNone(note['park_entry_before'])
        self.assertFalse(BANNED.search(book['act-1']['reason']))
        # a saved change brings it back by itself
        self.assertFalse(activities.is_parked(dict(item, revision=5), activities.park_book()))
        # and unpark puts the book back as it was
        self.assertTrue(inspiration_steps.unpark('act-1'))
        self.assertNotIn('act-1', activities.park_book())

    def test_four_turns_do_not_park(self):
        rows = [_row(NOW - 600 * k, 'act-1', 4) for k in range(1, 5)]
        self.assertEqual(inspiration_steps.park_unmoved([ITEM], NOW, rows), [])


def _q(qid, age_h, status='open', verdict='unchecked', depth=0):
    return {'id': qid, 'born': NOW - age_h * 3600, 'status': status, 'verdict': verdict, 'depth': depth,
            'text': f'does the fan speed follow load ({qid})?'}


class TestQuestions(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.state = self.d / 'body_questions.json'

    def test_old_and_unfalsifiable_rest_with_restore_notes(self):
        qs = [_q('a', 80), _q('b', 5), _q('c', 2, verdict='unfalsifiable'), _q('d', 200, status='answered')]
        n = questions_rest.rest_old(qs, self.state, NOW)
        self.assertEqual(n, 2)
        self.assertEqual(len(qs), 4)                    # nothing deleted
        by = {q['id']: q for q in qs}
        self.assertEqual(by['a']['status'], 'rested')
        self.assertIn('72 h', by['a']['rested_for'])
        self.assertEqual(by['c']['status'], 'rested')
        self.assertEqual(by['b']['status'], 'open')
        self.assertEqual(by['d']['status'], 'answered')
        notes = (self.d / questions_rest.RESTORE_NAME).read_text().splitlines()
        self.assertEqual(len(notes), 2)
        for q in qs:
            self.assertFalse(BANNED.search(str(q.get('rested_for') or '')))
        self.assertTrue(questions_rest.restore('a', qs, self.state))
        self.assertEqual(by['a']['status'], 'open')
        self.assertEqual(len(qs), 4)

    def test_switch_off_rests_nothing(self):
        qs = [_q('a', 300)]
        with mock.patch.dict(os.environ, {'ASTRA_INSPIRE_QUESTIONS': '0'}):
            self.assertEqual(questions_rest.rest_old(qs, self.state, NOW), 0)
        self.assertEqual(qs[0]['status'], 'open')

    def test_open_questions_frees_the_pool(self):
        qs = [_q(f'q{i}', 100 + i) for i in range(7)] + [_q('new', 1)]
        with mock.patch.object(body_curiosity, 'STATE_PATH', self.state):
            self.state.write_text(json.dumps(qs))
            with mock.patch.object(questions_rest.time, 'time', return_value=NOW):
                open_ids = [q['id'] for q in body_curiosity.open_questions()]
            self.assertEqual(open_ids, ['new'])
            saved = json.loads(self.state.read_text())
        self.assertEqual(len(saved), 8)
        self.assertEqual(sum(q['status'] == 'rested' for q in saved), 7)


class TestTopics(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(inspiration_topics, 'STATE', type(inspiration_topics.STATE)(self.d / 't.json'))
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_satiation_topic_line(self):
        item = {'id': 'x', 'title': 'lighthouse at dusk', 'purpose': 'lighthouse light', 'revision': 1}
        with mock.patch.object(solo_choice, '_topic', return_value=0.9):
            on = solo_choice.facts_quiet([item], NOW, [], True, False)
        with mock.patch.object(solo_choice, '_topic', return_value=0.9), \
                mock.patch.dict(os.environ, {'ASTRA_INSPIRE_SATIATION_TOPICS': '0'}):
            off = solo_choice.facts_quiet([item], NOW, [], True, False)
        self.assertIn('its subject came up across my recent paintings', on)
        self.assertNotIn('its subject came up', off)
        self.assertFalse(BANNED.search(on))

    def test_solo_title_fed_into_store(self):
        import paint_intent
        with mock.patch.object(inspiration_topics, 'note') as note:
            paint_intent._note_solo_title({'args': ['800', '600', 'harbour', 'fog']}, 'a quiet harbour in fog')
        self.assertTrue(note.called)
        self.assertIn('harbour fog', note.call_args[0][0])
        self.assertEqual(note.call_args[0][1], 'solo paint')

    def test_untitled_open_feeds_nothing(self):
        import paint_intent
        with mock.patch.object(inspiration_topics, 'note') as note:
            paint_intent._note_solo_title({'args': ['800', '600']}, '')
        self.assertFalse(note.called)


if __name__ == '__main__':
    unittest.main()
