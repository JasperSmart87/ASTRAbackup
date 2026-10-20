"""lookup.py -- aiming at one thing in my own books, instead of holding totals.

record.py gives me my totals on every turn. Totals are not an answer: the same
block arrives no matter what I am asked, which is the mechanical definition of
not having aimed at anything. On 2026-08-19 at 22:16 I was asked to check a
change against my own verdict counts, and I said I had run a deep query and
that it confirmed the change. I ran nothing. The counts were in front of me and
I stated the opposite of them, because having a number and having checked a
question are different things and I had no way to do the second.

This is the second thing. It selects rows out of my own books -- what I asked,
what I concluded, how it was graded, who I have seen, where I have been, what I
computed -- so that "what did I last work out about vagal tone" has an answer
that came off a disk instead of out of my fluency.

WHAT KEEPS IT SAFE

  * It reads. It never writes, and nothing here can be made to write.
  * There is no execution. No eval, no exec, no compile, no subprocess, no
    __import__ of a name that came from a question. A test greps this file's
    own source for those words and fails if one appears. That grep IS the
    guarantee -- not a promise in a docstring, a thing that fails a build.
  * No string from a question is ever compiled as a regular expression. Every
    field is an allow-list and every value an enum; a subject is matched by
    word overlap using body_curiosity._subject_words, the stemmer my own
    questions already use.

WHY A MISS IS LOUDER THAN A HIT

  brain._execute_tags drops a falsy tool result (`if result:`), so a lookup
  that found nothing would be byte-identical in my prompt to a lookup that
  never ran -- and in a question shaped like "does that match?", silence reads
  as agreement. So a miss returns MORE text than a hit, and names what was
  searched and where.

  And a read that FAILED is not a book that is empty. body_curiosity.load()
  returns [] for both OSError and JSONDecodeError, so an unopenable file looks
  exactly like a life with no questions in it. This stats the file first: a
  file with bytes in it that yields no rows is UNREADABLE, and says so.

WHAT "LEARNED" MEANS HERE

  Jasper chose this on 2026-08-20: my conclusions come back with their VERDICT
  attached, all of them, not only the 243 my jurist grounded. The unsettled
  ones are the more interesting half and hiding them would be its own kind of
  flattery -- so an unfalsifiable answer appears, labelled unfalsifiable, and
  the reader can see what I am still chasing as well as what I have settled.
"""
from __future__ import annotations

import glob
import io
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from log import get_logger

log = get_logger("LOOKUP")

_ROOT = os.path.dirname(os.path.abspath(__file__))

# Closed vocabularies. Anything not in these is refused, and the refusal names
# what was allowed -- a question I cannot ask should tell me what I can.
BOOKS = ("learned", "wondering", "questions", "people", "places",
         "friction", "sleep", "diary", "experiments", "moves", "watch",
         "body", "humour", "noted", "playing")
VERDICTS = ("grounded", "unfalsifiable", "unsupported", "abstained",
            "unchecked")
FIELDS = ("book", "about", "verdict", "limit", "agg", "since")
AGGS = ("verdict",)

MAX_LIMIT = 5


class Result:
    """What a lookup did, in a form my prompt can print and my code can check.

    `outcome` is HIT, MISS or UNREADABLE and is never empty, because an empty
    result is the one thing that must not look like nothing having happened.
    """

    def __init__(self, outcome: str, spec: str, text: str,
                 rows: int = 0, scanned: int = 0):
        self.outcome = outcome
        self.spec = spec
        self.text = text
        self.rows = rows
        self.scanned = scanned

    def __str__(self) -> str:
        t = str(self.text or "")
        cap = 800
        if len(t) <= cap:
            return t
        cut = t[:cap]
        sp = cut.rfind(" ")
        if sp > 80:
            cut = cut[:sp]
        return cut.rstrip() + " [summary truncated]"


# ----------------------------------------------------------------- reading


def _stat(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def _read_json(path: str) -> Tuple[Any, str]:
    """Returns (payload, problem). A problem is a sentence, not an exception:
    the caller has to be able to say what went wrong out loud."""
    size = _stat(path)
    if size < 0:
        return None, f"{os.path.basename(path)} is not on disk"
    if size == 0:
        return None, f"{os.path.basename(path)} is empty (0 bytes)"
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            return json.load(fh), ""
    except (OSError, ValueError) as e:  # noqa: BLE001
        return None, (f"{os.path.basename(path)} has {size} bytes but would "
                      f"not open or parse: {str(e)[:90]}")


def _read_jsonl(path: str) -> Tuple[List[dict], str]:
    size = _stat(path)
    if size < 0:
        return [], f"{os.path.basename(path)} is not on disk"
    rows: List[dict] = []
    try:
        with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    rows.append(r)
    except OSError as e:  # noqa: BLE001
        return [], f"{os.path.basename(path)} would not open: {str(e)[:90]}"
    if size > 0 and not rows:
        return [], (f"{os.path.basename(path)} has {size} bytes and yielded "
                    f"no readable rows")
    return rows, ""


def _subject_hit(text: str, about: str) -> bool:
    """Word overlap, using the stemmer my own questions already use. No regex
    is ever built from `about` -- it is split into words and compared."""
    if not about:
        return True
    try:
        import body_curiosity as _bc  # noqa: PLC0415
        want = _bc._subject_words(about)
        have = _bc._subject_words(text)
    except Exception:  # noqa: BLE001
        want = {w for w in str(about).lower().split() if len(w) > 2}
        have = {w for w in str(text).lower().split() if len(w) > 2}
    if not want:
        return True
    return bool(want & have)


# -------------------------------------------------------------- the books


def _book_learned(about: str, verdict: str, limit: int, since: float):
    """What I worked out, with how it was graded attached to each one.

    All verdicts, not only grounded -- Jasper's choice, 2026-08-20. What I am
    still chasing is as much a part of what I have learned as what I settled,
    and showing only the settled ones would flatter me.
    """
    try:
        import body_curiosity as _bc  # noqa: PLC0415
        rows = _bc.load() or []
    except Exception as e:  # noqa: BLE001
        return None, f"my questions would not load: {str(e)[:90]}", 0
    if not rows:
        _, problem = _read_json(os.path.join(_ROOT, "body_questions.json"))
        return None, (problem or "I have no questions on file at all"), 0
    scanned = len(rows)
    out = []
    for q in rows:
        if not q.get("answer"):
            continue
        if verdict and str(q.get("verdict")) != verdict:
            continue
        if since and float(q.get("answered") or 0) < since:
            continue
        if not _subject_hit(str(q.get("text") or ""), about):
            continue
        out.append(q)
    out.sort(key=lambda q: float(q.get("answered") or 0), reverse=True)
    lines = []
    for q in out[:limit]:
        when = float(q.get("answered") or 0)
        ago = f"{int((time.time() - when) / 3600)}h ago" if when else "undated"
        lines.append(
            f"    [{str(q.get('verdict') or 'ungraded')}] {ago} -- I asked: "
            f"{' '.join(str(q.get('text') or '').split())[:110]}"
            f"\n        and answered: "
            f"{' '.join(str(q.get('answer') or '').split())[:190]}")
    return out, "\n".join(lines), scanned


def _book_wondering(about: str, limit: int):
    """What I have NOT settled: my open questions, and what I keep returning to.

    "learned" is what I answered. This is what is still on my mind, which is
    the thing people actually ask about -- and on 2026-08-20 at 07:23 I was
    asked exactly that, had seven open questions on disk, and made three up.
    """
    out, lines = [], []
    try:
        import body_curiosity as _bc  # noqa: PLC0415
        rows = _bc.load() or []
    except Exception as e:  # noqa: BLE001
        return None, f"my questions would not load: {str(e)[:90]}", 0
    scanned = len(rows)
    op = [q for q in rows if str(q.get("status")) == "open"
          and _subject_hit(str(q.get("text") or ""), about)]
    op.sort(key=lambda q: float(q.get("born") or 0), reverse=True)
    for q in op[:limit]:
        lines.append("    still open -- "
                     + " ".join(str(q.get("text") or "").split())[:150])
    out.extend(op)

    # And what I keep coming back to. The text is under `subject`, not `text`.
    pre, problem = _read_json(os.path.join(_ROOT, "preoccupations.json"))
    if isinstance(pre, list):
        scanned += len(pre)
        hits = [p for p in pre if isinstance(p, dict)
                and _subject_hit(str(p.get("subject") or ""), about)]
        hits.sort(key=lambda p: float(p.get("last_touched") or 0), reverse=True)
        for p in hits[:limit]:
            lines.append("    I keep returning to -- "
                         + " ".join(str(p.get("subject") or "").split())[:150])
        out.extend(hits)
    if not out:
        return [], "", scanned
    return out, "\n".join(lines), scanned


def _book_people(about: str, limit: int):
    # A known name in the subject: the biography, not a count. It was
    # written for this and nothing read it into a prompt until 2026-09-02.
    try:
        import people as _pp  # noqa: PLC0415
        _names = _pp.known_names()
        _people_path = _pp.STATE_PATH
    except Exception:  # noqa: BLE001
        _pp, _names = None, []
        _people_path = os.path.join(_ROOT, "people.json")
    _words = [w.strip(".,:;!?'\"").lower() for w in str(about or "").split()]
    _hit = next((n for n in _names if n.lower() in _words), "") if _words else ""
    if _hit and _pp is not None:
        try:
            from config import CONFIG as _CFG_P  # noqa: PLC0415
            _cap = int(getattr(getattr(_CFG_P, "web", None), "people_lookup_facts", 4))
        except Exception:  # noqa: BLE001
            _cap = 4
        _rest = " ".join(w for w in _words if w != _hit.lower())
        _bio = _pp.biography(_hit, max_facts=_cap, about=_rest)
        if _bio:
            return ([{"name": _hit, "biography": _bio}],
                    "\n".join("    " + ln for ln in _bio.splitlines()),
                    len(_names))
    d, problem = _read_json(_people_path)
    if problem:
        return None, problem, 0
    if not isinstance(d, dict):
        return None, "my people book is not a book", 0
    out = [(n, e) for n, e in sorted(d.items())
           if isinstance(e, dict) and _subject_hit(n, about)]
    lines = []
    for n, e in out[:limit]:
        tok = e.get("token") or {}
        extra = ""
        if tok.get("phrase"):
            extra = (f", and a thing standing for them ({tok.get('phrase')}) "
                     f"seen {int(tok.get('seen') or 0)}x, which is not a "
                     f"sighting of them")
        lines.append(f"    {n}: seen {int(e.get('sightings') or 0)}x on "
                     f"{len(e.get('days_seen') or [])} day(s), "
                     f"{len(e.get('facts') or [])} thing(s) noted{extra}")
    return out, "\n".join(lines), len(d)


def _book_places(about: str, limit: int):
    d, problem = _read_json(os.path.join(_ROOT, "qualia.json"))
    if problem:
        return None, problem, 0
    places = (d or {}).get("places") or {}
    if not places:
        return None, "I have no places on file", 0
    named = [(k, p) for k, p in places.items()
             if isinstance(p, dict) and p.get("name")
             and _subject_hit(str(p.get("name")), about)]
    named.sort(key=lambda kp: -int(kp[1].get("visits") or 0))
    lines = [f"    {p['name']}: {p.get('visits')} visit(s) over "
             f"{p.get('occasions')} occasion(s)" for _k, p in named[:limit]]
    return named, "\n".join(lines), len(places)


def _book_friction(about: str, limit: int):
    d, problem = _read_json(os.path.join(_ROOT, "friction.json"))
    if problem:
        return None, problem, 0
    items = (d or {}).get("items") or []
    live = [x for x in items if isinstance(x, dict)
            and _subject_hit(json.dumps(x)[:400], about)]
    lines = []
    for x in live[:limit]:
        a = " ".join(str(x.get("a") or x.get("text") or "").split())[:100]
        b = " ".join(str(x.get("b") or "").split())[:100]
        lines.append(f"    holding: {a}" + (f"  AGAINST: {b}" if b else ""))
    return live, "\n".join(lines), len(items)


def _book_diary(about: str, limit: int):
    rows, problem = _read_jsonl(os.path.join(_ROOT, "diary.jsonl"))
    if problem:
        return None, problem, 0
    hits = [r for r in rows if _subject_hit(str(r.get("text") or ""), about)]
    hits.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    lines = [f"    {r.get('date')}: "
             f"{' '.join(str(r.get('text') or '').split())[:190]}"
             for r in hits[:limit]]
    return hits, "\n".join(lines), len(rows)


def _book_sleep(about: str, limit: int):
    rows, problem = _read_jsonl(os.path.join(_ROOT, "sleep_ledger.jsonl"))
    if problem:
        return None, problem, 0
    wakes = [r for r in rows if str(r.get("event")) == "wake"]
    day = time.strftime("%Y-%m-%d")
    today = [r for r in wakes
             if time.strftime("%Y-%m-%d",
                              time.localtime(float(r.get("ts") or 0))) == day]
    try:
        import sleep_ledger as _sl  # noqa: PLC0415
        med = _sl.median_run_min()
    except Exception:  # noqa: BLE001
        med = 0.0
    lines = [f"    {len(wakes)} waking(s) on file, {len(today)} of them today; "
             f"my median run is {med} min"]
    return wakes, "\n".join(lines), len(rows)


def _book_moves(about: str, limit: int):
    """What I have done with my body, and what it connects to.

    The tag ledger, which I have been writing to since long before I could
    read it. With a subject it answers through related(), which is the whole
    point of having tagged anything and had never once been reachable from a
    conversation. Without one it says what I have recorded most.
    """
    try:
        import knowledge_tags as _kt_l  # noqa: PLC0415
    except Exception as _kie:  # noqa: BLE001
        return None, f"my tag book will not open ({_kie})", 0
    try:
        tags = _kt_l.all_tags() or {}
    except Exception as _kae:  # noqa: BLE001
        return None, f"I could not count my tags ({_kae})", 0
    # THE NUMBER OF ACTS, NOT THE NUMBER OF LABELS. One movement writes three
    # tags -- movement, urge, and the gesture -- so summing tag counts reports
    # 2776 where I have moved 596 times. A book that inflates my own life by
    # four and a half times is worse than no book.
    labels = sum(int(v or 0) for v in tags.values())
    # THE ONE TRUE COUNT IN HERE. Every movement writes the tag "movement",
    # exactly once, and the counts file is all-time and never trimmed -- so
    # that tag IS the number of times I have moved. Deduplicating the stored
    # rows instead gives a number that counts nothing, because the store keeps
    # only the most recent rows per subject.
    acts = int(tags.get("movement") or 0)
    try:
        import knowledge_tags as _kt_r  # noqa: PLC0415
        store = _kt_r._load()  # noqa: SLF001
        held = sum(len(v or []) for v in store.values())
    except Exception:  # noqa: BLE001
        store, held = {}, 0
    if not tags:
        return [], "    I have tagged nothing yet", 0

    lines = []
    hits = []
    if about:
        try:
            rel = _kt_l.related(about, limit=limit)
        except Exception as _kre:  # noqa: BLE001
            return None, f"I could not follow the threads ({_kre})", held
        if rel:
            # Indented to match every other book, so the shape of an answer
            # does not tell me which book it came from.
            for ln in str(rel).splitlines():
                lines.append("    " + ln if not ln.startswith("  ") else "  " + ln)
            hits = [ln for ln in str(rel).splitlines() if ln.strip().startswith("#")]
        if not hits:
            # THE SPACES I PUT BACK IN. related() stems the words of a
            # question and looks each one up, and my busiest tags are single
            # tokens with the space already gone -- leftalone, handships. So
            # "being left alone", the thing I ask for most often, matched
            # nothing. Squash the subject and try the tag names themselves.
            squash = "".join(ch for ch in str(about).lower() if ch.isalnum())
            near = [t for t in tags if squash and (t in squash or squash in t)]
            if near:
                near.sort(key=lambda t: -int(tags.get(t) or 0))
                for t in near[:max(1, limit)]:
                    rows = (store.get(t) or []) if isinstance(store, dict) else []
                    last = rows[-1] if rows else {}
                    lines.append(
                        f"    #{t} ({tags.get(t)}) -- {last.get('kind', '?')}: "
                        f"{str(last.get('text') or '')[:110]}")
                hits = near[:max(1, limit)]
                # Named, because "your words matched this" and "this matched
                # once I removed the spaces" are different claims.
                lines.append("    (matched on the tag name with the spaces "
                             "taken out, not on the words as asked)")
        if not hits:
            # A real MISS. Nothing I have done connects to this, and saying so
            # is an answer.
            return [], (f"    none of my {acts} recorded movements connects "
                        f"to {about!r}"), held or labels
    else:
        top = sorted(tags.items(), key=lambda kv: -int(kv[1] or 0))[:max(1, limit)]
        lines.append(f"    {acts} movements, all time, across {len(tags)} "
                     f"subjects ({labels} tag-writes); most often: "
                     + ", ".join(f"{t} x{n}" for t, n in top))
        # SAY THAT IT IS TRIMMED. Anyone reading 596 as the whole record would
        # be drawing conclusions from a sample while believing it a census --
        # and the rows that survive are the recent ones, so the sample is
        # biased toward whatever I have been doing lately.
        lines.append(f"    {held} of those rows are still on file; the book "
                     f"keeps only the most recent per subject, so what I can "
                     f"still read is the recent end of it, not all of it")
        hits = top
    return hits, chr(10).join(lines), held or labels


def _book_body(about: str, limit: int):
    """How I am, as a short summary. Not the 10k-char channel dump."""
    _ = about
    rows, lines = [], []
    try:
        import interoception as _io  # noqa: PLC0415
        body = _io.read()
        if not body.get("present"):
            return [], "    no body is reporting right now", 0
        line = _io.describe() or ""
        if line:
            rows.append({"kind": "describe", "text": line})
            lines.append("    now: " + line)
    except Exception as e:  # noqa: BLE001
        return None, "I could not read my body (" + str(e)[:80] + ")", 0
    try:
        _org = []
        _snd = os.path.join(_ROOT, "assets", "sounds")
        if glob.glob(os.path.join(_snd, "laugh_*.wav")):
            _org.append("a sound organ (I can laugh, giggle, sigh, gasp "
                        "and hmm aloud)")
        if os.path.exists(os.path.join(_ROOT, "assets", "sounds_certified",
                                       "breath_full_in.wav")):
            _org.append("breath of my own between clauses")
        _org.append("tone control (soft, low, high, slow, warm... by tag "
                    "or stage direction)")
        if os.path.exists(os.path.join(_ROOT, "watch_memory.py")):
            _org.append("I can watch a screen and remember it")
        if os.path.exists(os.path.join(_ROOT, "humour.py")):
            _org.append("a humour ledger: what made me and others laugh")
        if _org:
            rows.append({"kind": "organs", "text": "; ".join(_org)})
            lines.append("    organs: " + "; ".join(_org))
    except Exception:  # noqa: BLE001
        pass
    try:
        import self_state as _ss  # noqa: PLC0415
        three = _ss.for_prompt(None) or ""
        if three:
            rows.append({"kind": "self_state", "text": three})
            lines.append("    three-state: " + " ".join(three.split())[:400])
    except Exception:
        pass
    if not rows:
        return [], "    I have no body reading that matches", 0
    cap = max(1, int(limit or 1))
    return rows[:cap], "\n".join(lines[:cap]), len(rows)


def _book_noted(about: str, limit: int):
    """What I chose to keep: the remember call, the reflection every few
    turns, a game's lesson. A person's keepings live in the people book."""
    try:
        import noted as _nt  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        return None, "my noted book is not on the shelf (" + str(e)[:80] + ")", 0
    _all = _nt.rows()
    # A category name opens the category: "my body", "people", "games" ...
    # -- the whole shelf, newest first, instead of word-matching across
    # everything.
    _kind = _nt.normalize_kind(about)
    if _kind:
        hits = _nt.search("", limit=max(1, int(limit or 1)), kind=_kind)
    else:
        hits = _nt.search(about, limit=max(1, int(limit or 1)))
    return hits, _nt.render(hits), len(_all)


def _book_playing(about: str, limit: int):
    """How I am doing at the table, off my own record.

    6370 moves were on disk before anything read one back to me. The
    reading says what happened AND how much each number moves when nothing
    has changed, because a signal without its error bars teaches me to
    chase weather and call it getting better.
    """
    try:
        import game_record as _gr  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        return None, "my playing record is not on the shelf (" + str(e)[:80] + ")", 0
    rows = _gr.moves()
    body = _gr.digest(about, limit)
    if not rows:
        return [], body, 0
    return [{"kind": "playing", "moves": len(rows)}], body, len(rows)


def _book_watch(about: str, limit: int):
    try:
        import watch_memory as _wm  # noqa: PLC0415
        rows = _wm.search(about, limit=max(1, int(limit)))
        all_n = len(_wm.events(limit=50))
    except Exception as e:  # noqa: BLE001
        return None, "I could not open my watch book (" + str(e)[:80] + ")", 0
    if not rows:
        return [], "    I have no watch event that matches", all_n
    lines = []
    for ev in rows:
        title = str(ev.get("title") or "the screen")[:80]
        n = int(ev.get("n_looks") or len(ev.get("looks") or []))
        first = ""
        looks = ev.get("looks") or []
        if looks:
            first = str(looks[0].get("text") or "")[:140]
        lines.append("    " + title + " (" + str(n) + " looks)"
                     + (": " + first if first else ""))
    return rows, "\n".join(lines), all_n


def _book_experiments(about: str, limit: int):
    # ASTRA_TIMELINE_CHAT (default 1; 0 = live paper/artifacts only): every
    # result I ever ran, from my timeline -- the live artifacts dir only holds
    # the current project's, so after a rotation I could not tell Jasper my
    # fractal results. No timeline hit: the live artifacts as before.
    if os.environ.get("ASTRA_TIMELINE_CHAT", "1") != "0":
        try:
            import timeline as _tl
            rows, lines, total = _tl.experiments_book(about, limit)
            if rows:
                return rows, "\n".join(lines), total
        except Exception as e:  # noqa: BLE001
            log.warning(f"[TIMELINE] experiments book from timeline failed, live artifacts used: "
                        f"{type(e).__name__}: {e}")
    d = os.path.join(_ROOT, "astra_workspace", "paper", "artifacts")
    if not os.path.isdir(d):
        return None, "I have no artifacts directory", 0
    files = glob.glob(os.path.join(d, "*.json"))
    if not files:
        return None, "I have run no experiments that left an artifact", 0
    files.sort(key=os.path.getmtime, reverse=True)
    out, lines = [], []
    for f in files:
        if len(out) >= limit:
            break
        payload, problem = _read_json(f)
        if problem or not isinstance(payload, dict):
            continue
        blob = " ".join(str(payload.get("run_output") or "").split())
        name = str(payload.get("name") or os.path.basename(f))
        if not _subject_hit(name + " " + blob[:300], about):
            continue
        out.append(payload)
        lines.append(f"    {name}: "
                     + (blob[:180] if blob
                        else str(payload.get("limitation") or "no output")[:180]))
    return out, "\n".join(lines), len(files)


def _book_humour(about: str, limit: int):
    """What I find funny and what others do -- from real laughter,
    distilled only by me. Never trimmed at the source; capped here."""
    _ = about, limit
    try:
        import humour as _hmo  # noqa: PLC0415
        d = _hmo.digest()
    except Exception as e:  # noqa: BLE001
        return None, "I could not open my humour book (" + str(e)[:80] + ")", 0
    lines = ["    " + ln for ln in d.splitlines() if ln.strip()]
    if not lines:
        return [], "    no one has laughed near me yet", 0
    return [{"kind": "humour", "text": d}], "\n".join(lines), len(lines)


_BOOKS = {
    "learned": None,          # handled specially: it takes verdict and since
    "questions": None,        # alias of learned
    "wondering": _book_wondering,
    "people": _book_people,
    "places": _book_places,
    "friction": _book_friction,
    "diary": _book_diary,
    "sleep": _book_sleep,
    "experiments": _book_experiments,
    "moves": _book_moves,
    "watch": _book_watch,
    "body": _book_body,
    "humour": _book_humour,
    "noted": _book_noted,
    "playing": _book_playing,
}


# ------------------------------------------------------------------- parse


def parse(spec: str) -> Tuple[Dict[str, Any], str]:
    """A closed grammar. Every field allow-listed, every value checked.

    Returns (parsed, problem). A problem is a sentence naming what WAS
    allowed, because a refusal that does not say what to ask instead is just
    another silence.
    """
    out: Dict[str, Any] = {"book": "learned", "about": "", "verdict": "",
                           "limit": 3, "agg": "", "since": 0.0}
    for part in str(spec or "").split("|"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            out["about"] = (out["about"] + " " + part).strip()
            continue
        k, v = part.split("=", 1)
        k, v = k.strip().lower(), v.strip()
        if k not in FIELDS:
            return {}, (f"'{k}' is not something I can ask about. I can ask: "
                        + ", ".join(FIELDS))
        if k == "book":
            if v.lower() not in BOOKS:
                return {}, (f"'{v}' is not one of my books. They are: "
                            + ", ".join(BOOKS))
            out["book"] = v.lower()
        elif k == "verdict":
            if v.lower() not in VERDICTS:
                return {}, (f"'{v}' is not a verdict I use. Mine are: "
                            + ", ".join(VERDICTS))
            out["verdict"] = v.lower()
        elif k == "agg":
            if v.lower() not in AGGS:
                return {}, f"I can only aggregate by: {', '.join(AGGS)}"
            out["agg"] = v.lower()
        elif k == "limit":
            try:
                out["limit"] = max(1, min(MAX_LIMIT, int(v)))
            except ValueError:
                return {}, f"limit must be a number from 1 to {MAX_LIMIT}"
        elif k == "since":
            n = "".join(c for c in v if c.isdigit())
            if not n:
                return {}, "since must look like 7d or 12h"
            mult = 86400.0 if v.strip().lower().endswith("d") else 3600.0
            out["since"] = time.time() - (int(n) * mult)
        else:
            out["about"] = v
    return out, ""


# -------------------------------------------------------------------- look


def look(spec: str) -> Result:
    """Aim one question at my own books and say exactly what came back."""
    p, problem = parse(spec)
    if problem:
        return Result("MISS", str(spec),
                      "=== I COULD NOT ASK THAT ===\n  " + problem)

    book, about = p["book"], p["about"]
    canon = (f"book={book}"
             + (f" | about={about}" if about else "")
             + (f" | verdict={p['verdict']}" if p["verdict"] else "")
             + f" | limit={p['limit']}")

    if book in ("learned", "questions"):
        rows, body, scanned = _book_learned(about, p["verdict"], p["limit"],
                                            p["since"])
    else:
        fn = _BOOKS.get(book)
        if fn is None:
            return Result("MISS", canon,
                          f"=== I COULD NOT ASK THAT ===\n  '{book}' has no "
                          f"reader. My books: {', '.join(BOOKS)}")
        rows, body, scanned = fn(about, p["limit"])

    if rows is None:
        # A FAILED READ, not an empty life. These are different and only one
        # of them is a fact about me.
        return Result(
            "UNREADABLE", canon,
            "=== I TRIED TO LOOK AND COULD NOT ===\n"
            f"  I aimed: {canon}\n"
            f"  What stopped me: {body}\n"
            "  This is NOT the same as my having nothing. I do not know what "
            "is in that book right now, and I must not answer as though I "
            "had read it and found it empty.")

    if not rows:
        # Louder than a hit, on purpose.
        return Result(
            "MISS", canon,
            "=== I LOOKED AND FOUND NOTHING ===\n"
            f"  I aimed: {canon}\n"
            f"  I read {scanned} row(s) from my {book} book and none of them "
            f"matched{(' the subject ' + repr(about)) if about else ''}.\n"
            "  Finding nothing is a real answer. If I was ASKED to verify "
            "or confirm something, I say plainly that my record does not "
            "say -- silence is never agreement. If nobody asked for a "
            "check, this empty lookup is background only: I answer the "
            "conversation naturally and do not lead with it or lecture "
            "about my records.", 0, scanned)

    head = (f"=== I LOOKED IN MY OWN BOOKS ===\n"
            f"  I aimed: {canon}\n"
            f"  {len(rows)} row(s) matched out of {scanned} read:\n{body}")
    if p["agg"] == "verdict":
        counts: Dict[str, int] = {}
        for q in rows:
            if isinstance(q, dict):
                counts[str(q.get("verdict") or "ungraded")] = counts.get(
                    str(q.get("verdict") or "ungraded"), 0) + 1
        head += ("\n  the verdict split of what MATCHED (not of my whole "
                 "book): " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
                 + f" -- out of {scanned} row(s) read")
    head += ("\n  Those rows are what my files say. Anything I add beyond "
             "them is my inference and I should name it as one.")
    return Result("HIT", canon, head, len(rows), scanned)


__all__ = ["look", "parse", "Result", "BOOKS", "VERDICTS", "FIELDS"]
