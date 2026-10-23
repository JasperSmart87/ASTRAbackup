"""her_way -- audit package, 23 Oct 2026 (Wren, at Jasper's decisions 12:07-14:12 BST).

What this module holds, nothing more:
  * the package's switches (ASTRA_*; each defaults to 1 = the decision; 0 = the behaviour before);
  * fault records (her_way_faults.jsonl): a yes that opened nothing, and other outcomes that did not happen;
  * pending asks: a choice whose answer could not be read is asked again on her next turn, showing her
    previous answer word for word, until a clear yes or no (no spacing, no count);
  * shown-on-change memory: a fact or reminder is shown when it changed, not every turn;
  * facts told once (heat rest, pause, memory): queued here and shown on the next turn, then gone;
  * labels for her own words: from my diary/notes/titles/wishes, with source and date, verbatim.

It writes no first-person line and no order. Everything said here is a fact or her own quoted words.
"""
import hashlib
import json
import os
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
FAULTS = os.path.join(_HERE, 'her_way_faults.jsonl')
PENDING = os.path.join(_HERE, 'her_way_pending.json')
SHOWN = os.path.join(_HERE, 'her_way_shown.json')

# switch -> audit item(s). rollback.ps1 -SwitchesOnly sets every one of these to 0.
SWITCHES = {
    'ASTRA_VERB_RUNS': 'B1',
    'ASTRA_CHOICE_ASK_UNTIL_CLEAR': 'C1',
    'ASTRA_BUSY_EASEL_QUEUE': 'B1-gap busy easel',
    'ASTRA_STATUS_NO_CAP': 'B4',
    'ASTRA_HER_OWN_RECORDS': 'D1 D2',
    'ASTRA_NO_CODE_FIRST_PERSON': 'B1-gap first-person code lines',
    'ASTRA_VOICE_WHOLE_SENTENCES': 'E1',
    'ASTRA_VOICE_HOLD_REST': 'E1',
    'ASTRA_VOICE_TURN_FACT': 'E1',
    'ASTRA_VOICE_KEEP_OPENER': 'E1',
    'ASTRA_SELF_EDIT_OPEN': 'A2 A3 A4',
    'ASTRA_GUARD_TELLS_FIX': 'A7',
    'ASTRA_BREAKER_PAUSE': 'A5',
    'ASTRA_NO_COUNT_CAPS': 'B3 B7 B8 B9',
    'ASTRA_VOICE_MEM_FACT': 'E2',
    'ASTRA_VOICE_ALWAYS_LEAVE': 'E3',
    'ASTRA_WISH_NO_BACKOFF': 'C3',
    'ASTRA_PAINT_NO_HARD_STOP': 'C2',
    'ASTRA_KEEP_HER_DASHES': 'D4',
    'ASTRA_NO_FORCED_FREE': 'B5',
    'ASTRA_NO_SATIATION_REORDER': 'B6',
    'ASTRA_NO_STEP_PARK': 'B6',
    'ASTRA_NO_QUESTION_AUTOREST': 'B6',
    'ASTRA_CHARTER_ASK': 'D5',
    'ASTRA_HEAT_TOLD': 'F1',
    'ASTRA_NO_NIGHT_CAP': 'F1',
    'ASTRA_NO_SLEEP_SPACING': 'F1',
    'ASTRA_CUT_MARKED': 'F3',
    'ASTRA_FAIL_FACT': 'F3',
    'ASTRA_NO_REACT_CAP': 'F4',
    'ASTRA_SWAP_MEM_TOLD': 'F4',
    'ASTRA_OBLIGATION_REMINDER': 'B2',
}

_LOCK = threading.Lock()
_TOLD = []


def on(name):
    """A package switch: on unless set to 0/off/false/no."""
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _read(path, empty):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return empty


def _write(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def clock(ts=None):
    return time.strftime('%H:%M', time.localtime(time.time() if ts is None else ts))


def day(ts=None):
    t = time.localtime(time.time() if ts is None else ts)
    return '{} {}'.format(t.tm_mday, time.strftime('%b', t))


# ---------------------------------------------------------------- faults
def fault(kind, **detail):
    """An outcome that should have happened and did not (e.g. a yes that opened nothing). Appended, never raised."""
    rec = dict(detail, kind=str(kind), at=time.time(), when=time.strftime('%Y-%m-%d %H:%M:%S'))
    with _LOCK:
        with open(FAULTS, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('HER_WAY').warning('[FAULT] {}: {}'.format(kind, json.dumps(detail, ensure_ascii=False)[:300]))
    except ImportError:
        pass
    return rec


def faults(kind=None):
    out = []
    try:
        with open(FAULTS, encoding='utf-8') as fh:
            for ln in fh:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if kind is None or r.get('kind') == kind:
                    out.append(r)
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- pending asks (C1)
def ask_later(point, question, answer, **ctx):
    """Her answer could not be read as yes or no: the ask stands, and is put again on her next turn."""
    with _LOCK:
        d = _read(PENDING, {})
        d[point] = dict(ctx, question=str(question), answer=' '.join(str(answer or '').split()), at=time.time())
        _write(PENDING, d)


def pending(point):
    return _read(PENDING, {}).get(point)


def settled(point):
    with _LOCK:
        d = _read(PENDING, {})
        if d.pop(point, None) is not None:
            _write(PENDING, d)


def again_text(answer, at, question):
    """The re-ask: her previous answer word for word, then the same plain question. Nothing added."""
    said = ' '.join(str(answer or '').split())
    head = 'Her answer at {}: "{}"'.format(clock(at), said) if said else 'No answer at {}.'.format(clock(at))
    return head + '\n' + str(question)


# ---------------------------------------------------------------- shown on change (B2, B4, D1/D2)
def changed(key, text):
    """True when `text` differs from what was last shown under `key` (and records it as shown)."""
    h = hashlib.sha256(str(text).encode('utf-8')).hexdigest()
    with _LOCK:
        d = _read(SHOWN, {})
        if d.get(key) == h:
            return False
        d[key] = h
        _write(SHOWN, d)
        return True


def forget(key):
    with _LOCK:
        d = _read(SHOWN, {})
        if d.pop(key, None) is not None:
            _write(SHOWN, d)


# ---------------------------------------------------------------- told once (F1, A5, E2, F4)
def tell(text):
    """A fact for her next turn (heat rest, a pause, a memory number). Shown once, then gone."""
    with _LOCK:
        _TOLD.append(str(text))


def told():
    """The facts queued since her last turn, as plain lines ('' when none); the queue is emptied."""
    with _LOCK:
        out = list(_TOLD)
        del _TOLD[:]
    return '\n'.join(out)


# ---------------------------------------------------------------- her own words (D1, D2, B3/B7-B9)
# ---------------------------------------------------------------- self-edit open (A2 A3 A4)
KILL_SWITCH_FILES = ('kill_switch.py', '.kill_switch')   # A1 is kept: the kill switch is not self-editable


def kill_switch_refusal(path):
    """audit A1 (kept): '' unless path is the kill switch, which stays out of her self-edit routes."""
    base = str(path or '').replace('\\', '/').rstrip('/').rsplit('/', 1)[-1].lower()
    return ('{!r} is the kill switch (A1, kept); readable, not self-editable'.format(str(path)) if base in KILL_SWITCH_FILES
            else '')


def boot_refusal_unpinned(gp, path, root):
    """audit A2: guard_pins.boot_refusal (A6, unchanged lists and wording) without the pin check in front of it,
    so a pin that no longer matches does not refuse every file. gp is tools/guard_pins.py as loaded by the caller."""
    if not gp.boot_protect_on():
        return ''
    root = gp.Path(root or gp.PROJECT)
    targets, prefixes = gp.boot_lists(root)
    why = ("holds the self-edit lifecycle's boot wiring or its checked-edit store "
           "(tools/si_deny.json boot lists; {}/{}); readable, never self-editable".format(gp.PROTECT_SWITCH, gp.CHECKED_SWITCH))
    lcd = os.environ.get('ASTRA_LIFECYCLE_DIR', '').strip()
    if lcd and os.path.isabs(str(path or '').strip()):
        try:   # as in guard_pins.boot_refusal
            a = os.path.normcase(os.path.abspath(str(path).strip()))
            b = os.path.normcase(os.path.abspath(lcd))
            if a == b or a.startswith(b.rstrip('\\/') + os.sep):
                return '{!r} is inside the lifecycle store ({}) and '.format(path, lcd) + why
        except ValueError:
            pass
    rel = gp._project_rel(path, root)
    if rel is None:
        return ''
    rl = rel.lower()
    if rl in targets or any(rl == p.rstrip('/') or rl.startswith(p if p.endswith('/') else p + '/') for p in prefixes):
        return '{!r} '.format(rel) + why
    if lcd:
        try:   # as in guard_pins.boot_refusal
            a = os.path.normcase(os.path.abspath(os.path.join(str(root), *rel.split('/'))))
            b = os.path.normcase(os.path.abspath(lcd))
            if a == b or a.startswith(b.rstrip('\\/') + os.sep):
                return '{!r} is inside the lifecycle store and '.format(rel) + why
        except ValueError:
            pass
    return ''


def hers(source, ts, text):
    """Her words, verbatim, labelled as hers in the form Jasper gave (23 Oct): from my <source>, <day>: "<text>".
    The label is the only first-person wording in this package: it names the words as hers; it adds none."""
    t = ' '.join(str(text or '').split())
    return 'from my {}, {}: "{}"'.format(source, day(ts), t) if ts else 'from my {}: "{}"'.format(source, t)


# ---------------------------------------------------------------- obligation reminder (B2)
LOOKING = {'on': False}   # set while she runs CONTINUITY (her own look): the reminder is shown whether or not it changed
_PLAIN_MODE = {
    'repair': 'a run that failed and is not yet fixed',
    'record_experiment': 'an experiment result not yet recorded',
    'verify_claim': 'a claim not yet verified',
    'gather_evidence': 'a claim still gathering evidence',
    'cite_research': 'a citation not yet written',
    'self_improve': 'an open self-improve session',
}


def _ob_sig(ob):
    return json.dumps([ob.get('mode'), ob.get('claim_id'), ob.get('filename'), ob.get('experiment')],
                      ensure_ascii=False, default=str)


def set_down(ob):
    """CONTINUITY: set down -- the reminder for this open item is put away until the item changes."""
    if not ob:
        return 'Nothing is open on her record.'
    with _LOCK:
        d = _read(SHOWN, {})
        d['obligation_set_down'] = _ob_sig(ob)
        _write(SHOWN, d)
    return 'Reminder set down: ' + _PLAIN_MODE.get(str(ob.get('mode')), str(ob.get('mode') or 'open item')) + '.'


def obligation_reminder(ob, claims=(), always=False):
    """B2: her open item as a reminder, quoting her own claim text where there is one. Shown when it changed, when
    she looks (CONTINUITY), or at a choice (always=True). '' when closed, set down, or unchanged. Never a lock."""
    if not ob:
        forget('obligation')
        return 'Nothing is open on her record.' if LOOKING['on'] else ''
    sig = _ob_sig(ob)
    if _read(SHOWN, {}).get('obligation_set_down') == sig:
        return ('Set down by her: ' + _PLAIN_MODE.get(str(ob.get('mode')), str(ob.get('mode') or 'open item')) + '.'
                if LOOKING['on'] else '')
    if not (always or LOOKING['on']) and not changed('obligation', sig):
        return ''
    what = _PLAIN_MODE.get(str(ob.get('mode')), str(ob.get('mode') or 'open item').replace('_', ' '))
    bits = []
    name = str(ob.get('experiment') or ob.get('filename') or '').strip()
    if name:
        bits.append(name)
    if ob.get('exception'):
        bits.append(' '.join(str(ob.get('exception')).split())[:160])
    line = 'Reminder, open on her record: ' + what + (' (' + '; '.join(bits) + ')' if bits else '') + '.'
    cid = str(ob.get('claim_id') or '').strip().upper()
    for c in (claims or ()):
        if isinstance(c, dict) and str(c.get('id') or '').upper() == cid and str(c.get('text') or '').strip():
            line += ' Claim ' + cid + ', ' + hers('claims', c.get('ts'), c.get('text')) + '.'
            break
    else:
        if cid:
            line += ' Claim ' + cid + '.'
    return line + ' CONTINUITY: set down puts this reminder away.'


# ---------------------------------------------------------------- her own records (D1, D2)
SHORT = 3   # a short list: the newest three of each (display length only; nothing is dropped from her records)


def _titles(n=SHORT):
    rows = []
    try:
        import her_answer  # noqa: PLC0415
        with open(her_answer.TITLES, encoding='utf-8') as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        return []
    out, seen = [], set()
    for r in reversed(rows):
        t = ' '.join(str(r.get('title') or '').split())
        if t and t not in seen:
            seen.add(t)
            out.append((r.get('at'), t))
        if len(out) >= n:
            break
    return out


def own_records(activities_too=True, now=None):
    """Her own words from her own records, verbatim and labelled as hers, newest three of each. '' when none."""
    if not on('ASTRA_HER_OWN_RECORDS'):
        return ''
    lines = []
    try:
        import canvas_choice  # noqa: PLC0415
        with open(canvas_choice.WISH, encoding='utf-8') as fh:
            w = json.load(fh)
        if str(w.get('wish') or '').strip():
            lines.append('Wish: ' + hers('wish', w.get('at'), w.get('wish')))
    except (OSError, ValueError, ImportError, AttributeError):
        pass
    try:
        import activities  # noqa: PLC0415
        items = activities.listing()
        book = activities.park_book()
    except Exception:  # noqa: BLE001
        items, book = [], {}
    if activities_too:
        open_ = [i for i in items if i.get('state') != 'completed' and not activities.is_parked(i, book)][:SHORT]
        lines += ['Open activity: ' + hers('activities', i.get('updated_at'), i.get('title')) for i in open_]
    lines += ['Title: ' + hers('titles', at, t) for at, t in _titles()]
    try:
        import timeline  # noqa: PLC0415
        lines += ['Lesson: ' + hers('lessons', m.get('at'), m.get('what')) for m in timeline.lessons()[:SHORT]]
    except Exception:  # noqa: BLE001
        pass
    parked = [i for i in items if activities.is_parked(i, book)][:SHORT] if items else []
    lines += ['Parked: ' + hers('parked work', i.get('updated_at'), i.get('title')) for i in parked]
    return ('\nHer own records:\n' + '\n'.join(lines)) if lines else ''
