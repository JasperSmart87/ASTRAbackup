"""What a stroke will do to the canvas, learned from strokes I have made.

Before a wash goes down I say what I think it will do to the pixels; then I
look at what it actually did, and the gap between those two numbers is what
teaches me. Nothing here reads or writes language: the prediction is a vector,
the outcome is measured off the image, and the error is arithmetic. My eyes
(`_look`) still describe the canvas in words, but that description is not the
signal -- it never touches this file.

v1 learns WASH only. Every accepted stroke is recorded, but only washes carry a
prediction and only washes train the model. A wash is the one action whose
consequence I demonstrably could not predict: on 2026-08-31 I glazed a 21-stroke
painting flat under six of them.

This is a forward model, not a controller. It says what will happen if I do the
thing I have already chosen. It does not yet choose.

    before pixels + action  ->  after pixels

Targets, all in 0-1, measured inside the stroke's region of interest:

    mean_rgb (3)   what colour that patch is
    std_rgb  (3)   how much variation is left in it -- this is the number that
                   falls when a wash mutes the marks underneath
    coverage (1)   fraction of the patch that is not still bare ground
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import numbers
import tempfile
from atomic_io import replace_with_retry
from retained_state import finite, json_finite, StateReadError
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_DIR = os.path.join(_HERE, "astra_workspace", "brush")
_MODEL = os.path.join(_DIR, "predictor.joblib")
_LOCK = os.path.join(_DIR, "predictor.lock")
_LOG = os.path.join(_DIR, "sensorimotor.jsonl")

SCHEMA_VERSION = 1
FEATURE_VERSION = 1
MODEL_VERSION = 1

# Below this many real washes I say nothing rather than invent a number.
COLD_START_N = 12

# Pinned by the mechanism test (Test/test_brush_predictor.py). Changing either
# of these changes what the gates measured, so they move together with a new
# FEATURE_VERSION and a re-run of gate 5.
ETA0 = 0.05
SEED = 0

LOCK_TIMEOUT = 5.0

# Order is part of the on-disk format. Append only; never reorder.
SHAPES = ("line", "curve", "dot", "circle", "rect", "poly", "wash")

# mean_rgb(3) + std_rgb(3) + coverage(1)
TARGET_KEYS = ("mean_rgb", "std_rgb", "coverage")
N_TARGETS = 7

# A pixel counts as painted once it is this far off the bare ground.
_COVERAGE_EPS = 8.0 / 255.0


# --------------------------------------------------------------- measuring
def measure(img, roi, background="white"):
    """Mean, spread and coverage inside one rectangle of the canvas.

    Returns floats in 0-1 so every target shares a scale and one MAE over the
    seven of them means something.
    """
    import numpy as np
    from PIL import ImageColor

    arr = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    h, w = arr.shape[0], arr.shape[1]
    x0, y0, x1, y1 = _clamp_roi(roi, w, h)
    patch = arr[y0:y1, x0:x1, :]
    if patch.size == 0:
        patch = arr

    try:
        bg = np.asarray(ImageColor.getrgb(str(background))[:3],
                        dtype=np.float32) / 255.0
    except Exception:
        bg = np.ones(3, dtype=np.float32)

    off = np.abs(patch - bg.reshape(1, 1, 3)).max(axis=2)
    return {
        "mean_rgb": [float(v) for v in patch.reshape(-1, 3).mean(axis=0)],
        "std_rgb": [float(v) for v in patch.reshape(-1, 3).std(axis=0)],
        "coverage": float((off > _COVERAGE_EPS).mean()),
    }


def _clamp_roi(roi, w, h):
    x0, y0, x1, y1 = [int(round(v)) for v in roi]
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(x0 + 1, min(w, x1))
    y1 = max(y0 + 1, min(h, y1))
    return x0, y0, x1, y1


def stroke_roi(st, stroke, margin=4):
    """Where on the canvas this stroke can possibly have changed anything.

    A wash covers everything, so its ROI is the whole canvas. For every other
    shape it is the bounding box of its geometry plus the pen width, which
    keeps the measurement local instead of averaging the change away across a
    canvas that is mostly untouched.
    """
    w, h = int(st["width"]), int(st["height"])
    shape = stroke.get("shape")
    if shape == "wash":
        return [0, 0, w, h]

    a = stroke.get("args") or []
    pad = margin + int(stroke.get("width", 0) or 0)
    xs, ys = [], []
    try:
        if shape in ("line", "rect"):
            xs, ys = [a[0], a[2]], [a[1], a[3]]
        elif shape == "curve":
            xs, ys = [a[0], a[2], a[4]], [a[1], a[3], a[5]]
        elif shape in ("dot", "circle"):
            r = abs(float(a[2]))
            xs, ys = [a[0] - r, a[0] + r], [a[1] - r, a[1] + r]
        elif shape == "poly":
            xs = [p[0] for p in a]
            ys = [p[1] for p in a]
    except Exception:
        return [0, 0, w, h]
    if not xs or not ys:
        return [0, 0, w, h]
    return [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]


def action_of(st, stroke):
    """The stroke as numbers, in the shape the tuple records and the model reads."""
    from PIL import ImageColor
    try:
        rgb = [c / 255.0 for c in ImageColor.getrgb(str(stroke.get("colour")))[:3]]
    except Exception:
        rgb = [0.0, 0.0, 0.0]
    shape = stroke.get("shape")
    one_hot = [1 if shape == s else 0 for s in SHAPES]
    w, h = float(st["width"]), float(st["height"])
    roi = stroke_roi(st, stroke)
    x0, y0, x1, y1 = _clamp_roi(roi, int(w), int(h))
    return {
        "shape": shape,
        "shape_one_hot": one_hot,
        "colour_rgb": rgb,
        "alpha": float(stroke.get("alpha", 255)) / 255.0,
        "width": float(stroke.get("width", 0) or 0),
        "roi_area": float((x1 - x0) * (y1 - y0)) / max(1.0, w * h),
    }


def canvas_id(st):
    """A stable id for this canvas without changing what `open` writes.

    Derived rather than stored so the canvas currently open gets one too, and
    so no state file has to be migrated for the log to be joinable.
    """
    existing = (st or {}).get("canvas_id")
    if existing:
        return str(existing)
    seed = "{}|{}|{}|{}".format(
        (st or {}).get("opened_ts"), (st or {}).get("width"),
        (st or {}).get("height"), (st or {}).get("title"))
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def pixels_sha256(img):
    import numpy as np
    return hashlib.sha256(
        np.asarray(img.convert("RGB"), dtype="uint8").tobytes()).hexdigest()


# --------------------------------------------------------------- features
def _vector(value, length, label):
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ValueError(f"{label} must have {length} values")
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, numbers.Real):
            raise ValueError(f"{label} must contain typed finite numbers")
        f = float(v)
        if not math.isfinite(f):
            raise ValueError(f"{label} must contain finite numbers")
        out.append(f)
    return out


def _count(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def features(before, action, n_washes_before):
    """Input vector for the wash model.

    The interaction terms are not decoration. Alpha compositing is

        after = before*(1-alpha) + colour*alpha

    which is linear in `before*alpha` and `colour*alpha` and NOT linear in
    `before`, `colour`, `alpha` on their own. Without these products a linear
    model cannot express the rule at all -- measured on synthetic blends, raw
    features plateau at MAE 0.0923 while these reach 0.0387.

    The rule itself is still not written down anywhere: the model is only given
    a basis in which the rule is expressible, and has to find the coefficients.
    """
    b = target_vector(before)
    c = _vector(action["colour_rgb"], 3, "colour_rgb")
    al = finite(action["alpha"])
    if al is None or not 0 <= al <= 1 or any(not 0 <= v <= 1 for v in c):
        raise ValueError("invalid wash colour or alpha")
    _count(n_washes_before, "n_washes_before")
    _nw = float(n_washes_before)
    if _consolidate_safe_on():
        # Unscaled, a canvas 18 washes deep drove the constant-rate SGD to
        # weights of ~1e11 on 18 Oct. Capped, training and prediction share
        # the same input; the 73-wash model never saw more than 4.
        _nw = float(min(n_washes_before, N_WASHES_CAP))
    return (b + c + [al, _nw]
            + [v * al for v in b]
            + [v * al for v in c])


def target_vector(obs):
    v = (_vector(obs["mean_rgb"], 3, "mean_rgb")
         + _vector(obs["std_rgb"], 3, "std_rgb")
         + _vector([obs["coverage"]], 1, "coverage"))
    if any(not 0 <= x <= 1 for x in v):
        raise ValueError("observed fractions must be within 0..1")
    return v


def target_dict(vec):
    v = _vector(list(vec), N_TARGETS, "target")
    return {"mean_rgb": v[0:3], "std_rgb": v[3:6], "coverage": v[6]}


def mae(a, b):
    va, vb = target_vector(a), target_vector(b)
    return sum(abs(x - y) for x, y in zip(va, vb)) / float(len(va))


# --------------------------------------------------------------- artifact
def _blank():
    return {
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "model_version": MODEL_VERSION,
        "model": None,
        "n_samples": 0,
        "target_sum": [0.0] * N_TARGETS,
        "recent": [],
        "consolidated_at": 0,
        "alpha_min": None,
        "alpha_max": None,
        "contrast_min": None,
        "contrast_max": None,
        "last_feedback": None,
        "eta0": ETA0,
        "seed": SEED,
    }


def _validate_artifact(art):
    if isinstance(art, dict) and art.get("state_unavailable"):
        raise ValueError("existing model state unavailable")
    if not isinstance(art, dict):
        raise ValueError("model artifact must be an object")
    for key, version in (("schema_version", SCHEMA_VERSION),
                         ("feature_version", FEATURE_VERSION), ("model_version", MODEL_VERSION)):
        if type(art.get(key)) is not int or art[key] != version:
            raise ValueError(f"incompatible {key}; existing model retained")
    n = _count(art.get("n_samples"), "n_samples")
    c = _count(art.get("consolidated_at", 0), "consolidated_at")
    if c > n or (n > 0 and art.get("model") is None):
        raise ValueError("inconsistent model sample counts")
    sums = _vector(art.get("target_sum"), N_TARGETS, "target_sum")
    if any(v < 0 or v > n for v in sums):
        raise ValueError("target sums are inconsistent with measured fractions")
    for key in ("alpha_min", "alpha_max", "contrast_min", "contrast_max"):
        if art.get(key) is not None and finite(art[key]) is None:
            raise ValueError("invalid model bounds")
    if not isinstance(art.get("recent", []), list):
        raise ValueError("invalid model feedback")
    feedback = list(art.get("recent", []))
    if art.get("last_feedback") is not None:
        feedback.append(art["last_feedback"])
    for row in feedback:
        if not isinstance(row, dict):
            raise ValueError("invalid feedback row")
        for field in ('model_mae', 'persistence_mae', 'running_mean_mae'):
            if row.get(field) is not None and (finite(row[field]) is None or not 0 <= row[field] <= 1):
                raise ValueError("invalid feedback error")
        for field in ('predicted_mean_rgb', 'observed_mean_rgb'):
            if row.get(field) is not None:
                _vector(row[field],3,field)
    json_finite({k: v for k, v in art.items() if k != "model"})


def load_artifact(*, strict=False):
    """Read the model without taking the lock.

    Safe because the writer never edits in place -- it writes a temp file and
    os.replace()s it, so a reader sees either the whole old artifact or the
    whole new one.
    """
    try:
        import joblib
        art = joblib.load(_MODEL)
        _validate_artifact(art)
        base = _blank()
        base.update(art)
        return base
    except FileNotFoundError as exc:
        if not os.path.lexists(_MODEL):
            return _blank()
        if strict:
            raise StateReadError(f"existing model unreadable: {exc}") from exc
    except Exception as exc:
        if strict:
            raise StateReadError(f"existing model unavailable: {exc}") from exc
    blank = _blank()
    blank['state_unavailable'] = True
    return blank


# ASTRA_BRUSH_SAVE_FSYNC_FIX (unset or 0 = exactly the old behaviour):
# _save_artifact flushes through a writable handle, and a failed update() says
# why on stderr, at most once per reason per _SAVE_FAIL_EVERY seconds.
_SAVE_FAIL_EVERY = 600.0
_save_fail_last = {}
_save_fail_suppressed = {}


def _save_fsync_fix_on():
    return os.environ.get("ASTRA_BRUSH_SAVE_FSYNC_FIX", "").strip().lower() in ("1", "true", "yes", "on")


def _report_save_failure(reason):
    """Write '[BRUSH] model save failed: <reason>' (rate-limited). Never raises."""
    try:
        import sys
        import re
        text = str(reason)[:300]
        # Same failure, same key: a random temp name must not defeat the limit.
        key = re.sub(r"tmp[\w-]*\.joblib\.tmp", "tmp*.joblib.tmp", text)
        now = time.monotonic()
        last = _save_fail_last.get(key)
        if last is not None and now - last < _SAVE_FAIL_EVERY:
            _save_fail_suppressed[key] = _save_fail_suppressed.get(key, 0) + 1
            return False
        if key not in _save_fail_last and len(_save_fail_last) >= 50:
            _save_fail_last.clear()
            _save_fail_suppressed.clear()
        n = _save_fail_suppressed.pop(key, 0)
        _save_fail_last[key] = now
        extra = " ({} more since the last report)".format(n) if n else ""
        sys.stderr.write("[BRUSH] model save failed: {}{}\n".format(text, extra))
        sys.stderr.flush()
        return True
    except Exception:
        return False


# ASTRA_BRUSH_CONSOLIDATE_SAFE (unset or 0 = exactly the old behaviour):
# - features() caps n_washes_before at N_WASHES_CAP (training and prediction);
# - update() refuses to save a step that leaves non-finite or exploding weights;
# - consolidate() refuses a refit with bad weights, or one whose MAE on the
#   latest GUARD_WINDOW washes is worse than the current model's; the current
#   model is kept, one rate-limited line is written, and needs_consolidation()
#   waits for RETRY_AFTER_N more washes before trying again.
N_WASHES_CAP = 3
WEIGHT_BOUND = 50.0
GUARD_WINDOW = 20
RETRY_AFTER_N = 10
_GUARD_EVERY = 600.0
_guard_last = {}
_guard_suppressed = {}


def _consolidate_safe_on():
    return os.environ.get("ASTRA_BRUSH_CONSOLIDATE_SAFE", "").strip().lower() in ("1", "true", "yes", "on")


def _report_guard(kind, text):
    """'[BRUSH] <kind> rejected: <text>', once per kind per _GUARD_EVERY s. Never raises."""
    try:
        import sys
        now = time.monotonic()
        last = _guard_last.get(kind)
        if last is not None and now - last < _GUARD_EVERY:
            _guard_suppressed[kind] = _guard_suppressed.get(kind, 0) + 1
            return False
        n = _guard_suppressed.pop(kind, 0)
        _guard_last[kind] = now
        extra = " ({} more since the last report)".format(n) if n else ""
        sys.stderr.write("[BRUSH] {} rejected: {}{}\n".format(kind, str(text)[:300], extra))
        sys.stderr.flush()
        return True
    except Exception:
        return False


def _weights_ok(model):
    """(ok, why) -- every coefficient and intercept finite and within WEIGHT_BOUND."""
    try:
        import numpy as np
        ests = getattr(model, "estimators_", None)
        if not ests:
            return False, "model has no fitted estimators"
        worst = 0.0
        for e in ests:
            w = np.concatenate([np.ravel(e.coef_), np.ravel(e.intercept_)])
            if not np.all(np.isfinite(w)):
                return False, "non-finite weights"
            worst = max(worst, float(np.max(np.abs(w))))
        if worst > WEIGHT_BOUND:
            return False, "exploding weights (max |w| {:.3g} > {:g})".format(worst, WEIGHT_BOUND)
        return True, None
    except Exception as e:
        return False, "weights unreadable: {}: {}".format(type(e).__name__, e)


def _window_mae(model, rows):
    """MAE of a model over the given wash rows (predictions clipped to 0..1)."""
    import numpy as np
    X = np.asarray([features(r["before"], r["action"], r["meta"].get("n_washes_before", 0)) for r in rows], dtype=np.float64)
    Y = np.asarray([target_vector(r["observed"]) for r in rows], dtype=np.float64)
    with np.errstate(all="ignore"):
        P = np.clip(np.asarray(model.predict(X), dtype=np.float64), 0.0, 1.0)
    v = float(np.mean(np.abs(P - Y)))
    return v if math.isfinite(v) else float("inf")


def _save_artifact(art):
    import joblib
    _validate_artifact(art)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(_MODEL)), suffix='.joblib.tmp')
    os.close(fd)
    try:
        joblib.dump(art, tmp)
        if _save_fsync_fix_on():
            # Windows refuses to flush a read-only handle (Errno 9), so every
            # save since 6 Oct failed. Flush through a handle that can write.
            with open(tmp, 'r+b') as fh:
                fh.flush()
                os.fsync(fh.fileno())
        else:
            with open(tmp, 'rb') as fh:
                os.fsync(fh.fileno())
        replace_with_retry(tmp, _MODEL)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _new_model():
    from sklearn.linear_model import SGDRegressor
    from sklearn.multioutput import MultiOutputRegressor
    return MultiOutputRegressor(SGDRegressor(
        learning_rate="constant", eta0=ETA0, penalty=None,
        random_state=SEED, shuffle=False))


def predict(art, before, action, n_washes_before):
    """Predicted after-features, or None while still cold.

    Clipped to 0-1 because every target is a fraction and a linear model has no
    idea of that. The clipped value is what gets shown and what gets scored --
    scoring the unclipped one would flatter the model against a number nobody
    ever sees.
    """
    try:
        _validate_artifact(art)
        if art.get("model") is None or art["n_samples"] < COLD_START_N:
            return None
        import numpy as np
        x = np.asarray([features(before, action, n_washes_before)],
                       dtype=np.float64)
        y = art["model"].predict(x)[0]
        values = _vector(list(y), N_TARGETS, "prediction")
        return target_dict([min(1.0, max(0.0, v)) for v in values])
    except Exception:
        return None


def running_mean(art):
    """The mean of every target seen so far -- baseline 2 for gate 5."""
    try:
        _validate_artifact(art)
    except (ValueError, TypeError, KeyError):
        return None
    n = art["n_samples"]
    if n <= 0:
        return None
    return target_dict([s / float(n) for s in art.get("target_sum", [0.0] * N_TARGETS)])


def target_distance(state, target):
    """How far a canvas state is from what I want, over the keys I named.

    Only the keys present in `target` count. Asking for a colour says nothing
    about how flat I want it, and scoring the silence would invent a preference
    I never expressed.
    """
    parts = []
    try:
        for k in ("mean_rgb", "std_rgb"):
            if k in target:
                a, b = _vector(state[k],3,k), _vector(target[k],3,k)
                parts.extend(abs(x-y) for x,y in zip(a,b))
        if "coverage" in target:
            a,b = finite(state["coverage"]),finite(target["coverage"])
            if a is None or b is None:
                return None
            parts.append(abs(a-b))
    except (ValueError, TypeError, KeyError):
        return None
    if not parts:
        return None
    result = math.fsum(x/len(parts) for x in parts)
    return result if math.isfinite(result) else None


def choose(art, before, candidates, target, n_washes_before=0):
    """Rank candidate washes by predicted distance to `target`.

    Returns (best_index, ranked) where ranked is [(index, distance, predicted)]
    ascending. Returns (None, []) while cold: a model with nothing to go on must
    decline to advise rather than dress a guess as a recommendation.

    This RANKS. It does not lay a stroke, and nothing in the painting loop calls
    it -- she chooses what to paint.
    """
    try:
        _validate_artifact(art)
        if art.get("model") is None or art["n_samples"] < COLD_START_N:
            return None, []
    except (ValueError, TypeError, KeyError):
        return None, []
    ranked = []
    for i, action in enumerate(candidates):
        pred = predict(art, before, action, n_washes_before)
        if pred is None:
            continue
        d = target_distance(pred, target)
        if d is None:
            continue
        ranked.append((i, d, pred))
    if not ranked:
        return None, []
    ranked.sort(key=lambda r: r[1])
    return ranked[0][0], ranked


def contrast(before):
    """How much variation is on the canvas -- the thing a wash mutes."""
    try:
        s = _vector(before["std_rgb"],3,"std_rgb")
        return float(sum(s) / 3.0)
    except Exception:
        return None


def outside_experience(art, candidates, margin=0.10, before=None,
                       contrast_margin=0.05):
    """Indices of candidates using an alpha unlike anything I have laid.

    A ranking over these is extrapolation. It is still returned -- an
    out-of-range guess is worth having when it comes labelled as one -- but the
    caller is told, because the counter alone cannot tell the difference
    between twelve varied washes and twelve nearly identical ones.
    """
    lo, hi = finite(art.get("alpha_min")), finite(art.get("alpha_max"))
    if finite(margin) is None or finite(contrast_margin) is None or margin < 0 or contrast_margin < 0:
        return list(range(len(candidates)))
    if lo is None or hi is None:
        # No record of what has been laid. Everything is unvouched-for, which
        # is NOT the same claim as "stronger than anything I have laid" --
        # callers must not word it that way.
        return list(range(len(candidates)))

    # A canvas unlike any she has washed over makes EVERY candidate a guess,
    # however ordinary its alpha. Her three real washes were all on a flat
    # canvas, so a wash over finished work is exactly this case.
    clo, chi = finite(art.get("contrast_min")), finite(art.get("contrast_max"))
    if before is not None and clo is not None and chi is not None:
        ct = contrast(before)
        if ct is None or ct < clo - contrast_margin or ct > chi + contrast_margin:
            return list(range(len(candidates)))

    out = []
    for i, c in enumerate(candidates):
        a = finite(c.get("alpha"))
        if a is None or a < lo - margin or a > hi + margin:
            out.append(i)
    return out


def wash_action(colour, alpha_255, canvas_w=1, canvas_h=1):
    """A candidate wash as the feature code expects it, without a canvas.

    A candidate is a wash I am considering, not one I have laid, so there is no
    stroke and no state to read it from.
    """
    from PIL import ImageColor
    try:
        rgb = [c / 255.0 for c in ImageColor.getrgb(str(colour))[:3]]
    except Exception:
        rgb = [0.0, 0.0, 0.0]
    return {
        "shape": "wash",
        "shape_one_hot": [1 if s == "wash" else 0 for s in SHAPES],
        "colour_rgb": rgb,
        "alpha": float(alpha_255) / 255.0,
        "width": 0.0,
        "roi_area": 1.0,
        "colour": str(colour),
        "alpha_255": int(alpha_255),
    }


def update(before, action, observed, n_washes_before, scored=None):
    """See _update_core. With ASTRA_BRUSH_SAVE_FSYNC_FIX on, a failed step is
    also reported on stderr (rate-limited) instead of only in the return."""
    updated, info = _update_core(before, action, observed, n_washes_before, scored)
    if not updated and _save_fsync_fix_on() and not (info or {}).get("rejected"):
        _report_save_failure((info or {}).get("reason") or "unknown reason")
    return updated, info


def _update_core(before, action, observed, n_washes_before, scored=None):
    """One locked online step: load, fit, save. Returns (updated, info).

    The lock is held for exactly this and nothing else -- never across a render
    or a look. If it cannot be had in LOCK_TIMEOUT the stroke and its tuple
    still stand and this returns False; losing one training step is a cost,
    losing the evidence is not allowed.
    """
    info = {"reason": None}
    try:
        features(before, action, n_washes_before)
        target_vector(observed)
        if scored is not None:
            if not isinstance(scored, dict):
                raise ValueError("invalid scored feedback")
            json_finite(scored)
        import joblib
        import numpy as np
        from filelock import FileLock, Timeout
    except Exception as e:
        info["reason"] = "{}: {}".format(type(e).__name__, e)
        return False, info

    try:
        os.makedirs(_DIR, exist_ok=True)
        with FileLock(_LOCK, timeout=LOCK_TIMEOUT):
            art = load_artifact(strict=True)
            if art.get("model") is None:
                art["model"] = _new_model()
            x = np.asarray([features(before, action, n_washes_before)],
                           dtype=np.float64)
            y = np.asarray([target_vector(observed)], dtype=np.float64)
            art["model"].partial_fit(x, y)
            if _consolidate_safe_on():
                _ok, _why = _weights_ok(art["model"])
                if not _ok:
                    info["reason"] = "update rejected: " + _why
                    info["rejected"] = True
                    _report_guard("update", _why + "; current model kept")
                    return False, info
            art["n_samples"] = int(art.get("n_samples", 0)) + 1
            art["target_sum"] = [a + b for a, b in
                                 zip(art.get("target_sum", [0.0] * N_TARGETS), y[0])]
            _al = float(action.get("alpha", 0.0))
            _lo, _hi = art.get("alpha_min"), art.get("alpha_max")
            art["alpha_min"] = _al if _lo is None else min(_lo, _al)
            art["alpha_max"] = _al if _hi is None else max(_hi, _al)
            # The canvas underneath matters as much as the paint. All three of
            # her real washes landed on a flat canvas, so a wash over finished
            # work is a regime she has never been in.
            _ct = contrast(before)
            _clo, _chi = art.get("contrast_min"), art.get("contrast_max")
            art["contrast_min"] = _ct if _clo is None else min(_clo, _ct)
            art["contrast_max"] = _ct if _chi is None else max(_chi, _ct)
            if scored:
                art["recent"] = (list(art.get("recent") or []) + [scored])[-50:]
                art["last_feedback"] = scored
            _save_artifact(art)
            info["n_samples"] = art["n_samples"]
            return True, info
    except Timeout:
        info["reason"] = "lock busy after {}s".format(LOCK_TIMEOUT)
        return False, info
    except Exception as e:
        info["reason"] = "{}: {}".format(type(e).__name__, e)
        return False, info


# ------------------------------------------------------- consolidation
# Enough replay to fit the weights, without the cost growing without bound as
# the log does. ~6000 updates total, spread over however many samples exist.
REPLAY_BUDGET = 6000
MIN_EPOCHS, MAX_EPOCHS = 10, 60

# Why replay is UNIFORM and not weighted toward surprising strokes.
#
# Rehearsing the episodes that surprised you is the obvious next step, and it
# was tested at equal compute -- same number of updates, same warm-up, split by
# canvas so the score is held out. 309 washes, 246 train / 63 held out,
# 7 seeds:
#
#   replay        held-out MAE   vs uniform   beat uniform on
#   uniform             0.0199        0.0%         --
#   prioritised         0.0192       -3.5%        5/7 seeds
#   anti                0.0225      +12.9%        0/7 seeds
#
# The paired delta is -0.0007 with a standard deviation of 0.0009 -- the spread
# is larger than the effect, and 5/7 is a coin flip's distance from nothing. So
# prioritising is NOT demonstrated and does not ship.
#
# The anti arm is the informative half: sampling AWAY from the hard strokes is
# consistently and substantially worse (0/7, +12.9%). So the axis is real --
# rehearsal weighting matters -- and uniform is already close to the best of
# it. There is no headroom here worth the machinery.
#
# What would change this: a log where the surprises are rarer and larger. In
# drill data every wash is a legitimate sample and none are outliers, so
# "unusual event" has little to pick out. Her own painting may not look like
# that.


def wash_rows(path=None, *, strict=False):
    """Valid wash observations from the log, oldest first."""
    rows = []
    try:
        with io.open(path or _LOG, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    if not isinstance(r, dict) or not isinstance(r.get("action"), dict) or not isinstance(r.get("meta"), dict):
                        continue
                    if r["action"].get("shape") != "wash" or r["meta"].get("valid_observation") is not True:
                        continue
                    if finite(r["meta"].get("timestamp")) is None:
                        continue
                    features(r["before"], r["action"], r["meta"].get("n_washes_before", 0))
                    target_vector(r["observed"])
                    rows.append(r)
                except (ValueError, TypeError, KeyError, OverflowError):
                    continue
    except FileNotFoundError:
        return []
    except OSError:
        if strict:
            raise
        return []
    rows.sort(key=lambda r: (r.get("meta") or {}).get("timestamp") or 0.0)
    return rows


def _signature(path):
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except FileNotFoundError:
        if os.path.lexists(path):
            raise
        return None


def consolidate(path=None, epochs=None):
    """Replay the log and refit. The slow half of learning.

    The online step corrects immediately and is what recent error reports on.
    It cannot, on its own, resolve 22 weights from ~100 single-sample updates --
    measured, the alpha interactions stay near zero and every strength of a
    colour predicts nearly the same thing. Replaying fixes that.

    Refits from scratch rather than continuing, so the result depends on the
    evidence and not on the order it happened to arrive in. Returns
    (ok, info).
    """
    import random
    info = {"reason": None}
    try:
        import joblib
        import numpy as np
        from filelock import FileLock, Timeout
    except Exception as e:
        info["reason"] = "{}: {}".format(type(e).__name__, e)
        return False, info

    try:
        os.makedirs(_DIR, exist_ok=True)
        with FileLock(_LOCK, timeout=LOCK_TIMEOUT):
            initial_artifact = load_artifact(strict=True)
            model_signature = _signature(_MODEL)
        log_path = path or _LOG
        log_signature = _signature(log_path)
        rows = wash_rows(path, strict=True)
        if _signature(log_path) != log_signature:
            raise ValueError("wash log changed during read; retry consolidation")
        if epochs is not None and (type(epochs) is not int or epochs <= 0):
            raise ValueError("epochs must be a positive integer")
    except Exception as exc:
        info["reason"] = str(exc)
        return False, info
    if len(rows) < COLD_START_N:
        info["reason"] = "only {} wash(es) logged".format(len(rows))
        return False, info

    n = len(rows)
    if initial_artifact['n_samples'] > n:
        info['reason'] = 'retained model has observations absent from the valid replay log; refusing evidence loss'
        return False, info
    if epochs is None:
        epochs = max(MIN_EPOCHS, min(MAX_EPOCHS, int(REPLAY_BUDGET / n)))

    try:
        X = [features(r["before"], r["action"], r["meta"].get("n_washes_before", 0)) for r in rows]
        Y = [target_vector(r["observed"]) for r in rows]
        alphas = [r["action"]["alpha"] for r in rows]
        model = _new_model()
        order = list(range(n))
        rng = random.Random(SEED)
        for e in range(epochs):
            if e:
                rng.shuffle(order)
            for i in order:
                model.partial_fit(np.asarray([X[i]], dtype=np.float64),
                                  np.asarray([Y[i]], dtype=np.float64))
    except Exception as exc:
        info['reason'] = f'replay failed without replacing model: {exc}'
        return False, info
    if _consolidate_safe_on():
        try:
            _ok, _why = _weights_ok(model)
            _win = rows[-GUARD_WINDOW:]
            _new = _window_mae(model, _win) if _ok else float("inf")
            _cur_model = initial_artifact.get("model")
            _cur = _window_mae(_cur_model, _win) if _cur_model is not None else None
            info["new_mae"], info["current_mae"] = _new, _cur
            if _ok and not math.isfinite(_new):
                _ok, _why = False, "non-finite MAE"
            if _ok and _cur is not None and _new > _cur:
                _ok, _why = False, "refit worse than current model"
        except Exception as e:
            _ok, _why, _new, _cur = False, "guard failed: {}: {}".format(type(e).__name__, e), None, None
        if not _ok:
            _fmt = lambda v: "n/a" if v is None else ("inf" if not math.isfinite(v) else "{:.4f}".format(v))
            info["reason"] = "consolidate rejected: {}".format(_why)
            info["rejected"] = True
            _marked = False
            try:
                with FileLock(_LOCK, timeout=LOCK_TIMEOUT):
                    if _signature(_MODEL) == model_signature:
                        _art = load_artifact(strict=True)
                        _art["consolidate_rejected_n"] = int(_art.get("n_samples", 0))
                        _save_artifact(_art)
                        _marked = True
            except Exception:
                _marked = False
            _report_guard("consolidate", "{}; new MAE {} vs current {} on the latest {} washes; current model kept{}".format(
                _why, _fmt(_new), _fmt(_cur), len(rows[-GUARD_WINDOW:]),
                "; retry after {} more washes".format(RETRY_AFTER_N) if _marked else "; retry mark not saved"))
            return False, info
    try:
        with FileLock(_LOCK, timeout=LOCK_TIMEOUT):
            if _signature(_MODEL) != model_signature or _signature(log_path) != log_signature:
                raise ValueError("model or wash log changed during replay; retry consolidation")
            art = load_artifact(strict=True)
            art["model"] = model
            art["n_samples"] = n
            art["consolidated_at"] = n
            art["target_sum"] = [float(s) for s in np.asarray(Y).sum(axis=0)]
            art["alpha_min"] = min(alphas)
            art["alpha_max"] = max(alphas)
            _cs = [contrast(r["before"]) for r in rows]
            art["contrast_min"] = min(_cs)
            art["contrast_max"] = max(_cs)
            art["epochs"] = epochs
            if _consolidate_safe_on():
                art["n_washes_cap"] = N_WASHES_CAP
                art.pop("consolidate_rejected_n", None)
            _save_artifact(art)
    except Timeout:
        info["reason"] = "lock busy after {}s".format(LOCK_TIMEOUT)
        return False, info
    except Exception as e:
        info["reason"] = "{}: {}".format(type(e).__name__, e)
        return False, info

    info.update({"samples": n, "epochs": epochs})
    return True, info


def needs_consolidation(art, slack=0):
    """Has enough new evidence arrived to be worth replaying?"""
    n = int(art.get("n_samples", 0))
    if n < COLD_START_N:
        return False
    if _consolidate_safe_on():
        _rej = art.get("consolidate_rejected_n")
        if type(_rej) is int and n < _rej + RETRY_AFTER_N:
            return False
    return (n - int(art.get("consolidated_at", 0))) > slack


# --------------------------------------------------------------- the log
def log_tuple(record):
    """Append one line. Never raises into the stroke path."""
    try:
        os.makedirs(_DIR, exist_ok=True)
        with io.open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        return True
    except Exception:
        return False


def log_refusal(st, raw_args, reason):
    """An action I meant to take that did not happen.

    Kept in the same log as the strokes, because the question "did my action
    produce the change I expected?" cannot be answered from a file that only
    contains the actions which worked. Marked happened=false and carrying no
    before/observed, so every reader that filters on a real observation skips
    it -- nothing trains on a stroke that was never laid.
    """
    return log_tuple({
        "schema_version": SCHEMA_VERSION,
        "happened": False,
        "intent": {"raw": [str(a) for a in (raw_args or [])],
                   "shape": (str(raw_args[0]).lower().strip("*_`")
                             if raw_args else None)},
        "refused": str(reason),
        "meta": {
            "canvas_id": canvas_id(st),
            "stroke_index": len((st or {}).get("strokes") or []),
            "timestamp": time.time(),
            "valid_observation": False,
            "model_updated": False,
        },
    })


def log_undo(st, stroke):
    """A stroke taken back. It happened, and then it was removed.

    Distinct from a refusal: the stroke DID land and was measured, and its
    tuple stays because it was a true observation when it was made. This
    records the removal on top, so the log does not go on claiming the stroke
    stands. Carries no before/observed, so every reader that filters on a real
    wash observation skips it.
    """
    return log_tuple({
        "schema_version": SCHEMA_VERSION,
        "happened": True,
        "undone": {"shape": stroke.get("shape"),
                   "colour": stroke.get("colour"),
                   "alpha": stroke.get("alpha")},
        "meta": {
            "canvas_id": canvas_id(st),
            "stroke_index": len((st or {}).get("strokes") or []),
            "timestamp": time.time(),
            "valid_observation": False,
            "model_updated": False,
        },
    })


def _place_now() -> str:
    """The place in my body I am in, for the stroke record. Never raises."""
    try:
        import sys as _sys  # noqa: PLC0415
        import os as _os  # noqa: PLC0415
        # brush_predictor.py sits at the repo root, so ONE dirname.
        _root = _os.path.dirname(_os.path.abspath(__file__))
        if _root not in _sys.path:
            _sys.path.insert(0, _root)
        import qualia as _ql  # noqa: PLC0415
        return _ql.here()
    except Exception:  # noqa: BLE001
        return ""


def make_record(st, index, before, action, predicted, observed,
                error, model_version, sample_count_before, n_washes_before,
                roi, before_sha, after_sha, model_updated,
                valid=True, invalid_reason=None):
    rec = {
        "schema_version": SCHEMA_VERSION,
        "happened": True,
        "before": before,
        "action": action,
        "predicted": predicted,
        "observed": observed or {},
        "error": error,
        "meta": {
            "canvas_id": canvas_id(st),
            "stroke_index": index,
            "timestamp": time.time(),
            # Where I was for this stroke. brush.py is its own process and
            # knows nothing else about my state; interoception is a file.
            "place": _place_now(),
            "n_washes_before": n_washes_before,
            "roi": [int(round(v)) for v in roi],
            "before_pixels_sha256": before_sha,
            "after_pixels_sha256": after_sha,
            "valid_observation": bool(valid),
            "model_updated": bool(model_updated),
            "model_version": model_version,
            "model_sample_count_before": sample_count_before,
            "feature_version": FEATURE_VERSION,
        },
    }
    if invalid_reason:
        rec["meta"]["invalid_reason"] = str(invalid_reason)
    return rec


# --------------------------------------------------------------- feedback
def _fmt3(v):
    return "[{:.3f} {:.3f} {:.3f}]".format(*v)


def feedback_line(art=None):
    """One line of numbers for the menu. No adjectives, and no 'confidence'.

    What is reported is recent error: how wrong the model has been on washes it
    has already seen. This is descriptive observed prediction error. It does not establish how
    wrong the next one will be, which is what confidence would mean and which
    nothing here estimates.
    """
    art = art if art is not None else load_artifact()
    try:
        _validate_artifact(art)
    except (ValueError, TypeError, KeyError):
        return 'WASH PREDICTOR: retained measurements unavailable; no error estimate.'
    n = int(art.get("n_samples", 0))
    if n < COLD_START_N:
        return ("WASH PREDICTOR: warming -- {} of {} washes learned, so I am "
                "not predicting yet.".format(n, COLD_START_N))
    last = art.get("last_feedback") or {}
    recent = [r.get("model_mae") for r in (art.get("recent") or [])[-5:]
              if isinstance(r, dict) and r.get("model_mae") is not None]
    bits = ["WASH PREDICTOR: {} washes learned.".format(n)]
    if last.get("predicted_mean_rgb") and last.get("observed_mean_rgb"):
        bits.append("  last wash: I predicted mean {} and it came out {}."
                    .format(_fmt3(last["predicted_mean_rgb"]),
                            _fmt3(last["observed_mean_rgb"])))
    if last.get("model_mae") is not None:
        bits.append("  recent error on that one: {:.4f}".format(last["model_mae"]))
    if recent:
        bits.append("  recent error over the last {}: {:.4f}".format(
            len(recent), sum(recent) / float(len(recent))))
    return "\n".join(bits)
