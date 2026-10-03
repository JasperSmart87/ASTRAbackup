import contextlib
import json
import os
import re
import sqlite3
import sys
import time

os.environ['ASTRA_LOG_FILE'] = '0'
sys.path.insert(0, 'C:/Astra/ASTRA-main')
sys.stdout.reconfigure(encoding='utf-8')
import life_record as lr

with contextlib.closing(sqlite3.connect('file:C:/Astra/ASTRA-main/turn_journal.sqlite3?mode=ro', uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('select data from turns order by at')]
hum = [r for r in rows if r.get('origin') == 'human turn' and r.get('completed') and (r.get('response') or '').strip()]
hum = [r for r in hum if r['at'] > time.time() - 12 * 86400]
print(len(hum), 'real replies in the last 12 days')


def strict(item, text):
    words, extras = lr._referent_words(item)
    words = [w for w in words if w]
    if not words:
        return False
    low = text.lower()
    if item.get('tag') == 'game':
        return words[0] in low and any(e in low for e in extras)
    return all(w in low for w in words)


stats = {'lenient': 0, 'strict': 0, 'both': 0, 'items': 0}
shown = []
for r in hum:
    items = [i for i in lr._all_items(r['at'], lr._ROOT, ('heat',)) if i.get('tag') in lr._TELLABLE]
    for it in items:
        if it['ts'] >= r['at']:
            continue
        stats['items'] += 1
        a = lr._mentioned_since(it, [r['response']])
        b = strict(it, r['response'])
        stats['lenient'] += a
        stats['strict'] += b
        stats['both'] += a and b
        if a != b and len(shown) < 12:
            shown.append((it['tag'], lr._referent_words(it)[0], a, b, r['response'][:200].replace('\n', ' ')))
print(stats)
for s in shown:
    print(s)
