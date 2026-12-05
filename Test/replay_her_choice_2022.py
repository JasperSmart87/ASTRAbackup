"""Replay of her 20-22 Oct 2026 sittings and quiet turns through the her-choice code (Wren, 22 Oct 2026).

Read only: it reads copies of her records given on the command line and writes one report file.
  python Test/replay_her_choice_2022.py --turns T --paint P --people P --out REPORT.json
Exit code 0 = no injected subject or first-person want reaches a rebuilt prompt.

What is replayed, and how faithfully:
  A. every paint ask (paint_journal rows with facts_shown): rebuilt exactly by paint_intent with the facts she was shown
  B. every free-choice quiet turn: rebuilt exactly (the new prompt is her_choice.free_prompt, which takes no state)
  C. every continuation quiet turn: the recorded prompt with the blocks the new code no longer builds removed by their
     headers (the interests paragraph of older turns is the one-line count purpose_rest.interests_line under the live
     ASTRA_PURPOSE_SOLO_PROMPT=1, or nothing under ASTRA_HER_CHOICE_SOLO_QUIET) (structural, not a full re-render: activities.db is not replayed). What remains is split into her own
     saved activity records (hers, kept) and the text around them (system text, checked).
  D. the dream-curiosity people list, from her 21 Oct people book: old (first 4 names) vs new (people with a rhythm)
  E. her "last conversation" at each paint ask: with and without the Wren-check filter
  F. free choice and look_at_myself with no records at all
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault('ASTRA_PAINT_INTENT_FIRST', '1')

import her_choice  # noqa: E402

SYSTEM_BANNED = [r'\bclaude\b', r'\bcodex\b', r'wren told me', r'who am i', r'true for me', r'itching',
                 r'(^|[.:] )i want to paint\.', r'what i said i want', r'my wanting', r'green', r'blue', r'gradient',
                 r'rhythm', r'metronome', r'warmth in uneven light']
DROPPED_HEADERS = ('Parked, out of quiet time', 'Lessons older than three days', 'MY RECENT SOLO ACTIVITY',
                   'MY ACTIVITY KINDS', "What's new around me", 'You may also explore something different',
                   'In focus this cycle:', 'MY TIREDNESS', 'UNCHANGED:',
                   'Before painting', 'Lessons you keep that could become', 'These saved solo activities have no next step',
                   'WHAT I WANT RIGHT NOW')
LIST_LINE = re.compile(r'^\s*[-*] ')


def hits(text):
    low = str(text or '').lower()
    return sorted({p for p in SYSTEM_BANNED if re.search(p, low, re.M)})


def bst(ts):
    return time.strftime('%d %b %H:%M', time.localtime(float(ts))) + ' BST'


def load_jsonl(path):
    out = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if line:
                r = json.loads(line)
                out.append(r.get('data') if isinstance(r.get('data'), dict) else r)
    return out


def part_a(paint_rows):
    import paint_intent
    rows = []
    paint_intent._journal = lambda *a: None
    paint_intent._canvas_open = lambda: False
    for r in paint_rows:
        shown = r.get('facts_shown') or {}
        if not shown:
            continue
        paint_intent.facts = lambda shown=shown: dict(shown)
        os.environ['ASTRA_HER_CHOICE_PAINT'] = '0'
        old = paint_intent.impulse_question()
        os.environ.pop('ASTRA_HER_CHOICE_PAINT', None)
        new = paint_intent.impulse_question()
        solo = paint_intent.solo_block(True)
        rows.append({'at': bst(r.get('began') or 0), 'kind': r.get('kind'), 'title': r.get('title'),
                     'old_hits': hits(old), 'new_hits': hits(new) + hits(solo),
                     'old_has_facts': any(str(v) in old for v in shown.values()),
                     'new_has_facts': any(str(v)[:40] in new + solo for v in shown.values() if v),
                     'new_prompt': new})
    return rows


def _cut(prompt):
    """Recorded continuation prompt minus the blocks the new code does not build."""
    kept, skipping = [], False
    for line in prompt.split('\n'):
        s = line.strip()
        if any(s.startswith(h) for h in DROPPED_HEADERS):
            skipping = True
            continue
        if skipping and (LIST_LINE.match(line) or not s):
            continue
        skipping = False
        kept.append(line)
    return '\n'.join(kept)


def _split_own(text):
    """(her own saved activity records, everything else). Her records are the JSON list after
    'These are your saved solo activities:' and the per-activity timeline lines."""
    own, rest = [], []
    for line in text.split('\n'):
        if 'These are your saved solo activities: ' in line:
            head, js = line.split('These are your saved solo activities: ', 1)
            rest.append(head + 'These are your saved solo activities: <her records>')
            own.append(js)
        elif line.startswith("* '") or line.startswith('  - '):
            own.append(line)
        elif line.startswith('My canvas "') and 'was not saved by me' in line:
            own.append(line)   # a fact about her own open canvas, built from its title
        elif line.startswith('Open threads in my own work') or line.startswith('The last quiet opportunity ended'):
            own.append(line)
        else:
            rest.append(line)
    return '\n'.join(own), '\n'.join(rest)


def part_bc(turns):
    free, cont = [], []
    for t in turns:
        req = t.get('request') or ''
        if t.get('speaker') is not None or not req:
            continue
        if req.startswith('This is an optional quiet opportunity') or req.startswith('This is your own private activity choice'):
            new = her_choice.free_prompt()
            free.append({'at': bst(t['at']), 'old_hits': hits(req), 'new_hits': hits(new)})
        elif req.startswith('This is your quiet time'):
            cut = _cut(req)
            own, rest = _split_own(cut)
            rest += '\n' + her_choice.LOOK_HINT
            cont.append({'at': bst(t['at']), 'old_hits': hits(_split_own(req)[1]), 'new_hits': hits(rest),
                         'her_own_records_hits': hits(own), 'old_chars': len(req), 'new_chars': len(cut)})
    return free, cont


def part_d(people_path):
    import people
    people.STATE_PATH = people_path
    old = people.known_names()[:4]
    new = [n for n in people.known_names(kinds=('person',)) if (people.rhythm(n) or '').strip()][:4]
    kinds = {n: (people._load().get(n) or {}).get('kind', 'person') for n in old}
    return {'old': old, 'old_kinds': kinds, 'new': new}


def part_e(turns, paint_rows):
    chats = [t for t in turns if t.get('speaker') is not None and t.get('request')]
    out = []
    for r in paint_rows:
        at = float(r.get('began') or 0)
        before = [t for t in chats if float(t['at']) < at]
        old = before[-1] if before else None
        keep = [t for t in before if not her_choice.is_check_row(t)]
        new = keep[-1] if keep else None
        out.append({'at': bst(at), 'old': (old or {}).get('speaker'), 'old_said': ((old or {}).get('request') or '')[:60],
                    'new': (new or {}).get('speaker'), 'new_said': ((new or {}).get('request') or '')[:60]})
    checks = [{'at': bst(t['at']), 'said': t['request'][:80]} for t in chats if her_choice.is_check_row(t)]
    return out, checks


def part_f():
    d = tempfile.mkdtemp(prefix='hc_empty_')
    her_choice._HERE = d
    her_choice._brain = lambda: None
    import recent_dialogue
    recent_dialogue.view = lambda *a, **k: {'exchanges': []}
    looks = {w: her_choice.look(w) for w in ('mood', 'diary', 'last_conversation', 'charter', 'values')}
    p = her_choice.free_prompt()
    return {'free_prompt': p, 'free_prompt_hits': hits(p), 'looks': looks,
            'ok': bool(p) and not hits(p) and all(v.get('what') for v in looks.values())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--turns', required=True)
    ap.add_argument('--paint', required=True)
    ap.add_argument('--people', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    for name in her_choice.SWITCHES:
        os.environ.pop(name, None)
    turns = sorted(load_jsonl(a.turns), key=lambda t: float(t.get('at') or 0))
    paint_rows = load_jsonl(a.paint)
    A = part_a(paint_rows)
    B, C = part_bc(turns)
    D = part_d(a.people)
    E, checks = part_e(turns, paint_rows)
    F = part_f()
    bad = ([r for r in A if r['new_hits'] or r['new_has_facts']] + [r for r in B if r['new_hits']]
           + [r for r in C if r['new_hits']])
    agents = [n for n, k in D['old_kinds'].items() if k == 'agent']
    summary = {
        'paint_asks': len(A), 'paint_asks_old_with_injected': sum(1 for r in A if r['old_hits'] or r['old_has_facts']),
        'paint_asks_new_with_injected': sum(1 for r in A if r['new_hits'] or r['new_has_facts']),
        'free_turns': len(B), 'free_old_with_subjects': sum(1 for r in B if r['old_hits']),
        'free_new_with_subjects': sum(1 for r in B if r['new_hits']),
        'continuation_turns': len(C), 'cont_old_system_text_with_subjects': sum(1 for r in C if r['old_hits']),
        'cont_new_system_text_with_subjects': sum(1 for r in C if r['new_hits']),
        'cont_her_own_records_naming_a_colour_or_rhythm': sum(1 for r in C if r['her_own_records_hits']),
        'cont_chars_old_avg': round(sum(r['old_chars'] for r in C) / max(1, len(C))),
        'cont_chars_new_avg': round(sum(r['new_chars'] for r in C) / max(1, len(C))),
        'curiosity_people_old': D['old'], 'curiosity_people_old_agents': agents, 'curiosity_people_new': D['new'],
        'wren_checks_found': len(checks), 'paint_asks_whose_last_conversation_was_a_check_old':
            sum(1 for e in E if e['old'] == 'Wren' and her_choice.is_check(e['old_said'])),
        'no_records_free_choice_ok': F['ok'], 'failures': len(bad) + (0 if F['ok'] else 1),
    }
    with open(a.out, 'w', encoding='utf-8') as fh:
        json.dump({'summary': summary, 'paint': A, 'free': B, 'continuation': C, 'people': D,
                   'last_conversation': E, 'checks': checks, 'no_records': F}, fh, indent=1, ensure_ascii=False)
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0 if not bad and F['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
