"""PREDECLARATION_15 (read-only on her turn journal and on audit14_classes.json): dialogues made from Jasper's REAL conversational threads. A thread is a run of his conversational turns (audit14_pop.json:
speaker Jasper or unattributed, at most 60 words, completed) with gaps of at most 30 minutes. Selection rule, fixed before any run: inside every thread take the maximal runs of consecutive turns whose class
(audit14_classes.json, majority of three annotators) is A, B, C or E (a D or F turn ends a run); cut each run from its start into windows of four turns (a final window of three is kept, a remainder of one or two is dropped);
every window is eligible; the sample is 20 windows drawn with random.Random(20261015) (my first rule, the first 20 windows in time order, gave early-September probes and was dropped before any run), shown in time order. Writes dialogues15.json (R01..R20 -> his messages, verbatim), threads15_meta.json (class string, date, source ids) and tool_results_15.json (round 13's generic stub for every id)."""
import contextlib
import datetime
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
pop = json.load(open(os.path.join(HERE, 'audit14_pop.json'), encoding='utf-8'))
cls = json.load(open(os.path.join(HERE, 'audit14_classes.json'), encoding='utf-8'))['majority']
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('SELECT data FROM turns ORDER BY at')]
times = {}
for r in rows:
    times.setdefault((r['request'], r.get('speaker')), []).append(r['at'])
T = []
for p in pop:
    key = (p['request'], None if p['speaker'] == 'unattributed' else p['speaker'])
    at = next((a for a in times.get(key, []) if datetime.datetime.fromtimestamp(a).strftime('%a %d %b %H:%M') == p['when']), None)
    if at:
        T.append((at, p['id'], cls[p['id']], p['request']))
T.sort()
threads, cur = [], []
for t in T:
    if cur and t[0] - cur[-1][0] > 1800:
        threads.append(cur)
        cur = []
    cur.append(t)
if cur:
    threads.append(cur)
windows = []
for th in threads:
    runs, run = [], []
    for t in th:
        if t[2] in 'ABCE':
            run.append(t)
        else:
            runs.append(run)
            run = []
    runs.append(run)
    for run in runs:
        i = 0
        while i < len(run):
            w = run[i:i + 4]
            if len(w) >= 3:                              # a remainder of one or two turns is dropped
                windows.append(w)
            i += 4
import random
ALL_WINDOWS = len(windows)
windows = sorted(random.Random(20261015).sample(windows, 20), key=lambda w: w[0][0])        # a seeded random sample of 20, in chronological order
dialogues, meta = {}, {}
for n, w in enumerate(windows, 1):
    did = f'R{n:02d}'
    dialogues[did] = [t[3] for t in w]
    meta[did] = {'classes': ''.join(t[2] for t in w), 'when': datetime.datetime.fromtimestamp(w[0][0]).strftime('%d %b %H:%M'), 'source_ids': [t[1] for t in w]}
json.dump(dialogues, open(os.path.join(HERE, 'dialogues15.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(meta, open(os.path.join(HERE, 'threads15_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
generic = json.load(open(os.path.join(HERE, 'tool_results_13.json'), encoding='utf-8'))['D1']
json.dump({d: generic for d in dialogues}, open(os.path.join(HERE, 'tool_results_15.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(ALL_WINDOWS, 'windows available;', len(dialogues), 'dialogues;', sum(len(v) for v in dialogues.values()), 'turns')
for d, v in dialogues.items():
    print(d, meta[d]['when'], meta[d]['classes'], '|', ' / '.join(x[:50].replace('\n', ' ') for x in v))
