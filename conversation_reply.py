"""Let Astra finish a spoken reply across sentence-sized generations."""
import re
import os
import json
import time
from itertools import count
from response_timing import record
import reply_polish

PROTOCOL = ('For conversation, write the next one to three complete sentences. '
            'When your answer is complete, put DONE on a separate final line. '
            'DONE is a silent control signal. You may continue across turns of generation. '
            'If you are waiting for the user to answer a question, finish with DONE. '
            'Do not add repeated greetings, repeated offers of help, or filler to prolong a reply. '
            'Do not describe this protocol to the user.')
# DONE may follow whatever closes the sentence: a bracket, a quote or an emphasis mark ('...demand?) DONE', '...it?"* DONE'). A lookbehind must be fixed width, so one to three closers are spelled out.
# The same closers end a sentence in _SENTENCE_END below.
_CLOSERS = r'''\)\]"'\u201d\u2019*_'''
_DONE = re.compile(r'(?m)(?:^\s*|(?<=[.!?])\s+|(?<=[.!?][' + _CLOSERS + r'])\s+|(?<=[.!?][' + _CLOSERS + r']{2})\s+|(?<=[.!?][' + _CLOSERS + r']{3})\s+)DONE[.!]?(?=\s|$)')
_MORE = re.compile(r'^\s*MORE\b[:.\-\s]*')   # the model's answer to the status question: work remains (the token is upper case: "More coffee would help." is speech)
_SENTENCE_END = re.compile(r'''[.!?][''' + _CLOSERS + r''']*(?=\s|$)''')
# ASTRA_CONTINUATION_PREAMBLE_STRIP (default on): a follow-up generation sometimes opens with a
# label about itself ("Here's the completed thought:"). It is not speech. Only follow-up
# generations are checked, only at their start, and only a label that ends with a colon.
_PREAMBLE = re.compile(r"(?:(?:okay|ok|sure|alright)[,.!]?\s+)?(?:here(?:'|\u2019)s|here\s+is|this\s+is)\s+"
                       r"(?:(?:the|my)\s+)?(?:(?:completed?|full|finished|whole|continued|corrected)\s+)?"
                       r"(?:thought|sentence|reply|answer|response|continuation|rest(?:\s+of\s+(?:it|(?:the|my)\s+\w+))?)"
                       r"(?:\s+(?:in\s+full|completed|continued))?\s*:\s*", re.I)


def preamble_strip_on():
    return os.environ.get('ASTRA_CONTINUATION_PREAMBLE_STRIP', '1') != '0'


def strip_preamble(text):
    """Remove a leading self-label from a follow-up generation; a leading MORE stays."""
    text = str(text or '')
    if not preamble_strip_on():
        return text
    more = _MORE.match(text)
    head = text[:more.end()] if more else ''
    label = _PREAMBLE.match(text, len(head))
    return head + text[label.end():] if label else text


def _speech_key(sentence):
    """Compare streamed speech with the final prose after display cleanup.

    A token stream can close **bold** after a sentence boundary (for example
    ``### **1. Heading**``). The earlier spoken sentence then contains an
    unfinished marker while the final answer has had that marker removed.
    """
    return ' '.join(_visible_reply(sentence).replace('**', '').split())


def _visible_reply(text, plain_ok=True):
    """Keep answer formatting from being mistaken for internal scaffold. plain_ok=False leaves em dashes alone (a code-composed lead, barks.py, is her own composed wording)."""
    from calling import strip_scaffold, strip_calls
    def data_block(match):
        try:
            value = json.loads(match.group(1))
        except ValueError:
            return match.group(0)
        if isinstance(value, dict) and not {'fn', 'function', 'tool_calls', 'tool', 'action'} & value.keys():
            return match.group(1)
        return match.group(0)  # Tool-shaped blocks still pass through the call filter.
    text = re.sub(r'(?m)^\s*MORE\.?\s*$', '', text)
    text = re.sub(r'(?<=[.!?])[ \t]+MORE\.?\s*$', '', text)       # "... blades. MORE": the control word at the end of the text (round 6, M54), never speech
    text = re.sub(r'```(?:json)?\s*(\{.*?\})\s*```', data_block, text, flags=re.S)
    text = re.sub(r'\*\*([^*\n]+)\*\*', r'\1', text)
    # em dashes as commas (reply_polish.plain): here, so the voice, the chat, the journal and the persona-context hash all see the same text
    text = strip_scaffold(strip_calls(text), preserve_answers=True).strip()
    return reply_polish.plain(text) if plain_ok else text


class SentenceDelivery:
    """Queue complete streamed sentences once; final text remains authoritative."""
    def __init__(self, emit, cancelled=None, hold_offers=True):
        self.sink, self.cancelled = emit, cancelled
        self.hold_offers = hold_offers       # a sentence that is a service-desk offer is not spoken while it streams: finish() decides at the end (reply_polish)
        self.preamble = []
        self.final_answer_started = False
        self.reset()

    def reset(self, previous_parts=()):
        self.raw = ''
        self.streamed_count = 0
        self.awaiting_final = []
        self.previous_parts = tuple(previous_parts)
        self.round_sentences = []

    def emit(self, sentence):
        key = _speech_key(sentence)
        for index, heard in enumerate(self.awaiting_final):
            if key == _speech_key(heard):
                # Final cleanup can discard one streamed heading or scaffold.
                # Rejoin at the next matching sentence instead of letting one
                # mismatch make every later sentence play a second time.
                del self.awaiting_final[:index + 1]
                return
        if sentence and not (self.cancelled and self.cancelled()):
            self.sink(sentence)
            self.round_sentences.append(sentence)

    def commit_tool_round(self, content):
        """Keep actual prose emitted before tools, without speaking tool syntax."""
        from speech_early import _false_stop
        done = _DONE.search(content or '')
        text = _visible_reply((content or '')[:done.start()] if done else (content or ''))
        start = 0
        for end in _SENTENCE_END.finditer(text):
            if _false_stop(text[start:end.start()+1].strip()):
                continue
            self.emit(text[start:end.end()].strip())
            start = end.end()
        self.preamble.extend(self.round_sentences)
        self.round_sentences = []

    def transcript(self, final):
        parts = list(self.preamble)
        # If generation failed before finish(), preserve the sentences which
        # already reached the sink before the failure report.
        if not self.final_answer_started:
            parts.extend(self.round_sentences)
        if final:
            parts.append(final)
        return ' '.join(parts)

    def feed(self, delta):
        from speech_early import _false_stop
        self.raw += delta
        done = _DONE.search(self.raw)
        text = self.raw[:done.start()] if done else self.raw
        # Structured responses and unfinished markup wait for normal delivery.
        if text.lstrip().startswith(('{', '[', 'CALL:', '```')) or '```' in text:
            return
        # Do not speak a heading such as ``### **1.`` before its bold marker
        # closes. Cleanup would later change that already-spoken sentence.
        if text.count('**') % 2:
            return
        text = _visible_reply(text)
        if not done:
            text = re.sub(r'(?<=[.!?])\s+MORE\.?\s*(?:D(?:O(?:N(?:E)?)?)?)?$', '', text)     # a trailing MORE with the start of DONE behind it (same strip as _visible_reply)
        more = _MORE.match(text)
        if more:
            text = text[more.end():]     # the model's "MORE" answer to the status question is a control word, as in finish()
        if self.previous_parts and preamble_strip_on():
            label = _PREAMBLE.match(text)
            if label:
                text = text[label.end():]   # a follow-up's self-label is never spoken (ASTRA_CONTINUATION_PREAMBLE_STRIP)
        # A continuation can restart an entire earlier chunk. Hold its matching
        # prefix until it diverges; finish() already rejects the exact repeat.
        # Do not deduplicate sentences inside the current chunk: repetition can
        # be intentional (for example a request to say "Yes" three times).
        if self.previous_parts:
            if any(part.startswith(text) for part in self.previous_parts):
                return
            from speech_early import novel_tail
            text = novel_tail(' '.join(self.previous_parts), text)
        start = 0
        complete = []
        for end in _SENTENCE_END.finditer(text):
            if end.end() == len(text) and not done:
                continue  # one-token lookahead prevents cutting decimals/abbreviations
            bare = text[start:end.start()+1].strip()
            if _false_stop(bare):
                continue
            complete.append(text[start:end.end()].strip())
            start = end.end()
        # A spoken sentence cannot be taken back, so a service-desk offer that is followed by nothing but offers is held: finish() drops the trailing run or speaks it.
        # The moment a later sentence is not an offer the run is no longer trailing and is spoken, in order (reply_polish.first_held).
        held_from = reply_polish.first_held(complete) if self.hold_offers and reply_polish.offers_enabled() else len(complete)
        for count, sentence in enumerate(complete[:held_from]):
            if count >= self.streamed_count and not (self.cancelled and self.cancelled()):
                self.sink(sentence)
                self.round_sentences.append(sentence)
                self.awaiting_final.append(sentence)
                self.streamed_count += 1


def _complete_prose(text):
    """Separate an unspoken prose draft without rewriting structured answers."""
    from speech_early import _false_stop
    if text.lstrip().startswith(('{','[','```')) or '```' in text:
        return text, ''
    consumed=0
    for end in _SENTENCE_END.finditer(text):
        if not _false_stop(text[consumed:end.start()+1].strip()):
            consumed=end.end()
    return text[:consumed].strip(), text[consumed:].strip()


def continuation_budget():
    """Continuation generations allowed after the first content of a turn (whole-turn, all helpers)."""
    import os
    try:
        return max(0, int(os.environ.get('ASTRA_CONTINUATION_ROUNDS', '3')))
    except ValueError:
        return 3


def finish(llm, user_text, system, first, emit=None, cancelled=None, max_rounds=None, on_status=None, composed_first=False, polish=True, complete_first=False):
    """Return all spoken text and an explicit completion status.

    complete_first delivers a caller-validated, bounded answer as data. It
    ends with complete_answer, without interpreting data as MORE/DONE or
    producing another model completion.

    A guard stop, empty generation or failure never counts as model completion.
    Continuations have no tools: they cannot silently repeat an external action.

    2026-09-16 (ordinary-use diagnostic): a greeting ran five continuation
    rounds because every round asked for "your next sentences or DONE" with no
    bound, and the model rarely volunteers DONE. Now a continuation needs a
    reason and a budget:
      - DONE ends the turn at once (status 'done': native completion);
      - output cut mid-sentence (a held draft) may continue: reason 'cut_off';
      - complete sentences with no DONE leave the completion status missing:
        a sentence boundary does not certify completion. By default the controller stops
        with complete_without_done; ASTRA_REPLY_STATUS_REPAIR=1 enables the legacy repair. The status repair
        asks whether work remains: DONE ends; MORE plus the next sentences
        continues (reason 'more_remains', inside the same budget, never a
        reset); an answer with neither, after the repair, ends the turn with
        status 'complete_without_done' (controller-ended; the answer's
        completeness is not certified either way);
      - a fragment is only a POSSIBLE cut-off (the client returns text alone,
        so the stop cause is not known): reason 'possible_cut_off';
      - the whole-turn budget (max_rounds, default continuation_budget()) ends
        the turn with status 'limit' (controller-ended, the text stands).
    Nothing already emitted is rewritten; an unfinished draft stays apart.

    reply_polish (2026-09-30): the FINAL chunk of a reply loses a trailing run of service-desk offers ("If you'd like, I can ...", "Would you like to explore ...?") before it is
    spoken; a code-composed first chunk (composed_first: barks.py) is never touched, and nothing is dropped when the person asked for options. polish=False returns the form from
    before reply_polish (em dashes and trailing offers kept): only for the tools that re-derive rows journaled before 2026-09-30.
    """
    from speech_early import novel_tail, _false_stop
    from llm import is_stand_in
    delivery = None
    if emit:
        owner = getattr(emit, '__self__', None)
        delivery = owner if isinstance(owner, SentenceDelivery) else SentenceDelivery(emit, cancelled)
        delivery.final_answer_started = True
        emit = delivery.emit
    parts = []
    raw = str(first or '')
    status = 'guard_limit'
    started = time.perf_counter()
    pending_voice = ''
    draft = ''
    budget = continuation_budget() if max_rounds is None else max(0, int(max_rounds))
    reasons = []          # why each continuation generation started
    rounds_used = 0       # continuation generations made (the first content is not one)
    repair_used = False
    more_remains = False  # the model answered the status question with MORE this round
    offers_dropped = 0    # trailing offer sentences left out (reply_polish)
    for index in count():
        if cancelled and cancelled():
            if delivery and delivery.round_sentences:
                parts.append(' '.join(delivery.round_sentences))
            status = 'interrupted'
            break
        if raw and is_stand_in(raw):
            status = 'generation_failed'
            break
        complete_answer = index == 0 and complete_first
        complete_emissions_from = len(delivery.round_sentences) if delivery else 0
        more = None if complete_answer else _MORE.match(raw or '')
        more_remains = bool(more)
        if more:
            raw = raw[more.end():]
        done = None if complete_answer else _DONE.search(raw)
        visible = raw[:done.start()] if done else raw
        composed = complete_answer or (index == 0 and composed_first) or not polish
        if not complete_answer:
            visible = _visible_reply(visible, plain_ok=not composed)
        previous_draft = draft
        if done and not visible and draft:
            visible = draft  # DONE can finalize a short answer without punctuation.
        draft = ''
        if not done and not complete_answer:
            visible, draft = _complete_prose(visible)
            if draft and re.fullmatch(r'[\W_]*DONE[\W_]*', draft):     # whatever shape hid the control word from _DONE, a remainder that is only DONE is the model finishing, not a draft to rewrite
                draft, done = '', True
        if draft and draft == previous_draft and not visible:
            status = 'repeated_output'
            break
        if visible and visible in parts:
            status = 'repeated_output'
            break
        visible = novel_tail(' '.join(parts), visible)
        # the FINAL chunk of the reply loses a trailing run of service-desk offers (reply_polish); a chunk that is not final (a cut-off draft, a status repair still to come) does not
        final_chunk = complete_answer or done or (not draft and not more_remains and os.environ.get('ASTRA_REPLY_STATUS_REPAIR', '0') != '1')
        offer_only_tail = False
        if visible and final_chunk and not composed:
            visible, dropped = reply_polish.drop_tail_offer(visible, user_text, keep_one=not parts)
            offers_dropped += len(dropped)
            offer_only_tail = bool(dropped) and not visible     # a continuation that was only an offer: the reply already had its content
        if visible:
            if visible in parts:
                status = 'repeated_output'
                break
            parts.append(visible)
            if emit:
                pending_voice = (pending_voice + ' ' + visible).strip()
                consumed = 0
                for end in _SENTENCE_END.finditer(pending_voice):
                    sentence = pending_voice[consumed:end.end()].strip()
                    if _false_stop(pending_voice[consumed:end.start()+1].strip()):
                        continue
                    if cancelled and cancelled():
                        break
                    emit(sentence)
                    consumed = end.end()
                pending_voice = pending_voice[consumed:].strip()
        if done or complete_answer:
            if complete_answer and cancelled and cancelled():
                if parts:
                    parts[-1] = ' '.join(delivery.round_sentences[complete_emissions_from:]) if delivery else ''
                status = 'interrupted'
                break
            if emit and pending_voice and not (cancelled and cancelled()):
                emit(pending_voice)
            status = ('interrupted' if cancelled and cancelled() else 'complete_answer') if complete_answer else 'done'
            if complete_answer and status == 'interrupted':
                if parts:
                    parts[-1] = ' '.join(delivery.round_sentences[complete_emissions_from:]) if delivery else ''
            break
        if not visible and not draft and not offer_only_tail:
            status = 'empty_output'
            break
        # Why would another generation be needed? A fragment may be a cut-off
        # (possible, not established); complete sentences without DONE have no
        # completion status: the repair asks, once; MORE says work remains.
        if draft:
            reason = 'possible_cut_off'
        elif more_remains:
            reason = 'more_remains'
        elif not repair_used and os.environ.get('ASTRA_REPLY_STATUS_REPAIR', '0') == '1':
            reason = 'status_repair'
            repair_used = True
        else:
            status = 'complete_without_done'
            break
        if rounds_used >= budget:
            status = 'limit'
            break
        reasons.append(reason)
        rounds_used += 1
        try:
            if delivery:
                delivery.reset(parts)
            no_label = preamble_strip_on()
            raw = llm.query(
                'Your reply so far is in the assistant message. Is it finished? '
                'If it is finished, return exactly DONE and nothing else; finishing with nothing more to add is allowed. '
                + ('If more remains, return MORE and then only your next sentences, with no label or introduction. '
                   if no_label else 'If more remains, return MORE and then only your next sentences. ')
                + 'Do not restart or repeat your answer.'
                + ('\nUnfinished draft (not spoken): '+json.dumps(draft)
                   + ('\nWrite this sentence in full, from its beginning, with no label or introduction. '
                      'Do not return only its ending. Then continue or finish with DONE.'
                      if no_label else
                      '\nWrite this sentence in full, from its beginning. Do not return only its ending. Then continue or finish with DONE.')
                   if draft else ''),
                system=system + '\n' + PROTOCOL,
                history=[{'role': 'user', 'content': user_text},
                         {'role': 'assistant', 'content': ' '.join(parts)}],
                temp=0, max_tokens=(int(os.environ['ASTRA_CONTINUATION_TOKENS']) if os.environ.get('ASTRA_CONTINUATION_TOKENS', '').strip().isdigit() else 192), allow_type_fallback=False,
                **({'on_delta':delivery.feed} if delivery else {}),
                **({'cancelled': cancelled} if cancelled else {})) or ''
            raw = strip_preamble(raw)   # follow-up generations only (ASTRA_CONTINUATION_PREAMBLE_STRIP)
        except Exception:
            if delivery and delivery.round_sentences:
                # A failed generation can already have sent complete sentences.
                # Keep that speech in the transcript, without its unfinished draft.
                parts.append(' '.join(delivery.round_sentences))
            status = 'generation_failed'
            break
    record('conversation.completion', time.perf_counter() - started,
           completion=status, chunks=len(parts), rounds=rounds_used, budget=budget,
           reasons=','.join(reasons) or 'none', native_completion=(status == 'done'),
           offers_dropped=offers_dropped, charter_hits=len(reply_polish.charter_hits(' '.join(parts))))
    if on_status:
        on_status(status)
    return ' '.join(parts), status
