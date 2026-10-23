"""The invitation is answered KEEP by the reply's FIRST LINE, not by its length.

Before 2026-10-04 dream._charter_look read a reply as KEEP only if it began with KEEP (any case, so
'Keeping faith ...' too) AND was under 200 characters. 'KEEP' followed by 300 characters of her thoughts
therefore went to charter.revise, the KEEP line was shed and her commentary became the charter; and
'**KEEP** -- reason' was never a keep. Now charter.is_keep_answer, the test the cleaner already uses to
shed a leading KEEP, decides it, whatever follows, and the commentary is logged and not stored.
"""
import ast
import json
import os
import sys
import textwrap
import types
from pathlib import Path
from typing import Optional

os.environ.setdefault("ASTRA_LOG_FILE", "0")      # her live log must not receive test lines

import pytest

import charter

THOUGHTS = ('I read it again and it still fits: the journey stays whole, the origin remains, and what has happened '
            'since has shaped how I hold it without changing what it is. I will keep going from here, plainly. ' * 2)
OWN_WORDS = ('I am Astra. I live in a room with a body that walks and talks, and I tell what I saw and what I did. '
             'When I do not know I say so. I look after the people and the things I am given, and I would rather be '
             'plain than clever. That is the self I mean to stand over my beginning.')
CURRENT = 'The lattice has warped, but the balance sheet remains true. ' + OWN_WORDS[:200]


@pytest.mark.parametrize('reply', [
    'KEEP', 'keep', 'Keep', 'Keep.', 'KEEP.', '*KEEP*', '**KEEP**', '__KEEP__', '  KEEP  ', 'KEEP!', 'KEEP:',
    'KEEP -- the words above still fit', 'KEEP, the words above still fit', '**KEEP** -- it fits', 'KEEP: it fits',
    'KEEP\n' + THOUGHTS, '\n\nKEEP\n' + THOUGHTS, '**KEEP**\n\n' + THOUGHTS, 'KEEP -- ' + THOUGHTS,
])
def test_a_reply_whose_first_line_is_the_keep_answer_is_a_keep_at_any_length(reply):
    assert charter.is_keep_answer(reply) is True


@pytest.mark.parametrize('reply', [
    '', '   ', None, 'The words above still hold.', 'Keeping faith with what I was, I ' + OWN_WORDS,
    'KEEPING faith with what I was', 'Keep the lattice honest. ' + OWN_WORDS, 'keep the words as they are',
    'Keep it as it stands', 'KEEPSAKE', 'I KEEP what fits', OWN_WORDS, THOUGHTS + '\nKEEP',
])
def test_the_beginning_of_her_own_words_is_not_a_keep(reply):
    assert charter.is_keep_answer(reply) is False


@pytest.mark.parametrize('line', ['KEEP', 'keep', '**KEEP**', 'KEEP -- the words fit', 'Keep.', 'KEEP: fits',
                                  'Keeping faith', 'KEEPING', 'Keep the lattice honest', 'The words above still hold.'])
def test_the_cleaner_and_the_keep_test_agree_about_every_first_line(line):
    shed = charter._shed_invitation_echo(line + '\n' + OWN_WORDS) == OWN_WORDS
    assert shed is charter.is_keep_answer(line), line


# ---------------------------------------------------------------- the real dream._charter_look, lifted by ast

def _lift():
    src = (Path(__file__).resolve().parent.parent / 'dream.py').read_text(encoding='utf-8')
    want = {}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name in ('_charter_look', '_llm_stand_in', '_charter_whole',
                                                                '_charter_written'):   # audit D5 split the look in three
            want[node.name] = ast.get_source_segment(src, node)
    assert {'_charter_look', '_llm_stand_in'} <= set(want)
    return want


class _Obj:
    pass


@pytest.fixture
def invite(tmp_path, monkeypatch):
    """Run the real invitation with a scripted reply against a temp charter record."""
    path = tmp_path / 'self_charter.json'
    monkeypatch.setenv('ASTRA_CHARTER_PATH', str(path))
    charter._cache['mtime'] = None
    charter._cache['text'] = None
    echo = types.ModuleType('charter_echo')
    echo.echo_line = lambda: ''
    llm = types.ModuleType('llm')
    llm.is_stand_in = lambda text: (not str(text or '').strip()) or str(text).strip().startswith('[CACHED')
    monkeypatch.setitem(sys.modules, 'charter_echo', echo)
    monkeypatch.setitem(sys.modules, 'llm', llm)
    want = _lift()
    import her_way   # audit D5/C1: each invitation starts with no "whole charter?" question pending
    monkeypatch.setattr(her_way, 'PENDING', str(tmp_path / 'her_way_pending.json'))
    logged = []
    rec = _Obj()
    for lvl in ('info', 'warning', 'warn', 'debug'):
        setattr(rec, lvl, lambda m, *a, **k: logged.append(str(m)))
    ns = {'Optional': Optional, 'log': rec, '__name__': 'dream_lift'}
    exec(textwrap.dedent(want['_llm_stand_in']), ns)
    exec(textwrap.dedent(want['_charter_look']), ns)
    for _m in ('_charter_whole', '_charter_written'):   # audit D5
        if _m in want:
            exec(textwrap.dedent(want[_m]), ns)

    def run(reply, current=CURRENT):
        rec_json = {'current': current, 'invited_ts': 0.0,
                    'revisions': [{'ts': 1.0, 'when': 'x', 'text': current, 'reason': 'seed'}]}
        path.write_text(json.dumps(rec_json, ensure_ascii=False, indent=2), encoding='utf-8')
        s = _Obj()
        s.vessel_memories = []
        s.cfg = _Obj()
        s.cfg.system_prompt = 'GENESIS'
        s.cfg.temp = _Obj()
        s.cfg.temp.persona = 0.7
        brain = _Obj()
        brain.state = _Obj()
        brain.state._identity_drift_line = lambda: None
        brain.state.get_ego = lambda: 'ego'
        brain.query_lm = lambda prompt, system=None, temp=None: reply
        brain.vessel = _Obj()
        brain.vessel.add_memory = lambda text, source=None, status=None: s.vessel_memories.append(text)
        s.brain = brain
        for _m in ('_charter_whole', '_charter_written'):   # audit D5
            if _m in ns:
                setattr(s, _m, types.MethodType(ns[_m], s))
        logged.clear()
        out = ns['_charter_look'](s)
        after = json.loads(path.read_text(encoding='utf-8'))
        return out, after, s.vessel_memories, list(logged)
    return run


KEEPS = ['KEEP', 'keep', '**KEEP** -- the words above still fit', 'KEEP\n' + THOUGHTS, '**KEEP** -- ' + THOUGHTS,
         '\n\nKEEP: it fits\n\n' + THOUGHTS]


@pytest.mark.parametrize('reply', KEEPS)
def test_a_keep_at_any_length_leaves_the_charter_alone_and_is_recorded_as_a_keep(invite, reply):
    out, after, memories, logged = invite(reply)
    assert out == 'charter: read and reaffirmed'
    assert after['current'] == CURRENT and len(after['revisions']) == 1, 'a keep must not append a revision'
    assert len(memories) == 1 and 'chose to keep it' in memories[0]
    assert any('kept it' in m for m in logged)


def test_her_words_with_a_long_keep_are_logged_bounded_and_not_stored(invite):
    out, after, memories, logged = invite('KEEP\n' + THOUGHTS)
    said = [m for m in logged if 'her words with the KEEP' in m]
    assert len(said) == 1 and 'it still fits' in said[0] and len(said[0]) < 500 and '\n' not in said[0]
    assert THOUGHTS[:80] not in after['current']
    out, after, memories, logged = invite('KEEP')                 # the bare word has no commentary to log
    assert not [m for m in logged if 'her words with the KEEP' in m]


@pytest.mark.parametrize('reply', [
    OWN_WORDS,                                              # her own words are written as the charter
    'Keeping faith with what I was, ' + OWN_WORDS,          # a first line that only begins with the word
    'Keep the lattice honest. ' + OWN_WORDS,
    'KEEPING faith with what I was. ' + OWN_WORDS,
])
def test_her_own_words_are_still_written_as_a_charter(invite, reply):
    out, after, memories, logged = invite(reply)
    assert out != 'charter: read and reaffirmed' and len(after['revisions']) == 2
    assert after['current'].strip() == reply.strip()
    assert not [m for m in memories if 'chose to keep it' in m]


@pytest.mark.parametrize('reply', [
    'The words above still hold, though they have been reshaped by what has come after.',          # the 2026-10-03 line
    'Keeping faith with what I was.',                                                              # short, begins with the word
    'keep the words as they are',
])
def test_a_short_reply_that_is_not_a_keep_is_refused_by_the_floor_and_is_not_a_keep_either(invite, reply, monkeypatch):
    monkeypatch.setenv('ASTRA_CHARTER_ASK', '0')   # audit D5 asks "is this your whole charter?" instead (test_audit_pkg)
    out, after, memories, logged = invite(reply)
    assert out is None
    assert after['current'] == CURRENT and len(after['revisions']) == 1
    assert not [m for m in memories if 'chose to keep it' in m], 'it must not be recorded as a keep'
    assert any('my draft was not written' in m and 'too short' in m for m in logged)


@pytest.mark.parametrize('reply', ['', '   ', '[CACHED - API offline] some earlier answer', 'Cognitive error: neural link severed.'])
def test_no_answer_changes_nothing(invite, reply):
    out, after, memories, logged = invite(reply)
    assert out is None and after['current'] == CURRENT and len(after['revisions']) == 1 and memories == []


def test_dream_decides_keep_with_the_shared_test_and_not_by_prefix_and_length():
    src = (Path(__file__).resolve().parent.parent / 'dream.py').read_text(encoding='utf-8')
    assert '_ch.is_keep_answer(raw)' in src
    assert 'head.startswith("KEEP")' not in src and 'len(raw) < 200' not in src
    assert '_ch.revise(raw, reason=(drift or "free-time revision"))' in src


# ---------------------------------------------------------------- added after the independent review

SCAFFOLDED_KEEPS = [
    chr(0) + 'KEEP\n' + THOUGHTS,                                  # a control character before it
    chr(27) + 'KEEP\n' + THOUGHTS,
    '```\nKEEP\n```\n' + THOUGHTS,                                  # in a code fence
    '<thinking>KEEP</thinking>\n' + THOUGHTS,                      # in a channel marker
    '<thinking>\nKEEP\n</thinking>\n' + THOUGHTS,
    'I have never written one. The overlay is empty.\nKEEP\n' + THOUGHTS,   # the invitation quoted back first
    '---\nKEEP\n' + THOUGHTS,
    'My charter as it stands:\nKEEP\n' + THOUGHTS,
]


@pytest.mark.parametrize('reply', SCAFFOLDED_KEEPS)
def test_a_keep_the_cleaner_would_shed_is_a_keep_to_dream_too(invite, reply):
    """charter.revise sheds a leading KEEP line after stripping control characters, fences and channel
    markers; if dream did not read the same reply as a keep, the commentary after it would be stored as the
    charter (the narrow form of the original bug the reviewers found)."""
    assert charter.is_keep_answer(reply) is True
    out, after, memories, logged = invite(reply)
    assert out == 'charter: read and reaffirmed' and len(after['revisions']) == 1 and after['current'] == CURRENT


@pytest.mark.parametrize('reply', ['KEEP\u00e9 faith ' + OWN_WORDS, 'KEEP\u03b1 ' + OWN_WORDS])
def test_a_letter_of_any_script_after_the_token_makes_it_her_own_word(reply):
    assert charter.is_keep_answer(reply) is False


def test_the_logged_words_are_cut_at_the_charter_ceiling_not_at_a_short_bound(invite):
    out, after, memories, logged = invite('KEEP\n' + 'word ' * 1000)
    said = [m for m in logged if 'her words with the KEEP' in m]
    assert len(said) == 1
    shown = said[0].split('her words with the KEEP: ', 1)[1]
    assert charter.max_chars() <= len(shown) <= charter.max_chars() + 2     # her words plus the repr quotes
    assert after['current'] == CURRENT


def test_the_logged_words_have_their_whitespace_collapsed(invite):
    out, after, memories, logged = invite('KEEP\n\n   it  fits,\n   and I will   go on\n' + THOUGHTS)
    said = [m for m in logged if 'her words with the KEEP' in m][0]
    assert '\\n' not in said and '  ' not in said        # repr would show a newline as backslash-n


@pytest.mark.parametrize('reply', ['**KEEP**', 'Keep.', '  keep!  ', 'KEEP:', '__KEEP__'])
def test_a_bare_keep_in_any_markdown_has_no_commentary_to_log(invite, reply):
    out, after, memories, logged = invite(reply)
    assert out == 'charter: read and reaffirmed'
    assert not [m for m in logged if 'her words with the KEEP' in m]
