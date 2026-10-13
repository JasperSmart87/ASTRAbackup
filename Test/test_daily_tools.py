import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import activities
import daily_tools
import memory_agent
import people
import person_memory
import turn_journal
import memory_catalog


class DailyToolsTests(unittest.TestCase):
    def test_review_only_tool_preserves_notebook_next_step_and_state(self):
        item = activities.create('Review only', 'Check later', notebook='Exact notebook.', next_step='Exact step.')
        paused = activities.change(item['id'], 1, 'pause')
        with patch('activities.time.time', return_value=1000):
            result = daily_tools.execute('set_activity_review', {'identity': item['id'], 'revision': 2, 'minutes': 1})
        self.assertEqual(result['review_at'], 1060)
        for field in ('notebook', 'next_step', 'state', 'purpose', 'participants'):
            self.assertEqual(result[field], paused[field])
        with self.assertRaises(ValueError):
            daily_tools.execute('set_activity_review', {'identity': item['id'], 'revision': 3, 'minutes': 1, 'notebook': 'Replacement'})
        self.assertEqual(activities.get(item['id'])['revision'], 3)

    def test_recovery_limit_cannot_silently_return_current_internal_state(self):
        with patch('body_sense.read', side_effect=AssertionError('should not read current state')):
            for detail in ('internal', 'summary', 'command', None):
                with self.assertRaisesRegex(ValueError, 'recovery_limit requires detail recovery'):
                    daily_tools.execute('read_body', {'detail': detail, 'recovery_limit': 2})

    def test_current_and_historical_reads_have_distinct_model_tools(self):
        schemas = {s['function']['name']: s['function']['parameters'] for s in daily_tools.SCHEMA}
        self.assertNotIn('revision', schemas['read_activity']['properties'])
        self.assertIn('revision', schemas['read_activity_history']['required'])
        item = activities.create('Versioned notes', 'Keep evidence', notebook='Earlier')
        activities.change(item['id'], 1, 'save', notebook='Current')
        current = daily_tools.execute('read_activity', {'identity': item['id']})
        old = daily_tools.execute('read_activity_history', {'identity': item['id'], 'revision': 1})
        self.assertEqual(current['notebook'], 'Current')
        self.assertEqual(old['notebook'], 'Earlier')
        self.assertEqual(old['current_revision'], 2)
        import action_report
        report = action_report.describe([{'arguments': {'action': 'read_activity_history'},
                                         'success': True, 'result': old}])
        self.assertIn('Historical copy; current revision is 2', report)
        self.assertIn('Earlier', report)
        with self.assertRaisesRegex(ValueError, 'require a saved revision'):
            daily_tools.execute('read_activity_history', {'identity': item['id']})

    def test_invalid_historical_revision_does_not_imply_missing_notebook(self):
        item = activities.create('Existing notebook', 'Read evidence')
        for revision in (0, -1, True, 99):
            with self.assertRaisesRegex(ValueError, 'exists at current revision 1'):
                daily_tools.execute('read_activity', {'identity': item['id'], 'revision': revision})
        result = daily_tools.execute('read_activity', {'identity': item['id']})
        self.assertEqual(result['revision'], 1)
        self.assertEqual(len(activities.history(item['id'])), 1)

    def test_rest_duration_survives_receipt_compaction_in_minutes(self):
        state = {'asleep_at': 1000, 'chosen_until': 1360}
        with patch('body_sense.read', return_value={}), \
             patch('waking_mind.request_rest', return_value=state), \
             patch('waking_mind.renderer_rest', return_value={}), \
             patch('recovery_memory.start', return_value='episode'):
            result = daily_tools.execute('rest', {'minutes': 6})
        receipt = {'arguments': {'action': 'rest'}, 'result': result, 'success': True}
        self.assertEqual(result['planned_duration_minutes'], 6)
        self.assertEqual(memory_agent._model_receipt(receipt)['result']['planned_duration_minutes'], 6)
        self.assertEqual(memory_agent._action_summary([receipt])[0]['effect']['planned_duration_minutes'], 6)

    def test_model_can_choose_solo_work_while_talking_to_a_person(self):
        args = {'title': 'Body question', 'purpose': 'Compare readings',
                'scope': 'solo', 'notebook': 'Prediction, not yet checked.',
                'next_step': 'Read current body state'}
        item = daily_tools.execute('create_activity', args, 'Rowan')
        self.assertEqual(item['participants'], [])
        self.assertEqual(item['notebook'], args['notebook'])
        self.assertEqual(item['next_step'], args['next_step'])
        shared = daily_tools.execute('create_activity',
                                     {'title': 'Together', 'purpose': 'Discuss'}, 'Rowan')
        self.assertEqual(shared['participants'][0]['name'], 'Rowan')
        with self.assertRaises(ValueError):
            daily_tools.execute('create_activity', dict(args, scope='guess'), 'Rowan')

    def test_game_planning_is_explicit_read_only_and_rejects_ambiguous_arguments(self):
        from astra_tools.games import _table
        with patch.object(_table, 'DIR', str(self.root/'games')):
            daily_tools.execute('game', {'action': 'open', 'name': 'sokoban', 'seed': 2})
            before = _table.load()
            result = daily_tools.execute('game', {'action': 'plan'})
            self.assertTrue(result['plan']['found'])
            self.assertTrue(result['simulation']['would_win'])
            self.assertFalse(result['simulation']['executed'])
            self.assertEqual(_table.load(), before)
            with self.assertRaisesRegex(ValueError, 'No plan was tested'):
                daily_tools.execute('game', {'action': 'plan', 'moves': ['up']})
            with self.assertRaisesRegex(ValueError, 'No move was executed'):
                daily_tools.execute('game', {'action': 'move', 'direction': 'down,right,up'})
            for extra in ({'move': 'move down right'}, {'moves': ['down', 'right']},
                          {'direction': 'down', 'move': 'move right'}):
                with self.assertRaisesRegex(ValueError, 'No move was executed'):
                    daily_tools.execute('game', {'action': 'move', **extra})
            self.assertEqual(_table.load(), before)

    def test_consider_does_not_silently_ignore_a_requested_sequence(self):
        from astra_tools.games import _table
        with patch.object(_table, 'DIR', str(self.root/'games')):
            daily_tools.execute('game', {'action': 'open', 'name': 'sokoban', 'seed': 0})
            before = _table.load()
            with self.assertRaisesRegex(ValueError, 'No plan was tested'):
                daily_tools.execute('game', {'action': 'consider', 'moves': ['up', 'right']})
            self.assertEqual(_table.load(), before)
            result = daily_tools.execute('game', {'action': 'simulate', 'moves': ['up', 'right']})
            self.assertFalse(result['simulation']['would_win'])
            self.assertFalse(result['simulation']['steps'][0]['legal'])
            self.assertEqual(_table.load(), before)

    def test_notebook_restore_is_a_new_revision_and_keeps_history(self):
        item = daily_tools.execute('create_activity', {'title': 'Field notes', 'purpose': 'Observe'})
        identity = item['id']
        daily_tools.execute('update_activity', {'identity': identity, 'revision': 1, 'action': 'save', 'notebook': 'Observed a blue ball.'})
        daily_tools.execute('update_activity', {'identity': identity, 'revision': 2, 'action': 'save', 'notebook': 'Mistaken replacement'})
        earlier = daily_tools.execute('read_activity', {'identity': 'Field notes', 'revision': 2})
        self.assertEqual(earlier['current_revision'], 3)
        self.assertEqual(earlier['snapshot_kind'], 'historical')
        self.assertIn('no revision', earlier['editing'])
        latest = daily_tools.execute('read_activity', {'identity': 'Field notes'})
        self.assertEqual(latest['snapshot_kind'], 'current')
        self.assertEqual(latest['notebook'], 'Mistaken replacement')
        restored = daily_tools.execute('update_activity', {'identity': 'Field notes', 'revision': 3, 'action': 'restore', 'restore_revision': 2})
        self.assertEqual(restored['revision'], 4)
        self.assertEqual(restored['notebook'], 'Observed a blue ball.')
        self.assertEqual(activities.history(identity)[2]['snapshot']['notebook'], 'Mistaken replacement')
        with self.assertRaisesRegex(ValueError, 'changed'):
            daily_tools.execute('update_activity', {'identity': identity, 'revision': 3, 'action': 'restore', 'restore_revision': 2})

    def test_title_resolution_rejects_duplicates_and_keeps_participant_boundary(self):
        daily_tools.execute('create_activity', {'title': 'Private notes', 'purpose': 'Shared'}, speaker='Rowan')
        with self.assertRaisesRegex(ValueError, 'another participant'):
            daily_tools.execute('read_activity', {'identity': 'Private notes'})
        daily_tools.execute('create_activity', {'title': 'Same name', 'purpose': 'First'})
        daily_tools.execute('create_activity', {'title': 'Same name', 'purpose': 'Second'})
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            daily_tools.execute('read_activity', {'identity': 'Same name'})

    def test_world_save_does_not_skip_renderer_verification(self):
        model = Mock()
        model.query_tools.side_effect = [
            ('', [{'function': {'name': 'world', 'arguments': '{"action":"colour","identity":"ball","colour":"blue","revision":0}'}}]),
            ('', [{'function': {'name': 'world', 'arguments': '{"action":"inspect"}'}}]),
            ('Done', [])]
        execute = Mock(side_effect=[{'saved': True, 'text': 'Saved; waiting for renderer.'},
                                    {'body_live': True, 'objects': []}])
        memory_agent.run(model, 'Colour the ball and verify the display.', max_rounds=3,
            daily={'schema': [s for s in daily_tools.SCHEMA if s['function']['name'] == 'world'], 'execute': execute})
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(execute.call_args.args[1]['action'], 'inspect')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module, key, value in [
            (activities, 'PATH', self.root/'activities.sqlite3'),
            (people, 'STATE_PATH', str(self.root/'people.json')),
            (people, 'BASE', str(self.root)),
            (turn_journal, 'PATH', self.root/'turns.sqlite3')]:
            target = patch.object(module, key, value)
            target.start()
            self.addCleanup(target.stop)
        person_memory.introduce('Rowan')

    def test_replay_indexes_failure_without_claiming_a_success_lesson(self):
        with patch.object(memory_catalog, 'PATH', self.root/'memories.sqlite3'):
            turn_journal.record('', 'Look', 'Unavailable',
                [{'call': {'name': 'observe_room'}, 'success': False, 'error': 'Camera unavailable'}])
            turn_journal.record('', 'Hello', 'Hello', [])
            self.assertEqual(turn_journal.replay(), {'indexed': 1, 'failures': 1})
            self.assertEqual(turn_journal.replay()['indexed'], 0)
            rows = memory_catalog.search('Camera unavailable')
            self.assertEqual(len(rows), 1)
            self.assertIn('not evaluated', rows[0]['text'])
            self.assertIn('"success": false', rows[0]['text'])

    def test_interrupted_turn_keeps_receipts_without_reexecuting(self):
        with patch('turn_journal.os.getpid', return_value=-1):
            identity = turn_journal.record('', 'Save notes', 'In progress.', [], completed=False)
        rows = [{'success': True, 'arguments': {'action': 'update_activity'},
                 'result': {'id': 'notes', 'revision': 2}}]
        turn_journal.checkpoint(identity, rows)
        self.assertEqual(turn_journal.recent()[0]['receipts'], rows)
        self.assertFalse(turn_journal.recent()[0]['completed'])
        self.assertEqual(turn_journal.recover_interrupted(), 1)
        self.assertTrue(turn_journal.recent()[0]['interrupted'])
        self.assertEqual(turn_journal.recent()[0]['receipts'], rows)
        self.assertEqual(turn_journal.recover_interrupted(), 0)

    def test_model_can_create_then_save_as_unknown_speaker(self):
        class Model:
            rounds = 0
            def query_tools(model, *args, **kwargs):
                model.rounds += 1
                if model.rounds == 1:
                    name = 'create_activity'
                    arguments = {'title': 'Field notes', 'purpose': 'Inspect the room'}
                elif model.rounds == 2:
                    receipt = json.loads(kwargs['history'][-1]['content'])['result']
                    name = 'update_activity'
                    arguments = {'identity': receipt['id'], 'revision': receipt['revision'],
                                 'action': 'pause', 'notebook': 'Not inspected yet.', 'next_step': 'Inspect desk.'}
                else:
                    return '', []
                return '', [{'function': {'name': name, 'arguments': json.dumps(arguments)}}]
            def query(model, *args, **kwargs):
                return 'Saved and paused.'
        model = Model()
        answer, receipts = memory_agent.run(model, 'Create and pause a notebook.',
            daily={'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute})
        self.assertEqual(len(receipts), 2)
        item = activities.listing()[0]
        self.assertEqual(item['state'], 'paused')
        self.assertEqual(item['next_step'], 'Inspect desk.')
        self.assertEqual(len(activities.history(item['id'])), 2)

    def test_activity_save_is_reported_separately_from_personal_memory(self):
        model = Mock()
        answer = memory_agent.reply(model, 'Save notes', {}, [], [
            {'success': True, 'arguments': {'action': 'update_activity'},
             'result': {'id': 'notes', 'title': 'Notes', 'state': 'active', 'revision': 4, 'notebook': 'Saved text'}}])
        self.assertIn('Saved “Notes” at revision 4', answer)
        model.query.assert_not_called()

    def test_reading_canvas_status_cannot_report_a_finished_save(self):
        model = Mock()
        answer = memory_agent.reply(model, 'Save the picture', {}, [], [
            {'success': True, 'arguments': {'action': 'paint'}, 'tool_arguments': {'command': 'status'},
             'result': {'canvas': {'open': True, 'title': 'Shapes', 'stroke_count': 3}}}])
        self.assertIn('has not been saved', answer)
        model.query.assert_not_called()

    def test_model_failure_cannot_become_a_claimed_edit(self):
        model = Mock()
        model.query_tools.side_effect = ValueError('Incomplete tool arguments')
        answer, receipts = memory_agent.run(model, 'Save my notebook.')
        self.assertIn('could not finish', answer)   # 2026-09-30: honest, first person, no machine internals (action_report.failure_line)
        self.assertNotIn('Incomplete tool arguments', answer)
        self.assertFalse(receipts[0]['success'])
        model.query.assert_not_called()

    def test_unknown_speaker_can_retry_a_failed_daily_action(self):
        model = Mock()
        model.query_tools.side_effect = [
            ('', [{'function': {'name': 'repair_game_tool', 'arguments': '{"action":"propose"}'}}]),
            ('', [{'function': {'name': 'repair_game_tool', 'arguments': '{"action":"inspect"}'}}]),
            ('Done', []), ('Done', [])]
        execute = Mock(side_effect=[ValueError('Read the source first.'), {'function': 'source'}])
        _, receipts = memory_agent.run(model, 'Repair the game.', daily={
            'schema': daily_tools.SCHEMA, 'execute': execute})
        self.assertEqual([r['success'] for r in receipts], [False, True])
        retry = model.query_tools.call_args_list[1].kwargs
        self.assertEqual([t['function']['name'] for t in retry['tools']], ['repair_game_tool', 'select_tools', 'calculate', 'reason'])

    def test_incomplete_model_output_is_not_executed_before_retry(self):
        model = Mock()
        error = ValueError('Incomplete tool arguments')
        error.raw_response = '[TOOL_CALLS]rest[ARGS]{"minutes":'
        model.query_tools.side_effect = [error,
            ('', [{'function': {'name': 'rest', 'arguments': '{"minutes":1}'}}]), ('Done', [])]
        execute = Mock(return_value={'chosen_until': 123})
        _, receipts = memory_agent.run(model, 'Rest', daily={
            'schema': daily_tools.SCHEMA, 'execute': execute})
        execute.assert_called_once_with('rest', {'minutes': 1})
        self.assertEqual([r['success'] for r in receipts], [False, True])
        self.assertEqual(receipts[0]['raw_response'], error.raw_response)

    def test_person_can_find_own_solo_activity_but_not_another_persons(self):
        own = activities.create('Solo', 'Explore')
        other = activities.create('Shared', 'Discuss', 'Rowan')
        person_memory.introduce('Morgan')
        for speaker in ['', 'Morgan']:
            result = daily_tools.execute('list_activities', {}, speaker)
            self.assertEqual([i['id'] for i in result['activities']], [own['id']])
            with self.assertRaises(ValueError):
                daily_tools.execute('read_activity', {'identity': other['id']}, speaker)

    def test_camera_failure_never_calls_vision(self):
        brain = Mock()
        brain.artificer.eyes.snap_view.return_value = {'ok': False}
        with self.assertRaisesRegex(ValueError, 'capture failed'):
            daily_tools.execute('observe_room', {'question': 'What is here?'}, brain=brain)
        brain.llm.vision.assert_not_called()

    def test_illegal_game_move_is_a_failed_action_and_simulation_keeps_board(self):
        from astra_tools.games import _table
        with patch.object(_table, 'DIR', str(self.root/'games')):
            daily_tools.execute('game', {'action': 'open', 'name': 'sokoban', 'seed': 0})
            before = _table.load()['state']
            daily_tools.execute('game', {'action': 'play', 'move': 'consider'})
            self.assertEqual(_table.load()['state'], before)
            with self.assertRaises(ValueError):
                daily_tools.execute('game', {'action': 'play', 'move': 'move up'})
            self.assertEqual(_table.load()['state'], before)

    def test_multi_move_simulation_cannot_become_a_real_win(self):
        from astra_tools.games import _table
        with patch.object(_table, 'DIR', str(self.root/'games')):
            daily_tools.execute('game', {'action': 'open', 'name': 'sokoban', 'seed': 1})
            before = _table.load()
            result = daily_tools.execute('game', {'action': 'simulate', 'moves': ['right', 'right', 'right']})
            self.assertTrue(result['simulation']['would_win'])
            self.assertFalse(result['simulation']['executed'])
            self.assertEqual(_table.load(), before)
            self.assertIsNone(result['state']['outcome'])

    def test_simulation_stops_at_terminal_state_and_real_move_limit(self):
        from astra_tools.games import _table, sokoban
        with patch.object(_table, 'DIR', str(self.root/'games')):
            daily_tools.execute('game', {'action': 'open', 'name': 'sokoban', 'seed': 0})
            result = daily_tools.execute('game', {'action': 'simulate', 'moves': ['right', 'right', 'left']})
            self.assertEqual(result['simulation']['outcome'], 'won')
            self.assertEqual(len(result['simulation']['steps']), 2)
            before = _table.load()
            with patch.object(sokoban, 'MAX_MOVES', 1):
                result = daily_tools.execute('game', {'action': 'simulate', 'moves': ['right', 'right']})
            self.assertEqual(result['simulation']['outcome'], 'lost')
            self.assertFalse(result['simulation']['would_win'])
            self.assertEqual(len(result['simulation']['steps']), 1)
            self.assertEqual(_table.load(), before)

    def test_brush_look_uses_supplied_local_client(self):
        from astra_tools import brush
        from PIL import Image
        client = Mock()
        client.vision.return_value = 'A blue square.'
        with patch.object(brush, 'VISION_CLIENT', client), \
             patch('canvas_state.last_description', return_value=(None, None)), \
             patch('canvas_state.note_description'), \
             patch('urllib.request.urlopen', side_effect=AssertionError('External server must not be used')):
            answer = brush._look({}, Image.new('RGB', (64, 64), 'blue'))
        self.assertEqual(answer, 'A blue square.')
        client.vision.assert_called_once()

    def test_journal_roundtrip_keeps_failure_and_no_action_distinct(self):
        identity = turn_journal.record('', 'Look', 'Camera unavailable.',
            [{'success': False, 'error': 'Camera unavailable', 'call': {'name': 'observe_room'}}])
        event = turn_journal.recent()[0]
        self.assertEqual(event['id'], identity)
        self.assertFalse(event['receipts'][0]['success'])
        self.assertIsNone(event['speaker'])
