"""ASTRA_PAINT_INTENT_FIRST (Wren, 20 Oct 2026; staged for Jasper's review, default off).

Before a canvas is opened she may -- never must -- say what she wants to paint
and why, with a few things that are true for her now to draw on: her mood
line, one recent diary/lesson moment, and the last conversation. Nothing here
chooses a subject for her.

- Impulse ("do I want to paint?" -> yes): the follow-up question offers the
  facts and asks nothing more than the old one did. A line `Title: <my title>`
  in her answer is the title; otherwise her own words become it through the
  same trimming as app._title_from_her_words.
- Solo turns: while no canvas is open, the system context carries the same
  facts as data. If she opens a canvas without a title, the title comes from
  her own words in that round (none -> unchanged, brush says untitled).
- The sitting at the easel is reminded of what she said she wanted.

ASTRA_HER_CHOICE_PAINT (Wren, 22 Oct 2026; Jasper asked 15:46 BST; default 1, 0 = the above word for word): the
paint ask and solo turns carry no facts and no "true for me" line at all. On 22 Oct the diary line put "Claude's
name cropped up again" in front of 9 of 9 paint asks, and a test row became her "last conversation". She is asked
what she wants to paint, in her own words, and her records are there only if she looks (her_choice.look_at_myself).
"""
import json
import os
import re
import sys
import time

INVITATION = ("Before I open a canvas I can, if I like, say what I want to paint and why, in my own words. "
              "These are true for me now; I can use any of them or none.")
TITLE_HOW = "If I want a title I can give it on its own line as Title: <my title>; otherwise my own words become the title."
_note = {'title': '', 'intent': '', 'at': 0.0}
_last_ask = {'q': '', 'at': 0.0}
PLAIN_ASK = "What do I want to paint? A few words."
_echo = {'n': 0, 'echo': 0}


def inspire_temp():
    """ASTRA_INSPIRE_TEMP (Wren, 22 Oct 2026, inspiration stage A; Jasper approved 17:46 BST). Default 1 -> the
    temperature for the paint-wish ask and for free-choice turns, ASTRA_INSPIRE_TEMP_VALUE (default 0.8, held to
    0.1..1.2); 0 -> None, everything as before (paint ask 0.6, free choice ASTRA_SOLO_TEMP)."""
    if os.environ.get('ASTRA_INSPIRE_TEMP', '1').strip().lower() in ('0', 'off', 'false', 'no'):
        return None
    try:
        return max(0.1, min(1.2, float(os.environ.get('ASTRA_INSPIRE_TEMP_VALUE', '0.8'))))
    except ValueError:
        return 0.8


def wish_temp(prompt):
    """The temperature for this query_lm prompt if it is the paint-wish ask, else None."""
    t = inspire_temp()
    if t is None or not prompt:
        return None
    if prompt == PLAIN_ASK or (prompt == _last_ask['q'] and time.time() - _last_ask['at'] < 900):
        return t
    return None


def _grams(text, n=3):
    w = re.findall(r"[a-z']+", str(text or '').lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def echo_check(title, wish, prompt):
    """ASTRA_INSPIRE_ECHO (default 1; log only, nothing she sees): does her title or wish repeat three words in a row
    from the ask she was given, or from my latest diary page (which used to sit in that ask)? Counts since start."""
    if os.environ.get('ASTRA_INSPIRE_ECHO', '1').strip().lower() in ('0', 'off', 'false', 'no'):
        return None
    try:
        diary_text = ''
        try:
            diary_text = str(((__import__('diary').read_recent(1) or [{}])[-1]).get('text') or '')
        except Exception:  # noqa: BLE001
            pass
        mine = _grams(title) | _grams(wish)
        hit_p, hit_d = mine & _grams(prompt), mine & _grams(diary_text)
        _echo['n'] += 1
        _echo['echo'] += 1 if (hit_p or hit_d) else 0
        msg = (f"[PAINT_ECHO] title={str(title)[:60]!r} shares {len(hit_p)} 3-gram(s) with the ask, {len(hit_d)} with "
               f"the latest diary page; {_echo['echo']}/{_echo['n']} titles since start echo one"
               + (f" (e.g. {' '.join(sorted(hit_p or hit_d)[0])!r})" if (hit_p or hit_d) else ''))
        try:
            __import__('log_bridge').logger('astra.paint_intent').info(msg)
        except Exception:  # noqa: BLE001
            pass
        return {'prompt': len(hit_p), 'diary': len(hit_d), 'msg': msg}
    except Exception:  # noqa: BLE001
        return None


def on():
    return os.environ.get('ASTRA_PAINT_INTENT_FIRST', '0').strip() == '1'


def _clip(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "\u2026"


def title_from_her_words(said) -> str:
    """Same as app._title_from_her_words (a test checks they agree)."""
    if __import__('paint_fixes').title_on():   # ASTRA_PAINT_TITLE_PARSE
        return __import__('paint_fixes').title_or_untitled(said)
    _said = " ".join(re.sub(r"[*_`]+", "", str(said or "")).split())
    if len(_said) > 70:
        _cut = _said[:70].rsplit(" ", 1)[0]
        title = (_cut or _said[:70]).rstrip(" ,;:-\u2014") + "\u2026"
    else:
        title = _said
    return title or "untitled"


def mood_line():
    for name in ('app', '__main__'):
        b = getattr(sys.modules.get(name), 'brain', None)
        aff = getattr(b, 'affect', None)
        if aff is not None:
            try:
                return _clip(aff.describe(), 200)
            except Exception:  # noqa: BLE001
                return ''
    return ''


def memory_snippet():
    try:
        import timeline  # noqa: PLC0415
        ms = timeline.moments(limit=200)
    except Exception:  # noqa: BLE001
        return ''
    for kind in ('diary', 'lesson'):
        rows = [m for m in ms if str(m.get('kind')) == kind and str(m.get('what') or '').strip()]
        if rows:
            m = max(rows, key=lambda r: float(r.get('at') or 0))
            return '{}: {}'.format(kind, _clip(m.get('what'), 200))
    return ''


def last_conversation():
    try:
        import recent_dialogue  # noqa: PLC0415
        ex = (recent_dialogue.view(limit=1, max_chars=200) or {}).get('exchanges') or []
    except Exception:  # noqa: BLE001
        return ''
    if not ex:
        return ''
    e = ex[-1]
    said = _clip(e.get('said'), 160)
    reply = _clip(e.get('astra_replied'), 160)
    who = str(e.get('from') or 'someone')
    return ('{} said: {}'.format(who, said) if said else '') + (' -- I replied: {}'.format(reply) if reply else '')


def facts():
    out = {}
    for key, fn in (('mood', mood_line), ('from my diary or lessons', memory_snippet),
                    ('last conversation', last_conversation)):
        try:
            v = fn()
        except Exception:  # noqa: BLE001
            v = ''
        if v:
            out[key] = v
    return out


def impulse_question():
    if __import__('her_choice').on('ASTRA_HER_CHOICE_PAINT'):   # ASTRA_HER_CHOICE_PAINT: no facts, no wants written for her
        hc = __import__('her_choice')
        _pw = __import__('paint_wish')
        _tp = _pw.on('ASTRA_WISH_THIRD_PERSON')   # ASTRA_WISH_THIRD_PERSON: the ask in the third person, no "What do I want"
        _ask, _hint = (_pw.PAINT_ASK, _pw.LOOK_HINT) if _tp else (hc.PAINT_ASK, ' ' + hc.LOOK_HINT)
        q = _ask + _hint
        try:   # ASTRA_INSPIRE_WINDOW (stage B): a few dated third-person lines from real new input, or none
            _w = __import__('inspiration').window('paint')
            if _w:
                q = _ask + (_pw.third_person_window(_w) if _tp else _w) + _hint.lstrip()
        except Exception:  # noqa: BLE001
            pass
        _journal('note_facts', {}, q, 'impulse')
        _last_ask.update(q=q, at=time.time())
        return q
    lines = [INVITATION]
    _f = facts()
    lines += ['- {}: {}'.format(k, v) for k, v in _f.items()]
    lines.append(__import__('paint_fixes').ASK_TITLE_FACT if __import__('paint_fixes').title_on() else TITLE_HOW)   # ASTRA_PAINT_TITLE_PARSE: her words no longer become the title
    _journal('note_facts', _f, "\n".join(lines), 'impulse')
    _last_ask.update(q="\n".join(lines), at=time.time())
    return "\n".join(lines)


def _canvas_open():
    try:
        import brush_state  # noqa: PLC0415
        return bool(brush_state.is_open())
    except Exception:  # noqa: BLE001
        return False


def _open_title():
    try:
        import brush_state  # noqa: PLC0415
        return str((brush_state.canvas() or {}).get('title') or '')
    except Exception:  # noqa: BLE001
        return ''


def topic_block(autonomous):
    """ASTRA_REAPPRAISE_TOPICS (R5gaps): a quiet turn while the canvas she titled is open carries its paint-subject
    fact, once ('' otherwise)."""
    if not autonomous:
        return ''
    try:
        fact = __import__('reappraise').topic_pending(_open_title()) if _canvas_open() else ''
    except Exception:  # noqa: BLE001
        fact = ''
    return ('\nMy open canvas (data): ' + json.dumps({'paint_subject': fact.strip()}, ensure_ascii=False)) if fact else ''


def with_topic_fact(action, receipt):
    """memory_agent: ASTRA_REAPPRAISE_TOPICS (R5gaps): the copy of her paint receipt that goes into her next prompt
    carries the paint-subject fact for the canvas she titled, once. The kept receipt is not changed, so the fact
    reaches no store."""
    if action != 'paint' or not isinstance(receipt, dict) or not isinstance(receipt.get('result'), dict):
        return receipt
    try:
        cv = receipt['result'].get('canvas') if isinstance(receipt['result'].get('canvas'), dict) else {}
        fact = __import__('reappraise').topic_pending(cv.get('title')) if cv.get('open') else ''
    except Exception:  # noqa: BLE001
        fact = ''
    return dict(receipt, result=dict(receipt['result'], paint_subject=fact.strip())) if fact else receipt


def solo_block(autonomous):
    """Extra system text for a solo turn while no canvas is open ('' otherwise)."""
    if not on() or not autonomous or _canvas_open():
        return ''
    if __import__('her_choice').on('ASTRA_HER_CHOICE_PAINT'):   # ASTRA_HER_CHOICE_PAINT: nothing put in front of a solo turn
        return ''
    _f = facts()
    _journal('note_facts', _f, INVITATION, 'solo')
    return '\nBefore painting (data, optional): ' + json.dumps(
        {'note': INVITATION, 'facts': _f,
         'title': (('A canvas opened without a title is untitled; title <title> names it, or it stays untitled.')
                   if __import__('paint_fixes').title_on() else   # ASTRA_PAINT_TITLE_PARSE
                   'If I open a canvas without a title, its title comes from what I said in that round.')},
        ensure_ascii=False)


def title_for(said, fn=None):
    """Her title line, else her first sentence, through the title trimming."""
    fn = fn or title_from_her_words
    text = str(said or '')
    if __import__('paint_fixes').title_on():   # ASTRA_PAINT_TITLE_PARSE: her Title: line whole (or the line after it); no first-sentence title
        return _after_title(__import__('paint_fixes').title_or_untitled(text), text)
    m = re.search(r'(?im)^\s*[*_`]*title[*_`]*\s*:\s*(.+?)\s*$', text)
    if m:
        title = fn(m.group(1).strip(' "\''))
    else:
        first = re.split(r'(?<=[.!?])\s+|\n+', " ".join(text.split('\n')[:3]).strip(), maxsplit=1)[0] if text.strip() else ''
        title = fn(first or text)
    return _after_title(title, text)


def _after_title(title, text):
    note(title, text)
    try:   # ASTRA_REAPPRAISE_TOPICS (R5): measured before her words are counted, shown at the easel, title unchanged
        __import__('reappraise').topic_named(title, text)
    except Exception:  # noqa: BLE001
        pass
    try:   # ASTRA_INSPIRE_TOPICS (stage B): her title and wish counted in the shared topic store
        __import__('inspiration_topics').note(str(title or '') + ' ' + _clip(text, 300), 'paint')
    except Exception:  # noqa: BLE001
        pass
    echo_check(title, text, _last_ask['q'] if time.time() - _last_ask['at'] < 900 else PLAIN_ASK)
    return title


def note(title, intent):
    _note.update(title=str(title or ''), intent=_clip(intent, 400), at=time.time())
    _journal('note_wish', intent, 'her reply to the paint impulse')
    try:  # ASTRA_PAINT_CANVAS_CHOICE keeps her latest stated wish across a restart
        import canvas_choice  # noqa: PLC0415
        if canvas_choice.on():
            canvas_choice.remember_wish(intent)
    except Exception:  # noqa: BLE001
        pass


def sitting_line(title):
    try:   # ASTRA_REAPPRAISE_TOPICS (R5): once, on the first easel prompt after she named it
        fact = __import__('reappraise').topic_pending(title)
    except Exception:  # noqa: BLE001
        fact = ''
    if not on() or not _note['intent'] or _note['title'] != str(title or '') or time.time() - _note['at'] > 7200:
        return ('\n' + fact) if fact else ''
    return "\n\nWhat I said I wanted when I began: {!r}".format(_clip(_note['intent'], 240)) + (('\n' + fact) if fact else '')


def fill_open_title(action, args, words):
    """Solo paint open with no title: the title comes from her own words this round."""
    if action == 'paint' and isinstance(args, dict) and args.get('command') == 'open':
        _note_solo_title(args, words)   # ASTRA_INSPIRE_TOPICS (stage C): a title she wrote herself counts too
    if not on() or action != 'paint' or not isinstance(args, dict) or args.get('command') != 'open':
        return args
    if not str(words or '').strip():
        return args
    try:
        from astra_tools import brush  # noqa: PLC0415
        raw = [str(a) for a in (args.get('args') or [])]
        if brush.open_title(raw) != '':
            return args                      # she named one, or the size is unreadable: hers as written
        w, h, _rest = brush.parse_open_args(raw)
    except Exception:  # noqa: BLE001
        return args
    _t = title_for(words)
    if __import__('paint_fixes').title_on() and _t == 'untitled':
        return args                          # ASTRA_PAINT_TITLE_PARSE: no Title line of hers; the open reports it untitled with the option to name it
    return dict(args, args=[str(w), str(h), _t])


def _note_solo_title(args, words):
    try:
        from astra_tools import brush  # noqa: PLC0415
        title = brush.open_title([str(a) for a in (args.get('args') or [])])
        if title:                        # an untitled open is counted by title_for when it is named
            try:   # ASTRA_REAPPRAISE_TOPICS (R5gaps): measured before her title is counted; shown at her next step on it
                __import__('reappraise').topic_named(title, words)
            except Exception:  # noqa: BLE001
                pass
            __import__('inspiration_topics').note(str(title) + ' ' + _clip(words, 300), 'solo paint')
    except Exception:  # noqa: BLE001
        pass


def _journal(fn, *a):
    """ASTRA_PAINT_JOURNAL: what she was shown and what she said she wanted (journal only, never her prompts)."""
    try:
        import paint_journal  # noqa: PLC0415
        getattr(paint_journal, fn)(*a)
    except Exception:  # noqa: BLE001
        pass
