"""Compare native prompt chunking with both local models resident. No actions."""
import os, sys, time, json, gc
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
os.environ.update(ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_MODEL_PATH=str(root/'models/ministral-3-3b-bf16'),
    ASTRA_VISION_MODEL_PATH=str(root/'models/qwen3-vl-2b-instruct'),
    ASTRA_VISION_LOCAL='1',ASTRA_VISION_KEEP_WARM='1',ASTRA_VISION_EVICT_ARCHITECT='0',
    HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTORCH_CUDA_ALLOC_CONF='backend:native')
from local_architect import LocalArchitect
from local_vision import LocalVision
import torch
from transformers import StoppingCriteriaList
a=LocalArchitect.instance(); assert a.available
v=LocalVision.instance(); assert v._load()
evidence=json.loads((Path(__file__).parent/'playing7-evidence.json').read_text())
observations=json.dumps(evidence['session']['heard'][-15:])
messages=[{'role':'system','content':'Answer from the supplied observations. Give a short factual summary.'},
          {'role':'user','content':observations+' What was the speaker explaining?'}]
ids=a._tokenizer.apply_chat_template(messages,add_generation_prompt=True,return_tensors='pt',return_dict=True)['input_ids'].to('cuda')
# Fixed input and greedy output isolate the runtime change from conversation changes.
ids=ids[:,-4000:]
records=[]
for chunk in (None,512,1024,None,512):
    gc.collect();torch.cuda.empty_cache();torch.cuda.reset_peak_memory_stats();torch.cuda.synchronize()
    started=time.perf_counter();first=[]
    def on_token(input_ids,scores,**kwargs):
        if not first:
            torch.cuda.synchronize();first.append(time.perf_counter()-started)
            torch.cuda.empty_cache()
        return False
    with torch.no_grad():
        out=a._model.generate(input_ids=ids,max_new_tokens=48,do_sample=False,
            pad_token_id=a._tokenizer.eos_token_id,prefill_chunk_size=chunk,
            stopping_criteria=StoppingCriteriaList([on_token]))
    torch.cuda.synchronize()
    record={'chunk':chunk,'tokens':ids.shape[1],'first_s':first[0],
            'total_s':time.perf_counter()-started,
            'peak_allocated_mb':round(torch.cuda.max_memory_allocated()/1e6),
            'peak_reserved_mb':round(torch.cuda.max_memory_reserved()/1e6),
            'output_ids':out[0,ids.shape[1]:].tolist(),
            'text':a._tokenizer.decode(out[0,ids.shape[1]:],skip_special_tokens=True)}
    records.append(record);print(json.dumps(record),flush=True)
    (Path(__file__).parent/'prefill-bench.json').write_text(json.dumps(records,indent=2))
    del out
