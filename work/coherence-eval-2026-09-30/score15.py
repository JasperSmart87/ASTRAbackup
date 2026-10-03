"""Unblind and score PREDECLARATION_15. Reads analysis15_numbers.json (analyse15.py), blind_grades_15a.json and blind_grades_15b.json ({"r<k>_R<nn>": [three gradings]}, graded pairs only; identical pairs
score 0), mapping_15a.json and mapping_15b.json, threads15_meta.json only now. Two-level bootstrap (dialogues, then repeats within a dialogue; 10000 iterations, seed 20261102): 15a = D against Z,
15b = Dp against D, over R01-R20 x 3 repeats; H2 = the Dp-minus-D outcome in 'personal' dialogues against 'recall' dialogues."""
import json
import os
import random
import sys
from statistics import mean

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
N = json.load(open(os.path.join(HERE, 'analysis15_numbers.json'), encoding='utf-8'))
META = json.load(open(os.path.join(HERE, 'threads15_meta.json'), encoding='utf-8'))
DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
ALLD = list(META)
REPS = [0, 1, 2]
ITER = 10000
GROUP = {d: ('personal' if sum(c in 'ABC' for c in META[d]['classes']) > META[d]['classes'].count('E') else 'recall') for d in ALLD}


def resample(cells, rng):
    ds = list(cells)
    pick = []
    for _d in range(len(ds)):
        d = ds[rng.randrange(len(ds))]
        reps = list(cells[d])
        pick += [cells[d][reps[rng.randrange(len(reps))]] for _r in reps]
    return pick


def boot(cells, stat, seed=20261102):
    rng = random.Random(seed)
    point = stat([v for d in cells for v in cells[d].values()])
    out = sorted(stat(resample(cells, rng)) for _ in range(ITER))
    return point, out[int(0.025 * ITER)], out[int(0.975 * ITER) - 1]


def boot_diff(cells_a, cells_b, seed=20261103):
    """Difference of the mean cell value in group a minus group b, resampling dialogues within each group."""
    rng = random.Random(seed)
    point = mean(v for d in cells_a for v in cells_a[d].values()) - mean(v for d in cells_b for v in cells_b[d].values())
    out = sorted(mean(resample(cells_a, rng)) - mean(resample(cells_b, rng)) for _ in range(ITER))
    return point, out[int(0.025 * ITER)], out[int(0.975 * ITER) - 1]


def ratio(cs, i, j):
    den = sum(c[j] for c in cs)
    return sum(c[i] for c in cs) / den if den else 0.0


def pairs(suffix, cand, ref):
    g = json.load(open(os.path.join(HERE, f'blind_grades_{suffix}.json'), encoding='utf-8'))
    m = json.load(open(os.path.join(HERE, f'mapping_{suffix}.json'), encoding='utf-8'))
    identical = set(N['identical_pairs'][suffix])
    outcome, dims = {d: {} for d in ALLD}, {k: {d: {} for d in ALLD} for k in DIMS}
    table = {d: {cand: 0, ref: 0, 'other': 0, 'identical': 0} for d in ALLD}
    for d in ALLD:
        for k in REPS:
            key = f'r{k}_{d}'
            if key in identical:
                outcome[d][k] = 0
                for x in DIMS:
                    dims[x][d][k] = 0.0
                table[d]['identical'] += 1
                continue
            assert len(g[key]) == 3, f'{suffix} {key}: three graders required'
            assert all(r.get('dialogue') == key for r in g[key]), f'{suffix} {key}: a grader answered for another file'
            v = {cand: 0, ref: 0, 'tie': 0}
            sc = {cand: {x: [] for x in DIMS}, ref: {x: [] for x in DIMS}}
            for r in g[key]:
                c = str(r['choice']).strip()
                v['tie' if c.lower() == 'tie' else m[key][c.upper()]] += 1
                for lab in ('X', 'Y'):
                    for i, x in enumerate(DIMS):
                        sc[m[key][lab]][x].append(r[lab][i] if isinstance(r[lab], list) else r[lab][x])
            o = 1 if v[cand] >= 2 else (-1 if v[ref] >= 2 else 0)
            outcome[d][k] = o
            table[d][cand if o == 1 else (ref if o == -1 else 'other')] += 1
            for x in DIMS:
                dims[x][d][k] = mean(sc[cand][x]) - mean(sc[ref][x])
    return outcome, dims, table


def diff_rate(cand, ref, flag):
    cells = {d: {k: (N['per'][f'{cand}|{k}|{d}'].get(flag, 0), N['per'][f'{cand}|{k}|{d}']['n'], N['per'][f'{ref}|{k}|{d}'].get(flag, 0), N['per'][f'{ref}|{k}|{d}']['n']) for k in REPS} for d in ALLD}
    return boot(cells, lambda cs: ratio(cs, 0, 1) - ratio(cs, 2, 3))


def counts(config, flag):
    return sum(N['per'][f'{config}|{k}|{d}'].get(flag, 0) for k in REPS for d in ALLD)


TOL = {'list': 0.10, 'menu': 0.10, 'control_word': 0.05, 'failure_line': 0.05, 'empty_or_error': 0.05}


def part(suffix, cand, ref, label):
    outcome, dims, table = pairs(suffix, cand, ref)
    pt, lo, hi = boot(outcome, lambda cs: mean(cs))
    verdict = 'BETTER' if lo > 0 else ('WORSE' if hi < 0 else 'NO DEMONSTRATED DIFFERENCE')
    print(f"\n{label}: {cand} against {ref} over {len(ALLD)} real threads x 3 repeats (blind, 3 graders per pair; identical transcripts score 0)")
    print(f"  mean outcome (+1 {cand} majority-wins, -1 {ref}, 0 otherwise) {pt:+.3f}, 95% CI [{lo:+.3f}, {hi:+.3f}] -> {verdict}")
    print(f'  per dialogue (classes; group; {cand} wins / {ref} wins / other / identical over three repeats):')
    for d in ALLD:
        t = table[d]
        print(f"    {d} {META[d]['classes']:5s} {GROUP[d]:8s} {t[cand]} / {t[ref]} / {t['other']} / {t['identical']}")
    for x in DIMS:
        p, l, h = boot(dims[x], lambda cs: mean(cs))
        print(f"  {x}: {cand} minus {ref} {p:+.2f} [{l:+.2f}, {h:+.2f}]")
    held = True
    print('  guards (per-reply rate, cand minus ref, over all 20 threads):')
    for f, tol in TOL.items():
        p, l, h = diff_rate(cand, ref, f)
        ok = h <= tol
        held &= ok
        print(f"    {f}: {p:+.3f} [{l:+.3f}, {h:+.3f}] (upper bound must be <= {tol:+.2f}) -> {'held' if ok else 'FAILED'}")
    cc, rc = counts(cand, 'clear_slip'), counts(ref, 'clear_slip')
    ok = cc <= rc + 3
    held &= ok
    print(f"    clear_slip count: {cand} {cc}, {ref} {rc} (needs {cand} <= {ref} + 3) -> {'held' if ok else 'FAILED'}")
    for f in ('third_person_jasper', 'system_self', 'tail_offer'):
        p, l, h = diff_rate(cand, ref, f)
        print(f"    (reported) {f}: {p:+.3f} [{l:+.3f}, {h:+.3f}]")
    ga = {d: outcome[d] for d in ALLD if GROUP[d] == 'personal'}
    gb = {d: outcome[d] for d in ALLD if GROUP[d] == 'recall'}
    pa, la, ha = boot(ga, lambda cs: mean(cs), seed=1)
    pb, lb, hb = boot(gb, lambda cs: mean(cs), seed=2)
    pd, ld, hd = boot_diff(ga, gb)
    print(f"  BY GROUP (exploratory H2): personal dialogues ({len(ga)}) {pa:+.3f} [{la:+.3f}, {ha:+.3f}]; recall dialogues ({len(gb)}) {pb:+.3f} [{lb:+.3f}, {hb:+.3f}]; personal minus recall {pd:+.3f} [{ld:+.3f}, {hd:+.3f}]")
    return verdict, held, (pd, ld, hd)


print('RUN VALID (from analyse15):', N['valid'])
vA, hA, _ = part('15a', 'D', 'Z', 'PART A (the package)')
vB, hB, h2 = part('15b', 'Dp', 'D', 'PART B (the protocol)')
okA = N['valid'] and vA != 'WORSE' and hA
print(f"\nPART A VERDICT: pair outcome {vA}; guards {'held' if hA else 'FAILED'} -> "
      f"{('NO DEMONSTRATED HARM FROM THE PACKAGE ON HIS REAL THREADS' + (' AND IT IS BETTER' if vA == 'BETTER' else '')) if okA else 'THE PACKAGE IS NOT CLEARED (see the place to look above)' if N['valid'] else 'INVALID RUN'}")
onB = N['valid'] and vB == 'BETTER' and hB
print(f"PART B VERDICT: pair outcome {vB}; guards {'held' if hB else 'FAILED'} -> {'ASTRA_TOOLPATH_PROTOCOL default becomes on' if onB else 'the default stays off'}")
print(f"H2 (the protocol helps personal threads more than recall threads): personal minus recall {h2[0]:+.3f} [{h2[1]:+.3f}, {h2[2]:+.3f}] -> {'SUPPORTED (lower bound above 0)' if h2[1] > 0 else 'NOT SUPPORTED'}")
