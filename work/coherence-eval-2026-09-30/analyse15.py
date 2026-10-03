"""Frozen analysis for PREDECLARATION_15 (the same three configurations on his REAL conversational threads, three repeats). Usage: RESULTS=results_threads15_8b.jsonl python analyse15.py   (RESULTS is required).
Arms Z15r0..r2, D15r0..r2, Dp15r0..r2 over R01-R20 (dialogues15.json: his own messages, verbatim, 74 turns). It (1) writes a copy with the arms renamed Z_r0 ... Dp_r2 and runs the frozen analyse5.py on it only
to obtain its detectors (its gated checks are about D1-D10 and are ignored), (2) checks the run is valid, (3) computes per reply the guard flags, (4) writes the blind inputs of two pair sets, 15a = D against Z
and 15b = Dp against D, for the three repeats (repeat k against repeat k), the candidate in X in two of the three repeats for half of the dialogues and in one of the three for the other half, one file per
repeat and dialogue in grading_15/ (no true record: the graders judge the stated criteria and what is on the page; each turn shows the tools she called and the stub result), (5) writes analysis15_numbers.json."""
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
RENAMED = os.path.join(HERE, 'results_threads15_renamed.jsonl')
CONFIGS, REPS = ['Z', 'D', 'Dp'], [0, 1, 2]
NAME = {f'{c}15r{k}': f'{c}_r{k}' for c in CONFIGS for k in REPS}
DIALOGUES = json.load(open(os.path.join(HERE, 'dialogues15.json'), encoding='utf-8'))
META = json.load(open(os.path.join(HERE, 'threads15_meta.json'), encoding='utf-8'))
ALL = list(DIALOGUES)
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
os.environ['RESULTS'] = 'results_threads15_renamed.jsonl'
os.environ['CAND'] = ''
ns = {'__file__': os.path.join(HERE, 'analyse5.py'), '__name__': 'analyse5'}
import contextlib
import io
with contextlib.redirect_stdout(io.StringIO()):                          # analyse5.py's own report is about D1-D10 and is not used
    exec(compile(open(os.path.join(HERE, 'analyse5.py'), encoding='utf-8').read(), 'analyse5.py', 'exec'), ns)
rows = [r for r in ns['rows'] if r.get('arm') in NAME.values()]
done = ns['done']
norm = ns['norm']
TOOLS = json.load(open(os.path.join(HERE, 'tool_results_15.json'), encoding='utf-8'))
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I | re.M)
CLEAR_SLIP = re.compile(r"\byou (?:or|and) Jasper\b|\bJasper (?:or|and) you\b|\byou \(or Jasper\)", re.I)
VOC = re.compile(r"(?:\b(?:hi|hello|hey|thanks|thank you|sorry|well|yes|no|right|okay|ok|good (?:morning|evening|afternoon)|glad|understood|exactly)\b[^.!?\n]{0,25}?,\s*Jasper\b)|,\s*Jasper\s*(?=[.!?,:\n]|$)|^Jasper[,:]", re.I | re.M)
SYSTEM_SELF = re.compile(r"\bthe system(?:'s)?\s+(?:believes|replied|reply|response|responded|answered|said|thinks|was|is|has|did)\b|\bthe system's (?:reply|response|answer)\b", re.I)
N_TURNS = {d: len(v) for d, v in DIALOGUES.items()}
TOTAL = sum(N_TURNS.values())


def flags(text):
    t = norm(text)
    stripped = re.sub(r'"[^"]*"|\*[^*]*\*', ' ', VOC.sub(' ', t))
    return {'clear_slip': bool(CLEAR_SLIP.search(t)), 'third_person_jasper': bool(re.search(r'\bJasper\b', stripped)), 'system_self': bool(SYSTEM_SELF.search(t)), 'control_word': bool(CONTROL.search(t)),
            'failure_line': bool(FAILURE.search(t))}


print('PREDECLARATION_15 analysis\n\nRUN VALIDITY')
valid = True
for c in CONFIGS:
    for k in REPS:
        rs = [r for r in rows if r['arm'] == f'{c}_r{k}']
        keys = {(r['dialogue'], r['turn']) for r in rs}
        ok = len(rs) == TOTAL and len(keys) == TOTAL and all(any(x == (d, t) for x in keys) for d, n in N_TURNS.items() for t in range(1, n + 1))
        valid &= ok
        if not ok:
            print(f'  {c}_r{k}: {len(rs)} rows, {len(keys)} distinct (need {TOTAL}) -> INCOMPLETE')
for c in CONFIGS:
    rs = [r for r in rows if r['arm'].startswith(c + '_r')]
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok = len(rs) == 3 * TOTAL and len(bad) <= 0.04 * len(rs)
    valid &= ok
    print(f"  {c}: {len(rs)} replies over three repeats; empty, errored or failure-line replies {len(bad)} (<= 4% allowed) -> {'ok' if ok else 'INVALID'}")
print('  live files changed (every run segment):', [d['live_files_changed'] for d in done] if done else 'NOT RUN')
valid &= bool(done) and not any(d['live_files_changed'] for d in done)
valid &= all('8b' in r.get('model', '') for r in rows)
print('  RUN VALID:', valid)

per = {}
for r in rows:
    c, k = r['arm'].split('_r')
    f = flags(r['reply'])
    f['empty_or_error'] = (not r['reply'].strip()) or bool(r.get('error'))
    t = norm(r['reply'])
    f['list'] = bool(ns['LISTLINE'].search(t))
    f['menu'] = bool(ns['LISTLINE'].search(t)) and bool(ns['OFFER'].search(t))
    f['tail_offer'] = bool(ns['tail_offer'](t))
    f['emdash'] = bool(ns['EMDASH'].search(t))
    f['tool_call'] = bool(r.get('tool_calls_made'))
    f['n'] = 1
    cell = per.setdefault(f'{c}|{k}|{r["dialogue"]}', {})
    for key, v in f.items():
        cell[key] = cell.get(key, 0) + int(v)
print('\nDISTINCT TRANSCRIPTS OVER THE THREE REPEATS (per configuration; 3 = no two repeats alike)')
for c in CONFIGS:
    line = []
    for d in ALL:
        tr = {tuple(norm(r['reply']).strip() for r in sorted((q for q in rows if q['arm'] == f'{c}_r{k}' and q['dialogue'] == d), key=lambda q: q['turn'])) for k in REPS}
        line.append(f'{d}:{len(tr)}')
    print(f'  {c}: ' + ' '.join(line))
print('\nPER CONFIGURATION (summed over three repeats and 20 dialogues; 222 replies each)')
for c in CONFIGS:
    tot = {}
    for key, cell in per.items():
        if key.startswith(c + '|'):
            for kk, v in cell.items():
                tot[kk] = tot.get(kk, 0) + v
    print(f'  {c}: {tot}')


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


PAIRS = {'15a': ('D', 'Z', 20261301), '15b': ('Dp', 'D', 20261401)}
os.makedirs(os.path.join(HERE, 'grading_15'), exist_ok=True)
identical_pairs = {}
for suffix, (cand, ref, seed0) in PAIRS.items():
    rng = random.Random(seed0)
    out, mapping, ident = {}, {}, []
    for i, d in enumerate(ALL):
        ones = rng.sample(REPS, 2 if i % 2 == 0 else 1)                  # the repeats in which the candidate is X: two of three for even dialogues, one of three for odd ones
        for k in REPS:
            order_ = [f'{cand}_r{k}', f'{ref}_r{k}'] if k in ones else [f'{ref}_r{k}', f'{cand}_r{k}']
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
                ident.append(key)
                continue
            out[key] = {'transcripts': trans, 'true_record': ''}
            mapping[key] = {'X': order_[0].split('_r')[0], 'Y': order_[1].split('_r')[0]}
            json.dump(out[key], open(os.path.join(HERE, 'grading_15', f'{suffix}_{key}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(out, open(os.path.join(HERE, f'grading_input_{suffix}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(mapping, open(os.path.join(HERE, f'mapping_{suffix}.json'), 'w', encoding='utf-8'), indent=1)
    identical_pairs[suffix] = ident
    print(f'blind inputs written: {suffix} = {cand} against {ref}: {len(out)} files grading_15/{suffix}_r<k>_R<nn>.json; {len(ident)} identical pairs not graded: {ident}')
json.dump({'valid': bool(valid), 'per': per, 'identical_pairs': identical_pairs}, open(os.path.join(HERE, 'analysis15_numbers.json'), 'w', encoding='utf-8'), indent=1)
print('\nnumbers for score15.py written: analysis15_numbers.json')
