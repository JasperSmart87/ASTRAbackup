import json
import pytest
from unittest.mock import Mock
import local_runtime, daily_tools, memory_agent

TOOLS=daily_tools.SCHEMA

def test_complete_json_with_invalid_escape_is_not_reported_as_truncation():
    raw='[TOOL_CALLS]calculate[ARGS]{"expression":"replace(/' + chr(92) + './)"}</s>'
    with pytest.raises(ValueError,match='invalid JSON.*Invalid'):
        local_runtime.parse_tool_response(raw,TOOLS)


def test_truncated_notebook_is_rejected_without_salvaging_fields():
    with pytest.raises(ValueError,match='incomplete tool arguments'):
        local_runtime.parse_tool_response('[TOOL_CALLS]update_activity[ARGS]{"notebook":"Step 55:',TOOLS)


def test_valid_literal_backslash_is_preserved_not_repaired():
    expression='unsupported'+chr(92)+'.'
    _,calls=local_runtime.parse_tool_response('[TOOL_CALLS]calculate[ARGS]'+json.dumps({'expression':expression}),TOOLS)
    assert json.loads(calls[0]['function']['arguments'])['expression']==expression


def test_recovery_is_tool_only_and_does_not_replay_large_failed_draft():
    bad=ValueError('invalid JSON: invalid escape')
    bad.raw_response='UNSAVED_DRAFT_MARKER '*100
    model=Mock()
    model.query_tools.side_effect=[bad,('',[{'id':'done','function':{'name':'finish_task','arguments':'{}'}}])]
    execute=Mock()
    _,receipts=memory_agent.run(model,'Choose a quiet activity',max_rounds=1,
        daily={'schema':TOOLS,'execute':execute,'autonomous':True})
    retry=model.query_tools.call_args_list[1]
    assert 'FORMAT RECOVERY' in retry.kwargs['system']
    assert 'no prose' in retry.kwargs['system']
    assert 'UNSAVED_DRAFT_MARKER' not in json.dumps(retry.kwargs['history'])
    execute.assert_not_called()
    assert receipts[0]['raw_response']==bad.raw_response


def test_short_append_preserves_existing_notebook_and_rejects_stale_retry(tmp_path,monkeypatch):
    import activities
    monkeypatch.setattr(activities,'PATH',tmp_path/'activities.sqlite3')
    original='An existing observation. '*80
    item=activities.create('Experiment','Observe',notebook=original,next_step='Continue')
    args={'identity':item['id'],'revision':item['revision'],'action':'append','notebook':'The next observed result.'}
    saved=daily_tools.execute('update_activity',args)
    assert saved['notebook']==original.rstrip()+'\n\nThe next observed result.'
    assert saved['next_step']=='Continue'
    with pytest.raises(ValueError):daily_tools.execute('update_activity',args)
    assert activities.get(item['id'])['notebook']==saved['notebook']
