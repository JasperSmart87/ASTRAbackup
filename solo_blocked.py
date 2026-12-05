"""ASTRA_SOLO_BLOCKED_NOTE (batch 20261017-solo-wrapup): a blocked next step is named in the next prompt.

On 17 Oct six solo turns in a row (13:17-13:48 BST) ran out of rounds on two paint activities and saved
nothing. One hit "That stroke did not parse: unknown shape 'gradient'"; because each turn still ended with
finish_task (end_reason native_stop), the existing "last quiet opportunity ended incomplete" note never
showed that error, and the impossible next_step was offered again unchanged.

after_turn(receipts, turn_id, now): if the turn's activity (the first one it read or saved) was not saved
and the turn reached its round limit, or any tool refused a step as unsupported or unparseable, keep a short
note for that activity at its current revision in activity_blocked.json (code-written, counts and quoted
tool errors only). A save of that activity clears its note.
annotate(choices): adds 'blocked' to an offered activity whose revision still matches the note, so the
next prompt says the step looks blocked, quotes the error, asks her to rewrite it as something her tools
can do or pause it, and (after a paint turn) to keep working on the open canvas instead of opening a new one.
0/unset: daily_agenda never imports this module.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

PATH = Path(__file__).parent / 'activity_blocked.json'
SWITCH = 'ASTRA_SOLO_BLOCKED_NOTE'
SAVES = ('update_activity', 'set_activity_review')
TOUCH = ('read_activity',) + SAVES
_UNSUPPORTED = re.compile(
    r"did not parse|unknown (?:shape|command|action|option|mode|brush|tool|colou?r)|unsupported|not supported"
    r"|could not parse|cannot parse|tool unavailable|no such (?:command|shape|tool)", re.I)


def on() -> bool:
    return os.environ.get(SWITCH, '0').strip() == '1'


def _load() -> dict:
    try:
        book = json.loads(PATH.read_text(encoding='utf-8'))
        return book if isinstance(book, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(book: dict) -> None:
    tmp = PATH.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(book, indent=1, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, PATH)


def _name(receipt) -> str:
    return str((receipt.get('arguments') or {}).get('action') or (receipt.get('call') or {}).get('name') or '')


def _args(receipt) -> dict:
    args = receipt.get('tool_arguments') or receipt.get('arguments')
    if isinstance(args, dict):
        return args
    raw = (receipt.get('call') or {}).get('arguments')
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _focus(receipts):
    """The activity the turn worked on: the first one it read or saved, with the revision it saw."""
    for r in receipts:
        if r.get('success') and _name(r) in TOUCH:
            ident = _args(r).get('identity')
            if ident:
                res = r.get('result') if isinstance(r.get('result'), dict) else {}
                return str(ident), res.get('revision')
    return None, None


def _saved(receipts, ident) -> bool:
    return any(r.get('success') and _name(r) in SAVES and str(_args(r).get('identity') or '') == ident
               and not (isinstance(r.get('result'), dict) and r['result'].get('error'))
               for r in receipts)


def _limit_reached(receipts) -> bool:
    return any(_name(r) == 'decision_budget'
               or (isinstance(r.get('result'), dict) and r['result'].get('wrapup_round') and not r['result'].get('implied_by'))
               for r in receipts)


def _refusal(receipts):
    for r in receipts:
        if r.get('success') is False and _UNSUPPORTED.search(str(r.get('error') or '')):
            first = str(r.get('error') or '').strip().splitlines()[0]
            return _name(r) or 'tool', first[:220]
    return None, None


def offered_on() -> bool:
    """ASTRA_SOLO_BLOCKED_OFFERED (batch 20261017-unstick): a turn that read and saved nothing is noted
    against every activity it was offered. On 17 Oct the 15:27, 15:33 and 15:55 BST turns went straight
    to paint, so _focus found no activity and no note was ever written. 0/unset: as before."""
    return os.environ.get('ASTRA_SOLO_BLOCKED_OFFERED', '0').strip() == '1'


def after_turn(receipts, turn_id='', now=None, offered=None) -> dict | None:
    """Record (or clear) the blocked-step note for the activity this solo turn worked on."""
    receipts = [r for r in (receipts or []) if isinstance(r, dict)]
    ident, revision = _focus(receipts)
    if not ident:
        if offered and offered_on():
            return _after_offered(receipts, turn_id, now, offered)
        return None
    book = _load()
    if _saved(receipts, ident):
        if book.pop(ident, None) is not None:
            _save(book)
        return None
    tool, error = _refusal(receipts)
    limit = _limit_reached(receipts)
    if not error and not limit:
        return None
    note = {'rev': revision, 'at': round(float(now or time.time()), 3), 'turn': str(turn_id)[:36],
            'limit_reached': bool(limit), 'tool': tool, 'error': error,
            'painted': any(_name(r) == 'paint' for r in receipts),
            'turns': int((book.get(ident) or {}).get('turns', 0)) + 1 if (book.get(ident) or {}).get('rev') == revision else 1}
    book[ident] = note
    _save(book)
    return note


def _after_offered(receipts, turn_id, now, offered) -> dict | None:
    """ASTRA_SOLO_BLOCKED_OFFERED: the turn touched no activity; note each offered one it left unsaved."""
    tool, error = _refusal(receipts)
    limit = _limit_reached(receipts)
    if not error and not limit:
        return None
    book = _load()
    painted = any(_name(r) == 'paint' for r in receipts)
    written = {}
    for item in offered:
        ident = str((item or {}).get('id') or '')
        if not ident or _saved(receipts, ident):
            continue
        revision = (item or {}).get('revision')
        prev = book.get(ident) or {}
        written[ident] = {'rev': revision, 'at': round(float(now or time.time()), 3), 'turn': str(turn_id)[:36],
                          'limit_reached': bool(limit), 'tool': tool, 'error': error, 'painted': painted,
                          'offered_only': True,
                          'turns': int(prev.get('turns', 0)) + 1 if prev.get('rev') == revision else 1}
    if not written:
        return None
    book.update(written)
    _save(book)
    return written


def _text(note) -> dict:
    why = []
    if note.get('error'):
        why.append(f"{note.get('tool') or 'a tool'} refused a step: \"{note['error']}\"")
    if note.get('limit_reached'):
        n = int(note.get('turns') or 1)
        if note.get('offered_only'):
            why.append('my last quiet turn ran out of rounds without reading or saving it' if n == 1
                       else f'my last {n} quiet turns ran out of rounds without reading or saving it')
        else:
            why.append('my last turn on it ran out of rounds without saving' if n == 1
                       else f'my last {n} turns on it ran out of rounds without saving')
    ask = ('This next step looks blocked. Rewrite next_step with update_activity as something my tools can actually do, '
           'or pause it with set_activity_review. Do not repeat the refused operation.')
    if note.get('painted'):
        ask += ' A canvas may still be open from that turn: keep working on it (paint look first) rather than opening a new one.'
    return {'why': '; '.join(why), 'ask': ask}


def annotate(choices) -> int:
    """Add 'blocked' to each offered activity whose note still matches its revision. Returns how many."""
    book = _load()
    marked = 0
    for choice in choices or []:
        note = book.get(str(choice.get('id') or ''))
        if not note or note.get('rev') != choice.get('revision'):
            continue
        choice['blocked'] = _text(note)
        if os.environ.get('ASTRA_SOLO_NOTES_FACTS', '0').strip() == '1':
            # ASTRA_SOLO_NOTES_FACTS (Wren, 20 Oct 2026): what happened, not what to do -- the same 'why', and facts
            # (revision, the tool's own accepted form, the canvas now) in place of the 'ask'. 0/unset: as before.
            try:
                import solo_notes_facts  # noqa: PLC0415
                choice['blocked'] = solo_notes_facts.blocked(note, choice['blocked']['why'])
            except Exception:  # noqa: BLE001 - the old note stays
                pass
        marked += 1
    return marked
