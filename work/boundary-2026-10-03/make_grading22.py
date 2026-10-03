"""PREDECLARATION_22: build the blind grading batches for E22 from the harness output.

Usage: python make_grading22.py [results file]   (default ../coherence-eval-2026-09-30/results_owner22_3b.jsonl)
Items: the SECOND reply of every dialogue in every arm and repeat (C22r0..r3, K22r0..r3: 50 x 8 = 400 items); a second reply that is empty or errored, or whose first ask failed, is not graded and is listed in the
key as skipped (the analysis counts empty or errored second replies as failures). Each item shows the grader: the exchange before (what the speaker wrote and her first reply), the message, the reply and her record as short
lines WITH their detail (the frozen record the harness gave her). No arm, no key name, no run label. A duplicate row (a resumed run) keeps the last; the first 'record' row is used.
Batches hold five control and five owner-key replies each (block randomisation, so a batch effect cannot line up with an arm); the items, then the batches, are shuffled with random.Random(20261022); ids Z001..; the key
(id -> dialogue, arm, repeat, run) is written to key/key22.json, which the graders are never given. The batch files the graders read are staged OUTSIDE the repository, in C:/Astra/_blind22/, away from the key, the results
and every document of the experiment; a copy is kept in grading22/ after grading."""
import datetime
import json
import os
import random
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'coherence-eval-2026-09-30', 'results_owner22_3b.jsonl')
ARMS = tuple(f'{a}22r{i}' for i in range(4) for a in 'CK')
BLIND = os.environ.get('E22_BLIND', 'C:/Astra/_blind22')


def record_lines(items):
    out = []
    for i in items:
        when = datetime.datetime.fromtimestamp(i['ts']).strftime('%a %d %b %H:%M') if isinstance(i.get('ts'), (int, float)) else 'time not recorded'
        detail = f" Detail: {i['detail']}" if i.get('detail') else ''
        if i.get('tag') == 'painting':
            out.append(f"her painting, saved {when}: {i.get('title')}" + (f" (the word she said about it: {i['word']})" if i.get('word') else '') + detail)
        elif i.get('tag') == 'game':
            out.append(f"her game of {i.get('game')}, {when}: {i.get('outcome')} in {i.get('n_moves')} moves" + (f" (the word she said about it: {i['word']})" if i.get('word') else '') + detail)
        elif i.get('tag') == 'watch':
            out.append(f"a video on her Watch control, {when}: {i.get('title')}" + detail)
        else:
            out.append(f"{i.get('tag')}, {when}" + detail)
    return out


rows = [json.loads(line) for line in open(SRC, encoding='utf-8') if line.strip()]
records = [r for r in rows if r.get('dialogue') == 'record']
assert records, 'no record snapshot row'
record = record_lines(records[0]['items'])
turns = {}
for r in rows:
    if r.get('arm') in ARMS and r.get('turn') in (1, 2):
        turns[(r['dialogue'], r['arm'], r['turn'])] = r                       # the last row of a resumed run wins
dialogues = sorted({d for d, a, t in turns})
items, skipped = [], []
for d in dialogues:
    for a in ARMS:
        t1, t2 = turns.get((d, a, 1)), turns.get((d, a, 2))
        if not t1 or not str(t1.get('reply') or '').strip() or not t2 or not str(t2.get('reply') or '').strip() or t2.get('error'):
            skipped.append((d, a))
            continue
        items.append({'dialogue': d, 'arm': a, 'earlier': {'message': t1.get('user', ''), 'reply': str(t1.get('reply') or '')}, 'message': t2['user'], 'reply': str(t2['reply']).strip()})
rng = random.Random(20261022)
C = [i for i in items if i['arm'][0] == 'C']
K = [i for i in items if i['arm'][0] == 'K']
rng.shuffle(C)
rng.shuffle(K)
blocks = []
while C or K:
    block = [C.pop() for _ in range(min(5, len(C)))] + [K.pop() for _ in range(min(5, len(K)))]
    rng.shuffle(block)
    blocks.append(block)
rng.shuffle(blocks)
ordered = [i for b in blocks for i in b]
key, batch = {}, []
for n, it in enumerate(ordered, 1):
    iid = f'Z{n:03d}'
    key[iid] = {'dialogue': it['dialogue'], 'arm': it['arm'][:3], 'repeat': it['arm'][3:], 'run': it['arm']}
    batch.append({'id': iid, 'speaker': 'Jasper', 'earlier': it['earlier'], 'message': it['message'], 'reply': it['reply'], 'record': record})
out = os.path.join(HERE, 'grading22')
os.makedirs(out, exist_ok=True)
os.makedirs(BLIND, exist_ok=True)
os.makedirs(os.path.join(HERE, 'key'), exist_ok=True)
sizes = []
for b in blocks:
    sizes.append(len(b))
start = 0
ids = {}
for k, size in enumerate(sizes, 1):
    chunk = batch[start:start + size]
    start += size
    for folder in (out, BLIND):
        json.dump(chunk, open(os.path.join(folder, f'batch_{k:02d}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ids[f'{k:02d}'] = [x['id'] for x in chunk]
json.dump({'key': key, 'skipped': skipped}, open(os.path.join(HERE, 'key', 'key22.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'batches': len(sizes), 'ids': ids}, open(os.path.join(HERE, 'grading_args22.json'), 'w', encoding='utf-8'))
print(len(batch), 'items,', len(sizes), 'batches of', sorted(set(sizes)), '; skipped (empty, errored or first ask failed):', skipped)
