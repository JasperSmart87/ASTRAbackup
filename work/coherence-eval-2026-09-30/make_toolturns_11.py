"""PREDECLARATION_11: the tool turns. Every distinct human request in her turn journal (origin 'human turn', speaker Jasper, completed, with at least one successful tool receipt, 6 to 45
words) is a candidate; 24 are drawn with a fixed seed. For each, the tool results RECORDED in that real turn are kept (trimmed) and are what the stub executor hands back when the model
calls the same tool (by action name; select_tools by group). Read-only on the journal. Writes tool_turns_11_dialogues.json {"K01": [request]} and tool_turns_11_results.json
{"K01": {action: result}}. Deterministic."""
import contextlib
import json
import os
import random
import re
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = sorted((json.loads(r[0]) for r in db.execute('SELECT data FROM turns')), key=lambda d: d.get('at', 0))


def shrink(obj, depth=0):
    """Keep the shape of a result and cap its size: lists to 4 items, strings to 400 characters, depth 6."""
    if depth > 6:
        return '...'
    if isinstance(obj, dict):
        return {k: shrink(v, depth + 1) for k, v in list(obj.items())[:40]}
    if isinstance(obj, list):
        return [shrink(v, depth + 1) for v in obj[:4]]
    if isinstance(obj, str):
        return obj if len(obj) <= 400 else obj[:400] + '...'
    return obj


seen, cands = set(), []
for r in rows:
    if r.get('origin') != 'human turn' or r.get('speaker') != 'Jasper' or not r.get('completed') or not r.get('response'):
        continue
    q = (r.get('request') or '').strip()
    if not 6 <= len(q.split()) <= 45:
        continue
    key = re.sub(r'\W+', ' ', q.lower()).strip()
    good = [x for x in (r.get('receipts') or []) if x.get('success') and isinstance(x.get('result'), dict) and (x.get('arguments') or {}).get('action')]
    if key in seen or not good:
        continue
    seen.add(key)
    results = {}
    for x in good:
        a = x['arguments']
        name = a['action'] + (':' + str(a.get('group')) if a['action'] == 'select_tools' else '')
        results.setdefault(name, shrink(x['result']))
    cands.append((q, results))
random.Random(20261005).shuffle(cands)
chosen = cands[:24]
dialogues = {f'K{i:02d}': [q] for i, (q, _) in enumerate(chosen, 1)}
results = {f'K{i:02d}': res for i, (_, res) in enumerate(chosen, 1)}
json.dump(dialogues, open(os.path.join(HERE, 'tool_turns_11_dialogues.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(results, open(os.path.join(HERE, 'tool_turns_11_results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(cands), 'candidate distinct tool-turn requests;', len(chosen), 'drawn')
for k, v in dialogues.items():
    print(' ', k, v[0][:100].replace('\n', ' '), '|', sorted(results[k])[:5])
