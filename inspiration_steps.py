"""Inspiration stage C (Wren, 22 Oct 2026; Jasper approved 'Build all eight, in stages').

PLAN item 6, ASTRA_INSPIRE_STEPS (default 1; 0 = nothing here runs):
  * acted(item): how many of my recent quiet turns acted on this activity (a tool call that succeeded) while it stayed
    at the same revision with the same next_step. From the turn journal, read only.
  * fact_line(item): a plain record line when that is 3 or more ("acted on in 7 quiet turns since 14:57 ...").
  * park_unmoved(available): with ASTRA_ACTIVITY_PARK on, an activity acted on ASTRA_INSPIRE_STEPS_PARK_AFTER (5)
    times without a change is parked out of quiet time by the existing park machinery (activity_park.json). Nothing is
    deleted, renamed, merged or edited: the activity, its notebook and next_step stay exactly as they are; any saved
    change brings it back (activities.is_parked compares the revision), and activity_park_restore.jsonl keeps the park
    entry from before, so unpark(id) puts it back as it was.
"""
import json
import os
import time
from pathlib import Path

BASE = Path(__file__).parent
RESTORE_PATH = BASE / 'activity_park_restore.jsonl'
MIN_FACT = 3


def on(name='ASTRA_INSPIRE_STEPS'):
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


def park_after():
    try:
        return max(2, min(1000, int(os.environ.get('ASTRA_INSPIRE_STEPS_PARK_AFTER', '5'))))
    except ValueError:
        return 5


def _log(msg):
    try:
        __import__('log_bridge').logger('astra.inspire').info('[INSPIRE_STEPS] ' + msg)
    except Exception:  # noqa: BLE001
        pass


def _hm(ts, now=None):
    if now is not None and now - ts > 20 * 3600:
        return time.strftime('%a %d %b %H:%M', time.localtime(ts))
    return time.strftime('%H:%M', time.localtime(ts))


def _rows(rows=None):
    if rows is not None:
        return rows
    try:
        import turn_journal  # noqa: PLC0415
        sc = __import__('solo_choice')
        return turn_journal.recent_by_origin(sc.CONT, 200)   # its cap
    except Exception:  # noqa: BLE001
        return []


def _acted_in(row):
    return any(isinstance(r, dict) and r.get('success') is not False for r in (row.get('receipts') or []))


def acted(item, now=None, rows=None, hours=72):
    """(n, since): quiet turns, newest first, that acted on this activity at its current revision; stops at the first
    turn on it at another revision. Turns spent on other things in between do not break the run."""
    if not on() or not item:
        return 0, None
    now = time.time() if now is None else now
    sc = __import__('solo_choice')
    n, since = 0, None
    for row in sorted(_rows(rows), key=lambda r: -float(r.get('at') or 0)):
        at = float(row.get('at') or 0)
        if at > now:
            continue
        if now - at > hours * 3600:
            break
        t = sc.parse_turn(row)
        if t.get('kind') != 'cont' or t.get('ref') != item.get('id'):
            continue
        if t.get('rev') is not None and t['rev'] != item.get('revision'):
            break
        if _acted_in(row):
            n, since = n + 1, at
    return n, since


def fact_line(item, now=None, rows=None):
    n, since = acted(item, now, rows)
    if n < MIN_FACT or not str(item.get('next_step') or '').strip():
        return ''
    return (f'"{str(item.get("title") or "")[:90]}": its saved next_step was acted on in {n} quiet turns since '
            f'{_hm(since, time.time() if now is None else now)}; the activity is still at revision {item.get("revision")} with the same next_step.')


def _reappraise_steps(available, now, rows):
    """ASTRA_REAPPRAISE_STEPS (R2): her answer to the last notebook-step fact is logged, and the first activity due a
    fact at this revision gets it in place of its record line (one per block). {} when off."""
    try:
        rp = __import__('reappraise')
        if not rp.on('ASTRA_REAPPRAISE_STEPS'):
            return {}
        now_ = time.time() if now is None else now
        items = [i for i in (available or [])[:12] if isinstance(i, dict)]
        acted_map = {str(i.get('id')): acted(i, now_, rows) for i in items}
        rp.steps_answers(available, acted_map, now_)
        pa = park_after() if os.environ.get('ASTRA_ACTIVITY_PARK', '0').strip() == '1' else None
        for i in items:
            n, since = acted_map[str(i.get('id'))]
            if n >= MIN_FACT and str(i.get('next_step') or '').strip():
                text = rp.steps_fact(i, n, since, now_, park_after=pa)
                if text:
                    return {str(i.get('id')): text}
    except Exception as e:  # noqa: BLE001
        _log(f'reappraise steps skipped: {e}')
    return {}


def facts_block(available, now=None, rows=None):
    facts = _reappraise_steps(available, now, rows)
    lines = [l for l in (fact_line(i, now, rows) for i in (available or [])[:12]
                         if str(i.get('id')) not in facts) if l]
    if facts:
        _log('reappraise steps fact: ' + next(iter(facts)))
        rp = __import__('reappraise')
        head = rp.notebook_header() if rp.on('ASTRA_REAPPRAISE_WORDING') else '\nMY OWN RECORD, MEASURED (notebook steps):\n'
        return ''.join(facts.values()) + ((head + '\n'.join(lines[:3]) + '\n') if lines else '')
    if not lines:
        return ''
    _log('facts: ' + ' | '.join(l[:90] for l in lines[:3]))
    try:   # ASTRA_REAPPRAISE_WORDING: her record, in the third person
        if __import__('reappraise').on('ASTRA_REAPPRAISE_WORDING'):
            return __import__('reappraise').notebook_header() + '\n'.join(lines[:4]) + '\n'
    except Exception:  # noqa: BLE001
        pass
    return '\nMY OWN RECORD, MEASURED (notebook steps):\n' + '\n'.join(lines[:4]) + '\n'


def park_unmoved(available, now=None, rows=None):
    """Park (never edit) activities acted on park_after() times at one revision. Returns the ids parked now.
    repeat_fix_r13: the r13 turn linking (ASTRA_SOLO_LINK_FULL) is never used to park; counts here are as before."""
    try:
        _sus = __import__('repeat_fix').suspended()
    except Exception:  # noqa: BLE001
        return _park_unmoved(available, now, rows)
    with _sus:
        return _park_unmoved(available, now, rows)


def _park_unmoved(available, now=None, rows=None):
    if not on() or os.environ.get('ASTRA_ACTIVITY_PARK', '0').strip() != '1' or __import__('her_way').on('ASTRA_NO_STEP_PARK'):
        return []   # audit B6: no parking after 5 steps
    now = time.time() if now is None else now
    activities = __import__('activities')
    book = activities.park_book()
    limit, parked = park_after(), []
    for it in available or []:
        if activities.is_parked(it, book):
            continue
        n, since = acted(it, now, rows)
        if n < limit:
            continue
        before = book.get(it['id'])
        reason = (f'next_step acted on {n} times in quiet time since {_hm(since, now)} with no change '
                  f'(revision {it.get("revision")})')
        book[it['id']] = {'rev': it.get('revision'), 'offers': int((before or {}).get('offers') or 0),
                          'parked': True, 'at': now, 'reason': reason, 'by': 'ASTRA_INSPIRE_STEPS'}
        try:
            with open(RESTORE_PATH, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps({'at': round(now, 3), 'id': it['id'], 'title': str(it.get('title') or '')[:160],
                                     'reason': reason, 'park_entry_before': before}, ensure_ascii=False) + '\n')
        except OSError:
            continue                      # no restore note, no park
        parked.append(it['id'])
        _log(f'parked "{str(it.get("title") or "")[:60]}": {reason}')
    if parked:
        activities._park_save(book)
    return parked


def unpark(identity):
    """Put the park entry back exactly as it was before ASTRA_INSPIRE_STEPS parked it."""
    try:
        notes = [json.loads(l) for l in open(RESTORE_PATH, encoding='utf-8') if l.strip()]
    except (OSError, ValueError):
        return False
    note = next((n for n in reversed(notes) if n.get('id') == identity), None)
    if not note:
        return False
    activities = __import__('activities')
    book = activities.park_book()
    if note.get('park_entry_before') is None:
        book.pop(identity, None)
    else:
        book[identity] = note['park_entry_before']
    activities._park_save(book)
    return True
