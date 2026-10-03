import os, sys, json, time, base64
from pathlib import Path
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
model = str(root / 'models/ministral-3-3b-bf16')
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_MODEL_PATH=model, ASTRA_VISION_MODEL_PATH=model,
    ASTRA_VISION_LOCAL='1', ASTRA_VISION_KEEP_WARM='1',
    ASTRA_VISION_SHARE_MODEL='1', ASTRA_LOCAL_REASONING_TOKENS='0',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
import local_runtime
local_runtime.prepare_dependencies()
import torch
load = local_runtime.load_model
def precise(path, **kwargs):
    config = kwargs['quantization_config']
    config.llm_int8_skip_modules = ['model.vision_tower', 'model.multi_modal_projector', 'lm_head']
    config.bnb_4bit_compute_dtype = torch.bfloat16
    kwargs['dtype'] = torch.bfloat16
    return load(path, **kwargs)
local_runtime.load_model = precise
from local_vision import describe, LocalVision
folder = Path(__file__).parent
cases = [
    ('bird', root/'work/watch-live-20260908/selected-window.png'),
    ('heldout', folder/'heldout-full.png'),
    ('dark', root/'work/watch-live-20260908/frames-verified/1788876016434463800.jpg'),
]
for name, path in cases:
    started = time.time()
    result = describe('Describe the subjects and objects visible in the main video frame. '
        'Ignore browser text and thumbnails. State uncertainty when details are unclear. '
        'Answer in one or two factual sentences.',
        {'images':[base64.b64encode(path.read_bytes()).decode()], 'max_edge':896}, max_tokens=100)
    row = {'case':name, 'elapsed_s':time.time()-started, 'result':result}
    with (folder/'precision-v2.jsonl').open('a', encoding='utf-8') as out:
        out.write(json.dumps(row)+'\n')
    print(json.dumps(row), flush=True)
    if name == 'bird':
        m = LocalVision.instance()._model
        print('VISION MODULE', type(m.model.vision_tower.transformer.layers[0].attention.q_proj), flush=True)
