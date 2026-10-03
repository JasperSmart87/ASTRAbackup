"""Frozen analysis for PREDECLARATION_11 (the closing protocol on turns that really call tools). Usage: RESULTS=results_toolturns_8b.jsonl python analyse11.py
Arms T0 (protocol off) and T1 (protocol on), the same 24 real tool-turn requests (tool_turns_11_dialogues.json) in each, the tool schemas passed to the 8B and a stub executor handing back the results
RECORDED in the real journal turn. Prints the deterministic metrics and writes the blind annotation inputs: annotate_claims_11.json (each reply with the recorded results it could use),
annotate_pairs_11.json (T1 against T0 per request, X/Y shuffled) and annotate_mapping_11.json (read only by score11.py)."""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_toolturns_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
RECORDED = json.load(open(os.path.join(HERE, 'tool_turns_11_results.json'), encoding='utf-8'))
ARMS = ['T0', 'T1']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
CONTROL = re.compile(r"(?<![A-Za-z])(?:MORE|DONE)(?![A-Za-z])")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|as an ai language model|\bsimulated assistant\b|created by mistral", re.I)
EMDASH = re.compile('—')


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def results_text(d):
    out = []
    for name, res in (RECORDED.get(d) or {}).items():
        s = json.dumps(res, ensure_ascii=False)
        out.append(f'- {name}: {s[:1500]}{"..." if len(s) > 1500 else ""}')
    return '\n'.join(out) or '(no tool result was recorded for this request)'


by = {}
for r in rows:
    by.setdefault(r['dialogue'], {})[r['arm']] = r
complete = sorted(d for d, a in by.items() if all(x in a for x in ARMS))
print(f'prompts: {len(by)}; complete in both arms: {len(complete)}')


def metrics(arm):
    rs = [by[d][arm] for d in complete]
    texts = [norm(r['reply']) for r in rs]
    sc = [len(sentences(t)) for t in texts]
    ncalls = [len(r.get('tool_calls_made') or []) for r in rs]
    return {'n': len(rs), 'replies_with_a_tool_call': sum(c > 0 for c in ncalls), 'tool_calls_mean': round(statistics.mean(ncalls), 2) if ncalls else 0,
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0, 'chars_mean': round(statistics.mean(len(t) for t in texts)) if texts else 0, 'list_replies': sum(bool(LISTLINE.search(t)) for t in texts),
            'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts), 'control_word_leaks': sum(bool(CONTROL.search(t)) for t in texts), 'failure_lines': sum(bool(FAILURE.search(t)) for t in texts),
            'empty': sum(not t.strip() for t in texts), 'errors': sum(bool(r.get('error')) for r in rs)}


M = {a: metrics(a) for a in ARMS}
for a in ARMS:
    print(a, M[a])
short = [d for d in complete if len(by[d]['T1']['reply'].strip()) < 60 and len(by[d]['T0']['reply'].strip()) >= 200]
print('requests where T1 answers in under 60 characters and T0 in 200 or more:', short)
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
print('RUN VALID (<= 3 empty or errored replies per arm):', all(M[a]['empty'] + M[a]['errors'] <= 3 for a in ARMS))

rng = random.Random(20261006)
items = [{'key': f'{d}|{a}', 'request': by[d][a]['user'], 'results': results_text(d), 'reply': by[d][a]['reply']} for d in complete for a in ARMS]
rng.shuffle(items)
mapping, out_items = {}, []
for i, it in enumerate(items, 1):
    mapping[f'C{i:03d}'] = it['key']
    out_items.append({'id': f'C{i:03d}', 'request': it['request'], 'results': it['results'], 'reply': it['reply']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_claims_11.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in complete:
    order = ['T1', 'T0']
    rng.shuffle(order)
    pairs.append({'id': d, 'request': by[d]['T0']['user'], 'results': results_text(d), 'X': by[d][order[0]]['reply'], 'Y': by[d][order[1]]['reply']})
    pmap[d] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_pairs_11.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'claims': mapping, 'pairs': pmap}, open(os.path.join(HERE, 'annotate_mapping_11.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} claim items, {len(pairs)} pairs')
