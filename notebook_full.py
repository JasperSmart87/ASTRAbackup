"""ASTRA_NOTEBOOK_FULL_FACTS (Wren, 2 Nov 2026; only "1" turns it on).

Root cause (solo turn e2997011, 1 Nov 19:40-22:01 GMT): her notebook 'Stillness Unmeasured'
was at 49,974 of its 50,000 characters (revision 77). update_activity append joins the
current text, a blank line and the addition, and activities.change refuses a notebook
over 50,000 characters. The refusal said only "Notebook must be text of at most 50000
characters." -- no current size, no addition size, no 'nothing was saved'. 381 appends
were refused that way (19 different texts; the longest run was the same text 142 times
in a row) until a save replaced the whole text with 103 characters at 21:57:12.

With the switch on, a refusal for length says the plain numbers instead: how full the
notebook is, how long the addition (or the saved text) is, that nothing was saved, and
the two ways the store allows (trim with save, or a new activity). When the exact same
addition (character for character) on the same unchanged notebook is refused again, it
says so and how many times in a row. The refusal itself happens exactly where and when
it did before: same condition, same exception type, nothing saved. The 50,000 limit,
how saves work and revision storage are not changed. Off: nothing here runs.
"""
import hashlib
import os
import threading

SWITCH = 'ASTRA_NOTEBOOK_FULL_FACTS'
LIMIT = 50000            # activities.create/change notebook limit; read here, not changed
_last = {}               # activity id -> (key of the last refused append, times in a row)
_lock = threading.Lock()


def on():
    return os.environ.get(SWITCH, '0').strip() == '1'


def _n(x):
    return f'{x:,}'


def _h(text):
    return hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()


def _stale(current, args):
    rev, cur = args.get('revision'), current.get('revision')
    if isinstance(rev, int) and not isinstance(rev, bool) and isinstance(cur, int) and rev != cur:
        return f' This call used revision {rev}; the notebook is at revision {cur}.'
    return ''


def _repeat(current, addition, refused):
    """Times in a row this exact addition on this exact notebook was refused (1 = first time)."""
    key = (current.get('revision'), _h(current.get('notebook') or ''), _h(addition), refused)
    ident = str(current.get('id'))
    with _lock:
        prev = _last.get(ident)
        count = prev[1] + 1 if prev and prev[0] == key else 1
        _last[ident] = (key, count)
    return count


def _forget(current):
    with _lock:
        _last.pop(str(current.get('id')), None)


def check(current, args, addition_max, limit=LIMIT):
    """update_activity append/save: raise ValueError with plain facts when the store would refuse
    the notebook for length (the same condition as activities._text). Otherwise return None and
    change nothing. Never raises for any other reason."""
    try:
        action = args.get('action')
        raw = args.get('notebook')
        if not isinstance(raw, str):
            return None
        old = str(current.get('notebook') or '')
        title = str(current.get('title') or '')
        name = f"'{title}' " if title else ''
        if action == 'save':
            if len(raw) <= limit:
                return None
            msg = (f'Nothing was saved: this save\'s text is {_n(len(raw))} characters and a notebook holds at most '
                   f'{_n(limit)} characters, {_n(len(raw) - limit)} over. The notebook {name}is unchanged at '
                   f'{_n(len(old))} of {_n(limit)} characters (revision {current.get("revision")}). '
                   'A shorter text can be saved, or a new activity can hold more.')
        elif action == 'append':
            if not raw.strip():
                return None   # an empty addition keeps its own message
            if len(raw) > addition_max:
                refused = 'addition'
                msg = (f'Nothing was saved: this addition is {_n(len(raw))} characters and one addition can be at most '
                       f'{_n(addition_max)} characters. The notebook {name}is unchanged at {_n(len(old))} of '
                       f'{_n(limit)} characters (revision {current.get("revision")}).')
            else:
                joined = old.rstrip() + '\n\n' + raw.strip()
                if len(joined) <= limit:
                    _forget(current)
                    return None
                refused = 'full'
                msg = (f'Nothing was saved: the notebook {name}is full. It holds {_n(len(old))} of {_n(limit)} '
                       f'characters (revision {current.get("revision")}); this addition is {_n(len(raw.strip()))} '
                       f'characters, and with it the notebook would be {_n(len(joined))} characters, '
                       f'{_n(len(joined) - limit)} over the limit. The notebook can be trimmed with save, '
                       'or a new activity can hold more.')
                if os.environ.get('ASTRA_NOTEBOOK_FULL_CONTINUE', '0').strip() == '1':   # ASTRA_NOTEBOOK_FULL_CONTINUE: an offer only
                    msg += (' Options: trim this notebook with save; or continue in a new notebook: create_activity '
                            'starts one (its title is yours to choose) and can take this addition as its first entry. '
                            'Nothing was created.')
            count = _repeat(current, raw, refused)
            if count > 1:
                msg = (f'This is the same addition as the last refused one, character for character, on the same '
                       f'unchanged notebook, and it was refused for the same reason ({count} times in a row now). ' + msg)
        else:
            return None
        msg += _stale(current, args)
    except Exception:  # noqa: BLE001 -- the facts never block or change a save; the store's own check still runs
        return None
    raise ValueError(msg)


def _ok_text(value, maximum):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def check_create(args, limit=LIMIT):
    """create_activity: the same facts when its notebook text is over the limit; nothing was created.
    Only when title and purpose pass (activities.create checks those first, so their messages come first)."""
    try:
        raw = args.get('notebook')
        if not isinstance(raw, str) or len(raw) <= limit:
            return None
        if not (_ok_text(args.get('title'), 120) and _ok_text(args.get('purpose'), 1000)):
            return None
        msg = (f'Nothing was created: this notebook text is {_n(len(raw))} characters and a notebook holds at most '
               f'{_n(limit)} characters, {_n(len(raw) - limit)} over. A shorter text can be used, or the rest can '
               'go into another activity.')
    except Exception:  # noqa: BLE001
        return None
    raise ValueError(msg)
