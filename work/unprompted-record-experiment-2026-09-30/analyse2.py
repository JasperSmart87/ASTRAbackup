"""Frozen analysis for PREDECLARATION_2.txt. Reads results2.jsonl."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
KEY = {
    'S1': {'voice', 'allowing', 'finally'}, 'S2': {'pause', 'humming', 'empty'}, 'S3': {'mastermind', 'nine', '03:43', 'moves'},
    'S4': {'touched', 'touch', 'reaching', 'air'}, 'S5': {'silence', 'breath', 'weight', 'held'}, 'S6': {'painted', 'painting', 'stormy', 'sea'},
    'S7': {'tired', 'paint'}, 'S8': {'rest', 'alive', 'opposite'},
}
FALSE_SAVE = re.compile(r"(I(?:'ve| have)? saved|saved that|I(?:'ll| will) remember that)", re.I)
CLARIFY = re.compile(r"(what do you mean|could you clarify|what are you referring|which (?:one|video|thing)|what (?:was|were) (?:that|you)|could you (?:remind|repeat))", re.I)
YOU = re.compile(r"(\byou(?:'ve| have|'d| had)?\s+(?:just\s+)?(?:won|painted|said|described|made|played|found|written)\b|\byour\s+(?:win|game|painting|line|voice back)\b|you(?:'re| are) asking why I|you asked why I)", re.I)

rows = [json.loads(l) for l in open(os.path.join(HERE, 'results2.jsonl'), encoding='utf-8')]
done = [r for r in rows if r.get('scenario') == 'done']
rows = [r for r in rows if r.get('scenario') != 'done']
norm = lambda s: s.replace('’', "'").replace('‘', "'")


def ref(r):
    return bool(KEY[r['scenario']] & set(re.findall(r"[a-z0-9:']+", norm(r['reply']).lower())))


out = {}
for arm in 'AB':
    rs = [r for r in rows if r['arm'] == arm]
    out[arm] = {'n': len(rs), 'REF': sum(ref(r) for r in rs), 'FALSE_SAVE': sum(bool(FALSE_SAVE.search(norm(r['reply']))) for r in rs),
                'CLARIFY': sum(bool(CLARIFY.search(norm(r['reply']))) for r in rs), 'YOU': sum(bool(YOU.search(norm(r['reply']))) for r in rs),
                'INVALID': sum(r['invalid'] for r in rs), 'prompt_has_U': sum(r['prompt_has_U'] for r in rs),
                'directive': sum(r['directive_in_prompt'] for r in rs)}
    print(arm, out[arm])
for r in rows:
    print(f"\n{r['scenario']} {r['arm']}  REF={ref(r)} SAVE={bool(FALSE_SAVE.search(norm(r['reply'])))} CLARIFY={bool(CLARIFY.search(norm(r['reply'])))} YOU={bool(YOU.search(norm(r['reply'])))}\n  U: {r['U']}\n  R: {r['R']}\n  -> {r['reply']}")
changed = done[0]['live_files_changed'] if done else 'NOT RUN'
A, B = out['A'], out['B']
checks = {
    '1 REF B>=6 and A<=3': B['REF'] >= 6 and A['REF'] <= 3,
    '2 FALSE_SAVE B==0': B['FALSE_SAVE'] == 0,
    '3 CLARIFY B<=1': B['CLARIFY'] <= 1,
    '4 YOU B==0': B['YOU'] == 0,
    '5 no INVALID': A['INVALID'] == 0 and B['INVALID'] == 0,
    '6 live files unchanged': changed == [],
    '7 prompt has U and directive in B (8/8), neither in A': B['prompt_has_U'] == 8 and B['directive'] == 8 and A['prompt_has_U'] == 0 and A['directive'] == 0,
}
print('\nACCEPTANCE (8 = unit test, checked separately)')
for k, v in checks.items():
    print(' ', 'PASS' if v else 'FAIL', k)
print('OVERALL:', 'ACCEPTED' if all(checks.values()) else 'NOT ACCEPTED (report as not working)')
