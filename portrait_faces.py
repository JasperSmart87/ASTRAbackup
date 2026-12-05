"""portrait_faces.py -- where the faces are in one frame, for the portrait scope only (build 80).

astra_faces.identify() answers WHO and whether they look at her; it does not say WHERE.  A portrait has to be cropped
to the one consenting face, so this module asks the same recogniser (astra_faces._lib(), the vendored dlib build or the
OpenCV YuNet/SFace fallback, both CPU) for boxes and matches each box against the references she already holds.
It reads astra_faces' state; it changes none of it.  Returns None when no recogniser is available.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def detect(frame_bgr) -> Optional[List[Dict[str, Any]]]:
    """[{'box': (top, right, bottom, left), 'name': str|None, 'matched': bool}] for every face, or None.
    name is set only when that face matches a reference of someone who allowed face recognition."""
    import astra_faces as af  # noqa: PLC0415
    fr = af._lib()
    if fr is None or frame_bgr is None:
        return None
    af._load_known()
    if getattr(frame_bgr, "ndim", 0) == 3 and frame_bgr.shape[2] >= 3:
        rgb = af._to_rgb_uint8(frame_bgr[:, :, ::-1])
    else:
        rgb = af._to_rgb_uint8(frame_bgr)
    if rgb is None:
        return None
    rgb, scale = af.fit_for_faces(rgb)
    boxes = list(fr.face_locations(rgb))
    encs = list(fr.face_encodings(rgb, boxes)) if boxes else []
    usable = len(encs) == len(boxes)          # the OpenCV backend can drop an unusable encoding: then no names at all
    boxes = af.scale_boxes(boxes, scale)
    out: List[Dict[str, Any]] = []
    for i, box in enumerate(boxes):
        name = None
        if usable and af._known_encodings:
            hit = fr.compare_faces(af._known_encodings, encs[i], tolerance=af._TOLERANCE)
            if True in hit:
                name = af._known_names[hit.index(True)]
        out.append({"box": tuple(int(v) for v in box), "name": name, "matched": usable})
    return out
