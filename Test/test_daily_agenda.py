import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
import activities
import daily_agenda
import daily_tools
import turn_journal
import waking_mind


class DailyAgendaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for module, attribute, value in [(activities, 'PATH', root/'activities.sqlite3'),
                                          (turn_journal, 'PATH', root/'turns.sqlite3')]:
            target = patch.object(module, attribute, value)
            target.start()
            self.addCleanup(target.stop)
        target = patch.object(waking_mind, 'is_asleep', return_value=False)
        target.start()
        self.addCleanup(target.stop)

    def test_no_activity_or_human_interruption_does_not_call_model(self):
        brain = Mock()
        self.assertIsNone(daily_agenda.step(brain))
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'save', next_step='Inspect the easel')
        self.assertIsNone(daily_agenda.step(brain, interrupted=lambda: True))
        brain.llm.query_tools.assert_not_called()

    def test_quiet_choice_is_recorded_and_cooldown_survives_new_call(self):
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'save', next_step='Inspect the easel')
        with patch.object(daily_agenda.memory_agent, 'run', return_value=('I choose no action.', [])) as run:
            self.assertIsNotNone(daily_agenda.step(Mock(), now=1000))
            self.assertIsNone(daily_agenda.step(Mock(), now=1050))
            run.assert_called_once()
        self.assertEqual(turn_journal.recent()[0]['origin'], 'solo activity continuation')
        self.assertEqual(activities.get(item['id'])['revision'], 2)

    def test_repeated_autonomous_note_edits_require_a_new_step(self):
        item = activities.create('Repeat check', 'Keep observed results',
                                 notebook='Starting fact.', next_step='Check a result')
        for index in range(3):
            item = daily_tools.execute('update_activity',
                {'identity': item['id'], 'revision': item['revision'],
                 'action': 'append', 'notebook': f'Observed result {index + 1}.'},
                autonomous=True)
        before_events = len(activities.history(item['id']))
        with self.assertRaisesRegex(ValueError, 'three consecutive saved notes kept the same next step'):
            daily_tools.execute('update_activity',
                {'identity': item['id'], 'revision': item['revision'],
                 'action': 'append', 'notebook': 'Another claim.'}, autonomous=True)
        self.assertEqual(activities.get(item['id']), item)
        self.assertEqual(len(activities.history(item['id'])), before_events)

        revised = daily_tools.execute('update_activity',
            {'identity': item['id'], 'revision': item['revision'], 'action': 'append',
             'notebook': 'A different test is needed.', 'next_step': 'Try a different test'},
            autonomous=True)
        self.assertEqual(revised['revision'], item['revision'] + 1)
        self.assertEqual(revised['next_step'], 'Try a different test')
        continued = daily_tools.execute('update_activity',
            {'identity': item['id'], 'revision': revised['revision'],
             'action': 'append', 'notebook': 'The different test ran.'}, autonomous=True)
        self.assertEqual(continued['revision'], revised['revision'] + 1)

    def test_stalled_autonomous_note_can_pause_or_finish_and_shared_edit_still_works(self):
        item = activities.create('Repeat check', 'Keep observed results',
                                 notebook='Starting fact.', next_step='Check a result')
        for index in range(3):
            item = daily_tools.execute('update_activity',
                {'identity': item['id'], 'revision': item['revision'],
                 'action': 'save', 'notebook': f'Starting fact.\nObserved {index + 1}.'},
                autonomous=True)
        paused = daily_tools.execute('update_activity',
            {'identity': item['id'], 'revision': item['revision'], 'action': 'pause'},
            autonomous=True)
        self.assertEqual(paused['state'], 'paused')
        finished = daily_tools.execute('update_activity',
            {'identity': item['id'], 'revision': paused['revision'], 'action': 'finish',
             'outcome': 'Stopped after repeated notes.'}, autonomous=True)
        self.assertEqual(finished['state'], 'completed')

        other = activities.create('Shared edit', 'Ordinary notebook updates',
                                  notebook='Start', next_step='Repeat a measurement')
        for index in range(3):
            other = activities.change(other['id'], other['revision'], 'save',
                                      notebook=f'Start {index + 1}')
        ordinary = daily_tools.execute('update_activity',
            {'identity': other['id'], 'revision': other['revision'], 'action': 'append',
             'notebook': 'User requested another observation.'})
        self.assertEqual(ordinary['revision'], other['revision'] + 1)

    def test_quiet_turn_passes_autonomous_context_to_note_guard(self):
        item = activities.create('Repeat check', 'Keep observed results',
                                 notebook='Starting fact.', next_step='Check a result')
        for index in range(3):
            item = activities.change(item['id'], item['revision'], 'save',
                                     notebook=f'Starting fact. Observed {index + 1}.')
        calc = {'call': {'name': 'calculate'}, 'success': True,
                'result': {'expression': '21 + 34', 'exact': '55'}}
        finish = {'arguments': {'action': 'finish_task'}, 'success': True,
                  'result': {'model_reported_finished': True}}
        def native_turn(_llm, _prompt, *, daily, on_receipt, **_kwargs):
            on_receipt([calc])
            with self.assertRaisesRegex(ValueError, 'calculator checked numeric expressions only'):
                daily['execute']('update_activity',
                    {'identity': item['id'], 'revision': item['revision'],
                     'action': 'append', 'notebook': 'Unverified sequence label.'})
            return '', [calc, finish]
        with patch.object(daily_agenda.memory_agent, 'run', side_effect=native_turn):
            daily_agenda.step(Mock(), now=1000)
        self.assertEqual(activities.get(item['id']), item)
        self.assertEqual(len(activities.history(item['id'])), 4)

    def test_restart_exposes_partial_quiet_receipts_without_reexecuting_them(self):
        item = activities.create('Interrupted note', 'Keep an exact result',
                                 notebook='Initial record.', next_step='Check the result')
        saved = activities.change(item['id'], 1, 'save', notebook='Initial record. Result saved.')
        receipts = [
            {'call': {'name': 'update_activity'}, 'arguments': {'action': 'update_activity'},
             'tool_arguments': {'identity': item['id'], 'revision': 1, 'action': 'save'},
             'success': True, 'result': {'id': item['id'], 'revision': 2, 'state': 'active'}},
            {'call': {'name': 'calculate'}, 'success': False, 'error': 'Invalid expression.'},
        ]
        captured = {}
        def native_turn(_llm, prompt, **_kwargs):
            captured['prompt'] = prompt
            return '', [{'arguments': {'action': 'finish_task'}, 'success': True,
                         'result': {'model_reported_finished': True}}]
        with patch('continuity_ledger.bridge_ref'), \
             patch('intentions.evaluate', return_value=[]), \
             patch('intentions.open_opportunities', return_value=[]), \
             patch('episodes.compile_recent_rests', return_value=[]), \
             patch('predictions.learn_from_rest_episodes', return_value={'observations_added': 0}), \
             patch('predictions.resolve_rest_predictions', return_value={}), \
             patch('workspace.default', side_effect=RuntimeError('isolated test')), \
             patch('interests.listing', return_value=[]), \
             patch.object(daily_agenda.memory_agent, 'run', side_effect=native_turn), \
             patch.object(daily_tools, 'execute', side_effect=AssertionError('No tool replay')) as execute:
            with patch('turn_journal.os.getpid', return_value=-1):
                identity = turn_journal.record('', 'Continue the note', 'In progress.', [],
                                               origin='solo activity continuation', completed=False)
            turn_journal.checkpoint(identity, receipts)
            self.assertEqual(turn_journal.recover_interrupted(), 1)
            self.assertEqual(turn_journal.recover_interrupted(), 0)
            recovered = turn_journal.recent()[0]
            self.assertTrue(recovered['completed'])
            self.assertTrue(recovered['interrupted'])
            self.assertEqual(recovered['end_reason'], 'process_interrupted')
            self.assertEqual(recovered['receipts'], receipts)
            daily_agenda.step(Mock(), now=1000)
            execute.assert_not_called()
        self.assertIn('marked interrupted on restart', captured['prompt'])
        self.assertIn('update_activity', captured['prompt'])
        self.assertIn(item['id'], captured['prompt'])
        self.assertIn('"revision":2', captured['prompt'])
        self.assertIn('Invalid expression.', captured['prompt'])
        self.assertIn('Do not repeat a successful action', captured['prompt'])
        self.assertEqual(activities.get(item['id']), saved)

    def test_paused_activity_is_not_resumed_without_user_request(self):
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'pause', next_step='Inspect the easel')
        brain = Mock()
        self.assertIsNone(daily_agenda.step(brain))
        brain.llm.query_tools.assert_not_called()

    def test_due_review_invites_native_choice_without_resuming(self):
        with patch('activities.time.time', return_value=1000):
            item = activities.create('Later', 'Reconsider', next_step='Read condition')
            activities.change(item['id'], 1, 'pause', review_after_minutes=10)
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
        self.assertIsNone(daily_agenda.step(brain, now=1599))
        brain.llm.query_tools.assert_not_called()
        self.assertIsNotNone(daily_agenda.step(brain, now=1600))
        self.assertEqual(activities.get(item['id'])['state'], 'paused')
        self.assertEqual(activities.get(item['id'])['revision'], 2)
        self.assertIn('does not resume paused work', brain.llm.query_tools.call_args.args[0])

    def test_native_no_action_statement_survives_tool_summary(self):
        activities.create('Notebook', 'Explore', next_step='Inspect later')
        brain = Mock()
        brain.llm.query_tools.side_effect = [('I choose to wait. No observation yet.', []),
            ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])]
        brain.llm.query.return_value = 'No tool action was taken.'
        result = daily_agenda.step(brain, now=1000)
        saved = turn_journal.recent()[0]
        self.assertEqual(saved['id'], result['id'])
        self.assertEqual(saved['model_statements'][0]['text'],
                         'I choose to wait. No observation yet.')
        self.assertFalse(saved['model_statements'][0]['verified'])
        self.assertTrue(saved['receipts'][-1]['result']['model_reported_finished'])
        self.assertEqual(activities.listing()[0]['revision'], 1)

    def test_model_can_revise_after_four_evidence_rounds(self):
        item = activities.create('Notebook', 'Explore', next_step='Inspect later')
        def call(name, args):
            import json
            return ('', [{'id': 'chosen', 'type': 'function', 'function':
                          {'name': name, 'arguments': json.dumps(args)}}])
        brain = Mock()
        brain.llm.query_tools.side_effect = [
            call('read_activity', {'identity': item['id']}),
            call('wake_state', {}),
            call('select_tools', {'group': 'workspace'}),
            call('read_activity', {'identity': item['id']}),
            call('update_activity', {'identity': item['id'], 'revision': 1,
                                    'action': 'save', 'next_step': 'Wait for rest',
                                    'notebook': 'The rest condition is not established.'}),
            ('I will wait for the condition.', []), call('finish_task', {})]
        daily_agenda.step(brain, now=1000)
        first_tools = {t['function']['name'] for t in brain.llm.query_tools.call_args_list[0].kwargs['tools']}
        self.assertIn('read_activity', first_tools)
        self.assertIn('select_tools', first_tools)
        self.assertNotIn('paint', first_tools)
        self.assertNotIn('game', first_tools)
        self.assertEqual(activities.get(item['id'])['revision'], 2)
        saved = turn_journal.recent()[0]
        self.assertEqual(saved['model_statements'][-1]['text'], 'I will wait for the condition.')
        self.assertTrue(saved['completed'])
        for call_args in brain.llm.query_tools.call_args_list:
            self.assertIn('No person is asking or waiting', call_args.kwargs['system'])
        brain.llm.query.assert_not_called()

    def test_solo_rounds_report_remaining_budget_for_durable_continuation(self):
        activities.create('Notebook', 'Explore', next_step='Inspect later')
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
        daily_agenda.step(brain, now=1000)
        prompt = brain.llm.query_tools.call_args.kwargs['system']
        self.assertIn('8 action rounds remaining', prompt)
        self.assertIn('save its observed result and a next step', prompt)

    def test_solo_choice_can_end_without_reading_or_editing(self):
        item = activities.create('Notebook', 'Explore', next_step='Inspect later')
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
        daily_agenda.step(brain, now=1000)
        saved = turn_journal.recent()[0]
        self.assertTrue(saved['receipts'][-1]['result']['model_reported_finished'])
        self.assertEqual(activities.get(item['id'])['revision'], 1)
        brain.llm.query.assert_not_called()

    def test_proposal_is_not_executed_or_counted_as_decision(self):
        item = activities.create('Notebook', 'Explore', next_step='Inspect later')
        brain = Mock()
        brain.llm.query_tools.return_value = ('Would you like me to pause?', [])
        daily_agenda.step(brain, now=1000)
        saved = turn_journal.recent()[0]
        self.assertEqual(brain.llm.query_tools.call_count, 2)
        self.assertEqual(len(saved['model_statements']), 2)
        self.assertEqual(saved['receipts'][-1]['call']['name'], 'solo_decision')
        self.assertFalse(saved['receipts'][-1]['success'])
        self.assertEqual(activities.get(item['id'])['state'], 'active')
        self.assertEqual(activities.get(item['id'])['revision'], 1)
        brain.llm.query.assert_not_called()

    def test_exhausted_solo_budget_is_not_a_stop_decision(self):
        import json
        item = activities.create('Notebook', 'Explore', next_step='Inspect later')
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {'name': 'read_activity',
                     'arguments': json.dumps({'identity': item['id']})}}])
        daily_agenda.step(brain, now=1000)
        saved = turn_journal.recent()[0]
        self.assertEqual(saved['receipts'][-1]['call']['name'], 'decision_budget')
        self.assertFalse(saved['receipts'][-1]['success'])
        self.assertEqual(activities.get(item['id'])['revision'], 1)
        brain.llm.query.assert_not_called()

    def test_own_rest_ends_opportunity_without_inventing_a_human_interruption(self):
        activities.create('Notebook', 'Explore', next_step='Choose whether to rest')
        asleep = [False]
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {
            'name': 'rest', 'arguments': '{"minutes":1,"reason":"I choose to rest"}'}}])
        def rest(name, args, **kwargs):
            self.assertEqual(name, 'rest')
            asleep[0] = True
            return {'chosen_until': 1060}
        with patch.object(waking_mind, 'is_asleep', side_effect=lambda: asleep[0]), \
                patch.object(daily_agenda.daily_tools, 'execute', side_effect=rest):
            result = daily_agenda.step(brain, interrupted=lambda: asleep[0], now=1000)
        saved = turn_journal.recent()[0]
        self.assertEqual(saved['end_reason'], 'rest_chosen')
        self.assertIn('Rest started', result['response'])
        self.assertNotIn('human input', result['response'])
        self.assertEqual(brain.llm.query_tools.call_count, 1)

    def test_withdrawn_opportunity_is_distinct_from_native_stop(self):
        activities.create('Notebook', 'Explore', next_step='Inspect later')
        withdrawn = [False]
        def run(*args, **kwargs):
            withdrawn[0] = True
            return 'Opportunity ended.', []
        with patch.object(daily_agenda.memory_agent, 'run', side_effect=run):
            daily_agenda.step(Mock(), interrupted=lambda: withdrawn[0], now=1000)
        self.assertEqual(turn_journal.recent()[0]['end_reason'], 'opportunity_withdrawn')

    def test_empty_quiet_time_can_choose_without_a_human_assignment(self):
        brain = Mock()
        brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
        with patch.object(daily_agenda, '_discovery_context', return_value={'learned_estimates': []}):
            result = daily_agenda.step(brain, now=1000, allow_discovery=True)
        saved = turn_journal.recent()[0]
        self.assertEqual(saved['id'], result['id'])
        self.assertEqual(saved['origin'], 'self-directed quiet choice')
        self.assertEqual(saved['end_reason'], 'native_stop')
        self.assertIsNone(saved['speaker'])
        self.assertEqual(activities.listing(), [])
        self.assertIn('no person has assigned a task', saved['request'])

    def test_discovery_spacing_persists_but_does_not_delay_new_due_work(self):
        with patch.object(daily_agenda, '_discovery_context', return_value={}), \
                patch.object(daily_agenda.memory_agent, 'run', return_value=('', [])) as run:
            self.assertIsNotNone(daily_agenda.step(Mock(), now=1000, allow_discovery=True))
            self.assertIsNone(daily_agenda.step(Mock(), now=1400, allow_discovery=True))
            activities.create('Question', 'Explore', next_step='Read it')
            self.assertIsNotNone(daily_agenda.step(Mock(), now=1400, allow_discovery=True))
            self.assertEqual(run.call_count, 2)

    def test_discovery_can_create_a_solo_notebook_through_real_tools(self):
        import json
        brain = Mock()
        args = {'title': 'A question of my own', 'purpose': 'Explore a local question',
                'participant': '', 'notebook': 'No observation made yet.',
                'next_step': 'Inspect current evidence'}
        brain.llm.query_tools.side_effect = [
            ('', [{'function': {'name': 'create_activity', 'arguments': json.dumps(args)}}]),
            ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])]
        with patch.object(daily_agenda, '_discovery_context', return_value={}):
            daily_agenda.step(brain, now=1000, allow_discovery=True)
        item = activities.listing()[0]
        self.assertEqual(item['title'], args['title'])
        self.assertEqual(item['participants'], [])
        self.assertEqual(item['next_step'], args['next_step'])

    def test_discovery_respects_an_existing_choice_to_leave_things_quiet(self):
        with patch('boredom.felt', return_value={'hold_word': 'resting', 'hold_left_min': 10}), \
                patch.object(daily_agenda.memory_agent, 'run') as run:
            self.assertIsNone(daily_agenda.step(Mock(), now=1000, allow_discovery=True))
            run.assert_not_called()

    def test_discovery_does_not_present_unobserved_tastes_as_learned(self):
        with patch('boredom.felt', return_value={}), patch('impulse.summary', return_value={'kinds': [
                {'kind': 'paint', 'samples': 0, 'enjoy': 1},
                {'kind': 'play', 'samples': 3, 'enjoy': .4}]}):
            context = daily_agenda._discovery_context(1000)
        self.assertEqual([r['kind'] for r in context['learned_estimates']], ['play'])
