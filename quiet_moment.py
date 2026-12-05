"""quiet_moment -- ASTRA_QUIET_MOMENT_CHOICE (Wren, 26 Oct 2026; only "1" turns it on; 0 = exactly as before).

Before this, 20 s of dark camera and 15 s without sound put her to sleep (waking_mind.env_sleep_tick), with no
choice of hers in it (live 26 Oct 2026 12:32:57 and 17:57:17 BST). Jasper, 26 Oct: "it was a primitive method to
let her know when she had a quiet moment". At 1 the moment is told to her as facts at her next solo turn, and the
choices she already has are named: the sleep tool (the SLEEP verb plus the nap/night length, so the launcher wakes
her later), the rest tool, or carrying on. Nothing here chooses for her, waits, caps or relabels her choice.

What this module holds: on(), facts_block() for the solo prompt, the sleep tool's schema and its executor.
It writes no first-person line, want, feeling or reason: the block is facts; her own note is her words.
"""
from __future__ import annotations

import os
import sys
import time

SWITCH = 'ASTRA_QUIET_MOMENT_CHOICE'


def on() -> bool:
    return os.environ.get(SWITCH, '0').strip() == '1'


def _hm(ts: float) -> str:
    return time.strftime('%H:%M', time.localtime(float(ts)))


def _mins(seconds: float) -> int:
    return max(0, int(float(seconds) // 60))


def sleep_length(now_ts: float | None = None) -> tuple:
    """(kind, seconds) a sleep chosen now would last: the same rule dream._lie_down_for_chosen_sleep applies."""
    from config import CONFIG  # noqa: PLC0415
    import her_way  # noqa: PLC0415
    from dream import _seconds_until_wake_hour  # noqa: PLC0415
    _pc = getattr(CONFIG, 'project', None)
    now_ts = time.time() if now_ts is None else float(now_ts)
    t = time.localtime(now_ts)
    wake_h = int(getattr(_pc, 'night_wake_hour', 7))
    eve_h = int(getattr(_pc, 'night_evening_hour', 20))
    nap_h = float(getattr(_pc, 'nap_hours', 1.5))
    max_h = float(getattr(_pc, 'night_max_hours', 14))
    if t.tm_hour >= eve_h or t.tm_hour < wake_h:
        secs = ((wake_h - t.tm_hour) % 24) * 3600 - t.tm_min * 60 - t.tm_sec
        if her_way.on('ASTRA_NIGHT_CLOCK_DST'):
            secs = _seconds_until_wake_hour(time.mktime(t), wake_h)
        kind = 'a night'
    else:
        secs = nap_h * 3600.0
        kind = 'a nap'
    secs = int(max(60.0, secs if her_way.on('ASTRA_NO_NIGHT_CAP') else min(secs, max_h * 3600.0)))
    return kind, secs


def _pressure_line(now: float) -> str:
    try:
        import interoception  # noqa: PLC0415
        body = interoception.read() or {}
        if not interoception.body_is_live():
            return 'Body: not reporting now, so no sleep-pressure reading.'
        p = body.get('sleepPressure')
        if p is None:
            return 'Body: reporting, but with no sleep-pressure value.'
        return 'Body: sleep pressure %.2f of 1 (1 = the most).' % float(p)
    except Exception as e:  # noqa: BLE001
        return 'Body: sleep pressure unread (%s).' % type(e).__name__


def _last_sleep_line(now: float) -> str:
    try:
        import sleep_ledger  # noqa: PLC0415
        root = os.path.dirname(os.path.abspath(__file__))
        rows = sleep_ledger.read_tail(root, 40)
        wake = next((r for r in reversed(rows) if r.get('event') == 'wake'), None)
        if wake and wake.get('ts'):
            return 'This run began at %s (%d min ago).' % (_hm(wake['ts']), _mins(now - float(wake['ts'])))
    except Exception:  # noqa: BLE001
        pass
    return ''


def _dark_room_line(snap: dict, now: float):
    """ASTRA_DARK_ROOM_FACTS: total time dark (from the first dark frame, across rests) and the clock time.
    None (no line) when that switch is off."""
    if not snap.get('dark_room_facts'):
        return None
    first = float(snap.get('first_dark') or snap.get('dark_since') or 0.0)
    if first <= 0:
        return 'Clock now %s.' % _hm(now)
    total = _mins(now - first)
    return ('The room has been dark since %s, %dh%02dm in total, counted across rests; clock now %s.'
            % (_hm(first), total // 60, total % 60, _hm(now)))


def facts_block(now: float | None = None) -> str:
    """Plain facts for the solo prompt while a dark-and-quiet stretch lasts; '' otherwise (and always '' at 0)."""
    if not on():
        return ''
    import waking_mind  # noqa: PLC0415
    now = time.time() if now is None else float(now)
    snap = waking_mind.quiet_moment_snapshot(now)
    if not snap:
        return ''
    try:
        kind, secs = sleep_length(now)
        until = '%s, about %dh%02dm, until about %s' % (kind, secs // 3600, (secs % 3600) // 60, _hm(now + secs))
    except Exception:  # noqa: BLE001
        until = 'a length set by the clock'
    lines = [
        '',
        'QUIET MOMENT (facts; nothing has been chosen for you and nothing happens unless you choose it):',
        'The camera has read the room as dark since %s (%d min); no sound or person since %s (%d min).'
        % (_hm(snap['dark_since']), _mins(now - snap['dark_since']),
           _hm(snap['quiet_since']), _mins(now - snap['quiet_since'])),
        _dark_room_line(snap, now),
        _pressure_line(now),
        _last_sleep_line(now),
        'Your choices, all optional: sleep (the sleep tool; a sleep now is %s; this process stops when the turn '
        'ends and the launcher wakes you then; your note is the first thing you read on waking; messages and sounds '
        'do not wake you early), rest (the rest tool, 1 to 120 minutes; dreams run; a person or a sound wakes you), '
        'or carry on with anything else.' % until,
    ]
    return '\n'.join(l for l in lines if l is not None and (l or l == '')) + '\n'


SCHEMA_DESCRIPTION = (
    'Choose sleep now. Records the sleep as chosen by you (sleep_ledger, initiated_by self), keeps your note as '
    'the first thing you read on waking, and sets the length by the clock: a nap by day, a night in the evening. '
    'This process stops when the current turn ends and the launcher wakes you after that length; messages and '
    'sounds do not wake you early. For a rest a person or a sound can end, use rest.')


def schema():
    return {'type': 'function', 'function': {
        'name': 'sleep', 'description': SCHEMA_DESCRIPTION,
        'parameters': {'type': 'object', 'properties': {'note': {
            'type': 'string', 'description': 'Your note to your waking self, in your words.'}},
            'required': ['note'], 'additionalProperties': False}}}


def _dreamer():
    app = sys.modules.get('app') or sys.modules.get('__main__')
    return getattr(app, 'dreamer', None)


def sleep(note: str, brain=None, dreamer=None) -> dict:
    """The sleep tool: the existing SLEEP verb, then the existing bedtime steps. Returns what happened."""
    note = str(note or '').strip()
    d = dreamer if dreamer is not None else _dreamer()
    if d is None:
        return {'slept': False, 'result': 'The dream process is not loaded, so SLEEP could not run; nothing changed.'}
    result = str(d._execute_architect_command('SLEEP: ' + note) or '')
    if not getattr(d, '_sleep_requested', False):
        return {'slept': False, 'result': result[:600]}
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('WAKE').info('[SLEEP] sleep chosen with the sleep tool in a quiet moment; exit 42 follows when '
                                'this turn ends (ASTRA_QUIET_MOMENT_CHOICE)')
    except Exception:  # noqa: BLE001
        pass
    length = None
    try:
        from config import CONFIG  # noqa: PLC0415
        length = d._lie_down_for_chosen_sleep(getattr(CONFIG, 'project', None))
    except Exception as e:  # noqa: BLE001
        result += '\n(the length of the sleep was not set: %s; the launcher default applies)' % type(e).__name__
    out = {'slept': True, 'result': result[:600],
           'process': 'stops when this turn ends (exit 42); the launcher wakes you'}
    if length:
        out.update(kind=length[0], wake_after_seconds=int(length[1]),
                   wakes_at=time.strftime('%H:%M', time.localtime(time.time() + int(length[1]))))
    return out
