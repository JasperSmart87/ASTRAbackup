"""Unblind and score PREDECLARATION_14. Reads analysis14_numbers.json (analyse14.py), blind_grades_14a.json and blind_grades_14b.json ({"r<k>_<dialogue>": [three gradings]}, one entry per pair that was
graded; byte-identical pairs have none and score 0), mapping_14a.json and mapping_14b.json only now. Two-level bootstrap (dialogues, then replicates within a dialogue; 10000 iterations, seed 20261102):
14a = D against Z, 14b = Dp against D, over D1-D10 and E1-E3 (13 dialogues x 4 replicates)."""
import json
import os
import random
import sys
from statistics import mean

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
N = json.load(open(os.path.join(HERE, 'analysis14_numbers.json'), encoding='utf-8'))
DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
DIALS = [f'D{i}' for i in range(1, 11)]
ALLD = DIALS + ['E1', 'E2', 'E3']
REPS = [0, 1, 2, 3]
ITER = 10000


def boot(cells, stat, seed=20261102):
    """cells: {dialogue: {rep: value}}. Resample dialogues with replacement, then replicates within each; stat(list of cell values) -> number. Returns (point, lo, hi)."""
    rng = random.Random(seed)
    ds = list(cells)
    point = stat([v for d in ds for v in cells[d].values()])
    out = []
    for _ in range(ITER):
        pick = []
        for _d in range(len(ds)):
            d = ds[rng.randrange(len(ds))]
            reps = list(cells[d])
            pick += [cells[d][reps[rng.randrange(len(reps))]] for _r in reps]
        out.append(stat(pick))
    out.sort()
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


def diff_gated(cand, ref):
    cells = {d: {k: (N['gated'][f'{cand}|{k}|{d}'][0], N['gated'][f'{cand}|{k}|{d}'][1], N['gated'][f'{ref}|{k}|{d}'][0], N['gated'][f'{ref}|{k}|{d}'][1]) for k in REPS} for d in DIALS}
    return boot(cells, lambda cs: ratio(cs, 0, 1) - ratio(cs, 2, 3))


# guard tolerances (the upper bound of candidate minus reference must not exceed them): the common style flags are noisy, so +0.10; the rare breakages +0.05; the role slip is a count (a rate
# of a few in 184 cannot carry an interval): candidate count <= reference count + 3
TOL = {'list': 0.10, 'menu': 0.10, 'control_word': 0.05, 'failure_line': 0.05, 'empty_or_error': 0.05}


def part(suffix, cand, ref, label):
    outcome, dims, table = pairs(suffix, cand, ref)
    pt, lo, hi = boot(outcome, lambda cs: mean(cs))
    verdict = 'BETTER' if lo > 0 else ('WORSE' if hi < 0 else 'NO DEMONSTRATED DIFFERENCE')
    print(f"\n{label}: {cand} against {ref} over {len(ALLD)} dialogues x 4 replicates (blind, 3 graders per pair; identical transcripts score 0)")
    print(f"  mean outcome (+1 {cand} majority-wins, -1 {ref}, 0 otherwise) {pt:+.3f}, 95% CI [{lo:+.3f}, {hi:+.3f}] -> {verdict}")
    print(f'  per dialogue ({cand} wins / {ref} wins / other / identical over four replicates):')
    for d in ALLD:
        t = table[d]
        print(f"    {d}: {t[cand]} / {t[ref]} / {t['other']} / {t['identical']}")
    for x in DIMS:
        p, l, h = boot(dims[x], lambda cs: mean(cs))
        print(f"  {x}: {cand} minus {ref} {p:+.2f} [{l:+.2f}, {h:+.2f}]")
    held = True
    print('  guards (per-reply rate, cand minus ref, over all 13 dialogues):')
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
    gp, gl, gh = diff_gated(cand, ref)
    print(f"    (reported) gated deterministic checks passed, rate: {gp:+.3f} [{gl:+.3f}, {gh:+.3f}]")
    return verdict, held


print('RUN VALID (from analyse14):', N['valid'])
print('OPERATING CHARACTERISTICS (simulated by a reviewer before the run, 10 dialogues x 4 replicates, graders that almost never tie): BETTER needs about 9 of 10 dialogues to go one way; with a true '
      'win rate of 70% it is returned 30-49% of the time, of 80% 60-92%; under no difference BETTER and WORSE each about 1-3%. A NO DEMONSTRATED DIFFERENCE is therefore weak evidence of no difference.')
vA, hA = part('14a', 'D', 'Z', 'PART A (the package)')
vB, hB = part('14b', 'Dp', 'D', 'PART B (the protocol)')
okA = N['valid'] and vA != 'WORSE' and hA
print(f"\nPART A VERDICT: pair outcome {vA}; guards {'held' if hA else 'FAILED'} -> "
      f"{('NO DEMONSTRATED HARM FROM THE PACKAGE' + (' AND IT IS BETTER' if vA == 'BETTER' else '')) if okA else 'THE PACKAGE IS NOT CLEARED (see the place to look above)' if N['valid'] else 'INVALID RUN'}")
onB = N['valid'] and vB == 'BETTER' and hB
print(f"PART B VERDICT: pair outcome {vB}; guards {'held' if hB else 'FAILED'} -> {'ASTRA_TOOLPATH_PROTOCOL default becomes on' if onB else 'the default stays off'}")
