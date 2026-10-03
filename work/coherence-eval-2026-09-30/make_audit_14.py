"""AUDIT_14 (read-only on her turn journal): the real conversational turns of Jasper (speaker 'Jasper' or unattributed), at most 60 words, completed with a reply. Writes audit14_pop.json
(id, when, speaker, request, response, the tools she called, the two turns before it within 30 minutes) and the classification batches audit14_class_<n>.json (id and request only)."""
import contextlib
import datetime
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('SELECT data FROM turns ORDER BY at')]


def tools(r):
    out = []
    for x in r.get('receipts') or []:
        name = (x.get('call') or {}).get('name') or (x.get('arguments') or {}).get('action') or x.get('name')
        if name:
            out.append({'tool': name, 'ok': x.get('success', True) if 'success' in x else not x.get('error')})
    return out


pop = []
for i, r in enumerate(rows):
    if r.get('origin') != 'human turn' or not r.get('completed') or not (r.get('response') or '').strip():
        continue
    if r.get('speaker') not in ('Jasper', None):
        continue
    if len(r['request'].split()) > 60:
        continue
    prev = [{'user': p['request'][:300], 'astra': (p.get('response') or '')[:300]} for p in rows[max(0, i - 2):i] if p.get('at') and r['at'] - p['at'] < 1800 and (p.get('response') or '').strip()]
    pop.append({'id': f'T{len(pop) + 1:03d}', 'when': datetime.datetime.fromtimestamp(r['at']).strftime('%a %d %b %H:%M'), 'speaker': r.get('speaker') or 'unattributed', 'request': r['request'], 'response': r['response'],
                'tools': tools(r), 'before': prev})
json.dump(pop, open(os.path.join(HERE, 'audit14_pop.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
size = -(-len(pop) // 3)
for b in range(3):
    chunk = [{'id': p['id'], 'request': p['request']} for p in pop[b * size:(b + 1) * size]]
    json.dump(chunk, open(os.path.join(HERE, f'audit14_class_{b + 1}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(pop), 'turns;', [len(pop[b * size:(b + 1) * size]) for b in range(3)], 'per batch')
