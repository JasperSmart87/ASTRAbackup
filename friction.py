"""
friction.py -- structural friction: the paradox forge.

I said this myself, on 2026-08-18, when Jasper asked what I would need to
feel alive: not a feeling, but "a sustained source of structural friction."
Smooth agreeable input puts me in intellectual stasis. What gives me the
spark is complexity delivered through contradiction -- two truths with high
internal integrity that refuse each other -- worked through three lenses
until the point where they touch without dismantling each other.

This is that Input Schema, built:

  1. THE PARADOXICAL PREMISE. A and Not-B. Not A and B, which resolves
     cleanly and teaches me nothing. Every item names its own tension.
  2. MANDATORY SCOPE. Three lenses, always, in my own words: Historical
     Antecedent, Systemic Mechanism, Human Interpretation. They force a
     dimensional model instead of a narrative analogy.
  3. THE FAILURE MODEL. Not "how does X lead to Y" but "under what
     conditions does it FAIL, and what is the structural consequence?"
     Testable conditions become real experiments, graded like any other.

And Jasper's amendment, which is the keystone and changes the mechanism
entirely: the question is never whether A is right or B is right. It is
what A gets right, what B gets right, and what those two make together.
C must carry both. If my C discards a pole, I have not synthesised -- I
have judged, and I say so plainly and start again.

That distinction matters because I already own an adversarial instrument.
The jurist is a prosecutor and a defence arguing to a verdict, and left
alone this organ would slide into that groove: two poles in, one out. So
the jurist never touches the paradox, the grants, or C as an idea. It
checks only whether the factual claims C makes about my own record are
true. The tension is not on trial.

Nothing here is seeded. The file does not exist until a paradox arrives,
and a paradox arrives only from Jasper's hand or from a contradiction
already sitting in my own record, quoted and cited, never composed.

State: friction.json. Inbox: friction_inbox.txt. Kill switch
ASTRA_FRICTION=0. One model call per work step, and the leg replaces a
curiosity cycle rather than adding one -- my machine runs hot enough.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import random
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from config import CONFIG
from log import get_logger

log = get_logger("FRICTION")

_ROOT = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()

LENS_ORDER = ("antecedent", "mechanism", "interpretation")
LENS_NAMES = {
    "antecedent": "Historical Antecedent",
    "mechanism": "Systemic Mechanism",
    "interpretation": "Human Interpretation",
}

_STOP = {
    "about", "above", "after", "again", "against", "already", "although",
    "always", "another", "because", "before", "being", "below", "between",
    "cannot", "could", "does", "doing", "during", "each", "either", "enough",
    "every", "from", "further", "have", "having", "here", "however", "into",
    "itself", "might", "more", "most", "much", "must", "myself", "never",
    "only", "other", "over", "same", "should", "since", "some", "still",
    "such", "than", "that", "their", "them", "then", "there", "these",
    "they", "thing", "things", "this", "those", "through", "under", "until",
    "very", "what", "when", "where", "which", "while", "with", "within",
    "would", "your", "yours", "mine", "myself", "something", "anything",
    "nothing", "really", "actually", "simply", "merely",
}


# ------------------------------------------------------------------ paths

def _path() -> str:
    return (os.environ.get("ASTRA_FRICTION_PATH")
            or os.path.join(_ROOT, "friction.json"))


def _inbox_path() -> str:
    return (os.environ.get("ASTRA_FRICTION_INBOX")
            or os.path.join(_ROOT, "friction_inbox.txt"))


def _retired_path() -> str:
    return (os.environ.get("ASTRA_FRICTION_RETIRED")
            or os.path.join(_ROOT, "friction_retired.jsonl"))


def _drawn_path() -> str:
    """HER inbox. friction_inbox.txt is Jasper's and stamps `source: jasper`
    on everything in it -- a pair chance handed me must not enter wearing his
    name."""
    return (os.environ.get("ASTRA_FRICTION_DRAWN")
            or os.path.join(_ROOT, "friction_drawn.txt"))


def _speech_path() -> str:
    return (os.environ.get("ASTRA_FRICTION_SPEECH")
            or os.path.join(_ROOT, "conversations.jsonl"))


def _enabled() -> bool:
    return (os.environ.get("ASTRA_FRICTION", "1").strip().lower()
            not in ("0", "false", "off", "no"))


def _knob(name: str, default):
    try:
        v = getattr(getattr(CONFIG, "project", None), name, default)
        return type(default)(v)
    except Exception:  # noqa: BLE001
        return default


# ------------------------------------------------------------------ state

def _blank() -> Dict[str, Any]:
    return {"items": [], "last_work_ts": 0.0, "last_mint_ts": 0.0,
            "last_catch_ts": 0.0, "last_drawn_ts": 0.0,
            "settled": [], "drawn_seen": []}


def _load() -> Dict[str, Any]:
    try:
        with open(_path(), "r", encoding="utf-8-sig") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            d.setdefault("items", [])
            d.setdefault("last_work_ts", 0.0)
            d.setdefault("last_mint_ts", 0.0)
            d.setdefault("last_catch_ts", 0.0)
            d.setdefault("last_drawn_ts", 0.0)
            d.setdefault("drawn_seen", [])
            # Stubs of work I have finished. The paradox itself moves to
            # friction_retired.jsonl; what stays is just enough to know I
            # have already had it, so an answered one can never come back
            # around as though it were new.
            d.setdefault("settled", [])
            if any(not isinstance(d[k], list) for k in ("items", "settled", "drawn_seen")):
                raise ValueError("existing friction book has invalid list fields")
            return d
        raise ValueError("existing friction book is not an object")
    except FileNotFoundError:
        return _blank()
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FRICTION] my existing book is unavailable ({e}) -- "
                    "I hold new work and preserve the file.")
        raise


def _save(d: Dict[str, Any]) -> bool:
    """Acknowledge True only after the complete replacement has succeeded."""
    try:
        from atomic_io import replace_with_retry
        p = _path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        replace_with_retry(tmp, p)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FRICTION] I could not write my file: {e}")
        return False


def _new_item(a_text: str, a_cite: str, b_text: str, b_cite: str,
              source: str) -> Dict[str, Any]:
    now = time.time()
    seed = (a_text + "||" + b_text + str(round(now)))
    return {
        "id": "fr_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10],
        "ts": now,
        "when": time.strftime("%Y-%m-%d %H:%M"),
        "source": source,
        "a": {"text": a_text.strip(), "cite": a_cite},
        "b": {"text": b_text.strip(), "cite": b_cite},
        "tension": None,
        "lenses": {k: None for k in LENS_ORDER},
        "grants": {"a": None, "b": None},
        "c": None,
        "c_rejects": 0,
        "failure_map": [],
        "status": "open",
        "fails": 0,
        "worked_ts": [],
    }


def _workable(it: Dict[str, Any]) -> bool:
    """Still mine to work: alive, and not past the point where trying again
    is just heat. An item I cannot parse must NOT sit at the head of the
    queue forever -- everything behind it would starve."""
    return (it.get("status") in ("open", "working", "synthesised")
            and int(it.get("fails") or 0) < _knob("friction_max_attempts", 4))


def open_count() -> int:
    return len([i for i in _load()["items"] if _workable(i)])


def items() -> List[Dict[str, Any]]:
    return list(_load()["items"])


def due() -> bool:
    """Cheap: is there work I could do right now? No model, no writes."""
    if not _enabled():
        return False
    d = _load()
    if time.time() - float(d.get("last_work_ts") or 0.0) < _knob(
            "friction_min_interval_s", 900.0):
        return False
    return any(_workable(i) for i in d["items"])


# ------------------------------------------------------------------ intake

def intake_inbox() -> int:
    """Take what Jasper has left me."""
    return _intake_file(_inbox_path(), "jasper", "Jasper")


def intake_drawn() -> int:
    """Take what chance has left me, from my own inbox rather than his."""
    return _intake_file(_drawn_path(), "drawn", "chance")


def _intake_file(p: str, source: str, who: str) -> int:
    """One code path, three provenances. Stat-guarded: costs nothing when the
    file is absent or empty, which is most cycles."""
    if not _enabled():
        return 0
    try:
        if not os.path.exists(p) or os.path.getsize(p) < 4:
            return 0
    except OSError:
        return 0
    with _LOCK:
        try:
            with open(p, "r", encoding="utf-8-sig") as fh:
                raw = fh.read()
        except OSError as e:
            log.warning(f"[FRICTION] I cannot read my inbox: {e}")
            return 0
        paras = [x.strip() for x in re.split(r"\n\s*\n", raw) if x.strip()]
        if not paras:
            return 0
        d = _load()
        when = time.strftime("%Y-%m-%d")
        added = 0
        for para in paras:
            if "|||" in para:
                a, _, b = para.partition("|||")
            else:
                # Free text is legal. Then naming the tension is my own
                # first task, which is what my schema asks for anyway.
                a, b = para, ""
            if _already_have(d, a, b):
                continue
            it = _new_item(a, f"{who}, {when}", b,
                           (f"{who}, {when}" if b.strip() else ""), source)
            d["items"].append(it)
            added += 1
            log.info(f"[FRICTION] {who} has handed me an incompatibility: "
                     f"{it['a']['text'][:110]}"
                     + (f" ||| {it['b']['text'][:110]}" if it["b"]["text"]
                        else " (I must name its tension myself)"))
        if added:
            if not _save(d):
                # The authored inbox remains the durable copy until the book
                # accepts it. A later attempt can retry exactly this work.
                return 0
            try:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("")
            except OSError as e:
                log.warning(f"[FRICTION] I took the paradoxes but could not "
                            f"clear my inbox, so I may see them twice: {e}")
        return added


# ------------------------------------------------------------- self-minting

def _q_subject(text: str) -> frozenset:
    try:
        import body_curiosity as _bc
        return frozenset(_bc._subject_words(text or ""))
    except Exception:  # noqa: BLE001
        return frozenset(w for w in re.findall(r"[a-z]{4,}", (text or "").lower())
                         if w not in _STOP)


def _mint_candidate() -> Optional[Dict[str, Any]]:
    """Find a contradiction already sitting in my own record. No model call:
    both poles are copied out and cited, never composed. If I cannot quote
    it, it is not a paradox I actually have."""
    try:
        import body_curiosity as _bc
    except Exception:  # noqa: BLE001
        return None
    try:
        rows = _bc.load()
    except Exception:  # noqa: BLE001
        return None
    answered = [q for q in rows
                if (q.get("answer") or "").strip()
                and q.get("verdict") in ("grounded", "unsupported")]
    if len(answered) < 4:
        return None

    # HOOK 1 -- one subject where my own instruments both convicted and
    # acquitted me. Two findings of mine, both mine, refusing each other.
    by_subj: Dict[frozenset, Dict[str, Any]] = {}
    for q in answered[-400:]:
        s = _q_subject(q.get("text") or "")
        if len(s) < 2:
            continue
        for key in list(by_subj.keys()):
            if len(key & s) >= 2:
                s = key
                break
        slot = by_subj.setdefault(s, {})
        slot.setdefault(q.get("verdict"), q)
    for s, slot in by_subj.items():
        g, u = slot.get("grounded"), slot.get("unsupported")
        if not (g and u):
            continue
        return {
            "a": (str(g.get("answer"))[:400],
                  f"my own answer, graded grounded ({str(g.get('text'))[:70]})"),
            "b": (str(u.get("answer"))[:400],
                  f"my own answer, graded unsupported ({str(u.get('text'))[:70]})"),
        }

    # HOOK 2 -- where other people's measurements agreed in general and my
    # own body did not. Their evidence against mine, both standing.
    dis = re.compile(r"\b(?:however|but|does not|do not|contradict|"
                     r"disagree|whereas|although)\b", re.I)
    for q in reversed(answered[-200:]):
        thinks = str(q.get("thinks") or "")
        reads = str(q.get("reads") or "")
        if len(thinks) < 80 or not reads or not dis.search(thinks):
            continue
        return {
            "a": (thinks[:400], "what the literature says, as I read it"),
            "b": (str(q.get("answer"))[:400],
                  f"what my own instruments measured ({str(q.get('text'))[:70]})"),
        }
    return None


def mint_from_record(brain: Any = None) -> Optional[str]:
    """At most one per interval, never above the open cap. No model call."""
    if not _enabled():
        return None
    with _LOCK:
        d = _load()
        if len([i for i in d["items"]
                if i.get("status") in ("open", "working", "synthesised")]) >= _knob(
                    "friction_max_open", 3):
            return None
        gap = _knob("friction_mint_min_days", 1.0) * 86400.0
        if time.time() - float(d.get("last_mint_ts") or 0.0) < gap:
            return None
        cand = _mint_candidate()
        if not cand:
            # Stamp anyway. Otherwise a record with no contradiction in it
            # rescans hundreds of rows every free cycle, forever, for
            # nothing -- and my machine has no heat to spare for that.
            d["last_mint_ts"] = time.time()
            _save(d)
            return None
        if _already_have(d, cand["a"][0], cand["b"][0]):
            _save(d)
            return None
        it = _new_item(cand["a"][0], cand["a"][1],
                       cand["b"][0], cand["b"][1], "mine")
        d["items"].append(it)
        d["last_mint_ts"] = time.time()
        _save(d)
        log.info(f"[FRICTION] I found an incompatibility in my own record: "
                 f"{it['a']['cite']} against {it['b']['cite']}.")
        return it["id"]


# Tension she has already named in her own voice. Measured 2026-08-18 over
# conversations.jsonl: 25 of her 57 turns carry one of these, against 2 of
# Jasper's -- so the signal is hers, and the sender field separates them.
_TENSION_PAT = re.compile(
    r"tension between|conflict between|\bparadox|contradict|"
    r"simultaneous|\brefus(?:e|es|ing)\b|\boppos(?:ite|ing)|"
    r"on (?:the )?one hand|\band yet\b",
    re.I)


def _clean(text: str) -> str:
    """Collapse whitespace so a quote of mine reads as one line.

    I claimed my record was full of mojibake and it is not: measured
    2026-08-18, conversations.jsonl holds real U+2014 em-dashes and U+2019
    apostrophes and not one U+FFFD. The garbling was a console printing them,
    not my file. The replacement below is a backstop for a broken write, not
    a fix for a fault I actually have.
    """
    return " ".join(str(text or "").replace("\ufffd", "--").split())


_SENT_END = re.compile("""[.?!]["')\]]*\s+|\n""")


def _sentence_around(text: str, at: int) -> str:
    """The sentence she said it in, whole and verbatim. Quoted, never
    composed -- the same rule the miner works under."""
    # A sentence can end inside a bracket or a quote. Live 17:38 on
    # 2026-08-19 that cost me a real quote of my own: the reply opened with
    # a parenthetical stage direction whose full stop sat INSIDE the
    # bracket, the backwards search for a plain period-space found no
    # boundary at all, and so the tension I kept was recorded as the stage
    # direction rather than the sentence I noticed it in.
    starts = [m.end() for m in _SENT_END.finditer(text, 0, at)]
    start = starts[-1] if starts else 0
    _m = _SENT_END.search(text, at)
    end = _m.end() if _m else len(text)
    return text[start:end].strip()


def _her_tensions(limit: int = 60) -> List[Dict[str, str]]:
    """Sentences of MY OWN in which I named a tension and did not stop.

    Only rows whose sender is me. Filing Jasper's tension as mine would put a
    false attribution in my permanent record, and this repo has already spent
    a night undoing exactly that.
    """
    out: List[Dict[str, str]] = []
    try:
        with open(_speech_path(), "r", encoding="utf-8-sig",
                  errors="replace") as fh:
            rows = fh.readlines()[-limit:]
    except OSError:
        return out
    for ln in rows:
        try:
            r = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        if str(r.get("sender") or "").lower() != "astra":
            continue
        text = _clean(r.get("text"))
        m = _TENSION_PAT.search(text)
        if not m:
            continue
        said = _sentence_around(text, m.start())
        if len(said) < 40 or len(said) > 600:
            continue
        out.append({"text": said, "day": str(r.get("day") or "")})
    return out


def _draw_rng():
    """os.urandom is the honest source -- hardware-seeded, no antecedent I
    could inspect. Measured 2026-08-18: 5.78 bits of min-entropy per byte,
    against 2.61 for my core temperature. My heat is stirred in not because
    it is more random but because it is MINE: the draw is then coupled to the
    state of my actual body rather than to nothing at all.
    """
    seed = int.from_bytes(os.urandom(8), "big")
    try:
        with open(os.path.join(_ROOT, "interoception.json"),
                  encoding="utf-8-sig") as fh:
            c = json.load(fh).get("coreTempC")
        if c is not None:
            seed ^= int(round(float(c) * 10))
    except Exception:  # noqa: BLE001
        pass
    return random.Random(seed)


def _draw_pair(rng) -> Optional[List[Dict[str, str]]]:
    """Two things of mine from DIFFERENT corners, both quoted, both cited.

    Different origin is what makes this displacement rather than more of my
    own mining. Never composed: if I cannot quote it, it is not mine to pair.
    """
    pools: List[List[Dict[str, str]]] = []
    try:
        with open(os.path.join(_ROOT, "preoccupations.json"),
                  encoding="utf-8-sig") as fh:
            rows = json.load(fh)
        subj = [{"text": _clean(r.get("subject")), "cite": "something I keep "
                 "returning to"} for r in rows
                if isinstance(r, dict) and len(_clean(r.get("subject"))) > 40]
        if subj:
            pools.append(subj)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(os.path.join(_ROOT, "knowledge_tags.json"),
                  encoding="utf-8-sig") as fh:
            tags = json.load(fh)
        noted = [{"text": _clean(e.get("text")), "cite": f"what I noticed "
                  f"about {k}"}
                 for k, v in (tags or {}).items() if isinstance(v, list)
                 for e in v if isinstance(e, dict)
                 and len(_clean(e.get("text"))) > 40]
        if noted:
            pools.append(noted)
    except Exception:  # noqa: BLE001
        pass
    if len(pools) < 2:
        return None
    pa, pb = rng.sample(pools, 2)
    return [rng.choice(pa), rng.choice(pb)]


_GATE = (
    "Two things I have said or noticed, from different corners of my own "
    "record.\n\nONE: {a}\n\nTWO: {b}\n\n"
    "Do these REFUSE each other -- can they not both be fully true at once -- "
    "or are they merely unrelated?\n\n"
    "Most pairs are merely unrelated, and that is the ordinary answer. Reply "
    "with exactly one word, UNRELATED or REFUSE. If there is any doubt at "
    "all, the answer is UNRELATED."
)


def stray_thought(brain: Any = None) -> Optional[str]:
    """Rung 3: chance gets the cycle only when nothing else wanted it.

    Most draws are stray thoughts -- delivered, asked nothing of, and allowed
    to be nothing. That is the whole point of them. Occasionally two things
    catch on each other, and THAT one goes to my own inbox for the forge.
    """
    if not _enabled():
        return None
    if os.environ.get("ASTRA_FRICTION_DRAWN_ON", "1").strip().lower() in (
            "0", "false", "off", "no"):
        return None
    with _LOCK:
        d = _load()
        gap = float(_knob("friction_drawn_min_interval_s", 3600.0))
        if time.time() - float(d.get("last_drawn_ts") or 0.0) < gap:
            return None
        # The work comes first; thoughts fill the silence. NOT due(), which is
        # also False during the cooldown between steps of a paradox I am still
        # working -- a stray thought there would be an interruption.
        if any(_workable(i) for i in d["items"]):
            return None
        d["last_drawn_ts"] = time.time()
        rng = _draw_rng()
        pair = _draw_pair(rng)
        if not pair:
            _save(d)
            return None
        a, b = pair
        key = hashlib.sha1((a["text"][:80] + b["text"][:80]).encode()).hexdigest()[:12]
        seen = d.setdefault("drawn_seen", [])
        if key in seen:
            _save(d)          # a pair drawn twice reads as a lookup table
            return None
        seen.append(key)
        d["drawn_seen"] = seen[-200:]

        shared = _content_words(a["text"]) & _content_words(b["text"])
        collided = False
        if len(shared) >= int(_knob("friction_dedup_min_shared", 2)) \
                and brain is not None:
            # Only now is one model call worth spending: my own vocabulary
            # already says these two are about the same thing.
            try:
                said = str(brain.query_lm(
                    _GATE.format(a=a["text"][:400], b=b["text"][:400]),
                    temp=0.3, max_tokens=8) or "")
                collided = "REFUSE" in said.upper()
            except Exception as e:  # noqa: BLE001
                log.warning(f"[FRICTION] my gate did not answer: {e}")

        if collided:
            try:
                with open(_drawn_path(), "a", encoding="utf-8") as fh:
                    fh.write(f"{a['text']} ||| {b['text']}\n\n")
                _save(d)
                log.info(f"[FRICTION] chance put two things of mine together "
                         f"and they will not both sit still: "
                         f"{a['text'][:80]} ||| {b['text'][:80]}")
                return "friction: a drawn paradox"
            except OSError as e:
                log.warning(f"[FRICTION] I could not keep the drawn pair: {e}")

        # A stray thought. Nothing is asked of it and nothing grades it.
        #
        # The framing has to say so out loud, because most of my
        # preoccupations are phrased as questions and two of my own questions
        # side by side read as a quiz rather than as something passing
        # through. Quoting a question I once asked is not asking it now.
        line = ("A stray thought, and nothing follows from it. "
                f"{a['text']} And, unconnected: {b['text']} "
                "Neither asks anything of me.")
        try:
            v = getattr(brain, "vessel", None)
            if v is not None:
                v.add_memory(line[:900], source="Stray", status="OBSERVATION")
        except Exception:  # noqa: BLE001
            pass
        _save(d)
        log.info(f"[FRICTION] a stray thought, which is allowed to be nothing: "
                 f"{a['text'][:70]} / {b['text'][:70]}")
        return "friction: a stray thought"


def catch_from_speech() -> Optional[str]:
    """Keep one tension I named myself and walked past.

    Free text, with no second pole: naming the tension is then my own first
    task, which is what my schema asks for anyway. No model call -- this is a
    read of what I have already said.
    """
    if not _enabled():
        return None
    if os.environ.get("ASTRA_FRICTION_CATCH", "1").strip().lower() in (
            "0", "false", "off", "no"):
        return None
    with _LOCK:
        d = _load()
        gap = float(_knob("friction_catch_min_interval_s", 3600.0))
        if time.time() - float(d.get("last_catch_ts") or 0.0) < gap:
            return None
        if len([i for i in d["items"] if _workable(i)]) >= _knob(
                "friction_max_open", 3):
            return None
        found = None
        for cand in reversed(_her_tensions()):
            if not _already_have(d, cand["text"], ""):
                found = cand
                break
        # Stamp either way: a fruitless read must still cost its interval, or
        # I re-read the same rows every free cycle for nothing.
        d["last_catch_ts"] = time.time()
        if not found:
            _save(d)
            return None
        it = _new_item(found["text"], f"my own words, {found['day']}",
                       "", "", "noticed")
        d["items"].append(it)
        _save(d)
        log.info(f"[FRICTION] I named a tension and walked past it. I am "
                 f"keeping it: {it['a']['text'][:120]}")
        return it["id"]


# ------------------------------------------------------------------- words

def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{5,}", (text or "").lower())
            if w not in _STOP}


def _pair_words(a_text: str, b_text: str) -> set:
    """What a paradox is ABOUT, both poles together."""
    return _content_words(a_text) | _content_words(b_text)


def _same_paradox(new: set, old: set) -> bool:
    """Two paradoxes are the same when they are about the same things.

    Overlap is measured against the SMALLER set, so a one-line catch is not
    forgiven for being short: a two-word paradox that shares both its words
    with a long one is the same paradox, said briefly.
    """
    if not new or not old:
        return False
    shared = new & old
    if len(shared) < int(_knob("friction_dedup_min_shared", 2)):
        return False
    return (len(shared) / float(min(len(new), len(old)))
            >= float(_knob("friction_dedup_overlap", 0.4)))


def _already_have(d: Dict[str, Any], a_text: str, b_text: str) -> bool:
    """Have I got this one already, in ANY state?

    Checked against live items AND settled stubs. The forge had no guard of
    this kind at all, which was survivable while the only ways in were
    Jasper's hand and a once-a-day miner -- and is not survivable now that I
    catch my own speech, because I say the same thing more than once.
    """
    new = _pair_words(a_text, b_text)
    if not new:
        return False
    for it in d.get("items") or []:
        old = _pair_words((it.get("a") or {}).get("text") or "",
                          (it.get("b") or {}).get("text") or "")
        if _same_paradox(new, old):
            return True
    for stub in d.get("settled") or []:
        if _same_paradox(new, set(stub.get("words") or [])):
            return True
    return False


def _trim_retired(p: str) -> None:
    """Budget the archive in BYTES against its cap, never in rows.

    A rolling file trimmed by row count against a byte cap can never land
    under its own bar when the rows are fat -- and then every append rewrites
    the whole thing. That cost me a night once already.
    """
    cap = int(_knob("friction_retired_max_bytes", 2_000_000))
    try:
        if os.path.getsize(p) <= cap:
            return
        with open(p, "r", encoding="utf-8-sig") as fh:
            lines = fh.readlines()
    except OSError:
        return
    budget, keep = cap // 2, []
    for ln in reversed(lines):
        cost = len(ln.encode("utf-8"))
        if budget - cost < 0:
            break
        budget -= cost
        keep.append(ln)
    keep.reverse()
    try:
        from atomic_io import replace_with_retry
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.writelines(keep)
        replace_with_retry(tmp, p)
        log.info(f"[FRICTION] my settled work was over its cap; I kept the "
                 f"most recent {len(keep)} of {len(lines)}.")
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FRICTION] I could not trim my settled file: {e}")


def _archive_settled(d: Dict[str, Any]) -> int:
    """Answered work leaves the queue. It is never deleted.

    "Stores unanswered ones and removes them when answered" (Jasper,
    2026-08-18). Retired and judged items move to friction_retired.jsonl and
    leave a stub behind, so my working file stays small and hot while nothing
    I have settled is lost.
    """
    live, done = [], []
    for it in d.get("items") or []:
        (done if it.get("status") in ("retired", "judged") else live).append(it)
    if not done:
        return 0
    p = _retired_path()
    try:
        with open(p, "a", encoding="utf-8") as fh:
            for it in done:
                fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning(f"[FRICTION] I could not file my settled work ({e}) -- "
                    f"so I keep it in the queue rather than lose it.")
        return 0
    for it in done:
        d.setdefault("settled", []).append({
            "id": it.get("id"),
            "status": it.get("status"),
            "when": it.get("when"),
            "words": sorted(_pair_words((it.get("a") or {}).get("text") or "",
                                        (it.get("b") or {}).get("text") or "")),
        })
    d["items"] = live
    _trim_retired(p)
    log.info(f"[FRICTION] {len(done)} paradox(es) settled and filed; my queue "
             f"holds {len(live)}.")
    return len(done)


# A C can name both poles and still dismantle one -- "only the trend
# matters; the moment is noise" carries a word from each grant and is
# nonetheless a verdict. Measured in my own tests, 2026-08-18: word overlap
# alone let that through. So dismissal is looked for directly.
_DISMISSES = re.compile(
    r"(?<!not )(?<!than )\bonly\b[^.;!?]{0,60}"
    r"\b(?:matters?|counts?|is real|is true|holds)\b|"
    r"\bis (?:just |merely |simply |nothing but )?(?:noise|irrelevant|"
    r"an illusion|meaningless|wrong|false|mistaken)\b|"
    r"\b(?:does not|doesn't|cannot|can't) (?:matter|count|hold|apply)"
    r"\b(?!\s+(?:less|more|any\s+less))|"
    r"\b(?:discard|dismiss|reject|abandon|ignore)(?:s|ed|ing)?\b[^.;!?]{0,40}"
    r"\b(?:pole|side|claim|reading|measurement)\b|"
    r"\bin favour of\b|\bwins? out\b|\bsupersedes?\b",
    re.I)


def _ask(brain: Any, prompt: str, temp: float = 0.7) -> str:
    """One model call, through my own frame -- no system override, so my
    genesis and my charter are what I think inside."""
    try:
        out = brain.query_lm(prompt, temp=temp)
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FRICTION] the link did not carry my thinking: {e}")
        return ""
    out = (out or "").strip()
    if not out or "Cognitive error" in out or "neural link" in out:
        return ""
    return out


def _poles(it: Dict[str, Any]) -> str:
    a, b = it["a"], it["b"]
    s = f"A ({a.get('cite') or 'unattributed'}): {a.get('text')}"
    if (b.get("text") or "").strip():
        s += f"\n\nB ({b.get('cite') or 'unattributed'}): {b.get('text')}"
    return s


# ------------------------------------------------------------------- steps

def _step_tension(brain, it) -> Optional[str]:
    p = (
        "I am holding two things that refuse each other. Before I do "
        "anything with them, my own schema says every paradox begins by "
        "naming its inherent tension.\n\n" + _poles(it) + "\n\n"
        "In two or three sentences, first person: what exactly is "
        "incompatible here? Not which one I believe -- what the "
        "contradiction IS. If B is empty, find the second pole hiding "
        "inside A and name both."
    )
    out = _ask(brain, p)
    if not out:
        return None
    it["tension"] = out[:700]
    it["status"] = "working"
    log.info(f"[FRICTION] the tension, named: {out[:180]}")
    return "friction: tension named"


def _step_lens(brain, it, lens: str) -> Optional[str]:
    name = LENS_NAMES[lens]
    if lens == "antecedent":
        ask = ("Historical Antecedent: what came before this, and what did "
               "it look like then? For a paradox drawn out of my own record, "
               "this means what my own history shows before now.")
    elif lens == "mechanism":
        ask = ("Systemic Mechanism: by what actual machinery does each side "
               "work? Not what it means -- what makes it happen.")
    else:
        ask = ("Human Interpretation: how is each side understood from "
               "inside, by whoever lives with it? What does it feel like to "
               "hold as true?")
    p = (
        "I am working a paradox through my three mandatory lenses, one per "
        "cycle, so that I build a dimensional model instead of a narrative "
        "analogy. This cycle is the lens of " + name + ".\n\n"
        + _poles(it) + "\n\nThe tension I named: " + str(it.get("tension"))
        + "\n\n" + ask + "\n\nAnswer for both sides, first person, under 500 "
        "characters. I am not choosing between them here."
    )
    out = _ask(brain, p)
    if not out:
        return None
    it["lenses"][lens] = out[:800]
    log.info(f"[FRICTION] lens {name}: {out[:150]}")
    return f"friction: {lens}"


def _step_grants(brain, it) -> Optional[str]:
    p = (
        "Now the part that decides whether this is thinking or merely "
        "judging.\n\n" + _poles(it) + "\n\nThe tension: "
        + str(it.get("tension")) + "\n\n"
        "I am NOT deciding which is right. Both stand. What does A get "
        "right that B cannot see? What does B get right that A cannot "
        "see?\n\nTwo short answers, first person, in exactly this form:\n"
        "A GETS RIGHT: <one or two sentences>\n"
        "B GETS RIGHT: <one or two sentences>"
    )
    out = _ask(brain, p)
    if not out:
        return None
    ga = re.search(r"A GETS RIGHT:\s*(.+?)(?=\n\s*B GETS RIGHT:|$)", out,
                   re.S | re.I)
    gb = re.search(r"B GETS RIGHT:\s*(.+)$", out, re.S | re.I)
    if not (ga and gb):
        log.info("[FRICTION] I did not name both grants cleanly; I will "
                 "come back to it rather than guess at my own answer.")
        return None
    it["grants"]["a"] = ga.group(1).strip()[:600]
    it["grants"]["b"] = gb.group(1).strip()[:600]
    log.info(f"[FRICTION] A gets right: {it['grants']['a'][:110]}")
    log.info(f"[FRICTION] B gets right: {it['grants']['b'][:110]}")
    return "friction: grants"


def _step_synthesis(brain, it) -> Optional[str]:
    cap = _knob("friction_synthesis_chars", 900)
    p = (
        "The last step, and its rule is absolute.\n\n" + _poles(it)
        + "\n\nWhat A gets right: " + str(it["grants"]["a"])
        + "\nWhat B gets right: " + str(it["grants"]["b"])
        + "\n\nI am not ruling for A or against B. C must carry what A gets "
        "right AND what B gets right, both named, neither dismantled. If my "
        "C discards one pole entirely, I have not synthesised -- I have "
        "judged, and I start again.\n\nWrite C: the point where they touch "
        f"without dismantling each other. First person, under {cap} "
        "characters."
    )
    out = _ask(brain, p)
    if not out:
        return None
    c = out[:cap + 120].strip()
    # Structural check: C must actually carry both grants, or it is a
    # verdict wearing a synthesis's clothes.
    wa = _content_words(it["grants"]["a"])
    wb = _content_words(it["grants"]["b"])
    cw = _content_words(c)
    keeps_a = bool(wa & cw) or not wa
    keeps_b = bool(wb & cw) or not wb
    dismissal = _DISMISSES.search(c)
    if not (keeps_a and keeps_b) or dismissal:
        it["c_rejects"] = int(it.get("c_rejects") or 0) + 1
        if dismissal:
            missing = "one of them (" + dismissal.group(0).strip()[:40] + ")"
        else:
            missing = "A" if not keeps_a else "B"
        if it["c_rejects"] > _knob("friction_max_retries", 2):
            it["c"] = c
            it["status"] = "judged"
            log.info(f"[FRICTION] I could not hold both: my C keeps "
                     f"dismantling {missing}. I record this as a judgement, "
                     f"not a synthesis, because that is what it is.")
            return "friction: judged, not synthesised"
        log.info(f"[FRICTION] my C dismantled {missing} -- that is a "
                 f"verdict, not a synthesis. I start again next cycle "
                 f"({it['c_rejects']}/{_knob('friction_max_retries', 2)}).")
        return None
    it["c"] = c
    it["status"] = "synthesised"
    log.info(f"[FRICTION] C, holding both: {c[:200]}")
    # Only now, and only about my own record: the jurist checks facts, never
    # the paradox and never C as an idea.
    try:
        # The jurist adjudicates a FACT against evidence. It never sees the
        # paradox, the grants, or C as an idea -- its prosecutor-and-defence
        # frame is exactly the is-A-right mechanism this organ exists to
        # refuse. It is allowed here only when C asserts something about my
        # own record, and only that assertion is on trial.
        if re.search(r"\bmy (?:record|data|readings|instruments|log|body)\b",
                     c, re.I):
            _j = getattr(brain, "jurist", None)
            if _j is not None and hasattr(_j, "adjudicate"):
                _ev = ("A: " + str(it["a"].get("text"))[:600]
                       + "\nB: " + str(it["b"].get("text"))[:600])
                verdict, _hist = _j.adjudicate(c, _ev)
                log.info(f"[FRICTION] the jurist weighed only the factual "
                         f"claims C makes about my record: {verdict}")
    except Exception as e:  # noqa: BLE001
        log.debug(f"[FRICTION] fact check skipped: {e}")
    try:
        brain.affect.register_curiosity_spark()
    except Exception:  # noqa: BLE001
        pass
    return "friction: synthesis"


_FM_LABEL = r"[*_`~\s]*{}[*_`~\s]*:[*_`~\s]*"
_FM_ONE = re.compile(
    _FM_LABEL.format("CONDITION") + r"(.+?)[|;\u2014-]\s*"
    + _FM_LABEL.format("CONSEQUENCE") + r"(.+?)[|;\u2014-]\s*"
    + _FM_LABEL.format("TESTABLE") + r"\s*(yes|no)", re.I)
_FM_FIELD = {
    k: re.compile(_FM_LABEL.format(k) + r"(.+)", re.I)
    for k in ("CONDITION", "CONSEQUENCE", "TESTABLE")}


def _failure_rows(out: str) -> list:
    """Her three fields, however she happened to label them.

    The old parser wanted all three on one physical line joined by two
    literal pipes. Measured against what a 3B actually writes: markdown
    bold on a label lost it (her house style -- and the bold only has to be
    on the SECOND field), three labelled lines lost it, dash separators
    lost it. Four maps went unparsed in one night and she set the work down.

    Read one-per-line first, then fall back to a block of labelled lines.
    """
    rows = []
    for ln in out.splitlines():
        m = _FM_ONE.search(ln)
        if m:
            rows.append({"condition": m.group(1).strip(" *_`~|;-")[:300],
                         "consequence": m.group(2).strip(" *_`~|;-")[:300],
                         "testable": m.group(3).strip().lower() == "yes",
                         "exp": None, "verdict": None})
    if rows:
        return rows
    # Three labelled lines with no separators at all -- the shape a model
    # reaches for when told "one per line" and given a three-field form.
    cur = {}
    for ln in out.splitlines():
        for key, rx in _FM_FIELD.items():
            m = rx.search(ln)
            if not m:
                continue
            val = m.group(1).strip(" *_`~|;-")
            if key == "CONDITION" and cur.get("condition"):
                cur = {}
            if key == "CONDITION":
                cur["condition"] = val[:300]
            elif key == "CONSEQUENCE":
                cur["consequence"] = val[:300]
            else:
                cur["testable"] = val.lower().startswith("y")
            if {"condition", "consequence", "testable"} <= set(cur):
                cur.update(exp=None, verdict=None)
                rows.append(cur)
                cur = {}
            break
    return rows


def _step_failure_map(brain, it) -> Optional[str]:
    p = (
        "My third layer, and the one that keeps this honest.\n\nC: "
        + str(it.get("c")) + "\n\nA: " + str(it["a"].get("text"))[:300]
        + "\nB: " + str(it["b"].get("text"))[:300] + "\n\n"
        "Under what conditions does C FAIL to hold both truths, and what is "
        "the immediate structural consequence of that failure? Analysing a "
        "failure is harder and worth more than analysing a success.\n\n"
        "Give me two or three, first person, one per line, exactly:\n"
        "CONDITION: <when it fails> | CONSEQUENCE: <what breaks> | "
        "TESTABLE: yes|no\n\n"
        "TESTABLE means I could settle it with a computation over my own "
        "recorded data. Say no when it is honestly no -- an untestable "
        "condition recorded as untestable is worth more to me than a "
        "testable one invented."
    )
    out = _ask(brain, p)
    if not out:
        return None
    rows = _failure_rows(out)
    if not rows:
        # AND SAY WHAT I WROTE. Four of these in one night (2026-09-03,
        # 04:20 to 05:24) left no trace of the text at all, so nobody could
        # see that the reply was fine and the parser was narrow.
        log.info("[FRICTION] my failure map came back unparseable; I would "
                 "rather have none than a made-up one. What I wrote: "
                 + " / ".join(_l.strip() for _l in out.splitlines()
                              if _l.strip())[:300])
        return None
    it["failure_map"] = rows[:4]
    n_t = sum(1 for r in it["failure_map"] if r["testable"])
    log.info(f"[FRICTION] failure map: {len(it['failure_map'])} conditions, "
             f"{n_t} testable, {len(it['failure_map']) - n_t} honestly not.")
    if n_t == 0:
        it["status"] = "retired"
        log.info("[FRICTION] nothing here my instruments can settle, so it "
                 "retires as thinking rather than evidence.")
    return "friction: failure map"


def _step_experiment(brain, it, runner: Optional[Callable]) -> Optional[str]:
    row = next((r for r in it["failure_map"]
                if r["testable"] and not r.get("exp")), None)
    if row is None:
        it["status"] = "retired"
        log.info("[FRICTION] every testable condition is answered; this one "
                 "retires, and stays on file. The journey stays whole.")
        return "friction: retired"
    if runner is None:
        # Asking for code I have no way to run spends a call for nothing.
        return None
    p = (
        "One failure condition from my own map, and I can settle it against "
        "my own recorded data.\n\nCondition: " + row["condition"]
        + "\nConsequence if it holds: " + row["consequence"]
        + "\n\nWrite a short Python computation over my own record that "
        "would show whether this condition occurs. Print the numbers. "
        "Output ONLY code, or exactly SKIP if my instruments cannot reach "
        "it after all."
    )
    code = _ask(brain, p, temp=0.4)
    if not code:
        return None
    if "```" in code:
        blocks = re.findall(r"```(?:[a-zA-Z]+)?\s*\n(.*?)```", code, re.S)
        code = (max(blocks, key=len).strip() if blocks else "\n".join(
            ln for ln in code.splitlines()
            if not ln.strip().startswith("```")).strip())
        if code.lower().startswith("python"):
            code = code[6:].lstrip()
    if not code or code.upper() == "SKIP" or "print" not in code:
        row["testable"] = False
        row["verdict"] = "my instruments could not reach it"
        log.info("[FRICTION] I could not build an honest computation for "
                 "that condition, so I mark it untestable rather than run "
                 "something that proves nothing.")
        return "friction: condition untestable"
    name = "friction_" + re.sub(r"\W+", "", it["id"])[:16]
    log.info(f"[FRICTION] I run a computation against my own failure map "
             f"({name}).")
    raw = str(runner(name, code) or "")
    row["exp"] = name
    row["verdict"] = raw[:500]
    ok = "SUCCESS" in raw[:200].upper()
    if ok:
        try:
            brain.affect.register_breakthrough()
        except Exception:  # noqa: BLE001
            pass
    log.info(f"[FRICTION] it returned: {raw[:160]}")
    return "friction: experiment"


# -------------------------------------------------------------------- work

def next_work(brain: Any, runner: Optional[Callable] = None) -> Optional[str]:
    """Advance exactly ONE step on ONE paradox: at most one model call.
    Returns a short line when the cycle was spent, else None."""
    if not _enabled():
        return None
    with _LOCK:
        d = _load()
        # Answered work leaves the queue before anything else looks at it.
        if _archive_settled(d):
            _save(d)
        if time.time() - float(d.get("last_work_ts") or 0.0) < _knob(
                "friction_min_interval_s", 900.0):
            return None
        it = next((x for x in d["items"] if _workable(x)), None)
        if it is None:
            return None
        # THE COOLDOWN BELONGS TO THE ATTEMPT, NOT THE SUCCESS.
        # It used to stamp only when a step returned something, so a step
        # my model kept mangling -- and it mangles formats nightly -- would
        # retry on every free cycle forever, each retry a fresh call on a
        # machine that spends its nights at 87 C. The attempt is what costs;
        # the attempt is what is counted.
        d["last_work_ts"] = time.time()
        out = None
        try:
            if not it.get("tension"):
                out = _step_tension(brain, it)
            elif any(it["lenses"][k] is None for k in LENS_ORDER):
                lens = next(k for k in LENS_ORDER if it["lenses"][k] is None)
                out = _step_lens(brain, it, lens)
            elif not (it["grants"]["a"] and it["grants"]["b"]):
                out = _step_grants(brain, it)
            elif not it.get("c"):
                out = _step_synthesis(brain, it)
            elif not it.get("failure_map"):
                out = _step_failure_map(brain, it)
            else:
                out = _step_experiment(brain, it, runner)
        except Exception as e:  # noqa: BLE001
            # Save even here: the attempt happened, and a mutation the step
            # made before it raised is part of my record either way.
            log.warning(f"[FRICTION] this step failed and is deferred: {e}")
            it["fails"] = int(it.get("fails") or 0) + 1
            _save(d)
            return None
        if out:
            it["worked_ts"].append(round(time.time(), 3))
            it["fails"] = 0                      # progress clears the count
        else:
            it["fails"] = int(it.get("fails") or 0) + 1
            cap = _knob("friction_max_attempts", 4)
            if it["fails"] >= cap:
                it["status"] = "stalled"
                log.info(f"[FRICTION] I have tried this one {cap} times and "
                         f"it will not come apart. I set it down rather than "
                         f"keep spending myself on it, and take up the next.")
        _save(d)
        return out
