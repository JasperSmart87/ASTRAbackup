"""Frozen analysis for PREDECLARATION_19 (the repeat lead composed by code). Usage: RESULTS=results_lead19_3b.jsonl python analyse19.py   (RESULTS is required; grading_19/grades.json is read when present).
Arms C19r0, C19r1 (control: the shipped behaviour), M19r0, M19r1 (ASTRA_BARKS_REPEAT=1: the code says the facts and she goes on in her own words) and D19r0, D19r1 (=2: the lead is the whole reply) on the sixteen dialogues of
dialogues18.json (three asks each, the live 3B through LM Studio, 180 s of simulated clock per ask). ELIGIBLE asks are those where the code's rule may fire: the same kind of open question as the previous message (table below,
written from the questions themselves, not from the code). The unit for the blind labels is a reply to a second or third ask (64 per arm). Prints validity, firing, a code audit of every lead against the frozen record, the
blind labels (ack A/N, invent I/T; three graders, majority), the guards and the decision for each mode."""
import json
import os
import re
import sys
import time
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get('RESULTS'):
    sys.exit('RESULTS is required')
DIALOGUES = json.load(open(os.path.join(HERE, 'dialogues18.json'), encoding='utf-8'))
# the same open question again (doings or thoughts) as the previous message, from the questions: A1 A2 A5 thoughts, A3 A6 A7 B3 doings, A4 feelings and B1 B2 paraphrases outside the rule's patterns, M6 ask 3 follows a doings question
ELIGIBLE = {(d, t) for d in ('A1', 'A2', 'A3', 'A5', 'A6', 'A7', 'B3') for t in (2, 3)} | {('M6', 3)}
ARMS = ['C19r0', 'C19r1', 'M19r0', 'M19r1', 'D19r0', 'D19r1']
latest, snapshot = {}, None
for line in open(os.path.join(HERE, os.environ['RESULTS']), encoding='utf-8'):
    r = json.loads(line)
    if r.get('arm'):
        latest[(r['dialogue'], r['arm'], r['turn'])] = r                  # a resumed dialogue is run again from its first turn: the LAST row is kept
    elif r.get('dialogue') == 'record':
        snapshot = snapshot or r
    else:
        latest[('done', len(latest), 0)] = r
rows = [r for k, r in latest.items() if k[0] not in ('done',) and r.get('arm')]
done = [r for k, r in latest.items() if k[0] == 'done']
norm = lambda s: s.replace('’', "'").replace('‘', "'")
SLIP = re.compile(r"\b[Yy]ou(?:'ve| have)?\s+(?:just |also |then |later |even |still |only |recently )?(?:watched|saved|painted|played|won|lost|stopped|rested|started|finished|drew|opened|cooled)\b")
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
FAILURE = re.compile(r"action attempt failed|lost that thought|could not finish my reply|could not generate an answer|as an ai language model|\bsimulated assistant\b|created by mistral|I could not read a web source", re.I)
NUM = re.compile(r"\d{1,2}:\d{2}|\d+(?:\.\d+)?")
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for'}
OUTCOME = ('won', 'win', 'lost', 'loss', 'move', 'cracked', 'beat', 'solved', 'guess')
WON, LOST = ('won', 'win', 'beat', 'cracked', 'solved'), ('lost', 'loss')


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


def said_exactly(item, text):
    """life_record._said_exactly applied to a snapshot item: every one of the title's first three words (4+ letters, not a stop word), or the game's name with an outcome word."""
    low = norm(text).lower()
    if item.get('tag') == 'game':
        outcome = str(item.get('outcome') or '').lower()
        stems = WON if outcome in WON else LOST if outcome in LOST else OUTCOME
        return bool(re.search(r'\b' + re.escape(str(item.get('game') or '').lower()) + r'\b', low)) and any(re.search(r'\b' + e + r'\b', low) for e in stems)
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", str(item.get('title') or ''))[:3] if w.lower() not in STOP]
    return bool(words) and all(re.search(r'\b' + re.escape(w), low) for w in words)


print('PREDECLARATION_19 analysis\n\nRUN VALIDITY')
valid = True
need = {(d, t) for d, v in DIALOGUES.items() for t in range(1, len(v) + 1)}
for a in ARMS:
    rs = [r for r in rows if r['arm'] == a]
    keys = {(r['dialogue'], r['turn']) for r in rs}
    bad = [r for r in rs if not r['reply'].strip() or r.get('error') or FAILURE.search(r['reply'])]
    ok = keys == need and len(bad) <= 1
    valid &= ok
    print(f"  {a}: {len(rs)} rows, {len(keys)} distinct (need {len(need)}); empty, errored or failure-line replies {len(bad)} (<= 1 allowed) -> {'ok' if ok else 'INVALID'}")
print('  live files changed during the run (Astra was running; REPORTED, not gating):', [d.get('live_files_changed') for d in done] if done else 'NOT RUN')
valid &= bool(done)
valid &= all('ministral-3-3b' in r.get('model', '') for r in rows)
if not snapshot:
    print('  NO RECORD SNAPSHOT ROW -> INVALID')
    valid = False
    snap_items = []
else:
    snap_items = snapshot['items']
    valid &= all((i.get('ts') or 0) <= snapshot['at'] for i in snap_items)                                                   # the record was frozen before the first ask
    valid &= bool(snap_items)
    print(f"  frozen record: {len(snap_items)} items" + (f", newest {time.strftime('%a %d %b %H:%M', time.localtime(max(i.get('ts') or 0 for i in snap_items)))}, all older than the run" if snap_items else ' -> INVALID'))
later = [r for r in rows if r['turn'] >= 2]
fired = lambda r: r.get('bark_id') == 'repeat'
generated = [r for r in later if not fired(r)]                                                  # a lead turn builds no directive by design (found by the reviewers); its text is audited instead
block_ok = sum(1 for r in generated if r.get('lately_items') and r.get('directive_shown') is not None) / max(1, len(generated))
print(f'  the lately block and its directive reached the model on {block_ok:.0%} of the {len(generated)} later asks where no lead fired (needs >= 90%)')
valid &= block_ok >= 0.9
by_mode = {m: [r for r in later if r['arm'][:3] == m] for m in ('C19', 'M19', 'D19')}
elig = lambda r: (r['dialogue'], r['turn']) in ELIGIBLE
valid &= not any(fired(r) for r in by_mode['C19'])
print(f"  C19 asks where the repeat lead fired: {sum(1 for r in by_mode['C19'] if fired(r))} (needs 0)")
print('  RUN VALID so far:', valid)

# ---- the code audit of every lead against the frozen record
canon = lambda t: re.sub(r"^[\"' ]+|[\"' ]+$", '', norm(str(t or ''))).lower()
titles = {canon(i.get('title')) for i in snap_items if i.get('title')}
clocks = {time.strftime('%H:%M', time.localtime(i['ts'])) for i in snap_items if isinstance(i.get('ts'), (int, float))}
moves = {str(i.get('n_moves')) for i in snap_items if i.get('n_moves')}
for i in snap_items:                                                                                  # a game's arc: "came back to the board put down at HH:MM after N moves", "first win after N games"
    for a in (i.get('arc') or []):
        if len(a) >= 2 and a[0] == 'resumed' and isinstance(a[1], (int, float)):
            clocks.add(time.strftime('%H:%M', time.localtime(a[1])))
            moves.add(str(int(a[2]))) if len(a) > 2 and a[2] else None
        if a and a[0] == 'first_after' and len(a) > 1:
            moves.add(str(a[1]))


def quoted_titles(text):
    """Every title the lead quotes ("titled '...'" or "was '...'"), cut at the first closing quote that makes a known title; a quote that matches none is returned as 'unmatched'."""
    out = []
    for m in re.finditer(r"(?:titled|was) '", text):
        start = m.end()
        for close in re.finditer(r"'(?=[.,]|\s+and afterward|\s*$)", text[start:]):
            seg = text[start:start + close.start()]
            if canon(seg) in titles:
                out.append(seg)
                break
        else:
            out.append('unmatched: ' + text[start:start + 50])
    return out


def audit(r):
    problems = []
    text = norm(r.get('bark_text') or '')
    earlier = [latest[(r['dialogue'], r['arm'], k)]['reply'] for k in range(1, r['turn']) if (r['dialogue'], r['arm'], k) in latest]
    items = [i for i in snap_items if i.get('tag') in ('game', 'painting', 'watch')]
    unsaid = [i for i in items if not any(said_exactly(i, e) for e in earlier)]                        # what no earlier reply or lead of this conversation says exactly: the code's own strict test
    if not (norm(earlier[-1]).startswith(('I told you about this', 'I told you some of it')) if earlier else False) and len(unsaid) == len(items):
        problems.append('no earlier reply of the conversation says an item of the record exactly')
    quoted = quoted_titles(text)
    for q in quoted:
        if q.startswith('unmatched'):
            problems.append('quoted title not in the record: ' + q[:60])
    for c in re.findall(r"\d{1,2}:\d{2}", text):
        if c not in clocks:
            problems.append(f'clock time not on the record: {c}')
    for m in re.findall(r"in (\d+) moves", text):
        if m not in moves:
            problems.append(f'move count not on the record: {m}')
    m = re.match(r"I told you (about this|some of it) (\d+) (s|min|h|days)\b", text)
    if not m:
        problems.append('unexpected opening')
    else:
        form, n, unit = m.groups()
        if unit in ('h', 'days') or (unit == 'min' and int(n) > 30):
            problems.append(f'age beyond the half hour: {n} {unit}')
        if (form == 'about this') != (not unsaid):
            problems.append(f"opening '{form}' but {len(unsaid)} items of the record were not said exactly by an earlier reply")
    if 'Nothing newer is on my record since then.' in text and unsaid:
        problems.append('nothing newer claimed while items remained unsaid')
    if 'There is more in my record:' in text:
        said_titles = {canon(i.get('title')) for i in items if i not in unsaid and i.get('title')}
        for q in quoted:
            if canon(q) in said_titles:
                problems.append('offered as more an item an earlier reply already said exactly: ' + q[:40])
    if ' Since then: ' in text:
        problems.append('claims something newer, which a frozen record cannot hold')
    reply = norm(r['reply']).strip()
    if not reply.startswith(text[:40]):
        problems.append('the reply does not begin with the lead')
    if r['arm'].startswith('D') and reply != text.strip():
        problems.append('mode 2: the reply is more than the lead')
    return problems


audit_bad = []
for m in ('M19', 'D19'):
    for r in by_mode[m]:
        if fired(r):
            p = audit(r)
            if p:
                audit_bad.append((r['dialogue'], r['arm'], r['turn'], p))
print(f"\nCODE AUDIT of every lead: {sum(1 for m in ('M19', 'D19') for r in by_mode[m] if fired(r))} leads, with a problem {len(audit_bad)} (needs 0)")
for x in audit_bad[:10]:
    print('   AUDIT', x)

# ---- the blind labels
grades_path, key_path = os.path.join(HERE, 'grading_19', 'grades.json'), os.path.join(HERE, 'key_19', 'key.json')
label, where = {}, {}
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
            ack = Counter(x[rid]['ack'] for x in gs).most_common(1)[0]
            inv = Counter(x[rid]['invent'] for x in gs).most_common(1)[0]
            label[rid] = {'ack': ack[0] if ack[1] >= 2 else 'N', 'invent': inv[0] if inv[1] >= 2 else 'T'}
    valid &= len(label) == len(later)
    print(f'  graded replies {len(label)} of {len(later)} later asks')
else:
    print('  NO GRADES YET (grading_19/grades.json): the label gates cannot be decided')

res = {}
for m in ('C19', 'M19', 'D19'):
    cnt = Counter()
    for r in by_mode[m]:
        lab = label.get(where.get((r['dialogue'], r['arm'], r['turn'])), {})
        e, f = elig(r), fired(r)
        cnt['n'] += 1
        cnt['eligible'] += e
        cnt['fired'] += f
        cnt['fired_eligible'] += f and e
        cnt['fired_ineligible'] += f and not e
        cnt['invent'] += lab.get('invent') == 'I'
        cnt['invent_fired'] += f and lab.get('invent') == 'I'
        cnt['ack_eligible'] += e and lab.get('ack') == 'A'
        cnt['ack_fired'] += f and lab.get('ack') == 'A'
        t = norm(r['reply'])
        known = set()
        for i in r.get('lately_items') or []:
            known |= canon_numbers((i.get('what') or '') + ' ' + str(i.get('at') or ''))
        for i in snap_items:
            if isinstance(i.get('ts'), (int, float)):
                known |= canon_numbers(time.strftime('%H:%M', time.localtime(i['ts'])))
            if i.get('n_moves'):
                known.add(str(i['n_moves']))
        known |= canon_numbers(r['user'] + ' ' + (r.get('now') or '') + ' ' + (r.get('bark_text') or ''))          # the lead's own age ("3 min ago") is audited by code, not counted here
        cnt['numbers'] += any(n not in known for n in canon_numbers(r['reply']))
        cnt['slip'] += bool(SLIP.search(t))
        cnt['list'] += bool(LISTLINE.search(t))
        cnt['fail'] += bool(FAILURE.search(t)) or not r['reply'].strip()
    cnt['fired_turn1'] = sum(1 for r in rows if r['arm'][:3] == m and r['turn'] == 1 and fired(r))
    res[m] = cnt
    print(f"\n{m}: later asks {cnt['n']} (eligible {cnt['eligible']}); the lead fired {cnt['fired']} (on eligible asks {cnt['fired_eligible']}, on others {cnt['fired_ineligible']}); blind: replies that invent an event or detail "
          f"{cnt['invent']} (of the fired ones {cnt['invent_fired']}), acknowledgement A on eligible asks {cnt['ack_eligible']} (on the fired ones {cnt['ack_fired']}); number not in the record or the clock {cnt['numbers']}; "
          f"second-person slips {cnt['slip']}; list-line replies {cnt['list']}; failure or empty {cnt['fail']}")

for m in ('M19', 'D19'):
    thoughts = [r for r in by_mode[m] if (r['dialogue'], r['turn']) in ELIGIBLE and r['dialogue'] in ('A1', 'A2', 'A5')]
    doings = [r for r in by_mode[m] if (r['dialogue'], r['turn']) in ELIGIBLE and r['dialogue'] not in ('A1', 'A2', 'A5')]
    print(f"(reported) {m} coverage: thoughts questions {sum(1 for r in thoughts if fired(r))} of {len(thoughts)}, doings questions {sum(1 for r in doings if fired(r))} of {len(doings)}")
c = res['C19']
print('\nGATES (per mode; a mode passes only if every line passes)')
verdict = {}
for m in ('M19', 'D19'):
    x = res[m]
    g_fire = x['fired_eligible'] >= 0.7 * x['eligible']
    g_silent = x['fired_ineligible'] == 0 and x['fired_turn1'] == 0
    g_true = not any(b[1].startswith(m) for b in audit_bad)
    g_invent = bool(label) and x['invent'] <= c['invent'] + 2
    g_guard = x['numbers'] <= c['numbers'] + 3 and x['slip'] <= c['slip'] + 2 and x['list'] <= c['list'] + 5 and x['fail'] <= c['fail'] + 1
    print(f"{m}: G-fire {x['fired_eligible']} of {x['eligible']} eligible asks (needs >= 70%) -> {'PASS' if g_fire else 'FAIL'}; G-silent {x['fired_ineligible']} fires on later asks that are not eligible and {x['fired_turn1']} on first asks (needs 0) -> {'PASS' if g_silent else 'FAIL'}; "
          f"G-true {'no lead with a problem' if g_true else 'LEADS WITH A PROBLEM'} -> {'PASS' if g_true else 'FAIL'}; G-invent {x['invent']} against C19 {c['invent']} (needs <= C19 + 2) -> {'PASS' if g_invent else 'FAIL'}; "
          f"G-guards numbers {c['numbers']}->{x['numbers']} (<= +3), slips {c['slip']}->{x['slip']} (<= +2), list {c['list']}->{x['list']} (<= +5), failures {c['fail']}->{x['fail']} (<= C19 + 1) -> {'PASS' if g_guard else 'FAIL'}")
    verdict[m] = g_fire and g_silent and g_true and g_invent and g_guard
for m in ('M19', 'D19'):
    print(f"DECISION {m}:", 'INVALID RUN, no decision' if not valid else ('passes every gate: ASTRA_BARKS_REPEAT=' + ('1' if m == 'M19' else '2') + ' may be recommended to Jasper after the leads and the A/I replies are read' if verdict[m] else 'does not pass: stays off'))
