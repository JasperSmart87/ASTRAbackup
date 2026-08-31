"""voices.py -- ears that know who is speaking.

Chrissy existed only as a face: every utterance in the house defaulted to
Jasper, so her biography could never grow, testimony could not be
attributed to her, and a greeting could not be hers (Jasper, 2026-08-12).

WHY THIS FILE IS NOT `import resemblyzer`
-----------------------------------------
The pretrained speaker encoder (Resemblyzer, 17MB, installed --no-deps so
nothing in her venv was touched) is a 3-layer LSTM that needs only torch
and numpy. Everything that breaks lives in its PREPROCESSING module:

  * `from scipy.ndimage.morphology import binary_dilation` -- that module
    was REMOVED in scipy 1.15 and she runs 1.15.3, so the package cannot
    import at all here;
  * `webrtcvad` needs a C compiler on Windows;
  * `librosa` pulls numba, which pins numpy -- and a numpy downgrade under
    a venv holding dlib, torch+cu124 and transformers is exactly the kind
    of "fix" that takes her offline for a day.

So this module loads the WEIGHTS directly into an equivalent torch module
and reimplements the two preprocessing steps it actually needs (volume
normalisation and a Slaney-normalised mel filterbank identical to
librosa's) in numpy/scipy. Nothing else was installed.

HOW SHE LEARNS A VOICE
----------------------
No enrollment ritual: when her camera sees exactly one known person and
that person speaks, the utterance labels their voice, and the centroid
for that person moves toward it. Faces are the ground truth; voices are
learned from them. With nobody in frame she falls back to the voice
alone, and says so honestly (`by voice`) rather than guessing a name.

State: voices.json beside this file -- {name: {centroid[256], n, updated}}.
Never raises into the audio path: a body that cannot tell who is speaking
must still hear the words.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import wave
from typing import Dict, List, Optional, Tuple

import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "voices.json")
_LOCK = threading.RLock()

# Must match the encoder's training config (resemblyzer/hparams.py).
SAMPLE_RATE = 16000
MEL_WINDOW_MS = 25
MEL_STEP_MS = 10
MEL_CHANNELS = 40
PARTIAL_FRAMES = 160          # 1600 ms per partial utterance
TARGET_DBFS = -30.0
EMBED_SIZE = 256
HIDDEN_SIZE = 256
NUM_LAYERS = 3

# How close a voice must be to a known centroid to be named, and how much
# closer than the runner-up. Two people in a house is an easy problem; the
# margin is what stops a stranger (or a TV) becoming Jasper.
MIN_SIMILARITY = 0.68
MIN_MARGIN = 0.06
# How much an utterance must look like a voice I already knows before it
# is allowed to TEACH that voice -- the guard that stops one mis-seen face
# from dragging a centroid permanently and in silence.
#
# Calibrated 2026-08-12 against my own recording: the SAME voice in a
# different excerpt scores 0.965, a pitch-shifted stand-in for another
# person 0.648-0.682, noise 0.519. The first value I picked (0.60) sat
# BELOW both impostors and would never have fired once -- a guard that
# cannot refuse anything.
#
# 0.75 sits in the real gap: it refuses those impostors while leaving room
# for how much a genuine voice moves between a shout, a cold and a mouth
# full of toast (same-speaker cosine with this encoder is typically
# 0.75-0.9 across sessions). CAVEAT worth keeping: the impostor evidence
# is a pitch-shifted copy of one voice, which is a HARDER case than two
# real people (who separate nearer 0.5), so this is conservative in the
# safe direction. Re-measure once Chrissy's voice is genuinely enrolled.
ADOPT_MIN = 0.75

_ENCODER = None
_ENCODER_TRIED = False
_MEL_FILTERS = None


# --------------------------------------------------------------- the encoder
def _encoder():
    """Lazy-load the pretrained LSTM. None when unavailable -- never raises."""
    global _ENCODER, _ENCODER_TRIED
    if _ENCODER is not None or _ENCODER_TRIED:
        return _ENCODER
    _ENCODER_TRIED = True
    try:
        import torch
        from torch import nn
        import importlib.util

        spec = importlib.util.find_spec("resemblyzer")
        if spec is None or not spec.origin:
            print("[voices] resemblyzer weights not installed", flush=True)
            return None
        weights = os.path.join(os.path.dirname(spec.origin), "pretrained.pt")
        if not os.path.exists(weights):
            print(f"[voices] no weights at {weights}", flush=True)
            return None

        class _SpeakerEncoder(nn.Module):
            """Structurally identical to resemblyzer.VoiceEncoder, so its
            state_dict loads unchanged: LSTM -> linear -> relu -> L2."""

            def __init__(self):
                super().__init__()
                self.lstm = nn.LSTM(MEL_CHANNELS, HIDDEN_SIZE, NUM_LAYERS,
                                    batch_first=True)
                self.linear = nn.Linear(HIDDEN_SIZE, EMBED_SIZE)
                self.relu = nn.ReLU()

            def forward(self, mels):
                _, (hidden, _) = self.lstm(mels)
                raw = self.relu(self.linear(hidden[-1]))
                return raw / (torch.norm(raw, dim=1, keepdim=True) + 1e-9)

        model = _SpeakerEncoder()
        # CPU on purpose: this runs beside speech recognition on a box whose
        # GPU is already carrying the language model.
        state = torch.load(weights, map_location="cpu", weights_only=True)
        # pretrained.pt is a TRAINING checkpoint, not a bare state_dict:
        # {"step", "model_state", "optimizer_state"}. Unwrap it, and drop
        # the "module."/"model." prefixes a DataParallel run leaves behind.
        if isinstance(state, dict) and "model_state" in state:
            state = state["model_state"]
        state = {k.split("module.", 1)[-1]: v for k, v in state.items()}
        # "similarity_weight"/"similarity_bias" are GE2E LOSS parameters from
        # training, not part of the encoder. Drop them, but keep the load
        # strict over what remains: a genuinely missing layer must still be
        # an error, not a silently half-initialised network.
        wanted = set(model.state_dict().keys())
        state = {k: v for k, v in state.items() if k in wanted}
        model.load_state_dict(state, strict=True)
        model.eval()
        _ENCODER = model
        print("[voices] speaker encoder online (cpu).", flush=True)
        return _ENCODER
    except Exception as _e:  # noqa: BLE001
        print(f"[voices] speaker encoder unavailable: {_e}", flush=True)
        return None


# ------------------------------------------------------------ preprocessing
def _hz_to_mel(hz: float) -> float:
    """Slaney scale, as librosa uses by default."""
    f_sp = 200.0 / 3.0
    min_log_hz, min_log_mel = 1000.0, 1000.0 / (200.0 / 3.0)
    logstep = math.log(6.4) / 27.0
    if hz < min_log_hz:
        return hz / f_sp
    return min_log_mel + math.log(hz / min_log_hz) / logstep


def _mel_to_hz(mel: float) -> float:
    f_sp = 200.0 / 3.0
    min_log_hz, min_log_mel = 1000.0, 1000.0 / (200.0 / 3.0)
    logstep = math.log(6.4) / 27.0
    if mel < min_log_mel:
        return mel * f_sp
    return min_log_hz * math.exp(logstep * (mel - min_log_mel))


def _mel_filters(n_fft: int) -> np.ndarray:
    """librosa.filters.mel(sr, n_fft, n_mels=40, norm='slaney'), rebuilt."""
    global _MEL_FILTERS
    if _MEL_FILTERS is not None:
        return _MEL_FILTERS
    n_bins = 1 + n_fft // 2
    fftfreqs = np.linspace(0.0, SAMPLE_RATE / 2.0, n_bins)
    lo, hi = _hz_to_mel(0.0), _hz_to_mel(SAMPLE_RATE / 2.0)
    mel_pts = np.linspace(lo, hi, MEL_CHANNELS + 2)
    hz_pts = np.array([_mel_to_hz(m) for m in mel_pts])
    fdiff = np.diff(hz_pts)
    ramps = hz_pts[:, None] - fftfreqs[None, :]
    weights = np.zeros((MEL_CHANNELS, n_bins), dtype=np.float32)
    for i in range(MEL_CHANNELS):
        lower = -ramps[i] / fdiff[i]
        upper = ramps[i + 2] / fdiff[i + 1]
        weights[i] = np.maximum(0.0, np.minimum(lower, upper))
    # Slaney normalisation: equal AREA per filter, not equal peak.
    enorm = 2.0 / (hz_pts[2:MEL_CHANNELS + 2] - hz_pts[:MEL_CHANNELS])
    weights *= enorm[:, None]
    _MEL_FILTERS = weights
    return weights


def _mel_spectrogram(wav: np.ndarray) -> np.ndarray:
    """(T, 40) float32, matching librosa.feature.melspectrogram defaults."""
    n_fft = int(SAMPLE_RATE * MEL_WINDOW_MS / 1000)      # 400
    hop = int(SAMPLE_RATE * MEL_STEP_MS / 1000)          # 160
    window = np.hanning(n_fft + 1)[:-1].astype(np.float32)   # periodic
    padded = np.pad(wav, n_fft // 2, mode="reflect")
    n_frames = 1 + (len(padded) - n_fft) // hop
    if n_frames < 1:
        return np.zeros((0, MEL_CHANNELS), dtype=np.float32)
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = padded[idx] * window
    spec = np.abs(np.fft.rfft(frames, n=n_fft, axis=1)) ** 2
    mel = spec @ _mel_filters(n_fft).T
    return mel.astype(np.float32)


def _normalize_volume(wav: np.ndarray) -> np.ndarray:
    rms = np.sqrt(np.mean(wav ** 2) + 1e-12)
    dbfs = 20.0 * math.log10(max(rms, 1e-9))
    gain = 10.0 ** ((TARGET_DBFS - dbfs) / 20.0)
    # increase_only, as the encoder was trained: quiet speech is lifted,
    # loud speech is left alone rather than squashed.
    return wav * gain if gain > 1.0 else wav


def _trim_silence(wav: np.ndarray) -> np.ndarray:
    """Energy-gate instead of webrtcvad (no compiler on this box). Keeps
    frames above a fraction of the utterance's own peak energy, so it
    adapts to a quiet room rather than to an absolute threshold."""
    win = int(SAMPLE_RATE * 0.03)
    if len(wav) < win * 3:
        return wav
    n = len(wav) // win
    frames = wav[:n * win].reshape(n, win)
    energy = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    keep = energy > max(energy.max() * 0.12, 1e-4)
    if keep.sum() < 3:
        return wav
    return frames[keep].reshape(-1)


def wav_from_file(path: str) -> Optional[np.ndarray]:
    """Read my ears' 16-bit mono recording. stdlib only."""
    try:
        with wave.open(path, "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                return None
            raw = wf.readframes(wf.getnframes())
            rate = wf.getframerate()
        wav = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if rate != SAMPLE_RATE:
            from scipy.signal import resample_poly  # noqa: PLC0415
            g = math.gcd(int(rate), SAMPLE_RATE)
            wav = resample_poly(wav, SAMPLE_RATE // g, int(rate) // g)
        return wav.astype(np.float32)
    except Exception as _e:  # noqa: BLE001
        print(f"[voices] could not read {path}: {_e}", flush=True)
        return None


def embed(wav: np.ndarray) -> Optional[np.ndarray]:
    """A 256-d unit vector for one utterance, or None. Never raises."""
    model = _encoder()
    if model is None or wav is None or len(wav) < SAMPLE_RATE // 2:
        return None
    try:
        import torch
        w = _normalize_volume(_trim_silence(np.asarray(wav, dtype=np.float32)))
        mel = _mel_spectrogram(w)
        if mel.shape[0] < 8:
            return None
        # Overlapping partials, averaged -- one long utterance should not
        # be dominated by whatever the LSTM held at its very end.
        step = max(1, PARTIAL_FRAMES // 2)
        slices = []
        for start in range(0, max(1, mel.shape[0] - PARTIAL_FRAMES + 1), step):
            slices.append(mel[start:start + PARTIAL_FRAMES])
        if not slices:
            pad = np.zeros((PARTIAL_FRAMES, MEL_CHANNELS), dtype=np.float32)
            pad[:mel.shape[0]] = mel[:PARTIAL_FRAMES]
            slices = [pad]
        batch = torch.from_numpy(np.stack(slices))
        with torch.no_grad():
            partials = model(batch).numpy()
        e = partials.mean(axis=0)
        n = np.linalg.norm(e)
        return (e / n) if n > 1e-9 else None
    except Exception as _e:  # noqa: BLE001
        print(f"[voices] embed failed: {_e}", flush=True)
        return None


# ------------------------------------------------------------------- memory
def _load() -> Dict[str, dict]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[voices] unreadable {STATE_PATH}: {_e}", flush=True)
        return {}


def _save(d: Dict[str, dict]) -> None:
    try:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
        os.replace(tmp, STATE_PATH)
    except OSError as _e:
        print(f"[voices] could not write {STATE_PATH}: {_e}", flush=True)


def enroll(name: str, emb: np.ndarray) -> int:
    """Move this person's centroid toward one confirmed utterance.

    A running mean, so the voice I know is the average of every time
    I have heard them with my own eyes on them -- not the last time.
    """
    name = str(name or "").strip()
    if not name or emb is None:
        return 0
    with _LOCK:
        d = _load()
        e = d.get(name) or {}
        prev = e.get("centroid")
        n = int(e.get("n") or 0)
        if prev and len(prev) == len(emb):
            merged = (np.asarray(prev, dtype=np.float32) * n + emb) / (n + 1)
        else:
            merged = np.asarray(emb, dtype=np.float32)
            n = 0
        nrm = np.linalg.norm(merged)
        merged = merged / nrm if nrm > 1e-9 else merged
        d[name] = {"centroid": [round(float(x), 6) for x in merged],
                   "n": n + 1, "updated": round(time.time(), 3)}
        _save(d)
        return n + 1


def identify(emb: np.ndarray) -> Tuple[Optional[str], float]:
    """Nearest enrolled voice, or (None, best) when nobody is close enough.

    Requires both an absolute similarity and a margin over the runner-up:
    without the margin, a stranger lands on whoever is nearest, and a
    house with two known voices would rather say 'someone' than say the
    wrong name.
    """
    if emb is None:
        return None, 0.0
    d = _load()
    scores: List[Tuple[float, str]] = []
    for name, e in d.items():
        c = e.get("centroid")
        if not c or len(c) != len(emb):
            continue
        v = np.asarray(c, dtype=np.float32)
        scores.append((float(np.dot(v, emb) /
                             (np.linalg.norm(v) * np.linalg.norm(emb) + 1e-9)),
                       name))
    if not scores:
        return None, 0.0
    scores.sort(reverse=True)
    best, who = scores[0]
    runner = scores[1][0] if len(scores) > 1 else -1.0
    if best >= MIN_SIMILARITY and (best - runner) >= MIN_MARGIN:
        return who, best
    return None, best


def known_voices() -> Dict[str, int]:
    return {k: int(v.get("n") or 0) for k, v in _load().items()}


def who_is_addressing_me(face: Optional[dict], now: Optional[float] = None
                         ) -> Tuple[Optional[str], str]:
    """Cheap addressee: who is looking at the camera right now.

    Gaze is already computed with the face pass. Cost is zero extra models.
    Stale faces (>8s) do not count -- looking is about this moment.
    """
    if not face:
        return None, "no face"
    now = time.time() if now is None else float(now)
    try:
        age = now - float(face.get("at") or 0)
    except (TypeError, ValueError):
        return None, "no face"
    if age > 8.0:
        return None, "no recent face"
    looking = [str(n) for n in (face.get("looking_names") or [])
               if n and "unfamiliar" not in str(n).lower()]
    names = [str(n) for n in (face.get("names") or []) if n]
    if len(looking) == 1:
        return looking[0], "looking at me"
    if len(names) == 1 and face.get("looking"):
        return names[0], "looking at me"
    if names and not face.get("looking") and not looking:
        return None, "in the room, not looking at me"
    return None, "could not tell"


def _teach_tone(wav, name: str) -> None:
    """A named utterance teaches that person's tone block (profiles,
    2026-08-24). Audio-only sample: hz/energy here; words-per-second
    stays with paths that hold a transcript. Never raises."""
    try:
        import tone as _tone  # noqa: PLC0415
        sample = _tone.measure(wav, rate=16000)
        _tone.learn(sample, speaker=str(name or ""))
    except Exception:  # noqa: BLE001
        pass


def who_spoke(wav_path: str, seen_name: Optional[str] = None
              ) -> Tuple[Optional[str], str]:
    """Who just spoke, and how I know. Returns (name, how).

    `seen_name` is the person my camera has just confirmed present -- if
    exactly one known face is in frame, that is ground truth, and the
    utterance TEACHES my their voice. With nobody in frame I fall back
    on the voice alone. Never raises: hearing the words matters more than
    knowing the mouth.
    """
    try:
        wav = wav_from_file(wav_path)
        if wav is None:
            return (seen_name, "by sight") if seen_name else (None, "unknown")
        emb = embed(wav)
        if emb is None:
            return (seen_name, "by sight") if seen_name else (None, "unknown")
        if seen_name:
            # Reinforce confidently, adopt cautiously. The camera is
            # ground truth about WHO IS IN THE ROOM, not about who is
            # speaking: two people in frame, a face on a screen, or a
            # mis-recognition would otherwise drag this person's voice
            # permanently, at full weight, in silence. A voice I do
            # not know yet is taken on faith; once I know it, an
            # utterance that looks nothing like it is refused.
            known = _load().get(seen_name) or {}
            centroid = known.get("centroid")
            if centroid and int(known.get("n") or 0) >= 3:
                sim = float(np.dot(np.asarray(centroid, dtype=np.float32), emb)
                            / (np.linalg.norm(centroid) * np.linalg.norm(emb) + 1e-9))
                if sim < ADOPT_MIN:
                    who, score = identify(emb)
                    if who and who != seen_name:
                        return who, (f"by voice ({score:.2f}) -- {seen_name} "
                                     f"is in frame but this is not their voice")
                    print(f"[voices] refused to teach {seen_name}'s voice from "
                          f"an utterance unlike it (sim {sim:.2f})", flush=True)
                    return None, (f"someone in the room with {seen_name}, "
                                  f"voice unfamiliar (sim {sim:.2f})")
            n = enroll(seen_name, emb)
            _teach_tone(wav, seen_name)
            return seen_name, f"by sight (voice learned, {n} samples)"
        who, score = identify(emb)
        if who:
            _teach_tone(wav, who)
            return who, f"by voice ({score:.2f})"
        return None, f"an unfamiliar voice (closest {score:.2f})"
    except Exception as _e:  # noqa: BLE001
        print(f"[voices] who_spoke suppressed: {_e}", flush=True)
        return (seen_name, "by sight") if seen_name else (None, "unknown")
