"""Check cached chunk prefill against full prefill with the real model wrapper."""
import torch
from transformers import Mistral3Config, Mistral3ForConditionalGeneration


def test_chunked_text_prefill_preserves_logits_and_greedy_tokens():
    torch.manual_seed(31)
    config = Mistral3Config(
        text_config={'model_type':'mistral','vocab_size':97, 'hidden_size':32,
                     'intermediate_size':64,'num_hidden_layers':2,
                     'num_attention_heads':4,'num_key_value_heads':2,'head_dim':8,
                     'max_position_embeddings':256,'pad_token_id':0,'eos_token_id':2},
        vision_config={'model_type':'pixtral','hidden_size':32,'intermediate_size':64,
                       'num_hidden_layers':1,'num_attention_heads':4,'head_dim':8,
                       'image_size':16,'patch_size':4})
    model = Mistral3ForConditionalGeneration(config).eval()
    ids = torch.randint(11, 96, (1, 39))
    with torch.no_grad():
        whole = model.generate(ids, max_new_tokens=5, do_sample=False,
                               return_dict_in_generate=True, output_scores=True)
        chunks = model.generate(ids, max_new_tokens=5, do_sample=False,
                                prefill_chunk_size=16, return_dict_in_generate=True,
                                output_scores=True)
    assert torch.equal(whole.sequences, chunks.sequences)
    for left, right in zip(whole.scores, chunks.scores):
        torch.testing.assert_close(left, right, rtol=1e-5, atol=1e-6)
