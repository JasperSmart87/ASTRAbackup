"""First spoken clause from a streaming reply.

Do not speak CALL lines, [[MOVE]] / [[WHISPER]] tags, or thought-channel
text. One clause per turn. A comma after enough words counts -- waiting for
a full stop is how a statue thinks.
"""
from __future__ import annotations

import re

_TAG = re.compile(r"\[\[[^\]]*\]\]")
_OPEN_TAG = re.compile(r"\[\[[^\]]*$")
_STOP = re.compile(r"^(.{6,}?[.!?])(?:\s|$)", re.DOTALL)
_COMMA = re.compile(r"^(.{10,}?,)(?:\s|$)", re.DOTALL)
_LINE = re.compile(r"^(.{10,}?)\n")
_CHANNEL = re.compile(r"<\|?channel\|?>", re.IGNORECASE)


def visible_so_far(buf: str) -> str:
    """Drop incomplete tags and closed MOVE/WHISPER markup."""
    if _CHANNEL.search(buf) and not re.search(r"answer", buf, re.I):
        return ""
    if _CHANNEL.search(buf):
        parts = _CHANNEL.split(buf)
        buf = parts[-1] if parts else buf
    vis = _OPEN_TAG.sub("", buf)
    vis = _TAG.sub("", vis)
    vis = re.sub(r"^BREATH:\s*\w+\s*", "", vis, flags=re.I).strip()
    return vis.strip()


def _clause(rest: str) -> tuple:
    hits = []
    for rx in (_STOP, _COMMA, _LINE):
        m = rx.search(rest)
        if not m:
            continue
        sent = m.group(1).strip()
        if sent.startswith("[") or sent.startswith("{") or sent.startswith("CALL"):
            continue
        if sent.upper().startswith("BREATH:"):
            continue
        hits.append((m.end(), sent))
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
        if _CHANNEL.search(self.buf) and not re.search(r"answer", self.buf, re.I):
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
            rest = self.buf[self.consumed:].lstrip()
            pad = len(self.buf) - self.consumed - len(rest)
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
