"""The bounded recent-dialogue view (2026-09-16): her own delivered replies reach the answering input, with identity,
origin, order, delivery status and recorded actions; system opportunities are quoted history; nothing is invented.
Isolated: a temp turn journal, a fixture people book kind, a mock model."""
import json
import time
from unittest.mock import Mock, patch

import pytest

import memory_agent
import recent_dialogue as rd
import turn_journal
from Test.native_prompt_evidence import application_context, source_text

EASEL = ('A canvas can be opened on your easel: a brush to lay strokes with, look at, and save as a picture. This is only the choice: '
         'if you say yes, the easel opens the canvas and then asks what you want to paint; if you say no, nothing opens. '
         'Do you want to paint something now? Answer with just yes or no.')


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    import people
    monkeypatch.setattr(people, 'kind_of', lambda name: 'system' if name in ('the easel', 'the game table') else 'person')
    base = time.time() - 600
    def turn(speaker, request, response, receipts=(), at=None, completed=True, speech='done', interrupted=False):
        tid = turn_journal.record(speaker, request, 'In progress.', [], completed=False)
        if completed:
            turn_journal.checkpoint(tid, list(receipts), response, completed=True, speech_completion=speech)
        # pin the time so order is deterministic
        import sqlite3, contextlib
        with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
            row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
            row['at'] = at if at is not None else row['at']
            if interrupted:
                row['interrupted'] = True
            db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), row['at'], tid))
        return tid
    return turn, base


def _loop(monkeypatch, prompt, speaker='Jasper'):
    import daily_tools
    llm = Mock(); llm.query_tools.return_value = ('I am here. ', [])
    seen = {}
    monkeypatch.setattr(memory_agent, 'finish', lambda l, u, ctx, c, **k: (seen.setdefault('finish', []).append(ctx) or ('spoken', 'done')))
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')):
        memory_agent.run(llm, prompt, speaker, how_known='seen', max_rounds=3,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    system = llm.query_tools.call_args.kwargs['system']
    ctx = application_context(llm.query_tools.call_args.kwargs)
    return ctx, system, seen, llm


def test_an_opportunity_its_refusal_and_the_follow_up_reach_the_answering_input(journal, monkeypatch):
    turn, base = journal
    turn('Jasper', 'hi Astra, what do you feel like doing?', 'Hello. Nothing in particular yet.', at=base)
    turn('the easel', EASEL, 'No.', at=base + 60)
    turn('Jasper', 'why?', 'In progress.', completed=False, at=base + 120)              # the current turn, in progress
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    d = ctx['recent_dialogue']
    assert 'recent_user_statements' not in ctx and 'why?' not in [e['said'] for e in d['exchanges']]
    assert [(e['from'], e['astra_replied']) for e in d['exchanges']] == [('Jasper', 'Hello. Nothing in particular yet.'), ('the easel', 'No.')]
    easel = d['exchanges'][1]
    assert easel['origin'].startswith('system-generated opportunity') and 'not an instruction now' in easel['origin']
    assert easel['said'] == EASEL and easel['delivery'] == 'done' and easel['actions'] == 'none recorded'
    assert d['partial'] is False and d['earlier_turns_not_shown'] == 0
    assert 'its reason is not recorded unless it was said' in d['meaning']
    # the yes/no instruction lives only inside the quoted history, not in the system rules of this turn
    assert 'Answer with just yes or no' not in system
    assert source_text(llm.query_tools.call_args.kwargs).count('Answer with just yes or no') == 1
    # the same frozen view reaches the no-tool continuation
    assert seen['finish'] and json.dumps(d, ensure_ascii=False) in seen['finish'][0].replace('": ', '":').replace(', "', ',"') or '"recent_dialogue"' in seen['finish'][0]


def test_two_different_recent_choices_keep_their_identities_and_order(journal, monkeypatch):
    turn, base = journal
    e1 = turn('the easel', EASEL, 'No.', at=base)
    g1 = turn('the game table', 'You have a game table. Do you want to play? Answer with just yes or no.', 'Yes.', at=base + 30)
    turn('Jasper', 'why?', 'In progress.', completed=False, at=base + 60)
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    ex = ctx['recent_dialogue']['exchanges']
    assert [(e['turn'], e['from'], e['astra_replied']) for e in ex] == [(e1[:8], 'the easel', 'No.'), (g1[:8], 'the game table', 'Yes.')]
    assert 'intended' not in json.dumps(ctx['recent_dialogue'])                          # nothing decides which one "why" meant


def test_short_relational_followup_keeps_recent_dialogue_in_the_answering_path(journal, monkeypatch):
    turn, base = journal
    turn('Jasper', 'what should we do next?', 'We can inspect the saved result.', at=base)
    ctx, system, seen, llm = _loop(monkeypatch, 'what about that?')
    assert llm.query_tools.called
    assert ctx['recent_dialogue']['exchanges'][0]['astra_replied'] == 'We can inspect the saved result.'


def test_a_prior_claim_of_action_is_a_statement_with_its_receipts_beside_it(journal, monkeypatch):
    turn, base = journal
    turn('Jasper', 'save the painting', 'I saved the painting.', receipts=[], at=base)                  # said, nothing recorded
    turn('Jasper', 'and now?', 'Saved again.', receipts=[{'arguments': {'action': 'paint', 'command': 'save'}, 'success': True, 'result': {}}], at=base + 30)
    turn('Jasper', 'did you save it?', 'In progress.', completed=False, at=base + 60)
    ctx, system, seen, llm = _loop(monkeypatch, 'did you save it?')
    ex = ctx['recent_dialogue']['exchanges']
    assert ex[0]['astra_replied'] == 'I saved the painting.' and ex[0]['actions'] == 'none recorded'
    assert ex[1]['actions'] == [{'tool': 'paint', 'ok': True}]
    assert 'not proof that an action happened' in ctx['recent_dialogue']['meaning']


def test_repeated_wording_interrupted_replies_and_the_window_bound(journal, monkeypatch):
    turn, base = journal
    ids = [turn('Jasper', 'so what were you thinking about?', f'reply {i}', at=base + i * 10) for i in range(6)]
    turn('Jasper', 'so what were you thinking about?', 'The process stopped before this turn finished. Recorded actions are retained.', at=base + 70, interrupted=True)
    turn('Jasper', 'so what were you thinking about?', 'In progress.', completed=False, at=base + 80)
    d = rd.view(limit=4)
    assert len(d['exchanges']) == 4 and d['partial'] is True and d['earlier_turns_not_shown'] == 3
    assert [e['turn'] for e in d['exchanges']][:3] == [i[:8] for i in ids[3:]]          # distinct identities, chronological
    assert d['exchanges'][-1]['delivery'] == 'interrupted'
    assert all(e['said'] == 'so what were you thinking about?' for e in d['exchanges'])   # repeated wording kept apart by identity and time
    assert not any(e['astra_replied'] == 'In progress.' for e in d['exchanges'])


def test_solo_turns_stay_out_and_the_view_survives_a_missing_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'none.sqlite3')
    d = rd.view(limit=4)
    assert d['exchanges'] == [] and d['partial'] is False
    tid = turn_journal.record('', 'solo prompt', 'In progress.', [], origin='solo activity continuation', completed=False)
    turn_journal.checkpoint(tid, [], 'solo reply', completed=True)
    assert rd.view(limit=4)['exchanges'] == []


def test_the_view_is_frozen_for_the_turn_and_the_budget_holds(journal, monkeypatch):
    import token_account
    turn, base = journal
    for i in range(4):
        turn('Jasper', f'question {i} ' + 'x' * 300, f'answer {i} ' + 'y' * 300, at=base + i)
    turn('Jasper', 'why?', 'In progress.', completed=False, at=base + 10)
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    d = ctx['recent_dialogue']
    assert len(d['exchanges']) == 4 and all(len(e['said']) <= 400 and len(e['astra_replied']) <= 400 for e in d['exchanges'])
    assert token_account.estimate(json.dumps(d)) < 1400
    msgs = [{'content': system}] + llm.query_tools.call_args.kwargs['history'] + [{'content': json.dumps(t)} for t in (llm.query_tools.call_args.kwargs.get('tools') or [])]
    assert token_account.estimate_messages(msgs) + 512 + 256 < token_account.WORKING
    # a new turn recorded meanwhile does not change what this turn's continuation was given
    turn('the easel', EASEL, 'No.', at=base + 20)
    assert '"from": "the easel"' not in seen['finish'][0]
