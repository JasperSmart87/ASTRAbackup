import os, sys, json, time, base64
from pathlib import Path
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.environ.update(ASTRA_VISION_MODEL_PATH=str(root/'models/qwen3-vl-2b-instruct'),
    ASTRA_VISION_LOCAL='1', ASTRA_VISION_KEEP_WARM='1', ASTRA_VISION_SHARE_MODEL='0',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
from local_vision import describe
folder = Path(__file__).parent
saved = root/'work/watch-live-20260908/frames-verified'
cases = [('bird',[root/'work/watch-live-20260908/selected-window.png']),
         ('heldout',[folder/'heldout-full.png']),
         ('dark',[saved/'1788876016434463800.jpg']),
         ('sequence',[saved/(n+'.jpg') for n in
          ['1788876035412796400','1788876045655153700','1788876056177511000']])]
for name, files in cases:
    prompt = ('Describe the main subjects and objects visible in the video frame. '
        'Ignore browser controls and thumbnails. Use only visible evidence. '
        'State uncertainty when details are unclear. Answer in two factual sentences.')
    if len(files)>1:
        prompt = ('Images are ordered oldest to newest. Describe the main video scene in the last image, '
            'then what changed since the earlier images. Ignore browser controls and thumbnails. '
            'Do not infer audio or unseen events. Use two factual sentences. If details are unclear, say so.')
    started=time.time()
    result=describe(prompt, {'images':[base64.b64encode(p.read_bytes()).decode() for p in files],
        'max_edge':768,'context_edge':512}, max_tokens=128)
    row={'case':name,'elapsed_s':time.time()-started,'result':result}
    with (folder/'qwen.jsonl').open('a',encoding='utf-8') as out: out.write(json.dumps(row)+'\n')
    print(json.dumps(row),flush=True)
