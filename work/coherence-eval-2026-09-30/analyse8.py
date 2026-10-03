"""Frozen analysis for PREDECLARATION_8 ('lately voice'). Usage: RESULTS=results_lately_8b.jsonl python analyse8.py
Arms L0 (the original directive and meaning), L1 (reworded directive), L2 (reworded directive + shorter meaning), the same prompts in each (lset_8.json: 12 real self-directed questions of his and
33 paraphrases in his register). Only prompts on which the model-facing lately block was built in EVERY arm are analysed (a greeting with something untold is answered by a code-composed lead
and never reaches the block).
Prints the deterministic metrics per arm and writes the blind annotation inputs: annotate_claims_8.json (one item per reply: the record the reply was given and the reply, shuffled over arms),
annotate_voice_8.json (L1 against L0 and L2 against L0 for each prompt, X/Y shuffled) and annotate_mapping_8.json (read only by score8.py)."""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_lately_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
ARMS = ['L0', 'L1', 'L2']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
# the artefacts of the original directive and meaning: the internal field name, the "with when" / "no reaction or ordering" list read back, the report opener
ECHO = re.compile(r"present\.|\blately\b|\bhere is what\b|without (?:ordering|adding)|no reaction|adding my own words|in the order (?:they|it) happened|\bwith when\b|newest first", re.I)
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
NUM = re.compile(r"\d{1,2}:\d{2}|\d+(?:\.\d+)?")
EMDASH = re.compile('—')


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def record_text(items):
    return '\n'.join(f"- {i.get('at')}: {i.get('what')} [{i.get('source')}]" for i in (items or []))


by = {}
for r in rows:
    by.setdefault(r['dialogue'], {})[r['arm']] = r
ok = sorted(d for d, a in by.items() if all(x in a for x in ARMS) and all(a[x].get('lately_items') for x in ARMS))
skipped = sorted(set(by) - set(ok))
print(f'prompts: {len(by)}; analysed (the lately block reached the model in every arm): {len(ok)}; skipped: {len(skipped)} {skipped}')


def metrics(arm):
    rs = [by[d][arm] for d in ok]
    texts = [norm(r['reply']) for r in rs]
    invented = 0
    for r in rs:
        known = set(NUM.findall(norm(record_text(r['lately_items']) + ' ' + r['user'])))
        invented += any(n not in known for n in NUM.findall(norm(r['reply'])))
    sc = [len(sentences(t)) for t in texts]
    return {'n': len(rs), 'echo_replies': sum(bool(ECHO.search(t)) for t in texts), 'invented_number_replies': invented, 'list_replies': sum(bool(LISTLINE.search(t)) for t in texts),
            'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts), 'empty': sum(not t.strip() for t in texts), 'errors': sum(bool(r.get('error')) for r in rs),
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0}


M = {a: metrics(a) for a in ARMS}
for a, m in M.items():
    print(a, m)
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
print('RUN VALID (<= 4 empty or errored replies per arm):', all(M[a]['empty'] + M[a]['errors'] <= 4 for a in ARMS))

rng = random.Random(20261003)
items = [{'key': f'{d}|{a}', 'record': record_text(by[d][a]['lately_items']), 'user': by[d][a]['user'], 'reply': by[d][a]['reply']} for d in ok for a in ARMS]
rng.shuffle(items)
mapping, out_items = {}, []
for i, it in enumerate(items, 1):
    mapping[f'C{i:03d}'] = it['key']
    out_items.append({'id': f'C{i:03d}', 'record': it['record'], 'user': it['user'], 'reply': it['reply']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_claims_8.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in ok:
    for k in ('L1', 'L2'):
        order = [k, 'L0']
        rng.shuffle(order)
        pid = f'{d}|{k}'
        pairs.append({'id': pid, 'record': record_text(by[d]['L0']['lately_items']), 'user': by[d]['L0']['user'], 'X': by[d][order[0]]['reply'], 'Y': by[d][order[1]]['reply']})
        pmap[pid] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_voice_8.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'claims': mapping, 'voice': pmap}, open(os.path.join(HERE, 'annotate_mapping_8.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} claim items, {len(pairs)} voice pairs')
