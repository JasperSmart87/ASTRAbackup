"""Indicators over activities.sqlite3 (read-only):
 C1 closure rate        = activities with state 'completed' / activities started in the period
 C2 revisions per close = revisions / closures (inf if none)
 R1 new-content share   = per revision, share of its notebook's 4-shingles never seen in ANY earlier revision of that activity
 R2 next_step restated  = per revision, Jaccard(word set of next_step_r, next_step_{r-1}) >= 0.7 and not identical-empty
 R3 stagnation window   = revisions (and days) since the activity last added >= 20 new shingles
"""
from common import *

def load_events():
    c = ro(MAIN + 'activities.sqlite3')
    by = collections.defaultdict(list)
    for id_, act, rev, data in c.execute('select id,activity,revision,data from events order by activity, revision'):
        d = json.loads(data)
        by[act].append(d)
    acts = {}
    for id_, data in c.execute('select id,data from activities'):
        acts[id_] = json.loads(data)
    return by, acts

def wordset(s):
    return set(words(s))

def run():
    by, acts = load_events()
    rows = []   # one row per revision
    for a, evs in by.items():
        seen = set()
        prev_ns = None
        prev_nb = ''
        for e in sorted(evs, key=lambda e: e['revision']):
            s = e['snapshot']
            sh = shingles(s.get('notebook', ''), 4)
            new = sh - seen
            share = (len(new) / len(sh)) if sh else None
            ns = s.get('next_step', '') or ''
            ns_restated = None
            if prev_ns is not None and ns and prev_ns:
                j = jaccard(wordset(ns), wordset(prev_ns))
                ns_restated = j is not None and j >= 0.7
            rows.append(dict(act=a, title=s['title'], rev=e['revision'], at=e['at'], action=e['action'], actor=e['actor'],
                             n_sh=len(sh), n_new=len(new), share=share, ns_restated=ns_restated,
                             nb_chars=len(s.get('notebook', '') or ''), state=s['state'], outcome=bool(s.get('outcome'))))
            seen |= sh
            prev_ns = ns
    return by, acts, rows

if __name__ == '__main__':
    by, acts, rows = run()
    print('== C: closure by cohort (activities created in period)')
    for pname, a, b in PERIODS:
        cohort = [x for x in acts.values() if a <= day(x['created_at']) <= b]
        done = [x for x in cohort if x['state'] == 'completed' or x.get('outcome')]
        revs = sum(x['revision'] for x in cohort)
        print(f'{pname}: started={len(cohort)} closed={len(done)} revisions={revs} revs_per_close={"inf" if not done else revs/len(done)}')
    print('all: started', len(acts), 'closed', sum(1 for x in acts.values() if x['state'] == 'completed' or x.get('outcome')),
          'states', collections.Counter(x['state'] for x in acts.values()))
    now = max(x['updated_at'] for x in acts.values())
    for x in sorted(acts.values(), key=lambda x: x['created_at']):
        print('  ', x['id'][:8], x['title'][:34].ljust(34), x['state'].ljust(7), 'revs', str(x['revision']).rjust(3),
              'created', day(x['created_at']), 'last', day(x['updated_at']), 'outcome=%r' % x.get('outcome'))
    print()
    print('== R1/R2 per revision, by activity and period')
    for pname, a, b in PERIODS:
        rs = [r for r in rows if a <= day(r['at']) <= b and r['rev'] >= 2 and r['n_sh'] > 0]
        if not rs:
            print(pname, 'n=0')
            continue
        shares = [r['share'] for r in rs]
        zero = sum(1 for r in rs if r['n_new'] < 5)
        nsr = [r['ns_restated'] for r in rs if r['ns_restated'] is not None]
        print(f'{pname}: revisions n={len(rs)} mean new-content share={sum(shares)/len(shares):.3f} '
              f'revisions adding <5 new shingles={zero}/{len(rs)} ({zero/len(rs):.2f}) '
              f'next_step restated (J>=.7 to previous revision)={sum(nsr)}/{len(nsr)}')
    print()
    print('== Pattern Playground series (every 10th revision)')
    pp = [r for r in rows if r['act'].startswith('74e9ff7b')]
    cum = 0
    for r in pp:
        cum += r['n_new']
        if r['rev'] % 10 == 0 or r['rev'] in (1, 2, 108):
            print(f"rev {r['rev']:3d} {datetime.datetime.fromtimestamp(r['at']).strftime('%m-%d %H:%M')} notebook_chars={r['nb_chars']:6d} shingles={r['n_sh']:5d} new={r['n_new']:4d} cum_unique_new={cum:5d} state={r['state']}")
    last_big = 0
    streak = 0; maxstreak = 0
    for r in pp:
        if r['n_new'] >= 20:
            streak = 0
        else:
            streak += 1
            maxstreak = max(maxstreak, streak)
    print('longest run of consecutive revisions adding <20 new shingles:', maxstreak, 'of', len(pp))
    # by day
    byday = collections.defaultdict(list)
    for r in pp:
        byday[day(r['at'])].append(r)
    for d, rs in sorted(byday.items()):
        print(d, 'revs', len(rs), 'new shingles', sum(r['n_new'] for r in rs), 'mean share', round(sum(r['share'] or 0 for r in rs) / len(rs), 3))
    # distinct next steps
    ns = [by['74e9ff7b-ae56-4650-b512-08ff3a28b3de'][i]['snapshot']['next_step'] for i in range(len(by['74e9ff7b-ae56-4650-b512-08ff3a28b3de']))]
    print('Pattern Playground distinct next_step', len(set(ns)), 'of', len(ns))
    cnt = collections.Counter(ns)
    for k, v in cnt.most_common(4):
        print('   x%d: %s' % (v, k[:150]))
