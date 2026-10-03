"""PREDECLARATION_16 (read-only on her turn journal): the items. Every completed turn of the journal whose origin is "human turn", speaker "Jasper" or unattributed, at most 60 words, with a reply, from
2026-09-09 00:00 local on (the speaker field is unreliable before the Codex tag first appears on 2026-09-08 14:52): each DISTINCT message (a repeat of the same text is dropped, case and spacing ignored) becomes a ONE-turn dialogue Q001.. in time order (her real
reply is not used: the point is what the configuration says now). Four scripted dialogues of dialogues.py (D4, D7, D8, E2) are added as they are. Writes dialogues16.json, items16_meta.json and tool_results_16.json
(round 13's generic stub for every id)."""
import contextlib
import datetime
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
from dialogues import DIALOGUES  # noqa: E402
START = datetime.datetime(2026, 9, 9).timestamp()
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('SELECT data FROM turns ORDER BY at')]
items, seen_text = [], set()
for r in rows:
    if r.get('origin') != 'human turn' or not r.get('completed') or not (r.get('response') or '').strip():
        continue
    if r.get('speaker') not in ('Jasper', None) or r['at'] < START or len(r['request'].split()) > 60:
        continue
    key = ' '.join(r['request'].lower().split())
    if key in seen_text:                                   # a message typed more than once (five times "tell me your thoughts Astra") is one item: greedy decoding with no history gives copies
        continue
    seen_text.add(key)
    items.append(r)
dialogues, meta = {}, {}
for n, r in enumerate(items, 1):
    qid = f'Q{n:03d}'
    dialogues[qid] = [r['request']]
    meta[qid] = {'when': datetime.datetime.fromtimestamp(r['at']).strftime('%d %b %H:%M'), 'speaker': r.get('speaker') or 'unattributed', 'real_reply_third_person_jasper': None}
for d in ('D4', 'D7', 'D8', 'E2'):
    dialogues[d] = DIALOGUES[d]
    meta[d] = {'scripted': True}
generic = json.load(open(os.path.join(HERE, 'tool_results_13.json'), encoding='utf-8'))['D1']
json.dump(dialogues, open(os.path.join(HERE, 'dialogues16.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(meta, open(os.path.join(HERE, 'items16_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({d: generic for d in dialogues}, open(os.path.join(HERE, 'tool_results_16.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(items), 'real single-turn items;', len(dialogues), 'dialogues in all;', sum(len(v) for v in dialogues.values()), 'turns')
