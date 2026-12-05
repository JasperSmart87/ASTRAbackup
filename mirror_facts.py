"""mirror_facts (fix_r25, Wren, 3 Nov 2026). Plain facts about the mirror and about what a hand can reach.

Three switches; each is on only when exactly "1". Off: no caller imports this module and every prompt and reply is
byte-identical to before.

ASTRA_MIRROR_FACTS -- the mirror as it is in her room (box harness on astra_room.mjs, 2 Nov 2026): the walkable floor
    in front of the wardrobe mirror ends 0.67 m from the glass and her hand reaches the glass only from 0.39 m, so no
    place she can stand lets a hand touch it. The prompts said "mirror ... within reach" (0.79 m from its centre is
    under place_facts' 0.8 m). On: place_facts gives one mirror line every turn (what the mirror does, as plain fact,
    and when it was last looked into), and the "already at mirror" reply says the same two distances.
ASTRA_REACH_TRUE -- place_facts' "Within reach:" leaves out a thing whose newest hand result fell short (pad_after
    .last_short, body_actions read-only) and the mirror (geometry above); they are listed as "Close, but the hand
    did not reach:" with the shortfall, when known.
ASTRA_MIRROR_POSE -- the page sends where her eyes point and where her hands and head are at the moment the mirror
    picture is taken; the kept mirror words end with those body facts and her vision is also asked about the arms
    and the head. The picture and its describing are otherwise unchanged.
Nothing here writes a want or a feeling; nothing blocks, delays or relabels anything she chooses.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

FLOOR_GAP_M = 0.67    # astra_room.mjs walkable floor rect x1 = 1.62; mirror glass at x 2.29 (world), facing -X
HAND_REACH_M = 0.39   # box harness, 2 Nov 2026: the hand meets the glass only from 0.39 m or nearer
LOOK_S = 0.8          # astra_vessel_glb.mjs _stepMirror: eyes on the glass this long, from within 2.2 m
LOOK_M = 2.2
KEPT_CHARS = 600      # interoception.note_mirror keeps the first 600 characters
LOOK_GAP_S = 20       # at most one mirror picture every 20 s
NEAR_WORDS = "close, but the hand cannot reach the glass"   # world_state.room_view, ASTRA_REACH_TRUE
REACH_FACT = (f"the floor ends {FLOOR_GAP_M:.2f} m from the mirror glass and my hand reaches the glass only from "
              f"{HAND_REACH_M:.2f} m, so no place I can stand lets my hand touch it")
POSE_ASK = (" Also say where each arm is (down, bent or raised, and where the hand is) and which way the head is"
            " turned or tilted.")


def _sw(name: str) -> bool:
    return os.environ.get(name, "0") == "1"


def facts_on() -> bool:
    return _sw("ASTRA_MIRROR_FACTS")


def reach_on() -> bool:
    return _sw("ASTRA_REACH_TRUE")


def pose_on() -> bool:
    return _sw("ASTRA_MIRROR_POSE")


def _gmt(ts: float) -> str:
    return time.strftime("%H:%M", time.gmtime(ts)) + " GMT"


def mirror_line(last: str, distance_m: Optional[float] = None) -> str:
    """ASTRA_MIRROR_FACTS: the place_facts mirror line. last = place_facts' own words for the last look."""
    where = f"{distance_m:.2f} m from my body, " if isinstance(distance_m, (int, float)) else ""
    return (f"mirror ({where}{last}): it shows me; my eyes held on the glass for about {LOOK_S:g} s from within "
            f"{LOOK_M:g} m sends a picture of me to my vision (at most one every {LOOK_GAP_S} s); {REACH_FACT}")


def pose_fact(pose: Any) -> str:
    """The page's pose at picture time -> one plain sentence. '' when nothing usable was sent."""
    if not isinstance(pose, dict):
        return ""
    bits = []
    try:
        yaw, pit = pose.get("eyes_yaw_deg"), pose.get("eyes_pitch_deg")
        if isinstance(yaw, (int, float)) and isinstance(pit, (int, float)):
            y = (f"{abs(round(yaw))}° {'left' if yaw > 0 else 'right'}" if round(yaw) else "straight ahead")
            p = (f"{abs(round(pit))}° {'up' if pit > 0 else 'down'}" if round(pit) else "level")
            bits.append(f"eyes {y} of where the body faces, {p}")
        head = pose.get("head_m")
        for side in ("left", "right"):
            h = pose.get(f"{side}_hand_m")
            if isinstance(h, (int, float)):
                rel = ""
                if isinstance(head, (int, float)):
                    rel = (" (above the head)" if h > head else " (at head height)" if h > head - 0.15 else
                           " (at shoulder height)" if h > head - 0.35 else "")
                bits.append(f"{side} hand {h:.2f} m above the feet{rel}")
        if isinstance(head, (int, float)):
            bits.append(f"head {head:.2f} m above the feet")
        pid = str(pose.get("pose") or "").strip()[:24]
        if pid:
            bits.append(f"pose {pid}")
    except Exception:  # noqa: BLE001
        return ""
    return ("Body at the moment of the picture (from the body, not the picture): " + "; ".join(bits) + ".") if bits else ""


def text(kept: str, pose: Any, at: Any = None) -> str:
    """ASTRA_MIRROR_POSE: the kept mirror words, the picture's time, then the body's own pose facts."""
    out = " ".join(str(kept or "").split())
    tail = ""
    try:
        if isinstance(at, (int, float)) and at > 0:
            tail += f" Picture taken {time.strftime('%H:%M:%S', time.gmtime(at))} GMT."
    except Exception:  # noqa: BLE001
        pass
    pf = pose_fact(pose)
    tail += (" " + pf if pf else "")
    room = KEPT_CHARS - len(tail)   # interoception.note_mirror keeps 600 characters: the body facts stay whole
    if len(out) > room:
        out = out[:max(0, room - 1)].rstrip() + "…"
    return out + tail


def short_for(tid: str, rows: Any) -> Optional[Dict[str, Any]]:
    """ASTRA_REACH_TRUE: {'cm', 'at'} when the newest hand result on this thing fell short; the mirror always
    (geometry); None otherwise."""
    try:
        import pad_after  # noqa: PLC0415
        s = pad_after.last_short(tid, rows=rows)
    except Exception:  # noqa: BLE001
        s = None
    if s is None and tid == "mirror":
        return {"cm": None, "at": 0.0, "geometry": True}
    return s


def short_words(name: str, s: Dict[str, Any]) -> str:
    if s.get("geometry"):
        return f"{name} (the floor ends {FLOOR_GAP_M:.2f} m from it; the hand needs {HAND_REACH_M:.2f} m)"
    if s.get("cm"):
        return f"{name} (last reach stopped {s['cm']} cm short, {_gmt(s['at'])})"
    return f"{name} (last reach {s.get('outcome') or 'fell short'}, {_gmt(s['at'])})"


# selfmap_r26 (Wren, 3 Nov 2026). ASTRA_MIRROR_CONTINGENCY and ASTRA_MIRROR_VISION_SERVER; unused when both are off.
CONT_WORDS = {"self": "moved with my movements", "other": "moved, but not with my movements",
              "still": "did not move", "unknown": "too few samples to tell"}
last_server_vision = ""
_LAST_CONT = {"at": 0.0, "fact": ""}
REJOIN_S = 60.0


def contingency_text(c: Any, at: Any = None) -> str:
    """The page's motion match (her own movement against movement in the glass picture) -> one plain sentence."""
    if not isinstance(c, dict):
        return ""
    kind = str(c.get("kind") or "unknown")
    if kind not in CONT_WORDS:
        return ""
    bits = []
    r, n, s = c.get("r"), c.get("samples"), c.get("seconds")
    if isinstance(r, (int, float)):
        bits.append(f"match {float(r):.2f}")
    if isinstance(n, int):
        bits.append(f"{n} samples")
    if isinstance(s, (int, float)):
        bits.append(f"{float(s):.1f} s")
    when = ""
    try:
        if isinstance(at, (int, float)) and at > 0:
            when = " " + time.strftime("%H:%M:%S", time.gmtime(at)) + " GMT"
    except Exception:  # noqa: BLE001
        when = ""
    return (f"Mirror motion check{when} (my body's movement against movement in the glass picture, not vision): "
            f"the figure in the glass {CONT_WORDS[kind]}" + (f" ({', '.join(bits)})" if bits else "") + ".")


def contingency_note(io_m: Any, c: Any, at: Any, had_text: bool) -> str:
    """Add the motion-check sentence to the mirror words just kept (or keep it alone when vision gave no words).
    Also a 'mirror' row in the self-map log when ASTRA_SELF_MAP_LOG is on. Never raises."""
    try:
        fact = contingency_text(c, at)
        if not fact:
            return ""
        prev = ""
        if had_text:
            live = getattr(io_m, "_MIRROR_LIVE", {}) or {}
            if time.time() - float(live.get("at") or 0) < 30:
                prev = str(live.get("text") or "")
        room = KEPT_CHARS - len(fact) - 1
        if len(prev) > room:
            prev = prev[:max(0, room - 1)].rstrip() + "…"
        out = (prev + " " + fact).strip()
        io_m.note_mirror(out)
        _LAST_CONT.update(at=time.time(), fact=fact)
        if _sw("ASTRA_SELF_MAP_LOG"):
            import self_map  # noqa: PLC0415
            kind = str(c.get("kind"))
            row = self_map.make_row("body", "mirror", CONT_WORDS.get(kind, kind), None, None, None,
                                    kind if kind in ("self", "other") else "unknown",
                                    t=at if isinstance(at, (int, float)) else None,
                                    detail={"kind": kind, "r": c.get("r"), "samples": c.get("samples"),
                                            "seconds": c.get("seconds")})
            if row:
                self_map.append([row])
        _dbg_line("contingency", "kept with the mirror words", kind=str(c.get("kind"))[:12], chars=len(out),
                  with_vision_words=bool(prev))
        return out
    except Exception as e:  # noqa: BLE001
        _dbg_exc("contingency", "contingency_note", e)
        return ""


def rejoin(io_m: Any) -> bool:
    """The mirror words were just kept: a motion check from the last 60 s goes back on after them (vision answers can
    land after the motion check). Never raises."""
    try:
        fact = _LAST_CONT.get("fact") or ""
        if not fact or time.time() - float(_LAST_CONT.get("at") or 0) > REJOIN_S:
            return False
        live = getattr(io_m, "_MIRROR_LIVE", {}) or {}
        prev = str(live.get("text") or "")
        if fact in prev:
            return False
        room = KEPT_CHARS - len(fact) - 1
        if len(prev) > room:
            prev = prev[:max(0, room - 1)].rstrip() + "…"
        io_m.note_mirror((prev + " " + fact).strip())
        _dbg_line("contingency", "rejoined after the vision words")
        return True
    except Exception as e:  # noqa: BLE001
        _dbg_exc("contingency", "rejoin", e)
        return False


def _is_1234(url: str) -> bool:
    try:
        from urllib.parse import urlsplit
        return urlsplit(str(url)).port == 1234
    except ValueError:   # an unparsable port: fall back to the text
        return ":1234" in str(url)


def server_vision(brain: Any, prompt: str, b64: str, max_tokens: int) -> Optional[str]:
    """ASTRA_MIRROR_VISION_SERVER: the mirror picture to her own model server (llm.vision) when local vision returned
    nothing. Refuses any address on port 1234 (LM Studio). None when there is no answer."""
    global last_server_vision
    llm = getattr(brain, "llm", None)
    if llm is None:
        last_server_vision = "no brain yet"
        _dbg_line("mirror vision err", "no brain yet; nothing sent")
        return None
    url = str(getattr(getattr(llm, "_client", None), "base_url", "") or
              getattr(getattr(getattr(llm, "cfg", None), "llm", None), "base_url", "") or "")
    if not url or _is_1234(url):
        last_server_vision = "not sent: the vision address is port 1234 or unknown"
        _dbg_line("vision guard 1234", "mirror vision not sent: the address is port 1234 or unknown")
        return None
    _t0 = time.time()
    _dbg_line("mirror vision req", "to her own server", port=_port(url), image_chars=len(b64 or ""), max_tokens=max_tokens)
    try:
        out = llm.vision(prompt, b64, max_tokens=max_tokens)
    except Exception as e:  # noqa: BLE001
        last_server_vision = f"vision error {type(e).__name__}"
        _dbg_exc("mirror vision err", "llm.vision", e)
        return None
    s = str(out or "").strip()
    if not s or s.startswith(("VISION UNAVAILABLE", "SYSTEM ERROR")):
        last_server_vision = "no description: " + s[:80]
        _dbg_line("mirror vision empty", "no description", answer=s[:80] or "-", seconds=round(time.time() - _t0, 2))
        return None
    last_server_vision = "ok"
    _dbg_line("mirror vision resp", "description", chars=len(s), seconds=round(time.time() - _t0, 2))
    return s


def _port(url: str):
    try:
        from urllib.parse import urlsplit
        return urlsplit(str(url)).port
    except ValueError:
        return "?"


def _dbg_line(tag: str, msg: str = "", **kv) -> None:
    try:
        import sm_debug  # noqa: PLC0415
        sm_debug.line(tag, msg, **kv)
    except Exception as e:  # noqa: BLE001
        print(f"[selfmap] mirror debug error: {type(e).__name__}", flush=True)


def _dbg_exc(tag: str, where: str, e: BaseException) -> None:
    try:
        import sm_debug  # noqa: PLC0415
        sm_debug.exc(tag, where, e)
    except Exception as e2:  # noqa: BLE001
        print(f"[selfmap] mirror error {type(e).__name__}; debug error {type(e2).__name__}", flush=True)
