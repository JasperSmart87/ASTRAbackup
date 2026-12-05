"""Wren, 1 Dec 2026: ASTRA_PAD_RUNNING_GUARD - a command the body page has started is never re-sent (the re-send stopped
her 'go ball' walk every ~35 s, 16:29-16:36 GMT), and the 30 s no-answer line says it is still running."""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import body_pad  # noqa: E402

T0 = 1_796_142_588.0
CMD = {'command_id': 'c-9', 'requested_at': T0, 'action': 'pad', 'target': 'pad', 'payload': {'op': 'pad', 'words': 'go ball'}}


def fake_ws(rows, outcome=None):
    ws = types.SimpleNamespace()
    ws.body_history = lambda limit=8, command_id=None, since=0, publisher_id=None: [r for r in rows if r.get('command_id') == command_id]
    ws.wait_body_receipt = lambda s: None
    ws.command_outcome = lambda cmd: outcome or {'completion_status': 'pending', 'dispatched_at': T0 + 2}
    ws.pad_answer_s = lambda: 30.0
    return ws


class Clock:
    def __init__(self, t, step=5.0):
        self.t, self.step = t, step

    def __call__(self):
        self.t += self.step
        return self.t


class RunningGuard(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        for k in ('ASTRA_PAD_RUNNING_GUARD', 'ASTRA_PAD_LATE_RESEND', 'ASTRA_PAD_LATE_WINDOW_S', 'ASTRA_PAD_NO_ANSWER'):
            os.environ.pop(k, None)
        os.environ['ASTRA_PAD_LATE_WINDOW_S'] = '60'

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def _loop(self, rows):
        sent = []
        with mock.patch.dict(sys.modules, {'world_state': fake_ws(rows)}), \
                mock.patch.object(body_pad, 'resend_once_to_body_driver', side_effect=lambda c: sent.append(c) or {'resent': True, 'at': T0 + 30}), \
                mock.patch.object(body_pad, '_late_add', lambda *a, **k: None):
            with body_pad._LATE_LOCK:
                body_pad._LATE['threads'] += 1
            fact = body_pad._late_loop(dict(CMD), 'go ball', sleep=lambda s: None, clock=Clock(T0))
        return sent, fact

    def test_started_command_is_not_resent(self):
        rows = [{'command_id': 'c-9', 'at': T0 + 2, 'outcome': 'started', 'said': 'starting: go ball'}]
        sent, fact = self._loop(rows)
        self.assertEqual(sent, [])
        self.assertIn('It was not resent' if body_pad.late_times_on() else 'it was not resent', fact)
        self.assertIn('still running, not lost', fact)

    def test_never_taken_up_is_still_resent_once(self):
        sent, _ = self._loop([{'command_id': 'c-9', 'at': T0 + 1, 'outcome': 'dispatched'}])
        self.assertEqual(len(sent), 1)

    def test_switch_off_restores_old_resend(self):
        os.environ['ASTRA_PAD_RUNNING_GUARD'] = '0'
        sent, _ = self._loop([{'command_id': 'c-9', 'at': T0 + 2, 'outcome': 'started', 'said': 'starting: go ball'}])
        self.assertEqual(len(sent), 1)

    def test_started_at_ignores_other_commands(self):
        rows = [{'command_id': 'c-8', 'at': T0 + 2, 'outcome': 'started'},
                {'command_id': 'c-9', 'at': T0 + 3, 'outcome': 'unseen', 'said': 'Starting: go ball'}]
        with mock.patch.dict(sys.modules, {'world_state': fake_ws(rows)}):
            self.assertEqual(body_pad.started_at(CMD), T0 + 3)
            self.assertIsNone(body_pad.started_at({'command_id': 'c-7', 'requested_at': T0}))
            self.assertIsNone(body_pad.started_at({}))

    def test_no_answer_line_says_still_running(self):
        os.environ['ASTRA_PAD_NO_ANSWER'] = '1'
        rows = [{'command_id': 'c-9', 'at': T0 + 2, 'outcome': 'started', 'said': 'starting: go ball'}]
        res = {'queued': True, 'outcome': None, 'command': dict(CMD)}
        with mock.patch.dict(sys.modules, {'world_state': fake_ws(rows)}), \
                mock.patch.object(body_pad, 'late_watch', return_value=False), \
                mock.patch.object(body_pad, '_run_fact', return_value=''):
            line = body_pad._no_answer(res, 'go ball')
        self.assertIn('started it at', line)
        self.assertIn('still running', line)
        self.assertIn('would stop it', line)
        self.assertNotIn('no answer from the body page', line)

    def test_no_answer_line_unchanged_when_not_started(self):
        os.environ['ASTRA_PAD_NO_ANSWER'] = '1'
        res = {'queued': True, 'outcome': None, 'command': dict(CMD)}
        with mock.patch.dict(sys.modules, {'world_state': fake_ws([])}), \
                mock.patch.object(body_pad, 'late_watch', return_value=False), \
                mock.patch.object(body_pad, '_run_fact', return_value=''):
            line = body_pad._no_answer(res, 'go ball')
        self.assertTrue(line.startswith('no answer from the body page within'))


if __name__ == '__main__':
    unittest.main()
