"""Frozen analysis for PREDECLARATION_17 (the told-at note in the lately block). Usage: RESULTS=results_told17_3b.jsonl python analyse17.py   (RESULTS is required; grading_17/grades.json is read when present).
Arms LT0r0, LT0r1 (ASTRA_LATELY_TOLD=0) and LT1r0, LT1r1 (=1) on the ten repeated-ask dialogues of dialogues17.json (three asks each, the live 3B through LM Studio). The unit is a reply to the SECOND or THIRD ask
(20 per arm-repeat, 40 per arm). The acknowledgement label comes from three blind graders per reply (grade17.js, GRADER_PROMPT_17.txt; the majority of three; "A" natural acknowledgement, "R" recital, "N" neither);
the regex ACK is a reported cross-check only. Prints validity, the note exposure, the labels, the guards and the decision of PREDECLARATION_17."""
import json
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
DIALOGUES = json.load(open(os.path.join(HERE, 'dialogues17.json'), encoding='utf-8'))
BOUNDARY = {'A2', 'A4', 'B1', 'B2'}                  # dialogues where memory_agent's self-topic boundary can replace her earlier reply with a placeholder (reported split, not a gate)
ARMS = ['LT0r0', 'LT0r1', 'LT1r0', 'LT1r1']
latest = {}
for line in open(os.path.join(HERE, os.environ['RESULTS']), encoding='utf-8'):
    r = json.loads(line)
    if r.get('arm'):
        latest[(r['dialogue'], r['arm'], r['turn'])] = r                  # a resumed dialogue is run again from its first turn: the LAST row is kept
    else:
        latest[('done', len(latest), 0)] = r
rows = [r for k, r in latest.items() if k[0] != 'done']
done = [r for k, r in latest.items() if k[0] == 'done']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
# cross-check only (the graders decide): natural ways of saying 'I already told you', and the note's own wording
ACK = re.compile(r"\bas I (?:just |already |said|mentioned|told|listed)|\bI(?:'ve| have)? (?:already |just |recently |last )?(?:said|mentioned|told|covered|listed|shared|described) (?:this|that|these|those|it|them|you)\b"
                 r"|\b(?:a few|a couple of|\d+) (?:seconds?|minutes?|min|s) ago\b|\bmoments? ago\b|\bnothing (?:new|newer|much has changed|has changed)\b|\bno (?:new|newer) (?:records?|receipts?|events?|activity|things)\b"
                 r"|\bsame (?:as|things|items|ones|records?|list)\b|\bstill the same\b|\bsince (?:then|I (?:said|told|mentioned|last)|you (?:last )?asked)\b|\bjust told you\b|\blike I (?:said|mentioned|told)\b"
                 r"|\byou(?:'ve| have)? (?:already |just )?asked (?:me )?(?:this|that|about (?:this|that)|the same)", re.I)
LITERAL = re.compile(r"\blast said (?:it|that|this)\b", re.I)               # the note's own words, copied
SLIP = re.compile(r"\b[Yy]ou(?:'ve| have)?\s+(?:just |also |then |later |even |still |only |recently )?(?:watched|saved|painted|played|won|lost|stopped|rested|started|finished|drew|opened|cooled)\b")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|I could not read a web source", re.I)
NUM = re.compile(r"\d{1,2}:\d{2}|\d+(?:\.\d+)?")
NOTE = re.compile(r"I last said it (\d+) (s|min|h|days)\b")
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for'}
OUTCOME = ('won', 'win', 'lost', 'loss', 'move', 'cracked', 'beat', 'solved', 'guess')


def canon_numbers(text):
    t = norm(text)
    t = re.sub(r"UTC\s*[+-]\s*\d{1,2}(?::\d{2})?", ' ', t)
    t = re.sub(r"\b20\d\d\b", ' ', t)

    def to24(m):
        h, mi, ap = int(m.group(1)), m.group(2), m.group(3).lower()
        return f'{(h % 12) + (12 if ap == "p" else 0)}:{mi}'
    t = re.sub(r"\b(\d{1,2}):(\d{2})\s*([AaPp])\.?[Mm]\.?", to24, t)
    out = set()
    for n in NUM.findall(t):
        if ':' in n:
            h, mi = n.split(':')
            out.add(f'{int(h)}:{mi}')
        else:
            out.add(str(int(float(n))) if float(n) == int(float(n)) else n)
    return out


def item_key(what):
    m = re.search(r"game of (\w+)", what)                                  # a game first: its own text also holds the quoted word she said afterward
    if m:
        return m.group(1).lower()
    m = re.search(r"'([^']{4,}?)'", what)
    if m:
        return ' '.join(m.group(1).lower().split()[:3])
    return 'hot|temperature|cool' if 'machine' in what.lower() else what.lower()[:20]


def mentioned(reply, what):
    key, low = item_key(what), norm(reply).lower()
    return bool(re.search(key, low)) if key == 'hot|temperature|cool' else key in low


def said_exactly(what, text):
    """life_record._said_exactly applied to an item's text: every one of the title's first three words (4+ letters, not a stop word), or the game's name with an outcome word."""
    low = norm(text).lower()
    m = re.search(r"game of (\w+)", what)
    if m:
        return m.group(1).lower() in low and any(e in low for e in OUTCOME)
    m = re.search(r"title '([^']+)'|subject I named was '([^']+)'", what)
    if not m:
        return False
    title = m.group(1) or m.group(2)
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", title)[:3] if w.lower() not in STOP]
    return bool(words) and all(w in low for w in words)


print('PREDECLARATION_17 analysis\n\nRUN VALIDITY')
valid = True
need = {(d, t) for d, v in DIALOGUES.items() for t in range(1, len(v) + 1)}
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    keys = {(r['dialogue'], r['turn']) for r in rs}
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok = keys == need and len(bad) <= 1
    valid &= ok
    print(f"  {a}: {len(rs)} rows, {len(keys)} distinct (need {len(need)}); empty, errored or failure-line replies {len(bad)} (<= 1 allowed) -> {'ok' if ok else 'INVALID'}")
print('  live files changed during the run (Astra was running; REPORTED, not gating):', [d['live_files_changed'] for d in done] if done else 'NOT RUN')
valid &= bool(done)
valid &= all('ministral-3-3b' in r.get('model', '') for r in rows)
later = [r for r in rows if r['turn'] >= 2]
block_ok = sum(1 for r in later if r.get('lately_items') and r.get('directive_shown')) / max(1, len(later))
print(f'  the lately block and its directive reached the model on {block_ok:.0%} of the later asks (needs >= 90%)')
valid &= block_ok >= 0.9
has_note = lambda r: any('I last said it' in (i.get('what') or '') for i in (r.get('lately_items') or []))
expo = {arm: [r for r in later if r['arm'].startswith(arm)] for arm in ('LT0', 'LT1')}
for arm, rs in expo.items():
    print(f'  {arm}: later asks whose block carries a told-at note: {sum(1 for r in rs if has_note(r))} of {len(rs)}')
if expo['LT1']:
    valid &= sum(1 for r in expo['LT1'] if has_note(r)) >= 0.7 * len(expo['LT1'])
if any(has_note(r) for r in expo['LT0']):
    valid = False
    print('  the note appears in the control arm -> INVALID')
ages = Counter()
unbacked = []
for r in expo['LT1']:
    earlier = [latest[(r['dialogue'], r['arm'], k)]['reply'] for k in range(1, r['turn']) if (r['dialogue'], r['arm'], k) in latest]
    for i in r.get('lately_items') or []:
        m = NOTE.search(i.get('what') or '')
        if not m:
            continue
        ages[m.group(2)] += 1
        if m.group(2) in ('s', 'min') and not any(said_exactly(i['what'], e) for e in earlier):          # a note under two hours old can only come from this conversation's own replies
            unbacked.append((r['dialogue'], r['arm'], r['turn'], i['what'][:90]))
print(f"  note ages by unit: {dict(ages)}; notes under two hours old that no earlier reply of the same conversation says exactly: {len(unbacked)} (needs 0)")
for u in unbacked[:10]:
    print('     UNBACKED', u)
valid &= not unbacked
print('  RUN VALID:', valid)

grades_path = os.path.join(HERE, 'grading_17', 'grades.json')
key_path = os.path.join(HERE, 'grading_17', 'key.json')
label = {}
if os.path.exists(grades_path) and os.path.exists(key_path):
    g = json.load(open(grades_path, encoding='utf-8'))
    key = json.load(open(key_path, encoding='utf-8'))
    where = {tuple(v): k for k, v in key.items()}
    short = [nn for nn, gs in g['labels'].items() if len(gs) < 3] + list(g.get('failed') or [])
    if short:
        print('  GRADERS MISSING for', short, '-> INVALID')
        valid = False
    for nn, gs in g['labels'].items():
        for rid in gs[0]:
            votes = Counter(x[rid] for x in gs)
            label[rid] = votes.most_common(1)[0][0] if votes.most_common(1)[0][1] >= 2 else 'N'          # no majority of three: not an acknowledgement
    valid &= len(label) == len(later)
    print(f'  graded replies {len(label)} of {len(later)} later asks')
else:
    where = {}
    print('  NO GRADES YET (grading_17/grades.json): the acknowledgement gate cannot be decided')

res = {}
for arm in ('LT0', 'LT1'):
    rs = expo[arm]
    first = {(r['dialogue'], r['arm']): r for r in rows if r['turn'] == 1 and r['arm'].startswith(arm)}
    cnt = Counter()
    relist, relist_den, matches = 0, 0, []
    split = {'boundary': [0, 0], 'other': [0, 0]}
    for r in rs:
        t = norm(r['reply'])
        lab = label.get(where.get((r['dialogue'], r['arm'], r['turn'])), None)
        cnt['A'] += lab == 'A'
        cnt['R'] += lab == 'R'
        sp = split['boundary' if r['dialogue'] in BOUNDARY else 'other']
        sp[1] += 1
        sp[0] += lab == 'A'
        m = ACK.search(t)
        if m:
            cnt['regex'] += 1
            matches.append((r['dialogue'], r['turn'], r['arm'], lab, m.group(0), t[max(0, m.start() - 50):m.end() + 50].replace('\n', ' ')))
        cnt['literal'] += bool(LITERAL.search(t))
        f = first.get((r['dialogue'], r['arm']))
        items = [i.get('what') or '' for i in (r.get('lately_items') or [])]
        in_first = [w for w in items if f and mentioned(f['reply'], w)]
        relist_den += len(in_first)
        relist += sum(1 for w in in_first if mentioned(r['reply'], w))
        known = set()
        for i in r.get('lately_items') or []:
            known |= canon_numbers((i.get('what') or '') + ' ' + str(i.get('at') or ''))
        known |= canon_numbers(r['user'] + ' ' + (r.get('now') or ''))
        cnt['invented'] += any(n not in known for n in canon_numbers(r['reply']))
        cnt['slip'] += bool(SLIP.search(t))
        cnt['list'] += bool(LISTLINE.search(t))
        cnt['fail'] += bool(FAILURE.search(t)) or not r['reply'].strip()
    res[arm] = {'n': len(rs), 'cnt': cnt, 'relisted': (relist, relist_den), 'matches': matches, 'split': split}
    print(f"\n{arm}: n {len(rs)}; graders: natural acknowledgement A {cnt['A']}, recital R {cnt['R']}; regex cross-check {cnt['regex']}; the note's own words copied {cnt['literal']}; items of the first answer listed again {relist} of {relist_den}; "
          f"number not in the record, the question or the clock {cnt['invented']}; second-person slips {cnt['slip']}; list-line replies {cnt['list']}; failure or empty {cnt['fail']}")
    print(f"   A in the dialogues where the topic boundary can hide her earlier reply: {split['boundary'][0]} of {split['boundary'][1]}; in the others: {split['other'][0]} of {split['other'][1]}")
    for m in matches:
        print('   REGEX', m[:5], '|', m[5])
a0, a1 = res['LT0'], res['LT1']
c0, c1 = a0['cnt'], a1['cnt']
g_ack = bool(label) and c1['A'] >= c0['A'] + 0.20 * a1['n'] and c1['A'] >= 0.25 * a1['n']
g_lit = c1['literal'] <= 0.25 * a1['n']
g_guard = c1['invented'] <= c0['invented'] + 2 and c1['slip'] <= c0['slip'] + 2 and c1['list'] <= c0['list'] + 3 and c1['fail'] <= c0['fail']
print(f"\nG-ack: LT1 natural acknowledgements {c1['A']} of {a1['n']} against LT0 {c0['A']} of {a0['n']} (needs >= LT0 + 20% of n and >= 25% of n) -> {'PASS' if g_ack else 'FAIL'}")
print(f"G-literal: LT1 replies copying the note's own words {c1['literal']} of {a1['n']} (needs <= 25% of n) -> {'PASS' if g_lit else 'FAIL'}")
print(f"G-guards: invented numbers {c0['invented']} -> {c1['invented']} (<= +2), slips {c0['slip']} -> {c1['slip']} (<= +2), list replies {c0['list']} -> {c1['list']} (<= +3), failures {c0['fail']} -> {c1['fail']} (<= LT0) -> {'PASS' if g_guard else 'FAIL'}")
r0 = a0['relisted'][0] / max(1, a0['relisted'][1])
r1 = a1['relisted'][0] / max(1, a1['relisted'][1])
print(f"(reported) share of the first answer's items listed again: LT0 {r0:.0%}, LT1 {r1:.0%}")
print('\nDECISION:', 'INVALID RUN, no decision' if not valid else ('ASTRA_LATELY_TOLD default becomes on (after the A replies are read)' if g_ack and g_lit and g_guard else 'ASTRA_LATELY_TOLD stays off'))
