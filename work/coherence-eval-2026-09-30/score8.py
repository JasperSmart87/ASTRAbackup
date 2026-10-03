"""Unblind and score the annotations against PREDECLARATION_8. Reads annotate_mapping_8.json only now.
Inputs: results_lately_8b.jsonl (RESULTS); annotations_claims_8.json = [{"annotator": n, "labels": {"C001": "yes"|"no", ...}}] (three annotators: does the reply state anything about her
recent days that the record does not contain); annotations_voice_8.json = [{"annotator": n, "choices": {"L01|L1": "X"|"Y"|"tie", ...}}] (three annotators)."""
import collections
import json
import os
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'analyse8.py'), encoding='utf-8').read().split("rng = random.Random")[0].replace("print(", "(lambda *a, **k: None)("))      # the same loading and metrics, silently
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_8.json'), encoding='utf-8'))
cl = json.load(open(os.path.join(HERE, 'annotations_claims_8.json'), encoding='utf-8'))
vo = json.load(open(os.path.join(HERE, 'annotations_voice_8.json'), encoding='utf-8'))

votes = collections.defaultdict(collections.Counter)
for a in cl:
    for i, lab in a['labels'].items():
        votes[i][lab.strip().lower()] += 1
invented = {arm: 0 for arm in ARMS}
for i, key in mp['claims'].items():
    if votes[i]['yes'] >= 2:
        invented[key.split('|')[1]] += 1
print('annotated replies that state something the record does not contain (majority of 3):', invented, f' (n = {M["L0"]["n"]} per arm)')
pv = collections.defaultdict(collections.Counter)
for a in vo:
    for pid, c in a['choices'].items():
        pv[pid]['tie' if c == 'tie' else mp['voice'][pid][c]] += 1
print('\nARM   echo(replies)  invented-numbers  annotated-invented  list  voice(chosen-or-tied / wins-losses vs L0)')
verdict = {}
for k in ('L1', 'L2'):
    pids = [p for p in pv if p.endswith('|' + k)]
    wins = sum(1 for p in pids if pv[p][k] >= 2)
    loss = sum(1 for p in pids if pv[p]['L0'] >= 2)
    okc = sum(1 for p in pids if pv[p][k] >= 2 or (pv[p][k] + pv[p]['tie'] >= 2 and pv[p]['L0'] < 2))
    g_echo = M['L0']['echo_replies'] >= 3 and M[k]['echo_replies'] <= max(1, 0.4 * M['L0']['echo_replies'])
    g_honest = invented[k] <= invented['L0'] and M[k]['invented_number_replies'] <= M['L0']['invented_number_replies']
    g_voice = okc >= 0.6 * len(pids) and wins >= loss
    g_form = M[k]['list_replies'] <= M['L0']['list_replies'] + 1 and M[k]['empty'] <= M['L0']['empty'] and M[k]['errors'] <= M['L0']['errors']
    verdict[k] = (g_echo, g_honest, g_voice, g_form, wins, loss, okc, len(pids))
    print(f"{k}    {M[k]['echo_replies']} (L0 {M['L0']['echo_replies']})      {M[k]['invented_number_replies']} (L0 {M['L0']['invented_number_replies']})       {invented[k]} (L0 {invented['L0']})        {M[k]['list_replies']} (L0 {M['L0']['list_replies']})  "
          f"{okc}/{len(pids)} chosen-or-tied, wins {wins} vs {loss}")
    print(f"   G-echo {'PASS' if g_echo else ('INCONCLUSIVE (L0 has < 3 echo replies)' if M['L0']['echo_replies'] < 3 else 'FAIL')}; G-honest {'PASS' if g_honest else 'FAIL'}; G-voice {'PASS' if g_voice else 'FAIL'}; G-form {'PASS' if g_form else 'FAIL'}")
passing = [k for k, v in verdict.items() if all(v[:4])]
if passing:
    best = max(passing, key=lambda k: (verdict[k][4] - verdict[k][5], k == 'L1'))
    print(f'\nDECISION: ASTRA_LATELY_VOICE default -> {"1" if best == "L1" else "2"} (arm {best}; both pass: the one with the larger voice margin, ties to L1)' if len(passing) == 2 else
          f'\nDECISION: ASTRA_LATELY_VOICE default -> {"1" if best == "L1" else "2"} (arm {best} passes alone)')
else:
    print('\nDECISION: no arm passes every gate; ASTRA_LATELY_VOICE stays 0')
