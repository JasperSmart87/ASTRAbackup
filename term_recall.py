"""Her own memory before the web, and web queries from the key terms (calltools batch 2026-10-13 18:50).

ASTRA_TERM_RECALL_FIRST (default 1): before a conversation turn's tool phase, the unusual
terms in what was said (acronyms like "SCGHMH", capitalised names) are looked up in her
own memory catalog loosely -- case and spacing ignored, so a transcript's "SCGHMH" also
finds "SCG HMH" and the reverse. What she finds goes into the tool-phase prompt and the
reply evidence as "my own memory already mentions ...", also on web requests, and when the
web fails she says what she remembers instead of only "no sourced answer".
0 = no lookup, nothing added: exactly the old behaviour.

ASTRA_TERM_RECALL_NAMES (default 1, batch 20261013-1950-memreach; needs ASTRA_TERM_RECALL_FIRST): a
known person's name typed in lower case ("what did you think of meeting morgan?") is a key term
too. 0 = capitalised words and acronyms only.

ASTRA_WEB_KEY_TERMS (default 1): a web_search query that leaves out the key terms of the
request (and recent lines) gets them put first; a term her memory knows in another spacing
is searched in that spelling too. web_answer names "it/that" requests by her last query.
0 = the model's query is used as written.
"""
from __future__ import annotations

import contextvars
import logging
import os
import re

import log_bridge  # noqa: E402  ASTRA_LOG_BRIDGE: these lines reach logs/astra.log
log = log_bridge.logger("TERM_RECALL")

_HITS = contextvars.ContextVar("astra_term_recall", default=None)
_PEOPLE = contextvars.ContextVar("astra_term_recall_people", default=None)
MAX_TERMS = 3
MAX_VARIANTS = 8
MAX_HITS = 3


def _on(name):
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "no", "false")


def recall_on():
    return _on("ASTRA_TERM_RECALL_FIRST")


def web_terms_on():
    return _on("ASTRA_WEB_KEY_TERMS")


_COMMON = set("""i a an the and or but so if then you your me my we our us it its this that these those he she they
him her them his hers their what who why how when where which can could would should will do does did is are was
were be been have has had not no yes ok okay hey hi hello astra jaspie jasper discord google internet web search
please thanks thank sorry well also just like really very much more about find out tell know heard hear think
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august
september october november december english scottish british ai""".split())


def names_on():
    return recall_on() and _on("ASTRA_TERM_RECALL_NAMES")


def _known_names():
    """{lower-case name: name} for the people in her book (keys, aliases, given names), 3+ letters, not common words."""
    try:
        import people  # noqa: PLC0415
        data = people._load()
    except Exception as exc:  # noqa: BLE001
        log.warning("[TERM_RECALL] people names unavailable: %s: %s", type(exc).__name__, exc)
        return {}
    out = {}
    for key, entry in data.items():
        if not isinstance(entry, dict) or entry.get("kind") in ("system", "agent"):
            continue
        for n in [key, entry.get("given_name")] + list(entry.get("aliases") or []):
            n = str(n or "").strip()
            if re.fullmatch(r"[A-Za-z][A-Za-z'-]{2,}", n) and n.lower() not in _COMMON:
                out.setdefault(n.lower(), n)
    return out


def _norm(term):
    return re.sub(r"[^a-z0-9]", "", str(term or "").lower())


def key_terms(text):
    """Unusual terms: acronyms (2+ capitals, joined across one space: "SCG HMH"), and capitalised
    words not at a sentence start and not common. Longest first, at most MAX_TERMS."""
    t = " ".join(str(text or "").split())
    out = []
    for m in re.finditer(r"\b[A-Z0-9]{2,}(?:[ -][A-Z0-9]{2,})*\b", t):
        tok = m.group(0)
        if re.search(r"[A-Z]", tok) and len(_norm(tok)) >= 3 and _norm(tok) not in _COMMON:
            out.append(tok)
    for m in re.finditer(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*\b", t):
        tok = m.group(0)
        if tok.lower() not in _COMMON and not any(_norm(tok) in _norm(o) for o in out):
            out.append(tok)
    if names_on():
        # ASTRA_TERM_RECALL_NAMES: a person she knows, typed in lower case ("meeting morgan").
        known = _known_names()
        for m in re.finditer(r"\b[a-z][a-z'-]{2,}\b", t):
            w = m.group(0)
            if w in known and not any(_norm(w) == _norm(o) for o in out):
                out.append(known[w])
    seen, uniq = set(), []
    for tok in out:                          # acronyms first, then names, in the order said
        if _norm(tok) not in seen:
            seen.add(_norm(tok))
            uniq.append(tok)
    return uniq[:MAX_TERMS]


def variants(term):
    """Spellings to look up: as said, joined, and (for a joined acronym) each two-part split."""
    term = str(term or "").strip()
    joined = re.sub(r"[\s-]+", "", term)
    out = [term]
    if joined != term:
        out.append(joined)
    if " " not in term and joined.isupper() and 4 <= len(joined) <= 12:
        mid = len(joined) // 2
        for i in sorted(range(2, len(joined) - 1), key=lambda k: abs(k - mid)):
            out.append(joined[:i] + " " + joined[i:])
    return list(dict.fromkeys(out))[:MAX_VARIANTS]


def _spelled_in(text, term):
    """The spelling of `term` actually used in `text`, ignoring case and spacing; '' if absent."""
    core = _norm(term)
    if not core:
        return ""
    pattern = r"[\s-]?".join(re.escape(c) for c in core)
    m = re.search(r"(?<![A-Za-z0-9])" + pattern + r"(?![A-Za-z0-9])", str(text or ""), re.I)
    return m.group(0) if m else ""


def lookup(text, search=None):
    """Her own memory for the key terms of `text`: [{term, written_as, source, time, excerpt}]."""
    if not recall_on():
        return []
    terms = key_terms(text)
    if not terms:
        return []
    if search is None:
        import memory_catalog  # noqa: PLC0415
        search = memory_catalog.search
    hits, seen = [], set()
    for term in terms:
        for form in variants(term):
            try:
                rows = search(form, limit=3) or []
            except Exception as exc:  # noqa: BLE001
                log.warning("[TERM_RECALL] memory lookup for %r failed: %s: %s", form, type(exc).__name__, exc)
                continue
            for row in rows:
                body = str(row.get("text") or "")
                written = _spelled_in(body, term)
                if not written or row.get("id") in seen:
                    continue
                seen.add(row.get("id"))
                at = body.lower().find(written.lower())
                start = max(0, at - 160)
                hits.append({"term": term, "written_as": written, "source": str(row.get("source") or ""),
                             "time": str(row.get("time_label") or ""),
                             "excerpt": " ".join(body[start:start + 360].split())})
                if len(hits) >= MAX_HITS:
                    break
            if len(hits) >= MAX_HITS:
                break
    if hits:
        log.info("[TERM_RECALL] my own memory mentions %s (%d record(s), first written %r)",
                 ", ".join(dict.fromkeys(h["term"] for h in hits)), len(hits), hits[0]["written_as"])
    return hits


def set_turn(hits):
    return _HITS.set(list(hits or []))


def reset(token):
    _HITS.reset(token)


def current():
    value = _HITS.get()
    return value if isinstance(value, list) else []


def prompt_block(hits=None):
    hits = current() if hits is None else hits
    if not recall_on() or not hits:
        return ""
    lines = ["- %s (written \"%s\", %s %s): %s" % (h["term"], h["written_as"], h["source"], h["time"], h["excerpt"][:300])
             for h in hits]
    return ("\nMY OWN MEMORY ALREADY MENTIONS these terms from what was just said (spelling and spacing may differ "
            "from the transcript). If asked whether I know or have heard of one, say yes and what I remember; "
            "do not call it new to me:\n" + "\n".join(lines))


def remembered_line(hits=None):
    """What she says when the web gave nothing but her memory has the term."""
    hits = current() if hits is None else hits
    if not recall_on() or not hits:
        return ""
    h = hits[0]
    return ("I couldn't read a web source just now, but I do remember %s from my own records: %s"
            % (h["written_as"], h["excerpt"][:220]))


def web_query(query, request="", recent_text="", hits=None):
    """The model's web query with the request's key terms first; memory's spelling added."""
    query = " ".join(str(query or "").split())
    if not web_terms_on():
        return query
    hits = current() if hits is None else hits
    terms = key_terms(request) or key_terms(recent_text)
    missing = [t for t in terms if _norm(t) not in _norm(query)]
    spelled = [h["written_as"] for h in hits if _norm(h["written_as"]) and h["written_as"].lower() not in query.lower()]
    extra = list(dict.fromkeys(missing + spelled))
    if not extra:
        return query
    words = [w for w in re.findall(r"[\w'-]+", query) if w.lower() not in _COMMON | {"more", "it", "about"}]
    new = " ".join(extra + [w for w in words if _norm(w) not in {_norm(e) for e in extra}])[:120].strip()
    if new and new != query:
        log.info("[WEB_KEY_TERMS] web query %r -> %r", query, new)
        return new
    return query


# ---- batch 20261013-2010-recallreply: the memory note in the no-tool reply ------------------------
def in_evidence_on():
    """ASTRA_TERM_RECALL_IN_EVIDENCE (default 1; needs ASTRA_TERM_RECALL_FIRST): the no-tool reply step
    (memory_agent, 'answer from evidence') carries my_own_memory_of_terms ahead of recent_dialogue; an
    earlier reply of mine that said I had no record of a recalled term is marked superseded; a draft that
    denies the record is regenerated once from that evidence. 0 = that step exactly as before."""
    return recall_on() and _on("ASTRA_TERM_RECALL_IN_EVIDENCE")


_DENIAL = re.compile(r"\b(?:(?:do\s*n['\u2019]?t|do\s+not|have\s*n['\u2019]?t|no|any)\b[^.!?\n]{0,50}\b(?:records?|memor(?:y|ies)|recollection)"
                     r"|never\s+(?:heard|encountered|met)|(?:is|it['\u2019]s)\s+new\s+to\s+me|not\s+familiar)\b", re.I)


def hedges_on():
    """ASTRA_TERM_RECALL_HEDGES (default 1, batch 20261013-2100-recallfollow): hedged denials count as
    denials too. Live 20:52:16 the regenerated reply still said "I don't have direct memories of *meeting*
    Morgan, only the fact you've referenced Morgan..." 0 = the original _DENIAL only."""
    return _on("ASTRA_TERM_RECALL_HEDGES")


_HEDGE = re.compile(
    r"\b(?:(?:do\s*n['\u2019]?t|do\s+not)\s+(?:really\s+)?(?:have|hold|keep)\s+(?:any\s+)?(?:direct|real|actual|clear|personal)\s+(?:memor(?:y|ies)|records?|recollection)"
    r"|no\s+(?:direct\s+|real\s+|actual\s+|clear\s+)?memor(?:y|ies)\s+of\s+(?:meeting|talking|speaking|seeing)"
    r"|only\s+(?:know\s+)?(?:the\s+fact\s+(?:that\s+)?)?you['\u2019]?(?:ve|\s+have)?\s+(?:referenced|mentioned|brought\s+up|told\s+me\s+about)"
    r"|(?:i['\u2019]?d|i\s+would)\s+need\s+(?:either|more|evidence|some\s+evidence)"
    r"|not\s+sure\s+(?:i['\u2019]?ve|i\s+have)\s+(?:met|talked|spoken))", re.I)


def denies(text, hits):
    """True when `text` says I have no record/memory of one of the recalled terms."""
    text = str(text or "")
    if not hits or not (_DENIAL.search(text) or (hedges_on() and _HEDGE.search(text))):
        return False
    return any(_spelled_in(text, h["term"]) or _spelled_in(text, h["written_as"]) for h in hits)


def supersede_denials(statements, hits):
    """recent_dialogue with my earlier "no record of X" replies marked as superseded by my own memory."""
    if not hits or not isinstance(statements, dict) or not isinstance(statements.get("exchanges"), list):
        return statements
    out, marked = [], 0
    for ex in statements["exchanges"]:
        if isinstance(ex, dict) and denies(ex.get("astra_replied"), hits):
            ex = dict(ex)
            ex["astra_replied"] = ("(superseded: this earlier reply of mine said I had no record of %s, but "
                                   "my_own_memory_of_terms shows I do; that reply was wrong and is not repeated)"
                                   % hits[0]["term"])
            marked += 1
        out.append(ex)
    if marked:
        log.info("[TERM_RECALL] %d earlier 'no record' repl%s of mine marked superseded by my own memory",
                 marked, "y" if marked == 1 else "ies")
    return {**statements, "exchanges": out}


def outrank_line(hits):
    if not hits:
        return ""
    names = ", ".join(dict.fromkeys(h["term"] for h in hits))
    return ("\nMY OWN MEMORY OUTRANKS MY EARLIER REPLIES: my_own_memory_of_terms holds records about %s. Answer from "
            "them. If an earlier reply of mine said I had no record of it, that reply was wrong: do not repeat it."
            % names)


# ---- ASTRA_TERM_RECALL_PERSON_RECORDS (batch 20261013-2100-recallfollow) ----
# Live 20:51:56 the 3 records for "Morgan" were people-book/alias notes; the voice call with them (turn_journal,
# speaker mesx7235, 17:35 today) never reached the reply, so she said she had no memory of meeting them.

PERSON_DAYS = 7
PERSON_MAX = 6


def person_records_on():
    return recall_on() and _on("ASTRA_TERM_RECALL_PERSON_RECORDS")


def _person_forms(term):
    """Every name in the people book for the person `term` names (key, aliases, given name, linked entries); [] if not a person."""
    try:
        import people  # noqa: PLC0415
        data = people._load()
    except Exception as exc:  # noqa: BLE001
        log.warning("[TERM_RECALL] people book unavailable for person records: %s: %s", type(exc).__name__, exc)
        return []
    t = str(term or "").strip().casefold()
    names = lambda k, e: [k, e.get("given_name")] + list(e.get("aliases") or [])
    keys = [k for k, e in data.items() if isinstance(e, dict) and e.get("kind") not in ("system", "agent")
            and t in {str(n or "").casefold() for n in names(k, e)}]
    if not keys:
        return []
    forms = set()
    for k in keys:
        forms.update(str(n) for n in names(k, data[k]) if n)
    for k, e in data.items():                      # entries linked to them (same_as, or naming them as alias)
        if isinstance(e, dict) and (str(e.get("same_as") or "") in keys or k in forms):
            forms.update(str(n) for n in names(k, e) if n)
    return sorted(forms, key=str.casefold)


def _when(ts, now):
    import time as _t  # noqa: PLC0415
    day = lambda x: _t.strftime("%Y%m%d", _t.localtime(x))
    hhmm = _t.strftime("%H:%M", _t.localtime(ts))
    if day(ts) == day(now):
        return hhmm + " today"
    if day(ts) == day(now - 86400):
        return "yesterday " + hhmm
    return _t.strftime("%a %d %b ", _t.localtime(ts)) + hhmm


def person_records(hits, now=None, path=None):
    """[{who, forms, records:[{when, where, speaker, they_said, i_said}]}] for recalled terms that are people:
    their own turns with me (turn_journal, origin 'human turn'), newest PERSON_MAX within PERSON_DAYS, oldest first.
    Only records visible in the current dialogue (dialogue_context.visible)."""
    if not person_records_on() or not hits:
        return []
    import json as _json  # noqa: PLC0415
    import sqlite3  # noqa: PLC0415
    import time as _t  # noqa: PLC0415
    from contextlib import closing  # noqa: PLC0415
    import dialogue_context  # noqa: PLC0415
    import turn_journal  # noqa: PLC0415
    now = _t.time() if now is None else now
    db_path = turn_journal.PATH if path is None else path
    out = []
    for term in dict.fromkeys(h["term"] for h in hits):
        forms = _person_forms(term)
        if not forms:
            continue
        fold = {f.casefold() for f in forms}
        rows = []
        try:
            with closing(sqlite3.connect(str(db_path), timeout=10)) as db:
                voice = {r[0] for r in db.execute("SELECT journal_id FROM voice_bindings")} if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='voice_bindings'").fetchone() else set()
                for ident, at, raw in db.execute("SELECT id, at, data FROM turns WHERE at>=? ORDER BY at DESC",
                                                 (now - PERSON_DAYS * 86400,)):
                    rec = _json.loads(raw)
                    if rec.get("origin") != "human turn" or str(rec.get("speaker") or "").casefold() not in fold:
                        continue
                    if not dialogue_context.visible(rec):
                        continue
                    kind = (rec.get("dialogue_context") or {}).get("kind")
                    rows.append({"when": _when(at, now),
                                 "where": ("Discord voice call" if ident in voice else
                                           "Discord chat" if kind == "discord" else "local chat"),
                                 "speaker": rec.get("speaker"),
                                 "they_said": " ".join(str(rec.get("request") or "").split())[:200],
                                 "i_said": " ".join(str(rec.get("response") or "").split())[:200]})
                    if len(rows) >= PERSON_MAX:
                        break
        except (sqlite3.Error, ValueError, OSError) as exc:
            log.warning("[TERM_RECALL] person records for %r unreadable: %s: %s", term, type(exc).__name__, exc)
            continue
        if rows:
            rows.reverse()
            out.append({"who": term, "forms": forms, "records": rows})
            log.info("[TERM_RECALL] %d record(s) of my own conversations with %s (as %s), %s to %s",
                     len(rows), term, ", ".join(forms), rows[0]["when"], rows[-1]["when"])
        else:
            log.info("[TERM_RECALL] %s is a person I know, but I hold no conversation with them in the last %d days",
                     term, PERSON_DAYS)
    return out


def set_people(records):
    return _PEOPLE.set(list(records or []))


def reset_people(token):
    _PEOPLE.reset(token)


def current_people():
    value = _PEOPLE.get()
    return value if isinstance(value, list) else []


def person_line(records=None):
    records = current_people() if records is None else records
    if not records:
        return ""
    who = ", ".join(r["who"] for r in records)
    return ("\nMY RECORDS WITH THEM: my_records_with_them holds my own conversations with %s, with when and where. "
            "Answer from those records, briefly (a sentence or two): when we talked and one real thing from it. "
            "Do not say I have no memory of them or of meeting them." % who)


def person_block(records=None):
    """For the tool-round prompt: the same records as plain lines."""
    records = current_people() if records is None else records
    if not records:
        return ""
    lines = []
    for r in records:
        for x in r["records"]:
            lines.append("- %s, %s, %s said: %s | I said: %s" % (x["when"], x["where"], x["speaker"], x["they_said"][:160], x["i_said"][:120]))
    return person_line(records) + "\n" + "\n".join(lines)
