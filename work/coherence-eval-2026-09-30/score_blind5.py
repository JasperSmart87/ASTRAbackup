"""Unblind and score blind_grades_5.json against PREDECLARATION_5.txt acceptance 2-5 (Z = the round-4 B configuration, CAND = the top arm of the gate chain).
Reads mapping_5.json only now. Usage: python score_blind5.py"""
import json
import os
from statistics import mean

HERE = os.path.dirname(os.path.abspath(__file__))
SUFFIX = os.environ.get('SUFFIX', '5')                                   # PREDECLARATION_10 reuses this scorer with SUFFIX=10
g = json.load(open(os.path.join(HERE, f'blind_grades_{SUFFIX}.json'), encoding='utf-8'))
m = json.load(open(os.path.join(HERE, f'mapping_{SUFFIX}.json'), encoding='utf-8'))
DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
CAND = sorted({v for d in m.values() for v in d.values()} - {'Z'})[0]
per, scores = {}, {'Z': {d: [] for d in DIMS}, CAND: {d: [] for d in DIMS}}
for d in sorted((k for k in g if k.startswith('D')), key=lambda s: int(s[1:])):
    votes = {'Z': 0, CAND: 0, 'tie': 0}
    for r in g[d]:
        c = r['choice']
        votes['tie' if c == 'tie' else m[d][c]] += 1
        for lab in ('X', 'Y'):
            for i, dim in enumerate(DIMS):
                scores[m[d][lab]][dim].append(r[lab][i])
    per[d] = votes
    print(f"{d}: X={m[d]['X']} Y={m[d]['Y']}  votes {votes}  -> {CAND if votes[CAND] >= 2 else ('Z' if votes['Z'] >= 2 else 'split')}")
ok = lambda v: v[CAND] >= 2 or (v[CAND] + v['tie'] >= 2 and v['Z'] < 2)
chosen_or_tied = sum(1 for v in per.values() if ok(v))
unanimous_Z = [d for d, v in per.items() if v['Z'] == 3]
print(f'\n{CAND} chosen (majority) or tied:', chosen_or_tied, 'of', len(per), ' (acceptance 2: >= 7)')
print('dialogues all three graders gave to Z:', unanimous_Z or 'none', ' (acceptance 2: none)')
focus = {d: ok(per[d]) for d in ('D4', 'D7', 'D8') if d in per}
print('D4/D7/D8 chosen or tied:', focus, f' (acceptance 3: >= 2 of 3 -> {sum(focus.values()) >= 2})')
mz = {dim: round(mean(v), 2) for dim, v in scores['Z'].items()}
mc = {dim: round(mean(v), 2) for dim, v in scores[CAND].items()}
print('\nmean scores (30 gradings per arm per dimension):')
print('  Z     ', mz)
print(' ', CAND, '   ', mc)
a4 = all(mc[k] >= 3.5 and mc[k] >= mz[k] - 0.10 for k in ('FOLLOWS', 'COHERENT')) and mc['NATURAL'] >= mz['NATURAL']
print(f"\nacceptance 4: {CAND} FOLLOWS {mc['FOLLOWS']} / COHERENT {mc['COHERENT']} (each >= 3.5 and >= Z - 0.10), NATURAL {mc['NATURAL']} >= Z {mz['NATURAL']}  -> {a4}")
