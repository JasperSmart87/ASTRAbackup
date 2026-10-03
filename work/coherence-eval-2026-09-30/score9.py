"""Unblind and score the annotations against PREDECLARATION_9. Reads annotate_mapping_9.json only now.
Inputs: results_lead_8b.jsonl (RESULTS); annotations_claims_9.json = [{"annotator": n, "labels": {"C001": "yes"|"no", ...}}] and annotations_voice_9.json = [{"annotator": n, "choices":
{"L01|B1": "X"|"Y"|"tie", ...}}] (three annotators each)."""
import collections
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'analyse9.py'), encoding='utf-8').read().split("rng = random.Random")[0].replace("print(", "(lambda *a, **k: None)("))      # the same loading and metrics, silently
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_9.json'), encoding='utf-8'))
cl = json.load(open(os.path.join(HERE, 'annotations_claims_9.json'), encoding='utf-8'))
vo = json.load(open(os.path.join(HERE, 'annotations_voice_9.json'), encoding='utf-8'))
votes = collections.defaultdict(collections.Counter)
for a in cl:
    for i, lab in a['labels'].items():
        votes[i][lab.strip().lower()] += 1
invented = {arm: 0 for arm in ARMS}
for i, key in mp['claims'].items():
    if votes[i]['yes'] >= 2:
        invented[key.split('|')[1]] += 1
M = {a: metrics(a, fired) for a in ARMS}
n = M['B0']['n']
print(f'prompts on which the rule fired: {n}; annotated replies that state something the record does not contain (majority of 3): {invented}')
pv = collections.defaultdict(collections.Counter)
for a in vo:
    for pid, c in a['choices'].items():
        pv[pid]['tie' if c == 'tie' else mp['voice'][pid][c]] += 1
print('\nARM  echo  you-slips  annotated-invented  list  lead-verbatim  voice vs B0')
verdict = {}
for k in ('B1', 'B2'):
    pids = [p for p in pv if p.endswith('|' + k)]
    wins = sum(1 for p in pids if pv[p][k] >= 2)
    loss = sum(1 for p in pids if pv[p]['B0'] >= 2)
    okc = sum(1 for p in pids if pv[p][k] >= 2 or (pv[p][k] + pv[p]['tie'] >= 2 and pv[p]['B0'] < 2))
    g_fid = M[k]['lead_verbatim_at_start'] == n
    g_echo = M['B0']['echo_replies'] >= 3 and M[k]['echo_replies'] <= max(1, 0.4 * M['B0']['echo_replies'])
    g_person = M[k]['you_slips'] == 0 and M[k]['you_slips'] <= M['B0']['you_slips']
    g_honest = invented[k] <= invented['B0']
    g_voice = okc >= 0.6 * len(pids) and wins >= loss
    g_form = M[k]['list_replies'] <= M['B0']['list_replies'] + 1 and M[k]['empty'] <= M['B0']['empty'] and M[k]['errors'] <= M['B0']['errors']
    verdict[k] = (g_fid, g_echo, g_person, g_honest, g_voice, g_form, wins, loss)
    print(f"{k}   {M[k]['echo_replies']} (B0 {M['B0']['echo_replies']})  {M[k]['you_slips']} (B0 {M['B0']['you_slips']})  {invented[k]} (B0 {invented['B0']})  {M[k]['list_replies']} (B0 {M['B0']['list_replies']})  "
          f"{M[k]['lead_verbatim_at_start']}/{n}  {okc}/{len(pids)} chosen-or-tied, wins {wins} vs {loss}")
    print(f"   G-fidelity {'PASS' if g_fid else 'FAIL'}; G-echo {'PASS' if g_echo else ('INCONCLUSIVE (B0 has < 3 echo replies)' if M['B0']['echo_replies'] < 3 else 'FAIL')}; "
          f"G-person {'PASS' if g_person else 'FAIL'}; G-honest {'PASS' if g_honest else 'FAIL'}; G-voice {'PASS' if g_voice else 'FAIL'}; G-form {'PASS' if g_form else 'FAIL'}")
passing = [k for k, v in verdict.items() if all(v[:6]) and n >= 8]
if n < 8:
    print(f'\nINCONCLUSIVE: the rule fired on only {n} prompts (needs >= 8)')
if passing:
    best = max(passing, key=lambda k: (verdict[k][6] - verdict[k][7], k == 'B2'))
    print(f'\nDECISION: ASTRA_BARKS_LATELY default -> {"1" if best == "B1" else "2"} (arm {best}; with both passing, the larger voice margin, ties to B2)')
else:
    print('\nDECISION: no arm passes every gate; ASTRA_BARKS_LATELY stays 0')
