"""ASTRA_PAD_LATE_ANSWER: tell her at once when the body page has not responded (Astra, 16-17 Nov 2026)."""
import os, sys, unittest

sys.path.insert(0, sys.argv.pop(1) if (len(sys.argv) > 1 and not sys.argv[1].startswith('-')) else '.')
for k in list(os.environ):
    if k.startswith('ASTRA_'):
        del os.environ[k]
import pad_wait


class LateAnswer(unittest.TestCase):
    def tearDown(self):
        for k in list(os.environ):
            if k.startswith('ASTRA_'):
                del os.environ[k]

    def _pending(self, **extra):
        res = {
            'queued': True,
            'completed': False,
            'outcome': None,
            'completion_status': 'pending',
            'command': {'command_id': 'cmd-1', 'action': 'pad'},
            'text': 'Requested pad pad. Inspect the live world to check the result.',
        }
        res.update(extra)
        return res

    def test_off_is_unchanged(self):
        r = self._pending()
        self.assertIs(pad_wait.late_answer(r, clock=lambda: 0), r)

    def test_on_tells_at_once_with_time(self):
        os.environ['ASTRA_PAD_LATE_ANSWER'] = '1'
        r = pad_wait.late_answer(self._pending(), clock=lambda: 1_752_000_000)  # a fixed epoch
        self.assertTrue(r.get('_told_now'))
        self.assertFalse(r.get('ended'))
        self.assertIn('Body page not responding as of', r['text'])
        self.assertIn('The command was not re-sent', r['text'])
        # local time of that epoch; we only require the phrase and a clock time
        self.assertRegex(r['text'], r'as of \d{2}:\d{2}:\d{2}')

    def test_does_not_fire_when_the_body_already_answered(self):
        os.environ['ASTRA_PAD_LATE_ANSWER'] = '1'
        r = self._pending(outcome='done', body_result={'said': 'arrived at bed'})
        self.assertIs(pad_wait.late_answer(r, clock=lambda: 0), r)

    def test_run_returns_at_once_and_does_not_wait(self):
        os.environ['ASTRA_PAD_LATE_ANSWER'] = '1'
        slept = []
        def send(_inputs):
            return self._pending()
        out = pad_wait.run(send, 'go bed', sleep=lambda s: slept.append(s), clock=lambda: 1_752_000_000)
        self.assertEqual(slept, [], 'must not keep waiting after the immediate notice')
        self.assertIn('Body page not responding as of', out['text'])
        self.assertNotIn('_told_now', out)

    def test_run_off_does_not_add_the_immediate_notice(self):
        slept = []
        def send(_inputs):
            return self._pending()
        out = pad_wait.run(send, 'go bed', sleep=lambda s: slept.append(s), clock=lambda: 1_752_000_000)
        self.assertNotIn('Body page not responding as of', out.get('text') or '')
        self.assertIsNone(out.get('_told_now'))


if __name__ == '__main__':
    unittest.main()
