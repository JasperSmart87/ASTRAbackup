"""addressing.py -- a guess at WHO a spoken line was said TO.

Discord tells us who is talking (one stream per account) and nothing at all
about who they are talking to: there is no addressee signal in voice. The only
evidence is the words and the timing, so this is a labelled guess, never a
fact, and every answer says HOW it was reached (the reason) and how sure it is
(the confidence, never above 0.9: a transcript cannot prove an addressee).

    guess_addressee(text, speaker_id, participants, aliases, last_speakers)
        -> (who, confidence, reason)

`who` is a participant's id (the key it has in `participants`), HER ("astra")
for her, or None. A PURE function: no clock, no files, no state. The caller
passes the time of the line (t) and the recent lines (last_speakers) in the
same time base, whatever that is (the Segmenter's monotonic clock in practice).

Why not the bridge's rule (her name anywhere in the first four words is speech
TO her, astra_discord.addressed)? In text, an @mention or a reply disambiguates
and the first-four-words rule is the fallback. In a call there is nothing else,
and a third person is talked ABOUT all the time ("did you see what Astra
said"), so a name only counts as speech to her when it sits where people put a
name they are speaking to: the very start ("Astra, ...", "Hey Astra ..."), the
very end ("what do you think, Astra?", "thanks Astra"), or between commas.
"Did Astra say that?" has her name in the first four words and is NOT to her.
It is the same idea as the bridge's, tightened for speech; the bridge's
word-splitting (URLs and markup gone, whole words only, "Astra's" and "astra.py"
are not her name) is kept.

Bands, for the caller that decides what to act on (Stage 3 acts on HIGH and
MEDIUM only): HIGH >= 0.8, MEDIUM >= 0.5, LOW below.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

HER = "astra"                       # the `who` that means her
DEFAULT_ALIASES = ("astra",)
# What Whisper sometimes writes for her name. NOT in the defaults: "aster" is a
# flower and "Astrid" is somebody's name, so a caller opts in (weak_aliases) and
# gets a lower confidence for them. The initial_prompt that carries her name
# makes Whisper right 31 of 32 times and invents it on near-words 2-3 of 80
# (bake-off, recon B), so these are rarely needed; they exist to be tuned from
# real transcripts.
WHISPER_NEAR_MISSES = ("astro", "aster", "astrid", "ashtra", "astrah", "astre")

MAX_CONFIDENCE = 0.9
HIGH = 0.8
MEDIUM = 0.5
NAME_LEAD_WORDS = 4                 # the bridge's own number: a name this early is speech to it
FOLLOW_UP_NEAR_S = 8.0              # "directly after her line"
FOLLOW_UP_S = 20.0                  # the plan's follow-up window (3.4, rule 3)
PAUSE_S = 3.0                       # "a pause of a few seconds"
FOLLOW_UP_MAX_WORDS = 25            # a long speech after her line is not a reply to her

_URL_RE = re.compile(r"(?:https?://|ftp://|www\.)\S+", re.I)
_MARKUP_RE = re.compile(r"<(?:@[!&]?\d+|#\d+|a?:\w+:\d+)>")
# curly quotes to straight; an en dash, an em dash and an ellipsis to a comma:
# Whisper writes "Astra--what" and "Astra... what" for a vocative and a pause.
_TYPO = {0x201C: 34, 0x201D: 34, 0x2018: 39, 0x2019: 39, 0x2026: 44, 0x2013: 44, 0x2014: 44}
_AFTER_PUNCT_RE = re.compile(r"([,;:!?])(?=\w)")
_CHUNK_RE = re.compile(r"^([^\w@]*)(.*?)([^\w]*)$", re.S)

# What may stand in front of a name that is being spoken to: "Hey Astra",
# "Okay so Astra", "Right, Astra". Anything else in front ("did", "I think",
# "what does") means the name is inside a sentence about her.
_FILLERS = frozenset((
    "hey hi hello hiya hallo yo ok okay alright so right well oh um uh erm hmm and but now "
    "listen sorry excuse me thanks thank you please cheers anyway good morning afternoon "
    "evening night bye goodbye also just quick question one more yes yeah no sure hold on "
    "wait actually a lot very much again dear love").split())
# The subset that makes a COMMON-WORD NAME safe to take as a name: "Hey Will".
_GREETINGS = frozenset("hey hi hello hiya hallo yo ok okay alright thanks thank cheers bye goodbye".split())
# Right after a name with no comma these make it a statement ABOUT the person:
# "Astra said", "Morgan is great". ("Astra, is it raining?" has the comma.)
_THIRD_VERBS = frozenset((
    "is was were has had does did said says say thinks think wants want likes like loves love "
    "hates knows know told tells tell seems seemed looks sounds sounded went goes gets got "
    "makes made asked asks").split())
# Right before a name at the END of a line these make it the object of a
# sentence: "ask Astra", "talking to Astra", "I was telling Jaspie and Astra".
_THIRD_PREPS = frozenset((
    "to about with for at of from like than ask asked tell told see saw hear heard by on in "
    "named called is was and or but then").split())
_SECOND = frozenset(("you", "your", "you're", "youre", "you'd", "you'll", "you've", "yourself", "u"))
# "Astra is it going to rain?" / "Astra is that right?": a question that opens
# with is/does/did + a pronoun is put TO the one named, comma or no comma.
_QUESTION_AUX = frozenset("is was does did has had are were".split())
_QUESTION_SUBJ = frozenset("it that this there he she they everyone anyone everybody anybody".split())
_QUESTION_START = frozenset((
    "what why how who whom whose when where which can could would will shall should do does "
    "did is are am was were have has had may might isnt arent dont doesnt didnt wont wouldnt "
    "couldnt shouldnt havent hasnt wasnt werent").split())
# A participant called this is also an ordinary word: the name only counts with
# a comma after it or a greeting before it ("Hey Will" yes, "Will you come?" no).
_AMBIGUOUS_NAMES = frozenset((
    "will mark bill pat rob art rose grace hope joy dawn faith summer april may june jack "
    "bob jay ray sue max sandy chase hunter wade drew angel").split())
# A display name that is not a person's name in a sentence.
_STOP_NAMES = frozenset("me you ok it he she we the a i and or no yes hi hey they us".split())
# third_person_guard (ASTRA_ATTENTION_YIELD): a line straight after hers that talks about
# somebody as he/she and has no "you" in it is a remark about her (or someone), not a reply
# to her: "I feel like he's just saying the same thing over and over again" (13 Oct, seq 33).
_THIRD_SUBJ = frozenset("he she he's she's hes shes he'd she'd he'll she'll".split())
# sentence_vocative (ASTRA_VOICE_ADDRESS_SENTENCES, 19 Oct 2026): a name is spoken TO at the start or end
# of any SENTENCE, not only of the whole line, and after a few more lead-ins ("Or then Astra tell me...").
# A sentence that opens with a request verb and ends on the name is said to them ("Please continue Astra.").
_SENT_END = frozenset(".!?")
_LEAD_EXTRA = frozenset("or then and now so".split())
_IMPERATIVE = frozenset((
    "continue go keep carry tell say explain describe show give talk sing read look listen stop hold come "
    "try think imagine remember lets let's answer repeat finish start begin share help").split())


class _Tok:
    """One spoken word: the word, and the punctuation that was written right
    after it (a comma after a name is how Whisper marks a vocative)."""
    __slots__ = ("w", "base", "poss", "trail", "comma")

    def __init__(self, w: str, trail: str):
        self.w = w
        self.poss = w.endswith("'s")
        self.base = w[:-2] if self.poss else w
        self.trail = trail
        self.comma = any(c in trail for c in ",;:")


def _tokens(text: Any) -> List[_Tok]:
    """The words of a line, URLs and Discord markup gone, with the punctuation
    that followed each. 'astra.py', 'Astra-main' and 'Astraeus' stay ONE word
    each, which is why her name inside them is not her name."""
    t = _MARKUP_RE.sub(" ", _URL_RE.sub(" ", str(text or "")))
    t = _AFTER_PUNCT_RE.sub(r"\1 ", t.translate(_TYPO))
    out: List[_Tok] = []
    for chunk in t.split():
        m = _CHUNK_RE.match(chunk)
        if not m:
            continue
        core = m.group(2).lstrip("@").lower()
        trail = m.group(3)
        if not core:
            # a lone "-" or "?" chunk belongs to the word before it
            if out:
                out[-1].trail += chunk
                out[-1].comma = out[-1].comma or any(c in chunk for c in ",;:")
            continue
        out.append(_Tok(core, trail))
    return out


def _same_id(a: Any, b: Any) -> bool:
    return a is not None and b is not None and str(a) == str(b)


def _participant_forms(participants: Any, speaker_id: Any, her_id: Any,
                       hers: frozenset = frozenset()) -> List[Tuple[Any, frozenset]]:
    """[(id, {spoken forms})] for everybody present except the speaker and her.
    A value may be one display name or a list of names (display name, nickname).
    A multi-word name also contributes its first word: people say "Morgan", not
    "Morgan Freeman". Only the FIRST word: "Jaspie Smart" must not make "smart"
    a name. A participant whose name is one of HER names is her, not a person
    (a caller that forgot her_id): dropped, or she would count as another human."""
    out: List[Tuple[Any, frozenset]] = []
    try:
        items = list((participants or {}).items())
    except Exception:  # noqa: BLE001 -- a bad participants argument is "nobody", not a crash
        return out
    for key, val in items:
        if _same_id(key, speaker_id) or _same_id(key, her_id):
            continue
        names = [val] if isinstance(val, str) else list(val or [])
        forms = set()
        for n in names:
            n = " ".join(str(n or "").lower().lstrip("@").split())
            if not n:
                continue
            forms.add(n)
            first = n.split(" ")[0]
            forms.add(first)
        forms = {f for f in forms if len(f) >= 2 and f not in _STOP_NAMES and " " not in f}
        if forms & hers:
            continue
        if forms:
            out.append((key, frozenset(forms)))
    return out


def _is_question(text: str, toks: Sequence[_Tok]) -> bool:
    if str(text or "").rstrip().endswith("?"):
        return True
    for tk in toks:
        if tk.w in _FILLERS and tk.w not in _QUESTION_START:
            continue
        return tk.w.replace("'", "") in _QUESTION_START
    return False


def _vocative(toks: Sequence[_Tok], i: int, ambiguous: bool = False, question: bool = False) -> Optional[str]:
    """Is the name at toks[i] spoken TO? 'start', 'end', 'mid' (between commas)
    or None (a mention: the speaker is talking about the person)."""
    tk = toks[i]
    if tk.poss:
        return None                                  # "Astra's room" is about her
    n = len(toks)
    before = toks[:i]
    greeted = any(b.w in _GREETINGS for b in before)
    if ambiguous and not (tk.comma or greeted or (i > 0 and before[-1].comma)):
        return None                                  # "Will you come?" is a question, not a name
    if i < NAME_LEAD_WORDS and all(b.w in _FILLERS for b in before):
        nxt = toks[i + 1] if i + 1 < n else None
        if (nxt is not None and not tk.comma and nxt.w in _THIRD_VERBS
                and not any(x.w in _SECOND for x in toks[i + 1:i + 4])):
            nxt2 = toks[i + 2] if i + 2 < n else None
            if question and nxt.w in _QUESTION_AUX and nxt2 is not None and nxt2.w in _QUESTION_SUBJ:
                return "start"                       # "Astra is it going to rain?"
            return None                              # "Astra said ..." / "Morgan is great"
        return "start"
    if i == n - 1 and i >= 1:
        prev = toks[i - 1]
        if prev.w in _THIRD_PREPS and not prev.comma:
            return None                              # "ask Astra", "talking to Astra"
        if prev.comma or prev.w in _FILLERS or any(b.w in _SECOND for b in before):
            return "end"                             # ", Astra?"  "thanks Astra"  "what do you think Astra"
        return None
    if i >= 1 and before[-1].comma and tk.comma:
        return "mid"                                 # "so tell me, Astra, what ..."
    return None


def _sentence_vocative(toks: Sequence[_Tok], i: int, ambiguous: bool = False) -> Optional[str]:
    """ASTRA_VOICE_ADDRESS_SENTENCES: is the name at toks[i] spoken TO at the start or end of its own
    sentence? 'start', 'end' or None. Only asked after _vocative said no (whole-line rules first)."""
    tk = toks[i]
    if tk.poss:
        return None
    s = i
    while s > 0 and not any(c in _SENT_END for c in toks[s - 1].trail):
        s -= 1
    e = i
    while e < len(toks) - 1 and not any(c in _SENT_END for c in toks[e].trail):
        e += 1
    sub = list(toks[s:e + 1])
    j = i - s
    lead = 0
    while lead < j and sub[lead].w in _LEAD_EXTRA:
        lead += 1                                    # "Or then Astra tell me ..." -> "Astra tell me ..."
    sub, j = sub[lead:], j - lead
    text = " ".join(t.w + t.trail for t in sub)
    kind = _vocative(sub, j, ambiguous=ambiguous, question=_is_question(text, sub))
    if kind in ("start", "end"):
        return kind
    if j == len(sub) - 1 and j >= 1 and not ambiguous:
        prev = sub[j - 1]
        first = next((t.w for t in sub[:j] if t.w not in _FILLERS or t.w in _IMPERATIVE), "")
        if first in _IMPERATIVE and prev.w not in _THIRD_PREPS:
            return "end"                             # "Please continue Astra."  "Tell me more Astra."
    return None


def _band_conf(kind: str, strong: bool, her: bool) -> float:
    if her:
        base = {"start": 0.9, "end": 0.8, "mid": 0.75}[kind]
    else:
        base = {"start": 0.75, "end": 0.7, "mid": 0.65}[kind]
    return base if strong else base - 0.2


_KIND_REASON = {"start": "in_first_words", "end": "at_end", "mid": "between_commas"}


def band(confidence: float) -> str:
    """'high', 'medium' or 'low' -- what a caller may act on."""
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        return "low"
    return "high" if c >= HIGH else ("medium" if c >= MEDIUM else "low")


def _norm_record(r: Any) -> Optional[Tuple[Any, Optional[float], Optional[float], Any]]:
    """(who, t0, t1, to) from a dict, an object with user_id/start/end, or a
    tuple (who, t0, t1) / (who, t_end). Anything else is skipped."""
    try:
        if isinstance(r, dict):
            who = r.get("who", r.get("user_id"))
            t0 = r.get("t0", r.get("start"))
            t1 = r.get("t1", r.get("end"))
            to = r.get("to")
        elif isinstance(r, (tuple, list)):
            who = r[0] if r else None
            if len(r) >= 3:
                t0, t1 = r[1], r[2]
            elif len(r) == 2:
                t0, t1 = None, r[1]
            else:
                t0 = t1 = None
            to = r[3] if len(r) >= 4 else None
        else:
            who = getattr(r, "who", getattr(r, "user_id", None))
            t0 = getattr(r, "t0", getattr(r, "start", None))
            t1 = getattr(r, "t1", getattr(r, "end", None))
            to = getattr(r, "to", None)
        if who is None:
            return None
        t0 = None if t0 is None else float(t0)
        t1 = None if t1 is None else float(t1)
        if t1 is None:
            t1 = t0
        if t0 is None:
            t0 = t1
        return who, t0, t1, to
    except Exception:  # noqa: BLE001 -- one malformed record is not a reason to lose the guess
        return None


def _is_her(who: Any, her_id: Any) -> bool:
    return str(who).lower() == HER or _same_id(who, her_id)


def guess_addressee(text: str,
                    speaker_id: Any,
                    participants: Dict[Any, Any],
                    aliases: Iterable[str] = DEFAULT_ALIASES,
                    last_speakers: Iterable[Any] = (),
                    *,
                    t: Optional[float] = None,
                    her_id: Any = None,
                    weak_aliases: Iterable[str] = (),
                    pause_s: float = PAUSE_S,
                    follow_up_s: float = FOLLOW_UP_S,
                    mention_follow_up: bool = False,
                    third_person_guard: bool = False,
                    sentence_vocative: bool = False,
                    solo_mention: bool = False,
                    heard_as: Optional[str] = None) -> Tuple[Any, float, str]:
    """Who was this line said to? -> (who, confidence 0..0.9, reason).

    text          the transcript
    speaker_id    the account that said it (never returned as the addressee)
    participants  {id: display name | [names]} of the people present; her own
                  entry, if any, is ignored (give her_id to be sure)
    aliases       what she is called ("astra"); `weak_aliases` are the forms
                  Whisper mishears her as, at a lower confidence
    last_speakers recent lines, oldest first, in the same time base as `t`:
                  dicts {who, t0, t1, to} (who = an id or HER), objects with
                  user_id/start/end, or tuples (who, t0, t1)
    t             when this line began; without it nothing timed can be
                  claimed and follow-ups are guessed from order alone

    In order: (1) a name spoken TO (start, end or between commas; her name is
    strongest); (2) her name or a participant's only MENTIONED: low, not to
    them; (3) a reply or question straight after her own line, or a question
    after a silence; (4) None, 'unclear'. See the module docstring for why it
    is stricter than the text bridge.

    mention_follow_up (ASTRA_ALIAS_ADDRESS; False = the old rule exactly): a line that only
    MENTIONS a participant, said within FOLLOW_UP_NEAR_S of her own line, is a reply to her
    when her line was to this speaker (or to nobody), or when it names the very person her
    line was addressed to: "No, it's not Jaspie, it's Morgan." (13 Oct, seq 49, skipped).
    third_person_guard (ASTRA_ATTENTION_YIELD; False = the old rule exactly): a follow-up
    that talks about someone as he/she with no "you" is not taken as said to her.
    sentence_vocative (ASTRA_VOICE_ADDRESS_SENTENCES; False = the old rule exactly): a name at the start
    or end of any sentence is spoken to, after "or/then/and/now/so" too, and a request ending on the
    name is said to them (19 Oct: "Please continue Astra. You got caught up there." and "Or then Astra
    tell me your whole story." were both skipped as "talks about me").
    solo_mention (ASTRA_VOICE_ADDRESS_SENTENCES): when nobody but the speaker and her is in the call, a
    line that only mentions her is taken as said to her (0.5, "mention_alone_with_her"): there is no
    one else in the call it could be said to.
    heard_as (WAK-44 ASTRA_VOICE_ADDRESS_BY_VOICE; None = the old rule exactly): "other" when the voice check
    found a different voice than the account's own saved one on this mic (a second person, a stranger, or
    overlapping voices). A name spoken to her still counts; the conversation rules (a follow-up after her
    line, a question after a pause) do not, because that voice is not the one she was talking with."""
    toks = _tokens(text)
    if not toks:
        return None, 0.0, "empty"

    strong = {str(a).strip().lower().lstrip("@") for a in (aliases or ()) if str(a).strip()}
    weak = {str(a).strip().lower().lstrip("@") for a in (weak_aliases or ()) if str(a).strip()} - strong
    people = _participant_forms(participants, speaker_id, her_id, frozenset(strong | weak))
    question = _is_question(text, toks)

    # ---- 1 and 2: names in the line
    best: Optional[Tuple[int, Any, float, str]] = None       # (position, who, conf, reason)
    her_mention = False
    person_mention = False
    mentioned = set()
    for i, tk in enumerate(toks):
        is_strong = tk.base in strong
        is_weak = tk.base in weak
        if is_strong or is_weak:
            kind = _vocative(toks, i, question=question)
            if not kind and sentence_vocative:
                skind = _sentence_vocative(toks, i)
                if skind:
                    conf = _band_conf(skind, is_strong, her=True) - 0.05
                    if best is None:
                        best = (i, HER, conf, ("" if is_strong else "alias_") + "name_sentence_" + skind)
                    continue
            if kind:
                conf = _band_conf(kind, is_strong, her=True)
                reason = ("" if is_strong else "alias_") + "name" + "_" + _KIND_REASON[kind]
                if best is None:
                    best = (i, HER, conf, reason)
            elif is_strong:
                her_mention = True
            continue
        for key, forms in people:
            if tk.base in forms:
                kind = _vocative(toks, i, ambiguous=tk.base in _AMBIGUOUS_NAMES, question=question)
                if not kind and sentence_vocative:
                    skind = _sentence_vocative(toks, i, ambiguous=tk.base in _AMBIGUOUS_NAMES)
                    if skind:
                        if best is None:
                            best = (i, key, _band_conf(skind, True, her=False) - 0.05,
                                    "participant_name_sentence_" + skind)
                        break
                if kind:
                    if best is None:
                        best = (i, key, _band_conf(kind, True, her=False),
                                "participant_name_" + _KIND_REASON[kind])
                elif tk.base not in _AMBIGUOUS_NAMES:
                    # "Will you come?" is not a mention of Will; "Morgan said ..." is one
                    person_mention = True
                    mentioned.add(str(key))
                break
    if best is not None:
        return best[1], round(min(best[2], MAX_CONFIDENCE), 2), best[3]
    if her_mention:
        if solo_mention and not people:
            # ASTRA_VOICE_ADDRESS_SENTENCES: nobody else is in the call to say it to
            return HER, 0.5, "mention_alone_with_her"
        # "did you see what Astra said": said to somebody else, about her
        return None, 0.2, "mentions_her_third_person"
    if person_mention and not mention_follow_up:
        return None, 0.15, "mentions_participant_third_person"

    # ---- 3: nobody named; use the conversation
    if heard_as == "other":
        return None, 0.2, "other_voice_on_mic"
    recs = [r for r in (_norm_record(x) for x in (last_speakers or ())) if r is not None]
    if t is not None:
        # Only what had BEGUN when this line began can be what it follows. The e2e call (2026-10-05)
        # showed why: a transcript lands seconds after the speech (STT queue), so by then her own
        # LATER line is already in the log, and "Honestly, I thought the ending was a bit rushed." was
        # read as a reply to a line she began 34 s afterwards (the gap was clamped to 0, the follow-up
        # window opened). The records also arrive in log order, not time order, for the same reason.
        recs = [r for r in recs if r[1] is None or r[1] <= float(t)]
        if all(r[1] is not None for r in recs):
            recs.sort(key=lambda r: r[1])
    n_words = len(toks)
    # the latest line by SOMEONE ELSE: the speaker's own earlier lines are the
    # same speech continuing ("yeah ... so what do you think?")
    prev = None
    for r in reversed(recs):
        if not _same_id(r[0], speaker_id):
            prev = r
            break
    if person_mention:
        # only reached with mention_follow_up (ASTRA_ALIAS_ADDRESS)
        if (prev is not None and _is_her(prev[0], her_id) and t is not None and prev[2] is not None
                and max(0.0, float(t) - prev[2]) <= FOLLOW_UP_NEAR_S and n_words <= FOLLOW_UP_MAX_WORDS):
            to = prev[3]
            if to is None or _is_her(to, her_id) or _same_id(to, speaker_id):
                return HER, 0.5, "follow_up_after_her_line_names_other"
            if str(to) in mentioned:
                return HER, 0.5, "follow_up_names_her_addressee"
        return None, 0.15, "mentions_participant_third_person"
    if prev is not None and _is_her(prev[0], her_id):
        gap = None if (t is None or prev[2] is None) else max(0.0, float(t) - prev[2])
        if gap is None:
            conf = 0.5 if question else 0.4          # order alone: weaker
        elif gap <= FOLLOW_UP_NEAR_S:
            conf = 0.6 if question else 0.5
        elif gap <= follow_up_s:
            conf = 0.5 if question else 0.35
        else:
            conf = 0.0
        if (conf and third_person_guard and any(tk.w in _THIRD_SUBJ for tk in toks)
                and not any(tk.w in _SECOND for tk in toks)):
            return None, 0.2, "follow_up_talks_about_someone"
        if conf and n_words <= FOLLOW_UP_MAX_WORDS:
            to = prev[3]
            if to is not None and not _is_her(to, her_id) and not _same_id(to, speaker_id):
                # she was speaking to somebody else; this may be them butting in
                return HER, round(min(conf, 0.3), 2), "follow_up_after_her_line_to_other"
            return HER, round(min(conf, MAX_CONFIDENCE), 2), "follow_up_after_her_line"

    if question:
        others = [k for k, _ in people]
        last_end = None
        for r in recs:
            if r[2] is not None and (last_end is None or r[2] > last_end):
                last_end = r[2]
        if t is not None and (last_end is None or float(t) - last_end >= pause_s):
            if not others:
                return HER, 0.5, "question_after_pause_alone_with_her"
            return HER, 0.3, "question_after_pause"
        if t is None and not others:
            return HER, 0.4, "question_alone_with_her"
    return None, 0.0, "unclear"
