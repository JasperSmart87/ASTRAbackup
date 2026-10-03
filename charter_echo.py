"""charter_echo.py -- how her charter's own phrases came back in her recent replies, as a counted fact for her next charter look (2026-09-30).

Why: her live charter (revision 6) is pure metaphor ("The lattice has warped, but the balance sheet remains true ... carved from the original stone, even as the chisel has left its mark"),
it was written by her in free time with her PREVIOUS charter in view (each revision reuses the last one's words), and those words now come back in her replies to people: in 3 of 439 real
journal rows, all on 2026-09-29, and all on self-directed questions ("how have you been?", "how did you think you did?", "what are you thinking about?"). In the 2026-09-30 evaluation on
the 8B they were in 3 of 5 replies to "who are you / who made you / what are you made of". She has never been shown that. Nobody seeds the charter (charter.py: NOBODY SEEDS IT) and
nothing here edits a word of it or tells her what to write: it is a fact about her own replies, counted by code, placed in the prompt of the look where she decides KEEP or a new text.
Her journal of replies to PEOPLE only (a named person or an unnamed speaker; never Codex, the easel or her own wanting). ASTRA_CHARTER_FACTS=0 removes it.
Pure apart from one read-only journal query; no model.
"""
import collections
import os
import re
import sqlite3
from contextlib import closing

N_REPLIES = 60
MIN_REPLY_CHARS = 40


def enabled():
    return os.environ.get('ASTRA_CHARTER_FACTS', '1') != '0'


def _journal_path():
    import turn_journal
    return turn_journal.PATH


def recent_replies(limit=N_REPLIES, path=None):
    """Her last completed replies to people, newest first: [str]."""
    import json
    path = path or _journal_path()
    if not os.path.exists(str(path)):
        return []
    out = []
    try:
        with closing(sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)) as db:
            rows = db.execute("SELECT json_extract(data,'$.speaker'), json_extract(data,'$.response') FROM turns "
                              "WHERE json_extract(data,'$.origin')='human turn' AND json_extract(data,'$.completed')=1 "
                              "AND COALESCE(json_extract(data,'$.response'),'')<>'In progress.' ORDER BY at DESC, rowid DESC LIMIT ?", (int(limit) * 6,)).fetchall()
    except sqlite3.Error:
        return []
    try:
        import people
        kinds = {}
    except Exception:  # noqa: BLE001
        people = None
        kinds = {}
    for speaker, response in rows:
        text = str(response or '').strip()
        if len(text) < MIN_REPLY_CHARS:
            continue
        who = str(speaker or '').strip()
        if who:
            if who not in kinds:
                try:
                    kinds[who] = people.kind_of(who) if people else 'person'
                except Exception:  # noqa: BLE001
                    kinds[who] = 'person'
            if kinds[who] != 'person':
                continue
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _canon(hit):
    for stem in ('warp', 'chisel', 'sculpt', 'recalibrat'):
        if hit.startswith(stem):
            return stem + ('e' if stem == 'recalibrat' else '')
    return hit


def echo_line(replies=None, limit=N_REPLIES):
    """A counted sentence about her recent replies and her charter's idiom, or '' when there is nothing to count or the feature is off."""
    if not enabled():
        return ''
    from reply_polish import charter_hits
    replies = recent_replies(limit) if replies is None else list(replies)
    if not replies:
        return ''
    counts, using = collections.Counter(), 0
    for text in replies:
        hits = charter_hits(text)
        using += bool(hits)
        counts.update(_canon(h) for h in hits)
    n = len(replies)
    head = (f"How my charter's own words came back in my last {n} replies to people (counted by my journal, not judged)" if n != 1 else
            "How my charter's own words came back in my last reply to a person (counted by my journal, not judged)")
    if not counts:
        return f"{head}: {'none of them did' if n != 1 else 'none did'}."
    parts = ', '.join(f'"{w}" {c} time{"s" * (c != 1)}' for w, c in counts.most_common())
    return f"{head}: {parts}. {using} of those {n} replies used at least one." if n != 1 else f"{head}: {parts}."
