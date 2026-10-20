"""ASTRA_SEE_WORDING_OFFERS_CAMERA and ASTRA_TOKEN_SIGHTING (2026-10-13 seewording batch)."""
import base64, json
from unittest.mock import Mock, patch
import pytest
import memory_agent


@pytest.mark.parametrize("text", [
    "Can you see me? The old silver key in front of your camera stands for me.",
    "What do you see?", "what can you see right now", "Look at this", "look at me",
    "I'm holding this up to the camera", "what's in front of you?", "do you see the key?",
])
def test_seeing_wording_offers_camera(monkeypatch, text):
    monkeypatch.delenv("ASTRA_SEE_WORDING_OFFERS_CAMERA", raising=False)
    assert memory_agent.wants_camera(text)
    assert "observe_room" in memory_agent.requested_tool_names(text)


@pytest.mark.parametrize("text", [
    "I see what you mean", "see you later", "let's see", "can you see why that matters?",
    "how was your day?", "I can see your point",
])
def test_other_see_wording_does_not(monkeypatch, text):
    monkeypatch.delenv("ASTRA_SEE_WORDING_OFFERS_CAMERA", raising=False)
    assert not memory_agent.wants_camera(text)


def test_switch_off_is_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_SEE_WORDING_OFFERS_CAMERA", "0")
    assert not memory_agent.wants_camera("Can you see me?")
    assert memory_agent.wants_camera("look through your camera")


def test_e2e_key_in_front_of_camera_is_observed_and_recorded(monkeypatch, tmp_path, capsys):
    import activities, life_record, threads, turn_journal, daily_tools, people, dialogue_context
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(people, 'STATE_PATH', str(tmp_path / 'people.json'))
    monkeypatch.delenv("ASTRA_SEE_WORDING_OFFERS_CAMERA", raising=False)
    monkeypatch.delenv("ASTRA_TOKEN_SIGHTING", raising=False)
    with dialogue_context.use({'kind': 'local'}):
        people.register_agent('Astra Keeper')
        people.set_token('Astra Keeper', 'old silver key')
        assert people.token_phrases() == {'old silver key': 'Astra Keeper'}
        brain = Mock()
        brain.artificer.eyes.snap_view.return_value = {'ok': True, 'b64': base64.b64encode(b'jpeg').decode()}
        brain.llm.vision.return_value = 'An old silver key lies on the desk in front of the camera.'
        receipts_seen = []
        def execute(name, args):
            return daily_tools.execute(name, args, 'Astra Keeper', brain)
        llm = Mock()
        llm.query_tools.return_value = ('I can see the old silver key, so you are here. ', [])
        llm.query.return_value = 'I can see the old silver key, so you are here.'
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
            out, receipts = memory_agent.run(llm, "Can you see me? The old silver key in front of your camera stands for me.",
                                             'Astra Keeper', how_known='introduced themselves', max_rounds=2,
                                             daily={'schema': daily_tools.SCHEMA, 'execute': execute, 'selective_tools': True},
                                             conversation={'emit': lambda s: None})
        obs = [r for r in receipts if r.get('success') and (r.get('arguments') or {}).get('action') == 'observe_room']
        assert obs, receipts
        assert obs[0]['result']['represented_agents'] == ['Astra Keeper']
        assert brain.llm.vision.called
        token = (json.loads((tmp_path / 'people.json').read_text()).get('Astra Keeper') or {}).get('token') or {}
        assert token.get('seen', 0) >= 1
        sent = " ".join(str(c) for c in llm.query.call_args_list + llm.query_tools.call_args_list)
        assert 'old silver key lies on the desk' in sent
    logged = capsys.readouterr().out
    assert '[SEE_OFFER]' in logged and '[TOKEN_SEEN]' in logged


# ---- ASTRA_TOKEN_HEDGED_OK ----
@pytest.fixture
def keeper(monkeypatch, tmp_path):
    import people, dialogue_context
    path = tmp_path / 'people.json'
    monkeypatch.setattr(people, 'STATE_PATH', str(path))
    monkeypatch.delenv('ASTRA_TOKEN_HEDGED_OK', raising=False)
    with dialogue_context.use({'kind': 'local'}):
        people.register_agent('Astra Keeper')
        people.set_token('Astra Keeper', 'old silver key')
        yield people, (lambda: json.loads(path.read_text())['Astra Keeper'].get('token') or {})


@pytest.mark.parametrize('desc', [
    'There appears to be an old silver key on the desk.', 'It seems an old silver key is on the table.',
    'The object looks like an old silver key.', 'That might be an old silver key.', 'It could be an old silver key.'])
def test_hedged_wording_is_a_tentative_sighting(keeper, desc):
    people, token = keeper
    assert people.notice_tokens(desc, detail=True) == [{'agent': 'Astra Keeper', 'confidence': 'tentative'}]
    t = token()
    assert t.get('tentative_seen') == 1 and not t.get('seen')   # never counted as a clear sighting


def test_plain_wording_is_clear_and_old_return_shape_kept(keeper):
    people, token = keeper
    assert people.notice_tokens('An old silver key lies on the desk.') == ['Astra Keeper']
    assert token().get('seen') == 1 and not token().get('tentative_seen')
    assert people.notice_tokens('It looks like an old silver key.') == []   # tentative never returned without detail


@pytest.mark.parametrize('desc', [
    'There is no old silver key here.', 'That is not an old silver key, it seems.',
    "I can't see an old silver key.", 'Error: the old silver key could be anywhere.',
    'Camera unavailable; maybe an old silver key.', 'No camera, so the old silver key might be there.',
    'The old silver key appears to be missing.'])
def test_failures_and_negations_never_match(keeper, desc):
    people, token = keeper
    assert people.notice_tokens(desc, detail=True) == []
    assert token().get('seen', 0) == 0 and token().get('tentative_seen', 0) == 0


def test_switch_off_is_old_behaviour(keeper, monkeypatch):
    people, token = keeper
    monkeypatch.setenv('ASTRA_TOKEN_HEDGED_OK', '0')
    assert people.notice_tokens('There appears to be an old silver key.', detail=True) == []
    assert 'tentative_seen' not in token()
    assert people.notice_tokens('An old silver key lies here.') == ['Astra Keeper']


def test_e2e_hedged_description_is_tentative_and_logged(monkeypatch, tmp_path, capsys):
    import activities, life_record, threads, turn_journal, daily_tools, people, dialogue_context
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(people, 'STATE_PATH', str(tmp_path / 'people.json'))
    for k in ('ASTRA_SEE_WORDING_OFFERS_CAMERA', 'ASTRA_TOKEN_SIGHTING', 'ASTRA_TOKEN_HEDGED_OK'):
        monkeypatch.delenv(k, raising=False)
    with dialogue_context.use({'kind': 'local'}):
        people.register_agent('Astra Keeper')
        people.set_token('Astra Keeper', 'old silver key')
        brain = Mock()
        brain.artificer.eyes.snap_view.return_value = {'ok': True, 'b64': base64.b64encode(b'jpeg').decode()}
        brain.llm.vision.return_value = 'There appears to be an old silver key held in front of the camera.'
        llm = Mock()
        llm.query_tools.return_value = ('I think I can see the old silver key. ', [])
        llm.query.return_value = 'I think I can see the old silver key.'
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
            out, receipts = memory_agent.run(llm, "Can you see me? The old silver key in front of your camera stands for me.",
                                             'Astra Keeper', how_known='introduced themselves', max_rounds=2,
                                             daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a: daily_tools.execute(n, a, 'Astra Keeper', brain), 'selective_tools': True},
                                             conversation={'emit': lambda s: None})
        obs = [r for r in receipts if r.get('success') and (r.get('arguments') or {}).get('action') == 'observe_room']
        assert obs, receipts
        assert obs[0]['result']['represented_agents'] == []
        assert obs[0]['result']['tentatively_represented_agents'] == ['Astra Keeper']
        token = json.loads((tmp_path / 'people.json').read_text())['Astra Keeper']['token']
        assert token.get('tentative_seen') == 1 and not token.get('seen')
    logged = capsys.readouterr().out
    assert "('Astra Keeper', 'tentative')" in logged
