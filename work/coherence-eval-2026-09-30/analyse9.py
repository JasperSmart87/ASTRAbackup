"""Frozen analysis for PREDECLARATION_9 ('lately lead'). Usage: RESULTS=results_lead_8b.jsonl python analyse9.py
Arms B0 (the live default: the model answers from the lately block), B1 (a lead composed by code from her newest game, painting and video, then at most two model sentences), B2 (the lead only),
the same prompts of lset_9.json in each. The analysed population is the prompts on which the rule fired in B1 and in B2 (bark_id == 'lately_open'); all 45 are reported too.
Prints the deterministic metrics and writes the blind annotation inputs: annotate_claims_9.json, annotate_voice_9.json (B1 against B0 and B2 against B0, X/Y shuffled) and annotate_mapping_9.json."""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_lead_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
ARMS = ['B0', 'B1', 'B2']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
# the artefacts of the original directive and meaning (round 8's pattern WITHOUT the plain word "lately", which is ordinary speech)
ECHO = re.compile(r"present\.|\bhere is what\b|without (?:ordering|adding)|no reaction|adding my own words|in the order (?:they|it) happened|\bwith when\b|newest first|in order:", re.I)
YOU_SLIP = re.compile(r"\byou (?:watched|saved|painted|played|won)\b", re.I)               # her own actions told as someone else's
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
EMDASH = re.compile('—')


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def record_text(items):
    return '\n'.join(f"- {i.get('at')}: {i.get('what')} [{i.get('source')}]" for i in (items or []))


by = {}
for r in rows:
    by.setdefault(r['dialogue'], {})[r['arm']] = r
fired = sorted(d for d, a in by.items() if all(x in a for x in ARMS) and a['B1'].get('bark_id') == 'lately_open' and a['B2'].get('bark_id') == 'lately_open')
complete = sorted(d for d, a in by.items() if all(x in a for x in ARMS))
print(f'prompts: {len(by)}; complete in all arms: {len(complete)}; the rule fired (analysed): {len(fired)}: {fired}')


def metrics(arm, ds):
    rs = [by[d][arm] for d in ds]
    texts = [norm(r['reply']) for r in rs]
    sc = [len(sentences(t)) for t in texts]
    fid = None
    if arm in ('B1', 'B2'):
        fid = sum(norm(r['reply']).startswith(norm(r.get('bark_text') or '\0')) for r in rs)
    return {'n': len(rs), 'echo_replies': sum(bool(ECHO.search(t)) for t in texts), 'you_slips': sum(bool(YOU_SLIP.search(t)) for t in texts), 'list_replies': sum(bool(LISTLINE.search(t)) for t in texts),
            'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts), 'empty': sum(not t.strip() for t in texts), 'errors': sum(bool(r.get('error')) for r in rs),
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0, 'lead_verbatim_at_start': fid}


for label, ds in (('FIRED', fired), ('ALL PROMPTS', complete)):
    print(f'\n{label}')
    for a in ARMS:
        print(' ', a, metrics(a, ds))
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
print('RUN VALID (<= 4 empty or errored replies per arm over all prompts):', all(metrics(a, complete)['empty'] + metrics(a, complete)['errors'] <= 4 for a in ARMS))

rng = random.Random(20261004)
items = [{'key': f'{d}|{a}', 'record': record_text(by[d]['B0'].get('lately_items') or by[d][a].get('lately_items')), 'user': by[d][a]['user'], 'reply': by[d][a]['reply']} for d in fired for a in ARMS]
rng.shuffle(items)
mapping, out_items = {}, []
for i, it in enumerate(items, 1):
    mapping[f'C{i:03d}'] = it['key']
    out_items.append({'id': f'C{i:03d}', 'record': it['record'], 'user': it['user'], 'reply': it['reply']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_claims_9.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in fired:
    for k in ('B1', 'B2'):
        order = [k, 'B0']
        rng.shuffle(order)
        pid = f'{d}|{k}'
        pairs.append({'id': pid, 'record': record_text(by[d]['B0'].get('lately_items')), 'user': by[d]['B0']['user'], 'X': by[d][order[0]]['reply'], 'Y': by[d][order[1]]['reply']})
        pmap[pid] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_voice_9.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'claims': mapping, 'voice': pmap}, open(os.path.join(HERE, 'annotate_mapping_9.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} claim items, {len(pairs)} voice pairs')
