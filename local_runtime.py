"""Local checkpoint selection and Ministral tool-call decoding. No model imports at boot."""
from __future__ import annotations

import json
import os
import threading
import importlib
from pathlib import Path

_DEPENDENCY_LOCK = threading.RLock()
_DEPENDENCIES_READY = False
_MODEL_LOAD_LOCK = threading.RLock()


def model_load_slot():
    """HF loaders change PyTorch's process-wide default dtype; load serially."""
    return _MODEL_LOAD_LOCK


def release_inference_cache(stage):
    """Return unused prefill/image buffers without unloading model weights."""
    import torch
    if not torch.cuda.is_available():
        return
    torch.cuda.empty_cache()
    from response_timing import record
    free, total = torch.cuda.mem_get_info()
    record('gpu.memory', phase=stage, free_mb=round(free / 1e6),
           allocated_mb=round(torch.cuda.memory_allocated() / 1e6),
           reserved_mb=round(torch.cuda.memory_reserved() / 1e6))


class PrefillCacheRelease:
    """Release temporary prompt buffers once, before token-by-token decoding."""
    def __init__(self):
        self.done = False

    def __call__(self, input_ids, scores=None, **kwargs):
        if not self.done:
            self.done = True
            release_inference_cache('after_prefill')
        return False


def final_content(raw):
    """Only a closed native reasoning block can precede an answer or action."""
    raw = str(raw or '').strip()
    while raw.startswith('[THINK]'):
        thought, closed, answer = raw.partition('[/THINK]')
        if not closed:
            raise ValueError('Reasoning ended without a final answer.')
        if '[THINK]' in thought[len('[THINK]'):]:
            raise ValueError('Nested reasoning markers are not a final answer.')
        raw = answer.strip()
    return raw


class ReasoningBudget:
    """Bound a native thinking phase and reserve generation for a final answer.

    This changes only phase markers. It supplies no reasoning, answer or action.
    A model-selected EOS inside thinking instead closes thinking first.
    """
    def __init__(self, tokenizer, input_length, budget):
        self.start = input_length
        self.budget = max(0, int(budget))
        opening = tokenizer.encode('[THINK]', add_special_tokens=False)
        closing = tokenizer.encode('[/THINK]', add_special_tokens=False)
        unknown = getattr(tokenizer, 'unk_token_id', None)
        if not opening or not closing or opening == closing or (unknown is not None and unknown in opening+closing):
            raise ValueError('Checkpoint cannot encode reasoning phase markers.')
        self.opening, self.closing = opening, closing
        self.tokenizer = tokenizer
        self.marker_tokens = len(opening)+len(closing)
        self.closing_at = None
        eos = tokenizer.eos_token_id
        self.eos = eos if isinstance(eos, list) else [eos]

    def __call__(self, input_ids, scores):
        generated = input_ids[0, self.start:].tolist()
        forced = None
        closed = any(generated[i:i+len(self.closing)] == self.closing
                     for i in range(len(self.opening), len(generated)-len(self.closing)+1))
        if not closed and len(self.closing) > 1 and hasattr(self.tokenizer, 'decode'):
            closed = '[/THINK]' in self.tokenizer.decode(generated, skip_special_tokens=False)
        if len(generated) < len(self.opening):
            forced = self.opening[len(generated)]
        elif not closed:
            if self.closing_at is None and (len(generated)-len(self.opening) >= self.budget
                                           or scores[0].argmax().item() in self.eos):
                self.closing_at = len(generated)
            if self.closing_at is not None:
                forced = self.closing[len(generated)-self.closing_at]
            else:
                for token in self.eos:
                    if token is not None:
                        scores[:, token] = float('-inf')
                if len(self.opening) == 1:
                    scores[:, self.opening[0]] = float('-inf')
        else:
            if len(self.opening) == 1:
                scores[:, self.opening[0]] = float('-inf')
            if len(self.closing) == 1:
                scores[:, self.closing[0]] = float('-inf')
        if forced is not None:
            scores.fill_(float('-inf'))
            scores[:, forced] = 0
        return scores


def prepare_dependencies():
    """Finish Accelerate imports before concurrent model loaders use its symbols."""
    global _DEPENDENCIES_READY
    with _DEPENDENCY_LOCK:
        if not _DEPENDENCIES_READY:
            importlib.import_module('accelerate')
            importlib.import_module('accelerate.big_modeling')
            importlib.import_module('accelerate.state')
            _DEPENDENCIES_READY = True


def resolve_model_path(root: str, explicit: str = "") -> str:
    """An explicit valid checkpoint wins; BF16 precedes FP8 for 4-bit loading.

    An explicit missing path is an error, not permission to use different weights.
    """
    if explicit.strip():
        return str(Path(explicit.strip()).resolve())
    candidates = [Path(root) / "models" / name for name in (
        "ministral-3-3b-bf16", "ministral-3-3b",
        "Ministral-3-3B-Instruct-2512", "qwen2.5-coder-7b",
        "qwen2.5-coder-7b-instruct")]
    return str(next((p for p in candidates if (p / "config.json").is_file()), candidates[0]))


def local_only() -> bool:
    return (os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") == "1"
            or os.environ.get("ASTRA_LLM_MODE", "api").strip().lower() == "local")


def load_model(path: str, **kwargs):
    """Select the model class before allocating weights; never download missing files."""
    with open(Path(path) / "config.json", encoding="utf-8") as stream:
        config = json.load(stream)
    if config.get("vision_config"):
        from transformers import AutoModelForImageTextToText as model_class
        # Keep non-quantised image/text layers in the checkpoint's native
        # precision. Implicit float32 used several extra GB on this GPU.
        kwargs.setdefault('dtype', config.get('dtype') or config.get('text_config', {}).get('dtype') or 'auto')
    else:
        from transformers import AutoModelForCausalLM as model_class
    kwargs["local_files_only"] = True
    with model_load_slot():
        return model_class.from_pretrained(path, **kwargs)


class NativeToolStop:
    """End generation at one complete native call, before another is generated."""
    def __init__(self, tokenizer, input_length, tools):
        self.tokenizer = tokenizer
        self.input_length = input_length
        self.allowed = {t.get('function', {}).get('name') for t in tools}
        self.text = None

    def __call__(self, input_ids, scores=None, **kwargs):
        raw = self.tokenizer.decode(input_ids[0][self.input_length:], skip_special_tokens=False)
        try:
            raw = final_content(raw)
        except ValueError:
            return False
        marker = '[TOOL_CALLS]'
        start = raw.find(marker)
        if start < 0:
            return False
        name, separator, payload = raw[start + len(marker):].partition('[ARGS]')
        if not separator or name.strip() not in self.allowed:
            return False
        try:
            args, end = json.JSONDecoder().raw_decode(payload.lstrip())
        except ValueError:
            return False
        if not isinstance(args, dict):
            return False
        absolute_end = len(raw) - len(payload.lstrip()) + end
        self.text = raw[:absolute_end]
        return True


class FinalTextStream:
    """Deliver final-answer text only; do not stop or change model generation."""
    def __init__(self, tokenizer, input_length, emit, cancelled=None):
        self.tokenizer, self.input_length = tokenizer, input_length
        self.emit, self.cancelled = emit, cancelled
        self.sent = ''
        self.failed = False

    def __call__(self, input_ids, scores=None, **kwargs):
        if self.failed or (self.cancelled and self.cancelled()):
            return False
        raw = self.tokenizer.decode(input_ids[0][self.input_length:], skip_special_tokens=False)
        if raw.lstrip().startswith('[') and '[THINK]'.startswith(raw.lstrip()):
            return False
        try:
            visible = final_content(raw).split('[TOOL_CALLS]', 1)[0]
        except ValueError:
            return False
        eos = getattr(self.tokenizer, 'eos_token', None)
        if eos:
            visible = visible.removesuffix(eos)
        # Hold incomplete control markers even with tokenizers that split them.
        import re
        visible = re.sub(r'\[[A-Z_/]*$', '', visible)
        if eos and '<' in visible and eos.startswith(visible[visible.rfind('<'):]):
            visible = visible[:visible.rfind('<')]
        if '\ufffd' in visible or not visible.startswith(self.sent):
            return False
        delta = visible[len(self.sent):]
        if delta:
            self.sent = visible
            try:
                self.emit(delta)
            except Exception:
                # A display/speech sink failure must not discard a valid tool call.
                self.failed = True
        return False


def parse_tool_response(text: str, tools: list, eos_token: str = "</s>") -> tuple:
    """Decode the local Ministral template's NAME[ARGS]JSON protocol.

    Reject the entire call set on truncation or an unknown function. Execution
    remains subject to the existing command validation and trust gates.
    """
    text = str(text or "").strip()
    if eos_token and text.endswith(eos_token):
        text = text[:-len(eos_token)].rstrip()
    text = final_content(text)
    marker = "[TOOL_CALLS]"
    if marker not in text:
        return text, []
    content, remaining = text.split(marker, 1)
    if not remaining.strip():
        raise ValueError("Incomplete tool call")
    allowed = {t.get("function", {}).get("name") for t in tools or []}
    calls = []
    decoder = json.JSONDecoder()
    while remaining:
        name, separator, payload = remaining.partition("[ARGS]")
        name = name.strip()
        if not separator or name not in allowed:
            raise ValueError("Local model emitted an unknown or malformed tool call")
        try:
            args, end = decoder.raw_decode(payload.lstrip())
        except json.JSONDecodeError as exc:
            if exc.msg.startswith('Unterminated') or exc.pos >= len(payload.lstrip().rstrip()):
                message = "Local model emitted incomplete tool arguments; shorten text fields and omit prose before the call."
            else:
                message = ("Local model emitted invalid JSON tool arguments: " + exc.msg
                           + ". Use JSON quoting and escape literal backslashes; do not emit executable code.")
            raise ValueError(message) from exc
        if not isinstance(args, dict):
            raise ValueError("Tool arguments must be an object")
        calls.append({"id": f"local_{len(calls)}", "type": "function",
                      "function": {"name": name, "arguments": json.dumps(args)}})
        tail = payload.lstrip()[end:].strip()
        if not tail:
            break
        if not tail.startswith(marker):
            raise ValueError("Unexpected text after local tool arguments")
        remaining = tail[len(marker):]
        if not remaining.strip():
            raise ValueError("Incomplete trailing tool call")
    return content.strip(), calls
