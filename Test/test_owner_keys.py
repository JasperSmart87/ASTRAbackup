"""ASTRA_OWNER_KEYS (PREDECLARATION_22): the owner of each part of a recent exchange in the KEY of the prompt copy. Off by default; on, only the copy that reaches a model changes. Isolated: a temp turn journal, a mock model."""
import copy
import json
import time
from unittest.mock import Mock, patch

import pytest

import memory_agent
import recent_dialogue as rd
import turn_journal
from Test.native_prompt_evidence import application_context


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    import people
    monkeypatch.setattr(people, 'kind_of', lambda name: 'system' if name in ('the easel', 'the game table') else 'person')
    base = time.time() - 600

    def turn(speaker, request, response, receipts=(), at=None, completed=True):
        tid = turn_journal.record(speaker, request, 'In progress.', [], completed=False)
        if completed:
            turn_journal.checkpoint(tid, list(receipts), response, completed=True, speech_completion='done')
        import contextlib
        import sqlite3
        with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
            row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
            row['at'] = at if at is not None else row['at']
            db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), row['at'], tid))
        return tid
    return turn, base


def _loop(monkeypatch, prompt, speaker='Jasper'):
    import daily_tools
    llm = Mock()
    llm.query_tools.return_value = ('I am here. ', [])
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


VIEW = {'scope': 's', 'partial': False, 'earlier_turns_not_shown': 0,
        'meaning': ('what was said and what Astra replied, as delivered. A reply is a statement, not proof that an action happened: actions lists what that turn requested and whether it succeeded. '
                    'A recorded No is a refusal; its reason is not recorded unless it was said. An entry with an empty said is something Astra said first, on her own; a message that reacts to something may be answering it.'),
        'exchanges': [{'turn': 'ab12', 'at': 1.0, 'turn_id': 'ab12cd', 'from': 'Jasper', 'origin': 'person', 'said': 'hi', 'astra_replied': 'Hello.',
                       'truncated': {'said': False, 'astra_replied': False}, 'delivery': 'done', 'chat_emitted': True, 'actions': 'none recorded'},
                      {'turn': 'ef34', 'at': 2.0, 'from': 'Astra', 'origin': rd.UNPROMPTED_ORIGIN, 'said': '', 'astra_replied': 'I painted something.'}]}


def test_off_by_default_and_the_view_is_the_same_object(monkeypatch):
    monkeypatch.delenv('ASTRA_OWNER_KEYS', raising=False)
    assert rd.owner_keys_on() is False
    assert memory_agent.owned_prompt(VIEW) is VIEW
    assert memory_agent.owned_system(memory_agent.REPLY_SYSTEM) == memory_agent.REPLY_SYSTEM


def test_on_the_owner_is_in_the_key_and_nothing_else_moves(monkeypatch):
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    before = copy.deepcopy(VIEW)
    got = rd.owned(VIEW)
    assert VIEW == before                                                          # never mutates
    first = got['exchanges'][0]
    assert (first['they_said'], first['you_replied'], first['your_actions']) == ('hi', 'Hello.', 'none recorded')
    assert first['truncated'] == {'they_said': False, 'you_replied': False}
    assert not {'said', 'astra_replied', 'actions'} & set(first)
    for k in ('turn', 'at', 'turn_id', 'from', 'origin', 'delivery', 'chat_emitted'):
        assert first[k] == VIEW['exchanges'][0][k]
    assert list(first)[:2] == ['turn', 'at']                                      # order kept
    assert got['exchanges'][1]['they_said'] == '' and got['exchanges'][1]['you_replied'] == 'I painted something.'
    assert (got['scope'], got['partial'], got['earlier_turns_not_shown']) == ('s', False, 0)
    text = json.dumps(got)
    assert '"said"' not in text and 'astra_replied' not in text and '"actions"' not in text


def test_the_meaning_line_names_the_new_keys_and_every_swap_matches_the_real_view_wording(journal, monkeypatch):
    for old, new in rd._MEANING_SWAPS:
        assert old in VIEW['meaning']
    turn, base = journal
    turn('Jasper', 'hi', 'Hello.', at=base)
    turn('Astra', 'x', 'y', at=base + 5, completed=False)
    real = rd.view()
    spoken_meaning = real['meaning']
    for old, new in rd._MEANING_SWAPS[:2]:                                         # the always-present phrases of the live view() text
        assert old in spoken_meaning, old
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    got = rd.owned(real)['meaning']
    assert 'they said and what you replied' in got and 'your_actions lists' in got


def test_the_system_sentence_that_names_the_keys_exists_in_both_templates_and_is_swapped(monkeypatch):
    old, new = memory_agent._OWNER_SENTENCE
    assert old in memory_agent.SYSTEM and old in memory_agent.REPLY_SYSTEM            # drift in either template is caught here
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    swapped = memory_agent.owned_system(memory_agent.REPLY_SYSTEM)
    assert new in swapped and old not in swapped
    assert swapped.replace(new, old) == memory_agent.REPLY_SYSTEM                  # that one sentence and nothing else


def test_garbage_comes_back_as_it_is(monkeypatch):
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    for junk in (None, {}, {'exchanges': None}, 3, 'x'):
        assert rd.owned(junk) == junk
    assert rd.owned({'exchanges': [3, None, {}]})['exchanges'] == [3, None, {}]


def test_live_prompt_off_has_the_old_keys_and_on_the_new_ones_in_system_and_continuation(journal, monkeypatch):
    turn, base = journal
    turn('Jasper', 'hi Astra', 'Hello. Nothing in particular yet.', at=base)
    turn('Jasper', 'why?', 'In progress.', completed=False, at=base + 60)
    monkeypatch.delenv('ASTRA_OWNER_KEYS', raising=False)
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    ex = ctx['recent_dialogue']['exchanges'][0]
    assert ex['astra_replied'] == 'Hello. Nothing in particular yet.' and 'they_said' not in ex
    assert 'recent_dialogue.said is the other speaker; astra_replied is your own earlier reply.' in system
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    ex = ctx['recent_dialogue']['exchanges'][0]
    assert ex['you_replied'] == 'Hello. Nothing in particular yet.' and ex['they_said'] == 'hi Astra' and 'astra_replied' not in ex
    assert 'recent_dialogue.they_said is the other speaker; you_replied is your own earlier reply.' in system and 'astra_replied' not in system
    assert 'they said and what you replied' in ctx['recent_dialogue']['meaning']


def _reply_system(monkeypatch, flag, present=None, statements=None):
    llm = Mock()
    llm.query.return_value = 'Fine.'
    if flag:
        monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    else:
        monkeypatch.delenv('ASTRA_OWNER_KEYS', raising=False)
    memory_agent.reply(llm, 'who made that?', {'name': 'Jasper'}, VIEW if statements is None else statements, [], conversation=None, present=present)
    return llm.query.call_args.kwargs['system']


def test_the_reply_path_carries_the_keys_and_the_sentence_with_the_flag_and_not_without(monkeypatch):
    off = _reply_system(monkeypatch, False)
    assert '"astra_replied"' in off and 'recent_dialogue.said is the other speaker' in off and 'you_replied' not in off
    on = _reply_system(monkeypatch, True)
    assert '"you_replied"' in on and '"they_said"' in on and '"your_actions"' in on
    assert 'astra_replied' not in on and '"said"' not in on and 'recent_dialogue.said' not in on
    assert 'recent_dialogue.they_said is the other speaker; you_replied is your own earlier reply.' in on


def test_the_swap_comes_after_the_persona_anchors_template_check(monkeypatch):
    import hashlib
    import persona_context_capture as pcc
    staged = []
    monkeypatch.setattr(pcc, 'active', lambda: True)
    monkeypatch.setattr(pcc, 'stage', lambda **k: staged.append(k))
    on = _reply_system(monkeypatch, True, present={'subject': {}})
    assert len(staged) == 1, 'the anchor was not staged: the swap changed the system text BEFORE the startswith(identity + REPLY_SYSTEM) check'
    assert staged[0]['system_template_sha256'] == hashlib.sha256(memory_agent.REPLY_SYSTEM.encode('utf-8')).hexdigest()   # it still hashes the original template
    assert 'you_replied' in on and 'astra_replied' not in on                                                              # and the model still got the owner-keyed text


def test_the_no_tool_continuation_carries_the_new_keys_too(journal, monkeypatch):
    turn, base = journal
    turn('Jasper', 'hi Astra', 'Hello. Nothing in particular yet.', at=base)
    turn('Jasper', 'why?', 'In progress.', completed=False, at=base + 60)
    monkeypatch.delenv('ASTRA_OWNER_KEYS', raising=False)
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    assert seen['finish'] and 'astra_replied' in seen['finish'][0] and 'you_replied' not in seen['finish'][0]
    monkeypatch.setenv('ASTRA_OWNER_KEYS', '1')
    ctx, system, seen, llm = _loop(monkeypatch, 'why?')
    cont = seen['finish'][0]
    assert 'you_replied' in cont and 'they_said' in cont and 'astra_replied' not in cont and 'recent_dialogue.said' not in cont
