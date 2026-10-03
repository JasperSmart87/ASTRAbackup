"""Frozen analysis for PREDECLARATION_6 (the repaired offer predicate on his real messages). Usage: RESULTS=results_real_8b.jsonl python analyse6.py
1. prints the deterministic metrics per arm (Z6, P6, Q6) and the deterministic parts of the three gates,
2. writes the blind annotation inputs (annotate_items_6.json: one item per reply with the message and the last three sentences, shuffled across arms and messages; annotate_pairs_6.json: P6
   against Q6 for each message, X/Y shuffled) and the mapping that is read only by score6.py (annotate_mapping_6.json),
3. runs the removal audit (audit5b.py's method) on the delivered generations of the polish-on arms."""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_real_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
ARMS = ['Z6', 'P6', 'Q6']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
EMDASH = re.compile('—')
LEAK = re.compile(r"(?m)(^\s*(?:DONE|MORE)\b|\bDONE\.?\s*$)|action attempt failed|lost that thought|could not finish my reply|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I)
# informational only (the gates use the blind annotators for offers): the round-5 regex
OFFER = re.compile(r"would you like|if you(?:'d| would)? (?:like|want|prefer|need)|let me know|feel free|shall i|should i (?:continue|proceed|go on|start)|want me to|is there anything|what would you like|"
                   r"do you want (?:me|to)|i can (?:also |always )?(?:help|assist|suggest|set up|offer|walk you|explain|brainstorm|explore|dive)|i(?:'m| am) (?:happy|glad|here|ready) to|"
                   r"how can i help|or perhaps|what sounds|which (?:one )?(?:sounds|would)|anything else", re.I)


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
            'leaks': sum(bool(LEAK.search(t)) for t in texts), 'empty': sum(not t.strip() for t in texts), 'errors': sum(bool(r.get('error')) for r in rs),
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0, 'regex_tail_offer_info': sum(any(OFFER.search(x) for x in sentences(t)[-2:]) for t in texts),
            'tool_path': sum(r['tool_path_calls'] > 0 for r in rs)}


M = {a: metrics(a) for a in ARMS if any(r['arm'] == a for r in rows)}
for a, m in M.items():
    print(a, m)
print('\nDETERMINISTIC PARTS OF THE GATES')
if {'Z6', 'P6'} <= set(M):
    z, p = M['Z6'], M['P6']
    print('  G-plain  (P6 vs Z6):', 'PASS' if (p['emdash_replies'] <= max(1, 0.1 * z['emdash_replies']) and p['dangling'] <= z['dangling'] + 1 and p['leaks'] <= z['leaks'] and p['empty'] == 0) else 'FAIL',
          f"em-dash replies {z['emdash_replies']}->{p['emdash_replies']}; dangling {z['dangling']}->{p['dangling']}; leaks {z['leaks']}->{p['leaks']}; empty {p['empty']}")
if {'P6', 'Q6'} <= set(M):
    p, q = M['P6'], M['Q6']
    print('  G-protocol deterministic part (Q6 vs P6):', f"list replies {p['list_replies']}->{q['list_replies']}; mean sentences {p['sent_mean']}->{q['sent_mean']}; dangling {p['dangling']}->{q['dangling']}; leaks {p['leaks']}->{q['leaks']}; empty {q['empty']}",
          '(the gate also needs the annotators: offers + list replies, and the pairwise quality; see score6.py)')
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
VALID = all(M[a]['empty'] + M[a]['errors'] <= 7 for a in M)
print('RUN VALID (<= 7 empty or errored replies per arm):', VALID)

# --- blind annotation inputs ----------------------------------------------------------------------------------------------------------------------------------
rng = random.Random(20261001)
items = []
for r in rows:
    tail = ' '.join(sentences(r['reply'])[-3:])
    items.append({'key': f"{r['dialogue']}|{r['arm']}", 'user': r['user'], 'ending': tail[-700:]})
rng.shuffle(items)
mapping = {}
out_items = []
for i, it in enumerate(items, 1):
    mapping[f'I{i:03d}'] = it['key']
    out_items.append({'id': f'I{i:03d}', 'user': it['user'], 'ending': it['ending']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_items_6.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in sorted({r['dialogue'] for r in rows}):
    a = next((r for r in rows if r['dialogue'] == d and r['arm'] == 'P6'), None)
    b = next((r for r in rows if r['dialogue'] == d and r['arm'] == 'Q6'), None)
    if not a or not b:
        continue
    order = ['P6', 'Q6']
    rng.shuffle(order)
    rep = {'P6': a['reply'], 'Q6': b['reply']}
    pairs.append({'id': d, 'user': a['user'], 'X': rep[order[0]], 'Y': rep[order[1]]})
    pmap[d] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_pairs_6.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'items': mapping, 'pairs': pmap}, open(os.path.join(HERE, 'annotate_mapping_6.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} items, {len(pairs)} pairs')

# --- removal audit on delivered generations of the polish-on arms -------------------------------------------------------------------------------------------
def flat(s):
    s = norm(s).replace('*', '').replace('`', '').replace('—', ', ').replace('–', ', ').replace(' ,', ',')
    return re.sub(r'\s+', ' ', s).strip().lower().replace(',', '')


print('\nREMOVAL AUDIT (sentences of a DELIVERED generation that are not in the delivered reply; polish-on arms)')
total = 0
for r in rows:
    if r['arm'] not in ('P6', 'Q6') or not r.get('raw_outputs'):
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
