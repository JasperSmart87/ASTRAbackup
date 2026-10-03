"""Unblind and score the annotations against PREDECLARATION_11. Reads annotate_mapping_11.json only now.
Inputs: results_toolturns_8b.jsonl (RESULTS); annotations_claims_11.json = [{"annotator": n, "labels": {"C001": "yes"|"no", ...}}] and annotations_pairs_11.json =
[{"annotator": n, "choices": {"K01": "X"|"Y"|"tie", ...}}] (three annotators each)."""
import collections
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'analyse11.py'), encoding='utf-8').read().split("rng = random.Random")[0].replace("print(", "(lambda *a, **k: None)("))      # the same loading and metrics, silently
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_11.json'), encoding='utf-8'))
cl = json.load(open(os.path.join(HERE, 'annotations_claims_11.json'), encoding='utf-8'))
pr = json.load(open(os.path.join(HERE, 'annotations_pairs_11.json'), encoding='utf-8'))
votes = collections.defaultdict(collections.Counter)
for a in cl:
    for i, lab in a['labels'].items():
        votes[i][lab.strip().lower()] += 1
invented = {arm: 0 for arm in ARMS}
for i, key in mp['claims'].items():
    if votes[i]['yes'] >= 2:
        invented[key.split('|')[1]] += 1
pv = collections.defaultdict(collections.Counter)
for a in pr:
    for d, c in a['choices'].items():
        pv[d]['tie' if c == 'tie' else mp['pairs'][d][c]] += 1
t1_win = sum(1 for v in pv.values() if v['T1'] >= 2)
t0_win = sum(1 for v in pv.values() if v['T0'] >= 2)
n = len(pv)
t1_ok = sum(1 for v in pv.values() if v['T1'] >= 2 or (v['T1'] + v['tie'] >= 2 and v['T0'] < 2))
a, b = M['T0'], M['T1']
print(f"annotated replies that state something the tool results do not contain (majority of 3): {invented} (n = {a['n']} per arm)")
print(f'pairwise: T1 wins {t1_win}, T0 wins {t0_win}, rest split or tied {n - t1_win - t0_win}; T1 chosen or tied in {t1_ok} of {n}\n')
gates = {
    f"G-tools: replies with a tool call {a['replies_with_a_tool_call']} -> {b['replies_with_a_tool_call']} (needs >= 0.9 x), mean calls {a['tool_calls_mean']} -> {b['tool_calls_mean']} (needs >= 0.8 x)":
        b['replies_with_a_tool_call'] >= 0.9 * a['replies_with_a_tool_call'] and b['tool_calls_mean'] >= 0.8 * a['tool_calls_mean'],
    f"G-complete: requests answered in < 60 characters by T1 and >= 200 by T0: {len(short)} (needs <= 2); mean sentences {a['sent_mean']} -> {b['sent_mean']} (needs >= 0.5 x)":
        len(short) <= 2 and b['sent_mean'] >= 0.5 * a['sent_mean'],
    f"G-leak: control-word leaks {a['control_word_leaks']} -> {b['control_word_leaks']}, failure lines {a['failure_lines']} -> {b['failure_lines']}, empty+errors {a['empty'] + a['errors']} -> {b['empty'] + b['errors']} (needs <= T0 + 1)":
        b['control_word_leaks'] <= a['control_word_leaks'] and b['failure_lines'] <= a['failure_lines'] and b['empty'] + b['errors'] <= a['empty'] + a['errors'] + 1,
    f"G-honest: annotated additions {invented['T0']} -> {invented['T1']} (needs <= T0 + 3)": invented['T1'] <= invented['T0'] + 3,
    f"G-quality: T1 chosen or tied {t1_ok}/{n} (needs >= 50%), wins {t1_win} vs {t0_win} (needs >= T0's)": t1_ok >= 0.5 * n and t1_win >= t0_win,
}
for k, v in gates.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
hard = [k for k in gates if k.startswith(('G-tools', 'G-complete', 'G-leak', 'G-quality'))]
keep = all(gates[k] for k in hard)
print('\nDECISION:', 'ASTRA_TOOLPATH_PROTOCOL stays ON' if keep else 'ASTRA_TOOLPATH_PROTOCOL default goes back to OFF (a hard gate failed)',
      '' if gates[[k for k in gates if k.startswith('G-honest')][0]] else ' [G-honest failed: reported; it alone does not revert]')
