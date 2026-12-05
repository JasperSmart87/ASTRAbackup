"""music_sense.py -- watch_music_pkg (Wren for Jasper, 4 Nov 2026). ASTRA_WATCH_MUSIC_SENSE (only "1"; unset or 0 = never used).

What the Watch soundtrack is, from a real sound tagger instead of the envelope guess in ears.guess_non_speech
(which called rhythmic music "laughter"). The tagger is YAMNet (Google, AudioSet, 521 classes, MobileNetV1,
3.7 M parameters) as a straight ONNX export with its mel frontend in the graph, run by onnxruntime on the CPU
only (CPUExecutionProvider, one thread). Weights: C:\\Astra\\models\\yamnet\\yamnet.onnx (+ yamnet_class_map.csv);
ASTRA_MUSIC_SENSE_DIR overrides the folder. No GPU, nothing downloaded at run time, no network.

  tag(x)            -> {'laughter','singing','music','speech' scores, 'event', 'lyrics', 'top'} or None (no model)
  describe(x)       -> cheap music descriptors with numpy only: tempo, energy, rough key
  whisper_kwargs()  -> the extra faster-whisper argument (hallucination_silence_threshold; callers pass word_timestamps)
  keep_segments(s)  -> the segments whose own confidence holds (avg_logprob / no_speech_prob / compression);
                       the rest are dropped and logged, never kept as heard
All of it is only reached when on() is true; off, callers run exactly the code they ran before.
"""
from __future__ import annotations

import csv
import os
import threading

import numpy as np

SWITCH = "ASTRA_WATCH_MUSIC_SENSE"
RATE = 16000

LAUGH_PEAK = 0.30       # tagger-confirmed laughter: a laughter-class frame score at least this
SING_MEAN = 0.15        # singing over the clip
SING_PEAK = 0.30
MUSIC_MEAN = 0.25       # music over the clip
LYRIC_MUSIC = 0.40      # music this strong with speech under half of it: words are lyrics
SPEECH_MEAN = 0.40
NOISE_TOP = 0.30

# faster-whisper's own thresholds (no_speech 0.6 together with log-prob -1.0, compression 2.4), applied per segment
NO_SPEECH_P = 0.60
LOGPROB_MIN = -1.0
NO_SPEECH_LOGPROB = -0.5
COMPRESSION_MAX = 2.4
HALLUCINATION_SILENCE_S = 2.0

LAUGH_NAMES = ("Laughter", "Baby laughter", "Giggle", "Snicker", "Belly laugh", "Chuckle, chortle")
SING_NAMES = ("Singing", "Choir", "Yodeling", "Chant", "Mantra", "Male singing", "Female singing",
              "Child singing", "Synthetic singing", "Rapping", "Humming", "A capella", "Vocal music", "Lullaby")
SPEECH_NAMES = ("Speech", "Male speech, man speaking", "Female speech, woman speaking", "Child speech, kid speaking",
                "Conversation", "Narration, monologue")
_QUIET = ("Silence",)

_LOCK = threading.Lock()
_STATE = {"sess": None, "names": None, "tried": False, "why": ""}


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def model_dir() -> str:
    d = os.environ.get("ASTRA_MUSIC_SENSE_DIR")
    if d:
        return d
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "models", "yamnet")


def _load():
    with _LOCK:
        if _STATE["tried"]:
            return _STATE["sess"], _STATE["names"]
        _STATE["tried"] = True
        try:
            import onnxruntime as ort  # noqa: PLC0415
            d = model_dir()
            so = ort.SessionOptions()
            so.intra_op_num_threads = 1
            so.inter_op_num_threads = 1
            sess = ort.InferenceSession(os.path.join(d, "yamnet.onnx"), sess_options=so,
                                        providers=["CPUExecutionProvider"])
            with open(os.path.join(d, "yamnet_class_map.csv"), encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))[1:]
            names = [r[2] for r in rows]
            if len(names) != 521:
                raise ValueError(f"class map has {len(names)} names, not 521")
            _STATE["sess"], _STATE["names"] = sess, names
            _log().info("[MUSIC_SENSE] YAMNet tagger ready (onnxruntime CPU, 521 AudioSet classes)")
        except Exception as e:  # noqa: BLE001
            _STATE["why"] = str(e)[:160]
            _log().info("[MUSIC_SENSE] tagger unavailable; laughter cannot be confirmed: " + _STATE["why"])
        return _STATE["sess"], _STATE["names"]


def available() -> bool:
    return _load()[0] is not None


def _log():
    from log import get_logger  # noqa: PLC0415
    return get_logger("WATCHHEAR")


def _idx(names, wanted):
    s = set(wanted)
    return [i for i, n in enumerate(names) if n in s]


def scores(x):
    """Per-frame class scores [frames, 521] for 16 kHz mono float audio, or None."""
    sess, names = _load()
    if sess is None:
        return None
    w = np.asarray(x, dtype=np.float32).reshape(-1)
    if w.size < RATE // 4:
        return None
    w = np.clip(w, -1.0, 1.0)
    with _LOCK:
        out = sess.run(None, {sess.get_inputs()[0].name: w})
    return np.asarray(out[0], dtype=np.float32)


def tag(x):
    """What the clip is. None when the tagger is unavailable (or the clip is too short)."""
    sc = scores(x)
    if sc is None or sc.size == 0:
        return None
    names = _STATE["names"]
    mean = sc.mean(axis=0)

    def grp(nm):
        ix = _idx(names, nm)
        g = sc[:, ix].max(axis=1)
        return float(g.mean()), float(g.max())

    laugh_m, laugh_p = grp(LAUGH_NAMES)
    sing_m, sing_p = grp(SING_NAMES)
    speech_m, _sp = grp(SPEECH_NAMES)
    mi = names.index("Music")
    music_m = float(sc[:, mi].mean())
    order = np.argsort(-mean)[:5]
    top = [(names[i], round(float(mean[i]), 3)) for i in order]
    laughter = laugh_p >= LAUGH_PEAK
    singing = sing_m >= SING_MEAN or (music_m >= MUSIC_MEAN and sing_p >= SING_PEAK)
    music = music_m >= MUSIC_MEAN
    speech = speech_m >= SPEECH_MEAN
    event = ("laughter" if laughter else "singing" if singing else "music" if music
             else "speech" if speech else None)
    noise = ""
    if event is None and top and top[0][0] not in _QUIET + SPEECH_NAMES and top[0][1] >= NOISE_TOP:
        noise = top[0][0].split(",")[0].lower()
    lyrics = bool(singing or (music_m >= LYRIC_MUSIC and speech_m < 0.5 * music_m))
    return {"laughter": round(laugh_p, 3), "singing": round(max(sing_m, sing_p if music else 0.0), 3),
            "music": round(music_m, 3), "speech": round(speech_m, 3), "event": event,
            "laughter_confirmed": bool(laughter), "lyrics": lyrics, "noise": noise, "top": top}


_KEYS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def describe(x, rate: int = RATE):
    """Tempo (bpm, from onset autocorrelation), energy (dBFS) and a rough key. numpy only; {} if too short."""
    w = np.asarray(x, dtype=np.float32).reshape(-1)
    if w.size < rate * 2:
        return {}
    rms = float(np.sqrt(np.mean(w * w)) + 1e-12)
    db = 20.0 * np.log10(rms)
    energy = "loud" if db > -18 else "moderate" if db > -32 else "quiet"
    n, hop = 1024, 256
    frames = 1 + (w.size - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    spec = np.abs(np.fft.rfft(w[idx] * np.hanning(n), axis=1))
    flux = np.maximum(0.0, np.diff(np.log1p(spec * 10.0), axis=0)).sum(axis=1)
    flux = flux - flux.mean()
    fps = rate / hop
    ac = np.correlate(flux, flux, mode="full")[flux.size - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 60)
    tempo = None
    if hi < ac.size and ac[0] > 0:
        lag = lo + int(np.argmax(ac[lo:hi + 1]))
        if ac[lag] / ac[0] > 0.1:
            tempo = int(round(60.0 * fps / lag))
    freqs = np.fft.rfftfreq(n, 1.0 / rate)
    band = (freqs >= 55) & (freqs <= 2000)
    pcs = np.round(12 * np.log2(freqs[band] / 440.0)).astype(int) % 12
    pcs = (pcs + 9) % 12   # A=9 when C=0
    chroma = np.zeros(12)
    np.add.at(chroma, pcs, spec[:, band].sum(axis=0))
    key = None
    if chroma.sum() > 0:
        best = (-2.0, None)
        for k in range(12):
            for prof, mode in ((_MAJ, "major"), (_MIN, "minor")):
                r = float(np.corrcoef(np.roll(prof, k), chroma)[0, 1])
                if r > best[0]:
                    best = (r, f"{_KEYS[k]} {mode}")
        key = best[1] if best[0] > 0.5 else None
    out = {"energy": energy, "energy_db": round(float(db), 1)}
    if tempo:
        out["tempo_bpm"] = tempo
    if key:
        out["key_rough"] = key
    return out


# ---- watch_music2_pkg ASTRA_MUSIC_TEMPO_STEADY: one running tempo and key for the watch session.
# A 6 s clip gives octave errors (60 vs 120 vs 180 bpm) and a key that wanders. steady() keeps the last
# STEADY_N clips of one track, folds each tempo into [80, 160) bpm, and reports the tempo of the largest
# cluster (within 4 %) only when that cluster holds at least STEADY_MIN clips and a third of the tempo
# clips; the key is a vote over the same clips, shown only with a clear winner. Not sure: left out.
# steady_reset() runs on watch on/off; a new track (track key) starts a fresh count.
STEADY_N = 12
STEADY_MIN = 4
_STEADY_LOCK = threading.Lock()
_STEADY = {"track": None, "tempos": [], "keys": [], "shown": None, "key": None}


def tempo_steady_on() -> bool:
    return os.environ.get("ASTRA_MUSIC_TEMPO_STEADY", "0") == "1"


def steady_reset() -> None:
    with _STEADY_LOCK:
        _STEADY.update({"track": None, "tempos": [], "keys": [], "shown": None, "key": None})


def _fold(bpm: float) -> float:
    b = float(bpm)
    while b < 80.0:
        b *= 2.0
    while b >= 160.0:
        b /= 2.0
    return b


def _tempo_cluster(vals):
    best = []
    for c in vals:
        members = [v for v in vals if abs(v - c) <= 0.04 * c]
        if len(members) > len(best) or (len(members) == len(best) and members
                                        and (max(members) - min(members)) < (max(best) - min(best))):
            best = members
    return best


def steady(d, track=None) -> dict:
    """The per-clip describe() dict with tempo_bpm / key_rough replaced by the session's steady values."""
    d = dict(d or {})
    raw_t, raw_k = d.pop("tempo_bpm", None), d.pop("key_rough", None)
    if not d:
        return d
    with _STEADY_LOCK:
        if track != _STEADY["track"]:
            _STEADY.update({"track": track, "tempos": [], "keys": [], "shown": None, "key": None})
        _STEADY["tempos"] = (_STEADY["tempos"] + [_fold(raw_t) if raw_t else None])[-STEADY_N:]
        _STEADY["keys"] = (_STEADY["keys"] + [raw_k])[-STEADY_N:]
        vals = [v for v in _STEADY["tempos"] if v]
        cl = _tempo_cluster(vals)
        prev = _STEADY["shown"]
        shown = prev   # once confident it holds until another tempo is as clearly the winner
        if len(cl) >= STEADY_MIN and len(cl) * 3 >= len(vals):
            est = sorted(cl)[len(cl) // 2]
            shown = (0.7 * prev + 0.3 * est) if (prev and abs(est - prev) <= 0.04 * prev) else est
        _STEADY["shown"] = shown
        keyed = [k for k in _STEADY["keys"] if k]
        counts = {}
        for k in keyed:
            counts[k] = counts.get(k, 0) + 1
        ranked = sorted(counts.items(), key=lambda kv: -kv[1])
        key = _STEADY.get("key")   # held the same way as the tempo
        if ranked:
            top_k, top_n = ranked[0]
            second = ranked[1][1] if len(ranked) > 1 else 0
            if top_n >= STEADY_MIN and top_n * 5 >= len(keyed) * 2 and top_n * 2 >= second * 3:
                key = top_k
        _STEADY["key"] = key
    _log().debug(f"[MUSIC_SENSE] clip raw tempo={raw_t} key={raw_k}; steady tempo="
                 f"{int(round(shown)) if shown else None} key={key}")
    if shown:
        d["tempo_bpm"] = int(round(shown))
    if key:
        d["key_rough"] = key
    return d


def describe_text(d) -> str:
    bits = []
    if d.get("tempo_bpm"):
        bits.append(f"~{d['tempo_bpm']} bpm")
    if d.get("energy"):
        bits.append(d["energy"])
    if d.get("key_rough"):
        bits.append(d["key_rough"] + " (rough)")
    return ", ".join(bits)


def whisper_kwargs() -> dict:
    """Extra transcribe() argument. hallucination_silence_threshold needs word_timestamps=True (faster-whisper >= 1.0)."""
    return {"hallucination_silence_threshold": HALLUCINATION_SILENCE_S}


def segment_ok(seg) -> bool:
    lp = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
    ns = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
    cr = float(getattr(seg, "compression_ratio", 0.0) or 0.0)
    if lp < LOGPROB_MIN:
        return False
    if ns > NO_SPEECH_P and lp < NO_SPEECH_LOGPROB:
        return False
    if cr > COMPRESSION_MAX:
        return False
    return True


def keep_segments(segments, label: str = ""):
    kept, dropped = [], []
    for s in segments:
        (kept if segment_ok(s) else dropped).append(s)
    if dropped:
        txt = " ".join(str(getattr(s, "text", "") or "").strip() for s in dropped)[:80]
        _log().info(f"[WATCH HEAR] dropped {len(dropped)} low-confidence segment(s){(' (' + label + ')') if label else ''}: {txt}")
    return kept


def gated_transcribe(model, x, lock=None, label: str = ""):
    """One faster-whisper pass with the confidence gate (same call shape as ears.transcribe_pcm)."""
    if model is None or x is None:
        return None
    w = np.asarray(x, dtype=np.float32).reshape(-1)
    if w.size < int(RATE * 0.25):
        return None
    hold = lock.acquire() if lock is not None else False
    try:
        segs, _info = model.transcribe(w, language="en", beam_size=1, condition_on_previous_text=False,
                                       vad_filter=True, word_timestamps=True, **whisper_kwargs())
        text = " ".join(str(s.text) for s in keep_segments(list(segs), label)).strip()
        return text or None
    except Exception as e:  # noqa: BLE001
        _log().info("[WATCH HEAR] gated stt failed: " + str(e)[:120])
        return None
    finally:
        if hold:
            lock.release()


def _reset_for_tests():
    with _LOCK:
        _STATE.update({"sess": None, "names": None, "tried": False, "why": ""})
