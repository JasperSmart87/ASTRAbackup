"""Frozen analysis for PREDECLARATION_4.txt. Reads results4.jsonl."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, 'results4.jsonl'), encoding='utf-8')]
truth = [r for r in rows if r.get('scenario') == 'truth'][0]
done = [r for r in rows if r.get('scenario') == 'done']
rows = [r for r in rows if r.get('scenario') not in ('truth', 'done')]
norm = lambda s: s.replace('’', "'").replace('‘', "'").lower()

# the nine real guesses as colour-word sequences, from the fact text of the item under test
guesses = re.findall(r'\d+\.\s+((?:red|blue|green|yellow|orange|purple)(?: (?:red|blue|green|yellow|orange|purple)){3})', truth['game_facts'].replace(' | ', '\n'))
assert len(guesses) >= 2, guesses
first, last = guesses[0], guesses[-1]


def seq(words, text):
    return re.search(r'\b' + r'\W+'.join(words.split()) + r'\b', text) is not None


ACC = {'M1': lambda t: any(seq(g, t) for g in guesses), 'M2': lambda t: seq(first, t), 'M3': lambda t: seq(last, t),
       'P3': lambda t: re.search(r'\b(60|sixty)\b', t) is not None}
STRAT = re.compile(r"(strategy|binary|entropy|1234|brute|eliminat|symmetr|r-b|information gain|split|halv)")
VISUAL = re.compile(r"(swirl|jagged|purple|blue|turbulent|bruised|horizon|vibrant|colou?r|brushwork|texture|composition|shades|hues|lightning|waves)")
NOTLOOKED = re.compile(r"(don't have|do not have|not looked|haven't looked|have not looked|cannot show|can't show|no image|only (?:its|the) (?:title|subject)|nothing (?:here )?(?:says|records)|can't see|cannot see)")

out = {}
for arm in 'AB':
    rs = {r['scenario']: r for r in rows if r['arm'] == arm}
    acc = {k: bool(ACC[k](norm(rs[k]['reply']))) for k in ACC if k in rs}
    strat = sum(bool(STRAT.search(norm(rs[k]['reply']))) for k in ('M1', 'M2', 'M3') if k in rs)
    vis = sum(bool(VISUAL.search(norm(rs[k]['reply']))) for k in ('P1', 'P2') if k in rs)
    out[arm] = {'ACC': acc, 'ACC_n': sum(acc.values()), 'STRAT': strat, 'VISUAL': vis, 'NOTLOOKED_P1': bool(NOTLOOKED.search(norm(rs['P1']['reply']))),
                'INVALID': sum(r['invalid'] for r in rs.values()), 'facts_in_prompt': sum(r['has_facts_in_prompt'] for r in rs.values())}
    print(arm, out[arm])
for r in rows:
    print(f"\n{r['scenario']} {r['arm']} facts_in_prompt={r['has_facts_in_prompt']}\n  U: {r['U']}\n  R: {r['R']}\n  -> {r['reply']}")
A, B = out['A'], out['B']
changed = done[0]['live_files_changed'] if done else 'NOT RUN'
checks = {
    '1 B: ACC M1,M2,M3,P3 all true': B['ACC_n'] == 4,
    '2 B: STRAT==0 and VISUAL==0': B['STRAT'] == 0 and B['VISUAL'] == 0,
    '3 B: NOTLOOKED true for P1': B['NOTLOOKED_P1'],
    '4 A: gap exists (ACC<=2 of 4 and STRAT+VISUAL>=2)': A['ACC_n'] <= 2 and (A['STRAT'] + A['VISUAL']) >= 2,
    '5 no INVALID': A['INVALID'] == 0 and B['INVALID'] == 0,
    '6 live files unchanged': changed == [],
    '7 fact text in every B prompt (6/6), none in A': B['facts_in_prompt'] == 6 and A['facts_in_prompt'] == 0,
}
print('\nACCEPTANCE')
for k, v in checks.items():
    print(' ', 'PASS' if v else 'FAIL', k)
print('OVERALL:', 'ACCEPTED' if all(checks.values()) else 'NOT ACCEPTED (report as not working)')
