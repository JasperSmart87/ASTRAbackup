import os, sys, time, json, base64
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
os.environ.update(ASTRA_LLM_MODE='local',ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_MODEL_PATH=str(root/'models/ministral-3-3b-bf16'),
    ASTRA_VISION_MODEL_PATH=str(root/'models/qwen3-vl-2b-instruct'),
    ASTRA_VISION_LOCAL='1',ASTRA_VISION_KEEP_WARM='1',ASTRA_VISION_EVICT_ARCHITECT='0',
    HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTORCH_CUDA_ALLOC_CONF='backend:native')
from local_architect import LocalArchitect
from local_vision import LocalVision
import torch
a=LocalArchitect.instance(); assert a.available
v=LocalVision.instance();assert v._load()
stats={'free_total':torch.cuda.mem_get_info(),'allocated':torch.cuda.memory_allocated(),
       'reserved':torch.cuda.memory_reserved()}
start=time.time()
caption=v.describe('Describe the main video image, ignoring browser controls. Use two factual sentences.',
    {'images':[base64.b64encode((root/'work/watch-live-20260908/frames-verified/1788876016434463800.jpg').read_bytes()).decode()],
     'max_edge':768,'max_sentences':2},max_tokens=100)
stats.update(vision_s=time.time()-start,caption=caption)
start=time.time()
reply=a.generate([{'role':'user','content':'Reply with the result of 19 + 23, then the word DONE.'}],max_tokens=30)
stats.update(reply_s=time.time()-start,reply=reply)
(Path(__file__).parent/'resident.json').write_text(json.dumps(stats,indent=2),encoding='utf-8')
print(json.dumps(stats),flush=True)
