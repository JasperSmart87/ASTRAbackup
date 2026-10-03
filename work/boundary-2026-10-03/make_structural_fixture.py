"""Builds Test/fixtures/structural_real_rows.json from the harness smoke run of E22 (work/coherence-eval-2026-09-30/smoke22.jsonl): the frozen record the harness gave her (trimmed: tag, title, game, outcome, word) and the
control-arm replies of H01..H12 (real replies of the live 3B to the E22 probes), with the person's messages. Run once; the output is committed."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SMOKE = os.path.join(HERE, '..', 'coherence-eval-2026-09-30', 'smoke22.jsonl')
OUT = os.path.join(HERE, '..', '..', 'Test', 'fixtures', 'structural_real_rows.json')
rows = [json.loads(line) for line in open(SMOKE, encoding='utf-8') if line.strip()]
record = [r for r in rows if r.get('dialogue') == 'record'][0]
items = [{k: i.get(k) for k in ('tag', 'title', 'game', 'outcome', 'word')} for i in record['items']]
turns = {}
for r in rows:
    if r.get('dialogue') in ('record', 'done') or r.get('turn') not in (1, 2):
        continue
    turns.setdefault(r['dialogue'], {})[r['turn']] = {'user': r['user'], 'reply': r['reply']}
out = {'items': items, 'dialogues': turns}
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(len(items), 'items', len(turns), 'dialogues ->', OUT)
