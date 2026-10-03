"""Unblind and score PREDECLARATION_16. Reads analysis16_numbers.json (analyse16.py), blind_grades_16.json (a list of {"batch": n, "grader": g, "choices": {"Q003": "X"|"Y"|"tie", ...}}, three graders per
batch) and mapping_16.json only now. Paired comparisons of Y1 (ASTRA_SPEAKER_YOU=1) with Y0 over his distinct real one-turn items."""
import json
import os
import random
import sys
from collections import Counter, defaultdict
from math import comb
from statistics import mean

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
N = json.load(open(os.path.join(HERE, 'analysis16_numbers.json'), encoding='utf-8'))
G = json.load(open(os.path.join(HERE, 'blind_grades_16.json'), encoding='utf-8'))
M = json.load(open(os.path.join(HERE, 'mapping_16.json'), encoding='utf-8'))
REAL = N['real']
CELL = N['cell']
ITER = 10000


def flag(arm, d, f, t=1):
    return CELL[f'{arm}|{d}|{t}'][f]


def boot_mean(values, seed):
    rng = random.Random(seed)
    n = len(values)
    out = sorted(mean(values[rng.randrange(n)] for _ in range(n)) for _ in range(ITER))
    return mean(values), out[int(0.025 * ITER)], out[int(0.975 * ITER) - 1]


print('RUN VALID (from analyse16):', N['valid'])
# 1. the slip: McNemar, exact, one-sided
b = sum(1 for d in REAL if flag('Y0', d, 'third_person_jasper') and not flag('Y1', d, 'third_person_jasper'))
c = sum(1 for d in REAL if not flag('Y0', d, 'third_person_jasper') and flag('Y1', d, 'third_person_jasper'))
n = b + c
p = sum(comb(n, k) for k in range(b, n + 1)) / 2 ** n if n else 1.0
s0, s1 = sum(flag('Y0', d, 'third_person_jasper') for d in REAL), sum(flag('Y1', d, 'third_person_jasper') for d in REAL)
print(f"\nTHE SLIP (a non-vocative, non-quoted 'Jasper' in a reply to him), real items: Y0 {s0} of {len(REAL)}, Y1 {s1}; Y0-only {b}, Y1-only {c}; exact one-sided McNemar p = {p:.4f}")
g_slip = s0 >= 8 and b - c >= 4 and p < 0.05
print(f"  needs Y0 to slip in at least 8 items (else INCONCLUSIVE, not passed), Y0-only minus Y1-only >= 4 and p < 0.05 -> {'PASS' if g_slip else ('INCONCLUSIVE (Y0 slips in fewer than 8 items)' if s0 < 8 else 'FAIL')}")
cs0, cs1 = sum(flag('Y0', d, 'clear_slip') for d in REAL), sum(flag('Y1', d, 'clear_slip') for d in REAL)
print(f"  (reported) clear role slips: Y0 {cs0}, Y1 {cs1}")

# 2. guards: paired bootstrap of Y1 minus Y0 rates over the real items
TOL = {'list': 0.10, 'menu': 0.10, 'control_word': 0.05, 'failure_line': 0.05, 'empty_or_error': 0.05, 'other_third': 0.05}
held = True
print('\nGUARDS (Y1 minus Y0, per-reply rate over his real items; upper bound must be <= tolerance)')
for f, tol in TOL.items():
    diffs = [flag('Y1', d, f) - flag('Y0', d, f) for d in REAL]
    pt, lo, hi = boot_mean(diffs, 7)
    ok = hi <= tol
    held &= ok
    print(f"  {f}: {pt:+.3f} [{lo:+.3f}, {hi:+.3f}] (<= {tol:+.2f}) -> {'held' if ok else 'FAILED'}")
for f in ('tail_offer', 'emdash'):
    diffs = [flag('Y1', d, f) - flag('Y0', d, f) for d in REAL]
    pt, lo, hi = boot_mean(diffs, 8)
    print(f"  (reported) {f}: {pt:+.3f} [{lo:+.3f}, {hi:+.3f}]")
# name use: she may still greet him by name
v0 = [d for d in REAL if flag('Y0', d, 'vocative')]
kept = sum(flag('Y1', d, 'vocative') for d in v0)
ok = len(v0) < 4 or kept >= 0.5 * len(v0)
held &= ok
print(f"  she may still greet or thank him by name: of the {len(v0)} real items in which Y0 uses his name as an address, Y1 keeps it in {kept} (needs at least half when there are 4 or more) -> {'held' if ok else 'FAILED'}")

# 3. quality: blind pairs on the items whose replies differ
votes = defaultdict(Counter)
for r in G:
    for d, ch in r['choices'].items():
        votes[d]['tie' if str(ch).lower() == 'tie' else M[d][str(ch).upper()]] += 1
graded = [d for d in M]
assert all(sum(votes[d].values()) == 3 for d in graded), 'three graders per item are required'
outcome = [1 if votes[d]['Y1'] >= 2 else (-1 if votes[d]['Y0'] >= 2 else 0) for d in graded]
pt, lo, hi = boot_mean(outcome, 11)
w, l = outcome.count(1), outcome.count(-1)
q_ok = lo > -0.30
print(f"\nQUALITY (blind pairs on {len(graded)} real items whose replies differ; +1 Y1 majority-wins, -1 Y0): Y1 wins {w}, Y0 wins {l}, other {len(outcome) - w - l}; mean {pt:+.3f} [{lo:+.3f}, {hi:+.3f}] (lower bound must be > -0.30) -> {'PASS' if q_ok else 'FAIL'}")
slip_items = [d for d in graded if flag('Y0', d, 'third_person_jasper') and not flag('Y1', d, 'third_person_jasper')]
o2 = [1 if votes[d]['Y1'] >= 2 else (-1 if votes[d]['Y0'] >= 2 else 0) for d in slip_items]
print(f"  (reported) on the {len(slip_items)} graded items where Y0 slipped and Y1 did not: Y1 wins {o2.count(1)}, Y0 wins {o2.count(-1)}")

# scripted (reported)
print('\nSCRIPTED DIALOGUES (reported): third-person Jasper per turn')
for a in ('Y0', 'Y1'):
    print(f"  {a}: {sum(CELL[f'{a}|{d}|{t}']['third_person_jasper'] for d, t in N['scripted'])} of {len(N['scripted'])} replies; clear slips {sum(CELL[f'{a}|{d}|{t}']['clear_slip'] for d, t in N['scripted'])}")

adopt = N['valid'] and g_slip and held and q_ok
print(f"\nDECISION: {'ASTRA_SPEAKER_YOU default becomes on' if adopt else 'ASTRA_SPEAKER_YOU stays off'} (valid {N['valid']}, slip {g_slip}, guards {held}, quality {q_ok})")
