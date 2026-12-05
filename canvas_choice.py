"""ASTRA_PAINT_CANVAS_CHOICE (Wren, 20 Oct 2026; Jasper approved 23:14 BST, default off).

When an open canvas with work on it would otherwise be kept silently, she is
given the facts and the options; the choice is hers.

- A stated wish (her words / a Title line) while a canvas with strokes is open:
  impulse and /api/brush/paint (app._open_and_paint, api_brush_paint) ask her;
  a solo `paint open` naming another title gets the facts in its result.
  Options: keep working on the open canvas, or save it as a draft and open a
  new one titled from her words.
- A canvas carried over a restart or shutdown (opened before this app start,
  or a draft was autosaved from it): once per app start, at her first paint
  call or a solo turn about painting, the facts (title, strokes, carried over,
  her latest stated wish) and three options: keep going, save it as a draft
  and start something new, or put it aside (draft saved, easel left empty).
- No choice -> today's behaviour (the open canvas carries on).
- "Save as a draft" renders the canvas to astra_workspace/brush/drafts/set_aside/
  with a JSON copy of its state, then closes it. Nothing is deleted.
"""
import json
import os
import re
import time

NEW_FLAG = '--new-canvas'
ASIDE_FLAG = '--set-aside'
_HERE = os.path.dirname(os.path.abspath(__file__))
WISH = os.path.join(_HERE, 'canvas_choice_wish.json')
_offered = {'carried': False, 'pending_at': 0.0}
COMPLETE_ENDS = ('native_stop', 'rest_chosen', 'voice_choice_recorded')
PENDING_TTL_S = 1800


def on():
    return os.environ.get('ASTRA_PAINT_CANVAS_CHOICE', '0').strip() == '1'


def offer_on_complete():
    """ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE (Wren, 21 Oct 2026; default off): the once-per-start carried-over offer
    is used up only when the turn that showed it completes. 20 Oct 23:36 BST it was spent on a turn that was
    withdrawn 16 s later as she fell asleep."""
    return os.environ.get('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE', '0').strip() == '1'


def _sleep_chosen_end(end):
    """ASTRA_QUIET_MOMENT_CHOICE=1: a turn that ended with her choosing sleep (the sleep tool) completed, like
    rest_chosen. At 0 'sleep_chosen' is never produced and this is always False."""
    if end != 'sleep_chosen':
        return False
    try:
        return bool(__import__('quiet_moment').on())
    except Exception:  # noqa: BLE001
        return False


def _own_ending(end):
    """ASTRA_SOLO_EDIT_ROOM=1: a turn she ended with a reply (no tool call) completed. At 0 'own_ending' is never
    produced and this is always False."""
    if end != 'own_ending':
        return False
    try:
        return bool(__import__('solo_edit_room').on())
    except Exception:  # noqa: BLE001
        return False


def turn_ended(end):
    """app: a solo turn ended with this end_reason. Never raises."""
    try:
        if not offer_on_complete() or not _offered.get('pending_at'):
            return
        _offered['pending_at'] = 0.0
        if isinstance(end, str) and (end in COMPLETE_ENDS or _sleep_chosen_end(end) or _own_ending(end)):
            _offered['carried'] = True
            _log('[CANVAS_CHOICE] carried-over offer used: the turn that showed it completed ({})'.format(end))
        else:
            _log('[CANVAS_CHOICE] carried-over offer kept: the turn that showed it did not complete ({}); it comes up again'.format(end))
    except Exception:  # noqa: BLE001
        pass


def _brush():
    from astra_tools import brush  # noqa: PLC0415
    return brush


def _started():
    try:
        import psutil  # noqa: PLC0415
        return float(psutil.Process(os.getpid()).create_time())
    except Exception:  # noqa: BLE001
        try:
            import evidence_contract  # noqa: PLC0415
            return float(evidence_contract.BOOT_AT)
        except Exception:  # noqa: BLE001
            return time.time()


def _strokes(st):
    return len((st or {}).get('strokes') or [])


def _has_work(st):
    return bool(st and st.get('open') and _strokes(st))


def remember_wish(words):
    words = " ".join(str(words or '').split())[:(2000 if os.environ.get('ASTRA_PAINT_JOURNAL', '0').strip() == '1' else 300)]
    if not words:
        return
    try:
        tmp = WISH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump({'wish': words, 'at': time.time()}, fh, ensure_ascii=False)
        os.replace(tmp, WISH)
    except OSError:
        pass


def latest_wish():
    try:
        import paint_intent  # noqa: PLC0415
        if paint_intent._note.get('intent'):
            return paint_intent._note['intent']
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(WISH, encoding='utf-8') as fh:
            return str(json.load(fh).get('wish') or '')
    except (OSError, ValueError):
        return ''


def carried_over(st, started=None):
    """True when the open canvas predates this app start, or a draft was autosaved from it."""
    if not _has_work(st):
        return False
    started = _started() if started is None else started
    try:
        if float(st.get('opened_ts')) < started:
            return True
    except (TypeError, ValueError):
        pass
    try:
        import paint_autosave  # noqa: PLC0415
        rec = paint_autosave._load()
        return (bool(rec) and rec.get('opened_ts') == st.get('opened_ts') and bool(rec.get('path'))
                and __import__('paint_wish').autosave_before_start(rec, started))   # ASTRA_CARRIED_OVER_RUN: an autosave made in this run is not a carry-over
    except Exception:  # noqa: BLE001
        return False


def facts(st, wish='', carried=False):
    out = {'open_canvas': str(st.get('title') or 'untitled'), 'strokes': _strokes(st)}
    if carried:
        out['carried_over'] = 'opened before the current app start (it was left open over a restart or shutdown)'
    if wish and __import__('her_way').on('ASTRA_HER_OWN_RECORDS'):   # audit D1: her wish, verbatim, labelled as hers
        out['her wish'] = _wish_label(wish)
    elif wish:
        out['what I said I want'] = " ".join(str(wish).split())[:240]
    return out


def _wish_label(wish):
    try:
        with open(WISH, encoding='utf-8') as fh:
            w = json.load(fh)
        at = w.get('at') if ' '.join(str(w.get('wish') or '').split()) == ' '.join(str(wish).split()) else None
    except (OSError, ValueError):
        at = None
    return __import__('her_way').hers('wish', at, wish)


def _line(st, wish, carried):
    s = "A canvas is open: {!r}, {} stroke{}".format(str(st.get('title') or 'untitled'), _strokes(st),
                                                    '' if _strokes(st) == 1 else 's')
    s += ", carried over from before this app start." if carried else "."
    if wish and __import__('her_way').on('ASTRA_HER_OWN_RECORDS'):   # audit D1
        s += " Her wish, " + _wish_label(wish) + "."
    elif wish:
        s += " What I said I want: {!r}.".format(" ".join(str(wish).split())[:240])
    return s


def question(st, wish):
    """Impulse / API: the facts and two options, nothing ordered."""
    if __import__('paint_wish').on('ASTRA_WISH_THIRD_PERSON'):   # ASTRA_WISH_THIRD_PERSON: third-person facts, three options, one word back
        return __import__('paint_wish').easel_question(str(st.get('title') or 'untitled'), _strokes(st), wish,
                                                       st.get('opened_ts'), carried_over(st))
    return (_line(st, wish, carried_over(st)) + "\nI can keep working on it (keep), or save it as a draft and "
            "open a new canvas titled from my words (new). Nothing is deleted either way; if I leave it, "
            "the open canvas carries on.")


_I = r"\bi(?:['\u2019]ll| will| shall)\b"
_DECIDE = (
    ('new', _I + r"[^.\n]{0,40}?\bsav(?:e|ing)\b[^.\n]{0,80}?\b(?:open|start)(?:ing)?\b"),
    ('new', _I + r"\s+proceed with sav(?:e|ing)\b"),
    ('new', _I + r"\s+(?:open|start)(?:ing)?\s+(?:a\s+)?(?:new|fresh)\b"),
    ('new', r"\bi choose(?: to)?\s+(?:a\s+)?(?:new|start(?:ing)? (?:a\s+)?(?:new|fresh))\b"),
    ('aside', _I + r"[^.\n]{0,30}?\bput (?:it|this|the (?:current )?canvas) aside\b"),
    ('aside', r"\bi choose(?: to)?\s+(?:put it )?aside\b"),
    ('keep', _I + r"\s+keep\b"),
    ('keep', r"\bi choose(?: to)?\s+keep\b"),
    ('keep', r"\b(?:i(?:['\u2019]ll| will)|let(?:['\u2019]s| us))\s+continue with\b"),
    (None, r"(?m)^[ \t]*(keep|new|aside)[ \t]*[.!]?[ \t]*$"),
    (None, r"\bchoice\s*:\s*(keep|new|aside)\b"),
)


def parse_decision(answer):
    """ASTRA_PAINT_CHOICE_PARSE_DECISION: her decision, not the first option word.

    Option descriptions (numbered or listed, no 'I') are ignored. Read as a decision: "I'll save ...
    and open", "I'll keep", "I choose new/keep", "continue with", a bare KEEP / NEW line, or a final
    "Choice:" line; when several appear the last one wins. Nothing found, or a reply that ends on a
    question back to me, is no choice (None)."""
    text = str(answer or '')
    text = re.sub(r"[*_`]+", "", text).lower()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not re.fullmatch(r"[-=\s]+", ln.strip())]
    if not lines or lines[-1].rstrip(' )').endswith('?'):
        return None
    hits = []
    for word, pat in _DECIDE:
        for m in re.finditer(pat, text):
            hits.append((m.start(), word or m.group(1)))
    return max(hits)[1] if hits else None


def _decision_on():
    return os.environ.get('ASTRA_PAINT_CHOICE_PARSE_DECISION', '0').strip() == '1'


_no_choice = {}        # canvas opened_ts -> times she was asked and made no choice (decision mode)


def parse_choice(answer):
    if _decision_on():
        return parse_decision(answer)
    low = " ".join(str(answer or '').lower().split())
    hits = []
    for word, pat in (('new', r'\bnew\b|\bstart (?:something|a) (?:new|fresh)\b'), ('aside', r'\baside\b'),
                      ('keep', r'\bkeep\b|\bcarry on\b|\bcontinue\b')):
        m = re.search(pat, low)
        if m:
            hits.append((m.start(), word))
    return min(hits)[1] if hits else None


def set_aside(st, reason, now=None):
    """Draft copy (PNG + state JSON) under brush/drafts/set_aside, then the canvas is closed. Returns the PNG path."""
    brush = _brush()
    now = time.time() if now is None else now
    with brush.TOOL_LOCK:
        cur = brush._load() or st
        if not cur.get('open'):
            return ''
        d = os.path.join(brush._DIR, 'drafts', 'set_aside')
        os.makedirs(d, exist_ok=True)
        safe = ''.join(c for c in str(cur.get('title') or 'untitled') if c.isalnum() or c in ' -_').strip().replace(' ', '_')[:50] or 'untitled'
        base = os.path.join(d, '{}_draft_{}'.format(safe, time.strftime('%Y%m%d_%H%M%S', time.localtime(now))))
        brush._render(cur, base + '.png')
        with open(base + '.json', 'w', encoding='utf-8') as fh:
            json.dump(cur, fh, ensure_ascii=False, indent=1)
        brush._save_state(dict(cur, open=False, closed_ts=now, set_aside=True, closed_reason=reason,
                               draft_path=base + '.png'))
    _log('[CANVAS_CHOICE] {!r} ({} strokes) saved as a draft and closed: {} ({})'.format(
        cur.get('title'), _strokes(cur), base + '.png', reason))
    return base + '.png'


def _log(msg):
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('CANVAS_CHOICE').info(msg)
    except Exception:  # noqa: BLE001
        pass


def offer_for_wish(title, ask, is_hers=None):
    """Impulse / API path. ask(question) -> (answer, busy). Returns 'new', 'keep' or None (no choice).
    ASTRA_PAINT_NO_CHOICE_LEAVE (22 Oct 2026, default 1): when she was asked and no choice was read,
    'leave' -- the caller leaves the easel alone this time, and she is asked again next time."""
    if not on():
        return None
    try:
        brush = _brush()
        st = brush._load()
        title = " ".join(str(title or '').split())
        if not _has_work(st) or not title or title == str(st.get('title') or ''):
            return None
        _key = str(st.get('opened_ts') or st.get('title') or '')
        _leave = __import__('paint_fixes').leave_on()
        if _decision_on() and _no_choice.get(_key, 0) >= 2 and not _leave:   # offered again once after no choice; not again
            _log('[CANVAS_CHOICE] not offered again: no choice made twice on this canvas; it carries on')
            return None
        remember_wish(title)
        q = question(st, title)
        _log('[CANVAS_CHOICE] offered: {!r} open with {} strokes; she named {!r}'.format(st.get('title'), _strokes(st), title))
        answer, busy = ask(q)
        global _chosen
        _chosen = ''
        if _reader_on() and not busy:   # ASTRA_CHOICE_READER (B1 P1): one reader, one plain re-ask, never a silent default
            return _offer_read(st, title, q, answer, ask, is_hers, _key, _leave)
        if _reader_on() and busy and __import__('her_way').on('ASTRA_CHOICE_ASK_UNTIL_CLEAR'):   # audit C1: not asked
            __import__('her_way').ask_later('easel', q, '', title=title)                  # yet; put on her next turn
            _log('[CANVAS_CHOICE] she was mid-turn; the easel question is put on her next turn')
            return 'queued'
        if busy or not answer or (is_hers is not None and not is_hers(answer)):
            _log('[CANVAS_CHOICE] no choice made; the open canvas carries on')
            _journal_choice(q, answer, None, 'not asked or not hers' if busy or not answer else 'not hers')
            if _leave:
                _log('[CANVAS_CHOICE] no choice made; the easel is left as it is this time and asked again next time')
                return 'leave'
            return None
        choice = parse_choice(answer)
        _journal_choice(q, answer, choice, 'decision' if _decision_on() else 'first option word')
        if choice is None and _decision_on():
            _no_choice[_key] = _no_choice.get(_key, 0) + 1
        _log('[CANVAS_CHOICE] she chose {} ({!r})'.format(choice or 'nothing', str(answer)[:80]))
        if choice == 'new':
            if not set_aside(st, 'set aside by her choice for a new canvas: {}'.format(title[:70])):
                return None
            return 'new'
        if choice == 'keep':
            return 'keep'
        return 'leave' if _leave else None
    except Exception as e:  # noqa: BLE001 -- the choice never costs the canvas
        _log('[CANVAS_CHOICE] skipped: {}: {}'.format(type(e).__name__, e))
        return None


_chosen = ''


def chosen_title():
    """The title the new canvas opens with after offer_for_wish returned 'new' (her title as she gave it; '' = none)."""
    return _chosen


def honour_on():
    """ASTRA_HONOUR_NAMED_TITLE (B1, default 1; 0 = an unread easel answer leaves the easel as it is)."""
    return os.environ.get('ASTRA_HONOUR_NAMED_TITLE', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _reader_on():
    try:
        return __import__('her_answer').on()
    except Exception:  # noqa: BLE001
        return False


def _meaning(st, title):
    return {'keep': 'keep painting {!r}, {} strokes'.format(st.get('title'), _strokes(st)),
            'new': 'the open canvas is saved as a draft; a new canvas titled with her words opens',
            'nothing': 'the easel stays as it is this time'}


def _offer_read(st, title, q, answer, ask, is_hers, key, leave):
    """B1 P1. Read her answer any way she gives it; one plain re-ask when nothing or a mix is read; then act or leave."""
    global _chosen
    import her_answer  # noqa: PLC0415
    opts = ('keep', 'new', 'nothing')
    hers = (lambda a: True) if is_hers is None else is_hers
    her_answer.keep_title(title, 'easel wish', 'named before the easel question')
    r = her_answer.easel(answer if (answer and hers(answer)) else '', st.get('title'), title, opts)
    reask = 0
    if r['choice'] is None:
        reask = 1
        q2 = her_answer.reask_text(r, opts)
        if __import__('her_way').on('ASTRA_CHOICE_ASK_UNTIL_CLEAR'):   # audit C1: her answer shown word for word
            q2 = __import__('her_way').again_text(answer, None, q2)
        her_answer.note(r, 're-asked once')
        _log('[CANVAS_CHOICE] read {} ({}); asked again once, plainly'.format('a mix' if r['mixed'] else 'no choice', r['how']))
        try:
            a2, busy2 = ask(q2)
        except Exception:  # noqa: BLE001
            a2, busy2 = '', True
        r2 = her_answer.easel(a2 if (a2 and not busy2 and hers(a2)) else '', st.get('title'), title, opts)
        _journal_choice(q, answer, None, 'reader: ' + r['how'] + '; re-asked')
        q, answer, r = q2, a2, r2
    choice = r['choice'] if not r['mixed'] else None
    _journal_choice(q, answer, choice, 'reader: ' + (r['how'] or '') + (' (after one re-ask)' if reask else ''))
    if choice == 'new':
        t = ' '.join(str(r.get('title') or title).split())[:160]
        if t and t != title:
            her_answer.keep_title(t, 'easel', 'named with new')
        if not set_aside(st, 'set aside by her choice for a new canvas: {}'.format(t[:70])):
            her_answer.note(r, 'new read, but the open canvas could not be saved as a draft; nothing changed', reask)
            return None
        _chosen = t
        her_answer.note(r, 'new: canvas {!r} opens'.format(t), reask)
        _log('[CANVAS_CHOICE] she chose new ({}); the new canvas is titled {!r}'.format(r['how'], t))
        return 'new'
    if choice == 'keep':
        her_answer.note(r, 'keep: the open canvas carries on', reask)
        _log('[CANVAS_CHOICE] she chose keep ({})'.format(r['how']))
        return 'keep'
    if choice is None and honour_on():
        # ASTRA_HONOUR_NAMED_TITLE (Jasper 09:09: her expressed choice is honoured). She asked to paint and named this
        # title; the easel answer did not say keep or nothing, so the title she named becomes the canvas. The open
        # canvas is saved as a draft first (nothing deleted). Logged; nothing extra is said to her.
        if not set_aside(st, 'saved as a draft; the canvas she named opens: {}'.format(title[:70])):
            her_answer.note(r, 'no keep/nothing read; the open canvas could not be saved as a draft; nothing changed', reask)
            return None
        _chosen = title
        her_answer.note(r, 'no keep/nothing read after one re-ask ({}); her named title {!r} opens'.format(r['how'], title), reask)
        _log('[CANVAS_CHOICE] no keep or nothing read ({}); her named title {!r} opens; {!r} saved as a draft'.format(
            r['how'], title, st.get('title')))
        return 'new'
    out = 'nothing: the easel stays as it is' if choice == 'nothing' else \
        'no choice read after one re-ask ({}): the easel stays as it is; her title {!r} is kept'.format(r['how'], title)
    her_answer.note(r, out, reask)
    _log('[CANVAS_CHOICE] ' + out)
    if choice is None:
        _no_choice[key] = _no_choice.get(key, 0) + 1
    return 'leave' if (leave or choice == 'nothing') else None


def _journal_choice(q, answer, choice, how):
    try:
        import paint_journal  # noqa: PLC0415
        paint_journal.note_choice(q, answer, choice, how)
    except Exception:  # noqa: BLE001
        pass


def solo_open(brush, st, tokens, command, started=None):
    """daily_tools paint: None = no change; {'args': [...]} = go on with these args; {'return': result} = answer now."""
    if not on() or command != 'open':
        return None
    tokens = [str(t) for t in tokens]
    flags = {t for t in tokens if t in (NEW_FLAG, ASIDE_FLAG)}
    clean = [t for t in tokens if t not in (NEW_FLAG, ASIDE_FLAG)]
    if __import__('paint_fixes').flags_on():   # ASTRA_PAINT_FLAGS_ANYWHERE (0 = only a flag given as its own argument)
        flags, clean = __import__('paint_fixes').flags_anywhere(tokens, (NEW_FLAG, ASIDE_FLAG))
    if _has_work(st) and ASIDE_FLAG in flags:
        path = set_aside(st, 'put aside by her choice')
        return {'return': {'text': 'The canvas {!r} ({} strokes) was saved as a draft and put aside: {}. The easel is empty.'.format(
            st.get('title'), _strokes(st), path), 'canvas': {'open': False}, 'set_aside': path}}
    if _has_work(st) and NEW_FLAG in flags:
        set_aside(st, 'set aside by her choice for a new canvas')
        return {'args': clean}
    if flags:
        return {'args': clean}
    if not _has_work(st) or os.environ.get('ASTRA_PAINT_OPEN_IDEMPOTENT', '1') == '0':
        return None                          # with the idempotent open off, today's refusal stands
    title = brush.open_title(clean)
    if not title or title == str(st.get('title') or ''):
        return None
    started = _started() if started is None else started
    try:
        if float(st.get('opened_ts')) < started:
            return None                      # a canvas from before this run: today's carry-over path saves it
    except (TypeError, ValueError):
        pass
    remember_wish(title)
    _log('[CANVAS_CHOICE] offered in a solo open: {!r} open; she named {!r}'.format(st.get('title'), title))
    return {'return': {'text': _line(st, title, False).replace('A canvas is open:', 'A canvas is already open:', 1) + (
        ' It stays open; nothing new was opened. I can carry on with it (stroke or look), or save it as a draft and open '
        'a new one titled from my words: open <width> <height> <my title> ' + NEW_FLAG + '. Nothing is deleted either way.'),
        'canvas': {'open': True, 'title': st.get('title'), 'stroke_count': _strokes(st)}, 'already_open': True,
        'choice': {'facts': facts(st, title), 'options': ['keep working on the open canvas',
                                                          'save it as a draft and open a new one (' + NEW_FLAG + ')']}}}


def carried_note(st=None, started=None):
    """Once per app start: the carried-over facts and options, or None."""
    if not on() or _offered['carried']:
        return None
    if offer_on_complete() and _offered.get('pending_at') and time.time() - _offered['pending_at'] < PENDING_TTL_S:
        return None                          # already shown in the turn still running
    try:
        st = _brush()._load() if st is None else st
    except Exception:  # noqa: BLE001
        return None
    if not carried_over(st, started):
        return None
    if offer_on_complete():
        _offered['pending_at'] = time.time()
    else:
        _offered['carried'] = True
    # ASTRA_HER_CHOICE_NO_CARRY (Wren, 22 Oct 2026; Jasper asked 15:46 BST; default 1, 0 = as before): a wish she
    # stated before a restart is not put back in front of her as "What I said I want". On 21 Oct 01:04 it came back
    # as the easel's message, then as her "last conversation" in the 10:04 and 12:05 paint asks. The canvas itself
    # (title, strokes, carried over) is a fact about the easel and stays.
    _own = __import__('her_way').on('ASTRA_HER_OWN_RECORDS')   # audit D1: her wish comes back, labelled as hers
    wish = '' if (__import__('her_choice').on('ASTRA_HER_CHOICE_NO_CARRY') and not _own) else latest_wish()
    _log('[CANVAS_CHOICE] carried-over canvas offered: {!r} ({} strokes)'.format(st.get('title'), _strokes(st)))
    if __import__('her_way').on('ASTRA_NO_CODE_FIRST_PERSON'):   # audit B1 gap: the options in third person
        return {'facts': facts(st, wish, carried=True),
                'text': _line(st, wish, True) + (
                    ' Options: keep going with it; save it as a draft and start something new (paint open <width> '
                    '<height> <title> ' + NEW_FLAG + '); or put it aside, saved as a draft with the easel left empty '
                    '(paint open ' + ASIDE_FLAG + '). With none of these it stays open as it is.')}
    return {'facts': facts(st, wish, carried=True),
            'text': _line(st, wish, True) + (
                ' I can keep going with it, save it as a draft and start something new '
                '(paint open <width> <height> <my title> ' + NEW_FLAG + '), or put it aside, saved as a draft with the '
                'easel left empty (paint open ' + ASIDE_FLAG + '). If I do none of these it stays open as it is.')}


def with_carried_note(action, result):
    """memory_agent: the first paint result of this app start carries the carried-over choice."""
    if action != 'paint' or not isinstance(result, dict):
        return result
    note = carried_note()
    return dict(result, carried_over_canvas=note) if note else result


_PAINT_WORDS = re.compile(r'\b(?:paint|painting|canvas|easel|draw|drawing|picture|create|creative|art)\b', re.I)


def solo_block(autonomous, user_text=''):
    """A solo turn about painting/creating: the carried-over choice in the system context, once per app start."""
    if not on() or not autonomous or not _PAINT_WORDS.search(str(user_text or '')):
        return ''
    note = carried_note()
    return ('\nMy easel (data): ' + json.dumps(note, ensure_ascii=False)) if note else ''
