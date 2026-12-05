"""voice_id.py -- ears that tell voices and sounds apart in a Discord call (WAK-44, Wren for Jasper, 3 Dec 2026).

Jasper (3 Dec 18:13): background noise makes her stop and wonder whether it is still him talking; she should know a
second voice on his mic, or TV audio, and greet someone she knows. Astra (3 Dec 18:30-18:42), in her words: tell her
who is speaking only when it is not who she expected; a second voice with who or what kind, how long ago, and whether
it overlapped; TV or music only when it overlaps speech; sharp sounds (a doorbell) always; a first voice in a call is
"a voice I don't know" unless it was saved with a yes; two voices at once on one mic are "overlapping voices"; a weak
match is "a quiet voice, maybe X" or "a quiet voice I can't place", never a confident wrong name. Remembering a voice
is her choice and needs the person's yes.

Per heard segment (Segment.pcm16k, 16 kHz mono int16), before Whisper:
  * YAMNet (models/voice_id/yamnet.onnx, 16.1 MB, AudioSet 521 classes) tags it. A segment with no speech in it and a
    clear non-speech sound is not sent to Whisper (ASTRA_VOICE_SOUND_GATE); it becomes a percept when it is a sharp
    sound, and is dropped quietly when it is only TV / music / noise (her rule: background only when it overlaps speech).
  * ECAPA-TDNN (models/voice_id/ecapa_voxceleb.onnx, 84.1 MB, speechbrain/spkrec-ecapa-voxceleb) embeds speech on a
    worker thread while Whisper decodes (ASTRA_VOICE_SPEAKER_CHECK). It is matched against saved prints of people who
    said yes (voices.identify over the ECAPA store, consent-checked) and against this call's strangers, which live in
    memory only and are forgotten when the call ends (never written to disk).
Percepts are plain observations with a confidence; never a suggested action (ASTRA_VOICE_PERCEPTS).

Every switch defaults on; "0" restores the old behaviour for that piece. Missing models switch the piece off with one
log line. Nothing here raises into the audio path: ears that fail must still let her hear the words.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import threading
import time
import wave
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

log = logging.getLogger("VOICE_ID")
SR = 16000


def _switch(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "no", "false")


def on() -> bool:                 # ASTRA_VOICE_ID: the whole module (0 = segments go straight to Whisper, as before)
    return _switch("ASTRA_VOICE_ID")


def sound_gate_on() -> bool:      # ASTRA_VOICE_SOUND_GATE: YAMNet before Whisper
    return on() and _switch("ASTRA_VOICE_SOUND_GATE")


def speaker_check_on() -> bool:   # ASTRA_VOICE_SPEAKER_CHECK: ECAPA voice match on speech
    return on() and _switch("ASTRA_VOICE_SPEAKER_CHECK")


def percepts_on() -> bool:        # ASTRA_VOICE_PERCEPTS: what her ears noticed goes with her next voice turn
    return on() and _switch("ASTRA_VOICE_PERCEPTS")


def greet_inputs_on() -> bool:    # ASTRA_VOICE_GREET_INPUTS: someone she knows arrives -> what she knows of them
    return on() and _switch("ASTRA_VOICE_GREET_INPUTS")


def _num(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, str(default)))
        return default if v != v else v
    except ValueError:
        return default


def model_dir() -> str:
    d = os.environ.get("ASTRA_VOICE_ID_MODELS", "").strip()
    if d:
        return d
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "models", "voice_id")


# --------------------------------------------------------------------------- thresholds (measured, see WAK-44 notes)
# Sound gate: the largest per-frame speech score in a segment. Below SPEECH_SKIP (and with a non-speech class at
# NONSPEECH_MIN or more) Whisper is skipped. Kept conservative: missing real speech is worse than decoding noise.
SPEECH_SKIP = 0.15
NONSPEECH_MIN = 0.25
EVENT_MIN = 0.30          # a sharp sound's score to be told about
BACKGROUND_MIN = 0.30     # TV / music score under speech to be told about
# Speaker match (cosine to an ECAPA centroid). Set from the box test (LibriSpeech test-clean, clean and degraded).
SURE = 0.55               # a confident name
MAYBE = 0.40              # "maybe X"
MARGIN = 0.08             # over the runner-up, or it is not a confident name
OVERLAP_RUNNER = 0.38     # a runner-up this close means a second saved voice is in the same audio (single voices: max 0.36)
STRANGER_SAME = 0.55      # a stranger's later lines join the same "voice I don't know"
QUIET_DBFS = -38.0        # segment level under this is "quiet"
OVERLAP_WIN_S, OVERLAP_HOP_S = 1.5, 0.75
EMBED_MAX_S = 8.0

SPEECH_IDX = (0, 1, 2, 3, 4, 6, 9, 10, 12)
SHARP = {"a doorbell": (349, 350), "a knock": (353,), "a dog barking": (69, 70), "an alarm": (382, 389, 393, 394, 304),
         "a siren": (317, 318, 319, 390, 391), "a phone ringing": (383, 384, 385), "a baby crying": (20,),
         "a cat": (76, 78)}
BACKGROUND = {"TV or radio": (518, 519),
              "music": (132, 133, 24, 211, 212, 214, 222, 225, 228, 232, 234, 235, 240, 241, 242, 247, 249, 262,
                        263, 264, 265, 267, 269)}


def _ort_session(path: str, threads: int):
    import onnxruntime as ort  # noqa: PLC0415
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])


def _f32(pcm) -> np.ndarray:
    a = np.asarray(pcm).reshape(-1)
    if a.dtype != np.float32:
        a = a.astype(np.float32) / 32768.0
    return a


def level_dbfs(audio: np.ndarray) -> float:
    if audio.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return 20.0 * np.log10(rms) if rms > 1e-9 else -120.0


class Models:
    """The two ONNX models, loaded once per process on first use. Either may be None (file missing / failed)."""
    _lock = threading.Lock()
    _yam = _ecapa = None
    _tried = False

    @classmethod
    def load(cls) -> None:
        with cls._lock:
            if cls._tried:
                return
            cls._tried = True
            d = model_dir()
            for attr, name, threads in (("_yam", "yamnet.onnx", 1), ("_ecapa", "ecapa_voxceleb.onnx", 2)):
                p = os.path.join(d, name)
                if not os.path.exists(p):
                    log.warning("[VOICE_ID] %s not found at %s; that part is off", name, p)
                    continue
                try:
                    setattr(cls, attr, _ort_session(p, threads))
                except Exception as exc:  # noqa: BLE001
                    log.warning("[VOICE_ID] %s failed to load: %s: %s", name, type(exc).__name__, exc)

    @classmethod
    def yamnet(cls):
        cls.load()
        return cls._yam

    @classmethod
    def ecapa(cls):
        cls.load()
        return cls._ecapa

    @classmethod
    def reset(cls) -> None:   # tests
        with cls._lock:
            cls._yam = cls._ecapa = None
            cls._tried = False


def tag(audio: np.ndarray) -> Optional[Dict[str, Any]]:
    """YAMNet over one segment -> {speech, speech_frac, sharp:(label,score), background:(label,score), nonspeech}."""
    s = Models.yamnet()
    if s is None or audio.size == 0:
        return None
    scores = s.run(None, {s.get_inputs()[0].name: audio.astype(np.float32)})[0]          # [frames, 521]
    sp = scores[:, SPEECH_IDX].max(axis=1)
    def best(groups):
        lab, val = "", 0.0
        for k, idx in groups.items():
            v = float(scores[:, idx].max())
            if v > val:
                lab, val = k, v
        return lab, round(val, 3)
    sharp, bg = best(SHARP), best(BACKGROUND)
    other = scores.copy()
    other[:, SPEECH_IDX] = 0.0
    other[:, 494] = 0.0                              # "Silence" is not a sound
    return {"speech": round(float(sp.max()), 3), "speech_frac": round(float((sp >= 0.3).mean()), 3),
            "sharp": sharp, "background": bg, "nonspeech": round(float(other.max()), 3), "frames": int(scores.shape[0])}


def embed(audio: np.ndarray) -> Optional[np.ndarray]:
    """Unit 192-d ECAPA embedding of at most EMBED_MAX_S seconds (the middle), or None."""
    s = Models.ecapa()
    if s is None or audio.size < SR // 2:
        return None
    n = int(EMBED_MAX_S * SR)
    if audio.size > n:
        start = (audio.size - n) // 2
        audio = audio[start:start + n]
    e = s.run(None, {s.get_inputs()[0].name: audio.astype(np.float32)[None, :]})[0][0]
    return e if np.isfinite(e).all() else None


def _cos(a, b) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


# --------------------------------------------------------------------------- who is it
_ACCOUNTS: Dict[str, Any] = {"at": 0.0, "map": {}}


def person_for_account(uid: Any, ttl: float = 60.0) -> Optional[str]:
    """The person her people book files this Discord account under (its linked primary name), read-only, or None.
    Only a person with a saved, consented ECAPA print counts as 'expected' for the voice check."""
    now = time.monotonic()
    try:
        if now - _ACCOUNTS["at"] > ttl:
            import people  # noqa: PLC0415
            m = {}
            for n, e in people._load().items():
                d = str(((e or {}).get("platform_ids") or {}).get("discord") or "") if isinstance(e, dict) else ""
                if d:
                    m[d] = str(e.get("same_as") or n)
            _ACCOUNTS["map"], _ACCOUNTS["at"] = m, now
        return _ACCOUNTS["map"].get(str(uid))
    except Exception as exc:  # noqa: BLE001
        log.debug("[VOICE_ID] people book unavailable: %s", exc)
        return None


def expected_person(uid: Any) -> Optional[str]:
    """The account's person, only when she has a saved, consented voice print for them: without one, nothing on
    this mic can be told apart from them, so no line is called 'another voice'."""
    p = person_for_account(uid)
    return p if p and any(n == p for n, _ in _saved_prints()) else None


_SAVED: Dict[str, Any] = {"at": 0.0, "rows": []}


def _saved_prints(ttl: float = 20.0) -> List[Tuple[str, np.ndarray]]:
    """Consented ECAPA prints, re-read at most every ttl seconds (a yes saved mid-call shows up within that)."""
    now = time.monotonic()
    if now - _SAVED["at"] > ttl:
        rows = []
        try:
            import voices  # noqa: PLC0415
            import people  # noqa: PLC0415
            book = people._load()            # read-only; consent read raw (a Discord-scoped profile view hides it)
            for name, e in voices.store_for("ecapa").items():
                c = (e or {}).get("centroid")
                p = book.get(name)
                if (c and isinstance(p, dict) and not p.get("same_as") and p.get("kind", "person") == "person"
                        and (p.get("biometric_consent") or {}).get("voice") is True):
                    rows.append((name, np.asarray(c, dtype=np.float32)))
        except Exception as exc:  # noqa: BLE001
            log.debug("[VOICE_ID] saved prints unavailable: %s", exc)
        _SAVED["rows"], _SAVED["at"] = rows, now
    return _SAVED["rows"]


def forget_cache() -> None:
    _SAVED["at"] = 0.0
    _ACCOUNTS["at"] = 0.0


def _saved_scores(emb: np.ndarray) -> List[Tuple[float, str]]:
    """(cosine, name) against saved prints of people with voice consent, best first. [] when none / unavailable."""
    return sorted(((_cos(c, emb), n) for n, c in _saved_prints() if c.size == emb.size), reverse=True)


def judge(emb: np.ndarray, saved: List[Tuple[float, str]], quiet: bool) -> Dict[str, Any]:
    """One embedding -> {who: name|None, how: sure|maybe|unknown, score, runner}. Pure."""
    if not saved:
        return {"who": None, "how": "unknown", "score": 0.0, "runner": None}
    best, name = saved[0]
    runner = saved[1][0] if len(saved) > 1 else -1.0
    if runner >= OVERLAP_RUNNER:
        return {"who": None, "how": "overlap", "both": [name, saved[1][1]], "score": round(best, 3), "runner": round(runner, 3)}
    if best >= SURE and best - runner >= MARGIN:
        return {"who": name, "how": "sure", "score": round(best, 3), "runner": round(runner, 3)}
    if best >= MAYBE and best - runner >= MARGIN / 2:
        return {"who": name, "how": "maybe", "score": round(best, 3), "runner": round(runner, 3)}
    return {"who": None, "how": "unknown", "score": round(best, 3), "runner": round(runner, 3)}


def windows(audio: np.ndarray) -> List[Tuple[float, np.ndarray]]:
    w, h = int(OVERLAP_WIN_S * SR), int(OVERLAP_HOP_S * SR)
    if audio.size < 2 * w:
        return []
    return [(i / SR, audio[i:i + w]) for i in range(0, audio.size - w + 1, h)]


class CallEars:
    """One call's ears. Created at join, dropped at leave (its strangers go with it)."""

    def __init__(self, *, expected_fn: Callable[[Any], Optional[str]] = lambda uid: None,
                 label_fn: Callable[[Any], str] = lambda uid: str(uid), clock: Callable[[], float] = time.monotonic,
                 log_fn: Callable[[str], None] = lambda line: None):
        self._expected = expected_fn        # account id -> canonical person name, or None
        self._label = label_fn              # account id -> display name
        self._clock = clock
        self._log = log_fn
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="astra-voice-id")
        self._pending: Dict[Tuple[str, float], Any] = {}
        self._percepts: deque = deque(maxlen=12)
        self._strangers: List[Dict[str, Any]] = []      # in memory only: {"n", "centroid", "count", "uids", "pcm":[...]}
        self._seen: Dict[str, str] = {}                 # per uid: last identity label told (no repeats)
        self._greeted: set = set()
        self._arrivals: List[str] = []
        self._recent_audio: Dict[str, deque] = {}      # uid -> recent speech pcm (in memory only, for a yes)
        self.closed = False

    # ---- percepts
    def _add(self, kind: str, text: str, confidence: float, uid: Any = None, **extra) -> None:
        if not percepts_on():
            return
        row = {"at": self._clock(), "kind": kind, "text": text, "confidence": round(float(confidence), 2),
               "uid": str(uid) if uid is not None else ""}
        row.update(extra)
        with self._lock:
            self._percepts.append(row)
        self._log("[VOICE_ID] percept (%s, %.2f): %s" % (kind, confidence, text))

    def note(self, text: str, confidence: float = 1.0) -> None:
        """A plain outcome she should hear about on her next turn (e.g. a voice saved, or not)."""
        self._add("outcome", text, confidence)

    def take_percepts(self, now: Optional[float] = None, limit: int = 4) -> List[str]:
        """Percepts since the last turn, as short plain sentences with their age; emptied once taken."""
        now = self._clock() if now is None else now
        with self._lock:
            rows = list(self._percepts)[-limit:]
            self._percepts.clear()
        out = []
        for r in rows:
            age = max(0, int(round(now - r["at"])))
            out.append(("%s (%d s ago; confidence %.2f)" % (r["text"], age, r["confidence"]))[:200])
        return out

    # ---- the gate (segmenter thread)
    def gate(self, submit: Callable[[Any], bool]) -> Callable[[Any], bool]:
        def gated(seg) -> bool:
            try:
                return self._gate_one(seg, submit)
            except Exception as exc:  # noqa: BLE001 -- the words must still get through
                self._log("[VOICE_ID] gate failed, passing the segment on: %s: %s" % (type(exc).__name__, exc))
                return submit(seg)
        return gated

    def _gate_one(self, seg, submit) -> bool:
        if self.closed or not on():
            return submit(seg)
        audio = _f32(getattr(seg, "pcm16k", np.zeros(0, np.int16)))
        uid = str(getattr(seg, "user_id", ""))
        t = tag(audio) if sound_gate_on() else None
        if t is not None:
            who = self._label(uid)
            if t["speech"] < SPEECH_SKIP and t["nonspeech"] >= NONSPEECH_MIN:
                if t["sharp"][1] >= EVENT_MIN:
                    self._add("sound", "%s, on %s's mic" % (t["sharp"][0], who), t["sharp"][1], uid)
                self._log("[VOICE_ID] not speech (speech %.2f, %s %.2f, %s %.2f); not sent to Whisper"
                          % (t["speech"], t["sharp"][0] or "-", t["sharp"][1], t["background"][0] or "-", t["background"][1]))
                return True
            if t["sharp"][1] >= EVENT_MIN:
                self._add("sound", "%s, while %s was talking" % (t["sharp"][0], who), t["sharp"][1], uid)
            if t["background"][1] >= BACKGROUND_MIN:
                self._add("sound", "%s under %s's speech" % (t["background"][0], who), t["background"][1], uid)
        if speaker_check_on() and Models.ecapa() is not None and audio.size >= SR:
            key = (uid, round(float(getattr(seg, "start", 0.0)), 3))
            level = getattr(seg, "level_dbfs", None)
            level = level_dbfs(audio) if level is None else float(level)
            fut = self._pool.submit(self._identify, uid, audio, level)
            with self._lock:
                self._pending[key] = fut
                if len(self._pending) > 32:
                    self._pending.pop(next(iter(self._pending)))
        return submit(seg)

    # ---- who (worker thread)
    def _identify(self, uid: str, audio: np.ndarray, level: float) -> Dict[str, Any]:
        t0 = time.perf_counter()
        quiet = level < QUIET_DBFS
        emb = embed(audio)
        if emb is None:
            return {"who": None, "how": "unknown", "note": "no embedding"}
        saved = _saved_scores(emb)
        res = judge(emb, saved, quiet)
        res["quiet"] = quiet
        expected = self._expected(uid)
        res["expected"] = expected
        # two voices on one mic: windows that confidently disagree, or a whole-segment match that is not sure
        if res["how"] == "overlap":
            res["overlap"] = sorted(res["both"])
        elif res["how"] != "sure" or (expected and res["who"] not in (None, expected)):
            res["overlap"] = self._overlap(audio, saved)
        res["ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        self._tell(uid, emb, res)
        lab = res.get("label", "")
        res["heard_as"] = ("other" if expected and (lab.startswith("overlapping:") or lab.startswith("stranger:")
                                                     or (lab.startswith("person:") and lab != "person:" + expected))
                           else "owner" if lab == "expected" else None)
        if res.get("stranger") and not res.get("overlap") and not quiet:
            self._keep_audio("voice %d" % res["stranger"], audio)
        return res

    def _overlap(self, audio: np.ndarray, saved) -> Optional[List[str]]:
        names = []
        for _t, w in windows(audio):
            e = embed(w)
            if e is None:
                continue
            j = judge(e, saved, False)
            names.append(j["who"] if j["how"] == "sure" else None)
        sure = [n for n in names if n]
        distinct = sorted(set(sure))
        if len(distinct) >= 2:
            return distinct
        return None

    def _stranger(self, uid: str, emb: np.ndarray) -> Tuple[Dict[str, Any], bool]:
        with self._lock:
            best, sim = None, -1.0
            for s in self._strangers:
                c = _cos(s["centroid"], emb)
                if c > sim:
                    best, sim = s, c
            if best is not None and sim >= STRANGER_SAME:
                best["centroid"] = (best["centroid"] * best["count"] + emb) / (best["count"] + 1)
                best["count"] += 1
                best["uids"].add(uid)
                return best, False
            s = {"n": len(self._strangers) + 1, "centroid": emb.copy(), "count": 1, "uids": {uid}}
            self._strangers.append(s)
            return s, True

    def _tell(self, uid: str, emb: np.ndarray, res: Dict[str, Any]) -> None:
        """Sets res["label"] (stable key) and res["note"] (what rides on this line of the call; "" = nothing to say).
        Plain observations only: whose voice it seemed to be and how sure, never what to do about it."""
        who, how, expected = res.get("who"), res.get("how"), res.get("expected")
        quiet = "a quiet voice" if res.get("quiet") else "a voice"
        res["note"] = ""
        if res.get("overlap"):
            sure = res.get("how") != "overlap"
            res["label"] = "overlapping:" + "+".join(res["overlap"])
            res["note"] = ("overlapping voices: %s" if sure else "overlapping voices, maybe %s") % " and ".join(res["overlap"])
        elif how == "sure" and who == expected:
            res["label"] = "expected"
            self._arrive(who)
        elif how == "sure":
            res["label"] = "person:" + who
            res["note"] = "%s's voice" % who
            self._arrive(who)
        elif how == "maybe" and who == expected and self._seen.get(uid) == "expected":
            res["label"] = "expected"                  # a weak line from the voice already known on this mic
        elif how == "maybe":
            res["label"] = "maybe:" + who
            res["note"] = "%s, maybe %s" % (quiet, who)
        else:
            # nobody saved is close. Strangers live in memory for this call only.
            s, new = self._stranger(uid, emb)
            res["label"] = "stranger:%d" % s["n"]
            res["stranger"] = s["n"]
            if new:
                res["note"] = "%s I don't know (voice %d, new in this call)" % ("a quiet voice" if res.get("quiet") else "a voice", s["n"])
            elif res.get("quiet"):
                res["note"] = "a quiet voice I can't place (voice %d)" % s["n"]
            else:
                res["note"] = "a voice I don't know (voice %d)" % s["n"]
        if res["label"] != self._seen.get(uid) and res["note"]:
            self._log("[VOICE_ID] %s's mic: %s (score %.2f, runner %s, %s ms)" % (
                self._label(uid), res["note"], float(res.get("score") or 0.0), res.get("runner"), res.get("ms")))
        self._seen[uid] = res["label"]

    # ---- results for a transcript (STT thread)
    def result_for(self, uid: Any, start: float, wait_s: float = 0.3) -> Optional[Dict[str, Any]]:
        key = (str(uid), round(float(start), 3))
        with self._lock:
            fut = self._pending.pop(key, None)
        if fut is None:
            return None
        try:
            return fut.result(timeout=wait_s)
        except Exception:  # noqa: BLE001 -- late or failed: the words go on without it
            return None

    # ---- arrivals (greeting inputs are gathered app-side from her own books)
    def _arrive(self, who: Optional[str]) -> None:
        if not who or not greet_inputs_on():
            return
        with self._lock:
            if who in self._greeted:
                return
            self._greeted.add(who)
            self._arrivals.append(who)

    def arrival(self, uid: Any, person: Optional[str]) -> None:
        """An account whose person she knows joined the call (or was here when she joined)."""
        self._arrive(person)

    def take_arrivals(self) -> List[str]:
        """People who arrived (by account or by a sure voice) since the last turn; once per person per call."""
        with self._lock:
            out, self._arrivals = list(self._arrivals), []
        return out[:4]

    # ---- in-memory audio for a yes to "can I learn your voice?"
    def _keep_audio(self, voice: str, audio: np.ndarray) -> None:
        with self._lock:
            q = self._recent_audio.setdefault(voice, deque(maxlen=12))
            q.append(audio.copy())

    def wav_for(self, voice: str, max_s: float = 25.0) -> Optional[bytes]:
        """In-memory 16-bit WAV of one unsaved voice ("voice N") from this call: only its clear, single-voice
        segments, newest last, at most max_s. None if under 3 s. Never written to disk here."""
        with self._lock:
            parts = list(self._recent_audio.get(str(voice)) or [])
        out, total = [], 0
        for a in reversed(parts):
            out.insert(0, a)
            total += a.size
            if total >= max_s * SR:
                break
        if total < 3 * SR:
            return None
        pcm = np.clip(np.concatenate(out)[: int(max_s * SR)], -1.0, 1.0)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((pcm * 32767.0).astype(np.int16).tobytes())
        return buf.getvalue()

    def close(self) -> None:
        """Call over: strangers, kept audio and pending work are forgotten."""
        self.closed = True
        with self._lock:
            self._strangers.clear()
            self._recent_audio.clear()
            self._pending.clear()
            self._percepts.clear()
            self._arrivals = []
        self._pool.shutdown(wait=False, cancel_futures=True)


# --------------------------------------------------------------------------- greeting inputs (what she knows; no words)
def _ago(ts: Any, now: float) -> str:
    try:
        s = max(0.0, now - float(ts))
    except (TypeError, ValueError):
        return ""
    if s < 3600:
        return "%d minutes ago" % (s // 60)
    if s < 86400:
        return "%d hours ago" % (s // 3600)
    return "%d days ago" % (s // 86400)


def greeting_inputs(name: str, now: Optional[float] = None) -> Dict[str, Any]:
    """What she knows of a person who just arrived: when they last talked, something of theirs still open, and her
    own feeling word for them. Facts only; the greeting itself is hers to write, or not."""
    now = time.time() if now is None else now
    out: Dict[str, Any] = {"who": name}
    try:
        import people  # noqa: PLC0415
        e = people._load().get(people.resolve(name)) or {}
        if e.get("last_spoke"):
            out["last_talked"] = _ago(e["last_spoke"], now)
        enc = [x for x in (e.get("encounters") or []) if isinstance(x, dict)]
        if enc:
            out["last_time_summary"] = str(enc[-1].get("summary") or "")[:200]
    except Exception:  # noqa: BLE001
        pass
    try:
        import threads  # noqa: PLC0415
        th = threads.pick(name, now)
        if th:
            out["still_open_from_them"] = threads.compose(th, now)[:260]
            out["thread_id"] = th["id"]
    except Exception:  # noqa: BLE001
        pass
    try:
        import person_feelings  # noqa: PLC0415
        w = person_feelings.summary_word(name, now)
        if w:
            out["my_feeling_word"] = w
    except Exception:  # noqa: BLE001
        pass
    return out
