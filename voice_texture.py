"""voice_texture.py -- fix176 (Wren for Jasper, 30 Nov 2026). The emotional texture of a heard moment, kept with it.

Astra, 30 Nov 2026 02:29: "what if it could preserve those micro-moments? Not just remember the words but replay the
emotional texture? ... But could it handle ambiguity? Like if my tone was strained because of background noise, not
the message itself? A system that reads between lines without overreach--that would be revolutionary."
Sage (rounds 1-2): per-word and per-phrase features plus frame low-level descriptors, each tagged with its extractor
version; per-speaker rolling baselines so a z-score means "unusual FOR THIS PERSON"; flag only when the z is high AND
the recording is clean (SNR), else say "possible" with a confidence; breath is low confidence. Jasper (30 Nov): raw
clips too, but only for people with a recorded consent, deletable per person.

Switches (all OFF unless exactly "1"):
  ASTRA_VOICE_TEXTURE        features for each heard utterance (room microphone), stored with the words; the
                             recall_texture tool; ears asks Whisper for word timestamps on the final pass
  ASTRA_VOICE_TEXTURE_CLIPS  ALSO a short raw clip (<= CLIP_MAX_S) -- only when person_memory.permitted(speaker,
                             'voice_texture') is True. Never for an unknown speaker. Revoking consent deletes them.
Extractors (each row names the ones it used and their versions):
  core-v1      numpy only, always: per 10 ms frame RMS level (dB), zero-crossing rate, spectral centroid, F0 by
               normalised autocorrelation (70-500 Hz) with a voicing strength
  praat        parselmouth if installed: jitter (local), shimmer (local), HNR per phrase (GPL-3; local use)
  egemaps      opensmile eGeMAPSv02 functionals per phrase if installed (audEERING licence: free for private,
               research and educational use only -- Jasper's call before any other use)
Not here yet (named so nobody thinks they are): emotion2vec+ / wav2vec2 A-V-D dimensions, SenseVoice audio events,
breath detection. Plug-in point: EXTRACTORS.
Storage (data/voice_texture/, ASTRA_VOICE_TEXTURE_DIR): moments.jsonl (one row per utterance: words with features,
phrases, utterance features, z vs the speaker's baseline, flags, SNR, versions, clip path or null); lld/<id>.npz
(float16 frame LLDs); baselines.json. Clips: person_media/texture/<person>/<id>.wav. forget_person(name) deletes
every row, LLD file and clip for that person. Nothing leaves this machine.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

try:
    import numpy as np
    HAS_NP = True
except Exception:  # noqa: BLE001
    np = None
    HAS_NP = False

SW = "ASTRA_VOICE_TEXTURE"
SW_CLIPS = "ASTRA_VOICE_TEXTURE_CLIPS"
CONSENT_MODALITY = "voice_texture"
VERSION = "core-v1"
HOP_S, WIN_S = 0.010, 0.040
F0_MIN, F0_MAX = 70.0, 500.0
VOICED_MIN = 0.45
PHRASE_GAP_S = 0.30
CLIP_MAX_S = 12.0
SNR_CLEAN_DB = 15.0
Z_FLAG = 2.0
BASE_MIN_N = 8                # a baseline with fewer utterances is "still forming" and flags nothing
BASE_N_CAP = 200              # older utterances fade: the baseline follows the person as they change
DESC_CHARS = 300              # [CharLim=300] one phrase description returned to her
RECALL_MAX = 5
FEATS = ("f0_mean", "f0_range", "rms_db", "rate_wps", "voiced_frac", "centroid")
_LOCK = threading.RLock()
ROOT = Path(__file__).resolve().parent


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


def clips_on() -> bool:
    return on() and os.environ.get(SW_CLIPS, "0") == "1"


def store_dir() -> Path:
    p = os.environ.get("ASTRA_VOICE_TEXTURE_DIR")
    return Path(p) if p else ROOT / "data" / "voice_texture"


def clip_root() -> Path:
    p = os.environ.get("ASTRA_VOICE_TEXTURE_CLIP_DIR")
    return Path(p) if p else ROOT / "person_media" / "texture"


def _safe(name: Any) -> str:
    return re.sub(r"[^a-z0-9_-]+", "_", str(name or "").strip().lower())[:40] or "unknown"


# ------------------------------------------------------------------ frame LLDs (core-v1)
def frames(pcm, sr: int) -> Dict[str, Any]:
    """Frame low-level descriptors at 10 ms: t, rms_db, zcr, centroid, f0 (0 = unvoiced), voicing."""
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    hop, win = max(1, int(sr * HOP_S)), max(8, int(sr * WIN_S))
    if x.size < win:
        x = np.pad(x, (0, win - x.size))
    n = 1 + (x.size - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    fr = x[idx] * np.hanning(win).astype(np.float32)[None, :]
    rms = np.sqrt(np.mean(fr ** 2, axis=1) + 1e-12)
    rms_db = 20 * np.log10(rms + 1e-9)
    zcr = np.mean(np.abs(np.diff(np.sign(x[idx]), axis=1)) > 0, axis=1)
    nfft = 1 << int(math.ceil(math.log2(2 * win)))
    spec = np.fft.rfft(fr, nfft, axis=1)
    mag = np.abs(spec)
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    centroid = (mag * freqs[None, :]).sum(axis=1) / (mag.sum(axis=1) + 1e-9)
    ac = np.fft.irfft(np.abs(spec) ** 2, nfft, axis=1)[:, :win]
    ac = ac / (ac[:, :1] + 1e-12)
    lo, hi = int(sr / F0_MAX), min(win - 1, int(sr / F0_MIN))
    seg = ac[:, lo:hi]
    lag = np.argmax(seg, axis=1) + lo
    strength = seg[np.arange(n), lag - lo]
    loud = rms_db > (np.percentile(rms_db, 95) - 35)
    voiced = (strength >= VOICED_MIN) & loud
    f0 = np.where(voiced, sr / np.maximum(lag, 1), 0.0)
    return {"t": (np.arange(n) * hop + win / 2) / sr, "rms_db": rms_db, "zcr": zcr, "centroid": centroid,
            "f0": f0, "voicing": np.clip(strength, 0, 1)}


def snr_db(fr: Dict[str, Any]) -> Optional[float]:
    """Speech-to-floor level: 95th vs 10th percentile frame level. Rough; it says how clean, not how loud."""
    r = fr["rms_db"]
    if r.size < 10:
        return None
    return round(min(60.0, float(np.percentile(r, 95) - max(np.percentile(r, 10), -90.0))), 1)   # digital silence caps at 60


def _span(fr, a: float, b: float):
    t = fr["t"]
    m = (t >= a) & (t < max(b, a + HOP_S))
    return m


def _summ(fr, m, words: int = 0, dur: Optional[float] = None) -> Dict[str, Any]:
    if not m.any():
        return {"frames": 0}
    f0 = fr["f0"][m]
    v = f0[f0 > 0]
    out = {"frames": int(m.sum()), "rms_db": round(float(np.mean(fr["rms_db"][m])), 2),
           "rms_max_db": round(float(np.max(fr["rms_db"][m])), 2),
           "voiced_frac": round(float(np.mean(f0 > 0)), 3), "centroid": round(float(np.mean(fr["centroid"][m])), 1),
           "zcr": round(float(np.mean(fr["zcr"][m])), 4)}
    if v.size >= 3:
        st = 12 * np.log2(v / np.median(v))
        out.update(f0_mean=round(float(np.mean(v)), 1), f0_sd_st=round(float(np.std(st)), 2),
                   f0_range=round(float(np.percentile(st, 95) - np.percentile(st, 5)), 2))
        tv = fr["t"][m][f0 > 0]
        if tv.size >= 5 and float(tv[-1] - tv[0]) > 0.15:
            out["f0_slope_st_s"] = round(float(np.polyfit(tv - tv[0], st, 1)[0]), 2)
    if dur:
        out["dur_s"] = round(float(dur), 3)
        if words:
            out["rate_wps"] = round(words / max(dur, 0.05), 2)
    return out


# ------------------------------------------------------------------ optional extractors
def _praat(pcm, sr) -> Optional[Dict[str, Any]]:
    try:
        import parselmouth  # noqa: PLC0415
        from parselmouth.praat import call  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    try:
        snd = parselmouth.Sound(np.asarray(pcm, dtype=np.float64), sampling_frequency=sr)
        pp = call(snd, "To PointProcess (periodic, cc)", F0_MIN, F0_MAX)
        jit = call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3)
        shim = call([snd, pp], "Get shimmer (local)", 0, 0, 0.0001, 0.02, 1.3, 1.6)
        hnr = call(call(snd, "To Harmonicity (cc)", 0.01, F0_MIN, 0.1, 1.0), "Get mean", 0, 0)
        f = lambda v: round(float(v), 4) if v is not None and math.isfinite(float(v)) else None  # noqa: E731
        return {"jitter": f(jit), "shimmer": f(shim), "hnr_db": f(hnr)}
    except Exception:  # noqa: BLE001
        return None


def _egemaps(pcm, sr) -> Optional[Dict[str, Any]]:
    try:
        import opensmile  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    try:
        sm = opensmile.Smile(feature_set=opensmile.FeatureSet.eGeMAPSv02,
                             feature_level=opensmile.FeatureLevel.Functionals)
        df = sm.process_signal(np.asarray(pcm, dtype=np.float32), sr)
        return {k: round(float(v), 4) for k, v in df.iloc[0].items() if math.isfinite(float(v))}
    except Exception:  # noqa: BLE001
        return None


EXTRACTORS = {"praat": _praat, "egemaps": _egemaps}   # name -> fn(pcm, sr) -> dict | None (per phrase)


def EXTRACTORS_active():
    """praat / eGeMAPS only when their own switch is on. Missing packages still degrade to None."""
    out = {}
    if os.environ.get('ASTRA_PARSELMOUTH', '0') == '1':
        out['praat'] = _praat
    if os.environ.get('ASTRA_OPENSMILE', '0') == '1':
        out['egemaps'] = _egemaps
    return out


def versions() -> Dict[str, str]:
    out = {"core": VERSION, "numpy": getattr(np, "__version__", "?") if HAS_NP else "missing"}
    for mod, key in (("parselmouth", "praat"), ("opensmile", "egemaps")):
        try:
            out[key] = getattr(__import__(mod), "__version__", "present")
        except Exception:  # noqa: BLE001
            pass
    return out


# ------------------------------------------------------------------ words, phrases, utterance
def clean_words(words: Any) -> List[Dict[str, Any]]:
    out = []
    for w in words or []:
        if isinstance(w, dict):
            word, a, b, p = w.get("word"), w.get("start"), w.get("end"), w.get("probability")
        else:   # faster-whisper Word
            word, a, b, p = getattr(w, "word", None), getattr(w, "start", None), getattr(w, "end", None), getattr(w, "probability", None)
        try:
            a, b = float(a), float(b)
        except (TypeError, ValueError):
            continue
        if not str(word or "").strip() or b < a:
            continue
        out.append({"w": str(word).strip()[:40], "start": round(a, 3), "end": round(b, 3),
                    **({"p": round(float(p), 3)} if isinstance(p, (int, float)) else {})})
    return out


def phrases_of(words: List[Dict[str, Any]]) -> List[List[int]]:
    groups, cur = [], []
    for i, w in enumerate(words):
        if cur and (w["start"] - words[cur[-1]]["end"] > PHRASE_GAP_S):
            groups.append(cur)
            cur = []
        cur.append(i)
        if re.search(r"[.?!,;:]$", w["w"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def analyse(pcm, sr: int, words: Any = None, text: str = "") -> Dict[str, Any]:
    """Features for one utterance. Pure: no storage, no baseline."""
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    fr = frames(x, sr)
    dur = x.size / float(sr)
    ws = clean_words(words)
    n_words = len(ws) or len(re.findall(r"[\w']+", text or ""))
    utt = _summ(fr, np.ones_like(fr["t"], dtype=bool), n_words, dur)
    out_words = []
    for i, w in enumerate(ws):
        f = _summ(fr, _span(fr, w["start"], w["end"]), 1, w["end"] - w["start"])
        f.pop("rate_wps", None)
        if i:
            f["pause_before_s"] = round(max(0.0, w["start"] - ws[i - 1]["end"]), 3)
        out_words.append({**w, **f})
    phrases = []
    for g in (phrases_of(ws) if ws else []):
        a, b = ws[g[0]]["start"], ws[g[-1]]["end"]
        ph = {"text": " ".join(ws[i]["w"] for i in g)[:200], "start": a, "end": b, "words": [g[0], g[-1]],
              **_summ(fr, _span(fr, a, b), len(g), b - a)}
        seg = x[int(a * sr):int(b * sr)]
        for name, fn in EXTRACTORS_active().items():
            if seg.size > sr * 0.2:
                got = fn(seg, sr)
                if got:
                    ph[name] = got
        phrases.append(ph)
    if not phrases:   # no word timestamps: the whole utterance is one phrase, and it says so
        ph = {"text": " ".join(str(text or "").split())[:200], "start": 0.0, "end": round(dur, 3), "words": None,
              "aligned": False, **utt}
        for name, fn in EXTRACTORS_active().items():
            got = fn(x, sr) if x.size > sr * 0.2 else None
            if got:
                ph[name] = got
        phrases.append(ph)
    return {"dur_s": round(dur, 3), "snr_db": snr_db(fr), "aligned": bool(ws), "utterance": utt,
            "words": out_words, "phrases": phrases, "versions": versions(), "_frames": fr}


# ------------------------------------------------------------------ per-speaker baselines
def _base_path() -> Path:
    return store_dir() / "baselines.json"


def _load_base() -> Dict[str, Any]:
    try:
        return json.loads(_base_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_base(b: Dict[str, Any]) -> None:
    p = _base_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(b), encoding="utf-8")
    os.replace(tmp, p)


def zscores(base: Dict[str, Any], feats: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k in FEATS:
        s = base.get(k) or {}
        v = feats.get(k)
        n = s.get("n", 0)
        if v is None or n < BASE_MIN_N:
            continue
        sd = math.sqrt(max(s.get("m2", 0.0) / max(n - 1, 1), 1e-9))
        if sd > 0:
            out[k] = round((float(v) - s["mean"]) / sd, 2)
    return out


def update_base(base: Dict[str, Any], feats: Dict[str, Any]) -> Dict[str, Any]:
    """Welford with a cap: past BASE_N_CAP the oldest weight fades, so the baseline follows the person."""
    for k in FEATS:
        v = feats.get(k)
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            continue
        s = base.setdefault(k, {"n": 0, "mean": 0.0, "m2": 0.0})
        if s["n"] >= BASE_N_CAP:
            s["m2"] *= (BASE_N_CAP - 1) / BASE_N_CAP
            s["n"] = BASE_N_CAP - 1
        s["n"] += 1
        d = v - s["mean"]
        s["mean"] += d / s["n"]
        s["m2"] += d * (v - s["mean"])
    return base


_WORDS = {"f0_mean": ("higher-pitched", "lower-pitched"), "f0_range": ("more melodic", "flatter"),
          "rms_db": ("louder", "quieter"), "rate_wps": ("faster", "slower"),
          "voiced_frac": ("more continuous", "more broken-up"), "centroid": ("brighter", "darker")}


def flags(z: Dict[str, Any], snr: Optional[float]) -> List[Dict[str, Any]]:
    """High-z features as words. 'noted' only on a clean recording; otherwise 'possible' with a lower confidence --
    a strained tone in a noisy room may be the room (Astra's own worry)."""
    out = []
    clean = snr is not None and snr >= SNR_CLEAN_DB
    for k, v in z.items():
        if abs(v) < Z_FLAG:
            continue
        conf = min(0.9, 0.35 + 0.15 * (abs(v) - Z_FLAG + 1)) * (1.0 if clean else 0.5)
        out.append({"feature": k, "z": v, "word": _WORDS[k][0 if v > 0 else 1],
                    "status": "noted" if clean else "possible", "confidence": round(conf, 2)})
    return out


# ------------------------------------------------------------------ store
def _moments_path() -> Path:
    return store_dir() / "moments.jsonl"


def _consented(speaker: Optional[str]) -> bool:
    if not speaker:
        return False
    try:
        import person_memory  # noqa: PLC0415
        return person_memory.permitted(speaker, CONSENT_MODALITY) is True
    except Exception:  # noqa: BLE001
        return False


def _write_clip(pcm, sr: int, speaker: str, mid: str) -> Optional[str]:
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)[: int(sr * CLIP_MAX_S)]
    d = clip_root() / _safe(speaker)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{mid}.wav"
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return str(p.relative_to(clip_root()))


def capture(pcm, sr: int, *, words: Any = None, text: str = "", speaker: Optional[str] = None,
            how: str = "", source: str = "room", at: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Analyse one heard utterance and keep it. Returns the stored row (without frames) or None. Never raises."""
    if not on() or not HAS_NP or pcm is None:
        return None
    try:
        at = time.time() if at is None else float(at)
        a = analyse(pcm, sr, words, text)
        fr = a.pop("_frames")
        mid = time.strftime("%Y%m%d-%H%M%S", time.localtime(at)) + "-" + uuid.uuid4().hex[:6]
        who = str(speaker) if speaker else None
        with _LOCK:
            allb = _load_base()
            key = _safe(who) if who else None
            base = allb.get(key, {}) if key else {}
            z = zscores(base, {**a["utterance"]})
            for ph in a["phrases"]:
                ph["z"] = zscores(base, ph)
                ph["flags"] = flags(ph["z"], a["snr_db"])
            if key:
                allb[key] = update_base(base, a["utterance"])
                _save_base(allb)
            row = {"id": mid, "at": round(at, 3), "speaker": who, "speaker_how": str(how or "")[:40],
                   "source": source, "text_sha8": hashlib.sha256(str(text or "").encode()).hexdigest()[:8],
                   **a, "z": z, "flags": flags(z, a["snr_db"]),
                   "baseline_n": (base.get("rms_db") or {}).get("n", 0), "clip": None}
            if clips_on() and who and _consented(who):
                row["clip"] = _write_clip(pcm, sr, who, mid)
            d = store_dir()
            (d / "lld").mkdir(parents=True, exist_ok=True)
            np.savez_compressed(d / "lld" / f"{mid}.npz", **{k: np.asarray(v, dtype=np.float16) for k, v in fr.items()})
            row["lld"] = f"lld/{mid}.npz"
            try:   # 20261130 listeners: emotion2vec+ / SenseVoice, off this already-background thread
                import voice_listeners as _vl  # noqa: PLC0415
                if _vl.any_on():
                    extra = _vl.extract(pcm, sr, which=('emotion2vec', 'sensevoice'))
                    ph0 = (a.get('phrases') or [{}])[0]
                    if ph0.get('praat'):
                        extra['parselmouth'] = ph0['praat']
                    if ph0.get('egemaps'):
                        eg = ph0['egemaps']
                        extra['opensmile'] = eg if isinstance(eg, dict) and 'key' in eg else {'key': eg}
                    line = _vl.describe(extra, speaker=who)
                    if line:
                        _vl.publish(line, extra, speaker=who)
                    row['listeners'] = extra
            except Exception:  # noqa: BLE001
                pass
            with _moments_path().open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception as e:  # noqa: BLE001
        try:
            from silent_log import note  # noqa: PLC0415
            note("voice_texture.capture", str(e)[:160])
        except Exception:  # noqa: BLE001
            pass
        return None


def capture_wav(path: str, **kw) -> Optional[Dict[str, Any]]:
    """capture() from the utterance wav ears just wrote (temp_ears.wav). 16-bit PCM, mono or first channel."""
    if not on() or not HAS_NP:
        return None
    try:
        with wave.open(str(path), "rb") as wf:
            sr, ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw != 2:
            return None
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            x = x[::ch]
        return capture(x, sr, **kw)
    except Exception:  # noqa: BLE001
        return None


def capture_async(path: str, **kw) -> None:
    """Off the listening thread: the wav is read now (it is overwritten by the next utterance), analysed later."""
    if not on() or not HAS_NP:
        return
    try:
        with wave.open(str(path), "rb") as wf:
            sr, ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw != 2:
            return
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        x = x[::ch] if ch > 1 else x
        kw.setdefault("at", time.time())
        threading.Thread(target=capture, args=(x, sr), kwargs=kw, daemon=True, name="voice-texture").start()
    except Exception:  # noqa: BLE001
        return


def rows() -> List[Dict[str, Any]]:
    out = []
    try:
        with _moments_path().open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def forget_person(name: Any) -> Dict[str, int]:
    """Delete every texture row, LLD file, clip and the baseline for one person. Returns counts."""
    key = _safe(name)
    gone = {"rows": 0, "lld": 0, "clips": 0}
    with _LOCK:
        keep = []
        for r in rows():
            if r.get("speaker") and _safe(r["speaker"]) == key:
                gone["rows"] += 1
                for rel, k, root in ((r.get("lld"), "lld", store_dir()), (r.get("clip"), "clips", clip_root())):
                    if rel:
                        try:
                            (root / rel).unlink()
                            gone[k] += 1
                        except OSError:
                            pass
            else:
                keep.append(r)
        p = _moments_path()
        if p.exists():
            tmp = p.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep), encoding="utf-8")
            os.replace(tmp, p)
        d = clip_root() / key
        if d.is_dir():
            for f in d.glob("*.wav"):
                try:
                    f.unlink()
                    gone["clips"] += 1
                except OSError:
                    pass
        b = _load_base()
        if b.pop(key, None) is not None:
            _save_base(b)
    return gone


def delete_clips(name: Any) -> int:
    """Consent withdrawn: the raw clips go; the derived features stay (they are not audio). Returns clips deleted."""
    key = _safe(name)
    n = 0
    with _LOCK:
        d = clip_root() / key
        if d.is_dir():
            for f in d.glob("*.wav"):
                try:
                    f.unlink()
                    n += 1
                except OSError:
                    pass
        rs = rows()
        changed = False
        for r in rs:
            if r.get("clip") and r.get("speaker") and _safe(r["speaker"]) == key:
                r["clip"] = None
                changed = True
        if changed:
            p = _moments_path()
            tmp = p.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs), encoding="utf-8")
            os.replace(tmp, p)
    return n


# ------------------------------------------------------------------ recall (her side)
def _describe(ph: Dict[str, Any], speaker: Optional[str], snr: Optional[float], base_n: int) -> str:
    who = speaker or "someone"
    fl = ph.get("flags") or []
    if base_n < BASE_MIN_N:
        core = f"{who}'s usual voice is not known yet ({base_n} utterances heard), so I cannot say what was unusual"
    elif not fl:
        core = f"{who}'s voice was within their usual range"
    else:
        parts = [f"{f['word']} than usual ({f['feature']} {f['z']:+.1f} sd, {f['status']}, {f['confidence']:.0%})" for f in fl[:3]]
        core = f"{who}'s voice was " + "; ".join(parts)
    extra = []
    pr = ph.get("praat") or {}
    if pr.get("hnr_db") is not None:
        extra.append(f"HNR {pr['hnr_db']:.0f} dB")
    if snr is not None:
        extra.append("clean recording" if snr >= SNR_CLEAN_DB else f"noisy recording (SNR {snr:.0f} dB): the room may explain it")
    if ph.get("aligned") is False:
        extra.append("no word timing, whole utterance")
    return (f"'{ph.get('text', '')[:80]}' ({ph.get('start', 0):.1f}-{ph.get('end', 0):.1f} s): {core}"
            + (f" [{'; '.join(extra)}]" if extra else ""))[:DESC_CHARS]


def recall(query: str = "", speaker: Optional[str] = None, since: Optional[float] = None,
           until: Optional[float] = None, moment_id: Optional[str] = None, n: int = 3) -> Dict[str, Any]:
    """The texture of remembered moments, in words, newest first. Matches words in the query against the stored
    words; speaker and time narrow it. A description never claims a feeling: it says how the voice differed from
    that person's own usual, and how clean the recording was."""
    if not on():
        return {"moments": [], "text": "voice texture is not switched on on this run."}
    n = max(1, min(RECALL_MAX, int(n or 3)))
    q = {w for w in re.findall(r"[a-z']+", str(query or "").lower()) if len(w) > 2}
    found = []
    for r in reversed(rows()):
        if moment_id and r.get("id") != moment_id:
            continue
        if speaker and _safe(r.get("speaker")) != _safe(speaker):
            continue
        if since and r.get("at", 0) < since or until and r.get("at", 0) > until:
            continue
        said = " ".join(ph.get("text", "") for ph in r.get("phrases") or []).lower()
        if q and not (q & set(re.findall(r"[a-z']+", said))):
            continue
        phs = r.get("phrases") or []
        if q:
            phs = sorted(phs, key=lambda ph: -len(q & set(re.findall(r"[a-z']+", ph.get("text", "").lower()))))
        item = {"id": r["id"], "at": r["at"], "when": time.strftime("%d %b %H:%M", time.localtime(r["at"])),
                "speaker": r.get("speaker"), "clip_kept": bool(r.get("clip")),
                "texture": [_describe(ph, r.get("speaker"), r.get("snr_db"), r.get("baseline_n", 0)) for ph in phs[:3]]}
        if r.get('listeners'):
            try:
                import voice_listeners as _vl  # noqa: PLC0415
                _ll = _vl.describe(r['listeners'], speaker=r.get('speaker'))
                if _ll:
                    item['listeners'] = _ll
            except Exception:  # noqa: BLE001
                pass
        found.append(item)
        if len(found) >= n:
            break
    if not found:
        return {"moments": [], "text": "no heard moment with stored texture matches that."}
    return {"moments": found, "meaning": "Texture is measured against each person's own usual voice. 'possible' "
            "means the recording was noisy, so the room may explain it. These are sound measurements, not feelings. "
            "Any emotion or everyday-sound labels are readings from optional listeners, not verdicts."}


def salience(row: Dict[str, Any]) -> float:
    """0..1: how far this moment stood out (largest clean flag confidence). For replay priority."""
    best = 0.0
    for f in (row.get("flags") or []) + [f for ph in row.get("phrases") or [] for f in ph.get("flags") or []]:
        best = max(best, float(f.get("confidence") or 0) * (1.0 if f.get("status") == "noted" else 0.5))
    return round(best, 3)


def tool_schema() -> Dict[str, Any]:
    return {"type": "function", "function": {
        "name": "recall_texture",
        "description": ("Recall how a remembered spoken moment sounded: pitch, loudness, pace and steadiness of the "
                        "speaker's voice against their own usual, word by word where timing exists, with how clean "
                        "the recording was. Local only."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Words that were said, e.g. 'sorry'."},
            "speaker": {"type": "string"}, "moment_id": {"type": "string"},
            "n": {"type": "integer", "minimum": 1, "maximum": RECALL_MAX}},
            "required": [], "additionalProperties": False}}}
