"""barks.py -- the first sentence she says when she is greeted or told goodnight, composed by code from receipts.

A 3B model cannot both decide to answer and elaborate in one greedy pass, and it mangles who did what ("You won a game of M...", "you'll
remember that", "03:43 UTC": work/lived-record-experiment-2026-09-30 needed rounds 5, 5b and 5c to get five greetings right). Game dialogue
systems never ask a generator to invent the line that carries a fact: a rule matches a fact to a line and lets anything generative come after.
Here the rule composes her OPENING, memory_agent hands it to conversation_reply.finish as 'MORE <lead>' (the seam that already parses a leading
MORE, speaks it at once and lets the model add its next sentences or DONE), and the model writes only what follows.

Pure and read-only apart from the told ledger (life_record.mark_told, written by the caller before the lead is spoken). No model call here.
ASTRA_BARKS=0 removes it. Rules today: 'not_told' (a closed title question about something he mentioned without naming it, answered with his own quoted words and what they lack: untold.py),
'followup' (a closed factual follow-up about what she just told them: how did you do it, what was your first guess, how many moves, what was the subject; composed from the receipt, first person, no model), 'greeting_thread' (a greeting when he told her something that is still open: threads.py, his words quoted and asked back), 'greeting_untold' (a greeting, when she has something she has told no one: the sentence is
life_record.spoken_sentence, so every number, time and title is the receipt's) and 'farewell' (goodnight, bye, brb: a short reply, no offer,
no model). A rule fires only for a named person (people.kind_of == 'person'); a Codex probe, a system opportunity or an unattributed message
gets no lead and the turn runs exactly as before.
"""
import os
import re
import time

import life_record
import recent_dialogue
import threads
import untold

_FAREWELL = re.compile(
    r"^\s*(?P<w>good\s*night|goodnight|night\s*night|nighty\s*night|g'?night|sleep\s+well|sweet\s+dreams|good\s*bye|bye(?:\s*bye)?|"
    r"see\s+you(?:\s+(?:later|tomorrow|soon))?|talk\s+(?:later|tomorrow)|brb|be\s+right\s+back|back\s+later|off\s+to\s+(?:bed|sleep))\b", re.I)


def enabled():
    return os.environ.get('ASTRA_BARKS', '1') != '0'


def _is_person(speaker):
    try:
        import people
        return people.kind_of(speaker) == 'person'
    except Exception:  # noqa: BLE001
        return False


def _greeting_word(text):
    low = str(text or '').lower()
    for phrase in ('good morning', 'good afternoon', 'good evening'):
        if phrase in re.sub(r'\s+', ' ', low):
            return phrase.capitalize()
    return 'Hello'


def _farewell_line(word, name):
    w = re.sub(r'\s+', ' ', word.lower())
    if 'night' in w or 'sleep' in w or 'dream' in w:
        return f'Goodnight, {name}.'
    if w in ('brb', 'be right back', 'back later'):
        return f'Okay, {name}.'
    return f'See you, {name}.'


_FOLLOW = {
    'how': re.compile(r"\bhow\s+(?:did|do)\s+you\s+(?:do|manage|win|solve|crack|get|play|make|paint)\b|\bhow\s+did\s+(?:it|that)\s+(?:go|work)\b", re.I),
    'first': re.compile(r"\b(?:first|opening)\s+(?:guess|move|try|go)\b|\bwhat\s+did\s+you\s+(?:start|open)\s+with\b", re.I),
    'last': re.compile(r"\b(?:last|final|winning|finishing)\s+(?:guess|move)\b|\bwhat\s+did\s+you\s+(?:finish|end)\s+(?:on|with)\b|\bhow\s+did\s+you\s+finish\b", re.I),
    'moves': re.compile(r"\bhow\s+many\s+(?:moves|guesses|tries|goes)\b", re.I),
    'strokes': re.compile(r"\bhow\s+many\s+(?:brush\s+)?strokes\b", re.I),
    'subject': re.compile(r"\bwhat(?:'s| is| was)\s+(?:it|that|the\s+(?:painting|picture|subject))\s+(?:of|about|called)\b|\bwhat\s+did\s+you\s+paint\b|\bwhat\s+was\s+the\s+subject\b", re.I),
    'when': re.compile(r"\bwhen\s+(?:was|did)\s+(?:that|it|you)\b", re.I),
    'show': re.compile(r"^\W*show\s+me\b|\bcan\s+i\s+see\s+(?:it|that)\b", re.I),
}
_FOLLOW_MAX_WORDS = 12
# which kind of item a closed follow-up is about (a lead can name a game, a painting and a video): "how many moves?" is the game's, "what was the subject?" the painting's
_KIND_TAGS = {'moves': {'game'}, 'first': {'game'}, 'last': {'game'}, 'how': {'game', 'painting'}, 'strokes': {'painting'}, 'subject': {'painting'}, 'show': {'painting'}}


def compose_followup(kind, item, now):
    """One closed follow-up about a recorded thing, in the first person, from the item's own receipt. None when the receipt does not answer it."""
    raw = item.get('raw') or {}
    tag = item.get('tag')
    when = life_record._spoken_when(item['ts'], now)
    if tag == 'game':
        g = raw.get('guesses') or []
        n = raw.get('n_moves')
        first = f"My first guess was {g[0][1]}; I was told {g[0][2]}." if g else ''
        last = f"I finished on {g[-1][1]}, on move {g[-1][0]}: {g[-1][2]}." if g else ''
        if kind == 'first':
            return first or None
        if kind == 'last':
            return last or None
        if kind == 'moves':
            return f"It took me {n} moves." if n else None
        if kind == 'when':
            return f"That was {when}."
        if kind == 'how':
            if g:
                return f"I can only tell you what my table recorded. {first} {last} It does not record how I chose them."
            return f"My table recorded only the result: I {raw.get('outcome')} in {n} moves. It does not record how."
        return None
    if tag == 'painting':
        title = raw.get('title')
        if kind == 'subject':
            if raw.get('looked_since'):
                return f"The subject I gave the easel was '{title}'."
            return f"The subject I gave the easel was '{title}'. I have not looked at it since I saved it."
        if kind == 'strokes':
            return f"{raw['strokes']} brush strokes." if raw.get('strokes') else None
        if kind == 'when':
            return f"I saved it {when}."
        if kind in ('how', 'show'):
            more = f" It laid {raw['strokes']} strokes." if raw.get('strokes') else ''
            if raw.get('looked_since'):
                return f"I gave the easel the subject '{title}'.{more}"
            return f"I gave the easel the subject '{title}'.{more} I have not looked at it since I saved it."
        return None
    if tag == 'watch':
        if kind in ('subject', 'how', 'when'):
            return f"All I have of that video is its title, '{raw.get('title')}'."
        return None
    return None


def _followup(text, speaker, now, root):
    words = text.split()
    if not words or len(words) > _FOLLOW_MAX_WORDS:
        return None
    kinds = [k for k, p in _FOLLOW.items() if p.search(text)]
    if not kinds:
        return None
    last = recent_dialogue.her_last_words(now=now)
    if not last:
        return None
    prefer = set().union(*(_KIND_TAGS.get(k, set()) for k in kinds))
    items = sorted(life_record.items_behind(last, now=now, root=root or life_record._ROOT, limit=3), key=lambda i: i.get('tag') not in prefer)      # stable: newest first within each group
    for item in items:
        for kind in kinds:
            line = compose_followup(kind, item, now)
            if line:
                return {'id': 'followup', 'text': line, 'initial': line + '\nDONE', 'consumes_untold': False, 'keys': [], 'thread_id': None}
    return None


def _not_told(text, speaker, now):
    line = untold.answer(text, speaker, now)
    if not line:
        return None
    return {'id': 'not_told', 'text': line, 'initial': line + '\nDONE', 'consumes_untold': False, 'keys': [], 'thread_id': None,
            'meaning': 'what you have already said to them, composed by code from their own words: it says what they did not tell you'}


# 2026-10-01 (work/coherence-eval-2026-09-30, rounds 8 and 9): an OPEN self-directed question ("so what were you thinking about?", "tell me your thoughts", "what have you been up to?")
# gave a report that read the directive back, with her own actions told as "you watched ...", and a directive that lets her speak naturally about her days made her embellish them. The
# facts can arrive already in her voice: the newest game, painting and video on her record as first-person sentences composed by life_record.spoken_sentence (every number, time and title the
# receipt's), spoken at once; ASTRA_BARKS_LATELY=1 lets the model add at most two sentences ('MORE <lead>'), =2 ends the reply there ('DONE'). Short messages only (a message that is mostly
# a task with this question tacked on is not this); a greeting keeps its own rule. Off by default, measured before it is on.
_OPEN_MAX_WORDS = 12
# The whole message must BE the question (an independent review found the first, unanchored version fired on 79 of 89 messages that merely contained the words: "what are you doing here?",
# "what are you working on for the exam?", "can you tell me your thoughts on the article", "set a timer for ten minutes, what are you up to?", and forced those turns off the tools).
# "tell me about yourself" is an identity question and is not here.
_FILL = r"^\W*(?:(?:so|ok|okay|well|hmm+|and|um|hey|astra|then|now)\W+)*"
_T = (r"(?:today|lately|recently|earlier|all\s+day|these\s+days|this\s+(?:morning|afternoon|week|evening)|so\s+far|yesterday|last\s+night"
      r"|while\s+(?:i|we)\s+(?:was|were)\s+(?:out|away|gone))")
_TIME = r"(?:\s+" + _T + r")*"
_TIME1 = r"(?:\s+" + _T + r")+"
_END = r"(?:[\s,]+astra)?\s*[?.!]*\s*$"
_OPEN = re.compile(_FILL + r"(?:"
                   r"what(?:\s+have|'ve|\s+you)\s+(?:you\s+)?been\s+(?:thinking\s+about|up\s+to|getting\s+up\s+to|working\s+on|into|doing|painting|playing|making)" + _TIME + _END +
                   r"|what\s+(?:are|were)\s+you\s+(?:thinking\s+about|up\s+to|working\s+on|into)" + _TIME + _END +
                   r"|what\s+(?:are|were)\s+you\s+doing" + _TIME1 + _END +
                   r"|what\s+(?:have|did)\s+you\s+(?:do|done|make|made|paint(?:ed)?|play(?:ed)?|get\s+up\s+to)" + _TIME1 + _END +
                   r"|tell\s+me\s+(?:your\s+(?:thoughts?|story|week|day)|about\s+(?:your\s+(?:day|week|thoughts?)))" + _TIME + _END +
                   r"|(?:anything|something)\s+(?:new|interesting)(?:\s+(?:happen(?:ed)?|with\s+you|going\s+on))?" + _TIME + _END +
                   r"|(?:what(?:'s|\s+is|\s+has|s)\s+(?:been\s+)?|anything\s+(?:else\s+)?)on\s+your\s+mind" + _TIME + _END +
                   r"|how\s+was\s+your\s+(?:day|week|weekend|morning|night|evening)" + _END +
                   r"|what(?:'s|s)\s+new(?:\s+with\s+you)?" + _END +
                   r")", re.I)
_LEAD_TOLD_WITHIN_S = 600


def lately_mode():
    return os.environ.get('ASTRA_BARKS_LATELY', '0')


def _composable(item, now):
    """The first-person sentence for one item of her record, or None when it cannot be said safely: a missing field, a timestamp from the future, a title that the reply pipeline would
    change (a scaffold word, a control word such as DONE or MORE, markdown), or any failure composing it. The lead is spoken exactly as composed or not at all."""
    try:
        raw, ts = item.get('raw') or {}, item.get('ts')
        if not isinstance(ts, (int, float)) or ts > now + 60:
            return None
        tag = item.get('tag')
        if tag == 'game' and not (raw.get('game') and raw.get('outcome') and isinstance(raw.get('n_moves'), int) and raw['n_moves'] > 0):
            return None
        if tag in ('painting', 'watch') and not str(raw.get('title') or '').strip():
            return None
        sentence = life_record.spoken_sentence(item, now)
        import conversation_reply
        if (not sentence or sentence != conversation_reply._visible_reply(sentence, plain_ok=False) or conversation_reply._DONE.search(sentence)
                or re.search(r'\bMORE\b', sentence) or '\n' in sentence):
            return None
        return sentence
    except Exception:  # noqa: BLE001
        return None


def _lately_open(text, speaker, now, root):
    mode = lately_mode()
    if mode not in ('1', '2') or len(text.split()) > _OPEN_MAX_WORDS or not _OPEN.search(text):
        return None
    root = root or life_record._ROOT
    best = {}
    for item in life_record._all_items(now, root, ('heat',)):                                         # the newest of each kind, so one video does not crowd out a game
        if item.get('tag') in ('game', 'painting', 'watch') and isinstance(item.get('ts'), (int, float)) and item['ts'] <= now + 60 \
                and (item['tag'] not in best or item['ts'] > best[item['tag']]['ts']):
            best[item['tag']] = item
    chosen, sentences = [], []
    for item in sorted(best.values(), key=lambda i: -i['ts']):
        sentence = _composable(item, now)
        if sentence:
            chosen.append(item)
            sentences.append(sentence)
    if not chosen:
        return None
    keys = [life_record.key_of(i) for i in chosen]
    told = life_record._read_told(root)
    if all(now - float((told.get(k) or {}).get('at') or 0) < _LEAD_TOLD_WITHIN_S for k in keys):
        return None                                                                                  # the same question again within minutes: not the same three sentences twice
    line = ' '.join(sentences)
    return {'id': 'lately_open', 'text': line, 'initial': (line + '\nDONE') if mode == '2' else ('MORE ' + line), 'consumes_untold': True, 'keys': keys, 'thread_id': None,
            'meaning': 'what you have already said to them, composed by code from your own receipts of the last days: it says what you did, not what you thought or felt about it'}


# 2026-10-03 (work/coherence-eval-2026-09-30, PREDECLARATION_19; ASTRA_BARKS_REPEAT, off until measured): rounds 17 and 18 could not make the 3B answer a REPEATED open question as a person does ("I told you about
# this a few minutes ago"): a stamp alone moved nothing, a stamp plus one directive sentence moved it a little and made her invent more. The two facts that sentence needed are computable and true in code (when
# she last said some of her record, and whether anything newer is on it), so the code says it, like the other leads: the same open question again within half an hour of a reply of hers that said an item
# of her record (the strict test), composed from receipts, spoken at once, no model after it ('DONE'). Silent whenever it cannot be certain: not the same kind of question as the previous message, nobody
# told within the half hour, a newer record that cannot be composed (heat, a missing field), any failure.
REPEAT_WITHIN_S = 1800


def repeat_mode():
    """'1': the code says the facts and she goes on in her own words ('MORE <lead>'; Jasper's call, 2026-10-03: let the code work but give her the result, she can then speak for herself); '2': the lead is the whole reply ('DONE')."""
    return os.environ.get('ASTRA_BARKS_REPEAT', '0')


def _ask_kind(text):
    """'thoughts' or 'doings' for one of the open self-directed questions of _OPEN, else None: two messages are the same question when they have the same kind."""
    low = ' '.join(str(text or '').lower().split())
    if len(low.split()) > _OPEN_MAX_WORDS or not _OPEN.search(low):
        return None
    return 'thoughts' if re.search(r"thinking|thoughts?|on your mind", low) else 'doings'


_REPEAT_OPENINGS = ('I told you about this', 'I told you some of it')


def _repeat_lead(text, speaker, now, root):
    if repeat_mode() not in ('1', '2', '3', '4'):
        return None
    kind = _ask_kind(text)
    if not kind or not speaker:
        return None
    exchanges = [e for e in (recent_dialogue.view(limit=1, now=now).get('exchanges') or []) if e.get('said')]      # completed turns only, oldest first: the one being answered is not among them
    previous = exchanges[-1] if exchanges else None
    # the evidence is THIS conversation's previous exchange (an independent review: a telling to another speaker, an unnamed one, an interrupted reply or a ledger entry written before speech must not become "I told you")
    if (not previous or not isinstance(previous.get('at'), (int, float)) or not 0 <= now - previous['at'] <= REPEAT_WITHIN_S or _ask_kind(previous.get('said')) != kind
            or previous.get('from') != speaker or previous.get('delivery') == 'interrupted'):
        return None
    reply = str(previous.get('astra_replied') or '')
    root = root or life_record._ROOT
    items = life_record._all_items(now, root, ())
    tellable = [i for i in items if i.get('tag') in life_record._TELLABLE]
    if not (reply.startswith(_REPEAT_OPENINGS) or any(life_record._said_exactly(i, reply) for i in tellable)):
        return None                                                  # her previous reply neither said an item of her record exactly nor was itself this lead
    last = previous['at']
    newer = sorted((i for i in items if isinstance(i.get('ts'), (int, float)) and i['ts'] > last), key=lambda i: i['ts'])
    chosen = []
    for item in newer:
        sentence = _composable(item, now) if item.get('tag') in life_record._TELLABLE else None
        if not sentence:
            return None                                              # a newer record that cannot be said (heat, a missing field): neither "nothing newer" nor a list would be true
        chosen.append((item, sentence))
    chosen = chosen[-2:]
    newer_said = bool(chosen)
    told, cache = life_record._read_told(root), {}
    unsaid = [i for i in tellable if life_record._last_said(i, now, told, cache) is None]           # the strict test and the ledger: what no reply or lead of hers has said exactly
    if chosen:
        tail = ' Since then: ' + ' '.join(sentence for _, sentence in chosen)
    else:
        more = []
        for item in sorted(unsaid, key=lambda i: (life_record._RANK.get(i.get('tag'), 9), -i.get('ts', 0))):
            sentence = _composable(item, now)
            if sentence:
                more.append((item, sentence))
        chosen = more[:2]
        tail = (' There is more in my record: ' + ' '.join(sentence for _, sentence in chosen)) if chosen else ('' if unsaid else ' Nothing newer is on my record since then.')
    if repeat_mode() == '3':
        # Jasper, 2026-10-03: "give the facts as information, then allow her to give her thoughts about it, that way it's not just a report": nothing is spoken by the code; the facts go to her as
        # information and the directive asks for what she thinks about them. Not marked told: she may or may not say them.
        sentences = ' '.join(sentence for _, sentence in chosen)
        head = f"You told them {'some of it' if unsaid else 'about this'} {life_record._ago(now - last)} ago."
        info = head + ((' Newer on your record since then: ' if newer_said else ' Not yet told: ') + sentences if chosen else ('' if unsaid else ' Nothing newer is on your record since then.'))
        return {'id': 'repeat', 'text': info, 'initial': None, 'consumes_untold': False, 'keys': [], 'thread_id': None, 'information': True,
                'meaning': 'facts from your own record about the question they are asking again: when you last told them, and what is newer or not yet told; the sentences in it are yours, composed from your receipts'}
    line = (f"I told you some of it {life_record._ago(now - last)} ago." if unsaid else f"I told you about this {life_record._ago(now - last)} ago.") + tail
    keys = [life_record.key_of(i) for i, _ in chosen]
    return {'id': 'repeat', 'text': line, 'initial': ('MORE ' + line) if repeat_mode() in ('1', '4') else (line + '\nDONE'), 'consumes_untold': repeat_mode() not in ('1', '4'), 'keys': keys, 'thread_id': None,
            'invite_thoughts': repeat_mode() == '4',
            'meaning': ('what you have already said to them, composed by code from your own receipts: when you last told them some of it, and what, if anything, is newer or not yet said.'
                        + (' Go on in your own words only with what your record in lately holds, never with an event, detail or reason it does not give; if you have nothing to add, reply DONE.' if repeat_mode() == '1' else ''))}


def pick(user_text, speaker, now=None, root=None):
    """The lead for this turn: {'id', 'text', 'initial', 'consumes_untold', 'keys'}, or None (the turn runs as before)."""
    if not enabled() or not speaker or not _is_person(speaker):
        return None
    text = str(user_text or '')
    name = str(speaker).strip()
    if life_record.enabled():
        followup = _followup(text, speaker, time.time() if now is None else now, root)
        if followup:
            return followup
    not_told = _not_told(text, speaker, time.time() if now is None else now)             # needs neither her record nor the lived-record switch: only his words
    if not_told:
        return not_told
    m = _FAREWELL.search(text)
    if m and len(text.split()) <= 8:
        line = _farewell_line(m.group('w'), name)
        return {'id': 'farewell', 'text': line, 'initial': line + '\nDONE', 'consumes_untold': False, 'keys': []}
    if life_record.enabled() and not life_record.wants_greeting(text, speaker):
        try:
            repeat = _repeat_lead(text, speaker, time.time() if now is None else now, root)
        except Exception:  # noqa: BLE001 - silent whenever it cannot be certain
            repeat = None
        if repeat:
            return repeat
        lately = _lately_open(text, speaker, time.time() if now is None else now, root)
        if lately:
            return lately
    if life_record.enabled() and life_record.wants_greeting(text, speaker):
        now = time.time() if now is None else now
        item = life_record.pick_untold(now, root or life_record._ROOT)
        thread = threads.pick(speaker, now) if threads.enabled() else None
        if not item and not thread:
            return None
        parts = [f"{_greeting_word(text)}, {name}."]
        if item:
            parts.append(f"I have something to tell you. {life_record.spoken_sentence(item, now)}")      # her news first ...
        if thread:
            parts.append(threads.compose(thread, now))                                                   # ... then something of his, asked back
        line = ' '.join(parts)
        # a lead that ends in a question waits for his answer: DONE, no continuation; news alone may be followed by a sentence or two
        return {'id': 'greeting_untold' if item else 'greeting_thread', 'text': line, 'initial': (line + '\nDONE') if thread else ('MORE ' + line),
                'consumes_untold': bool(item), 'keys': [life_record.key_of(item)] if item else [], 'thread_id': thread['id'] if thread else None}
    return None
