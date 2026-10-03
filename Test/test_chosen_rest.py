"""Chosen rest must affect wake state, not merely produce a spoken intention."""
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import waking_mind as mind


class ChosenRestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = patch.object(mind, 'REST_PATH', Path(temp.name) / 'rest.json')
        target.start()
        self.addCleanup(target.stop)
        import recovery_memory
        recovery_target = patch.object(recovery_memory, 'PATH', Path(temp.name) / 'recovery.sqlite3')
        recovery_target.start()
        self.addCleanup(recovery_target.stop)
        old = dict(mind._env)
        sound = dict(mind._last_sound)
        self.addCleanup(lambda: mind._env.update(old))
        self.addCleanup(lambda: mind._last_sound.update(sound))
        mind._env.update(asleep=False, chosen_until=0, dark_since=0, quiet_since=0)

    def test_lit_room_rest_then_expiry(self):
        with patch.object(mind.time, 'time', return_value=1000):
            state = mind.request_rest(2, 'finished an activity')
        self.assertEqual(state['chosen_until'], 1120)
        mind.note_light(100, now=1001)
        self.assertTrue(mind.env_sleep_tick(now=1002))
        self.assertTrue(mind.is_asleep({}))
        self.assertFalse(mind.env_sleep_tick(now=1120))

    def test_human_interrupts_chosen_rest(self):
        mind.request_rest(10)
        mind.note_activity()
        self.assertFalse(mind.is_asleep({}))
        self.assertEqual(mind.env_snapshot()['chosen_until'], 0)

    def test_invalid_duration_does_not_change_state(self):
        for value in (0, 121, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                mind.request_rest(value)
        self.assertFalse(mind.is_asleep({}))

    def test_chosen_rest_restores_and_wake_persists(self):
        mind.request_rest(10, 'continue later')
        mind._env.update(asleep=False, chosen_until=0, asleep_at=0)
        mind._rest_loaded_path = None
        self.assertTrue(mind.env_snapshot()['asleep'])
        mind.note_activity()
        mind._rest_loaded_path = None
        self.assertFalse(mind.env_snapshot()['asleep'])

    def test_failed_save_does_not_claim_rest(self):
        with patch.object(mind, '_save_rest', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                mind.request_rest(10)
        self.assertFalse(mind.env_snapshot()['asleep'])

    def test_renderer_receives_chosen_rest_then_wake(self):
        with patch.object(mind.time, 'time', return_value=1000):
            mind.request_rest(2, 'recover after effort')
            packet = mind.renderer_rest()
        self.assertEqual(packet['reason'], 'chosen_rest')
        self.assertEqual(packet['source'], 'astra_choice')
        self.assertEqual(packet['until'], 1120)
        with patch.object(mind.time, 'time', return_value=1120):
            self.assertIsNone(mind.renderer_rest())
        mind.note_activity()
        self.assertIsNone(mind.renderer_rest())

    def test_thermal_rest_has_priority_and_environment_has_distinct_source(self):
        mind.request_rest(2)
        thermal = {'reason':'exhaustion','since':1000}
        self.assertEqual(mind.renderer_rest(thermal), thermal)
        mind.note_activity()
        mind._env.update(asleep=True, asleep_at=1000, chosen_until=0)
        self.assertEqual(mind.renderer_rest()['source'], 'body_automatic')
        self.assertEqual(mind.renderer_rest()['reason'], 'environment')

    def test_renderer_resumes_saved_rest_without_a_new_command(self):
        mind.request_rest(2)
        first = mind.renderer_rest()
        mind._env.update(asleep=False, chosen_until=0, asleep_at=0)
        mind._rest_loaded_path = None
        self.assertEqual(mind.renderer_rest(), first)

    def test_native_rest_receipt_does_not_claim_body_completion(self):
        import daily_tools
        result = daily_tools.execute('rest', {'minutes': 1, 'reason': 'recover'})
        self.assertTrue(result['asleep'])
        self.assertEqual(result['renderer_request']['reason'], 'chosen_rest')
        self.assertFalse(result['body_confirmed'])
        self.assertIn('read_body', result['verification'])


if __name__ == '__main__':
    unittest.main()
