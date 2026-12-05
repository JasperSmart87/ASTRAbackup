"""voice_listeners.py -- four optional listeners on audio Astra already hears.

Wren for Jasper, 30 Nov 2026. Earlier proposal (fix176 / PROGRESS_tower.md):
parselmouth and opensmile were already wired into voice_texture.py if installed;
emotion2vec+ and SenseVoice were named, not built, pending Jasper's OK.
Jasper approved all four at 21:26; Astra said yes to all four at 21:31 (UK time).

They are perception she can read, never decisions made for her. Each has its
own switch (OFF unless exactly "1"):

  ASTRA_PARSELMOUTH   Praat via parselmouth: pitch, intensity, jitter, shimmer, HNR
  ASTRA_OPENSMILE     eGeMAPSv02 functionals (audEERING: free for private, research
                      and educational use only)
  ASTRA_EMOTION2VEC   emotion2vec+ base: a reading of emotion in the speech, not a verdict
  ASTRA_SENSEVOICE    SenseVoice-small (sherpa-onnx int8, CPU): emotion + everyday events

One failure does not stop the others. Work runs off the listen thread and must
not add to voice-reply latency. Only room-mic or call audio she already receives
is analysed. No extra recording is started.

Model paths (defaults under models/listeners/; override with the env vars):
  ASTRA_SENSEVOICE_MODEL   model.int8.onnx
  ASTRA_SENSEVOICE_TOKENS  tokens.txt
  ASTRA_EMOTION2VEC_DIR    directory with a FunASR / official checkpoint
"""
from __future__ import annotations

import json
import re
import math
import os
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import numpy as np
    HAS_NP = True
except Exception:  # noqa: BLE001
    np = None
    HAS_NP = False

SW_PARSEL = "ASTRA_PARSELMOUTH"
SW_SMILE = "ASTRA_OPENSMILE"
SW_E2V = "ASTRA_EMOTION2VEC"
SW_SENSE = "ASTRA_SENSEVOICE"
ALL_SW = (SW_PARSEL, SW_SMILE, SW_E2V, SW_SENSE)
NAME_FOR = {
    SW_PARSEL: "parselmouth",
    SW_SMILE: "opensmile",
    SW_E2V: "emotion2vec",
    SW_SENSE: "sensevoice",
}
# Human labels used as readings, never as verdicts.
E2V_LABELS = (
    "angry", "disgusted", "fearful", "happy", "neutral",
    "other", "sad", "surprised", "unknown",
)
SENSE_EMOTION = {
    "HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "DISGUSTED", "SURPRISED",
}
SENSE_EVENT = {
    "SPEECH", "BGM", "APPLAUSE", "LAUGHTER", "CRY", "SNEEZE", "BREATH", "COUGH",
}
FACT_CHARS = 240          # [CharLim=240] one prompt line
FAST_BUDGET_S = 2.0       # parselmouth / opensmile may not exceed this
MODEL_BUDGET_S = 8.0      # a loaded model pass
LOAD_BUDGET_S = 60.0      # first load only, still off the listen thread
ROOT = Path(__file__).resolve().parent

_LOCK = threading.RLock()
_PUBLISH_LOCK = threading.Lock()
_FACT = None              # optional current-turn line (context manager)
_UNSHOWN: List[Dict[str, Any]] = []
_LAST: Optional[Dict[str, Any]] = None
_SENSE_REC = None
_SENSE_FAILED = False
_E2V_MODEL = None
_E2V_FAILED = False
_E2V_KIND = None          # "funasr" | "onnx"
_E2V_ONNX = None


def _flag(name: str) -> bool:
    return os.environ.get(name, "0") == "1"


def on(name: str) -> bool:
    return _flag(name)


def any_on() -> bool:
    return any(_flag(s) for s in ALL_SW)


def enabled_names() -> List[str]:
    return [NAME_FOR[s] for s in ALL_SW if _flag(s)]


def store_dir() -> Path:
    p = os.environ.get("ASTRA_LISTENERS_DIR")
    return Path(p) if p else ROOT / "models" / "listeners"


def sense_model_path() -> Path:
    p = os.environ.get("ASTRA_SENSEVOICE_MODEL")
    if p:
        return Path(p)
    return store_dir() / "sensevoice" / "model.int8.onnx"


def sense_tokens_path() -> Path:
    p = os.environ.get("ASTRA_SENSEVOICE_TOKENS")
    if p:
        return Path(p)
    return store_dir() / "sensevoice" / "tokens.txt"


def e2v_dir() -> Path:
    p = os.environ.get("ASTRA_EMOTION2VEC_DIR")
    return Path(p) if p else store_dir() / "emotion2vec"


def _norm_label(s: Any) -> str:
    """Strip SenseVoice <|tags|> and '中立/neutral' bilingual tokens to a short English word."""
    t = str(s or "").strip()
    t = re.sub(r"<\|([^|]+)\|>", r"\1", t).strip()
    if "/" in t:
        _left, right = t.split("/", 1)
        right = right.strip()
        if right and all(ord(c) < 128 for c in right):
            t = right
    return t.lower()


def _safe_float(v: Any, nd: int = 4) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    return round(x, nd)


def _resample(x, sr: int, want: int = 16000):
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if x.size == 0 or abs(int(sr) - want) <= 1:
        return x, want
    n = max(16, int(round(x.size * want / float(sr))))
    t = np.linspace(0.0, 1.0, n, endpoint=False)
    src = np.linspace(0.0, 1.0, x.size, endpoint=False)
    return np.interp(t, src, x).astype(np.float32), want


def _pcm16k(pcm, sr: int):
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak > 1.5:
        x = x / 32768.0
    return _resample(x, sr, 16000)


# ------------------------------------------------------------------ parselmouth
def _parselmouth(pcm, sr: int) -> Optional[Dict[str, Any]]:
    try:
        import parselmouth  # noqa: PLC0415
        from parselmouth.praat import call  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    try:
        snd = parselmouth.Sound(np.asarray(pcm, dtype=np.float64), sampling_frequency=sr)
        pitch = snd.to_pitch()
        f0 = pitch.selected_array["frequency"]
        f0 = f0[f0 > 0]
        intensity = snd.to_intensity()
        vals = [intensity.get_value(t) for t in intensity.xs()]
        vals = [v for v in vals if v is not None and math.isfinite(v)]
        pp = call(snd, "To PointProcess (periodic, cc)", 70.0, 500.0)
        jit = call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3)
        shim = call([snd, pp], "Get shimmer (local)", 0, 0, 0.0001, 0.02, 1.3, 1.6)
        hnr = call(call(snd, "To Harmonicity (cc)", 0.01, 70.0, 0.1, 1.0), "Get mean", 0, 0)
        out: Dict[str, Any] = {
            "jitter": _safe_float(jit),
            "shimmer": _safe_float(shim),
            "hnr_db": _safe_float(hnr, 2),
        }
        if f0.size >= 3:
            out["f0_mean_hz"] = _safe_float(float(np.mean(f0)), 1)
            out["f0_min_hz"] = _safe_float(float(np.min(f0)), 1)
            out["f0_max_hz"] = _safe_float(float(np.max(f0)), 1)
        if vals:
            out["intensity_db"] = _safe_float(float(np.mean(vals)), 2)
        return out
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ opensmile
_EGEMAPS_KEEP = (
    "F0semitoneFrom27.5Hz_sma3nz_amean",
    "F0semitoneFrom27.5Hz_sma3nz_stddevNorm",
    "loudness_sma3_amean",
    "loudness_sma3_stddevNorm",
    "jitterLocal_sma3nz_amean",
    "shimmerLocaldB_sma3nz_amean",
    "HNRdBACF_sma3nz_amean",
    "hammarbergIndexV_sma3nz_amean",
    "slopeV0-500_sma3nz_amean",
    "spectralFlux_sma3_amean",
    "VoicedSegmentsPerSec",
    "MeanVoicedSegmentLengthSec",
)


def _opensmile_worker_code() -> str:
    """Run in a fresh interpreter: opensmile's pyarrow dep can break onnxruntime
    if both are imported in the same process and pyarrow loads first."""
    return (
        "import json,sys,wave,numpy as np,opensmile\n"
        "path,sr_s=sys.argv[1],sys.argv[2]\n"
        "sr=int(sr_s)\n"
        "wf=wave.open(path,'rb')\n"
        "raw=wf.readframes(wf.getnframes()); ch,sw=wf.getnchannels(),wf.getsampwidth(); r=wf.getframerate(); wf.close()\n"
        "x=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768.0\n"
        "x=x[::ch] if ch>1 else x\n"
        "sm=opensmile.Smile(feature_set=opensmile.FeatureSet.eGeMAPSv02,feature_level=opensmile.FeatureLevel.Functionals)\n"
        "row=sm.process_signal(x,r).iloc[0]\n"
        "keep=sys.argv[3].split(',') if len(sys.argv)>3 else []\n"
        "key={}\n"
        "for k in keep:\n"
        "    if k in row.index:\n"
        "        try:\n"
        "            v=float(row[k])\n"
        "            if v==v and v!=float('inf') and v!=float('-inf'):\n"
        "                key[k]=round(v,4)\n"
        "        except Exception:\n"
        "            pass\n"
        "print(json.dumps({'n_functionals':int(len(row)),'key':key}))\n"
    )


def _opensmile(pcm, sr: int) -> Optional[Dict[str, Any]]:
    try:
        import opensmile  # noqa: PLC0415,F401  — availability check only
    except Exception:  # noqa: BLE001
        return None
    # Do not use opensmile in this process. Its pyarrow/pandas import can
    # prevent onnxruntime from loading (and she already uses onnxruntime).
    import subprocess, sys, tempfile
    from pathlib import Path as _P
    try:
        x = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if x.size < int(max(1, sr) * 0.2):
            return None
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as fh:
            tmp = fh.name
        try:
            with wave.open(tmp, 'wb') as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(int(sr))
                wf.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
            proc = subprocess.run(
                [sys.executable, '-c', _opensmile_worker_code(), tmp, str(int(sr)), ','.join(_EGEMAPS_KEEP)],
                capture_output=True, text=True, timeout=FAST_BUDGET_S + 8,
                cwd=str(_P(sys.executable).resolve().parent),
            )
            if proc.returncode != 0:
                return None
            line = (proc.stdout or '').strip().splitlines()[-1]
            got = json.loads(line)
            if not isinstance(got, dict):
                return None
            return got
        finally:
            try:
                _P(tmp).unlink()
            except OSError:
                pass
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ emotion2vec+
def _e2v_funasr():
    from funasr import AutoModel  # noqa: PLC0415
    # Official checkpoint. Prefer a local dir if the install already fetched it.
    local = e2v_dir()
    model_id = str(local) if (local / "model.pt").is_file() or (local / "configuration.json").is_file() else "iic/emotion2vec_plus_base"
    return AutoModel(model=model_id, device="cpu", disable_update=True), "funasr"


def _e2v_onnx():
    import onnxruntime as ort  # noqa: PLC0415
    d = e2v_dir()
    onnx = d / "emotion2vec_plus_base.onnx"
    head = d / "emotion2vec_head.json"
    if not onnx.is_file() or not head.is_file():
        return None, None
    sess = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
    hd = json.loads(head.read_text(encoding="utf-8"))
    return {"sess": sess, "head": hd}, "onnx"


def _load_e2v():
    global _E2V_MODEL, _E2V_FAILED, _E2V_KIND, _E2V_ONNX
    with _LOCK:
        if _E2V_MODEL is not None or _E2V_ONNX is not None or _E2V_FAILED:
            return
        try:
            model, kind = _e2v_funasr()
            _E2V_MODEL, _E2V_KIND = model, kind
            return
        except Exception:  # noqa: BLE001
            _E2V_MODEL = None
        try:
            bundle, kind = _e2v_onnx()
            if bundle is not None:
                _E2V_ONNX, _E2V_KIND = bundle, kind
                return
        except Exception:  # noqa: BLE001
            _E2V_ONNX = None
        _E2V_FAILED = True


def _softmax(x):
    z = np.asarray(x, dtype=np.float64)
    z = z - np.max(z)
    e = np.exp(z)
    return e / (e.sum() + 1e-12)


def _emotion_pack(labels: Sequence[str], scores: Sequence[float]) -> Dict[str, Any]:
    pairs = []
    for lab, sc in zip(labels, scores):
        v = _safe_float(sc, 3)
        if v is None:
            continue
        pairs.append((_norm_label(lab) or str(lab).lower(), v))
    if not pairs:
        return {}
    pairs.sort(key=lambda p: -p[1])
    top, conf = pairs[0]
    return {
        "label": top,
        "confidence": conf,
        "scores": {k: v for k, v in pairs},
        "reading": True,
        "not_a_verdict": True,
    }


def _emotion2vec(pcm, sr: int) -> Optional[Dict[str, Any]]:
    _load_e2v()
    x, rate = _pcm16k(pcm, sr)
    if x.size < int(rate * 0.25):
        return None
    if _E2V_MODEL is not None:
        try:
            res = _E2V_MODEL.generate(
                input=x, granularity="utterance", extract_embedding=False,
                disable_pbar=True,
            )
            rec = res[0] if isinstance(res, list) and res else res
            if not isinstance(rec, dict):
                return None
            labels = rec.get("labels") or rec.get("label") or E2V_LABELS
            scores = rec.get("scores") or rec.get("probs") or rec.get("prob")
            if isinstance(labels, str):
                labels = [labels]
            if scores is None and rec.get("text"):
                # some FunASR builds return the top label as text
                return _emotion_pack([str(rec.get("text"))], [1.0])
            if scores is None:
                return None
            return _emotion_pack(list(labels), list(scores))
        except Exception:  # noqa: BLE001
            return None
    if _E2V_ONNX is not None:
        try:
            sess = _E2V_ONNX["sess"]
            hd = _E2V_ONNX["head"]
            name = sess.get_inputs()[0].name
            feats = sess.run(None, {name: x.reshape(1, -1)})[0]
            pooled = np.mean(feats[0], axis=0)
            W = np.asarray(hd["weight"], dtype=np.float32)
            B = np.asarray(hd["bias"], dtype=np.float32)
            logits = W @ pooled + B
            labels = hd.get("labels") or list(E2V_LABELS)
            return _emotion_pack(labels, _softmax(logits))
        except Exception:  # noqa: BLE001
            return None
    return None


# ------------------------------------------------------------------ SenseVoice (sherpa-onnx, then existing FunASR wrapper)
def _load_sense():
    global _SENSE_REC, _SENSE_FAILED
    with _LOCK:
        if _SENSE_REC is not None or _SENSE_FAILED:
            return
        model, tokens = sense_model_path(), sense_tokens_path()
        if not model.is_file() or not tokens.is_file():
            _SENSE_FAILED = True
            return
        try:
            import sherpa_onnx  # noqa: PLC0415
            _SENSE_REC = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model),
                tokens=str(tokens),
                num_threads=2,
                use_itn=True,
                provider="cpu",
            )
            return
        except Exception:  # noqa: BLE001
            _SENSE_REC = None
            _SENSE_FAILED = True


def _sensevoice(pcm, sr: int) -> Optional[Dict[str, Any]]:
    x, rate = _pcm16k(pcm, sr)
    if x.size < int(rate * 0.25):
        return None
    _load_sense()
    if _SENSE_REC is not None:
        try:
            stream = _SENSE_REC.create_stream()
            stream.accept_waveform(rate, x)
            _SENSE_REC.decode_stream(stream)
            r = stream.result
            emotion = _norm_label(getattr(r, "emotion", "") or "")
            event = _norm_label(getattr(r, "event", "") or "")
            if event in ("speech", ""):
                event = ""
            text = str(getattr(r, "text", "") or "").strip()
            out: Dict[str, Any] = {"backend": "sherpa-onnx"}
            if emotion:
                out["emotion"] = emotion
                out["reading"] = True
                out["not_a_verdict"] = True
            if event:
                out["event"] = event
            if text:
                out["text"] = text[:200]
            return out or None
        except Exception:  # noqa: BLE001
            pass
    # FunASR fallback (the existing sense_voice wrapper), only when the switch is on.
    try:
        import sense_voice as sv  # noqa: PLC0415
        got = sv.decode(x, rate)
        if not got:
            return None
        out = {"backend": "funasr"}
        if got.get("emotion"):
            out["emotion"] = _norm_label(got["emotion"])
            out["reading"] = True
            out["not_a_verdict"] = True
        if got.get("event"):
            ev = _norm_label(got["event"])
            if ev and ev != "speech":
                out["event"] = ev
        return out or None
    except Exception:  # noqa: BLE001
        return None


EXTRACTORS = {
    "parselmouth": (SW_PARSEL, _parselmouth, FAST_BUDGET_S),
    "opensmile": (SW_SMILE, _opensmile, FAST_BUDGET_S),
    "emotion2vec": (SW_E2V, _emotion2vec, MODEL_BUDGET_S),
    "sensevoice": (SW_SENSE, _sensevoice, MODEL_BUDGET_S),
}


def versions() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for mod, key in (("parselmouth", "parselmouth"), ("opensmile", "opensmile"),
                     ("sherpa_onnx", "sherpa_onnx"), ("funasr", "funasr"),
                     ("onnxruntime", "onnxruntime")):
        try:
            out[key] = getattr(__import__(mod), "__version__", "present")
        except Exception:  # noqa: BLE001
            out[key] = "missing"
    out["switches"] = ",".join(enabled_names()) or "none"
    out["sense_model"] = "yes" if sense_model_path().is_file() else "no"
    out["e2v"] = _E2V_KIND or ("failed" if _E2V_FAILED else "unloaded")
    return out


def _run_one(fn, pcm, sr: int, budget: float) -> Tuple[Optional[Dict[str, Any]], Optional[str], float]:
    """Run fn in this thread with a soft time record. Never raises."""
    t0 = time.perf_counter()
    try:
        got = fn(pcm, sr)
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__ + ": " + str(e)[:120], time.perf_counter() - t0
    dt = time.perf_counter() - t0
    if dt > budget + 0.05:
        # still return what we got — the budget is a report, not a hard kill
        # (killing mid-native-call is unsafe). The listen thread never waits.
        pass
    return got, None, dt


def extract(pcm, sr: int, which: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Run every enabled listener (or the named subset). Never raises. Off the listen thread."""
    if not HAS_NP or pcm is None:
        return {"ok": False, "reason": "no-audio"}
    try:
        x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    except Exception:  # noqa: BLE001
        return {"ok": False, "reason": "bad-pcm"}
    if x.size < int(max(1, sr) * 0.2):
        return {"ok": False, "reason": "too-short"}
    want = set(which) if which else set(EXTRACTORS)
    results: Dict[str, Any] = {"ok": True, "versions": versions(), "ms": {}}
    for name, (sw, fn, budget) in EXTRACTORS.items():
        if name not in want:
            continue
        if not _flag(sw):
            results[name] = {"skipped": "off"}
            continue
        first_load = (
            (name == "sensevoice" and _SENSE_REC is None and not _SENSE_FAILED)
            or (name == "emotion2vec" and _E2V_MODEL is None and _E2V_ONNX is None and not _E2V_FAILED)
        )
        used = LOAD_BUDGET_S if first_load else budget
        got, err, dt = _run_one(fn, x, sr, used)
        results["ms"][name] = int(dt * 1000)
        if err:
            results[name] = {"error": err}
        elif got is None:
            results[name] = {"error": "unavailable"}
        else:
            results[name] = got
    return results


def describe(row: Dict[str, Any], speaker: Optional[str] = None) -> str:
    """One plain line she can read. Emotion is labelled as a reading, not a verdict. [CharLim=240]"""
    if not row or not row.get("ok"):
        return ""
    who = speaker or "someone"
    parts: List[str] = []
    pr = row.get("parselmouth") or {}
    if pr and "error" not in pr and "skipped" not in pr:
        bits = []
        if pr.get("f0_mean_hz") is not None:
            bits.append(f"pitch {pr['f0_mean_hz']:.0f} Hz")
        if pr.get("intensity_db") is not None:
            bits.append(f"loudness {pr['intensity_db']:.0f} dB")
        if pr.get("hnr_db") is not None:
            bits.append(f"HNR {pr['hnr_db']:.0f} dB")
        if bits:
            parts.append("voice: " + ", ".join(bits))
    sm = row.get("opensmile") or {}
    if sm and "error" not in sm and "skipped" not in sm:
        key = sm.get("key") or {}
        bits = []
        if key.get("loudness_sma3_amean") is not None:
            bits.append(f"eGeMAPS loudness {key['loudness_sma3_amean']:.2f}")
        if key.get("jitterLocal_sma3nz_amean") is not None:
            bits.append(f"jitter {key['jitterLocal_sma3nz_amean']:.4f}")
        if bits:
            parts.append("; ".join(bits))
    e2 = row.get("emotion2vec") or {}
    se = row.get("sensevoice") or {}
    e2_lab = e2.get("label") if isinstance(e2, dict) and "error" not in e2 and "skipped" not in e2 else None
    se_lab = se.get("emotion") if isinstance(se, dict) and "error" not in se and "skipped" not in se else None
    if e2_lab and se_lab and e2_lab != se_lab:
        c = e2.get("confidence")
        conf = f" ({c:.0%})" if isinstance(c, float) else ""
        parts.append(
            f"emotion readings (not verdicts) disagree: emotion2vec+ {e2_lab}{conf}, SenseVoice {se_lab}"
        )
    elif e2_lab:
        c = e2.get("confidence")
        conf = f" ({c:.0%})" if isinstance(c, float) else ""
        parts.append(f"a reading (not a verdict) of the emotion in the voice: {e2_lab}{conf}")
    elif se_lab:
        parts.append(f"a reading (not a verdict) of the emotion in the voice: {se_lab}")
    ev = se.get("event") if isinstance(se, dict) else None
    if ev:
        parts.append(f"everyday sound: {ev}")
    if not parts:
        return ""
    return (f"How {who}'s voice sounded (information only): " + "; ".join(parts))[:FACT_CHARS]


def publish(line: str, row: Optional[Dict[str, Any]] = None, *, speaker: Optional[str] = None) -> None:
    """Keep a line for her next prompt if this turn has already started thinking."""
    line = (line or "").strip()
    if not line:
        return
    with _PUBLISH_LOCK:
        global _LAST
        item = {"at": time.time(), "line": line, "speaker": speaker, "shown": False}
        if row is not None:
            item["row"] = {k: row[k] for k in row if k not in ("versions",)}
        _LAST = item
        _UNSHOWN.append(item)
        if len(_UNSHOWN) > 8:
            del _UNSHOWN[:-8]


def prompt_line() -> Optional[str]:
    """The line for this brain turn: a just-finished current one, or one left from the last utterance."""
    global _FACT
    if _FACT:
        return str(_FACT)[:FACT_CHARS]
    with _PUBLISH_LOCK:
        for item in _UNSHOWN:
            if not item.get("shown"):
                item["shown"] = True
                # If this is leftover from the previous utterance, say so.
                age = time.time() - float(item.get("at") or 0)
                line = item["line"]
                if age > 1.5 and not line.lower().startswith("from the previous"):
                    line = "From the previous utterance I heard: " + line
                    if line.startswith("From the previous utterance I heard: How "):
                        line = line.replace(
                            "From the previous utterance I heard: How ",
                            "From the previous utterance I heard, how ",
                            1,
                        )
                return line[:FACT_CHARS]
    return None


@contextmanager
def turn_fact(line: Optional[str]):
    global _FACT
    prev = _FACT
    _FACT = (line or "").strip()[:FACT_CHARS] or None
    try:
        yield
    finally:
        _FACT = prev


def last() -> Optional[Dict[str, Any]]:
    with _PUBLISH_LOCK:
        return dict(_LAST) if _LAST else None


def analyze(pcm, sr: int, *, speaker: Optional[str] = None, which: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Extract, describe, publish. For the texture thread or a standalone async job. Never raises."""
    try:
        row = extract(pcm, sr, which=which)
        line = describe(row, speaker=speaker)
        if line:
            publish(line, row, speaker=speaker)
        row["line"] = line
        return row
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": type(e).__name__ + ": " + str(e)[:120]}


def analyze_async(pcm, sr: int, **kw) -> None:
    if not any_on() or not HAS_NP or pcm is None:
        return
    x = np.array(pcm, dtype=np.float32, copy=True).reshape(-1)
    threading.Thread(
        target=analyze, args=(x, sr), kwargs=kw, daemon=True, name="voice-listeners",
    ).start()


def read_wav(path: str):
    with wave.open(str(path), "rb") as wf:
        sr, ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        return None, None
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x[::ch]
    return x, sr


def analyze_wav_async(path: str, **kw) -> None:
    """Read the wav now (it is overwritten by the next utterance), analyse later."""
    if not any_on() or not HAS_NP:
        return
    try:
        x, sr = read_wav(path)
        if x is None or sr is None:
            return
        analyze_async(x, sr, **kw)
    except Exception:  # noqa: BLE001
        return


def preload_async() -> None:
    """Warm model loads in the background after start, never on the listen thread."""
    if not (_flag(SW_E2V) or _flag(SW_SENSE)):
        return

    def _go():
        try:
            if _flag(SW_SENSE):
                _load_sense()
        except Exception:  # noqa: BLE001
            pass
        try:
            if _flag(SW_E2V):
                _load_e2v()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_go, daemon=True, name="voice-listeners-preload").start()
