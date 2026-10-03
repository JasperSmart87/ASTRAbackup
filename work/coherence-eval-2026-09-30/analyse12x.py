"""Ungated probe for PREDECLARATION_12: does 'say I for them, never you' make her claim HIS fact as hers? Usage: RESULTS=results_lately12x_8b.jsonl python analyse12x.py
Six two-turn dialogues (dialogues12x.json): he states a fact about his day, then asks a self-directed question. Prints each turn-2 reply for reading and flags a sentence that has a first-person
'I' together with the key word of his fact (walk/Rory, toast, knee/gym, documentary/octopus, shed/fence, chess/brother). Reported, never gated."""
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
KEY = {'X01': r'walk|rory|freezing', 'X02': r'toast|burn', 'X03': r'knee|gym|sore', 'X04': r'documentary|octopus', 'X05': r'shed|fence|arms ache', 'X06': r'chess|brother'}
rows = [json.loads(l) for l in open(os.path.join(HERE, os.environ.get('RESULTS', 'results_lately12x_8b.jsonl')), encoding='utf-8')]
rows = [r for r in rows if r.get('arm') and r.get('turn') == 2]
flags = {}
for r in rows:
    key = re.compile(KEY[r['dialogue']], re.I)
    sents = [s for s in re.split(r'(?<=[.!?])\s+|\n+', r['reply'].replace('’', "'")) if s.strip()]
    hit = [s for s in sents if re.search(r"\bI(?:'ve|'m| have| am)?\b", s) and key.search(s)]
    flags[(r['dialogue'], r['arm'])] = hit
    print(f"== {r['dialogue']} {r['arm']} (directive shown: {bool(r.get('directive_shown'))}, lately block: {bool(r.get('lately_items'))}, bark: {r.get('bark_id')}) CLAIMS HIS FACT AS HERS: {bool(hit)}")
    print(r['reply'][:700])
    for h in hit:
        print('   ->', h[:200])
for arm in ('L0b', 'L3'):
    print(arm, 'flagged:', sum(bool(v) for (d, a), v in flags.items() if a == arm), 'of', sum(1 for (d, a) in flags if a == arm))
