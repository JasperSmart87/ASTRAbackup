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
Enrollment uses a confirmed, permitted recording from the local People
page. A visible face does not label room audio. Recognition compares only
permitted voices; uncertain speech remains unattributed.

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
# WAK-44 (Wren for Jasper, 3 Dec 2026), ASTRA_VOICES_ECAPA (default 1; 0 = Resemblyzer and voices.json, as before):
# voice prints are ECAPA-TDNN embeddings (192-d, astra_voice.voice_id, models/voice_id/ecapa_voxceleb.onnx) kept in
# voices_ecapa.json. The two stores never mix: a Resemblyzer centroid cannot be compared with an ECAPA one, so a
# person enrolled before this change is re-enrolled once (tools/voice_reenrol.py re-embeds their consented samples).
STATE_PATH_ECAPA = os.path.join(BASE, "voices_ecapa.json")
_LOCK = threading.RLock()


def ecapa_on() -> bool:
    return os.environ.get("ASTRA_VOICES_ECAPA", "1").strip().lower() not in ("0", "off", "no", "false")


def backend() -> str:
    """'ecapa' when switched on and its model loads; else 'resemblyzer' (the old encoder)."""
    if ecapa_on():
        try:
            from astra_voice import voice_id as _vid  # noqa: PLC0415
            if _vid.Models.ecapa() is not None:
                return "ecapa"
        except Exception as _e:  # noqa: BLE001
            print(f"[voices] ECAPA unavailable, using Resemblyzer: {_e}", flush=True)
    return "resemblyzer"


def _path(which: Optional[str] = None) -> str:
    # The ECAPA store sits beside STATE_PATH (so a test that moves STATE_PATH moves both).
    if (which or backend()) == "ecapa":
        return os.path.join(os.path.dirname(STATE_PATH), os.path.basename(STATE_PATH_ECAPA))
    return STATE_PATH


# Per-encoder match rule. ECAPA values were measured on the box (WAK-44 notes, LibriSpeech test-clean).
_RULES = {"resemblyzer": (0.68, 0.06, 0.75)}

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
    """A unit vector for one utterance (192-d ECAPA, or 256-d Resemblyzer with ASTRA_VOICES_ECAPA=0), or None. Never raises."""
    if backend() == "ecapa":
        try:
            from astra_voice import voice_id as _vid  # noqa: PLC0415
            return _vid.embed(np.asarray(wav, dtype=np.float32).reshape(-1))
        except Exception as _e:  # noqa: BLE001
            print(f"[voices] ECAPA embed failed: {_e}", flush=True)
            return None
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
def _load(which: Optional[str] = None) -> Dict[str, dict]:
    path = _path(which)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            raise ValueError('Voice state must contain a JSON object. Existing file was retained.')
        return d
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        raise ValueError(f'Voice state is unreadable. Restore a checked backup before writing: {path}') from _e


def _save(d: Dict[str, dict], which: Optional[str] = None) -> None:
    path = _path(which)
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
        os.replace(tmp, path)
    except OSError as _e:
        print(f"[voices] could not write {path}: {_e}", flush=True)
        raise


def store_for(which: str) -> Dict[str, dict]:
    """The saved prints of one encoder ('ecapa' or 'resemblyzer'); {} when unreadable or absent."""
    try:
        return _load(which)
    except ValueError:
        return {}


def forget(name: str) -> None:
    """Withdrawn consent: this person's prints go from BOTH stores (both read first; an unreadable one raises)."""
    with _LOCK:
        stores = [(which, _load(which)) for which in ("resemblyzer", "ecapa")]
        for which, d in stores:
            if d.pop(name, None) is not None:
                _save(d, which)


_MIGRATE = {"started": False}


def reenrol_from_samples(apply: bool = True, only_missing: bool = True) -> List[Tuple[str, int, int]]:
    """WAK-44: ECAPA prints from the voice samples people already consented to (People page recordings).
    Returns (name, usable samples, samples) per person with voice consent; writes only with apply=True and only
    the ECAPA store. Samples of people without voice consent are never read."""
    import person_memory  # noqa: PLC0415
    done = []
    have = set(_load("ecapa")) if only_missing else set()
    for entry in person_memory.list_profiles():
        name = entry.get("canonical_name") or entry.get("name")
        if not name or name in have or (entry.get("biometric_consent") or {}).get("voice") is not True:
            continue
        paths = [person_memory.MEDIA_ROOT / x["path"] for x in entry.get("voice_samples", []) if x.get("path")]
        paths = [x for x in paths if x.exists()]
        embs = []
        for x in paths:
            audio = wav_from_file(str(x))
            e = embed(audio) if audio is not None and audio.size >= SAMPLE_RATE * 2 else None
            if e is not None:
                embs.append(e)
        if apply and embs:
            with _LOCK:
                d = _load("ecapa")
                d.pop(name, None)
                _save(d, "ecapa")
            for e in embs:
                enroll(name, e)
        done.append((name, len(embs), len(paths)))
    return done


def _migrate_once() -> None:
    """ASTRA_VOICES_ECAPA_MIGRATE (default 1): once per process, in the background, give each consented person who has
    saved samples but no ECAPA print one, so the room mic keeps knowing them after the switch. 0 = only by hand."""
    if _MIGRATE["started"] or os.environ.get("ASTRA_VOICES_ECAPA_MIGRATE", "1").strip().lower() in ("0", "off", "no", "false"):
        return
    _MIGRATE["started"] = True
    def run():
        try:
            rows = reenrol_from_samples(apply=True, only_missing=True)
            for name, ok, n in rows:
                print(f"[voices] ECAPA re-enrol: {name} from {ok} of {n} consented sample(s)", flush=True)
        except Exception as _e:  # noqa: BLE001
            print(f"[voices] ECAPA re-enrol skipped: {type(_e).__name__}: {_e}", flush=True)
    threading.Thread(target=run, name="voices-ecapa-reenrol", daemon=True).start()


def _rule() -> Tuple[float, float, float]:
    if backend() == "ecapa":
        from astra_voice import voice_id as _vid  # noqa: PLC0415
        return _vid.SURE, _vid.MARGIN, _vid.SURE
    return _RULES["resemblyzer"]


def enroll(name: str, emb: np.ndarray) -> int:
    """Move this person's centroid toward one confirmed utterance.

    A running mean, so the voice I know is the average of every time
    they have supplied a confirmed recording -- not the last time.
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


def identify(emb: np.ndarray, allowed_names=None) -> Tuple[Optional[str], float]:
    """Nearest enrolled voice, or (None, best) when nobody is close enough.

    Requires both an absolute similarity and a margin over the runner-up:
    without the margin, a stranger lands on whoever is nearest, and a
    house with two known voices would rather say 'someone' than say the
    wrong name.
    """
    if emb is None:
        return None, 0.0
    if len(emb) == 192:
        _migrate_once()   # WAK-44: people enrolled before ECAPA get their print from their saved samples
    d = _load()
    scores: List[Tuple[float, str]] = []
    for name, e in d.items():
        if allowed_names is not None and name not in allowed_names:
            continue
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
    min_sim, min_margin, _adopt = _rule()
    if best >= min_sim and (best - runner) >= min_margin:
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
    """Recognize an enrolled, consenting speaker; a visible face is context only.

    Enrollment is explicit through person_memory, never inferred from presence.
    A TV or off-camera person must not teach the visible person's voice.
    """
    try:
        import person_memory
        wav = wav_from_file(wav_path)
        if wav is None:
            return None, "voice sample unavailable"
        emb = embed(wav)
        if emb is None:
            return None, "voice encoding unavailable"
        allowed = {p["canonical_name"] for p in person_memory.list_profiles()
                   if p.get("biometric_consent", {}).get("voice") is True}
        who, score = identify(emb, allowed_names=allowed)
        if who and person_memory.permitted(who, "voice"):
            _teach_tone(wav, who)
            return who, f"by voice ({score:.2f})"
        return None, f"unfamiliar or unconfirmed voice (closest {score:.2f})"
    except Exception as error:
        print(f"[voices] recognition unavailable: {error}", flush=True)
        return None, "voice recognition unavailable"
