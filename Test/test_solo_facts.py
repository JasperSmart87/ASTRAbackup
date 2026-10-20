"""ASTRA_SOLO_FACTS (2026-10-02, work/loop-vs-spiral): facts for her quiet-time prompts. Elapsed-work facts about an activity (age, last save, saves, saves with the same next step, outcome), the failures of
her last quiet turns grouped with counts and ages, and what her receipts say about the vessel. All data, no instruction of its own, nothing stored; =0 restores the previous prompt exactly.

A review of the first version (2026-10-02, 36 candidate findings, 28 confirmed) found that its fixtures invented the receipt shape: a failing receipt is written by memory_agent as
{'call': {'name', 'arguments': '<JSON string>'}, 'error', 'success': False}, with no top-level 'arguments', so the call was never shown and distinct calls were merged and called identical. The fixtures below
use the shape her journal really holds (one legacy shape is kept apart); each confirmed behaviour is pinned."""
import os
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import activities
import daily_agenda
import solo_facts
import turn_journal
import waking_mind


def _turn(at, receipts, origin='solo activity continuation', **extra):
    return {'origin': origin, 'at': at, 'receipts': receipts, **extra}


def _fail(tool, error, **arguments):
    """A failing receipt as memory_agent writes it (the call carries its arguments as a JSON string)."""
    return {'call': {'name': tool, 'arguments': json.dumps(arguments)}, 'success': False, 'error': error}


def _fail_legacy(tool, error, **arguments):
    return {'call': {'name': tool}, 'arguments': arguments, 'success': False, 'error': error}


def _look(live, nested=False):
    return {'call': {'name': 'world', 'arguments': '{}'}, 'success': True, 'result': {'queued': True, 'world': {'body_live': live}} if nested else {'body_live': live}}


class FactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for module, attribute, value in [(activities, 'PATH', root / 'activities.sqlite3'), (turn_journal, 'PATH', root / 'turns.sqlite3')]:
            target = patch.object(module, attribute, value)
            target.start()
            self.addCleanup(target.stop)
        target = patch.object(waking_mind, 'is_asleep', return_value=False)
        target.start()
        self.addCleanup(target.stop)

    def _notebook(self, steps):
        with patch('activities.time.time', return_value=1000):
            item = activities.create('Pattern', 'Explore', notebook='x', next_step='first')
        clock = 1000
        for next_step in steps:
            clock += 600
            with patch('activities.time.time', return_value=clock):
                item = activities.change(item['id'], item['revision'], 'save', notebook='x' + str(clock), next_step=next_step)
        return item

    def test_activity_facts_count_saves_and_the_run_of_saves_with_the_same_next_step(self):
        item = self._notebook(['first', 'second', 'second', 'second'])
        facts = solo_facts.activity(item, now=1000 + 600 * 4 + 7200)
        self.assertEqual(facts['saves'], 4)
        self.assertEqual(facts['saves_with_this_next_step'], 3)
        self.assertEqual(facts['outcome'], 'none recorded')
        self.assertEqual(facts['started'], '2 h 40 min ago')
        self.assertEqual(facts['last_saved'], '2 h 0 min ago')

    def test_a_new_notebook_has_no_run_and_a_finished_one_shows_its_outcome(self):
        with patch('activities.time.time', return_value=1000):
            item = activities.create('New', 'Explore')
        self.assertEqual(solo_facts.activity(item, now=1060), {'started': '60 s ago', 'last_saved': '60 s ago', 'saves': 0, 'outcome': 'none recorded'})
        item = activities.change(item['id'], 1, 'save', notebook='observed', next_step='look')
        done = activities.change(item['id'], item['revision'], 'finish', outcome='It held.')
        self.assertEqual(solo_facts.activity(done, now=2000)['outcome'], 'It held.')

    def test_a_notebook_never_saved_counts_from_its_start_not_from_a_pause(self):
        with patch('activities.time.time', return_value=1000):
            item = activities.create('New', 'Explore')
        self.assertEqual(solo_facts.activity(dict(item, updated_at=1900), now=2000)['last_saved'], '16 min ago')          # created at 1000, "paused" at 1900

    def test_failures_are_grouped_with_the_call_a_count_and_an_age(self):
        turns = [_turn(5000, [_fail('calculate', 'Use numbers only.', expression='sqrt(2)'), _fail('world', 'The body is not live.', action='attend')]),
                 _turn(4000, [_fail('calculate', 'Use numbers only.', expression='sqrt(2)')]),
                 _turn(3000, [_fail('calculate', 'Use numbers only.', expression='pi')]),
                 _turn(1000, [_fail('calculate', 'too old: a fourth turn is not read')]),
                 {'origin': 'human turn', 'at': 4500, 'receipts': [_fail('calculate', 'a person turn is not a quiet turn')]}]
        groups = solo_facts.failure_groups(turns, now=5600)
        self.assertEqual(groups[0], {'tool': 'calculate', 'call': '{"expression":"sqrt(2)"}', 'error': 'Use numbers only.', 'times': 2, 'last': '10 min ago'})
        self.assertEqual({(g['tool'], g['times']) for g in groups}, {('calculate', 2), ('calculate', 1), ('world', 1)})
        self.assertEqual(len(groups), 3)

    def test_distinct_calls_with_the_same_error_are_not_merged_as_identical(self):
        same = 'Use numbers, parentheses and + - * / // % ** only. No names or code.'
        groups = solo_facts.failure_groups([_turn(5000, [_fail('calculate', same, expression='sqrt(2)'), _fail('calculate', same, expression='F(10)=55'),
                                                         _fail('calculate', same, expression='pi*2'), _fail('calculate', same, expression='pi*2')])], now=5000)
        self.assertEqual({(g['call'], g['times']) for g in groups}, {('{"expression":"sqrt(2)"}', 1), ('{"expression":"F(10)=55"}', 1), ('{"expression":"pi*2"}', 2)})

    def test_both_receipt_shapes_are_read_and_a_call_that_is_not_json_is_kept_as_written(self):
        legacy = solo_facts.failure_groups([_turn(5000, [_fail_legacy('calculate', 'e', expression='pi')])], now=5000)
        self.assertEqual(legacy[0]['call'], '{"expression":"pi"}')
        raw = {'call': {'name': 'calculate', 'arguments': 'not json {'}, 'success': False, 'error': 'e'}
        self.assertEqual(solo_facts.failure_groups([_turn(5000, [raw])], now=5000)[0]['call'], 'not json {')
        self.assertNotIn('call', solo_facts.failure_groups([_turn(5000, [{'call': {'name': 'calculate'}, 'success': False, 'error': 'e'}])], now=5000)[0])

    def test_the_call_is_cut_for_display_only_so_long_calls_that_share_a_start_stay_apart(self):
        head = 'x' * 200
        groups = solo_facts.failure_groups([_turn(5000, [_fail('update_activity', 'stale', notebook=head + 'A'), _fail('update_activity', 'stale', notebook=head + 'B')])], now=5000)
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(len(g['call']) <= 160 for g in groups))

    def test_the_newest_turns_failure_is_always_shown_even_when_older_ones_recurred(self):
        old = [_turn(1000 + n, [_fail('calculate', f'old {n}', expression=str(n))] * 3) for n in range(2)]
        recurring = [_fail('calculate', f'recurring {n}', expression=str(n)) for n in range(5)]
        turns = [_turn(5000, [_fail('world', 'only this once', action='attend')]), _turn(4000, recurring * 2), old[0]]
        groups = solo_facts.failure_groups(turns, now=5600, group_limit=5)
        self.assertEqual(len(groups), 5)
        self.assertIn('only this once', [g['error'] for g in groups])

    def test_a_failure_is_aged_from_when_its_turn_ended(self):
        groups = solo_facts.failure_groups([_turn(5000, [_fail('world', 'e', action='attend')], updated_at=5400)], now=5600)
        self.assertEqual(groups[0]['last'], '3 min ago')
        groups = solo_facts.failure_groups([_turn(5000, [_fail('world', 'e', action='attend')], updated_at=10)], now=5600)             # an end before the start is not believed
        self.assertEqual(groups[0]['last'], '10 min ago')

    def test_the_vessel_facts_come_from_her_own_receipts(self):
        look = {'success': True, 'arguments': {'action': 'inspect'}, 'result': {'body_live': False}}
        refusal = _fail('world', 'The body is not live. No movement was requested.', action='attend')
        with patch('body_sense.read', return_value={'skeletal': {'available': True}}):
            facts = solo_facts.vessel([_turn(5000, [look, refusal, refusal]), _turn(4000, [])], now=5600)
        self.assertEqual(facts, {'her_last_look': {'body_live': False, 'ago': '10 min ago'},
                                 'refused_as_not_live': {'times': 2, 'in_her_last_quiet_turns': 2, 'last': '10 min ago'}, 'reading_now': 'available'})

    def test_her_last_look_is_the_latest_in_the_newest_turn_and_a_nested_world_look_counts(self):
        with patch('body_sense.read', return_value={}):
            for receipts, older, expect in (([_look(False), _look(True)], [], True), ([_look(True), _look(False)], [], False),
                                            ([_look(False, nested=True), _look(True, nested=True)], [], True), ([], [_look(True)], True)):
                turns = [_turn(5000, receipts)] + ([_turn(4000, older)] if older else [])
                self.assertEqual(solo_facts.vessel(turns, now=5600)['her_last_look']['body_live'], expect, (receipts, older))
            newer_none = solo_facts.vessel([_turn(5000, [_look(True)]), _turn(4000, [_look(False)])], now=5600)
            self.assertTrue(newer_none['her_last_look']['body_live'])                                                                    # an older turn never replaces a newer look

    def test_the_block_is_empty_when_there_is_nothing_to_say(self):
        with patch('body_sense.read', return_value={'skeletal': {'available': False}}):
            self.assertEqual(solo_facts.prompt_facts([_turn(5000, [])], now=5600), '')

    def test_the_decimal_sentence_rides_only_with_a_calculate_failure_after_an_incomplete_turn(self):
        with patch('body_sense.read', return_value={}):
            text = solo_facts.prompt_facts([_turn(5000, [_fail('world', 'The object changed.', action='attend')], end_reason='incomplete')], now=5600)
            self.assertIn('Failures in your last quiet turns', text)
            self.assertNotIn('irrational', text)
            text = solo_facts.prompt_facts([_turn(5000, [_fail('calculate', 'Use numbers only.', expression='pi')], end_reason='incomplete')], now=5600)
            self.assertIn('irrational', text)

    def test_the_old_blocks_instruction_rides_only_after_a_turn_that_ended_incomplete(self):
        fail = [_fail('calculate', 'Use numbers only.', expression='pi')]
        with patch('body_sense.read', return_value={}):
            for end_reason, instructed in (('incomplete', True), ('native_stop', False), (None, False)):
                text = solo_facts.prompt_facts([_turn(5000, fail, **({'end_reason': end_reason} if end_reason else {}))], now=5600)
                self.assertIn('Failures in your last quiet turns', text)
                self.assertEqual('Do not repeat unsupported operations' in text, instructed, end_reason)
                self.assertEqual('irrational' in text, instructed, end_reason)

    def test_garbage_in_the_journal_never_raises(self):
        junk = [_turn(5000, {'a': 1}), _turn(5000, None), _turn(5000, ['a string', None, 3, {'success': False, 'error': None, 'call': None}]),
                {'origin': 'solo activity continuation', 'at': 'x', 'receipts': [_fail('calculate', 'e')]}, _turn(5000, [{'success': False, 'result': 'x', 'call': 'oops'}]),
                _turn(5000, [{'success': True, 'result': {'world': 'not a dict'}}])]
        with patch('body_sense.read', side_effect=RuntimeError('no sensor')):
            for turns in ([junk[i]] for i in range(len(junk))):
                self.assertIsInstance(solo_facts.prompt_facts(turns, now=5600), str)
            self.assertIsInstance(solo_facts.prompt_facts(junk, now=5600), str)
            self.assertIsInstance(solo_facts.prompt_facts([], now=5600), str)

    def _previous_turn(self, receipts, end_reason):
        identity = turn_journal.record('', 'earlier prompt', 'In progress.', [], origin='solo activity continuation', completed=False)
        turn_journal.checkpoint(identity, receipts, response='', completed=True, end_reason=end_reason)

    def _quiet_prompt(self, value, now):
        env = {} if value is None else {'ASTRA_SOLO_FACTS': value}      # None: the variable is unset, so the default decides
        with patch.dict('os.environ', env), patch('body_sense.read', return_value={}), \
             patch.object(daily_agenda.memory_agent, 'run', return_value=('', [])) as run:
            if value is None:
                os.environ.pop('ASTRA_SOLO_FACTS', None)
            self.assertIsNotNone(daily_agenda.step(Mock(), now=now))
            return run.call_args.args[1]

    def test_the_facts_are_off_by_default_and_only_the_value_1_turns_them_on(self):
        for value, expected in ((None, False), ('0', False), ('', False), ('true', False), ('1', True)):
            env = {} if value is None else {'ASTRA_SOLO_FACTS': value}
            with patch.dict('os.environ', env):
                if value is None:
                    os.environ.pop('ASTRA_SOLO_FACTS', None)
                self.assertEqual(solo_facts.enabled(), expected, value)

    def test_with_the_variable_unset_the_quiet_prompt_is_the_pre_facts_prompt(self):
        self._notebook(['look', 'look'])
        prompts = {}
        for step, value in enumerate((None, '0')):                      # the agenda is not due twice at one instant: the second call is later
            turn_journal.PATH.unlink(missing_ok=True)
            prompts[value] = self._quiet_prompt(value, 1000 + 600 * 3 + 100 + 99999 + 10000 * step)
        self.assertEqual(prompts[None], prompts['0'])
        self.assertNotIn('last_saved', prompts[None])
        self.assertNotIn('saves_with_this_next_step', prompts[None])

    def test_the_quiet_prompt_carries_the_facts_and_the_switch_removes_them(self):
        item = self._notebook(['look', 'look'])
        for value, present in (('1', True), ('0', False)):
            turn_journal.PATH.unlink(missing_ok=True)
            prompt = self._quiet_prompt(value, 1000 + 600 * 3 + 100 + (0 if value == '1' else 99999))
            choices = json.loads(prompt.split('These are your saved solo activities: ', 1)[1].split('\nChoose whether', 1)[0].split('\nIn focus')[0])
            self.assertEqual('facts' in choices[0], present)
            if present:
                self.assertEqual(choices[0]['facts']['saves'], 2)
                self.assertEqual(choices[0]['facts']['saves_with_this_next_step'], 2)
            self.assertEqual('last_saved' in prompt, present)

    def test_the_previous_turns_failure_is_shown_once_and_the_old_block_is_gone_only_when_facts_are_on(self):
        self._notebook(['look'])
        failing = [_fail('calculate', 'Use numbers only.', expression='sqrt(2)')]
        for value in ('1', '0'):
            turn_journal.PATH.unlink(missing_ok=True)
            self._previous_turn(failing, 'incomplete')
            prompt = self._quiet_prompt(value, time.time() + (7200 if value == '1' else 99999))              # past the previous turn's cool-down and the agenda's next_at
            new, old = 'Failures in your last quiet turns', 'The last quiet opportunity ended incomplete'
            self.assertEqual((prompt.count(new), prompt.count(old)), (1, 0) if value == '1' else (0, 1), value)
            if value == '1':
                self.assertIn('sqrt(2)', prompt.split(new, 1)[1])                                                  # the call, as made, which the old block never showed
                self.assertLess(prompt.index(new), prompt.index('Saved interests' if 'Saved interests' in prompt else 'saved interests are in my explore folder'))   # ASTRA_PURPOSE_SOLO_PROMPT: the listing loads with my explore folder                            # before the interests listing, so a cut tail lands there

    def test_a_finished_activitys_outcome_is_listed_once_in_the_discovery_context(self):
        with patch('activities.time.time', return_value=1000):
            item = activities.create('Done', 'Explore', notebook='n', next_step='s')
        item = activities.change(item['id'], item['revision'], 'save', notebook='observed', next_step='look')
        activities.change(item['id'], item['revision'], 'finish', outcome='It held.')
        for value in ('1', '0'):
            with patch.dict('os.environ', {'ASTRA_SOLO_FACTS': value}), patch('boredom.felt', return_value={}), patch('impulse.summary', return_value={}):
                row = daily_agenda._discovery_context(5000)['prior_solo_activities'][0]
            self.assertEqual(json.dumps(row).count('It held.'), 1, (value, row))
            self.assertEqual(('facts' in row, 'outcome' in row), (True, False) if value == '1' else (False, True))

    def test_the_finish_tools_say_what_each_one_changes(self):
        import daily_tools
        import memory_agent
        update = [s for s in daily_tools.SCHEMA if s['function']['name'] == 'update_activity'][0]['function']
        # the wording is as short as it is because the native 1024-token windows are nearly full: the longest training example (tools/activity_tool_transfer render) and the held-out
        # evaluation prompts of test_adapter_stage2_eval / stage3_eval (a parameter description for outcome on top of this text already fails both)
        self.assertIn('finish concludes the activity and needs outcome and a saved notebook', update['description'])
        self.assertIn('finish_task only ends this turn', update['description'])
        self.assertIn('saves and concludes nothing', memory_agent.FINISH_TASK['function']['description'])


if __name__ == '__main__':
    unittest.main()
