"""paint_wish.py -- the painting-wish loop of 22-23 Oct 2026 (Wren, 23 Oct 2026; staged for Jasper, each part default 1,
0 = the behaviour before this file).

Overnight 22-23 Oct the painting urge was put to her eight times, 45 min apart, at 1.00; she said yes each time and
named a title; none became a canvas. What the code did:

ASTRA_WISH_LAST_PAINTED   "Last time" read only impulse.json last_done, which only the easel-sitting path
                          (app._impulse_done) writes. Her own paint tool calls in solo turns never reached it, so after
                          her 23:03 finished save the ask still said 11-16 h (the 14:05 sitting). Now a successful solo
                          stroke or save is recorded as painting (time and what it was, no enjoyment sample, since no
                          word of hers was given), the urge it met goes to 0 as started() does, and the age also takes
                          the newest finished picture in brush/paintings.
ASTRA_WISH_THIRD_PERSON   The ask ended "Do I want to paint now? I answer with just yes or no." and the follow-up
                          "What do I want to paint, if anything? ... in my own words" -- wants written in her voice.
                          Now: third-person facts, the options, and the answer format. The web-chat label is
                          "[urge measure]" instead of "[my wanting]".
ASTRA_WISH_BACKOFF        A yes that came to nothing (no canvas opened: she gave options but no pick, or no answer) left
                          the urge at 1.00, so the 45-min gap was the only limit. Now such a yes settles the urge (no
                          'no' is recorded -- she did not say no) and the next ask waits longer: 45, 90, 180, then 360
                          min at most, back to 45 after anything is painted or done. Solo turns can paint at any time.
ASTRA_CARRIED_OVER_RUN    canvas_choice.carried_over() also said "carried over from before this app start" whenever an
                          autosave draft of the canvas existed -- which the autosave writes during the run. Now an
                          autosave counts only when it was written before this app start.
ASTRA_EASEL_PRIVATE_ASK   The easel's question went through brain.think as a human turn from "my easel": she answered a
                          "you" ("your phrase", "What would you like to do?") with options, no pick was read, and the
                          title was dropped. Now it goes the way "my wanting" does (a private activity choice, no human
                          speaking) and asks for one word: keep, new or nothing.
ASTRA_INTERNAL_NOT_PEOPLE A name of one of her own parts (the system askers, "my easel", "my wanting") that first appears
                          in her people book is filed kind "system", not as a person. Existing entries are not changed.
"""
import glob
import os
import time

INTERNAL_NAMES = ('my easel', 'the easel', 'my wanting', 'the game table', 'my discord', 'my body')
GAPS_MIN = (45.0, 90.0, 180.0, 360.0)
_unmet = {'n': 0}


def on(name):
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


# ------------------------------------------------------------------ (a) last painted
def _paintings_dir():
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, 'astra_workspace', 'brush', 'paintings')


def newest_painting_ts(d=None):
    """mtime of the newest finished picture (brush/paintings/*.png), 0.0 when none."""
    try:
        return max([os.path.getmtime(p) for p in glob.glob(os.path.join(d or _paintings_dir(), '*.png'))] or [0.0])
    except OSError:
        return 0.0


def last_painted(e, kind='paint', d=None):
    """impulse entry -> the newest of last_done, last_painted and (paint) the newest finished picture."""
    e = e or {}
    ts = max(float(e.get('last_done') or 0.0), float(e.get('last_painted') or 0.0))
    if kind == 'paint' and on('ASTRA_WISH_LAST_PAINTED'):
        ts = max(ts, newest_painting_ts(d))
    return ts


def note_solo_paint(command, ok=True):
    """daily_tools paint: a stroke or save she made in her own turn is painting. Never raises."""
    if not ok or command not in ('stroke', 'save') or not on('ASTRA_WISH_LAST_PAINTED'):
        return None
    try:
        import impulse  # noqa: PLC0415
        e = impulse.painted('paint', 'solo ' + command)
        reset_backoff()
        return e
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ (b) third person
_NOW = {'paint': ('paint now', 'Painting'), 'play': ('play a game now', 'Playing'),
        'discord': ('look at her Discord now', 'Looking at her Discord')}


def ask_tail(kind):
    now, ing = _NOW.get(kind, (str(kind) + ' now', str(kind).capitalize()))
    return (' Options: {}, or not now. {} is open to her at any time in her own turns as well. '
            'Her answer: yes or no.').format(now, ing)
PAINT_ASK = ('The easel is free. What she paints, if anything, is hers to name: a few words, or a title on its own '
             'line as Title: <title>. Nothing is a fine answer too.')
LOOK_HINT = (' Her records (mood reading, urge measures, diary, last conversation, charter, activities, interests, and '
             'a note on what changed on 22 Oct) can be read with look_at_myself.')
LABEL = '[urge measure] '
OLD_LABEL = '[my wanting] '


def label():
    return LABEL if on('ASTRA_WISH_THIRD_PERSON') else OLD_LABEL


def third_person_window(text):
    """inspiration.window text with its header in the third person."""
    return str(text or '').replace('Some things in my world lately (from my records, not suggestions):',
                                   'Some things in her world lately (from her records, not suggestions):')


# ------------------------------------------------------------------ (c) back off
def gap_s(default_min=45.0):
    if not on('ASTRA_WISH_BACKOFF') or on('ASTRA_WISH_NO_BACKOFF'):   # audit C3: no backoff
        return float(default_min) * 60.0
    steps = (float(default_min),) + GAPS_MIN[1:]
    return steps[min(_unmet['n'], len(steps) - 1)] * 60.0


def unmet_yes(kind):
    """A yes that opened nothing: the urge settles without a 'no'; the next ask waits longer."""
    if not on('ASTRA_WISH_BACKOFF'):
        return None
    _unmet['n'] += 1
    try:
        import impulse  # noqa: PLC0415
        return impulse.settle_quiet(kind, 'asked: yes, nothing opened')
    except Exception:  # noqa: BLE001
        return None


def reset_backoff():
    _unmet['n'] = 0


def unmet_count():
    return _unmet['n']


def is_unmet(what):
    w = str(what or '')
    return w.startswith('yes, but') or w.startswith('yes, then no answer')


# ------------------------------------------------------------------ (d) carried over
def autosave_before_start(rec, started):
    """ASTRA_CARRIED_OVER_RUN: an autosave counts as 'carried over' only when written before this app start."""
    if not on('ASTRA_CARRIED_OVER_RUN'):
        return True
    try:
        return float((rec or {}).get('at') or 0.0) < float(started)
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ (e) the easel asks privately
PRIVATE_SPEAKERS = ('my wanting', 'my easel')


def private_speaker(speaker):
    if speaker == 'my wanting':
        return True
    return speaker == 'my easel' and on('ASTRA_EASEL_PRIVATE_ASK')


def easel_question(title, strokes, wish, opened_ts, carried):
    """Third-person facts and the three options; one word back."""
    when = ''
    try:
        when = time.strftime('%H:%M', time.localtime(float(opened_ts)))
    except (TypeError, ValueError):
        pass
    s = 'Easel facts: a canvas is open: {!r}, {} stroke{}'.format(title, strokes, '' if strokes == 1 else 's')
    s += (', carried over from before this app start.' if carried else
          (', opened at {} in this run.'.format(when) if when else ', opened in this run.'))
    s += ' Her stated wish just now: {!r}.'.format(' '.join(str(wish).split())[:240])
    s += ('\nOptions: keep (she paints on the open canvas now), new (the open canvas is saved as a draft, '
          'nothing deleted, and a canvas titled {!r} opens), or nothing (the easel stays as it is).'
          '\nHer answer: one word, keep, new or nothing.').format(' '.join(str(wish).split())[:240])
    return s


# ------------------------------------------------------------------ Fix 2
def internal_kind(name):
    """'system' for a name of one of her own parts when ASTRA_INTERNAL_NOT_PEOPLE is on, else ''."""
    if not on('ASTRA_INTERNAL_NOT_PEOPLE'):
        return ''
    return 'system' if str(name or '').strip().casefold() in INTERNAL_NAMES else ''
