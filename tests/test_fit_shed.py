"""ASTRA_FIT_SHED_TOOLS: long input fits by leaving out tool schemas before her records are cut (Wren 2026-12-01)."""
import json

import pytest

import fit_shed
import odysseus_evidence as e
import token_account


def tool(name, desc_chars):
    return {'type': 'function', 'function': {'name': name, 'description': 'd' * desc_chars,
            'parameters': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': 'p' * (desc_chars // 4),
                                                       'enum': ['option%04d' % i for i in range(desc_chars // 12)]}},
                           'required': ['q']}}}


class FakeLLM:
    def __init__(self):
        self.calls = []

    def query_tools(self, prompt, *, system=None, tools=None, history=None, max_tokens=None, **kw):
        self.calls.append({'prompt': prompt, 'system': system, 'tools': [t['function']['name'] for t in tools]})
        return 'ok', []


WORKING = 4000
SYSTEM = 'IDENTITY: I am Astra. ' + ('my record line. ' * 450)          # ~2900 tokens of her own context
PROMPT = 'Wren here: ' + ('a long message. ' * 40)
TOOLS = [tool('pad', 40), tool('read_body', 40), tool('run_python', 3000), tool('write_file', 1200), tool('web_search', 300)]


@pytest.fixture(autouse=True)
def working(monkeypatch):
    monkeypatch.setattr(token_account, 'WORKING', WORKING)
    monkeypatch.delenv('ASTRA_TOOL_INPUT_BUDGET', raising=False)


def test_switch_off_keeps_old_failure(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '0')
    with pytest.raises(e.ContextBudgetError):
        e.query_tools(FakeLLM(), PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200)


def test_long_input_fits_by_leaving_out_tools_not_her_records(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    llm = FakeLLM()
    assert e.query_tools(llm, PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200) == ('ok', [])
    call = llm.calls[0]
    assert {'pad', 'read_body'} <= set(call['tools'])          # core tools stay
    assert 'run_python' not in call['tools']                    # the largest incidental schema goes first
    assert SYSTEM.strip() in call['system']                     # her context reaches the model whole
    assert PROMPT in call['prompt']                             # the person's message whole


def test_named_tool_is_kept(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    llm = FakeLLM()
    e.query_tools(llm, PROMPT + ' please use web_search', system=SYSTEM, tools=TOOLS, max_tokens=200)
    assert 'web_search' in llm.calls[0]['tools'] and 'run_python' not in llm.calls[0]['tools']


def test_fewest_tools_left_out():
    order = fit_shed.sheddable(TOOLS, PROMPT)
    assert order[0] == 'run_python' and 'pad' not in order and 'read_body' not in order


def test_tools_in_use_this_turn_are_never_left_out():
    history = [{'role': 'user', 'content': PROMPT},
               {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'c1', 'type': 'function',
                'function': {'name': 'run_python', 'arguments': '{}'}}]},
               {'role': 'tool', 'tool_call_id': 'c1', 'content': '{"ok": true}'}]
    used = fit_shed.used_in(history)
    assert used == {'run_python'}
    assert 'run_python' not in fit_shed.sheddable(TOOLS, PROMPT, used)


def test_evidence_kept_whole_by_leaving_out_tools_first_round(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    record = {'diary': 'today I painted. ' * 150}
    system = 'IDENTITY: I am Astra. ' + ('my record line. ' * 330) + '\nApplication context (data): ' + json.dumps(record)
    seen = []
    real = e.fit_tool_input

    def spy(*a, **k):
        out = real(*a, **k)
        seen.append(out['evidence_char_cap'])
        return out
    monkeypatch.setattr(e, 'fit_tool_input', spy)
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '0')
    try:                                           # the old path cuts her record or gives up
        e.query_tools(FakeLLM(), PROMPT, system=system, tools=TOOLS, max_tokens=200)
        assert seen[-1] is not None
    except e.ContextBudgetError:
        pass
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    seen.clear()
    llm = FakeLLM()
    e.query_tools(llm, PROMPT, system=system, tools=TOOLS, max_tokens=200)
    assert seen[-1] is None                        # the call that went out carries it whole
    assert 'run_python' not in llm.calls[0]['tools']


def test_fold_repeats_only_drops_exact_repeats():
    para = 'This paragraph about my body and the room is long enough to count as a paragraph here.'
    text = 'A\n\n' + para + '\n\nB short\n\n' + para + '\n\nB short\n\nend'
    out = fit_shed.fold_repeats(text)
    assert out.count(para) == 1 and out.count('B short') == 2 and out.startswith('A') and out.endswith('end')


def test_nothing_fits_raises_the_original_error(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    huge = 'IDENTITY ' + ('x' * 30000)
    with pytest.raises(e.ContextBudgetError):
        e.query_tools(FakeLLM(), PROMPT, system=huge, tools=TOOLS, max_tokens=200)


def test_fitting_input_is_unchanged(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    llm = FakeLLM()
    e.query_tools(llm, 'hi', system='IDENTITY short', tools=TOOLS, max_tokens=200)
    assert llm.calls[0]['tools'] == [t['function']['name'] for t in TOOLS]


# ASTRA_FIT_MEASURED: real token count before any cut
def test_measured_whole_input_goes_out_with_every_tool(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    monkeypatch.setenv('ASTRA_FIT_MEASURED', '1')
    monkeypatch.setattr(fit_shed, 'count_tokens', lambda llm, text: len(text) // 5)    # prose counts below /3
    monkeypatch.setattr(fit_shed, 'real_context', lambda working: working)
    llm = FakeLLM()
    e.query_tools(llm, PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200)
    assert llm.calls[0]['tools'] == [t['function']['name'] for t in TOOLS]
    assert SYSTEM.strip() in llm.calls[0]['system']


def test_measured_too_big_falls_back_to_leaving_out_tools(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    monkeypatch.setattr(fit_shed, 'count_tokens', lambda llm, text: len(text))        # really too big
    monkeypatch.setattr(fit_shed, 'real_context', lambda working: working)
    llm = FakeLLM()
    e.query_tools(llm, PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200)
    assert 'run_python' not in llm.calls[0]['tools'] and 'pad' in llm.calls[0]['tools']


def test_no_tokenizer_keeps_the_estimate_path(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    monkeypatch.setattr(fit_shed, 'count_tokens', lambda llm, text: None)
    llm = FakeLLM()
    e.query_tools(llm, PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200)
    assert 'run_python' not in llm.calls[0]['tools']


def test_measured_off_switch(monkeypatch):
    monkeypatch.setenv('ASTRA_FIT_SHED_TOOLS', '1')
    monkeypatch.setenv('ASTRA_FIT_MEASURED', '0')
    called = []
    monkeypatch.setattr(fit_shed, 'count_tokens', lambda llm, text: called.append(1) or 1)
    e.query_tools(FakeLLM(), PROMPT, system=SYSTEM, tools=TOOLS, max_tokens=200)
    assert not called


def test_measured_window_reaches_the_downstream_fitter():
    msgs = [{'role': 'system', 'content': 'x' * 30000}, {'role': 'user', 'content': 'q'}]
    with pytest.raises(token_account.TokenBudgetError):
        token_account.fit_messages(msgs, reserve=500, working=4000)
    with token_account.measured_working(12000):
        out, est = token_account.fit_messages(msgs, reserve=500, working=4000)
        assert out[0]['content'] == msgs[0]['content']
        assert token_account.cap_output(est, 300, working=4000) == 300
    with pytest.raises(token_account.TokenBudgetError):     # only inside the measured call
        token_account.fit_messages(msgs, reserve=500, working=4000)
