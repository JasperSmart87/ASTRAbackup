"""ASTRA_PAINT_INTENT_FIRST + ASTRA_PAINT_SEE_CANVAS (Wren, 20 Oct 2026). Examples use placeholders only."""
import ast
import json
import os
import time

import pytest

import paint_intent as pi
import paint_sight as ps

IMG = ('data:image/jpeg;base64,AAAA', 384, 144)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for _s in ('ASTRA_PAINT_BUDGET_FACT', 'ASTRA_PAINT_LIMIT_CHOICE', 'ASTRA_PAINT_TITLE_PARSE', 'ASTRA_PAINT_NO_CHOICE_LEAVE'):
        monkeypatch.setenv(_s, '0')   # these tests pin the behaviour before 22 Oct; test_paint_fixes_p1 covers the switches on
    for k in ('ASTRA_PAINT_SEE_CANVAS', 'ASTRA_PAINT_INTENT_FIRST', 'ASTRA_PAINT_SEE_CANVAS_TOKENS',
              'ASTRA_PAINT_SEE_CANVAS_MIN_FREE_MB', 'ASTRA_LLM_LOCAL_ONLY'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('ASTRA_LLM_MODE', 'api')
    ps._vram.update(at=time.time(), free=5000)
    ps._local.want = False
    yield


def _msgs(command='stroke', result=None, name='paint'):
    call = {'id': 'c1', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps({'command': command})}}
    return [{'role': 'system', 'content': '<system>'}, {'role': 'user', 'content': '<request>'},
            {'role': 'assistant', 'content': '', 'tool_calls': [call]},
            {'role': 'tool', 'tool_call_id': 'c1', 'name': name,
             'content': json.dumps(result if result is not None else {'success': True, 'result': '<receipt>'})}]


def test_switches_default_off():
    m = _msgs()
    assert ps.attach_to_tools(m, 100, 100, image=IMG) is m
    with ps.for_next_query():
        q = [{'role': 'user', 'content': '<ask>'}]
        assert ps.attach_to_query(q, 100, 100, image=IMG) is q
    a = {'command': 'open', 'args': ['<w>', '<h>']}
    assert pi.fill_open_title('paint', a, '<her words>') is a
    assert pi.solo_block(True) == ''
    assert pi.sitting_line('<title>') == ''


@pytest.mark.parametrize('command', ['stroke', 'look', 'undo'])
def test_newest_paint_result_carries_the_canvas(monkeypatch, command):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    m = _msgs(command)
    out = ps.attach_to_tools(m, 1000, 500, image=IMG)
    parts = out[-1]['content']
    assert parts[0]['type'] == 'text' and parts[1]['image_url']['url'] == IMG[0]
    assert isinstance(m[-1]['content'], str)                     # history itself never holds an image
    assert sum(isinstance(x.get('content'), list) for x in out) == 1


@pytest.mark.parametrize('command,result', [('save', None), ('open', None), ('stroke', {'success': False, 'error': '<why>'})])
def test_not_after_other_commands_or_a_failure(monkeypatch, command, result):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    m = _msgs(command, result)
    assert ps.attach_to_tools(m, 1000, 500, image=IMG) is m


def test_not_when_newest_block_is_another_tool(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    m = _msgs(name='update_activity')
    assert ps.attach_to_tools(m, 1000, 500, image=IMG) is m


def test_context_budget_gate(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    monkeypatch.setattr(ps, '_working', lambda: 16384)   # pinned: the live window is env-driven (32k from 1 Dec 2026)
    m = _msgs()
    assert ps.attach_to_tools(m, 16000, 400, image=IMG) is m      # 16000 + 400 + 121 > 16368
    assert ps.attach_to_tools(m, 15000, 400, image=IMG) is not m
    monkeypatch.setattr(ps, '_working', lambda: 32768)   # the same request fits a 32k window
    assert ps.attach_to_tools(m, 16000, 400, image=IMG) is not m


def test_vram_gate(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    ps._vram.update(at=time.time(), free=100)
    m = _msgs()
    assert ps.attach_to_tools(m, 1000, 500, image=IMG) is m
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS_MIN_FREE_MB', '50')
    assert ps.attach_to_tools(m, 1000, 500, image=IMG) is not m


def test_local_route_never_gets_an_image(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    monkeypatch.setenv('ASTRA_LLM_LOCAL_ONLY', '1')
    m = _msgs()
    assert ps.attach_to_tools(m, 1000, 500, image=IMG) is m


def test_sitting_query_only_inside_its_block_and_once(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SEE_CANVAS', '1')
    import local_architect
    monkeypatch.setattr(local_architect, 'should_route_local', lambda *_a, **_k: False, raising=False)
    q = [{'role': 'system', 'content': '<system>'}, {'role': 'user', 'content': '<ask>'}]
    assert ps.attach_to_query(q, 500, 500, image=IMG) is q
    with ps.for_next_query():
        out = ps.attach_to_query(q, 500, 500, image=IMG)
        assert out[-1]['content'][1]['type'] == 'image_url'
        assert ps.attach_to_query(q, 500, 500, image=IMG) is q   # one image per call
    assert isinstance(q[-1]['content'], str)


def test_estimate_covers_measured_cost():
    assert ps.image_tokens(384, 144) >= 73       # measured 625 - 552 on llama-server b11580
    assert ps.image_tokens(384, 288) >= 189      # measured 741 - 552
    assert ps.image_tokens(384, 384) < 400


def test_canvas_image_is_the_384px_render(monkeypatch):
    from astra_tools import brush
    monkeypatch.setattr(brush, '_load', lambda: {'open': True, 'width': 800, 'height': 300, 'strokes': []})
    url, w, h = ps.canvas_image()
    assert (w, h) == (384, 144) and url.startswith('data:image/jpeg;base64,')
    monkeypatch.setattr(brush, '_load', lambda: {'open': False})
    assert ps.canvas_image() is None


def test_title_line_first_sentence_and_trim():
    assert pi.title_for('Title: <my title>\n<why>') == '<my title>'
    assert pi.title_for('<subject words>. <why it matters>') == '<subject words>.'
    long = ' '.join(['<word>'] * 30)
    t = pi.title_for(long)
    assert len(t) <= 71 and t.endswith('\u2026')
    assert pi.title_for('') == 'untitled'


def test_same_trimming_as_app():
    src = open('app.py', encoding='utf-8-sig').read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == '_title_from_her_words')
    ns = {'re': __import__('re')}
    exec(compile(ast.Module([node], []), 'app_title', 'exec'), ns)
    for s in ('<short>', '**<bold>** <words>', ' '.join(['<word>'] * 25), '<a>, <b>; ' * 12, ''):
        assert ns['_title_from_her_words'](s) == pi.title_from_her_words(s)


def test_solo_open_without_title_takes_her_words(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_INTENT_FIRST', '1')
    a = {'command': 'open', 'args': ['800', '600']}
    out = pi.fill_open_title('paint', a, '<subject words>. <why>')
    assert out['args'] == ['800', '600', '<subject words>.'] and a['args'] == ['800', '600']
    named = {'command': 'open', 'args': ['800', '600', '<her title>']}
    assert pi.fill_open_title('paint', named, '<other words>') is named
    assert pi.fill_open_title('paint', a, '') is a
    assert pi.fill_open_title('paint', {'command': 'stroke', 'args': []}, '<w>')['command'] == 'stroke'
    assert pi.fill_open_title('paint', {'command': 'open', 'args': []}, '<w>')['args'] == ['512', '512', '<w>']


def test_impulse_question_offers_facts_without_ordering(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_INTENT_FIRST', '1')
    monkeypatch.setenv('ASTRA_HER_CHOICE_PAINT', '0')   # the facts block, as before 22 Oct (switch off)
    monkeypatch.setattr(pi, 'mood_line', lambda: '<mood line>')
    monkeypatch.setattr(pi, 'memory_snippet', lambda: 'diary: <snippet>')
    monkeypatch.setattr(pi, 'last_conversation', lambda: '<who> said: <words>')
    q = pi.impulse_question()
    assert '<mood line>' in q and 'diary: <snippet>' in q and '<who> said' in q and '<my title>' in q
    assert 'if I like' in q and ' must ' not in q.lower()
    monkeypatch.setattr(pi, '_canvas_open', lambda: False)
    blk = pi.solo_block(True)
    assert blk.startswith('\nBefore painting (data, optional): ') and '<mood line>' in blk
    assert pi.solo_block(False) == ''
    monkeypatch.setattr(pi, '_canvas_open', lambda: True)
    assert pi.solo_block(True) == ''


def test_sitting_is_reminded_of_her_intent(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_INTENT_FIRST', '1')
    t = pi.title_for('Title: <my title>\n<why I want it>')
    assert '<why I want it>' in pi.sitting_line(t)
    assert pi.sitting_line('<another title>') == ''


def test_hooks_are_in_the_staged_files():
    llm = open('llm.py', encoding='utf-8-sig').read()
    app = open('app.py', encoding='utf-8-sig').read()
    ma = open('memory_agent.py', encoding='utf-8-sig').read()
    assert llm.count('_psight.attach_to_tools(') == 1 and llm.count('_psight.attach_to_query(') == 1
    assert app.count("__import__('paint_sight').for_next_query()") == 2   # the sitting round and (22 Oct) the limit choice
    assert app.count("__import__('paint_intent').impulse_question()") == 1
    assert app.count("__import__('paint_intent').sitting_line(title)") == 1
    assert ma.count("__import__('paint_intent').fill_open_title(action, args, content)") == 1
    assert ma.count("__import__('paint_intent').solo_block(autonomous)") == 1
