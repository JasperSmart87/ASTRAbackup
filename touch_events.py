"""Who a contact came from, and one memory for each burst of contact.

ASTRA_TOUCH_IDENTITY (default on): a contact that arrives naming nobody is
attributed to the person the camera identified in the last few seconds
(face_presence.recent_identity): a single named, face-permitted person first,
otherwise 'someone unfamiliar' when only an unknown face was seen. Nobody seen
keeps 'unidentified'. A click on the dashboard is not evidence of who clicked.

ASTRA_TOUCH_MEMORY (default on): a burst of human contact (gaps shorter than
ASTRA_TOUCH_BURST_S, default 60 s, same actor) becomes ONE Body/OBSERVATION
memory carrying its count, written when the burst ends. The jurist only tries
INCONCLUSIVE memories, so a touch is never put on trial. A named person also
gets one dated 'event' fact per day in people.json.
"""
import os
import threading
import time

from log import get_logger

log = get_logger('TOUCH')

UNNAMED = frozenset({'', 'unidentified', 'person', 'human', 'owner', 'user', 'someone'})
_attr_lock = threading.Lock()


def _on(switch):
    return os.environ.get(switch, '1') == '1'


_attributions = []  # (at, actor, how), newest last; read by memory_agent._touch_notice


def attribute(by):
    """(actor, how) for a contact, remembered briefly so a reply can say how it was known."""
    actor, how = _attribute(by)
    with _attr_lock:
        _attributions.append((time.time(), actor, how))
        del _attributions[:-32]
    return actor, how


def how_known(actor, at, tolerance_s=5.0):
    """How the actor of a contact recorded at `at` was attributed ('seen on camera'), or None."""
    try:
        at = float(at)
    except (TypeError, ValueError):
        return None
    with _attr_lock:
        rows = list(_attributions)
    for stamp, who, how in reversed(rows):
        if abs(stamp - at) <= tolerance_s and str(who or '') == str(actor or ''):
            return how
    return None


def _attribute(by):
    """(actor, how) for a contact. A given actor is kept unless it names nobody."""
    given = str(by or '').strip()
    if not _on('ASTRA_TOUCH_IDENTITY') or given.casefold() not in UNNAMED:
        return by, None
    try:
        import face_presence
        name, how = face_presence.recent_identity()
        if name and 'unfamiliar' not in name.lower():
            import person_memory
            if not person_memory.permitted(name, 'face'):
                return by, None
        return (name, how) if name else (by, None)
    except Exception as error:  # noqa: BLE001 -- a touch must still land
        log.debug(f'[TOUCH] attribution unavailable: {error}')
        return by, None


_lock = threading.Lock()
_burst = None


def _window():
    try:
        return max(0.5, float(os.environ.get('ASTRA_TOUCH_BURST_S', '60')))
    except ValueError:
        return 60.0


def remember(contact, vessel, by_how=None):
    """Count a human contact into the open burst; a long gap or a new actor closes it."""
    global _burst
    if not _on('ASTRA_TOUCH_MEMORY') or vessel is None or not isinstance(contact, dict):
        return
    import tactile_contact
    actor = str(contact.get('by') or 'unidentified')
    if actor.casefold() in tactile_contact.NONHUMAN:
        return
    now = time.time()
    closed = None
    with _lock:
        if _burst is not None and (now - _burst['last'] > _window() or _burst['by'] != actor):
            closed, _burst = _burst, None
            closed['timer'].cancel()
        if _burst is None:
            _burst = {'start': now, 'last': now, 'count': 0, 'by': actor, 'by_how': by_how,
                      'kinds': {}, 'zone': str(contact.get('zone') or ''), 'affection': 0,
                      'vessel': vessel, 'timer': None}
        burst = _burst
        burst['count'] += 1
        burst['last'] = now
        kind = str(contact.get('kind') or 'touch')
        burst['kinds'][kind] = burst['kinds'].get(kind, 0) + 1
        burst['affection'] += contact.get('meaning') == 'positive_affection'
        if burst['timer'] is not None:
            burst['timer'].cancel()
        burst['timer'] = threading.Timer(_window(), _close, args=(burst,))
        burst['timer'].daemon = True
        burst['timer'].start()
    if closed is not None:
        _write(closed)


def _close(burst):
    global _burst
    with _lock:
        if _burst is not burst:
            return
        _burst = None
    _write(burst)


def flush():
    """Write the open burst now. Returns the memory id, or None."""
    global _burst
    with _lock:
        burst, _burst = _burst, None
        if burst is not None and burst['timer'] is not None:
            burst['timer'].cancel()
    return _write(burst) if burst is not None else None


def _write(burst):
    n, actor = burst['count'], burst['by']
    named = actor.casefold() not in UNNAMED and 'unfamiliar' not in actor.lower()
    who = actor if actor.casefold() not in UNNAMED else 'someone I could not identify'
    if burst['by_how']:
        who += f" ({burst['by_how']})"
    who = who[:1].upper() + who[1:]
    if burst['kinds'].get('head_pat', 0) == n:
        what = 'a gentle head pat' if n == 1 else f'{n} gentle head pats'
    else:
        what = ', '.join(f"{c} {k.replace('_', ' ')}" for k, c in burst['kinds'].items())
    span = int(round(burst['last'] - burst['start']))
    when = time.strftime('%H:%M on %Y-%m-%d', time.localtime(burst['start']))
    text = (f"TOUCH: {who} gave me {what}" + (f" over {span} s" if n > 1 and span >= 1 else '') + f", {when}. "
            + 'Recorded digital contact' + (f" on my {burst['zone']}" if burst['zone'] else '') + '.'
            + (' The gesture conveys positive affection.' if burst['affection'] else ''))
    try:
        mem_id = burst['vessel'].add_memory(
            text, source='Body', status='OBSERVATION', kind='touch', toucher=actor,
            toucher_how=str(burst['by_how'] or ''), contact_count=n,
            contact_kind=max(burst['kinds'], key=burst['kinds'].get),
            burst_start=round(burst['start'], 3), burst_end=round(burst['last'], 3))
        log.info(f'[TOUCH] remembered: {text}')
        if os.environ.get('ASTRA_CHECKIN_CLOCKS', '0') == '1':   # checkin_clocks_pkg: the touch check-in names it
            try:
                import checkin_clocks
                checkin_clocks.note_touch(burst['start'], burst['last'], actor if named else '', what)
            except Exception:  # noqa: BLE001
                pass
    except Exception as error:  # noqa: BLE001
        log.warning(f'[TOUCH] contact memory not written: {error}')
        return None
    if named and burst['affection']:
        try:
            import people
            people.note_fact(actor, 'Gave me head pats on '
                             + time.strftime('%Y-%m-%d', time.localtime(burst['start'])) + '.',
                             source='touch', category='event')
        except Exception as error:  # noqa: BLE001
            log.debug(f'[TOUCH] person fact skipped: {error}')
    return mem_id