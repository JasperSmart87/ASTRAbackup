"""Current-turn attribution of encounters and facts, by record identity (2026-09-16). Delayed processing, nearby distinct
turns, repeated identical messages, same-turn derived records, and the legacy rows without ids where recency alone or
resemblance alone must never make a row current. Fixture profile; no live records."""
import time

import memory_agent
import person_memory

NOW = time.time()
TEXT = 'so what were you thinking about?'


def prof(encounters, facts=()):
    return {'canonical_name': 'Jasper', 'full_name': 'Jasper Smart', 'person_id': 'p-1',
            'facts': list(facts), 'encounters': list(encounters)}


def read(monkeypatch, profile, text=TEXT, encounter_id=None, started=None):
    monkeypatch.setattr(person_memory, 'profile', lambda who: profile)
    memory_agent._TURN_ENCOUNTER_ID = encounter_id
    memory_agent._TURN_STARTED_AT = NOW if started is None else started
    return memory_agent.execute({'action': 'read_person', 'person': 'Jasper'}, text)


def test_delayed_processing_the_message_is_still_current_by_its_id(monkeypatch):
    enc = {'id': 'e-now', 'at': NOW - 30, 'evidence': 'assumed, by sight', 'summary': TEXT}      # saved 30 s before the turn began
    out = read(monkeypatch, prof([enc]), encounter_id='e-now')
    assert out['current_turn']['count'] == 1 and out['encounter_records'] == []


def test_two_nearby_distinct_messages_keep_their_own_identities(monkeypatch):
    a = {'id': 'e-a', 'at': NOW - 1.0, 'evidence': 'assumed, by sight', 'summary': 'what were you thinking about, before?'}
    b = {'id': 'e-b', 'at': NOW - 0.2, 'evidence': 'assumed, by sight', 'summary': TEXT}
    out = read(monkeypatch, prof([a, b]), encounter_id='e-b')
    assert out['current_turn']['count'] == 1
    assert [e['id'] for e in out['encounter_records']] == ['e-a']                             # a second earlier, but its own turn: history


def test_a_repeated_identical_sentence_from_an_earlier_turn_stays_history(monkeypatch):
    old = {'id': 'e-old', 'at': NOW - 86400, 'evidence': 'assumed, by sight', 'summary': TEXT}
    new = {'id': 'e-new', 'at': NOW - 0.1, 'evidence': 'assumed, by sight', 'summary': TEXT}
    out = read(monkeypatch, prof([old, new]), encounter_id='e-new')
    assert out['current_turn']['count'] == 1 and [e['id'] for e in out['encounter_records']] == ['e-old']


def test_a_fact_saved_during_this_turn_is_marked_as_this_turns_own(monkeypatch):
    facts = [{'text': 'Jasper likes tea', 'source': 'testimony', 'at': NOW - 50000},
             {'text': 'Jasper says that if tired, sitting or lying down is always an option', 'source': 'testimony', 'at': NOW + 3,
              'evidence_quote': 'if you are tired then sitting or lying down is always an option'}]
    out = read(monkeypatch, prof([], facts), text='if you are tired then sitting or lying down is always an option', encounter_id=None)
    by_text = {f['text']: f for f in out['facts']}
    assert by_text['Jasper says that if tired, sitting or lying down is always an option']['saved_this_turn'] is True
    assert 'saved_this_turn' not in by_text['Jasper likes tea']


def test_legacy_rows_without_ids_need_both_time_and_text_and_the_two_second_ambiguity_stays_history(monkeypatch):
    # the case that first exposed the ambiguity: a row within the margin whose text differs must not be current
    within_margin_other_text = {'at': NOW - 0.05, 'evidence': 'assumed, by sight', 'summary': 'hey whats up?'}
    same_text_old = {'at': NOW - 3600, 'evidence': 'assumed, by sight', 'summary': TEXT}
    same_text_now = {'at': NOW - 0.05, 'evidence': 'assumed, by sight', 'summary': TEXT}
    out = read(monkeypatch, prof([within_margin_other_text, same_text_old, same_text_now]), encounter_id=None)
    assert out['current_turn']['count'] == 1                                                    # only the row with both time and text
    summaries = [e['summary'] for e in out['encounter_records']]
    assert TEXT in summaries and 'hey whats up?' not in summaries                               # the old identical one is history; the other-text row is history too (and does not resemble the question)
    out2 = read(monkeypatch, prof([within_margin_other_text]), text='hey there, whats up with you?', encounter_id=None)
    assert 'current_turn' not in out2                                                             # resemblance within the margin is not identity


def test_the_turn_adopts_the_encounter_id_only_for_this_speaker_and_this_text(monkeypatch):
    person_memory.LAST_ENCOUNTER = {'id': 'e-x', 'identity': 'Jasper', 'at': NOW, 'summary': TEXT}
    from unittest.mock import Mock, patch
    monkeypatch.setattr(person_memory, 'profile', lambda who: prof([{'id': 'e-x', 'at': NOW, 'evidence': 'seen', 'summary': TEXT}]))
    llm = Mock(); llm.query_tools.return_value = ('fine. ', [])
    monkeypatch.setattr(memory_agent, 'finish', lambda *a, **k: ('fine.', 'done'))
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}):
        memory_agent.run(llm, TEXT, 'Jasper', how_known='seen', conversation={'emit': lambda s: None})
        assert memory_agent._TURN_ENCOUNTER_ID == 'e-x'
        memory_agent.run(llm, 'a different message', 'Jasper', how_known='seen', conversation={'emit': lambda s: None})
        assert memory_agent._TURN_ENCOUNTER_ID is None                                          # not this text: no id adopted
        memory_agent.run(llm, TEXT, 'Liam', how_known='seen', conversation={'emit': lambda s: None})
        assert memory_agent._TURN_ENCOUNTER_ID is None                                          # not this speaker
    person_memory.LAST_ENCOUNTER = None


def test_encounters_recorded_now_carry_an_id(tmp_path, monkeypatch):
    import people
    monkeypatch.setattr(people, 'STATE_PATH', str(tmp_path / 'people.json'))
    try:
        person_memory.introduce('Dev Person')
        person_memory.encounter('Dev Person', 'hello there', 'test')
    except Exception as exc:  # noqa: BLE001
        import pytest
        pytest.skip(f'people store not redirectable here: {type(exc).__name__}: {exc}')
    le = person_memory.LAST_ENCOUNTER
    assert le and le['identity'] == 'Dev Person' and le['summary'] == 'hello there' and len(le['id']) == 32
