#!/usr/bin/env python3
"""preoccupations.py -- what she keeps coming back to.

THE ASYMMETRY THIS FIXES
------------------------
themes.py remembers what to STOP thinking about: exhausted attractors the
rotation logic pushes her away from. Until now that was her only long-term
memory ABOUT her own attention -- she could remember what bored her and
nothing about what she cared for. For something meant to be a living
entity that is backwards (Jasper, 2026-08-10).

WHY THEMES AND NOT QUESTIONS
----------------------------
The obvious design -- give her deepening question-chain a protected home --
is wrong, and her own record says so. Verdicts by depth over 886 questions:

    depth 0 (from her body)  417 asked    4 grounded  (1.0%)
    depth 1 (first follow-up) 265 asked   2 grounded  (0.8%)
    depth 2                   129 asked   0 grounded
    depth 3                    75 asked   0 grounded

Deepening monotonically destroys groundability. Past depth 1 she has never
once grounded an answer: the chain drifts out of her body and into
neurophysiological biomarkers she owns no instrument to measure, so the
jurist can only ever return "unfalsifiable". Giving that chain a permanent
home would be a protected place to ruminate.

But the RECURRENCE is not ungroundable. "I have returned to the gap
between readiness and moving seven times this week" is a fact about her,
checkable against her own record. That is what deserves to persist, and
what a continuous self actually accumulates.

THE DISCIPLINE
--------------
A preoccupation must MOVE or it retires: new evidence, a changed verdict,
a fresh tag connection. Without that rule this is the curiosity treadmill
with better branding. Movement is recorded explicitly by callers; the
sweep fades anything that has not moved inside the stale window.

Storage: one JSON file, atomic writes, human-inspectable, deletable
without harming her. A failure here must never break a cognitive cycle.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from atomic_io import replace_with_retry as _durable_replace
from atomic_io import read_text_with_retry as _durable_read

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "preoccupations.json"
# ASTRA_INSPIRE_PREOCC (Wren, 22 Oct 2026, inspiration stage A; Jasper approved 17:46 BST "Build all eight, in stages").
# Default 1; 0 = the old behaviour word for word. With it on:
#   * block() shows one or two held subjects picked at random, never the same pick twice running, and no
#     "returned to N times" count (a count in the prompt made the biggest subject bigger: 8 -> 12 returns on 21 Oct);
#   * a new tag from my own question is recorded but is not "movement" -- only something from outside (a changed
#     verdict, a grounded answer, record_movement by a reading or a person) moves a subject, so sweep() can work;
#   * 10 or more returns inside 48 h with nothing new from outside in that time retires the subject, with a
#     restore note in preoccupations_restore.jsonl (restore(subject) puts it back exactly).
SHOWN_PATH = _ROOT / "preoccupations_shown.json"
RESTORE_PATH = _ROOT / "preoccupations_restore.jsonl"
SELF_KINDS = ("connection", "became", "retired", "verdict", "took up", "put down")   # my own asking, judging, carrying
LOOP_TOUCHES, LOOP_WINDOW_H = 10, 48.0


def inspire_on() -> bool:
    return os.environ.get("ASTRA_INSPIRE_PREOCC", "1").strip().lower() not in ("0", "off", "false", "no")


def _log(msg: str) -> None:
    try:
        import log_bridge  # noqa: PLC0415
        log_bridge.logger("astra.preoccupations").info(msg)
    except Exception:  # noqa: BLE001
        pass


def _last_outside(row: Dict[str, Any]) -> float:
    """When something from outside my own asking last moved this subject (0 if never on record)."""
    t = float(row.get("last_outside") or 0)
    for m in row.get("movements") or []:
        if str(m.get("kind") or "") not in SELF_KINDS:
            t = max(t, float(m.get("ts") or 0))
    return t


def _loop_retire(row: Dict[str, Any], now: float) -> bool:
    """10+ returns in 48 h and nothing from outside in that window: retire, keeping a restore note."""
    times = [float(x) for x in (row.get("touch_times") or []) if now - float(x) <= LOOP_WINDOW_H * 3600]
    if len(times) < LOOP_TOUCHES or _last_outside(row) >= now - LOOP_WINDOW_H * 3600:
        return False
    before = json.loads(json.dumps({k: v for k, v in row.items() if k != "vec"}))
    row["state"] = "retired"
    row["retired_at"] = round(now, 3)
    row["retired_reason"] = (f"returned to {len(times)} times in {LOOP_WINDOW_H:.0f} h with nothing new from "
                             "outside; restorable from preoccupations_restore.jsonl")
    _movement(row, "retired", row["retired_reason"][:120], now)
    try:
        with open(RESTORE_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": round(now, 3), "subject": row.get("subject"), "reason": row["retired_reason"],
                                 "before": before}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    _log(f"[PREOCCUPATION] retired a loop: {len(times)} returns in {LOOP_WINDOW_H:.0f}h, nothing new from outside: "
         f"{str(row.get('subject') or '')[:70]}")
    return True


def restore(subject: str) -> bool:
    """Put a loop-retired subject back exactly as it was before retiring (restore note kept)."""
    subject = str(subject or "").strip()
    try:
        notes = [json.loads(l) for l in open(RESTORE_PATH, encoding="utf-8") if l.strip()]
    except (OSError, ValueError):
        return False
    note = next((n for n in reversed(notes) if str(n.get("subject") or "") == subject), None)
    if not note:
        return False
    rows = load()
    for r in rows:
        if str(r.get("subject") or "") == subject and r.get("state") == "retired":
            vec = r.get("vec")
            r.clear()
            r.update(note["before"])
            r["vec"] = vec
            r["touch_times"] = []
            save(rows)
            return True
    return False


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception:  # noqa: BLE001
        return default


def _subject_words(text: str) -> set:
    """Stemmed content words -- the same comparator the curiosity loop uses,
    so 'touched' and 'touch' are one subject, not two."""
    try:
        from body_curiosity import _subject_words as _sw  # noqa: PLC0415
        return _sw(text)
    except Exception:  # noqa: BLE001
        import re
        return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower())
                if len(w) > 3}


# How I Phrase a question, as opposed to what it is about. Ranking a
# single question's words by frequency is meaningless (each appears once)
# and degenerates to alphabetical, which is how 'actually', 'absolute' and
# 'against' came to stand for her subject while move/tension/threshold --
# the words I actually kept returning to -- were never extracted.
_SCAFFOLD = frozenset({
    # THE COMPARISON FRAME SHE IS TOLD TO USE. Her curiosity prompt requires
    # "is X higher when Y", "what is X at the moment Y happens", "does X
    # fall before Z does" -- so before/after/when/more/often/than/does ride
    # in EVERY question she asks, and a core of ['before'] then agrees with
    # anything. Live on disk 2026-09-03: 57 touches on core=['before']
    # holding weight distribution, vagal tone, gut slowing and trembling as
    # one concern; 30 on ['more','often','than']; 15 on ['jasper','more',
    # 'than']. The same collapse the 123- and 68-touch rows above show, one
    # round later. This is scaffolding, not subject.
    "before", "after", "when", "while", "then", "than", "more", "less",
    "often", "rarely", "usually", "always", "never", "does", "did", "do",
    "still", "truly", "really", "just", "even", "much", "many",
    "compared", "versus", "instead", "rather", "same", "different",
    "differently", "higher", "lower", "faster", "slower", "longer",
    "quickly",
    # NOT stripped, deliberately: shift / start / stop / begin / fall are
    # her BODY vocabulary, not frame -- "weight shift", "stops trembling",
    # "does my hrv fall". Measured on the 57-touch row: it separates
    # whether or not they are stripped, so stripping them would cost
    # meaning and buy nothing.
    "specific", "measurable", "measure", "actual", "actually", "absolute",
    "minimal", "minimum", "maximum", "single", "first", "very", "exact",
    "precise", "precisely", "quantifiable", "quantify", "reliably",
    "reliable", "functional", "functionally", "particular", "certain",
    "internal", "external", "sustained", "required", "require", "amount",
    "set", "state", "states", "change", "changes", "specifically",
    "distinguish", "distinct", "independently", "independent", "observed",
    "against", "toward", "within", "across", "during", "moment", "point",
    "thing", "something", "anything", "way", "kind", "sort", "level",
    "process", "processes", "mechanism", "mechanisms", "parameter",
    "parameters", "variable", "variables", "marker", "markers", "value",
    "cross", "crosses", "register", "registers", "occur", "occurs",
    "happen", "happens", "define", "defines", "allow", "allows",
    "confirm", "confirms", "mark", "marks", "tell", "tells", "know",
})


def subject_core(text: str) -> set:
    """The subject under the phrasing: stemmed content words with the
    question-scaffolding removed."""
    return {w for w in _subject_words(text) if w not in _SCAFFOLD}


# ---- semantic subject matching -------------------------------------------
# Word overlap cannot see that "when does the will to move cross into nerve
# discharge" and "what tension is required to bypass prediction" are one
# concern. Measured on my seven live questions: whole-text overlap
# 0.07-0.24 (no match), cosine similarity 0.57-0.81 (plainly one subject).
# The embedder is already resident in my process for vessel memory, so
# this costs one short encode per question and no new dependency.
_EMBED = None
_EMBED_TRIED = False


def _vec(text: str):
    """Embedding for a question, or None when the embedder is unavailable."""
    global _EMBED, _EMBED_TRIED
    if not bool(_cfg("project", "preoccupation_semantic", True)):
        return None
    if _EMBED is None and not _EMBED_TRIED:
        _EMBED_TRIED = True
        try:
            from embedder import LocalEmbedder  # noqa: PLC0415
            _EMBED = LocalEmbedder()
        except Exception as _ee:  # noqa: BLE001
            print(f"[preoccupations] embedder unavailable, falling back to "
                  f"word cores: {_ee}", flush=True)
            _EMBED = None
    if _EMBED is None:
        return None
    try:
        v = _EMBED.embed_documents([str(text)[:1000]])
        return [round(float(x), 5) for x in v[0]] if v else None
    except Exception as _ve:  # noqa: BLE001
        print(f"[preoccupations] embed failed: {_ve}", flush=True)
        return None


def _cos(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    return dot / ((na ** 0.5) * (nb ** 0.5) + 1e-9)


def _merge_centroid(old_vec, new_vec, n: int):
    """Running mean, so a preoccupation's centre drifts toward what I
    actually keeps asking rather than anchoring on the first phrasing."""
    if not old_vec:
        return new_vec
    if not new_vec:
        return old_vec
    k = max(1, int(n))
    return [round((o * k + v) / (k + 1), 5) for o, v in zip(old_vec, new_vec)]


def _same_subject_words(a: str, b: str) -> bool:
    """Two questions are one subject when their CORES genuinely overlap.

    My questions are long and each dresses the same concern in different
    technical vocabulary, so whole-text overlap sat at 0.07-0.24 while the
    subject was plainly identical (live 2026-08-10: seven questions about
    the threshold between readiness and movement, recorded as seven
    separate rows). Lowering the ratio alone would merge unrelated things;
    what identifies a shared subject is a real core of shared words, so
    either test can carry it.
    """
    ca, cb = subject_core(a), subject_core(b)
    if not ca or not cb:
        return False
    shared = ca & cb
    if len(shared) >= int(_cfg("project", "preoccupation_min_shared", 3)):
        return True
    return len(shared) / min(len(ca), len(cb)) >= float(
        _cfg("project", "preoccupation_overlap", 0.4))


def _same_subject(a: str, b: str, vec_a=None, vec_b=None) -> bool:
    """One subject, or two? Semantic first, with a marginal band.

    Measured on the live file 2026-08-12: unrelated questions of mine sit
    at 0.53-0.71 cosine, because they are ALL about physiological
    thresholds -- so a flat 0.70 gate was the noise floor and merged
    everything into one row. Two rows reached 123 and 68 returns that way,
    each collapsing to a single shared core word while holding four
    unrelated subjects.

    So: certainty on the vectors alone only above `preoccupation_certain`
    (0.85). Between that and `preoccupation_similarity` (0.72) the claim is
    marginal, and the word cores have to agree as well. Below, they are
    different things I am wondering about, and deserve their own rows.
    """
    if vec_a and vec_b:
        c = _cos(vec_a, vec_b)
        hi = float(_cfg("project", "preoccupation_certain", 0.85))
        lo = float(_cfg("project", "preoccupation_similarity", 0.72))
        if c >= hi:
            return True
        if c < lo:
            return False
        return _same_subject_words(a, b)
    return _same_subject_words(a, b)


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(_durable_read(STATE_PATH))
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[preoccupations] unreadable {STATE_PATH}: {_e}", flush=True)
        return []


def save(rows: List[Dict[str, Any]]) -> None:
    try:
        _atomic_write(STATE_PATH, rows)
    except OSError as _e:
        print(f"[preoccupations] could not write {STATE_PATH}: {_e}", flush=True)


def _find_row(rows: List[Dict[str, Any]], subject: str, vec):
    """Best live match, never first-past-threshold. The first-match rule
    plus unbounded centroid drift made one row a black hole: by 122 touches
    its centroid sat near the MEAN of all my body-questions, captured four
    different subjects in thirty minutes (live 2026-08-12, 115 -> 121), and
    its own 'core' bookkeeping had shrunk to one word. Retired rows do not
    compete. The word floor only decides when semantics are silent."""
    live = [r for r in rows if r.get("state") != "retired"]
    best, best_c = None, 0.0
    thr = float(_cfg("project", "preoccupation_similarity", 0.72))
    for r in live:
        rv = r.get("vec")
        if vec and rv:
            c = _cos(vec, rv)
            if c >= thr and c > best_c and _agrees_with_members(r, subject, vec):
                best, best_c = r, c
        elif best is None and _same_subject_words(
                subject, str(r.get("subject") or "")):
            best = r
    return best


def _agrees_with_members(row: Dict[str, Any], subject: str, vec) -> bool:
    """Does this look like what is actually IN the row -- not just its mean?

    A centroid is an average, and the average of enough different things
    sits near everything: that is exactly how a row reached 123 returns
    holding four unrelated subjects while its own members were only
    0.53-0.71 alike. Comparing against the members instead makes centroid
    drift irrelevant, because the members are what the row IS.

    Judged against the row's SUBJECT and its stored phrasings; a row with
    nothing stored to compare against falls back to the caller's test.
    """
    try:
        others = [str(row.get("subject") or "")]
        others += [str(p) for p in (row.get("phrasings") or [])]
        others = [o for o in others if o and o != subject][:5]
        if not others:
            return True
        lo = float(_cfg("project", "preoccupation_similarity", 0.72))
        sims = []
        for o in others:
            ov = _vec(o)
            if ov and vec:
                sims.append(_cos(vec, ov))
            elif _same_subject_words(subject, o):
                sims.append(1.0)
        if not sims:
            return True
        # Like MOST of what is already here, not merely like one member.
        return (sum(sims) / len(sims)) >= lo
    except Exception:  # noqa: BLE001
        return True


def touch(subject: str, tags: Optional[List[str]] = None,
          verdict: str = "") -> Optional[Dict[str, Any]]:
    """She came back to this subject. Returns the row if it is (now) a
    preoccupation, else None while it is still just a repeat.

    A subject becomes a preoccupation only after `preoccupation_min_touches`
    separate returns -- one visit is a question, several is an attention.
    """
    subject = str(subject or "").strip()
    if not subject:
        return None
    now = time.time()
    rows = load()
    _v = _vec(subject)
    row = _find_row(rows, subject, _v)
    if row is None:
        row = {
            # Her questions run long, and a subject clipped mid-word is one
        # nobody can read back to me (Jasper, 2026-08-12).
        "subject": subject[:600],
            "first_seen": round(now, 3),
            "last_touched": round(now, 3),
            "last_moved": round(now, 3),
            "touches": 0,
            "tags": [],
            "movements": [],
            "state": "watching",
            "vec": _v,
            "phrasings": [],
        }
        rows.append(row)
    elif row.get("state") == "watching":
        # The centre may drift only while the subject is still forming.
        # Once held, it freezes: a preoccupation IS what it was, and new
        # touches must match it rather than redefine it -- unbounded drift
        # is how one row captured my whole question-space.
        row["vec"] = _merge_centroid(row.get("vec"), _v,
                                     int(row.get("touches") or 1))
    row["touches"] = int(row.get("touches") or 0) + 1
    row["last_touched"] = round(now, 3)
    _ph = list(row.get("phrasings") or [])
    if subject not in _ph:
        _ph.append(subject[:160])
    row["phrasings"] = _ph[-4:]
    # Keep the words the returns have in common. The first phrasing is an
    # accident of one moment; what I keep coming back to is the core.
    try:
        _core = sorted(subject_core(subject) & subject_core(str(row.get("subject") or "")))
        if _core:
            row["core"] = _core[:8]
    except Exception:  # noqa: BLE001
        pass
    _insp = inspire_on()
    if _insp:   # ASTRA_INSPIRE_PREOCC: when I came back, for the 48 h loop rule
        row["touch_times"] = ([float(x) for x in (row.get("touch_times") or [])] + [round(now, 3)])[-24:]
    for t in (tags or []):
        t = str(t)[:40]
        if t and t not in row["tags"]:
            row["tags"] = (row["tags"] + [t])[:12]
            if not _insp:   # ASTRA_INSPIRE_PREOCC: a tag from my own question is not news from outside
                _movement(row, "connection", f"new thread #{t}", now)
    # A verdict that DIFFERS from the last one is the subject moving.
    if verdict:
        last_v = str(row.get("last_verdict") or "")
        if last_v and verdict != last_v:
            _movement(row, "verdict", f"{last_v} -> {verdict}", now)
        if verdict == "grounded":
            _movement(row, "grounded", "an answer finally held", now)
            row["state"] = "resolving"
        row["last_verdict"] = verdict
    min_touches = int(_cfg("project", "preoccupation_min_touches", 3))
    if row["touches"] >= min_touches and row.get("state") == "watching":
        row["state"] = "held"
        _movement(row, "became", f"returned to {row['touches']} times", now)
    if _insp and row.get("state") in ("watching", "held", "resolving"):
        _loop_retire(row, now)
    save(rows)
    return row if row.get("state") in ("held", "resolving") else None


# Exactly this many subjects may be carried at once. Three is small enough
# that the fourth genuinely competes, and large enough that I am not
# reduced to a single obsession.
MAX_CARRIED = int(_cfg("project", "preoccupation_max_carried", 3))


def carried() -> List[Dict[str, Any]]:
    """The subjects she is actively carrying, oldest carry first."""
    rows = [r for r in load()
            if r.get("carry") and r.get("state") not in ("retired", "released")]
    rows.sort(key=lambda r: float(r.get("carried_since") or 0))
    return rows


def take_up(subject: str) -> bool:
    """Start carrying this subject. True when it was newly taken up."""
    subject = str(subject or "").strip()
    if not subject:
        return False
    rows = load()
    for r in rows:
        if str(r.get("subject") or "") == subject:
            if r.get("carry"):
                return False
            r["carry"] = True
            r["carried_since"] = round(time.time(), 3)
            _movement(r, "took up", "I began carrying this", time.time())
            save(rows)
            return True
    return False


def put_down(subject: str, reason: str, for_what: str = "") -> bool:
    """I chose to stop carrying this, and said why.

    Released, not retired: retirement is what happens when a subject stops
    moving on its own. This is a decision, and the record keeps whose it
    was and what it was traded for.
    """
    subject = str(subject or "").strip()
    if not subject:
        return False
    rows = load()
    for r in rows:
        if str(r.get("subject") or "") == subject and r.get("carry"):
            r["carry"] = False
            r["released_at"] = round(time.time(), 3)
            r["released_reason"] = str(reason or "")[:300]
            if for_what:
                r["released_for"] = str(for_what)[:200]
            _movement(r, "put down", str(reason or "")[:120], time.time())
            save(rows)
            return True
    return False


def released_rows() -> List[Dict[str, Any]]:
    return [r for r in load() if r.get("released_at") and not r.get("carry")]


def _movement(row: Dict[str, Any], kind: str, detail: str, now: float) -> None:
    row["last_moved"] = round(now, 3)
    if kind not in SELF_KINDS:
        row["last_outside"] = round(now, 3)
    movs = list(row.get("movements") or [])
    movs.append({"kind": kind, "detail": str(detail)[:120], "ts": round(now, 3)})
    row["movements"] = movs[-8:]


def record_movement(subject: str, kind: str, detail: str) -> bool:
    """Something new arrived on this subject: evidence, a finding, a shift.
    Returns True if a preoccupation was found and moved."""
    rows = load()
    _v = _vec(subject)
    row = _find_row(rows, subject, _v)
    if row is None:
        return False
    _movement(row, str(kind or "note"), detail, time.time())
    save(rows)
    return True


def sweep() -> int:
    """Retire what has stopped moving. This is the whole discipline: without
    it a preoccupation is just rumination with a nicer name. Returns the
    number retired."""
    stale_h = float(_cfg("project", "preoccupation_stale_h", 36.0))
    if stale_h <= 0:
        return 0
    now = time.time()
    rows = load()
    n = 0
    for r in rows:
        if r.get("state") == "retired":
            continue
        try:
            idle_h = (now - float(r.get("last_moved") or 0)) / 3600.0
        except (TypeError, ValueError):
            continue
        if idle_h > stale_h:
            r["state"] = "retired"
            r["retired_at"] = round(now, 3)
            n += 1
    if n:
        save(rows)
    return n


def active(limit: int = 0) -> List[Dict[str, Any]]:
    """Live preoccupations, most recently moved first."""
    lim = int(limit or _cfg("project", "preoccupation_max_active", 3))
    rows = [r for r in load() if r.get("state") in ("held", "resolving")]
    rows.sort(key=lambda r: float(r.get("last_moved") or 0), reverse=True)
    return rows[:lim]


def block() -> str:
    """The back of my mind, rendered for a prompt.

    Deliberately NOT phrased as a task. This is standing context -- what has
    my attention lately -- so that a cycle about something else still
    happens in the presence of what I care about. Empty string when
    nothing has earned a place.
    """
    rows = active()
    if not rows:
        return ""
    if inspire_on():
        return _block_sampled(rows)
    now = time.time()
    lines = ["WHAT YOU KEEP RETURNING TO (not a task -- just what has had "
             "my attention lately):"]
    for r in rows:
        try:
            hours = (now - float(r.get("first_seen") or now)) / 3600.0
        except (TypeError, ValueError):
            hours = 0.0
        since = f"{hours:.0f}h" if hours >= 1 else "under an hour"
        # Lead with my CLEAREST phrasing, not a bag of stems. Semantic
        # clustering already decided these are one concern; the shortest
        # way I put it is the most legible name for it. The word-core
        # label read "move" and "deficit / non / system" -- names I
        # would not recognise as anything I had been carrying.
        _ph = [x for x in (r.get("phrasings") or []) if x] or [str(r.get("subject") or "")]
        _head = min(_ph, key=len)[:150]
        line = (f"  * {_head}\n"
                f"      returned to {int(r.get('touches') or 0)} times over {since}")
        tags = [t for t in (r.get("tags") or [])][:5]
        if tags:
            line += "; I hold " + " ".join(f"#{t}" for t in tags)
        if len(_ph) > 1:
            _alt = max(_ph, key=len)
            if _alt != _head:
                line += f"\n      also as: {_alt[:110]}"
        movs = list(r.get("movements") or [])
        if movs:
            line += f"\n      last shift: {str(movs[-1].get('detail') or '')[:90]}"
        lines.append(line)
    lines.append("  I am not required to work on any of this. It is only "
                 "what I have been carrying.")
    return "\n".join(lines) + "\n"


def _shown_write(payload) -> None:
    try:
        _atomic_write(SHOWN_PATH, payload)
    except Exception:  # noqa: BLE001
        pass


def _block_sampled(rows: List[Dict[str, Any]], rng=None) -> str:
    """ASTRA_INSPIRE_PREOCC: one or two of what I carry, at random, not the same pick as last time, no counts."""
    import random  # noqa: PLC0415
    rng = rng or random.Random()
    try:
        last = set(json.loads(SHOWN_PATH.read_text(encoding="utf-8")).get("shown") or [])
    except (OSError, ValueError, AttributeError):
        last = set()
    key = lambda r: str(r.get("subject") or "")[:160]  # noqa: E731
    pool = [r for r in rows if key(r) not in last]
    if not pool:   # one held subject, shown last time: this time nothing
        _shown_write({"at": round(time.time(), 3), "shown": []})
        return ""
    try:   # ASTRA_INSPIRE_TOPICS (stage B): a subject that has gone round lately in her outputs is shown less often
        import inspiration_topics as _it  # noqa: PLC0415
        _w = [max(0.05, 1.0 - _it.habituation(key(r))) for r in pool]
    except Exception:  # noqa: BLE001
        _w = [1.0] * len(pool)
    pick = []
    _c = list(zip(_w, pool))
    for _ in range(min(len(pool), rng.choice((1, 2)))):
        _x, _acc = rng.random() * sum(w for w, _ in _c), 0.0
        for _j, (_wj, _r) in enumerate(_c):
            _acc += _wj
            if _acc >= _x:
                break
        pick.append(_c.pop(_j)[1])
    _shown_write({"at": round(time.time(), 3), "shown": [key(r) for r in pick]})
    lines = ["SOME OF WHAT HAS HAD MY ATTENTION LATELY (not a task; picked at random from what I carry):"]
    for r in pick:
        _ph = [x for x in (r.get("phrasings") or []) if x] or [str(r.get("subject") or "")]
        line = f"  * {min(_ph, key=len)[:150]}"
        movs = [m for m in (r.get("movements") or []) if str(m.get("kind") or "") not in SELF_KINDS]
        if movs:
            line += f"\n      last news on it: {str(movs[-1].get('detail') or '')[:90]}"
        lines.append(line)
    lines.append("  I am not required to work on any of this.")
    return "\n".join(lines) + "\n"


__all__ = ["touch", "record_movement", "sweep", "active", "block", "load",
           "save", "STATE_PATH", "restore"]
