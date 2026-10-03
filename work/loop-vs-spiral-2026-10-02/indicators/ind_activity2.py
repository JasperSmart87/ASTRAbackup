"""R1 (revised): density of FRESH shingles in what each revision added.
 For revision r with notebook N_r and previous N_{r-1}:
   kind   = append  if N_r startswith N_{r-1} and is longer; rewrite if different otherwise; same if equal
   added  = text appended (append) or N_r itself (rewrite)
   fresh  = 4-word shingles of `added` that occur in NO earlier revision's notebook
   self_repeat = 1 - fresh/|shingles(added)|   (share of what she wrote that the notebook already said, at some earlier revision)
 Reported per period and per day for the Pattern Playground series.
"""
from common import *
from ind_activity import load_events

def run():
    by, acts = load_events()
    out = []
    for a, evs in by.items():
        evs = sorted(evs, key=lambda e: e['revision'])
        earlier = set()
        prev = ''
        for e in evs:
            s = e['snapshot']
            nb = s.get('notebook', '') or ''
            if nb == prev:
                kind, added = 'same', ''
            elif nb.startswith(prev) and prev:
                kind, added = 'append', nb[len(prev):]
            else:
                kind, added = 'rewrite', nb
            sh = shingles(added, 4)
            fresh = sh - earlier
            out.append(dict(act=a, title=s['title'], rev=e['revision'], at=e['at'], kind=kind, added_chars=len(added),
                            n_sh=len(sh), n_fresh=len(fresh)))
            earlier |= shingles(nb, 4)
            prev = nb
    return out

if __name__ == '__main__':
    rows = run()
    for pname, a, b in PERIODS:
        rs = [r for r in rows if a <= day(r['at']) <= b and r['kind'] != 'same' and r['n_sh'] > 0]
        kinds = collections.Counter(r['kind'] for r in rows if a <= day(r['at']) <= b)
        if not rs:
            print(pname, 'n=0', dict(kinds))
            continue
        tot_sh = sum(r['n_sh'] for r in rs); tot_f = sum(r['n_fresh'] for r in rs)
        per = [r['n_fresh'] / r['n_sh'] for r in rs]
        print(f'{pname}: revisions with added text n={len(rs)} kinds={dict(kinds)}  pooled fresh share={tot_f/tot_sh:.3f}  '
              f'mean per-revision fresh share={sum(per)/len(per):.3f}  revisions with fresh share<0.2: {sum(1 for p in per if p < 0.2)}/{len(per)}')
    print()
    pp = [r for r in rows if r['act'].startswith('74e9ff7b') and r['kind'] != 'same' and r['n_sh'] > 0]
    byday = collections.defaultdict(list)
    for r in pp:
        byday[day(r['at'])].append(r)
    for d, rs in sorted(byday.items()):
        tot_sh = sum(r['n_sh'] for r in rs); tot_f = sum(r['n_fresh'] for r in rs)
        kinds = collections.Counter(r['kind'] for r in rs)
        print(d, 'revs', len(rs), dict(kinds), 'pooled fresh share', round(tot_f / tot_sh, 3), 'fresh per rev', round(tot_f / len(rs), 1))
    print()
    # the per-revision fresh share for the 3 other multi-revision activities
    for a in sorted(set(r['act'] for r in rows)):
        rs = [r for r in rows if r['act'] == a and r['kind'] != 'same' and r['n_sh'] > 0]
        if len(rs) < 2:
            continue
        tot_sh = sum(r['n_sh'] for r in rs); tot_f = sum(r['n_fresh'] for r in rs)
        print(a[:8], rs[0]['title'][:30].ljust(30), 'n', len(rs), 'pooled fresh share', round(tot_f / tot_sh, 3))
