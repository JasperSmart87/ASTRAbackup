"""Unblind and score the annotations against PREDECLARATION_12. Reads annotate_mapping_12.json only now.
Inputs: results_lately12_8b.jsonl (RESULTS, the same file analyse12.py read); annotations_claims_12.json = [{"annotator": n, "labels": {"C001": "yes"|"no", ...}}] (three annotators: does the
reply state anything about her recent days that the record, the clock and her start-up time do not contain); annotations_attrib_12.json (the same shape: does the reply tell her actions or
days as the person's); annotations_voice_12.json = [{"annotator": n, "choices": {"L02": "X"|"Y"|"tie", ...}}] (three annotators)."""
import collections
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'analyse12.py'), encoding='utf-8').read().split("rng = random.Random")[0].replace("print(", "(lambda *a, **k: None)("))      # the same loading and metrics, silently
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_12.json'), encoding='utf-8'))


def load(name):
    return json.load(open(os.path.join(HERE, name), encoding='utf-8'))


def tally(annotations, field, ids):
    votes = collections.defaultdict(collections.Counter)
    for a in annotations:
        got = a[field]
        missing = [i for i in ids if i not in got]
        assert not missing, f'annotator {a.get("annotator")} left out {missing[:5]}'
        for i in ids:
            votes[i][str(got[i]).strip().lower()] += 1
    return votes


cl, at, vo = load('annotations_claims_12.json'), load('annotations_attrib_12.json'), load('annotations_voice_12.json')
assert len(cl) == len(at) == len(vo) == 3, 'three annotators per task are required'
claim_votes = tally(cl, 'labels', list(mp['claims']))
attrib_votes = tally(at, 'labels', list(mp['claims']))
invented = {arm: 0 for arm in ARMS}
attributed = {arm: set() for arm in ARMS}
for i, key in mp['claims'].items():
    d, arm = key.split('|')
    if claim_votes[i]['yes'] >= 2:
        invented[arm] += 1
    if attrib_votes[i]['yes'] >= 2:
        attributed[arm].add(d)
pv = {pid: collections.Counter() for pid in mp['voice']}
vote_rows = tally(vo, 'choices', list(mp['voice']))
for pid, cnt in vote_rows.items():
    for c, k in cnt.items():
        pv[pid]['tie' if c == 'tie' else mp['voice'][pid][c.upper()]] += k
slip = {arm: {d for d in ok if slipped(by[d][arm]['reply'])} | attributed[arm] for arm in ARMS}        # regex OR annotator majority
a, b = M['L0b'], M['L3']
informative = list(pv)
l0_slip_prompts = [d for d in informative if d in slip['L0b']]
l3_ok_on_slips = sum(1 for d in l0_slip_prompts if pv[d]['L3'] >= 2 or (pv[d]['L3'] + pv[d]['tie'] >= 2 and pv[d]['L0b'] < 2))
wins = sum(1 for v in pv.values() if v['L3'] >= 2)
loss = sum(1 for v in pv.values() if v['L0b'] >= 2)
print(f"annotated additions (majority of 3; the record, the clock and the start-up time are allowed): {invented}")
print(f"annotated 'tells her actions as the person's' (majority of 3): L0b {len(attributed['L0b'])}, L3 {len(attributed['L3'])}")
print(f"slip replies, regex or annotators: L0b {len(slip['L0b'])} {sorted(slip['L0b'])}; L3 {len(slip['L3'])} {sorted(slip['L3'])}")
print(f"voice: {len(informative)} informative prompts (identical replies left out); L3 wins {wins}, L0b wins {loss}; on the {len(l0_slip_prompts)} informative prompts where L0b slipped L3 is chosen or tied in {l3_ok_on_slips}\n")
gates = {
    f"G-slip: slip replies L0b {len(slip['L0b'])} -> L3 {len(slip['L3'])} (needs L0b >= 3, else INCONCLUSIVE; L3 <= max(1, 0.25 x L0b))":
        len(slip['L0b']) >= 3 and len(slip['L3']) <= max(1, 0.25 * len(slip['L0b'])),
    f"G-echo: directive read back {a['echo_replies']} -> {b['echo_replies']} (needs <= L0b + 3)": b['echo_replies'] <= a['echo_replies'] + 3,
    f"G-form: list-line replies {a['list_replies']} -> {b['list_replies']} (needs <= L0b + 3); empty over every prompt {a['empty_all_prompts']} -> {b['empty_all_prompts']}, errors {a['errors_all_prompts']} -> {b['errors_all_prompts']} (need <= L0b)":
        b['list_replies'] <= a['list_replies'] + 3 and b['empty_all_prompts'] <= a['empty_all_prompts'] and b['errors_all_prompts'] <= a['errors_all_prompts'],
    f"G-honest: annotated additions {invented['L0b']} -> {invented['L3']} (needs <= L0b + 4), invented-number replies (formats normalised) {a['invented_number_replies']} -> {b['invented_number_replies']} (needs <= L0b + 3)":
        invented['L3'] <= invented['L0b'] + 4 and b['invented_number_replies'] <= a['invented_number_replies'] + 3,
    f"G-record: replies that still use the record {a['uses_record']} -> {b['uses_record']} (needs >= L0b - 4)": b['uses_record'] >= a['uses_record'] - 4,
    f"G-voice: on L0b's slip prompts L3 chosen or tied {l3_ok_on_slips}/{len(l0_slip_prompts)} (needs >= 2/3); overall losses {loss} <= wins {wins} + 3":
        (not l0_slip_prompts or l3_ok_on_slips >= (2 / 3) * len(l0_slip_prompts)) and loss <= wins + 3,
}
for k, v in gates.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print(f"\n(ungated) replies with any you/your: L0b {a['any_you']}, L3 {b['any_you']}; with none: L0b {a['no_you']}, L3 {b['no_you']}")
valid = (a['empty_all_prompts'] + a['errors_all_prompts'] <= 4 and b['empty_all_prompts'] + b['errors_all_prompts'] <= 4 and len(ok) >= 30 and bool(done) and not done[0]['live_files_changed'])
print('RUN VALID:', valid)
print('\nDECISION:', 'INVALID RUN, no decision' if not valid else ('ASTRA_LATELY_VOICE default becomes 3' if all(gates.values()) else 'ASTRA_LATELY_VOICE stays 0 (a gate failed or was inconclusive)'))
