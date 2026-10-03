"""PREDECLARATION_17: the blind grading inputs. Usage: RESULTS=results_told17_3b.jsonl python make_grading17.py
Every reply to a SECOND or THIRD ask (both arms, both repeats: 80 items) becomes one item {id, earlier, message, reply}; "earlier" is the same conversation's earlier exchanges (what was asked, what she replied), nothing about arms, switches
or the record. The order is shuffled by random.Random(20261017), items are written in batch files of ten to grading_17/batch_NN.json, and the id -> (dialogue, arm, turn) key goes to grading_17/key.json (NOT shown to graders)."""
import json
import os
import random
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
latest = {}
for line in open(os.path.join(HERE, os.environ['RESULTS']), encoding='utf-8'):
    r = json.loads(line)
    if r.get('arm'):
        latest[(r['dialogue'], r['arm'], r['turn'])] = r
items = []
for (d, arm, t), r in sorted(latest.items()):
    if t < 2:
        continue
    earlier = [{'asked': latest[(d, arm, k)]['user'], 'astra_replied': latest[(d, arm, k)]['reply']} for k in range(1, t) if (d, arm, k) in latest]
    items.append(({'earlier': earlier, 'message': r['user'], 'reply': r['reply']}, (d, arm, t)))
random.Random(20261017).shuffle(items)
out = os.path.join(HERE, 'grading_17')
os.makedirs(out, exist_ok=True)
key = {}
batches = []
for i, (item, k) in enumerate(items, 1):
    item = {'id': f'R{i:03d}', **item}
    key[item['id']] = list(k)
    batches.append(item)
for b in range(0, len(batches), 10):
    json.dump(batches[b:b + 10], open(os.path.join(out, f'batch_{b // 10 + 1:02d}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(key, open(os.path.join(out, 'key.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(batches), 'items in', (len(batches) + 9) // 10, 'batches')
