"""Law of Watch.

Cause of the leaks: one sense wrote another sense's field.

Search-tab pixels wrote the film.
JPEG wrote the conversation.
Mic-off wrote headphones silent.
48 kHz samples wrote 16 kHz speech.
Heard STT wrote Picture.
Piper wrote a 44-character tape of the soundtrack.

The law: a Watch sense writes only its own field.
Hear writes heard (the full utterance). Hear does not write mouth.
Mouth during the film is not a copy of heard.
Mouth during Watch is for answering Jasper.
A raw buffer is converted to the consumer's units before the consumer runs.
"""
from __future__ import annotations

from typing import Any, Optional, Tuple

MOUTH_OWNER = "jasper"
MOUTH_GAP_S = 12.0
WHISPER_HZ = 16000

# source -> fields it may write
_WRITES = {
    "follow": frozenset({"where", "fps"}),
    "vision": frozenset({"picture"}),
    "hear": frozenset({"heard"}),
    "jasper": frozenset({"qa", "mouth"}),
}

# think() may read these while Watch is on
CHAT_READS = frozenset({"heard", "picture", "qa", "title"})


def writes(source: str, field: str) -> bool:
    """True only if this sense is allowed to write this field."""
    return str(field) in _WRITES.get(str(source), frozenset())


def may_mouth(
    source: str,
    text: str,
    *,
    watch_on: bool,
    mute: bool = False,
    busy: bool = False,
    last_at: float = 0.0,
    now: float = 0.0,
) -> str:
    """Empty = speak. Else a short why-not.

    Mouth is not a tape of the film. Hear does not speak. Jasper may.
    """
    if not writes(source, "mouth"):
        return "owner"
    if not watch_on:
        return "off"
    raw = str(text or "").strip()
    if (not raw) or raw.startswith("["):
        return "empty"
    if mute:
        return "mute"
    if busy:
        return "busy"
    if now and last_at and (float(now) - float(last_at)) < MOUTH_GAP_S:
        return "gap"
    try:
        import watch_memory as wm  # noqa: PLC0415
        if wm.is_own_line(raw):
            return "own"
        if not wm.is_worth_speaking(raw):
            return "weak"
    except Exception:
        return "weak"
    return ""


def to_whisper_pcm(pcm, rate: int) -> Tuple[Any, int]:
    """Convert loopback samples to Whisper's 16 kHz.

    Passing 48 kHz as if it were 16 kHz makes speech look 3x too slow.
    That is not a Whisper failure. It is a units failure.
    """
    try:
        import numpy as np  # noqa: PLC0415
    except ImportError:
        return pcm, int(rate or WHISPER_HZ)
    if pcm is None:
        return pcm, int(rate or WHISPER_HZ)
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    r = int(rate or WHISPER_HZ)
    if x.size < 8:
        return x, r
    if abs(r - WHISPER_HZ) < 1:
        return x, WHISPER_HZ
    n = max(16, int(round(x.size * WHISPER_HZ / float(r))))
    y = np.interp(
        np.linspace(0.0, 1.0, n),
        np.linspace(0.0, 1.0, x.size),
        x,
    ).astype(np.float32)
    return y, WHISPER_HZ
