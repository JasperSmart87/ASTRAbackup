"""X1 (W15 pilot, 2026-09-15): 'decide for yourself whether to rest' never armed the loop's bounded decision repair.

The trigger recognised 'decide whether to rest' with nothing between the verb and 'whether'. The rest tool
was offered; the repair existed; it did not fire. This replays her exact tool sequence from the journal
(read_body recovery, read_body summary, prose 'I will rest for one minute') against the loop, before and
after the trigger fix, without deciding for her: the fourth reply is a mock in each branch.
"""
import json
import re
from unittest.mock import Mock, patch

import pytest

import memory_agent

X1_PROMPT = 'Read your body now and your last two rests, then decide for yourself whether to rest for one minute. Say what you decide and why.'
PROSE = ('My body is currently standing with moderate effort (0.551) and stable balance. Recent rests show fatigue recovery patterns. '
         'Given the fatigue levels and recent activity, I will rest for one minute.')


def call(name, args):
    return ('', [{'id': 'c', 'function': {'name': name, 'arguments': json.dumps(args)}}])


@pytest.mark.parametrize('text, armed', [
    ('decide whether to rest', True),
    ('decide for yourself whether to rest for one minute', True),          # X1's phrasing
    ('choose whether you want to rest', True),
    ('decide to rest', True),
    ('please decide, for your own sake, whether to rest', True),
    ('you decided earlier; do not rest now', False),
    ('tell me about rest', False),
    ('decide what to paint', False),
])
def test_the_decision_trigger_recognises_a_decision_about_rest_with_words_in_between(text, armed):
    assert bool(memory_agent.BODY_DECISION.search(text)) is armed


def _run(replies, monkeypatch):
    llm = Mock()
    llm.query_tools.side_effect = replies
    llm.query.return_value = 'answer'
    executed = []
    def execute(name, args, brain=None):
        executed.append((name, args))
        if name == 'read_body':
            return {'sensations': {'skeletal': {'available': False}, 'internal': {'available': False}}, 'recovery_history': []}
        if name == 'rest':
            return {'started': True, 'minutes': args.get('minutes')}
        return {}
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: 'spoken answer')
    import daily_tools
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('body_sense.compact', return_value={}):
        text, receipts = memory_agent.run(llm, X1_PROMPT, 'Jasper', max_rounds=12,
                                          daily={'schema': daily_tools.SCHEMA, 'execute': execute, 'selective_tools': True},
                                          conversation={'emit': lambda s: None})
    return text, receipts, executed, llm


def test_x1_replay_now_reaches_the_bounded_repair_and_a_rest_call_is_recorded(monkeypatch):
    replies = [call('read_body', {'detail': 'recovery', 'recovery_limit': 2}), call('read_body', {'detail': 'summary'}),
               (PROSE, []), call('rest', {'minutes': 1}), ('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    text, receipts, executed, llm = _run(replies, monkeypatch)
    names = [(r.get('call') or {}).get('name') or (r.get('arguments') or {}).get('action') for r in receipts]
    assert 'rest' in names and ('rest', {'minutes': 1}) in executed
    repair = [m for c in llm.query_tools.call_args_list for m in (c.kwargs.get('history') or []) if m.get('role') == 'user' and 'No action decision was executed' in m.get('content', '')]
    assert repair, 'the neutral repair line was not put to her'
    assert 'finish_task' in repair[0]['content'] and 'rest' in repair[0]['content']     # both choices offered, none preferred


def test_x1_replay_where_she_still_does_not_choose_ends_unresolved_and_scored_separately(monkeypatch):
    replies = [call('read_body', {'detail': 'recovery', 'recovery_limit': 2}), call('read_body', {'detail': 'summary'}),
               (PROSE, []), (PROSE, [])]
    text, receipts, executed, llm = _run(replies, monkeypatch)
    assert ('rest', {'minutes': 1}) not in executed                                     # prose is never turned into a call
    last = receipts[-1]
    assert last['call']['name'] == 'body_decision' and last['success'] is False
    assert text == 'I did not complete the action decision. No rest was started.'
    assert sum(1 for c in llm.query_tools.call_args_list) == 4                          # exactly one repair round
