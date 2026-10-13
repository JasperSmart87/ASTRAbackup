"""Exercise continuity with disposable state and no model or device access."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import activities
import activity_review


class ActivityReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(activities, 'PATH', Path(temp.name) / 'activities.sqlite3')
        override.start()
        self.addCleanup(override.stop)
        self.lock = threading.Lock()

    def create(self, **kwargs):
        return activities.create('Study the room', 'Follow a question',
                                 next_step='Inspect current evidence', **kwargs)

    def test_tool_preserves_initial_intention_and_defer_time(self):
        with patch('activities.time.time', return_value=1000):
            item = json.loads(activities.tool(action='create', title='Question', purpose='Learn',
                notebook='Initial observation', next_step='Read again', review_after_minutes=5))
        self.assertEqual(item['notebook'], 'Initial observation')
        self.assertEqual(item['review_at'], 1300)
        self.assertEqual(item['next_step'], 'Read again')
        deferred = json.loads(activities.tool(action='pause', identity=item['id'], revision=1,
                                              review_after_minutes=10))
        self.assertIsNotNone(deferred['review_at'])

    def test_review_context_excludes_paused_future_and_shared_work(self):
        item = self.create()
        activities.change(item['id'], 1, 'pause')
        self.create(review_after_minutes=10)
        self.assertEqual(activities.review_context(), '')
        shared = dict(item, participants=[{'id': 'someone'}], state='active')
        with patch.object(activities, 'listing', return_value=[shared]):
            self.assertEqual(activities.review_context(), '')

    def test_internal_reminder_is_not_spoken_as_an_action(self):
        from waking_mind import idle_line
        self.assertEqual(idle_line({'next': 'I could review an unfinished activity: Question'}), '')

    def test_coordinator_uses_existing_agenda_and_releases_lock(self):
        brain = Mock()
        with patch('daily_agenda.step', return_value={'id': 'turn', 'actions': 1}) as step:
            result = activity_review.run(lock=self.lock, available=lambda: True, brain=brain)
        self.assertEqual(result['id'], 'turn')
        self.assertIs(step.call_args.args[0], brain)
        self.assertFalse(self.lock.locked())

    def test_unavailable_or_concurrent_review_never_enters_agenda(self):
        with patch('daily_agenda.step') as step:
            self.assertIsNone(activity_review.run(lock=self.lock, available=lambda: False, brain=Mock()))
            self.lock.acquire()
            self.assertIsNone(activity_review.run(lock=self.lock, available=lambda: True, brain=Mock()))
            self.lock.release()
            step.assert_not_called()

    def test_permission_revocation_reaches_inflight_turn(self):
        active = [True]
        def step(brain, interrupted, allow_discovery):
            self.assertTrue(allow_discovery)
            active[0] = False
            self.assertTrue(interrupted())
        with patch('daily_agenda.step', side_effect=step):
            activity_review.run(lock=self.lock, available=lambda: active[0], brain=Mock())
        self.assertFalse(self.lock.locked())

    def test_failure_releases_lock(self):
        with patch('daily_agenda.step', side_effect=RuntimeError('offline')):
            with self.assertRaises(RuntimeError):
                activity_review.run(lock=self.lock, available=lambda: True, brain=Mock())
        self.assertFalse(self.lock.locked())

    def test_status_uses_authoritative_solo_turns(self):
        rows = [{'id':'human', 'at':1, 'origin':'human turn'},
                {'id':'solo', 'at':2, 'origin':'solo activity continuation',
                 'completed':True, 'receipts':[], 'response':'No action chosen'}]
        with patch('turn_journal.recent', return_value=rows):
            result=activity_review.recent()
        self.assertEqual([r['id'] for r in result], ['solo'])
        self.assertEqual(result[0]['actions'], 0)

    def test_status_distinguishes_chosen_rest_from_withdrawn_opportunity(self):
        rows = [{'id':reason, 'at':1, 'origin':'self-directed quiet choice',
                 'completed':True, 'end_reason':reason, 'receipts':[]} for reason in
                ('rest_chosen', 'opportunity_withdrawn', 'incomplete')]
        with patch('turn_journal.recent', return_value=rows):
            result = activity_review.recent()
        self.assertEqual([r['status'] for r in result], ['rest chosen', 'yielded', 'incomplete'])

    def test_app_has_one_continuation_entry_and_checks_attention(self):
        import ast
        tree=ast.parse(Path(activities.__file__).with_name('app.py').read_text(encoding='utf-8'))
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_activity_review_step')
        scope={'brain': Mock(), 'cognitive_lock': self.lock, '_shutting_down':False,
               '_bounded_autonomy_allowed':lambda:True,
               '_discord_voice_busy':lambda:False,
               '_sitting_in_progress':lambda:False, 'watch_status':lambda:{},
               '_MIC_OPEN':[False], '_in_conversation':lambda minutes:False,
               '_impulse_cfg':lambda key, default:default, 'push_event':Mock(), 'log':Mock(),
               # 2026-10-12 voice owner invite / gate log helpers the gate now uses
               'os':__import__('os'), 'time':__import__('time'), '_voice_gate_log_on':lambda:True,
               '_voice_owner_idle_min':lambda:1.0, '_VOICE_GATE_LOG_AT':[0.0]}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'app.py','exec'),scope)
        with patch('commissioning.allowed',return_value=True), patch('waking_mind.is_asleep',return_value=False), patch('daily_agenda.step',return_value={'id':'solo','actions':1}) as step, \
                patch('discord_voice_choice.view',return_value={'pending':None}):
            self.assertEqual(scope['_activity_review_step'](),'activity reviewed')
            scope['watch_status']=lambda:{'on':True}
            self.assertEqual(scope['_activity_review_step'](),'no activity due')
            scope['watch_status']=lambda:{}
            scope['_MIC_OPEN'][0]=True
            self.assertEqual(scope['_activity_review_step'](),'no activity due')
            step.assert_called_once()
        callers=[n.name for n in tree.body if isinstance(n,ast.FunctionDef) and any(isinstance(c,ast.Call) and isinstance(c.func,ast.Name) and c.func.id=='_activity_review_step' for c in ast.walk(n))]
        self.assertEqual(callers,['discord_watcher','games_watcher'])
