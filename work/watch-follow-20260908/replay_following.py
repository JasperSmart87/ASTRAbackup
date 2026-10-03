"""Replay saved real observations through Astra's model, without playback or writes."""
import json, os, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_LLM_LOCAL_ONLY='1',
    ASTRA_ARCHITECT_LOCAL='1', ASTRA_ARCHITECT_LOCAL_ALL='1',
    ASTRA_ARCHITECT_MODEL_PATH=str(root/'models/ministral-3-3b-bf16'),
    ASTRA_ARCHITECT_MAX_INPUT_TOKENS='8192', ASTRA_LOCAL_REASONING_TOKENS='0',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
import watch_memory, memory_agent, daily_tools
from llm import LLMClient
model = LLMClient()
folder = Path(__file__).parent
for case in ('playing3', 'playing5'):
    evidence = json.loads((folder/(case+'-evidence.json')).read_text(encoding='utf-8'))
    prior = json.loads((folder/(case+'-reply.json')).read_text(encoding='utf-8'))
    watch_memory._session = evidence['session']
    started = time.perf_counter()
    with patch.object(watch_memory, 'time', SimpleNamespace(time=lambda:evidence['at'])), \
         patch.object(memory_agent, 'execute', side_effect=RuntimeError('Replay cannot execute actions')):
        packet = watch_memory.live_evidence()
        reply, receipts = memory_agent.run(model, prior['question'],
            daily={'schema':daily_tools.SCHEMA, 'interrupted':lambda:False},
            conversation={'cancelled':lambda:False})
    result={'case':case, 'elapsed_s':time.perf_counter()-started, 'reply':reply,
            'receipts':receipts, 'evidence':packet}
    (folder/(case+'-replay.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result),flush=True)
