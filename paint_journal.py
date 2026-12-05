"""ASTRA_PAINT_JOURNAL (Wren, 21 Oct 2026; Jasper approved 07:21 BST, default off).

One JSONL record per paint session in astra_workspace/brush/paint_journal.jsonl, for Jasper and
Wren to read what she was after. Nothing here is read back into her prompts.

A sitting (impulse / API / button -> app._paint_sitting): her full stated wish, the INTENT_FIRST
facts she was shown, her canvas-choice reply and how it was read, every round (her reply text, the
stroke commands in it, refusals, whether the canvas image was attached and its size, the look
description she was given), the end reason, the save output, and her 'how was it' words. Written
when both words are in, at the next session, or 5 minutes after the sitting ends.

A solo turn that used the paint tool: her words and each paint call (command, args, the result
text), image attachment, and the turn's end reason. Written at the end of the turn.

Every text field is capped at 2000 characters; image data URLs and token-like strings are removed.
At 5 MB the file is renamed (never deleted) and a new one started.
"""
import json
import os
import re
import threading
import time

CAP = 2000
ROTATE_BYTES = 5 * 1024 * 1024
MAX_ROUNDS = 80
_lock = threading.RLock()
_pre = {}          # wish / facts / choice noted before a sitting begins
_sit = {}          # the sitting being recorded
_solo = {}         # the solo turn being recorded
_timer = [None]
_DATA_URL = re.compile(r'data:image/[a-z]+;base64,[A-Za-z0-9+/=]+')
_TOKENISH = re.compile(r'\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|[A-Za-z0-9_-]{24}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,})\b')
_CMD = re.compile(r'EXECUTE_TOOL\s*[*_`]*\s*:\s*[*_`]*\s*brush\.py\s*[*_`]*\s*\|\s*(.+)', re.I)


def on():
    return os.environ.get('ASTRA_PAINT_JOURNAL', '0').strip() == '1'


def _path():
    from astra_tools import brush  # noqa: PLC0415
    return os.path.join(brush._DIR, 'paint_journal.jsonl')


def clean(v, cap=CAP):
    """Text for the journal: no image data, no token-like strings, at most `cap` characters."""
    if v is None:
        return None
    if isinstance(v, (int, float, bool)):
        return v
    if isinstance(v, dict):
        return {str(k)[:80]: clean(x, cap) for k, x in list(v.items())[:40]}
    if isinstance(v, (list, tuple)):
        return [clean(x, cap) for x in list(v)[:MAX_ROUNDS]]
    s = _TOKENISH.sub('[redacted]', _DATA_URL.sub('[image omitted]', str(v)))
    return s if len(s) <= cap else s[:cap] + '\u2026'


def _write(rec):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps(clean(rec), ensure_ascii=False)
    with _lock:
        try:
            if os.path.getsize(path) >= ROTATE_BYTES:
                dst = path + '.1'
                if os.path.exists(dst):
                    dst = path[:-len('.jsonl')] + time.strftime('.%Y%m%d_%H%M%S') + '.jsonl.1'
                os.replace(path, dst)               # renamed, never deleted
        except OSError:
            pass
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')


def _safe(fn):
    def wrap(*a, **k):
        if not on():
            return None
        try:
            return fn(*a, **k)
        except Exception:  # noqa: BLE001 -- the journal never costs a painting
            return None
    wrap.__name__ = fn.__name__
    return wrap


# ------------------------------------------------------------ before a sitting
@_safe
def note_wish(words, source='impulse'):
    _pre.update(wish=clean(words), wish_source=source, wish_at=time.time())


@_safe
def note_facts(facts, question='', where='impulse'):
    target = _solo if (where == 'solo' and _solo) else _pre
    target.update(facts_shown=clean(facts), facts_question=clean(question), facts_where=where)


@_safe
def note_choice(question, answer, parsed, how):
    _pre.update(choice={'question': clean(question), 'reply': clean(answer), 'parsed': parsed, 'how': clean(how, 300),
                        'at': time.time()})


# ------------------------------------------------------------------ a sitting
@_safe
def sitting_begin(title):
    with _lock:
        if _sit:
            _flush_sitting('a new session began')
        pre = dict(_pre) if _pre and time.time() - float(_pre.get('wish_at') or _pre.get('choice', {}).get('at') or 0) < 900 else {}
        _pre.clear()
        _sit.update(kind='sitting', title=clean(title, 300), began=time.time(), rounds=[], **pre)


@_safe
def sitting_round(n, look, reply):
    if not _sit:
        return
    cmds = [m.group(1).strip() for m in _CMD.finditer(str(reply or ''))]
    _sit['rounds'].append({'round': n, 'at': time.time(), 'look_description': clean(look),
                           'her_reply': clean(reply), 'commands': clean(cmds[:60], 200),
                           'image': _sit.pop('_pending_image', None), 'refused': []})
    del _sit['rounds'][:-MAX_ROUNDS]


@_safe
def sitting_refused(cmd, why):
    if _sit and _sit['rounds']:
        _sit['rounds'][-1]['refused'].append({'command': clean(cmd, 200), 'why': clean(why, 300)})


@_safe
def note_image(attached, w=None, h=None, where='', why=''):
    rec = {'attached': bool(attached), 'size': [w, h] if attached else None, 'where': where, 'why_not': clean(why, 300) or None}
    if where == 'sitting' and _sit:
        _sit['_pending_image'] = rec              # the call this round is about to make
    elif _solo and _solo.get('calls'):
        _solo['calls'][-1].setdefault('image_next_call', rec)


@_safe
def sitting_saved(title, strokes, save_output, finished_by):
    if _sit:
        _sit.update(end_reason=clean(finished_by, 200), strokes=strokes, save=clean(save_output, 600), ended=time.time())
        _arm_timer()


@_safe
def sitting_ended(reason):
    if _sit and not _sit.get('end_reason'):
        _sit.update(end_reason=clean(reason, 200), ended=time.time())
    if _sit:
        _arm_timer()


@_safe
def word(kind, w, said, shadow=False):
    if kind != 'paint' or not _sit:
        return
    _sit.setdefault('how_was_it', {})['shadow' if shadow else 'first'] = {'word': w or None, 'said': clean(said, 300)}
    if len(_sit['how_was_it']) >= 2:
        _flush_sitting('both words in')


def _arm_timer():
    t = _timer[0]
    if t is not None:
        t.cancel()
    _timer[0] = threading.Timer(300, lambda: on() and _flush_sitting('five minutes after the sitting'))
    _timer[0].daemon = True
    _timer[0].start()


def _flush_sitting(why):
    with _lock:
        if not _sit:
            return
        rec = dict(_sit)
        rec.pop('_pending_image', None)
        rec.setdefault('end_reason', 'interrupted')
        rec['written_because'] = why
        _sit.clear()
    _write(rec)


# ----------------------------------------------------------------- solo turns
@_safe
def solo_call(action, args, result, words=''):
    if action != 'paint' or not isinstance(args, dict):
        return
    if not _solo:
        _solo.update(kind='solo turn', began=time.time(), calls=[], **({k: v for k, v in _pre.items()
                                                                       if k == 'choice' or (_pre.get('facts_where') == 'solo' and k.startswith('facts_'))}))
    text = result.get('text') if isinstance(result, dict) else result
    call = {'at': time.time(), 'command': clean(args.get('command'), 40), 'args': clean(args.get('args'), 300),
            'her_words_this_round': clean(words), 'result_text': clean(text)}
    if isinstance(result, dict):
        if args.get('command') == 'look':
            call['look_description'] = clean(text)
        for k in ('choice', 'carried_over_canvas', 'set_aside', 'carried_over'):
            if result.get(k):
                call[k] = clean(result[k])
        if 'saved_to' in str(text or '') or args.get('command') == 'save':
            _solo['save'] = clean(text, 600)
    _solo['calls'].append(call)
    del _solo['calls'][:-MAX_ROUNDS]


@_safe
def solo_turn_end(end_reason):
    with _lock:
        if not _solo:
            return
        rec = dict(_solo, end_reason=clean(end_reason, 200), ended=time.time())
        _solo.clear()
    _write(rec)
