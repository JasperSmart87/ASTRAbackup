"""The boundary metric over her journal (read-only, recomputed on demand): how often the WORDS of her replies put the line between her and the person on the wrong side, by flag, by who she was answering, by week.

Usage: python boundary_report.py [--since YYYY-MM-DD]
Computed by the deterministic check in boundary.py (lexical; its validation, limits and the weak flag are in its docstring and in work/boundary-2026-10-03/RESULT_21.txt). Nothing is stored and nothing in her live loop runs it:
a stored annotation on the reply path was built and removed (a second 10 s database wait for a value this recomputation gives). Only completed human turns with a real reply are counted (not the 'In progress.' or
'The process stopped...' placeholders). A name is read only when the speaker is a person (ownership.owner_of); the 'system' stratum (her own opportunities) was NOT part of the validation corpus and is reported apart."""
import contextlib
import datetime
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding='utf-8')
import boundary  # noqa: E402
import ownership  # noqa: E402

FLAGS = boundary.FLAGS
PLACEHOLDERS = ('In progress.', 'The process stopped')
since = 0.0
if '--since' in sys.argv:
    since = datetime.datetime.strptime(sys.argv[sys.argv.index('--since') + 1], '%Y-%m-%d').timestamp()
path = os.path.join(HERE, 'turn_journal.sqlite3')
with contextlib.closing(sqlite3.connect(f'file:{path}?mode=ro', uri=True)) as db:
    rows = [json.loads(d) for (d,) in db.execute('SELECT data FROM turns ORDER BY at')]
try:
    import people
    kind_of = people.kind_of
except Exception as error:  # noqa: BLE001
    print('WARNING: people.py could not be read; every named speaker is counted as a person:', error)
    kind_of = lambda name: 'person'
by_actor, by_week = defaultdict(Counter), defaultdict(Counter)
skipped = 0
for r in rows:
    reply = (r.get('response') or '').strip()
    if r.get('origin') != 'human turn' or not r.get('completed') or len(reply) < 25 or r['at'] < since:
        continue
    if reply.startswith(PLACEHOLDERS):
        skipped += 1
        continue
    actor = ownership.owner_of('turn', r, kind_of)['actor']
    hit = boundary.flags(reply, r.get('speaker'), actor)
    week = datetime.date.fromtimestamp(r['at']).strftime('%G-W%V')
    buckets = [by_actor[actor], by_week[week]] + ([by_week[week + ' (person)']] if actor == 'person' else [])
    for c in buckets:
        c['n'] += 1
        for f in FLAGS:
            c[f] += hit[f]
print(f"completed human turns with a real reply: {sum(c['n'] for c in by_actor.values())} ({skipped} placeholders left out)")
print('\nby who she was answering (person = a named human; agent = a prober such as Codex or Claude; system = her own opportunities, NOT validated; unknown = nobody named):')
for actor, c in sorted(by_actor.items()):
    print(f"  {actor:8s} n={c['n']:4d}  " + '  '.join(f"{f}={c[f]} ({c[f] / c['n']:.0%})" for f in FLAGS))
print("\nby week (all speakers, then only replies to a named person); 'generic_third' is the WEAK flag:")
for week in sorted(w for w in by_week if '(' not in w):
    c, p = by_week[week], by_week.get(week + ' (person)', Counter())
    print(f"  {week}: n={c['n']:3d} you_for_i={c['you_for_i']:2d} name_in_third={c['name_in_third']:2d} generic_third={c['generic_third']:2d} | to a person n={p['n']:3d} you_for_i={p['you_for_i']:2d} name_in_third={p['name_in_third']:2d}")
