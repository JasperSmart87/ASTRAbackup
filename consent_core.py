"""consent_core.py -- one small, general consent ledger, kept in each person's own folder.
(build 80, Wren for Jasper, 29 Nov 2026.  STAGED ONLY.)

Why: nothing ties a thing she wants from a person (a picture, later a voice sample, a story kept, a name shared)
to a plain "yes" from THAT person.  Until now consent was a checkbox that the operator ticks on /people.  This
module lets her ask in her own words, records her question and their answer exactly, and acts only on a clear yes
from the same person.  It knows nothing about pictures: a *scope* (see portrait_consent.py) says what is asked,
how her request is recognised, what to do on a yes, what to do on a withdrawal.

Where it lives:  <people dir>\\<person folder>\\consent.jsonl   (append-only; the folder people_folders.py already
keeps, named by person_id; build_all never touches this file).  State is FOLDED from the events, so it survives her
restarts (median life 21 minutes) with no extra state file.

Events (one JSON object per line, all carry scope + at):
  offer       the fact "you could ask" was put to her (so it is not repeated every turn)
  request     HER question, recorded after she said it: rid, exact question, channel, expires_at
  answer      the person's reply to it: rid, answer yes|no|unclear, exact text, speaker_how, tier, classifier
  answer_unconfirmed / answer_ignored   a reply that cannot count (who spoke is not confirmed / not addressed to her);
              no text is stored for these
  outcome     what the scope then did, honestly: captured / face_not_found / ... / declined / expired
  withdrawal  they asked for it to be deleted; what was deleted
  brought_up  they raised it themselves, which lifts a cooldown (she still asks, in her own words)
  expired     a request nobody answered in time

Rules that hold for every scope:
  * No guessing.  unclear is never read as yes; a conflict between the rule and the model is unclear.
  * A yes counts only from the SAME person (alias/rename safe), whose identity is confirmed (sight, voice, account, or
    saying so in that very message -- not "introduced themselves earlier"), and who is talking TO HER.
  * A no is respected (long cooldown); "not right now" is a soft no (short cooldown); they can lift it by raising it.
  * Off = identical to before: every public entry point returns None/'' at once, writes and imports nothing.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

LEDGER = "consent.jsonl"
_LOCK = threading.RLock()
_ALLOWED_KINDS = ("person", "discord", "")     # never an agent, my system, or myself
ANSWER_CHARS = 600                              # their exact words are kept to this length
QUESTION_CHARS = 400

# ----------------------------------------------------------------------------- scopes


@dataclass(frozen=True)
class Scope:
    """What is being asked.  Everything scope-specific is data or a callback here."""
    name: str
    label: str                                   # "picture"
    switch: str                                  # env var; "1"/"on" = on, "shadow" = log only, else off
    ask_re: "re.Pattern"                         # her request: matched per sentence (needs a '?' too)
    withdraw_re: "re.Pattern"                    # their withdrawal
    bring_up_re: "re.Pattern"                    # they raise it themselves (lifts a cooldown)
    on_granted: Optional[Callable[..., Dict[str, Any]]] = None     # (person, answer_ev, env, now) -> outcome dict
    on_withdraw: Optional[Callable[..., Dict[str, Any]]] = None    # (person, env, now) -> {'deleted': [...]}
    fact_offer: Optional[Callable[..., str]] = None                # (name, brought_up, channel) -> one short line
    fact_outcome: Optional[Callable[..., str]] = None              # (kind, name, detail) -> one short line
    expire_s: float = 1800.0                     # a request nobody answers in this time expires
    max_answer_turns: int = 3                    # unclear replies before the request is closed
    no_days: float = 90.0                        # hard no: do not offer again for this long
    soft_no_hours: float = 24.0                  # "not right now"
    unclear_hours: float = 6.0                   # closed as unclear: wait before offering again
    expired_hours: float = 24.0
    withdrawn_days: float = 365.0
    offer_gap_hours: float = 12.0                # never offer the same scope more often than this
    max_offers: int = 6                          # lifetime offers without being brought up
    min_turns_before_offer: int = 2              # their turns this process has seen, so a hello is not met with a form
    retry_s: float = 900.0                       # a yes whose action failed (face not found) may retry this long
    confirm_re: Optional["re.Pattern"] = None    # a following sentence that asks for the go-ahead ("Would that be okay?")
    meta: Dict[str, Any] = field(default_factory=dict)


SCOPES: Dict[str, Scope] = {}


def register(scope: Scope) -> Scope:
    SCOPES[scope.name] = scope
    return scope


def mode(scope: Scope) -> str:
    v = os.environ.get(scope.switch, "0").strip().lower()
    if v in ("1", "on", "yes", "true"):
        return "on"
    if v == "shadow":
        return "shadow"
    return "off"


# ----------------------------------------------------------------------------- people and the ledger folder


def _people_mod():
    import people_folders as pf  # noqa: PLC0415
    return pf


def find_person(name: Any) -> Optional[Dict[str, Any]]:
    """{'key','fid','dir','person_id','kind','names'} for the person a name (or alias) belongs to, else None.
    Reads the store only; never writes.  An alias or rename stub resolves to the main entry."""
    given = " ".join(str(name or "").split())
    if not given:
        return None
    pf = _people_mod()
    try:
        book = pf.load_store()
    except (OSError, ValueError):
        return None
    hit = ""
    for k, e in book.items():
        if not isinstance(e, dict):
            continue
        if k.casefold() == given.casefold() or given.casefold() in [str(a).casefold() for a in (e.get("aliases") or [])]:
            hit = k
            break
    if not hit:
        return None
    key = pf._primary(book, hit)
    entry = book.get(key)
    if not pf.is_person(key, entry):
        return None
    kind = str(entry.get("kind") or "person")
    if kind not in _ALLOWED_KINDS and kind != "person":
        return None
    fid = pf.folder_id(key, entry)
    names = [key] + [k for k, e in book.items() if isinstance(e, dict) and (e.get("same_as") == key or e.get("renamed_to") == key)]
    names += [str(a) for a in (entry.get("aliases") or [])]
    return {"key": key, "fid": fid, "dir": os.path.join(pf.people_dir(), fid), "person_id": str(entry.get("person_id") or ""),
            "kind": kind, "names": list(dict.fromkeys(names))}


def same_person(a: Any, b: Any) -> bool:
    pa, pb = find_person(a), find_person(b)
    return bool(pa and pb and pa["fid"] == pb["fid"])


def ensure_person_id(person: Dict[str, Any]) -> Dict[str, Any]:
    """The folder is named by person_id.  An entry that has none is stamped once (what person_memory.migrate does for
    everyone), so a rename can never strand the ledger.  Returns the refreshed person."""
    if person.get("person_id"):
        return person
    import people  # noqa: PLC0415
    with people._LOCK:
        d = people._load()
        e = d.get(person["key"])
        if not isinstance(e, dict):
            return person
        e.setdefault("person_id", str(uuid.uuid4()))
        people._save(d)
    return find_person(person["key"]) or person


def _ledger_path(person: Dict[str, Any]) -> str:
    return os.path.join(person["dir"], LEDGER)


def events(person: Dict[str, Any], scope: Optional[str] = None) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        with io.open(_ledger_path(person), "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue                    # one torn line never hides the rest
                if isinstance(r, dict) and (scope is None or r.get("scope") == scope):
                    rows.append(r)
    except OSError:
        pass
    return rows


def append(person: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    person = ensure_person_id(person) if not person.get("person_id") else person
    row = dict(row)
    row.setdefault("at", time.time())
    row.setdefault("person_id", person.get("person_id") or "")
    with _LOCK:
        os.makedirs(person["dir"], exist_ok=True)
        with io.open(_ledger_path(person), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


# ----------------------------------------------------------------------------- folding the ledger into a state


def fold(evs: List[Dict[str, Any]], scope: Scope, now: Optional[float] = None) -> Dict[str, Any]:
    """The whole state of one scope for one person, from its events.  Pure."""
    now = time.time() if now is None else now
    st: Dict[str, Any] = {
        "status": "none", "pending": None, "has_result": False, "granted_at": None, "granted_rid": None,
        "awaiting_action": False, "cooldown_until": 0.0, "cooldown_why": "", "last_offer_at": 0.0, "offers": 0,
        "asks": 0, "unclear": 0, "last_request": None, "last_answer": None, "last_outcome": None,
        "brought_up_at": 0.0, "withdrawn_at": None,
    }
    for ev in evs:
        if ev.get("scope") != scope.name:
            continue
        kind, at = ev.get("ev"), float(ev.get("at") or 0)
        if kind == "offer":
            st["last_offer_at"] = at
            st["offers"] += 1
        elif kind == "request":
            st["pending"] = ev
            st["last_request"] = ev
            st["asks"] += 1
            st["unclear"] = 0
        elif kind == "answer":
            st["last_answer"] = ev
            p = st["pending"]
            if p is not None and ev.get("rid") != p.get("rid"):
                continue
            a = ev.get("answer")
            if a == "yes" and ev.get("counted", True):
                st.update(status="granted", pending=None, granted_at=at, granted_rid=ev.get("rid"), awaiting_action=True,
                          cooldown_until=0.0, cooldown_why="")
            elif a == "no":
                hours = scope.soft_no_hours if ev.get("soft") else scope.no_days * 24.0
                st.update(status="declined_soft" if ev.get("soft") else "declined", pending=None,
                          cooldown_until=at + hours * 3600.0, cooldown_why="soft no" if ev.get("soft") else "no")
            elif a == "unclear":
                st["unclear"] += 1
                if st["unclear"] >= scope.max_answer_turns:
                    st.update(status="unclear", pending=None, cooldown_until=at + scope.unclear_hours * 3600.0,
                              cooldown_why="unclear")
        elif kind == "outcome":
            st["last_outcome"] = ev
            if ev.get("outcome") == "captured" or ev.get("success") is True:
                st.update(status="granted_done", has_result=True, awaiting_action=False)
            elif ev.get("outcome") in ("shadow",):
                st["awaiting_action"] = False
        elif kind == "expired":
            st.update(status="expired", pending=None, cooldown_until=at + scope.expired_hours * 3600.0, cooldown_why="expired")
        elif kind == "withdrawal":
            st.update(status="withdrawn", pending=None, has_result=False, awaiting_action=False, withdrawn_at=at,
                      cooldown_until=at + scope.withdrawn_days * 86400.0, cooldown_why="withdrawn")
        elif kind == "brought_up":
            st["brought_up_at"] = at
            st["last_offer_at"] = 0.0
            st["cooldown_until"] = 0.0
            st["cooldown_why"] = ""
            st["offers"] = 0                      # they raised it: the lifetime offer count starts again
    p = st["pending"]
    if p is not None and now > float(p.get("expires_at") or 0):
        st["pending_expired"] = p
        st.update(pending=None)
        if st["status"] not in ("granted", "granted_done"):
            st.update(status="expired", cooldown_until=max(st["cooldown_until"], float(p.get("expires_at") or 0) + scope.expired_hours * 3600.0),
                      cooldown_why="expired")
    if st["awaiting_action"] and st["granted_at"] and now - st["granted_at"] > scope.retry_s:
        st["action_window_closed"] = True
        st["awaiting_action"] = False
        st["status"] = "granted_unfulfilled"
    return st


def may_offer(st: Dict[str, Any], scope: Scope, now: Optional[float] = None) -> Tuple[bool, str]:
    now = time.time() if now is None else now
    if st["pending"] is not None:
        return False, "a request is already open"
    if st["has_result"]:
        return False, "already done"
    if st["awaiting_action"]:
        return False, "a yes is waiting to be carried out"
    if now < st["cooldown_until"]:
        return False, "cooling down (" + (st["cooldown_why"] or "?") + ")"
    if st["last_offer_at"] and now - st["last_offer_at"] < scope.offer_gap_hours * 3600.0:
        return False, "offered recently"
    if st["offers"] >= scope.max_offers:
        return False, "offered enough times"
    return True, ""


# ----------------------------------------------------------------------------- who is speaking: how sure


def speaker_tier(how: Any, channel: str = "web") -> str:
    """strong: a face matched in frame, a voice match, or a Discord account.  medium: they said who they are in
    this very message / the request named them.  weak: anything carried over (introduced earlier, last seen N s ago,
    the owner's window).  none: could not tell.  Only strong and medium can give consent."""
    h = " ".join(str(how or "").lower().split())
    if channel == "discord" and ("on discord" in h or h.startswith("discord") or not h):
        return "strong"
    if not h or "could not tell" in h or h in ("not identified", "unknown"):
        return "none"
    if "not in frame" in h or "earlier" in h or "last seen" in h or "owner" in h:
        return "weak"
    if "by voice" in h:
        return "strong"
    if "by sight" in h:
        return "strong"
    if h.startswith("assumed"):
        return "weak"
    if any(s in h for s in ("introduced themselves", "said so", "explicit speaker", "explicit bracketed")):
        return "medium"
    return "weak"


def tier_ok(tier: str) -> bool:
    return tier in ("strong", "medium")


# ----------------------------------------------------------------------------- the answer classifier

_APOS = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


def _norm(text: Any) -> str:
    t = str(text or "").translate(_APOS).lower()
    t = re.sub(r"\b(dont|do not|doesnt|isnt|wont|cant|wouldnt|shouldnt)\b", lambda m: {
        "dont": "don't", "do not": "don't", "doesnt": "doesn't", "isnt": "isn't", "wont": "won't", "cant": "can't",
        "wouldnt": "wouldn't", "shouldnt": "shouldn't"}[m.group(1)], t)
    t = re.sub(r"[^\w'?!.,;:\- ]+", " ", t)
    return " ".join(t.split())


# idioms that LOOK negative and mean "yes, fine"; replaced by one token before anything is counted
_YES_IDIOMS = re.compile(
    r"\b(?:i\s+(?:really\s+)?don't\s+mind(?:\s+at\s+all)?|don't\s+mind(?:\s+at\s+all)?|wouldn't\s+mind|not\s+a\s+problem|no\s+problem|"
    r"no\s+worries|no\s+objection|nothing\s+against|why\s+not|can't\s+see\s+why\s+not|don't\s+see\s+why\s+not|"
    r"i\s+don't\s+see\s+(?:a|any)\s+problem|not\s+at\s+all)\b")
_YES_TOKEN = " yesidiom "
_YES_CORE = re.compile(
    r"\b(?:yesidiom|yes|yeah|yep|yup|yea|sure|surely|of\s+course|ok|okay|alright|all\s+right|go\s+ahead|go\s+for\s+it|please\s+do|"
    r"do\s+it|fine|that's\s+fine|that\s+is\s+fine|that's\s+ok(?:ay)?|sounds\s+good|you\s+may(?!\s+not)|you\s+can(?!'|not)|happy\s+to|"
    r"by\s+all\s+means|absolutely|definitely|certainly|i'd\s+love\s+(?:to|that)|i\s+would\s+love|go\s+on|be\s+my\s+guest|"
    r"that\s+would\s+be\s+(?:fine|nice|great|lovely|good)|i'm\s+(?:ok|okay|fine|happy)\s+with\s+(?:that|it)|permission\s+granted)\b")
# "absolutely not", "of course not": the agreement word is negated, so it is a refusal, not a yes
_NEG_YES_WORD = re.compile(r"\b(?:absolutely|definitely|certainly|of\s+course|surely|probably|really)\s+not\b")
_NO_HARD = re.compile(
    r"(?:^|[\s,;.!?])(?:no|nope|nah|never)\b|\bno\s+thanks\b|\bno\s+thank\s+you\b|\brather\s+not\b|\bi'd\s+prefer\s+not\b|"
    r"\bprefer\s+not\s+to\b|\bi'd\s+rather\s+you\s+didn't\b|\bi\s+don't\s+want\b|\bdon't\s+(?:take|photograph|snap|record|keep|save)\b|"
    r"\bplease\s+don't\b|\bdo\s+not\b|\bi\s+decline\b|\bdecline\b|\bmaybe\s+not\b|\bbetter\s+not\b|\bi'd\s+say\s+no\b|"
    r"\bi'm\s+not\s+(?:comfortable|ok|okay|happy|keen|ready)\b|\bnot\s+(?:comfortable|happy)\b|"
    r"\bnot\s+really\b|\bnot\s+a\s+fan\b|\bi\s+(?:would|'d)\s+not\b|\bi\s+won't\b|\bi\s+refuse\b|\bno\s+way\b|\bnot\s+a\s+chance\b|"
    r"\bnot\s+happening\b|\bi\s+don't\s+think\s+so\b|\byou\s+(?:can't|cannot|may\s+not|shouldn't|mustn't)\b|\bdon't\b\s*$|"
    r"\b(?:absolutely|definitely|certainly|of\s+course|surely|probably|really)\s+not\b")
_NO_SOFT = re.compile(
    r"\bnot\s+(?:right\s+now|just\s+now|now|today|yet|this\s+time|at\s+the\s+moment|tonight|just\s+yet)\b|\bmaybe\s+later\b|"
    r"\banother\s+time\b|\bsome\s+other\s+time\b|\bask\s+me\s+(?:again\s+)?later\b|\bnot\s+at\s+the\s+moment\b|\bnot\s+this\s+time\b")
_NOT_SURE = re.compile(r"\b(?:not\s+sure|unsure|i\s+don't\s+know|dunno|i'm\s+not\s+certain|can't\s+decide|let\s+me\s+think|hmm+)\b")
_CONDITION = re.compile(
    r"\b(?:but|however|as\s+long\s+as|provided|if\s+you\s+(?:promise|don't|won't|delete|only)|only\s+if|unless|on\s+condition|"
    r"just\s+don't|so\s+long\s+as|though|although|except)\b")
_QUESTION_BACK = re.compile(
    r"\b(?:what\s+(?:for|is|will|would|are)|what's|why|how\s+(?:long|will|would)|who\s+(?:will|would|sees|gets)|where\s+(?:will|would)|"
    r"will\s+it|will\s+you|would\s+it|do\s+you\s+(?:keep|save|store)|what\s+do\s+you|who\s+gets)\b")
# "no" that continues into an explicit permission:  "no, go ahead"  "no no, it's fine"  "no, please do"
_NO_THEN_YES = re.compile(
    r"^(?:no|nope|nah)[ ,.!-]+(?:(?:no|nope|nah)[ ,.!-]+)*(?:go\s+ahead|go\s+on|please\s+do|do\s+it|it's\s+fine|it's\s+ok(?:ay)?|that's\s+fine|"
    r"that's\s+ok(?:ay)?|sure|of\s+course|you\s+can(?!'|not)|you\s+may(?!\s+not)|yesidiom|fine|ok(?:ay)?|"
    r"be\s+my\s+guest|go\s+for\s+it|take\s+it|take\s+one)\b")
# negation before an agreement word:  "not fine", "not ok", "isn't fine", "wouldn't be ok"
_NEG_BEFORE_YES = re.compile(
    r"\b(?:not|isn't|wouldn't\s+be|won't\s+be|wasn't|aren't|never)\s+(?:really\s+|quite\s+|that\s+|very\s+)?"
    r"(?:fine|ok|okay|alright|good|great|happy|keen|comfortable|a\s+good\s+idea)\b")
_MIND_Q = re.compile(r"\b(?:mind|object|against)\b")


def classify_rule(text: Any, question: Any = "") -> Dict[str, Any]:
    """Negation-safe rule judgement: {'answer': yes|no|unclear, 'soft': bool, 'why': str}.
    Conservative on purpose: when it cannot tell, it says unclear -- and unclear means 'ask again later, never assume'.
    Order: (1) a "do you mind?" question flips a bare answer; (2) "no, go ahead" is a yes; (3) a negated agreement
    ("not ok") or an agreement word that is itself negated ("absolutely not") is a no; (4) "not now / later" is a soft no;
    (5) any other refusal is a no, unless a yes sits beside it (then unclear); (6) unsure, a condition, or a question
    back is unclear; (7) a plain agreement is yes."""
    raw = _norm(text)
    if not raw:
        return {"answer": "unclear", "soft": False, "why": "empty"}
    q = _norm(question)
    if _MIND_Q.search(q):
        if re.fullmatch(r"(?:no|nope|nah|not\s+at\s+all|not\s+really|of\s+course\s+not|certainly\s+not|i\s+don't|i\s+don't\s+mind)[ .,!]*", raw):
            return {"answer": "yes", "soft": False, "why": "answer to 'do you mind?'"}
        if re.fullmatch(r"(?:yes|yeah|yep|yup|i\s+do|i\s+do\s+mind|i\s+mind)[ .,!]*", raw):
            return {"answer": "unclear", "soft": False, "why": "bare yes to 'do you mind?' is ambiguous"}
        if re.search(r"\bi\s+(?:do\s+)?mind\b", raw) and not re.search(r"\bdon't\s+mind\b", raw):
            return {"answer": "no", "soft": False, "why": "they mind"}
    t = _YES_IDIOMS.sub(_YES_TOKEN, raw)
    t = " ".join(t.split())
    if _NO_THEN_YES.match(t) and not _NEG_BEFORE_YES.search(t):
        return {"answer": "yes", "soft": False, "why": "no, then an explicit permission"}
    neg_word = bool(_NEG_YES_WORD.search(t))
    t_yes = _NEG_YES_WORD.sub(" ", _NEG_BEFORE_YES.sub(" ", t))
    yes_core = bool(_YES_CORE.search(t_yes))
    if _NOT_SURE.search(t) and not _NO_HARD.search(t):
        return {"answer": "unclear", "soft": False, "why": "not sure"}
    if _NEG_BEFORE_YES.search(t):
        return {"answer": "no", "soft": False, "why": "negated agreement (not ok / not fine)"}
    if _NO_SOFT.search(t):
        return {"answer": "no", "soft": True, "why": "postponed (not now / later)"}
    hard = bool(_NO_HARD.search(t))
    if hard:
        if yes_core and not neg_word:
            return {"answer": "unclear", "soft": False, "why": "both a yes and a no in the reply"}
        return {"answer": "no", "soft": False, "why": "a refusal"}
    if _NOT_SURE.search(t):
        return {"answer": "unclear", "soft": False, "why": "not sure"}
    if yes_core:
        if _CONDITION.search(t):
            return {"answer": "unclear", "soft": False, "why": "a yes with a condition"}
        if "?" in t or _QUESTION_BACK.search(t):
            return {"answer": "unclear", "soft": False, "why": "a yes that also asks something"}
        return {"answer": "yes", "soft": False, "why": "agreement"}
    if "?" in t or _QUESTION_BACK.search(t):
        return {"answer": "unclear", "soft": False, "why": "a question back"}
    return {"answer": "unclear", "soft": False, "why": "no clear yes or no"}


MODEL_SYSTEM = ("You judge ONE reply to a request. Answer with exactly one word: YES, NO or UNCLEAR. "
                "YES only if the reply plainly allows what was asked, with no condition. NO if it refuses or postpones. "
                "UNCLEAR if it is conditional, a question, off topic, joking, or you are not sure. [TokenLim=4]")
MODEL_TOKENS = 4


def model_prompt(question: str, reply: str) -> str:
    return ("Request: " + " ".join(str(question or "").split())[:QUESTION_CHARS] + "\nReply: "
            + " ".join(str(reply or "").split())[:ANSWER_CHARS] + "\nOne word (YES, NO or UNCLEAR):")


def classify_model(llm: Callable[..., str], question: str, reply: str) -> Optional[str]:
    """YES/NO/UNCLEAR from her model with a tight tagged prompt, or None if it gave nothing usable or failed."""
    try:
        raw = llm(model_prompt(question, reply), MODEL_SYSTEM, MODEL_TOKENS)
    except Exception:  # noqa: BLE001
        return None
    m = re.match(r"\s*\W*(yes|no|unclear)\b", str(raw or "").lower())
    return m.group(1) if m else None


def classify(text: Any, question: Any = "", llm: Optional[Callable[..., str]] = None) -> Dict[str, Any]:
    """The final judgement.  Rule is primary and conservative.  The model may only (a) agree, (b) turn a rule
    'unclear' into a yes when the reply holds no negation at all and no question, or (c) turn it into a no.
    Any disagreement between rule and model is unclear."""
    rule = classify_rule(text, question)
    out = {"answer": rule["answer"], "soft": bool(rule.get("soft")), "rule": rule["answer"], "model": None, "how": "rule: " + rule["why"]}
    if llm is None:
        return out
    # a clear rule answer needs no model; the model is a second opinion only when the rule is unsure, or says yes
    if rule["answer"] == "no":
        return out                                  # a no is respected without a second opinion
    model = classify_model(llm, str(question or ""), str(text or ""))
    out["model"] = model
    if model is None:
        if rule["answer"] == "yes":
            out["how"] += "; model gave nothing"
        return out
    if rule["answer"] == "yes":
        if model == "yes":
            out["how"] += "; model agrees"
        else:
            out.update(answer="unclear", how="rule yes but model " + model + ": conflict, so unclear")
        return out
    # rule unclear
    nt = _norm(text)
    if model == "yes":
        if not _NO_HARD.search(nt) and not _NO_SOFT.search(nt) and not _NEG_BEFORE_YES.search(nt) and not _CONDITION.search(nt) \
                and "?" not in nt and not _NOT_SURE.search(nt):
            out.update(answer="yes", how="model yes, rule unsure, no negation or condition in the reply")
        else:
            out["how"] += "; model yes but the reply holds a negation, condition or question: unclear"
    elif model == "no":
        out.update(answer="no", soft=bool(_NO_SOFT.search(nt)), how="model no, rule unsure")
    else:
        out["how"] += "; model unclear"
    return out


# ----------------------------------------------------------------------------- her request, and a withdrawal


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def sentences(text: Any) -> List[str]:
    return [s.strip() for s in _SENT_SPLIT.split(str(text or "")) if s and s.strip()]


def detect_request(reply: Any, scope: Scope) -> str:
    """The sentence(s) of HER reply that ask for this scope's permission, or ''.  A request needs a question mark
    in the same sentence (a statement of intent is not a request).  No wording is prescribed: any sentence that
    matches scope.ask_re and asks is a request."""
    asks: List[str] = []
    sents = sentences(reply)
    for i, s in enumerate(sents):
        if not scope.ask_re.search(s):
            continue
        if "?" in s:
            asks.append(s)
        elif scope.confirm_re is not None and i + 1 < len(sents) and "?" in sents[i + 1] and scope.confirm_re.search(sents[i + 1]):
            asks.extend([s, sents[i + 1]])          # "I'd like to take a photo of you. Would that be okay?"
    return " ".join(dict.fromkeys(asks))[:QUESTION_CHARS]


_NEG_NEAR = re.compile(r"\b(?:don't|do not|doesn't|never|not|no\s+need\s+to|wouldn't|won't|please\s+don't|shouldn't|can't|cannot)\b")
_PAST_Q = re.compile(r"^(?:did|have|has|had|why|was|were|when|who|how\s+come)\b")


def detect_withdrawal(text: Any, scope: Scope) -> bool:
    """True when the person asks for what was given to be taken back.  Negation-safe: "please don't delete my
    picture" and "did you delete my picture?" are not withdrawals."""
    t = _norm(text)
    if not t:
        return False
    for s in re.split(r"(?<=[.!?])\s+|;", t):
        s = s.strip()
        m = scope.withdraw_re.search(s)
        if not m:
            continue
        if _PAST_Q.match(s):
            continue
        before = s[:m.start()]
        window = " ".join(before.split()[-4:])
        if _NEG_NEAR.search(window) and not re.search(r"(?:don't|do not)\s+want\b", window):
            continue
        return True
    return False


def target_of(ask: str, speaker: str, known_names: List[str]) -> str:
    """Who a request is for: the speaker, unless the sentence names exactly one OTHER known person."""
    low = " " + _norm(ask) + " "
    named = []
    sp = find_person(speaker)
    for n in known_names:
        n = str(n or "").strip()
        if len(n) < 2 or n.casefold() in ("astra", "me", "you", "i"):
            continue
        if re.search(r"(?<![\w'])" + re.escape(n.casefold()) + r"(?![\w'])", low):
            p = find_person(n)
            if p and (not sp or p["fid"] != sp["fid"]) and p["key"] not in [x["key"] for x in named]:
                named.append(p)
    return named[0]["key"] if len(named) == 1 else speaker


# ----------------------------------------------------------------------------- the turn: inbound and reply


_TURNS: Dict[str, int] = {}                 # person fid -> how many of their turns this process has seen


def _ev(_kind: str, scope: Scope, **kw: Any) -> Dict[str, Any]:
    d = {"ev": _kind, "scope": scope.name}
    d.update(kw)
    return d


def process_inbound(scope: Scope, *, speaker: Any, text: Any, how: Any = "", channel: str = "web",
                    addressed: Optional[str] = None, llm: Optional[Callable[..., str]] = None,
                    env: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """One incoming line from `speaker`.  Returns {'fact': str|None, 'events': [...], 'state': {...}} or None when
    the scope is off / the speaker is nobody she could hold consent from.  Never raises."""
    try:
        return _inbound(scope, speaker, text, how, channel, addressed, llm, env or {}, time.time() if now is None else now)
    except Exception as exc:  # noqa: BLE001
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("CONSENT").warning(f"[CONSENT] inbound skipped: {type(exc).__name__}: {str(exc)[:120]}")
        except Exception:  # noqa: BLE001
            pass
        return None


def _inbound(scope, speaker, text, how, channel, addressed, llm, env, now):
    m = mode(scope)
    if m == "off" or not str(speaker or "").strip():
        return None
    person = find_person(speaker)
    if person is None:
        return None
    _TURNS[person["fid"]] = _TURNS.get(person["fid"], 0) + 1
    out: Dict[str, Any] = {"fact": None, "events": [], "state": None, "mode": m}
    evs = events(person, scope.name)
    st = fold(evs, scope, now)
    tier = speaker_tier(how, channel)
    own = addressed in (None, "", "me", "Astra", "astra")
    text_s = " ".join(str(text or "").split())

    def emit(row):
        row.setdefault("at", now)
        written = append(person, row)
        out["events"].append(written)
        return written

    # 0. a request nobody answered in time is closed, once, on the record
    if st.get("pending_expired") is not None and st["status"] == "expired":
        last = st["pending_expired"]
        if not any(e.get("ev") == "expired" and e.get("rid") == last.get("rid") for e in evs):
            emit(_ev("expired", scope, rid=last.get("rid")))
            emit(_ev("outcome", scope, rid=last.get("rid"), outcome="expired", success=False))
            evs = events(person, scope.name)
            st = fold(evs, scope, now)

    # 1. a withdrawal beats everything: they asked for it back
    if (st["has_result"] or st["awaiting_action"] or st["status"] in ("granted", "granted_done", "granted_unfulfilled")) \
            and own and detect_withdrawal(text_s, scope):
        if not tier_ok(tier):
            emit(_ev("answer_unconfirmed", scope, kind="withdrawal", channel=channel, speaker_how=str(how)[:120], tier=tier))
            out["fact"] = _fo(scope, "identity_unconfirmed", person, {"what": "a request to delete it"})
        else:
            res = scope.on_withdraw(person, env, now) if scope.on_withdraw else {"deleted": []}
            emit(_ev("withdrawal", scope, text=text_s[:ANSWER_CHARS], channel=channel, speaker_how=str(how)[:120], tier=tier,
                     deleted=res.get("deleted", []), failed=res.get("failed", [])))
            out["fact"] = _fo(scope, "withdrawn", person, res)
        out["state"] = fold(events(person, scope.name), scope, now)
        return out

    # 2. an open request: is this its answer?
    if st["pending"] is not None:
        req = st["pending"]
        if not own:
            emit(_ev("answer_ignored", scope, rid=req.get("rid"), reason="not addressed to her", channel=channel))
        elif not tier_ok(tier):
            emit(_ev("answer_unconfirmed", scope, rid=req.get("rid"), channel=channel, speaker_how=str(how)[:120], tier=tier))
            out["fact"] = _fo(scope, "identity_unconfirmed", person, {"what": "an answer"})
        else:
            cls = classify(text_s, req.get("question", ""), llm)
            ans = emit(_ev("answer", scope, rid=req.get("rid"), answer=cls["answer"], soft=cls.get("soft", False),
                           question=req.get("question"), text=text_s[:ANSWER_CHARS], channel=channel, speaker_how=str(how)[:120],
                           tier=tier, classifier={"rule": cls["rule"], "model": cls["model"], "how": cls["how"]}, counted=True))
            if cls["answer"] == "yes":
                if m == "shadow":
                    emit(_ev("outcome", scope, rid=req.get("rid"), outcome="shadow", success=False, detail="shadow mode: nothing carried out"))
                else:
                    res = _carry_out(scope, person, ans, env, now)
                    emit(_ev("outcome", scope, rid=req.get("rid"), **res))
                    out["fact"] = _fo(scope, res["outcome"], person, res)
            elif cls["answer"] == "no":
                emit(_ev("outcome", scope, rid=req.get("rid"), outcome="declined", success=False, soft=bool(cls.get("soft"))))
                out["fact"] = _fo(scope, "declined_soft" if cls.get("soft") else "declined", person, {})
            else:
                n_after = fold(events(person, scope.name), scope, now)["unclear"]
                if n_after >= scope.max_answer_turns:
                    emit(_ev("outcome", scope, rid=req.get("rid"), outcome="unclear_closed", success=False))
                out["fact"] = _fo(scope, "unclear", person, {})
            if m == "shadow":
                out["fact"] = None
        out["state"] = fold(events(person, scope.name), scope, now)
        return out

    # 3. a yes that could not be carried out yet (face not in view): try again while the window is open
    if st["awaiting_action"] and m == "on" and tier_ok(tier) and own:
        last_yes = next((e for e in reversed(evs) if e.get("ev") == "answer" and e.get("rid") == st["granted_rid"]), None)
        if last_yes is not None:
            res = _carry_out(scope, person, last_yes, env, now)
            emit(_ev("outcome", scope, rid=st["granted_rid"], retry=True, **res))
            out["fact"] = _fo(scope, res["outcome"], person, res)
            out["state"] = fold(events(person, scope.name), scope, now)
            return out

    # 4. they raise it themselves: that lifts a cooldown (it never counts as the yes; she still asks)
    brought = False
    if own and now < st["cooldown_until"] and scope.bring_up_re.search(_norm(text_s)) and not detect_withdrawal(text_s, scope):
        emit(_ev("brought_up", scope, channel=channel, speaker_how=str(how)[:120]))
        evs = events(person, scope.name)
        st = fold(evs, scope, now)
        brought = True
    elif own and st["status"] in ("none", "expired", "unclear", "declined_soft") and scope.bring_up_re.search(_norm(text_s)):
        brought = True

    # 5. offer her the fact, only when it is a good time, and only once in a while
    if m == "on" and own:
        ok, why = may_offer(st, scope, now)
        if ok and (brought or _TURNS[person["fid"]] >= scope.min_turns_before_offer) and tier_ok(tier):
            emit(_ev("offer", scope, channel=channel, brought_up=brought))
            out["fact"] = scope.fact_offer(person["key"], brought, channel) if scope.fact_offer else None
    out["state"] = fold(events(person, scope.name), scope, now)
    return out


def _carry_out(scope, person, answer_ev, env, now) -> Dict[str, Any]:
    try:
        res = scope.on_granted(person, answer_ev, env, now) if scope.on_granted else {"outcome": "no_action", "success": False}
    except Exception as exc:  # noqa: BLE001
        res = {"outcome": "error", "success": False, "detail": type(exc).__name__ + ": " + str(exc)[:100]}
    res = dict(res)
    res.setdefault("outcome", "error")
    res.setdefault("success", res["outcome"] == "captured")
    return res


def _fo(scope: Scope, kind: str, person: Dict[str, Any], detail: Dict[str, Any]) -> Optional[str]:
    return scope.fact_outcome(kind, person["key"], detail) if scope.fact_outcome else None


def process_reply(scope: Scope, *, speaker: Any, reply: Any, channel: str = "web", how: Any = "",
                  known_names: Optional[List[str]] = None, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """After she has answered: if her reply asks the scope's permission, record the question as a pending request
    for the right person.  Returns the request event or None.  Never raises."""
    try:
        now = time.time() if now is None else now
        m = mode(scope)
        if m == "off" or not str(speaker or "").strip():
            return None
        ask = detect_request(reply, scope)
        if not ask:
            return None
        target = target_of(ask, str(speaker), known_names or [])
        person = find_person(target)
        if person is None:
            return None
        st = fold(events(person, scope.name), scope, now)
        if st["pending"] is not None or st["has_result"] or st["awaiting_action"]:
            return None                       # one open question at a time; nothing to ask when it is already done
        in_cooldown = now < st["cooldown_until"]
        rid = uuid.uuid4().hex[:12]
        return append(person, _ev("request", scope, rid=rid, question=ask, channel=channel,
                                  asked_how=str(how)[:120], to=person["key"], expires_at=now + scope.expire_s,
                                  in_cooldown=bool(in_cooldown), at=now))
    except Exception as exc:  # noqa: BLE001
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("CONSENT").warning(f"[CONSENT] reply skipped: {type(exc).__name__}: {str(exc)[:120]}")
        except Exception:  # noqa: BLE001
            pass
        return None


# ----------------------------------------------------------------------------- a view for the People page


def status_view(scope: Scope, name: Any, now: Optional[float] = None, history: int = 8) -> Dict[str, Any]:
    now = time.time() if now is None else now
    person = find_person(name)
    if person is None:
        return {"known": False}
    evs = events(person, scope.name)
    st = fold(evs, scope, now)
    labels = {"none": "never asked", "granted": "said yes, waiting to be done", "granted_done": "said yes; done",
              "granted_unfulfilled": "said yes; could not be done in time", "declined": "said no", "declined_soft": "not now",
              "unclear": "no clear answer", "expired": "asked; no answer in time", "withdrawn": "withdrawn; deleted"}
    status = st["status"]
    if st["pending"] is not None:
        status = "pending"
        labels["pending"] = "asked; waiting for their answer"
    keep = [e for e in evs if e.get("ev") in ("request", "answer", "outcome", "withdrawal", "expired", "brought_up", "answer_unconfirmed")]
    return {"known": True, "name": person["key"], "scope": scope.name, "status": status, "label": labels.get(status, status),
            "has_result": bool(st["has_result"]), "cooldown_until": st["cooldown_until"] or None,
            "cooldown_why": st["cooldown_why"] or None, "asks": st["asks"],
            "history": [{k: v for k, v in e.items() if k not in ("person_id",)} for e in keep[-history:]]}
