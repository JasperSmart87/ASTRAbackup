"""Two-process, real-model memory check. All profiles are isolated test data."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1', ASTRA_ARCHITECT_LOCAL_ALL='1',
    ASTRA_ARCHITECT_MODEL_PATH=str(ROOT/'models/ministral-3-3b-bf16'),
    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
import people, person_memory, memory_agent, memory_catalog, llm, token_account

phase = sys.argv[1]
scratch = (Path(__file__).parent/sys.argv[2]).resolve()
scratch.relative_to(Path(__file__).parent.resolve())
scratch.mkdir(parents=True, exist_ok=True)
people.STATE_PATH = str(scratch/'people.json')
people.BASE = str(scratch)
memory_catalog.PATH = scratch/'catalog.sqlite3'
memory_catalog.ROOT = scratch
llm._CACHE_PATH = str(scratch/'cache.json')
token_account.LEDGER = str(scratch/'tokens.jsonl')
cases = [
    ('Rowan', 'My favourite instrument is the oboe.', 'What is my favourite instrument?', 'oboe', 'cello'),
    ('Rowan', 'My usual walking route is the canal path.', 'What is my usual walking route?', 'canal', 'ridge'),
    ('Rowan', 'The book I am reading is Earthsea.', 'Which book am I reading?', 'earthsea', 'dune'),
    ('Rowan', 'My preferred tea is rooibos.', 'What tea do I prefer?', 'rooibos', 'peppermint'),
    ('Rowan', 'My current project is named Cedar Lamp.', 'What is my current project named?', 'cedar lamp', 'copper kite'),
    ('Morgan', 'My favourite instrument is the cello.', 'What is my favourite instrument?', 'cello', 'oboe'),
    ('Morgan', 'My usual walking route is the ridge trail.', 'What is my usual walking route?', 'ridge', 'canal'),
    ('Morgan', 'The book I am reading is Dune.', 'Which book am I reading?', 'dune', 'earthsea'),
    ('Morgan', 'My preferred tea is peppermint.', 'What tea do I prefer?', 'peppermint', 'rooibos'),
    ('Morgan', 'My current project is named Copper Kite.', 'What is my current project named?', 'copper kite', 'cedar lamp'),
]
if phase == 'write':
    if Path(people.STATE_PATH).exists():
        raise ValueError('Choose a new isolated output folder.')
    for name in ('Rowan', 'Morgan'):
        person_memory.introduce(name)
elif phase != 'read':
    raise ValueError('Phase must be write or read.')

client = llm.LLMClient()
rows = []
for index, (speaker, statement, question, expected, other) in enumerate(cases):
    prompt = statement + ' Please remember that.' if phase == 'write' else question
    started = time.monotonic()
    answer, receipts = memory_agent.run(client, prompt, speaker, max_rounds=4,
        how_known='isolated test participant', recent=[])
    passed = any(r.get('result', {}).get('saved') for r in receipts) if phase == 'write' else (
        expected in answer.lower() and other not in answer.lower())
    row = {'case': index + 1, 'phase': phase, 'process': os.getpid(), 'speaker': speaker,
           'request': prompt, 'answer': answer, 'receipts': receipts, 'passed': passed,
           'seconds': round(time.monotonic()-started, 2)}
    rows.append(row)
    (scratch/(phase+'.json')).write_text(json.dumps(rows, indent=2), encoding='utf-8')
    print(json.dumps({'case':index+1, 'phase':phase, 'answer':answer, 'passed':passed}), flush=True)
print(f'{phase}: {sum(r["passed"] for r in rows)}/10 passed', flush=True)
raise SystemExit(0 if all(r['passed'] for r in rows) else 1)
