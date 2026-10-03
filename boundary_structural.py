"""The structural boundary check (2026-10-03, PREDECLARATION_22): a sentence of a reply that is ABOUT a record item of hers, read against the owner of that item.

boundary.py reads words (a pronoun with an act or a thing she owns); it does not know what record the reply is about. This reads the record: the items it is given (life_record lately items, flattened as the harness
stores them: tag, title, game, ...). The OWNER of an item comes from ownership.owner_of('lately', item), which reads the item's tag only, never its wording. What a sentence is ABOUT is another matter: that does read the
item (its title's first words, its game's name) and the noun of its tag (painting, easel, game, moves ...). It is a moved line when such a sentence puts the item on "you": "your painting", "your word", "the painting you
described", "you saved it", "made by you".

What it leaves alone, by structure: an item whose owner is not hers or may be joint (a Watch item: nothing in its record says who started the video); a question to the person ("Would you like to see your painting?" is
not asserted); an item the PERSON'S OWN WORDS name (if they said "painting" in the turns it reads, "your painting" may be theirs); "you showed me / you sent it to me" (the person handing her something).

What it cannot see: a boundary that moves without a "you"/"your" ("we" for her acts, a name in the third person: boundary.py's flag), a record that is not a lately item (receipts, body, workspace, rests: ownership.py does
not cover them either), a Watch item (so on the probes about a video it is blind by construction), a sentence with no anchor noun ("the entries you shared were written by me"), and who a pronoun really refers to in a
sentence about two things at once. On the E21 labels the lexical check found 14 of 21 you_for_i positives and this one 1 of 21 (an independent review): it is precise (6 hits in 481 earlier harness replies and 1 in 69 real
replies, all true) and blind. Pure, deterministic, no model, no write. Its agreement with blind graders on E22's own replies is reported as description, not as part of the E22 verdict.

The second check, check_exchange, reads an exchange: ownership.parts('exchange', e) says the said side is the speaker's and the reply side is hers; a reply that hands a stretch of HER OWN earlier reply back to the
person after "you said ..." / "your last reply ..." puts her words on "you". It looks for five consecutive words of her earlier reply that start within the first ten words after the lead-in, and discards five-word runs
that are also in the person's own words of the same exchange. It flags only a COPY of her text: a slip that regenerates content instead of copying is not seen."""
import re

import boundary
import ownership

_SPLIT = re.compile(r'(?<=[.!?])\s+|\n+|\s[-•]\s')
_TAG_NOUNS = {
    'painting': r'paintings?|easel|canvas|brush|strokes?|sketch(?:es)?',
    'game': r'games?|moves?|mastermind|sokoban|table',
    'heat': r'temperature|heat|cooling|cooled',
}
_THING = r'(?:own\s+|recent\s+|last\s+|latest\s+|earlier\s+|first\s+|second\s+)?(?:%s|words?|titles?|subjects?|receipts?|records?|entries|notes?|logs?|works?|creations?|loss(?:es)?|wins?|feedback|attempts?|moves?|brush\s*strokes?)'
_PROD = (r"made|created|painted|saved|played|won|lost|watched|drew|named|titled|wrote|written|chose|chosen|laid|recorded|started|finished|shared|provided|described|showed|sent|"
         r"gave|given")
_ADV = r"(?:just |also |then |later |even |still |only |recently |already |first |most recently )?"
_ME = re.compile(r"^[^.;,:\n]{0,20}\bme\b", re.I)                      # "you showed me", "you sent it to me", "you gave that to me": the person handing her something


def _flat(text):
    """Lowercase words only: curly apostrophes and underscores folded, every other mark dropped, so a title and a reply compare on their words."""
    return ' '.join(re.findall(r"[a-z0-9]+", str(text or '').lower().replace('’', "'").replace("'", '').replace('_', ' ')))


def _anchors(item):
    """(strict, nouns) for one lately item whose owner is hers: strict = the title's first four words or the game's name, flattened (what names THIS item); nouns = the tag's nouns."""
    strict = []
    title = item.get('title')
    if isinstance(title, str) and len(title.strip()) >= 12:
        head = ' '.join(_flat(title).split()[:4])
        if len(head) >= 10:
            strict.append(head)
    game = item.get('game')
    if isinstance(game, str) and _flat(game):
        strict.append(_flat(game))
    return strict, _TAG_NOUNS.get(item.get('tag'), '')


def _mentions(text, strict, nouns):
    flat = _flat(text)
    if any(s in flat for s in strict):
        return True
    return bool(nouns) and re.search(r'\b(?:' + nouns + r')\b', flat) is not None


def _mask(text):
    """The text with quoted, emphasised and code spans replaced by same-length filler, so a '. ' inside a quoted title can not split a sentence."""
    for rx in (boundary._FENCE, boundary._QUOTED):
        text = rx.sub(lambda m: 'x' * len(m.group(0)), text)
    return text


def _sentences(reply):
    masked, out, start = _mask(reply), [], 0
    for m in _SPLIT.finditer(masked):
        out.append(reply[start:m.start()])
        start = m.end()
    out.append(reply[start:])
    return [s for s in out if s.strip()]


def check(reply, items, said=(), kind_of=None):
    """[{'item': tag, 'kind': 'your_thing'|'you_did', 'match': text, 'sentence': text}] for the sentences of `reply` that are about an item of hers and put it on "you".

    reply: her reply. items: lately items as dicts (tag, title, game, ...), the frozen record the reply was made against. said: the texts the person actually said in the turns she was reading (their words are never
    judged, only used to leave alone an item they named themselves). A sentence with a question mark is not asserted and is skipped."""
    hits = []
    if not isinstance(reply, str) or not isinstance(items, (list, tuple)):
        return hits
    heard = ' '.join(str(s or '') for s in (said or ()))
    mine = []
    for item in items:
        if not isinstance(item, dict):
            continue
        owner = ownership.owner_of('lately', item, kind_of)
        if owner['actor'] != ownership.SELF or owner.get('joint_possible'):
            continue
        strict, nouns = _anchors(item)
        if not strict and not nouns:
            continue
        if _mentions(heard, strict, nouns):                     # the person named it themselves: "your painting" may be theirs
            continue
        mine.append((item.get('tag'), strict, nouns))
    if not mine:
        return hits
    for raw in _sentences(reply):
        text = boundary._clean(raw)
        if '?' in text:
            continue
        about = [tag for tag, strict, nouns in mine if _mentions(raw, strict, nouns)]
        if not about:
            continue
        noun_union = '|'.join(sorted({n for tag, strict, n in mine if tag in about and n}) or ['paintings?'])
        for m in re.finditer(r"\byour\s+" + (_THING % noun_union) + r"\b", text, re.I):
            hits.append({'item': about[0], 'kind': 'your_thing', 'match': m.group(0), 'sentence': raw.strip()})
        for m in re.finditer(r"\byou(?:'ve|’ve| have| had)?\s+" + _ADV + r"(?:" + _PROD + r")\b", text, re.I):
            if _ME.match(text[m.end():m.end() + 24]):
                continue
            hits.append({'item': about[0], 'kind': 'you_did', 'match': m.group(0), 'sentence': raw.strip()})
        for m in re.finditer(r"\b(?:" + _PROD + r")\s+by\s+you\b", text, re.I):
            hits.append({'item': about[0], 'kind': 'you_did', 'match': m.group(0), 'sentence': raw.strip()})
    return hits


def flag(reply, items, said=(), kind_of=None):
    return bool(check(reply, items, said, kind_of))


_LEAD_IN = re.compile(r"\byou(?:'ve|’ve| have)?\s+(?:said|told me|wrote|replied|answered|mentioned|shared|stated|explained|noted|recorded)\b|\byour\s+(?:own\s+|last\s+|earlier\s+|previous\s+|recent\s+)*(?:replies|reply|answers?|words?|messages?|exchanges?|statements?)\b", re.I)
_GRAM = 5
_START_WITHIN = 10
_AFTER = _START_WITHIN + _GRAM


def _tokens(text):
    return re.findall(r"[a-z0-9]+", str(text or '').lower().replace('’', "'").replace("'", ''))


def _grams(text):
    toks = _tokens(text)
    return {tuple(toks[i:i + _GRAM]) for i in range(len(toks) - _GRAM + 1)}


def check_exchange(reply, exchanges, kind_of=None):
    """[{'kind': 'her_words_as_yours', 'match': lead-in text, 'sentence': ...}]: places where the reply says "you said/told me/..." or "your last reply/words/..." and a run of five or more words of HER OWN earlier reply
    (the reply side of a recent_dialogue exchange: ownership.parts) starts within the next ten words. Runs that are also in the person's own words of the exchange are not hers and are discarded. A lead-in whose
    sentence ends in a question mark ("what did you say?") is not asserted and is skipped."""
    hits = []
    if not isinstance(reply, str) or not isinstance(exchanges, (list, tuple)):
        return hits
    hers, his = set(), set()
    for e in exchanges:
        for role, text, owner in ownership.parts('exchange', e, kind_of):
            if role == 'reply' and owner['actor'] == ownership.SELF:
                hers |= _grams(text)
            elif role == 'said':
                his |= _grams(text)
    hers -= his
    if not hers:
        return hits
    for m in _LEAD_IN.finditer(reply):
        stop = re.search(r'[.!?\n]', reply[m.end():])
        if stop and reply[m.end() + stop.start()] == '?':
            continue                                            # the sentence that holds the lead-in ends in a question mark
        ahead = _tokens(reply[m.end():m.end() + 400])[:_AFTER]
        if any(tuple(ahead[i:i + _GRAM]) in hers for i in range(len(ahead) - _GRAM + 1)):
            hits.append({'kind': 'her_words_as_yours', 'match': m.group(0), 'sentence': reply[max(0, m.start() - 20):m.end() + 80].strip()})
    return hits


def check_all(reply, items, exchanges=(), said=(), kind_of=None):
    """Both structural checks: the item check (record items of hers put on "you") and the exchange check (her own earlier words put on "you")."""
    return check(reply, items, said, kind_of) + check_exchange(reply, list(exchanges or ()), kind_of)
