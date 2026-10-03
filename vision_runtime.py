"""Inference-only optimisations for local vision. No weight changes."""
import types
import re


class YieldToText:
    """Stop a background caption at a token boundary when text needs the GPU."""
    def __init__(self):
        self.interrupted = False

    def __call__(self, input_ids=None, scores=None, **kwargs):
        from gpu_slot import foreground_requested
        self.interrupted = self.interrupted or foreground_requested()
        return self.interrupted

    def result(self, text):
        # A partial caption must never enter observation memory as a fact.
        return 'VISION UNAVAILABLE: yielded to text generation.' if self.interrupted else text


class CaptionStop:
    """Bound internal image captions only. Conversation keeps its DONE loop."""
    def __init__(self, tokenizer, input_length, sentences=2):
        self.tokenizer, self.input_length = tokenizer, input_length
        self.sentences = max(1, min(3, int(sentences)))

    def __call__(self, input_ids, scores=None, **kwargs):
        text = self.tokenizer.decode(input_ids[0][self.input_length:], skip_special_tokens=True)
        return len(re.findall(r'(?<!\d)[.!?](?=\s|$)', text.strip())) >= self.sentences


def _linear_patches(self, hidden_states):
    import torch.nn.functional as F
    # Each input item is exactly one unpadded Conv3d kernel. Flattening that
    # kernel gives the same affine operation without Windows' slow Conv3d path.
    width = self.in_channels * self.temporal_patch_size * self.patch_size ** 2
    return F.linear(hidden_states.reshape(-1, width).to(self.proj.weight.dtype),
                    self.proj.weight.reshape(self.embed_dim, width), self.proj.bias)


def optimise_patch_embedding(model):
    if getattr(getattr(model, 'config', None), 'model_type', '') != 'qwen3_vl':
        return False
    from torch import nn
    patch = model.model.visual.patch_embed
    conv = patch.proj
    kernel = (patch.temporal_patch_size, patch.patch_size, patch.patch_size)
    if not (isinstance(conv, nn.Conv3d) and conv.kernel_size == kernel
            and conv.stride == kernel and conv.padding == (0, 0, 0)
            and conv.dilation == (1, 1, 1) and conv.groups == 1):
        return False
    patch.forward = types.MethodType(_linear_patches, patch)
    return True


class GenerationDeadline:
    """Cooperative token-boundary deadline, not a GPU-kernel interrupt."""
    def __init__(self):
        import os, time
        try:
            seconds = max(10.0, min(180.0, float(os.environ.get('ASTRA_VISION_TIMEOUT_S', '60'))))
        except ValueError:
            seconds = 60.0
        self.deadline = time.monotonic() + seconds
        self.expired = False

    def __call__(self, input_ids=None, scores=None, **kwargs):
        import time
        self.expired = self.expired or time.monotonic() >= self.deadline
        return self.expired
