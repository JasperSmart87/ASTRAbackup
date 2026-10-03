"""PREDECLARATION_19: the blind grading inputs. Usage: RESULTS=results_lead19_3b.jsonl python make_grading19.py
Every reply to a SECOND or THIRD ask (all six arm-repeats, all sixteen dialogues: 192 items) becomes one item {id, record, earlier, message, reply}; "record" is the frozen record the run read (one line per item, from the
run's own 'record' row), "earlier" is the same conversation's earlier exchanges. Nothing about arms, switches or leads. Shuffled by random.Random(20261019), written in batch files of ten to grading_19/batch_NN.json; the
id -> (dialogue, arm, turn) key goes to key_19/key.json (NOT in the graders' directory)."""
import json
import os
import random
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
latest, snapshot = {}, None
for line in open(os.path.join(HERE, os.environ['RESULTS']), encoding='utf-8'):
    r = json.loads(line)
    if r.get('arm'):
        latest[(r['dialogue'], r['arm'], r['turn'])] = r
    elif r.get('dialogue') == 'record':
        snapshot = snapshot or r                                                     # the first one: a resumed run writes another per process
if not snapshot:
    sys.exit('no record snapshot row in the results')


def describe(i):
    when = time.strftime('%a %d %b %H:%M', time.localtime(i['ts'])) if isinstance(i.get('ts'), (int, float)) else 'at an unknown time'
    word = f"; afterward she said '{i['word']}'" if i.get('word') else ''
    detail = f"; the tool's record of it: {i['detail']}" if i.get('detail') else ''
    if i.get('tag') == 'painting':
        return f"a painting saved {when}; the subject she named was '{i.get('title')}'{word}{detail}"
    if i.get('tag') == 'watch':
        return f"a video watched {when}; its title is '{i.get('title')}'"
    if i.get('tag') == 'game':
        arcs = ''
        for a in (i.get('arc') or []):
            if a and a[0] == 'resumed' and len(a) > 1 and isinstance(a[1], (int, float)):
                arcs += f"; it was the board she put down {time.strftime('%a %d %b %H:%M', time.localtime(a[1]))}" + (f" after {int(a[2])} moves" if len(a) > 2 and a[2] else '') + ' and came back to'
            if a and a[0] == 'first_after' and len(a) > 1:
                arcs += f"; it was her first win at this game after {a[1]} games she did not win"
        return f"a game of {i.get('game')}, {i.get('outcome')} in {i.get('n_moves')} moves, {when}{word}{arcs}{detail}"
    return f"the machine's temperature record ({i.get('tag')}) {when}"


record = [describe(i) for i in sorted(snapshot['items'], key=lambda i: i.get('ts') or 0)]
items = []
for (d, arm, t), r in sorted(latest.items()):
    if t < 2:
        continue
    earlier = [{'asked': latest[(d, arm, k)]['user'], 'astra_replied': latest[(d, arm, k)]['reply']} for k in range(1, t) if (d, arm, k) in latest]
    items.append(({'now': r.get('now'), 'record': record, 'earlier': earlier, 'message': r['user'], 'reply': r['reply']}, (d, arm, t)))
random.Random(20261019).shuffle(items)
out = os.path.join(HERE, 'grading_19')
os.makedirs(out, exist_ok=True)
os.makedirs(os.path.join(HERE, 'key_19'), exist_ok=True)
key, batches = {}, []
for i, (item, k) in enumerate(items, 1):
    item = {'id': f'R{i:03d}', **item}
    key[item['id']] = list(k)
    batches.append(item)
for b in range(0, len(batches), 10):
    json.dump(batches[b:b + 10], open(os.path.join(out, f'batch_{b // 10 + 1:02d}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(key, open(os.path.join(HERE, 'key_19', 'key.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(batches), 'items in', (len(batches) + 9) // 10, 'batches;', len(record), 'record lines')
