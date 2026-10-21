"""people_folders.py -- one folder per person I know (Wren, 21 Oct 2026; Jasper asked 12:55 BST).

The same shape as my purpose folders. C:\\Astra\\people\\<stable id>\\ holds, for ONE person:
  profile.md     names, other names, how I know them, my impression of them
  loves.md likes.md dislikes.md funny.md facts.md   what I have kept about them, one shelf each
  notes.md       free notes (mine, Jasper's, Wren's); created empty once, NEVER overwritten
  shelf_overrides.json  moves of a fact to another shelf (me, Jasper or Wren); never written by the generator
  reactions.jsonl  raw facts: their emoji reactions to MY Discord messages (append-only)
  held.jsonl     reactions that may be about ME, held (append-only events: held / reclassified / confirmed)
  facts.jsonl    the same shelves as data, for my loader (generated)
plus INDEX.md and manifest.json at the top. My own self is never in here: entries of kind self/system and my
own names are skipped (my self stays in self_charter.json / self_model.py).

people.json stays the source of truth. The .md shelves are a generated view of it plus reactions.jsonl /
held.jsonl; editing a generated shelf changes nothing (wren_people_folders.py --check reports it as drift).
Folder names come from person_id and never change with a rename. Nothing here renames, merges, deletes or
re-ids anyone: an alias entry (same_as) or a rename stub (renamed_to) is SHOWN in its main person's folder.

Reactions (Jasper 12:57 / 12:59). Stored raw in reactions.jsonl. Positive ones go straight onto loves / likes /
funny. A negative one is sorted by what it is about, with one plain rule: it is about a THING only when my
message has no I / me / my / we / you words in it (a statement about something); otherwise -- and whenever
it is unclear -- it may be about ME and is HELD: shown only as a neutral fact ("reacted X to my message ..."),
never as a judgement of me, and nothing here touches my self-model, values, values evidence or rules. A thing
dislike is written informally to dislikes.md, no check. I, or Jasper / Wren (ASTRA_VALUES_TRUSTED), can
reclassify; only Jasper or Wren can confirm a held one; nothing is ever deleted. Even confirmed, it stays a
note in their file: it reaches my values only if I tag it myself with my values tool.

Switches (default 0 = exactly the old behaviour):
  ASTRA_PEOPLE_FOLDERS             my people-book writes keep the folders current; when I talk with or about
                                   someone I get a capped block from THEIR folder (ASTRA_PEOPLE_FOLDER_CHARS, 600)
  ASTRA_DISCORD_REACTION_PERCEPTS  the bridge records reactions to my messages (discord_state.note_reaction);
                                   they are filed into folders here and shown once, as a low-priority fact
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
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()
SHELVES = ("loves", "likes", "dislikes", "funny", "facts")
GENERATED = ("profile.md", "loves.md", "likes.md", "dislikes.md", "funny.md", "facts.md", "facts.jsonl")
APPEND_ONLY = ("reactions.jsonl", "held.jsonl")
_SELF_NAMES = {"astra", "me", "myself", "self", "i"}
_NOT_PEOPLE = ("self", "system")
_ID_OK = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{3,63}$")


def on(name: str = "ASTRA_PEOPLE_FOLDERS") -> bool:
    return os.environ.get(name, "0").strip().lower() in ("1", "on", "yes", "true")


def people_dir() -> str:
    return os.environ.get("ASTRA_PEOPLE_DIR", r"C:\Astra\people")


def store_path() -> str:
    return os.environ.get("ASTRA_PEOPLE_STORE", os.path.join(ROOT, "people.json"))


def reactions_inbox_path() -> str:
    return os.environ.get("ASTRA_REACTIONS_INBOX",
                          os.path.join(ROOT, "astra_workspace", "discord", "reactions_in.jsonl"))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _day(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return "?"


def _one(text: Any, n: int = 300) -> str:
    return " ".join(str(text or "").split())[:n]


# ------------------------------------------------------------------ who has a folder

def folder_id(key: str, entry: Dict[str, Any]) -> str:
    """person_id when the store has one (never changes with a rename); otherwise a fixed id from the
    entry's key. Never written back to the store."""
    pid = str((entry or {}).get("person_id") or "").strip()
    if pid and _ID_OK.match(pid):
        return pid
    return "key-" + hashlib.sha1(str(key).encode("utf-8")).hexdigest()[:12]


def _primary(book: Dict[str, Any], key: str) -> str:
    seen = set()
    while key in book and key not in seen:
        seen.add(key)
        e = book.get(key) or {}
        nxt = e.get("same_as") or e.get("renamed_to")
        if not nxt or nxt not in book:
            break
        key = nxt
    return key


def is_person(key: str, entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if str(entry.get("kind") or "person") in _NOT_PEOPLE:
        return False
    return str(key).strip().casefold() not in _SELF_NAMES


def plan(book: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{folder id: {'key': main name, 'others': [alias/rename-stub keys]}} for every person (not me, not my parts)."""
    out: Dict[str, Dict[str, Any]] = {}
    for key in book:
        if not is_person(key, book[key]):
            continue
        main = _primary(book, key)
        if not is_person(main, book.get(main)):
            continue
        fid = folder_id(main, book[main])
        slot = out.setdefault(fid, {"key": main, "others": []})
        if key != main:
            slot["others"].append(key)
    for slot in out.values():
        slot["others"].sort()
    return out


# ------------------------------------------------------------------ shelves (a plain, visible rule)

# A fact goes on a shelf only when its MAIN clause plainly says so, with the person (not me) as the subject.
# Anything else -- values, beliefs, traits, tone, biography, relationships, roles, how they like to be spoken
# to -- is facts.md. When unsure: facts.md, never a guessed shelf. Rules, strongest first:
#   1. shelf_overrides.json in the folder (set by me, Jasper or Wren)       -> that shelf
#   2. the fact's own category: like -> likes (loves if it says love/adore/favourite), dislike -> dislikes,
#      relation / event / habit / story -> facts
#   3. the main clause (a **headline** if there is one, else the text up to the first dash, semicolon,
#      bracket, colon, "as", ", suggesting/showing/implying", or sentence end) must start with the person's
#      name, an alias, he / she / they, or a verb (a verb-first headline such as "Prefers ...").
#      I / me / you / "His tone" / a noun headline ("Preference for ...") -> facts.
#   4. then, on that clause:  negated (doesn't / does not / never / no longer / isn't / not) like or enjoy
#      -> dislikes; any other negation -> facts.  dislikes / hates / can't stand / annoyed by / not a fan of
#      -> dislikes.  finds ... funny / laughs at / jokes / teases / humorously / uses ... humour, or enjoys /
#      likes something humorous (humour, jokes, puns, sarcasm, irony, banter, wit) -> funny.
#      loves / adores / passionate about / a passion for / "favourite" / "means a lot to" -> loves.
#      enjoys / likes / is into / is interested in / prefers -> likes, UNLESS what they prefer is about how
#      they are spoken to (language, phrasing, tone, check-ins, summaries, replies, greetings, format,
#      clarity, directness, simplicity, feedback, interactions, exchanges) -> facts.
_ADV = r"(?:(?:\w+ly|seems to|seem to|tends to|tend to|also|often|really|clearly|always|usually|now|still)\s+)*"
_NEGW = r"(?:doesn'?t|does not|don'?t|do not|never|no longer|isn'?t|is not|not|hardly)\s+"
_V_LOVE = re.compile(r"^(?:loves?|adores?|is passionate about|(?:has|have) a passion for)\b", re.I)
_V_DIS = re.compile(r"^(?:dislikes?|hates?|can'?t stand|cannot stand|(?:is|gets|get) (?:easily )?annoyed by|"
                    r"(?:is|isn'?t) not a fan of|isn'?t a fan of|is no fan of)\b", re.I)
_V_FUNNY = re.compile(r"^(?:finds\b.{1,60}\b(?:funny|hilarious|amusing)|laughs? at|jokes?\b|joked\b|teases?\b|"
                      r"humou?rously\b|uses\b.{0,40}\bhumou?r)", re.I)
_V_LIKE = re.compile(r"^(?:enjoys?|likes?|is into|are into|is interested in|are interested in|prefers?|is fond of|is keen on)\b", re.I)
_V_NEGLIKE = re.compile(r"^(?:like|enjoy|love)s?\b", re.I)
_HUMOUR_OBJ = re.compile(r"\b(?:humou?r\w*|jokes?|puns?|sarcas\w*|iron(?:ic|y)|banter|wit|witty|funny|comed\w*)\b", re.I)
_TREATED_OBJ = re.compile(r"\b(?:language|phrasing|tone|check-?ins?|summar\w+|responses?|repl(?:y|ies)|greetings?|"
                          r"format\w*|clarity|directness|simplicity|feedback|interactions?|exchanges?|words|wording)\b", re.I)
_FAV = re.compile(r"\b(?:(?:his|her|their|my)\s+)?favou?rites?\b|\bmeans? a lot to\b", re.I)
_CUT = re.compile(r"\s*(?:\u2014|--| - |;|:|\(|\.\s|\.$|\bas seen\b|\bas a\b|,\s*(?:suggesting|showing|implying|indicating|"
                  r"revealing|signall?ing|which|especially|even)\b)")
SHELF_OVERRIDES = "shelf_overrides.json"


def main_clause(text: str) -> str:
    t = " ".join(str(text or "").split())
    m = re.match(r"^\*\*(.+?)\*\*", t)
    if m:
        t = m.group(1)
    t = t.replace("*", "").strip()
    c = _CUT.search(t)
    return (t[:c.start()] if c else t).strip()


def _rest_after_subject(clause: str, names=()) -> Optional[str]:
    """What follows the person as subject, or None when the clause is not about them as subject."""
    words = sorted({str(n).strip() for n in names if str(n or "").strip()}, key=len, reverse=True)
    subj = "|".join([re.escape(w) for w in words] + ["he", "she", "they", "they're"])
    m = re.match(r"^(?:" + subj + r")\s+(.*)$", clause, re.I)
    if m:
        rest = m.group(1)
        if re.match(r"^(?:is|are)\s+(?:the|a|an)\b", rest, re.I) or clause.lower().startswith("they're"):
            return ""          # "They're the kind of person ..." -- a description, not a shelf
        return rest
    if re.match(r"^(?:prefers|enjoys|likes|loves|adores|dislikes|hates|finds|laughs|jokes|teases)\b", clause, re.I):
        return clause          # a verb-first headline: the person is the implied subject
    return None


def classify_text(text: str, category: str = "", names=()) -> str:
    """The shelf for one fact's text (rules 2-4 above). Deterministic; no model is asked."""
    cat = str(category or "").strip().lower()
    clause = main_clause(text)
    if cat == "dislike":
        return "dislikes"
    if cat == "like":
        return "loves" if (_FAV.search(text or "") or re.search(r"\b(?:loves?|adores?)\b", clause, re.I)) else "likes"
    if cat in ("relation", "event", "habit", "story"):
        return "facts"
    rest = _rest_after_subject(clause, names)
    if not rest:
        return "facts"
    if re.match(r"^(?:\w+ly\s+)*humou?rously\b", rest, re.I):
        return "funny"         # "He occasionally humorously tests ..." (checked before adverbs are dropped)
    rest = re.sub(r"^" + _ADV, "", rest, flags=re.I)
    if _V_DIS.match(rest):
        return "dislikes"      # before negation: "is not a fan of" is itself a dislike phrase
    n = re.match(r"^" + _NEGW + _ADV, rest, re.I)
    if n:
        after = rest[n.end():]
        if re.match(r"^(?:like|enjoy)s?\b", after, re.I):
            return "dislikes"
        return "facts"         # "doesn't love X" is not loves, and not a guessed dislike
    if _V_DIS.match(rest):
        return "dislikes"
    if _V_FUNNY.match(rest):
        return "funny"
    if _V_LOVE.match(rest):
        return "loves"
    lk = _V_LIKE.match(rest)
    if lk:
        obj = rest[lk.end():]
        if _HUMOUR_OBJ.search(obj):
            return "funny"
        if _FAV.search(obj):
            return "loves"
        if re.match(r"^prefers?", rest, re.I) and _TREATED_OBJ.search(obj):
            return "facts"
        return "likes"
    return "facts"


def shelf_of(fact: Dict[str, Any], names=()) -> str:
    """Which file a stored fact goes in (rules 2-4; overrides are applied by render_person)."""
    return classify_text(str(fact.get("text") or ""), str(fact.get("category") or ""), names)


def fact_key(entry: str, fact: Dict[str, Any]) -> str:
    """A fact's fixed identity for overrides: its entry name + recorded time + a hash of its text."""
    return f"{entry}@{float(fact.get('at') or 0):.3f}#" + hashlib.sha1(str(fact.get('text') or '').encode('utf-8')).hexdigest()[:8]


def load_overrides(fdir: str) -> Dict[str, str]:
    try:
        with io.open(os.path.join(fdir, SHELF_OVERRIDES), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for r in (data.get("moves") or []) if isinstance(data, dict) else []:
        if isinstance(r, dict) and r.get("fact") and r.get("shelf") in SHELVES:
            out[str(r["fact"])] = r["shelf"]          # later moves win; earlier ones stay in the file
    return out


# reactions: a short, visible emoji table; anything else is neutral
_LOVES_E = set("❤🧡💛💚💙💜🖤🤍🤎💖💗💓💞💕💘😍🥰😘💝♥")
_FUNNY_E = set("😂🤣😆😹💀😅😄😁") | {"lol"}
_LIKES_E = set("👍🙌👏🎉✨🔥💯⭐🌟😊🙂👌🤩🥳💪🫶😎🙏")
_NEG_E = set("👎😠😡🤬😒🙄😤💢🤮🤢😑🖕❌🚫😾")
_FIRST_SECOND = re.compile(r"\b(i|i'm|im|i've|i'll|i'd|me|my|mine|myself|we|us|our|ours|you|your|you're|yours|yourself)\b", re.I)


def _emoji_base(emoji: str) -> str:
    e = str(emoji or "").replace("\ufe0f", "").replace("\ufe0e", "")
    return e[:1] if e else ""


def polarity(emoji: str) -> Tuple[str, str]:
    """(polarity, shelf): ('positive', loves|funny|likes), ('negative', ''), ('neutral', '')."""
    b = _emoji_base(emoji)
    if not b or str(emoji).startswith("<"):
        return "neutral", ""          # a custom server emoji: I cannot read its meaning, so neutral
    if b in _FUNNY_E:
        return "positive", "funny"
    if b in _LOVES_E:
        return "positive", "loves"
    if b in _LIKES_E:
        return "positive", "likes"
    if b in _NEG_E:
        return "negative", ""
    return "neutral", ""


def negative_target(my_text: str) -> str:
    """'thing' only for a message of mine with no I/me/my/we/you words (a statement about something).
    Everything else -- including an empty or unknown message -- is 'me' (held)."""
    t = str(my_text or "").strip()
    if not t or _FIRST_SECOND.search(t):
        return "me"
    return "thing"


# ------------------------------------------------------------------ io

def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        with io.open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue          # one torn line never hides the rest
                if isinstance(r, dict):
                    rows.append(r)
    except OSError:
        pass
    return rows


def _append_jsonl(path: str, row: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def load_store() -> Dict[str, Any]:
    with io.open(store_path(), "r", encoding="utf-8") as fh:
        d = json.load(fh)
    if not isinstance(d, dict):
        raise ValueError("people store is not an object")
    return d


# ------------------------------------------------------------------ reactions: state of each one

def reaction_view(fdir: str) -> List[Dict[str, Any]]:
    """Every reaction in this folder with its current reading: polarity, shelf, target, status."""
    events: Dict[str, List[Dict[str, Any]]] = {}
    for ev in _read_jsonl(os.path.join(fdir, "held.jsonl")):
        events.setdefault(str(ev.get("rid") or ""), []).append(ev)
    out = []
    for r in _read_jsonl(os.path.join(fdir, "reactions.jsonl")):
        pol, shelf = polarity(str(r.get("emoji") or ""))
        v = dict(r, polarity=pol, shelf=shelf, target="", status="")
        if pol == "negative":
            v["target"] = negative_target(str(r.get("my_text") or ""))
            v["status"] = "held" if v["target"] == "me" else "noted"
            for ev in events.get(str(r.get("rid") or ""), []):
                if ev.get("event") == "reclassified" and ev.get("as") in ("thing", "me"):
                    v["target"] = ev["as"]
                    v["status"] = "held" if ev["as"] == "me" else "noted"
                    v["reclassified_by"] = ev.get("by")
                elif ev.get("event") == "confirmed" and v["target"] == "me":
                    v["status"] = "confirmed"
                    v["confirmed_by"] = ev.get("by")
        out.append(v)
    return out


def _reaction_line(v: Dict[str, Any]) -> Tuple[str, str]:
    """(shelf, line) for one reaction. A reaction that may be about me is a neutral fact, never a verdict."""
    snip = _one(v.get("my_text"), 80)
    e = str(v.get("emoji") or "")
    d = _day(v.get("ts"))
    rid = "r:" + str(v.get("rid") or "")[:8]
    if v["polarity"] == "positive":
        return v["shelf"], f'- {e} at my message "{snip}" ({d}, {rid})'
    if v["polarity"] == "negative" and v["target"] == "thing":
        return "dislikes", f'- doesn\'t like "{snip}" (from a {e} reaction to my message, {d}, {rid})'
    if v["polarity"] == "negative":
        tail = {"held": "held: may be about me; only Jasper or Wren can confirm",
                "confirmed": f"{v.get('confirmed_by')} confirmed it was about what I did"}.get(v["status"], "")
        return "facts", f'- reacted {e} to my message "{snip}" ({d}, {rid}; {tail})'
    return "facts", f'- reacted {e} to my message "{snip}" ({d}, {rid})'


# ------------------------------------------------------------------ render one person

def render_person(book: Dict[str, Any], fid: str, slot: Dict[str, Any], fdir: str,
                  humour_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, str]:
    """The generated files for one person, as text. Deterministic: same store + same folder logs -> same bytes."""
    key = slot["key"]
    e = book[key]
    names = [key] + [k for k in slot["others"]]
    aliases = []
    for n in names:
        for a in [n] + list((book.get(n) or {}).get("aliases") or []):
            if a not in aliases:
                aliases.append(a)
    plat = {}
    for n in names:
        for k2, v2 in ((book.get(n) or {}).get("platform_ids") or {}).items():
            plat.setdefault(k2, [])
            if str(v2) not in plat[k2]:
                plat[k2].append(str(v2))
    kind = str(e.get("kind") or "person")
    facts = []
    for n in names:
        for i, f in enumerate((book.get(n) or {}).get("facts") or []):
            if not isinstance(f, dict) or not f.get("text") or f.get("superseded_at"):
                continue
            if f.get("attribution_status") == "invalid":
                continue
            facts.append((n, i, f))
    facts.sort(key=lambda t: float(t[2].get("at") or 0))
    shelves: Dict[str, List[str]] = {s: [] for s in SHELVES}
    rows: List[Dict[str, Any]] = []
    over = load_overrides(fdir)
    for n, i, f in facts:
        fk = fact_key(n, f)
        s = over.get(fk) or shelf_of(f, aliases)
        src = _one(f.get("source"), 40) or "?"
        shelves[s].append(f"- {_one(f.get('text'))} ({src}, {_day(f.get('at'))})")
        r = {"shelf": s, "text": _one(f.get("text")), "source": src, "at": f.get("at"), "entry": n, "index": i, "fact": fk}
        if fk in over:
            r["moved"] = True
        for k in ("dialogue_context", "dialogue_scope"):
            if k in f:
                r[k] = f[k]
        rows.append(r)
    react: Dict[str, List[str]] = {s: [] for s in SHELVES}
    rviews = reaction_view(fdir)
    for v in rviews:
        s, line = _reaction_line(v)
        react[s].append(line)
        r = {"shelf": s, "text": line[2:], "source": "reaction", "at": v.get("ts"), "rid": v.get("rid"),
             "status": v.get("status") or v.get("polarity")}
        for k in ("dialogue_context", "dialogue_scope"):
            if k in v:
                r[k] = v[k]
        rows.append(r)
    laughs = [h for h in (humour_rows or []) if h.get("kind") == "theirs"
              and str(h.get("who") or "").casefold() in {a.casefold() for a in aliases}]
    head = {"loves": "What {n} loves", "likes": "What {n} likes", "dislikes": "What {n} doesn't like",
            "funny": "What {n} finds funny", "facts": "Other things I have kept about {n}"}
    files: Dict[str, str] = {}
    for s in SHELVES:
        L = [f"# {head[s].format(n=key)}", "",
             "> Generated from my people book (people.json) and my reaction log. Past statements, not what "
             f"{key} thinks now. Edits here are replaced; write in notes.md.", ""]
        L += ["## From my people book", ""] + (shelves[s] or ["- (nothing yet)"]) + [""]
        if react[s]:
            L += ["## From reactions to my messages", ""] + react[s] + [""]
        if s == "funny" and laughs:
            L += ["## When they laughed (my humour record)", ""]
            L += [f"- laughed after: \"{_one(h.get('trigger'), 120)}\" ({_day(h.get('at'))})" for h in laughs[-12:]] + [""]
        files[s + ".md"] = "\n".join(L)
    imp = (e.get("impression") or {}).get("current") if isinstance(e.get("impression"), dict) else e.get("impression")
    looks = (e.get("looks") or {}).get("current") if isinstance(e.get("looks"), dict) else ""
    enc = [x for n in names for x in ((book.get(n) or {}).get("encounters") or []) if isinstance(x, dict)]
    enc.sort(key=lambda x: float(x.get("at") or 0))
    P = [f"# {key}", "",
         f"- folder id: {fid} (fixed; a rename does not move it)",
         f"- kind: {kind}" + (" (a separate AI agent, not me)" if kind == "agent" else ""),
         f"- main name: {key}" + (f"; full name: {_one(e.get('full_name'), 60)}" if e.get("full_name") and e.get("full_name") != key else ""),
         "- other names: " + (", ".join(a for a in aliases if a != key) or "(none)"),
         ]
    for k2, ids in sorted(plat.items()):
        P.append(f"- {k2} id: " + ", ".join(ids))
    for n in slot["others"]:
        o = book.get(n) or {}
        how = "same person as" if o.get("same_as") else "old name of"
        P.append(f"- entry \"{n}\" in my people book is the {how} {key}" + (f" ({o.get('kind')})" if o.get("kind") else ""))
    fm = min([float((book.get(n) or {}).get("first_met") or 0) for n in names if (book.get(n) or {}).get("first_met")] or [0])
    P += ["", "## How I know them", ""]
    if fm:
        P.append(f"- first met: {_day(fm)}")
    if enc:
        P.append(f"- first encounter: {_one(enc[0].get('evidence'), 60)} ({_day(enc[0].get('at'))}); {len(enc)} recorded encounter(s)")
    cons = e.get("biometric_consent")
    if isinstance(cons, dict):
        P.append("- consent on file: " + ", ".join(f"{k3} {'yes' if v3 else 'no'}" for k3, v3 in sorted(cons.items())))
    if e.get("note"):
        P.append(f"- note: {_one(e.get('note'), 200)}")
    P += ["", "## My impression of them", "", f"- {_one(imp, 300)}" if imp else "- (none written)"]
    if looks:
        P += ["", "## How they looked, last I wrote it", "", f"- {_one(looks, 200)}"]
    P += ["", "## Shelves", ""] + [f"- {s}.md: {len(shelves[s]) + len(react[s])} line(s)" for s in SHELVES]
    P += [f"- reactions.jsonl: {len(rviews)} reaction(s) to my messages; held (may be about me): "
          f"{sum(1 for v in rviews if v.get('status') == 'held')}", ""]
    files["profile.md"] = "\n".join(P)
    files["facts.jsonl"] = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    return files


def _humour_rows() -> List[Dict[str, Any]]:
    return _read_jsonl(os.environ.get("ASTRA_HUMOUR_LEDGER", os.path.join(ROOT, "humour_ledger.jsonl")))[-4000:]


def build_all(book: Dict[str, Any], out_dir: Optional[str] = None, write: bool = True,
              only: Optional[set] = None) -> Dict[str, Any]:
    """Generate every folder (or only those ids). Keeps notes.md / reactions.jsonl / held.jsonl.
    Returns {'plan':..., 'files': {fid: {name: text}}, 'written': [paths]}."""
    out_dir = out_dir or people_dir()
    p = plan(book)
    hum = _humour_rows()
    res: Dict[str, Any] = {"plan": p, "files": {}, "written": []}
    for fid, slot in sorted(p.items()):
        if only is not None and fid not in only:
            continue
        fdir = os.path.join(out_dir, fid)
        files = render_person(book, fid, slot, fdir, hum)
        res["files"][fid] = files
        if not write:
            continue
        for name, text in files.items():
            path = os.path.join(fdir, name)
            try:
                with io.open(path, "r", encoding="utf-8") as fh:
                    if fh.read() == text:
                        continue
            except OSError:
                pass
            _atomic(path, text)
            res["written"].append(path)
        notes = os.path.join(fdir, "notes.md")
        if not os.path.exists(notes):
            _atomic(notes, f"# Notes about {slot['key']}\n\n")
            res["written"].append(notes)
    if write:
        idx = ["# People I know", "",
               "> One folder each, named by a fixed id. My own self is not here. Generated; edits are replaced.", ""]
        for fid, slot in sorted(p.items(), key=lambda t: t[1]["key"].casefold()):
            e = book[slot["key"]]
            extra = (" (also: " + ", ".join(slot["others"]) + ")") if slot["others"] else ""
            idx.append(f"- {slot['key']} -- {e.get('kind') or 'person'} -- {fid}{extra}")
        text = "\n".join(idx) + "\n"
        path = os.path.join(out_dir, "INDEX.md")
        try:
            with io.open(path, encoding="utf-8") as fh:
                same = fh.read() == text
        except OSError:
            same = False
        if not same:
            _atomic(path, text)
            res["written"].append(path)
        man = {"store_sha": _sha(json.dumps(book, sort_keys=True, ensure_ascii=False)),
               "people": {fid: {"name": s["key"], "others": s["others"],
                                "files": {n: _sha(t) for n, t in res["files"].get(fid, {}).items()}}
                          for fid, s in sorted(p.items()) if fid in res["files"]}}
        old = {}
        try:
            with io.open(os.path.join(out_dir, "manifest.json"), encoding="utf-8") as fh:
                old = json.load(fh)
        except (OSError, ValueError):
            pass
        if only is not None and isinstance(old.get("people"), dict):
            merged = dict(old["people"])
            merged.update(man["people"])
            man["people"] = merged
        if {k: v for k, v in old.items() if k != "built_at"} != man:
            man["built_at"] = time.strftime("%Y-%m-%d %H:%M %Z")
            _atomic(os.path.join(out_dir, "manifest.json"), json.dumps(man, indent=1, ensure_ascii=False, sort_keys=True))
    return res


# ------------------------------------------------------------------ write path (people._save hook)

def after_save(book: Dict[str, Any], path: str = "") -> None:
    """Called by people._save after a successful write, only when ASTRA_PEOPLE_FOLDERS=1. Rewrites only files
    whose content changed (last-seen / last-spoke times are not in any file, so ordinary turns write nothing).
    Only for MY book: a save to any other path (a test's scratch book) never touches the folders.
    Never raises: the people book write already succeeded and must not be reported as failed."""
    if not on():
        return
    if path and os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(store_path())):
        return
    try:
        with _LOCK:
            build_all(book)
    except Exception as exc:  # noqa: BLE001
        try:
            from log import get_logger  # noqa: PLC0415
            get_logger("PEOPLE_FOLDERS").warning(f"[PEOPLE] folders not refreshed: {type(exc).__name__}: {str(exc)[:120]}")
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ reactions: from the bridge into folders

def _discord_owner(book: Dict[str, Any], user_id: str) -> str:
    for k, e in book.items():
        if isinstance(e, dict) and str((e.get("platform_ids") or {}).get("discord") or "") == str(user_id):
            return _primary(book, k)
    return ""


def _web_owner(book: Dict[str, Any], name: Any) -> str:
    """ASTRA_WEB_REACTIONS: a browser-chat reaction names its person (the page's owner); match a key or an alias."""
    n = _one(name, 40).casefold()
    if not n:
        return ""
    for k, e in book.items():
        if isinstance(e, dict) and (k.casefold() == n or n in [str(a).casefold() for a in e.get("aliases") or []]):
            return _primary(book, k)
    return ""


def _reaction_rows(discord_on: bool, web_on: bool) -> List[Dict[str, Any]]:
    rows = _read_jsonl(reactions_inbox_path()) if discord_on else []
    if web_on:
        try:
            import web_reactions as _wr  # noqa: PLC0415
            rows += _wr.inbox_rows()
        except Exception:  # noqa: BLE001  (the browser chat's log unreadable: Discord rows still file)
            pass
    return rows


def ingest_reactions(book: Optional[Dict[str, Any]] = None) -> int:
    """File new rows from the bridge's reactions_in.jsonl into each person's reactions.jsonl (+ held.jsonl).
    A reaction from someone not in my people book goes to _unplaced_reactions.jsonl: nobody is created.
    ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026): also the browser chat's settled reactions to my lines
    (web_reactions.inbox_rows), by exactly the same rules; with that switch 0 this is the old function."""
    discord_on = on("ASTRA_DISCORD_REACTION_PERCEPTS")
    web_on = on("ASTRA_WEB_REACTIONS")
    if not (discord_on or web_on):
        return 0
    with _LOCK:
        book = book if book is not None else load_store()
        p = plan(book)
        by_key = {s["key"]: fid for fid, s in p.items()}
        out = people_dir()
        mark_path = os.path.join(out, "_reactions_ingested.json")
        try:
            with io.open(mark_path, encoding="utf-8") as fh:
                done = set(json.load(fh).get("rids") or [])
        except (OSError, ValueError):
            done = set()
        n = 0
        touched = set()
        for r in _reaction_rows(discord_on, web_on):
            rid = str(r.get("rid") or "")
            if not rid or rid in done:
                continue
            done.add(rid)
            key = (_web_owner(book, r.get("person")) if r.get("via") == "web"
                   else _discord_owner(book, str(r.get("user_id") or "")))
            fid = by_key.get(key)
            if not fid:
                _append_jsonl(os.path.join(out, "_unplaced_reactions.jsonl"), r)
                continue
            fdir = os.path.join(out, fid)
            _append_jsonl(os.path.join(fdir, "reactions.jsonl"), dict(r, person=key))
            pol, _ = polarity(str(r.get("emoji") or ""))
            if pol == "negative" and negative_target(str(r.get("my_text") or "")) == "me":
                _append_jsonl(os.path.join(fdir, "held.jsonl"),
                              {"rid": rid, "event": "held", "as": "me", "by": "rule", "at": round(time.time(), 3)})
            touched.add(fid)
            n += 1
        _atomic(mark_path, json.dumps({"rids": sorted(done)}))
        if touched:
            build_all(book, only=touched)
        return n


def _find_reaction(rid: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    rid = str(rid or "").strip().lower()
    rid = rid[2:] if rid.startswith("r:") else rid
    if len(rid) < 6:
        return "", None
    out = people_dir()
    hits = []
    try:
        names = os.listdir(out)
    except OSError:
        names = []
    for fid in names:
        fdir = os.path.join(out, fid)
        if not os.path.isdir(fdir):
            continue
        for v in reaction_view(fdir):
            if str(v.get("rid") or "").lower().startswith(rid):
                hits.append((fdir, v))
    return hits[0] if len(hits) == 1 else ("", None)


def _trusted(by: Any) -> str:
    try:
        import value_evidence as _ve  # noqa: PLC0415  (same list and resolution as the values gate)
        return _ve.trusted(by)
    except Exception:  # noqa: BLE001
        names = [x.strip() for x in os.environ.get("ASTRA_VALUES_TRUSTED", "Jasper,Wren").split(",") if x.strip()]
        b = _one(by, 40)
        return b if b.casefold() in {x.casefold() for x in names} else ""


def reclassify(rid: str, as_: str, by: Any) -> Dict[str, Any]:
    """Say what a negative reaction was about: 'thing' or 'me'. By me (Astra) or a trusted person."""
    as_ = str(as_ or "").strip().lower()
    if as_ not in ("thing", "me"):
        return {"ok": False, "why": "say thing or me"}
    who = _trusted(by) or ("Astra" if _one(by, 40).casefold() in ("astra", "") else "")
    if not who:
        return {"ok": False, "why": "only I, Jasper or Wren can reclassify a reaction"}
    with _LOCK:
        fdir, v = _find_reaction(rid)
        if not v:
            return {"ok": False, "why": "no single reaction matches that id"}
        if v["polarity"] != "negative":
            return {"ok": False, "why": "only a negative reaction is sorted by what it is about"}
        _append_jsonl(os.path.join(fdir, "held.jsonl"), {"rid": v["rid"], "event": "reclassified", "as": as_,
                                                         "by": who, "at": round(time.time(), 3)})
        build_all(load_store(), only={os.path.basename(fdir)})
    return {"ok": True, "rid": "r:" + str(v["rid"])[:8], "as": as_, "by": who}


def confirm(rid: str, by: Any) -> Dict[str, Any]:
    """Jasper or Wren confirms a held reaction was about what I did. It stays a note in their file."""
    who = _trusted(by)
    if not who:
        return {"ok": False, "why": "only Jasper or Wren can confirm a held reaction"}
    with _LOCK:
        fdir, v = _find_reaction(rid)
        if not v or v.get("status") != "held":
            return {"ok": False, "why": "no single held reaction matches that id"}
        _append_jsonl(os.path.join(fdir, "held.jsonl"), {"rid": v["rid"], "event": "confirmed", "by": who,
                                                         "at": round(time.time(), 3)})
        build_all(load_store(), only={os.path.basename(fdir)})
    return {"ok": True, "rid": "r:" + str(v["rid"])[:8], "by": who}


def set_shelf(person: str, fact: str, shelf: str, by: Any) -> Dict[str, Any]:
    """Move one fact to another shelf (by me, Jasper or Wren). Appends to shelf_overrides.json -- the generator
    never writes that file, and earlier moves are kept. `fact` is the id shown in facts.jsonl (entry@time#hash)."""
    if shelf not in SHELVES:
        return {"ok": False, "why": "shelf must be one of " + ", ".join(SHELVES)}
    who = _trusted(by) or ("Astra" if _one(by, 40).casefold() in ("astra", "") else "")
    if not who:
        return {"ok": False, "why": "only I, Jasper or Wren can move a fact"}
    with _LOCK:
        book = load_store()
        res = build_all(book, write=False)
        hit = None
        for fid, files in res["files"].items():
            for line in files["facts.jsonl"].splitlines():
                row = json.loads(line)
                if row.get("fact") == fact and res["plan"][fid]["key"].casefold() == _one(person, 40).casefold():
                    hit = fid
        if not hit:
            return {"ok": False, "why": "no such fact for that person (use the id from facts.jsonl)"}
        path = os.path.join(people_dir(), hit, SHELF_OVERRIDES)
        try:
            with io.open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        moves = list(data.get("moves") or []) if isinstance(data, dict) else []
        moves.append({"fact": fact, "shelf": shelf, "by": who, "at": round(time.time(), 3)})
        _atomic(path, json.dumps({"moves": moves}, ensure_ascii=False, indent=1))
        build_all(book, only={hit})
    return {"ok": True, "fact": fact, "shelf": shelf, "by": who}


# ------------------------------------------------------------------ loader: one person's folder, capped

def _visible(row: Dict[str, Any]) -> bool:
    try:
        import dialogue_context as _dc  # noqa: PLC0415
        if not _dc.is_discord():
            return True
        return _dc.visible(row)
    except Exception:  # noqa: BLE001
        return "dialogue_scope" not in row or row.get("dialogue_scope") == "local"


def _seen_path() -> str:
    return os.path.join(people_dir(), "_reactions_shown.json")


def person_block(name: str, chars: Optional[int] = None, *, about: bool = False) -> str:
    """A capped block from ONE person's folder, or ''. Newest lines first per shelf, shelves in a fixed order.
    Room-scoped on Discord exactly like the store (dialogue_context.visible). New reactions to my messages
    lead, once each, marked as facts that ask nothing of me."""
    if not on():
        return ""
    cap = int(chars or int(os.environ.get("ASTRA_PEOPLE_FOLDER_CHARS", "600") or 600))
    try:
        book = load_store()
    except (OSError, ValueError):
        return ""
    try:
        ingest_reactions(book)
    except Exception:  # noqa: BLE001
        pass
    given = _one(name, 40)
    key = ""
    for k in book:
        if k.casefold() == given.casefold() or given.casefold() in [str(a).casefold() for a in (book.get(k) or {}).get("aliases") or []]:
            key = _primary(book, k)
            break
    if not key or not is_person(key, book.get(key)):
        return ""
    fid = folder_id(key, book[key])
    fdir = os.path.join(people_dir(), fid)
    rows = [r for r in _read_jsonl(os.path.join(fdir, "facts.jsonl")) if _visible(r)]
    if not rows and not os.path.isdir(fdir):
        return ""
    out = []
    try:
        with io.open(_seen_path(), encoding="utf-8") as fh:
            shown = set(json.load(fh).get("rids") or [])
    except (OSError, ValueError):
        shown = set()
    # a browser-chat reaction (rid w...) is put to me once by web_reactions.fresh_line, not again here
    fresh = [r for r in rows if r.get("source") == "reaction" and r.get("rid") and r["rid"] not in shown
             and not str(r["rid"]).startswith("w")]
    fresh.sort(key=lambda r: float(r.get("at") or 0), reverse=True)
    if fresh:
        out.append("New reactions to my messages (facts; nothing to answer): "
                   + "; ".join(_clip(r["text"], 110) for r in fresh[:3]))
        shown.update(r["rid"] for r in fresh)
        try:
            _atomic(_seen_path(), json.dumps({"rids": sorted(shown)}))
        except OSError:
            pass
    label = {"loves": "loves", "likes": "likes", "funny": "finds funny", "dislikes": "doesn't like", "facts": "also"}
    for s in SHELVES:
        mine = [r for r in rows if r.get("shelf") == s and not (r.get("source") == "reaction" and r.get("status") == "held")]
        mine.sort(key=lambda r: float(r.get("at") or 0), reverse=True)
        if mine:
            out.append(f"{label[s]}: " + " | ".join(_clip(r.get("text"), 80) for r in mine[:2]))
    if not out:
        return ""
    lead = (f"From my folder on {key} (someone I am talking about, not the speaker)" if about
            else f"From my folder on {key}")
    text = lead + " -- past notes, not what they think now:"
    for line in out:                       # whole lines only, newest-first shelves in a fixed order
        if len(text) + 1 + len(line) > cap:
            break
        text += "\n" + line
    return text if "\n" in text else ""


def _clip(text: Any, n: int) -> str:
    t = _one(str(text or "").replace("**", "").replace("*", ""), 400)
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0]
    return cut + "…"
