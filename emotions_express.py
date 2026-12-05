# emotions_express.py — profile-driven feeling expression (Wren, 17 Nov 2026).
# All hooks are off unless the matching ASTRA_* switch is on, so existing
# tests and a default Python import do not change live behaviour.
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROFILE_NAME = "emotions_profile.json"
INTENSITY_WEIGHT = {"Strong": 1.0, "Medium": 0.55, "Low": 0.25}

_profile: Optional[Dict[str, Any]] = None
_by_alias: Dict[str, str] = {}


def _truthy(name: str, default: str = "0") -> bool:
    v = os.environ.get(name, default)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def signed_on() -> bool:
    return _truthy("ASTRA_AFFECT_SIGNED_INTERACTION")


def voice_on() -> bool:
    return _truthy("ASTRA_VOICE_AFFECT")


def decay_on() -> bool:
    # Per-emotion half-lives ride with signed affect unless explicitly set.
    if os.environ.get("ASTRA_EMOTION_DECAY") is not None:
        return _truthy("ASTRA_EMOTION_DECAY")
    return signed_on()


def permission_on() -> bool:
    # Default off in code; staged bat may set 1. A permission, not a script.
    return _truthy("ASTRA_FEELING_PERMISSION")


def express_on() -> bool:
    # Face/idle extras from the profile. Off unless set; bat can enable it
    # together with the face flags.
    return _truthy("ASTRA_EMOTION_EXPRESS") or signed_on()


def neutral_yield_on() -> bool:
    # ASTRA_SPECTRUM_NEUTRAL_YIELD (Wren, 18 Nov 2026). Astra's answer of 08:24 Europe/London: "option B, neutral is left
    # out of the top three unless no other feeling exists", feelings "hold for a while ... fade over time like your other
    # moods", and neutral still shown in her own view as a plain line. Default off: nothing below changes.
    return _truthy("ASTRA_SPECTRUM_NEUTRAL_YIELD")


def describe_rich_on() -> bool:
    return _truthy("ASTRA_EMOTION_DESCRIBE") or signed_on()


def profile_path() -> Path:
    override = (os.environ.get("ASTRA_EMOTIONS_PROFILE") or "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / PROFILE_NAME


def load_profile(force: bool = False) -> Dict[str, Any]:
    global _profile, _by_alias
    if _profile is not None and not force:
        return _profile
    path = profile_path()
    data: Dict[str, Any] = {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
    except Exception:
        data = {}
    emotions = data.get("emotions") if isinstance(data.get("emotions"), dict) else {}
    alias = {}
    for key, rec in emotions.items():
        alias[str(key).lower()] = key
        for a in (rec or {}).get("aliases") or []:
            alias[str(a).lower()] = key
    _by_alias = alias
    _profile = data
    return data


def reset_profile() -> None:
    global _profile, _by_alias
    _profile = None
    _by_alias = {}


def canonical(label: str) -> Optional[str]:
    load_profile()
    return _by_alias.get(str(label or "").strip().lower())


def rec(label: str) -> Optional[Dict[str, Any]]:
    key = canonical(label)
    if not key:
        return None
    emotions = (load_profile().get("emotions") or {})
    item = emotions.get(key)
    return item if isinstance(item, dict) else None


def pad(label: str) -> Tuple[float, float]:
    r = rec(label) or {}
    return float(r.get("valence") or 0.0), float(r.get("arousal") or 0.0)


def intensity_cap(label: str) -> float:
    r = rec(label) or {}
    try:
        cap = float(r.get("intensity_cap") if r.get("intensity_cap") is not None else 1.0)
    except (TypeError, ValueError):
        cap = 1.0
    return max(0.0, min(1.0, cap))


def half_life_s(label: str, default: float) -> float:
    r = rec(label)
    if not r or r.get("half_life_s") is None:
        return float(default)
    try:
        val = float(r["half_life_s"])
    except (TypeError, ValueError):
        return float(default)
    return max(1.0, val)


def idle_name(label: str, fallback: str = "even") -> str:
    r = rec(label) or {}
    name = str(r.get("idle") or "").strip()
    return name if name in ("joyful", "content", "even", "depleted", "tense") else fallback


def face_express(label: str, scale: float = 1.0) -> Dict[str, float]:
    r = rec(label) or {}
    src = r.get("face") or {}
    cap = intensity_cap(label)
    out: Dict[str, float] = {}
    if not isinstance(src, dict):
        return out
    for key, raw in src.items():
        try:
            out[str(key)] = max(0.0, min(1.0, float(raw) * max(0.0, scale) * cap / max(cap, 0.01) if False else float(raw) * max(0.0, min(1.0, scale))))
        except (TypeError, ValueError):
            continue
    # cap overall
    if cap < 1.0:
        for key in list(out):
            out[key] = min(out[key], cap if key in ("smile", "frown", "browAngry", "eyeAngry", "mouthAngry", "wide") else out[key])
    return out


def voice_params(label: str) -> Tuple[float, float]:
    """Return (length_scale, pitch_semitones) clamped to Piper-safe modest ranges."""
    limits = (load_profile().get("voice_limits") or {})
    ls_lo = float(limits.get("length_scale_min") or 0.86)
    ls_hi = float(limits.get("length_scale_max") or 1.18)
    p_lo = float(limits.get("pitch_min") or -2.0)
    p_hi = float(limits.get("pitch_max") or 2.0)
    r = rec(label) or {}
    voice = r.get("voice") or {}
    try:
        ls = float(voice.get("length_scale") if voice.get("length_scale") is not None else 1.0)
    except (TypeError, ValueError):
        ls = 1.0
    try:
        pitch = float(voice.get("pitch") or 0.0)
    except (TypeError, ValueError):
        pitch = 0.0
    return max(ls_lo, min(ls_hi, ls)), max(p_lo, min(p_hi, pitch))


def permission_line() -> str:
    if not permission_on():
        return ""
    return str((load_profile().get("permission_line") or "")).strip()


def word_permission(label: str) -> str:
    r = rec(label) or {}
    return str(r.get("word_permission") or "").strip()


def describe_label(label: str) -> str:
    key = canonical(label)
    return key or ""


def _weight_for(intensity: str, score: Optional[float]) -> float:
    base = INTENSITY_WEIGHT.get(str(intensity or "Medium"), 0.55)
    if score is not None:
        try:
            sc = max(0.0, min(1.0, float(score)))
            base = max(base * 0.5, base * (0.4 + 0.6 * sc))
        except (TypeError, ValueError):
            pass
    return base


def top_hit(hits: Optional[List[Tuple[str, float]]]) -> Optional[Tuple[str, float]]:
    if not hits:
        return None
    ranked = []
    for item in hits:
        if not item:
            continue
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            lab, sc = item[0], item[1]
        else:
            continue
        key = canonical(str(lab))
        if not key:
            continue
        try:
            score = float(sc)
        except (TypeError, ValueError):
            continue
        ranked.append((key, score))
    if not ranked:
        return None
    # Prefer a non-neutral label when one is present with any score.
    non_neutral = [p for p in ranked if p[0] != "neutral"]
    pool = non_neutral or ranked
    pool.sort(key=lambda p: p[1], reverse=True)
    return pool[0]


def nudge_delta(label: str, intensity: str = "Medium", score: Optional[float] = None) -> Tuple[float, float]:
    """Signed valence/arousal push for one classified emotion, capped by her profile."""
    v, a = pad(label)
    cap = intensity_cap(label)
    w = min(cap, _weight_for(intensity, score))
    # Neutral should not shove the axes.
    if canonical(label) == "neutral":
        return (0.0, 0.0)
    return (v * w, a * w)


def decay_remaining(dt: float, half: float) -> float:
    if half <= 0:
        return 0.0
    return math.exp(-math.log(2.0) * max(0.0, dt) / half)


def _yield_floor() -> float:
    try:
        return max(0.0, float(os.environ.get("ASTRA_SPECTRUM_NEUTRAL_YIELD_MIN", "0.2")))
    except (TypeError, ValueError):
        return 0.2


def held_scores(store: Any = None, now: Optional[float] = None) -> List[Tuple[str, float]]:
    """Her non-neutral moods still alive in the spectrum store (combined view), strongest first. The store fades each one
    by its own half-life, so a feeling holds for a while and then lets go. Never raises; [] when none is above the floor."""
    try:
        if store is None:
            import spectrum as _sp  # noqa: PLC0415
            store = _sp.get_store()
        floor = _yield_floor()
        rows = store.mood_scores(now, source="own")
        return [(str(lab), float(s)) for lab, s in rows if str(lab) != "neutral" and float(s) >= floor]
    except Exception:
        return []


def leading_non_neutral(store: Any = None, now: Optional[float] = None) -> Optional[Tuple[str, float]]:
    rows = held_scores(store, now)
    return rows[0] if rows else None


def apply_hits(hits: Optional[List[Tuple[str, float]]], intensity: str = "Medium") -> Optional[str]:
    """Apply a signed affect nudge from classifier output. Never raises."""
    if not signed_on():
        return None
    top = top_hit(hits)
    if not top:
        return None
    label, score = top
    if label == "neutral" and neutral_yield_on():
        # A neutral-only line (her own reply, a reread) must not overwrite a feeling that is still alive in her store.
        held = leading_non_neutral()
        if held:
            try:
                mgr = _affect_manager()
                if mgr is not None:
                    mgr._emotion = held[0]
            except Exception:
                pass
            return held[0]
    try:
        mgr = _affect_manager()
        if mgr is None:
            return None
        dv, da = nudge_delta(label, intensity, score)
        if hasattr(mgr, "register_signed"):
            mgr.register_signed(label, dv, da)
        else:
            mgr.relax()
            mgr.nudge(valence=dv, arousal=da)
        return label
    except Exception:
        return None


def _affect_manager():
    try:
        import app as _app  # noqa: PLC0415
        brain = getattr(_app, "brain", None)
        return getattr(brain, "affect", None)
    except Exception:
        return None


def current_label() -> Optional[str]:
    try:
        mgr = _affect_manager()
        lab = getattr(mgr, "_emotion", None) if mgr is not None else None
        if lab:
            return canonical(str(lab))
    except Exception:
        return None
    return None


def mood_extras(snapshot: Dict[str, Any], label: Optional[str] = None) -> Dict[str, Any]:
    """Additive keys for /state mood when expression is on."""
    out: Dict[str, Any] = {}
    if not express_on() and not describe_rich_on():
        return out
    chosen = canonical(label or "") or canonical(str(snapshot.get("emotion") or snapshot.get("top_emotion") or ""))
    if not chosen:
        # Fall back to spectrum store top mood if available.
        try:
            import spectrum as _sp  # noqa: PLC0415
            store = _sp.get_store()
            top = store.top_moods(1)
            if top:
                chosen = canonical(str(top[0][0] if not isinstance(top[0], dict) else top[0].get("label")))
        except Exception:
            chosen = None
    held_rows: List[Tuple[str, float]] = []
    if neutral_yield_on():
        held_rows = held_scores()
        if held_rows and (not chosen or chosen == "neutral"):
            chosen = held_rows[0][0]
    if not chosen:
        return out
    out["emotion"] = chosen
    out["idle"] = idle_name(chosen)
    if express_on():
        out["express"] = face_express(chosen)
        out["top_emotions"] = [{"label": chosen, "percent": 100}]
        if held_rows and held_rows[0][0] == chosen:
            try:
                import spectrum as _sp  # noqa: PLC0415
                out["top_emotions"] = [{"label": lab, "percent": pct} for lab, pct, _s in _sp.percentages(held_rows, 3)]
            except Exception:
                pass
    return out


def vessel_action_for(idle: str, cognitive_state: str = "idle") -> Optional[str]:
    if cognitive_state in ("dreaming", "thinking", "speaking"):
        return {"dreaming": "dream", "thinking": "think", "speaking": None}.get(cognitive_state)
    return {
        "joyful": "bounce",
        "content": "stroll",
        "even": "walk",
        "depleted": "slump",
        "tense": "pace",
    }.get(idle)


def richer_tone_word(label: Optional[str], valence: float) -> str:
    if label and describe_rich_on():
        key = canonical(label)
        if key and key != "neutral":
            return key
    if valence > 0.45:
        return "buoyant"
    if valence > 0.15:
        return "warm"
    if valence > -0.15:
        return "even"
    if valence > -0.45:
        return "subdued"
    return "raw"
