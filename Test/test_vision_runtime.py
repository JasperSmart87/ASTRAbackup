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
