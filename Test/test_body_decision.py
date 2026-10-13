import json
from unittest.mock import Mock

import daily_tools
import memory_agent


def call(name, **args):
    return '', [{'function': {'name': name, 'arguments': json.dumps(args)}}]


def run(rounds, max_rounds=4, prompt='Decide whether to rest. Choose one or two minutes if useful.'):
    model = Mock()
    model.query_tools.side_effect = rounds
    model.query.return_value = 'The decision is recorded.\nDONE'
    execute = Mock(side_effect=lambda name, args: {'asleep_at': 100, 'chosen_until': 220} if name == 'rest'
                   else {'id': args['identity'], 'revision': args['revision'] + 1} if name == 'update_activity' else {})
    statuses = []
    answer, receipts = memory_agent.run(model, prompt,
        max_rounds=max_rounds, daily={'schema': daily_tools.SCHEMA, 'execute': execute},
        conversation={'cancelled': lambda: False, 'on_status': statuses.append})
    return answer, receipts, execute, statuses


def test_prose_plan_is_not_a_completed_decision():
    answer, receipts, execute, statuses = run([
        call('read_body', detail='summary'), ('I will rest.\nDONE', []), ('I will rest.\nDONE', [])])
    assert [c.args[0] for c in execute.call_args_list] == ['read_body']
    assert 'No rest was started' in answer
    assert receipts[-1]['success'] is False and statuses[-1] == 'action_decision_incomplete'


def test_native_rest_choice_executes_once_after_reading():
    _, receipts, execute, statuses = run([call('read_body', detail='summary'),
        call('rest', minutes=2), ('The timer is saved.\nDONE', [])])
    assert [c.args[0] for c in execute.call_args_list] == ['read_body', 'rest']
    assert execute.call_args_list[-1].args[1] == {'minutes': 2}
    assert receipts[-1]['success'] and statuses[-1] == 'done'


def test_native_model_can_choose_no_action():
    _, receipts, execute, statuses = run([call('read_body', detail='summary'), call('finish_task')])
    assert [c.args[0] for c in execute.call_args_list] == ['read_body']
    assert receipts[-1]['arguments']['action'] == 'finish_task'
    assert statuses[-1] == 'done'


def test_round_limit_does_not_turn_repeated_reads_into_a_decision():
    _, receipts, execute, statuses = run([call('read_body', detail='summary')], max_rounds=1)
    assert receipts[-1]['success'] is False
    assert statuses[-1] == 'action_decision_incomplete'
    assert execute.call_count == 1


def test_notebook_review_does_not_require_a_rest_decision():
    answer, receipts, execute, statuses = run([
        call('read_body', detail='recovery'),
        call('update_activity', identity='saved notebook', revision=3, action='save', notebook='Observed record.'),
        ('The notebook correction is saved.\nDONE', [])],
        prompt='Compare the past rest records with my notebook. Choose a concrete next step. '
               'Do not start another rest for this record check.')
    assert [c.args[0] for c in execute.call_args_list] == ['read_body', 'update_activity']
    assert 'action_decision_incomplete' not in statuses
    assert not any(r.get('call', {}).get('name') == 'body_decision' for r in receipts)
