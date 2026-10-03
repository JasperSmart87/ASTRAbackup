"""Ordered native-tool prompt encoding, without loading a model or GPU."""

import pytest
from unittest import mock

from tools import adapter_train
from tools import activity_tool_curriculum as curriculum


class _Shape:
    def __init__(self, length):
        self.shape = (1, length)


class _Tokenizer:
    chat_template = "native"

    def __init__(self, length=128, error=None):
        self.length = length
        self.error = error
        self.calls = []
        self.fallback_calls = []

    def apply_chat_template(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.error:
            raise self.error
        return {"input_ids": _Shape(self.length)}

    def __call__(self, prompt, **kwargs):
        self.fallback_calls.append((prompt, kwargs))
        return {"input_ids": _Shape(self.length)}


def test_ordered_tool_history_and_schema_are_passed_unchanged():
    case = next(case for case in curriculum.held_out_cases()
                if case.prior == "both")
    messages = case.messages()
    tools = curriculum.schemas_for(case)
    tok = _Tokenizer()

    encoded = adapter_train._encode_generation_input(
        tok, None, messages=messages, tools=tools)

    assert encoded["input_ids"].shape == (1, 128)
    assert tok.calls[0][0] is messages
    assert tok.calls[0][1]["tools"] is tools
    assert tok.calls[0][1]["truncation"] is False
    assert tok.calls[0][1]["add_generation_prompt"] is True
    assert [message["role"] for message in messages] == [
        "system", "user", "assistant", "tool", "assistant", "tool"]
    assert tok.fallback_calls == []


def test_native_history_cannot_be_flattened_or_truncated():
    messages = [{"role": "user", "content": "Review my notebook"}]
    tok = _Tokenizer(length=1025)
    with pytest.raises(adapter_train.TrainingUnavailable, match="exceeds 1024"):
        adapter_train._encode_generation_input(tok, None, messages=messages, tools=[])
    assert tok.fallback_calls == []

    tok = _Tokenizer(error=RuntimeError("bad template"))
    with pytest.raises(adapter_train.TrainingUnavailable, match="bad template"):
        adapter_train._encode_generation_input(tok, None, messages=messages)
    assert tok.fallback_calls == []


def test_messages_and_flat_prompt_are_mutually_exclusive():
    tok = _Tokenizer()
    with pytest.raises(ValueError, match="cannot be combined"):
        adapter_train._encode_generation_input(
            tok, "flat", messages=[{"role": "user", "content": "history"}])


def test_existing_prompt_path_remains_compatible():
    tok = _Tokenizer()
    tools = [{"type": "function", "function": {"name": "read_activity"}}]
    adapter_train._encode_generation_input(
        tok, "Read the notebook", system_prompt="Call a tool", tools=tools)
    assert tok.calls[0][0] == [
        {"role": "system", "content": "Call a tool"},
        {"role": "user", "content": "Read the notebook"},
    ]
    assert tok.calls[0][1]["tools"] is tools
    assert tok.calls[0][1]["truncation"] is True


def test_model_generator_uses_ordered_messages_for_native_next_call(tmp_path):
    torch = pytest.importorskip("torch")

    class Tokenizer(_Tokenizer):
        pad_token_id = 1
        eos_token_id = 2

        def apply_chat_template(self, messages, **kwargs):
            self.calls.append((messages, kwargs))
            return {"input_ids": torch.tensor([[1, 7, 8]]),
                    "attention_mask": torch.ones((1, 3), dtype=torch.long)}

        def decode(self, _tokens, **_kwargs):
            return "[TOOL_CALLS]read_activity[ARGS]{\"identity\":\"fiction-held\"}"

    class Model:
        def to(self, _device):
            return self

        def eval(self):
            return self

        def parameters(self):
            yield torch.nn.Parameter(torch.zeros(1))

        def generate(self, **_kwargs):
            return torch.tensor([[1, 7, 8, 9]])

    case = next(case for case in curriculum.held_out_cases()
                if case.prior == "both")
    messages, tools = case.messages(), curriculum.schemas_for(case)
    tok = Tokenizer()
    with mock.patch.object(adapter_train, "_load_tok", return_value=tok), \
            mock.patch.object(adapter_train, "_load_base_model", return_value=(Model(), False)), \
            mock.patch.object(torch.cuda, "is_available", return_value=False):
        generate = adapter_train._build_model_generate(str(tmp_path))
        output = generate(messages=messages, tools=tools)

    assert output.startswith("[TOOL_CALLS]read_activity")
    assert tok.calls[0][0] is messages
    assert tok.calls[0][1]["tools"] is tools
