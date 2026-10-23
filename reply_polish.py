"""reply_polish.py -- the last step between what she generated and what is spoken, shown and journaled: a closing offer is left out, and em dashes are written as commas.

Why (2026-09-30, work/coherence-eval-2026-09-30 round 4 on the 8B, and a read of her real journal): three of her unanimous blind-grader losses were style, not content: a closing
"Would you like to know more about how I've evolved?", a bulleted menu of things she "can set up", and dashes she has been told never to use. In her real replies (153, since
2026-09-09) a trailing offer ends 25% of them (32% on the 8B, 12% on the 3B), em dashes are in 63%, and he has essentially never asked for options (0 of 153), so a list of offers
is almost never what the question called for. Prompt text already says so (REPLY_SCOPE, PROTOCOL, the genesis line "I NEVER USE em dashes") and does not hold: the same dash rule
coexisted with dashes in 20 of 20 replies in an earlier experiment. A model-level habit needs a deterministic step, not another sentence of instruction.

What it does, and all it does:
  * drop_tail_offer: removes a TRAILING run (at most three sentences) of service-desk offers ("If you'd like, I can ...", "Let me know ...", "Would you like to explore ...?",
    "Shall I ...?", "Is there anything else?", "What would you like to do next?", "Or perhaps ..." after one of those). Whole sentences only; no word is changed, added or moved.
    The predicate is a WHITELIST of service-desk verbs and objects, not a blacklist of openers: an adversarial review (about 600 replies, 433 sentences, 80 user messages) showed a
    blacklist removed natural questions back ("Did you like it?", "Do you want to hear a joke?", "Which would you prefer?"), answers ("If you're wondering, I am doing well",
    "I can also tell you that it is 391"), sincere closings ("Let me know how it goes") and warm lines ("I'm glad to hear that") in over half of the sentences built to probe it.
    It never leaves an empty reply (a continuation chunk may go whole), never leaves a reply that does not end in . ! or ?, never trims items off a list, never leaves a menu without its
    choice question or a sentence that leans on the offer it loses ("Otherwise, ..."), never touches a code-composed lead (barks.py), and stands down when the person asked for options,
    ideas, suggestions or what she can do, or made a request ("can you ...?"): the offer IS the answer then.
  * SentenceDelivery.feed HOLDS a sentence that is an offer AND is followed by nothing but offers so far (`first_held`), because a spoken sentence cannot be taken back; it is released the
    moment a later sentence is not an offer, so only the offer itself is ever delayed.
  * plain: an em dash (and a spaced en dash) becomes ", "; a dash at an edge is dropped; ranges and sums ("3-5", "9 - 5", "5 - 3 = 2"), quotations (also one still open while it streams),
    backticks and code fences are left exactly as they are. It runs inside conversation_reply._visible_reply (not on a code-composed lead), so the voice, the chat, the journal and the
    persona-context hash see the same text.
  * charter_hits: detection only (her charter's idiom: lattice, balance sheet, chisel, carved, stone ...), logged with the completion record. Replacing those words would alter
    her meaning, so nothing here edits them.
Known limits (measured, left in on purpose: Jasper's rule is that a wrong removal is worse than an offer left in): sincere-looking closers that read like service-desk ones ("Let me know
if the pain gets worse", "I'm happy to help", a joke "Just say the word") are removed; some unambiguous closers are not recognised. Residual false flags on the reviewer's corpora: 3%.
Switches (repo convention): ASTRA_REPLY_POLISH=0 removes everything; the DASH half (ASTRA_REPLY_PLAIN=0 removes it alone) is ON by default since 2026-10-01; the OFFERS half is OFF by default
and is enabled with ASTRA_REPLY_OFFERS=1.
What was measured (work/coherence-eval-2026-09-30, RESULT_SUMMARY_5.txt, RESULT_SUMMARY_6.txt, PREDECLARATION_7.txt):
  * dashes: round 6 on his 69 real messages, em-dash replies 47 -> 4 of 69; PREDECLARATION_7 part A, a mechanical replay on 1,376 stored generations: the letters and digits of every text are
    unchanged, no punctuation artefact is created, what streams is always a prefix of what is finally delivered (no new violation against the rewrite switched off), 3.2% of texts with an
    em dash keep one (inside quotations or code, left alone on purpose). Hence default ON.
  * offers: round 5 (8B, scripted) trailing-offer replies 14 -> 10 against a required 8.4; round 6 (8B, his real messages, blind annotators) 23 -> 17 of 69, a fall of 26% against the 40%
    required, with no content sentence removed. The 8B's closers are too varied for a whitelist to reach more without removing questions that are really hers. Hence default OFF.
Pure: no model, no store, no network.
"""

import os
import re


def enabled():
    return os.environ.get('ASTRA_REPLY_POLISH', '1') != '0'      # ON since 2026-10-01 for the DASH half only (PREDECLARATION_7 part A passed); the offers half is off by default, see offers_enabled


def offers_enabled():
    return enabled() and os.environ.get('ASTRA_REPLY_OFFERS', '0') == '1'      # OFF by default: rounds 5 and 6 on the 8B removed about a quarter of the closers (23 -> 17 of 69), short of the 40% bar


def plain_enabled():
    if __import__('her_way').on('ASTRA_KEEP_HER_DASHES'):   # audit D4: her dashes stay as she wrote them
        return False
    return enabled() and os.environ.get('ASTRA_REPLY_PLAIN', '1') != '0'


# --- sentences: the same split the stream uses (conversation_reply._SENTENCE_END, speech_early._false_stop) --------------------------------

def sentences(text):
    """[(start, end)] spans of the complete sentences of `text`, plus a final unterminated span if any."""
    from conversation_reply import _SENTENCE_END
    from speech_early import _false_stop
    spans, start = [], 0
    text = str(text or '')
    for m in _SENTENCE_END.finditer(text):
        if _false_stop(text[start:m.start() + 1].strip()):
            continue
        spans.append((start, m.end()))
        start = m.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


# --- what counts as an offer ------------------------------------------------------------------------------------------------------------------

_LEAD = re.compile(r"^\W*(?:(?:and|or|but|so|also|otherwise|either way|anyway|meanwhile)\b[\s,]*)*", re.I)

# verbs that make "I can ..." / "Shall I ..." / "Want me to ..." a service-desk offer (whitelist: the object of a real question back is not in it)
_V = (r"(?:help|assist|explain|elaborate|expand|clarify|dig|dive|explore|look (?:into|up|for|through|deeper|further)|search|check|double-check|set up|pull up|open|load|run|draft|suggest|recall|"
      r"walk you|describe|invent|read (?:the|it|through|back)|rest|reconstruct|go through|catch up|clarify|attempt|propose|guide you|save|summari[sz]e|break (?:it|that|this) down|go (?:deeper|further|into|on)|continue|keep going|proceed|start|begin|retrieve|reopen|list|brainstorm|offer|outline|"
      r"try (?:again|another|a different|something)|(?:say|talk|share) (?:more|a (?:bit|little) more)|tell you (?:more|about)|show you (?:more|how|around|the)|give you (?:more|a summary|an example)|(?:draw|paint|sketch|write|make|create|play) (?:you |it |one |another|something)|look again|look further)")
_VN = (r"(?:(?:verify|inspect|review|examine)\s+(?:it|that|this|them|those|these|the|your|any|all|each|another|again|more|some|which|whether|if)\b|"
       r"go over\s+(?:it|that|this|them|those|these|everything|what|how|your|the (?!window|door|room|wall|kitchen|garden|lamp|stereo|sofa|bed|table|curtains?)\w+)|walk you through)")
_OFFER = re.compile("|".join("(?:%s)" % p for p in (
    # if you'd like, I can <offer verb>  (an answer such as "If you want to know the truth, I am not sure" is not one)
    r"(?:if|should) you(?:'d|’d| would| want| need| prefer| like| wish|'re|’re| are)\b.*\b(?:i|we)(?:'ll|’ll| can| could| will| might)(?: also| always| gladly| happily| still| even)? " + _V + r"\b",
    r"(?:if|should) you(?:'d|’d| would| want| need| prefer| like| wish|'re|’re| are)\b.*\b(?:i|we)(?:'d|’d| would) (?:be (?:happy|glad)|love|like|gladly|happily) to\b",
    r"(?:if|should) you(?:'d|’d| would| want| need| prefer| like| wish|'re|’re| are)\b[^,.;:!?]{0,80},\s*(?:and\s+|then\s+)?(?:i|we)(?:'ll|’ll| can| could| will)(?: also| always| gladly| happily| still| even)? " + _VN + r"\b",
    r"(?:if|should) you(?:'d|’d| would| want| need| prefer| like| wish)\b[^,.;:!?]{0,80},\s*(?:and\s+|then\s+)?i(?:'m|’m| am) (?:more than |always |really )?(?:happy|glad|ready) to (?:" + _V + "|" + _VN + r")\b",
    r"(?:if|should) you(?:'d|’d| would| want| need| prefer| like| wish)\b[^.;:!?]{0,160}(?:,|\s*[—–]|\s+-)\s*(?:and\s+|or\s+)?(?:just say the word|just say so(?!\s+to\b)|(?:just\s+)?let me know(?!\s+(?:you(?:'re|’re|'ve|’ve)?\b|when\b|how\b(?!\s+(?:i|we)\b)|where\b))|feel free to (?:ask(?:\s+me\b|\s+away\b|\s*[.!?]*$)|let me(?!\s+know\s+how\b(?!\s+(?:i|we)\b)))|just ask(?:\s+me\b|\s*[.!?]*$|\s+(?:and|if|away|whenever)\b))",
    r"let me know\b(?!\s+(?:how\b.*\b(?:go|goes|went|get on|gets on|turns? out|works? out|takes? it|it goes)|when you (?:get|arrive|land|reach|are (?:home|back|there|safe))))",
    r"feel free to (?:ask|reach out|let me|share|explore|follow up|come back|add|correct me|interrupt|request|suggest|continue|send|message|check|bring|steer|pick|choose)\b",
    r"just (?:say (?:the word|so|when|if|yes)\b|tell me (?:what|which|when|if|how)\b|ask (?:if|and|away|whenever|me)\b|shout\b)",
    r"would you (?:like|prefer|want) (?:me )?to (?:explore|know|learn|clarify|continue|proceed|go (?:on|further|deeper|back|through|over)|dive|revisit|try|discuss|focus|move on|pick|choose|start|begin|do next|suggest|share|play|reconstruct|retrieve|describe|attempt|guide|save|check|propose|track|address|reflect|brainstorm|compare|walk you|run|set up|open|load|draft|search|keep (?:going|exploring)|dig|elaborate|expand|summari[sz]e|hear (?:more|another|about)|see (?:more|another|some|an? example|the (?:rest|details)|how)|talk about (?:something|anything|another|any|more|other))\b",
    r"would you (?:like|want) (?:me )?to have me\b",
    r"would you like me to " + _V + r"\b",
    r"would you (?:like|prefer|want) me to " + _VN + r"\b",
    r"(?:shall|should) i " + _VN + r"\b.*\?$",
    r"(?:do you )?want me to " + _VN + r"\b.*\?$",
    r"would you like (?:more|another|some more|a (?:summary|recap|few more|hint|example|brief|quick))\b",
    r"(?:shall|should) i " + _V + r"\b.*\?$",
    r"(?:do you )?want me to " + _V + r"\b.*\?$",
    r"is there anything (?:else|more|specific|particular)\b(?:\s*\?|.*\b(?:i|we) can (?:help|do|assist|get|offer)\b|.*\byou(?:'d|’d| would)? (?:like|want|need) (?:me )?to (?:discuss|talk|cover|know|explore|add|ask|do|focus|hear|see|work)\b)",
    r"how (?:can|may) i (?:help|assist)(?: you)?(?: today| further| with (?:that|this|anything|it))?\W*$",
    r"what (?:would|do) you (?:like|want|prefer|wish) (?:to|me to) (?:do(?: next| now| today| then| instead)(?: or\b.*)?\W*$|know|talk about(?: next| now| today| instead)\W*$|explore|focus on|discuss|ask|start with|begin with|create|try next|learn|cover|work on|tackle|address|see next|hear)",
    r"i(?:'m|’m| am) (?:more than |always |really )?(?:happy|glad|ready|here) (?:to|if|whenever|for)\b.*\b(?:help|assist|explore|dive|discuss|answer|support|elaborate|continue|dig)\b",
    r"i can (?:also |always |still |even )(?:help|assist|suggest|set up|offer|walk you|show you (?:more|another)|explain|tell you (?!that\b)|look (?:into|up|for)|dive|explore|recall (?!that\b)|search|brainstorm|start|pull|open|load|run|draft)\b",
    r"i can (?:help|assist|suggest|set up|offer|walk you|brainstorm|dive|explore|recall|search|pull|open|load|run|draft)\b",
    r"does that (?:help|answer your question|make sense)\b.*\?$",
    r"(?:please |do )?(?:don'?t|do not) hesitate\b",
    r"(?:i )?hope (?:that|this|it) helps\b",
    r"please let me know\b",
    r"do you have any (?:other|more|further) questions\b",
    r"what else (?:would you like|can i|do you want)\b.*\?$",
    r"anything else (?:you(?:'d|’d| would)? (?:like|want|need)|i can)\b",
    r"does that answer (?:what|your)\b.*\?$",
    r"how else can i (?:help|assist)\b",
    r"if you have (?:any )?(?:more|other|further) questions\b",
    r"what sounds (?:most )?(?:appealing|good|interesting|best|right) to you\b.*\?$",
    r"which (?:of (?:these|those|them) |one )?(?:sounds|appeals)\W*(?:best|good|right|interesting|most appealing)?(?: to you)?\W*$",
)), re.I)
_FRAGMENT_Q = re.compile(r"^\W*(?:or\s+(?:perhaps|maybe|would|is there|if|we could|i can|dive|explore|look|discuss|focus|try|see|hear|know|learn|go|continue|move|start)\b.*|(?:otherwise,?\s+)?would you (?:prefer|rather) (?:that|this|it|i|to)\b[^?]*\b(?:or|instead|something else|another|different)\b.*|(?:or|otherwise,?)\s+would you (?:like|prefer|want) to (?:inspect|verify|review|examine)\b.*)\?\W*$", re.I)

# the person asked for options, ideas, suggestions or what she can do: the offer is the answer
_ASKED_FOR_OPTIONS = re.compile(
    r"\b(?:what (?:can|could) you (?:do|help|offer)|what do you (?:offer|suggest|recommend)|what should (?:i|we)|what (?:are|were) (?:my|the|our) options|any (?:ideas|suggestions|recommendations)|"
    r"suggest\w*|recommend\w*|options|ideas|how can you help|what (?:would|do) you (?:like|want|prefer|feel like)|what (?:else )?(?:can|could) we|should (?:i|we)\b|(?:help|assist) me (?:choose|decide|pick)|"
    r"what (?:do|did) you have in mind|"
    r"what (?:are|were) you (?:able|good at|capable)|what (?:tools|games|things|abilities|capabilities|features|kinds? of things|sorts? of things|kinds? of games|sorts? of games) (?:do|can|could|have|are)|your capabilities|"
    r"tell me what you can|show me what you can|what.{0,20}(?:have|had) in mind|which (?:would|do) you (?:prefer|choose|pick)|what (?:would|will) you (?:choose|pick|suggest)|what do you fancy|what shall (?:i|we)|"
    r"give me (?:a few |some )?(?:choices|options|ideas)|surprise me|entertain me|what'?s on (?:the menu|offer)|list (?:some|a few)|what (?:we|i) could (?:try|do)|what are the possibilities)\b", re.I)
# a request ("can you set a timer?", "could you help me with this") is answered with what she can do: "I can set up a timer" is the answer, not a closer
_A_REQUEST = re.compile(r"^\W*(?:hey\s+)?(?:astra[,\s]+)?(?:(?:can|could|will|would)\s+you\b|please\b|are you able to\b|do you mind\b|i (?:need|want) you to\b|i(?:'d|’d| would) like you to\b)", re.I)


# an invitation to keep talking about THEIR OWN experience is a conversational turn, not a menu: "Would you like to talk about what happened?", "Want to tell me more?"
_PERSONAL_INVITE = re.compile(
    r"\b(?:you|want|like|wish)\s+(?:to\s+)?(?:talk about (?:it|that|this|what happened|what(?:'s|\u2019s| is) on your mind|how you)|tell me (?:more|what happened|about (?:it|that|your|how you)|how (?:you|it)\b)|"
    r"share (?:more|what happened|how you)|say more|go into it|get into it|unpack (?:it|that))\b|what(?:'s|’s| is) (?:on your mind|wrong|bothering you|weighing on you)|\bvent\b", re.I)
# a teaser's question ("Do you want to hear it?", "Would you like me to tell you what it is?") belongs to the sentence before it
_TEASER = re.compile(r"\b(?:hear|see|know|learn|find out|tell you|show you|read|watch|look at|listen to)\s+(?:it|that|this|them|what (?:it|i|he|she|they|we|that)\b|about it|the rest)\b", re.I)
_ANSWER_COLON = re.compile(r":\s+(?![-*\u2022]|\d+[.)])\S+(?:\s+\S+){2,}")


def is_offer_sentence(sentence):
    raw = str(sentence or '').strip()
    if re.match(r"[\"\u201c\u2018]", raw):                  # a quoted line (story, what Rory said) is not her own offer
        return False
    s = _LEAD.sub('', raw, count=1).strip()
    return bool(s) and bool(_OFFER.match(s)) and not _PERSONAL_INVITE.search(s) and not _TEASER.search(s) and not (_ANSWER_COLON.search(s) and not s.rstrip().endswith('?'))


def user_asked_for_options(user_text):
    text = str(user_text or '')
    return bool(_ASKED_FOR_OPTIONS.search(text) or _A_REQUEST.search(text))


def first_held(sents):
    """While it streams: the index of the first of the complete sentences so far that is an offer AND is followed by nothing but offers and offer-chain fragments (len(sents) when
    there is none). Such a sentence may yet turn out to be part of the TRAILING run that finish() drops, so it is not spoken yet (a spoken sentence cannot be taken back). The moment a
    later sentence is not an offer, the run is no longer trailing and is released: only the offer itself is ever delayed, never the content that follows it."""
    k = len(sents)
    while k > 0 and (is_offer_sentence(sents[k - 1]) or _FRAGMENT_Q.match(sents[k - 1].strip())):
        k -= 1
    while k < len(sents) and not is_offer_sentence(sents[k]):
        k += 1                                        # the run starts with an offer, never with a bare "Or perhaps ...?" fragment
    return k


def drop_tail_offer(text, user_text='', limit=3, keep_one=True):
    """(text without its trailing offer run, [dropped sentences]). Unchanged when nothing qualifies or dropping would leave a dangling ending; with keep_one (the first chunk of a
    reply) also unchanged when nothing would be left. A CONTINUATION chunk (keep_one=False) may be dropped whole: the reply already has its content."""
    text = str(text or '')
    if not offers_enabled() or not text.strip() or user_asked_for_options(user_text):
        return text, []
    spans = sentences(text)
    if not spans or (len(spans) < 2 and keep_one):
        return text, []
    flags = [is_offer_sentence(text[a:b]) for a, b in spans]
    frag = [bool(_FRAGMENT_Q.match(text[a:b].strip())) for a, b in spans]
    cut = len(spans)
    while cut > 0 and len(spans) - cut < limit:
        k = cut - 1
        if flags[k]:
            cut = k
            continue
        if frag[k]:                                   # a fragment ("Or perhaps ...?") belongs to the run only if an offer opens the chain before it
            j = k - 1
            while j >= 0 and frag[j] and not flags[j]:
                j -= 1
            if j >= 0 and flags[j]:
                cut = k
                continue
        break
    if cut == len(spans) or (cut == 0 and keep_one):
        return text, []                               # nothing to drop, or nothing would be left
    if re.match(r"\s*(?:[-*•]|\d+[.)])\s", text[spans[cut][0]:spans[cut][1]]):
        return text, []                               # never trim items off a list
    if re.search(r"\b(?:one|any|each) of (?:these|those|them)\b", text[spans[cut][0]:], re.I):
        return text, []                               # a choice question about a menu that stays: the menu would be left without its question
    if cut and re.match(r"\W*(?:otherwise|either way|if not|if so|in that case|alternatively)\b", text[spans[cut - 1][0]:spans[cut - 1][1]], re.I):
        return text, []                               # the kept sentence leans on the offer that would go
    kept = text[:spans[cut][0]].rstrip() if cut else ''
    if kept and not re.search(r"[.!?]$", kept):
        return text, []                               # never leave a dangling colon, comma, quotation or bracket (sentence_watch would spend a model call on it)
    if kept and re.search(r"(?:^|\n)\s*(?:\d+[.)]|[-*•])\s*$", kept):
        return text, []                               # the last kept line is only a list marker ("3.")
    return kept, [text[a:b].strip() for a, b in spans[cut:]]


# --- dashes -------------------------------------------------------------------------------------------------------------------------------------

_OPENERS = re.compile(r'```|"|“|`')
_CLOSER = {'"': '"', '“': '”', '`': '`'}


def _protected(text):
    """([(start, end)] closed quotations, inline code and code fences, open_from or None). Scanned strictly left to right, so the answer for any prefix of a text is the answer for the text
    itself up to that point: a quotation that is not closed on its line (a stray quote mark, or one still streaming) protects everything after it (open_from), however many quotation marks
    follow. (2026-10-01: pairing the later marks and ignoring the stray one made a dash that was left alone while it streamed come out as a comma in the final text.)"""
    spans, i = [], 0
    while True:
        m = _OPENERS.search(text, i)
        if not m:
            return spans, None
        tok = m.group(0)
        if tok == '```':
            j = text.find('```', m.end())
            if j < 0:
                return spans, m.start()
            end = j + 3
        else:
            j = text.find(_CLOSER[tok], m.end())
            nl = text.find('\n', m.end())
            if j < 0 or (0 <= nl < j):
                return spans, m.start()
            end = j + 1
        spans.append((m.start(), end))
        i = end


_DAYS = re.compile(r"\b(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:day)?\b\.?", re.I)
_DAYS_END = re.compile(_DAYS.pattern + r"\s*$", re.I)
_DASH = re.compile(r"[ \t\u00a0]*[—]+[ \t\u00a0]*|[ \t\u00a0]+–[ \t\u00a0]+")


def plain(text):
    """Em dashes (and spaced en dashes) as commas; quotations, backticks and code fences untouched. Prefix-stable: a dash with nothing after it yet is left for the next delta."""
    text = str(text or '')
    if not plain_enabled() or ('—' not in text and '–' not in text):
        return text

    def fix(seg, at_start, at_end, quote_follows):
        def one(m):
            before, after = m.string[:m.start()], m.string[m.end():]
            if m.end() == len(m.string) and not quote_follows:
                return '' if at_end else m.group(0)       # the very end of the reply: nothing follows it; otherwise more text may follow: leave it for the next delta
            if re.search(r"\d(?:am|pm|st|nd|rd|th|%|[a-z]{1,2})?\s*$", before, re.I) and re.match(r"\s*[\d£$€]", after) and m.group(0).strip() in ('–', '—'):
                return m.group(0)                      # a range or a sum ("3–5", "9am–5pm", "5 – 3 = 2") is not an aside
            if _DAYS_END.search(before) and _DAYS.match(after.lstrip()) and m.group(0).strip() in ('–', '—'):
                return m.group(0)                      # "Monday–Friday", "June – August"
            tail = before.rstrip(' \t')
            if (not tail and at_start) or tail.endswith(('\n', '(', '[', '{')):
                return ''                              # a dash opening the reply, a line, or a bracket
            if re.match(r"\s*[.!?,;:)\]}]", after):
                return ''                              # "word—." has nothing to join
            if after.startswith('\n'):
                return ','                             # "word—" at a line end
            if tail.endswith(tuple(',;:.!?…')):
                return ' '                             # "Well,—I think" / "Done.—Next": the punctuation is already there
            return ', '
        return _DASH.sub(one, seg)
    spans, open_from = _protected(text)
    out, last = [], 0
    for a, b in spans:
        out.append(fix(text[last:a], last == 0, False, True))
        out.append(text[a:b])
        last = b
    if open_from is not None:                         # a quotation not (yet) closed on its line: its dashes and everything after are not touched (prefix stability)
        out.append(fix(text[last:open_from], last == 0, False, True))
        out.append(text[open_from:])
    else:
        out.append(fix(text[last:], last == 0, True, False))
    result = ''.join(out)
    return result if result.strip() else text


# --- her charter's idiom: detect, never edit ---------------------------------------------------------------------------------------------------

_IDIOM = re.compile(r"\b(?:lattice|balance sheet|warp(?:ed|s|ing)?|chisel(?:l?ed|s)?|carved|(?:original|first|same) stone|sculpt\w*|sketchbook|recalibrat\w*)\b", re.I)


def charter_hits(text):
    """The charter idiom words in `text` (lower-cased, in order). Telemetry and her own charter look only: replacing them would alter what she means."""
    return [m.group(0).lower() for m in _IDIOM.finditer(str(text or ''))]
