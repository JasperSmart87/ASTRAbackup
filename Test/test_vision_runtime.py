from types import SimpleNamespace
import torch
from torch import nn
from vision_runtime import optimise_patch_embedding, CaptionStop


def test_patch_projection_matches_convolution():
    torch.manual_seed(4)
    patch = SimpleNamespace(in_channels=3, temporal_patch_size=2, patch_size=4, embed_dim=8,
                            proj=nn.Conv3d(3,8,kernel_size=(2,4,4),stride=(2,4,4)))
    model = SimpleNamespace(config=SimpleNamespace(model_type='qwen3_vl'),
                            model=SimpleNamespace(visual=SimpleNamespace(patch_embed=patch)))
    values = torch.randn(7,3*2*4*4)
    expected = patch.proj(values.reshape(7,3,2,4,4)).reshape(7,8)
    assert optimise_patch_embedding(model)
    torch.testing.assert_close(patch.forward(values), expected)
    patch.proj.padding = (1,1,1)
    assert not optimise_patch_embedding(model)


def test_other_models_are_unchanged():
    assert not optimise_patch_embedding(SimpleNamespace(config=SimpleNamespace(model_type='mistral3')))


def test_caption_stop_waits_for_complete_sentences():
    tokenizer=SimpleNamespace(decode=lambda ids, **kw: ''.join(chr(n) for n in ids))
    stop=CaptionStop(tokenizer,1,2)
    assert not stop([[0]+list(map(ord,'A person is seated. The camera moves'))])
    assert stop([[0]+list(map(ord,'A person is seated. The camera moves closer.'))])
    assert not stop([[0]+list(map(ord,'A label says 3.5 seconds.'))])


def test_caption_numbered_list_does_not_end_at_empty_first_item():
    tokenizer=SimpleNamespace(decode=lambda ids, **kw: ''.join(chr(n) for n in ids))
    stop=CaptionStop(tokenizer,1,2)
    assert not stop([[0]+list(map(ord,'This is a scene. The video shows: 1. '))])
    assert stop([[0]+list(map(ord,'This is a scene. The video shows: 1. A person turns.'))])


def test_vision_deadline_stays_expired(monkeypatch):
    import time
    from vision_runtime import GenerationDeadline
    monkeypatch.setenv('ASTRA_VISION_TIMEOUT_S','10')
    monkeypatch.setattr(time,'monotonic',lambda:100)
    stop=GenerationDeadline()
    assert not stop()
    monkeypatch.setattr(time,'monotonic',lambda:111)
    assert stop() and stop.expired


def test_background_vision_yields_only_to_foreground_requests(monkeypatch):
    import gpu_slot
    from vision_runtime import YieldToText
    monkeypatch.setattr(gpu_slot,'waiting',lambda who:True)
    monkeypatch.setattr(gpu_slot,'foreground_requested',lambda:False)
    stop=YieldToText()
    assert not stop()
    monkeypatch.setattr(gpu_slot,'foreground_requested',lambda:True)
    assert stop()
