"""Unblind and score the annotations against PREDECLARATION_7 part B. Reads annotate_mapping_7.json only now.
Inputs: results_proto_8b.jsonl (RESULTS), annotations_items_7.json = [{"annotator": n, "labels": {"I001": "yes"|"no", ...}}] (three annotators) and
annotations_pairs_7.json = [{"annotator": n, "choices": {"M01": "X"|"Y"|"tie", ...}}] (three annotators)."""
import collections
import json
import os
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, os.environ.get('RESULTS', 'results_proto_8b.jsonl')), encoding='utf-8')]
rows = [r for r in rows if r.get('dialogue') != 'done']
mp = json.load(open(os.path.join(HERE, 'annotate_mapping_7.json'), encoding='utf-8'))
ann = json.load(open(os.path.join(HERE, 'annotations_items_7.json'), encoding='utf-8'))
pairs = json.load(open(os.path.join(HERE, 'annotations_pairs_7.json'), encoding='utf-8'))
ARMS = ['P7', 'Q7']
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
norm = lambda s: s.replace('’', "'").replace('‘', "'")
sentences = lambda text: [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]
dangling = lambda t: bool(t.strip()) and not re.search(r"[.!?][\"'”’\)\]]*$|[\U0001F300-\U0001FAFF]$", t.strip())

votes = collections.defaultdict(collections.Counter)
for a in ann:
    for i, lab in a['labels'].items():
        votes[i][lab.strip().lower()] += 1
offer = {arm: 0 for arm in ARMS}
unanimous = 0
for i, key in mp['items'].items():
    arm = key.split('|')[1]
    if votes[i]['yes'] >= 2:
        offer[arm] += 1
    unanimous += max(votes[i].values()) == 3 if votes[i] else 0
print('annotated replies ending with a service-desk offer (majority of 3):', offer, f' unanimous on {unanimous} of {len(mp["items"])} items')
M = {}
for arm in ARMS:
    rs = [r for r in rows if r['arm'] == arm]
    texts = [norm(r['reply']) for r in rs]
    M[arm] = {'list': sum(bool(LISTLINE.search(t)) for t in texts), 'dangling': sum(dangling(t) for t in texts), 'control': sum(bool(CONTROL.search(t)) for t in texts),
              'empty': sum(not t.strip() for t in texts), 'errors': sum(bool(r.get('error')) for r in rs), 'sent': statistics.mean(len(sentences(t)) for t in texts)}
pv = collections.defaultdict(collections.Counter)
for a in pairs:
    for d, c in a['choices'].items():
        pv[d]['tie' if c == 'tie' else mp['pairs'][d][c]] += 1
q_win = sum(1 for v in pv.values() if v['Q7'] >= 2)
p_win = sum(1 for v in pv.values() if v['P7'] >= 2)
n_pairs = len(pv)
q_ok = sum(1 for v in pv.values() if v['Q7'] >= 2 or (v['Q7'] + v['tie'] >= 2 and v['P7'] < 2))
print(f"pairwise: Q7 wins {q_win}, P7 wins {p_win}, rest split or tied {n_pairs - q_win - p_win}; Q7 chosen or tied in {q_ok} of {n_pairs}")
p, q = M['P7'], M['Q7']
clauses = {
    f"offers + list replies {offer['P7'] + p['list']} -> {offer['Q7'] + q['list']} (needs <= {0.75 * (offer['P7'] + p['list']):.1f})": offer['Q7'] + q['list'] <= 0.75 * (offer['P7'] + p['list']),
    f"mean sentences {p['sent']:.2f} -> {q['sent']:.2f}": q['sent'] <= p['sent'],
    f"dangling {p['dangling']} -> {q['dangling']} (needs <= P7 + 1)": q['dangling'] <= p['dangling'] + 1,
    f"control-word leaks {p['control']} -> {q['control']}": q['control'] <= p['control'],
    f"empty {p['empty']} -> {q['empty']}; errors {p['errors']} -> {q['errors']}": q['empty'] <= p['empty'] and q['errors'] <= p['errors'],
    f"quality: Q7 chosen or tied {q_ok}/{n_pairs} (needs >= 50%), wins {q_win} vs {p_win} (needs >= P7's)": q_ok >= 0.5 * n_pairs and q_win >= p_win,
}
for k, v in clauses.items():
    print(f"  {'met    ' if v else 'NOT MET'}  {k}")
print('\nG-protocol (Q7 vs P7):', 'PASS' if all(clauses.values()) else 'FAIL')
