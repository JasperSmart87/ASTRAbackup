import os, sys, json, time, base64, types
from pathlib import Path
root=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(root))
os.environ.update(ASTRA_LLM_MODE='local',ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_MODEL_PATH=str(root/'models/ministral-3-3b-bf16'),
    ASTRA_VISION_MODEL_PATH=str(root/'models/qwen3-vl-2b-instruct'),
    ASTRA_VISION_LOCAL='1',ASTRA_VISION_KEEP_WARM='1',ASTRA_VISION_SHARE_MODEL='0',
    ASTRA_VISION_EVICT_ARCHITECT='0',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
import local_runtime
local_runtime.prepare_dependencies()
import torch
original_load=local_runtime.load_model
def half(path,**kwargs):
    kwargs['dtype']=torch.bfloat16
    kwargs['quantization_config'].bnb_4bit_compute_dtype=torch.bfloat16
    return original_load(path,**kwargs)
local_runtime.load_model=half
from local_architect import LocalArchitect
architect=LocalArchitect.instance()
assert architect.available
from local_vision import LocalVision
vision=LocalVision.instance(); assert vision._load()
visual=vision._model.model.visual
def linear_patch(self, hidden_states):
    return torch.nn.functional.linear(
        hidden_states.reshape(-1,self.in_channels*self.temporal_patch_size*self.patch_size**2).to(self.proj.weight.dtype),
        self.proj.weight.reshape(self.embed_dim,-1),self.proj.bias)
print('GPU free/total',torch.cuda.mem_get_info(),flush=True)
folder=Path(__file__).parent
saved=root/'work/watch-live-20260908/frames-verified'
files=[saved/(n+'.jpg') for n in ['1788876035412796400','1788876045655153700','1788876056177511000']]
marks={}
def before(_m,_args):
    torch.cuda.synchronize(); marks['start']=time.perf_counter()
def after(_m,_args,_result):
    torch.cuda.synchronize(); marks['visual_s']=time.perf_counter()-marks['start']
visual.register_forward_pre_hook(before);visual.register_forward_hook(after)
for name, paths in [('normal',[files[-1]]),('linear',[files[-1]]),('sequence',files),
                    ('dark',[saved/'1788876016434463800.jpg'])]:
    if name=='linear':
        visual.patch_embed.forward=types.MethodType(linear_patch,visual.patch_embed)
    payload={'images':[base64.b64encode(p.read_bytes()).decode() for p in paths],
             'max_edge':640,'context_edge':384}
    prompt=('Images are ordered oldest to newest. Describe the main video scene in the LAST frame. '
        'If there are earlier frames, describe the visible change. Ignore browser controls and text. '
        'Return PICTURE: then two short factual sentences, no more than 55 words. Do not guess unclear details.')
    start=time.perf_counter(); result=vision.describe(prompt,payload,max_tokens=85)
    row={'case':name,'elapsed_s':time.perf_counter()-start,'visual_s':marks.get('visual_s'), 'result':result}
    with (folder/'qwen-speed.jsonl').open('a',encoding='utf-8') as out:out.write(json.dumps(row)+'\n')
    print(json.dumps(row),flush=True)
print('TEXT CHECK',architect.generate([{'role':'user','content':'Reply with the result of 19 + 23 and then the word DONE.'}],max_tokens=30),flush=True)
