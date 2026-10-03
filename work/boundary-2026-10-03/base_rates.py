"""PREDECLARATION_21 REPORTED item: the grader-based base rates of each flag in her real replies, by speaker and by period (before / from 2026-09-24, after the gap in her journal). Majority of three graders."""
import contextlib, datetime, json, os, sqlite3, sys
from collections import Counter, defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.stdout.reconfigure(encoding='utf-8')
FL = ('you_for_i', 'i_for_you', 'name_in_third', 'other_boundary')
g = json.load(open(os.path.join(HERE, 'labels', 'grades.json'), encoding='utf-8')); key = json.load(open(os.path.join(HERE, 'key', 'key.json'), encoding='utf-8'))
maj = {iid: {f: sum(1 for x in gs if x[iid][f]) >= 2 for f in FL} for nn, gs in g['labels'].items() for iid in gs[0]}
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    at = {json.loads(d)['id'][:8]: json.loads(d)['at'] for (d,) in db.execute("select data from turns where json_extract(data,'$.origin')='human turn'")}
cut = datetime.datetime(2026, 9, 24).timestamp()
rows = defaultdict(Counter)
for iid, k in key.items():
    if k['source'] == 'harness':
        grp = 'harness (round 18/19 control)'
    else:
        grp = f"{k['speaker']} {'from 09-24' if at.get(k['ref'], 0) >= cut else 'before 09-24'}"
    rows[grp]['n'] += 1
    for f in FL:
        rows[grp][f] += maj[iid][f]
for grp, c in sorted(rows.items()):
    print(f"  {grp:34s} n={c['n']:3d}  " + '  '.join(f"{f}={c[f]}" for f in FL))
