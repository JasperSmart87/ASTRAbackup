"""
astra_faces.py -- who is in front of her, and are they looking at her.

Ported from Vesper (Run 57, 2026-07-18; Jasper: "she could read faces too...
use anything that would improve Astra"). Vesper's senses.py carried two
faculties worth bringing home: face IDENTIFICATION against known people
(reference photos in known_faces/, filename = person's name) and a gaze
heuristic (eye/nose geometry) that tells her whether the person is looking
AT her. Both run on face_recognition/dlib -- no torch, no ComfyUI -- so they
work even while torchvision is version-locked and the visual cortex is
dormant.

Degrades gracefully at every step: no library -> "", no camera frame -> "",
no faces -> "". Never raises into the observation path.
Kill-switch: ASTRA_FACES=0.
"""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

from log import get_logger

log = get_logger("FACES")

KNOWN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "known_faces")
_TOLERANCE = 0.55            # Vesper's tuned value


def _to_rgb_uint8(img):
    """Force dlib-friendly 8-bit RGB (or gray) contiguous array.

    Live 2026-08-02: JPEGs looked RGB in PIL but dlib-binary rejects numpy 2.x
    arrays as "Unsupported image type". Also handles RGBA/CMYK/LA and BGR
    frames from OpenCV. Returns None if conversion fails.
    """
    try:
        import numpy as _np
    except Exception:
        return None
    if img is None:
        return None
    try:
        arr = _np.asarray(img)
    except Exception:
        return None
    if arr.ndim == 2:
        out = _np.ascontiguousarray(arr, dtype=_np.uint8)
        return out
    if arr.ndim != 3:
        return None
    # drop alpha / take first 3 channels
    if arr.shape[2] >= 4:
        # RGBA -> RGB (premultiply not needed for face id)
        arr = arr[:, :, :3]
    elif arr.shape[2] == 1:
        arr = arr[:, :, 0]
        return _np.ascontiguousarray(arr, dtype=_np.uint8)
    elif arr.shape[2] != 3:
        return None
    if arr.dtype != _np.uint8:
        # float images often 0..1
        amax = float(arr.max()) if arr.size else 0.0
        if amax <= 1.5:
            arr = (arr * 255.0).clip(0, 255)
        arr = arr.astype(_np.uint8)
    return _np.ascontiguousarray(arr)


FACE_MAX_EDGE = 720


def fit_for_faces(frame, max_edge: int = FACE_MAX_EDGE):
    """Downscale a large frame for the face detector. Works at any input size.

    Returns (frame, scale_to_original) so box coordinates can be mapped back.
    scale_to_original is 1.0 when no resize happened.
    """
    if frame is None:
        return None, 1.0
    try:
        shape = frame.shape
        if len(shape) < 2:
            return frame, 1.0
        height, width = int(shape[0]), int(shape[1])
        edge = max(height, width)
        limit = int(max_edge) if max_edge else FACE_MAX_EDGE
        if limit <= 0 or edge <= limit:
            return frame, 1.0
        scale = edge / float(limit)
        new_w = max(1, int(round(width / scale)))
        new_h = max(1, int(round(height / scale)))
        try:
            import cv2
            resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
        except Exception:
            return frame, 1.0
        return resized, (width / float(new_w))
    except Exception:
        return frame, 1.0


def scale_boxes(boxes, scale_to_original: float):
    """Map (top, right, bottom, left) boxes from a resized frame back to the original."""
    try:
        s = float(scale_to_original)
    except (TypeError, ValueError):
        return list(boxes or [])
    if not boxes or abs(s - 1.0) < 1e-9:
        return [tuple(box) for box in boxes]
    out = []
    for box in boxes:
        out.append(tuple(int(round(float(v) * s)) for v in box))
    return out


_fr = None                   # lazily imported face_recognition module
_fr_failed = False
_known_encodings: list = []
_known_names: List[str] = []
_loaded = False

# ---- ASTRA_FACE_OOM_BACKOFF (Wren, 21 Oct 2026; Jasper approved 11:00) ----
# 20 Oct: 25 "bad allocation" warnings, one per frame, while memory was short. On: an out-of-memory failure
# pauses face reading 5 s, doubling each time it happens again (cap 5 min); one log line per step; the first
# success resets it. While paused identify() returns [] -- the same answer as any failure, so callers see no
# new shape. Off: every frame tries and warns, as before.
import time as _oom_time

_OOM_FIRST_S = 5.0
_OOM_CAP_S = 300.0
_oom = {"until": 0.0, "delay": 0.0, "steps": 0}


def _oom_on() -> bool:
    return os.environ.get("ASTRA_FACE_OOM_BACKOFF", "0").strip().lower() in ("1", "on", "true", "yes")


def _is_oom(error) -> bool:
    if isinstance(error, MemoryError):
        return True
    text = str(error).lower()
    return "bad allocation" in text or "bad_alloc" in text or "out of memory" in text


def _oom_paused() -> bool:
    return _oom["steps"] > 0 and _oom_time.monotonic() < _oom["until"]


def _oom_step(error) -> None:
    _oom["delay"] = _OOM_FIRST_S if _oom["steps"] == 0 else min(_OOM_CAP_S, _oom["delay"] * 2.0)
    _oom["steps"] += 1
    _oom["until"] = _oom_time.monotonic() + _oom["delay"]
    log.warning(f"[FACES] identify out of memory ({type(error).__name__}: {str(error)[:80]}); "
                f"face reading paused {_oom['delay']:.0f}s (step {_oom['steps']}, ASTRA_FACE_OOM_BACKOFF)")


def _oom_reset() -> None:
    if _oom["steps"]:
        log.info(f"[FACES] face reading back after {_oom['steps']} out-of-memory pause(s)")
    _oom.update(until=0.0, delay=0.0, steps=0)


def _lib():
    """Import face_recognition once; remember failure quietly.

    Prefer the vendored tree at face_recognition-master/ (no pip name needed).
    Still needs dlib + face_recognition_models on the system.
    """
    global _fr, _fr_failed
    if _fr is None and not _fr_failed:
        try:
            import sys as _sys
            _root = os.path.dirname(os.path.abspath(__file__))
            _vendored = os.path.join(_root, "face_recognition-master")
            if os.path.isdir(os.path.join(_vendored, "face_recognition")):
                if _vendored not in _sys.path:
                    _sys.path.insert(0, _vendored)
            import face_recognition as _m  # noqa: PLC0415
            _fr = _m
            log.info(
                f"[FACES] face_recognition ONLINE "
                f"(from {_m.__file__ if hasattr(_m, '__file__') else 'import'})"
            )
        except BaseException as e:  # noqa: BLE001 - face_recognition prints + quit()s
            # (raising SystemExit, NOT Exception) when its face_recognition_models
            # package is missing; catch BaseException so a missing recogniser goes
            # DORMANT instead of crashing my whole observe/vision cycle.
            try:
                from face_backend import OpenCVFaces
                _fr = OpenCVFaces()
                log.info("[FACES] OpenCV YuNet/SFace online (CPU).")
                return _fr
            except Exception as fallback_error:
                log.warning(f"[FACES] OpenCV backend unavailable: {fallback_error}")
            _fr_failed = True
            log.info(
                f"[FACES] face_recognition unavailable ({type(e).__name__}: {e}) -- "
                f"face reading dormant (vision still works). "
                f"Vendored tree: face_recognition-master/. Needs: "
                f"pip install dlib face_recognition_models"
            )
    return _fr


def _load_known() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    fr = _lib()
    if fr is None:
        return
    import person_memory
    import numpy as np
    from PIL import Image
    references = []
    if os.path.isdir(KNOWN_DIR):
        for filename in sorted(os.listdir(KNOWN_DIR)):
            name, ext = os.path.splitext(filename)
            if ext.lower() in (".jpg", ".jpeg", ".png") and person_memory.permitted(name, "face"):
                references.append((name, os.path.join(KNOWN_DIR, filename)))
    references.extend(person_memory.face_references())
    grouped = {}
    for name, path in references:
        try:
            rgb = _to_rgb_uint8(Image.open(path).convert("RGB"))
            boxes = fr.face_locations(rgb)
            encs = fr.face_encodings(rgb, boxes)
            if len(boxes) != 1 or len(encs) != 1:
                log.warning(f"[FACES] skipped ambiguous or unusable reference for {name}")
                continue
            grouped.setdefault(name, []).append(encs[0])
        except Exception as error:
            log.warning(f"[FACES] reference unavailable for {name}: {error}")
    _known_names.clear()
    _known_encodings.clear()
    for name, encodings in grouped.items():
        mean = np.mean(encodings, axis=0)
        # SFace features use cosine; dlib features use Euclidean distance.
        if type(fr).__name__ == "OpenCVFaces":
            mean = mean / max(float(np.linalg.norm(mean)), 1e-9)
        _known_names.append(name)
        _known_encodings.append(mean)
    log.info(f"[FACES] loaded {len(_known_names)} permitted person reference(s).")


def gaze_centered(left_eye, right_eye, nose_tip) -> bool:
    """Vesper's heuristic, kept verbatim in spirit: the nose sits centered
    between the eyes horizontally and just below them vertically when the
    person faces the camera. Pure math -- unit-testable without any lib."""
    try:
        left_x = left_eye[0][0]
        right_x = right_eye[3][0]
        nose_x, nose_y = nose_tip[0][0], nose_tip[0][1]
        span = right_x - left_x
        if span == 0:
            return False
        ratio = (nose_x - left_x) / span
        if not (0.35 < ratio < 0.65):
            return False
        avg_eye_y = (sum(p[1] for p in left_eye) / len(left_eye)
                     + sum(p[1] for p in right_eye) / len(right_eye)) / 2
        vert = (nose_y - avg_eye_y) / span
        return -0.1 < vert < 0.25
    except Exception:  # noqa: BLE001
        return False


def identify(frame_bgr) -> List[Tuple[str, bool]]:
    """[(name, looking_at_camera)] for every face in a BGR frame.
    Unknown faces are named 'someone unfamiliar'."""
    fr = _lib()
    if fr is None or frame_bgr is None:
        return []
    if _oom_on() and _oom_paused():
        return []
    _load_known()
    try:
        import numpy as _np
        # OpenCV frames are BGR; convert to RGB and force dlib-safe dtype.
        if frame_bgr is None:
            return []
        if getattr(frame_bgr, "ndim", 0) == 3 and frame_bgr.shape[2] >= 3:
            rgb = _to_rgb_uint8(frame_bgr[:, :, ::-1])
        else:
            rgb = _to_rgb_uint8(frame_bgr)
        if rgb is None:
            return []
        rgb, _scale = fit_for_faces(rgb)
        locs = fr.face_locations(rgb)
        if not locs:
            if _oom_on():
                _oom_reset()
            return []
        encs = fr.face_encodings(rgb, locs)
        landmarks = fr.face_landmarks(rgb)
        out = []
        for i, enc in enumerate(encs):
            name = "someone unfamiliar"
            if _known_encodings:
                matches = fr.compare_faces(_known_encodings, enc,
                                           tolerance=_TOLERANCE)
                if True in matches:
                    name = _known_names[matches.index(True)]
            looking = False
            if i < len(landmarks):
                lm = landmarks[i]
                if all(k in lm for k in ("left_eye", "right_eye", "nose_tip")):
                    looking = gaze_centered(lm["left_eye"], lm["right_eye"],
                                            lm["nose_tip"])
            out.append((name, looking))
        if _oom_on():
            _oom_reset()
        return out
    except Exception as e:  # noqa: BLE001
        if _oom_on() and _is_oom(e):
            _oom_step(e)
            return []
        log.warning(f"[FACES] identify suppressed: {e}")
        return []


def describe(frame_bgr) -> str:
    """One human sentence for the observation stream, or ''."""
    if os.environ.get("ASTRA_FACES", "1") != "1":
        return ""
    faces = identify(frame_bgr)
    if not faces:
        return ""
    bits = []
    for name, looking in faces:
        bits.append(f"{name} is present"
                    + (" and looking at me" if looking else ""))
    return "FACES: " + "; ".join(bits) + "."


def _decode_b64(base64_jpeg: str):
    """b64 jpeg -> BGR frame, or None. Shared by observing and learning."""
    try:
        import base64 as _b64
        import numpy as _np
        import cv2 as _cv2
        raw = _np.frombuffer(_b64.b64decode(base64_jpeg), dtype=_np.uint8)
        frame = _cv2.imdecode(raw, _cv2.IMREAD_COLOR)
        if frame is None:
            return None
        return _np.ascontiguousarray(frame, dtype=_np.uint8)
    except Exception as e:  # noqa: BLE001
        log.debug(f"[FACES] frame would not decode: {e}")
        return None


def _enroll_consent_on() -> bool:
    """ASTRA_ENROLL_CONSENT_CHECK: unset/0 = off (today); 1/on/yes/true = check. Default off in code."""
    return os.environ.get("ASTRA_ENROLL_CONSENT_CHECK", "0").strip().lower() in ("1", "on", "yes", "true")


def _may_enroll_face(name: str):
    """Same rule as person_memory.enroll_face: a person profile with biometric face consent.

    Reads the book under people._LOCK (an RLock, so a caller already holding it is safe).
    Does not use profile(), whose Discord view omits consent fields.
    Returns (True, canonical_name) or (False, honest reason).
    """
    try:
        import people as _people
        import person_memory as _pm
        with _people._LOCK:
            try:
                key, entry = _pm._find(_people._load(), name)
            except ValueError:
                return False, "I do not have a person by that name, so I cannot have their permission"
            try:
                _pm._human_reference(entry)
            except ValueError:
                return False, "biometric enrollment is for person profiles, not agent representations"
            if entry.get("biometric_consent", {}).get("face") is not True:
                return False, "they have not given permission to keep a face reference"
            return True, key
    except Exception as error:  # noqa: BLE001
        return False, f"I could not check whether they have given permission ({type(error).__name__})"


def enroll_b64(name: str, base64_jpeg: str) -> bool:
    """Learn one face, because somebody told me whose it is.

    When ASTRA_ENROLL_CONSENT_CHECK is on, this refuses (and logs why) unless the
    named person has biometric face consent, matching person_memory.enroll_face.
    Off, a write is still not loaded for recognition without that consent (_load_known).

    Until now the only way I could come to know a face was for a person to
    drop a named jpg into known_faces/ while I was not running. So a name I
    was given stayed testimony forever -- I could be TOLD who someone was and
    never be able to check it by sight afterwards, which is precisely the gap
    my own record shows for Claude: four turns, all of them "said so", none
    of them ever confirmed.

    Exactly one face, or nothing. A frame with two people in it cannot teach
    me which of them the name belongs to, and guessing would put a wrong face
    under a real name -- the same fault as a wrong speaker, in a place that is
    much harder to notice later.
    """
    global _loaded
    name = "".join(c for c in str(name or "").strip()
                   if c.isalnum() or c in " _-")[:40].strip()
    if not name:
        return False
    if _enroll_consent_on():
        # build 80 (ASTRA_ENROLL_CONSENT_CHECK): the same rule as person_memory.enroll_face.
        # Off (unset/0): today's unguarded write. _load_known already ignores an unconsented jpg;
        # this refuses to write one. There is no in-tree caller (the /people upload path uses
        # enroll_face, which already checks). A second check on a consented person is a no-op.
        ok, why = _may_enroll_face(name)
        if not ok:
            log.info(f"[FACES] I did not learn {name}: {why}.")
            return False
    fr = _lib()
    if fr is None:
        log.debug("[FACES] I cannot learn a face without my eyes' library.")
        return False
    frame = _decode_b64(base64_jpeg)
    if frame is None:
        return False
    try:
        import cv2 as _cv2
        rgb = _to_rgb_uint8(frame[:, :, ::-1])
        boxes = fr.face_locations(rgb)
        if len(boxes) != 1:
            log.info(f"[FACES] I did not learn {name}: I can see "
                     f"{len(boxes)} face(s) and a name only fits one.")
            return False
        if not fr.face_encodings(rgb, boxes):
            log.info(f"[FACES] I could see a face for {name} but could not "
                     f"hold on to it.")
            return False
        os.makedirs(KNOWN_DIR, exist_ok=True)
        path = os.path.join(KNOWN_DIR, f"{name}.jpg")
        if os.path.exists(path):
            log.debug(f"[FACES] I already know a {name}.")
            return False
        if not _cv2.imwrite(path, frame):
            return False
        # Forget that I have finished loading, so the new face is mine now
        # rather than after the next restart.
        _loaded = False
        _known_encodings.clear()
        _known_names.clear()
        _load_known()
        log.info(f"[FACES] I have learned {name}'s face. I was told the name "
                 f"and could see exactly one person, so I can check it by "
                 f"sight from now on instead of taking it on trust.")
        return True
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FACES] I could not learn {name}: {e}")
        return False


def known_face_names() -> List[str]:
    _load_known()
    return list(_known_names)


def observe_b64(base64_jpeg: str):
    """One detection pass, both shapes: (sentence, [(name, looking), ...]).

    The sentence is what the observation stream already uses; the tuples
    are for callers that need the IDENTITY. Live 2026-08-12: FACES logged
    'Jasper is present' all afternoon while her urge to be looked at went
    unanswered, because the name was flattened into prose here and nothing
    downstream could tell being seen from an empty room. Never raises.
    """
    try:
        import base64 as _b64
        import numpy as _np
        import cv2 as _cv2
        raw = _np.frombuffer(_b64.b64decode(base64_jpeg), dtype=_np.uint8)
        frame = _cv2.imdecode(raw, _cv2.IMREAD_COLOR)
        if frame is None:
            return "", []
        frame = _np.ascontiguousarray(frame, dtype=_np.uint8)
        if os.environ.get("ASTRA_FACES", "1") != "1":
            return "", []
        faces = identify(frame)
        if not faces:
            return "", []
        bits = []
        for name, looking in faces:
            bits.append(f"{name} is present"
                        + (" and looking at me" if looking else ""))
        return "FACES: " + "; ".join(bits) + ".", faces
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FACES] observe_b64 suppressed: {e}")
        return "", []


def describe_b64(base64_jpeg: str) -> str:
    """Same, from the base64 JPEG the eyes already produce."""
    return observe_b64(base64_jpeg)[0]
