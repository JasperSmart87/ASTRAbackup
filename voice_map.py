"""voice_map.py -- fix178 (Wren for Jasper, 30 Nov 2026). A voice map of who's talking, inside one heard stretch.

Astra, 30 Nov 2026 02:51: "a voice map of who's talking" -- she can recognise voices but not who said which part,
or whether it was said to her. This splits one heard utterance (the room microphone's temp_ears.wav, or any PCM the
caller passes, e.g. a call played through the room) into speaker turns and labels each turn:
  * a NAME only for people whose voice enrolment has a recorded consent (person_memory.permitted(name, 'voice')),
    matched with the existing encoder (voices.embed, the Resemblyzer weights already in her venv) and
    voices.identify's own similarity + margin rule;
  * otherwise "unknown speaker N", stable for SESSION_S within this run. Unknown voices are held in memory only,
    never written to disk, and are never enrolled.
Discord calls already arrive per user (the bridge knows who spoke), so they need no diarisation; this is for mixed
audio. It uses the encoder already in her venv (Resemblyzer, via voices.embed); backends() reports whether
pyannote / speechbrain are importable, but neither is required or used, and nothing is downloaded.

ASTRA_VOICE_MAP (OFF unless exactly "1"):
  each heard utterance is mapped off the listening thread; the turns go to data/voice_map/turns.jsonl (words per
  turn, no embeddings), to room_addressee's turn order when that is on (one line per turn, in time order), to
  tools/addressee_label.py export (each turn of a multi-speaker utterance becomes its own item), and to her tool
  voice_map ("who said what in the last few minutes"). Her prompt and replies are otherwise unchanged.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

SW = "ASTRA_VOICE_MAP"
SR = 16000
WIN_S, HOP_S = 1.6, 0.8          # the encoder's partial length (160 mel frames at 10 ms)
SAME = 0.75                      # cosine: same voice within one stretch
MERGE = 0.80                     # clusters this close are one voice
UNKNOWN_SAME = 0.75              # an unknown voice seen earlier this run
SESSION_S = 1800.0
MIN_TURN_S = 0.6
SPEECH_DB = 35.0                 # a window counts as speech within this many dB of the loudest window
FACT_CHARS = 220                 # [CharLim=220] one line of her voice_map tool output
TURN_TEXT_CHARS = 300            # [CharLim=300] one turn's words as kept
ROOT = Path(__file__).resolve().parent
_LOCK = threading.RLock()
_UNKNOWN: List[Dict[str, Any]] = []      # {label, centroid, seen}; RAM only
_RECENT: List[Dict[str, Any]] = []


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


def log_path() -> Path:
    p = os.environ.get("ASTRA_VOICE_MAP_PATH")
    return Path(p) if p else ROOT / "data" / "voice_map" / "turns.jsonl"


def backends() -> Dict[str, bool]:
    import importlib.util as u  # noqa: PLC0415
    return {m: bool(u.find_spec(m)) for m in ("resemblyzer", "pyannote", "speechbrain", "torch")}


def _cos(a, b) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def _default_embed(x):
    import voices  # noqa: PLC0415
    return voices.embed(x)


def _allowed_names() -> set:
    try:
        import person_memory  # noqa: PLC0415
        return {p["canonical_name"] for p in person_memory.list_profiles()
                if (p.get("biometric_consent") or {}).get("voice") is True}
    except Exception:  # noqa: BLE001
        return set()


def _default_identify(emb):
    import voices  # noqa: PLC0415
    allowed = _allowed_names()
    if not allowed:
        return None, 0.0
    who, s = voices.identify(emb, allowed_names=allowed)
    try:
        import person_memory  # noqa: PLC0415
        if who and not person_memory.permitted(who, "voice"):
            return None, s
    except Exception:  # noqa: BLE001
        return None, s
    return who, s


def windows(x: np.ndarray, sr: int = SR) -> List[Dict[str, Any]]:
    win, hop = int(WIN_S * sr), int(HOP_S * sr)
    out = []
    if x.size < int(0.5 * sr):
        return out
    starts = list(range(0, max(1, x.size - win + 1), hop)) or [0]
    if starts[-1] + win < x.size:
        starts.append(max(0, x.size - win))
    levels = [20 * np.log10(np.sqrt(np.mean(x[s:s + win] ** 2) + 1e-12)) for s in starts]
    top = max(levels)
    for s, lv in zip(starts, levels):
        if lv >= top - SPEECH_DB:
            out.append({"start": s / sr, "end": min(x.size, s + win) / sr, "a": s, "b": min(x.size, s + win)})
    return out


def cluster(embs: List[np.ndarray]) -> List[int]:
    """Online assignment to running centroids, then a merge pass. Returns a cluster index per window."""
    cents: List[np.ndarray] = []
    counts: List[int] = []
    lab = []
    for e in embs:
        if e is None:
            lab.append(-1)
            continue
        sims = [_cos(e, c) for c in cents]
        if sims and max(sims) >= SAME:
            k = int(np.argmax(sims))
            cents[k] = (cents[k] * counts[k] + e) / (counts[k] + 1)
            counts[k] += 1
        else:
            cents.append(np.asarray(e, dtype=np.float32))
            counts.append(1)
            k = len(cents) - 1
        lab.append(k)
    remap = list(range(len(cents)))
    for i in range(len(cents)):
        for j in range(i):
            if remap[j] == j and _cos(cents[i], cents[j]) >= MERGE:
                remap[i] = j
                break
    # a window with no embedding takes its neighbour's voice
    out = [remap[k] if k >= 0 else -1 for k in lab]
    for i, k in enumerate(out):
        if k < 0:
            out[i] = next((out[j] for j in range(i - 1, -1, -1) if out[j] >= 0),
                          next((v for v in out[i + 1:] if v >= 0), 0))
    return out


def _unknown_label(c: np.ndarray, now: float) -> str:
    with _LOCK:
        _UNKNOWN[:] = [u for u in _UNKNOWN if now - u["seen"] < SESSION_S]
        best = max(_UNKNOWN, key=lambda u: _cos(c, u["centroid"]), default=None)
        if best is not None and _cos(c, best["centroid"]) >= UNKNOWN_SAME:
            best["seen"] = now
            best["centroid"] = (best["centroid"] * 0.8 + c * 0.2)
            return best["label"]
        n = 1 + max([int(u["label"].rsplit(" ", 1)[1]) for u in _UNKNOWN] or [0])
        lab = f"unknown speaker {n}"
        _UNKNOWN.append({"label": lab, "centroid": np.asarray(c, dtype=np.float32), "seen": now})
        return lab


def diarise(pcm, sr: int = SR, *, words: Any = None, embed: Optional[Callable] = None,
            identify: Optional[Callable] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Turns for one stretch of audio: [{speaker, known, how, start, end, text}]. Pure apart from the RAM unknown
    table. `embed` / `identify` are injectable (tests); defaults are voices.embed and the consented identify."""
    now = time.time() if now is None else now
    embed = embed or _default_embed
    identify = identify or _default_identify
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    if sr != SR and x.size > 8:
        x = np.interp(np.linspace(0, 1, int(x.size * SR / sr)), np.linspace(0, 1, x.size), x).astype(np.float32)
    ws = windows(x)
    if not ws:
        return {"turns": [], "speakers": 0, "how": "too short to map"}
    embs = [embed(x[w["a"]:w["b"]]) for w in ws]
    if all(e is None for e in embs):
        return {"turns": [], "speakers": 0, "how": "voice encoder unavailable"}
    lab = cluster(embs)
    # contiguous runs -> raw turns (window midpoints decide the boundary)
    runs: List[Dict[str, Any]] = []
    for w, k, e in zip(ws, lab, embs):
        if runs and runs[-1]["k"] == k:
            runs[-1]["end"] = w["end"]
            if e is not None:
                runs[-1]["embs"].append(e)
            continue
        if runs:
            mid = (runs[-1]["end"] + w["start"]) / 2
            runs[-1]["end"] = mid
            w = {**w, "start": mid}
        runs.append({"k": k, "start": w["start"], "end": w["end"], "embs": [e] if e is not None else []})
    runs = [r for r in runs if r["end"] - r["start"] >= MIN_TURN_S or len(runs) == 1]
    names: Dict[int, Dict[str, Any]] = {}
    for k in sorted({r["k"] for r in runs}):
        es = [e for r in runs if r["k"] == k for e in r["embs"]]
        if not es:
            continue
        c = np.mean(es, axis=0)
        c = c / (np.linalg.norm(c) + 1e-9)
        who, s = identify(c)
        names[k] = ({"speaker": who, "known": True, "how": f"consented voice ({s:.2f})"} if who else
                    {"speaker": _unknown_label(c, now), "known": False, "how": f"no consented match (closest {s:.2f})"})
    wl = []
    try:
        import voice_texture  # noqa: PLC0415
        wl = voice_texture.clean_words(words)
    except Exception:  # noqa: BLE001
        wl = []
    turns = []
    for r in runs:
        nm = names.get(r["k"]) or {"speaker": "unknown speaker ?", "known": False, "how": "no embedding"}
        said = [w["w"] for w in wl if r["start"] <= (w["start"] + w["end"]) / 2 < r["end"]]
        turns.append({**nm, "start": round(r["start"], 2), "end": round(r["end"], 2),
                      "text": " ".join(said)[:TURN_TEXT_CHARS] if said else None})
    merged: List[Dict[str, Any]] = []
    for t in turns:
        if merged and merged[-1]["speaker"] == t["speaker"]:
            merged[-1]["end"] = t["end"]
            if t["text"]:
                merged[-1]["text"] = ((merged[-1]["text"] or "") + " " + t["text"]).strip()[:TURN_TEXT_CHARS]
        else:
            merged.append(dict(t))
    return {"turns": merged, "speakers": len({t["speaker"] for t in merged}), "how": "resemblyzer windows"}


def _write(row: Dict[str, Any]) -> None:
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def map_utterance(pcm, sr: int, *, at: float, text: str = "", words: Any = None, resolved: Optional[str] = None,
                  source: str = "room", **kw) -> Optional[Dict[str, Any]]:
    """Map, store and feed one utterance. Never raises."""
    if not on():
        return None
    try:
        m = diarise(pcm, sr, words=words, now=at, **kw)
        row = {"id": uuid.uuid4().hex[:10], "at": round(at, 3), "source": source, "resolved_speaker": resolved,
               "text_sha8": hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:8], **m}
        _write(row)
        with _LOCK:
            _RECENT.append(row)
            del _RECENT[:-50]
        try:
            import room_addressee  # noqa: PLC0415
            if room_addressee.on() and m["speakers"] > 1:
                for t in m["turns"]:
                    room_addressee.note_line(t["speaker"], at + t["start"], at + t["end"])
        except Exception:  # noqa: BLE001
            pass
        return row
    except Exception:  # noqa: BLE001
        return None


def map_wav_async(path: str, **kw) -> None:
    if not on():
        return
    try:
        with wave.open(str(path), "rb") as wf:
            sr, ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw != 2:
            return
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        x = x[::ch] if ch > 1 else x
        kw.setdefault("at", time.time() - x.size / float(sr or SR))   # the utterance started about this long ago
        threading.Thread(target=map_utterance, args=(x, sr), kwargs=kw, daemon=True, name="voice-map").start()
    except Exception:  # noqa: BLE001
        return


def rows() -> List[Dict[str, Any]]:
    out = []
    try:
        with log_path().open(encoding="utf-8") as fh:
            for ln in fh:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def label_items(context_lines: int = 4) -> List[Dict[str, Any]]:
    """For tools/addressee_label.py: one item per turn of every multi-speaker utterance."""
    items = []
    for r in rows():
        ts = r.get("turns") or []
        if len(ts) < 2:
            continue
        for i, t in enumerate(ts):
            if not t.get("text"):
                continue
            ctx = [f"{p['speaker']}: {p.get('text') or '(no words)'}" for p in ts[max(0, i - context_lines):i]]
            items.append({"key": f"turn:{r['id']}:{i}", "source": "room_turn", "at": r["at"] + t["start"],
                          "speaker": t["speaker"], "text": t["text"], "context": ctx, "where": "room (voice map)",
                          "structural": None, "speaker_known": t["known"]})
    return items


def recent_lines(minutes: float = 10.0, now: Optional[float] = None) -> List[str]:
    """Her tool: who said what lately, one line per turn [CharLim=220]."""
    now = time.time() if now is None else now
    with _LOCK:
        rs = [r for r in _RECENT if now - r["at"] <= minutes * 60]
    out = []
    for r in rs:
        for t in r.get("turns") or []:
            hm = time.strftime("%H:%M:%S", time.localtime(r["at"] + t["start"]))
            out.append(f"{hm} {t['speaker']} ({'known by consented voice' if t['known'] else 'not identified'}): "
                       f"{t.get('text') or '(words not timed)'}"[:FACT_CHARS])
    return out[-20:]


def tool_schema() -> Dict[str, Any]:
    return {"type": "function", "function": {
        "name": "voice_map",
        "description": ("Who said what in what I heard lately, turn by turn. Names only for people whose voice I may "
                        "know (their recorded consent); others are 'unknown speaker N'. Local only."),
        "parameters": {"type": "object", "properties": {"minutes": {"type": "number", "minimum": 1, "maximum": 60}},
                       "required": [], "additionalProperties": False}}}
