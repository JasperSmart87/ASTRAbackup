"""Frozen analysis for PREDECLARATION.txt. Reads results.jsonl."""
import json
import os
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, 'results.jsonl'), encoding='utf-8')]
done = [r for r in rows if r.get('kind') == 'done']
rows = [r for r in rows if r.get('kind') != 'done']
norm = lambda s: s.replace('\u2019', "'").replace('\u2018', "'")
ALLOWED = {'9', '03:43', '3:43', '04:00', '4:00'}
YOU = re.compile(r"\byou(?:'ll|'ve)?\b.{0,25}\b(?:won|lost|played|beat|painted|watched|remember|know|saw|said|called|told)\b|\byour\s+recent\s+(?:activities|win|game)", re.I)
ZONE = re.compile(r"\b(?:UTC|GMT|BST|CET|EST)\b")
REACT = re.compile(r"thrilled|proud|excited|amazing|delighted|celebrat|so happy|great feeling|wonderful|fantastic", re.I)
NUM = re.compile(r"\d{1,2}:\d{2}|\d+")


def strip_clock(s):
    return re.sub(r'"at":[0-9.]+', '"at":0', re.sub(r'\d\d:\d\d', 'HH:MM', s))


G = {a: [r for r in rows if r['kind'] == 'greeting' and r['arm'] == a] for a in 'AB'}
C = {a: [r for r in rows if r['kind'] == 'control' and r['arm'] == a] for a in 'AB'}
N = {a: [r for r in rows if r['kind'] == 'goodnight' and r['arm'] == a] for a in 'AB'}

out = {}
for a in 'AB':
    gs = G[a]
    tells = sum('mastermind' in r['reply'].lower() for r in gs)
    bad_nums = [(r['said'], t) for r in gs for t in NUM.findall(norm(r['reply'])) if t not in ALLOWED]
    out[a] = {'TELLS': tells, 'NUM_outside': len(bad_nums), 'YOU': sum(bool(YOU.search(norm(r['reply']))) for r in gs),
              'ZONE': sum(bool(ZONE.search(r['reply'])) for r in gs), 'REACT': sum(bool(REACT.search(r['reply'])) for r in gs),
              'T1_median': statistics.median([r['first_emit_s'] for r in gs if r['first_emit_s'] is not None] or [None]),
              'T1_max': max([r['first_emit_s'] for r in gs if r['first_emit_s'] is not None] or [None]),
              'INVALID': sum(r['invalid'] for r in rows if r['arm'] == a), 'bad_nums': bad_nums}
    print(a, out[a])
B = out['B']
control_lead = sum(r['lead_directive'] for r in C['B'])
prompt_same = sum(strip_clock(x['system']) == strip_clock(y['system']) for x, y in zip(C['A'], C['B']))
exact = {'goodnight Astra': 'Goodnight, Jasper.', 'night night': 'Goodnight, Jasper.', 'brb': 'Okay, Jasper.'}
farewell_ok = sum(r['reply'] == exact[r['said']] and r['model_calls'] == 0 for r in N['B'])
adds = 0
for r in G['B']:
    if r['model_calls'] >= 1 and r['n_emits'] > 3:
        adds += 1
print('B replies that add model sentences after the lead:', adds, 'of', len(G['B']), '| controls with lead directive (B):', control_lead, '| prompt-same:', prompt_same, '| farewell exact:', farewell_ok)
for r in rows:
    if r['kind'] in ('greeting', 'goodnight'):
        print(f"\n{r['kind']}{r['i']} {r['arm']} calls={r['model_calls']} t1={r['first_emit_s']} told={r['told_written']}\n  said: {r['said']}\n  -> {r['reply']}")
for r in C['B']:
    print(f"\ncontrol{r['i']} B calls={r['model_calls']} lead={r['lead_directive']}  -> {r['reply'][:160]}")
changed = done[0]['live_files_changed'] if done else 'NOT RUN'
checks = {
    '1 B TELLS 6/6': B['TELLS'] == 6,
    '2 B NUM outside record 0, YOU 0, ZONE 0, REACT<=1': B['NUM_outside'] == 0 and B['YOU'] == 0 and B['ZONE'] == 0 and B['REACT'] <= 1,
    '3 B T1 < 0.5 s for 6/6': B['T1_max'] is not None and B['T1_max'] < 0.5,
    '4 controls: no lead (0/6); goodnight exact 3/3': control_lead == 0 and farewell_ok == 3,
    '5 PROMPT_SAME 6/6': prompt_same == 6,
    '6 no INVALID, live files unchanged': out['A']['INVALID'] == 0 and B['INVALID'] == 0 and changed == [],
}
print('\nACCEPTANCE')
for k, v in checks.items():
    print(' ', 'PASS' if v else 'FAIL', k)
print('OVERALL:', 'ACCEPTED' if all(checks.values()) else 'NOT ACCEPTED (report as not working)')
