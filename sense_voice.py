"""SenseVoice-small (FunASR): words + emotion + event in one CPU pass.

Optional. If funasr is missing, Watch-hear falls back to Whisper tiny.en.
Never send audio to Gemma.
"""
from __future__ import annotations

import os
import re
import threading
from typing import Any, Dict, Optional

from log import get_logger

log = get_logger("SENSE")

_TAG = re.compile(r"<\|([^|]+)\|>")
_EMOTION = {
    "HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "DISGUSTED", "SURPRISED",
}
_EVENT = {
    "SPEECH", "BGM", "APPLAUSE", "LAUGHTER", "CRY", "SNEEZE", "BREATH", "COUGH",
}
_lock = threading.Lock()
_model = None
_failed = False


def parse_raw(raw: str) -> Dict[str, Any]:
    """Split FunASR rich text into words, emotion, event."""
    raw = str(raw or "")
    tags = [t.upper() for t in _TAG.findall(raw)]
    emotion = ""
    event = ""
    for t in tags:
        if t in _EMOTION and not emotion:
            emotion = t.lower()
        if t in _EVENT and not event:
            event = t.lower()
    text = _TAG.sub("", raw).strip()
    if event == "speech":
        event = ""
    return {"text": text, "emotion": emotion, "event": event}


def available() -> bool:
    # Installing funasr must not silently switch Watch-hear onto SenseVoice.
    if os.environ.get('ASTRA_SENSEVOICE', '0') != '1':
        return False
    if _failed:
        return False
    try:
        import funasr  # noqa: F401
        return True
    except ImportError:
        return False


def _load():
    global _model, _failed
    with _lock:
        if _model is not None or _failed:
            return _model
        try:
            from funasr import AutoModel  # noqa: PLC0415
            log.info("[SENSE] loading SenseVoiceSmall on cpu (first Watch hear)")
            _model = AutoModel(
                model="iic/SenseVoiceSmall",
                device="cpu",
                disable_update=True,
            )
            log.info("[SENSE] ready")
        except Exception as e:
            _failed = True
            log.info("[SENSE] not available: " + str(e)[:160]
                     + " — pip install funasr  (Watch hear will use Whisper tiny.en)")
            _model = None
        return _model


def decode(pcm, rate: int = 16000) -> Optional[Dict[str, Any]]:
    """One clip. Returns text/emotion/event or None."""
    if pcm is None:
        return None
    model = _load()
    if model is None:
        return None
    try:
        import numpy as np  # noqa: PLC0415
        x = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if x.size < int(rate * 0.25):
            return None
        res = model.generate(
            input=x,
            cache={},
            language="en",
            use_itn=True,
            disable_pbar=True,
        )
        raw = ""
        if res and isinstance(res, list):
            raw = str((res[0] or {}).get("text") or "")
        elif isinstance(res, dict):
            raw = str(res.get("text") or "")
        parsed = parse_raw(raw)
        parsed["raw"] = raw
        return parsed
    except Exception as e:
        log.debug("[SENSE] decode failed: " + str(e)[:160])
        return None
