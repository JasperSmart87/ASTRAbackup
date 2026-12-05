"""chat_fresh_pkg (Wren for Jasper, 29 Oct 2026). Four switches, each OFF unless its User env var is exactly "1".

  ASTRA_CHAT_DRY          llama.cpp DRY sampling (dry_multiplier 0.8, dry_base 1.75, dry_allowed_length 3,
                          dry_penalty_last_n 16384) on her human chat reply generations only: memory_agent opens
                          chat_scope() around the first native chat round (no tool results yet), the reply()
                          fallback and the text no-repeat regeneration. llm._slot_body() adds the fields only while
                          that scope is open on this thread AND the target is her own llama-server
                          (model_server.owns, as slot_pin). Tool rounds after receipts, JSON/experiment/background/
                          solo calls (they run on another thread or outside the scope) and the local transformers
                          path never get them. Punctuation, quotes, brackets, '_', '/', '-', '=' are sequence breakers,
                          so a repeated name/URL/JSON key is never penalised across those characters.
  ASTRA_CHAT_SELF_SHORT   recent_dialogue as the model is shown it (memory_agent._dialogue_view): each of HER past
                          replies to a person is cut to ~150 characters at a word boundary with a ' …' marker
                          (truncated flag set). What people said, unprompted lines and every other field are untouched.
                          Plus: a text-chat reply (not voice: voice_lean has its own) that nearly repeats one of her
                          last 3 replies is generated once more with a neutral note. One time only; the second draft is
                          kept whatever it says.
  ASTRA_GIST_PLAIN        brain._compact_history asks for the topics and people in plain words, no metaphors,
                          imagery or quotes, names kept.
  ASTRA_MARKS_EMPHASIS_SPOKEN  (with ASTRA_FORMAT_MARKS=1) format_marks.unspoken(): a *span* that is not a body
                          action is spoken as plain words; actions and (stage directions) are still not spoken.
                          The vessel lip-sync gets the same rule (astra_face_expressive.mjs isActionSpan).

  ASTRA_CHAT_TEMP         (optional, NOT set by APPLY): on chat reply generations inside chat_scope(), temperature 0.6
                          and min_p 0.05 instead of temp 0. Documented only.

Nothing here writes words for her: the regeneration note is a plain fact about the draft, and her second draft is
used as she wrote it. Off: every function returns its input unchanged / None / False.
"""
from __future__ import annotations

import contextlib
import difflib
import os
import re
import threading

DRY_FIELDS = {"dry_multiplier": 0.8, "dry_base": 1.75, "dry_allowed_length": 3, "dry_penalty_last_n": 16384,
              "dry_sequence_breakers": ["\n", ":", "\"", "'", "*", ".", ",", "/", "_", "-", "(", ")",
                                        "[", "]", "{", "}", "=", "`"]}
SELF_SHORT_CHARS = 150
REPEAT_RUN_WORDS = 12
REPEAT_RATIO = 0.9
REPEAT_LAST = 3

_local = threading.local()


def _on(name):
    return os.environ.get(name, "0").strip() == "1"


def dry_on():
    return _on("ASTRA_CHAT_DRY")


def temp_on():
    return _on("ASTRA_CHAT_TEMP")


def self_short_on():
    return _on("ASTRA_CHAT_SELF_SHORT")


def gist_plain_on():
    return _on("ASTRA_GIST_PLAIN")


# ------------------------------------------------------------------ ASTRA_CHAT_DRY / ASTRA_CHAT_TEMP
@contextlib.contextmanager
def chat_scope(active=True):
    """While open on this thread, her own-server requests carry the chat sampling fields (when a switch is on)."""
    prev = getattr(_local, "chat", False)
    _local.chat = bool(active) and (dry_on() or temp_on())
    try:
        yield
    finally:
        _local.chat = prev


def in_scope():
    return bool(getattr(_local, "chat", False))


def chat_temp(temp):
    """ASTRA_CHAT_TEMP: 0.6 for a chat reply generation inside chat_scope(); otherwise `temp` itself."""
    return 0.6 if (temp_on() and in_scope()) else temp


def _own(url):
    try:
        import slot_pin as _sp  # noqa: PLC0415
        return bool(_sp._own(url))
    except Exception:  # noqa: BLE001 -- unknown target: nothing added
        return False


def with_sampling(body, url):
    """extra_body for one request: `body` itself (same object) unless a chat scope is open on this thread, a switch is
    on and `url` is her own llama-server; then a new dict with the DRY (and/or min_p) fields added."""
    if not in_scope() or not (dry_on() or temp_on()) or not _own(url):
        return body
    out = dict(body or {})
    if dry_on():
        for k, v in DRY_FIELDS.items():
            out[k] = list(v) if isinstance(v, list) else v
    if temp_on():
        out["min_p"] = 0.05
        out["temperature"] = 0.6   # in the JSON body, after the call's own temperature: llama-server reads this one
    return out


# ------------------------------------------------------------------ ASTRA_CHAT_SELF_SHORT
def _cut(text, limit=SELF_SHORT_CHARS):
    s = str(text or "")
    if len(s) <= limit:
        return s, False
    head = s[:limit]
    sp = head.rfind(" ")
    if sp >= limit * 0.6:
        head = head[:sp]
    return head.rstrip(" ,;:—-") + " …", True


_REPLY_KEYS = ("astra_replied", "you_replied")
_SAID_KEYS = ("said", "they_said")


def self_short(view):
    """A copy of a recent_dialogue view with HER replies to people cut to ~150 chars. Off, or not a view: `view` itself."""
    if not self_short_on() or not isinstance(view, dict) or not isinstance(view.get("exchanges"), list):
        return view
    out = dict(view)
    rows = []
    for e in view["exchanges"]:
        if not isinstance(e, dict):
            rows.append(e)
            continue
        said = next((e.get(k) for k in _SAID_KEYS if k in e), None)
        key = next((k for k in _REPLY_KEYS if k in e), None)
        if key is None or not str(said or "").strip():
            rows.append(e)                 # an unprompted line of hers (nobody spoke) stays as it is
            continue
        cut, was = _cut(e.get(key))
        if not was:
            rows.append(e)
            continue
        n = dict(e)
        n[key] = cut
        tr = dict(n.get("truncated") or {}) if isinstance(n.get("truncated"), dict) else {}
        tr[key] = True
        n["truncated"] = tr
        rows.append(n)
    out["exchanges"] = rows
    return out


_WORDS = re.compile(r"[a-z0-9’']+")


def _norm_words(text):
    s = re.sub(r"\*+", " ", str(text or "").lower())
    return _WORDS.findall(s)


def shared_run(a, b):
    """Longest run of consecutive normalised words two texts share."""
    wa, wb = _norm_words(a), _norm_words(b)
    if not wa or not wb:
        return 0
    m = difflib.SequenceMatcher(None, wa, wb, autojunk=False).find_longest_match(0, len(wa), 0, len(wb))
    return m.size


def near_repeat_text(reply, previous):
    """The earlier reply this one nearly repeats (a shared run of >= 12 words, or ratio >= 0.9), else ''."""
    wa = _norm_words(reply)
    if len(wa) < REPEAT_RUN_WORDS:
        return ""
    for old in reversed([p for p in (previous or []) if str(p or "").strip()][-REPEAT_LAST:]):
        if shared_run(reply, old) >= REPEAT_RUN_WORDS:
            return str(old)
        if difflib.SequenceMatcher(None, " ".join(wa), " ".join(_norm_words(old)), autojunk=False).ratio() >= REPEAT_RATIO:
            return str(old)
    return ""


def previous_replies(statements):
    """Her last replies (full as recorded in the raw view, before any self_short), oldest first."""
    rows = (statements or {}).get("exchanges") if isinstance(statements, dict) else None
    out = []
    for e in rows or []:
        if isinstance(e, dict):
            t = next((e.get(k) for k in _REPLY_KEYS if k in e), "")
            if str(t or "").strip():
                out.append(str(t))
    return out[-REPEAT_LAST:]


def repeat_note(old):
    """A plain fact about the draft for the one regeneration -- not in her voice, no wording given."""
    return ("\nREPEAT CHECK (system note): the first draft of this reply repeated long stretches of an earlier reply "
            "in this conversation word for word. The earlier reply was: " + str(old)[:400].replace("\n", " ")
            + " -- this is a second draft; the earlier wording is already in the conversation.")


def text_no_repeat(llm, user_text, system, content, statements, *, voice=False, log=None, max_tokens=None):
    """ASTRA_CHAT_SELF_SHORT: (content, regenerated). One regeneration when a text reply nearly repeats one of her
    last 3 replies. Off, voice, or no repeat: (content, False)."""
    if not self_short_on() or voice or not str(content or "").strip():
        return content, False
    old = near_repeat_text(content, previous_replies(statements))
    if not old:
        return content, False
    if log:
        log.info(f"[CHAT_FRESH] text reply repeats {shared_run(content, old)} words of an earlier reply; regenerating once")
    try:
        with chat_scope():
            again = llm.query(user_text, system=str(system or "") + repeat_note(old), temp=chat_temp(0),
                              allow_type_fallback=False, **({"max_tokens": max_tokens} if max_tokens else {})) or ""
    except Exception as exc:  # noqa: BLE001
        if log:
            log.warning(f"[CHAT_FRESH] regeneration failed, keeping the first draft: {type(exc).__name__}: {exc}")
        return content, False
    try:
        import llm as _llm_mod  # noqa: PLC0415
        if _llm_mod.is_stand_in(again):
            return content, False
    except Exception:  # noqa: BLE001
        pass
    if not str(again).strip():
        return content, False
    return again, True


# ------------------------------------------------------------------ ASTRA_GIST_PLAIN
GIST_ASK = "\n\nTwo short sentences. What have we been talking about? Keep names."
GIST_ASK_PLAIN = ("\n\nTwo short sentences in plain words: which topics came up and who took part. "
                  "No metaphors, no imagery, no quotes. Keep names.")


def gist_ask():
    return GIST_ASK_PLAIN if gist_plain_on() else GIST_ASK


_SCOPE_EMPTY = {"n": 0, "off": False}


def _empty(out):
    return out is None or out == "" or (isinstance(out, tuple) and len(out) == 2 and not out[0] and not out[1])


def scoped(active, fn, *args, **kw):
    """fn(*args, **kw), inside chat_scope() when `active` and a sampling switch is on. Off: exactly fn(*args, **kw).
    Safety net: llm swallows request errors and returns empty, so a server that rejects a sampling field would give
    her an empty reply. An empty result inside the scope is followed by the same call without the scope (her normal
    call); after 2 such in a row the scope stays off until restart, logged once."""
    if not active or not (dry_on() or temp_on()) or _SCOPE_EMPTY["off"]:
        return fn(*args, **kw)
    kw2 = dict(kw)
    with chat_scope(True):
        if "temp" in kw2:
            kw2["temp"] = chat_temp(kw2["temp"])
        out = fn(*args, **kw2)
    if not _empty(out):
        _SCOPE_EMPTY["n"] = 0
        return out
    _SCOPE_EMPTY["n"] += 1
    if _SCOPE_EMPTY["n"] >= 2:
        _SCOPE_EMPTY["off"] = True
        try:
            import log as _log  # noqa: PLC0415
            _log.get_logger("CHAT_FRESH").warning("chat_fresh: 2 empty chat replies in a row with DRY/temp fields; "
                                                  "those fields are off until restart")
        except Exception:  # noqa: BLE001
            pass
    return fn(*args, **kw)
