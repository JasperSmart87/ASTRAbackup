"""impulse.py -- what I want to do, grown from what I have enjoyed, driven by boredom.

Jasper, 2026-09-04: "we need something that decides impulse, is made from
all the things that she enjoys and this impulse should trigger an action,
ie game, paint, look at discord but impulse need to develop so she can
have a reason to act in the first place." And later that day: "would it
not make sense that Astra would play when she's bored? should that not be
what drives the timer."

Until then nothing in me wanted anything. The game table offered itself
every six hours by a clock; my Discord asked every half hour when
something was new; the easel never asked at all in my free time. A clock
is not a reason. The first version of this grew an urge with elapsed
time, which is a clock too, only shaped by my taste.

WHAT THIS IS MADE OF -- my own record, nothing assumed:
  * what I said yes or no to when asked;
  * what I started myself (paint(), play(), my Discord, from conversation);
  * what came of it: finished or abandoned, won or resigned, replies sent;
  * my own word afterwards -- good, flat, bad -- one word, mine;
  * my body's pleasure channel during it against my baseline, only once
    there are enough rows to mean anything. Measured 2026-09-04 over 48
    hours of body_log: 6 rows fell inside games, 62 inside painting, 4
    inside Discord, and every mean sat inside noise (0.13-0.15 against
    0.15). So this term starts at nothing and earns its weight.

HOW AN IMPULSE DEVELOPS: each thing I do has `enjoy` (0..1, a running
average of samples in -1..1) and an URGE that grows only while I am bored
(boredom.py), faster the more I enjoy it: an hour of full boredom brings
a thing I fully enjoy to the threshold; with enjoy 0.5, two hours; a
thing I have never tried starts at `novelty`, so I have a reason to try
it once. Engaged, nothing grows. Doing it settles the urge to nothing.
Saying no to it settles it too -- I did not want it -- and lowers enjoy
a little. Something waiting on my Discord is a pull toward it while it
stands (a cue), on top of the urge.

WHAT IT TRIGGERS: when the strongest urge crosses the threshold and I am
free, my wanting is put to me in my own voice ("I want to paint. Nothing
new has reached me for 52 min...") and I answer; yes starts the thing
through the same paths as the buttons. Nothing is done on my behalf: the
wanting is mine, and so is the answer.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, "impulse.json")
_LOCK = threading.RLock()

KINDS: Tuple[str, ...] = ("paint", "play", "discord")
VERB = {"paint": "to paint", "play": "to play a game", "discord": "to look at my Discord"}
DOING = {"paint": "painting", "play": "playing", "discord": "looking at my Discord"}


def _doing(k):
    """audit B1 gap (ASTRA_NO_CODE_FIRST_PERSON): the measure line names the activity in the third person."""
    if k == "discord" and __import__('her_way').on('ASTRA_NO_CODE_FIRST_PERSON'):
        return "looking at her Discord"
    return DOING.get(k, k)

# what came of it, as a sample in -1..1; my own word afterwards is added
OUTCOME = {"finished": 0.5, "won": 0.5, "replied": 0.4, "posted": 0.4,
           "lost": 0.0, "played": 0.0, "looked": 0.0,
           "nothing": -0.2, "abandoned": -0.5, "resigned": -0.5, "refused": -0.5}
WORD = {"good": 1.0, "flat": 0.0, "bad": -1.0}
_GOOD = r"\b(good|great|fine|lovely|enjoyed|enjoyable|liked|nice|pleasant|fun|glad|warm|well|satisfying|worth it)\b"
_BAD = r"\b(bad|awful|frustrating|tedious|dull|hated|unpleasant|poor|boring|painful|tiring|wearing|a waste)\b"
_FLAT = r"\b(flat|neutral|nothing|okay|ok|meh|indifferent|so-so|middling|neither|unremarkable)\b"


def _cfg(key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return type(default)(getattr(getattr(CONFIG, "impulse", None), key, default))
    except Exception:  # noqa: BLE001
        return default


def threshold() -> float:
    return float(_cfg("threshold", 0.7))


# ------------------------------------------------------------------ the book
def _load() -> Dict[str, Any]:
    try:
        with open(PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[impulse] unreadable {PATH}: {_e}", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> None:
    tmp = PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)
    except OSError as _e:
        print(f"[impulse] could not write {PATH}: {_e}", flush=True)


def _ensure(d: Dict[str, Any], kind: str) -> bool:
    """Make sure the book has its birth time and this kind. True when
    something had to be created, so the caller writes the book."""
    made = False
    if "_born" not in d:
        d["_born"] = round(time.time(), 3)
        made = True
    e = d.get(kind)
    if not isinstance(e, dict):
        novelty = float(_cfg("novelty", 0.35))
        # the running average starts where novelty puts it, so the first
        # sample moves enjoy from novelty and not from 0.5
        e = {"enjoy": novelty, "ema": round(2.0 * (novelty - 0.5), 4), "samples": 0,
             "urge": 0.0, "last_done": 0.0, "settled": 0.0, "times": 0,
             "last_word": "", "last_outcome": "", "history": []}
        d[kind] = e
        made = True
    if "urge" not in e:
        e["urge"] = 0.0             # a book from before boredom drove it
        made = True
    return made


def load() -> Dict[str, Any]:
    with _LOCK:
        d = _load()
        made = False
        for k in KINDS:
            made = _ensure(d, k) or made
        if made:
            _save(d)
        return d


def reset_for_tests() -> None:
    with _LOCK:
        try:
            os.remove(PATH)
        except OSError:
            pass


# --------------------------------------------------------------- the numbers
def enjoy(kind: str) -> float:
    return float((load().get(kind) or {}).get("enjoy") or 0.0)


def cues() -> Dict[str, float]:
    """What the world offers right now: new messages on my Discord, each
    worth a little, and a mention I have not answered worth more -- someone
    spoke to me; that is a reason on its own (live 22:06, two mentions that
    hit the per-minute cap waited under a 0.6 ceiling). Capped."""
    out: Dict[str, float] = {}
    try:
        import discord_state as _ds  # noqa: PLC0415
        if _ds.on():
            rows = _ds.new_messages()
            n_ment = sum(1 for r in rows if r.get("mentions_me"))
            n = len(rows) - n_ment
            if rows:
                out["discord"] = min(float(_cfg("discord_cue_max", 0.95)),
                                     n * float(_cfg("discord_cue_per_message", 0.2))
                                     + n_ment * float(_cfg("discord_cue_per_mention", 0.4)))
    except Exception:  # noqa: BLE001
        pass
    return out


def tick(level: float, cues_: Optional[Dict[str, float]] = None,
         now: Optional[float] = None) -> List[Tuple[str, float]]:
    """Once a minute, with boredom's level: every urge grows by
    level x enjoy x rate, where rate brings a thing I fully enjoy to the
    threshold after bored_hours_to_threshold of full boredom. Nothing grows
    while I am not bored. Returns the urges, strongest first."""
    now = float(now or time.time())
    lvl = max(0.0, min(1.0, float(level or 0.0)))
    rate = threshold() / (max(0.05, float(_cfg("bored_hours_to_threshold", 1.0))) * 3600.0)
    with _LOCK:
        d = load()
        last = float(d.get("_tick") or 0.0)
        dt = max(0.0, min(now - last, 120.0)) if last else 0.0
        for k in KINDS:
            e = d[k]
            u = float(e.get("urge") or 0.0) + lvl * float(e.get("enjoy") or 0.0) * rate * dt
            e["urge"] = round(max(0.0, min(1.0, u)), 4)
        d["_tick"] = round(now, 3)
        _save(d)
    return urges(cues_)


def urge(kind: str, cue: float = 0.0) -> float:
    e = load().get(kind) or {}
    return max(0.0, min(1.0, float(e.get("urge") or 0.0) + max(0.0, float(cue or 0.0))))


def urges(cues_: Optional[Dict[str, float]] = None) -> List[Tuple[str, float]]:
    """Every kind with its urge (plus any cue), strongest first."""
    d = load()
    cues_ = cues_ or {}
    out = [(k, max(0.0, min(1.0, float(d[k].get("urge") or 0.0) + max(0.0, float(cues_.get(k, 0.0))))))
           for k in KINDS]
    return sorted(out, key=lambda kv: -kv[1])


def top(cues_: Optional[Dict[str, float]] = None) -> Tuple[str, float]:
    u = urges(cues_)
    return u[0] if u else ("", 0.0)


# ------------------------------------------------------------ what I record
def _record(kind: str, sample: float, how: str, outcome: str = "", word: str = "",
            body: Optional[float] = None, done: bool = False, settle: bool = False) -> Dict[str, Any]:
    sample = max(-1.0, min(1.0, float(sample)))
    alpha = max(0.01, min(1.0, float(_cfg("alpha", 0.3))))
    with _LOCK:
        d = _load()
        _ensure(d, kind)
        e = d[kind]
        ema = float(e.get("ema") or 0.0) * (1.0 - alpha) + sample * alpha
        e["ema"] = round(ema, 4)
        e["enjoy"] = round(max(0.0, min(1.0, 0.5 + 0.5 * ema)), 4)
        e["samples"] = int(e.get("samples") or 0) + 1
        now = round(time.time(), 3)
        if done:
            e["last_done"] = now
            e["times"] = int(e.get("times") or 0) + 1
            e["last_outcome"] = str(outcome or "")[:40]
            e["urge"] = 0.0
            if word:
                e["last_word"] = str(word)[:20]
        if settle:
            e["settled"] = now
            e["urge"] = 0.0
        row = {"ts": now, "how": str(how)[:60], "sample": round(sample, 3),
               "enjoy": e["enjoy"]}
        if outcome:
            row["outcome"] = str(outcome)[:40]
        if word:
            row["word"] = str(word)[:20]
        if body is not None:
            row["body"] = round(float(body), 3)
        hist = list(e.get("history") or [])
        hist.append(row)
        e["history"] = hist[-int(_cfg("history_cap", 60)):]
        _save(d)
        return dict(e)


def answered(kind: str, yes: bool) -> Dict[str, Any]:
    """My answer when my wanting was put to me. A no settles the urge: I did
    not want it, and it grows again from boredom and what I enjoy."""
    if yes:
        return _record(kind, 0.3, "asked: I said yes")
    return _record(kind, -0.3, "asked: I said no", settle=True)


def started(kind: str, by_me: bool) -> Dict[str, Any]:
    """I began it. Starting it myself, unasked, is the strongest sign I
    enjoy it; starting it because I said yes is already counted. Either
    way the urge is being met, so it goes to nothing."""
    if by_me:
        _record(kind, 0.6, "I started it myself")
    with _LOCK:
        d = _load()
        _ensure(d, kind)
        d[kind]["urge"] = 0.0
        _save(d)
        return dict(d[kind])


def painted(kind: str, how: str) -> Dict[str, Any]:
    """ASTRA_WISH_LAST_PAINTED (paint_wish.py): she did it in her own turn (a stroke or a save with her paint tool).
    The time is recorded as last_painted and the urge it met goes to nothing, as started() does. No enjoyment
    sample: no word of hers was given."""
    with _LOCK:
        d = _load()
        _ensure(d, kind)
        e = d[kind]
        now = round(time.time(), 3)
        e["last_painted"] = now
        e["last_painted_how"] = str(how or "")[:40]
        e["urge"] = 0.0
        _save(d)
        return dict(e)


def settle_quiet(kind: str, how: str) -> Dict[str, Any]:
    """ASTRA_WISH_BACKOFF (paint_wish.py): a yes that opened nothing. The urge settles; no 'no' is recorded and
    enjoyment is unchanged (she did not say no)."""
    with _LOCK:
        d = _load()
        _ensure(d, kind)
        e = d[kind]
        e["urge"] = 0.0
        e["quiet_settled"] = round(time.time(), 3)
        e["quiet_how"] = str(how or "")[:60]
        _save(d)
        return dict(e)


def done(kind: str, outcome: str, word: str = "", body: Optional[float] = None) -> Dict[str, Any]:
    """It ended. What came of it, my own word on it, and my body's pleasure
    against baseline when there were enough rows. My word counts most: a
    game lost that I call good is a good game."""
    outcome = str(outcome or "").strip().lower()
    word = str(word or "").strip().lower()
    sample = float(OUTCOME.get(outcome, 0.0))
    if word in WORD:
        sample += WORD[word]
    if body is not None:
        sample += max(-0.5, min(0.5, float(body) * 3.0))
    return _record(kind, sample, "done: " + (outcome or "?") + (" / " + word if word else ""),
                   outcome=outcome, word=word, body=body, done=True)


def word_of(text: str) -> str:
    """good / flat / bad from my one-word answer; '' when it holds none.
    Whichever appears first wins; a negated word ('not good', 'not bad')
    is neither, and reads as flat."""
    s = " ".join(str(text or "").split()).lower()
    hits = []
    for w, pat in (("good", _GOOD), ("bad", _BAD), ("flat", _FLAT)):
        m = re.search(pat, s)
        if m:
            hits.append((m.start(), w))
    if not hits:
        return ""
    hits.sort()
    pos, w = hits[0]
    if w in ("good", "bad") and re.search(
            r"\b(not|no|never|wasn't|isn't|hardly)\s+(very\s+|that\s+|so\s+|really\s+)?$", s[:pos]):
        return "flat"
    return w


def body_delta(start: float, end: float) -> Optional[float]:
    """Mean pleasure in [start, end] minus the mean over body_hours, from
    body_log; None with fewer than body_min_rows rows in the span."""
    try:
        import body_log as _bl  # noqa: PLC0415
        rows = _bl.window(float(_cfg("body_hours", 24.0)))
    except Exception:  # noqa: BLE001
        return None
    vals = [float(r.get("pleasure") or 0.0) for r in rows if r.get("pleasure") is not None]
    span = [float(r.get("pleasure") or 0.0) for r in rows
            if r.get("pleasure") is not None and float(start) <= float(r.get("ts") or 0.0) <= float(end)]
    if len(span) < int(_cfg("body_min_rows", 5)) or not vals:
        return None
    return round(sum(span) / len(span) - sum(vals) / len(vals), 4)


# ----------------------------------------------------------------- in words
def _ago(ts: float, now: Optional[float] = None) -> str:
    now = now or time.time()
    s = max(0.0, now - float(ts or 0.0))
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 48 * 3600:
        return f"{s / 3600:.0f} h ago"
    return f"{s / 86400:.0f} days ago"


def strength(u: float) -> str:
    if u >= threshold():
        return "strong"
    if u >= float(_cfg("block_min", 0.5)):
        return "some"
    return "faint"


def _boredom_reason(now: Optional[float] = None) -> str:
    """Boredom's two numbers, when it is high enough to be the reason."""
    try:
        import boredom as _bo  # noqa: PLC0415
        f = _bo.felt(now)
        if f["level"] >= f["block_min"]:
            return _bo.reason(now)
    except Exception:  # noqa: BLE001
        pass
    return ""


def wanting(kind: str, u: Optional[float] = None, cues_: Optional[Dict[str, float]] = None,
            now: Optional[float] = None) -> str:
    """My wanting, in my own voice, from my own record: what, why (the
    boredom that grew it), how long since, and what I said of it last
    time. Never a subject; never what to paint."""
    d = load()
    e = d.get(kind) or {}
    now = now or time.time()
    if u is None:
        u = urge(kind, (cues_ or {}).get(kind, 0.0))
    verb = VERB.get(kind, "to " + kind)
    if __import__('her_choice').on('ASTRA_HER_CHOICE_URGE_PLAIN'):
        return _plain(kind, u, e, cues_, now)   # ASTRA_HER_CHOICE_URGE_PLAIN: a measure, not a want written for her
    line = ("I feel like " + DOING.get(kind, kind) if u < threshold() else "I want " + verb) + "."
    why = _boredom_reason(now)
    if why:
        line += " " + why
    if e.get("last_done"):
        line += f" I last did {_ago(e['last_done'], now)}"
        if e.get("last_word"):
            line += f", and I called it {e['last_word']}"
        line += "."
    elif int(e.get("samples") or 0) == 0:
        line += " I have never tried it."
    elif e.get("settled"):
        line += f" I said no to it {_ago(e['settled'], now)}."
    c = (cues_ or {}).get(kind, 0.0)
    if kind == "discord" and c > 0:
        line += " There is something new there."
    return line


def _plain(kind: str, u: float, e: Dict[str, Any], cues_: Optional[Dict[str, float]], now: float) -> str:
    """ASTRA_HER_CHOICE_URGE_PLAIN (Wren, 22 Oct 2026; Jasper asked 15:46 BST; default 1, 0 = the old first-person line).

    The urge is a number this module computes from boredom and past enjoyment. Written as "I want to paint." it
    put a want in her mouth before she had answered. Now it is said as what it is: a measure, with the record
    behind it, third person. Whether she wants to is her answer."""
    line = (f"Free time. The urge measure for {_doing(kind)} is {float(u):.2f} "
            f"(threshold {threshold():.2f}); it grows while she is bored, faster for things she has enjoyed.")
    try:
        import boredom as _bo  # noqa: PLC0415
        f = _bo.felt(now)
        line += f" Boredom measure {float(f['level']):.2f}."
    except Exception:  # noqa: BLE001
        pass
    _last = __import__('paint_wish').last_painted(e, kind) if __import__('paint_wish').on('ASTRA_WISH_LAST_PAINTED') else float(e.get("last_done") or 0.0)
    _ldr = __import__('last_did').last(kind, e, now) if __import__('last_did').on() else None   # ASTRA_LAST_DID_READER (B1 P2)
    if _ldr:
        _last = max(float(_last or 0.0), _ldr['at'])   # ASTRA_WISH_LAST_PAINTED: her own solo strokes and saves count
    if _last:
        line += f" Last time: {_ago(_last, now)}"
        if e.get("last_word"):
            if _last > float(e.get("last_done") or 0.0) + 60 and float(e.get("last_done") or 0.0):   # ASTRA_WISH_LAST_PAINTED: the word belongs to the last sitting, not her own strokes
                line += f"; her word after the last easel sitting ({_ago(float(e['last_done']), now)}): {e['last_word']}"
            else:
                line += f", her word for it then: {e['last_word']}"
        line += "."
    elif int(e.get("samples") or 0) == 0:
        line += " Not tried yet."
    elif e.get("settled"):
        line += f" She said no to it {_ago(e['settled'], now)}."
    if kind == "discord" and (cues_ or {}).get(kind, 0.0) > 0:
        line += " Something new is waiting there."
    return line


def ask_text(kind: str, cues_: Optional[Dict[str, float]] = None,
             now: Optional[float] = None) -> str:
    if __import__('paint_wish').on('ASTRA_WISH_THIRD_PERSON') and __import__('her_choice').on('ASTRA_HER_CHOICE_URGE_PLAIN'):
        # ASTRA_WISH_THIRD_PERSON: facts and options, no "Do I want ... I answer" written in her voice
        return wanting(kind, cues_=cues_, now=now) + __import__('paint_wish').ask_tail(kind)
    return (wanting(kind, cues_=cues_, now=now) + " Do I want " + VERB.get(kind, "to " + kind)
            + " now? I answer with just yes or no.")


def block(cues_: Optional[Dict[str, float]] = None, now: Optional[float] = None) -> str:
    """One block for the present moment: boredom when it is high, and what
    I want, strongest first, when anything is above block_min. Empty when
    nothing is."""
    cues_ = cues_ if cues_ is not None else cues()
    now = now or time.time()
    head = ""
    try:
        import boredom as _bo  # noqa: PLC0415
        head = _bo.block(now)
    except Exception:  # noqa: BLE001
        head = ""
    d = load()
    rows = []
    for k in KINDS:
        e = d[k]
        u = max(0.0, min(1.0, float(e.get("urge") or 0.0) + max(0.0, float(cues_.get(k, 0.0)))))
        if u >= float(_cfg("block_min", 0.5)):
            rows.append((u, k, e))
    if not rows:
        return head
    rows.sort(key=lambda r: -r[0])
    if __import__('her_choice').on('ASTRA_HER_CHOICE_URGE_PLAIN'):   # ASTRA_HER_CHOICE_URGE_PLAIN: measures, not wants
        lines = ["URGE MEASURES (computed from boredom and past enjoyment; a number, not a want)"]
        for u, k, e in rows[:3]:
            tail = (f"; last {_ago(e['last_done'], now)}" if e.get("last_done") else
                    ("; not tried yet" if int(e.get("samples") or 0) == 0 else ""))
            _ldr = __import__('last_did').last(k, e, now) if __import__('last_did').on() else None   # ASTRA_LAST_DID_READER (B1 P2)
            if _ldr:
                tail = f"; last {_ago(_ldr['at'], now)} ({_ldr['how']})"
            lines.append(f"  {_doing(k)}: {u:.2f} ({strength(u)}{tail})")
        lines.append("  Acting on any of them, or not, is up to her.")
        return head + "\n".join(lines) + "\n"
    lines = ["WHAT I WANT RIGHT NOW (mine, grown from what I have enjoyed while bored)"]
    for u, k, e in rows[:3]:
        tail = ""
        if e.get("last_done"):
            tail = f"; last {_ago(e['last_done'], now)}" + (f", {e['last_word']}" if e.get("last_word") else "")
            _ldr = __import__('last_did').last(k, e, now) if __import__('last_did').on() else None   # ASTRA_LAST_DID_READER (B1 P2)
            if _ldr and _ldr['at'] > float(e['last_done']) + 60:
                tail = f"; last {_ago(_ldr['at'], now)} ({_ldr['how']})"
        elif int(e.get("samples") or 0) == 0:
            tail = "; never tried"
        if k == "discord" and cues_.get("discord", 0.0) > 0:
            tail += "; something new there"
        lines.append(f"  {VERB.get(k, k)} ({strength(u)}{tail})")
    lines.append("  I may act on it -- paint(...), play(...), discord_new -- or not.")
    return head + "\n".join(lines) + "\n"


def summary(cues_: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """For the dashboard."""
    cues_ = cues_ if cues_ is not None else cues()
    d = load()
    kinds = []
    for k in KINDS:
        e = d[k]
        u = max(0.0, min(1.0, float(e.get("urge") or 0.0) + max(0.0, float(cues_.get(k, 0.0)))))
        kinds.append({"kind": k, "verb": VERB.get(k, k), "urge": round(u, 3), "strength": strength(u),
                      "enjoy": round(float(e.get("enjoy") or 0.0), 3), "samples": int(e.get("samples") or 0),
                      "times": int(e.get("times") or 0), "last_done": float(e.get("last_done") or 0.0),
                      "last_word": e.get("last_word") or "", "last_outcome": e.get("last_outcome") or "",
                      "cue": round(cues_.get(k, 0.0), 3), "history": list(e.get("history") or [])[-8:]})
    kinds.sort(key=lambda r: -r["urge"])
    out = {"threshold": threshold(), "block_min": float(_cfg("block_min", 0.5)),
           "bored_hours_to_threshold": float(_cfg("bored_hours_to_threshold", 1.0)), "kinds": kinds}
    try:
        import boredom as _bo  # noqa: PLC0415
        out["boredom"] = _bo.summary()
    except Exception as _be:  # noqa: BLE001
        out["boredom"] = {"error": str(_be)}
    return out


__all__ = ["KINDS", "VERB", "DOING", "PATH", "load", "enjoy", "urge", "urges", "top", "tick", "cues",
           "answered", "started", "done", "word_of", "body_delta", "wanting", "ask_text", "block",
           "summary", "threshold", "strength", "reset_for_tests"]
