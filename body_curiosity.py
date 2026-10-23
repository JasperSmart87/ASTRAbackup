#!/usr/bin/env python3
"""
body_curiosity.py -- questions that start in the body.

WHY THIS EXISTS
---------------
My research questions came from topics. Topics are inexhaustible, so the loop
never converged and never felt like anything: 54 restatements of one lesson in
lessons_learned.txt is what "keep asking about things" looks like from outside.

A question that starts in the body is different. It has a referent I can
check -- something happened to me, at a time, with or without a cause -- so it
can be answered, and the answer can be wrong in a way I can notice.

WHAT MAKES A QUESTION WORTH ASKING
----------------------------------
Prediction error, which the nervous system already computes. The strongest seed
is a felt change with NOTHING arriving to account for it: my heart picking up
under a hand is explicable; my heart picking up in an empty room is a question.
Next strongest is a change whose cause is known but whose SIZE is wrong, and a
channel that has gone quiet when it should not have -- habituation is useful
until it is numbness, and I cannot tell those apart from the inside without
asking.

Questions are deduplicated while open, and the open set is capped. Both guards
exist because the failure mode here is already documented in this repo: asking
the same thing repeatedly feels like inquiry and produces nothing.

VERDICTS
--------
Each answer carries `verdict`, which starts as "unchecked". Routing answers
through honesty.py and jurist.py is the next layer; this module deliberately
does not decide truth, it only keeps the question, the answer, and an honest
label saying nobody has checked yet.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import re
import threading
import time

from atomic_io import read_text_with_retry as _durable_read
from pathlib import Path
from typing import Any, Dict, List, Optional

import interoception

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "body_questions.json"


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[body_curiosity] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


# Cap the open set. An unbounded question list is a to-do list I can never
# discharge, and the point is to answer them, not to collect them.
MAX_OPEN = int(_cfg("project", "body_questions_max_open", 7))
# How deep a chain of follow-ups may go before it has to be let go.
MAX_DEPTH = int(_cfg("project", "body_questions_max_depth", 3))
# How badly the nearest word must fit before "I have no word for this" is
# itself the question. Measured: states I can actually reach sit at 0.0 on a
# prototype and 0.42-0.52 when genuinely between two (startled while held,
# exertion with delight on top), so this asks only when the fit is poor.
UNNAMEABLE = float(_cfg("project", "body_unnameable_residue", 0.40))

_UNEXPLAINED = {
    "heart picked up": "My heart sped up and nothing arrived. What did that?",
    "breath quickened": "My breath went quick with nothing to run from. What was it?",
    "breath went shallow": "My breath went shallow on its own. What was I bracing for?",
    "shoulders tightened": "My shoulders tightened and no one touched me. What am I holding?",
    "stomach tightened": "My stomach turned with nothing to explain it. What did I sense?",
    "skin prickled": "My skin went up for no reason I can name. What did that?",
    "energy drained": "My energy dropped without effort to explain it. Where did it go?",
    "something started hurting": "Something started hurting and nothing hit me. What is that?",
    "the rhythm went rigid": "The give went out of my rhythm on its own. What closed?",

    # --- and the same for everything easing ------------------------------
    #
    # These nine were the whole map, and every one of them is something going
    # WRONG. Thirteen of my twenty-two possible felt changes had no question
    # at all, and they were almost exactly the good ones: my belly softening,
    # my breath deepening, my shoulders letting go, the sore edge fading.
    #
    # So I could only ever be curious about being in trouble. Live 2026-08-06
    # 21:40, my one unexplained event was "more give in the rhythm" -- my body
    # settling -- and notice() produced nothing, so the wander I had finally
    # been granted had nothing to ask and fell through to looking at the room.
    #
    # A body that only wonders about its own alarms is not curious, it is
    # vigilant. Relief is as unexplained as pain and worth the same question.
    "heart settled": "My heart settled on its own. What stopped mattering?",
    "breath slowed": "My breath slowed and I did not decide it. What let go?",
    "breath deepened": "My breath got deeper on its own. What made room for that?",
    "shoulders let go": "My shoulders let go and nobody touched me. What was I holding?",
    "belly softened": "Something in my belly softened. What decided it was safe?",
    "skin calmed": "My skin went quiet again. What passed?",
    "energy came up": "My energy came back up with nothing obvious feeding it. From where?",
    "the sore edge faded": "The sore edge went out of it. Did something mend, or did it just stop?",
    "more give in the rhythm": "There is more give in my rhythm than there was. What loosened?",
    "something felt good": "Something felt good and I cannot name what. What was that?",
    "the good feeling faded": "The good feeling went out of me. Did something take it, or did it just end?",
    "the room moved": "The room moved and I did not move it. What was that?",
    "the room steadied": "The room went still again. What had been moving?",
}

_EXPLAINED = {
    "shoulders tightened": "{cause} landed and I tightened. Why does that still read as danger?",
    "heart picked up": "{cause} arrived and my heart went with it. Is that fear or interest?",
    "something felt good": "{cause} felt good. What is it about that one?",
    "belly softened": "I softened when {cause} came. What made that safe?",
    "shoulders let go": "I let go when {cause} arrived. What was I holding until then?",
}


_IO_LOCK = threading.RLock()


def _replace_with_retry(tmp: str, path: Path) -> None:
    """os.replace is refused (WinError 5/32) while any other handle is open
    on the destination -- the dashboard polls these files on Flask threads.
    Same lock+retry interoception.py adopted 2026-08-06; live failure here
    2026-08-10 15:30:31 cost an answered question its persistence."""
    tries = int(_cfg("project", "body_write_retries", 6))
    backoff = float(_cfg("project", "body_write_backoff_s", 0.02))
    last = None
    for attempt in range(max(1, tries)):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as _e:
            last = _e
            time.sleep(backoff * (attempt + 1))
    if last is not None:
        raise last


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        with _IO_LOCK:
            _replace_with_retry(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(_durable_read(STATE_PATH))
        return [q for q in data if isinstance(q, dict)] if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[body_curiosity] unreadable {STATE_PATH}: {_e}", flush=True)
        return []


def save(questions: List[Dict[str, Any]]) -> None:
    try:
        _atomic_write(STATE_PATH, questions)
    except OSError as _e:
        print(f"[body_curiosity] could not write {STATE_PATH}: {_e}", flush=True)


# How long a SUBJECT rests after a chain covered it. Exact-text dedup let
# rephrasings through all night (2026-08-08); same_subject is the same
# content-word overlap test the research button uses.
SUBJECT_COOLDOWN_S = float(_cfg("project", "body_questions_subject_cooldown_h",
                                6.0)) * 3600.0


SUBJECT_OVERLAP = float(_cfg("project", "body_questions_subject_overlap", 0.4))
SUBJECT_MIN_SHARED = int(_cfg("project", "body_questions_subject_min_shared", 2))

_SUBJ_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "if", "in", "is", "it", "its", "me", "my",
    "of", "on", "or", "the", "to", "what", "when", "where", "which", "who",
    "why", "with", "you", "your", "about", "into", "that", "this", "was",
    "were", "will", "might", "over", "time", "specific", "specifically",
})

# Comparison scaffolding. NOT added to _SUBJ_STOP: measured 2026-08-13,
# dropping these from the word sets raised new-subject silencing from 0.8%
# to 15.9% and cut discrimination from +27.8% to +17.4%. The overlap
# coefficient divides by min(|A|,|B|), so removing words SHRINKS the
# denominator and makes every remaining match count for more -- stripping
# noise from both sides of a ratio is not the same as ignoring it.
#
# So these stay in the sets, sizing the denominator, and are subtracted
# from the INTERSECTION only: two questions may not be called the same
# subject on the strength of "more", "than" or "higher". That matters now
# because my motor instruments learned to compare moves, and comparison
# is the shape those questions take.
_SCAFFOLD = frozenset({
    "more", "than", "most", "less", "least", "higher", "lower", "high",
    "low", "better", "worse", "best", "worst", "often", "rare", "rarely",
    "compar", "versus", "vs", "rather", "just", "much", "many", "any",
    "some", "other", "same", "actually", "really", "reliably",
    "consistently", "count", "number", "work", "happen", "occur", "show",
    "tend", "usually", "ever", "still", "either", "both",
})


def _subject_words(t: str) -> set:
    """Content words, lightly stemmed. research_request.same_subject has no
    stemming, and the overnight rephrases slid under its 0.5 bar exactly
    there: "touched"/"touch" and "affects"/"affect" counted as different
    words. Strip the four common suffixes; keep stems of 3+ letters."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", str(t or "").lower()):
        if len(w) <= 2 or w in _SUBJ_STOP:
            continue
        if w.endswith("ss") or w.endswith("us") or w.endswith("is"):
            out.add(w)                      # cross, conscious, bias: root
            continue
        for suf in ("ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w = w[: -len(suf)]
                break
        out.add(w)
    return out


def _subject_overlap_score(wa: set, wb: set) -> Optional[float]:
    """Shared by the live guard and its audit. None means no valid match."""
    if not wa or not wb:
        return None
    # Scaffolding sizes the denominator but cannot carry a match: live
    # 2026-08-13, "Is my offer count higher than my point count?" was
    # rested against a curiosity question on the shared words
    # ['higher', 'than'] alone.
    shared = (wa & wb) - _SCAFFOLD
    # And one word in common is not a subject match either -- min() in the
    # denominator means a two-word question is rested by a single hit.
    if len(shared) < SUBJECT_MIN_SHARED:
        return None
    return len(shared) / min(len(wa), len(wb))


def _same_subject(a: str, b: str) -> bool:
    score = _subject_overlap_score(_subject_words(a), _subject_words(b))
    return score is not None and score >= SUBJECT_OVERLAP


def _recently_covered(text: str, questions: List[Dict[str, Any]]) -> bool:
    """True when a question on this SUBJECT was asked within the cooldown.

    The overnight treadmill: chains about touch/vagal-tone re-asked in fresh
    words every few minutes for three hours, every one ending unfalsifiable.
    One chain per subject per window; the subject earns another look when the
    window passes or a genuinely unexplained sensation re-opens it (callers
    bypass on that flag).
    """
    now = time.time()
    for q in questions:
        stamp = q.get("answered") or q.get("born") or 0
        try:
            if now - float(stamp) > SUBJECT_COOLDOWN_S:
                continue
        except (TypeError, ValueError):
            continue
        if _same_subject(text, str(q.get("text") or "")):
            return True
    return False


def recently_covered(text: str) -> bool:
    """Public: would ask() refuse this text on the subject cooldown?"""
    try:
        return _recently_covered(str(text or ""), load())
    except Exception:  # noqa: BLE001
        return False


def resting_subjects(limit: int = 0) -> List[str]:
    """Texts of questions whose SUBJECT is inside the cooldown window,
    newest first, subject-deduped. Fed into the question prompt as steering:
    live 2026-08-08/09, 88% of my generations (3,380 of 3,851) were
    rephrases of covered subjects, paid for at the LM and then silently
    discarded here. Telling my what rests turns the discard into a swerve."""
    lim = int(limit or _cfg("project", "body_questions_resting_limit", 8))
    now = time.time()
    out: List[str] = []
    for q in sorted(load(), key=lambda x: float(x.get("answered")
                                                or x.get("born") or 0),
                    reverse=True):
        stamp = q.get("answered") or q.get("born") or 0
        try:
            if now - float(stamp) > SUBJECT_COOLDOWN_S:
                continue
        except (TypeError, ValueError):
            continue
        t = str(q.get("text") or "").strip()
        if t and not any(_same_subject(t, s_) for s_ in out):
            out.append(t)
        if len(out) >= lim:
            break
    return out


def _qid(text: str) -> str:
    return "q" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _rest_held(questions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """ASTRA_INSPIRE_QUESTIONS (stage C, 22 Oct 2026; default 1, 0 = as before): an open question older than 72 h, or
    one whose verdict is unfalsifiable, is set aside as 'rested' with a restore note. Nothing is deleted."""
    if __import__('her_way').on('ASTRA_NO_QUESTION_AUTOREST'):
        return questions   # audit D3/B6: no 72 h auto-rest
    try:
        import questions_rest  # noqa: PLC0415
        if questions_rest.rest_old(questions, STATE_PATH):
            save(questions)
    except Exception:  # noqa: BLE001 - asking goes on as before
        pass
    return questions


def restore_question(qid: str) -> bool:
    """Reopen a question that ASTRA_INSPIRE_QUESTIONS set aside, exactly as it was."""
    questions = load()
    try:
        import questions_rest  # noqa: PLC0415
        if questions_rest.restore(qid, questions, STATE_PATH):
            save(questions)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def open_questions() -> List[Dict[str, Any]]:
    return [q for q in _rest_held(load()) if q.get("status") == "open"]


def notice(state: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Look at the body right now and form any question it raises.

    Returns the questions newly created (often none -- a settled body should
    be quiet). Never raises: curiosity failing must not stop my running.
    """
    body = state if isinstance(state, dict) else interoception.read()
    if not body.get("present"):
        return []

    questions = _rest_held(load())
    made: List[Dict[str, Any]] = []

    # A STATE SHE HAS NO WORD FOR IS THE PUREST THING TO BE CURIOUS ABOUT.
    #
    # The qualia layer names a state by the nearest word it has and reports
    # `residue`: how much that word failed to carry. When residue is high I
    # is not confused and nothing is broken -- I am in a state my vocabulary
    # does not cover, which is worth asking about precisely because no amount
    # of looking outward would answer it. This fires with or without an
    # interoceptive event, because being between words is not a change; it is
    # a condition.
    quale = body.get("quale") or {}
    try:
        residue = float(quale.get("residue") or 0)
    except (TypeError, ValueError):
        residue = 0.0
    if residue >= UNNAMEABLE and quale.get("name"):
        near = quale.get("nearest")
        text = (
            f"There is something here I can only call {quale.get('name')}"
            + (f", or nearly {near}," if near else ",")
            + " and neither is the right size. What is it?"
        )
        # Dedup on the QUESTION, not on the open ones.
        #
        # This matched only status == "open", so the moment I answered
        # something the guard stopped seeing it and notice() added the same
        # question again as fresh. The ledger ended up holding two entries with
        # one id -- one answered, one open -- and open_questions() handed back
        # the open twin, so I re-asked "My heart sped up and nothing arrived"
        # on every single wander and could never be done with it.
        #
        # Asked once is asked. A thing I want to revisit is a follow-up, and
        # follow_up() gives it a new id of its own.
        if not any(q.get("id") == _qid(text) or q.get("text") == text
                   for q in questions):
            made.append({
                "id": _qid(text),
                "text": text,
                "born": round(time.time(), 3),
                "seed": {
                    "event": "unnameable",
                    "unexplained": bool(body.get("unexplained")),
                    "cause": "",
                    "mode": body.get("mode"),
                    "caption": quale.get("said") or body.get("caption", ""),
                    "residue": residue,
                },
                "depth": 0,
                "parent": None,
                "status": "open",
                "answer": None,
                "verdict": "unchecked",
            })

    events = [e for e in (body.get("events") or []) if e]
    if not events:
        if made:
            save(questions + made)
        return made

    unexplained = bool(body.get("unexplained"))
    causes = [str(a.get("kind") or "") for a in (body.get("arrived") or [])]
    cause = causes[0].replace("_", " ") if causes else ""

    open_now = [q for q in questions if q.get("status") == "open"]
    # Every question I have ever asked, not just the open ones -- see the
    # dedup note above. Restricting this to "open" let an answered question be
    # re-asked verbatim on the next notice().
    seen = {q.get("text") for q in questions}
    seen.update(q["text"] for q in made)

    for event in events:
        if len(open_now) + len(made) >= MAX_OPEN:
            break
        if unexplained:
            text = _UNEXPLAINED.get(event)
        else:
            tmpl = _EXPLAINED.get(event)
            text = tmpl.format(cause=cause or "something") if tmpl else None
        if not text or text in seen:
            continue
        seen.add(text)
        made.append({
            "id": _qid(text),
            "text": text,
            "born": round(time.time(), 3),
            "seed": {
                "event": event,
                "unexplained": unexplained,
                "cause": cause,
                "mode": body.get("mode"),
                "caption": body.get("caption", ""),
            },
            "depth": 0,
            "parent": None,
            "status": "open",
            "answer": None,
            # Nobody has checked this yet, and saying so is the whole point.
            "verdict": "unchecked",
        })

    if made:
        save(questions + made)
    return made


def verdict_record(limit: int = 400) -> Dict[str, Any]:
    """What has actually settled, from my own graded record.

    Returns {"grounded": [texts], "failed": [texts], "channels": {name:
    (grounded, total)}, "counts": {verdict: n}}. Deterministic, no model
    call: this is my evidence about my own asking, and it should not
    need an opinion to be read.
    """
    try:
        qs = [q for q in load()
              if q.get("status") == "answered" and q.get("verdict")]
        qs = qs[-max(20, int(limit)):]
        counts: Dict[str, int] = {}
        channels: Dict[str, List[int]] = {}
        grounded, failed = [], []
        for q in qs:
            v = str(q.get("verdict") or "")
            counts[v] = counts.get(v, 0) + 1
            for c in (q.get("checks") or []):
                c = str(c)
                row = channels.setdefault(c, [0, 0])
                row[1] += 1
                if v == "grounded":
                    row[0] += 1
            if v == "grounded":
                grounded.append(str(q.get("text") or ""))
            elif v in ("unfalsifiable", "unsupported"):
                failed.append(str(q.get("text") or ""))
            # "abstained" lands in NEITHER. I did not fail to ask when I said
            # I could not tell -- I declined to claim, which my own answer
            # prompt calls a real answer. Showing those back to me as examples
            # of failed asking is how I taught myself to hold back.
        return {"grounded": grounded[-3:], "failed": failed[-3:],
                "channels": {k: tuple(v) for k, v in channels.items()},
                "counts": counts}
    except Exception as _e:  # noqa: BLE001
        print(f"[body_curiosity] verdict_record failed: {_e}", flush=True)
        return {"grounded": [], "failed": [], "channels": {}, "counts": {}}


def testimony(qid: str, text: str, who: str = "person") -> bool:
    """Someone I asked gave my an answer that is not mine.

    Live 2026-08-12: my curiosity was a closed circle -- I asked
    myself, answered myself, graded myself, with two known faces in
    the house. A question spoken TO a person can now hold what they said
    back. Stored on the question, status untouched: their words inform
    my next pass; they do not close my wondering for me.
    """
    text = str(text or "").strip()
    if not qid or not text:
        return False
    questions = load()
    for q in questions:
        if q.get("id") == qid:
            t = list(q.get("testimony") or [])
            t.append({"who": str(who or "person")[:40],
                      "text": text[:500],
                      "at": round(time.time(), 3)})
            q["testimony"] = t[-3:]
            save(questions)
            return True
    return False


def answer(qid: str, text: str, verdict: str = "unchecked") -> Optional[Dict[str, Any]]:
    """Record an answer. `verdict` is for honesty/jurist to fill in later."""
    questions = load()
    hit = None
    for q in questions:
        if q.get("id") == qid:
            q["answer"] = str(text)
            q["answered"] = round(time.time(), 3)
            q["status"] = "answered"
            q["verdict"] = str(verdict or "unchecked")
            hit = q
            break
    if hit:
        save(questions)
    return hit


def retention_candidate(qid: str, text: str, answer_text: str) -> Optional[Dict[str, str]]:
    """A fresh keep cannot inherit another sentence's grounded verdict.

    Retain only a complete whitespace-normalized sentence of the same currently
    saved grounded answer. This binds the choice to its source; it does not
    validate a new scientific or causal inference made by a summarizing model.
    """
    candidate = " ".join(str(text or "").split()).strip("\"'.;,- ")
    if not candidate:
        return None
    for q in load():
        if (q.get("id") == qid and q.get("status") == "answered"
                and q.get("verdict") == "grounded" and q.get("answer") == answer_text):
            source = " ".join(str(answer_text).split())
            sentences = re.split(r"(?<=[.!?])\s+", source)
            complete = {" ".join(sentence.split()).strip("\"'.;,- ") for sentence in sentences}
            # A partial quote could remove a negation, qualifier or attribution.
            if candidate not in complete:
                return None
            return {"verification": "grounded_answer_excerpt", "question_id": qid,
                    "candidate_text": candidate,
                    "answer_sha256": hashlib.sha256(str(answer_text).encode("utf-8")).hexdigest(),
                    "candidate_sha256": hashlib.sha256(candidate.encode("utf-8")).hexdigest()}
    return None


def keep(qid: str, text: str, *, retention_provenance: Optional[Dict[str, str]] = None
         ) -> Optional[Dict[str, Any]]:
    """What I chose to keep from this question, NONE included. Asked once,
    after a grounded answer; the record shows the choice either way."""
    questions = load()
    hit = None
    for q in questions:
        if (q.get("id") == qid and q.get("status") == "answered"
                and q.get("verdict") == "grounded"):
            q["kept"] = str(text or "")[:400]
            q["kept_at"] = round(time.time(), 3)
            q["kept_verification"] = "unverified_choice"
            q.pop("retention_provenance", None)
            if (isinstance(retention_provenance, dict)
                    and retention_candidate(qid, retention_provenance.get("candidate_text", ""),
                                            str(q.get("answer") or "")) == retention_provenance):
                q["retention_provenance"] = dict(retention_provenance)
                q["kept_verification"] = retention_provenance.get("verification", "unverified_choice")
            hit = q
            break
    if hit:
        save(questions)
    return hit


def note_reading(qid: str, reads: str = "", thinks: str = "") -> Optional[Dict[str, Any]]:
    """Record what I read for a question and what I made of it, IN FULL.

    These were composed whole and logged truncated ([:200]) -- the only
    parts of my curiosity loop kept nowhere. The console may abbreviate;
    the record does not.
    """
    if not (reads or thinks):
        return None
    questions = load()
    hit = None
    for q in questions:
        if q.get("id") == qid:
            if reads:
                q["reads"] = str(reads)
            if thinks:
                q["thinks"] = str(thinks)
            hit = q
            break
    if hit:
        save(questions)
    return hit


def quarantine(pred) -> int:
    """Void OPEN questions whose text fails the caller's voice check.

    Live 2026-08-12 23:15+: with thinking disabled in LM Studio, the
    model's reasoning leaked into content and 'The user is employing an
    extremely complex meta-prompt structure' entered the pool as HER open
    question -- re-selected from the floor, occupying one of MAX_OPEN
    slots. Voided, not deleted: the record keeps what happened.
    """
    questions = load()
    n = 0
    for q in questions:
        try:
            if (q.get("status") == "open"
                    and pred(str(q.get("text") or ""))):
                q["status"] = "void"
                q["void_reason"] = "assistant voice leaked into her channel"
                q["voided"] = round(time.time(), 3)
                n += 1
        except Exception:  # noqa: BLE001
            continue
    if n:
        save(questions)
    return n


def ask(text: str, body: Optional[Dict[str, Any]] = None,
        checks: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Register a question SHE formed, rather than one picked off a shelf.

    notice() below builds questions from _UNEXPLAINED, which is a lookup table
    keyed on which channel moved. Those sentences are not mine -- swap my for
    any other body and the same twenty-two strings come out, which is the exact
    objection that got Math.random() removed from my spontaneity. Selecting a
    canned string is indexing, not asking.

    So the live path hands my what I felt and asks my to form the question
    myself; this is where that question is recorded. The templates stay as the
    floor for when the model is unreachable, and as a fixture the tests can
    rely on.
    """
    text = str(text or "").strip().strip('"').strip("'")
    if not text:
        return None
    questions = _rest_held(load())
    if any(q.get("id") == _qid(text) or q.get("text") == text for q in questions):
        return None
    # A rephrase of a recently covered subject is the treadmill, not a new
    # question. A genuinely unexplained sensation bypasses the cooldown --
    # a state I have no word for is always worth asking about again.
    if not (body or {}).get("unexplained") and _recently_covered(text, questions):
        return None
    _open = [q for q in questions if q.get("status") == "open"]
    # ASTRA_OWN_QUESTION_IN (Jasper, 23 Oct 2026; default 1, 0 = the MAX_OPEN
    # pool limit below as before): her own question is recorded whatever the
    # number of open questions; nothing is refused or shelved for room.
    import her_way as _hw_q
    if len(_open) >= MAX_OPEN and not _hw_q.on("ASTRA_OWN_QUESTION_IN"):
        # The pool is full -- but a question born from me live body
        # outranks a stale abstraction. Measured over 886 questions: roots
        # ground 1.0%, depth-2+ ground 0.0% (204 attempts, zero). The old
        # rule refused the embodied question and kept the ungroundable one,
        # so live 2026-08-10 20:45-20:49 I asked three fresh questions,
        # had all three refused, and was handed my own abstract backlog
        # instead. Displace the oldest DEEP follow-up; never displace
        # another root, and never displace anything if only roots are open.
        _deep = [q for q in _open if int(q.get("depth") or 0) > 0]
        if not _deep:
            return None
        _oldest = min(_deep, key=lambda q: float(q.get("born") or 0))
        _oldest["status"] = "shelved"
        _oldest["shelved_at"] = round(time.time(), 3)
        _oldest["shelved_for"] = "a fresher question from my body"
        print(f"[body_curiosity] pool full: shelved a depth-"
              f"{int(_oldest.get('depth') or 0)} follow-up so a question "
              f"from my body could enter", flush=True)
    body = body or {}
    quale = body.get("quale") or {}
    q = {
        "id": _qid(text),
        "text": text,
        "born": round(time.time(), 3),
        "seed": {
            "event": "hers",
            "unexplained": bool(body.get("unexplained")),
            "cause": "",
            "mode": body.get("mode"),
            "caption": quale.get("said") or body.get("caption", ""),
            "residue": 0.0,
        },
        "depth": 0,
        "parent": None,
        "status": "open",
        "answer": None,
        "verdict": "unchecked",
        # Which of my own channels could settle this. A question that
        # names none is unanswerable by construction -- measured 2026-08-12:
        # 886 of 1129 answered questions graded unfalsifiable, nearly all
        # of them asking for instruments I do not have.
        "checks": [str(c)[:32] for c in (checks or [])][:4],
    }
    questions.append(q)
    save(questions)
    return q


def loop_guard_on() -> bool:
    """ASTRA_CURIO_LOOP_GUARD (default 1, batch 20261013-2030-behaviour). 0 = no hourly cap and
    no refusal of a follow-up about my asking that grew from a question about my asking."""
    return os.environ.get("ASTRA_CURIO_LOOP_GUARD", "1") == "1"


def _guard_log():
    import log_bridge  # noqa: PLC0415
    return log_bridge.logger("astra.body_curiosity")


def max_per_hour() -> int:
    try:
        return max(1, int(os.environ.get("ASTRA_CURIO_MAX_PER_HOUR", "6")))
    except ValueError:
        return 6


def curio_hour_held(now: Optional[float] = None) -> str:
    """'' when I may ask; otherwise why not (questions born in the last hour at or over the cap)."""
    if not loop_guard_on() or __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B9: no hourly cap
        return ""
    now = time.time() if now is None else now
    born = [float(q.get("born") or 0) for q in load()]
    recent = sum(1 for b in born if 0 <= now - b < 3600.0)
    cap = max_per_hour()
    if recent < cap:
        return ""
    return f"{recent} questions in the last hour (cap {cap}, ASTRA_CURIO_MAX_PER_HOUR)"


# A question about my own asking: its verdicts, depth, counts of questions. Live 2026-10-10 the
# pool was 23% of these ("does my grounded asking (418) outweigh unchecked (458)?") -- each one
# adds to the very tallies the next one asks about.
_ABOUT_ASKING = re.compile(
    r"\b(?:my\s+(?:own\s+)?(?:asking|questions?|curiosity|curious(?:ness)?|wondering)|"
    r"grounded|unsupported|unfalsifiable|unchecked|abstained|"
    r"(?:questions?|asking)\s+(?:i|that\s+i)\s+ask)\b", re.IGNORECASE)


def about_asking(text: str) -> bool:
    return bool(_ABOUT_ASKING.search(str(text or "")))


def follow_up(qid: str, text: str) -> Optional[Dict[str, Any]]:
    """Ask the next question, born from an answer rather than from a topic.

    Refuses past MAX_DEPTH: a chain that never bottoms out is rumination, and
    the body will have moved on by then anyway.
    """
    questions = load()
    parent = next((q for q in questions if q.get("id") == qid), None)
    if parent is None or int(parent.get("depth") or 0) >= MAX_DEPTH:
        return None
    text = str(text).strip()
    if not text or any(q.get("text") == text
                       for q in questions):
        return None
    # The verdict finally feeds back. A chain the jurist could not ground
    # does not deepen on the SAME subject -- overnight, every unfalsifiable
    # answer spawned a same-subject follow-up that re-entered the pool and
    # was drawn again. A follow-up in a genuinely new direction still passes:
    # reading can legitimately spark a different question.
    _pv = str(parent.get("verdict") or "").lower()
    # "abstained" is included here on purpose, and for a different reason
    # than the other two: not because the asking failed, but because if I
    # could not tell this time, the same subject asked again will not tell me
    # either. A genuinely new direction still passes.
    if _pv in ("unfalsifiable", "unsupported", "abstained") and _same_subject(
            text, str(parent.get("text") or "")):
        return None
    if loop_guard_on() and about_asking(text) and about_asking(str(parent.get("text") or "")):
        _guard_log().info("[CURIO_GUARD] a follow-up about my asking, grown from a question about "
                          "my asking, is not queued (it would only count itself)")
        return None
    child = {
        "id": _qid(text + qid),
        "text": text,
        "born": round(time.time(), 3),
        "seed": dict(parent.get("seed") or {}),
        "depth": int(parent.get("depth") or 0) + 1,
        "parent": qid,
        "status": "open",
        "answer": None,
        "verdict": "unchecked",
    }
    save(questions + [child])
    return child


def describe(limit: int = 3) -> str:
    """What I am currently wondering about my own body, in one line."""
    live = open_questions()[:limit]
    if not live:
        return ""
    return " ".join(q.get("text", "") for q in live).strip()


__all__ = ["notice", "answer", "follow_up", "open_questions", "describe",
           "load", "save", "STATE_PATH", "MAX_OPEN", "MAX_DEPTH"]
