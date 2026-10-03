from unittest.mock import Mock
import pytest
import activities, daily_agenda, turn_journal, waking_mind


def test_failed_opportunity_cools_down_from_completion_and_retains_errors(tmp_path,monkeypatch):
    monkeypatch.setattr(activities,'PATH',tmp_path/'activities.sqlite3')
    monkeypatch.setattr(turn_journal,'PATH',tmp_path/'turns.sqlite3')
    monkeypatch.setattr(waking_mind,'is_asleep',lambda:False)
    activities.create('Numbers','Explore',next_step='Calculate a value')
    clock=[0.0]
    monkeypatch.setattr(daily_agenda.time,'monotonic',lambda:clock[0])
    failure={'call':{'name':'calculate'},'success':False,'error':'sqrt is unsupported'}
    def run(*args,**kwargs):
        clock[0]+=600
        return '',[failure]
    mocked=Mock(side_effect=run)
    monkeypatch.setattr(daily_agenda.memory_agent,'run',mocked)
    result=daily_agenda.step(Mock(),now=1000)
    assert result['end_reason']=='incomplete' and result['failed']==1
    assert daily_agenda.step(Mock(),now=3399) is None
    assert daily_agenda.step(Mock(),now=3400) is not None
    assert 'sqrt is unsupported' in mocked.call_args.args[1]
    assert 'Do not repeat unsupported' in mocked.call_args.args[1]


def test_internal_choice_never_enters_person_conversation(monkeypatch):
    import app
    brain=Mock()
    brain.query_lm.return_value='No.'
    monkeypatch.setattr(app,'brain',brain)
    answer,busy=app._ask_her('Do you want to visit Discord? Answer yes or no.',speaker='my wanting')
    assert answer=='No.' and not busy
    brain.think.assert_not_called()
    assert 'No human is speaking' in brain.query_lm.call_args.kwargs['system']
