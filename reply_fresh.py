"""reply_fresh (Wren for Jasper, 5 Nov 2026; t1179u). Two User switches, each on only when "1"; off = exactly as before.

ASTRA_REPLY_FRESH_OPENER: since 3 Nov 23:26 her replies opened "From my own records, here's how I'd answer...".
Those replies were then fed back to her, unchanged, as examples of how she answers: in my_timeline chat
moments ('-- I answered: "From my own records, here's how..."'), in my_own_past_words_on_this, and in
recent_dialogue. Each new reply copied the frame and was saved again (self-reinforcing). With this switch on,
the PROMPT COPY of those past replies leaves out only that leading frame clause; the saved records on disk,
every other word, and the reply she writes now are untouched. Nothing is blocked or rewritten in her output.

ASTRA_REPLY_FRESH_WATCH: "what did you think of the song i just showed you?" has no watch/video word, so
_watch_cue and watch_memory.context_for_question saw no Watch question and the just-saved session (looks +
heard) never reached the prompt; she answered from timeline records and her past song replies instead. With
this switch on, a turn that refers to something just shown/played/heard (or a song/lyrics/music) while a Watch
is live or ended within the last 30 minutes resolves to the latest Watch session, the same way the existing
pronoun follow-up does. Also (5 Nov evening): "what did you think of what you last watched?" failed
strong_watch_cue under ASTRA_WATCH_STRICT_ROUTE and JUST_SHOWN_MAX_AGE blocked a 56-minute-later ask; with
this switch on, last/latest/just watched (and last video/clip you watched) is a strong Watch cue and routes
to the latest finished sitting with no 30-minute cap. "just shown/played/heard" keeps the age window.
Evidence only: it adds the record, removes nothing.
"""
from __future__ import annotations

import os
import re
import time

OPENER_SWITCH = 'ASTRA_REPLY_FRESH_OPENER'
WATCH_SWITCH = 'ASTRA_REPLY_FRESH_WATCH'
JUST_SHOWN_MAX_AGE = 1800

_OPENER = re.compile(
    r"From my (?:own |current |saved )?(?:[A-Za-z]+ ){0,2}records?(?: [^\s:\"]+){0,3},? "
    r"here(?:'|\u2019)?s how I(?:(?:'|\u2019)d| would| will)? (?:answer|respond|reply)\b[^:\"\n]{0,60}:\s*",
    re.I)
_JUST_SHOWN = re.compile(
    r"\b(?:show(?:ed|n|ing)?|play(?:ed|ing)?|put on|sen[dt]|shar(?:ed|ing))\s+(?:you|u)\b"
    r"|\b(?:you|u)\s+(?:just\s+)?(?:heard|hear|saw|see|listen(?:ed)?(?:\s+to)?)\b"
    r"|\b(?:song|songs|music|lyrics?|track|tune|singer|band)\b", re.I)
# last/latest/just watched: strong cue; no JUST_SHOWN_MAX_AGE (see just_shown_query).
_LAST_WATCHED = re.compile(
    r"\b(?:what\s+(?:you|u)\s+)?(?:last|latest)\s+watched\b"
    r"|\b(?:you|u)\s+(?:last|latest)\s+watched\b"
    r"|\b(?:last|latest)\s+(?:video|clip|film)(?:\s+(?:that\s+)?(?:you|u)\s+watched)?\b"
    r"|\bjust\s+watched\b"
    r"|\b(?:video|clip|film)\s+(?:you|u)\s+(?:last|just)\s+watched\b",
    re.I)


def _on(name):
    return os.environ.get(name, '0').strip() == '1'


def strip_opener(text):
    """The text with the 'From my records, here's how I'd answer...:' frame clause removed (switch on)."""
    if not _on(OPENER_SWITCH) or not isinstance(text, str) or 'ecord' not in text:
        return text
    return _OPENER.sub('', text)


def clean_evidence(value):
    """A copy of a prompt evidence value (str / dict / list) with the frame clause left out of every string."""
    if not _on(OPENER_SWITCH):
        return value
    if isinstance(value, str):
        return strip_opener(value)
    if isinstance(value, dict):
        return {k: clean_evidence(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_evidence(v) for v in value]
    return value


def clean_statements(statements):
    """recent_dialogue view copy: my earlier replies without the frame clause. The stored dialogue is not touched."""
    if not _on(OPENER_SWITCH) or not isinstance(statements, dict):
        return statements
    ex = statements.get('exchanges')
    if not isinstance(ex, list):
        return statements
    out = []
    for e in ex:
        if isinstance(e, dict) and isinstance(e.get('astra_replied'), str):
            e = {**e, 'astra_replied': strip_opener(e['astra_replied'])}
        out.append(e)
    return {**statements, 'exchanges': out}


def _recent_watch(now=None, max_age=None):
    try:
        import watch_memory
        if (watch_memory.conversation_evidence() or {}).get('active'):
            return True
        age = JUST_SHOWN_MAX_AGE if max_age is None else max_age
        return bool(watch_memory.recent_finished_evidence(max_age=age))
    except Exception:  # noqa: BLE001
        return False


def last_watched_cue(text):
    """True when the text asks about the last/latest/just watched sitting (caller gates the switch)."""
    return bool(_LAST_WATCHED.search(str(text or '')))


def just_shown_query(user_text):
    """watch query for this turn: user_text, or user_text plus the latest-session reference (switch on)."""
    if not _on(WATCH_SWITCH):
        return user_text
    text = str(user_text or '')
    last = last_watched_cue(text)
    shown = bool(_JUST_SHOWN.search(text))
    if not last and not shown:
        return user_text
    if last:
        # "last/latest watched" means the latest finished sitting; no 30-minute cap.
        if not _recent_watch(max_age=365 * 86400):
            return user_text
        try:
            from log import get_logger
            get_logger('MEMORY_AGENT').info(
                '[REPLY_FRESH] [WATCH_LAST_CUE] last/latest watched; latest finished sitting is its evidence (no age cap)')
        except Exception:  # noqa: BLE001
            pass
        return text + '\nPrior question identifying the video topic: the video you just watched'
    if not _recent_watch():
        return user_text
    try:
        from log import get_logger
        get_logger('MEMORY_AGENT').info('[REPLY_FRESH] turn refers to what was just shown; latest Watch session is its evidence')
    except Exception:  # noqa: BLE001
        pass
    return text + '\nPrior question identifying the video topic: the video you just watched'
