"""Conversation flow, first build (Wren, 22 Oct 2026; approved by Jasper 03:42 BST).

Directed by the research on the Page "Astra: what makes a conversation flow":
  * Sequence (Levinson and Torreira 2015, full text): once the first part of a pair is recognisable -- a question,
    an offer, a request, a greeting -- a fitting reply is due next. 95% of questions get answers.
  * Preference: an offer wants an accept or a decline, not a question back.
  * Repair (Schegloff, Jefferson and Sacks 1977): self-repair is preferred, so her own trouble is measured first.
  * Repetition (Xu et al. 2022): models feed on their own earlier sentences, so overlap with her earlier replies is measured.

Two parts, pure code, no model calls:
  open_pair(text)   -- what the person's last message left open (ASTRA_CONV_OPEN_PAIR, default 1). Rendered as ONE plain
                       fact ("Jasper's last message asked ...; not answered yet."), never an instruction; placed last.
  scorecard(...)    -- a log-only [FLOW] line per web/voice reply (ASTRA_CONV_FLOW_SCORE, default 1). Changes nothing.
Also the switch for the greeting change (ASTRA_LATELY_GREETING_FACT, default 1; grounded_present / memory_agent use it).

Detection reuses what the voice side already has: voice_lean._asked / classify (questions, re-asks, goodbyes),
discord_voice_text.is_presence / split_sentences (presence filler, sentences), life_record._GREETING (greetings).
Every switch: 0 = exactly the old behaviour.
"""
from __future__ import annotations

import os
import re

import log_bridge

_log = log_bridge.logger("astra.conversation_flow")


def _on(name, default="1"):
    return str(os.environ.get(name, default)).strip().lower() in ("1", "on", "yes", "true")


def open_pair_on():
    return _on("ASTRA_CONV_OPEN_PAIR")


def flow_score_on():
    return _on("ASTRA_CONV_FLOW_SCORE")


def greeting_fact_on():
    return _on("ASTRA_LATELY_GREETING_FACT")


_APOS = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})


def _say(text):
    return " ".join(str(text or "").translate(_APOS).split())


def _sentences(text):
    try:
        import discord_voice_text as _dvt  # noqa: PLC0415
        out = _dvt.split_sentences(text)
        if out:
            return out
    except Exception:  # noqa: BLE001
        pass
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", _say(text)) if p.strip()]


def _greeting_re():
    try:
        import life_record as _lr  # noqa: PLC0415
        return _lr._GREETING
    except Exception:  # noqa: BLE001
        return re.compile(r"^\s*(?:hi|hello|hey|yo|hiya|good\s+(?:morning|afternoon|evening)|morning|evening)\b", re.I)


# A greeting word (and her name) at the front of a sentence: "hey Astra, hows it going?" -> "hows it going?"
_LEAD_GREET = re.compile(r"^\s*(?:(?:hi|hello|hey|heya|hiya|yo|oh|ah|well|so|okay|ok|good\s+(?:morning|afternoon|evening|night)|"
                         r"morning|evening)\b[\s,!.]*)+(?:(?:there|astra|jasper|jaspie|my\s+dear|love|darling|sweetie|you)\b[\s,!.]*)?", re.I)
_NAME_LEAD = re.compile(r"^\s*astra\b[\s,!.]*", re.I)

# Offers: something given or proposed to her that wants an accept or a decline (Levinson and Torreira 2015).
_OFFER = re.compile(
    r"\b(?:(?:do|would)\s+you\s+(?:like|want|fancy)\s+(?:a|an|some|me\s+to|to\s+have|another)\b|"
    r"(?:you\s+)?want\s+(?:a|an|some|me\s+to)\b|shall\s+i\b|should\s+i\b|can\s+i\s+(?:get|give|make|bring|show|offer|read|play)\b|"
    r"how\s+about\s+(?:i|a|an|some|we)\b|i\s+(?:could|can)\s+(?:give|get|make|bring|show|read|play)\b[^.?!]{0,40}\bfor\s+you\b|"
    r"let\s+me\s+(?:give|get|make|bring|show)\s+you\b|here'?s\s+(?:a|an|some)\b|i'?ll\s+give\s+you\b|"
    r"(?:head\s*-?\s*pats?|a\s+hug|hugs?)\s*\?)|"
    r"\*\s*(?:(?:gives?|offers?|pats?|hugs?|holds?\s+out|hands?|passes?|reaches?\s+out)\b[^*]*\*)", re.I)
# "I asked how your day was", "I'm trying to ask how your day has been": a re-ask, with the question it carries.
_ASKING = re.compile(r"\b(?:(?:i'?m|i\s+am|i\s+was)\s+(?:just\s+|really\s+|only\s+)?(?:trying\s+to\s+)?ask(?:ing)?|i\s+(?:just\s+|already\s+)?asked|"
                     r"i'?ve\s+(?:still\s+|already\s+)?asked|i\s+have\s+(?:still\s+|already\s+)?asked|trying\s+to\s+ask)\b(?:\s+you)?[\s,]*"
                     r"((?:how|what|whether|if|why|when|where|who|do|does|did|are|is|can)\b[^.?!]*)", re.I)
# Requests: something asked of her to do or tell.
_REQUEST = re.compile(
    r"^(?:(?:please|now|so|and|okay|ok|right)\b[\s,]*)*(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|please\s+)?"
    r"(?:tell|show|paint|draw|describe|explain|read|sing|play|make|give|send|look|open|start|stop|try|remind|let|help|write|"
    r"pick|choose|join|come|go|check|find)\b", re.I)
_WH = re.compile(r"^(?:(?:so|and|but|well|okay|ok|like|right|yes|no|then|astra)\b[\s,]*)*(?:what|how|hows|how's|why|when|where|who|which|"
                 r"do|does|did|are|is|was|were|can|could|would|will|have|has|should|any)\b", re.I)


def _strip_lead(sentence):
    s = _LEAD_GREET.sub("", _say(sentence), count=1)
    return _NAME_LEAD.sub("", s, count=1).strip()


def _voice_lean():
    try:
        import voice_lean as _vl  # noqa: PLC0415
        return _vl
    except Exception:  # noqa: BLE001
        return None


def open_pair(text):
    """What the person's last message left open, or None.

    {'kind': question|offer|request|greeting|closing|repair, 'greeting': bool, 'kinds': [...], 'quote': str}
    Kind priority follows what is due first: a re-ask (repair), an offer (wants accept/decline), a request, a question,
    a goodbye, a bare greeting."""
    t = _say(text)
    if not t:
        return None
    vl = _voice_lean()
    sents = _sentences(t)
    greeting = bool(_greeting_re().search(t))
    kinds = []
    correction = []
    if vl is not None and len(t.split()) <= 40:   # the voice-side classifier is built for short spoken turns
        try:
            correction = vl.classify(t)
        except Exception:  # noqa: BLE001
            correction = []
    questions, requests, offers = [], [], []
    for s in sents:
        core = _strip_lead(s)
        if not core:
            continue
        if _OFFER.search(core):
            offers.append(core)
        elif core.endswith("?") or (_WH.match(core) and len(core.split()) >= 2):
            questions.append(core)
        elif _REQUEST.match(core):
            requests.append(core)
    asking = _ASKING.search(t)
    if not offers and _OFFER.search(t):
        offers.append(t)                   # an action line ("*gives you head pats*") loses its asterisks in the sentence split
    if asking:
        questions.append(asking.group(1).strip(" ,"))
    if "re_ask" in correction or "repetition" in correction or asking:
        kinds.append("repair")
    if offers:
        kinds.append("offer")
    if requests and not questions:
        kinds.append("request")
    if questions:
        # "tell me, what do you think about life?" is a question; "can you paint me a cat?" is a request.
        if all(re.match(r"^(?:(?:please|so|and)\s+)?(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:tell|show|paint|draw|describe|"
                        r"explain|read|sing|play|make|give|send|open|start|stop|try|remind|help|write|pick|choose|join|come|check|find)\b",
                        q, re.I) for q in questions):
            kinds.append("request")
            requests = questions + requests
        else:
            kinds.append("question")
    if "goodbye" in correction:
        kinds.append("closing")
    if greeting:
        kinds.append("greeting")
    if not kinds:
        return None
    kind = kinds[0]
    if kind == "repair":
        quote = asking.group(1).strip(" ,") if asking else ""
        if not quote and vl is not None:
            try:
                quote = vl._asked(t)
            except Exception:  # noqa: BLE001
                quote = ""
        quote = quote or " ".join(questions) or t
    elif kind == "offer":
        quote = " ".join(offers)
    elif kind == "request":
        quote = " ".join(requests)
    elif kind == "question":
        quote = " ".join(questions)
    else:
        quote = t
    quote = quote.strip()
    if len(quote) > 200:
        quote = quote[:200].rsplit(" ", 1)[0] + "..."
    return {"kind": kind, "greeting": greeting, "kinds": kinds, "quote": quote}


def greeting_carries_ask(text):
    """True when a greeting also asks, requests or offers something (23:14: "hey did it work? are you feeling more rested?")."""
    op = open_pair(text)
    return bool(op and op["greeting"] and op["kind"] in ("question", "request", "offer", "repair"))


def _who(speaker):
    """'The last message, from Jasper,' / 'The last message' (nobody named) / '' (a part of her or an AI agent)."""
    name = str(speaker or "").strip()
    if not name:
        return "The last message"
    try:
        import people as _pp  # noqa: PLC0415
        if _pp.kind_of(name) in ("system", "agent"):
            return ""                      # a part of her or another AI agent: no open-pair fact
    except Exception:  # noqa: BLE001
        pass
    return f"The last message, from {name},"


def open_fact(op, speaker=""):
    """One plain fact about what is open. No instruction (her rule: facts and options, never imperatives)."""
    if not op:
        return ""
    who = _who(speaker)
    if not who:
        return ""
    q = op.get("quote") or ""
    kind = op.get("kind")
    greet = "greeted you and " if op.get("greeting") and kind != "greeting" else ""
    if kind == "question":
        body = f'{who} {greet}asked "{q}"; that question is not answered yet.'
    elif kind == "offer":
        body = f'{who} {greet}offered something: "{q}"; it is an offer, not yet accepted or declined.'
    elif kind == "request":
        body = f'{who} {greet}asked you for something: "{q}"; not yet done or answered.'
    elif kind == "repair":
        body = f'{who} is asking again: "{q}"; it has not been answered yet.'
    elif kind == "closing":
        body = f'{who} is a goodbye ("{q}"); not yet said back.'
    else:
        body = f'{who} is a greeting ("{q}"); not yet returned.'
    return "Open now: " + body


def open_line(user_text, speaker="", *, voice=False, discord=False, autonomous=False, quiet=False):
    """'\n' + the open fact for a web chat turn, or '' (switch off, voice, Discord, solo, a system asker, nothing open)."""
    if not open_pair_on() or voice or discord or autonomous:
        return ""
    try:
        op = open_pair(user_text)
        fact = open_fact(op, speaker)
    except Exception as e:  # noqa: BLE001
        _log.debug(f"[FLOW] open pair skipped: {e}")
        return ""
    if fact and not quiet:
        _log.info(f"[FLOW] open pair: {op['kind']} {('(+greeting) ' if op['greeting'] and op['kind'] != 'greeting' else '')}"
                  f"{op['quote'][:80]!r}")
    return ("\n" + fact) if fact else ""


# ---------------------------------------------------------------------------------------------------- scorecard
_STOPW = frozenset(("the a an and or but so to of in on at for with from by is are was were be been being am i you me my your "
                    "it its it's that this there their they them we us our he she his her what how why when where who which "
                    "do does did doing have has had having can could would will should shall just like really very much "
                    "about into than then also only even still well yes no not oh hey hi hello astra jasper jaspie okay ok "
                    "i'm i've i'd you're you've it's that's what's hows how's let me tell think thing things some any all "
                    "more most one feel feeling").split())


def _words(text):
    return [w.strip("'") for w in re.findall(r"[a-z0-9']+", _say(text).lower())]


def _stem(w):
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _content(text):
    return {_stem(w) for w in _words(text) if len(w) >= 3 and w not in _STOPW}


_SELF_START = re.compile(r"^(?:i\b|i'm\b|i've\b|i'd\b|i\s+am\b|my\b|me\b|mine\b)", re.I)
_SELF_STATE = re.compile(r"\b(?:i'?m|i\s+am|i\s+feel|i'?ve\s+been|feeling|doing|good|well|fine|okay|tired|knackered|rested|"
                         r"great|not\s+bad|alright|better|worse|sleepy|happy|sad)\b", re.I)
_ABOUT_HER = re.compile(r"\b(?:you|your|yourself|ya|how'?s\s+it\s+going|how\s+goes\s+it|how\s+goes)\b", re.I)
_ACCEPT_DECLINE = re.compile(r"\b(?:yes|yeah|yep|sure|please|i'?d\s+(?:love|like)|i\s+would\s+(?:love|like)|thank(?:s|\s+you)|"
                             r"no\s+thanks?|not\s+(?:now|right\s+now|today)|i'?ll\s+pass|okay|aw+|oh|that'?s\s+(?:sweet|kind|lovely))\b", re.I)
_GREET_BACK = re.compile(r"\b(?:hi|hello|hey|heya|hiya|good\s+(?:morning|afternoon|evening)|evening|morning|welcome\s+back)\b", re.I)
_BYE_BACK = re.compile(r"\b(?:bye|goodbye|good\s*night|night|see\s+you|sleep\s+well|sweet\s+dreams|take\s+care|later)\b", re.I)


def _is_presence(sentence):
    try:
        import discord_voice_text as _dvt  # noqa: PLC0415
        return bool(_dvt.is_presence(sentence))
    except Exception:  # noqa: BLE001
        return False


def _first_content(reply):
    """The first sentences of the reply, a bare greeting/name sentence ('Hello!', 'Hi Jasper.') skipped."""
    sents = _sentences(reply)
    lead = []
    rest = list(sents)
    while rest and not _strip_lead(rest[0]).strip(" .,!?"):
        lead.append(rest.pop(0))
    return lead, rest


_POLAR = re.compile(r"^(?:(?:and|so|but|well)\s+)?(?:do|does|did|are|is|was|were|can|could|would|will|have|has|should)\b", re.I)
_POLAR_ANSWER = re.compile(r"^(?:(?:oh|well|hmm|honestly|jasper|jaspie)[\s,!.]*)*(?:yes|yeah|yep|no|nope|not\s+really|i\s+do|i\s+don'?t|i\s+am|i'?m\s+not|"
                           r"i\s+did|i\s+didn'?t|i\s+can|i\s+can'?t|i\s+have|i\s+haven'?t|it\s+did|it\s+didn'?t|it\s+does|it\s+is|it\s+was|sort\s+of|"
                           r"a\s+little|kind\s+of|definitely|absolutely|maybe|i\s+think\s+so|i\s+feel)\b", re.I)
_ANAPHOR = re.compile(r"\b(?:they|them|their|it|that|those|these|this|yours|there)\b", re.I)


def took_up(op, reply, user_text="", previous=()):
    """Did the reply's opening meet what was open? Heuristic, logged only."""
    if not op:
        return None
    lead, rest = _first_content(reply)
    head = " ".join(rest[:2]) if rest else ""
    first = rest[0] if rest else ""
    opening = " ".join(lead + rest[:1])
    kind = op["kind"]
    if kind == "greeting":
        return bool(_GREET_BACK.search(opening))
    if kind == "closing":
        return bool(_BYE_BACK.search(" ".join(lead + rest[:2])))
    if kind == "offer":
        return bool(_ACCEPT_DECLINE.search(opening)) and not first.rstrip().endswith("?")
    if first and _is_presence(first):
        return False
    q = _content(op.get("quote") or user_text)
    if q and (q & _content(head)):
        return True
    quote = op.get("quote") or ""
    last_q = [x for x in _sentences(quote) if x] or [quote]
    if any(_POLAR.match(_strip_lead(x)) for x in last_q) and _POLAR_ANSWER.match(_strip_lead(first)):
        return True                         # "Do you find asymmetry beautiful?" -> "I do, when ..."
    prev = [p for p in (previous or []) if p]
    if prev and _ANAPHOR.search(quote) and not _NEWS.search(first) and (_content(prev[-1]) & _content(head)):
        return True                         # "How have they been keeping you occupied?" -> about what she said last
    # "how are you?" / "hows it going?" carry no content word: a self-state answer in the first sentence takes it up.
    if _ABOUT_HER.search(op.get("quote") or "") or not q:
        return bool(first and _SELF_STATE.search(first) and len(q & _content(head)) >= (1 if q and len(q) >= 3 else 0)
                    and not _self_report_unasked(first, q))
    return False


_REPORT = re.compile(r"\b(?:saved|painted|painting|lying|sitting|standing|lamps?|hum|body|joints?|energy|played|lost|won|"
                     r"sokoban|canvas|untold|haven'?t\s+told)\b", re.I)


_NEWS = re.compile(r"\b(?:saved|painted|painting|played|lost|won|sokoban|canvas|untold|haven'?t\s+told)\b", re.I)


def _self_report_unasked(sentence, asked_words):
    """News about her day that the question did not ask for (body and energy can answer "how are you"; a saved painting cannot)."""
    return bool(_NEWS.search(sentence or "")) and not (_content(sentence) & set(asked_words or ()))


def opened_with_self_talk(reply, op=None, user_text="", previous=()):
    """The opening is presence filler, or a report about herself that the open item did not ask for."""
    _lead, rest = _first_content(reply)
    if not rest:
        return False
    first = rest[0]
    if _is_presence(first):
        return True
    if not _REPORT.search(first):
        return False
    if op and took_up(op, " ".join(_lead + [first]), user_text, previous):
        return False                        # the opening sentence itself met the open item
    return True


def _ngrams(words, n):
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def overlap(reply, previous):
    """(best Jaccard of content words, longest run of shared words >= 6 or 0, how many replies back) against earlier replies."""
    rw = _words(reply)
    rc = _content(reply)
    best, run, back = 0.0, 0, 0
    for i, prev in enumerate(reversed([p for p in (previous or []) if p])):
        pc = _content(prev)
        if rc and pc:
            j = len(rc & pc) / float(len(rc | pc))
            if j > best:
                best, back = j, i + 1
        pw = _words(prev)
        n = 6
        while _ngrams(rw, n) & _ngrams(pw, n):
            n += 1
        if n - 1 >= 6 and n - 1 > run:
            run = n - 1
            back = back or i + 1
    return round(best, 2), run, back


def scorecard(user_text, reply, previous=(), *, channel="chat", speaker=""):
    """The four measures, as a dict. Pure; logs nothing."""
    op = open_pair(user_text)
    up = took_up(op, reply, user_text, previous) if op else None
    selftalk = opened_with_self_talk(reply, op, user_text, previous)
    ov, run, back = overlap(reply, previous)
    return {"channel": channel, "speaker": speaker or "", "open": (op["kind"] if op else None),
            "greeting": bool(op and op["greeting"]), "took_up": up, "self_talk_open": selftalk,
            "overlap": ov, "shared_run": run, "overlap_back": back,
            "len_ratio": round(len(_say(reply)) / max(1, len(_say(user_text))), 1)}


def log_score(user_text, reply, previous=(), *, channel="chat", speaker=""):
    """ASTRA_CONV_FLOW_SCORE: one [FLOW] line per reply. Logging only; never raises."""
    if not flow_score_on():
        return None
    try:
        s = scorecard(user_text, reply, previous, channel=channel, speaker=speaker)
        _log.info("[FLOW] {ch} speaker={sp} open={op}{g} took_up={up} self_talk_open={st} overlap={ov} "
                  "shared_run={run} back={bk} len_ratio={lr}".format(
                      ch=s["channel"], sp=(s["speaker"] or "-"), op=(s["open"] or "none"),
                      g=("+greeting" if s["greeting"] and s["open"] != "greeting" else ""),
                      up=("-" if s["took_up"] is None else ("yes" if s["took_up"] else "no")),
                      st=("yes" if s["self_talk_open"] else "no"), ov=s["overlap"], run=s["shared_run"],
                      bk=s["overlap_back"], lr=s["len_ratio"]))
        return s
    except Exception as e:  # noqa: BLE001
        _log.debug(f"[FLOW] scorecard skipped: {e}")
        return None



# ---------------------------------------------------------------------------------------------------- rolling summary
# ASTRA_ROLLING_SUMMARY (brain.py): the gist of this sitting's turns that have left the verbatim window, handed to the
# newer conversation path for one turn. brain sets it before memory_agent.run and resets it after; '' = nothing.
import contextvars as _cv  # noqa: E402

_GIST = _cv.ContextVar("astra_flow_gist", default="")
GIST_MEANING = ("what this sitting's earlier turns were about, summarised; the last few turns are in recent_dialogue word for word")


def rolling_summary_on():
    return _on("ASTRA_ROLLING_SUMMARY")


def set_gist(text):
    return _GIST.set(str(text or "")[:400])


def reset_gist(token):
    try:
        _GIST.reset(token)
    except Exception:  # noqa: BLE001
        _GIST.set("")


def turn_gist():
    return _GIST.get() if rolling_summary_on() else ""
