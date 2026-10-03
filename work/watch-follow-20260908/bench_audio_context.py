"""Same saved evidence through local reply models. No external actions/audio."""
import argparse
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FOLDER = Path(__file__).parent
parser = argparse.ArgumentParser()
parser.add_argument('--model', choices=['instruct','reasoning','8b'], default='instruct')
parser.add_argument('--cases', default='playing11,playing9,image1')
parser.add_argument('--modes', default='baseline,expanded')
parser.add_argument('--shared-vision', action='store_true')
args = parser.parse_args()
model_folder = {'instruct':'ministral-3-3b-bf16',
                'reasoning':'ministral-3-3b-reasoning-bf16', '8b':'ministral-3-8b-bf16'}[args.model]
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_LLM_LOCAL_ONLY='1', ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_LOCAL_ALL='1', ASTRA_ARCHITECT_MODEL_PATH=str(ROOT / 'models' /
        model_folder), ASTRA_PREFILL_CHUNK_SIZE='256' if args.model == '8b' else '1024',
    ASTRA_ARCHITECT_MAX_INPUT_TOKENS='8192', ASTRA_LOCAL_REASONING_TOKENS='256' if args.model == 'reasoning' else '0',
    ASTRA_VISION_MODEL_PATH=str(ROOT/'models'/model_folder) if args.shared_vision else str(ROOT/'models/qwen3-vl-2b-instruct'), ASTRA_VISION_LOCAL='1',
    ASTRA_VISION_KEEP_WARM='1', ASTRA_VISION_EVICT_ARCHITECT='0',
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')

import memory_agent
import watch_memory as wm
import daily_tools
from watch_audio_context import recent_clips, context_description
from local_architect import LocalArchitect
from local_vision import LocalVision
from llm import LLMClient
assert LocalArchitect.instance().available
assert LocalVision.instance()._load()  # Match the live app's resident models.
model = LLMClient()
original = wm.conversation_evidence
results = []

for case in args.cases.split(','):
    evidence = json.loads((FOLDER/(case+'-evidence.json')).read_text())
    question = json.loads((FOLDER/(case+'-reply.json')).read_text())['question']
    for mode in args.modes.split(','):
        wm._session = evidence['session']
        def packet():
            result = original()
            if mode == 'expanded':
                clips = recent_clips(evidence['session'], evidence['at'])
                speech = [h for h in clips if h.get('kind','transcript') == 'transcript']
                result['audio_transcripts'] = [{'text':h['text'],
                    'age_seconds':round(evidence['at']-h['at'],1), 'duration_seconds':h.get('duration_s')}
                    for h in speech]
                result['audio_transcripts_available'] = bool(speech)
                result['audio_context'] = context_description(clips, evidence['at'])
            return result
        emitted = []; statuses = []; started = time.perf_counter()
        # Fixed snapshots never touch live session files. Benchmark tool execution
        # fails explicitly, so a native read/write request is not an action receipt.
        with patch.object(wm,'time',SimpleNamespace(time=lambda:evidence['at'])), \
             patch.object(wm,'conversation_evidence',packet), \
             patch.object(memory_agent,'execute',side_effect=RuntimeError('No actions in benchmark')):
            answer, receipts = memory_agent.run(model,question,
                daily={'schema':daily_tools.SCHEMA,'interrupted':lambda:False},
                conversation={'cancelled':lambda:False,
                    'emit':lambda text:emitted.append({'seconds':time.perf_counter()-started,'text':text}),
                    'on_status':statuses.append})
        row = dict(case=case,mode=mode,model=args.model,elapsed_s=time.perf_counter()-started,
            emitted=emitted,status=statuses,answer=answer,receipts=receipts,shared_vision=args.shared_vision,
            prefill_chunk_size=os.environ['ASTRA_PREFILL_CHUNK_SIZE'])
        results.append(row)
        (FOLDER/('audio-context-'+args.model+'.json')).write_text(json.dumps(results,indent=2),encoding='utf-8')
        print(json.dumps(row),flush=True)

if args.model == '8b':
    started = time.perf_counter()
    text,calls = model.query_tools('Read the exact title of the window you are watching. Use read_watch_source.',
        system='You are Astra. Watch is active. Read the selected source record before answering the title question.',
        tools=[t for t in memory_agent.SCHEMA if t['function']['name']=='read_watch_source'],
        temp=0,max_tokens=192,raise_errors=True)
    result = {'elapsed_s':time.perf_counter()-started,'text':text,'calls':calls,
              'note':'Native action selection only. No tool was executed.'}
    (FOLDER/'8b-native-tool-check.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)
