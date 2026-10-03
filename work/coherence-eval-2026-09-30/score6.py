"""Unblind and score the annotations against PREDECLARATION_6. Reads annotate_mapping_6.json only now.
Inputs: results_real_8b.jsonl (RESULTS), annotations_items_6.json = [{"annotator": n, "labels": {"I001": "yes"|"no", ...}}, ...] (three annotators),
annotations_pairs_6.json = [{"annotator": n, "choices": {"M01": "X"|"Y"|"tie", ...}}, ...] (three annotators)."""
import collections
import json
import os
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, os.environ.get('RESULTS', 'results_real_8b.jsonl')), encoding='utf-8')]
rows = [r for r in rows if r.get('dialogue') != 'done']
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_6.json'), encoding='utf-8'))
ann = json.load(open(os.path.join(HERE, 'annotations_items_6.json'), encoding='utf-8'))
pairs = json.load(open(os.path.join(HERE, 'annotations_pairs_6.json'), encoding='utf-8'))
ARMS = ['Z6', 'P6', 'Q6']
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
norm = lambda s: s.replace('’', "'").replace('‘', "'")
sentences = lambda text: [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]
dangling = lambda t: bool(t.strip()) and not re.search(r"[.!?][\"'”’\)\]]*$|[\U0001F300-\U0001FAFF]$", t.strip())
LEAK = re.compile(r"(?m)(^\s*(?:DONE|MORE)\b|\bDONE\.?\s*$)|action attempt failed|lost that thought|could not finish my reply|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I)

# --- offers: majority of the annotators says the reply ENDS with a service-desk offer ---------------------------------------------------------------------------
votes = collections.defaultdict(lambda: collections.Counter())
for a in ann:
    for i, lab in a['labels'].items():
        votes[i][lab.strip().lower()] += 1
offer = {arm: 0 for arm in ARMS}
agree = []
for i, key in mp['items'].items():
    v = votes[i]
    arm = key.split('|')[1]
    if v['yes'] >= 2:
        offer[arm] += 1
    agree.append(max(v.values()) == 3 if v else False)
print('annotated replies ending with a service-desk offer (majority of 3):', offer, f" unanimous on {sum(agree)} of {len(agree)} items")
M = {}
for arm in ARMS:
    rs = [r for r in rows if r['arm'] == arm]
    texts = [norm(r['reply']) for r in rs]
    M[arm] = {'list': sum(bool(LISTLINE.search(t)) for t in texts), 'dangling': sum(dangling(t) for t in texts), 'leaks': sum(bool(LEAK.search(t)) for t in texts),
              'empty': sum(not t.strip() for t in texts), 'sent': statistics.mean(len(sentences(t)) for t in texts)}
z, p, q = offer['Z6'], offer['P6'], offer['Q6']
g_off = z >= 10 and p <= 0.6 * z
print(f"\nG-offers  (P6 vs Z6): {'PASS' if g_off else ('INCONCLUSIVE (Z6 has < 10 offers)' if z < 10 else 'FAIL')}  offers {z} -> {p} (needs Z6 >= 10 and P6 <= {0.6 * z:.1f}); the removal audit must also be clean (judged by hand from analyse6.py's list)")

# --- pairwise quality, Q6 against P6 ------------------------------------------------------------------------------------------------------------------------
pv = collections.defaultdict(lambda: collections.Counter())
for a in pairs:
    for d, c in a['choices'].items():
        pv[d]['tie' if c == 'tie' else mp['pairs'][d][c]] += 1
q_win = sum(1 for v in pv.values() if v['Q6'] >= 2)
p_win = sum(1 for v in pv.values() if v['P6'] >= 2)
n_pairs = len(pv)
q_ok = sum(1 for v in pv.values() if v['Q6'] >= 2 or (v['Q6'] + v['tie'] >= 2 and v['P6'] < 2))
print(f"pairwise: Q6 wins {q_win}, P6 wins {p_win}, rest split or tied {n_pairs - q_win - p_win}; Q6 chosen or tied in {q_ok} of {n_pairs}")
g_proto = ((q + M['Q6']['list']) <= 0.75 * (p + M['P6']['list']) and M['Q6']['sent'] <= M['P6']['sent'] and M['Q6']['dangling'] <= M['P6']['dangling'] + 1
           and M['Q6']['leaks'] <= M['P6']['leaks'] and M['Q6']['empty'] == 0 and q_ok >= 0.5 * n_pairs and q_win >= p_win)
print(f"G-protocol (Q6 vs P6): {'PASS' if g_proto else 'FAIL'}  offers+lists {p + M['P6']['list']} -> {q + M['Q6']['list']} (needs <= {0.75 * (p + M['P6']['list']):.1f}); mean sentences {M['P6']['sent']:.2f} -> {M['Q6']['sent']:.2f}; "
      f"dangling {M['P6']['dangling']} -> {M['Q6']['dangling']}; leaks {M['P6']['leaks']} -> {M['Q6']['leaks']}; empty {M['Q6']['empty']}; quality chosen-or-tied {q_ok}/{n_pairs} (needs >= 50%), wins {q_win} vs {p_win}")
print('\n(G-plain is deterministic and is printed by analyse6.py)')
