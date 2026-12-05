"""ASTRA_COVER_FACT (staged 27 Oct 2026; Jasper approved 17:55 GMT). Only the exact value "1" turns it on.

After a stroke has been laid, one plain fact is added to the stroke's result when the stroke visibly changed at
least half of the canvas: what share of the canvas it changed, and how many earlier strokes now sit wholly under
the part of it that covers what was there (opaque). Nothing is blocked, delayed or refused; the stroke, the
canvas, undo and every record are exactly as they would be without it.

How it is measured (from images brush.py already has; nothing is re-rendered from the stroke list):
  changed  : a pixel counts as changed when one of its R, G, B values moved by VISIBLE (8 of 255) or more
             between the canvas before the stroke and after it.
  covered  : the stroke is drawn a second time, on the inverse of the before-canvas (255 - each value). A pixel
             whose result is the same on both is one this stroke decided alone, whatever was under it.
  hidden   : an earlier stroke counts only when every pixel it could ever have touched lies inside the covered
             area. "Could have touched" is a box that contains the stroke (its geometry plus pen width, blur and
             a margin; the whole canvas for text, fill and any shape this file cannot bound). Counting walks
             back from the newest earlier stroke and stops counting once it passes a stroke that moves or reads
             pixels (fill, blur, blend) whose box is not inside the covered area. So the number is never more
             than the strokes truly hidden; it can be fewer when a stroke's box pokes outside the covered area
             although its marks do not.
"""
import os

SWITCH = "ASTRA_COVER_FACT"
VISIBLE = 8          # of 255, on any channel
THRESHOLD = 0.5      # share of the canvas the stroke must change before the fact is given
MARGIN = 3           # px around every box


def on():
    return os.environ.get(SWITCH, "") == "1"


def _box(xs, ys, pad):
    return [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]


def _op_box(op, w, h):
    """(box, reads_pixels): a box containing every pixel the op can change, or None for the whole canvas."""
    k = op.get("op")
    pad = MARGIN + float(op.get("width", 0) or 0) + 3.0 * float(op.get("blur", 0) or 0)
    reads = bool(op.get("blend"))
    if k in ("fill",):
        return None, True
    if k == "blur":
        b = op.get("box") or [0, 0, w, h]
        r = 3.0 * float(op.get("r", 0) or 0) + MARGIN
        return _box([b[0], b[2]], [b[1], b[3]], r), True
    if k in ("text", "wash", "custom") or op.get("gradient", {}).get("kind") == "radial" and "box" not in op:
        return None, reads
    if k in ("rect", "ellipse", "arc", "gradient", "band"):
        b = op.get("box")
        if not b or len(b) != 4:
            return None, reads
        return _box([b[0], b[2]], [b[1], b[3]], pad), reads
    if k in ("path", "curve", "poly"):
        pts = [tuple(p) for p in (op.get("points") or [])]
        if not pts:
            return None, reads
        mode = op.get("mode")
        try:
            import brush_plus as _bp
            if mode in ("quad", "cubic") and len(pts) in (3, 4):
                pts = _bp._bez(pts)
            elif mode == "smooth":
                pts = _bp._smooth(pts)
        except Exception:
            return None, reads
        return _box([p[0] for p in pts], [p[1] for p in pts], pad), reads
    if k == "spray":
        try:
            cx, cy = op["centre"]
            r = float(op["r"]) + float(op.get("dot", 1.5)) + pad
            return _box([cx], [cy], r), reads
        except Exception:
            return None, reads
    return None, True


def stroke_box(s, w, h):
    """(box or None for the whole canvas, reads_pixels) for one stroke as canvas.json holds it."""
    if s.get("plus"):
        boxes, reads = [], False
        for op in s.get("ops") or []:
            b, r = _op_box(op, w, h)
            reads = reads or r
            if b is None:
                return None, reads
            boxes.append(b)
        if not boxes:
            return None, reads
        return [min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)], reads
    k, a = s.get("shape"), s.get("args") or []
    pad = MARGIN + float(s.get("width", 0) or 0)
    try:
        if k == "wash":
            return None, False
        if k in ("line", "rect"):
            return _box([a[0], a[2]], [a[1], a[3]], pad), False
        if k == "curve":
            return _box([a[0], a[2], a[4]], [a[1], a[3], a[5]], pad), False
        if k in ("dot", "circle"):
            r = abs(float(a[2])) + pad
            return _box([a[0]], [a[1]], r), False
        if k == "poly":
            return _box([p[0] for p in a], [p[1] for p in a], pad), False
    except Exception:
        pass
    return None, True


def measure(before, after, s, earlier, w, h, draw):
    """(changed share 0..1, hidden count or None when not worked out). before/after are the RGB images brush.py
    rendered around the stroke; earlier is the stroke list before it; draw(img, s) lays s on an image."""
    share, idx = hidden_strokes(before, after, s, earlier, w, h, draw)
    return share, (None if idx is None else len(idx))


def hidden_strokes(before, after, s, earlier, w, h, draw):
    """(changed share, list of 0-based indices into earlier counted as hidden, or None below the threshold)."""
    import numpy as np
    from PIL import Image
    b = np.asarray(before.convert("RGB"), dtype=np.int16)
    a = np.asarray(after.convert("RGB"), dtype=np.int16)
    changed = float((np.abs(a - b).max(axis=2) >= VISIBLE).mean())
    if changed < THRESHOLD:
        return changed, None
    inv = Image.fromarray((255 - b).astype("uint8"), "RGB")
    a2 = np.asarray(draw(inv, s).convert("RGB"), dtype=np.int16)
    covered = (a2 == a).all(axis=2)
    if not covered.any():
        return changed, []
    cs = np.zeros((h + 1, w + 1), dtype=np.int64)
    cs[1:, 1:] = covered.astype(np.int64).cumsum(0).cumsum(1)
    full = bool(covered.all())

    def inside(box):
        if box is None:
            return full
        x0, y0 = max(0, int(box[0]) - 1), max(0, int(box[1]) - 1)
        x1, y1 = min(w, int(box[2]) + 2), min(h, int(box[3]) + 2)
        if x1 <= x0 or y1 <= y0:
            return False    # wholly off the canvas: not counted as under this stroke
        n = cs[y1, x1] - cs[y0, x1] - cs[y1, x0] + cs[y0, x0]
        return n == (x1 - x0) * (y1 - y0)

    hidden = []
    contained = True        # False once a later stroke that moves or reads pixels reaches outside the covered area
    for j in range(len(earlier) - 1, -1, -1):
        box, reads = stroke_box(earlier[j], w, h)
        ins = inside(box)
        if ins and contained:
            hidden.append(j)
        if reads and not ins:
            contained = False   # what it moved or read may carry older strokes' pixels outside the covered area
    return changed, hidden


def _pct(share):
    p = int(share * 100)
    return 100 if share >= 1.0 else min(p, 99)


def fact(shape, share, hidden):
    """The sentence added to the stroke's result, or '' below the threshold."""
    if share < THRESHOLD:
        return ""
    text = "This {} changed {}% of the canvas".format(shape, _pct(share))
    if hidden:
        text += "; {:,} earlier stroke{} {} now hidden under it".format(
            hidden, "" if hidden == 1 else "s", "is" if hidden == 1 else "are")
    return text + "."


def for_stroke(before, after, s, earlier, w, h, draw):
    """The fact for this stroke, or ''. Never raises."""
    try:
        if before is None or after is None:
            return ""
        share, hidden = measure(before, after, s, earlier, w, h, draw)
        return fact(s.get("shape", "stroke"), share, hidden)
    except Exception:
        return ""
