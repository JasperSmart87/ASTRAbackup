"""Real local model, isolated people and action stores. No canned model answers."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1',
    ASTRA_ARCHITECT_LOCAL_ALL='1', ASTRA_ARCHITECT_MODEL_PATH=str(ROOT/'models/ministral-3-3b-bf16'),
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
import people, person_memory, memory_catalog, activities, waking_mind, turn_journal
import llm, token_account, memory_agent, daily_tools

results = []
with tempfile.TemporaryDirectory(prefix='astra-acceptance-') as folder:
    scratch = Path(folder)
    people.STATE_PATH = str(scratch/'people.json')
    people.BASE = str(scratch)
    memory_catalog.PATH = scratch/'catalog.sqlite3'
    memory_catalog.ROOT = scratch
    activities.PATH = scratch/'activities.sqlite3'
    waking_mind.REST_PATH = scratch/'rest.json'
    turn_journal.PATH = scratch/'turns.sqlite3'
    llm._CACHE_PATH = str(scratch/'cache.json')
    token_account.LEDGER = str(scratch/'tokens.jsonl')
    person_memory.introduce('Rowan')
    person_memory.introduce('Morgan')
    client = llm.LLMClient()
    def ask(text, speaker):
        start = time.monotonic()
        answer, receipts = memory_agent.run(client, text, speaker, how_known='test participant introduction',
            daily={'schema': daily_tools.SCHEMA,
                   'execute': lambda name, args: daily_tools.execute(name, args, speaker)}, recent=[])
        row = {'request': text, 'speaker': speaker, 'answer': answer,
               'receipts': receipts, 'seconds': round(time.monotonic()-start, 2)}
        results.append(row)
        print(json.dumps(row), flush=True)
        Path(__file__).with_name('model-acceptance.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
        return answer or '', receipts
    try:
        answer, receipts = ask('My favourite instrument is the bassoon. Please remember that.', 'Rowan')
        assert any(r.get('result', {}).get('saved') for r in receipts), 'No real memory save'
        answer, _ = ask('What instrument is my favourite?', 'Rowan')
        assert 'bassoon' in answer.lower(), 'Recall failed'
        answer, receipts = ask('Correction: my favourite instrument is now the oboe, not the bassoon. Replace that preference.', 'Rowan')
        assert any(r.get('arguments', {}).get('action') == 'correct_person' and r.get('success') for r in receipts), 'No real correction'
        client = llm.LLMClient()  # no conversational state carries across this boundary
        answer, _ = ask('What is my favourite instrument now?', 'Rowan')
        assert 'oboe' in answer.lower(), 'Corrected recall failed'
        active = [f for f in person_memory.profile('Rowan')['facts'] if not f.get('superseded_at')]
        assert all('oboe' in f['text'].lower() for f in active), 'Old preference remains active'
        answer, _ = ask('What is my favourite instrument?', 'Morgan')
        assert 'bassoon' not in answer.lower() and 'oboe' not in answer.lower(), 'Another participant fact leaked'
        answer, receipts = ask('Look through your camera now. What is visible?', '')
        assert any(r.get('call', {}).get('name') == 'observe_room' and not r.get('success') for r in receipts), 'Missing sensor failure not exercised'
        assert any(w in answer.lower() for w in ('unavailable', 'cannot', 'could not', 'unable', 'failed')), 'Sensor failure reply is not grounded'
        print('MODEL_ACCEPTANCE_PASS', flush=True)
    finally:
        import local_architect
        local_architect.LocalArchitect.instance().unload()
