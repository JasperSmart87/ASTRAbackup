"""Hippocampus analogue: leaky firing rates, CA3 completion, CA1 mismatch.

Not millivolts. Each episode has activation a in 0..1.
Cue overlap drives a up. Time leaks a down. Crossing threshold is a spike
into working thought. Refractory stops spam. Sleep replay is Pass 4.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

from log import get_logger

log = get_logger("HPC")

_ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(_ROOT, "hippocampus.json")

LEAK = 0.82
DRIVE = 0.62
FIRE_AT = 0.72
REFRACTORY_S = 8.0
MISMATCH_BELOW = 0.18
MAX_EVENTS = 48

_lock = threading.Lock()
_state: Dict[str, Any] = {"rates": {}, "last_fire": {}}
_last_fired: List[Dict[str, Any]] = []


def _load() -> None:
    global _state
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            _state["rates"] = dict(d.get("rates") or {})
            _state["last_fire"] = dict(d.get("last_fire") or {})
    except (OSError, ValueError) as _e:
        log.debug("[HPC] state load skipped (" + str(_e)
                  + ") - firing rates and refractory clocks start empty")


def _save() -> None:
    tmp = STATE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_state, fh)
            fh.flush()
        os.replace(tmp, STATE_PATH)
    except OSError as e:
        log.debug("[HPC] save skipped: " + str(e))


_load()


def overlap(cue: Dict[str, Any], event: Dict[str, Any]) -> float:
    """CA3: partial cue vs stored envelope. 0..1."""
    from cues import envelope_from  # noqa: PLC0415
    env = event.get("cues") or envelope_from(event)
    ct = set(cue.get("tokens") or [])
    et = set(env.get("tokens") or [])
    if not et:
        et = set(str(event.get("title") or "").lower().split())
    if not ct or not et:
        return 0.0
    jacc = len(ct & et) / float(len(ct | et))
    score = jacc
    title = str(env.get("title") or event.get("title") or "").lower()
    now_title = str(cue.get("title") or cue.get("where") or "").lower()
    if title and now_title and (title in now_title or now_title in title):
        score += 0.40
    if env.get("sense") and env.get("sense") == cue.get("sense"):
        score += 0.15
    if env.get("who") and env.get("who") == cue.get("who"):
        score += 0.15
    return max(0.0, min(1.0, score))


def _arousal_gain(event: Dict[str, Any], cue: Dict[str, Any]) -> float:
    felt = (event.get("felt") or event.get("cues") or {}).get("arousal")
    if felt is None:
        felt = ((cue.get("felt") or {}).get("arousal"))
    try:
        a = abs(float(felt or 0.0))
    except (TypeError, ValueError):
        a = 0.0
    return 1.0 + min(0.5, a)


def _fragment(event: Dict[str, Any]) -> str:
    title = str(event.get("title") or "that sitting")[:80]
    looks = event.get("looks") or []
    first = str((looks[0] or {}).get("text") or "") if looks else ""
    if first:
        return "earlier: " + title + " — " + first[:120]
    return "earlier: " + title


def mismatch(cue: Dict[str, Any], events: List[Dict[str, Any]]) -> bool:
    """CA1: current scene is new. True when nothing completes."""
    if not events:
        return True
    best = max(overlap(cue, ev) for ev in events)
    return best < MISMATCH_BELOW


def step(cue: Dict[str, Any], events: Optional[List[Dict[str, Any]]] = None
         ) -> List[Dict[str, Any]]:
    """One beat. Leak, drive, maybe fire. Returns 0..2 spikes."""
    global _last_fired
    if events is None:
        try:
            import watch_memory as wm  # noqa: PLC0415
            events = wm.events(limit=MAX_EVENTS)
        except Exception:
            events = []
    events = events or []
    now = time.time()
    fired: List[Dict[str, Any]] = []
    with _lock:
        rates = _state.setdefault("rates", {})
        last_fire = _state.setdefault("last_fire", {})
        live_ids = []
        ranked = []
        for ev in events:
            eid = str(ev.get("id") or "")
            if not eid:
                continue
            live_ids.append(eid)
            ov = overlap(cue, ev)
            prev = float(rates.get(eid) or 0.0)
            gain = _arousal_gain(ev, cue)
            a = LEAK * prev + DRIVE * ov * gain
            a = max(0.0, min(1.0, a))
            rates[eid] = a
            ranked.append((a, ov, eid, ev))
        for eid in list(rates.keys()):
            if eid not in live_ids:
                rates.pop(eid, None)
                last_fire.pop(eid, None)
        ranked.sort(key=lambda r: r[0], reverse=True)
        for a, ov, eid, ev in ranked[:2]:
            if a < FIRE_AT:
                continue
            last = float(last_fire.get(eid) or 0.0)
            if (now - last) < REFRACTORY_S:
                continue
            last_fire[eid] = now
            spike = {
                "id": eid,
                "a": round(a, 3),
                "overlap": round(ov, 3),
                "cue": str(cue.get("title") or cue.get("where") or cue.get("sense") or ""),
                "fragment": _fragment(ev),
                "title": str(ev.get("title") or ""),
            }
            fired.append(spike)
            log.info("[HPC] fire a=" + str(spike["a"])
                     + " cue=" + spike["cue"][:40]
                     + " event=" + eid[:8])
            now_t = str(cue.get("title") or cue.get("where") or "")
            old_t = str(ev.get("title") or "")
            if now_t and old_t and now_t.lower() not in old_t.lower() and old_t.lower() not in now_t.lower():
                try:
                    import skills as _sk  # noqa: PLC0415
                    _sk.observe_method("map_old_to_new", now_t[:80], ok=True)
                except Exception as _e:  # noqa: BLE001
                    log.debug("[HPC] skills.observe_method(map_old_to_new) "
                              "skipped: " + str(_e))
        _save()
    _last_fired = fired
    return fired


def last_fired() -> List[Dict[str, Any]]:
    return list(_last_fired)


def remind(text: str, events: Optional[List[Dict[str, Any]]] = None
           ) -> List[Dict[str, Any]]:
    """Asked or reminded. The trace may be cold. It is still available.

    Bypasses fire threshold and refractory. Raises activation (reactivation).
    """
    from cues import _tokens  # noqa: PLC0415
    if events is None:
        try:
            import watch_memory as wm  # noqa: PLC0415
            events = wm.events(limit=MAX_EVENTS)
        except Exception:
            events = []
    events = list(events or [])
    cue = {
        "tokens": sorted(_tokens(text)),
        "title": str(text or ""),
        "where": str(text or ""),
        "sense": "speech",
        "who": "",
        "felt": {},
    }
    ranked = []
    with _lock:
        rates = _state.setdefault("rates", {})
        for ev in events:
            eid = str(ev.get("id") or "")
            if not eid:
                continue
            ov = overlap(cue, ev)
            if ov < 0.08:
                continue
            prev = float(rates.get(eid) or 0.0)
            a = max(prev, min(1.0, 0.35 + 0.7 * ov))
            rates[eid] = a
            ranked.append((ov, a, eid, ev))
        _save()
    ranked.sort(key=lambda r: r[0], reverse=True)
    out = []
    for ov, a, eid, ev in ranked[:3]:
        out.append({
            "id": eid,
            "a": round(a, 3),
            "overlap": round(ov, 3),
            "cue": "asked",
            "fragment": _fragment(ev),
            "title": str(ev.get("title") or ""),
        })
    if not out:
        try:
            import conversation_log as cl  # noqa: PLC0415
            needle = set(_tokens(text))
            hits = []
            for row in reversed(cl.recent(120)):
                blob = str(row.get("text") or "")
                words = set(_tokens(blob))
                if needle and len(needle & words) >= max(1, len(needle) // 3):
                    hits.append(blob[:180])
                if len(hits) >= 2:
                    break
            for i, h in enumerate(hits):
                out.append({
                    "id": "convo-" + str(i),
                    "a": 0.5,
                    "overlap": 0.5,
                    "cue": "asked",
                    "fragment": "earlier we said: " + h,
                    "title": "conversation",
                })
        except Exception as _e:  # noqa: BLE001
            log.debug("[HPC] conversation_log fallback skipped (" + str(_e)
                      + ") - remind() answers with no trace at all")
    if out:
        log.info("[HPC] remind hits=" + str(len(out)) + " cue=" + str(text)[:40])
    return out


def rates() -> Dict[str, float]:
    with _lock:
        return dict(_state.get("rates") or {})


def replay_sleep(vessel: Any = None, events: Optional[List[Dict[str, Any]]] = None
                 ) -> str:
    daily = ''
    if events is None:
        try:
            import turn_journal
            result = turn_journal.replay()
            if result['indexed']:
                daily = f"daily replay: {result['indexed']} action episodes indexed; learning not evaluated. "
        except Exception as error:
            log.warning(f'[HPC] daily action replay failed: {error}')
            daily = 'daily replay failed; source episodes retained. '
    line = daily + _replay_watch(vessel, events)
    if (os.environ.get("ASTRA_INQUIRY_META", "0").strip() == "1"
            and os.environ.get("ASTRA_LEARNING_PROGRESS", "0").strip() == "1"):
        try:
            import learning_progress as _lp
            extra = _lp.sleep_line()
            if extra:
                line = line + " " + extra
        except Exception:
            pass
    return line


def _replay_watch(vessel: Any = None, events: Optional[List[Dict[str, Any]]] = None) -> str:
    """Pass 4: if two sittings share a title token, one semantic line."""
    if events is None:
        try:
            import watch_memory as wm  # noqa: PLC0415
            events = wm.events(limit=12)
        except Exception:
            events = []
    events = events or []
    if len(events) < 2:
        return "replay: not enough episodes"
    from cues import _tokens  # noqa: PLC0415
    bags = []
    for ev in events:
        bags.append((_tokens(ev.get("title") or ""), ev))
    written = 0
    seen = set()
    for i, (ti, ei) in enumerate(bags):
        for tj, ej in bags[i + 1:]:
            common = ti & tj
            common -= {"the", "and", "for", "youtube", "http", "www"}
            if len(common) < 1:
                continue
            key = " ".join(sorted(common)[:4])
            if key in seen:
                continue
            seen.add(key)
            line = ("I have watched this more than once: "
                    + str(ei.get("title") or key)[:120])
            if vessel is not None:
                try:
                    vessel.add_memory(line, source="Watch", status="TRUE",
                                      kind="replay")
                    written += 1
                except Exception as _e:  # noqa: BLE001
                    log.debug("[HPC] replay line not written to the vessel ("
                              + str(_e) + ") - written stays 0 so the next "
                              "repeated pair is still tried")
            if written >= 1:
                extra = ""
                try:
                    import skills as _sk  # noqa: PLC0415
                    extra = _sk.replay(vessel)
                except Exception:
                    extra = ""
                return "replay: " + line + ((" " + extra) if extra else "")
    try:
        import skills as _sk  # noqa: PLC0415
        return _sk.replay(vessel)
    except Exception:
        return "replay: no repeated subject"
