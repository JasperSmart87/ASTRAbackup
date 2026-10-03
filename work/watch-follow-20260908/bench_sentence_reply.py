"""Fixed live evidence through Astra's model; no tool execution or playback."""
import json, os, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
os.environ.update(ASTRA_LLM_MODE='local',ASTRA_LLM_LOCAL_ONLY='1',ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_LOCAL_ALL='1',ASTRA_ARCHITECT_MODEL_PATH=str(root/'models/ministral-3-3b-bf16'),
    ASTRA_ARCHITECT_MAX_INPUT_TOKENS='8192', ASTRA_LOCAL_REASONING_TOKENS='0',
    HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
import conversation_reply, memory_agent, watch_memory, daily_tools
from local_architect import LocalArchitect
from llm import LLMClient
assert LocalArchitect.instance().available
model=LLMClient();folder=Path(__file__).parent
original=conversation_reply.PROTOCOL
single=original.replace('the next one to three complete sentences','only your next complete sentence')
evidence_fn=watch_memory.live_evidence
def labelled_evidence():
    packet=evidence_fn()
    packet['title_source']=('Unverified page title supplied by the video publisher. It does not establish the '
        'speaker identity, employer, credentials, or the truth of a claim. Use current speech to identify the topic.')
    return packet
results=[]
for case in ('playing9','playing8','playing3'):
    evidence=json.loads((folder/(case+'-evidence.json')).read_text())
    question=json.loads((folder/(case+'-reply.json')).read_text())['question']
    for mode in ('baseline','one_sentence'):
        watch_memory._session=evidence['session'];emitted=[];status=[];started=time.perf_counter()
        protocol=original if mode=='baseline' else single
        with patch.object(conversation_reply,'PROTOCOL',protocol),patch.object(memory_agent,'PROTOCOL',protocol), \
             patch.object(watch_memory,'time',SimpleNamespace(time=lambda:evidence['at'])), \
             patch.object(watch_memory,'live_evidence',evidence_fn if mode=='baseline' else labelled_evidence), \
             patch.object(memory_agent,'execute',side_effect=RuntimeError('Benchmark cannot execute actions')):
            reply,receipts=memory_agent.run(model,question,
                daily={'schema':daily_tools.SCHEMA,'interrupted':lambda:False},
                conversation={'cancelled':lambda:False,
                    'emit':lambda text:emitted.append({'at_s':time.perf_counter()-started,'text':text}),
                    'on_status':status.append})
        record={'case':case,'mode':mode,'elapsed_s':time.perf_counter()-started,
                'emitted':emitted,'status':status,'reply':reply,'receipts':receipts}
        results.append(record);print(json.dumps(record),flush=True)
        (folder/'sentence-reply-bench.json').write_text(json.dumps(results,indent=2))
