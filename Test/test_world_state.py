import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import world_state


class WorldStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        target = patch.object(world_state, 'PATH', Path(self.temp.name)/'world.sqlite3')
        target.start()
        self.addCleanup(target.stop)
        self.original_body = dict(world_state._BODY)
        world_state._BODY.clear()
        self.addCleanup(self.restore_body)

    def restore_body(self):
        world_state._BODY.clear()
        world_state._BODY.update(self.original_body)

    def see(self, position=(1.15, .4), attention='ball'):
        world_state.observe({'position': list(position), 'visible': ['ball', 'palette'],
                             'attention': attention, 'rendered': {'ball': 0}})

    def test_body_absence_distance_and_attention_block_changes(self):
        for setup, message in [(lambda: None, 'not live'),
                               (lambda: self.see((4, 4)), 'out of reach'),
                               (lambda: self.see(attention='palette'), 'Look at')]:
            setup()
            with self.assertRaisesRegex(ValueError, message):
                world_state.apply_colour('ball', 'blue', 0)
            self.assertEqual(world_state.entities()[0]['revision'], 0)
        self.see()
        with patch('world_state.time.time', return_value=world_state._BODY['at'] + 6):
            with self.assertRaisesRegex(ValueError, 'not live'):
                world_state.apply_colour('ball', 'blue', 0)

    def test_saved_edit_event_and_renderer_ack_are_separate(self):
        self.see()
        result = world_state.apply_colour('ball', 'blue', 0)
        self.assertTrue(result['saved'])
        self.assertFalse(result['rendered'])
        self.assertEqual(world_state.snapshot()['objects'][0]['rendered_revision'], 0)
        with world_state.database() as db:
            event = json.loads(db.execute('SELECT data FROM events').fetchone()[0])
        self.assertEqual(event['before']['colour'], 'brown')
        self.assertEqual(event['after']['colour'], 'blue')
        world_state._BODY.clear()  # A fresh process has no live renderer.
        self.assertEqual(world_state.entities()[0]['colour'], 'blue')
        self.assertFalse(world_state.snapshot()['body_live'])
        self.see()
        with self.assertRaisesRegex(ValueError, 'changed'):
            world_state.apply_colour('ball', 'green', 0)
        self.assertEqual(world_state.entities()[0]['revision'], 1)

    def test_invalid_telemetry_cannot_replace_live_evidence(self):
        self.see()
        before = dict(world_state._BODY)
        with self.assertRaises(ValueError):
            world_state.observe({'position': [float('nan'), 0]})
        self.assertEqual(world_state._BODY, before)

    def test_already_near_is_not_reported_as_executed_movement(self):
        self.see()
        with patch('urllib.request.urlopen', side_effect=AssertionError('No movement needed')):
            result = world_state.command('approach', 'ball')
        self.assertFalse(result['queued'])
        self.assertFalse(result['completed'])
        self.assertTrue(result['already_in_reach'])

    def test_missing_revision_cannot_change_an_object(self):
        self.see()
        with self.assertRaisesRegex(ValueError, 'Supply the integer revision'):
            world_state.apply_colour('ball', 'blue', None)
        self.assertEqual(world_state.entities()[0]['revision'], 0)
