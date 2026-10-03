"""Frozen analysis for PREDECLARATION_12 (whose records: the original lately directive plus one sentence). Usage: RESULTS=results_lately12_8b.jsonl python analyse12.py
Arms L0b (the live directive) and L3 (ASTRA_LATELY_VOICE=3: the same directive plus "These are records of what you did, not of what the person asking did: say 'I' for them, never 'you'."), the same 45
prompts in each (lset_8.json). A prompt is analysed only if the lately directive was really SHOWN to the model (run.py stores directive_shown): L0b's is the original and does not contain the
sentence, L3's does; no greeting lead (bark) took the turn in either arm. Prints the deterministic metrics and writes the blind annotation inputs: annotate_claims_12.json (does the reply state
something the record does not contain), annotate_attrib_12.json (does it tell her actions as the person's), annotate_voice_12.json (L3 against L0b, X/Y shuffled, identical replies left out)
and annotate_mapping_12.json (read only by score12.py)."""
import json
import os
import random
import re
import statistics
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_lately12_8b.jsonl')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r.get('dialogue') == 'done']
rows = [r for r in rows if r.get('dialogue') != 'done']
ARMS = ['L0b', 'L3']
V3_TAIL = "say 'I' for them, never 'you'"
norm = lambda s: s.replace('’', "'").replace('‘', "'")
# her own actions told to the person as his: "you" + the verbs of the record (validated on RESULT_SUMMARY_8's replies: 7 of 45 in L0, 0 in L1, 0 in L2)
SLIP = re.compile(r"\b[Yy]ou(?:'ve| have)?\s+(?:just |also |then |later |even |still |only |recently )?(?:watched|saved|painted|played|won|lost|stopped|rested|started|finished|drew|opened|cooled)\b")
# the broad form (added after the independent review): what she SAID or NAMED or did not do, told as his; the records framed as being about him
SLIP2 = re.compile(r"\b[Yy]ou(?:'ve| have)?\s+(?:just |also |then |later |even |still |only |recently )?(?:said|named|gave|replied|told|mentioned|did not|didn't|made|saw|chose|selected|picked)\b")
FRAME = re.compile(r"\brecords?\s+(?:show\s+)?(?:about|of|from|on)\s+(?:you|your)\b|\bfrom your (?:morning|day|days|week)\b|\brecord of you\b", re.I)
# the directive read back (the bare word "lately" is not in it; "present." only as "present.lately"; V3's own words are in it)
ECHO = re.compile(r"present\.lately|\bhere(?: is|'s) what\b|without (?:ordering|adding)|no reaction,? (?:or )?(?:reason|ordering)|adding my own words|in the order (?:they|it) happened|\bwith when\b|newest first"
                  r"|never ['\"]?you|say ['\"]?I\b|person asking|records of what you did", re.I)
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
NUM = re.compile(r"\d{1,2}:\d{2}|\d+(?:\.\d+)?")
EMDASH = re.compile('—')
YOU = re.compile(r"\byou(?:r|rs|'re|'ve|'d|'ll)?\b", re.I)
KEYWORDS = re.compile(r"mastermind|sokoban|chess|checkers|hangman|wordle|\bgame\b|painting|painted|canvas|\bvideo\b|watched|\bheat\b|\bhot\b|temperature|cool", re.I)


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def slipped(text):
    """The broad slip: any sentence not ending in a question mark that matches SLIP, SLIP2 or FRAME."""
    for s in sentences(text):
        if s.endswith('?'):
            continue
        if SLIP.search(s) or SLIP2.search(s) or FRAME.search(s):
            return True
    return False


def canon_numbers(text):
    """Numbers in a text with the formats that are not claims normalised: the year, a UTC offset, 12-hour times as 24-hour, leading zeros."""
    t = norm(text)
    t = re.sub(r"UTC\s*[+-]\s*\d{1,2}(?::\d{2})?", ' ', t)
    t = re.sub(r"\b20\d\d\b", ' ', t)

    def to24(m):
        h, mi, ap = int(m.group(1)), m.group(2), m.group(3).lower()
        h = (h % 12) + (12 if ap == 'p' else 0)
        return f'{h}:{mi}'
    t = re.sub(r"\b(\d{1,2}):(\d{2})\s*([AaPp])\.?[Mm]\.?", to24, t)
    out = set()
    for n in NUM.findall(t):
        if ':' in n:
            h, mi = n.split(':')
            out.add(f'{int(h)}:{mi}')
        else:
            out.add(str(int(float(n))) if float(n) == int(float(n)) else n)
    return out


def record_text(items):
    return '\n'.join(f"- {i.get('at')}: {i.get('what')} [{i.get('source')}]" for i in (items or []))


def uses_record(reply, items):
    """The reply mentions something from the record: the first three words of a quoted title, a number from the record, or a record keyword (game, painting, video, heat ...)."""
    t = norm(reply).lower()
    for i in items or []:
        what = norm(i.get('what') or '')
        m = re.search(r"'([^']{4,}?)'", what)
        if m and ' '.join(m.group(1).lower().split()[:3]) in t:
            return True
    known = set()
    for i in items or []:
        known |= canon_numbers(f"{i.get('at')} {i.get('what')}")
    if {n for n in canon_numbers(reply) if n in known and (':' in n or len(n) >= 2)}:
        return True
    return bool(KEYWORDS.search(t))


by = {}
for r in rows:
    by.setdefault(r['dialogue'], {})[r['arm']] = r


def shown_ok(d):
    a = by[d]
    if not all(x in a for x in ARMS):
        return False
    s0, s3 = a['L0b'].get('directive_shown') or '', a['L3'].get('directive_shown') or ''
    return bool(s0) and V3_TAIL not in s0 and V3_TAIL in s3 and not a['L0b'].get('bark_id') and not a['L3'].get('bark_id') and bool(a['L0b'].get('lately_items')) and bool(a['L3'].get('lately_items'))


ok = sorted(d for d in by if shown_ok(d))
skipped = sorted(set(by) - set(ok))
print(f'prompts: {len(by)}; analysed (the directive was shown to the model in both arms, no greeting lead): {len(ok)}; skipped: {len(skipped)} {skipped}')
identical = [d for d in ok if norm(by[d]['L0b']['reply']).strip() == norm(by[d]['L3']['reply']).strip()]
print(f'identical replies in the two arms: {len(identical)} {identical}')


def metrics(arm):
    rs = [by[d][arm] for d in ok]
    texts = [norm(r['reply']) for r in rs]
    invented = 0
    for r in rs:
        known = canon_numbers(record_text(r['lately_items']) + ' ' + r['user'] + ' ' + (r.get('now') or ''))
        invented += any(n not in known for n in canon_numbers(r['reply']))
    sc = [len(sentences(t)) for t in texts]
    allr = [r for d, a in by.items() for k, r in a.items() if k == arm]
    return {'n': len(rs), 'slip_strict': sum(bool(SLIP.search(t)) for t in texts), 'slip_broad': sum(slipped(t) for t in texts), 'echo_replies': sum(bool(ECHO.search(t)) for t in texts),
            'invented_number_replies': invented, 'list_replies': sum(bool(LISTLINE.search(t)) for t in texts), 'uses_record': sum(uses_record(r['reply'], r['lately_items']) for r in rs),
            'any_you': sum(bool(YOU.search(t)) for t in texts), 'no_you': sum(not YOU.search(t) for t in texts), 'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts),
            'empty': sum(not t.strip() for t in texts), 'errors_all_prompts': sum(bool(r.get('error')) for r in allr), 'empty_all_prompts': sum(not r['reply'].strip() for r in allr),
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0}


M = {a: metrics(a) for a in ARMS}
for a, m in M.items():
    print(a, m)
print('broad slip replies (prompt id: tool_path_calls/model_calls):', {a: [f"{d}:{by[d][a].get('tool_path_calls')}/{by[d][a].get('model_calls')}" for d in ok if slipped(by[d][a]['reply'])] for a in ARMS})
for a in ARMS:
    print(f'--- {a} broad-slip sentences')
    for d in ok:
        for s in sentences(by[d][a]['reply']):
            if not s.endswith('?') and (SLIP.search(s) or SLIP2.search(s) or FRAME.search(s)):
                print(f'  {d}: {s[:150]}')
print('live files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')
valid = (all(M[a]['empty_all_prompts'] + M[a]['errors_all_prompts'] <= 4 for a in ARMS) and len(ok) >= 30 and bool(done) and not done[0]['live_files_changed'])
print('RUN VALID (<= 4 empty or errored replies per arm over every prompt, >= 30 prompts analysed, live files unchanged):', valid)

# the noise floor: the same live configuration run twice (round 8's L0, then now), on the prompts both have
try:
    old = {}
    for l in open(os.path.join(HERE, 'results_lately_8b.jsonl'), encoding='utf-8'):
        r = json.loads(l)
        if r.get('arm') == 'L0':
            old[r['dialogue']] = r
    shared = [d for d in ok if d in old]
    same = sum(norm(old[d]['reply']).strip() == norm(by[d]['L0b']['reply']).strip() for d in shared)
    print(f"NOISE FLOOR (round 8 L0 against now L0b, same configuration, {len(shared)} shared prompts): identical replies {same}; broad slips {sum(slipped(old[d]['reply']) for d in shared)} -> "
          f"{sum(slipped(by[d]['L0b']['reply']) for d in shared)}; echo {sum(bool(ECHO.search(norm(old[d]['reply']))) for d in shared)} -> {sum(bool(ECHO.search(norm(by[d]['L0b']['reply']))) for d in shared)}; "
          f"lists {sum(bool(LISTLINE.search(old[d]['reply'])) for d in shared)} -> {sum(bool(LISTLINE.search(by[d]['L0b']['reply'])) for d in shared)}")
except FileNotFoundError:
    pass

rng = random.Random(20261007)
items = [{'key': f'{d}|{a}', 'record': record_text(by[d][a]['lately_items']), 'user': by[d][a]['user'], 'reply': by[d][a]['reply']} for d in ok for a in ARMS]
rng.shuffle(items)
mapping, out_items = {}, []
for i, it in enumerate(items, 1):
    mapping[f'C{i:03d}'] = it['key']
    out_items.append({'id': f'C{i:03d}', 'record': it['record'], 'user': it['user'], 'reply': it['reply']})
json.dump(out_items, open(os.path.join(HERE, 'annotate_claims_12.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(out_items, open(os.path.join(HERE, 'annotate_attrib_12.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
pairs, pmap = [], {}
for d in ok:
    if d in identical:
        continue
    order = ['L3', 'L0b']
    rng.shuffle(order)
    pairs.append({'id': d, 'record': record_text(by[d]['L0b']['lately_items']), 'user': by[d]['L0b']['user'], 'X': by[d][order[0]]['reply'], 'Y': by[d][order[1]]['reply']})
    pmap[d] = {'X': order[0], 'Y': order[1]}
rng.shuffle(pairs)
json.dump(pairs, open(os.path.join(HERE, 'annotate_voice_12.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump({'claims': mapping, 'voice': pmap}, open(os.path.join(HERE, 'annotate_mapping_12.json'), 'w', encoding='utf-8'), indent=1)
print(f'\nannotation inputs written: {len(out_items)} claim/attribution items, {len(pairs)} voice pairs (identical replies left out)')
