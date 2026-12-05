"""Exact native-template room must include thinking, phase markers and answer."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import local_architect as backend
import local_runtime
import token_account


@pytest.mark.parametrize('room', [token_account.RESERVE_MIN,
    token_account.RESERVE_MIN+1, token_account.RESERVE_MIN+129])
def test_refuses_thinking_when_a_meaningful_answer_cannot_fit(room):
    plan = backend.plan_budget(8192 - 256 - room, 512, 128, 2,
                               working=8192, margin=256, max_in=8192)
    assert plan['refused'] and plan['answer_out'] is None
    assert 'answer tokens' in plan['refused']


@pytest.mark.parametrize('room,answer', [
    (token_account.RESERVE_MIN+130,token_account.RESERVE_MIN),
    (token_account.RESERVE_MIN+131,token_account.RESERVE_MIN+1),
    (642,512),(1000,512)])
def test_phase_split_fits_rendered_prompt_at_the_boundary(room, answer):
    plan = backend.plan_budget(8192 - 256 - room, 512, 128, 2,
                               working=8192, margin=256, max_in=8192)
    assert plan['refused'] is None
    assert plan['answer_out'] == answer
    assert plan['answer_out'] + plan['reasoning_tokens'] + plan['marker_tokens'] == plan['allowed_out']
    assert plan['input'] + plan['allowed_out'] + plan['margin'] <= plan['working']


def test_explicit_short_answer_request_is_preserved_without_reasoning():
    plan = backend.plan_budget(7000, 16, working=8192, margin=256, max_in=8192)
    assert plan['refused'] is None and plan['answer_out'] == 16


class _Ids:
    def __init__(self, length):
        self.shape = (1,length)

    def to(self, device):
        return self


class _Generated:
    shape = (1,8192)

    def __getitem__(self, key):
        return []


@pytest.mark.parametrize('room,expected_new', [(100,None),(194,194),(300,300)])
def test_real_generation_builder_does_not_expand_the_checked_allowance(monkeypatch, room, expected_new):
    # Run the actual builder, with a fixed rendered token length and inert model.
    # No torch model, GPU operation, network, checkpoint loader or live state.
    import sys
    model = Mock()
    model.parameters.return_value = iter([SimpleNamespace(device='cpu')])
    model.generate.return_value = _Generated()
    tokenizer = SimpleNamespace(
        apply_chat_template=lambda *a,**k: {'input_ids':_Ids(8192-256-room)},
        encode=lambda text,**kw: [1] if text == '[THINK]' else [2],
        decode=lambda ids,**kw: '[THINK]private[/THINK]Hello.</s>',
        eos_token_id=3, pad_token_id=3, eos_token='</s>')
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda:False), no_grad=nullcontext))
    monkeypatch.setitem(sys.modules,'transformers',SimpleNamespace(
        StoppingCriteriaList=list, LogitsProcessorList=list))
    monkeypatch.setattr(local_runtime,'release_inference_cache',lambda stage:None)
    monkeypatch.setattr(backend,'record',lambda *a,**kw:None)
    monkeypatch.setattr(token_account,'WORKING',8192)
    monkeypatch.setattr(token_account,'RESERVE_MIN',64)
    monkeypatch.setenv('ASTRA_LOCAL_BUDGET_MARGIN','256')
    monkeypatch.setenv('ASTRA_ARCHITECT_MAX_INPUT_TOKENS','8192')
    monkeypatch.setenv('ASTRA_PREFILL_CHUNK_SIZE','0')
    instance = backend.LocalArchitect(model_path='')
    instance._available = True
    instance._model, instance._tokenizer = model, tokenizer
    result = instance._generate_locked([{'role':'user','content':'fixture'}],
                                      max_tokens=512, reasoning_tokens=128)
    if expected_new is None:
        assert result is None
        model.generate.assert_not_called()
    else:
        assert result == 'Hello.'
        actual = model.generate.call_args.kwargs['max_new_tokens']
        assert actual == expected_new
        assert 8192-256-room + actual + 256 <= 8192
