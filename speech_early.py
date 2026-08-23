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
