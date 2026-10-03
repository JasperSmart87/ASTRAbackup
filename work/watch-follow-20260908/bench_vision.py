import os
import sys
import json
import base64
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
model = str(root / 'models/ministral-3-3b-bf16')
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_MODEL_PATH=model, ASTRA_VISION_MODEL_PATH=model,
    ASTRA_VISION_LOCAL='1', ASTRA_VISION_KEEP_WARM='1',
    ASTRA_VISION_SHARE_MODEL='1', ASTRA_LOCAL_REASONING_TOKENS='0',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
from local_vision import describe

folder = Path(__file__).parent
prior = root / 'work/watch-live-20260908/frames-verified/1788876006770764600.jpg'
dark = root / 'work/watch-live-20260908/frames-verified/1788876016434463800.jpg'
heldout = folder / 'heldout-full.png'
bird = root / 'work/watch-live-20260908/selected-window.png'
prompt = (
    'These images are ordered oldest to newest from one window. '
    'Describe the main subject and visible action in the LAST video frame. '
    'Use previous frames only to understand continuity. A camera cut can change what is visible. '
    'Ignore browser controls and suggested videos. Do not infer sound or invent hidden objects. '
    'If the image is too dark or unclear, state what cannot be identified. '
    'Answer in one or two factual sentences.'
)
cases = [('dark384', [dark],384), ('dark640',[dark],640),
         ('dark_pair640',[prior,dark],640), ('dark_pair896',[prior,dark],896),
         ('heldout384',[heldout],384), ('heldout640',[heldout],640),
         ('bird640',[bird],640)]
for name, files, edge in cases:
    started = time.time()
    result = describe(prompt, {'images':[base64.b64encode(p.read_bytes()).decode() for p in files],
                              'max_edge':edge,'context_edge':320}, max_tokens=110)
    row = {'case':name, 'elapsed_s':time.time()-started, 'result':result}
    with (folder / 'bench.jsonl').open('a', encoding='utf-8') as out:
        out.write(json.dumps(row)+'\n')
    print(json.dumps(row), flush=True)
