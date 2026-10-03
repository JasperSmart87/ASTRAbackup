"""PREDECLARATION_6: the fresh prompts. Every distinct short message Jasper actually sent her (her turn journal, origin 'human turn', speaker Jasper, 3 to 25 words, duplicates by
normalised text dropped), in time order, read-only; no sampling and no filtering by content. Writes real_messages_6.json {"M01": ["text"], ...} (one single-turn dialogue each)."""
import contextlib
import json
import os
import re
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'turn_journal.sqlite3')
with contextlib.closing(sqlite3.connect(f'file:{DB}?mode=ro', uri=True)) as db:
    rows = sorted((json.loads(r[0]) for r in db.execute('SELECT data FROM turns')), key=lambda d: d.get('at', 0))
seen, out = set(), {}
for r in rows:
    if r.get('origin') != 'human turn' or r.get('speaker') != 'Jasper':
        continue
    q = (r.get('request') or '').strip()
    if not 3 <= len(q.split()) <= 25:
        continue
    key = re.sub(r'\W+', ' ', q.lower()).strip()
    if key in seen:
        continue
    seen.add(key)
    out[f'M{len(out) + 1:02d}'] = [q]
json.dump(out, open(os.path.join(HERE, 'real_messages_6.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(out), 'messages written to real_messages_6.json')
