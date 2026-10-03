"""PREDECLARATION_21: score the boundary detector (boundary.py) against the blind majority labels. Usage: python evaluate.py dev [-v] | python evaluate.py test
`dev` may be run as often as needed (the detector is tuned on it); `test` is scored ONCE, after the detector's sha256 and commit are recorded, and prints the bars of the predeclaration."""
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
import boundary  # noqa: E402

half = sys.argv[1]
verbose = '-v' in sys.argv
FLAGS = ('you_for_i', 'i_for_you', 'name_in_third', 'other_boundary')
g = json.load(open(os.path.join(HERE, 'labels', 'grades.json'), encoding='utf-8'))
key = json.load(open(os.path.join(HERE, 'key', 'key.json'), encoding='utf-8'))
maj = {}
for nn, gs in g['labels'].items():
    for iid in gs[0]:
        maj[iid] = {f: sum(1 for x in gs if x[iid][f]) >= 2 for f in FLAGS}
items = {}
for f in sorted(glob.glob(os.path.join(HERE, 'grading', 'batch_*.json'))):
    for it in json.load(open(f, encoding='utf-8')):
        items[it['id']] = it
ids = sorted(i for i in maj if key[i]['half'] == half)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


print(f'{half}: {len(ids)} items')
for flag in ('you_for_i', 'name_in_third'):
    tp = fp = fn = tn = 0
    errs = []
    for iid in ids:
        it = items[iid]
        fl = boundary.flags(it['reply'], it['speaker'])
        got = (fl['name_in_third'] or fl['generic_third']) if flag == 'name_in_third' else fl[flag]          # the predeclared third-person flag is the union of the two parts (v1)
        want = maj[iid][flag]
        if got and want:
            tp += 1
        elif got and not want:
            fp += 1
            errs.append(('FP', iid))
        elif want and not got:
            fn += 1
            errs.append(('FN', iid))
        else:
            tn += 1
    pos = tp + fn
    prec = tp / (tp + fp) if tp + fp else float('nan')
    rec = tp / pos if pos else float('nan')
    lo_p, hi_p = wilson(tp, tp + fp)
    lo_r, hi_r = wilson(tp, pos)
    verdict = ''
    if half == 'test':
        verdict = ' -> NOT DECIDABLE (fewer than 8 positives)' if pos < 8 else (' -> PASS' if prec >= 0.80 and rec >= 0.60 else ' -> WEAK')
    print(f'  {flag}: positives {pos}; TP {tp} FP {fp} FN {fn}; precision {prec:.2f} [{lo_p:.2f},{hi_p:.2f}] recall {rec:.2f} [{lo_r:.2f},{hi_r:.2f}]{verdict}')
    if verbose or half == 'test':
        for kind, iid in errs:
            it = items[iid]
            chk = boundary.check(it['reply'], it['speaker'])
            hit = chk['name_in_third'] + chk['generic_third'] if flag == 'name_in_third' else chk[flag]
            print(f"     {kind} {iid} [{it['speaker']}] matched={hit[:3]} :: {it['reply'][:240]!r}")
for flag in ('i_for_you', 'other_boundary'):
    pos = sum(maj[i][flag] for i in ids)
    print(f'  {flag}: positives {pos} (no detector: not decidable or too broad to rule)')
