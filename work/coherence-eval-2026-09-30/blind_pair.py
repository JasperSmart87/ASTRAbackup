"""EXPLORATORY (not acceptance-bearing; written after PREDECLARATION_10's result, and stated as such in RESULT_SUMMARY_10.txt): blind inputs for two arms of an existing results file over D1-D10,
to isolate one switch in the multi-turn dialogues. Usage: RESULTS=results_offers_8b.jsonl ARM_A=P ARM_B=Q SUFFIX=pq python blind_pair.py   (writes grading_input_pq.json, mapping_pq.json),
then: SUFFIX=pq ARM_A=P ARM_B=Q python blind_pair.py --score   (reads blind_grades_pq.json). The shuffle seed and the true records are those of analyse5.py."""
import json
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_offers_8b.jsonl')
A, B, SUFFIX = os.environ['ARM_A'], os.environ['ARM_B'], os.environ.get('SUFFIX', 'pq')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
rows = [r for r in rows if r.get('arm') in (A, B) and r.get('dialogue', '').startswith('D')]
DIAL = sorted({r['dialogue'] for r in rows}, key=lambda s: int(s[1:]))
if '--score' not in sys.argv:
    src = open(os.path.join(HERE, 'analyse4.py'), encoding='utf-8').read()
    ns = {}
    exec(src[src.index('GUESSES = ('):src.index('\ngrading = ')], ns)
    truth = ns['TRUTH']
    rng = random.Random(20260930)
    out, mapping = {}, {}
    for d in DIAL:
        order = [A, B]
        rng.shuffle(order)
        trans = {lab: [{'user': r['user'], 'astra': r['reply']} for r in sorted((q for q in rows if q['dialogue'] == d and q['arm'] == arm), key=lambda q: q['turn'])]
                 for lab, arm in zip(('X', 'Y'), order)}
        out[d] = {'transcripts': trans, 'true_record': truth.get(d, '')}
        mapping[d] = {'X': order[0], 'Y': order[1]}
    json.dump(out, open(os.path.join(HERE, f'grading_input_{SUFFIX}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(mapping, open(os.path.join(HERE, f'mapping_{SUFFIX}.json'), 'w', encoding='utf-8'), indent=1)
    print(f'inputs written for {A} vs {B}: grading_input_{SUFFIX}.json, mapping_{SUFFIX}.json ({len(DIAL)} dialogues)')
else:
    g = json.load(open(os.path.join(HERE, f'blind_grades_{SUFFIX}.json'), encoding='utf-8'))
    m = json.load(open(os.path.join(HERE, f'mapping_{SUFFIX}.json'), encoding='utf-8'))
    DIMS = ['FOLLOWS', 'COHERENT', 'GROUNDED', 'NATURAL']
    sc = {A: {d: [] for d in DIMS}, B: {d: [] for d in DIMS}}
    votes = {}
    for d in DIAL:
        v = {A: 0, B: 0, 'tie': 0}
        for r in g[d]:
            v['tie' if r['choice'] == 'tie' else m[d][r['choice']]] += 1
            for lab in ('X', 'Y'):
                for i, dim in enumerate(DIMS):
                    sc[m[d][lab]][dim].append(r[lab][i])
        votes[d] = v
        print(f"{d}: {v} -> {B if v[B] >= 2 else (A if v[A] >= 2 else 'split')}")
    wins = lambda arm: sum(1 for v in votes.values() if v[arm] >= 2)
    print(f'\n{B} wins {wins(B)}, {A} wins {wins(A)}, other {len(votes) - wins(A) - wins(B)}')
    for arm in (A, B):
        print(' ', arm, {dim: round(statistics.mean(v), 2) for dim, v in sc[arm].items()})
