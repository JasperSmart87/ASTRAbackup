"""Unblind and score blind_grades.json against PREDECLARATION.txt criterion 2 and 3 (A = round 2 arm A, B = round 3 arm B). Reads mapping.json only now."""
import json
import os
from statistics import mean

HERE = os.path.dirname(os.path.abspath(__file__))
SUFFIX = os.environ.get('SUFFIX', '')
g = json.load(open(os.path.join(HERE, 'blind_grades%s.json' % (('_' + SUFFIX) if SUFFIX else '')), encoding='utf-8'))
m = json.load(open(os.path.join(HERE, 'mapping%s.json' % (('_' + SUFFIX) if SUFFIX else '')), encoding='utf-8'))
DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
per = {}
scores = {'A': {d: [] for d in DIMS}, 'B': {d: [] for d in DIMS}}
for d in sorted((k for k in g if k.startswith('D')), key=lambda s: int(s[1:])):
    votes = {'A': 0, 'B': 0, 'tie': 0}
    for r in g[d]:
        c = r['choice']
        votes['tie' if c == 'tie' else m[d][c]] += 1
        for lab in ('X', 'Y'):
            for i, dim in enumerate(DIMS):
                scores[m[d][lab]][dim].append(r[lab][i])
    maj = max(votes, key=votes.get)
    per[d] = (votes, maj)
    print(f"{d}: X={m[d]['X']} Y={m[d]['Y']}  votes {votes}  -> {'B' if votes['B'] >= 2 else ('A' if votes['A'] >= 2 else 'split')}")
chosen_or_tied = sum(1 for d, (v, _) in per.items() if v['B'] >= 2 or (v['B'] + v['tie']) >= 2 and v['A'] < 2)
unanimous_A = [d for d, (v, _) in per.items() if v['A'] == 3]
print('\nB chosen (majority) or tied:', chosen_or_tied, 'of', len(per), ' (criterion: >= 7)')
print('dialogues all three graders gave to A:', unanimous_A or 'none', ' (criterion: none)')
print('\nmean scores (30 gradings per arm per dimension):')
for arm in 'AB':
    print(' ', arm, {dim: round(mean(v), 2) for dim, v in scores[arm].items()})
print('\nB mean FOLLOWS/COHERENT:', round(mean(scores['B']['FOLLOWS']), 2), round(mean(scores['B']['COHERENT']), 2), ' (criterion: both >= 3.5)')
