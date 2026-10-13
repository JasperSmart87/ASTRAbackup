"""The speech the synthetic call is made of: short real sentences in her own voice.

WHY a stored corpus instead of calling Piper in every test: Piper needs the 63 MB
en_GB-alba-medium model and 2 s to load, tests must run with no model present and fast,
and the WAVs must be bit-identical between runs so that boundary-error numbers mean
something. `make_corpus.py` regenerates them from the model Astra already uses (the
provenance is in corpus/corpus.json); the committed WAVs are what the tests read.

Every WAV is mono, 22050 Hz (Piper's native rate), trimmed of leading and trailing
quiet below -50 dBFS (so a scheduled start time IS the start of speech), and scaled so
the RMS of its active part is -23 dBFS (a Discord microphone after automatic gain). A
participant's `gain_db` is applied on top at render time.

The sentences are chosen to exercise what the later builders need: her name at the start
("Astra, ..."), a person's name ("Morgan, ..."), the real 2026-10-05 miss ("Hey Astra,
nice to meet you"), questions, one-word replies for the minimum-length gate, and three
lines of HERS (to be fed back as echo).
"""
from __future__ import annotations

import dataclasses
import json
import os
import wave
from typing import Dict, List, Optional

import numpy as np

CORPUS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")
SR = 22050

# (id, text, to, role). `to` is the intended addressee for scripted scenarios:
# 'astra', 'room', a participant name in lower case, or 'reply' (to whoever spoke last).
SENTENCES = [
    ("s01", "Astra, what did you make of the film?", "astra", "human"),
    ("s02", "Honestly, I thought the ending was a bit rushed.", "room", "human"),
    ("s03", "Morgan, did you manage to get the tickets for Friday?", "morgan", "human"),
    ("s04", "Yes, I booked them this morning, so we are all set.", "reply", "human"),
    ("s05", "Can you hear me all right on your end?", "room", "human"),
    ("s06", "Astra, could you remind us what time the match starts?", "astra", "human"),
    ("s07", "I think it starts at half past seven, but let me check.", "reply", "human"),
    ("s08", "That is a really good point, I had not thought about it like that.", "reply", "human"),
    ("s09", "We could meet at the station and walk down together.", "room", "human"),
    ("s10", "Hey Astra, nice to meet you.", "astra", "human"),
    ("s11", "Yes.", "reply", "human"),
    ("s12", "No, not really.", "reply", "human"),
    ("h01", "I liked the ending best, though it did feel a little quick.", "reply", "her"),
    ("h02", "It starts at half past seven tonight.", "reply", "her"),
    ("h03", "Hello, I am Astra. It is nice to meet you both.", "room", "her"),
]


@dataclasses.dataclass(frozen=True)
class Utterance:
    id: str
    text: str
    to: str
    role: str                 # 'human' or 'her'
    sr: int
    pcm: np.ndarray           # int16 mono at `sr`
    duration_s: float


_CACHE: Dict[str, Utterance] = {}


def corpus_available(path: Optional[str] = None) -> bool:
    d = path or CORPUS_DIR
    return os.path.exists(os.path.join(d, "corpus.json")) and all(
        os.path.exists(os.path.join(d, i + ".wav")) for i, *_ in SENTENCES)


def _read_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("corpus wav must be mono 16-bit: " + path)
        if w.getframerate() != SR:
            raise ValueError("corpus wav must be %d Hz: %s" % (SR, path))
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").copy()


def load_corpus(path: Optional[str] = None) -> Dict[str, Utterance]:
    """All utterances by id. Raises FileNotFoundError if the WAVs are not there."""
    d = path or CORPUS_DIR
    if d == CORPUS_DIR and _CACHE:
        return dict(_CACHE)
    if not corpus_available(d):
        raise FileNotFoundError("rig corpus missing in %s (run python -m astra_voice.rig.make_corpus)" % d)
    out: Dict[str, Utterance] = {}
    for sid, text, to, role in SENTENCES:
        pcm = _read_wav(os.path.join(d, sid + ".wav"))
        out[sid] = Utterance(sid, text, to, role, SR, pcm, len(pcm) / float(SR))
    if d == CORPUS_DIR:
        _CACHE.update(out)
    return out


def human_ids() -> List[str]:
    return [s[0] for s in SENTENCES if s[3] == "human"]


def her_ids() -> List[str]:
    return [s[0] for s in SENTENCES if s[3] == "her"]


def manifest(path: Optional[str] = None) -> dict:
    with open(os.path.join(path or CORPUS_DIR, "corpus.json"), "r", encoding="utf-8") as f:
        return json.load(f)
