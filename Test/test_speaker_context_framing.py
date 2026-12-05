"""Part 1 of the conversation-integration repair (2026-09-16): the automatic speaker context is identity only; stored facts
come through a scoped read_person; the message being answered is current-turn material, never a historical encounter;
the person-write rule speaks of facts about the speaker, not advice to her. Isolated: a fixture profile, no live records."""
import json
import time
from unittest.mock import Mock, patch

import grounded_present as gp
import memory_agent
import person_memory
from Test.native_prompt_evidence import application_context

NOW = time.time()


def profile(extra_encounters=()):
    return {'canonical_name': 'Jasper', 'full_name': 'Jasper Smart', 'person_id': 'p-1',
            'facts': [{'text': 'Jasper asks about dreams and sleep as a way to open up shared reflection', 'source': 'conversation', 'at': NOW - 90000},
                      {'text': 'Jasper likes tea', 'source': 'testimony', 'at': NOW - 80000},
                      {'text': 'old fact, superseded', 'source': 'testimony', 'at': NOW - 70000, 'superseded_at': NOW - 100},
                      {'text': 'Jasper avoids forced comparisons and engages more openly when asked directly', 'source': 'conversation', 'at': NOW - 60000}],
            'encounters': [{'at': NOW - 3600, 'evidence': 'assumed, by sight', 'summary': 'hey, its great to see you, what have you been up to?'},
                           {'at': NOW - 1800, 'evidence': 'assumed, by sight', 'summary': 'so what were you thinking about yesterday?'}] + list(extra_encounters)}


def test_the_automatic_speaker_context_is_identity_only(monkeypatch):
    monkeypatch.setattr(person_memory, 'profile', lambda who: profile())
    monkeypatch.setattr(memory_agent, 'runtime_identity_context',
                        lambda: 'IDENTITY-FIXTURE: I am Astra; I keep my own charter.')
    llm = Mock(); llm.query_tools.return_value = ('I am well. ', [])
    monkeypatch.setattr(memory_agent, 'finish', lambda *a, **k: ('I am well.', 'done'))
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}):
        memory_agent.run(llm, 'so what were you thinking about?', 'Jasper', how_known='seen', conversation={'emit': lambda s: None})
    system = llm.query_tools.call_args.kwargs['system']
    assert system.startswith('IDENTITY-FIXTURE: I am Astra; I keep my own charter.\n')
    ctx = application_context(llm.query_tools.call_args.kwargs)
    rec = ctx['speaker_context']['record']
    assert rec['person'] == 'Jasper' and rec['facts_on_file'] == 3 and 'facts' not in rec and 'encounter_records' not in rec
    assert 'not what the speaker intends now' in rec['note']
    assert 'forced comparisons' not in system and 'shared reflection' not in system     # no keyword-selected facts ride along
    # 20261020-2000: commit 9a0f17333 (12-13 Oct) reworded the line to add symbolic-object evidence; still identity
    assert 'speaker_context carries identity and separate symbolic-object evidence when supplied' in system


def test_read_person_keeps_the_message_being_answered_out_of_history(monkeypatch):
    current = 'if you saying you are tired then sitting or lying down to relax is always a option'
    monkeypatch.setattr(person_memory, 'profile', lambda who: profile([{'at': NOW - 0.05, 'evidence': 'assumed, by sight', 'summary': current}]))
    memory_agent._TURN_STARTED_AT = NOW
    out = memory_agent.execute({'action': 'read_person', 'person': 'Jasper'}, current)
    assert out['current_turn'] == {'count': 1, 'meaning': 'the message being answered (and anything saved from it this turn); current material, not a historical record'}
    assert all(e['summary'] != current for e in out['encounter_records'])
    assert out['facts_scope'].startswith('3 of 3 stored facts') and 'not what the speaker means now' in out['facts_scope']
    # genuine earlier encounters that resemble the question still come back (a later turn: the profile has no fresh echo)
    monkeypatch.setattr(person_memory, 'profile', lambda who: profile())
    memory_agent._TURN_STARTED_AT = NOW + 60
    out2 = memory_agent.execute({'action': 'read_person', 'person': 'Jasper'}, 'what were you thinking about?')
    assert [e['summary'] for e in out2['encounter_records']] == ['so what were you thinking about yesterday?']
    assert 'current_turn' not in out2
    # explicit reads still rank facts by resemblance and page
    assert out2['facts'][0]['text'].startswith('Jasper avoids forced comparisons') and out2['total_facts'] == 3 and out2['next_offset'] is None


def test_the_present_lists_a_person_read_as_a_scoped_retrieval():
    receipt = {'arguments': {'action': 'read_person', 'person': 'Jasper', 'offset': 0}, 'tool_arguments': {'offset': 0}, 'success': True,
               'result': {'person': 'Jasper', 'facts': [{'text': 'a'}, {'text': 'b'}], 'facts_scope': '2 of 48 stored facts, chosen by resemblance to the current message; past statements, not what the speaker means now',
                          'encounter_records': [{'summary': 'x'}], 'current_turn': {'count': 1}, 'total_facts': 48, 'next_offset': 8}}
    p = gp.build(body=None, receipts=[receipt], speaker='Jasper', now=NOW)
    r = p['retrievals'][0]
    assert r['tool'] == 'read_person' and r['returned'] == 2 and r['earlier_encounters'] == 1 and r['current_turn_items'] == 1
    assert r['scope'].startswith('2 of 48') and 'not the subject of the question' in r['covers']
    assert "what the speaker means now: not in their stored facts" in p['unknowns']


def test_the_person_write_rule_names_facts_about_the_speaker_not_advice_to_her():
    assert 'Advice, suggestions or instructions addressed to you' in memory_agent.SYSTEM
    assert 'do not call save_person' in memory_agent.SYSTEM
    assert 'states a fact or preference about themselves, or asks you to remember something about them, call save_person' in memory_agent.SYSTEM
    assert 'For personal questions, answer directly from speaker_context' not in memory_agent.SYSTEM
