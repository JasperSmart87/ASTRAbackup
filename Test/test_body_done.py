import os, sys, json, tempfile, unittest
sys.path.insert(0, sys.argv.pop(1))
for k in list(os.environ):
    if k.startswith('ASTRA_'): del os.environ[k]
import body_done, pad_words, body_pad, pad_wait, world_state

ROOM = {'things': [{'id': 'tree4', 'distance_m': 3.1}, {'id': 'tree1', 'distance_m': 5.0},
                   {'id': 'bed', 'distance_m': 2.0}, {'id': 'crystal2', 'distance_m': 4.0}]}

class Base(unittest.TestCase):
    def tearDown(self):
        for k in list(os.environ):
            if k.startswith('ASTRA_'): del os.environ[k]
    def on(self): os.environ['ASTRA_BODY_DONE_FAILED'] = '1'

class Verdict(Base):
    def test_words(self):
        V = body_done.verdict
        self.assertEqual(V({'outcome': 'done', 'completion_status': 'completed', 'body_result': {'said': 'R3: looking'}})[0], 'done')
        self.assertEqual(V({'queued': False, 'text': 'Nothing was sent: x'})[0], 'failed')
        self.assertEqual(V({'completion_status': 'rejected', 'outcome': 'refused'})[0], 'failed')
        self.assertTrue(V({'text': 'goal set: bed, the body walks there', 'outcome': 'done'})[1].startswith('not done yet'))
        self.assertEqual(V({'waited_s': 30, 'ended': True, 'end_events': [{'event': 'touch', 'text': 'touched bed'}]}), ('done', 'done: touched bed'))
        self.assertEqual(V({'waited_s': 3, 'ended': True, 'end_events': [{'event': 'blocked', 'text': 'no route to bed'}]})[0], 'failed')
        self.assertEqual(V({'waited_s': 30, 'ended': False, 'end_events': [{'event': 'arrived', 'text': 'at bed'}]})[0], 'not done')
        self.assertEqual(V({'outcome': None, 'text': 'no answer from the body page'})[0], 'not done')
        self.assertIn('tell me which', V({'ambiguous': True, 'ambiguity': "'tree' fits more than one thing: tree4, tree1"})[1])
    def test_finish_switch(self):
        r = {'queued': False, 'text': 'body not live'}
        self.assertIs(body_done.finish(r), r)
        self.on(); f = body_done.finish(r)
        self.assertEqual((f['result'], f['ok'], f['details']), ('failed', False, 'body not live'))
        self.assertTrue(f['text'].startswith('failed: '))
        g = body_done.finish({'text': 'goal set: bed', 'outcome': 'done'})
        self.assertEqual(g['result'], 'not done'); self.assertNotIn('ok', g)   # still going is not a failure
        self.assertIs(body_pad.finish(r)['result'], 'failed')
    def test_mark_outcome(self):
        base = {'completion_status': 'completed', 'outcome': 'arrived'}
        self.assertNotIn('verdict', world_state._bd_mark(dict(base)))
        self.on()
        self.assertEqual(world_state._bd_mark(dict(base))['verdict'], 'done')
        self.assertEqual(world_state._bd_mark({'completion_status': 'rejected', 'outcome': 'refused'})['verdict'], 'failed')
        self.assertEqual(world_state._bd_mark({'completion_status': 'pending'})['verdict'], 'not done')

class Resolve(Base):
    def test_guess_off_pause_on(self):
        self.assertEqual(pad_words.resolve('tree', ROOM), ('tree4', 'starts with'))
        self.on()
        got, why = pad_words.resolve('tree', ROOM)
        self.assertIsNone(got); self.assertIn('tree4 (3.1 m), tree1 (5.0 m)', why)
        self.assertEqual(pad_words.take_ambiguity(), why); self.assertIsNone(pad_words.take_ambiguity())
        self.assertEqual(pad_words.resolve('crys', ROOM), ('crystal2', 'starts with'))   # one fit: no pause
        self.assertEqual(pad_words.resolve('tree4', ROOM), ('tree4', 'exact'))

class PadSend(Base):
    def setUp(self):
        self.sent = []
        self._room, self._send = pad_words._room, body_pad._pw_send
        pad_words._room = lambda room=None: ROOM
        body_pad._pw_send = lambda op: (self.sent.append(op) or {'queued': True, 'outcome': 'done', 'text': 'goal set: ' + str(op.get('goal'))})
        os.environ['ASTRA_PAD_NAME_MAP'] = '1'; os.environ['ASTRA_PAD_GOAL_WORDS'] = '1'; os.environ['ASTRA_BODY_PAD'] = '1'
    def tearDown(self):
        pad_words._room, body_pad._pw_send = self._room, self._send; super().tearDown()
    def test_ambiguous_nothing_sent(self):
        self.on()
        r = body_pad.world_pad('go tree')
        self.assertTrue(r.get('ambiguous'), r); self.assertEqual(self.sent, [])
        f = body_pad.finish(r); self.assertTrue(f['text'].startswith('not done:')); self.assertIn('tell me which', f['text'])
        r2 = body_pad.world_pad('go bed')
        self.assertEqual(len(self.sent), 1); self.assertFalse(r2.get('ambiguous'))
    def test_off_still_guesses(self):
        body_pad.world_pad('go tree'); self.assertEqual(len(self.sent), 1)

class Wait(Base):
    def test_end_events(self):
        self.on()
        d = tempfile.mkdtemp(); p = os.path.join(d, 'pad.jsonl'); open(p, 'w').close()
        old = body_pad.log_path; body_pad.log_path = lambda: p
        def send(inputs):
            with open(p, 'a') as f:
                f.write(json.dumps({'kind': 'event', 'event': 'touch', 'text': 'touched bed'}) + '\n')
            return {'queued': True, 'outcome': 'done', 'text': 'goal set: bed, then touch'}
        t = [0.0]
        try:
            r = pad_wait.run(send, 'go bed and touch', sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        finally:
            body_pad.log_path = old
        self.assertTrue(r['ended']); self.assertEqual(body_done.finish(r)['text'], 'done: touched bed')

if __name__ == '__main__':
    unittest.main()
