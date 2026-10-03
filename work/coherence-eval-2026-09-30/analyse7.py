"""Frozen analysis for PREDECLARATION_7 part B (the closing protocol, re-run after the MORE fix, on the same 69 real messages). Usage: RESULTS=results_proto_8b.jsonl python analyse7.py
Arms: P7 (the dash half of the polish on, offers half off, no protocol) and Q7 (P7 + the protocol sentence on the tool-reply path).
1. prints the deterministic metrics per arm and the deterministic clauses of the protocol gate,
2. writes the blind annotation inputs: annotate_items_7.json (one item per reply: the message and the last three sentences, shuffled over both arms), annotate_pairs_7.json (P7 against Q7
   per message, X/Y shuffled) and annotate_mapping_7.json (read only by score7.py),
3. prints the removal audit for the polish-on arms (the offers half is off, so only DONE/MORE tokens and cut-off drafts are expected)."""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_proto_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
ARMS = ['P7', 'Q7']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
EMDASH = re.compile('—')
# control words: the UPPER-CASE protocol tokens as a word of their own (round 6's regex was case-insensitive and counted the word "done" in "this request is done.")
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|as an ai language model|\bsimulated assistant\b|created by mistral", re.I)


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def dangling(text):
    t = text.strip()
    return bool(t) and not re.search(r"[.!?][\"'”’\)\]]*$|[\U0001F300-\U0001FAFF]$", t)


def metrics(arm):
    rs = [r for r in rows if r['arm'] == arm]
    texts = [norm(r['reply']) for r in rs]
    sc = [len(sentences(t)) for t in texts]
    return {'n': len(rs), 'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts), 'list_replies': sum(bool(LISTLINE.search(t)) for t in texts), 'dangling': sum(dangling(t) for t in texts),
            'control_word_leaks': sum(bool(CONTROL.search(t)) for t in texts), 'failure_lines': sum(bool(FAILURE.search(t)) for t in texts), 'empty': sum(not t.strip() for t in texts),
            'errors': sum(bool(r.get('error')) for r in rs), 'sent_mean': round(statistics.mean(sc), 2) if sc else 0, 'tool_path': sum(r['tool_path_calls'] > 0 for r in rs)}


M = {a: metrics(a) for a in ARMS if any(r['arm'] == a for r in rows)}
for a, m in M.items():
    print(a, m)
print('\nDETERMINISTIC CLAUSES OF THE PROTOCOL GATE (Q7 vs P7)')
if {'P7', 'Q7'} <= set(M):
    p, q = M['P7'], M['Q7']
    clauses = {'dangling Q7 <= P7 + 1': q['dangling'] <= p['dangling'] + 1, 'control-word leaks Q7 <= P7': q['control_word_leaks'] <= p['control_word_leaks'],
               'failure lines Q7 <= P7': q['failure_lines'] <= p['failure_lines'], 'empty Q7 <= P7': q['empty'] <= p['empty'], 'errors Q7 <= P7': q['errors'] <= p['errors'],
               'mean sentences Q7 <= P7': q['sent_mean'] <= p['sent_mean']}
    for k, v in clauses.items():
        print(f"  {k}: {'met' if v else 'NOT MET'}")
    print(f"  (list replies {p['list_replies']} -> {q['list_replies']}, dangling {p['dangling']} -> {q['dangling']}, control-word leaks {p['control_word_leaks']} -> {q['control_word_leaks']}; "
          'the offers + lists clause and the quality clause need the annotators: score7.py)')
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
print('RUN VALID (<= 7 empty or errored replies per arm):', all(M[a]['empty'] + M[a]['errors'] <= 7 for a in M))

# --- blind annotation inputs ---------------------------------------------------------------------------------------------------------------------------------
rng = random.Random(20261002)
items = [{'key': f"{r['dialogue']}|{r['arm']}", 'user': r['user'], 'ending': ' '.join(sentences(r['reply'])[-3:])[-700:]} for r in rows]
rng.shuffle(items)
mapping, out_items = {}, []
for i, it in enumerate(items, 1):
    mapping[f'I{i:03d}'] = it['key']
    out_items.append({'id': f'I{i:03d}', 'user': it['user'], 'ending': it['ending']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_items_7.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in sorted({r['dialogue'] for r in rows}):
    a = next((r for r in rows if r['dialogue'] == d and r['arm'] == 'P7'), None)
    b = next((r for r in rows if r['dialogue'] == d and r['arm'] == 'Q7'), None)
    if not a or not b:
        continue
    order = ['P7', 'Q7']
    rng.shuffle(order)
    rep = {'P7': a['reply'], 'Q7': b['reply']}
    pairs.append({'id': d, 'user': a['user'], 'X': rep[order[0]], 'Y': rep[order[1]]})
    pmap[d] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_pairs_7.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'items': mapping, 'pairs': pmap}, open(os.path.join(HERE, 'annotate_mapping_7.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} items, {len(pairs)} pairs')


def flat(s):
    s = norm(s).replace('*', '').replace('`', '').replace('—', ', ').replace('–', ', ').replace(' ,', ',')
    return re.sub(r'\s+', ' ', s).strip().lower().replace(',', '')


print('\nREMOVAL AUDIT (sentences of a DELIVERED generation that are not in the delivered reply)')
total = 0
for r in rows:
    if not r.get('raw_outputs'):
        continue
    delivered = flat(r['reply'])
    for i, raw in enumerate(r['raw_outputs']):
        raw = re.sub(r'(?m)^\s*(?:MORE|DONE)\b\.?\s*$', '', raw)
        raw = re.sub(r'^\s*(?:MORE|DONE)\b[:.\-\s]*', '', raw).strip()
        sents = [s for s in sentences(raw) if flat(s)]
        if not sents:
            continue
        present = [flat(s) in delivered for s in sents]
        if sum(present) < 0.6 * len(sents):
            continue
        for s, ok in zip(sents, present):
            if not ok:
                total += 1
                print(f"  {r['arm']} {r['dialogue']} (raw {i + 1} of {len(r['raw_outputs'])}) REMOVED: {s}")
print(f'  total: {total}')
