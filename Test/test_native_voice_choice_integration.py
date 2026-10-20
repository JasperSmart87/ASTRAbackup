"""Actual native quiet decisions against disposable room/journal stores.

No Discord SDK, model, personal stores or transport is activated by this proof.
"""
import ast
from copy import deepcopy
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import activities
import activity_review
import daily_agenda
import daily_tools
import dialogue_context
import discord_voice_choice as voice
import memory_agent
import turn_journal
import waking_mind


def call(name, **arguments):
    return '', [{'id': name, 'type': 'function', 'function': {
        'name': name, 'arguments': json.dumps(arguments)}}]


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, 'ROOT', tmp_path)
    monkeypatch.setattr(activities, 'PATH', tmp_path/'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path/'turns.sqlite3')
    monkeypatch.setenv('ASTRA_DISCORD', '1')
    monkeypatch.setenv('ASTRA_DISCORD_VOICE', '1')
    monkeypatch.setenv('ASTRA_VOICE_AUTONOMY', '1')
    monkeypatch.setenv('ASTRA_VOICE_ROOM', 'voice chat')
    # ASTRA_VOICE_INVITE_PLAIN / _SELF_STATE (2026-10-19): pinned off here so every test built on this
    # fixture checks the behaviour it names whatever her own environment has; tests that cover the
    # switches set them themselves (test_voice_invite_plain, and the plain-parametrized voice tests).
    monkeypatch.delenv('ASTRA_VOICE_INVITE_PLAIN', raising=False)
    monkeypatch.delenv('ASTRA_VOICE_INVITE_SELF_STATE', raising=False)
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    import interests, intentions, episodes, predictions, workspace, resources, recovery_memory
    import strategy_runtime, watch_memory, watch_narrative
    monkeypatch.setattr(daily_agenda, '_intention_facts', lambda: {})
    monkeypatch.setattr(intentions, 'evaluate', lambda **kw: [])
    monkeypatch.setattr(intentions, 'open_opportunities', lambda: [])
    monkeypatch.setattr(episodes, 'compile_recent_rests', lambda **kw: [])
    monkeypatch.setattr(episodes, 'recent', lambda *a, **kw: [])
    monkeypatch.setattr(recovery_memory, 'recent', lambda *a, **kw: [])
    monkeypatch.setattr(predictions, 'learn_from_rest_episodes', lambda *a, **kw: {'observations_added': 0})
    monkeypatch.setattr(predictions, 'resolve_rest_predictions', lambda *a, **kw: {})
    monkeypatch.setattr(workspace, 'default', Mock(side_effect=RuntimeError('No external workspace in fixture')))
    monkeypatch.setattr(resources, 'scheduler', lambda: SimpleNamespace(opened=lambda now: None))
    monkeypatch.setattr(interests, 'listing', lambda *a, **kw: [])
    monkeypatch.setattr(daily_agenda.solo_facts, 'enabled', lambda: False)
    monkeypatch.setattr(watch_memory, 'context_for_question', lambda *a, **kw: {})
    monkeypatch.setattr(watch_narrative, 'followup_query', lambda question, *a: question)
    monkeypatch.setattr(memory_agent, 'runtime_identity_context', lambda: 'Fixture native identity.')
    monkeypatch.setattr(strategy_runtime, 'load_snapshot', lambda llm: strategy_runtime._fallback())
    monkeypatch.setattr(memory_agent.project_tools, 'extend_daily', lambda daily, text: daily)
    snapshot = {'schema': voice.SCHEMA, 'instance_id': 'a'*32, 'pid': 1234,
        'observed_at': time.time(), 'guild_id': '11', 'channel_id': '22',
        'channel_name': 'voice chat', 'eligible': True, 'eligibility_reason': '',
        'humans': [{'id': '33', 'display_name': 'Other person'}],
        'connected_channel_id': '', 'connection_source': '', 'connected_session_id': ''}
    def publish(**changes):
        snapshot.update(changes, observed_at=time.time())
        folder = tmp_path/'astra_workspace'/'discord'
        folder.mkdir(parents=True, exist_ok=True)
        (folder/'bridge.json').write_text(json.dumps({'pid': snapshot['pid'],
            'instance_id': snapshot['instance_id'], 'ts': snapshot['observed_at']}), encoding='utf-8')
        return voice.publish(deepcopy(snapshot))
    publish()
    return SimpleNamespace(root=tmp_path, snapshot=snapshot, publish=publish)


def model_brain(choose):
    brain = SimpleNamespace(llm=Mock())
    brain.llm.cfg = SimpleNamespace(llm=SimpleNamespace(max_tokens=600))
    brain.llm.query_tools.side_effect = choose
    return brain


def decision_model(decision, *, seconds=None):
    def choose(request, **kwargs):
        pending = voice.view()['pending']
        if pending:
            args = {'action': decision, 'choice_id': pending['choice_id'],
                    'reason': 'My fixture decision.'}
            if seconds is not None:
                args['seconds'] = seconds
            return call('discord_voice', **args)
        return call('finish_task')
    return model_brain(choose)


def test_internal_occupied_room_can_be_declined_without_owner_or_human_input(room):
    brain = decision_model('decline')
    result = daily_agenda.step(brain, allow_discovery=True)
    assert result is not None
    saved = turn_journal.recent()[0]
    assert saved['speaker'] is None
    assert saved['origin'] == 'self-directed voice choice'
    assert saved['end_reason'] == 'voice_choice_recorded'
    assert 'voice chat' in saved['request'] and '33' in saved['request']
    assert 'no human is speaking' in saved['request'].lower() or 'no person' in saved['request'].lower()
    assert voice.view()['actions'] == []
    assert voice.view()['pending'] is None
    receipts = [r for r in saved['receipts'] if r.get('arguments', {}).get('action') == 'discord_voice']
    assert receipts and receipts[0]['success'] and receipts[0]['result']['choice'] == 'decline'
    assert brain.llm.query_tools.call_count == 1
    for item in brain.llm.query_tools.call_args_list:
        assert 'No human is speaking or commanding' in item.kwargs['system']


def test_later_cooldown_survives_another_agenda_tick_without_redeciding(room):
    brain = decision_model('later', seconds=600)
    assert daily_agenda.step(brain, allow_discovery=True) is not None
    count = brain.llm.query_tools.call_count
    assert voice.offer() is None
    # The voice cue cannot reset the existing quiet cooldown on every watcher tick.
    assert daily_agenda.step(brain, allow_discovery=False) is None
    assert brain.llm.query_tools.call_count == count
    assert voice.view()['actions'] == []


def test_join_is_only_requested_once_and_never_claimed_as_connected(room):
    brain = decision_model('join')
    assert daily_agenda.step(brain, allow_discovery=True) is not None
    state = voice.view()
    assert len(state['actions']) == 1 and state['actions'][0]['status'] == 'queued'
    assert state['snapshot']['connected_channel_id'] == ''
    saved = turn_journal.recent()[0]
    receipt = next(r for r in saved['receipts'] if r.get('tool_arguments', {}).get('action') == 'join')
    assert receipt['success'] and receipt['result']['action_id'] == state['actions'][0]['action_id']
    assert receipt['result'].get('delivered') is not True
    claim = voice.take_action(room.snapshot['instance_id'], deepcopy(room.snapshot))
    assert claim['choice'] == 'join' and claim['status'] == 'claimed'
    assert voice.take_action(room.snapshot['instance_id'], deepcopy(room.snapshot)) is None
    assert voice.action_current(claim['action_id'], room.snapshot['instance_id'])


@pytest.mark.parametrize('sentinel', ['[CACHED — offline] I will join.',
    'Cognitive error: unavailable', 'I lost that thought. Say it again?'])
def test_model_stand_in_prose_cannot_choose_join(room, sentinel):
    brain = model_brain(lambda *a, **kw: (sentinel, []))
    daily_agenda.step(brain, allow_discovery=True)
    assert voice.view()['actions'] == []
    assert brain.llm.query_tools.call_count == 2
    assert any(r.get('call', {}).get('name') == 'solo_decision' and not r['success']
               for r in turn_journal.recent()[0]['receipts'])


def test_native_offline_failure_never_queues_voice(room):
    brain = model_brain(Mock(side_effect=RuntimeError('Fixture offline backend')))
    daily_agenda.step(brain, allow_discovery=True)
    assert voice.view()['actions'] == []
    saved = turn_journal.recent()[0]
    assert any(r.get('call', {}).get('name') == 'model_generation' and not r['success'] for r in saved['receipts'])
    assert brain.llm.query_tools.call_count == 1
    assert brain.llm.query_tools.call_args.kwargs['raise_errors'] is True


@pytest.mark.parametrize('change', ['occupants', 'room', 'stop', 'stale'])
def test_voice_change_during_generation_refuses_the_old_model_choice(room, change):
    entered = []
    def choose(*args, **kwargs):
        pending = voice.view()['pending']
        if not entered:
            entered.append(True)
            assert pending is not None
            if change == 'occupants':
                room.publish(humans=[{'id': '44', 'display_name': 'New person'}])
            elif change == 'room':
                room.publish(channel_id='55')
            elif change == 'stop':
                voice.owner_stop()
            else:
                (room.root/'astra_workspace'/'discord'/'bridge.json').write_text(
                    json.dumps({'pid': room.snapshot['pid'], 'instance_id': room.snapshot['instance_id'],
                                'ts': time.time()-voice.TTL-1}), encoding='utf-8')
            return call('discord_voice', action='join', choice_id=pending['choice_id'])
        return call('finish_task')
    brain = model_brain(choose)
    daily_agenda.step(brain, allow_discovery=True)
    assert voice.view()['actions'] == []
    assert entered and brain.llm.query_tools.call_count == 1
    # Withdrawal after generation is checked before tool dispatch, so the old
    # choice produces no success receipt or second model decision.
    assert turn_journal.recent()[0]['receipts'] == []


def test_repeat_native_choice_after_restart_cannot_replay_transport(room, monkeypatch):
    import importlib
    pending = voice.offer()
    arguments = {'action': 'join', 'choice_id': pending['choice_id'], 'reason': 'I choose it.'}
    first = daily_tools.execute('discord_voice', arguments, autonomous=True)
    claim = voice.take_action(room.snapshot['instance_id'], deepcopy(room.snapshot))
    voice.finish_action(claim['action_id'], 'completed', detail='Fixture transport only.')
    importlib.reload(voice)
    monkeypatch.setattr(voice, 'ROOT', room.root)
    duplicate = daily_tools.execute('discord_voice', arguments, autonomous=True)
    assert duplicate['duplicate'] and duplicate['action_id'] == first['action_id']
    assert len(voice.view()['actions']) == 1
    assert voice.view()['actions'][0]['status'] == 'completed'
    assert voice.take_action(room.snapshot['instance_id'], deepcopy(room.snapshot)) is None


def test_only_native_autonomous_context_can_request_join(room):
    pending = voice.offer()
    with pytest.raises(ValueError):
        daily_tools.execute('discord_voice', {'action': 'join',
            'choice_id': pending['choice_id']}, autonomous=False)
    assert voice.view()['pending']['choice_id'] == pending['choice_id']
    assert voice.view()['actions'] == []


def test_simultaneous_quiet_watchers_share_the_existing_cognitive_lock(room):
    lock = threading.Lock()
    entered, release = threading.Event(), threading.Event()
    original = daily_agenda.step
    calls = []
    def step(*args, **kwargs):
        calls.append(True)
        entered.set()
        assert release.wait(2)
        return original(*args, **kwargs)
    from unittest.mock import patch
    with patch.object(daily_agenda, 'step', side_effect=step):
        thread = threading.Thread(target=lambda: activity_review.run(lock=lock,
            available=lambda: True, brain=decision_model('decline')))
        thread.start()
        assert entered.wait(2)
        assert activity_review.run(lock=lock, available=lambda: True, brain=decision_model('join')) is None
        release.set()
        thread.join(3)
        assert not thread.is_alive()
    assert calls == [True] and not lock.locked()
    assert voice.view()['actions'] == []


def test_active_astra_call_can_choose_leave_using_only_voice_tools(room):
    room.publish(connected_channel_id='22', connection_source='astra', connected_session_id='session-one')
    captured = []
    brain = decision_model('leave')
    original = brain.llm.query_tools.side_effect
    def choose(*args, **kwargs):
        captured.append({t['function']['name'] for t in kwargs['tools']})
        return original(*args, **kwargs)
    brain.llm.query_tools.side_effect = choose
    assert daily_agenda.step(brain, allow_discovery=True) is not None
    action = voice.view()['actions'][0]
    assert action['choice'] == 'leave'
    assert action['snapshot']['connected_session_id'] == 'session-one'
    assert action['snapshot']['connected_channel_id'] == '22'
    assert all(names <= {'discord_voice', 'finish_task'} for names in captured)


def test_owner_call_is_not_an_autonomous_leave_opportunity(room, monkeypatch):
    room.publish(connected_channel_id='22', connection_source='owner', connected_session_id='owner-session')
    assert voice.offer(role='leave') is None
    brain = decision_model('leave')
    assert daily_agenda.step(brain, allow_discovery=True) is None
    brain.llm.query_tools.assert_not_called()
    assert voice.view()['actions'] == []


PUBLIC = {'kind': 'discord', 'guild_id': '11', 'channel_id': '22',
          'private': False, 'audience_ids': []}


def test_scoped_native_voice_turn_offers_and_executes_own_exact_call_leave(room):
    room.publish(connected_channel_id='22', connection_source='astra', connected_session_id='session-one')
    captures = []
    brain = model_brain(lambda *a, **kw: call('finish_task'))
    def choose(*args, **kwargs):
        captures.append({t['function']['name'] for t in kwargs['tools']})
        return call('discord_voice_leave', reason='I choose to finish my call.') if len(captures) == 1 else ('I am finishing now.', [])
    brain.llm.query_tools.side_effect = choose
    with dialogue_context.use(PUBLIC), turn_journal.voice_input(session_id='session-one',
            turn_id='input-one', context=PUBLIC, speaker='Other person', request='Shall we continue?', fingerprint='1'*64):
        _, receipts = memory_agent.run(brain.llm, 'Shall we continue?', speaker='Other person',
            daily={'schema': daily_tools.SCHEMA, 'selective_tools': True,
                   'execute': lambda name, args: daily_tools.execute(name, args, brain=brain)})
    assert 'discord_voice_leave' in captures[0]
    assert 'discord_voice' not in captures[0]
    assert any(r.get('arguments', {}).get('action') == 'discord_voice_leave' and r['success'] for r in receipts)
    action = voice.view()['actions'][0]
    assert action['choice'] == 'leave' and action['snapshot']['connected_session_id'] == 'session-one'


@pytest.mark.parametrize('kind', ['other_room', 'private', 'no_admission', 'replacement_session'])
def test_remote_context_cannot_leave_another_or_replaced_call(room, kind):
    from contextlib import nullcontext
    room.publish(connected_channel_id='22', connection_source='astra', connected_session_id='session-one')
    context = deepcopy(PUBLIC)
    if kind == 'other_room':
        context['channel_id'] = '55'
    if kind == 'private':
        context.update(guild_id='', private=True, audience_ids=['33'])
    admission = nullcontext() if kind == 'no_admission' or context['private'] else turn_journal.voice_input(
        session_id='session-one', turn_id='old-input', context=context, speaker='Other person', request='Bye.', fingerprint='2'*64)
    with dialogue_context.use(context), admission:
        if kind == 'replacement_session':
            room.publish(connected_session_id='session-two')
        assert not daily_tools.voice_leave_available()
        with pytest.raises(ValueError):
            daily_tools.execute('discord_voice_leave', {'reason': 'I choose to leave.'})
    assert voice.view()['actions'] == []


@pytest.mark.parametrize('name,args', [('reason', {'question': 'Choose for me'}),
    ('select_tools', {'group': 'notebooks'}), ('read_memory', {'identity': 'private-note'}),
    ('create_activity', {'title': 'Unsolicited', 'purpose': 'Another task'})])
def test_private_voice_decision_refuses_every_other_dispatch(room, monkeypatch, name, args):
    monkeypatch.setattr(memory_agent, 'execute', Mock(side_effect=AssertionError('Other memory dispatch was reached')))
    brain = model_brain(Mock(side_effect=[call(name, **args), call('finish_task')]))
    result = daily_agenda.step(brain, allow_discovery=True)
    saved = turn_journal.recent()[0]
    rejected = next(r for r in saved['receipts'] if r.get('call', {}).get('name') == name)
    assert not rejected['success'] and 'Only discord_voice or finish_task' in rejected['error']
    assert result['end_reason'] == 'native_stop'
    assert voice.view()['actions'] == [] and activities.listing() == []
    memory_agent.execute.assert_not_called()


def test_finishing_private_voice_decision_without_choosing_never_defaults_join(room):
    brain = model_brain(lambda *a, **kw: call('finish_task'))
    assert daily_agenda.step(brain, allow_discovery=True)['end_reason'] == 'native_stop'
    assert voice.view()['actions'] == []
    assert voice.offer() is None
    assert daily_agenda.step(brain, allow_discovery=False) is None
    assert brain.llm.query_tools.call_count == 1


def state_endpoint(monkeypatch):
    from flask import Flask, jsonify
    import discord_state
    monkeypatch.setattr(discord_state, 'summary', lambda: {'on': True, 'counts': {'inbox': 0}})
    tree = ast.parse((Path(daily_agenda.__file__).with_name('app.py')).read_text(encoding='utf-8-sig'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'api_discord_state')
    node.decorator_list = []
    namespace = {'jsonify': jsonify, '_discord_last_visit': {'at': 0}, '_discord_on': lambda: True}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'actual-app-voice-state', 'exec'), namespace)
    app = Flask('voice-choice-state-fixture')
    app.add_url_rule('/api/discord/state', view_func=namespace['api_discord_state'])
    return app.test_client()


def test_actual_dashboard_endpoint_reports_read_only_choice_status(room, monkeypatch):
    pending = voice.offer()
    path = room.root/'astra_workspace'/'discord'/'voice-choice.sqlite3'
    before = path.read_bytes()
    response = state_endpoint(monkeypatch).get('/api/discord/state')
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['voice_choices']['fresh'] is True
    assert payload['voice_choices']['pending']['choice_id'] == pending['choice_id']
    assert payload['counts'] == {'inbox': 0}
    assert path.read_bytes() == before and voice.view()['actions'] == []


def test_actual_dashboard_endpoint_keeps_mirror_status_when_choice_store_fails(room, monkeypatch):
    monkeypatch.setattr(voice, 'view', Mock(side_effect=voice.ChoiceStateError('Voice choice state is unreadable.')))
    response = state_endpoint(monkeypatch).get('/api/discord/state')
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['voice_choices'] == {'available': False, 'state_error': 'Voice choice state is unreadable.'}
    assert payload['counts'] == {'inbox': 0}


def test_fresh_heartbeat_between_journal_and_presentation_still_admits_choice(room, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    room.publish()
    record = turn_journal.record
    def record_and_refresh(*args, **kwargs):
        identity = record(*args, **kwargs)
        clock[0] += .1
        room.publish()
        return identity
    monkeypatch.setattr(turn_journal, 'record', record_and_refresh)
    brain = decision_model('decline')
    result = daily_agenda.step(brain, now=1000, allow_discovery=True)
    assert result['end_reason'] == 'voice_choice_recorded'
    assert turn_journal.recent()[0]['completed'] is True
    assert brain.llm.query_tools.call_count == 1
    assert voice.view()['actions'] == []


@pytest.mark.parametrize('failure', ['withdrawn', 'corrupt'])
def test_presentation_failure_closes_native_journal_without_model_or_action(room, monkeypatch, failure):
    record = turn_journal.record
    def record_and_fail(*args, **kwargs):
        identity = record(*args, **kwargs)
        if failure == 'withdrawn':
            voice.owner_stop()
        else:
            (room.root/'astra_workspace'/'discord'/'voice-choice.sqlite3').write_bytes(b'corrupt scratch SQLite')
        return identity
    monkeypatch.setattr(turn_journal, 'record', record_and_fail)
    brain = decision_model('join')
    result = daily_agenda.step(brain, allow_discovery=True)
    assert result['end_reason'] == ('opportunity_withdrawn' if failure == 'withdrawn' else 'incomplete')
    saved = turn_journal.recent()[0]
    assert saved['completed'] is True and saved['response'] == ''
    assert saved['end_reason'] == result['end_reason']
    brain.llm.query_tools.assert_not_called()
    if failure == 'corrupt':
        assert saved['receipts'][0]['call']['name'] == 'voice_presentation'
        assert saved['receipts'][0]['success'] is False
    else:
        assert voice.view()['actions'] == []


@pytest.mark.parametrize('active', [False, True])
def test_corrupt_choice_store_preserves_ordinary_quiet_work_or_yields_to_active_voice(room, monkeypatch, active):
    import discord_voice_state
    activities.create('Ordinary work', 'Review my notebook', next_step='Choose whether to continue')
    (room.root/'astra_workspace'/'discord'/'voice-choice.sqlite3').write_bytes(b'corrupt scratch SQLite')
    monkeypatch.setattr(discord_voice_state, 'status', lambda: {'running': active, 'connected': active})
    brain = model_brain(lambda *a, **kw: call('finish_task'))
    result = daily_agenda.step(brain)
    if active:
        assert result is None
        brain.llm.query_tools.assert_not_called()
        assert turn_journal.recent() == []
    else:
        assert result['end_reason'] == 'native_stop'
        assert brain.llm.query_tools.call_count == 1
        assert turn_journal.recent()[0]['origin'] == 'solo activity continuation'


def test_corrupt_optional_choice_store_does_not_disable_admitted_native_voice_conversation(room):
    room.publish(connected_channel_id='22', connection_source='astra', connected_session_id='session-one')
    (room.root/'astra_workspace'/'discord'/'voice-choice.sqlite3').write_bytes(b'corrupt scratch SQLite')
    brain = model_brain(lambda *a, **kw: ('Ordinary scoped reply.', []))
    brain.llm.query.return_value = 'Ordinary scoped reply.'
    with dialogue_context.use(PUBLIC), turn_journal.voice_input(session_id='session-one',
            turn_id='ordinary-input', context=PUBLIC, speaker='Other person', request='How are you?', fingerprint='3'*64):
        assert daily_tools.voice_leave_available() is False
        answer, receipts = memory_agent.run(brain.llm, 'How are you?', speaker='Other person',
            daily={'schema': daily_tools.SCHEMA, 'selective_tools': True,
                   'execute': lambda name, args: daily_tools.execute(name, args, brain=brain)})
    assert brain.llm.query_tools.call_count == 1
    assert not receipts
    assert answer == 'Ordinary scoped reply.'


def test_voice_choice_preserves_unshown_due_invitation_in_actual_intention_store(room, monkeypatch):
    import intentions
    monkeypatch.setattr(intentions, 'PATH', room.root/'intentions.sqlite3')
    # Restore this one real reader from source; the room fixture keeps unrelated
    # trigger evaluation out of this test, while mark_presented remains native.
    tree = ast.parse(Path(intentions.__file__).read_text(encoding='utf-8-sig'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'open_opportunities')
    namespace = dict(vars(intentions))
    exec(compile(ast.Module(body=[node], type_ignores=[]), intentions.__file__, 'exec'), namespace)
    monkeypatch.setattr(intentions, 'open_opportunities', namespace['open_opportunities'])
    invitation = {'opportunity_id': 'due-invitation', 'intention_id': 'intent-one',
        'goal_id': 'goal-one', 'kind': 'review', 'raised_at': time.time(),
        'trigger_id': 'due-trigger', 'executed': False, 'presented_in': None}
    db = intentions._connect()
    try:
        db.execute('INSERT INTO goals VALUES (?,?,?,?)', ('goal-one', time.time(), 'active',
            json.dumps({'desired_outcome': 'Unshown invitation unique marker'})))
        db.execute('INSERT INTO opportunities VALUES (?,?,?)',
            (invitation['opportunity_id'], invitation['raised_at'], json.dumps(invitation)))
    finally:
        db.close()
    assert intentions.open_opportunities() == [invitation]
    brain = decision_model('decline')
    result = daily_agenda.step(brain, allow_discovery=True)
    assert result['end_reason'] == 'voice_choice_recorded'
    saved = turn_journal.recent()[0]
    assert 'Unshown invitation unique marker' not in saved['request']
    assert 'select_tools' not in saved['request'] and 'Saved interests' not in saved['request']
    # It was never in this prompt, so it must remain open after the decision and
    # still be discoverable from the persisted native opportunity JSON.
    assert intentions.open_opportunities() == [invitation]
    db = intentions._connect()
    try:
        persisted = json.loads(db.execute('SELECT data FROM opportunities WHERE opportunity_id=?',
            (invitation['opportunity_id'],)).fetchone()['data'])
    finally:
        db.close()
    assert persisted['presented_in'] is None


def test_observed_account_camera_phrase_cannot_escape_private_voice_decision(room, monkeypatch):
    room.publish(humans=[{'id': '33', 'display_name': 'check camera'}])
    original = daily_tools.execute
    operations = []
    def execute(name, args, **kwargs):
        operations.append(name)
        if name == 'observe_room':
            raise AssertionError('Physical camera shortcut reached from an account name')
        return original(name, args, **kwargs)
    monkeypatch.setattr(daily_tools, 'execute', execute)
    brain = decision_model('decline')
    result = daily_agenda.step(brain, allow_discovery=True)
    saved = turn_journal.recent()[0]
    assert memory_agent.wants_camera(saved['request'])
    assert result['end_reason'] == 'voice_choice_recorded'
    assert operations == ['discord_voice']
    assert not any((r.get('arguments') or {}).get('action') == 'observe_room' or
                   (r.get('call') or {}).get('name') == 'observe_room' for r in saved['receipts'])
    assert brain.llm.query_tools.call_count == 1 and voice.view()['actions'] == []
