import os, sys, json, time, base64, io
from pathlib import Path
from PIL import Image, ImageOps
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
cases = [('bird', root/'work/watch-live-20260908/selected-window.png'),
         ('heldout', folder/'heldout-full.png'),
         ('dark', root/'work/watch-live-20260908/frames-verified/1788876016434463800.jpg')]
for name, path in cases:
    # Diagnostic crops only: bounds inspected in these saved fixtures.
    im = Image.open(path).convert('RGB')
    w,h = im.size
    im = im.crop((int(w*.015),int(h*.175),int(w*.70),int(h*.82)))
    if name == 'dark':
        im = ImageOps.autocontrast(im, cutoff=1)
    im.save(folder/(name+'-focus.png'))
    b = io.BytesIO(); im.save(b, format='PNG')
    started = time.time()
    result = describe('Describe what is visible in this image. Answer briefly.',
        {'images':[base64.b64encode(b.getvalue()).decode()], 'max_edge':896}, max_tokens=90)
    row = {'case':name, 'elapsed_s':time.time()-started, 'result':result}
    with (folder/'focus.jsonl').open('a',encoding='utf-8') as out:
        out.write(json.dumps(row)+'\n')
    print(json.dumps(row),flush=True)
