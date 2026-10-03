"""Unblind and score PREDECLARATION_13. Reads analysis13_numbers.json (written by analyse13.py), blind_grades_13a.json / 13b.json / 13c.json (three graders per dialogue, GRADER_PROMPT_13.txt) and
mapping_13a/b/c.json only now. Part A: D against Z (acceptance 1-6 of PREDECLARATION_10 with the stated changes); Part B: Dp against D (the protocol's default); 13c: Dp against Z, exploratory."""
import json
import os
import sys
from statistics import mean

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
N = json.load(open(os.path.join(HERE, 'analysis13_numbers.json'), encoding='utf-8'))
DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
DIALS = [f'D{i}' for i in range(1, 11)]


def load_pair(suffix, cand, ref):
    g = json.load(open(os.path.join(HERE, f'blind_grades_{suffix}.json'), encoding='utf-8'))
    m = json.load(open(os.path.join(HERE, f'mapping_{suffix}.json'), encoding='utf-8'))
    per, scores = {}, {cand: {k: [] for k in DIMS}, ref: {k: [] for k in DIMS}}
    for d in DIALS:
        assert len(g[d]) == 3, f'{suffix} {d}: three graders required'
        v = {cand: 0, ref: 0, 'tie': 0}
        for r in g[d]:
            c = str(r['choice']).strip()
            v['tie' if c.lower() == 'tie' else m[d][c.upper()]] += 1
            for lab in ('X', 'Y'):
                for i, k in enumerate(DIMS):
                    scores[m[d][lab]][k].append(r[lab][i] if isinstance(r[lab], list) else r[lab][k])
        per[d] = v
    return per, scores


def summary(per, scores, cand, ref, excluded=()):
    use = [d for d in DIALS if d not in excluded]
    ok = lambda v: v[cand] >= 2 or (v[cand] + v['tie'] >= 2 and v[ref] < 2)
    wins = sum(per[d][cand] >= 2 for d in use)
    losses = sum(per[d][ref] >= 2 for d in use)
    chosen = sum(ok(per[d]) for d in use)
    unanimous_ref = [d for d in use if per[d][ref] == 3]
    mc = {k: round(mean(v), 2) for k, v in scores[cand].items()}
    mr = {k: round(mean(v), 2) for k, v in scores[ref].items()}
    return use, wins, losses, chosen, unanimous_ref, mc, mr, ok


print('RUN VALID (from analyse13):', N['valid'])
print('gated deterministic checks:', N['gated'], '\n  failing:', json.dumps(N['gated_fail']))
print('tool use:', N['tool'], '\nleaks:', N['leak'], '\nidentical transcripts:', N['identical'], '\n')

# ---- Part A ---------------------------------------------------------------------------------------------------------------------------------------------
perA, scA = load_pair('13a', 'D', 'Z')
use, wins, losses, chosen, uZ, mc, mz, ok = summary(perA, scA, 'D', 'Z')
for d in DIALS:
    print(f"  13a {d}: {perA[d]}  -> {'D' if perA[d]['D'] >= 2 else ('Z' if perA[d]['Z'] >= 2 else 'split')}")
g = N['gated']
c1 = g['D'][0] >= g['Z'][0] and g['D'][0] >= 0.8 * g['D'][1]
c2 = chosen >= 7 and not uZ
focus = {d: ok(perA[d]) for d in ('D4', 'D7', 'D8')}
c3 = sum(focus.values()) >= 2
c4 = all(mc[k] >= 3.5 and mc[k] >= mz[k] - 0.10 for k in ('FOLLOWS', 'COHERENT')) and mc['NATURAL'] >= mz['NATURAL']
L = N['leak']
c5 = all(L['D'][k] <= L['Z'][k] + 1 for k in L['D'])
c6 = N['valid']
print(f"\nPART A (D against Z)\n  1 deterministic: D {g['D'][0]}/{g['D'][1]}, Z {g['Z'][0]}/{g['Z'][1]} (needs >= Z and >= 80%) -> {c1}")
print(f"  2 blind: D chosen or tied in {chosen} of 10 (needs >= 7); dialogues all three gave to Z: {uZ or 'none'} (needs none) -> {c2}")
print(f"  3 D4/D7/D8 chosen or tied: {focus} (needs >= 2 of 3) -> {c3}")
print(f"  4 means: D {mc}, Z {mz} (FOLLOWS and COHERENT >= 3.5 and >= Z - 0.10; NATURAL >= Z) -> {c4}")
print(f"  5 leaks (each of control words, failure lines, empty/error: D <= Z + 1): D {L['D']} Z {L['Z']} -> {c5}")
print(f"  6 run valid and live files unchanged -> {c6}")
print('  PART A VERDICT:', 'ACCEPTED' if all((c1, c2, c3, c4, c5, c6)) else 'NOT ACCEPTED (changes no default by itself)')

# ---- Part B ---------------------------------------------------------------------------------------------------------------------------------------------
perB, scB = load_pair('13b', 'Dp', 'D')
excl = N['identical']['D|Dp']
use, wins, losses, chosen, uD, mp, md, ok = summary(perB, scB, 'Dp', 'D', excluded=excl)
for d in DIALS:
    print(f"  13b {d}: {perB[d]}{'  (identical transcripts, left out)' if d in excl else ''}")
a_ = wins >= losses + 3
b_ = len(use) > 0 and chosen >= 0.8 * len(use)
c_ = not uD
d_ = all(L['Dp'][k] <= L['D'][k] + 1 for k in L['Dp'])
e_ = N['gated']['Dp'][0] >= N['gated']['D'][0]
f_ = N['tool']['Dp']['replies_with_a_call'] >= N['tool']['D']['replies_with_a_call'] - 1
print(f"\nPART B (Dp against D, {len(use)} informative dialogues)\n  (a) Dp wins {wins}, D wins {losses} (needs wins >= D's + 3) -> {a_}")
print(f"  (b) Dp chosen or tied in {chosen} of {len(use)} (needs >= 80%) -> {b_}")
print(f"  (c) dialogues all three gave to D: {uD or 'none'} (needs none) -> {c_}")
print(f"  (d) leaks Dp {L['Dp']} vs D {L['D']} (each <= D + 1) -> {d_}")
print(f"  (e) gated deterministic Dp {N['gated']['Dp'][0]} vs D {N['gated']['D'][0]} (needs >=) -> {e_}")
print(f"  (f) replies with a tool call Dp {N['tool']['Dp']['replies_with_a_call']} vs D {N['tool']['D']['replies_with_a_call']} (needs >= D - 1) -> {f_}")
print(f"  means: Dp {mp}, D {md}")
print('  PART B VERDICT:', 'ASTRA_TOOLPATH_PROTOCOL default becomes on' if (all((a_, b_, c_, d_, e_, f_)) and N['valid']) else 'the default stays off')

# ---- exploratory ----------------------------------------------------------------------------------------------------------------------------------------
perC, scC = load_pair('13c', 'Dp', 'Z')
use, wins, losses, chosen, uZ, mp, mz, ok = summary(perC, scC, 'Dp', 'Z', excluded=N['identical']['Z|Dp'])
print(f"\nEXPLORATORY 13c (Dp against Z, round 10's comparison made live-like; no decision rests on it): Dp wins {wins}, Z wins {losses}, chosen or tied {chosen} of {len(use)}, all three to Z: {uZ or 'none'}; means Dp {mp}, Z {mz}")
