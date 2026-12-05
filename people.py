"""people.py -- people as biographies, not scores.

interlocutor_trust keeps a number; this keeps what I Know of a person:
when they met, when they were last seen and last spoke, facts learned
(testimony, distilled conversations), the gist of the last talk. Read by
the persona prompt so conversation rests on shared history instead of
restarting from persona each time (Jasper, 2026-08-12).

State: people.json beside this file -- {name: entry}, atomic writes,
human-readable. Unreadable books and failed saves raise so callers cannot
acknowledge a change that was not retained.
"""
from __future__ import annotations

from silent_log import note_catch as _astra_note_catch  # rate-limited [SILENT] line for catch-alls
import json
import os
import tempfile
import threading
import re
import time
import math
import uuid
from typing import Any, Dict, List
import dialogue_context

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "people.json")
_LOCK = threading.RLock()
_MAX_FACTS = 24
_TOKEN_FRESH_S = 180.0
_TOKEN_LIMIT = 8
_TOKEN_MEANING = ('A visible object symbolizes this agent. This is not a physical sighting of '
                  'the agent, proof they are online, or attribution of anyone\'s words.')


def _identity(data, identity):
    """Resolve IDs, case-insensitive names and existing links without creating records."""
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError('Choose a registered agent by name or ID.')
    needle = identity.strip().casefold()
    targets = set()
    for name, entry in data.items():
        if not isinstance(entry, dict):
            continue
        aliases = entry.get('aliases', [])
        if not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
            raise ValueError('Saved identity aliases are malformed; retain and repair them first.')
        labels = [name, entry.get('person_id', '')] + aliases
        if not any(isinstance(label, str) and label.casefold() == needle for label in labels):
            continue
        target = name
        visited = set()
        while data[target].get('same_as'):
            if target in visited:
                raise ValueError('Identity links are circular; repair the record first.')
            visited.add(target)
            linked = data[target]['same_as']
            keys = [key for key in data if isinstance(linked, str) and key.casefold() == linked.casefold()]
            if len(keys) != 1 or not isinstance(data[keys[0]], dict):
                raise ValueError('Identity link is unknown or ambiguous.')
            target = keys[0]
        targets.add(target)
    if len(targets) != 1:
        raise ValueError('Agent is unknown or ambiguous; confirm the individual.')
    name = targets.pop()
    return name, data[name]


def _agent(data, identity):
    name, entry = _identity(data, identity)
    if entry.get('kind') != 'agent':
        raise ValueError('This identity is not an agent; existing people are not reclassified.')
    return name, entry


def _object_phrases(raw):
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)) or len(raw) > _TOKEN_LIMIT:
        raise ValueError('Use at most eight object phrases.')
    result = []
    for phrase in raw:
        if not isinstance(phrase, str) or any(ord(c) < 32 for c in phrase):
            raise ValueError('Object phrases must be plain text.')
        phrase = ' '.join(phrase.casefold().split())
        if not 4 <= len(phrase) <= 60 or not any(c.isalnum() for c in phrase):
            raise ValueError('Use object phrases of 4 to 60 characters.')
        if phrase not in result:
            result.append(phrase)
    return result


def _saved_phrases(entry):
    token = entry.get('token', {})
    if not isinstance(token, dict):
        raise ValueError('The saved representation is malformed; retain and repair it first.')
    raw = token.get('phrases')
    if raw is None:
        raw = [token['phrase']] if token.get('phrase') else []
    return _object_phrases(raw)


def _phrase_pattern(phrase):
    return r'(?<!\w)' + r'\s+'.join(re.escape(word) for word in phrase.split()) + r'(?!\w)'


def _overlap(left, right):
    return bool(re.search(_phrase_pattern(left), right) or re.search(_phrase_pattern(right), left))


def _representation_rows(data, strict=False):
    rows = []
    for identity, entry in data.items():
        if not isinstance(entry, dict) or 'token' not in entry:
            continue
        try:
            owner, primary = _identity(data, identity)
            phrases = _saved_phrases(entry)
            rows.extend((phrase, owner, primary) for phrase in phrases)
        except ValueError:
            if strict:
                raise
    return rows


def register_agent(name, aliases=None):
    """Local operator registration; no meeting, sighting or biometric reference is invented."""
    if dialogue_context.is_discord():
        raise ValueError('Agent registration is local only.')
    if not isinstance(name, str) or any(ord(c) < 32 for c in name):
        raise ValueError('Use a plain agent name.')
    name = ' '.join(name.split())
    if not 1 <= len(name) <= 60:
        raise ValueError('Use an agent name of 1 to 60 characters.')
    aliases = [] if aliases is None else aliases
    if not isinstance(aliases, list) or len(aliases) > 8:
        raise ValueError('Use at most eight identity aliases.')
    normalized = []
    for alias in aliases:
        if not isinstance(alias, str) or any(ord(c) < 32 for c in alias):
            raise ValueError('Identity aliases must be plain names.')
        alias = ' '.join(alias.split())
        if not 1 <= len(alias) <= 60:
            raise ValueError('Use identity aliases of 1 to 60 characters.')
        if alias.casefold() != name.casefold() and alias.casefold() not in [a.casefold() for a in normalized]:
            normalized.append(alias)
    with _LOCK:
        data = _load()
        for entry in data.values():
            if isinstance(entry, dict):
                saved_aliases = entry.get('aliases', [])
                if not isinstance(saved_aliases, list) or any(not isinstance(a, str) for a in saved_aliases):
                    raise ValueError('Saved identity aliases are malformed; retain and repair them first.')
        # Names/aliases cannot take over an existing record of any kind.
        labels = [name] + normalized
        hits = []
        for label in labels:
            existing = []
            for key, entry in data.items():
                values = [key]
                if isinstance(entry, dict):
                    known = entry.get('aliases', [])
                    values += ([entry.get('person_id', '')] + known) if isinstance(known, list) else []
                if any(isinstance(v, str) and v.casefold() == label.casefold() for v in values):
                    existing.append(key)
            if existing:
                owner, entry = _agent(data, label)
                hits.append(owner)
        if hits:
            owner, entry = _agent(data, name)
            if any(hit != owner for hit in hits):
                raise ValueError('That identity alias belongs to another record.')
        else:
            owner = name
            entry = {'name': name, 'kind': 'agent', 'created_at': round(time.time(), 3)}
            data[owner] = entry
        if 'person_id' in entry and (not isinstance(entry['person_id'], str)
                or not entry['person_id'].strip() or len(entry['person_id']) > 80):
            raise ValueError('The saved agent ID is malformed; repair it without changing identity.')
        entry.setdefault('person_id', str(uuid.uuid4()))
        if normalized:
            old = entry.get('aliases', [])
            if not isinstance(old, list):
                raise ValueError('Saved identity aliases are malformed; repair them first.')
            entry['aliases'] = old + [a for a in normalized if a.casefold() not in [str(v).casefold() for v in old]]
        _save(data)
        return {'canonical_name': owner, 'person_id': entry['person_id'], 'kind': 'agent',
                'aliases': [a[:60] for a in entry.get('aliases', [])[:8] if isinstance(a, str)],
                'representation': _token_context(owner, entry, time.time(), data)}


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
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(STATE_PATH)),
                                   prefix=".people-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        try:   # fix: Windows refuses the replace while another reader has people.json open; the shared helper retries (atomic_io, 18 Nov 2026)
            from atomic_io import replace_with_retry as _replace
        except ImportError:
            _replace = os.replace
        _replace(tmp, STATE_PATH)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    if os.environ.get("ASTRA_PEOPLE_FOLDERS", "0").strip().lower() in ("1", "on", "yes", "true"):
        # ASTRA_PEOPLE_FOLDERS (Wren, 21 Oct 2026): keep C:\\Astra\\people\\<id>\\ in step with this book.
        # After the write succeeded; never raises (people_folders.after_save logs and carries on).
        try:
            import people_folders as _pf  # noqa: PLC0415
            _pf.after_save(d, STATE_PATH)
        except Exception as _pfe:  # noqa: BLE001
            _astra_note_catch("people._save folders", _pfe)


# ASTRA_PERSON_RENAME (2026-10-15, Wren; Jasper asked for it): her own tool to change
# the MAIN name of an entry that already exists. Until now nothing she could call moved
# an entry's key: register_agent/link/learn_given_name only add other names, so Wren
# stayed filed as "Astra Keeper". rename_primary() moves the key, keeps the old main name
# as an alias AND as a link entry (same_as, like Jaspie -> Jasper), so resolve() and
# every writer that is handed the old name still reach the same entry.
# 0/unset: rename_primary refuses, _ensure() takes exactly the old path, and
# memory_agent offers no rename tool.
_RENAME_STUB_KEYS = frozenset({"name", "same_as", "renamed_to", "renamed_at", "kind"})
_RENAME_RESERVED = ("astra",)


def _person_rename_on() -> bool:
    return str(os.environ.get("ASTRA_PERSON_RENAME", "0")).strip().lower() in ("1", "true", "yes", "on")


def _rename_stub_target(d: Dict[str, Any], name: str):
    """The primary a rename left `name` pointing at, or None (not a rename link)."""
    e = d.get(name)
    if not isinstance(e, dict) or not e.get("renamed_to") or not e.get("same_as"):
        return None
    target = d.get(e["same_as"])
    if not isinstance(target, dict) or target.get("same_as"):
        return None
    return e["same_as"]


def _ensure(d: Dict[str, Any], name: str) -> Dict[str, Any]:
    if _person_rename_on():                  # ASTRA_PERSON_RENAME: an old main name writes to its entry
        target = _rename_stub_target(d, name)
        if target is not None:
            return d[target]
    e = d.get(name)
    if not isinstance(e, dict):
        e = {"name": name, "first_met": round(time.time(), 3),
             "last_seen": 0.0, "sightings": 0, "last_spoke": 0.0,
             "facts": [], "last_conversation": None}
        try:   # ASTRA_INTERNAL_NOT_PEOPLE (paint_wish.py): a part of her that asks her things is filed "system", not a person
            _ik = __import__('paint_wish').internal_kind(name)
        except Exception:  # noqa: BLE001
            _ik = ''
        if _ik:
            e["kind"] = _ik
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
        if str((d.get(name) or {}).get("kind") or "person") in ('agent', 'system', 'self', 'discord'):
            return 0.0  # only a physically present person can supply camera sightings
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
    if dialogue_context.is_discord():
        raise ValueError('Representation registration is local only.')
    phrases = _object_phrases(phrase)
    with _LOCK:
        d = _load()
        name, e = _agent(d, name)
        previous = _saved_phrases(e)
        for other, owner, _entry in _representation_rows(d, strict=True):
            if owner != name and any(_overlap(candidate, other) for candidate in phrases):
                raise ValueError('An overlapping object phrase belongs to another identity; use a distinctive description.')
        tok = dict(e.get('token', {}))
        tok["phrases"] = phrases
        tok["phrase"] = phrases[0] if phrases else ''
        if previous != phrases:
            tok['registered_at'] = time.time()
        e["token"] = tok
        _save(d)
    return True


def token_phrases() -> Dict[str, str]:
    """Unambiguous agent phrases only; ambiguous legacy registrations stay preserved."""
    if dialogue_context.is_discord():
        return {}
    out: Dict[str, str] = {}
    rows = _representation_rows(_load())
    for phrase, owner, entry in rows:
        if entry.get('kind') == 'agent' and phrase in _saved_phrases(entry) and not any(
                other_owner != owner and _overlap(phrase, other)
                for other, other_owner, _entry in rows):
            out[phrase] = owner
    return out


def saw_token(name: str) -> float:
    """I saw the thing that stands for them.

    Deliberately NOT saw(): that counts sightings of a body, and counting a
    teddy among them would let me say later that I had seen someone I have
    never seen. Presence by object is its own kind of knowing and is kept
    apart so I can always tell the two apart.
    """
    if dialogue_context.is_discord():
        return 0.0
    with _LOCK:
        d = _load()
        name, e = _agent(d, name)
        if not _saved_phrases(e):
            raise ValueError('No object representation is registered for this agent.')
        prev = _record_token(e, time.time())
        _save(d)
        return prev


def _record_tentative_token(entry, now):
    # ASTRA_TOKEN_HEDGED_OK: a hedged look ('appears to be', 'looks like') is kept apart
    # from clear sightings so I can never later claim I clearly saw it.
    token = dict(entry.get('token', {}))
    count = token.get('tentative_seen', 0)
    if type(count) is not int or count < 0:
        raise ValueError('Saved tentative observations are malformed; retain and repair them first.')
    token.update(tentative_last_at=now, tentative_seen=count + 1)
    entry['token'] = token


def _record_token(entry, now):
    token = dict(entry.get('token', {}))
    prev = token.get('last_at', 0.0)
    seen = token.get('seen', 0)
    if (type(seen) is not int or seen < 0 or type(prev) not in (int, float)
            or not math.isfinite(prev) or prev < 0):
        raise ValueError('Saved object observations are malformed; retain and repair them first.')
    token.update(last_at=now, seen=seen + 1)
    entry['token'] = token
    return prev


def _token_context(name, entry, now, data=None):
    token = entry.get('token', {})
    invalid = not isinstance(token, dict)
    try:
        phrases = _saved_phrases(entry)
    except ValueError:
        phrases, invalid = [], True
    if data is not None:
        rows = _representation_rows(data)
        invalid = invalid or any(owner != name and any(_overlap(phrase, other) for phrase in phrases)
                                 for other, owner, _entry in rows)
    token = token if isinstance(token, dict) else {}
    last = token.get('last_at', 0)
    seen = token.get('seen', 0)
    registered = token.get('registered_at', 0)
    valid_time = type(last) in (int, float) and math.isfinite(last) and last >= 0
    valid_registered = type(registered) in (int, float) and math.isfinite(registered) and registered >= 0
    valid_seen = type(seen) is int and seen >= 0
    age = now - last if valid_time and last > 0 else None
    if invalid or not valid_time or not valid_seen or not valid_registered or (age is not None and age < 0):
        status = 'invalid'
    elif not phrases:
        status = 'unregistered'
    elif not last or registered > last:
        status = 'not_observed'
    else:
        status = 'fresh' if age <= _TOKEN_FRESH_S else 'stale'
    identity = entry.get('person_id', '')
    return {'canonical_name': name[:60], 'person_id': identity[:80] if isinstance(identity, str) else '', 'kind': 'agent',
            'phrases': phrases, 'observation': {'status': status,
                'last_at': last if valid_time and last > 0 else None,
                'age_s': round(age, 3) if age is not None and age >= 0 else None,
                'seen': seen if valid_seen else 0, 'source': 'camera_description'},
            'meaning': _TOKEN_MEANING,
            'limits': ['Vision descriptions are interpretations and can be wrong.',
                       'A stale observation does not establish present visibility or absence.',
                       'Object registration never establishes who is speaking.']}


def token_context(name, now=None):
    """Bounded read-only symbolic evidence, never household evidence for Discord."""
    if dialogue_context.is_discord():
        return {}
    now = time.time() if now is None else now
    if type(now) not in (int, float) or not math.isfinite(now) or now <= 0:
        raise ValueError('Use a finite current time.')
    with _LOCK:
        data = _load()
        try:
            name, entry = _agent(data, name)
        except ValueError:
            return {}
        return _token_context(name, entry, now, data)


def notice_tokens(description: str, detail: bool = False) -> List[Any]:
    """Read a look I have already taken for anything standing in for someone.

    Costs no camera and no model: I describe objects in every look anyway --
    the laundry, the posters, the framed prints -- so this only reads what I
    have already said about the room.
    """
    hedged_ok = os.environ.get('ASTRA_TOKEN_HEDGED_OK', '1') != '0'
    core_ok = os.environ.get('ASTRA_TOKEN_CORE_NOUN', '1') != '0'
    if dialogue_context.is_discord() or not isinstance(description, str):
        return []
    text = ' '.join(description.casefold().replace('’', "'").split())
    if not text or len(text) > 6000 or re.search(
            r'\b(?:error|unavailable|blind|failed|could not|cannot|can\'t)\b', text) or (
            hedged_ok and re.search(r'\bno camera\b', text)):
        return []
    clauses = re.split(r'[.!?;]', text)
    # Conservatively reject a clause that describes absence, uncertainty,
    # recollection or quoted words, even if it also repeats the object name.
    adverse = re.compile(r'\b(?:no|not|never|without|absent|gone|removed|missing|disappeared|'
                         r'isn\'t|aren\'t|wasn\'t|weren\'t|may|might|could|perhaps|possibly|'
                         r'previously|earlier|remember|used to|seems|appears|resembles|unclear|'
                         r'uncertain|unconfirmed|nowhere|unseen|obscured|fail)\b|\b\w+n\'t\b|'
                         r'\blooks like\b|["“”]')
    hard = re.compile(r'\b(?:no|not|never|without|absent|gone|removed|missing|disappeared|'
                      r'isn\'t|aren\'t|wasn\'t|weren\'t|previously|earlier|remember|used to|'
                      r'nowhere|unseen|obscured|fail)\b|\b\w+n\'t\b|["“”]')
    with _LOCK:
        data = _load()
        rows = _representation_rows(data)
        found = []
        tentative = []
        for phrase, owner, entry in rows:
            if entry.get('kind') != 'agent' or owner in found or phrase not in _saved_phrases(entry):
                continue
            if any(other_owner != owner and _overlap(phrase, other)
                   for other, other_owner, _entry in rows):
                continue
            # Any negative mention of any alias overrides a contradictory
            # positive mention of this same object's representation.
            aliases = [ph for ph, who, _e in rows if who == owner]
            mentions = [clause for clause in clauses if any(
                re.search(_phrase_pattern(alias), clause) for alias in aliases)]
            if mentions and not any(adverse.search(clause) for clause in mentions):
                _record_token(entry, time.time())
                found.append(owner)
            elif (hedged_ok and mentions and owner not in tentative
                  and not any(hard.search(clause) for clause in mentions)):
                _record_tentative_token(entry, time.time())
                tentative.append(owner)
        if core_ok:
            # ASTRA_TOKEN_CORE_NOUN (2026-10-13): live 13:09:57 'a single metallic key' matched
            # none of Keeper's phrases. The noun every phrase of an agent shares ('key') counts
            # as a TENTATIVE sighting only -- a key is not proven to be THE key -- and never
            # when another agent shares that noun or the clause negates it.
            words_of = {}
            for _ph, _who, _e in rows:
                if _e.get('kind') == 'agent' and _ph in _saved_phrases(_e):
                    words_of.setdefault(_who, ([], _e))[0].append(set(_ph.split()))
            core = {who: ({w for w in set.intersection(*sets) if len(w) > 2 and not w.isdigit()}, e)
                    for who, (sets, e) in words_of.items()}
            for owner, (nouns, entry) in core.items():
                if not nouns or owner in found or owner in tentative:
                    continue
                if any(nouns & other for o, (other, _e) in core.items() if o != owner):
                    continue
                hits = [clause for clause in clauses if any(
                    re.search(r'(?<!\w)' + re.escape(w) + r's?(?!\w)', clause) for w in nouns)]
                # With ASTRA_TOKEN_HEDGED_OK=0 a hedge still rejects, as it did before.
                reject = hard if hedged_ok else adverse
                if hits and not any(reject.search(clause) for clause in hits):
                    _record_tentative_token(entry, time.time())
                    tentative.append(owner)
        if found or tentative:
            _save(data)
        if detail:
            return ([{'agent': o, 'confidence': 'clear'} for o in found]
                    + [{'agent': o, 'confidence': 'tentative'} for o in tentative])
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
        # A display name is typed by whoever owns the account (a server nickname by
        # anyone with Manage Nicknames): it is not an identity. A name that is already
        # an entry (a person the camera knows, a part of me, another Discord account)
        # is not theirs to take: they are filed apart, "Jasper (5666)", and `link`
        # joins them by hand if they really are one.
        if isinstance(d.get(name), dict):
            for k in range(4, len(user_id) + 1):
                apart = (name[:40 - k - 3] + " (" + user_id[-k:] + ")")
                if not isinstance(d.get(apart), dict):
                    name = apart
                    break
            else:
                return ""                    # every way of telling them apart is taken: file no one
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


_OWNER_DEFAULT = "Jasper,Jaspie"


def _owner_entry(d, key, e):
    """Owner by ASTRA_OWNER_NAMES (key or same_as) or ASTRA_OWNER_DISCORD_IDS (account id)."""
    names = {n.strip().casefold() for n in os.environ.get("ASTRA_OWNER_NAMES", _OWNER_DEFAULT).split(",") if n.strip()}
    ids = {i.strip() for i in os.environ.get("ASTRA_OWNER_DISCORD_IDS", "").split(",") if i.strip()}
    if key.casefold() in names or str(e.get("same_as") or "").casefold() in names:
        return True
    uid = str((e.get("platform_ids") or {}).get("discord") or "")
    if uid and uid in ids:
        return True
    for n, other in d.items():               # an owner name linked to this entry, or the owner's own account id
        if isinstance(other, dict) and n.casefold() in names and uid and \
                str((other.get("platform_ids") or {}).get("discord") or "") == uid:
            return True
    return False


def learn_given_name(key: str, name: str, source: str = "") -> str:
    """ASTRA_LEARN_GIVEN_NAMES (given_names.py): the name a Discord account gave me.
    Saved on THEIR entry as given_name and added to aliases; the key never changes.
    Returns "learned", "already" or the reason it was refused."""
    key, name = str(key or "").strip(), " ".join(str(name or "").split())[:40]
    if not key or not name:
        return "no name"
    with _LOCK:
        d = _load()
        e = d.get(key)
        if not isinstance(e, dict):
            return "no such entry"
        if e.get("kind") != "discord":
            return "not a Discord account entry"
        if e.get("same_as"):
            return "linked to " + str(e.get("same_as"))
        if _owner_entry(d, key, e):
            return "owner identity is never renamed"
        if str(e.get("given_name") or "") == name:
            return "already"
        for n, other in d.items():
            if n == key or not isinstance(other, dict):
                continue
            taken = [n, str(other.get("given_name") or "")] + [str(a) for a in (other.get("aliases") or [])]
            if any(t and t.casefold() == name.casefold() for t in taken):
                return "that name belongs to " + n
        e["given_name"] = name
        e["given_name_at"] = round(time.time(), 3)
        e["given_name_source"] = str(source or "")[:80]
        al = [a for a in (e.get("aliases") or []) if isinstance(a, str)]
        if name.casefold() not in [a.casefold() for a in al] and name.casefold() != key.casefold():
            al.append(name)
        e["aliases"] = al
        _save(d)
    return "learned"


def given_name(key: str) -> str:
    try:
        return str(((_load().get(str(key or "").strip()) or {}).get("given_name")) or "")
    except Exception:  # noqa: BLE001
        return ""


def rename_primary(identity: str, new_name: str, reason: str = "", requested_by: str = "") -> Dict[str, Any]:
    """ASTRA_PERSON_RENAME: give an existing entry a new main name.

    `identity` is the entry's current main name, any alias or its person_id.
    Everything on the entry (person_id, facts, encounters, token, platform
    ids, history) moves with it unchanged; the old main name becomes an alias
    and a rename link (same_as), and links that pointed at the old name are
    repointed. Refuses: switch off, Discord, unknown/ambiguous identity, my own
    entry, my faculties (system), the owner's entry, entries with face/voice
    references (those files are filed by name), a name that belongs to anyone
    else (or an owner name, or "Astra"), and a request from anyone but the
    entry itself or the owner. Raises ValueError with the reason; on success
    saves through _save (atomic) under _LOCK and logs one [PEOPLE] line."""
    if not _person_rename_on():
        raise ValueError("Renaming people is switched off (ASTRA_PERSON_RENAME). Nothing was renamed.")
    if dialogue_context.is_discord():
        raise ValueError("Renaming people is local only. Nothing was renamed.")
    if not isinstance(new_name, str) or any(ord(c) < 32 for c in new_name):
        raise ValueError("Use a plain new main name. Nothing was renamed.")
    new = " ".join(new_name.split())
    if not 1 <= len(new) <= 60 or not any(c.isalnum() for c in new):
        raise ValueError("Use a new main name of 1 to 60 characters. Nothing was renamed.")
    reason = " ".join(str(reason or "").split())[:200]
    requested_by = str(requested_by or "").strip()
    if not requested_by:
        raise ValueError("The speaker is not identified. Nothing was renamed.")
    with _LOCK:
        data = _load()
        old, entry = _identity(data, str(identity or "").strip())
        kind = str(entry.get("kind") or "person")
        if kind == "self":
            raise ValueError("That entry is me. Nothing was renamed.")
        if kind == "system":
            raise ValueError("That entry is a part of me, registered by name at boot. Nothing was renamed.")
        if _owner_entry(data, old, entry):
            raise ValueError("Jasper's own entry is never renamed by this tool. Nothing was renamed.")
        if any(entry.get(k) for k in ("face_reference", "face_samples", "voice_samples")):
            raise ValueError(f"{old} has face or voice references filed under that name. Nothing was renamed.")
        import voices  # noqa: PLC0415 -- voice centroids are keyed by name
        with voices._LOCK:
            if old in voices._load():
                raise ValueError(f"{old} has a voice reference filed under that name. Nothing was renamed.")
        try:
            asker, asker_entry = _identity(data, requested_by)
        except ValueError:
            raise ValueError("I could not place who is asking. Nothing was renamed.") from None
        if asker != old and not _owner_entry(data, asker, asker_entry):
            raise ValueError(f"Only {old} or Jasper can change {old}'s main name. Nothing was renamed.")
        if new == old:
            return {"renamed": False, "already": True, "name": old, "person_id": entry.get("person_id", "")}
        owners = {n.strip().casefold() for n in os.environ.get("ASTRA_OWNER_NAMES", _OWNER_DEFAULT).split(",") if n.strip()}
        if new.casefold() in owners or new.casefold() in _RENAME_RESERVED:
            raise ValueError(f"{new} is not a name I can give anyone else. Nothing was renamed.")
        case_only = new.casefold() == old.casefold()
        drop = set()
        for key, other in data.items():
            if key == old or not isinstance(other, dict):
                continue
            labels = [key, other.get("person_id", ""), other.get("given_name", "")] + list(other.get("aliases") or [])
            if not any(isinstance(lab, str) and lab and lab.casefold() == new.casefold() for lab in labels):
                continue
            if other.get("same_as") == old and other.get("renamed_to") and set(other) <= _RENAME_STUB_KEYS:
                drop.add(key)                # going back to a name this entry had before
                continue
            if other.get("same_as") == old:
                raise ValueError(f"{key} is a linked entry of {old} with its own record. Nothing was renamed.")
            raise ValueError(f"The name {new} already belongs to {key}. Nothing was renamed.")
        now = round(time.time(), 3)
        aliases = [a for a in (entry.get("aliases") or []) if isinstance(a, str) and a.casefold() != new.casefold()]
        if not case_only and old.casefold() not in [a.casefold() for a in aliases]:
            aliases.append(old)
        entry["aliases"] = aliases
        entry["name"] = new
        history = entry.get("rename_history")
        history = list(history) if isinstance(history, list) else []
        history.append({"from": old, "to": new, "at": now, "reason": reason, "requested_by": asker})
        entry["rename_history"] = history
        rebuilt: Dict[str, Any] = {}
        for key, value in data.items():   # same order; the entry keeps its place
            if key in drop:
                continue
            if key == old:
                rebuilt[new] = entry
                if not case_only:
                    stub = {"name": old, "same_as": new, "renamed_to": new, "renamed_at": now}
                    if entry.get("kind"):
                        stub["kind"] = entry["kind"]
                    rebuilt[old] = stub
                continue
            if isinstance(value, dict) and value.get("same_as") == old:
                value["same_as"] = new
                if value.get("renamed_to"):
                    value["renamed_to"] = new
            rebuilt[key] = value
        _save(rebuilt)
    import log_bridge  # noqa: PLC0415 -- the line reaches logs/astra.log
    log_bridge.logger("PEOPLE").info(
        "[PEOPLE] renamed %r -> %r (person_id %s, kind %s; asked by %r; reason: %s); %r kept as an alias and a link",
        old, new, str(entry.get("person_id", ""))[:8], kind, asker, reason or "-", old)
    return {"renamed": True, "name": new, "previous_name": old, "person_id": entry.get("person_id", ""),
            "kind": kind, "aliases": [a[:60] for a in aliases[:8]],
            "facts_kept": len(entry.get("facts") or []),
            "meaning": ("Only the main name changed. The entry, its id, facts and history are the same; "
                        f"{old} still finds it.")}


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
        if any(f.get("text") == text[:300] and _same_fact_scope(f) for f in facts):
            return False
        row = {"text": text[:300], "source": str(source)[:24],
               "at": round(time.time(), 3), **dialogue_context.metadata()}
        if category:
            row["category"] = str(category)[:16]
        facts.append(row)
        e["facts"] = facts
        _save(d)
        return True


def _same_fact_scope(record):
    """Dedup writes within their original audience, including legacy local facts."""
    if dialogue_context.is_discord():
        return dialogue_context.visible(record)
    if 'dialogue_context' not in record and 'dialogue_scope' not in record:
        return True
    return (dialogue_context.matches(record.get('dialogue_context'))
            and record.get('dialogue_scope') == dialogue_context.scope_key())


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
    if dialogue_context.is_discord():
        return {"current": "", "revisions": []}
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
                                  "at": round(time.time(), 3), **dialogue_context.metadata()}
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
    if isinstance(max_facts, bool) or not isinstance(max_facts, int) or max_facts < 0:
        raise ValueError('max_facts must be a nonnegative integer')
    given = str(name or "").strip()
    name = resolve(given)
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    if dialogue_context.is_discord():
        # Private/global identity history, camera observations, tone and the
        # vessel have no room boundary. Only independently stamped facts can
        # enter a remote biography.
        facts = [f for f in e.get('facts', []) if dialogue_context.visible(f)
                 and not f.get('superseded_at')]
        ab = " ".join(str(about or "").lower().split())
        cats = ('like', 'dislike', 'event', 'story', 'habit', 'relation', 'humour')
        cat = next((c for c in cats if c in ab), '')
        if cat:
            facts = [f for f in facts if str(f.get('category', '')).startswith(cat)]
        elif ab:
            hits = [f for f in facts if ab in str(f.get('text', '')).lower()]
            facts = hits or facts
        lines = [name + ' -- records from this Discord conversation.']
        lines.extend('  - ' + str(f.get('text', '')) for f in (facts[-max_facts:] if max_facts else []))
        last = e.get('last_conversation') or {}
        if dialogue_context.visible(last) and last.get('gist'):
            lines.append('  last conversation: ' + str(last['gist']))
        return '\n'.join(lines)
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
        _astra_note_catch('people.biography.tone', 957)   # ASTRA_CATCH_REPAIR_LOG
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
    for f in (facts[-max_facts:] if max_facts else []):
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
    if dialogue_context.is_discord():
        return []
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
            if not in_it and os.environ.get("ASTRA_WATCH_PRESENT", "1") != "0":
                present = ev.get("present")
                if present is None:
                    try:  # old record: work it out read-only, never written back
                        import watch_presence as _wpr  # noqa: PLC0415
                        present = _wpr.who_was_there(ev, live=False)
                    except Exception as e:  # noqa: BLE001
                        _astra_note_catch('people.shared_memories.present', 1028)   # ASTRA_WATCH_PRESENT
                        present = []
                in_it = any(str(n).lower() == who or resolve(str(n)).lower() == who for n in present)
            if not in_it:
                for h in (ev.get("heard") or []):
                    if str(h.get("voice") or "").lower() == who:
                        in_it = True
                        break
            if in_it:
                t = str(ev.get("title") or "the screen")[:60]
                out.append(f"watched {t} ({_ago(ev.get('started'))})")
    except Exception:  # noqa: BLE001
        _astra_note_catch('people.shared_memories.watch', 1028)   # ASTRA_CATCH_REPAIR_LOG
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
            _astra_note_catch('people.shared_memories.vessel', 1040)   # ASTRA_CATCH_REPAIR_LOG
    return out


def rhythm(name: str) -> str:
    """One honest sentence about when this person tends to be around.

    Empty while evidence is thin (<8 sightings or <3 distinct days) --
    before that I am still learning the house, and saying nothing is
    truer than guessing. Grounds my anticipation: 'something good is
    about to happen' can rest on when they actually tend to appear."""
    if dialogue_context.is_discord():
        return ""
    name = str(name or "").strip()
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    if str(e.get("kind") or "person") in ('agent', 'system', 'self', 'discord'):
        return ""  # these records cannot establish physical household presence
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
            if f.get("text") and not f.get("told") and dialogue_context.visible(f):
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
                if str(f.get("text") or "") == text and not f.get("told") and dialogue_context.visible(f):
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
    if dialogue_context.is_discord():
        d = {name: entry for name, entry in d.items() if isinstance(entry, dict)
             and any(dialogue_context.visible(row) for row in
                     list(entry.get('facts') or []) + list(entry.get('encounters') or []))}
    if not kinds and os.environ.get("ASTRA_PEOPLE_ONLY_PEOPLE", "1") != "0":
        # parts of me (the easel, my Discord ...) are kind "system"; they are not people
        return sorted(n for n, e in d.items()
                      if str((e or {}).get("kind") or "person") not in ("system", "self"))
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
    if dialogue_context.is_discord():
        facts = [f for f in (e.get('facts') or []) if f.get('text')
                 and not f.get('superseded_at') and dialogue_context.visible(f)]
        if not facts:
            return ''
        return ('About them in this room: ' + ' '.join(str(facts[-1]['text']).split()))[:max(40, int(cap or 240))]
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
