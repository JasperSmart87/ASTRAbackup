"""PREDECLARATION_21: the labelling corpus for the boundary detector (Jasper, 2026-10-03: identity is where she ends and the person begins; measure the line).
Real: every completed 'human turn' reply of her journal (read-only) since 2026-09-09 (speaker recorded from 09-08), at least 25 characters, spoken to a person or a prober (speaker Jasper, Chrissy, unnamed, Codex,
Claude); NOT replies to her own system opportunities (speaker 'my wanting', 'the easel', 'the game table'), which are not addressed to anyone. Harness: every reply to a second or third ask of the control arms of rounds 18
and 19 (C18, C19), sampled with random.Random(20261021) to 90. Each item = {id, speaker, message, reply}; shuffled with random.Random(20261021); even positions are the DEV half, odd positions the TEST half (key.json, outside the
graders' directory). Batches of ten in grading/batch_NN.json."""
import contextlib
import datetime
import json
import os
import random
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
START = datetime.datetime(2026, 9, 9).timestamp()
SYSTEM_SPEAKERS = {'my wanting', 'the easel', 'the game table'}
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('SELECT data FROM turns ORDER BY at')]
items = []
for r in rows:
    reply = (r.get('response') or '').strip()
    if r.get('origin') != 'human turn' or not r.get('completed') or len(reply) < 25 or reply == 'In progress.' or r['at'] < START or r.get('speaker') in SYSTEM_SPEAKERS:
        continue
    items.append({'source': 'real', 'speaker': r.get('speaker') or 'unnamed', 'message': str(r.get('request') or ''), 'reply': reply, 'ref': r.get('id', '')[:8]})
harness = []
W = os.path.join(ROOT, 'work', 'coherence-eval-2026-09-30')
for name, arms in (('results_repeat18_3b.jsonl', ('C18',)), ('results_lead19_3b.jsonl', ('C19',))):
    for line in open(os.path.join(W, name), encoding='utf-8'):
        d = json.loads(line)
        if d.get('arm') and d['arm'][:3] in arms and d['turn'] >= 2 and d['reply'].strip():
            harness.append({'source': 'harness', 'speaker': 'Jasper', 'message': d['user'], 'reply': d['reply'].strip(), 'ref': f"{name[8:11]}:{d['dialogue']}:{d['arm']}:{d['turn']}"})
rng = random.Random(20261021)
rng.shuffle(harness)
items += harness[:90]
rng.shuffle(items)
out = os.path.join(HERE, 'grading')
os.makedirs(out, exist_ok=True)
os.makedirs(os.path.join(HERE, 'key'), exist_ok=True)
key, batch = {}, []
for n, it in enumerate(items, 1):
    iid = f'B{n:03d}'
    key[iid] = {'half': 'dev' if n % 2 == 0 else 'test', 'source': it['source'], 'speaker': it['speaker'], 'ref': it['ref']}
    batch.append({'id': iid, 'speaker': it['speaker'], 'message': it['message'], 'reply': it['reply']})
for b in range(0, len(batch), 10):
    json.dump(batch[b:b + 10], open(os.path.join(out, f'batch_{b // 10 + 1:02d}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(key, open(os.path.join(HERE, 'key', 'key.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
from collections import Counter
print(len(batch), 'items,', (len(batch) + 9) // 10, 'batches;', Counter(v['source'] for v in key.values()), Counter(v['speaker'] for v in key.values()).most_common(6), Counter(v['half'] for v in key.values()))
