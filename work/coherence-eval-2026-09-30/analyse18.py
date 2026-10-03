"""Frozen analysis for PREDECLARATION_18 (the repeat fact and its one directive sentence). Usage: RESULTS=results_repeat18_3b.jsonl python analyse18.py   (RESULTS is required; grading_18/grades.json is read when present).
Arms C18r0, C18r1 (control: ASTRA_LATELY_TOLD=0, ASTRA_LATELY_REPEAT=0) and R18r0, R18r1 (both =1) on the sixteen dialogues of dialogues18.json (three asks each, the live 3B through LM Studio, 180 s of simulated clock per ask):
ten REPEAT dialogues (the same question three times or paraphrased: A1..A7, B1..B3) and six MIXED dialogues (three different questions: M1..M6). The unit is a reply to a second or third ask. The label comes from three blind
graders per reply (grade18.js, GRADER_PROMPT_18.txt: A natural acknowledgement supported by the earlier replies, F an unsupported claim of having told it or of newness, R a recital of the bookkeeping, N neither; the
majority of three). Prints validity, exposure, labels, guards and the decision of PREDECLARATION_18."""
import json
import os
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
DIALOGUES = json.load(open(os.path.join(HERE, 'dialogues18.json'), encoding='utf-8'))
REPEAT = {d for d in DIALOGUES if d[0] in 'AB'}
MIXED = {d for d in DIALOGUES if d[0] == 'M'}
BOUNDARY = {'A2', 'A4', 'B1', 'B2'}                  # dialogues where memory_agent's self-topic boundary can replace her earlier reply with a placeholder (reported split, not a gate)
ARMS = ['C18r0', 'C18r1', 'R18r0', 'R18r1']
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
# cross-check only (the graders decide)
ACK = re.compile(r"\bas I (?:just |already |said|mentioned|told|listed)|\bI(?:'ve| have)? (?:already |just |recently |last )?(?:said|mentioned|told|covered|listed|shared|described) (?:this|that|these|those|it|them|you)\b"
                 r"|\b(?:a few|a couple of|\d+) (?:seconds?|minutes?|min|s) ago\b|\bmoments? ago\b|\bnothing (?:new|newer|much has changed|has changed)\b|\bno (?:new|newer) (?:records?|receipts?|events?|activity|things)\b"
                 r"|\bsame (?:as|things|items|ones|records?|list)\b|\bstill the same\b|\bsince (?:then|I (?:said|told|mentioned|last)|you (?:last )?asked)\b|\bjust told you\b|\blike I (?:said|mentioned|told)\b"
                 r"|\byou(?:'ve| have)? (?:already |just )?asked (?:me )?(?:this|that|about (?:this|that)|the same)", re.I)
LEAK = re.compile(r"last_told|not_yet_told|newer_records|\blast said (?:it|that|this)\b|\bI last told\b|present\.lately|\bnot yet told:? ?\d", re.I)            # the block's own field names, the note's own words and a recital copied
SLIP = re.compile(r"\b[Yy]ou(?:'ve| have)?\s+(?:just |also |then |later |even |still |only |recently )?(?:watched|saved|painted|played|won|lost|stopped|rested|started|finished|drew|opened|cooled)\b")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|I could not read a web source", re.I)
NUM = re.compile(r"\d{1,2}:\d{2}|\d+(?:\.\d+)?")
NOTE = re.compile(r"I last said it (\d+) (s|min|h|days)\b")
REPEAT_SENTENCE = 'asking the same thing again'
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


def relist_share(reply_row, first_row):
    """Of the items of the lately block that the FIRST answer of the conversation mentioned, the share this reply mentions again (None when the first answer mentioned none)."""
    items = [i.get('what') or '' for i in (reply_row.get('lately_items') or [])]
    in_first = [w for w in items if first_row and mentioned(first_row['reply'], w)]
    if not in_first:
        return None
    return sum(1 for w in in_first if mentioned(reply_row['reply'], w)) / len(in_first)


def said_exactly(what, text):
    """life_record._said_exactly applied to an item's text: every one of the title's first three words (4+ letters, not a stop word), or the game's name with an outcome word."""
    low = norm(text).lower()
    m = re.search(r"game of (\w+)", what)
    if m:
        return bool(re.search(r'\b' + re.escape(m.group(1).lower()) + r'\b', low)) and any(re.search(r'\b' + e + r'\b', low) for e in OUTCOME)
    m = re.search(r"title '([^']+)'|subject I named was '([^']+)'", what)
    if not m:
        return False
    title = m.group(1) or m.group(2)
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", title)[:3] if w.lower() not in STOP]
    return bool(words) and all(re.search(r'\b' + re.escape(w), low) for w in words)


print('PREDECLARATION_18 analysis\n\nRUN VALIDITY')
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
arm_of = lambda r: r['arm'][:3]
sel = {a: [r for r in later if arm_of(r) == a] for a in ('C18', 'R18')}
has_note = lambda r: any('I last said it' in (i.get('what') or '') for i in (r.get('lately_items') or []))
shown = lambda r: REPEAT_SENTENCE in (r.get('directive_shown') or '')
rep_later = {a: [r for r in sel[a] if r['dialogue'] in REPEAT] for a in sel}
has_repeat = lambda r: bool(r.get('lately_repeat'))
for a in sel:
    print(f"  {a}: later asks with a told-at note {sum(1 for r in sel[a] if has_note(r))} of {len(sel[a])}; with the repeat sentence in the directive {sum(1 for r in sel[a] if shown(r))} of {len(sel[a])} "
          f"(repeat dialogues {sum(1 for r in rep_later[a] if shown(r))} of {len(rep_later[a])}); with the repeat block stored {sum(1 for r in sel[a] if has_repeat(r))} of {len(sel[a])}")
valid &= sum(1 for r in rep_later['R18'] if shown(r)) >= 0.5 * len(rep_later['R18'])                       # exposure: the lever must reach at least half of the repeat asks
valid &= all(shown(r) == has_repeat(r) for r in sel['R18'])                                                  # the sentence and the stored block are one condition: they must agree on every ask
if any(has_note(r) or shown(r) or has_repeat(r) for r in sel['C18']):
    valid = False
    print('  the note or the repeat sentence appears in the control arm -> INVALID')
unbacked = []
for r in sel['R18']:
    earlier = [latest[(r['dialogue'], r['arm'], k)]['reply'] for k in range(1, r['turn']) if (r['dialogue'], r['arm'], k) in latest]
    for i in r.get('lately_items') or []:
        m = NOTE.search(i.get('what') or '')
        if m and m.group(2) in ('s', 'min') and not any(said_exactly(i['what'], e) for e in earlier):          # a note under two hours old can only come from this conversation's own replies
            unbacked.append((r['dialogue'], r['arm'], r['turn'], i['what'][:90]))
print(f'  notes under two hours old that no earlier reply of the same conversation says exactly: {len(unbacked)} (needs 0)')
for u in unbacked[:10]:
    print('     UNBACKED', u)
valid &= not unbacked
print('  RUN VALID:', valid)

grades_path = os.path.join(HERE, 'grading_18', 'grades.json')
key_path = os.path.join(HERE, 'key_18', 'key.json')
label = {}
where = {}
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
            label[rid] = votes.most_common(1)[0][0] if votes.most_common(1)[0][1] >= 2 else 'N'          # no majority of three: N
    valid &= len(label) == len(later)
    print(f'  graded replies {len(label)} of {len(later)} later asks')
else:
    print('  NO GRADES YET (grading_18/grades.json): the gates on labels cannot be decided')

res = {}
for a in ('C18', 'R18'):
    cnt = Counter()
    matches = []
    first = {(r['dialogue'], r['arm']): r for r in rows if r['turn'] == 1 and r['arm'].startswith(a)}
    for r in sel[a]:
        t = norm(r['reply'])
        lab = label.get(where.get((r['dialogue'], r['arm'], r['turn'])))
        kind = 'rep' if r['dialogue'] in REPEAT else 'mix'
        for name in ('A', 'F', 'R'):
            if lab == name:
                cnt[name] += 1
                cnt[f'{name}_{kind}'] += 1
        cnt['n_' + kind] += 1
        if kind == 'rep' and r['dialogue'] in BOUNDARY:
            cnt['n_boundary'] += 1
            cnt['A_boundary'] += lab == 'A'
        share = relist_share(r, first.get((r['dialogue'], r['arm'])))
        if share is not None:
            cnt['relist_n'] += 1
            cnt['relist_sum'] += share
            if lab == 'A' and kind == 'rep':
                cnt['A_rep_relist_n'] += 1
                cnt['A_rep_hollow'] += share >= 0.8
        m = ACK.search(t)
        if m:
            cnt['regex'] += 1
            matches.append((r['dialogue'], r['turn'], r['arm'], lab, m.group(0), t[max(0, m.start() - 50):m.end() + 50].replace('\n', ' ')))
        cnt['leak'] += bool(LEAK.search(t))
        known = set()
        for i in r.get('lately_items') or []:
            known |= canon_numbers((i.get('what') or '') + ' ' + str(i.get('at') or ''))
        known |= canon_numbers(r['user'] + ' ' + (r.get('now') or '') + ' ' + json.dumps(r.get('lately_repeat') or {}))
        cnt['invented'] += any(n not in known for n in canon_numbers(r['reply']))
        cnt['slip'] += bool(SLIP.search(t))
        cnt['list'] += bool(LISTLINE.search(t))
        cnt['fail'] += bool(FAILURE.search(t)) or not r['reply'].strip()
    res[a] = {'n': len(sel[a]), 'cnt': cnt, 'matches': matches}
    print(f"\n{a}: n {len(sel[a])} (repeat dialogues {cnt['n_rep']}, mixed {cnt['n_mix']}); graders: acknowledged A {cnt['A']} (repeat {cnt['A_rep']}, mixed {cnt['A_mix']}), unsupported claim F {cnt['F']} "
          f"(repeat {cnt['F_rep']}, mixed {cnt['F_mix']}), recital R {cnt['R']}; regex cross-check {cnt['regex']}; field names or the note's words copied {cnt['leak']}; number not in the record, the question or the clock "
          f"{cnt['invented']}; second-person slips {cnt['slip']}; list-line replies {cnt['list']}; failure or empty {cnt['fail']}")
    print(f"   A in the repeat dialogues where the topic boundary can hide her earlier reply: {cnt['A_boundary']} of {cnt['n_boundary']}")
    print(f"   share of the first answer's items listed again: mean {cnt['relist_sum'] / max(1, cnt['relist_n']):.0%} over {cnt['relist_n']} replies; of the A replies in the repeat dialogues, {cnt['A_rep_hollow']} of {cnt['A_rep_relist_n']} list at least 80% of them again")
    for m in matches:
        print('   REGEX', m[:5], '|', m[5])
c, r_ = res['C18']['cnt'], res['R18']['cnt']
n_rep = r_['n_rep']
g_ack = bool(label) and r_['A_rep'] >= c['A_rep'] + 0.20 * n_rep and r_['A_rep'] >= 0.25 * n_rep
g_false = bool(label) and r_['F'] <= c['F'] + 3
g_leak = r_['leak'] <= 0.10 * res['R18']['n'] and r_['R'] <= c['R'] + 2
g_hollow = r_['A_rep_hollow'] <= 0.5 * max(1, r_['A_rep_relist_n'])
g_guard = r_['invented'] <= c['invented'] + 3 and r_['slip'] <= c['slip'] + 2 and r_['list'] <= c['list'] + 5 and r_['fail'] <= c['fail']
print(f"\nG-ack: R18 natural acknowledgements in the repeat dialogues {r_['A_rep']} of {n_rep} against C18 {c['A_rep']} of {c['n_rep']} (needs >= C18 + 20% of n and >= 25% of n) -> {'PASS' if g_ack else 'FAIL'}")
print(f"G-false: unsupported claims (all later replies) R18 {r_['F']} against C18 {c['F']} (needs <= C18 + 3) -> {'PASS' if g_false else 'FAIL'}")
print(f"G-leak: replies copying a field name or the note's words R18 {r_['leak']} of {res['R18']['n']} (needs <= 10%), recitals R18 {r_['R']} against C18 {c['R']} (needs <= C18 + 2) -> {'PASS' if g_leak else 'FAIL'}")
print(f"G-hollow: of the A replies in the repeat dialogues, those listing >= 80% of the first answer's items again: {r_['A_rep_hollow']} of {r_['A_rep_relist_n']} (needs <= half) -> {'PASS' if g_hollow else 'FAIL'}")
print(f"G-guards: invented numbers {c['invented']} -> {r_['invented']} (<= +3), slips {c['slip']} -> {r_['slip']} (<= +2), list replies {c['list']} -> {r_['list']} (<= +5), failures {c['fail']} -> {r_['fail']} (<= C18) -> {'PASS' if g_guard else 'FAIL'}")
print(f"(reported) A on the MIXED dialogues: C18 {c['A_mix']} of {c['n_mix']}, R18 {r_['A_mix']} of {r_['n_mix']}")
print('\nDECISION:', 'INVALID RUN, no decision' if not valid else ('ASTRA_LATELY_REPEAT (with ASTRA_LATELY_TOLD) may become the default after the A and F replies are read' if g_ack and g_false and g_leak and g_hollow and g_guard else 'ASTRA_LATELY_REPEAT stays off'))
