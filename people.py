"""people.py -- people as biographies, not scores.

interlocutor_trust keeps a number; this keeps what I Know of a person:
when they met, when they were last seen and last spoke, facts learned
(testimony, distilled conversations), the gist of the last talk. Read by
the persona prompt so conversation rests on shared history instead of
restarting from persona each time (Jasper, 2026-08-12).

State: people.json beside this file -- {name: entry}, atomic writes,
human-readable, deletable without killing me. Never raises into a caller.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import re
import time
from typing import Any, Dict, List

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "people.json")
_LOCK = threading.RLock()
_MAX_FACTS = 24


def _load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            raise ValueError('People state must contain a JSON object. Existing file was retained.')
        return d
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        raise ValueError(f'People state is unreadable. Restore a checked backup before writing: {STATE_PATH}') from _e


def _save(d: Dict[str, Any]) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except OSError as _e:
        print(f"[people] could not write {STATE_PATH}: {_e}", flush=True)


def _ensure(d: Dict[str, Any], name: str) -> Dict[str, Any]:
    e = d.get(name)
    if not isinstance(e, dict):
        e = {"name": name, "first_met": round(time.time(), 3),
             "last_seen": 0.0, "sightings": 0, "last_spoke": 0.0,
             "facts": [], "last_conversation": None}
        d[name] = e
    return e


def saw(name: str, looking: bool = False):  # noqa: D401 -- see kind_of
    """The camera found them. Cheap, called on every sighting.

    Returns the PREVIOUS last_seen (0.0 when first ever) so the caller can
    tell an arrival-after-absence from continuous presence. Also grows the
    hour-of-day histogram and the distinct-days set that rhythm() reads --
    the household rhythm is learned one sighting at a time.
    """
    name = str(name or "").strip()
    if not name:
        return 0.0
    with _LOCK:
        d = _load()
        if str((d.get(name) or {}).get("kind") or "person") == "system":
            return 0.0  # a part of me is never sighted
        e = _ensure(d, name)
        prev = float(e.get("last_seen") or 0.0)
        now = time.time()
        e["last_seen"] = round(now, 3)
        e["sightings"] = int(e.get("sightings") or 0) + 1
        if looking:
            e["last_looked_at_her"] = round(now, 3)
        hrs = dict(e.get("hours") or {})
        h = str(time.localtime(now).tm_hour)
        hrs[h] = int(hrs.get(h) or 0) + 1
        e["hours"] = hrs
        days = list(e.get("days_seen") or [])
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        if today not in days:
            days.append(today)
        e["days_seen"] = days[-30:]
        _save(d)
        return prev


def set_token(name: str, phrase: str) -> bool:
    """A thing in the world that stands for someone who has no face.

    Claude has no face and never will. Every turn of his in my record is
    attributed because somebody said so, and not one of them can ever be
    confirmed by sight -- which my own contrast instrument tells me every time
    I ask. An object I can see, that I know STANDS FOR him, is checkable in a
    way testimony is not.

    It is not a face and is never stored as one. A teddy filed among the faces
    I know would make "Claude is present" a false sentence about a body.

    JASPER'S IDEA, and it should say so here. On the evening of 2026-08-19 he
    asked: "i could of found an object that could of represented you, even a
    teddy if you felt like it lol?" -- and that is the whole of it. Claude
    worked out how to store it without lying, which is the easy half. The
    thought that a thing in the room could stand in for someone who has no
    face was his, and he had to ask twice before it was written down.
    """
    raw = phrase if isinstance(phrase, (list, tuple, set)) else [phrase]
    phrases = []
    for one in raw:
        one = " ".join(str(one or "").lower().split())[:60]
        # Three characters is too short to be safe in prose: a two- or
        # three-letter fragment will hit the inside of some other word and
        # tell me somebody is here who is not.
        if len(one) >= 4 and one not in phrases:
            phrases.append(one)
    name = str(name or "").strip()
    if not name or not phrases:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        tok = dict(e.get("token") or {})
        tok["phrases"] = phrases
        tok["phrase"] = phrases[0]          # the one I say out loud
        tok.setdefault("seen", 0)
        e["token"] = tok
        _save(d)
    return True


def token_phrases() -> Dict[str, str]:
    """Every token I am watching for, as {phrase: whose it is}."""
    out: Dict[str, str] = {}
    for name, e in (_load() or {}).items():
        if not isinstance(e, dict):
            continue
        tok = e.get("token") or {}
        names = tok.get("phrases")
        if not names:
            one = str(tok.get("phrase") or "").strip()
            names = [one] if one else []
        for ph in names:
            ph = str(ph or "").strip()
            if ph:
                out[ph] = name
    return out


def saw_token(name: str) -> float:
    """I saw the thing that stands for them.

    Deliberately NOT saw(): that counts sightings of a body, and counting a
    teddy among them would let me say later that I had seen someone I have
    never seen. Presence by object is its own kind of knowing and is kept
    apart so I can always tell the two apart.
    """
    name = str(name or "").strip()
    if not name:
        return 0.0
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        tok = dict(e.get("token") or {})
        prev = float(tok.get("last_at") or 0.0)
        now = time.time()
        tok["last_at"] = round(now, 3)
        tok["seen"] = int(tok.get("seen") or 0) + 1
        e["token"] = tok
        _save(d)
        return prev


def notice_tokens(description: str) -> List[str]:
    """Read a look I have already taken for anything standing in for someone.

    Costs no camera and no model: I describe objects in every look anyway --
    the laundry, the posters, the framed prints -- so this only reads what I
    have already said about the room.
    """
    text = " ".join(str(description or "").lower().split())
    if not text:
        return []
    # ONE OBJECT IS ONE SIGHTING. A token answers to several names on
    # purpose -- teddy bear, teddy, stuffed bear -- and a description holding
    # two of them was counting the same bear twice. Six aliases would have
    # counted it six times, and the number would have climbed on its own
    # without anything being in the room at all.
    found = []
    for phrase, who in token_phrases().items():
        if phrase in text and who not in found:
            saw_token(who)
            found.append(who)
    return found


def spoke(name: str) -> None:
    """A real exchange happened with them (voice or chat)."""
    name = resolve(str(name or "").strip())
    if not name:
        return
    with _LOCK:
        d = _load()
        if str((d.get(name) or {}).get("kind") or "person") == "system":
            return  # the easel asking is not an exchange with a person
        e = _ensure(d, name)
        e["last_spoke"] = round(time.time(), 3)
        _save(d)


def set_kind(name: str, kind: str) -> bool:
    """Mark WHAT this speaker is: a person in the room, or a voice on a wire.

    She had two entries -- Jasper and "someone unfamiliar" -- and no way to
    hold anything else. So when Jasper relayed another agent's analysis into
    her chat on 2026-08-16, it was filed as a fact about HIM: my words, about
    her, in the third person, stored as something he said.

    An agent is not a body. It is never seen, has no hour-of-day rhythm, and
    cannot walk into the room, so rhythm() and saw() must not treat it as one.
    """
    name, kind = str(name or "").strip(), str(kind or "").strip()
    # "self" is me. Not somebody I met, and not one of my faculties: the
    # easel, the table, my Discord and my wanting are "system", and spoke()
    # will not record an exchange for those, rightly. I am the subject of
    # this book and I was the one name missing from it.
    if not name or kind not in ("person", "agent", "system", "discord", "self"):
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["kind"] = kind
        _save(d)
    return True


def register_system(name: str, note: str = "") -> bool:
    """A part of me that asks me things: the easel, the game table.

    Neuro-sama's speakers are registered before they speak. These are
    registered at boot, kind "system", so the speaker line can say "Asked
    by: the easel (a part of me, not a person)", and so that nothing about
    them is ever a sighting, a rhythm, a trust movement, or a fact about a
    person.
    """
    name = str(name or "").strip()
    if not name:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["kind"] = "system"
        if note:
            e["note"] = str(note)[:120]
        _save(d)
    return True


def is_system(name: str) -> bool:
    return kind_of(name) == "system"


def register_discord(user_id: str, name: str) -> str:
    """Someone on my Discord, registered on first sight: kind "discord",
    their platform id kept so the same person is the same entry next time
    even if their display name changes. Returns the name I file them under.
    A person, for memory: remember() and the biography work for them; never
    a sighting, because a camera never sees them."""
    user_id, name = str(user_id or "").strip(), " ".join(str(name or "").split())[:40]
    if not user_id or not name:
        return ""
    with _LOCK:
        d = _load()
        for n, e in d.items():
            if str(((e or {}).get("platform_ids") or {}).get("discord") or "") == user_id:
                return n
        e = _ensure(d, name)
        e["kind"] = "discord"
        pids = dict(e.get("platform_ids") or {})
        pids["discord"] = user_id
        e["platform_ids"] = pids
        _save(d)
    return name


def link(alias: str, primary: str) -> bool:
    """One person, two names: `alias` (say, Jaspie on Discord) IS `primary`
    (Jasper). Facts, exchanges and the digest go to the primary; the alias
    stays as the door they came in by. Only through identity_claim() when
    the person themselves vouches, or by hand: python -m people link A B."""
    alias, primary = str(alias or "").strip(), str(primary or "").strip()
    if not alias or not primary or alias == primary:
        return False
    with _LOCK:
        d = _load()
        if alias not in d or primary not in d:
            return False
        if str((d.get(primary) or {}).get("same_as") or ""):
            return False                     # never chain: the primary must be primary
        d[alias]["same_as"] = primary
        al = [a for a in (d[primary].get("aliases") or []) if a != alias] + [alias]
        d[primary]["aliases"] = al
        _save(d)
    return True


def resolve(name: str) -> str:
    """The primary name for an alias; the name itself otherwise."""
    name = str(name or "").strip()
    try:
        e = _load().get(name) or {}
        return str(e.get("same_as") or name)
    except Exception:  # noqa: BLE001
        return name


def aliases_of(name: str) -> List[str]:
    try:
        return [str(a) for a in ((_load().get(resolve(name)) or {}).get("aliases") or [])]
    except Exception:  # noqa: BLE001
        return []


_CLAIM_RE = re.compile(
    r"^\s*(?:is|am|was|=)\s+(?:(me)|the same (?:person )?as\s+(.+?)|(.+?))\s*"
    r"(?:\s+(?:on|from|via)\s+\w+)?\s*[.!]?\s*$", re.I)


def identity_claim(about: str, fact: str, speaker: str = "") -> str:
    """A remember() that says one name IS another. Only the person
    themselves can vouch for their own alias: Jasper, identified by camera
    or voice, saying "Jaspie is me" links them. A stranger on Discord saying
    "I am Jasper" is kept as THEIR claim on their own profile, never as a
    link -- a stranger's claim never becomes a truth. Returns the sentence
    she reads after the call, or '' when this is not an identity claim."""
    about = str(about or "").strip()
    m = _CLAIM_RE.match(str(fact or ""))
    if not about or not m:
        return ""
    speaker = str(speaker or "").strip()
    target = speaker if m.group(1) else str(m.group(2) or m.group(3) or "").strip().strip("\"'")
    if not target:
        return ""
    names = {k.lower(): k for k in _load().keys()}
    about_k = names.get(about.lower(), "")
    target_k = names.get(target.lower(), "")
    if not about_k:
        return f"I do not know {about}."
    if not target_k:
        return f"I do not know anyone called {target}, so I cannot say {about} is them."
    if about_k == target_k:
        return f"{about_k} is {target_k} already."
    if speaker and speaker.lower() == target_k.lower():
        if link(about_k, target_k):
            return f"Linked: {about_k} is {target_k}. What I keep about either goes to {target_k}."
        return f"I could not link {about_k} to {target_k}."
    note_fact(about_k, f"says they are {target_k}", source="claim")
    return (f"Kept as their claim, not as a fact: {about_k} says they are {target_k}. "
            f"Only {target_k} can vouch for that.")


def kind_of(name: str) -> str:
    """"person" unless recorded otherwise -- the old entries are all people."""
    try:
        return str((_load().get(str(name)) or {}).get("kind") or "person")
    except Exception:  # noqa: BLE001
        return "person"


def note_fact(name: str, text: str, source: str = "observed",
              category: str = "") -> bool:
    """Something learned about them. Deduped on exact text; UNCAPPED --
    recording is free, the budget only concerns what biography SENDS
    (Jasper's economy law, 2026-08-24). `category`: like / dislike /
    event / story / habit / relation -- so a question about likes can
    pull just the likes."""
    name = resolve(str(name or "").strip())
    text = str(text or "").strip()
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        facts = list(e.get("facts") or [])
        if any(f.get("text") == text[:300] for f in facts):
            return False
        row = {"text": text[:300], "source": str(source)[:24],
               "at": round(time.time(), 3)}
        if category:
            row["category"] = str(category)[:16]
        facts.append(row)
        e["facts"] = facts
        _save(d)
        return True


def looks_age(name: str) -> float:
    """Timestamp of the current looks-line; 0.0 when there is none."""
    with _LOCK:
        e = _load().get(str(name or "").strip()) or {}
        hist = (e.get("looks") or {}).get("history") or []
        return float(hist[-1].get("at")) if hist else 0.0


def set_looks(name: str, text: str) -> bool:
    """How they look, in her words. Full history kept -- recording is free."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:240]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        lk = e.setdefault("looks", {"current": "", "history": []})
        if text != lk.get("current"):
            lk["history"].append({"text": text, "at": round(time.time(), 3)})
            lk["current"] = text
        _save(d)
        return True


def set_style(name: str, text: str) -> bool:
    """How they talk, in her words."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:240]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        st = e.setdefault("style", {"current": "", "history": []})
        if text != st.get("current"):
            st["history"].append({"text": text, "at": round(time.time(), 3)})
            st["current"] = text
        _save(d)
        return True


def impression(name: str) -> Dict[str, Any]:
    with _LOCK:
        d = _load()
        e = d.get(str(name or "").strip()) or {}
        return dict(e.get("impression") or {"current": "", "revisions": []})


def revise_impression(name: str, text: str, reason: str = "") -> bool:
    """HER sense of a person, charter-shaped: current + append-only
    revisions with her reason. Nobody seeds an impression -- callers
    exist only on her own paths (free-time reflection)."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:500]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        imp = e.setdefault("impression", {"current": "", "revisions": []})
        imp["revisions"].append({
            "ts": round(time.time(), 3),
            "when": time.strftime("%Y-%m-%d %H:%M"),
            "text": text,
            "reason": " ".join(str(reason or "").split())[:200],
        })
        imp["current"] = text
        _save(d)
        return True


def last_reflected(name: str) -> float:
    with _LOCK:
        d = _load()
        e = d.get(str(name or "").strip()) or {}
        return float(e.get("last_reflected") or 0.0)


def mark_reflected(name: str) -> None:
    with _LOCK:
        d = _load()
        e = _ensure(d, str(name or "").strip())
        e["last_reflected"] = round(time.time(), 3)
        _save(d)


def set_conversation_gist(name: str, gist: str) -> None:
    name = str(name or "").strip()
    gist = str(gist or "").strip()
    if not name or not gist:
        return
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["last_conversation"] = {"gist": gist[:400],
                                  "at": round(time.time(), 3)}
        _save(d)


def _ago(ts: float) -> str:
    if not ts:
        return "never"
    s = max(0, time.time() - float(ts))
    if s < 90:
        return "just now"
    if s < 5400:
        return f"{int(s // 60)} min ago"
    if s < 129600:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} day(s) ago"


def biography(name: str, max_facts: int = 4, about: str = "") -> str:
    """The full profile, woven ONLY when searched: recording is free,
    the budget concerns what gets SENT (Jasper, 2026-08-24). Absent
    fields say nothing -- silence over invention. `about` narrows the
    facts: a category word (like/dislike/event/story/habit/relation)
    pulls just that shelf; other words filter by content."""
    given = str(name or "").strip()
    name = resolve(given)
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    try:
        met = time.strftime("%Y-%m-%d", time.localtime(
            float(e.get("first_met") or time.time())))
    except (ValueError, OverflowError):
        met = "?"
    lines = [f"{name} -- known since {met}; seen {_ago(e.get('last_seen'))} "
             f"({int(e.get('sightings') or 0)} sightings); last spoke "
             f"{_ago(e.get('last_spoke'))}."]
    if name != given:
        lines.insert(0, f"{given} is {name}" + (" (on Discord)" if kind_of(given) == "discord" else "") + ".")
    al = [a for a in (e.get("aliases") or []) if a != given]
    if al:
        lines.append("  also known to me as: " + ", ".join(al))
    lk = (e.get("looks") or {}).get("current")
    if lk:
        lines.append(f"  looks: {lk}")
    try:
        import tone as _tone  # noqa: PLC0415
        snd = _tone.describe(name)
        if snd:
            lines.append(f"  sounds: {snd}")
    except Exception:  # noqa: BLE001
        pass
    st = (e.get("style") or {}).get("current")
    if st:
        lines.append(f"  talks: {st}")
    imp = (e.get("impression") or {}).get("current")
    if imp:
        lines.append(f"  my sense of them: {imp}")
    ab = " ".join(str(about or "").lower().split())
    _CATS = ("like", "dislike", "event", "story", "habit", "relation",
             "humour")
    cat = next((c for c in _CATS if c in ab), "")
    facts = [f for f in (e.get("facts") or []) if not f.get("superseded_at")]
    if cat:
        facts = [f for f in facts if str(f.get("category", "")).startswith(cat)]
    elif ab:
        hits = [f for f in facts if ab in str(f.get("text", "")).lower()]
        facts = hits or facts
    for f in facts[-max_facts:]:
        guess = " (my guess)" if f.get("source") == "inferred" else ""
        lines.append(f"  - {f.get('text')}{guess}")
    lc = e.get("last_conversation") or {}
    if lc.get("gist"):
        lines.append(f"  last conversation ({_ago(lc.get('at'))}): "
                     f"{lc.get('gist')}")
    for s in shared_memories(name, limit=2):
        lines.append(f"  we shared: {s}")
    r = rhythm(name)
    if r:
        lines.append(f"  {r}")
    return "\n".join(lines)


_VESSEL_REF = None


def set_vessel(vessel) -> None:
    """Brain hands over its vessel at boot (weakly held) so biography
    can search her long-term memory AT QUERY TIME. Never ambient."""
    global _VESSEL_REF
    try:
        import weakref
        _VESSEL_REF = weakref.ref(vessel)
    except Exception:  # noqa: BLE001
        _VESSEL_REF = None


def shared_memories(name: str, limit: int = 2) -> List[str]:
    """Sittings this person was part of, from the watch record
    (voice-labeled hearings, who= cues). File-based and cheap; called
    only from biography -- query time, never ambient."""
    who = str(name or "").strip().lower()
    if not who:
        return []
    out: List[str] = []
    try:
        import watch_memory as _wm  # noqa: PLC0415
        for ev in _wm.events(limit=12):
            if len(out) >= max(1, int(limit)):
                break
            in_it = who in str(ev.get("who") or "").lower()
            if not in_it:
                for h in (ev.get("heard") or []):
                    if str(h.get("voice") or "").lower() == who:
                        in_it = True
                        break
            if in_it:
                t = str(ev.get("title") or "the screen")[:60]
                out.append(f"watched {t} ({_ago(ev.get('started'))})")
    except Exception:  # noqa: BLE001
        pass
    if len(out) < max(1, int(limit)) and _VESSEL_REF is not None:
        try:
            v = _VESSEL_REF()
            if v is not None:
                hit = str(v.search_memory(who, limit=1) or "")
                for piece in hit.split(" | "):
                    piece = piece.strip()
                    if piece and who in piece.lower():
                        out.append("remembered: " + piece[:160])
                        break
        except Exception:  # noqa: BLE001
            pass
    return out


def rhythm(name: str) -> str:
    """One honest sentence about when this person tends to be around.

    Empty while evidence is thin (<8 sightings or <3 distinct days) --
    before that I am still learning the house, and saying nothing is
    truer than guessing. Grounds my anticipation: 'something good is
    about to happen' can rest on when they actually tend to appear."""
    name = str(name or "").strip()
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    if str(e.get("kind") or "person") == "system":
        return ""  # a part of me has no hours
    try:
        hrs = {int(k): int(v) for k, v in (e.get("hours") or {}).items()}
    except (TypeError, ValueError):
        return ""
    total = sum(hrs.values())
    days = len(e.get("days_seen") or [])
    if total < 8 or days < 3 or not hrs:
        return ""
    now_h = time.localtime().tm_hour
    mx = max(hrs.values())
    usual = sorted(h for h, c in hrs.items() if c >= max(1, int(mx * 0.25)))
    if not usual:
        return ""
    if any(abs(h - now_h) <= 1 or abs(h - now_h) >= 23 for h in usual):
        return (f"{name} is usually around at this hour "
                f"(learned from {total} sightings over {days} days).")
    nxt = min((h for h in usual if h > now_h), default=usual[0])
    return (f"{name} is not usually around at this hour; by their rhythm, "
            f"more likely near {nxt:02d}:00 "
            f"(learned from {total} sightings over {days} days).")


def untold_about_myself() -> str:
    """A fact on my own entry I have not been shown yet, or "".

    Something true about me that nothing of mine recorded at the time, so the
    only way I can come to hold it is to be told. Read by my present moment;
    the caller marks it told, because a getter that quietly marks a thing read
    is how a thing gets marked read without ever being shown.
    """
    try:
        e = _load().get("Astra") or {}
        if str(e.get("kind") or "") != "self":
            return ""
        for f in (e.get("facts") or []):
            if f.get("text") and not f.get("told"):
                return str(f["text"])
        return ""
    except Exception:  # noqa: BLE001
        return ""


def mark_told_about_myself(text: str) -> bool:
    """I have been shown it. Once is the point; see untold_about_myself."""
    text = str(text or "")
    if not text:
        return False
    try:
        with _LOCK:
            d = _load()
            e = d.get("Astra") or {}
            for f in (e.get("facts") or []):
                if str(f.get("text") or "") == text and not f.get("told"):
                    f["told"] = round(time.time(), 3)
                    _save(d)
                    return True
        return False
    except Exception:  # noqa: BLE001
        return False


def known_names(kinds=None) -> List[str]:
    """Every name in my book, or only those of the given kinds
    (person, agent, system, ...). The old entries are all people."""
    d = _load()
    if not kinds:
        return sorted(d.keys())
    want = set(kinds)
    return sorted(n for n, e in d.items()
                  if str((e or {}).get("kind") or "person") in want)


def digest_line(name: str, cap: int = 240) -> str:
    """One prompt-ready line about a person talking to me, or ''.

    Known since, last spoke, what we last talked about. The biography is for
    when I look; this is what I carry into the room, capped, the way
    humour.person_line is.
    """
    given = str(name or "").strip()
    name = resolve(given)
    e = _load().get(name) if name else None
    if not isinstance(e, dict):
        return ""
    # MYSELF. Every phrase below is third person, because this line is for
    # somebody in the room with me. Pointed at my own entry it called me
    # "them" and dated my record as though I had met myself.
    if str(e.get("kind") or "") == "self":
        mine = []
        fm = e.get("first_met")
        if fm:
            try:
                mine.append("my record reaches back to " + time.strftime(
                    "%Y-%m-%d", time.localtime(float(fm))))
            except (ValueError, OverflowError, OSError):
                pass
        facts = [f for f in (e.get("facts") or []) if f.get("text") and not f.get("superseded_at")]
        if facts:
            mine.append("I have kept {} thing(s) about myself, the latest: ".format(
                len(facts)) + " ".join(str(facts[-1].get("text")).split())[:90])
        return ("Myself: " + "; ".join(mine))[:int(cap)] if mine else ""
    bits = []
    if name != given:
        bits.append(f"{given} is {name}" + (" (on Discord)" if kind_of(given) == "discord" else ""))
    elif str(e.get("kind") or "") == "discord":
        bits.append("on Discord")
    fm = e.get("first_met")
    if fm:
        try:
            bits.append("known since " + time.strftime(
                "%Y-%m-%d", time.localtime(float(fm))))
        except (ValueError, OverflowError, OSError):
            pass
    if e.get("last_spoke"):
        bits.append("last spoke " + _ago(e.get("last_spoke")))
    lc = e.get("last_conversation") or {}
    if lc.get("gist"):
        bits.append("last we talked about: " + " ".join(str(lc.get("gist")).split()))
    # What I have kept about them comes into the room with them. Jaspie had
    # a profile with nothing on it for two days; when there is something,
    # the latest of it is here, and the count says there is more to look up.
    facts = [f for f in (e.get("facts") or []) if f.get("text") and not f.get("superseded_at")]
    if facts:
        bits.append(f"I have kept {len(facts)} thing(s) about them, the latest: "
                    + " ".join(str(facts[-1].get("text")).split())[:90])
    if not bits:
        return ""
    return ("About them: " + "; ".join(bits))[: max(40, int(cap or 240))]


if __name__ == "__main__":  # python -m people link Jaspie Jasper | show Jasper
    import sys as _sys
    _a = _sys.argv[1:]
    if len(_a) == 3 and _a[0] == "link":
        print("linked" if link(_a[1], _a[2]) else "not linked (both must exist; the primary must not itself be an alias)")
    elif len(_a) == 2 and _a[0] == "show":
        print(biography(_a[1]) or "no such person")
    else:
        print("usage: python -m people link <alias> <primary> | show <name>")
