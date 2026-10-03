"""PREDECLARATION_13: analyse5.py and score_blind5.py are frozen with the arm names Z (reference) and CAND. This copies the results file with the arms renamed Z13 -> Z, D13 -> D, Dp13 -> Dp, nothing else
changed, so that they can be used as they are. Usage: python rename13.py results_integration13_8b.jsonl results_integration13_renamed.jsonl"""
import json
import sys

MAP = {'Z13': 'Z', 'D13': 'D', 'Dp13': 'Dp'}
src, dst = sys.argv[1], sys.argv[2]
n = 0
with open(src, encoding='utf-8') as f, open(dst, 'w', encoding='utf-8') as g:
    for line in f:
        r = json.loads(line)
        if r.get('arm') in MAP:
            r['arm'] = MAP[r['arm']]
            n += 1
        g.write(json.dumps(r, ensure_ascii=False) + '\n')
print(f'{n} rows renamed')
