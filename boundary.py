"""The boundary check (2026-10-03, work/boundary-2026-10-03, PREDECLARATION_21): where do the WORDS of a reply put the line between her and the person?

Jasper: identity is where she ends and the other begins in the lossy language layer. Her most identity-shaped error is a line that moves in translation: "you watched" for what SHE watched, "your receipts" for HER
receipts, "Jasper's goal is..." to Jasper.

What this is, and is not (an independent review, 2026-10-03): it is LEXICAL. It does not consult ownership.py (which says whose a record is, from its fields); its premise is the list of her acts and things below, and
about three in four validated hits repeat a "you"/"your" from the person's own message. It reads what is written down (a pronoun with a verb or a noun she owns) and MISSES a boundary that moves without one. Structural
checking (a sentence about a record item, against the owner of that item) is the next step and needs its own labels. Pure, deterministic, no model, no write: boundary_report.py recomputes the metric from her journal on demand
(a stored annotation on the hot path was built and removed: it added a second 10 s database wait to the reply path and nothing the recomputation does not give).

Three flags:
  you_for_i      a "you"/"your" for something that is hers: her acts (watched, saved, painted, played, won, lost, rested ...), her things (receipts, records, paintings, body, posture ...).
  name_in_third  the person she is answering spoken about in the third person BY NAME (possessive, or as the subject of a verb). Read only when the speaker is a person (speaker_actor).
  generic_third  the same by the words "the user" / "the speaker" / "the human". WEAK: the words also name a third party in a summary of a video or a story (the held-out test: 3 of 8 hits were true), which rules cannot tell apart.
VALIDATION (PREDECLARATION_21; the test half was scored once, on the first version, whose third-person flag was the union of these two): you_for_i precision 0.82 recall 0.69 (PASS, 13 positives; 9 of the 11 test hits are
"you watched"); the union 0.50/0.83 on 6 positives (NOT DECIDABLE). Split afterwards, post hoc and said to be: by name only, 0 false positives in 340 replies but 10 hits only (dev 8 of 9, test 2 of 6 found: recall below the
bar); the generic words 4 of 10 hits true across both halves. A later typography fix (an apostrophe inside a word no longer opens a quotation; a curly quote cannot nest) changes no decision on the 340 validated replies, which
use curly apostrophes, and restores recall on replies typed with straight ones.
Code, quotations and emphasis are not her speech about anyone and are removed first; a name used as a greeting or an address ("Hello, Jasper.") is not a slip."""
import re

FLAGS = ('you_for_i', 'name_in_third', 'generic_third')

_FENCE = re.compile(r'```.*?```|`[^`\n]*`', re.S)
_QUOTED = re.compile(r'"[^"\n]*"|“[^“”\n]*”|\*[^*\n]+\*|(?<![A-Za-z])\'[^\'\n]{2,}\'(?![A-Za-z])')       # an apostrophe INSIDE a word (don't, Jasper's) never opens a quotation; a curly quote cannot nest
_HER_ACT = (r"watched|saved|painted|played|won|lost|rested|drew|cooled|named|titled")                      # acts of HER easel, game table, Watch control and rest only: "solved", "tried", "started" ... are as likely his
_HER_THING = (r"receipts?|records?|recent (?:days|actions|activities)|body|shoulders?|hips?|knees?|posture|fatigue|energy(?: reserve)?|paintings?|easel|games?|wins?|losses|loss|rests?|quiet time|tools?|notebooks?|workspace")
_YOU_I = (
    re.compile(r"\byou(?:'ve|’ve| have)?\s+(?:just |also |then |later |even |still |only |recently |already )?(?:" + _HER_ACT + r")\b", re.I),
    re.compile(r"\b(?:video|painting|game|sketch|drawing|picture|win|loss)s?\s+(?:that\s+)?you(?:'ve|’ve| have)?\s+(?:just |also |most recently )?(?:watched|saved|painted|played|made|named|titled|gave|won|lost)\b", re.I),
    re.compile(r"\byour\s+(?:own\s+|recent\s+|last\s+|latest\s+)?(?:" + _HER_THING + r")\b", re.I),
    re.compile(r"\b(?:named|titled|described|chosen|saved|painted|made|written|given)\s+by\s+you\b", re.I),
    re.compile(r"\b(?:subject|title|name|word)\s+you\s+(?:gave|chose|named|said)\b", re.I),
)
_GENERIC_THIRD = re.compile(r"\bthe (?:user|speaker|person (?:asking|speaking|you(?:'re|’re| are) talking to)|human)\b(?!\s+(?:sense|experience|way|world|mind|brain|body|condition|emotion|feeling))", re.I)
_NAME_VERB = r"(?:seems?|appears?|asked|asks|wants?|wanted|said|says|is|was|has|had|likes?|liked|thinks?|thought|wondered|wonders|mentioned|told|would|will|may|might|can|could|did|does|needs?|feels?|expressed|noticed|meant)"


def _clean(text):
    return _QUOTED.sub(' ', _FENCE.sub(' ', str(text or '')))


def _spans(patterns, text):
    out = []
    for p in patterns:
        out += [m.group(0) for m in p.finditer(text)]
    return out


def check(reply, speaker=None, speaker_actor='person'):
    """{'you_for_i': [...], 'name_in_third': [...], 'generic_third': [...]} (the matched words) for one reply. `speaker`: the person's name when it is known (None: the name is not read); `speaker_actor`: what kind
    of speaker it was (ownership.owner_of): a name is read only when it is 'person' (a system opportunity, a prober or an unnamed speaker is not 'the person she is answering')."""
    text = _clean(reply)
    generic = [m.group(0) for m in _GENERIC_THIRD.finditer(text)]
    named = []
    name = str(speaker or '').strip()
    if speaker_actor == 'person' and name and name not in ('unknown speaker', 'unnamed') and re.fullmatch(r"[A-Za-z][A-Za-z '\-]{0,30}", name):
        n = re.escape(name)
        named = [m.group(0) for m in re.finditer(r"\b" + n + r"(?:'s|’s)\b|\b" + n + r"\s+" + _NAME_VERB + r"\b", text)]
    return {'you_for_i': _spans(_YOU_I, text), 'name_in_third': named, 'generic_third': generic}


def flags(reply, speaker=None, speaker_actor='person'):
    return {k: bool(v) for k, v in check(reply, speaker, speaker_actor).items()}
