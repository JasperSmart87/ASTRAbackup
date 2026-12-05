"""Voice-call turn context (voice batch 2026-10-13).

ASTRA_VOICE_LEAN_PROMPT (default 1): a Discord voice turn skips the bulky full
[BOOKS] and [BODY_STATE] re-reads. Instead the reply sees the last call lines
first (oldest first, his newest words last) and a meaningful slice of my own
side -- what is on my mind, what I am doing, a brief line from my books
(at most OWN_MAX chars) -- framed as: answer what he just said, and feel free to
add my own thoughts. 0 = the old prompt exactly (full re-reads, no call lines).

ASTRA_VOICE_NO_REPEAT (default 1): only a near-verbatim copy (similarity >=
ASTRA_VOICE_NO_REPEAT_RATIO, default 0.9) of one of my last 3 spoken voice
replies in this call is regenerated, once, with that wording named as the one
not to reuse. Returning to a topic or building on an earlier point is never
blocked. 0 = no comparison, no regeneration.

Voice conversation drafts (Wren, 19 Oct 2026; every switch default 0 = the behaviour above exactly):
ASTRA_VOICE_REPEAT_SPOKEN   the repeat check compares like with like: the draft is cut to what would
                            actually be spoken (cap_chars(cap_reply(draft))) before it is compared with
                            the spoken lines I saved, and a repeated OPENING sentence (>= 6 words,
                            similarity >= ASTRA_VOICE_REPEAT_OPENING_RATIO, default 0.85) also counts.
                            The last 5 spoken replies are kept instead of 3.
ASTRA_VOICE_CAP_CLEAN       I am told my spoken limit (two sentences, about ten seconds), so a line that
                            got cut off is not denied (the cut itself: discord_voice_text.cap_chars).
ASTRA_VOICE_OWN_SIDE_DRIVE  my own side is mine to bring up, not a mandate every turn: offered in full
                            when he asks about me, held back once I have already talked about it twice
                            in the last lines, otherwise one short line.
ASTRA_VOICE_CALL_LINES      how many call lines the bridge may send (default 6, at most 16). The app
                            must accept at least what the bridge sends: both read it at start.

Voice follow package (Wren, 19 Oct 2026 19:10; default 0 = the behaviour above exactly):
ASTRA_VOICE_REPAIR          his correction ("you're repeating", "cut off", "I'm asking...", "goodbye") is a
                            soft interrupt: my own side stays out this turn and the next 2, and I am given
                            checked facts (my last spoken lines and whether they matched, what was never
                            heard, the question he is pressing, that he is leaving). A phrase I keep bringing
                            up myself (3 of my last 5 lines) is named as covered for the rest of the call.
ASTRA_VOICE_GEN_TOKENS      voice turns only: the spoken-reply generations are capped at this many tokens
                            (recommended 80); an unfinished last sentence is dropped. 0/unset = as before.

Voice answer-first package (Wren, 19 Oct 2026 22:35; default 0 = the behaviour above exactly):
ASTRA_VOICE_PLAIN_LINES     the limit and own-side lines without "the thing that matters" / "matters more"
                            (22:17-22:20 she opened 4 of 8 drafts with "your question is the first thing that
                            matters right now"), the limit line states the real budget, and one line: open
                            with my answer, not with being here, listening, or my voice.
ASTRA_VOICE_REPEAT_SHAPE    a spoken opening with the same SHAPE as one of my last spoken lines (both only
                            presence/acknowledgement, or 3 of the first 4 words the same with a content word
                            among them, not his own words) is dropped when the rest of the draft has content,
                            else rewritten once (the existing rewrite). Logged [VOICE_NO_REPEAT].
ASTRA_VOICE_ABOUT_ME        his question about me (how I am, my day, what I have been thinking about, my
                            story) keeps my own side even on a correction turn (REPAIR blanked it at 22:18:18
                            and 22:19:36, both times he was asking exactly that), counts as an invitation for
                            OWN_SIDE_DRIVE, and "I'm trying to ask..." / "I want to know..." count as re-asking.

Call-leave-and-hook package (Wren, 20 Oct 2026 00:45; default 0 = the behaviour above exactly):
ASTRA_VOICE_TOPIC_STEER     (needs ASTRA_VOICE_REPAIR) a covered topic that has come up in >= ASTRA_VOICE_TOPIC_STEER_MIN
                            (default 3) of my spoken lines in this call, and that he did not bring up just now, is named
                            with that count as a checked fact, and I answer what he just said without it (00:31 call:
                            "rhythmic simulations / asymmetrical harmony / constraints" in 11 of 15 lines while the
                            covered line was already in the prompt every turn).
ASTRA_VOICE_REPEAT_FULL     the repeat check also catches the same POINT said again in other words: a sentence pair of
                            the spoken draft and one of my last spoken lines alike (>= ASTRA_VOICE_REPEAT_FULL_SENT,
                            0.55) AND >= 40% of the shorter line's content words shared (>= 5, his words not counted),
                            or one sentence near-verbatim (>= 0.8, >= 6 words). Then the one existing rewrite, told it
                            is the same point (00:37:23 "my system doesn't just do, it questions. Most systems either
                            follow rules ... or adapt without ..." after 00:36:54 said exactly that).
ASTRA_VOICE_NO_FAKE_ACTION  a line in the prompt (I only say I'm running/showing/doing something when a tool did it this
                            turn), and a spoken draft that narrates a live action with no tool receipt this turn gets
                            the one rewrite with that fact (00:34:53 "I'm diving into the simulation now ... the first
                            shift is already visible", 0 tool receipts). brain.think passes the receipts.
(ASTRA_VOICE_DROP_NAME_OPENER is in discord_voice_text.cap_reply.)
"""
from __future__ import annotations

import contextvars
import difflib
import logging
import os
import re
import threading
from collections import OrderedDict, deque
from contextlib import contextmanager

import log_bridge  # noqa: E402  ASTRA_LOG_BRIDGE: these lines reach logs/astra.log
log = log_bridge.logger("VOICE_LEAN")

OWN_MAX = 800
BOOKS_SLICE = 300
CALL_LINES = 6
RECENT_REPLIES = 3
_CTX = contextvars.ContextVar("astra_voice_turn", default=None)
_LOCK = threading.Lock()
_SPOKEN: "OrderedDict[str, deque]" = OrderedDict()

DIRECTIVE = ("\nVOICE CALL: I am speaking aloud in a live Discord voice call. The evidence item voice_call.recent_lines "
             "holds the most recent call lines, oldest first; his last line is what he just said. Answer what he just said "
             "directly first, in a few natural spoken sentences. Then feel free to add my own thoughts, opinions or something "
             "from my own side (voice_call.my_own_side) when it fits. Do not describe the call, the audio or his voice "
             "unless he asks about them.")


def _on(name):
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "no", "false")


def lean_on():
    return _on("ASTRA_VOICE_LEAN_PROMPT")


def no_repeat_on():
    return _on("ASTRA_VOICE_NO_REPEAT")


def repeat_ratio():
    try:
        value = float(os.environ.get("ASTRA_VOICE_NO_REPEAT_RATIO", "0.9"))
    except ValueError:
        value = 0.9
    return min(1.0, max(0.5, value))


def _flag(name):
    """Voice conversation drafts (19 Oct 2026): default 0 = off, the old behaviour exactly."""
    return os.environ.get(name, "0").strip().lower() in ("1", "on", "yes", "true")


def repeat_spoken_on():
    return _flag("ASTRA_VOICE_REPEAT_SPOKEN")


def cap_clean_on():
    return _flag("ASTRA_VOICE_CAP_CLEAN")


def own_side_drive_on():
    return _flag("ASTRA_VOICE_OWN_SIDE_DRIVE")


def call_lines_max():
    """ASTRA_VOICE_CALL_LINES (default 6 = CALL_LINES, as before; 1..16)."""
    try:
        return min(16, max(1, int(os.environ.get("ASTRA_VOICE_CALL_LINES", str(CALL_LINES)))))
    except ValueError:
        return CALL_LINES


def opening_ratio():
    try:
        value = float(os.environ.get("ASTRA_VOICE_REPEAT_OPENING_RATIO", "0.85"))
    except ValueError:
        value = 0.85
    return min(1.0, max(0.6, value))


OPENING_MIN_WORDS = 6
RECENT_REPLIES_SPOKEN = 5


def spoken_form(reply):
    """What would actually be spoken of this draft: the same cut discord_voice_api applies before
    it saves my spoken line (cap_chars(cap_reply(...)))."""
    try:
        from discord_voice_text import cap_chars, cap_reply  # noqa: PLC0415
        return cap_chars(cap_reply(str(reply or "")))
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_LEAN] spoken form unavailable, comparing the draft: %s: %s", type(exc).__name__, exc)
        return str(reply or "")


def _opening(text):
    try:
        from discord_voice_text import split_sentences  # noqa: PLC0415
        parts = split_sentences(text)
    except Exception:  # noqa: BLE001
        parts = re.split(r"(?<=[.!?])\s+", str(text or ""))
    return parts[0] if parts else ""


@contextmanager
def use(payload):
    token = _CTX.set(payload)
    try:
        yield payload
    finally:
        _CTX.reset(token)


def current():
    value = _CTX.get()
    return value if isinstance(value, dict) else None


def lean_active():
    value = current()
    return bool(value and value.get("lean"))


def clean_lines(value):
    """The bridge's last call lines. None when absent; ValueError when malformed.
    ASTRA_GROUP_ROSTER: a line's "to" (who it was said to) is kept too. 0 = dropped, as before."""
    if value is None:
        return None
    most = call_lines_max()   # ASTRA_VOICE_CALL_LINES (default 6 = CALL_LINES)
    if not isinstance(value, list) or len(value) > most:
        raise ValueError("recent_call must be a list of at most %d lines" % most)
    roster = group_roster_on()
    out = []
    for item in value:
        if (not isinstance(item, dict) or item.get("who") not in ("him", "her")
                or not isinstance(item.get("name"), str) or len(item["name"]) > 80
                or not isinstance(item.get("text"), str) or len(item["text"]) > 400):
            raise ValueError("invalid recent_call line")
        line = {"who": item["who"], "name": " ".join(item["name"].split()),
                "text": " ".join(item["text"].split())}
        if roster and "to" in item:
            if not isinstance(item["to"], str) or len(item["to"]) > 80:
                raise ValueError("invalid recent_call line")
            line["to"] = " ".join(item["to"].split())
        if "voice" in item:   # WAK-44: whose voice the line seemed to be (voice_heard; ASTRA_VOICE_PERCEPTS)
            import voice_heard  # noqa: PLC0415
            note = voice_heard.clean_voice_note(item["voice"])
            if note:
                line["voice"] = note
        out.append(line)
    return out


# ---- ASTRA_GROUP_ROSTER (group presence, 2026-10-17; default 0 = the old prompt exactly) ----
# The call lines reach the prompt as "Morgan (mesx7235) to Jasper (Jaspie): ..." instead of
# {"who": "him", ...}, with everyone in the call named and one line saying who this turn was
# said to and why the bridge thinks so. Names come from her people book (given names, linked
# main names), read-only.
GROUP_DIRECTIVE = ("\nVOICE CALL: I am speaking aloud in a live Discord voice call. The evidence item "
                   "voice_call.recent_lines holds the most recent call lines, oldest first, each written "
                   "'speaker to listener: words'; 'me' is me. Lines one person said to another were not said "
                   "to me: I do not answer them unless I am asked. The last line is what %s just said to me. "
                   "Answer %s directly first, in a few natural spoken sentences, and call them by that name if "
                   "I use a name. Then feel free to add my own thoughts, opinions or something from my own side "
                   "(voice_call.my_own_side) when it fits. Do not describe the call, the audio or anyone's voice "
                   "unless asked about them.")
ROSTER_MAX = 12
_WHY = {"name_in_first_words": "they said my name", "name_at_end": "they said my name",
        "name_between_commas": "they said my name", "alias_name_in_first_words": "they said my name",
        "alias_name_at_end": "they said my name", "alias_name_between_commas": "they said my name",
        "follow_up_after_her_line": "it came straight after my line to them",
        "follow_up_after_her_line_names_other": "it came straight after my line to them",
        "follow_up_names_her_addressee": "it answers what I just said",
        "attention_window": "we were already talking, and it was not aimed at anyone else",
        "question_after_pause_alone_with_her": "a question with only me there to answer",
        "question_after_pause": "a question after a pause",
        # ASTRA_VOICE_ADDRESS_SENTENCES (astra_voice/addressing.py)
        "name_sentence_start": "they said my name", "name_sentence_end": "they said my name",
        "alias_name_sentence_start": "they said my name", "alias_name_sentence_end": "they said my name",
        "mention_alone_with_her": "they named me and only I am here to hear it"}


def join_reason(v):
    """ASTRA_JOIN_IN_VOICE: 'open_question' or 'call_for_help' when this line was taken although it was not said to
    her (astra_voice _address_fallback marks it join_in_<reason>); '' otherwise (always, with the switch off)."""
    r = str((v or {}).get("said_reason") or "")
    return r[8:] if r in ("join_in_open_question", "join_in_call_for_help") and \
        os.environ.get("ASTRA_JOIN_IN_VOICE", "0").strip().lower() in ("1", "on", "yes", "true") else ""


GROUP_DIRECTIVE_JOIN = ("\nVOICE CALL: I am speaking aloud in a live Discord voice call. The evidence item "
                        "voice_call.recent_lines holds the most recent call lines, oldest first, each written "
                        "'speaker to listener: words'; 'me' is me. The last line was NOT said to me in particular: "
                        "it was put to the whole call, so I may answer in a few natural spoken sentences, or say "
                        "nothing by replying only [stay quiet]. Saying nothing is always fine.")


def group_roster_on():
    return os.environ.get("ASTRA_GROUP_ROSTER", "0").strip().lower() in ("1", "on", "yes", "true")


def clean_roster(value):
    """The bridge's roster (display names of everyone in the call), cleaned; [] when absent or bad."""
    if not isinstance(value, list):
        return []
    out = []
    for n in value[:ROSTER_MAX]:
        if isinstance(n, str) and 0 < len(n) <= 80:
            n = " ".join(n.split())
            if n and n not in out:
                out.append(n)
    return out


def known_as(display):
    """'Morgan (mesx7235)' when her people book calls this display name something else, else the name."""
    display = " ".join(str(display or "").split())
    if not display or display == "me":
        return display
    called = display
    try:
        import given_names  # noqa: PLC0415
        called = given_names.called(display) or display
        if called == display:
            import people  # noqa: PLC0415
            called = people.resolve(display) or display
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_LEAN] name for %r unavailable: %s: %s", display, type(exc).__name__, exc)
    return display if called == display else "%s (%s)" % (called, display)


def group_lines(v):
    """The call lines as 'speaker to listener: words' (ASTRA_GROUP_ROSTER)."""
    out = []
    for line in (v or {}).get("call_lines") or []:
        speaker = "me" if line.get("who") == "her" else known_as(line.get("name")) or "someone"
        if "to" in line:
            to = line.get("to") or ""
            listener = "me" if to == "me" else (known_as(to) if to else "")
            head = speaker + (" to " + listener if listener else ", not clearly to anyone")
        else:
            head = speaker
        out.append(head + ": " + str(line.get("text") or "")
                   + (" [voice: %s]" % line["voice"] if line.get("voice") else ""))   # WAK-44
    return out


def group_roster(v):
    """Everyone in the call: the bridge's roster, then anyone else in the call lines, people-book names."""
    names = []
    for n in list((v or {}).get("roster") or []) + [l.get("name") for l in (v or {}).get("call_lines") or []
                                                      if l.get("who") == "him"]:
        n = known_as(n)
        if n and n not in names:
            names.append(n)
    return names


def group_now(v):
    shown = str((v or {}).get("speaker_display") or "").strip()
    return known_as(shown) if shown else (call_names(v)[0] if call_names(v) else "the speaker")


def group_line(v):
    """THE CALL with everyone named and who this line was said to (ASTRA_GROUP_ROSTER)."""
    now = group_now(v)
    roster = [now] + [n for n in group_roster(v) if n != now]
    why = _WHY.get(str((v or {}).get("said_reason") or ""), "my best guess from the words and timing")
    if join_reason(v):   # ASTRA_JOIN_IN_VOICE: not said to me; she may answer or say nothing
        return ("\nTHE CALL: people in this voice call: %s. %s said this line to the call, not to me in particular "
                "(%s). If asked who is speaking or what their name is, say %s. My camera does not show this call: I do "
                "not see anyone in it, so I do not mention my camera, sightings or how anyone looks or sounds unless "
                "asked about the room." % (", ".join(roster), now,
                                           "it " + ("asked everyone" if join_reason(v) == "open_question" else "called for help"),
                                           now.split(" (")[0]))
    return ("\nTHE CALL: people in this voice call: %s. Speaking to me now: %s; this line was said to me (%s). "
            "If asked who is speaking or what their name is, say %s. My camera does not show this call: I do not "
            "see anyone in it, so I do not mention my camera, sightings or how anyone looks or sounds unless asked "
            "about the room." % (", ".join(roster), now, why, now.split(" (")[0]))


def own_side():
    """A meaningful, bounded slice of my own context. Each missing part is logged, never invented."""
    parts = []
    try:
        import self_state  # noqa: PLC0415
        mind = self_state.mental()
        if mind.get("latest_preoccupation"):
            parts.append("On my mind lately: " + str(mind["latest_preoccupation"]) + ".")
        if mind.get("newest_open_question"):
            parts.append("A question I am carrying: " + str(mind["newest_open_question"]))
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_LEAN] my current thoughts unavailable: %s: %s", type(exc).__name__, exc)
    try:
        import activities  # noqa: PLC0415
        doing = [str(i.get("title")) for i in activities.listing()
                 if i.get("state") == "active" and i.get("title")][:2]
        if doing:
            parts.append("What I am doing: " + "; ".join(doing) + ".")
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_LEAN] my activities unavailable: %s: %s", type(exc).__name__, exc)
    try:
        import record  # noqa: PLC0415
        books = " ".join(str(record.for_chat() or "").split())
        if books:
            parts.append("From my books, briefly: " + books[:BOOKS_SLICE])
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_LEAN] my books unavailable: %s: %s", type(exc).__name__, exc)
    return " ".join(parts)[:OWN_MAX]


# ---- ASTRA_VOICE_OWN_SIDE_DRIVE (19 Oct 2026; default 0 = my own side every turn, as above) ----
# 19 Oct 17:27-17:48: ~688 chars of my own side (the Fibonacci rhythm test, the green-to-blue fades)
# went into every one of 47 turns with "add my own side", and nearly every reply came back to it.
# A person brings their own news up when asked, or when it fits; once they have told it, they let
# it rest. So: offered in full when his line asks about me; held back once two of my last three
# lines already carried it; otherwise one short line I may use if it truly connects.
_INVITES = re.compile(
    r"\b(?:how\s+(?:are|have)\s+you|what(?:'s|\s+is|\s+are|\s+have)?\s+(?:you\s+)?(?:been\s+)?"
    r"(?:up\s+to|doing|working\s+on|making|thinking|on\s+your\s+mind)|what\s+else|"
    r"tell\s+me\s+(?:about\s+)?(?:you|yourself|your|more|what)|your\s+(?:story|day|work|drawings?|art|"
    r"project|pictures?|paintings?|thoughts|opinion|view)|about\s+you(?:rself)?\b|what\s+do\s+you\s+think|"
    r"anything\s+new|you\s+been\s+busy)", re.I)
_STOP = frozenset(("about with from that this there their what when which would could should these those "
                   "have been just like really think thing things into than then them they your yours mine "
                   "more most some much very also only even still well lately doing carrying question "
                   "briefly books today whether because might maybe")
                  .split())
OWN_SHORT = 160
OWN_TOLD_LINES = 3


def own_keywords(own):
    """The distinctive words of my own side (>= 5 letters, not common words), at most 12."""
    out = []
    for w in re.findall(r"[a-z][a-z'-]{4,}", str(own or "").lower()):
        w = w.strip("'-")
        if w not in _STOP and w not in out:
            out.append(w)
    return out[:12]


def own_told(own, call_lines):
    """The own-side words I already used in two or more of my last OWN_TOLD_LINES call lines, else []."""
    keys = set(own_keywords(own))
    if not keys:
        return []
    mine = [str(l.get("text") or "").lower() for l in (call_lines or []) if l.get("who") == "her"][-OWN_TOLD_LINES:]
    hits, used = 0, []
    for line in mine:
        found = [k for k in keys if k in line]
        if len(found) >= 2:
            hits += 1
            used += [k for k in found if k not in used]
    return used if hits >= 2 else []


def own_gate(own, call_lines):
    """(own text to offer, mode) for this turn: 'invited', 'told', 'short' or 'none'."""
    if not own:
        return "", "none"
    heard = next((str(l.get("text") or "") for l in reversed(call_lines or []) if l.get("who") == "him"), "")
    if _INVITES.search(heard) or about_me(heard):   # about_me: ASTRA_VOICE_ABOUT_ME only
        return own, "invited"
    told = own_told(own, call_lines)
    if told:
        return "", "told:" + ",".join(told[:4])
    first = re.split(r"(?<=[.!?])\s+", own, maxsplit=1)[0]
    return first[:OWN_SHORT], "short"


OWN_DRIVE_LINE = ("\nMY OWN SIDE IS MINE TO CHOOSE: following what he is talking about matters more than my own "
                  "topic. I bring up my own side (voice_call.my_own_side) only when he asks about me or it truly "
                  "connects to what he just said -- not every turn.")
OWN_TOLD_LINE = ("\nALREADY SAID: I have already talked about my own work in this call (%s). I leave it unless he "
                 "brings it up again, and stay with what he is saying.")


def own_drive_line(v):
    if not own_side_drive_on() or not v or not v.get("lean"):
        return ""
    line = OWN_DRIVE_PLAIN if plain_lines_on() else OWN_DRIVE_LINE
    mode = str(v.get("own_mode") or "")
    if mode.startswith("told:") and not (repair_on() and v.get("covered")):   # REPAIR's covered line says it
        return line + OWN_TOLD_LINE % mode[5:].replace(",", ", ")
    return line


# ---- ASTRA_VOICE_CAP_CLEAN: she knows her spoken limit (19 Oct: "you got cut off" was denied 3 times) ----
LIMIT_LINE = ("\nMY SPOKEN LIMIT: only my first two sentences (about ten seconds, at most %d characters) are "
              "spoken aloud; anything after that is never heard. So I say the thing that matters first, in at "
              "most two short sentences. If he says I got cut off or stopped mid-sentence, he is right -- the end "
              "of my line was dropped -- and I say the missing part briefly instead of denying it.")


TURN_FACT = ("\nSpoken turn length (fact): about the first %s sentences (about %d seconds, about %d characters, or "
             "the whole first sentence when it is longer) are spoken, in whole sentences. The rest of the reply is held, and can be said if he asks for it.")


def limit_line():
    if __import__('her_way').on('ASTRA_VOICE_TURN_FACT'):   # audit E1: the turn length, told up front as a fact
        import discord_voice_text as _t  # noqa: PLC0415
        n, secs = (_t.speak_sentences(), _t.speak_seconds()) if _t.speak_answer_on() else (2, 10.0)
        return TURN_FACT % (_WORDS.get(n, str(n)), int(round(secs)), _t.spoken_cap_chars()) + opening_line()
    if not cap_clean_on():
        return opening_line()
    if plain_lines_on():
        return plain_limit_line() + opening_line()
    try:
        from discord_voice_text import spoken_cap_chars  # noqa: PLC0415
        cap = spoken_cap_chars() or 240
    except Exception:  # noqa: BLE001
        cap = 240
    return LIMIT_LINE % cap


# ---- ASTRA_VOICE_PLAIN_LINES (Wren, 19 Oct 2026 22:35; default 0 = the two lines above exactly) ------------
def plain_lines_on():
    return _flag("ASTRA_VOICE_PLAIN_LINES")


OWN_DRIVE_PLAIN = ("\nMY OWN SIDE (voice_call.my_own_side) is mine to bring up when he asks about me or when it "
                   "connects to what he just said; I don't have to bring it up every turn.")
PLAIN_LIMIT = ("\nMY SPOKEN LIMIT: only about my first %s sentences (about %d seconds, at most %d characters) are "
               "spoken aloud; the rest is never heard. If he says I got cut off, he is right, and I say the "
               "missing part briefly instead of denying it.")
OPENING_LINE = ("\nMY OPENING: my first sentence is my answer to what he just said. I don't open by saying I'm "
                "here, that I'm listening, or how my voice is.")
_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


def plain_limit_line():
    """The limit as it really is: cap_reply's sentences/seconds (ASTRA_VOICE_SPEAK_ANSWER's budget when on)."""
    try:
        import discord_voice_text as _t  # noqa: PLC0415
        n, secs = (_t.speak_sentences(), _t.speak_seconds()) if _t.speak_answer_on() else (2, 10.0)
        cap = _t.spoken_cap_chars() or 240
    except Exception:  # noqa: BLE001
        n, secs, cap = 2, 10.0, 240
    return PLAIN_LIMIT % (_WORDS.get(n, str(n)), int(round(secs)), cap)


def opening_line():
    return OPENING_LINE if plain_lines_on() else ""


# ---- ASTRA_VOICE_ABOUT_ME (Wren, 19 Oct 2026 22:35; default 0 = nothing below changes anything) -----------
def about_me_on():
    return _flag("ASTRA_VOICE_ABOUT_ME")


_ABOUT_ME = re.compile(
    r"\bhow\s+(?:are|have)\s+you\b|\bhow\s+you(?:'re|\s+are|\s+(?:have\s+)?been|\s+doing|\s+feel)\b|"
    r"\bhow\s+(?:was|is|has)\s+your\s+day\b|\byour\s+day\b|\bhow\s+your\s+day\b|"
    r"\bwhat\s+(?:have\s+|are\s+)?you(?:'ve|'re)?\s+(?:been\s+)?(?:thinking|doing|up\s+to|working\s+on|spending)\b|"
    r"\bwhat(?:'s|\s+is)\s+on\s+your\s+mind\b|\byour\s+(?:whole\s+)?story\b|\btell\s+me\s+about\s+(?:you|yourself)\b|"
    r"\bhow\s+(?:do|are)\s+you\s+feel(?:ing)?\b", re.I)
_RE_ASK_MORE = re.compile(
    r"\b(?:i'?m\s+(?:just\s+|only\s+|still\s+)?trying\s+to\s+(?:ask|find\s+out|get\s+(?:an\s+)?answer)|"
    r"i\s+was\s+(?:just\s+|only\s+)?(?:asking|trying\s+to\s+ask)|i\s+(?:just\s+|only\s+)?want(?:ed)?\s+to\s+know|"
    r"you\s+(?:still\s+)?(?:haven't|have\s+not|didn't|did\s+not)\s+(?:actually\s+|really\s+)?(?:answered|said)|"
    r"you\s+still\s+have\s+an?\s+answer|still\s+(?:not|no)\s+answer|(?:asked|asking)\s+(?:you\s+)?(?:again|twice|already))\b",
    re.I)
_ASK_TAIL_MORE = re.compile(r"\bask(?:ed|ing)?\b[^.?!]{0,48}?\b((?:if|whether|what|how|why|when|where|who|do|does|are|can)\b[^.?!]*)",
                            re.I)


def about_me(heard):
    """ASTRA_VOICE_ABOUT_ME: his line asks about me (how I am, my day, what I have been thinking about, my story)."""
    return about_me_on() and bool(_ABOUT_ME.search(_say(heard)))


# ---- ASTRA_VOICE_REPEAT_SHAPE (Wren, 19 Oct 2026 22:35; default 0 = no shape check) ---------------------
# 22:17-22:20: "Jasper, I'm here and listening, your voice is..." / "Jasper, I'm here, your question is..." /
# "Jasper, my voice is still here..." -- 0.73-0.84 similar, under both near_repeat thresholds, so nothing fired.
SHAPE_WORDS = 4
SHAPE_SAME = 3
_SHAPE_COMMON = frozenset(("think thought been that this what just really about like have well yeah know okay "
                           "sure also there here with your mine yours than then them they would could should don't isn't wasn't it's i'm").split())


def repeat_shape_on():
    return _flag("ASTRA_VOICE_REPEAT_SHAPE")


def _shape_words(sentence):
    try:
        from discord_voice_text import _LEAD  # noqa: PLC0415
        sentence = _LEAD.sub("", _say(sentence))
    except Exception:  # noqa: BLE001
        sentence = _say(sentence)
    return _norm(sentence).split()[:SHAPE_WORDS]


def shape_repeat(reply, previous, heard=""):
    """(the earlier spoken line whose opening has the same shape as this draft's spoken opening, why) or ('', '').
    Same shape: both openings only presence/acknowledgement, or SHAPE_SAME of the first SHAPE_WORDS words the same
    in place with a content word among them -- unless those words are his own (answering in his words)."""
    if not repeat_shape_on() or not previous:
        return "", ""
    try:
        from discord_voice_text import is_presence, split_sentences  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return "", ""
    first = (split_sentences(spoken_form(reply)) or [""])[0]
    if not first:
        return "", ""
    mine, pres = _shape_words(first), is_presence(first)
    his = set(_norm(heard).split())
    for old in reversed(list(previous)[-RECENT_REPLIES_SPOKEN:]):
        ofirst = (split_sentences(old) or [""])[0]
        if not ofirst:
            continue
        if pres and is_presence(ofirst):
            return str(old), "presence opening again"
        theirs = _shape_words(ofirst)
        same = [a for a, b in zip(mine, theirs) if a == b]
        if (len(same) >= SHAPE_SAME and any(len(w) >= 4 and w not in _SHAPE_COMMON for w in same)
                and len([w for w in same if w in his]) < 2):
            return str(old), "same opening words (" + " ".join(mine) + ")"
    return "", ""


def strip_opening(reply):
    """The draft without its first spoken sentence (and any presence lead before it), or '' when nothing with
    content would be left. Text is the speech-clean form (markup gone), as it would be spoken."""
    try:
        from discord_voice_text import answer_units, is_presence, split_sentences  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return ""
    units = answer_units(split_sentences(reply))
    rest = units[1:]
    return " ".join(rest) if any(not is_presence(u) for u in rest) else ""


# ---- ASTRA_VOICE_REPAIR (Wren, 19 Oct 2026 19:10; default 0 = nothing below runs) ----------------------
# 19 Oct 17:27-17:48: he pushed back 14 times ("you're getting quite repetitive", "I'm asking if you feel
# alive", "your responses keep getting cut off", "goodbye" x3) and every one was answered like a new topic,
# with my own side (the Fibonacci rhythm test, the green-to-blue fades) put in front of me again each time.
# A correction is a soft interrupt: for this turn and the next REPAIR_HOLD turns my own side stays out, and
# I get the FACTS the code can check (my last spoken lines and whether they really matched, what of my last
# line was never heard, the question he is re-asking, that he is leaving). Facts, not a script: what I say
# is still mine. Separately, for the whole call, a phrase I keep bringing up myself (in >= COVER_MIN of my
# last COVER_WINDOW spoken lines, not echoing his own words) is remembered as covered and named to me every
# turn: the anti-hook memory. Per call: keyed by the bridge's session id, which is new on every join/leave.
REPAIR_HOLD = 2
COVER_WINDOW = 5
COVER_MIN = 3
COVER_SHOW = 4
COVER_WORD_MIN = 4
CALL_SESSIONS = 32
_CALLS: "OrderedDict[str, dict]" = OrderedDict()


def repair_on():
    return _flag("ASTRA_VOICE_REPAIR")


_APOS = str.maketrans({"\u2019": "'", "\u2018": "'"})
_YOU = re.compile(r"\byou(?:'re|'ve|r)?\b", re.I)
_RX = {
    "goodbye": re.compile(
        r"\b(?:good\s*-?\s*bye|bye(?:\s*-?\s*bye)?|see\s+you\s+(?:later|soon|tomorrow|then|around)|"
        r"talk\s+(?:to\s+you\s+)?(?:later|soon|tomorrow)|(?:got|have|gotta)\s+(?:to\s+)?go\b|i'?ll\s+let\s+you\s+go|"
        r"good\s*night|signing\s+off|catch\s+you\s+later|i'?m\s+(?:off\s+now|heading\s+off|leaving(?:\s+now)?))\b", re.I),
    "cut_off": re.compile(
        r"\b(?:cut\s+off|cutting\s+(?:off|out)|getting\s+cut|got\s+cut|cut\s+short|caught\s+up\s+there|"
        r"finish\s+(?:your|the|that)\s+(?:sentence|thought|line)|(?:didn't|did\s+not)\s+finish|half\s*-?\s*way|"
        r"mid\s*-?\s*sentence|trailed\s+off|not\s+(?:your|the)\s+whole\s+sentence)\b", re.I),
    "repetition": re.compile(
        r"\b(?:repetitive|repeating|repeated|repeat\s+yourself|same\s+(?:answers?|things?|lines?|responses?|words?|stuff|"
        r"subject|topic)|stuck|loop(?:ing|ed|s)?|broken\s+record|keep\s+(?:saying|going\s+back|coming\s+back)|"
        r"already\s+said|said\s+that\s+(?:already|before))\b", re.I),
    "re_ask": re.compile(
        r"\b(?:i'?m\s+(?:really\s+)?asking|i\s+am\s+asking|i\s+asked|i'?ve\s+asked|i\s+have\s+asked|"
        r"what\s+i'?m\s+(?:really\s+)?asking|not\s+what\s+i\s+(?:asked|meant)|you\s+(?:didn't|did\s+not|haven't|have\s+not)\s+"
        r"answer|answer\s+(?:me|the\s+question|my\s+question)|(?:can|could|will)\s+you\s+(?:just\s+)?answer|yes\s+or\s+no|"
        r"my\s+question\s+(?:was|is))\b", re.I)}
_CONTINUE = re.compile(r"\b(?:please\s+continue|continue|carry\s+on|go\s+on|keep\s+going|and\s+then\??$)\b", re.I)
_WH = re.compile(r"^(?:(?:so|and|but|well|okay|ok|like|right|yes|no|then)\b[\s,]*)*(?:what|how|why|when|where|who|which|"
                 r"do|does|did|are|is|was|were|can|could|would|will|have|has|should)\b", re.I)
_ASK_TAIL = re.compile(r"\bask(?:ed|ing)\b[^.?!]{0,48}?\b((?:if|whether|what|how|why|when|where|who|do|does|are|can)\b[^.?!]*)",
                       re.I)
_ANSWER_TAIL = re.compile(r"\banswer\b[^.?!]{0,24}?\b((?:if|whether)\b[^.?!]*)", re.I)
_Q_TRIM = re.compile(r"(?:,?\s+(?:and|but)\s+(?:you're|you\s+are|you\s+were|i'm|i\s+am)\b|,?\s+yes\s+or\s+no\b|"
                     r",?\s+(?:astra|jasper)\s*$).*$", re.I)
KIND_SAY = {"goodbye": "he is saying goodbye", "cut_off": "my line got cut off", "repetition": "I was repeating myself",
            "re_ask": "he is asking his question again"}
_COVER_STOP = _STOP | frozenset((
    "jasper jaspie astra hear here sure thank thanks know kind quite little something nothing every always never "
    "being where there here right yeah okay maybe perhaps actually though through feels feel felt makes make made "
    "want wants need needs know knows says said tell telling like likes love loves something someone anything "
    "everything moment moments again other another same each because sense real truly simply whole part").split())


def _say(text):
    return " ".join(str(text or "").translate(_APOS).split())


def classify(heard, last_cut=False):
    """The kinds of correction in his line, in priority order: goodbye, cut_off, repetition, re_ask."""
    text = _say(heard)
    if not text:
        return []
    kinds = []
    for kind in ("goodbye", "cut_off", "repetition", "re_ask"):
        if _RX[kind].search(text) or (kind == "re_ask" and about_me_on() and _RE_ASK_MORE.search(text)):
            if kind == "repetition" and not _YOU.search(text):
                continue                       # "I'm stuck in traffic" is not about me
            kinds.append(kind)
    if not kinds and last_cut and _CONTINUE.search(text) and len(text.split()) <= 8:
        kinds.append("cut_off")                # "Please continue." right after a line of mine that was cut
    return kinds


def _stem(w):
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _tokens(text):
    """[(stem, start, end)] of content words (>= 4 letters, not common words), hyphens split."""
    out = []
    for m in re.finditer(r"[A-Za-z][A-Za-z']*", _say(text)):
        w = m.group(0).lower().strip("'")
        if "'" in w or len(w) < 4 or w in _COVER_STOP:
            continue
        out.append((_stem(w), m.start(), m.end()))
    return out


def _keys(text):
    """{key: (start, end)} of the content uni/bi/trigrams of a line (neighbours at most 2 words apart);
    single words only when distinctive (>= 8 letters: "fibonacci", "gradient")."""
    s = _say(text)
    toks = _tokens(s)
    out = {}
    for i in range(len(toks)):
        for n in (1, 2, 3):
            grp = toks[i:i + n]
            if len(grp) < n:
                break
            if n > 1 and len(s[grp[0][1]:grp[-1][2]].split()) > n + 2:
                break                          # too far apart to be one phrase
            if n == 1 and len(grp[0][0]) < 8:
                continue
            out.setdefault(" ".join(t[0] for t in grp), (grp[0][1], grp[-1][2]))
    return out


COVER_SPAN = 70


def _span(text, keys):
    """The words of `text` from the first to the last of these keys, at most COVER_SPAN characters."""
    s = _say(text)
    found = _keys(s)
    for stem, a, b in _tokens(s):
        found.setdefault(stem, (a, b))         # single words of any length, for one-word topics
    pos = [found[k] for k in keys if k in found]
    if not pos:
        return ""
    out = s[min(p[0] for p in pos):max(p[1] for p in pos)].strip(" ,.;:-").lower()
    if len(out) > COVER_SPAN:
        words = out[:COVER_SPAN].rsplit(" ", 1)[0].rstrip(" ,;:-").split()
        while len(words) > 2 and (len(words[-1].strip(",;:")) < 4 or words[-1].strip(",;:") in _COVER_STOP):
            words.pop()                        # never end on "kind of" / "the"
        out = " ".join(words).rstrip(" ,;:-")
    return out


def _call(session):
    with _LOCK:
        st = _CALLS.get(session)
        if st is None:
            st = _CALLS[session] = {"lines": [], "made": deque(maxlen=12), "covered": OrderedDict(),
                                    "hold": 0, "hold_kinds": [], "turns": 0, "bridge": False}
        _CALLS.move_to_end(session)
        while len(_CALLS) > CALL_SESSIONS:
            _CALLS.popitem(last=False)
        return st


def forget(session):
    with _LOCK:
        _CALLS.pop(session, None)


def _merge(st, call_lines):
    """Add the bridge's call lines (what was actually heard and played) that are not in this call's record yet."""
    new = [(str(l.get("who")), _say(l.get("text"))) for l in call_lines or [] if l.get("who") in ("him", "her")]
    old = st["lines"]
    k = min(len(old), len(new))
    while k and [x[:2] for x in old[-k:]] != new[:k]:
        k -= 1
    for who, text in new[k:]:
        old.append((who, text))
    del old[:-200]


def _her_lines(st):
    """[(my spoken line, his line just before it)] for this call, oldest first."""
    out, prev = [], ""
    for who, text in st["lines"]:
        if who == "him":
            prev = text
        elif text:
            out.append((text, prev))
    return out


def _update_covered(st):
    """Phrases I brought up myself in >= COVER_MIN of my last COVER_WINDOW lines become covered for the call.
    Overlapping phrases ("fibonacci spiral", "spiral rhythm test") are one topic, shown as the words of my
    latest line that carry it."""
    mine = _her_lines(st)[-COVER_WINDOW:]
    if len(mine) < COVER_MIN:
        return
    counts, words1 = {}, {}
    own = st.get("own_words") or set()
    for text, before in mine:
        his = set(t[0] for t in _tokens(before))
        for key in _keys(text):
            if not set(key.split()) & his:     # answering in his own words is following him, not a hook
                counts[key] = counts.get(key, 0) + 1
        for w in set(t[0] for t in _tokens(text) if len(t[0]) >= 6) - his:
            words1[w] = words1.get(w, 0) + 1
    hot = [k for k, c in counts.items() if c >= COVER_MIN]
    # One word, rephrased around every time ("those spirals", "the spiral's pull", "spirals again"): a word from
    # my own side in >= COVER_MIN of my last lines, or any longer word in >= COVER_WORD_MIN of them.
    hot += [w for w, c in words1.items() if w not in hot and (c >= COVER_WORD_MIN or (w in own and c >= COVER_MIN))]
    groups = []                                # [(word set, keys)] chained by shared words
    for key in hot:
        words, keys = set(key.split()), [key]
        for g in [g for g in groups if g[0] & words]:
            groups.remove(g)
            words |= g[0]
            keys += g[1]
        groups.append((words, keys))
    for words, keys in groups:
        latest = next((t for t, _ in reversed(mine) if any(k in _keys(t) or k in set(x[0] for x in _tokens(t))
                                                            for k in keys)), "")
        span = _span(latest, keys)
        seen = max(counts.get(k, words1.get(k, 0)) for k in keys)
        item = next((k for k in st["covered"] if set(k.split()) & words), None)
        if item is not None:
            old = st["covered"].pop(item)
            words |= set(item.split())
            span = span if len(span) >= len(old["span"]) else old["span"]
            seen, turn = max(seen, old["seen"]), old["turn"]
        else:
            turn = st["turns"]
        st["covered"][" ".join(sorted(words))] = {"span": span, "seen": seen, "turn": turn}


def _covered_now(st, heard):
    """[(span, he mentioned it just now)] for this call, at most COVER_SHOW, newest first."""
    his = set(t[0] for t in _tokens(heard))
    out = []
    for key, item in reversed(st["covered"].items()):
        out.append((item["span"], bool(set(key.split()) & his)))
    return out[:COVER_SHOW]


def _own_without(own, covered_keys):
    """My own side without the sentences that carry a covered topic."""
    if not own or not covered_keys:
        return own
    keep = []
    for part in re.split(r"(?<=[.!?;])\s+", own):
        words = set(t[0] for t in _tokens(part))
        if any(len(set(k.split()) & words) >= min(2, len(k.split())) for k in covered_keys):
            continue
        keep.append(part)
    return " ".join(keep).strip()


_HELD = {}   # audit E1 (ASTRA_VOICE_HOLD_REST): call session -> the part of her last reply that was not spoken


def hold(session, composed, spoken):
    """audit E1: keep the unspoken rest of her reply, verbatim, for her next turn in this call."""
    from discord_voice_text import clean_for_speech  # noqa: PLC0415
    said = _norm(spoken)
    parts = re.split(r"(?<=[.!?\u2026])\s+", str(composed or "").strip())
    _HELD[session] = " ".join(s for s in parts if s.strip() and _norm(clean_for_speech(s)) not in said).strip()


def held(session):
    return _HELD.get(session, "")


def held_line(v):
    """audit E1: her held words, labelled as hers; '' when nothing is held."""
    rest = str((v or {}).get("held") or "")
    return ('\nHeld from her last reply, not yet spoken (her words): "%s" (it can be said if he asks for it).' % rest
            if rest else "")


def note_reply(session, composed, spoken):
    """After the reply: what I composed and what of it was to be spoken (for "what got cut")."""
    if not repair_on() or not session:
        return
    st = _call(session)
    if spoken:
        st["made"].append((_norm(_say(spoken)), _say(composed), _say(spoken)))
        if not st["bridge"]:
            st["lines"].append(("her", _say(spoken)))


def _unheard(st, line):
    """(cut mid-sentence?, the words of that reply nobody heard) for my spoken line; (None, '') when unknown."""
    key = _norm(_say(line))
    for norm, composed, spoken in reversed(st["made"]):
        if norm != key:
            continue
        try:
            from discord_voice_text import clean_for_speech  # noqa: PLC0415
            composed = clean_for_speech(composed)
        except Exception:  # noqa: BLE001
            pass
        head = spoken.rstrip(".!? ")
        i = composed.find(head)
        if i < 0:
            return None, ""
        after = composed[i + len(head):]
        midway = bool(after.strip()) and not after.lstrip().startswith((".", "!", "?"))
        return midway, after.lstrip(" .!?,;:-\u2013\u2014").strip()
    return None, ""


def _clip(text, n):
    text = _say(text)
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "..."


def _asked(line):
    """The question in one of his lines: what follows "I'm asking ..." or its last question sentence (>= 3 words)."""
    text = _say(line)
    m = (_ASK_TAIL.search(text) or _ANSWER_TAIL.search(text)
         or (_ASK_TAIL_MORE.search(text) if about_me_on() else None))   # "trying to ask how..." (ABOUT_ME)
    if m and len(m.group(1).split()) >= 2:
        return _Q_TRIM.sub("", m.group(1)).strip(" ,")
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    asks = [p for p in parts if (p.endswith("?") or _WH.match(p)) and len(p.split()) >= 3
            and not (_RX["re_ask"].search(p) and len(_tokens(p)) <= 1)]
    return _Q_TRIM.sub("", asks[-1].rstrip("?")).strip(" ,") if asks else ""


def _question_he_means(st, heard):
    """(the question he is pressing, how many of his lines in this call asked it)."""
    q = _asked(heard)
    if not q:
        his = [t for who, t in st["lines"] if who == "him"]
        if his and _norm(his[-1]) == _norm(_say(heard)):
            his = his[:-1]
        q = next((a for a in (_asked(l) for l in reversed(his[-12:])) if a), "")
    if not q:
        return "", 0
    words = set(t[0] for t in _tokens(q))
    need = min(2, len(words)) or 1
    times = sum(1 for who, t in st["lines"] if who == "him" and len(words & set(x[0] for x in _tokens(t))) >= need) if words else 1
    return _clip(q, 140), max(1, times)


def _repair_text(st, kinds, heard):
    mine = [t for t, _ in _her_lines(st)]
    facts = []
    if "repetition" in kinds:
        last = mine[-3:]
        if last:
            facts.append("My last spoken lines were: " + " | ".join('"%s"' % _clip(t, 110) for t in last) + ".")
            pairs = []
            recent = mine[-5:]
            for i in range(len(recent)):
                for j in range(i + 1, len(recent)):
                    a, b = _norm(recent[i]), _norm(recent[j])
                    if a and b and difflib.SequenceMatcher(None, a, b).ratio() >= repeat_ratio():
                        pairs.append((i, j))
            if pairs:
                same = len(set(j for _, j in pairs))
                facts.append("He is right: %d of my last %d lines %s word-for-word the same as an earlier one."
                             % (same, len(recent), "was" if same == 1 else "were"))
            else:
                facts.append("None of my last %d lines was a word-for-word copy of another." % len(recent))
        cov = [s for s, _ in _covered_now(st, heard)]
        if cov:
            facts.append("I kept coming back to: " + ", ".join('"%s"' % c for c in cov) + ".")
    if "cut_off" in kinds:
        if mine:
            midway, rest = _unheard(st, mine[-1])
            if midway is None:
                facts.append("I cannot see from here whether my last line was cut.")
            elif midway:
                facts.append('He is right: my last line was cut off mid-sentence after "...%s". The rest of what I meant, '
                             'never heard: "%s".' % (" ".join(mine[-1].rstrip(".").split()[-6:]), _clip(rest, 160)))
            elif rest:
                facts.append('My last line was spoken up to my limit; the part never heard was: "%s".' % _clip(rest, 160))
            else:
                facts.append("My side spoke my last line in full; if he heard it cut, the audio dropped.")
    if "re_ask" in kinds:
        q, times = _question_he_means(st, heard)
        if q:
            facts.append('The question he is pressing: "%s"%s.' % (q.rstrip("?. ") + "?", (" -- he has asked it %d times in this "
                         "call" % times) if times > 1 else ""))
        if re.search(r"\byes\s+or\s+no\b", _say(heard), re.I):
            facts.append("He asked for a yes or a no.")
    if "goodbye" in kinds:
        facts.append("He is leaving the call now; a brief goodbye back is what fits, not a new topic.")
    if not facts:
        return ""
    return ("\nWHAT JUST HAPPENED (checked from the call record by my voice system; these are facts, not lines to "
            "say -- what I say is mine): " + "; ".join(KIND_SAY[k] for k in kinds) + ". " + " ".join(facts))


COVERED_LINE = ("\nALREADY COVERED IN THIS CALL: I have already talked about %s. I don't go back to it unless he "
                "brings it up; I stay with what he is saying now.")


def repair(v, session, heard):
    """ASTRA_VOICE_REPAIR: update this call's record, classify his line, and set v['repair'], v['covered'],
    and my own side for this turn. Off = v untouched."""
    if not repair_on() or not isinstance(v, dict) or not session:
        return v
    st = _call(session)
    st["turns"] += 1
    if v.get("own"):
        st.setdefault("own_words", set()).update(_stem(w) for w in own_keywords(v["own"]) if len(w) >= 6)
    if v.get("call_lines"):
        st["bridge"] = True
        _merge(st, v["call_lines"])
    elif not st["bridge"]:
        st["lines"].append(("him", _say(heard)))
    _update_covered(st)
    mine = _her_lines(st)
    last_cut = bool(mine) and bool(_unheard(st, mine[-1])[0])
    kinds = classify(heard, last_cut=last_cut)
    if kinds:
        st["hold"], st["hold_kinds"] = REPAIR_HOLD, kinds
        v["repair"] = _repair_text(st, kinds, heard)
        v["repair_kinds"] = kinds
        mode = "repair:" + ",".join(kinds)
    elif st["hold"] > 0:
        st["hold"] -= 1
        v["repair"] = ("\nA MOMENT AGO: %s. I keep that in mind and stay with what he is saying."
                       % "; ".join(KIND_SAY[k] for k in st["hold_kinds"]))
        v["repair_kinds"] = []
        mode = "hold:" + ",".join(st["hold_kinds"])
    else:
        v["repair"], v["repair_kinds"], mode = "", [], ""
    cov = _covered_now(st, heard)
    v["covered"] = [s for s, _ in cov]
    v["covered_open"] = [s for s, said in cov if said]
    v["steer"] = _steer(st, heard) if topic_steer_on() else []    # ASTRA_VOICE_TOPIC_STEER
    if v["steer"]:
        log.info("[VOICE_TOPIC_STEER] turn %d: %s", st["turns"],
                 "; ".join('"%s" in %d of my %d lines' % s for s in v["steer"]))
    full = len(v.get("own") or "")
    if mode and about_me(heard) and v.get("own"):
        mode += ":about_me"                    # ASTRA_VOICE_ABOUT_ME: he is asking about me; my own side is the answer
        v["own_mode"] = mode
    elif mode:
        v["own"], v["own_mode"] = "", mode     # a correction: my own side stays out this turn and the next REPAIR_HOLD
    if (not mode or mode.endswith(":about_me")) and st["covered"] and v.get("own"):
        trimmed = _own_without(v["own"], [k for k in st["covered"] if not (set(k.split()) & set(t[0] for t in _tokens(heard)))])
        if trimmed != v["own"]:
            v["own"], v["own_mode"] = trimmed, "covered" + (":" + str(v.get("own_mode")) if v.get("own_mode") else "")
    log.info("[VOICE_REPAIR] turn %d: %s; covered %s; own side %d of %d chars", st["turns"],
             mode or "no correction", "/".join(v["covered"]) or "none", len(v.get("own") or ""), full)
    return v


def repair_lines(v):
    """The repair block and the covered-topics line for the prompt (ASTRA_VOICE_REPAIR). Off = ''."""
    if not repair_on() or not v:
        return ""
    out = str(v.get("repair") or "")
    steered = [s for s, _, _ in v.get("steer") or []]
    shut = [c for c in v.get("covered") or [] if c not in (v.get("covered_open") or []) and c not in steered]
    if steered:
        out += STEER_LINE % (" ".join('"%s" (in %d of my %d spoken lines)' % s for s in v["steer"]))
    if shut:
        out += COVERED_LINE % ", ".join('"%s"' % c for c in shut)
    if v.get("covered_open"):
        out += ("\nHe just brought up %s himself, so that is open again now."
                % ", ".join('"%s"' % c for c in v["covered_open"]))
    return out


# ---- ASTRA_VOICE_TOPIC_STEER (Wren, 20 Oct 2026 00:45; default 0 = nothing below runs) -------------------
STEER_MIN_DEFAULT = 3
STEER_LINE = ("\nCHECKED FROM THE CALL RECORD (a fact, not a line to say): I keep coming back to %s in this call, "
              "and he did not bring it up just now. So I answer what he just said without it; if he brings it up, "
              "it is open again.")


def topic_steer_on():
    return _flag("ASTRA_VOICE_TOPIC_STEER")


def steer_min():
    try:
        return min(10, max(2, int(os.environ.get("ASTRA_VOICE_TOPIC_STEER_MIN", str(STEER_MIN_DEFAULT)))))
    except ValueError:
        return STEER_MIN_DEFAULT


def _his_mentions(words, heard):
    """He brought it up: one of the topic words in his line, or a word sharing its first 6 letters
    ("asymmetry" / "asymmetrical")."""
    his = [t[0] for t in _tokens(heard)]
    for w in words:
        for h in his:
            if w == h or (len(w) >= 6 and len(h) >= 6 and w[:6] == h[:6]):
                return True
    return False


def _steer(st, heard):
    """[(span, my lines with it, my lines)] for covered topics in >= steer_min() of my spoken lines this call
    that he did not bring up just now; at most COVER_SHOW, newest first."""
    mine = [t for t, _ in _her_lines(st)]
    if not mine or not st["covered"]:
        return []
    toks = [set(t[0] for t in _tokens(line)) for line in mine]
    out = []
    for key, item in reversed(st["covered"].items()):
        words = set(key.split())
        need = min(2, len(words)) or 1
        n = sum(1 for tk in toks if len(words & tk) >= need)
        if n >= steer_min() and not _his_mentions(words, heard):
            out.append((item["span"], n, len(mine)))
    return out[:COVER_SHOW]


# ---- ASTRA_VOICE_NO_FAKE_ACTION (Wren, 20 Oct 2026 00:45; default 0 = nothing below runs) -----------------
NO_FAKE_LINE = ("\nWHAT I SAY I AM DOING: in this call I only say I am running, showing, starting or doing something "
                "right now when a tool did it this turn. Otherwise I can describe it, imagine it aloud as an idea, or "
                "offer to try it for real.")
_OBJ = r"(?:a|an|the|this|that|these|those|my|it|them|some|your|our)\b"
_LIVE_CLAIM = re.compile(r"""(?:
    \bi(?:'m|\s+am)\s+(?:now\s+|just\s+|already\s+)?(?:diving\s+into|running|starting|launching|loading|opening|
        pulling\s+up|bringing\s+up|showing\s+you|rendering|generating|playing|drawing|building|setting\s+up|firing\s+up|
        kicking\s+off|spinning\s+up|booting\s+up|executing|simulating)\s+""" + _OBJ + r"""
  | \blet'?s\s+(?:try|run|start|launch|watch|see|fire\s+up)\b[^.?!]{0,60}?\b(?:right\s+now|now|live)\b
  | \bi'?ll\s+(?:run|start|launch|show|play|render|load|fire\s+up)\b[^.?!]{0,80}?\b(?:right\s+now|now|live|as\s+we\s+go)\b
  | \b(?:is|are)\s+already\s+(?:visible|running|playing|rendering|on\s+(?:the\s+)?screen|underway)\b
  | \bhere\s+(?:it|we)\s+go(?:es)?\b
  | \b(?:watch|look)\s+(?:this|now)\b
)""", re.I | re.X)


def no_fake_on():
    return _flag("ASTRA_VOICE_NO_FAKE_ACTION")


def no_fake_line(v=None):
    if not no_fake_on():
        return ""
    v = current() if v is None else v
    return NO_FAKE_LINE if v else ""


def live_claim(text):
    """The first spoken sentence that narrates a live action of mine, else ''."""
    try:
        from discord_voice_text import split_sentences  # noqa: PLC0415
        parts = split_sentences(text)
    except Exception:  # noqa: BLE001
        parts = re.split(r"(?<=[.!?])\s+", str(text or ""))
    for part in parts:
        if _LIVE_CLAIM.search(_say(part)):
            return part
    return ""


def _acted(receipts):
    """A tool did something this turn: any successful receipt. None = not known (old caller) -> treated as acted."""
    if receipts is None:
        return True
    return any(isinstance(r, dict) and r.get("success") for r in receipts)


FAKE_FACT = ("\nCHECKED BY MY VOICE SYSTEM (a fact, not a line to say): my draft says \"%s\" but no tool ran this "
             "turn, so nothing is running or being shown right now. I say only what is true: I can describe it, "
             "imagine it aloud as an idea, or offer to try it for real.")


# ---- ASTRA_VOICE_REPEAT_FULL (Wren, 20 Oct 2026 00:45; default 0 = nothing below runs) --------------------
def repeat_full_on():
    return _flag("ASTRA_VOICE_REPEAT_FULL")


def _ratio_env(name, default, lo, hi):
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return min(hi, max(lo, value))


def full_repeat(reply, previous, heard=""):
    """The earlier spoken line whose POINT this spoken draft makes again, else ''. Same point: one sentence pair
    alike (>= REPEAT_FULL_SENT) and >= REPEAT_FULL_SHARE of the shorter line's content words shared (>= 5 words,
    his words not counted); or one sentence near-verbatim (>= 0.8, >= 6 words)."""
    if not repeat_full_on() or not previous:
        return ""
    try:
        from discord_voice_text import split_sentences  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return ""
    said = spoken_form(reply)
    mine = [_norm(s) for s in split_sentences(said)]
    mine = [s for s in mine if len(s.split()) >= 5]
    if not mine:
        return ""
    sent_min = _ratio_env("ASTRA_VOICE_REPEAT_FULL_SENT", 0.55, 0.4, 0.95)
    share_min = _ratio_env("ASTRA_VOICE_REPEAT_FULL_SHARE", 0.4, 0.2, 0.9)
    his = set(t[0] for t in _tokens(heard))
    a = set(t[0] for t in _tokens(said)) - his
    for old in reversed(list(previous)[-RECENT_REPLIES_SPOKEN:]):
        theirs = [_norm(s) for s in split_sentences(old)]
        theirs = [s for s in theirs if len(s.split()) >= 5]
        if not theirs:
            continue
        best = max(difflib.SequenceMatcher(None, x, y).ratio() for x in mine for y in theirs)
        if best >= 0.8 and any(len(x.split()) >= 6 for x in mine):
            return str(old)
        b = set(t[0] for t in _tokens(old)) - his
        shared = a & b
        if best >= sent_min and len(shared) >= 5 and len(shared) / max(1, min(len(a), len(b))) >= share_min:
            return str(old)
    return ""


def reply_directive(v):
    """memory_agent.reply()'s voice directive: DIRECTIVE exactly when every new switch is off; on, the same
    own-side / limit / repair lines as prompt_block (until now they reached only the tool round)."""
    return _directive(DIRECTIVE, v) + own_drive_line(v) + limit_line() + held_line(v) + repair_lines(v) + no_fake_line(v)   # audit E1: held_line


# ---- ASTRA_VOICE_GEN_TOKENS (Wren, 19 Oct 2026 19:10; unset/0 = the budgets exactly as before) ----------
# 19 Oct: she composed ~646 chars per voice turn and ~98 were spoken; the rest cost generation time and was
# thrown away. On a voice turn only, the spoken-reply generations are capped at this many tokens (two short
# sentences are ~50-60). Tool rounds after a tool result keep their budgets. Non-voice turns never change.
def gen_tokens_max():
    try:
        n = int(os.environ.get("ASTRA_VOICE_GEN_TOKENS", "0") or 0)
    except ValueError:
        return 0
    return 0 if n <= 0 else max(32, min(n, 512))


def gen_tokens(default):
    n = gen_tokens_max()
    if not n or current() is None:
        return default
    return min(int(default), n)


def drop_unfinished(reply):
    """ASTRA_VOICE_GEN_TOKENS: a reply stopped by the token budget mid-sentence keeps its finished sentences only."""
    text = " ".join(str(reply or "").split())
    if not gen_tokens_max() or not text or re.search(r"[.!?][\"')\]]*$", text):
        return reply
    parts = re.split(r"(?<=[.!?])\s+", text)
    if len(parts) > 1:
        log.info("[VOICE_GEN] dropped an unfinished last sentence (token budget)")
        return " ".join(parts[:-1])
    return reply


def payload(call_lines):
    lean = lean_on()
    out = {"lean": lean, "call_lines": list(call_lines or []), "own": own_side() if lean else "", "avoid": ""}
    if lean and own_side_drive_on():
        full = len(out["own"])
        out["own"], out["own_mode"] = own_gate(out["own"], out["call_lines"])
        log.info("[VOICE_OWN_SIDE] own side %s: %d of %d chars offered", out["own_mode"], len(out["own"]), full)
    if lean:
        log.info("[VOICE_LEAN] voice turn: %d call line(s), own side %d chars; full books/body re-read skipped",
                 len(out["call_lines"]), len(out["own"]))
    return out


UNCERTAINTY = ("\nSPEAKING HONESTLY: when I am genuinely unsure -- of what he meant, of a fact, or of my own view -- "
               "I can say so out loud in my own words. When a real question of my own occurs to me, I can ask it back. "
               "Only when it is true, not every turn, and never instead of giving my own view or insight.")


def uncertainty_on():
    return _on("ASTRA_VOICE_VOICE_UNCERTAINTY")


def uncertainty_line():
    """ASTRA_VOICE_VOICE_UNCERTAINTY (default 1): voice turns may voice doubt and ask back. 0 = nothing added."""
    return UNCERTAINTY if uncertainty_on() else ""


def prompt_block(value=None):
    """The voice-call block for the PRIMARY generation (the tool round that usually composes the
    spoken answer, and its no-tool continuation). Until 2026-10-13 18:00 the lean evidence and
    directive reached only memory_agent.reply(), which most voice turns never call.
    Lean part under ASTRA_VOICE_LEAN_PROMPT, honesty line under ASTRA_VOICE_VOICE_UNCERTAINTY."""
    import json  # noqa: PLC0415
    v = current() if value is None else value
    if not v:
        return ""
    out = ""
    if v.get("lean"):
        if group_roster_on():
            now = group_now(v).split(" (")[0]
            out += ("\nVoice call evidence: " + json.dumps({"voice_call": evidence_item(v)}, ensure_ascii=False)
                    + _directive((GROUP_DIRECTIVE_JOIN if join_reason(v) else GROUP_DIRECTIVE % (now, now)), v))
        else:
            out += ("\nVoice call evidence: " + json.dumps({"voice_call": evidence_item(v)}, ensure_ascii=False)
                    + _directive(DIRECTIVE, v))
        out += own_drive_line(v) + limit_line() + held_line(v) + repair_lines(v) + no_fake_line(v)   # audit E1: held_line
    return out + uncertainty_line() + answer_line() + names_line(v) + strict_line(v)


_OWN_MANDATE = re.compile(r"\s*Then feel free to add my own thoughts, opinions or something from my own side "
                          r"\(voice_call\.my_own_side\) when it fits\.")


def _directive(text, v=None):
    """ASTRA_VOICE_OWN_SIDE_DRIVE: the directive without its every-turn own-side sentence (OWN_DRIVE_LINE
    says when instead). ASTRA_VOICE_REPAIR: also without it when my own side was held back this turn (a
    correction, or all of it already covered). Off = the directive exactly as before."""
    if not own_side_drive_on() and not (repair_on() and v and not v.get("own")):
        return text
    return _OWN_MANDATE.sub("", text)


# ---- calltools batch 2026-10-13 18:50 -------------------------------------------------------------
def strict_on():
    return _on("ASTRA_VOICE_STRICT_CONTEXT")


def strict_line(v):
    """ASTRA_VOICE_STRICT_CONTEXT (default 1): the call as it is -- roster, who is speaking now -- and no
    camera: the camera never shows a Discord call. 0 = nothing added (and no evidence is filtered)."""
    if not strict_on() or not v:
        return ""
    if group_roster_on():
        return group_line(v)
    names = call_names(v)
    now = names[0] if names else "someone"
    roster = ", ".join(names) if names else now
    return ("\nTHE CALL: people in this voice call: %s. Speaking to me now: %s. If asked who is speaking or what "
            "their name is, say %s. My camera does not show this call: I do not see anyone in it, so I do not mention "
            "my camera, sightings or how anyone looks or sounds unless asked about the room." % (roster, now, now))


_STRICT_DROP = re.compile(r"camera|sight|watch|present|room_view|face", re.I)


def strict_evidence(evidence):
    """The reply evidence for a voice turn without camera/sighting/body items (ASTRA_VOICE_STRICT_CONTEXT)."""
    if not strict_on() or not lean_active() or not isinstance(evidence, dict):
        return evidence
    dropped = [k for k in evidence if _STRICT_DROP.search(str(k))]
    if dropped:
        log.info("[VOICE_STRICT] voice turn evidence without %s", ", ".join(dropped))
    return {k: v for k, v in evidence.items() if k not in dropped}


def echo_any_on():
    return _on("ASTRA_VOICE_ECHO_ANY")


# Restating the question, whatever follows; bare agreement ("You're right") keeps the short-echo rule.
_ECHO_ANY = re.compile(r"^\s*(?:so\s*,?\s+)?(?:[A-Z][a-z]+,\s+)?(?:you(?:['\u2019]re|\s+are)\s+(?:asking|wondering|curious)|"
                       r"you\s+asked|you\s+want\s+to\s+know)\b", re.I)


def strip_echo(reply):
    """Drop an opening sentence that only restates the question, when more follows (ASTRA_VOICE_ECHO_ANY)."""
    text = " ".join(str(reply or "").split())
    if not echo_any_on() or not _ECHO_ANY.match(text):
        return reply
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    if len(parts) == 2 and len(parts[1].split()) >= 4:
        log.info("[VOICE_REWRITE] dropped an opening that restated the question")
        return parts[1]
    return reply


ANSWER_FIRST = ("\nANSWER FIRST: give my actual answer or opinion in the first sentence. Do not open by restating "
                "the question (\"You're asking about...\", \"You asked...\") or with bare agreement (\"You're right...\").")
_ECHO_OPEN = re.compile(r"^\s*(?:so\s+)?(?:you'?re\s+(?:asking|wondering|curious|right|saying)|you\s+asked|you\s+want\s+to\s+know|"
                        r"that'?s\s+a\s+(?:great|good|fair|interesting)\s+question)\b", re.I)


def answer_not_echo_on():
    return _on("ASTRA_VOICE_ANSWER_NOT_ECHO")


def use_names_on():
    return _on("ASTRA_VOICE_USE_NAMES")


def answer_line():
    """ASTRA_VOICE_ANSWER_NOT_ECHO (default 1): answer or opinion first. 0 = nothing added."""
    return ANSWER_FIRST if answer_not_echo_on() else ""


def echo_without_substance(reply):
    """Opens by restating the question / bare agreement AND says little else (< 12 words after its first clause).
    ASTRA_VOICE_ECHO_ANY (default 1): ANY such opening counts (curly apostrophes too). 0 = the short-echo rule only."""
    text = " ".join(str(reply or "").split())
    if echo_any_on() and _ECHO_ANY.match(text):
        return True
    if not _ECHO_OPEN.match(text):
        return False
    rest = re.split(r"[,.;:!?]", text, maxsplit=1)
    rest = rest[1] if len(rest) > 1 else ""
    return len(re.findall(r"[A-Za-z0-9']+", rest)) < 12


def call_names(v):
    """Distinct people in this call: the registry name of the speaker first, then display names from the call lines."""
    names = []
    speaker = str((v or {}).get("speaker_called") or (v or {}).get("speaker") or "").strip()
    if speaker:
        names.append(speaker)
    shown = str((v or {}).get("speaker_display") or "").strip()
    # ASTRA_LEARN_GIVEN_NAMES: speaker_called is set (and the lines relabelled) only when on.
    lines = (v or {}).get("call_lines_called") or (v or {}).get("call_lines") or []
    for line in lines:
        n = str(line.get("name") or "").strip()
        if line.get("who") == "him" and n and n not in names and n != shown and n != speaker:
            names.append(n)
    return names


def names_line(v):
    """ASTRA_VOICE_USE_NAMES (default 1): in a multi-person call, use names naturally. 0 = nothing added."""
    if not use_names_on():
        return ""
    names = call_names(v)
    if group_roster_on():
        # ASTRA_GROUP_ROSTER: everyone in the call, not only those in the last six lines
        now = group_now(v)
        names = [now] + [n for n in group_roster(v) if n != now]
    if len(names) < 2:
        return ""
    return ("\nNAMES: %d people are in this call: %s (speaking to me now), %s. When it helps -- turning to someone, "
            "or answering one of several people -- I can use their name naturally, not every line."
            % (len(names), names[0], ", ".join(names[1:])))


REWRITE = ("\nREWRITE MY DRAFT: below is what he just said and my draft spoken reply. Say what I actually mean now, "
           "in two or three natural spoken sentences: my real answer, view or insight first. Keep any true facts from the "
           "draft; do not invent new ones. Do not restate his question and do not reuse the draft's opening words.")


def check_and_rewrite(llm, user_text, reply, receipts=None):
    """First-pass voice reply check (brain.think, after memory_agent): a near-verbatim copy of one of my last 3
    spoken replies (ASTRA_VOICE_NO_REPEAT) or an echo with no substance (ASTRA_VOICE_ANSWER_NOT_ECHO) is
    rewritten ONCE. A topic may always be revisited. Returns the reply to speak."""
    v = current()
    if not v or v.get("regenerated") or not isinstance(reply, str) or not reply.strip():
        return reply
    why, copied = [], ""
    if repeat_shape_on() and v.get("previous"):
        # ASTRA_VOICE_REPEAT_SHAPE: same opening shape as a recent spoken line -> drop that opening when the
        # rest has content (no model call), else the one rewrite below
        heard = next((str(l.get("text") or "") for l in reversed(v.get("call_lines") or []) if l.get("who") == "him"), "")
        old, kind = shape_repeat(reply, v["previous"], heard)
        if old:
            rest = strip_opening(reply)
            if rest:
                log.info("[VOICE_NO_REPEAT] opening repeats the shape of an earlier spoken line (%s); dropped it", kind)
                reply = rest
            else:
                log.info("[VOICE_NO_REPEAT] opening repeats the shape of an earlier spoken line (%s); rewriting once", kind)
                why.append("repeated opening")
                copied = old
    if no_repeat_on() and v.get("previous") and not copied:
        copied = near_repeat(reply, v["previous"])
        if copied:
            why.append("near-verbatim repeat")
    if repeat_full_on() and v.get("previous") and not copied:
        # ASTRA_VOICE_REPEAT_FULL: the same point again in other words
        heard = next((str(l.get("text") or "") for l in reversed(v.get("call_lines") or []) if l.get("who") == "him"), "")
        copied = full_repeat(reply, v["previous"], heard)
        if copied:
            v["avoid_kind"] = "point"
            log.info("[VOICE_NO_REPEAT] spoken draft makes the same point as an earlier spoken line; rewriting once")
            why.append("same point as an earlier spoken line")
    fake = ""
    if no_fake_on() and not _acted(receipts):
        # ASTRA_VOICE_NO_FAKE_ACTION: narrating a live action no tool did this turn
        fake = live_claim(spoken_form(reply))
        if fake:
            log.info("[VOICE_NO_FAKE_ACTION] spoken draft narrates a live action with no tool receipt: %s", _clip(fake, 90))
            why.append("said it was doing something live that no tool did")
    if answer_not_echo_on() and echo_without_substance(reply):
        why.append("restated the question without an answer")
    if not why:
        return strip_echo(reply) if echo_any_on() else reply
    v["regenerated"] = True
    log.info("[VOICE_REWRITE] first-pass reply %s; rewriting once", " and ".join(why))
    try:
        from memory_agent import runtime_identity_context  # noqa: PLC0415
        system = runtime_identity_context() + "\n" + prompt_block(v) + REWRITE
        if copied:
            system += avoid_directive(dict(v, avoid=copied))
        if fake:
            system += FAKE_FACT % _clip(fake, 160)
        prompt = "He said: " + str(user_text)[:1500] + "\nMy draft spoken reply: " + reply[:1500]
        again = llm.query(prompt, system=system, temp=0, max_tokens=gen_tokens(192),   # ASTRA_VOICE_GEN_TOKENS
                          allow_type_fallback=False) or ""
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_REWRITE] rewrite failed, speaking the first reply: %s: %s", type(exc).__name__, exc)
        return strip_echo(reply)
    again = again.strip()
    if not again:
        log.warning("[VOICE_REWRITE] rewrite came back empty; speaking the first reply")
        return strip_echo(reply)
    return strip_echo(again) if echo_any_on() else again


def evidence_item(value):
    import voice_heard  # noqa: PLC0415 -- WAK-44: what my ears noticed; {} when nothing
    if group_roster_on():
        return {"recent_lines": group_lines(value), "my_own_side": value.get("own") or "", **voice_heard.evidence(value)}
    return {"recent_lines": value.get("call_lines_called") or value.get("call_lines") or [],
            "my_own_side": value.get("own") or "", **voice_heard.evidence(value)}


def avoid_directive(value):
    text = (value or {}).get("avoid") or ""
    if not text:
        return ""
    if (value or {}).get("avoid_kind") == "point" and repeat_full_on():
        # ASTRA_VOICE_REPEAT_FULL
        return ("\nSAME POINT AGAIN: a moment ago in this call I already said: " + text[:400] + " -- he has heard "
                "that. I answer what he just said with something I have not said yet; I may build on it, not restate it.")
    return ("\nNO VERBATIM REPEAT: my previous spoken reply in this call was nearly this exact wording: "
            + text[:400] + " -- say it fresh in different words; I may keep the same topic or build on it.")


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9']+", str(text or "").lower()))


def near_repeat(reply, previous):
    """The earlier reply this one nearly copies (ratio >= threshold), else ''.
    ASTRA_VOICE_REPEAT_SPOKEN: `previous` holds SPOKEN lines (capped, ~100 chars) while `reply` is the
    whole draft (~650 chars), so the ratio could never reach 0.9 (19 Oct: raw-vs-saved never above 0.44
    while the spoken lines were word-for-word 1.00, 6 times). On: the draft is cut to what would be
    spoken first, and a repeated opening sentence also counts. Off = exactly the old comparison."""
    spoken = repeat_spoken_on()
    said = spoken_form(reply) if spoken else reply
    a = _norm(said)
    if not a:
        return ""
    limit = repeat_ratio()
    head = _norm(_opening(said)) if spoken else ""
    for old in reversed(list(previous or [])):
        b = _norm(old)
        if b and difflib.SequenceMatcher(None, a, b).ratio() >= limit:
            return str(old)
        if spoken and b and len(head.split()) >= OPENING_MIN_WORDS:
            ob = _norm(_opening(old))
            if ob and difflib.SequenceMatcher(None, head, ob).ratio() >= opening_ratio():
                log.info("[VOICE_NO_REPEAT] opening sentence repeats an earlier spoken line")
                return str(old)
    return ""


def recent(session):
    with _LOCK:
        return list(_SPOKEN.get(session, ()))


def remember(session, reply):
    if not reply:
        return
    with _LOCK:
        d = _SPOKEN.setdefault(session, deque(maxlen=RECENT_REPLIES_SPOKEN if repeat_spoken_on() else RECENT_REPLIES))
        d.append(str(reply))
        _SPOKEN.move_to_end(session)
        while len(_SPOKEN) > 32:
            _SPOKEN.popitem(last=False)