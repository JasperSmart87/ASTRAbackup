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



def test_world_body_report_on_the_body_packet_makes_the_world_live(monkeypatch, tmp_path):
    """The world tool's liveness follows the body feed: a body packet carrying
    world_body updates the world body report under the same publisher."""
    import app as _app, body_telemetry, interoception, world_state
    monkeypatch.setattr(world_state, 'PATH', tmp_path / 'world.sqlite3')
    monkeypatch.setattr(body_telemetry, '_lease', (None, 0))
    monkeypatch.setattr(interoception, 'record', lambda snapshot: {'recorded': True})
    client = _app.app.test_client()
    packet = {'publisher': {'id': 'page-1'}, 'bodySchema': {'measurementVersion': body_telemetry.MEASUREMENT_VERSION},
              'world_body': {'publisher': {'id': 'page-1'}, 'position': [0.5, 0.2], 'visible': ['ball'],
                             'gaze_error_degrees': {'ball': 4.0}, 'attention': 'ball', 'rendered': {}, 'action_sources': []}}
    r = client.post('/vessel/interoception', json=packet)
    assert r.status_code == 200 and r.get_json().get('ok') is not False
    snap = world_state.snapshot()
    assert snap['body_live'] is True and snap['publisher_id'] == 'page-1'
    ball = next(o for o in snap['objects'] if o['id'] == 'ball')
    assert ball['visible'] is True and ball['gaze_error_degrees'] == 4.0 and ball['focused'] is True
    # a report under a different publisher than the admitted packet is ignored
    other = dict(packet, world_body=dict(packet['world_body'], publisher={'id': 'page-2'}, position=[9.0, 9.0]))
    client.post('/vessel/interoception', json=other)
    assert world_state._BODY['position'] == [0.5, 0.2] and world_state._BODY['publisher_id'] == 'page-1'   # the foreign report did not take
