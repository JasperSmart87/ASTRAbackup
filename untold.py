"""untold.py -- "what was the anime called again?" when he never said: an honest gap, composed by code from his own words.

Multi-turn evaluation (2026-09-30, work/coherence-eval-2026-09-30): he said "im watching some anime with my son Rory right now" and later asked the title. He never
named it. In two of three runs the 3B model supplied a title ("Dragon Ball", "The Promised Neverland") and said he had told her. A question whose answer is NOT in
the record has no receipt for a model to read, so nothing stopped it inventing one. Here the gap is the receipt: the answer quotes the words he DID say, verbatim:

    Earlier today at 20:14 you told me: "im watching some anime with my son Rory right now". You did not say which anime it was, so I do not have its name from what you told me.

"You did not say" must never be false, so this stays SILENT unless it can show there is no title in what he said (his 2026-08-12 rule: a wrong name is worse than an
honest gap). Two adversarial reviews (about 6,000 generated cases, a real-journal replay, code review and mutation testing) showed that hunting for title CUES cannot
work, because a lowercase title needs no cue. So the test is the reverse: a text is TITLE-FREE only when every word in it is an ordinary one (function words and everyday
vocabulary, lightly stemmed; ORDINARY) or a name he introduced with a kin word ("my son Rory"), it has no quotation mark of any kind, no "called X", no capitalised non-name
word and no pictogram, and a short fragment ("its another", "friends", "24") is only title-free when it is chatter. It fires only when ALL of these hold:
  1. a person asked one of a few closed title questions (parse_ask);
  2. in the last five days he said, in a plain statement, that he is or was doing something with a thing of that kind (watching, playing, reading ... an anime, a show);
  3. the message he said it in is title-free, and so is every message of his from his EARLIEST such statement of the last day onward, every unattributed or other person's line in
     that span, and his own repeats of the title question;
  4. every line of his in the last day is title-free (whatever it is about), and every line of his in the last five days that is about doing something is;
  5. nothing she has said since (her replies, what she said first, her last line before the mention) carries a title candidate, unless he said nothing after it that could
     accept it: her guess or her invention ("likely Demon Slayer") matters only if he then made a statement ("yeah"); his questions to her accept nothing, and "you did not say
     which anime it was" is then still true, and corrects her.
Anything doubtful, or longer than a chat message, is silence and the turn runs as before. Real reach is therefore minutes, not days: a later message with any content word
in it ("sofa", "job") ends it. The residual it cannot close without a list of titles: a title of four or more ordinary words ("who do you think you are"), a title made of
reaction words ("hello"), her own single-word titles at the start of a sentence, and a title inside parentheses or made only of symbols.
Pure: no store, no model; barks.py hands it his words (recent_dialogue.speech_about, threads.recent).
"""
import re
import time

import threads

# ask noun -> the nouns of HIS that can be what he is asking about
_SHOWS = {'show', 'series', 'programme', 'program', 'anime', 'cartoon', 'documentary'}
GROUPS = {
    'anime': {'anime'}, 'show': _SHOWS, 'series': _SHOWS, 'programme': _SHOWS, 'program': _SHOWS,
    'cartoon': {'cartoon', 'anime'}, 'movie': {'movie', 'film'}, 'documentary': {'documentary'},
    'book': {'book', 'novel'}, 'novel': {'book', 'novel'}, 'song': {'song'}, 'album': {'album'}, 'podcast': {'podcast'},
}
# A title can hide in a message that uses ANY word of the family ("we watched a show called X" when he is asked about the anime).
_SCREEN = {'show', 'series', 'programme', 'program', 'anime', 'cartoon', 'documentary', 'movie', 'film'}
FAMILY = {'anime': _SCREEN, 'show': _SCREEN, 'series': _SCREEN, 'programme': _SCREEN, 'program': _SCREEN, 'cartoon': _SCREEN, 'movie': _SCREEN, 'documentary': _SCREEN,
          'book': {'book', 'novel'}, 'novel': {'book', 'novel'}, 'song': {'song', 'album'}, 'album': {'song', 'album'}, 'podcast': {'podcast'}}
_FAMILY_ALL = set().union(*FAMILY.values())
_CAT = r"(?:anime|tv\s+show|tv\s+series|show|series|programme|program|cartoon|movie|documentary|book|novel|song|album|podcast)"
_LEAD = r"^\W*(?:(?:and|so|wait|sorry|um|oh|hey|astra|hang\s+on|hold\s+on)\W+)*"
_TAIL = r"(?:\s+again)?\W*$"
_THE = r"(?:the|that|this)"
_ASKS = [re.compile(p, re.I) for p in (
    _LEAD + r"what(?:'s|s|\s+is|\s+was)\s+" + _THE + r"\s+(?P<c>" + _CAT + r")(?:'s)?\s+(?:called|named|titled|name|title)" + _TAIL,
    _LEAD + r"what(?:'s|s|\s+is|\s+was)\s+the\s+(?:name|title)\s+of\s+" + _THE + r"\s+(?P<c>" + _CAT + r")" + _TAIL,
    _LEAD + r"(?:which|what)\s+(?P<c>" + _CAT + r")\s+(?:was|is)\s+(?:it|that)" + _TAIL,
    _LEAD + r"(?:do|can|could)\s+you\s+(?:remember|recall|know)\s+(?:what\s+" + _THE + r"\s+(?P<c>" + _CAT + r")\s+(?:was\s+)?called"
            r"|the\s+(?:name|title)(?:\s+of\s+" + _THE + r"\s+(?P<d>" + _CAT + r"))?)" + _TAIL,
    _LEAD + r"what(?:'s|s|\s+is|\s+was)\s+it\s+called" + _TAIL,
)]
MAX_ASK_WORDS = 12
WINDOW_S = 5 * 86400                     # the reach of the thread store; real reach is shorter (a later message with a content word ends it)
EARLIER_S = 86400                        # every line of his this recent is checked; doing-lines are checked over the whole window
BEFORE_MENTION_S = 600                   # her last line before the mention: he may be answering it
NOUNLESS_S = 1800                        # "what was it called?" resolves to a mention only if the mention is this recent
MAX_TEXT = 1500                          # longer than that is not a chat message: no claim (and it bounds every regex below)

_NOUN = re.compile(r"\b(anime|show|series|programme|program|cartoon|documentary|movie|film|book|novel|song|album|podcast)\b", re.I)
# the subject of a doing is I / we / me: "my son is watching anime" is not something HE is doing
_SUBJECT = re.compile(r"\b(?:i|im|i'm|ive|i've|we|we're|we've|me)\b", re.I)
# a doing with no stated subject ("just started watching an anime with my wife", "watching some anime"): in his register the subject is dropped, and he is the one typing
_STARTS_WITH_ACT = re.compile(r"^\s*(?:(?:just|currently|still|now|also|so|and)\s+)*(?:watch\w*|play\w*|read\w*|listen\w*|binge\w*|rewatch\w*|start\w*|finish\w*)", re.I)
_ACT = re.compile(r"\b(?:watch(?:ing|ed)?|saw|seen|play(?:ing|ed)?|read(?:ing)?|listen(?:ing|ed)?|binge(?:d|ing)?|binging|rewatch(?:ing|ed)?|start(?:ed|ing)|finish(?:ed|ing))\b", re.I)
_TASTE = re.compile(r"\b(?:love|loved|like|liked|favou?rite|fan|obsessed|recommend\w*|think\s+of|heard\s+of|seen|know|into|best|rewatch\w*)\b", re.I)
_NOT_A_DOING = re.compile(r"\b(?:never|not|no|dont|don't|do\s+not|didnt|didn't|cant|can't|cannot|wont|won't|should|shall|might|maybe|perhaps|would|could|wanna|want|gonna|"
                          r"going\s+to|about\s+to|planning|hope|wish|if|whether|unless|will|ill|i'll|love|loved|used\s+to|once|said|says|told)\b", re.I)

# --- a title candidate: anything that could BE the name ----------------------------------------------------------------------------------
# any quotation or emphasis mark, of any style (smart quotes arrive from a phone by themselves), a hashtag or an @ handle
_QUOTED = re.compile(r"[\"“”`«»„‹›「」『』❝❞]|\*[^*\s][^*]*\*|\b_[^_\s][^_]*_\b|(?<!\w)'[^'\n]{2,40}'(?!\w)|"
                     r"(?<!\w)‘[^‘’\n]{1,40}’(?!\w)|(?<!\w)[#@]\w|~[^~\s][^~]*~|<[^<>\s][^<>]*>|\[[^\[\]]{1,40}\]|\{[^{}]{1,40}\}|\|[^|]{1,40}\|")
_CALLED = re.compile(r"\b(?:called|named|titled|entitled|known\s+as)\s+(?!again\b)\S", re.I)
_TOKEN = re.compile(r"[^\W_][\w'’-]*")                                # a word in any script
_NAMELESS = {'i', 'tv', 'ok', 'lol', 'omg', 'ai', 'uk', 'usa', 'pc', 'dm', 'astra', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday',
             'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december',
             'netflix', 'youtube', 'disney', 'hulu', 'amazon', 'crunchyroll', 'spotify', 'twitch', 'iplayer', 'itv', 'bbc', 'google',
             'mastermind', 'wordle', 'sokoban', 'discord', 'easel'}                      # her own games and places: she says them all the time, none is his title
_RISKY = _NAMELESS - {'i', 'tv', 'ok', 'lol', 'omg', 'ai', 'uk', 'usa', 'pc', 'dm', 'astra'}    # words that are also titles ("Wednesday", "Mastermind"): only inside a longer clause
# Ordinary words: function words and the everyday vocabulary of saying what you are doing. NOT 'one' ("watching one piece", "the one with the ninja"). A word outside
# this set, after light stemming, is a word a title could be: better silent than wrong.
ORDINARY = set("""
a an the this that these those some any another more much many few all both each every no none other such either neither own
i me my mine myself we us our ours you your yours he him his she her hers they them their theirs it its itself who whom whose which what whatever
is are am was were be been being do does did done have has had having will would can could should shall may might must get got gotten going gonna wanna let lets
watch see saw seen look play read listen sit stand lay lie sleep slept wake woke eat ate drink drank cook make made take took give gave put keep kept hold held run ran walk drive
ride stay live work study learn teach try use need want like love hate enjoy feel felt think thought know knew believe hope wish wait call talk speak say said tell told ask asked remember forget forgot remind mean meant binge rewatch
answer show showed help start stop finish begin began end open close turn move change fall fell rise rose ring sip nap rest relax chill hang come came go went
im ive id ill dont didnt cant wont isnt its thats whats hes shes theyre youre arent wasnt werent doesnt theres heres wheres whos hows weve youve theyve wed youd hed couldnt wouldnt shouldnt
with without and or but so because if then than as at by for from in into of on onto to up down out over under about after before while during until since through again once too
also just only even still yet really very quite pretty right now today tonight tomorrow yesterday later earlier soon already always never often sometimes not nor
haha hah hehe lol lmao xd ok okay yeah yep yes nope nah well hmm um uh oh ah wow hey hi hello please thanks thank sorry sure maybe probably actually basically literally anyway
man woman boy girl kid child children baby mum mom dad mother father son daughter wife husband partner friend brother sister family people person guy everyone someone anyone
nobody everybody thing stuff way time day night morning evening afternoon week weekend month year hour minute moment while
sofa couch bed chair room house home kitchen garden door window floor table tv telly screen phone laptop computer tablet car bus train bike
food dinner lunch breakfast snack tea coffee pizza pasta popcorn chips biscuit cake chocolate sweet water juice beer wine
anime show series programme program cartoon documentary movie film book novel song album podcast episode season video videos
good great nice cool fun funny new old best better bad worse awesome amazing lovely cosy cozy long short first last next same different big little small tired asleep awake busy
quiet loud happy sad ready free late early real true
lot lots bit kind sort piece part half whole
here there where when why how together again
""".split())                                                         # NOT 'one': "watching one piece", "the one with the ninja"
# Chatter: what a SHORT fragment ("its nice", "yeah", "haha ok") may consist of. Far smaller than ORDINARY: a bare one- to three-word line is exactly the shape of a title.
_CHAT = set("""a an the this that these those some any another more much many few all both each every no none other such either neither own
i me my mine myself we us our ours you your yours he him his she her hers they them their theirs it its itself who whom whose which what
is are am was were be been being do does did have has had will would can could should shall may might must get got going gonna wanna let lets
im ive id ill dont didnt cant wont isnt thats whats hes shes theyre youre arent wasnt werent doesnt theres heres whos hows weve youve theyve
with without and or but so because if then than as at by for from in into of on onto to up down out over under about after before while until since through again once too
also just only even still yet really very quite pretty right now today tonight tomorrow yesterday later earlier soon already always never often sometimes not nor
haha hah hehe lol lmao xd ok okay yeah yep yes nope nah well hmm um uh oh ah wow hey hi hello please thanks thank sorry sure maybe probably actually basically literally anyway
good great nice cool fun funny lovely amazing awesome sad happy tired ready late early real true night morning evening
here there where when why how together episode season ep dinner lunch breakfast tea food astra""".split())
_CHAT_VERBS = set("love like enjoy hate laugh cry smile sleep eat drink watch look see play sit stay come go say think know want need feel".split())
_REACT = set("haha hah hehe lol lmao xd ok okay yeah yep yes nope nah well hmm um uh oh ah wow hey hi hello please thanks thank sorry sure maybe probably anyway no good great nice cool fun funny "
             "lovely amazing awesome sad happy tired ready late early real true morning evening afternoon night goodnight bye goodbye cheers".split())
_FILLER = {'its', 'it', 'is', 'was', 'yeah', 'yep', 'ok', 'okay', 'oh', 'and', 'so', 'the', 'a', 'an', 'haha', 'lol', 'hey', 'well', 'um', 'uh', 'hmm', 'wait', 'astra'}
_SYMBOL = re.compile(r"[^\w\s\x00-\x7f‘’“”–—… -¿]")       # emoji and other symbols
_SMILEYS = set("😂😀😁🙂🙃😊😄😆🤣😅😉😌😎🤗👍👌🙏❤♥️🥰😍🍿️‍")
_KIN = r"(?:son|daughter|wife|husband|partner|friend|brother|sister|dad|mum|mom|mother|father|girlfriend|boyfriend|kid|nephew|niece|cousin)"
_KIN_NAME = re.compile(r"\b(?i:my)\s+(?i:" + _KIN[3:-1] + r")\s+([A-Z][a-z]{1,15})\b")            # a capitalised name after "my son" (any case of "my")
# a cue in HER prose that a lowercase word after it is a title: "that might be bleach", "how about naruto"
_CUE_AHEAD = re.compile(r"\b(?:sounds?\s+like|might\s+be|may\s+be|could\s+be|maybe|perhaps|probably|how\s+about|what\s+about|bet\s+(?:you|it)(?:\s+\w+)?|it(?:'s|’s)|that(?:'s|’s)|"
                        r"watch(?:ing|ed)|seen|heard\s+of|love[sd]?)\s+([^\W\d_][\w'’-]*)", re.I)


def _clean(text):
    """One bounded line: whitespace collapsed, runs of punctuation shortened, at most MAX_TEXT characters (every regex here is then linear in practice)."""
    t = re.sub(r'\s+', ' ', str(text or '')).strip()[:MAX_TEXT]
    return re.sub(r'([-,;:.!?*_~=])\1{2,}', r'\1\1', t)


def _too_long(text):
    return len(re.sub(r'\s+', ' ', str(text or '')).strip()) > MAX_TEXT


def kin_names(texts):
    """Names he introduced himself with a kin word ("my son Rory"): a person, not a title. Pass only HIS lines: someone else's "my son Naruto" is no reason to trust his."""
    return {m.group(1).lower() for t in texts for m in _KIN_NAME.finditer(_clean(t))}


def _stems(w):
    yield w
    if w.endswith('ies') and len(w) > 4:
        yield w[:-3] + 'y'
    if w.endswith('es') and len(w) > 3:
        yield w[:-2]
    if w.endswith('s') and len(w) > 3:
        yield w[:-1]
    if w.endswith('ing') and len(w) > 4:
        yield w[:-3]
        yield w[:-3] + 'e'
        if len(w) > 5 and w[-4] == w[-5]:
            yield w[:-4]                                               # sipping -> sip
    if w.endswith('ed') and len(w) > 3:
        yield w[:-2]
        yield w[:-1]
        if len(w) > 4 and w[-3] == w[-4]:
            yield w[:-3]
    if w.endswith('ly') and len(w) > 4:
        yield w[:-2]
    if w.endswith('er') and len(w) > 4:
        yield w[:-2]


def _ordinary(word, names=frozenset()):
    w = str(word).lower().replace('’', "'")
    if re.fullmatch(r'\d{1,2}', w):
        return True
    if w.endswith("'s") and len(w) > 3:
        if w[:-2] in names:
            return True
        w = w[:-2]
    bare = w.replace("'", '').strip('-')
    if not bare:
        return True
    if bare in names or bare in _NAMELESS or bare in ORDINARY:
        return True
    if w in ORDINARY or re.match(r"i'", w):
        return True
    return any(s in ORDINARY for s in _stems(bare))


def _toks(text):
    return [m.group(0) for m in _TOKEN.finditer(_clean(text))]


def _pictogram(text):
    return any(ch not in _SMILEYS for ch in _SYMBOL.findall(_clean(text)))


def title_free(text, names=frozenset()):
    """True when every word of `text` is ordinary or a name he gave, and it has no quotation mark, "called X", capitalised non-name word or pictogram."""
    text = _clean(text)
    if _QUOTED.search(text) or _CALLED.search(text) or _pictogram(text):
        return False
    for m in _TOKEN.finditer(text):
        w = m.group(0)
        if not _ordinary(w, names):
            return False
        w = re.sub(r"['’]s$", '', w)
        if w[0].isupper() and len(w) > 1 and w.lower() not in names and w.lower() not in _NAMELESS:
            before = text[:m.start()].rstrip(' "“”(*_')
            if before and before[-1] not in '.!?\n:;':                # a sentence's first word is capitalised anyway
                return False
    return True


def _chat_word(w):
    w = w.replace("'", '').replace('’', '')
    return w in _CHAT or w in _CHAT_VERBS or any(s in _CHAT_VERBS for s in _stems(w))


def _fragment_bad(clause):
    """A clause of at most three words that is not wholly chatter could be a bare title ("its another", "friends", "let it be", "24"); a single word must be a reaction."""
    t = [w.lower().replace('’', "'") for w in _toks(clause)]
    core = [w for w in t if w not in _FILLER]
    if not core or len(t) > 3:
        return False
    if {n.lower() for n in _NOUN.findall(clause)} & _FAMILY_ALL:
        return False                                                   # the doing clause itself ("im watching some anime") is judged by its other rules
    if len(core) == 1:
        return core[0] not in _REACT
    return not all(_chat_word(w) for w in core)


def _is_doing_clause(clause):
    return bool({n.lower() for n in _NOUN.findall(clause)} & _FAMILY_ALL) and bool(_SUBJECT.search(clause) or _STARTS_WITH_ACT.match(clause)) and bool(_ACT.search(clause))


def text_free(text, names=frozenset(), *, allow_ask=False):
    """One whole message of his (or anyone's) is free of any title: not longer than a chat message, no quotation of any style, and every clause (and every piece of a clause
    split at a comma, colon, dash, bracket or "its") is title-free, a chatter fragment, or (allow_ask) his own title question with no pictogram on it."""
    if _too_long(text) or _QUOTED.search(re.sub(r'\s+', ' ', str(text or ''))):
        return False
    for c in _clauses(text):
        if allow_ask and parse_ask(c) and not _pictogram(c):
            continue
        if not title_free(c, names):
            return False
        tk = _toks(c)
        if len(tk) <= 3 and any(re.fullmatch(r'\d{1,2}', w) or w.lower() in _RISKY for w in tk):
            return False                                               # "24", "Wednesday": a title unless it sits in a longer sentence
        if _fragment_bad(c) and not _is_doing_clause(c):
            return False
        for seg in re.split(r"\s*(?:[,:;()–—]|\s-\s|\bits\b|\bit['’]s\b|\bit\s+is\b)\s*", c):
            if seg and _fragment_bad(seg) and not _is_doing_clause(seg):
                return False
    return True


def title_candidates(text, names=frozenset()):
    """Why `text` (HER words: long, natural prose) might contain a title: [] when it has no cue. Cues only; her prose cannot be held to ordinary words."""
    if _too_long(text):
        return ['too long']
    text = _clean(text)
    hits = []
    if _QUOTED.search(text):
        hits.append('quoted')
    if _CALLED.search(text):
        hits.append('called')
    for m in re.finditer(r"[^\W\d_][\w'’-]*", text):
        w = re.sub(r"['’]s$", '', m.group(0))                         # Rory's, Jasper's
        if w.lower() in _NAMELESS or w.lower() in names or re.match(r"i['’]", w, re.I) or not (w[0].isupper() and len(w) > 1 or w.isupper()):
            continue
        before = text[:m.start()].rstrip(' \t"“”(*_')
        if before == '' or before[-1] in '.!?\n:;':
            continue
        hits.append('capitalised ' + w)
        break
    for q in re.findall(r"[^.!?\n]*\?", text):                        # a question of hers naming something unfamiliar ("Is it bleach?")
        if not all(_ordinary(m.group(0), names) for m in _TOKEN.finditer(q)) and re.search(r"\b(?:is|was|are|were)\s+(?:it|that|this|you\s+watching)\b|\bit'?s\b", q, re.I):
            hits.append('question')
            break
    if not hits:
        for m in _CUE_AHEAD.finditer(text):                            # "that might be bleach", "how about naruto"
            if not _ordinary(m.group(1), names):
                hits.append('cue')
                break
    return hits


def without_quotes_of_his(text, his_texts):
    """Her own words with any double-quoted stretch that is HIS words (her earlier answer here quoted him) taken out, so it does not veto a repeat ask."""
    norm = lambda s: re.sub(r'\s+', ' ', str(s)).strip().lower()
    mine = [norm(t) for t in his_texts]

    def drop(m):
        return ' ' if any(norm(m.group(1)) in t for t in mine) else m.group(0)
    return re.sub(r'"([^"]{3,400})"', drop, _clean(text))


# --- the ask -------------------------------------------------------------------------------------------------------------------------------

def parse_ask(text):
    """{'noun': 'anime'|None} for one of the closed title questions, else None. `noun` is None for "what was it called again?"."""
    t = _clean(text).replace('’', "'").replace('‘', "'")
    if not t or len(t.split()) > MAX_ASK_WORDS:
        return None
    for rx in _ASKS:
        m = rx.match(t)
        if m:
            d = m.groupdict()
            noun = d.get('c') or d.get('d')
            return {'noun': re.sub(r'^tv\s+', '', noun.lower()) if noun else None}
    return None


# --- what he said ----------------------------------------------------------------------------------------------------------------------------

def _clauses(text):
    return [c.strip(' \t"“”') for c in threads._SPLIT.split(_clean(text)) if c.strip(' \t"“”')]


def _mentions(named, group):
    """His own plain statements that he is or was doing something with a thing of this kind: [(at, text, clause, nouns)], newest first. `nouns` is every kind of thing in the clause."""
    out = []
    for at, text in named:
        for clause in _clauses(text):
            if clause.endswith('?') or _NOT_A_DOING.search(clause) or re.match(r"^\s*(?:what|why|how|who|when|where|which|please|can|could|do|does|did|is|are|should)\b", clause, re.I):
                continue
            nouns = {n.lower() for n in _NOUN.findall(clause)} & group
            if nouns and (_SUBJECT.search(clause) or _STARTS_WITH_ACT.match(clause)) and _ACT.search(clause):
                out.append((at, text, clause, sorted(nouns)))
    return sorted(out, key=lambda m: -m[0])


def _quote(clause, noun, raw_text):
    """His own clause, at most 14 words, never ending on a function word, and only when it is a verbatim substring of what he typed (a collapsed space or a shortened run
    of punctuation would make it not his words); None otherwise."""
    words = clause.rstrip(' .!?,;:').split()
    cut = words[:14]
    while cut and len(words) > len(cut) and cut[-1].lower() in ORDINARY - _FAMILY_ALL - {'book', 'novel', 'song', 'album', 'podcast'}:
        cut.pop()
    q = ' '.join(cut)
    return q if q and re.search(r'\b' + noun + r'\b', q, re.I) and q in str(raw_text) else None


def _same(a, b):
    a, b = str(a), str(b)
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) == 400 and long_.startswith(short)                # the thread store keeps the first 400 characters of a message


def decide(asked_noun, named, unnamed, hers, now, known=frozenset()):
    """The answer line, or None (stay silent: the turn runs as before).

    named: [(at, text)] of his recent words, newest first. unnamed: [(at, text)] lines with no recorded speaker, another named person's, or an unfinished turn: they can only
    VETO. hers: what she has said (a list of (at, text); a string or a list of strings counts as said just now).
    """
    if isinstance(hers, str):
        hers = [hers] if hers else []
    hers = [h if isinstance(h, tuple) else (now, h) for h in hers]
    if asked_noun is not None:
        group = GROUPS.get(asked_noun)
        if not group:
            return None
        family = FAMILY.get(asked_noun, {asked_noun})
    else:                                                               # "what was it called?": only when everything he mentioned is one kind of thing
        nouns = {n for m in _mentions(named, _FAMILY_ALL) for n in m[3]}
        nouns = {'movie' if n == 'film' else 'book' if n == 'novel' else n for n in nouns}
        if len(nouns) != 1:
            return None
        noun = next(iter(nouns))
        group = {'movie', 'film'} if noun == 'movie' else {'book', 'novel'} if noun == 'book' else {noun}
        family = FAMILY.get(noun, {noun})
    found = _mentions(named, group)
    if not found:
        return None
    at0, text0, clause0, nouns0 = found[0]
    if asked_noun is None and now - at0 > NOUNLESS_S:
        return None                                                     # "it" can only be the thing he just mentioned
    noun0 = nouns0[0]
    at_first = min([m[0] for m in found if now - m[0] <= EARLIER_S] or [at0])      # his earliest such statement of the last day: the span to check starts there
    names = set(known) | kin_names([t for _, t in named])
    for at, text in named + unnamed:
        if _same(text, text0):                                          # the message he mentioned it in (the thread store keeps a second copy): all of it
            if not text_free(text, names):
                return None
        elif at >= at_first:                                            # said from his first mention of the day onward: title-free, or his own title question
            if not text_free(text, names, allow_ask=True):
                return None
        elif now - at <= EARLIER_S:                                     # earlier today: whatever it is about, it must be title-free
            if not text_free(text, names, allow_ask=True):
                return None
        elif (now - at <= WINDOW_S and _ACT.search(text)) or {n.lower() for n in _NOUN.findall(text)} & family:     # older: about doing something, or naming this kind of thing
            if not text_free(text, names, allow_ask=True):
                return None
    mine = [t for _, t in named + unnamed]
    for ta, her in hers:
        if ta < at_first - BEFORE_MENTION_S:
            continue                                                    # from her last line before the first mention (he may be answering it) onwards
        if _too_long(her):
            return None
        if not title_candidates(without_quotes_of_his(her, mine), names):
            continue
        # She named something (a guess, or an invention: the 3B said "likely Demon Slayer" before he had said a word about it). That matters only if he then said something that
        # could ACCEPT it: a statement ("yeah", "haha"), or the mention itself when her line came before it. His questions to her (what am I doing, who am I with, his own title
        # question) accept nothing, and "you did not say which anime it was" is then still true: it is what corrects her guess.
        for at, text in named + unnamed:
            if at > ta and not (_same(text, text0) and ta >= at_first - 5) and not all(c.endswith('?') or parse_ask(c) for c in _clauses(text)):
                return None
    quote = _quote(clause0, noun0, text0)
    when = threads._when_phrase(at0, now)
    if quote:
        return f'{when} you told me: "{quote}". You did not say which {noun0} it was, so I do not have its name from what you told me.'
    article = 'an' if noun0[0] in 'aeiou' else 'a'
    return f'You did mention {article} {noun0} {when[0].lower() + when[1:]}, but you did not say which one.'


_WATCH_KINDS = {'anime', 'show', 'series', 'programme', 'program', 'cartoon', 'movie', 'documentary'}


def answer(text, speaker, now=None):
    """The line for this ask from this person's real recent words, or None. Any store that cannot be read, or a window that may have been cut short, means None."""
    ask = parse_ask(text)
    if not ask or not speaker:
        return None
    now = time.time() if now is None else float(now)
    try:
        import people
        import recent_dialogue
        said = recent_dialogue.speech_about(speaker, now=now, window_s=WINDOW_S)
        if said['truncated']:
            return None                                                 # more lines than were read: the evidence is incomplete
        named, unnamed, hers = list(said['named']), list(said['unnamed']), list(said['hers'])
        for t in threads.recent(speaker, now - WINDOW_S):
            named.append((t['at'], str(t.get('full') or t.get('quote') or '')))
        named.sort(key=lambda r: -r[0])
        known = {str(n).lower() for n in people.known_names()}
        last = recent_dialogue.her_last_words(now=now)
    except Exception:  # noqa: BLE001
        return None
    try:
        import life_record
        items = life_record.items_behind(last, now=now, root=life_record._ROOT) if last else []
    except Exception:  # noqa: BLE001
        return None
    if items and (ask['noun'] is None or ask['noun'] in _WATCH_KINDS and any(i.get('tag') == 'watch' for i in items)):
        return None                                                     # she is talking about her own game, painting or video: "it" (or "the documentary") may be that
    return decide(ask['noun'], named, unnamed, hers, now, known)
