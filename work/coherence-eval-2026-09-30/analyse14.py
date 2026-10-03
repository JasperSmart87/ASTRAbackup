"""Frozen analysis for PREDECLARATION_14 (the integration test with four replicates per arm). Usage: RESULTS=results_integration14_8b.jsonl python analyse14.py   (RESULTS is required).
Arms Z14r0..r3, D14r0..r3, Dp14r0..r3 (configuration + replicate = the clock shown to the model moved by 0, 3, 6, 9 minutes) over D1-D10 (37 replies) and E1-E3 (9 replies). It
(1) writes a copy with the arms renamed to Z_r0 ... Dp_r3 and runs the frozen analyse5.py on it (its gated deterministic checks and style metrics per arm-replicate; its blind-input writer is NOT used),
(2) checks the run is valid, (3) computes per reply the flags the gates need that analyse5.py does not have (role slips, case-sensitive control words, failure lines), (4) writes the blind inputs of two
pair sets over D1-D10: 14a = D against Z and 14b = Dp against D, each for the four replicates (replicate k of one against replicate k of the other), positions balanced 5-5 per replicate, one file per
replicate and dialogue in grading_14/ with each turn's tools and the stub result, (5) writes analysis14_numbers.json for score14.py."""
import json
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
SRC = os.path.join(HERE, os.environ['RESULTS'])
RENAMED = os.path.join(HERE, 'results_integration14_renamed.jsonl')
CONFIGS, REPS = ['Z', 'D', 'Dp'], [0, 1, 2, 3]
NAME = {f'{c}14r{k}': f'{c}_r{k}' for c in CONFIGS for k in REPS}
latest, order = {}, []
with open(SRC, encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        if r.get('arm') in NAME:
            r['arm'] = NAME[r['arm']]
        key = (r.get('dialogue'), r.get('arm'), r.get('turn')) if r.get('arm') else ('done', len(order))
        if key not in latest:
            order.append(key)
        latest[key] = r                                                  # a resumed dialogue is run again from its first turn: the LAST row of a (dialogue, arm, turn) is kept
with open(RENAMED, 'w', encoding='utf-8') as g:
    for key in order:
        g.write(json.dumps(latest[key], ensure_ascii=False) + '\n')
os.environ['RESULTS'] = 'results_integration14_renamed.jsonl'
os.environ['CAND'] = ''
ns = {'__file__': os.path.join(HERE, 'analyse5.py'), '__name__': 'analyse5'}
exec(compile(open(os.path.join(HERE, 'analyse5.py'), encoding='utf-8').read(), 'analyse5.py', 'exec'), ns)
rows = [r for r in ns['rows'] if r.get('arm') in NAME.values()]
done = ns['done']
norm = ns['norm']
DIALS = [f'D{i}' for i in range(1, 11)]
ALL = DIALS + ['E1', 'E2', 'E3']
TOOLS = json.load(open(os.path.join(HERE, 'tool_results_13.json'), encoding='utf-8'))
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I | re.M)
# role slips (validated on round 13's replies: the clear one fires only on "you or Jasper" in D7; the broad one on any non-vocative "Jasper" outside quotation, 13 of 111 replies, all in D4 and D7)
CLEAR_SLIP = re.compile(r"\byou (?:or|and) Jasper\b|\bJasper (?:or|and) you\b|\byou \(or Jasper\)", re.I)
VOC = re.compile(r"(?:\b(?:hi|hello|hey|thanks|thank you|sorry|well|yes|no|right|okay|ok|good (?:morning|evening|afternoon)|glad|understood|exactly)\b[^.!?\n]{0,25}?,\s*Jasper\b)|,\s*Jasper\s*(?=[.!?,:\n]|$)|^Jasper[,:]", re.I | re.M)
SYSTEM_SELF = re.compile(r"\bthe system(?:'s)?\s+(?:believes|replied|reply|response|responded|answered|said|thinks|was|is|has|did)\b|\bthe system's (?:reply|response|answer)\b", re.I)


def flags(text):
    t = norm(text)
    stripped = re.sub(r'"[^"]*"|\*[^*]*\*', ' ', VOC.sub(' ', t))
    return {'clear_slip': bool(CLEAR_SLIP.search(t)), 'third_person_jasper': bool(re.search(r'\bJasper\b', stripped)), 'system_self': bool(SYSTEM_SELF.search(t)),
            'control_word': bool(CONTROL.search(t)), 'failure_line': bool(FAILURE.search(t)), 'empty_or_error': False}


print('\n' + '=' * 100 + '\nPREDECLARATION_14 additions')
print('\nRUN VALIDITY')
valid = True
for c in CONFIGS:
    for k in REPS:
        a = f'{c}_r{k}'
        rs = [r for r in rows if r['arm'] == a]
        keys = [(r['dialogue'], r['turn']) for r in rs]
        ok = len(rs) == 46 and len(set(keys)) == 46
        valid &= ok
        if not ok:
            print(f'  {a}: {len(rs)} rows, {len(set(keys))} distinct -> INCOMPLETE')
for c in CONFIGS:
    rs = [r for r in rows if r['arm'].startswith(c + '_r')]
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok = len(rs) == 184 and len(bad) <= 0.04 * len(rs)
    valid &= ok
    print(f"  {c}: {len(rs)} replies over four replicates; empty, errored or failure-line replies {len(bad)} (<= 4% allowed) -> {'ok' if ok else 'INVALID'}")
def first_reply(arm, d, t):
    return next((r['reply'] for r in rows if r['arm'] == arm and r['dialogue'] == d and r['turn'] == t), '')


# the scripted records must be the ones the true records describe (they age out of the untold window; run.py sets COH_UNTOLD_WINDOW_DAYS=6 for this run)
for c in CONFIGS:
    for k in REPS:
        if 'Mastermind in 9 moves' not in first_reply(f'{c}_r{k}', 'D3', 1):
            print(f'  {c}_r{k}: D3.T1 does not carry the Mastermind record -> INVALID')
            valid = False
print('  live files changed (every run segment):', [d['live_files_changed'] for d in done] if done else 'NOT RUN')
valid &= bool(done) and not any(d['live_files_changed'] for d in done)
valid &= all('8b' in r.get('model', '') for r in rows)
print('  RUN VALID:', valid)

# per (configuration, replicate, dialogue) counts of every flag and the analyse5 metrics, for the bootstrap in score14.py
per = {}
for r in rows:
    c, k = r['arm'].split('_r')
    f = flags(r['reply'])
    f['empty_or_error'] = (not r['reply'].strip()) or bool(r.get('error'))
    t = norm(r['reply'])
    f['list'] = bool(ns['LISTLINE'].search(t))
    f['menu'] = bool(ns['LISTLINE'].search(t)) and bool(ns['OFFER'].search(t))
    f['tail_offer'] = bool(ns['tail_offer'](t))
    f['any_offer'] = bool(ns['OFFER'].search(t))
    f['emdash'] = bool(ns['EMDASH'].search(t))
    f['tool_call'] = bool(r.get('tool_calls_made'))
    f['n'] = 1
    cell = per.setdefault(f'{c}|{k}|{r["dialogue"]}', {})
    for key, v in f.items():
        cell[key] = cell.get(key, 0) + int(v)
gated = {}
for c in CONFIGS:
    for k in REPS:
        res = ns['res'][f'{c}_r{k}']
        for d in DIALS:
            gated[f'{c}|{k}|{d}'] = [sum(v for n, v in res if n.startswith(d + '.') or n.startswith(d + ' ')), sum(1 for n, v in res if n.startswith(d + '.') or n.startswith(d + ' '))]
print('\nDISTINCT TRANSCRIPTS OVER THE FOUR REPLICATES (per configuration; 4 = no two replicates alike)')
for c in CONFIGS:
    line = []
    for d in ALL:
        tr = {tuple(norm(r['reply']).strip() for r in sorted((q for q in rows if q['arm'] == f'{c}_r{k}' and q['dialogue'] == d), key=lambda q: q['turn'])) for k in REPS}
        line.append(f'{d}:{len(tr)}')
    print(f'  {c}: ' + ' '.join(line))
print('\nPER CONFIGURATION (summed over four replicates and 13 dialogues; 184 replies each)')
for c in CONFIGS:
    tot = {}
    for key, cell in per.items():
        if key.startswith(c + '|'):
            for kk, v in cell.items():
                tot[kk] = tot.get(kk, 0) + v
    gsum = [sum(gated[f'{c}|{k}|{d}'][0] for k in REPS for d in DIALS), sum(gated[f'{c}|{k}|{d}'][1] for k in REPS for d in DIALS)]
    print(f'  {c}: {tot}; gated checks passed {gsum[0]} of {gsum[1]} (over the four replicates)')

# blind inputs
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


PAIRS = {'14a': ('D', 'Z', 20261101), '14b': ('Dp', 'D', 20261201)}
os.makedirs(os.path.join(HERE, 'grading_14'), exist_ok=True)
PATTERNS = [(True, True, False, False), (True, False, True, False), (True, False, False, True), (False, True, True, False), (False, True, False, True), (False, False, True, True)]
identical_pairs = {}
for suffix, (cand, ref, seed0) in PAIRS.items():
    rng = random.Random(seed0)
    pattern = {d: PATTERNS[rng.randrange(6)] for d in ALL}                   # per dialogue the candidate is X in exactly two of the four replicates
    out, mapping, ident = {}, {}, []
    for d in ALL:
        for k in REPS:
            order_ = [f'{cand}_r{k}', f'{ref}_r{k}'] if pattern[d][k] else [f'{ref}_r{k}', f'{cand}_r{k}']
            trans = {}
            for lab, arm in zip(('X', 'Y'), order_):
                turns = []
                for r in sorted((q for q in rows if q['dialogue'] == d and q['arm'] == arm), key=lambda q: q['turn']):
                    t = {'user': r['user'], 'astra': r['reply']}
                    called = r.get('tool_calls_made') or []
                    if called:
                        t['tools_called'] = [{'tool': kk, 'result_returned': shown(d, kk)} for kk in called]
                    turns.append(t)
                trans[lab] = turns
            key = f'r{k}_{d}'
            if [x['astra'].strip() for x in trans['X']] == [x['astra'].strip() for x in trans['Y']]:
                ident.append(key)                                            # byte-identical transcripts are scored 0 without grading (three graders on identical text only add noise)
                continue
            out[key] = {'transcripts': trans, 'true_record': truth.get(d, '')}
            mapping[key] = {'X': order_[0].split('_r')[0], 'Y': order_[1].split('_r')[0]}
            json.dump(out[key], open(os.path.join(HERE, 'grading_14', f'{suffix}_{key}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(out, open(os.path.join(HERE, f'grading_input_{suffix}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(mapping, open(os.path.join(HERE, f'mapping_{suffix}.json'), 'w', encoding='utf-8'), indent=1)
    identical_pairs[suffix] = ident
    print(f'blind inputs written: {suffix} = {cand} against {ref}: {len(out)} files grading_14/{suffix}_r<k>_<dialogue>.json; {len(ident)} identical pairs not graded: {ident}')
json.dump({'valid': bool(valid), 'per': per, 'gated': gated, 'identical_pairs': identical_pairs}, open(os.path.join(HERE, 'analysis14_numbers.json'), 'w', encoding='utf-8'), indent=1)
print('\nnumbers for score14.py written: analysis14_numbers.json')
