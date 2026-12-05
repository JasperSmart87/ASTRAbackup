"""astra_tools.brush_data -- my painting record, readable from an experiment.

ASTRA_DATA_BRUSH (default 1). Read-only: nothing here opens, paints, saves or
undoes; astra_tools/brush.py is the easel and is not imported. Every number
comes from what brush.py itself recorded:
  astra_workspace/brush/canvas.json        the latest canvas, every stroke's exact geometry
  astra_workspace/brush/canvas.png         that canvas as pixels
  astra_workspace/brush/sensorimotor.jsonl one row per stroke I made, refused or undid,
                                           on every canvas (shape, colour, alpha, width,
                                           bounding box 'roi', canvas_id, time) -- no
                                           exact coordinates: those are kept only for the
                                           latest canvas
  astra_workspace/brush/paintings/*.png    every painting I saved
  astra_workspace/brush/looks/*.png.json   what was seen/measured when I saved one

    from astra_tools import brush_data as bd
    import numpy as np
    from astra_tools.fractals import box_count_dimension
    cur = bd.current()                       # title, canvas_id, strokes (args + points)
    pts = bd.points()                        # (n,2) array along every stroke, 1 px apart
    hist = bd.history()                      # every stroke row on every canvas, oldest first
    bd.canvases()                            # per canvas_id: strokes, shapes, first/last time
    ps = bd.paintings()                      # saved paintings: file, title, saved_at, strokes
    m = bd.mask(ps[-1]['file'])              # bool array: pixels that differ from the ground
    print(box_count_dimension(bd.mask_points(m)))
A wash covers the whole canvas and has no line to sample: points() skips it
(and says so in skipped). Missing values are absent, never zero.
"""
from __future__ import annotations

import datetime
import io
import json
import math
import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional

_HERE = os.environ.get("ASTRA_DATA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DIR = os.path.join(_HERE, "astra_workspace", "brush")
_STATE = os.path.join(_DIR, "canvas.json")
_PNG = os.path.join(_DIR, "canvas.png")
_LOG = os.path.join(_DIR, "sensorimotor.jsonl")
_SAVED = os.path.join(_DIR, "paintings")
_LOOKS = os.path.join(_DIR, "looks")


def _require() -> None:
    if os.environ.get("ASTRA_DATA_BRUSH", "1") != "1":
        raise RuntimeError("ASTRA_DATA_BRUSH=0: reading my painting record is switched off.")


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def _read_json(p: str) -> Any:
    with io.open(p, encoding="utf-8-sig", errors="replace") as fh:
        return json.load(fh)


def _canvas_id(st: Dict[str, Any]) -> str:
    # Same derivation as brush_predictor.canvas_id, so current() joins history().
    import hashlib
    if st.get("canvas_id"):
        return str(st["canvas_id"])
    seed = "{}|{}|{}|{}".format(st.get("opened_ts"), st.get("width"), st.get("height"), st.get("title"))
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def _quad(x1, y1, cx, cy, x2, y2, n=24):
    # Same curve brush.py draws (its _quad), so sampled points lie on the paint.
    out = []
    for i in range(n + 1):
        t = i / float(n); u = 1.0 - t
        out.append((u * u * x1 + 2 * u * t * cx + t * t * x2, u * u * y1 + 2 * u * t * cy + t * t * y2))
    return out


def _densify(path: List[tuple], step: float, closed: bool = False) -> List[tuple]:
    if closed and path:
        path = list(path) + [path[0]]
    out: List[tuple] = []
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        n = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / step)))
        for i in range(n):
            t = i / float(n)
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    if path and not closed:
        out.append(tuple(path[-1]))
    return out


def stroke_points(stroke: Dict[str, Any], step: float = 1.0) -> List[tuple]:
    """Points `step` px apart along one stroke's line (line, curve) or edge
    (rect, poly, circle, dot). A wash has no line: []. Coordinates are canvas
    pixels, y downwards, exactly as brush.py drew them."""
    k = str(stroke.get("shape") or "")
    a = stroke.get("args") or []
    try:
        if k == "line":
            return _densify([(a[0], a[1]), (a[2], a[3])], step)
        if k == "curve":
            return _densify(_quad(a[0], a[1], a[2], a[3], a[4], a[5]), step)
        if k in ("dot", "circle"):
            r = float(a[2])
            n = max(8, int(math.ceil(2 * math.pi * r / step)))
            return [(a[0] + r * math.cos(2 * math.pi * i / n), a[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
        if k == "rect":
            x0, x1 = sorted((a[0], a[2])); y0, y1 = sorted((a[1], a[3]))
            return _densify([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], step, closed=True)
        if k == "poly":
            return _densify([tuple(p[:2]) for p in a], step, closed=True)
    except (IndexError, TypeError, ValueError):
        return []
    return []


def current() -> Dict[str, Any]:
    """The latest canvas (open or closed): title, size, ground, canvas_id,
    open/saved_to, and every stroke with index, shape, colour, alpha, width,
    args (exact) and points (sampled 1 px apart)."""
    _require()
    if not os.path.exists(_STATE):
        return {"exists": False, "strokes": []}
    st = _read_json(_STATE)
    out = {k: st.get(k) for k in ("title", "width", "height", "background", "open", "saved_to",
                                   "opened_ts", "closed_ts", "abandoned") if k in st}
    out["exists"] = True
    out["canvas_id"] = _canvas_id(st)
    out["png"] = _PNG if os.path.exists(_PNG) else None
    out["strokes"] = []
    for i, s in enumerate(st.get("strokes") or [], 1):
        if not isinstance(s, dict):
            continue
        d = {"index": i, "shape": s.get("shape"), "colour": s.get("colour"), "alpha": s.get("alpha"),
             "args": s.get("args")}
        if "width" in s:
            d["width"] = s["width"]
        d["points"] = stroke_points(s)
        out["strokes"].append(d)
    return out


def points(step: float = 1.0, shapes: Optional[List[str]] = None):
    """(n,2) numpy array of points along every stroke of the latest canvas.
    Also sets points.skipped to the stroke indices that had no line (washes)."""
    import numpy as np
    _require()
    pts, skipped = [], []
    for s in current()["strokes"]:
        if shapes and s["shape"] not in shapes:
            continue
        p = stroke_points(s, step) if step != 1.0 else s["points"]
        if p:
            pts.extend(p)
        else:
            skipped.append(s["index"])
    points.skipped = skipped
    return np.asarray(pts, dtype=float).reshape(-1, 2)


points.skipped = []


def history(canvas_id: Optional[str] = None, hours: Optional[float] = None,
            kind: str = "stroke") -> List[Dict[str, Any]]:
    """Rows of sensorimotor.jsonl, oldest first, flattened. kind: 'stroke'
    (laid down), 'refused' (did not parse, with what I wrote and why),
    'undone', or 'all'. Each: kind, ts, canvas_id, stroke_index, shape, and
    for strokes colour_rgb, alpha (0-1), width, roi [x0,y0,x1,y1], roi_centre,
    roi_area (share of canvas), before/after coverage and mean_rgb."""
    _require()
    out: List[Dict[str, Any]] = []
    if not os.path.exists(_LOG):
        return out
    cut = None
    if hours is not None:
        cut = datetime.datetime.now().timestamp() - hours * 3600
    with io.open(_LOG, encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            meta = r.get("meta") or {}
            k = "refused" if "refused" in r else "undone" if "undone" in r else "stroke"
            if kind != "all" and k != kind:
                continue
            if canvas_id and meta.get("canvas_id") != canvas_id:
                continue
            ts = meta.get("timestamp")
            if cut is not None and not (_num(ts) and ts >= cut):
                continue
            d: Dict[str, Any] = {"kind": k, "ts": ts, "canvas_id": meta.get("canvas_id"),
                                 "stroke_index": meta.get("stroke_index")}
            if k == "stroke":
                a = r.get("action") or {}
                d.update({"shape": a.get("shape"), "colour_rgb": a.get("colour_rgb"), "alpha": a.get("alpha"),
                          "width": a.get("width"), "roi_area": a.get("roi_area"), "roi": meta.get("roi"),
                          "happened": r.get("happened"), "place": meta.get("place")})
                roi = meta.get("roi")
                if isinstance(roi, list) and len(roi) == 4 and all(_num(v) for v in roi):
                    d["roi_centre"] = [(roi[0] + roi[2]) / 2.0, (roi[1] + roi[3]) / 2.0]
                for side, key in (("before", "before"), ("after", "observed")):
                    m = r.get(key) or {}
                    if "coverage" in m:
                        d[side + "_coverage"] = m["coverage"]
                    if "mean_rgb" in m:
                        d[side + "_mean_rgb"] = m["mean_rgb"]
            elif k == "refused":
                it = r.get("intent") or {}
                d.update({"shape": it.get("shape"), "raw": it.get("raw"), "reason": r.get("refused")})
            else:
                u = r.get("undone") or {}
                d.update({"shape": u.get("shape"), "colour": u.get("colour"), "alpha": u.get("alpha")})
            out.append(d)
    out.sort(key=lambda e: e["ts"] if _num(e.get("ts")) else 0)
    return out


def canvases() -> List[Dict[str, Any]]:
    """One summary per canvas_id in my stroke record, oldest first: strokes,
    refused, undone, shapes Counter, first_ts/last_ts; title where known
    (only the latest canvas keeps its title beside its id)."""
    _require()
    by: Dict[str, Dict[str, Any]] = {}
    for e in history(kind="all"):
        cid = e.get("canvas_id") or "?"
        c = by.setdefault(cid, {"canvas_id": cid, "strokes": 0, "refused": 0, "undone": 0,
                                "shapes": Counter(), "first_ts": None, "last_ts": None})
        c[e["kind"] if e["kind"] != "stroke" else "strokes"] += 1
        if e["kind"] == "stroke" and e.get("shape"):
            c["shapes"][e["shape"]] += 1
        if _num(e.get("ts")):
            c["first_ts"] = e["ts"] if c["first_ts"] is None else min(c["first_ts"], e["ts"])
            c["last_ts"] = e["ts"] if c["last_ts"] is None else max(c["last_ts"], e["ts"])
    cur = current()
    if cur.get("exists") and cur["canvas_id"] in by:
        by[cur["canvas_id"]]["title"] = cur.get("title")
    return sorted(by.values(), key=lambda c: c["first_ts"] or 0)


_STAMP = re.compile(r"^(\d{8})_(\d{6})_(.*)\.png$")


def paintings() -> List[Dict[str, Any]]:
    """Every saved painting, oldest first: file, name, title, saved_at, and
    (when a look was kept at save) strokes, measure, looked_text."""
    _require()
    looks: Dict[str, Dict[str, Any]] = {}
    if os.path.isdir(_LOOKS):
        for n in os.listdir(_LOOKS):
            if n.endswith(".png.json"):
                try:
                    looks[n[:-5]] = _read_json(os.path.join(_LOOKS, n))
                except (ValueError, OSError):
                    continue
    out = []
    if not os.path.isdir(_SAVED):
        return out
    for n in sorted(os.listdir(_SAVED)):
        if not n.lower().endswith(".png"):
            continue
        d: Dict[str, Any] = {"file": os.path.join(_SAVED, n), "name": n}
        m = _STAMP.match(n)
        if m:
            d["saved_at"] = datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp()
            d["title"] = m.group(3).replace("_", " ")
        lk = looks.get(n)
        if isinstance(lk, dict):
            for k in ("title", "saved_at", "strokes", "measure"):
                if k in lk:
                    d[k] = lk[k]
            texts = [x.get("text") for x in lk.get("looks") or [] if isinstance(x, dict) and x.get("text")]
            if texts:
                d["looked_text"] = texts[-1]
        out.append(d)
    out.sort(key=lambda d: d.get("saved_at") or 0)
    return out


def image(which: Optional[str] = None):
    """RGB numpy array (h,w,3, 0-255) of a saved painting (path or name from
    paintings()), or of the latest canvas when which is None/'current'."""
    import numpy as np
    from PIL import Image
    _require()
    p = _PNG if which in (None, "current") else str(which)
    if not os.path.isabs(p) and not os.path.exists(p):
        p = os.path.join(_SAVED, p)
    with Image.open(p) as im:
        return np.asarray(im.convert("RGB"))


def mask(which: Optional[str] = None, tol: int = 24, ground: Optional[tuple] = None):
    """Bool (h,w) array of painted pixels: those further than `tol` (max over
    R,G,B) from the ground colour. The ground is the most common colour in the
    image unless given -- a wash is ground, marks on top of it are not."""
    import numpy as np
    a = image(which).astype(int)
    if ground is None:
        flat = a.reshape(-1, 3)
        vals, counts = np.unique(flat, axis=0, return_counts=True)
        ground = tuple(int(v) for v in vals[counts.argmax()])
    diff = np.abs(a - np.asarray(ground, dtype=int).reshape(1, 1, 3)).max(axis=2)
    return diff > tol


def mask_points(m):
    """(n,2) float array of (x, y) for every True pixel of a mask."""
    import numpy as np
    ys, xs = np.nonzero(np.asarray(m))
    return np.column_stack([xs, ys]).astype(float)


def help_text() -> str:
    return __doc__ or ""


__all__ = ["current", "points", "stroke_points", "history", "canvases", "paintings",
           "image", "mask", "mask_points", "help_text"]
