"""eot_audio.py -- build 76 (Wren for Jasper, 28 Nov 2026; staged, not applied).

ASTRA_EOT_AUDIO_SHADOW (on only when "1"; off = nothing loaded, nothing written, ears.py exactly as before).
On: an audio end-of-turn scorer runs BESIDE my room ears' fixed silence gap and logs both. It never changes
when my ears stop listening, what they return, or anything I do. Shadow only.

The scorer is Smart Turn v3.2 (pipecat-ai/smart-turn, BSD-2-Clause; Whisper-Tiny encoder + linear head,
~8M params; CPU int8 ONNX, 8,679,182 bytes, sha256 2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f).
Input: the last 8 s of the current turn at 16 kHz mono, zero-padded at the FRONT, through Whisper's log-mel
feature extractor (chunk_length=8); output: probability the turn is complete (>0.5 = complete), exactly as
the upstream inference.py does.

When a pause starts after speech, the scorer is run once, ASTRA_EOT_AUDIO_PROBE_MS (default 200) into the
silence, on one background worker thread (1 ONNX thread, a queue of 4; a full queue drops the probe -- the
listen loop never waits). What really happened is logged with it: speech resumed before the fixed gap
(1.15 s) closed, the fixed gap ended the turn, or the mic was stopped; and, afterwards, whether app.py's
continuation window heard more. Rows go to eot_audio.jsonl (numbers only, never audio or text).

    ASTRA_EOT_AUDIO_MODEL     path to the .onnx (default models/smart-turn-v3.2-cpu.onnx beside this file)
    ASTRA_EOT_AUDIO_PROBE_MS  ms of silence before the probe (default 200; 64..1000)
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

SW = "ASTRA_EOT_AUDIO_SHADOW"
MODEL_SHA256 = "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"
LOG_PATH = Path(os.environ.get("ASTRA_EOT_AUDIO_PATH", Path(__file__).with_name("eot_audio.jsonl")))
RATE = 16000
WINDOW_S = 8
THRESHOLD = 0.5
_STATE: Dict[str, Any] = {"model": None, "fe": None, "error": None, "loading": False, "worker": None}
_LOCK = threading.Lock()
_Q: "queue.Queue" = queue.Queue(maxsize=4)
_UTT = itertools.count(1)
_LAST_UTT: Dict[str, Any] = {"id": None}


def on() -> bool:
    return os.environ.get(SW, "0").strip() == "1"


def model_path() -> Path:
    return Path(os.environ.get("ASTRA_EOT_AUDIO_MODEL",
                               Path(__file__).with_name("models") / "smart-turn-v3.2-cpu.onnx"))


def probe_ms() -> int:
    try:
        v = int(os.environ.get("ASTRA_EOT_AUDIO_PROBE_MS", "200"))
    except ValueError:
        v = 200
    return max(64, min(1000, v))


def _write(row: Dict[str, Any]) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(at=round(time.time(), 3), **row)) + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ the scorer (lazy, CPU)

def _load():
    with _LOCK:
        if _STATE["model"] is not None or _STATE["error"]:
            return
        try:
            import onnxruntime as ort  # noqa: PLC0415
            from transformers import WhisperFeatureExtractor  # noqa: PLC0415
            p = model_path()
            if not p.is_file():
                raise FileNotFoundError(str(p))
            so = ort.SessionOptions()
            so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            so.inter_op_num_threads = 1
            so.intra_op_num_threads = 1        # never compete with her voice/STT threads
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            _STATE["model"] = ort.InferenceSession(str(p), sess_options=so, providers=["CPUExecutionProvider"])
            _STATE["fe"] = WhisperFeatureExtractor(chunk_length=WINDOW_S)
            _write({"kind": "loaded", "model": p.name})
        except Exception as exc:  # noqa: BLE001
            _STATE["error"] = f"{type(exc).__name__}: {exc}"[:200]
            _write({"kind": "unavailable", "error": _STATE["error"]})


def score(pcm_f32) -> Optional[float]:
    """P(turn complete) for float32 mono 16 kHz audio in [-1, 1]; None when the scorer is unavailable."""
    import numpy as np  # noqa: PLC0415
    _load()
    if _STATE["model"] is None:
        return None
    a = np.asarray(pcm_f32, dtype=np.float32).reshape(-1)
    n = WINDOW_S * RATE
    a = a[-n:] if len(a) > n else np.pad(a, (n - len(a), 0))
    feats = _STATE["fe"](a, sampling_rate=RATE, return_tensors="np", padding="max_length",
                         max_length=n, truncation=True, do_normalize=True).input_features
    feats = feats.astype(np.float32).reshape(1, feats.shape[-2], feats.shape[-1])
    out = _STATE["model"].run(None, {"input_features": feats})
    return float(np.asarray(out[0]).reshape(-1)[0])


def _worker():
    while True:
        job = _Q.get()
        try:
            t0 = time.perf_counter()
            import numpy as np  # noqa: PLC0415
            pcm = np.frombuffer(job["pcm"], dtype=np.int16).astype(np.float32) / 32768.0
            p = score(pcm)
            job["pause"]._scored(p, (time.perf_counter() - t0) * 1000.0)
        except Exception as exc:  # noqa: BLE001
            job["pause"]._scored(None, 0.0, error=f"{type(exc).__name__}")
        finally:
            _Q.task_done()


def _ensure_worker():
    with _LOCK:
        if _STATE["worker"] is None:
            t = threading.Thread(target=_worker, daemon=True, name="astra-eot-audio")
            t.start()
            _STATE["worker"] = t


# ------------------------------------------------------------------ one listen() call

class _Pause:
    def __init__(self, utt, idx, silence_ms, audio_s):
        self.utt, self.idx, self.silence_ms, self.audio_s = utt, idx, silence_ms, audio_s
        self.prob = self.outcome = None
        self.infer_ms = 0.0
        self.error = None
        self._done = {"scored": False, "outcome": False}
        self._lock = threading.Lock()

    def _maybe_write(self):
        if self._done["scored"] and self._done["outcome"]:
            _write({"kind": "pause", "utt": self.utt, "pause": self.idx, "probe_ms": self.silence_ms,
                    "fixed_gap_ms": FIXED_GAP_MS["v"], "audio_s": round(self.audio_s, 2),
                    "prob": None if self.prob is None else round(self.prob, 4),
                    "complete": None if self.prob is None else self.prob > THRESHOLD,
                    "outcome": self.outcome, "infer_ms": round(self.infer_ms, 1), "error": self.error})

    def _scored(self, prob, infer_ms, error=None):
        with self._lock:
            self.prob, self.infer_ms, self.error = prob, infer_ms, error
            self._done["scored"] = True
            self._maybe_write()

    def _resolve(self, outcome):
        with self._lock:
            if self._done["outcome"]:
                return
            self.outcome = outcome
            self._done["outcome"] = True
            self._maybe_write()


FIXED_GAP_MS = {"v": 1150}


class Listener:
    """Created by ears.listen() per call when the switch is on. Every method is cheap and never raises."""

    def __init__(self, chunk: int, rate: int, fixed_gap_s: float):
        self.chunk, self.rate = int(chunk), int(rate)
        self.chunk_ms = 1000.0 * self.chunk / self.rate
        self.probe_chunks = max(1, int(round(probe_ms() / self.chunk_ms)))
        FIXED_GAP_MS["v"] = int(round(fixed_gap_s * 1000))
        self.utt = next(_UTT)
        self.pauses = 0
        self.open: Optional[_Pause] = None
        _ensure_worker()

    def silence(self, silent_chunks: int, frames) -> None:
        try:
            if silent_chunks != self.probe_chunks:
                return
            self.pauses += 1
            raw = b"".join(frames)
            pause = _Pause(self.utt, self.pauses, round(silent_chunks * self.chunk_ms), len(raw) / 2.0 / self.rate)
            self.open = pause
            try:
                _Q.put_nowait({"pcm": raw, "pause": pause})
            except queue.Full:
                pause._scored(None, 0.0, error="queue_full")
        except Exception:  # noqa: BLE001
            pass

    def resumed(self) -> None:
        if self.open is not None:
            self.open._resolve("resumed")
            self.open = None

    def ended(self, outcome: str) -> None:
        if self.open is not None:
            self.open._resolve(outcome)
            self.open = None
        _LAST_UTT["id"] = self.utt


def listener(chunk: int, rate: int, fixed_gap_s: float) -> Optional[Listener]:
    if not on():
        return None
    try:
        return Listener(chunk, rate, fixed_gap_s)
    except Exception:  # noqa: BLE001
        return None


def last_utt() -> Optional[int]:
    """The id of the listen() call that ended last (taken before app.py opens a continuation window)."""
    return _LAST_UTT["id"]


def note_continuation(got_more: bool, utt: Optional[int] = None) -> None:
    """app.py's continuation window after a likely-incomplete line: did the speaker go on?"""
    utt = _LAST_UTT["id"] if utt is None else utt
    if on() and utt is not None:
        _write({"kind": "continuation", "utt": utt, "got_more": bool(got_more)})
