import json
from unittest.mock import Mock, patch
import cognition
import daily_tools
import memory_agent


def call(name, **args):
    return '', [{'function':{'name':name,'arguments':json.dumps(args)}}]


def test_draft_refreshes_after_reading_but_not_after_committed_write():
    model = Mock()
    model.query.return_value = 'The final count is saved.\nDONE'
    drafts = iter(['Read the notebook first.', 'The calculated result is 19. Save only the final line.'])
    actions = iter([call('read_activity',identity='note'),
        call('update_activity',identity='note',revision=2,action='save',notebook='final: 19'),
        call('finish_task')])
    model.query_tools.side_effect = lambda *args,tools,**kwargs: (next(drafts),[]) if not tools else next(actions)
    execute = Mock(side_effect=[{'id':'note','title':'Note','state':'active','revision':2,'notebook':'final: pending'},
                                {'id':'note','title':'Note','state':'active','revision':3,'notebook':'final: 19'}])
    _, receipts = memory_agent.run(model, 'Calculate and save the final count in my notebook.',max_rounds=5,
        daily={'schema':daily_tools.SCHEMA,'execute':execute,'deliberation':True},
        conversation={'cancelled':lambda:False})
    model.query.assert_called_once()  # Final speech after the finish_task receipt.
    assert execute.call_count == 2
    assert all(r['success'] for r in receipts)
    queries = [c for c in model.query_tools.call_args_list if c.kwargs['tools']]
    draft_calls = [c for c in model.query_tools.call_args_list if not c.kwargs['tools']]
    assert len(draft_calls) == 2
    assert 'calculated result is 19' in queries[1].kwargs['system']
    assert 'separate reasoning draft follows' not in queries[2].kwargs['system']
    assert queries[1].kwargs['reasoning_tokens'] == 0
    packet=json.loads(draft_calls[1].args[0])
    assert packet['observations_and_action_receipts'][0]['result']['notebook'] == 'final: pending'


def test_interruption_during_thinking_prevents_action_generation():
    cancelled=False
    def think(*args,**kwargs):
        nonlocal cancelled
        cancelled=True
        return 'A draft.', []
    model=Mock()
    model.query_tools.side_effect=think
    execute=Mock()
    _, receipts=memory_agent.run(model,'What is 17 plus 4?',daily={'schema':daily_tools.SCHEMA,
        'execute':execute,'deliberation':True,'interrupted':lambda:cancelled})
    assert not receipts
    assert model.query_tools.call_count == 1
    assert model.query_tools.call_args.kwargs['tools'] == []
    execute.assert_not_called()


def test_failed_draft_does_not_become_a_fact_or_action():
    model=Mock()
    model.query_tools.side_effect=RuntimeError('model unavailable')
    assert cognition.draft(model,'request',[]) == ''
    assert not cognition.needs_draft([{'success':True,'arguments':{'action':'update_activity'}}])
    assert not cognition.needs_draft([{'success':True,'arguments':{'action':'game'},
                                      'tool_arguments':{'action':'move','direction':'right'}}])


def test_model_can_choose_reasoning_without_delaying_every_turn():
    model = Mock()
    calls = iter([call('reason', question='All A are B. No B is C. Can an A be C?'),
                  ('No.\nDONE', [])])
    model.query_tools.side_effect = lambda *args, tools, **kwargs: (
        ('No A can be C.', []) if not tools else next(calls))
    execute = Mock()
    # Exercise reasoning on the native tool path; cue-free chat now has a
    # lightweight text route, independently checked by the greeting below.
    with patch.object(memory_agent, 'requested_tool_names', return_value={'calculate'}):
        _, receipts = memory_agent.run(model, 'Can an A be C?',
            daily={'schema':daily_tools.SCHEMA, 'execute':execute, 'deliberation':False},
            conversation={'cancelled':lambda:False})
    assert len(receipts) == 1
    assert receipts[0]['result'] == {'conclusion':'No A can be C.', 'verified':False, 'state_changed':False}
    execute.assert_not_called()
    model.query.assert_not_called()
    assert model.query_tools.call_args_list[0].kwargs['tools']

    model.reset_mock()
    model.query_tools.side_effect = None
    model.query_tools.return_value = ('Hello.\nDONE', [])
    model.query.return_value = 'Hello.\nDONE'
    answer, receipts = memory_agent.run(model, 'Hello.', daily={'schema':daily_tools.SCHEMA, 'execute':execute, 'deliberation':False},
                                       conversation={'cancelled':lambda:False})
    assert answer == 'Hello.' and receipts == []
    model.query.assert_called_once()
    model.query_tools.assert_not_called()


def test_calculation_question_stays_in_conversation_after_result():
    model = Mock()
    model.query_tools.side_effect = [call('calculate',expression='7*8'), ('56 pieces remain.\nDONE', [])]
    execute = Mock(return_value={'exact':'56','state_changed':False})
    with patch.object(memory_agent, 'requested_tool_names', return_value={'calculate'}):
        answer, _ = memory_agent.run(model,'How many pieces is 7 times 8?',
            daily={'schema':daily_tools.SCHEMA,'execute':execute,'deliberation':False},
            conversation={'cancelled':lambda:False})
    assert answer == '56 pieces remain.'
    after = model.query_tools.call_args_list[1].kwargs
    assert 'executing the current user request' not in after['system']
    assert 'finish_task' not in {t['function']['name'] for t in after['tools']}
    model.query.assert_not_called()


def test_reasoning_uses_history_projection_without_current_sensations():
    from copy import deepcopy
    receipt={'success':True,'arguments':{'action':'read_body'},
             'tool_arguments':{'detail':'recovery'},
             'result':{'sensations':{'skeletal':{'available':False},'internal':{'available':False}},
                       'recovery_history':[]}}
    original=deepcopy(receipt)
    model=Mock();model.query_tools.return_value=('No saved recovery evidence.',[])
    assert cognition.draft(model,'Read past recovery',[receipt])=='No saved recovery evidence.'
    packet=json.loads(model.query_tools.call_args.args[0])
    result=packet['observations_and_action_receipts'][0]['result']
    assert 'sensations' not in result
    assert result['recovery_history']==[]
    assert result['current_state_tool']=='read_body detail summary'
    assert receipt==original
    assert model.query_tools.call_args.kwargs['tools']==[]
