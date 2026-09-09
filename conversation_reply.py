"""Let Astra finish a spoken reply across sentence-sized generations."""
import re
import json
import time
from response_timing import record

PROTOCOL = ('For conversation, write the next one to three complete sentences. '
            'When your answer is complete, put DONE on a separate final line. '
            'DONE is a silent control signal. You may continue across turns of generation. '
            'If you are waiting for the user to answer a question, finish with DONE. '
            'Do not add repeated greetings, repeated offers of help, or filler to prolong a reply. '
            'Do not describe this protocol to the user.')
_DONE = re.compile(r'(?m)(?:^\s*|(?<=[.!?])\s+)DONE[.!]?(?=\s|$)')
_SENTENCE_END = re.compile(r'''[.!?]["'\u201d\u2019\)\]]*(?=\s|$)''')


def _visible_reply(text):
    """Keep answer formatting from being mistaken for internal scaffold."""
    from calling import strip_scaffold, strip_calls
    def data_block(match):
        try:
            value = json.loads(match.group(1))
        except ValueError:
            return match.group(0)
        if isinstance(value, dict) and not {'fn', 'function', 'tool_calls', 'tool', 'action'} & value.keys():
            return match.group(1)
        return match.group(0)  # Tool-shaped blocks still pass through the call filter.
    text = re.sub(r'```(?:json)?\s*(\{.*?\})\s*```', data_block, text, flags=re.S)
    text = re.sub(r'\*\*([^*\n]+)\*\*', r'\1', text)
    return strip_scaffold(strip_calls(text), preserve_answers=True).strip()


class SentenceDelivery:
    """Queue complete streamed sentences once; final text remains authoritative."""
    def __init__(self, emit, cancelled=None):
        self.sink, self.cancelled = emit, cancelled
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
        if self.awaiting_final and sentence == self.awaiting_final[0]:
            self.awaiting_final.pop(0)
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
        text = _visible_reply(text)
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
        count = 0
        for end in _SENTENCE_END.finditer(text):
            if end.end() == len(text) and not done:
                continue  # one-token lookahead prevents cutting decimals/abbreviations
            bare = text[start:end.start()+1].strip()
            if _false_stop(bare):
                continue
            sentence = text[start:end.end()].strip()
            if count >= self.streamed_count and not (self.cancelled and self.cancelled()):
                self.sink(sentence)
                self.round_sentences.append(sentence)
                self.awaiting_final.append(sentence)
                self.streamed_count += 1
            count += 1
            start = end.end()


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


def finish(llm, user_text, system, first, emit=None, cancelled=None, max_rounds=12, on_status=None):
    """Return all spoken text and an explicit completion status.

    A guard stop, empty generation or failure never counts as model completion.
    Continuations have no tools: they cannot silently repeat an external action.
    """
    from speech_early import novel_tail, _false_stop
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
    for index in range(max_rounds):
        if cancelled and cancelled():
            if delivery and delivery.round_sentences:
                parts.append(' '.join(delivery.round_sentences))
            status = 'interrupted'
            break
        done = _DONE.search(raw)
        visible = raw[:done.start()] if done else raw
        visible = _visible_reply(visible)
        previous_draft = draft
        if done and not visible and draft:
            visible = draft  # DONE can finalize a short answer without punctuation.
        draft = ''
        if not done:
            visible, draft = _complete_prose(visible)
        if draft and draft == previous_draft and not visible:
            status = 'repeated_output'
            break
        if visible and visible in parts:
            status = 'repeated_output'
            break
        visible = novel_tail(' '.join(parts), visible)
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
        if done:
            if emit and pending_voice and not (cancelled and cancelled()):
                emit(pending_voice)
            status = 'done'
            break
        if not visible and not draft:
            status = 'empty_output'
            break
        if index + 1 == max_rounds or time.perf_counter() - started > 180:
            break
        try:
            if delivery:
                delivery.reset(parts)
            raw = llm.query(
                'Your reply so far is in the assistant message. If you have finished answering the original user message, return DONE. '
                'Otherwise write only your next sentences. Do not restart or repeat your answer.'
                + ('\nUnfinished draft (not spoken): '+json.dumps(draft)
                   + '\nWrite this sentence in full, from its beginning. Do not return only its ending. Then continue or finish with DONE.'
                   if draft else ''),
                system=system + '\n' + PROTOCOL,
                history=[{'role': 'user', 'content': user_text},
                         {'role': 'assistant', 'content': ' '.join(parts)}],
                temp=0, max_tokens=192, allow_type_fallback=False,
                **({'on_delta':delivery.feed} if delivery else {}),
                **({'cancelled': cancelled} if cancelled else {})) or ''
        except Exception:
            if delivery and delivery.round_sentences:
                # A failed generation can already have sent complete sentences.
                # Keep that speech in the transcript, without its unfinished draft.
                parts.append(' '.join(delivery.round_sentences))
            status = 'generation_failed'
            break
    record('conversation.completion', time.perf_counter() - started,
           completion=status, chunks=len(parts))
    if on_status:
        on_status(status)
    return ' '.join(parts), status
