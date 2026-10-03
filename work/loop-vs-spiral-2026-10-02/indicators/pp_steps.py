from common import *
from ind_activity import load_events
by, acts = load_events()
evs = sorted(by['74e9ff7b-ae56-4650-b512-08ff3a28b3de'], key=lambda e: e['revision'])
print('rev | at | action | ns[:70] | nb_chars | has 1.61818')
prev_ns = None
runs = []
for e in evs:
    s = e['snapshot']
    ns = s.get('next_step', '')
    nb = s.get('notebook', '')
    key = ns[:40]
    if runs and runs[-1][0] == key:
        runs[-1][2] = e['revision']; runs[-1][4] = len(nb)
    else:
        runs.append([key, e['revision'], e['revision'], datetime.datetime.fromtimestamp(e['at']).strftime('%m-%d %H:%M'), len(nb), '1.61818' in nb])
for r in runs:
    print(f'revs {r[1]:3d}-{r[2]:3d} ({r[2]-r[1]+1:2d} rev) {r[3]}  nb_chars_at_end={r[4]:6d} has_F11/F10_result={r[5]} | {r[0]}')
# number of revisions where the notebook changed but next_step unchanged
chg = same = 0
prev = None
for e in evs:
    s = e['snapshot']
    if prev is not None:
        if (s.get('notebook') != prev.get('notebook')):
            if s.get('next_step') == prev.get('next_step'):
                same += 1
            else:
                chg += 1
    prev = s
print('revisions where notebook changed: next_step unchanged =', same, ' next_step changed =', chg)
# how many times did the exact next_step string recur after having been replaced by something else?
seq = [e['snapshot'].get('next_step', '') for e in evs]
back = 0
seen = []
for i, s in enumerate(seq):
    if s in seen[:-1] and s != seq[i - 1]:
        back += 1
    seen.append(s)
print('revisions returning to an earlier-seen next_step after a different one:', back, 'of', len(seq))
