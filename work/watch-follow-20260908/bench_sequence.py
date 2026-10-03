import os, sys, json, time, base64, io
from pathlib import Path
from PIL import Image, ImageStat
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
saved = root/'work/watch-live-20260908/frames-verified'
names = ['1788876035412796400','1788876045655153700','1788876056177511000']
def frame(name, lift=False):
    im = Image.open(saved/(name+'.jpg')).convert('RGB')
    if lift:
        im = im.point([round(255*(i/255)**.6) for i in range(256)]*3)
    buf = io.BytesIO(); im.save(buf, format='PNG')
    return base64.b64encode(buf.getvalue()).decode()
cases = [('back_single',[names[1]],False), ('wide_back',names[:2],False),
         ('wide_back_lift',names[:2],True), ('sequence',names,False), ('sequence_lift',names,True)]
for name, files, lift in cases:
    started = time.time()
    prompt = ('Images are ordered oldest to newest. Describe the main video scene in the last image, '
        'then what changed since the earlier images. Do not describe browser controls or thumbnails. '
        'Do not infer audio or unseen events. Use two factual sentences. If details are unclear, say so.')
    result = describe(prompt, {'images':[frame(n,lift) for n in files],
        'max_edge':768,'context_edge':512}, max_tokens=128)
    row = {'case':name,'elapsed_s':time.time()-started,'result':result}
    with (folder/'sequence.jsonl').open('a',encoding='utf-8') as out: out.write(json.dumps(row)+'\n')
    print(json.dumps(row),flush=True)
