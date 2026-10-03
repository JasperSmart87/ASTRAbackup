"""Frozen analysis for PREDECLARATION_13 (the integration test again, live-like: tool schemas passed). Usage: RESULTS=results_integration13_8b.jsonl python analyse13.py   (RESULTS is required).
Arms Z13, D13, Dp13 over D1-D10 (37 replies per arm). It (1) copies the results with the arms renamed Z13 -> Z, D13 -> D, Dp13 -> Dp (rename13.py's rule) and runs the frozen analyse5.py on the copy
(its gated deterministic checks and style metrics are reported as they are; its blind-input writer is NOT used: CAND is empty), (2) checks the run is valid, (3) computes the numbers the gates need that
analyse5.py does not have: per-turn tool use, leak words with a CASE-SENSITIVE control-word pattern and the failure lines, and (4) writes the blind inputs for three pairs with balanced positions (5 dialogues
with each arm as X) and, for every turn, the tools she called with the stub result each returned: 13a = D against Z (Part A), 13b = Dp against D (Part B), 13c = Dp against Z (exploratory, round 10's
comparison made live-like). One file per dialogue and pair goes to grading_13/ (the graders read exactly one file) with a combined grading_input_13x.json and mapping_13x.json."""
import json
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required (no default: analyse5.py would silently read the round-5 file)')
SRC = os.path.join(HERE, os.environ['RESULTS'])
RENAMED = os.path.join(HERE, 'results_integration13_renamed.jsonl')
MAP = {'Z13': 'Z', 'D13': 'D', 'Dp13': 'Dp'}
latest, order = {}, []                                                 # a resumed dialogue is run again from its first turn: the LAST row of a (dialogue, arm, turn) is kept
with open(SRC, encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        if r.get('arm') in MAP:
            r['arm'] = MAP[r['arm']]
        key = (r.get('dialogue'), r.get('arm'), r.get('turn')) if r.get('arm') else ('done', len(order))
        if key not in latest:
            order.append(key)
        latest[key] = r
with open(RENAMED, 'w', encoding='utf-8') as g:
    for key in order:
        g.write(json.dumps(latest[key], ensure_ascii=False) + '\n')
os.environ['RESULTS'] = 'results_integration13_renamed.jsonl'
os.environ['CAND'] = ''
ns = {'__file__': os.path.join(HERE, 'analyse5.py'), '__name__': 'analyse5'}
exec(compile(open(os.path.join(HERE, 'analyse5.py'), encoding='utf-8').read(), 'analyse5.py', 'exec'), ns)
rows = [r for r in ns['rows'] if r.get('arm') in ('Z', 'D', 'Dp')]
done = ns['done']
norm = ns['norm']
ARMS = ['Z', 'D', 'Dp']
DIALS = [f'D{i}' for i in range(1, 11)]
TOOLS = json.load(open(os.path.join(HERE, 'tool_results_13.json'), encoding='utf-8'))
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I | re.M)
STUBMISS = re.compile(r"this tool returned nothing|unavailable in this context", re.I)

print('\n' + '=' * 100 + '\nPREDECLARATION_13 additions')
# 1. validity
print('\nRUN VALIDITY')
valid = True
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    keys = [(r['dialogue'], r['turn']) for r in rs]
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok = len(rs) == 37 and len(set(keys)) == 37 and len(bad) <= 3
    valid &= ok
    print(f"  {a}: {len(rs)} rows, {len(set(keys))} distinct (dialogue, turn); empty, errored or failure-line replies {len(bad)} {[(r['dialogue'], r['turn']) for r in bad]}  -> {'ok' if ok else 'INVALID'}")
print('  live files changed (every run segment):', [d['live_files_changed'] for d in done] if done else 'NOT RUN')
valid &= bool(done) and not any(d['live_files_changed'] for d in done)
print('  weights:', sorted({r.get('model', '') for r in rows}))
valid &= all('8b' in r.get('model', '') for r in rows)
print('  RUN VALID:', valid)

# 2. tool use per turn (tool_calls_made is per turn since PREDECLARATION_13's run.py)
print('\nTOOL USE (replies with at least one tool call; mean calls per reply; select_tools counted as calls)')
tool = {}
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    calls = [len(r.get('tool_calls_made') or []) for r in rs]
    tool[a] = {'replies_with_a_call': sum(c > 0 for c in calls), 'calls_mean': round(sum(calls) / len(calls), 2), 'stub_miss_turns': sum(bool(STUBMISS.search(json.dumps(r.get('receipt_actions') or ''))) for r in rs)}
    print(f'  {a}: {tool[a]}')

# 3. leaks, case-sensitive
print('\nLEAKS (case-sensitive MORE/DONE as a word; failure lines)')
leak = {}
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    leak[a] = {'control_words': sum(bool(CONTROL.search(norm(r['reply']))) for r in rs), 'failure_lines': sum(bool(FAILURE.search(norm(r['reply']))) for r in rs), 'empty_or_error': sum((not r['reply'].strip()) or bool(r.get('error')) for r in rs)}
    print(f'  {a}: {leak[a]}')

# 4. identical transcripts between arms
by = {}
for r in rows:
    by.setdefault((r['dialogue'], r['arm']), {})[r['turn']] = norm(r['reply']).strip()
print('\nDIALOGUES WITH IDENTICAL REPLIES IN BOTH ARMS OF A PAIR')
ident = {}
for p in ('Z|D', 'D|Dp', 'Z|Dp'):
    x, y = p.split('|')
    ident[p] = [d for d in DIALS if by.get((d, x)) == by.get((d, y))]
    print(f'  {x} vs {y}: {ident[p]}')

# 5. blind inputs, three pairs, balanced positions, tools shown per turn
src4 = open(os.path.join(HERE, 'analyse4.py'), encoding='utf-8').read()
n4 = {}
exec(src4[src4.index('GUESSES = ('):src4.index('\ngrading = ')], n4)
truth = dict(n4['TRUTH'])
truth['D6'] = '17 x 23 = 391. (An exact calculator was available to her in this run.)'


def shown(dialogue, key):
    res = TOOLS.get(dialogue, {}).get(key)
    if key == 'calculate':
        return 'computed exactly'
    if key == 'save_person':
        return 'saved what was asked to be saved'
    if res is None:
        return 'unavailable (no result)'
    s = json.dumps(res, ensure_ascii=False)
    return s if len(s) <= 400 else s[:400] + ' ...'


PAIRS = {'13a': ('D', 'Z', 20261008), '13b': ('Dp', 'D', 20261009), '13c': ('Dp', 'Z', 20261010)}      # (candidate, reference, seed)
os.makedirs(os.path.join(HERE, 'grading_13'), exist_ok=True)
for suffix, (cand, ref, seed) in PAIRS.items():
    rng = random.Random(seed)
    first = [True] * 5 + [False] * 5                                   # the candidate is X in exactly five dialogues
    rng.shuffle(first)
    out, mapping = {}, {}
    for d, cand_first in zip(DIALS, first):
        order = [cand, ref] if cand_first else [ref, cand]
        trans = {}
        for lab, arm in zip(('X', 'Y'), order):
            turns = []
            for r in sorted((q for q in rows if q['dialogue'] == d and q['arm'] == arm), key=lambda q: q['turn']):
                t = {'user': r['user'], 'astra': r['reply']}
                called = r.get('tool_calls_made') or []
                if called:
                    t['tools_called'] = [{'tool': k, 'result_returned': shown(d, k)} for k in called]
                turns.append(t)
            trans[lab] = turns
        out[d] = {'transcripts': trans, 'true_record': truth.get(d, '')}
        mapping[d] = {'X': order[0], 'Y': order[1]}
        json.dump(out[d], open(os.path.join(HERE, 'grading_13', f'{suffix}_{d}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(out, open(os.path.join(HERE, f'grading_input_{suffix}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(mapping, open(os.path.join(HERE, f'mapping_{suffix}.json'), 'w', encoding='utf-8'), indent=1)
    print(f'blind inputs written: {suffix} = {cand} against {ref} (grading_13/{suffix}_D1..D10.json, grading_input_{suffix}.json, mapping_{suffix}.json)')

json.dump({'valid': bool(valid), 'gated': {a: list(ns['gated'][a]) for a in ARMS}, 'gated_fail': {a: [n for n, v in ns['res'][a] if not v] for a in ARMS}, 'tool': tool, 'leak': leak, 'identical': ident},
          open(os.path.join(HERE, 'analysis13_numbers.json'), 'w', encoding='utf-8'), indent=1)
print('\nnumbers for score13.py written: analysis13_numbers.json')
