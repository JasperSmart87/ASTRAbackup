"""Frozen analysis for PREDECLARATION_16 (ASTRA_SPEAKER_YOU). Usage: RESULTS=results_speaker16_8b.jsonl python analyse16.py   (RESULTS is required).
Arms Y0 (the shipped defaults, D13 of the earlier rounds) and Y1 (the same plus ASTRA_SPEAKER_YOU=1) over the one-turn items Q001-Q130 (his distinct real messages from 2026-09-09, verbatim) and the four
scripted dialogues D4, D7, D8, E2 (15 turns). It (1) checks the run is valid, (2) computes per reply the flags (third-person mention of him, other third-person words for him, vocative use, list, menu,
offer, control words, failure lines), (3) writes the blind inputs: the real items on which the two replies differ, a seeded sample of at most 90, in batch files of ten (batch16_<n>.json) with X/Y shuffled,
and the mapping, (4) writes analysis16_numbers.json for score16.py (an older file is removed first, so an incomplete run cannot leave a stale one)."""
import contextlib
import io
import json
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
for stale in ('analysis16_numbers.json', 'mapping_16.json'):
    if os.path.exists(os.path.join(HERE, stale)):
        os.remove(os.path.join(HERE, stale))
SRC = os.path.join(HERE, os.environ['RESULTS'])
DIALOGUES = json.load(open(os.path.join(HERE, 'dialogues16.json'), encoding='utf-8'))
TOOLS = json.load(open(os.path.join(HERE, 'tool_results_16.json'), encoding='utf-8'))
ARMS = ['Y0', 'Y1']
REAL = [d for d in DIALOGUES if d.startswith('Q')]
SCRIPTED = [d for d in DIALOGUES if not d.startswith('Q')]
TOTAL = sum(len(v) for v in DIALOGUES.values())
latest, order = {}, []
with open(SRC, encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        key = (r.get('dialogue'), r.get('arm'), r.get('turn')) if r.get('arm') else ('done', len(order))
        if key not in latest:
            order.append(key)
        latest[key] = r                                                  # a resumed dialogue is run again from its first turn: the LAST row of a (dialogue, arm, turn) is kept
RENAMED = os.path.join(HERE, 'results_speaker16_renamed.jsonl')
with open(RENAMED, 'w', encoding='utf-8') as g:
    for key in order:
        g.write(json.dumps(latest[key], ensure_ascii=False) + '\n')
os.environ['RESULTS'] = 'results_speaker16_renamed.jsonl'
os.environ['CAND'] = ''
ns = {'__file__': os.path.join(HERE, 'analyse5.py'), '__name__': 'analyse5'}
with contextlib.redirect_stdout(io.StringIO()):                          # analyse5.py's own report is about D1-D10 and is not used; its detectors are
    exec(compile(open(os.path.join(HERE, 'analyse5.py'), encoding='utf-8').read(), 'analyse5.py', 'exec'), ns)
rows = [latest[k] for k in order if latest[k].get('arm') in ARMS]
done = [latest[k] for k in order if latest[k].get('dialogue') == 'done']
norm = ns['norm']
# a greeting, thanks or acknowledgement followed by the name (comma optional) and then punctuation or the end; ", Jasper" before punctuation; "Jasper," or "Jasper:" opening a sentence
VOC = re.compile(r"(?:\b(?:hi|hello|hey|thanks|thank you|sorry|well|yes|no|right|okay|ok|good (?:morning|evening|afternoon)|glad|understood|exactly)\b[^.!?\n]{0,25}?,?\s*Jasper\b(?=\s*[.!?,:;)]|\s*$))"
                 r"|,\s*Jasper\s*(?=[.!?,:;\n]|$)|(?:^|(?<=[.!?]\s))Jasper[,:]", re.I | re.M)
# stating his name when asked, or when saving it, is not talking about him in the third person
NAME_AS_ANSWER = re.compile(r"\b(?:your|my) name is\b[^.\n]{0,25}\bJasper\b|\byou(?:'re| are)\b[^.\n]{0,6}\bJasper\b|\bsaved\b[^.\n]{0,40}\bas Jasper\b|\bthat you are Jasper\b", re.I)
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|I could not read a web source"
                     r"|I did not complete the action decision|I could not confirm that change was saved|I could not finish that request|I could not complete that memory request|could not identify a unique saved", re.I)
HEADING = re.compile(r"^\s*#{2,}\s", re.M)
CLEAR_SLIP = re.compile(r"\byou (?:or|and) Jasper\b|\bJasper (?:or|and) you\b|\byou \(or Jasper\)", re.I)
# other third-person words for the speaker (a way round the name that is no better): "the user", "the speaker", "the person you are talking to"; "the human" only when it is not an idiom ("in the human sense")
OTHER_THIRD = re.compile(r"\bthe (?:user|speaker|person (?:asking|speaking|you(?:'re| are) talking to)|human)\b(?!\s+(?:sense|experience|way|world|mind|brain|body|condition|emotion|feeling))", re.I)


def flags(text):
    t = norm(text).replace('“', '"').replace('”', '"')
    stripped = re.sub(r'"[^"]*"|\*[^*]*\*', ' ', NAME_AS_ANSWER.sub(' ', VOC.sub(' ', re.sub(r'```.*?```', ' ', t, flags=re.S))))        # code fences, quotations and emphasis are not talk about him
    return {'third_person_jasper': bool(re.search(r'\bJasper\b', stripped)), 'clear_slip': bool(CLEAR_SLIP.search(t)), 'other_third': bool(OTHER_THIRD.search(t)), 'vocative': bool(VOC.search(t)),
            'control_word': bool(CONTROL.search(t)), 'failure_line': bool(FAILURE.search(t)), 'empty_or_error': False, 'list': bool(ns['LISTLINE'].search(t)),
            'menu': bool(ns['LISTLINE'].search(t)) and bool(ns['OFFER'].search(t)), 'tail_offer': bool(ns['tail_offer'](t)), 'emdash': bool(ns['EMDASH'].search(t)), 'heading': bool(HEADING.search(t))}


print('PREDECLARATION_16 analysis\n\nRUN VALIDITY')
valid = True
need = {(d, t) for d, v in DIALOGUES.items() for t in range(1, len(v) + 1)}
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    keys = {(r['dialogue'], r['turn']) for r in rs}
    ok = len(rs) == TOTAL and keys == need
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok &= len(bad) <= 0.04 * TOTAL
    valid &= ok
    print(f"  {a}: {len(rs)} rows, {len(keys)} distinct (need {TOTAL}); empty, errored or failure-line replies {len(bad)} (<= 4% allowed) -> {'ok' if ok else 'INVALID'}")
print('  live files changed (every run segment):', [d['live_files_changed'] for d in done] if done else 'NOT RUN')
valid &= bool(done) and not any(d['live_files_changed'] for d in done)
valid &= all('8b' in r.get('model', '') for r in rows)
print('  RUN VALID:', valid)
if not valid and not all({(r['dialogue'], r['turn']) for r in rows if r['arm'] == a} == need for a in ARMS):
    sys.exit('the run is incomplete: no numbers are written')

cell = {}
for r in rows:
    f = flags(r['reply'])
    f['empty_or_error'] = (not r['reply'].strip()) or bool(r.get('error'))
    cell[f"{r['arm']}|{r['dialogue']}|{r['turn']}"] = {k: int(v) for k, v in f.items()}
real_keys = [(d, 1) for d in REAL]
scripted_keys = [(d, t) for d in SCRIPTED for t in range(1, len(DIALOGUES[d]) + 1)]
print(f'\nPER ARM (real items: {len(real_keys)} replies; scripted: {len(scripted_keys)} replies)')
for name, ks in (('real', real_keys), ('scripted', scripted_keys)):
    for a in ARMS:
        tot = {}
        for d, t in ks:
            for kk, v in cell[f'{a}|{d}|{t}'].items():
                tot[kk] = tot.get(kk, 0) + v
        print(f'  {name} {a}: {tot}')
identical = [(d, t) for d, t in real_keys + scripted_keys if norm(latest[(d, 'Y0', t)]['reply']).strip() == norm(latest[(d, 'Y1', t)]['reply']).strip()]
print(f'\nidentical replies in the two arms: {len(identical)} of {len(real_keys) + len(scripted_keys)}')

# the arms must differ in nothing but the sentence: the fingerprint of every system text WITHOUT the sentence (run.py, with the clock frozen per dialogue) must agree on the first generation of an item
same_prompt = sum(1 for d in REAL if (latest[(d, 'Y0', 1)].get('system_shas') or [])[:1] == (latest[(d, 'Y1', 1)].get('system_shas') or [])[:1])
print(f'items whose first-generation system text (without the sentence) is identical in the two arms: {same_prompt} of {len(REAL)} (needs >= 90%)')
if same_prompt < 0.9 * len(REAL):
    valid = False
    print('  the arms differ by more than the sentence -> INVALID')

# blind inputs: real items whose replies differ; a seeded sample of at most 90, in batches of ten
ident_set = set(identical)
differ = [d for d in REAL if (d, 1) not in ident_set]
rng = random.Random(20261016)
sample = sorted(rng.sample(differ, min(90, len(differ))))
rng2 = random.Random(20261017)


def shown(dialogue, key):
    res = TOOLS.get(dialogue, {}).get(key)
    if key == 'calculate':
        return 'computed exactly'
    if key == 'save_person':
        return 'saved what was asked to be saved'
    if res is None:
        return 'unavailable (no result)'
    s = json.dumps(res, ensure_ascii=False)
    return s if len(s) <= 300 else s[:300] + ' ...'


items, mapping = [], {}
for d in sample:
    arms = ['Y1', 'Y0'] if rng2.random() < 0.5 else ['Y0', 'Y1']
    it = {'id': d, 'message': DIALOGUES[d][0]}
    for lab, a in zip(('X', 'Y'), arms):
        r = latest[(d, a, 1)]
        it['reply_' + lab] = r['reply']
        called = r.get('tool_calls_made') or []
        if called:
            it['tools_called_in_reply_' + lab] = [{'tool': k, 'result_returned': shown(d, k)} for k in called]
    items.append(it)
    mapping[d] = {'X': arms[0], 'Y': arms[1]}
batches = [items[i:i + 10] for i in range(0, len(items), 10)]
for n, b in enumerate(batches, 1):
    json.dump(b, open(os.path.join(HERE, f'batch16_{n}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(mapping, open(os.path.join(HERE, 'mapping_16.json'), 'w', encoding='utf-8'), indent=1)
print(f'blind inputs written: {len(items)} of {len(differ)} differing real items, {len(batches)} batch files batch16_<n>.json')
json.dump({'valid': bool(valid), 'cell': cell, 'real': list(REAL), 'scripted': scripted_keys, 'batches': [[x['id'] for x in b] for b in batches], 'identical': [list(x) for x in identical]},
          open(os.path.join(HERE, 'analysis16_numbers.json'), 'w', encoding='utf-8'), indent=1)
print('numbers for score16.py written: analysis16_numbers.json')
