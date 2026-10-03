import ast
from collections import deque
import json
from pathlib import Path
import threading
import time
from unittest.mock import patch

import daily_tools
import proprioception
import world_state


def test_action_history_is_durable_deduplicated_and_unknown_stays_unknown(tmp_path):
    with patch.object(world_state, 'PATH', tmp_path / 'world.sqlite3'):
        event = {'event_id': 'session:1', 'at': time.time(), 'action': 'wander',
                 'source': 'body_automatic', 'outcome': 'requested'}
        observation = {'position': [0, 0], 'action_sources': [event]}
        world_state.observe(observation)
        world_state.observe(observation)
        world_state._BODY.clear()
        history = world_state.body_history()
        assert len(history) == 1
        assert history[0]['source'] == 'body_automatic'
        event = {**event, 'event_id': 'session:2', 'source': 'invented'}
        world_state.observe({**observation, 'action_sources': [event]})
        assert world_state.body_history()[0]['source'] == 'unknown'


def test_invalid_history_does_not_replace_observation(tmp_path):
    with patch.object(world_state, 'PATH', tmp_path / 'world.sqlite3'):
        world_state.observe({'position': [0, 0]})
        before = dict(world_state._BODY)
        try:
            world_state.observe({'position': [1, 1], 'action_sources': [{'event_id': 'bad', 'at': float('nan')}]})
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid time accepted')
        assert world_state._BODY == before
        assert world_state.body_history() == []


def test_current_command_does_not_get_an_old_or_automatic_action(tmp_path):
    from types import SimpleNamespace
    with patch.object(world_state, 'PATH', tmp_path / 'world.sqlite3'):
        now = time.time()
        events = [
            {'event_id': 'new:0', 'at': now - 60, 'command_id': 'vi2', 'source': 'body_automatic'},
            {'event_id': 'new:1', 'at': now, 'command_id': 'vi2', 'source': 'astra_choice'},
            {'event_id': 'new:2', 'at': now, 'command_id': 'vi3', 'source': 'body_automatic'},
        ]
        world_state.observe({'publisher':{'id':'new'},'position': [0, 0], 'action_sources': events})
        brain = SimpleNamespace(_last_body_command={'command_id': 'vi2', 'requested_at': now - 1,
            'source': 'astra_choice', 'movement_completed': False})
        import body_sense
        senses=body_sense.from_states({'present':True,'ts':now,'publisher_id':'new'}, {}, now)
        with patch.object(body_sense,'read',return_value=senses):
            result = daily_tools.execute('read_body', {}, brain=brain)
        assert [a['event_id'] for a in result['actions']] == ['new:1']
        assert result['actions'][0]['deliberate_model_choice'] is True
        assert result['action_requested_this_turn']['movement_completed'] is False


def test_low_prediction_score_does_not_claim_external_control():
    state = {'present': True, 'efference': {'agency': 0.01, 'alien': 0.9, 'said': 'Not mine.'}}
    with patch.object(proprioception, 'read', return_value=state):
        assert 'source needs an action record' in proprioception.describe()
        report = proprioception.report()
    assert 'Not mine.' not in report
    assert 'do not identify who chose movement' in report


def test_command_cannot_be_completed_by_a_different_publisher(tmp_path):
    with patch.object(world_state,'PATH',tmp_path/'world.sqlite3'):
        now=time.time()
        command={'command_id':'vi-test-1','target':'ball','action':'attend',
                 'requested_at':now-1,'publisher_id':'first'}
        world_state.observe({'publisher':{'id':'second'},'position':[0,0],
            'action_sources':[{'event_id':'second:1','at':now,'action':'attend',
                'command_id':'vi-test-1','target':'ball','outcome':'looked'}]})
        current={'body_live':True,'publisher_id':'second','attention':'ball',
            'last_body_action':{'at':now,'verb':'attend','id':'ball','command_id':'vi-test-1','outcome':'looked'}}
        result=world_state.command_outcome(command,current)
        assert result['completion_status']=='pending'
        assert not result['movement_completed']


def test_missing_body_feed_does_not_present_historical_actions_as_current():
    import body_sense
    with patch.object(body_sense,'read',return_value=body_sense.from_states({}, {}, time.time())), \
         patch.object(world_state,'body_history') as history:
        result=daily_tools.execute('read_body',{})
    assert result['actions']==[]
    history.assert_not_called()


def test_delivery_id_does_not_replace_pose_and_preserves_origin():
    tree = ast.parse(Path('app.py').read_text(encoding='utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_enqueue_vessel_intent')
    scope = {'_vessel_intent_id': 0, '_vessel_intent_session': 'first-boot', '_vessel_lock': threading.Lock(), '_vessel_intents': deque(), 'time': time}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'enqueue', 'exec'), scope)
    op = scope['_enqueue_vessel_intent']({'op': 'pose', 'id': 'wave', 'source': 'astra_choice'})
    assert op['id'] == 'vifirst-boot-1'
    assert op['pose'] == 'wave'
    assert op['source'] == 'astra_choice'
    assert abs(op['issued_at'] - time.time()) < 1
    scope.update(_vessel_intent_id=0, _vessel_intent_session='second-boot')
    next_op = scope['_enqueue_vessel_intent']({'op': 'pose', 'id': 'wave'})
    assert next_op['id'] != op['id']


def test_automatic_body_templates_do_not_reach_speech():
    from unittest.mock import Mock
    tree = ast.parse(Path('app.py').read_text(encoding='utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_maybe_idle_speak')
    mouth, utterance = Mock(), Mock()
    scope = {'_last_idle_speak_ts': 0, '_last_idle_line': '', 'cognitive_lock': threading.Lock(),
             'watch_status': lambda: {'on': False}, '_MIC_OPEN': [False], 'time': time,
             'last_human_time': 0, 'last_interaction_time': 0, 'mouth': mouth,
             '_record_utterance': utterance, 'log': Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'body_status', 'exec'), scope)
    with patch('waking_mind.is_asleep', return_value=False), patch('waking_mind.should_idle_speak', return_value=True):
        scope['_maybe_idle_speak']({'want': 'I am reaching for something. I did not decide to.'})
    utterance.assert_not_called()
    mouth.speak.assert_not_called()
    scope['log'].info.assert_called_once()
