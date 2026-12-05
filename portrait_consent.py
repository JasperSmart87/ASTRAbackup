"""portrait_consent.py -- she may ask people for a picture; only a clear yes from that same person takes one.
(ASTRA_PORTRAIT_CONSENT, build 80, Wren for Jasper, 29 Nov 2026.  STAGED ONLY.)

The first scope on consent_core.py.  What it adds to the general ledger:
  * the words that make a sentence of hers a REQUEST for a picture, and the words of a WITHDRAWAL;
  * the one action a yes unlocks: a still from the camera, cropped to the consenting face, saved as
    <person folder>\\portrait.jpg;
  * the honest outcome of that action: captured / face_not_found / ambiguous_faces / face_not_theirs / off_centre /
    camera_off / camera_unavailable / face_backend_unavailable / no_image_source (Discord: no camera);
  * the per-turn plumbing app.py calls (begin_turn / turn_fact / end_turn), all no-ops when the switch is off.

Switch ASTRA_PORTRAIT_CONSENT:  unset/0 = off (nothing imported by app, nothing written, no fact);
  "shadow" = classify and record her requests and their answers, never capture, never offer a fact;
  "1" = full.

What it does NOT do:  it never decides for her whether or how to ask (the fact says only that no picture exists and
that nothing is taken without a yes); it never writes her words; it never feeds the portrait to face RECOGNITION
(that is a separate permission, person_memory 'face' consent, still granted only on /people); it never photographs
anyone who has not said yes to her question, nor anyone else in the frame.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import io
import os
import re
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

import consent_core as core

SWITCH = "ASTRA_PORTRAIT_CONSENT"
PORTRAIT = "portrait.jpg"
FACT_CHARS = 260                    # [CharLim=260] every fact line this module gives her, hard cap
MAX_EDGE = 512                      # the saved portrait's longest side
CAPTURE_TRIES = 3                   # frames looked at for one yes
CAPTURE_GAP_S = 0.45
MIN_FACE_FRAC = 0.12                # face height as a share of frame height
CENTRE_X = (0.20, 0.80)             # the face centre must sit inside these fractions of the frame
CENTRE_Y = (0.15, 0.85)
EDGE_PAD = 0.01                     # the face box may not touch the frame edge

_PICT = r"(?:pictures?|pics?|photos?|photographs?|portraits?|selfies?|snapshots?|snaps?)"
_ASK_RE = re.compile(
    r"(?=.*\b" + _PICT + r"\b)"
    r"(?=.*\b(?:take|taking|took|snap|keep|save|have|capture|get|store|photograph|add|hold|remember|record)\b)"
    r"(?=.*\b(?:can|could|may|might|would|shall|should|do\s+you\s+mind|mind\s+if|is\s+it\s+(?:ok|okay|alright|fine)|"
    r"would\s+you\s+be|are\s+you\s+(?:ok|okay|happy|comfortable)|let\s+me|i'd\s+like|i\s+would\s+like|want\s+me|ok\s+if|okay\s+if|"
    r"permission|allow|is\s+that\s+(?:ok|okay|alright|fine))\b)"
    r"(?=.*\b(?:you|your|yours|of\s+you|us)\b)"
    r"(?!.*\b" + _PICT + r"\s+of\s+(?:the|a|an|my|this|that|it|our|these|those)\b)", re.I | re.S)
_CONFIRM_RE = re.compile(
    r"\b(?:ok|okay|alright|all\s+right|fine|mind|allow|permission|agree|would\s+that|is\s+that|is\s+it|are\s+you\s+(?:ok|okay|happy|comfortable)|"
    r"what\s+do\s+you\s+say|shall\s+i|may\s+i|can\s+i|could\s+i|would\s+you)\b", re.I)
_WITHDRAW_RE = re.compile(
    r"\b(?:delete|remove|erase|get\s+rid\s+of|take\s+down|throw\s+away|wipe|destroy|discard|forget|stop\s+keeping)\b[^.?!]{0,40}?"
    r"\b" + _PICT + r"\b|"
    r"\bi\s+(?:don't|do\s+not)\s+want\s+you\s+to\s+(?:keep|have|hold|save)\b[^.?!]{0,30}\b" + _PICT + r"\b|"
    r"\bi(?:'ve|\s+have)?\s+changed\s+my\s+mind\s+about\b[^.?!]{0,30}\b" + _PICT + r"\b|\bi\s+withdraw\b[^.?!]{0,30}\b" + _PICT + r"\b|"
    r"\btake\s+(?:my\s+)?" + _PICT + r"\s+down\b|\b(?:i\s+)?(?:take|taking)\s+(?:it|that)\s+back\b[^.?!]{0,30}\b" + _PICT + r"\b", re.I)
_BRING_UP_RE = re.compile(
    r"\b(?:take|taking|get|have|keep)\s+(?:a|my|another|one)?\s*" + _PICT + r"\s+(?:of\s+)?me\b|"
    r"\b(?:you\s+(?:can|could|may)|feel\s+free\s+to|want\s+to)\b[^.?!]{0,30}\b" + _PICT + r"\b|"
    r"\b" + _PICT + r"\s+of\s+me\b|\bdo\s+you\s+have\s+a\s+" + _PICT + r"\b|\bmy\s+" + _PICT + r"\b", re.I)


# ----------------------------------------------------------------------------- facts (what she is TOLD; never what she must say)

def _cap(text: str) -> str:
    return " ".join(str(text).split())[:FACT_CHARS]


def fact_offer(name: str, brought_up: bool = False, channel: str = "web") -> str:
    if channel == "discord":
        return _cap(f"portrait: no picture of {name} yet. No camera on Discord; only their Discord avatar could be kept, and only if they say yes. "
                    f"You may ask in your own words. Nothing is kept without a clear yes.")
    lead = f"portrait: {name} brought up a picture themselves." if brought_up else f"portrait: no picture of {name} yet; no refusal on record."
    return _cap(lead + " You may ask them, in your own words. Nothing is taken without their clear yes.")


def fact_outcome(kind: str, name: str, detail: Optional[Dict[str, Any]] = None) -> str:
    d = detail or {}
    table = {
        "captured": (f"portrait: {name} said yes and their own Discord avatar was kept just now ("
                     + ("cropped to their face" if d.get("cropped") else "the whole picture; there was no single face to crop")
                     + "). They can ask you to delete it."
                     if d.get("source") == "avatar" else
                     f"portrait: {name} said yes and a picture of just their face was taken and saved just now. They can ask you to delete it."),
        "face_not_found": f"portrait: {name} said yes, but their face was not clear in the camera just now; nothing was saved. It can be tried again for a few minutes.",
        "off_centre": f"portrait: {name} said yes, but their face was not centred in view; nothing was saved. It can be tried again for a few minutes.",
        "ambiguous_faces": f"portrait: {name} said yes, but more than one face is in view, so nothing was taken. It waits until it is clear whose face it is.",
        "face_not_theirs": f"portrait: {name} said yes, but the face in view is someone else's; nothing was taken.",
        "camera_off": f"portrait: {name} said yes, but the camera is switched off; nothing was taken.",
        "camera_unavailable": f"portrait: {name} said yes, but the camera gave no picture; nothing was saved.",
        "face_backend_unavailable": f"portrait: {name} said yes, but face finding is unavailable; nothing was saved.",
        "no_image_source": f"portrait: {name} said yes, but there is no picture source on this channel (no camera); nothing was saved.",
        "declined": f"portrait: {name} said no to a picture. Respect that: no picture, and do not ask again unless they bring it up.",
        "declined_soft": f"portrait: {name} said not now to a picture. Nothing taken; leave it for a good while unless they bring it up.",
        "unclear": f"portrait: {name}'s reply about a picture was not a clear yes or no. Nothing taken. You may ask again later, in your own words.",
        "withdrawn": (f"portrait: {name} asked you to delete their picture, but the file could not be removed just now ({', '.join(d['failed'])}); it is still on disk. Say so honestly; it needs to be removed another way."
                      if d.get("failed") else
                      f"portrait: {name} asked you to delete their picture; it is deleted" + (" (" + ", ".join(d.get("deleted", [])) + ")" if d.get("deleted") else " (none was on file)") + "."),
        "identity_unconfirmed": f"portrait: an answer about a picture came in, but who gave it is not confirmed as {name}; it does not count.",
        "error": f"portrait: {name} said yes, but something went wrong; nothing was saved.",
        "no_action": f"portrait: {name} said yes; nothing was done.",
    }
    return _cap(table.get(kind, f"portrait: {name}: {kind}."))


# ----------------------------------------------------------------------------- the portrait file


def portrait_path(person: Dict[str, Any]) -> str:
    return os.path.join(person["dir"], PORTRAIT)


def has_portrait(name: Any) -> bool:
    p = core.find_person(name)
    return bool(p and os.path.isfile(portrait_path(p)))


def _write_jpeg(path: str, rgb) -> Dict[str, Any]:
    from PIL import Image  # noqa: PLC0415
    img = Image.fromarray(rgb)
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)            # re-encoded from pixels: no camera metadata comes along
    raw = buf.getvalue()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_portrait_")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "width": img.size[0], "height": img.size[1]}


def _inside(box, crop) -> bool:
    t, r, b, l = box
    ct, cr, cb, cl = crop
    return not (r < cl or l > cr or b < ct or t > cb)


def _crop_rect(box, shape, margin: float):
    t, r, b, l = box
    h, w = shape[0], shape[1]
    side = max(r - l, b - t)
    m = int(side * margin)
    return (max(0, t - m), min(w - 1, r + m), min(h - 1, b + m), max(0, l - m))


def choose_face(faces: List[Dict[str, Any]], person_names: List[str], shape) -> Dict[str, Any]:
    """Which single face may be photographed, or why none.  Pure.
    {'face': dict}  or  {'outcome': 'face_not_found'|'ambiguous_faces'|'face_not_theirs'|'off_centre'}"""
    if not faces:
        return {"outcome": "face_not_found"}
    mine = {n.casefold() for n in person_names}
    h, w = shape[0], shape[1]
    if len(faces) > 1:
        owned = [f for f in faces if f.get("name") and f["name"].casefold() in mine]
        if len(owned) != 1:
            return {"outcome": "ambiguous_faces", "faces_seen": len(faces)}
        face = owned[0]
    else:
        face = faces[0]
        nm = face.get("name")
        if nm and nm.casefold() not in mine:
            return {"outcome": "face_not_theirs", "faces_seen": 1}
    t, r, b, l = face["box"]
    cx, cy = (l + r) / 2.0 / w, (t + b) / 2.0 / h
    if (b - t) / float(h) < MIN_FACE_FRAC:
        return {"outcome": "off_centre", "faces_seen": len(faces), "detail": "too small in frame"}
    if not (CENTRE_X[0] <= cx <= CENTRE_X[1] and CENTRE_Y[0] <= cy <= CENTRE_Y[1]):
        return {"outcome": "off_centre", "faces_seen": len(faces), "detail": "not centred"}
    if l < EDGE_PAD * w or t < EDGE_PAD * h or r > (1 - EDGE_PAD) * w or b > (1 - EDGE_PAD) * h:
        return {"outcome": "off_centre", "faces_seen": len(faces), "detail": "touches the frame edge"}
    return {"face": face, "faces_seen": len(faces)}


def crop_to_face(frame_bgr, face: Dict[str, Any], others: List[Dict[str, Any]]):
    """The pixels of ONE face (RGB), margin 45% of the face, shrunk to 15% if another face would intrude.
    Returns None if another face still intrudes (a bystander must not be in the picture)."""
    for margin in (0.45, 0.15):
        crop = _crop_rect(face["box"], frame_bgr.shape, margin)
        if not any(_inside(o["box"], crop) for o in others if o is not face):
            t, r, b, l = crop
            return frame_bgr[t:b + 1, l:r + 1, ::-1].copy()
    return None


def on_granted(person: Dict[str, Any], answer_ev: Dict[str, Any], env: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """A clear yes from this person: take the still.  The scope's one action.  Returns the outcome record."""
    channel = str(answer_ev.get("channel") or "web")
    if channel == "discord":
        avatar = env.get("avatar")
        if avatar is None:
            return {"outcome": "no_image_source", "success": False, "source": "none"}
        return _from_avatar(person, avatar, env)
    view_fn: Optional[Callable[[], Dict[str, Any]]] = env.get("frame_view")
    if view_fn is None:
        return {"outcome": "camera_unavailable", "success": False, "source": "camera"}
    detect = env.get("detect")
    if detect is None:
        import portrait_faces  # noqa: PLC0415
        detect = portrait_faces.detect
    sleep = env.get("sleep", time.sleep)
    last: Dict[str, Any] = {"outcome": "camera_unavailable"}
    for attempt in range(int(env.get("tries", CAPTURE_TRIES))):
        view = view_fn() or {}
        if view.get("sensing") == "camera_off":
            return {"outcome": "camera_off", "success": False, "source": "camera"}
        frame = view.get("frame") if view.get("ok", frame_ok(view)) else None
        if frame is None:
            last = {"outcome": "camera_unavailable"}
        else:
            faces = detect(frame)
            if faces is None:
                return {"outcome": "face_backend_unavailable", "success": False, "source": "camera"}
            pick = choose_face(faces, person["names"], frame.shape)
            if "face" in pick:
                rgb = crop_to_face(frame, pick["face"], faces)
                if rgb is None:
                    last = {"outcome": "ambiguous_faces", "faces_seen": len(faces)}
                else:
                    info = _write_jpeg(portrait_path(person), rgb)
                    return {"outcome": "captured", "success": True, "source": "camera", "faces_seen": pick["faces_seen"],
                            "path": PORTRAIT, "attempt": attempt + 1, **info}
            else:
                last = pick
                if pick["outcome"] in ("face_not_theirs",):
                    break                         # waiting will not change whose face it is
        if attempt + 1 < int(env.get("tries", CAPTURE_TRIES)):
            sleep(CAPTURE_GAP_S)
    last = dict(last)
    last.update(success=False, source="camera")
    last.setdefault("outcome", "camera_unavailable")
    return last


def frame_ok(view: Dict[str, Any]) -> bool:
    return view.get("frame") is not None


def _crop_avatar(rgb, env: Dict[str, Any]):
    """(pixels, cropped, faces_seen).  Exactly one face found and big enough -> crop to it (45% margin, as the camera path);
    none, several, too small, or no finder -> the whole avatar is kept as it is (it is the person's own choice of picture)."""
    detect = env.get("detect")
    if detect is None:
        try:
            import portrait_faces  # noqa: PLC0415
            detect = portrait_faces.detect
        except Exception:  # noqa: BLE001
            return rgb, False, None
    try:
        import numpy as np  # noqa: PLC0415
        faces = detect(np.ascontiguousarray(rgb[:, :, ::-1]))      # the finder takes a BGR frame
    except Exception:  # noqa: BLE001
        faces = None
    if faces is None:
        return rgb, False, None
    if len(faces) != 1:
        return rgb, False, len(faces)
    box = faces[0]["box"]
    h = rgb.shape[0]
    if (box[2] - box[0]) / float(h) < MIN_FACE_FRAC:
        return rgb, False, 1
    t, r, b, l = _crop_rect(box, rgb.shape, 0.45)
    return rgb[t:b + 1, l:r + 1].copy(), True, 1


def _from_avatar(person, avatar, env: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Discord has no camera.  The bridge side may supply the person's own avatar bytes (env['avatar'](person) -> bytes|None;
    portrait_avatar.make_fetcher, only with ASTRA_PORTRAIT_AVATAR=1).  Cropped to the face when exactly one is found."""
    def _none(reason: Optional[str] = None) -> Dict[str, Any]:
        out = {"outcome": "no_image_source", "success": False, "source": "avatar"}
        if reason:
            out["detail"] = str(reason)[:120]
        return out
    try:
        raw = avatar(person)
    except Exception:  # noqa: BLE001
        raw = None
    if not raw or len(raw) > 8_000_000:
        reason = None
        try:
            import portrait_avatar as _pa  # noqa: PLC0415
            reason = _pa.last_refusal
        except Exception:  # noqa: BLE001
            pass
        return _none(reason)
    try:
        from PIL import Image  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
        rgb = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
    except Exception:  # noqa: BLE001
        return _none("not a readable image")
    rgb, cropped, faces_seen = _crop_avatar(rgb, env or {})
    info = _write_jpeg(portrait_path(person), rgb)
    res = {"outcome": "captured", "success": True, "source": "avatar", "path": PORTRAIT, "cropped": cropped, **info}
    if faces_seen is not None:
        res["faces_seen"] = faces_seen
    return res


def on_withdraw(person: Dict[str, Any], env: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """Delete the portrait file(s).  Nothing else in the folder is touched; the ledger keeps the withdrawal.
    A file that cannot be removed (Windows: still open somewhere) is retried, then REPORTED in 'failed', never hidden."""
    deleted: List[str] = []
    failed: List[str] = []
    try:
        names = sorted(fn for fn in os.listdir(person["dir"])
                       if fn == PORTRAIT or (fn.startswith("portrait") and fn.lower().endswith((".jpg", ".jpeg", ".png"))))
    except OSError:
        names = []
    for fn in names:
        path = os.path.join(person["dir"], fn)
        for attempt in range(4):
            try:
                os.remove(path)
                deleted.append(fn)
                break
            except FileNotFoundError:
                deleted.append(fn)
                break
            except OSError:
                time.sleep(0.15)
        else:
            failed.append(fn)
    return {"deleted": deleted, "failed": failed}


SCOPE = core.register(core.Scope(
    name="portrait", label="picture", switch=SWITCH, ask_re=_ASK_RE, withdraw_re=_WITHDRAW_RE, bring_up_re=_BRING_UP_RE,
    on_granted=on_granted, on_withdraw=on_withdraw, fact_offer=fact_offer, fact_outcome=fact_outcome, confirm_re=_CONFIRM_RE))


def mode() -> str:
    return core.mode(SCOPE)


def on() -> bool:
    return mode() != "off"


# ----------------------------------------------------------------------------- app.py plumbing

_FACT: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("portrait_consent_fact", default=None)


def app_env(app_module: Any) -> Dict[str, Any]:
    """The camera and her model, as callables.  snap_view itself enforces the camera switch (commissioning)."""
    brain = getattr(app_module, "brain", None)

    def frame_view() -> Dict[str, Any]:
        eyes = getattr(getattr(brain, "artificer", None), "eyes", None)
        if eyes is None:
            return {"ok": False}
        return eyes.snap_view(still_mean_bar=-1.0, encode=False, include_frame=True) or {"ok": False}

    def llm(prompt: str, system: str, max_tokens: int) -> str:
        return brain.llm.query(prompt=prompt, system=system, temp=0.0, max_tokens=max_tokens, allow_type_fallback=False) or ""

    env: Dict[str, Any] = {"frame_view": frame_view}
    try:   # build 161 ASTRA_PORTRAIT_AVATAR: a Discord person's own avatar, fetched only inside on_granted (after a recorded yes)
        import portrait_avatar as _pa  # noqa: PLC0415
        if _pa.on():
            env["avatar"] = _pa.make_fetcher()
    except Exception:  # noqa: BLE001
        pass
    if brain is not None and getattr(brain, "llm", None) is not None:
        env["llm"] = llm
    return env


def begin_turn(text: Any, *, speaker: Any, how: Any = "", channel: str = "web", addressed: Optional[str] = None,
               app_module: Any = None, env: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Call just before brain.think, while the cognitive lock is held (the model call and the camera are serialised
    by it).  Returns a turn handle, or None when the switch is off."""
    if not on():
        return None
    try:
        env = env if env is not None else app_env(app_module)
        res = core.process_inbound(SCOPE, speaker=speaker, text=text, how=how, channel=channel, addressed=addressed,
                                   llm=env.get("llm"), env=env, now=now)
        fact = res.get("fact") if res else None
        return {"speaker": speaker, "how": how, "channel": channel, "fact": fact if mode() == "on" else None, "result": res}
    except Exception:  # noqa: BLE001
        return None


@contextlib.contextmanager
def turn_fact(turn: Optional[Dict[str, Any]]):
    tok = _FACT.set(turn.get("fact") if (turn and mode() == "on") else None)
    try:
        yield
    finally:
        _FACT.reset(tok)


def current_fact() -> Optional[str]:
    return _FACT.get() if mode() == "on" else None


def end_turn(turn: Optional[Dict[str, Any]], reply: Any, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Call after she has replied: her question, if she asked one, becomes a pending request."""
    if turn is None or not on():
        return None
    try:
        names: List[str] = []
        try:
            import people  # noqa: PLC0415
            names = list(people.known_names())
        except Exception:  # noqa: BLE001
            names = []
        return core.process_reply(SCOPE, speaker=turn.get("speaker"), reply=reply, channel=turn.get("channel", "web"),
                                  how=turn.get("how", ""), known_names=names, now=now)
    except Exception:  # noqa: BLE001
        return None


# ----------------------------------------------------------------------------- People page (see portrait_ui.py)


def status(name: Any, now: Optional[float] = None) -> Dict[str, Any]:
    v = core.status_view(SCOPE, name, now)
    v["mode"] = mode()
    if v.get("known"):
        p = core.find_person(name)
        v["has_portrait"] = bool(p and os.path.isfile(portrait_path(p)))
    return v


def operator_delete(name: Any, by: str = "operator, People page", now: Optional[float] = None) -> Dict[str, Any]:
    """The operator removes a portrait from the People page.  Recorded as a withdrawal with its source."""
    p = core.find_person(name)
    if p is None:
        raise ValueError("Person is unknown.")
    res = on_withdraw(p, {}, now)
    core.append(p, {"ev": "withdrawal", "scope": SCOPE.name, "at": time.time() if now is None else now, "text": "",
                    "channel": "people page", "speaker_how": by, "tier": "operator", "deleted": res["deleted"], "failed": res.get("failed", [])})
    return res


def on_profile_deleted(name: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """person_memory.delete_profile hook: a portrait is their media too, so it goes with the profile.  Only acts when a
    portrait file or a ledger exists; the ledger stays (it is the record of what they agreed to and withdrew)."""
    import people_folders as pf  # noqa: PLC0415
    fid = pf.folder_id(name, entry)
    d = os.path.join(pf.people_dir(), fid)
    if not os.path.isdir(d):
        return {"deleted": []}
    person = {"key": name, "fid": fid, "dir": d, "person_id": str(entry.get("person_id") or ""), "names": [name], "kind": "person"}
    res = on_withdraw(person, {}, None)
    if res["deleted"] or os.path.isfile(os.path.join(d, core.LEDGER)):
        core.append(person, {"ev": "withdrawal", "scope": SCOPE.name, "text": "", "channel": "profile deleted",
                             "speaker_how": "operator deleted the profile", "tier": "operator", "deleted": res["deleted"], "failed": res.get("failed", [])})
    return res
