"""Painting fixes (Wren, 22 Oct 2026; Jasper approved 21:24 BST: "Build all eight painting fixes").

From the provenance audit of 22 Oct: in 38 sittings from 15 to 22 Oct the code ended every
picture (none ended on her FINISHED), two titles she wrote were lost to 'untitled', and her
first sentence stood in for a title she never gave. Each switch below defaults to 1; 0 is the
behaviour before.

  ASTRA_PAINT_BUDGET_FACT      each sitting round states, as a fact, the rounds and strokes left.
  ASTRA_PAINT_LIMIT_CHOICE     at a bound (rounds, strokes, or a round with no brush line) the
                               picture is not saved for her: the options are finish, draft
                               (kept, canvas stays open), abandon, or leave it; the strokes not
                               laid are named. No readable answer = left open, nothing saved.
  ASTRA_PAINT_TITLE_PARSE      a Title: line is read whole (title on the next line too), quotes
                               and markdown stripped, never cut (only the filename is cut). No
                               Title line = 'untitled' plus the fact and the option to name it;
                               her first sentence is not used as a title.
  ASTRA_PAINT_NO_CHOICE_LEAVE  asked keep/new about the open canvas and no choice read: the easel
                               is left as it is this time, and the question comes up again next
                               time (no 'not again' cap).

P2 (gaps 3, 4, 8), same rule (default 1, 0 = before):
  ASTRA_PAINT_COLOUR_WORDS     the sitting prompt and its refusal note say 'any CSS colour name or
                               #rrggbb' (not 'one I have been given' / 'from the list'); the paint
                               schema gains the `colours` command.
  ASTRA_PAINT_FLAGS_ANYWHERE   --new-canvas / --set-aside are read anywhere in open's words, also
                               inside one multi-word argument.
  ASTRA_PAINT_SAVE_DRAFT       in a sitting, `save --draft` runs as the draft it says (brush.py
                               saves a draft and the canvas stays open); it is not read as finishing.
  ASTRA_PAINT_PLACEHOLDER_MARKS the paint schema writes its forms with <...> placeholders and says a
                               placeholder written as-is is refused.
The brush tools themselves (astra_tools/brush.py, brush_plus.py) are fixed directly, no switch.

P3 (gaps 5, 6 and the note), same rule:
  ASTRA_PAINT_CARRY_TO_DRAFTS  a canvas left open from before this run, met by an open of a new title,
                               is kept as a draft in brush/drafts/set_aside and closed (a fact line
                               says where), not saved into the paintings folder as '(carried over)'.
  ASTRA_PAINT_NOTE_CAP         look_at_myself('changes') holds up to 20000 characters of notes (0 = the
                               old 12000), so the painting note is read whole next to the older notes.
  Gap 6 (a vision answer of "I can't see your image" shown as a look) is fixed in brush.py, no switch.
"""
import json
import os
import re
import time


def on(name):
    return str(os.environ.get(name, '1')).strip().lower() not in ('0', 'off', 'false', 'no')


def budget_on():
    return on('ASTRA_PAINT_BUDGET_FACT')


def limit_on():
    return on('ASTRA_PAINT_LIMIT_CHOICE')


def title_on():
    return on('ASTRA_PAINT_TITLE_PARSE')


def leave_on():
    return on('ASTRA_PAINT_NO_CHOICE_LEAVE')


# ------------------------------------------------------------------ gap 2: titles
_MD = re.compile(r"[*_`#]+")
_QUOTES = '"\'\u201c\u201d\u2018\u2019\u00ab\u00bb\u201e'
_TITLE_LINE = re.compile(r"^\s*(?:[-*>#]+\s*)?[*_`]*\s*title\s*[*_`]*\s*:\s*(.*)$", re.I)
NEXT_LINE_MAX = 160          # a title on the line after 'Title:' is a line, not a paragraph


def clean_title(s):
    """Markdown and wrapping quotes off; spaces collapsed. Never shortened."""
    s = " ".join(_MD.sub("", str(s or "")).split())
    prev = None
    while s and s != prev:
        prev = s
        s = s.strip().strip(_QUOTES).strip().rstrip(" ,;:").strip()
    return s


def title_line(text):
    """The title from her own 'Title:' line ('' when she wrote none)."""
    lines = str(text or '').splitlines()
    for i, ln in enumerate(lines):
        m = _TITLE_LINE.match(ln)
        if not m:
            continue
        t = clean_title(m.group(1))
        if not t:
            for nxt in lines[i + 1:i + 4]:
                if nxt.strip():
                    cand = clean_title(nxt)
                    if cand and len(cand) <= NEXT_LINE_MAX and not _TITLE_LINE.match(nxt):
                        t = cand
                    break
        if t:
            return t
    return ''


def title_or_untitled(text):
    return title_line(text) or 'untitled'


UNTITLED_FACT = ("Title (fact): this canvas is untitled; no title was given. Options: name one with the line "
                 "EXECUTE_TOOL: brush.py | title <title>, or leave it untitled.")
ASK_TITLE_FACT = ("A title, if there is one, goes on its own line as Title: <title>; with none the canvas "
                  "is untitled.")


def untitled_line(title):
    if not title_on() or str(title or '').strip().lower() not in ('', 'untitled'):
        return ''
    return '\n\n' + UNTITLED_FACT


# ------------------------------------------------------------------ gap 1: budget and limits
def budget_line(rnd, max_rounds, laid, max_strokes):
    if not budget_on():
        return ''
    left = max(0, int(max_strokes) - int(laid))
    return ("\n\nThis sitting (fact): round {} of {}; {} of {} strokes laid so far, {} left. "
            "Strokes written past {} are not laid in this sitting.").format(
                rnd, max_rounds, laid, max_strokes, left, max_strokes)


REASONS = {
    'the round bound': 'the last of its {R} rounds',
    'the stroke bound': 'its {S}-stroke limit',
    'no usable reply (no brush line and no FINISHED)': 'a round with no brush line and no FINISHED',
}


def limit_question(title, ended, rounds, max_rounds, laid, max_strokes, total, unlaid, refused):
    why = REASONS.get(ended, ended).format(R=max_rounds, S=max_strokes)
    parts = ["The sitting on {!r} has reached {} (round {} of {}; {} of {} strokes laid in this sitting; "
             "{} strokes on the canvas). It has not been saved.".format(
                 title, why, rounds, max_rounds, laid, max_strokes, total)]
    if max_rounds is None:   # audit C2: no bounds, so no "of N"
        parts = ["The sitting on {!r} has reached {} (round {}; {} strokes laid in this sitting; {} strokes on the "
                 "canvas). It has not been saved.".format(title, why, rounds, laid, total)]
    if unlaid:
        parts.append("Not laid, because the {}-stroke limit was reached ({}):\n  {}".format(
            max_strokes, len(unlaid), "\n  ".join(u[:80] for u in unlaid[:8])
            + ("\n  ... and {} more".format(len(unlaid) - 8) if len(unlaid) > 8 else "")))
    else:
        parts.append("Every stroke written in this sitting was laid" + (
            ", apart from the refused ones below." if refused else "."))
    if refused:
        parts.append("Refused in the last round:\n  " + "\n  ".join(refused[:4]))
    parts.append("Options: finish (saved as a finished painting and closed); draft (a draft copy is saved "
                 "and the canvas stays open to carry on later); abandon (closed, nothing saved); "
                 "leave (the canvas stays open as it is, nothing saved). The answer is one of: "
                 "finish, draft, abandon, leave.")
    if str(title or '').strip().lower() in ('', 'untitled'):
        parts.append("The canvas is untitled. A title can go on its own line as Title: <title>; "
                     "without one it stays untitled.")
    return "\n\n".join(parts)


LIMIT_SYS = ("I am painting, and the sitting has reached a limit. I answer with one word from the "
             "options given (finish, draft, abandon or leave), and a Title: line if I name one.")

_OPT = re.compile(r"\b(finish(?:ed)?|draft|abandon(?:ed)?|leave)\b")


def read_limit_choice(answer):
    """'finish' | 'draft' | 'abandon' | 'leave' | None. One distinct option word, a bare
    option on the last line, or FINISHED; anything else is no choice."""
    text = "\n".join(ln for ln in str(answer or '').splitlines() if not _TITLE_LINE.match(ln))
    text = _MD.sub("", text).lower()
    text = re.sub(r"\bleave (?:it |the canvas )?(?:as )?untitled\b", " ", text)
    if not text.strip():
        return None
    words = [m.group(1) for m in _OPT.finditer(text)]
    norm = {'finished': 'finish', 'abandoned': 'abandon'}
    opts = [norm.get(w, w) for w in words]
    if len(set(opts)) == 1:
        return opts[0]
    lines = [ln.strip(" .!") for ln in text.splitlines() if ln.strip()]
    if lines and lines[-1] in ('finish', 'finished', 'draft', 'abandon', 'leave', 'leave it'):
        return norm.get(lines[-1], lines[-1]).replace('leave it', 'leave')
    return None


def save_sitting_draft(now=None):
    """A draft copy (PNG + state JSON) under brush/drafts/sitting; the canvas stays open."""
    from astra_tools import brush  # noqa: PLC0415
    now = time.time() if now is None else now
    with brush.TOOL_LOCK:
        st = brush._load()
        if not st or not st.get('open'):
            return ''
        d = os.path.join(brush._DIR, 'drafts', 'sitting')
        os.makedirs(d, exist_ok=True)
        safe = ''.join(c for c in str(st.get('title') or 'untitled') if c.isalnum() or c in ' -_').strip().replace(' ', '_')[:50] or 'untitled'
        base = os.path.join(d, '{}_draft_{}'.format(safe, time.strftime('%Y%m%d_%H%M%S', time.localtime(now))))
        brush._render(st, base + '.png')
        with open(base + '.json', 'w', encoding='utf-8') as fh:
            json.dump(st, fh, ensure_ascii=False, indent=1)
        _sig = brush.strokes_sig(st) if hasattr(brush, 'strokes_sig') else ''   # P4: lets the turn-end copy see this draft is hers
        brush._save_state(dict(st, last_draft=base + '.png', last_draft_ts=now, last_draft_sig=_sig))
    return base + '.png'


def set_title(title):
    """Name the open canvas from her own Title: line. Returns the title set, or ''."""
    t = clean_title(title)
    if not t:
        return ''
    from astra_tools import brush  # noqa: PLC0415
    with brush.TOOL_LOCK:
        st = brush._load()
        if not st or not st.get('open'):
            return ''
        brush._save_state(dict(st, title=t))
    return t


# ------------------------------------------------------------------ gap 7
def left_fact(title_on_easel):
    return ("No choice was read about the open canvas {!r}, so it was left as it is this time; nothing was "
            "opened, saved or painted. The same choice comes up next time.").format(str(title_on_easel or 'untitled'))


# ------------------------------------------------------------------ P2 (22 Oct 2026)
def colour_on():
    return on('ASTRA_PAINT_COLOUR_WORDS')


def flags_on():
    return on('ASTRA_PAINT_FLAGS_ANYWHERE')


def draft_on():
    return on('ASTRA_PAINT_SAVE_DRAFT')


def placeholder_on():
    return on('ASTRA_PAINT_PLACEHOLDER_MARKS')


# ------------------------------------------------------------------ P3 (22 Oct 2026)
def carry_drafts_on():
    return on('ASTRA_PAINT_CARRY_TO_DRAFTS')


def note_cap():
    """Total characters look_changes returns: 20000 with ASTRA_PAINT_NOTE_CAP on, else the old 12000."""
    return (28000 if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN') else 20000) if on('ASTRA_PAINT_NOTE_CAP') else 12000   # audit A4: room for audit_note.md, every note still read whole


def carried_draft_line(title, strokes, when, path):
    return ("The canvas left open from before this run ({!r}, {} stroke{}, opened {}) was kept as a draft, not saved as a "
            "finished painting: {}. It is closed; it is not in the paintings folder.").format(
                title, strokes, '' if strokes == 1 else 's', when, path)


REFUSED_COLOUR_NOTE = ("A colour is any CSS colour name (EXECUTE_TOOL: brush.py | colours lists the 148) "
                       "or a #rrggbb value.")
SYS_COLOUR = "The colour is any CSS colour name or a #rrggbb value."


def is_draft_save(args):
    return any(str(a).strip().lower().lstrip('-') == 'draft' for a in (args or []))


_DRAFT_LINE = re.compile(r"brush\.py\s*\|\s*save\s+-*draft\b[^\n]*", re.I)


def without_draft_saves(reply):
    """The reply with `save --draft` lines taken out, so a draft is never read as her finishing."""
    if not draft_on():
        return reply
    return _DRAFT_LINE.sub('', str(reply or ''))


def flags_anywhere(tokens, known):
    """(flags found, tokens without them): a flag is seen inside a multi-word argument too; other words keep their
    grouping, and an argument with no flag in it is passed on exactly as given."""
    found, clean = set(), []
    for t in [str(x) for x in tokens]:
        ws = t.split()
        hit = [w for w in ws if w in known]
        if not hit:
            clean.append(t)
            continue
        found.update(hit)
        rest = " ".join(w for w in ws if w not in known)
        if rest:
            clean.append(rest)
    return found, clean


_PH_NAMES = ('x1', 'y1', 'x2', 'y2', 'x3', 'y3', 'cx', 'cy', 'colour1', 'colour2', 'colour', 'width', 'outline',
             'alpha', 'r', 'x', 'y', 'size', 'W', 'H', 'title')


def mark_placeholders(desc):
    """The schema's 'Shapes:' forms with each placeholder written <like this>, plus the fact about them."""
    if not placeholder_on() or 'Shapes:' not in desc:
        return desc
    head, _, shapes = desc.partition('Shapes:')
    tail = ''
    if 'Colours:' in shapes:
        shapes, _, tail = shapes.partition('Colours:')
        tail = 'Colours:' + tail
    pat = re.compile(r'(?<![<\w#=])(' + '|'.join(sorted(_PH_NAMES, key=len, reverse=True)) + r')(?![\w>=])')
    shapes = shapes.replace('[outline]', '[<outline width>]').replace('[width]', '[<width>]')
    shapes = pat.sub(lambda m: '<' + m.group(1) + '>', shapes).replace('"words"', '"<words>"')
    head = head.replace('open W H title', 'open <width> <height> <title>')
    out = head + 'Shapes:' + shapes + tail
    return out.rstrip() + (' <...> stands for a number or a colour to fill in; a placeholder written as-is is '
                           'refused, and nothing is painted for it.')
