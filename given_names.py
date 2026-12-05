"""Names people give me (learn-names batch 2026-10-13 18:20).

ASTRA_LEARN_GIVEN_NAMES (default 1): when someone on Discord (voice or typed)
clearly introduces themselves -- "I'm Morgan", "my name is Morgan", "call me
Morgan" -- or a person already in the conversation introduces the one other
person present -- "this is Morgan" -- I save that name for that ACCOUNT's
people entry (people.learn_given_name, the normal people.json write path) and
call them by it from then on: voice-call speaker labels, the NAMES line and
the how-known line. The registry key (their Discord name) never changes, so
memories stay with the same entry; the given name is added as an alias.
0 = nothing is detected, saved or relabelled: exactly the old behaviour.

False-positive guards (detect()):
  * only fixed introduction phrases; "I'm"/"I am"/"this is"/"meet" only at the
    start of the utterance (after an optional greeting) AND the name must end
    the clause (end, punctuation, "here", "by the way", "and");
  * the name must be written capitalised (Whisper and typing both do) and be
    2-20 letters, optionally hyphenated / with an apostrophe;
  * a stop list of common words ("I'm Tired", "I'm Fine", "This is Great") and
    my own names are rejected; words ending in -ing are rejected;
  * people.learn_given_name refuses owner entries (ASTRA_OWNER_NAMES /
    ASTRA_OWNER_DISCORD_IDS), non-Discord entries, linked aliases, and any
    name that already belongs to another entry or alias.
"""
from __future__ import annotations

import logging
import os
import re

import log_bridge  # noqa: E402  ASTRA_LOG_BRIDGE: these lines reach logs/astra.log
log = log_bridge.logger("LEARN_NAMES")


def on():
    return os.environ.get("ASTRA_LEARN_GIVEN_NAMES", "1").strip().lower() not in ("0", "off", "no", "false")


_NAME = r"([A-Za-z][A-Za-z'\u2019-]{1,19})"
_GREET = r"^\s*(?:(?:hi|hey|hello|hiya|yo|oh|well|so|um|uh|okay|ok|yeah|right)\b[\s,.!-]*)*"
_END = r"(?=\s*(?:$|[.!?,;:]|\bhere\b|\bby the way\b|\band\b|\bbtw\b))"
_SELF_ANY = re.compile(r"\b(?:my name is|my name's|my names|you can call me|just call me|call me|i go by|the name's)\s+"
                       + _NAME + _END, re.I)
_SELF_START = re.compile(_GREET + r"(?:i'm|i\u2019m|i am|im|it's|it\u2019s)\s+" + _NAME + _END, re.I)
_INTRO_START = re.compile(_GREET + r"(?:(?:everyone|guys|astra)[\s,]+)?(?:this is|meet|say hi to|say hello to)\s+"
                          + _NAME + _END, re.I)

STOP = set("""
a an the me you him her them us it this that here there back home out in on up down off over away done fine good
great ok okay sure sorry tired hungry happy sad bored busy free ready late early new old not just only also so very
really still gonna going about afraid alright all right well sick cold hot lost confused curious glad listening
talking trying doing thinking working playing watching waiting leaving joining coming staying sat sitting from
with without like literally actually basically kinda sorta pretty quite too always never maybe probably definitely
absolutely totally same different serious kidding joking nobody somebody someone anyone everyone everybody
nothing something anything everything what who why how when where which yes no yeah yep nope hmm um uh
alive dead awake asleep stuck sure amazing awesome cool nice fun funny weird strange interesting important
true false wrong right human real fake one two three four five six seven eight nine ten first last next
astra astrid astro astera star ash keeper wren bot ai discord user guest mate bro dude man woman boy girl
friend friends dad mum mom brother sister son daughter here hello hi hey bye
""".split())


def _good(name: str, original: str) -> str:
    n = name.strip("'\u2019-")
    if len(n) < 2 or not n[0].isupper() or re.search(r"['\u2019]s$", n, re.I):
        return ""
    if n.lower() in STOP or n.lower().endswith("ing") or n.isupper() and len(n) > 3:
        return ""
    return n[0].upper() + n[1:]


def detect(text: str):
    """('self', Name) / ('intro', Name) / None for one utterance."""
    t = " ".join(str(text or "").split())[:400]
    if not t:
        return None
    for kind, rx in (("self", _SELF_ANY), ("self", _SELF_START), ("intro", _INTRO_START)):
        m = rx.search(t) if rx is _SELF_ANY else rx.match(t)
        if m:
            name = _good(m.group(1), t)
            if name:
                return kind, name
    return None


def observe(speaker: str, text: str, others=None, where: str = "") -> str:
    """Learn a name from one utterance by `speaker` (their people key). `others`: the
    other people keys/display names present, for "this is X" (only when exactly one
    other person is present). Returns the people key that learned a name, or ''."""
    if not on():
        return ""
    hit = detect(text)
    if not hit:
        return ""
    kind, name = hit
    import people  # noqa: PLC0415
    target = speaker
    if kind == "intro":
        rest = [o for o in dict.fromkeys(str(o or "").strip() for o in (others or ())) if o and o != speaker]
        if len(rest) != 1:
            log.info("[LEARN_NAMES] %s introduced %r but %d other people are present; not guessing who",
                     speaker, name, len(rest))
            return ""
        target = rest[0]
    status = people.learn_given_name(target, name, source=("said by themselves" if kind == "self"
                                                           else "introduced by " + str(speaker)))
    if status == "learned":
        log.info("[LEARN_NAMES] learned name %r for %s (%s%s)", name, target,
                 "self-introduction" if kind == "self" else "introduced by " + str(speaker),
                 (", " + where) if where else "")
        return target
    log.info("[LEARN_NAMES] %r for %s not saved: %s", name, target, status)
    return ""


def called(key: str) -> str:
    """What I call this people entry. Switch off = the key itself."""
    key = str(key or "").strip()
    if not on() or not key:
        return key
    import people  # noqa: PLC0415
    return people.given_name(key) or key


def relabel(call_lines):
    """Call lines with each human's display name replaced by the name they gave me."""
    if not on():
        return call_lines
    out = []
    for line in call_lines or []:
        line = dict(line)
        if line.get("who") == "him" and line.get("name"):
            line["name"] = called(line["name"])
        out.append(line)
    return out


def how_known_note(key: str) -> str:
    if not on():
        return ""
    import people  # noqa: PLC0415
    g = people.given_name(key)
    if not g or g == key:
        return ""
    return "; they told me their name is " + g + ", so I call them " + g


def every_line_on():
    """ASTRA_LEARN_NAMES_EVERY_LINE (default 1; needs ASTRA_LEARN_GIVEN_NAMES): introductions are learned from
    every heard line in the call lines a turn carries, not only the line she answers. 0 = the answered line only."""
    return on() and os.environ.get("ASTRA_LEARN_NAMES_EVERY_LINE", "1").strip().lower() not in ("0", "off", "no", "false")


def observe_lines(call_lines, current=None):
    """Learn from each human call line by its display name (= the people key register_discord filed).
    `current` (name, text) is the turn's own line, observed separately, so it is not done twice."""
    if not every_line_on():
        return []
    learned = []
    humans = [str(l.get("name") or "").strip() for l in call_lines or [] if l.get("who") == "him"]
    for line in call_lines or []:
        if line.get("who") != "him":
            continue
        who, text = str(line.get("name") or "").strip(), str(line.get("text") or "")
        if not who or (current and (who, " ".join(text.split())) == (current[0], " ".join(str(current[1]).split()))):
            continue
        if detect(text) is None:
            continue
        got = observe(who, text, others=[h for h in humans if h != who], where="Discord voice, an earlier call line")
        if got:
            learned.append(got)
    return learned


def name_forms(display):
    """Every name a participant answers to: display name, registry aliases, linked primary, given name.
    For the voice addressing guess (ASTRA_VOICE_NAME_PREFIX_NOT_HERS)."""
    display = str(display or "").strip()
    forms = [display] if display else []
    try:
        import people  # noqa: PLC0415
        primary = people.resolve(display)
        forms += [primary] + people.aliases_of(display)
        g = people.given_name(display)
        if g:
            forms.append(g)
    except Exception as exc:  # noqa: BLE001
        log.warning("[LEARN_NAMES] names for %r unavailable: %s: %s", display, type(exc).__name__, exc)
    return list(dict.fromkeys(f for f in forms if f))
