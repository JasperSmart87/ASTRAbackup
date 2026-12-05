"""First spoken clause from a streaming reply.

Do not speak CALL lines, [[MOVE]] / [[WHISPER]] tags, or thought-channel
text. One clause per turn. A comma after enough words counts -- waiting for
a full stop is how a statue thinks.
"""
from __future__ import annotations

import os
import re

_TAG = re.compile(r"\[\[[^\]]*\]\]")
_OPEN_TAG = re.compile(r"\[\[[^\]]*$")
_STOP = re.compile(r"^(.{6,}?[.!?])(?:\s|$)", re.DOTALL)
_COMMA = re.compile(r"^(.{10,}?,)(?:\s|$)", re.DOTALL)
_LINE = re.compile(r"^(.{10,}?)\n")
_CHANNEL = re.compile(r"<\|?channel\|?>", re.IGNORECASE)


def _channel_span(buf: str):
    """Raw offsets of the current speech channel; incomplete headers wait.

    Native Gemma streams can carry <|channel>thought and <channel|>answer
    inside content deltas. Only the exact answer header grants speech.
    Unmarked normal completions keep their existing behavior.
    """
    markers = list(_CHANNEL.finditer(buf))
    start = 0
    if markers:
        marker = markers[-1]
        header = re.match(r"[ \t]*(?i:answer)(?=\s|$)", buf[marker.end():])
        if header is None:
            return None
        start = marker.end() + header.end()
    end = len(buf)
    # Hold a split '<|chan...' or answer-to-thought transition until closed.
    unfinished = re.search(r"<[^>]*$", buf[start:])
    if unfinished:
        end = start + unfinished.start()
    return start, end


def visible_so_far(buf: str) -> str:
    """Drop thought channels, incomplete tags and closed MOVE/WHISPER markup."""
    span = _channel_span(buf)
    if span is None:
        return ""
    buf = buf[span[0]:span[1]]
    vis = _OPEN_TAG.sub("", buf)
    vis = _TAG.sub("", vis)
    vis = re.sub(r"^BREATH:\s*\w+\s*", "", vis, flags=re.I).strip()
    return vis.strip()


_ABBREV = {"mr", "mrs", "ms", "dr", "prof", "sgt", "capt", "st", "vs",
           "etc", "fig", "approx", "dept", "min", "max", "vol", "ver"}


def _false_stop(sent: str) -> bool:
    """A dot that ends an abbreviation is not a sentence end.

    'The A.I. is here' must not clause-split (and full-breathe) after
    'A.I.' -- Jasper predicted this one before it bit (2026-08-25).
    Veto when the final token is a single letter (an initial), carries
    an internal dot (A.I., e.g., i.e.), or is a known title.
    """
    if not sent or sent[-1] not in ".!?":
        return False
    if sent[-1] in "!?":
        return False
    words = sent[:-1].split()
    if not words:
        return False
    tok = words[-1].lower().rstrip(".")
    return (len(tok) == 1 and tok.isalpha()) or ("." in tok)         or tok in _ABBREV


def _span_open(sent: str) -> bool:
    """format_marks_pkg: True while `sent` holds an unclosed *span*; always False when ASTRA_FORMAT_MARKS is off."""
    if os.environ.get("ASTRA_FORMAT_MARKS", "0") != "1":
        return False
    try:
        import format_marks as _fm_s  # noqa: PLC0415
        return _fm_s.span_open(sent)
    except Exception:  # noqa: BLE001
        return False


def _clause(rest: str) -> tuple:
    hits = []
    for rx in (_STOP, _COMMA, _LINE):
        pos = 0
        m = rx.search(rest)
        # a vetoed stop keeps scanning past the abbreviation
        while m is not None and rx is _STOP and (_false_stop(
                m.group(1).strip()) or _span_open(rest[:pos] + m.group(1))):
            pos = pos + m.end()
            m = rx.search(rest[pos:])
        if not m:
            continue
        sent = (rest[:pos] + m.group(1)).strip() if pos else m.group(1).strip()
        end = pos + m.end()
        if sent.startswith("[") or sent.startswith("{") or sent.startswith("CALL"):
            continue
        if sent.upper().startswith("BREATH:"):
            continue
        if _span_open(sent):
            continue   # ASTRA_FORMAT_MARKS: a *span* is still open; wait for its closing * before cutting
        hits.append((end, sent))
    if not hits:
        return 0, ""
    hits.sort(key=lambda x: x[0])
    return hits[0]


def first_sentence(buf: str) -> str:
    vis = visible_so_far(buf)
    rest = vis.lstrip()
    if rest.startswith("CALL:"):
        return ""
    try:
        from calling import is_scaffold_text as _scaf  # noqa: PLC0415
    except Exception:
        def _scaf(_s):
            return False
    while rest:
        end, sent = _clause(rest)
        if not sent:
            return ""
        if _scaf(sent):
            rest = rest[end:].lstrip()
            continue
        return sent
    return ""


class EarlySpeech:
    def __init__(self, emit):
        self.buf = ""
        self.said = False
        self.dead = False
        self.spoken = ""
        self.emit = emit

    def feed(self, delta: str) -> None:
        if self.said or self.dead or not delta:
            return
        self.buf += delta
        stripped = self.buf.lstrip()
        if stripped.startswith("CALL:"):
            self.dead = True
            return
        sent = first_sentence(self.buf)
        if not sent:
            return
        self.said = True
        self.spoken = sent
        try:
            self.emit(sent)
        except Exception:
            pass


def is_interjection(text: str) -> bool:
    """A hello is a hello: short social beats a reflex may answer."""
    t = " ".join(str(text or "").lower().split())
    if not t or len(t) > 28:
        return False
    return bool(re.match(
        r"^(hi|hiya|hey|hello|yo|good (morning|evening|night|afternoon)|"
        r"thanks|thank you|ty|ok(ay)?|nice|cool|lol|haha+|wow|night|"
        r"goodnight|bye|see ya|brb|back|im back|i'm back)[.!?~ ]*$", t))


class ClauseSpeech(EarlySpeech):
    """Every closed clause is spoken as it lands, up to a chars budget.

    One generation, incremental speech -- waiting for the whole reply is
    how a statue talks (P0, 2026-08-24). The spoken prefix is deduped
    against the final text in _deliver_reply. Indexing is on the RAW
    buffer (stable across feeds); tags are stripped per clause instead.
    """

    def __init__(self, emit, budget_chars: int = 640):
        super().__init__(emit)
        self.clauses = []
        self.budget = max(80, int(budget_chars))
        self.consumed = 0  # chars of self.buf already turned into speech

    def feed(self, delta: str) -> None:
        if self.dead or not delta:
            return
        self.buf += delta
        if self.buf.lstrip().startswith("CALL:"):
            self.dead = True
            return
        span = _channel_span(self.buf)
        if span is None:
            return
        channel_start, channel_end = span
        self.consumed = max(self.consumed, channel_start)
        if self.buf[channel_start:channel_end].lstrip().startswith("CALL:"):
            self.dead = True
            return
        try:
            from calling import is_scaffold_text as _scaf  # noqa: PLC0415
            from calling import strip_breath_meta as _sbm  # noqa: PLC0415
        except Exception:
            def _scaf(_s):
                return False

            def _sbm(_s):
                return _s
        while True:
            rest = self.buf[self.consumed:channel_end].lstrip()
            pad = channel_end - self.consumed - len(rest)
            if _OPEN_TAG.search(rest):
                return  # a tag is still open; wait for it to close
            end, sent = _clause(rest)
            if not sent:
                return
            if sum(len(c) for c in self.clauses) >= self.budget:
                self.dead = True  # voice budget spent; the text carries on
                return
            self.consumed += pad + end
            clean = _sbm(_TAG.sub("", sent).strip())
            if not clean or _scaf(clean) or clean.upper().startswith("BREATH:"):
                continue
            self.clauses.append(clean)
            self.said = True
            self.spoken = (self.spoken + " " + clean).strip() if self.spoken else clean
            try:
                self.emit(clean)
            except Exception:
                pass


def novel_tail(spoken: str, clause: str, min_overlap: int = 12) -> str:
    """What of `clause` the voice has NOT already said.

    The breath-continue regenerates from the clip point and its stream
    re-spoke a sentence the main stream had already said (live
    2026-08-25 11:21, the repeat). Find the longest suffix of the
    spoken ledger that prefixes this clause (whitespace/case
    tolerant); if it is substantial, speak only the remainder from
    the next word boundary. Returns "" when nothing new remains.
    """
    sp = " ".join(str(spoken or "").split()).lower()
    cl = " ".join(str(clause or "").split()).lower()
    if not sp or not cl:
        return str(clause or "").strip()
    best = 0
    limit = min(len(sp), len(cl))
    for k in range(limit, min_overlap - 1, -1):
        if sp.endswith(cl[:k]):
            best = k
            break
    if not best:
        return str(clause or "").strip()
    raw = str(clause or "").strip()
    # map the normalized overlap length back onto the raw clause by
    # walking raw and counting normalized characters
    cnt = i = 0
    prev_space = True
    while i < len(raw) and cnt < best:
        ch = raw[i]
        if ch.isspace():
            if not prev_space:
                cnt += 1
            prev_space = True
        else:
            cnt += 1
            prev_space = False
        i += 1
    rest = raw[i:].lstrip()
    if 0 < len(rest) and not rest[0].isalnum():
        rest = rest.lstrip("'\").,;:!?- ")
    if len(rest) < 3:
        return ""
    # advance to a word boundary so no clause starts mid-word
    if i > 0 and i < len(raw) and raw[i - 1].isalnum() and raw[i].isalnum():
        sp_i = rest.find(" ")
        if 0 <= sp_i < 20:
            rest = rest[sp_i + 1:]
    return rest.strip()


def _walk(full: str, head: str):
    """Whitespace-tolerant prefix walk. Returns (status, i, j) where i
    is the index into `full` where the match ended, j into the
    normalized head: status is "diverged", "head_exhausted" (prefix
    fully inside full; full[i:] is the unspoken tail) or
    "full_exhausted" (the stream ran PAST the final text; the overhang
    is the head's remainder)."""
    text = str(full or "").strip()
    h = " ".join(str(head or "").split())
    i = j = 0
    while i < len(text) and j < len(h):
        # Early speech can contain an unfinished bold marker that the final
        # reply removes once the closing marker arrives. Match the words, not
        # this display-only markup, while keeping i as an index into the
        # original final text for the unspoken tail.
        if text.startswith("**", i):
            i += 2
            continue
        if h.startswith("**", j):
            j += 2
            continue
        a, b = text[i], h[j]
        if a.isspace():
            while i < len(text) and text[i].isspace():
                i += 1
            if b == " ":
                j += 1
            continue
        if b == " ":
            j += 1
            continue
        if a != b:
            return "diverged", i, j
        i += 1
        j += 1
    while h.startswith("**", j):
        j += 2
    if j >= len(h):
        return "head_exhausted", i, j
    return "full_exhausted", i, j


def plan_delivery(final_text: str, streamed_prefix: str, extra: str,
                  streaming_on: bool):
    """What the mouth may REPLAY after clause streaming, and what the
    chat log must show. One ledger; never a re-read; the log carries at
    least everything the voice said (Jasper, 2026-08-24).

    Returns (to_play, speak_extra, chat_text, note).
    """
    text = str(final_text or "").strip()
    head = str(streamed_prefix or "").strip()
    ex = str(extra or "").strip()
    if not streaming_on or not head:
        return text, bool(ex), text, "no-stream"
    status, i, j = _walk(text, head)
    norm_head = " ".join(head.split()).lower()
    norm_ex = " ".join(ex.split()).lower()
    speak_extra = bool(ex) and norm_ex not in norm_head
    if status == "head_exhausted":
        tail = text[i:].strip()
        return tail, speak_extra, text, (f"stream covered {i} chars; "
                                         f"tail {len(tail)}")
    if status == "full_exhausted":
        overhang = head[j:].strip()
        # the model sometimes repeats a sentence at the stream tail;
        # drop LEADING overhang sentences already in the text verbatim
        # (normalized) -- dedupe the echo, keep anything novel.
        norm_text = " ".join(text.split()).lower()
        kept = []
        dropping = True
        for s in re.findall(r"[^.!?]+[.!?]?", overhang):
            s = s.strip()
            if not s:
                continue
            if dropping and " ".join(s.split()).lower() in norm_text:
                continue
            dropping = False
            kept.append(s)
        overhang = " ".join(kept).strip()
        chat = (text + " " + overhang).strip() if overhang else text
        return "", speak_extra, chat, (f"stream overran the text by "
                                       f"{len(overhang)} chars; log keeps them")
    # diverged: the voice already told the story its own way. Silence
    # over repetition -- a missed clause costs less than a triple read.
    return "", speak_extra, text, f"diverged at {i}; not re-reading"
