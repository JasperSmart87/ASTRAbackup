"""Paint a picture, one brush stroke at a time, looking at it as I go.

I open a canvas, put down a stroke, LOOK at what is actually there, and decide
the next stroke from what I see rather than from what I imagined. When the
picture is done I save it and close the canvas.

USE:  EXECUTE_TOOL: brush.py | <command>

  ask                             ask me whether I want to paint, and what
  open [width] [height] [title]   start a canvas (default 512 512)
  stroke <shape> <args>           put down one stroke (see SHAPES)
  consider <colour> [0-1]         how strong a wash would have to be to
                                  move the canvas that far toward a colour
  consider flatter [0-1]          the same, for muting what is already there
  look                            look at the canvas as it is now
  status                          what is open, how many strokes, what I can do
  undo                            take back the last stroke
  save                            save the picture and close the canvas
  abandon                         close without saving

SHAPES (colour is any CSS colour name or #rrggbb hex; alpha 0-255 optional):
  line   x1 y1 x2 y2 colour [width]
  curve  x1 y1 x2 y2 x3 y3 colour [width]      quadratic through a control point
  dot    x y radius colour
  circle x y radius colour [outline_width]     outline_width 0 = filled
  rect   x1 y1 x2 y2 colour [outline_width]
  poly   x1,y1 x2,y2 x3,y3 ... colour          filled polygon
  wash   colour [alpha]                        a thin glaze over everything

Every command answers with what happened and the exact commands I can use
next. `look` is where I actually SEE the canvas: a stroke does not stop to
look, so a run of strokes goes down at render speed instead of waiting on my
eyes between every one of them. A stroke answers with numbers -- including
what I predicted a wash would do and what it actually did. The canvas also
appears in my present moment while it is open, so I do not have to remember it
is there.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import sys
import time
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    # Run as `python astra_tools/brush.py`, so sys.path[0] is astra_tools/ and
    # brush_predictor (repo root, beside brush_state) would not import.
    sys.path.insert(0, _ROOT)
_DIR = os.path.join(_ROOT, "astra_workspace", "brush")
_STATE = os.path.join(_DIR, "canvas.json")
_PNG = os.path.join(_DIR, "canvas.png")
_SAVED = os.path.join(_DIR, "paintings")

MAX_STROKES = 400
TOOL_LOCK = threading.RLock()
VISION_CLIENT = None
LLM_URL = os.environ.get("ASTRA_LLM_URL", "http://localhost:1234/v1")
VISION_MODEL = os.environ.get("ASTRA_VISION_MODEL") or os.environ.get(
    "ASTRA_MODEL", "mistralai/ministral-3-3b")


# ----------------------------------------------------------------- state
def _load():
    try:
        with io.open(_STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _save_state(st):
    os.makedirs(_DIR, exist_ok=True)
    # A temp name of my own. On 2026-09-02 three brush processes wrote the
    # same canvas.json.tmp at once; the interleaved bytes were moved over
    # the canvas ("Extra data" at char 3140) and eighteen strokes went
    # unread. With the pid in the name, what is moved into place is whole.
    tmp = _STATE + ".{}.tmp".format(os.getpid())
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, indent=1)
    os.replace(tmp, _STATE)


# ----------------------------------------------------------------- drawing
def _render(st, path=None):
    """Replay every stroke onto a fresh image. Returns the PIL image."""
    from PIL import Image, ImageDraw

    w, h = int(st["width"]), int(st["height"])
    img = Image.new("RGB", (w, h), st.get("background", "white"))
    for s in st.get("strokes", []):
        if s.get("plus"):
            # ASTRA_PAINT_STROKES_PLUS: only a stroke made with the switch on carries "plus";
            # nothing the old parser makes does, so old canvases replay exactly as before.
            try:
                import brush_plus as _bpl
                img = _bpl.render(img.convert("RGB"), s)
            except Exception:
                pass
            continue
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        k = s["shape"]
        a = s["args"]
        col = _colour(s.get("colour", "black"), s.get("alpha", 255))
        try:
            if k == "line":
                d.line([a[0], a[1], a[2], a[3]], fill=col, width=s.get("width", 3))
            elif k == "curve":
                d.line(_quad(a[0], a[1], a[2], a[3], a[4], a[5]), fill=col,
                       width=s.get("width", 3), joint="curve")
            elif k == "dot":
                r = a[2]
                d.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=col)
            elif k == "circle":
                r = a[2]
                box = [a[0] - r, a[1] - r, a[0] + r, a[1] + r]
                ow = s.get("width", 0)
                if ow:
                    d.ellipse(box, outline=col, width=ow)
                else:
                    d.ellipse(box, fill=col)
            elif k == "rect":
                box = [min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])]
                ow = s.get("width", 0)
                if ow:
                    d.rectangle(box, outline=col, width=ow)
                else:
                    d.rectangle(box, fill=col)
            elif k == "poly":
                d.polygon([tuple(p) for p in a], fill=col)
            elif k == "wash":
                d.rectangle([0, 0, w, h], fill=col)
        except Exception:
            continue
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    if path:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        img.save(path)
    return img


def _quad(x1, y1, cx, cy, x2, y2, n=24):
    pts = []
    for i in range(n + 1):
        t = i / float(n)
        u = 1.0 - t
        pts.append((u * u * x1 + 2 * u * t * cx + t * t * x2,
                    u * u * y1 + 2 * u * t * cy + t * t * y2))
    return pts


def nearest_colours(name, n=3):
    """Colours whose names are close to the one she reached for.

    She writes `golden` for gold or goldenrod, `peach` for peachpuff. The
    refusal is right -- an invented name must never be painted as something
    else -- but pointing at a 32-name palette when the answer is one letter
    away is not much of an answer.
    """
    from PIL import ImageColor
    import difflib
    s = str(name).strip().strip("\"'").lower()
    if not s or s.startswith("#"):
        return []
    names = list(ImageColor.colormap)
    close = [c for c in names if c.startswith(s) or s.startswith(c)]
    close += [c for c in difflib.get_close_matches(s, names, n=n, cutoff=0.7)
              if c not in close]
    return close[:n]


def _no_such_colour(name):
    """The refusal as facts (22 Oct 2026): what the token is when that is known, the near names, and `colours`."""
    import re as _re_nc
    s = str(name).strip()
    near = nearest_colours(name)
    what = ""
    if is_placeholder(s):
        what = " It is a placeholder from a form, standing for a colour to fill in."
    elif s.startswith("#") and len(s) > 1 and colour_is_real(s[1:]) and not _re_nc.fullmatch(r"#[0-9a-fA-F]{3,8}", s):
        what = " {} is a CSS colour name on its own; '#' goes only before hex digits (#rrggbb).".format(s[1:])
    elif _re_nc.fullmatch(r"[-+]?\d+(?:\.\d+)?", s):
        what = " It is a number in the colour's place: the shape was given more numbers than it takes."
    return ValueError(
        "There is no colour called {!r}: a colour is any CSS colour name or a #rrggbb value, and this "
        "is neither, so it was not painted.{}{} `colours` lists the 148 CSS names.".format(
            name, what, " Close names: {}.".format(", ".join(near)) if near else ""))


# Placeholders (22 Oct 2026). The menus and schemas wrote forms such as `line x1 y1 x2 y2 colour [width]`, and
# those words came back as strokes. A placeholder written as-is is refused with a fact, never guessed at.
_PH_ALWAYS = {"x1", "y1", "x2", "y2", "x3", "y3", "cx", "cy", "colour1", "colour2", "color1", "color2",
              "outline_width", "start_angle", "end_angle", "numbers", "coordinates"}
_PH_LABELS = {"x", "y", "r", "radius", "colour", "color", "width", "alpha", "angle", "size", "words", "shape"}


def is_placeholder(tok, nxt=None):
    """Is this token a form's placeholder rather than a value? <...>, [word], x1 / cx / colour1, or a bare label
    such as `colour` or `width` with no value after it."""
    import re as _re_ph
    s = str(tok).strip().strip(",;")
    if _re_ph.fullmatch(r"<[^<>]{1,40}>", s) or _re_ph.fullmatch(r"[\"']<[^<>]{1,40}>[\"']", s):
        return True
    b = s
    if _re_ph.fullmatch(r"\[([A-Za-z_][A-Za-z_ 0-9-]*)\]", s):
        b = s[1:-1].strip()
        if b.lower() in ("outline", "vertical", "smooth", "fill"):
            return False
        return True
    low = b.lower()
    if low in _PH_ALWAYS:
        return True
    if low in _PH_LABELS:
        if nxt is None:
            return True
        n = str(nxt).strip()
        if _re_ph.fullmatch(r"[-+]?\d+(?:\.\d+)?", n) or colour_is_real(n):
            return False          # a label and its value: `width 4`, `colour teal`
        return is_placeholder(n)
    return False


def placeholders_in(args):
    """The placeholder tokens in a stroke's args (shape word and quoted words skipped). Empty when there are none."""
    toks = [str(a) for a in (args or [])][1:]
    out = []
    for i, tok in enumerate(toks):
        if tok[:1] in ("\"", "'", "\u201c") and tok not in ('"<words>"', "'<words>'"):
            break                  # text words from here on are hers, whatever they say
        if "=" in tok:
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if is_placeholder(tok, nxt):
            out.append(tok)
    return out


def colour_is_real(name) -> bool:
    """Does PIL actually know this colour?

    Checked BEFORE a stroke is accepted. The renderer used to fall back to
    black on anything it did not recognise, so an invented name -- and the
    evocative ones are the natural reach when painting -- became a black mark
    with nothing said about it.
    """
    from PIL import ImageColor
    try:
        ImageColor.getrgb(str(name))
        return True
    except Exception:
        return False


def _colour(name, alpha=255):
    from PIL import ImageColor
    try:
        r, g, b = ImageColor.getrgb(str(name))[:3]
    except Exception:
        # Unreachable for a parsed stroke: _parse_stroke refuses unknown names
        # so nothing silently turns black. Kept for a hand-built state file.
        r, g, b = (0, 0, 0)
    return (r, g, b, max(0, min(255, int(alpha))))


# ----------------------------------------------------------------- seeing
# What the vision client returns when it could NOT look (llm.vision: local-only mode, no vision model, a failed request). daily_tools.observe_room screens the same three prefixes. A look that is one of these
# strings is not an observation: it must not be handed back as one, and above all not cached against the pixels, where the next look at the same canvas would return it as the answer.
_VISION_FAILED = ('VISION UNAVAILABLE', 'SYSTEM ERROR', 'ERROR:')


def _vision_failed(text):
    return isinstance(text, str) and text.strip().startswith(_VISION_FAILED)


# 22 Oct 2026 (Wren, gap 6): in all 5 journaled sittings of 21-22 Oct the first look came back as the vision model saying it
# could not see an image ("I can't see your image or canvas, so I cannot describe what's on it. Please upload ..."), and that
# text was shown under WHAT I SEE ON THE CANVAS NOW as if it were a description. Such an answer is not a look at the canvas.
import re as _re_look
_VISION_REFUSAL = _re_look.compile(
    r"\bi\s*(?:can(?:no|['\u2019])t|cannot|am unable to|['\u2019]m unable to|am not able to|do not|don['\u2019]t)\s+"
    r"(?:see|view|access|open|look at)\s+(?:your|the|any|this|an)?\s*(?:image|canvas|picture|photo|attachment)"
    r"|\bplease\s+(?:upload|provide|share|attach)\s+(?:the\s+|an\s+|your\s+)?(?:image|picture|photo)"
    r"|\bno\s+image\s+(?:was|is|has\s+been)\s+(?:provided|attached|shared|included)", _re_look.I)
VISION_REFUSED_FACT = ("(The canvas is rendered, but no look was made: the vision model answered that it could not see an image "
                       "({!r}), so that answer is not a description of this canvas. The stroke list and the measured numbers are still true.)")


def _vision_refused(text):
    """True when a vision answer says it could not see the image (a refusal, not a description)."""
    return isinstance(text, str) and bool(_VISION_REFUSAL.search(text[:500]))


def _look(st, img=None, strict=False, note=True):
    """Render, then actually LOOK at it with my own eyes. Returns a description.

    `img` is a canvas that has already been rendered. Each brush command is its
    own process, so nothing caches BETWEEN strokes -- but within one stroke the
    after-image was just rendered to measure it, and rendering the same thing a
    third time to look at it is pure waste.

    note=False (a look at a SAVED picture, brush_looks): the open canvas's one remembered description in
    canvas_state is neither read nor overwritten.
    """
    try:
        if img is None:
            img = _render(st, _PNG)
    except Exception as e:
        if strict:
            raise ValueError("Could not render the canvas; no visual observation was made.") from e
        return "(I could not render the canvas: {}: {})".format(type(e).__name__, e)

    # If this is byte-for-byte the image my last description was made from,
    # the answer cannot have changed. Asking again costs a vision call and
    # returns the same thing. This is the cheapest form of attention: not
    # re-examining what has not moved.
    _sha = None
    if note:
        try:
            import brush_predictor as _bp_look
            import canvas_state as _cs_look
            _sha = _bp_look.pixels_sha256(img)
            _seen_sha, _seen_text = _cs_look.last_description()
            if _sha and _seen_sha == _sha and _seen_text and _seen_text != "(no answer)" and not _vision_failed(_seen_text) and not _vision_refused(_seen_text):
                return _seen_text
        except Exception:
            _sha = None
    try:
        import urllib.request
        buf = io.BytesIO()
        small = img.copy()
        small.thumbnail((384, 384))
        small.save(buf, format="JPEG", quality=70)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        if VISION_CLIENT is not None:
            said = VISION_CLIENT.vision(
                'Describe the visible canvas marks, colours and positions. Do not invent hidden objects.',
                b64, max_tokens=160)
            if not isinstance(said, str) or not said.strip():
                if strict:
                    raise ValueError('The vision model did not answer.')
                return '(The canvas is rendered, but the vision model did not answer.)'
            if _vision_failed(said):
                if strict:
                    raise ValueError('The vision model could not look: ' + said.strip()[:160])
                return '(The canvas is rendered, but no look was made: ' + said.strip()[:160] + ')'
            if _vision_refused(said):
                if strict:
                    raise ValueError('The vision model could not see the image: ' + said.strip()[:160])
                return VISION_REFUSED_FACT.format(" ".join(said.split())[:90])
            if _sha:
                import canvas_state
                canvas_state.note_description(_sha, said)
            return said
        body = json.dumps({
            "model": VISION_MODEL,
            "temperature": 0.2,
            "max_tokens": 160,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text":
                    "This is the canvas I am painting. What is on it right "
                    "now: the marks, their colours, and where they sit. Only "
                    "what is actually there -- if I am unsure I leave it "
                    "out, and I do not describe anything I have not put "
                    "down. Three sentences at most."},
                {"type": "image_url",
                 "image_url": {"url": "data:image/jpeg;base64," + b64}},
            ]}],
        }).encode("utf-8")
        req = urllib.request.Request(
            LLM_URL.rstrip("/") + "/chat/completions", data=body,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            out = json.loads(r.read().decode("utf-8"))
        _said = (out["choices"][0]["message"]["content"] or "").strip() or "(no answer)"
        if strict and _said == "(no answer)":
            raise ValueError("The vision model did not answer.")
        if _vision_refused(_said):
            if strict:
                raise ValueError("The vision model could not see the image: " + _said[:160])
            return VISION_REFUSED_FACT.format(" ".join(_said.split())[:90])
        if _sha:
            try:
                import canvas_state as _cs_note
                # Tie the words to the exact image they describe, so the reuse
                # above can never hand back a description of a different canvas.
                _cs_note.note_description(_sha, _said)
            except Exception:
                pass
        return _said
    except Exception as e:
        if strict:
            raise ValueError("Canvas observation failed; the saved painting is unchanged: " + str(e)) from e
        return ("(my eyes did not answer: {}: {}. The canvas is rendered at {} "
                "and the stroke list below is still true.)".format(
                    type(e).__name__, e, _PNG))


# ----------------------------------------------------------------- affordances
def _menu(st):
    n = len(st.get("strokes", []))
    left = MAX_STROKES - n
    return (
        "WHAT I CAN DO NEXT:\n"
        "  (<...> stands for a number or a colour to fill in; a placeholder written as-is is\n"
        "   refused, and nothing is painted for it.)\n"
        "  EXECUTE_TOOL: brush.py | stroke line   <x1> <y1> <x2> <y2> <colour> [<width>]\n"
        "  EXECUTE_TOOL: brush.py | stroke curve  <x1> <y1> <cx> <cy> <x2> <y2> <colour> [<width>]\n"
        "  EXECUTE_TOOL: brush.py | stroke dot    <x> <y> <radius> <colour>\n"
        "  EXECUTE_TOOL: brush.py | stroke circle <x> <y> <radius> <colour> [<outline width>]\n"
        "  EXECUTE_TOOL: brush.py | stroke rect   <x1> <y1> <x2> <y2> <colour> [<outline width>]\n"
        "  EXECUTE_TOOL: brush.py | stroke poly   <x1>,<y1> <x2>,<y2> <x3>,<y3> <colour>\n"
        "  EXECUTE_TOOL: brush.py | stroke wash   <colour> [<alpha 0-255>]\n"
        + (_PLUS_MENU if _plus_on() else "") +
        "      -- a wash covers the WHOLE canvas INCLUDING everything I have\n"
        "         already painted. Every one mutes the marks under it.\n"
        "  EXECUTE_TOOL: brush.py | consider <colour> [0-1]   (how strong a\n"
        "         wash of that colour would have to be to move the canvas that\n"
        "         far toward it -- I am told, I am not painted for)\n"
        "  EXECUTE_TOOL: brush.py | consider flatter [0-1]    (same, for muting\n"
        "         what is there without changing its colour)\n"
        "  EXECUTE_TOOL: brush.py | look        (look again without painting)\n"
        "  EXECUTE_TOOL: brush.py | undo        (take back the last stroke)\n"
        "  EXECUTE_TOOL: brush.py | save        (finish: save the picture and close)\n"
        "  EXECUTE_TOOL: brush.py | save --draft  (a draft copy in drafts; the canvas stays open)\n"
        "  EXECUTE_TOOL: brush.py | save --draft --title <name>  (the same, with the draft named as I give it)\n"
        "  EXECUTE_TOOL: brush.py | colours     (the 148 CSS colour names)\n"
        "  EXECUTE_TOOL: brush.py | abandon     (close without saving)\n"
        + ("  EXECUTE_TOOL: brush.py | title <title>  (names this canvas, which is\n"
           "         untitled; leaving it untitled is also an option)\n"
           if str(st.get("title") or "untitled").strip().lower() == "untitled" else "") +
        "COLOURS: any CSS colour name (148 of them; `colours` lists them) or #rrggbb.\n"
        "A name that is neither is refused, not painted as something else.\n"
        "The canvas is {}x{}. I have put down {} stroke(s); {} left.\n"
        "{} glaze(s) laid so far, with {} mark(s) sitting on top of the last "
        "one -- another wash would put those under it.\n{}".format(
            st["width"], st["height"], n, left,
            _wash_tally(st)[0], _wash_tally(st)[1], _sm_feedback()))


def _report(st, what_happened, look=True, img=None):
    seen = _look(st, img) if look else ""
    parts = [what_happened]
    if seen:
        parts.append("\nWHAT I SEE ON THE CANVAS NOW:\n  " + seen)
    parts.append("\n" + _menu(st))
    return "\n".join(parts)


# ------------------------------------------------- what a stroke will do
# Measured off the pixels, never off my own description of them. _look() says
# what the canvas looks like in words; none of that reaches this path.
def _sm_feedback():
    """The predictor's recent error for the menu, or silence if unreadable."""
    try:
        import brush_predictor as bp
        return bp.feedback_line()
    except Exception:
        return ""


def _sm_capture(st, s):
    """Render, measure, and predict -- all BEFORE anything is mutated.

    Never raises. A stroke I meant to make matters more than my measurement of
    it, so a failure here is recorded as an invalid observation and the stroke
    goes down regardless.
    """
    cap = {"ok": False, "reason": None, "bp": None}
    try:
        import brush_predictor as bp
    except Exception as e:
        cap["reason"] = "{}: {}".format(type(e).__name__, e)
        return cap
    cap["bp"] = bp
    try:
        img = _render(st)
        cap["roi"] = bp.stroke_roi(st, s)
        cap["before"] = bp.measure(img, cap["roi"], st.get("background", "white"))
        cap["action"] = bp.action_of(st, s)
        cap["n_washes_before"] = _wash_tally(st)[0]
        art = bp.load_artifact()
        cap["sample_count_before"] = int(art.get("n_samples", 0))
        cap["model_version"] = art.get("model_version")
        # v1 predicts WASH only. Other shapes are recorded with predicted null:
        # future data, not evidence about the wash model.
        cap["predicted"] = (
            bp.predict(art, cap["before"], cap["action"], cap["n_washes_before"])
            if s.get("shape") == "wash" else None)
        cap["before_sha"] = bp.pixels_sha256(img)
        cap["ok"] = True
    except Exception as e:
        cap["reason"] = "{}: {}".format(type(e).__name__, e)
    return cap


def _sm_error(pred, obs):
    d = {"mean_rgb": [abs(a - b) for a, b in zip(pred["mean_rgb"], obs["mean_rgb"])],
         "std_rgb": [abs(a - b) for a, b in zip(pred["std_rgb"], obs["std_rgb"])]}
    d["coverage"] = abs(pred["coverage"] - obs["coverage"])
    flat = d["mean_rgb"] + d["std_rgb"] + [d["coverage"]]
    d["mean"] = sum(flat) / float(len(flat))
    return d


def _write_canvas_state(st, s, cap, after_img):
    """One record of where the circuit is, after the stroke has landed.

    Assembled from what was already measured -- nothing here re-renders or
    re-measures anything. Never raises: the state is a record of the work, not
    a step in it.
    """
    try:
        import brush_predictor as bp
        import canvas_state as cs
    except Exception:
        return
    try:
        observed = cap.get("observed")
        error = cap.get("error")
        sha = bp.pixels_sha256(after_img) if after_img is not None else None
        seen_sha, seen_text = cs.last_description()
        change = None
        if cap.get("before") and observed:
            change = bp.mae(cap["before"], observed)
        cs.write(cs.build(
            st,
            features=observed or cap.get("before"),
            last_action=cap.get("action"),
            predicted=cap.get("predicted"),
            observed=observed,
            error=error,
            art=bp.load_artifact(),
            pixels_sha=sha,
            looked_sha=seen_sha,
            looked_text=seen_text,
            change=change))
    except Exception:
        pass


def _refresh_canvas_state(st, note=None):
    """Rebuild the shared state from the canvas as it now stands.

    cmd_stroke writes the state with a stroke's measurements. undo, save and
    abandon change the canvas without one, and used to leave the state
    describing a stroke that was no longer there.
    """
    try:
        import brush_predictor as bp
        import canvas_state as cs
    except Exception:
        return
    try:
        img = _render(st)
        w, h = int(st["width"]), int(st["height"])
        seen_sha, seen_text = cs.last_description()
        last = (st.get("strokes") or [])
        cs.write(cs.build(
            st,
            features=bp.measure(img, [0, 0, w, h], st.get("background", "white")),
            last_action=bp.action_of(st, last[-1]) if last else None,
            predicted=None, observed=None, error=None,
            art=bp.load_artifact(),
            pixels_sha=bp.pixels_sha256(img),
            looked_sha=seen_sha, looked_text=seen_text, change=None))
    except Exception:
        pass


def _sm_settle(st, s, cap, after_img):
    """Measure the result, learn from it, then write down what happened.

    The locked update runs before the tuple is appended: `model_updated` is a
    record of what actually happened, so it cannot be written until it has.
    """
    bp = cap.get("bp")
    if bp is None:
        return
    observed = error = scored = None
    updated = False
    reason = cap.get("reason")
    try:
        if cap.get("ok") and after_img is not None:
            observed = bp.measure(after_img, cap["roi"],
                                  st.get("background", "white"))
            if cap.get("predicted"):
                error = _sm_error(cap["predicted"], observed)
                scored = {"model_mae": error["mean"],
                          "predicted_mean_rgb": cap["predicted"]["mean_rgb"],
                          "observed_mean_rgb": observed["mean_rgb"]}
            if s.get("shape") == "wash":
                updated, info = bp.update(cap["before"], cap["action"], observed,
                                          cap["n_washes_before"], scored)
                if not updated and info.get("reason"):
                    reason = info["reason"]
        elif after_img is None and not reason:
            reason = "the after-image did not render"
    except Exception as e:
        reason = "{}: {}".format(type(e).__name__, e)
    valid = bool(cap.get("ok") and observed is not None)
    # The state is built from these rather than measuring the canvas a second
    # time.
    cap["observed"], cap["error"] = observed, error
    try:
        after_sha = bp.pixels_sha256(after_img) if after_img is not None else None
        bp.log_tuple(bp.make_record(
            st, len(st.get("strokes", [])), cap.get("before"),
            cap.get("action"), cap.get("predicted"), observed, error,
            cap.get("model_version"), cap.get("sample_count_before"),
            cap.get("n_washes_before"), cap.get("roi") or [0, 0, 0, 0],
            cap.get("before_sha"), after_sha, updated,
            valid=valid, invalid_reason=None if valid else reason))
    except Exception:
        # The log is evidence, not control flow. It never breaks a stroke.
        pass


# ----------------------------------------------------------------- commands
# 2026-10-08 (ASTRA_PAINT_SIZE_PARSE, default on): five failed opens overnight wrote the size as one token --
# '128 128', '128 64', '64x64', '64,64' -- and int() refused it with a bare ValueError. Those forms (and 64\u00d764,
# 64 x 64, 128.0) are the size; anything else is refused with an example of the form that works.
OPEN_EXAMPLE = "open 256 256 Evening field (a size written 256x256, 256,256 or '256 256' also works)"
# ASTRA_PAINT_NEUTRAL_EXAMPLES (Wren, 20 Oct 2026; Jasper approved 22:47 BST; default off): no example title.
OPEN_EXAMPLE_NEUTRAL = "open 256 256 <title> (a size written 256x256, 256,256 or '256 256' also works)"


def _neutral_on():
    # Always on (Wren, 22 Oct 2026; Jasper asked 15:46 BST; my own tool, fixed directly with no switch): no example in my
    # brush's help names a colour or a title, so nothing here suggests what to paint. ASTRA_PAINT_NEUTRAL_EXAMPLES no
    # longer turns it off.
    return True


def _open_example():
    return OPEN_EXAMPLE_NEUTRAL if _neutral_on() else OPEN_EXAMPLE


def parse_open_args(args):
    """(width, height, title tokens) from open's args, or ValueError saying the form that works."""
    import re
    args = [str(a) for a in args]
    if _plus_on():
        # ASTRA_PAINT_STROKES_PLUS: 'width=400 height=100 title=...' (22 refused opens) is the size and title.
        try:
            import brush_plus as _bpo
            _kw = _bpo.open_keywords(args)
        except Exception:
            _kw = None
        if _kw:
            args = _kw
    number = r'(\d+(?:\.\d+)?)'
    if not args:
        return 512, 512, []
    pair = re.fullmatch(r'\s*' + number + r'\s*(?:[xX*,\u00d7]|\s)\s*' + number + r'\s*', args[0])
    if pair:
        return int(float(pair.group(1))), int(float(pair.group(2))), args[1:]
    if re.fullmatch(r'\s*' + number + r'\s*', args[0]):
        if len(args) == 1:
            return int(float(args[0])), 512, []
        if re.fullmatch(r'\s*' + number + r'\s*', args[1]):
            return int(float(args[0])), int(float(args[1])), args[2:]
    raise ValueError("open needs the size first, then the title: " + _open_example()
                     + ". I could not read a size from {!r}.".format(" ".join(args)[:60]))


def open_title(args):
    """The title an open call names ('' when none), or None when its size cannot be read."""
    try:
        if os.environ.get('ASTRA_PAINT_SIZE_PARSE', '1') != '0':
            rest = parse_open_args(args)[2]
        else:
            [int(a) for a in list(args)[:2]]
            rest = list(args)[2:]
    except (TypeError, ValueError):
        return None
    return " ".join(str(a) for a in rest).strip()


def cmd_open(args):
    st = _load()
    _pre = [str(a).strip().lower() for a in args if str(a).strip().lower() in _KNOWN_TITLE_FLAGS]
    args = [a for a in args if str(a).strip().lower() not in _KNOWN_TITLE_FLAGS]
    if os.environ.get('ASTRA_PAINT_SIZE_PARSE', '1') != '0':
        try:
            _w, _h, _rest = parse_open_args(args)
        except ValueError as e:
            return str(e)
        args = [str(_w), str(_h)] + list(_rest)
    w = int(args[0]) if len(args) > 0 else 512
    h = int(args[1]) if len(args) > 1 else 512
    _tt, _fk, _fu = title_flags(" ".join(str(a) for a in args[2:]))
    _fk = _pre + _fk
    _fnote = _flags_note(_fk, _fu)
    title = _tt.strip() or "untitled"
    _named = bool(_tt.strip())
    if st and st.get("open"):
        if st.get("strokes"):
            # Work in progress. Nothing here may touch it.
            return ("A canvas is ALREADY open ({}x{}, {} strokes). Keep "
                    "painting on it, or `save` / `abandon` first.\n\n{}"
                    .format(st["width"], st["height"], len(st["strokes"]),
                            _menu(st)))
        if _named and title != st.get("title"):
            # Blank canvas, and I have just said I want to paint something
            # else. The title is only a note of what I am setting out to
            # do; no work is lost by it following what I last said, while
            # refusing would leave the easel labelled with an older
            # intention than the one everything else is reporting.
            was = st.get("title")
            st["title"] = title
            _save_state(st)
            return _report(st, "The canvas was already open and still "
                               "blank, so it is now titled {!r} (it was "
                               "{!r}).{}".format(title, was, _fnote))
        return _report(st, "A blank canvas is already open, titled "
                           "{!r}.".format(st.get("title")))
    w, h = max(64, min(1536, w)), max(64, min(1536, h))
    st = {"open": True, "width": w, "height": h, "title": title,
          "background": "white", "strokes": [],
          "opened_ts": time.time()}
    _save_state(st)
    _untitled = "" if _named else (" No title was given, so it is untitled (fact). Options: "
                                   "`title <title>` names it, or it stays untitled.")
    return _report(st, "Canvas open: {}x{}, white, titled {!r}. Nothing on it yet.{}{}".format(
        w, h, title, _untitled, _fnote))


_KNOWN_TITLE_FLAGS = {"--new-canvas": "sets aside a canvas that has work on it before a new one opens",
                      "--set-aside": "puts a canvas that has work on it aside as a draft",
                      "--draft": "is an option of save (save --draft)",
                      "--title": "marks the title"}


def title_flags(text):
    """(title, known flags taken out, unknown flags left in) -- flags anywhere in the words, glued --titleX included."""
    import re
    known, unknown, kept = [], [], []
    for w in str(text or "").split():
        m = re.fullmatch(r"(--[A-Za-z][A-Za-z-]*)(.*)", w)
        if not m:
            kept.append(w)
            continue
        flag, rest = m.group(1).lower(), m.group(2)
        if flag in _KNOWN_TITLE_FLAGS and not rest:
            known.append(flag)
        elif flag.startswith("--title") and m.group(0)[7:]:
            known.append("--title")
            kept.append(m.group(0)[7:].lstrip("=:"))
        elif flag in _KNOWN_TITLE_FLAGS and rest[:1] in ("=", ":"):
            known.append(flag)
            if rest[1:]:
                kept.append(rest[1:])
        else:
            unknown.append(w)
            kept.append(w)
    return " ".join(k for k in kept if k), known, unknown


def _flags_note(known, unknown):
    out = ""
    if known:
        out += " Taken out of the title as options, not title words: {} ({}).".format(
            ", ".join(dict.fromkeys(known)), "; ".join("{} {}".format(f, _KNOWN_TITLE_FLAGS[f]) for f in dict.fromkeys(known)))
    if unknown:
        out += " Not a known option, so left in the title as written: {}. The known ones are {}.".format(
            ", ".join(unknown), ", ".join(_KNOWN_TITLE_FLAGS))
    return out


def _clean_title(s):
    """Markdown and wrapping quotes off, spaces collapsed; never shortened (only a filename is cut)."""
    import re
    s = " ".join(re.sub(r"[*_`#]+", "", str(s or "")).split())
    prev = None
    while s and s != prev:
        prev = s
        s = s.strip().strip('"\'\u201c\u201d\u2018\u2019\u00ab\u00bb\u201e').strip().rstrip(" ,;:").strip()
    return s


def cmd_title(args):
    """Name the open canvas (22 Oct 2026). With no words, the current title is reported and nothing changes."""
    st = _load()
    if not st or not st.get("open"):
        return "No canvas is open, so there is nothing to title."
    _tt, _fk, _fu = title_flags(" ".join(str(a) for a in args))
    t = _clean_title(_tt)
    if not t:
        return "The canvas is titled {!r}. `title <title>` names it; with no words nothing changed.".format(
            st.get("title") or "untitled")
    was = st.get("title") or "untitled"
    st["title"] = t
    _save_state(st)
    return "The canvas is now titled {!r} (it was {!r}).{}".format(t, was, _flags_note(_fk, _fu))


def _wash_tally(st):
    """(washes laid, marks under the last wash) -- what a new wash would cost.

    Only marks that come AFTER the last wash are still fully visible; anything
    before it is already glazed. So the number that matters when deciding
    whether to wash again is how much fresh work is about to go under.
    """
    ss = (st or {}).get("strokes") or []
    washes = sum(1 for s in ss if s.get("shape") == "wash")
    fresh = 0
    for s in reversed(ss):
        if s.get("shape") == "wash":
            break
        fresh += 1
    return washes, fresh


def _alpha_of(v, default=40):
    """Alpha as she writes it: 0-255, or a 0-1 fraction.

    The menu gave no range, so a fraction is a fair reading of an unstated
    scale rather than a mistake. Anything unreadable keeps the default instead
    of failing the whole stroke over an optional argument.
    """
    try:
        f = float(str(v).strip())
    except Exception:
        return default
    if f <= 1.0:
        f = f * 255.0
    return max(0, min(255, int(round(f))))


# Quotes round a value are what writing a literal looks like. #FFD700 is the
# same colour either way, and she lost 11 strokes in one painting to the
# difference.
_STRIP = "[]\"'*_`"


def _gave(rest):
    """What she actually gave, for the count refusal. ASTRA_BRUSH_HONEST_COUNT
    (2026-10-13, default on): count numbers and other words separately --
    "I gave 6" was the token count, said when she had given 4 numbers, a
    colour and a width word. 0 reports the token count as before."""
    if os.environ.get("ASTRA_BRUSH_HONEST_COUNT", "1") != "1":
        return len(rest)
    n = 0
    for x in rest:
        try:
            float(x)
            n += 1
        except (TypeError, ValueError):
            pass
    other = len(rest) - n
    sys.stderr.write("[BRUSH] count refusal: {} number(s), {} other\n".format(n, other))
    return "{} number{}{}".format(n, "" if n == 1 else "s",
                                   " and {} other word{} ({})".format(
                                       other, "" if other == 1 else "s",
                                       ", ".join(str(x) for x in rest if not _isnum(x)))
                                   if other else "")


def _isnum(x):
    try:
        float(x)
        return True
    except (TypeError, ValueError):
        return False


_DEFAULTS = []   # what the last parse filled in because the stroke did not say (22 Oct 2026); named in its result


def _defaults_line(s):
    """' Defaults applied: ...' for the stroke just laid, or ''."""
    d = list(_DEFAULTS)
    if s.get("plus"):
        try:
            import brush_plus as _bpd
            d += [x for x in getattr(_bpd, "DEFAULTS", []) if x not in d]
        except Exception:
            pass
    return (" Defaults applied (not given in the stroke): " + "; ".join(d) + ".") if d else ""


def _parse_stroke(args):
    shape = args[0].lower().strip(_STRIP)
    rest = list(args[1:])
    # She attaches the menu's bracket to the colour -- "olive[2]",
    # "lightgray[140]" (2026-09-02) -- and the colour was refused as unknown.
    # A bracket after a name is a separate argument. A bracket at the START
    # of a token ("[width]3", "[3]") is left for the loop below.
    _split = []
    for a in rest:
        a = str(a)
        i = a.find("[")
        if i > 0 and "]" in a[i:]:
            _split.extend([a[:i], a[i:]])
        else:
            _split.append(a)
    rest = _split
    # The menu writes optional arguments as [width] and [alpha]; she copies the
    # brackets, which is the menu's doing rather than hers. Strip them.
    # She writes the menu's own notation with the value attached --
    # "[width]3", "[alpha]0.4" -- because that is the form the menu showed her.
    # Take the value out of it rather than refusing what we taught.
    _KEYS = ("outline_width", "width", "alpha", "outline")
    _clean = []
    for a in rest:
        a = str(a).strip()
        # Brackets come off FIRST, so "[width=1.5]" and "[width]3" and
        # "width=1.5" all reduce to the same thing. Handling only one of the
        # three refused the other two, which is the menu's notation combined
        # with an obvious convention -- not a mistake of hers.
        a = a.strip(_STRIP).strip()
        _low = a.lower()
        for _k in _KEYS:
            if _low.startswith(_k):
                _tail = a[len(_k):].lstrip("=: ").strip()
                a = _tail
                break
        a = a.strip(_STRIP).strip()
        if a and a.lower() not in _KEYS:
            _clean.append(a)
    rest = _clean
    if shape != "poly":
        # poly genuinely takes x,y pairs. Every other shape wants plain
        # numbers, and comma-paired coordinates are the natural slip once poly
        # has shown pairs are a thing.
        _flat = []
        for a in rest:
            if "," in a and all(p.strip().lstrip("-").isdigit()
                                for p in a.split(",") if p.strip()):
                _flat.extend(p.strip() for p in a.split(",") if p.strip())
            else:
                _flat.append(a)
        rest = _flat
    if shape != "poly" and os.environ.get("ASTRA_BRUSH_NUMBER_LISTS", "1") == "1":
        # ASTRA_BRUSH_NUMBER_LISTS (2026-10-13): she writes coordinates as a
        # list in one argument -- "[0, 0], [64, 64]", "[32, 32, 96, 32]",
        # "16, 32; 32, 20" -- and the stroke was refused as "not a number".
        # A token made only of numbers and list punctuation is those numbers,
        # in her order. Nothing is added or dropped; the count check below
        # still decides whether the shape has what it needs.
        import re as _re_nl
        _nl, _acted = [], []
        for a in rest:
            if (_re_nl.fullmatch(r"[\s\d.,;\[\]()-]+", a) and _re_nl.search(r"\d", a)
                    and _re_nl.search(r"[,;\s\[\]()]", a.strip())):
                _found = _re_nl.findall(r"-?\d+(?:\.\d+)?", a)
                _nl.extend(_found)
                _acted.append(a)
            else:
                _nl.append(a)
        if _acted:
            sys.stderr.write("[BRUSH] number list read as separate numbers: {} -> {}\n".format(
                _acted, [x for x in _nl if _re_nl.fullmatch(r"-?\d+(?:\.\d+)?", str(x))]))
            rest = _nl
    _from_list = bool(shape != "poly" and os.environ.get("ASTRA_BRUSH_NUMBER_LISTS", "1") == "1" and _acted)

    def nums(k):
        return [float(x) for x in rest[:k]]

    if shape == "wash":
        col = rest[0] if rest else "white"
        alpha = _alpha_of(rest[1], 40) if len(rest) > 1 else 40
        if not rest:
            _DEFAULTS.append("colour white (none given)")
        if len(rest) < 2:
            _DEFAULTS.append("alpha 40 of 255 (none given)")
        _st_now = _load()
        _w, _fresh = _wash_tally(_st_now)
        # Washing a bare canvas as a ground is free -- nothing under it to
        # lose. The damage is glazing over work, again and again, without
        # being able to see the accumulation.
        if _w >= 3 and _fresh > 0:
            raise ValueError(
                "I have already glazed the whole canvas {} times, and {} "
                "mark(s) would go under another one. That is what flattened "
                "the last picture. I paint marks instead, or `undo` back to "
                "the glaze I want.".format(_w, _fresh))
        if not colour_is_real(col):
            raise _no_such_colour(col)
        return {"shape": "wash", "args": [], "colour": col, "alpha": alpha}
    if shape == "poly":
        pts, col = [], "black"
        # She writes the menu's own word back at us -- "poly x,y x,y colour red"
        # -- so the label is not a coordinate and not a colour.
        rest = [tok for tok in rest if tok.lower() != "colour"]
        if not any("," in tok for tok in rest):
            # Flat coordinates: "90 20 105 30 115 25". An even run of plain
            # numbers is unambiguously pairs, and refusing it throws away a
            # shape that was entirely clear.
            _nums, _tail = [], []
            for tok in rest:
                if _tail:
                    _tail.append(tok)
                    continue
                try:
                    _nums.append(float(tok))
                except (TypeError, ValueError):
                    _tail.append(tok)
            if len(_nums) >= 6 and len(_nums) % 2 == 0:
                rest = (["{},{}".format(_nums[i], _nums[i + 1])
                         for i in range(0, len(_nums), 2)] + _tail)
        for tok in rest:
            if "," in tok:
                x, y = tok.split(",", 1)
                pts.append([float(x), float(y)])
            else:
                col = tok
                break
        if len(pts) < 3:
            raise ValueError("poly needs at least 3 points like 10,10 90,20 50,80")
        if col == "black" and not any("," not in tok for tok in rest):
            _DEFAULTS.append("colour black (none given)")
        if not all(math.isfinite(value) for point in pts for value in point):
            raise ValueError("poly coordinates must be finite numbers")
        if not colour_is_real(col):
            raise _no_such_colour(col)
        return {"shape": "poly", "args": pts, "colour": col, "alpha": 255}

    need = {"line": 4, "curve": 6, "dot": 3, "circle": 3, "rect": 4}
    # What the numbers ARE, not just how many. She gave a curve four numbers on
    # four separate occasions across two paintings -- reading it as a line, with
    # a start and an end. The count alone never told her what was missing.
    _says = {
        "line": "start x y, then end x y",
        "curve": "start x y, a control point x y that it bends toward, "
                 "then end x y",
        "dot": "centre x y, then a radius",
        "circle": "centre x y, then a radius",
        "rect": "one corner x y, then the opposite corner x y",
    }
    if shape not in need:
        raise ValueError("unknown shape {!r}".format(shape))
    k = need[shape]
    if _from_list:
        # A list is read as numbers only when it fits: extra numbers are never
        # taken as a width or dropped. She is told, in the shape's terms.
        _lead = 0
        for x in rest:
            if not _isnum(x):
                break
            _lead += 1
        if _lead > k:
            raise ValueError(
                "{} needs {} numbers -- {} -- then a colour. My list gave {} "
                "numbers; I keep the ones I mean and send it again.".format(
                    shape, k, _says.get(shape, ""), _lead))
    if len(rest) < k + 1:
        raise ValueError(
            "{} needs {} numbers -- {} -- then a colour. I gave {}.".format(
                shape, k, _says.get(shape, ""), _gave(rest)))
    try:
        a = nums(k)
    except (TypeError, ValueError):
        # She gave the right NUMBER of tokens but one of them is not a number --
        # five coordinates and a colour, say. Reading it as "6 numbers" then
        # letting float() fail put a raw Python error in front of her:
        #   could not convert string to float: '#f8e8d5'
        # She should be told what the shape wants, like every other refusal.
        raise ValueError(
            "{} needs {} numbers -- {} -- then a colour, and one of the first "
            "{} is not a number.".format(shape, k, _says.get(shape, ""), k))
    if not all(math.isfinite(value) for value in a):
        raise ValueError("{} coordinates and radius must be finite numbers".format(shape))
    col = rest[k]
    if len(rest) > k + 1:
        # "light grey" is lightgrey, "dark sea green" is darkseagreen, "blue
        # violet" is blueviolet. Joining is how the colour is spelled in
        # English, not a guess at what she meant.
        #
        # LONGEST FIRST, and tried even when the first token is already a real
        # colour. Both orders of that were wrong before: two-token-only made
        # "dark sea green" fall through to a search that picked `green`, and
        # skipping the join when the first token was real made "blue violet"
        # into `blue` with a word left unexplained. Preferring the longest real
        # name accounts for everything she wrote.
        #
        # Safe because only a join that IS a colour is accepted, and colour
        # names contain no digits: "teal 8" -> teal8, "firebrick [3]" ->
        # firebrick3, "navy width=2" -> navy2. None are colours, so no argument
        # can be swallowed.
        for _n in (4, 3, 2):
            if len(rest) < k + _n:
                continue
            _joined = "".join(str(x) for x in rest[k:k + _n]).replace(" ", "")
            if colour_is_real(_joined):
                col = _joined
                rest = rest[:k + 1] + rest[k + _n:]
                break
    if not colour_is_real(col):
        # She sometimes names a colour and then gives the hex for it. Either is
        # a real answer; take whichever the renderer can actually use.
        for _alt in rest[k + 1:k + 3]:
            if colour_is_real(_alt):
                col = _alt
                break
    _default_w = 3 if shape in ("line", "curve") else 0
    width = _default_w
    _wgiven = False
    if len(rest) > k + 1:
        try:
            width = int(float(rest[k + 1]))
            _wgiven = True
        except (TypeError, ValueError):
            # She named a real colour and then gave its hex as well; the extra
            # token lands here. Refusing the whole stroke over an argument the
            # menu marks optional throws away a mark that was otherwise clear.
            width = _default_w
    if not _wgiven:
        if shape in ("line", "curve"):
            _DEFAULTS.append("width 3 (none given)")
        elif shape in ("circle", "rect"):
            _DEFAULTS.append("filled, no outline width given")
    if not colour_is_real(col):
        raise _no_such_colour(col)
    return {"shape": shape, "args": a, "colour": col, "alpha": 255, "width": width}


# ASTRA_PAINT_STROKES_PLUS (2026-10-18): 783 refused strokes since 1 Sep were mostly forms I
# could not read (key=value, start=(x,y), many-point curves, #name colours) or shapes I did not
# have (gradient, text, arc, ellipse, bezier, band). With the switch on, a stroke the old parser
# refuses gets a second look in brush_plus; anything the old parser accepts is untouched.
_PLUS_MENU = ("  EXECUTE_TOOL: brush.py | stroke <shape> ...   where <shape> is also one of: gradient,\n"
              "         text, ellipse, arc, bezier, spray, blur, fill, custom (a stroke that does not\n"
              "         parse lists every form)\n")


def _plus_on():
    return os.environ.get("ASTRA_PAINT_STROKES_PLUS", "0").strip() == "1"


def _plus_forms():
    import brush_plus as _bpf
    if _neutral_on() and hasattr(_bpf, "forms"):   # ASTRA_PAINT_NEUTRAL_EXAMPLES
        return _bpf.forms() + ("COLOURS: any CSS colour name (`colours` lists the 148) or #rrggbb; a name that is "
                               "neither is refused, never painted as something else.\n"
                               "<...> stands for a value to fill in; a placeholder written as-is is refused.")
    return (_bpf.FORMS + "COLOURS: any CSS name (teal, goldenrod, darkslateblue...) or #rrggbb; "
            "a name I invent is refused, not painted black.")


_OLD_SHAPES = ("line", "curve", "dot", "circle", "rect", "poly", "wash")


def _multi_shape(args):
    """ASTRA_PAINT_MULTI_SHAPE_SPLIT: does this one stroke command name several shapes?
    False when the switch (or plus) is off, so the old path is untouched."""
    if not _plus_on() or os.environ.get("ASTRA_PAINT_MULTI_SHAPE_SPLIT", "0").strip() != "1":
        return False
    try:
        import brush_plus as _bpm
        return bool(_bpm.split_shapes(args))
    except Exception:
        return False


def _plus_second_look(st, args, err, multi=False):
    """(stroke, error): the refused stroke read again, or (None, the clearest error)."""
    if str(err).startswith("I have already glazed"):
        return None, err
    try:
        import brush_plus as _bpl
    except Exception:
        return None, err
    _bpl.NO_SUCH_COLOUR = _no_such_colour
    _bpl.COVER_W, _bpl.COVER_H = int(st["width"]), int(st["height"])
    try:
        again = None if multi else _bpl.rewrite_old(args)  # several shapes: never squeeze into one old form
        if again:
            s = _parse_stroke(again)
            sys.stderr.write("[BRUSH] [PLUS] read {!r} as {!r}\n".format(" ".join(map(str, args))[:80], again))
            return s, err
    except Exception as e2:  # noqa: BLE001
        if str(e2).startswith("I have already glazed"):
            return None, e2
    try:
        s = _bpl.parse(args, int(st["width"]), int(st["height"]))
        sys.stderr.write("[BRUSH] [PLUS] {} stroke with {} op(s)\n".format(s["shape"], len(s["ops"])))
        return s, err
    except Exception as e3:  # noqa: BLE001
        shape = _bpl._shape_and_text(args)[1]
        keep_old = (shape in _OLD_SHAPES and "unknown shape" not in str(err)
                    and "could not convert" not in str(err))
        return None, (err if keep_old else e3)


def cmd_stroke(args):
    st = _load()
    if not st or not st.get("open"):
        return ("No canvas is open. Start one first:\n"
                "  EXECUTE_TOOL: brush.py | open 512 512 <title>")
    if len(st["strokes"]) >= MAX_STROKES:
        return ("The canvas is full ({} strokes). Save it or abandon it.\n\n{}".format(
            MAX_STROKES, _menu(st)))
    if not args:
        return "A stroke needs a shape.\n\n" + _menu(st)
    _ph = placeholders_in(args)
    if _ph:
        e = ValueError("{} {} placeholder{} from a form, standing for a number or a colour to fill in, not "
                       "{}; nothing was painted.".format(", ".join(repr(p) for p in _ph[:6]),
                                                          "is a" if len(_ph) == 1 else "are",
                                                          "" if len(_ph) == 1 else "s",
                                                          "a value" if len(_ph) == 1 else "values"))
        try:
            import brush_predictor as _bp_ph
            _bp_ph.log_refusal(st, args, e)
        except Exception:
            pass
        return "That stroke did not parse: {}\n\n{}".format(e, _plus_forms() if _plus_on() else _menu(st))
    del _DEFAULTS[:]
    try:
        import brush_plus as _bpz
        del _bpz.DEFAULTS[:]
    except Exception:
        pass
    _ms = _multi_shape(args)  # ASTRA_PAINT_MULTI_SHAPE_SPLIT; False when off
    try:
        if _ms:
            raise ValueError("one stroke names several shapes")
        s = _parse_stroke(args)
    except Exception as e:
        s = None
        if _plus_on():
            s, e = _plus_second_look(st, args, e, multi=_ms)
        if s is None:
            # I meant to do this and it did not happen. That belongs in the record
            # as much as the strokes that worked -- otherwise the log says only
            # what the world let me do, never what I tried.
            try:
                import brush_predictor as _bp_ref
                _bp_ref.log_refusal(st, args, e)
            except Exception:
                pass
            if _plus_on():
                return "That stroke did not parse: {}\n\n{}".format(e, _plus_forms())
            return "That stroke did not parse: {}\n\n{}".format(e, _menu(st))
    # 1-3: render the canvas as it stands, measure the patch this stroke will
    # touch, and say what I think the stroke will do to it -- before it does.
    cap = _sm_capture(st, s)
    # 4: the stroke goes down.
    st["strokes"].append(s)
    _save_state(st)
    # 5: render the result once. This same image is measured, and then handed
    # to _report so looking at it does not render it again.
    try:
        after_img = _render(st, _PNG)
    except Exception:
        after_img = None
    # 6-8: measure, learn under the lock, write the tuple.
    _sm_settle(st, s, cap, after_img)
    _write_canvas_state(st, s, cap, after_img)
    # 9: numbers only. NO look -- a stroke never waits on the vision model.
    # _paint_until_finished calls `look` once per round, which is where I am
    # actually deciding anything; looking again after every individual stroke
    # cost seconds each and told me nothing I would act on until the round
    # ended anyway.
    if _plus_on() and s.get("plus"):
        _shown = (s.get("label") or s.get("colour", "")) if os.environ.get(
            "ASTRA_PAINT_GRADIENT_LABEL", "0").strip() == "1" else s.get("colour", "")  # ASTRA_PAINT_GRADIENT_LABEL
        return _report(st, "Stroke {} laid down: {} {}.{}{}".format(
            len(st["strokes"]), s["shape"], _shown,
            " ({})".format(s["note"]) if s.get("note") else "", _defaults_line(s)), look=False)
    return _report(st, "Stroke {} laid down: {} {}.{}".format(
        len(st["strokes"]), s["shape"], s.get("colour", ""), _defaults_line(s)), look=False)


CONSIDER_ALPHAS = [15, 30, 50, 75, 100, 130, 160, 190, 220]


def cmd_consider(args):
    """Which strength of wash gets nearest what I said I want.

    I choose what the canvas should become. The model only works out how strong
    a wash gets there, and it does not lay it -- it hands me the command and I
    decide. It has never chosen a colour for me and it does not start here.
    """
    st = _load()
    if not st or not st.get("open"):
        return ("No canvas is open, so there is nothing to consider.\n"
                "  EXECUTE_TOOL: brush.py | open 512 512 <title>")
    try:
        import brush_predictor as bp
    except Exception as e:
        return _report(st, "I cannot reach my predictor ({}: {}).".format(
            type(e).__name__, e), look=False)

    # Do not advise an action the guard is about to refuse. The shared state
    # already works out what is genuinely available; reading it here is the
    # first time that state decides something other than whether to look.
    try:
        import canvas_state as _cs_av
        _available = (_cs_av.actions_of(st) or {}).get("available") or []
    except Exception:
        _available = ["wash"]
    if "wash" not in _available:
        _w, _fresh = _wash_tally(st)
        return _report(st, "I have already glazed this canvas {} times and {} "
                       "mark(s) are sitting on top of the last one, so another "
                       "wash would be refused. There is nothing for me to "
                       "recommend here -- I paint marks, or `undo` back to the "
                       "glaze I want.".format(_w, _fresh), look=False)

    art = bp.load_artifact()
    n = int(art.get("n_samples", 0))
    if n < bp.COLD_START_N:
        return _report(st, "I have laid {} wash(es) of the {} I need before I "
                       "will say what another one would do. I find out by "
                       "painting, not by guessing.".format(n, bp.COLD_START_N),
                       look=False)

    # Correcting one sample at a time keeps the recent-error number honest, but
    # it does NOT resolve the weights: measured, the online model is worse than
    # random at picking a STRENGTH once the colour is fixed, which is the whole
    # of what is being asked here. Replaying the log fixes that, so it happens
    # before I answer rather than after I have been wrong.
    _replayed, _stale = None, None
    if bp.needs_consolidation(art):
        _ok, _info = bp.consolidate()
        if _ok:
            art = bp.load_artifact()
            n = int(art.get("n_samples", 0))
            _replayed = _info
        else:
            # Answering anyway from a model I know has not settled would be the
            # dressed-up guess this whole thing exists to avoid.
            _stale = _info.get("reason")

    if not args:
        return _report(st, "Consider what? I name a colour I want to move "
                       "toward, or `flatter`:\n"
                       "  EXECUTE_TOOL: brush.py | consider " + ("<colour>" if _neutral_on() else "teal") + " [how far 0-1]\n"
                       "  EXECUTE_TOOL: brush.py | consider flatter [how much 0-1]",
                       look=False)

    img = _render(st)
    roi = [0, 0, int(st["width"]), int(st["height"])]
    before = bp.measure(img, roi, st.get("background", "white"))

    what = str(args[0]).lower().strip("*_`[]")
    try:
        amount = float(str(args[1]).strip("*_`[]")) if len(args) > 1 else 0.5
    except (TypeError, ValueError):
        amount = 0.5
    amount = max(0.05, min(0.95, amount))

    if what in ("flatter", "flat", "quieter", "mute"):
        # A wash in the canvas's OWN average colour mutes the marks without
        # dragging the whole picture toward some new hue.
        colour = "#{:02x}{:02x}{:02x}".format(
            *[max(0, min(255, int(round(v * 255)))) for v in before["mean_rgb"]])
        target = {"std_rgb": [s * (1.0 - amount) for s in before["std_rgb"]]}
        aim = "quieter by about {:.0%}, without shifting the colour".format(amount)
    else:
        colour = what
        if not colour_is_real(colour):
            return _report(st, str(_no_such_colour(colour)), look=False)
        from PIL import ImageColor
        tc = [c / 255.0 for c in ImageColor.getrgb(colour)[:3]]
        target = {
            "mean_rgb": [b * (1 - amount) + c * amount
                         for b, c in zip(before["mean_rgb"], tc)],
            "std_rgb": [s * (1 - amount) for s in before["std_rgb"]],
        }
        aim = "about {:.0%} of the way toward {}".format(amount, colour)

    cands = [bp.wash_action(colour, a) for a in CONSIDER_ALPHAS]
    pick, ranked = bp.choose(art, before, cands, target)
    if pick is None:
        return _report(st, "I could not work that one out.", look=False)

    far = set(bp.outside_experience(art, cands, before=before))
    lines = ["If I want this canvas {}:".format(aim), ""]
    for idx, dist, pred in ranked[:3]:
        lines.append(
            "  wash {} {:<3}  -> colour {}  spread {}{}".format(
                colour, cands[idx]["alpha_255"],
                _fmt_rgb(pred["mean_rgb"]), _fmt_rgb(pred["std_rgb"]),
                _beyond(art, cands[idx]) if idx in far else ""))
    lines.append("")
    best_alpha = cands[pick]["alpha_255"]
    lines.append("  Nearest is {} at {}. If I want it:".format(colour, best_alpha))
    lines.append("  EXECUTE_TOOL: brush.py | stroke wash {} {}".format(
        colour, best_alpha))
    lines.append("")
    lines.append("  This is what I EXPECT from {} wash(es) I have laid, not what "
                 "I have seen.".format(n))
    if _replayed:
        lines.append("  (I went back over all {} of them {} times first, because "
                     "correcting one at a time never settles the arithmetic.)"
                     .format(_replayed.get("samples"), _replayed.get("epochs")))
    if _stale:
        lines.append("  WARNING: I could not go back over my washes ({}), so this "
                     "comes from a model that has only ever seen each wash once. "
                     "Measured, that model is no better than guessing at which "
                     "STRENGTH to use. Treat the colour as the real answer and "
                     "the number as barely informed.".format(_stale))
    if pick in far:
        lines.append("  And it is outside the range I have actually painted, so "
                     "it is a guess further than my experience goes.")
    lines.append("  Nothing is on the canvas until I put it there.")
    return _report(st, "\n".join(lines), look=False)


def _fmt_rgb(v):
    return "[{:.2f} {:.2f} {:.2f}]".format(*v)


def _beyond(art, cand):
    """Why this one is unvouched-for -- which is not always the same reason.

    "I have never laid one this strong" and "I have no record of what I have
    laid" are different claims, and the second must not be dressed as the
    first.
    """
    lo, hi = art.get("alpha_min"), art.get("alpha_max")
    if lo is None or hi is None:
        return "   (no record of the strengths I have laid)"
    a = float(cand["alpha"])
    if a > hi:
        return "   (stronger than any wash I have laid)"
    if a < lo:
        return "   (fainter than any wash I have laid)"
    return "   (a canvas unlike any I have washed over)"


def _when(ts):
    try:
        return time.strftime("%a %d %b %H:%M", time.localtime(float(ts)))
    except Exception:
        return "a time not recorded"


def _tidy_reason(text):
    """A vision failure, shortened for a SAVED picture: the open-canvas boilerplate ('The canvas is rendered at ... the stroke list below is still true') does not apply to a file."""
    import re
    t = str(text or "").strip().strip("()")
    t = re.sub(r"\s*The canvas is rendered at.*$", "", t, flags=re.S)
    return t.replace("The canvas is rendered, but ", "").strip()[:160]


def _word_line(row):
    """What the ledger holds of the word after the sitting that made this picture, said as what it is: her reply and how it was read, or that no word was recorded and why."""
    word, said = str(row.get("word") or ""), " ".join(str(row.get("said") or "").split())
    tail = " (the one word I give after a sitting; I was told only that it ended 'finished')"
    if not word:
        why = ("the reply was not mine, a stand-in" if said.startswith("(not hers") else "the question was not asked" if said.startswith("(not asked")
               else "my reply held none of good, flat or bad" if said else "none was kept")
        return "WHAT I SAID WHEN IT WAS SAVED: no word of mine was recorded ({}){}".format(why, tail)
    if said and said.strip(" .!").lower() != word:
        return "WHAT I SAID WHEN IT WAS SAVED: {!r}, recorded as {!r}{}".format(said[:60], word, tail)
    return "WHAT I SAID WHEN IT WAS SAVED: {!r}{}".format(word, tail)


def _look_saved_result(args):
    """`look` with no canvas open: a look at a SAVED picture (the newest, or the one args name: a number counting from the newest, or words of its title), from its file. Returns (text, ok).

    The text is what is known about the picture from outside her wording: the look (the one made when it was saved if there is one, else a new one made now from the file), numbers measured from the pixels,
    the file, time and strokes, and the one word she gave after the sitting. It does not say what she thought; that is hers. ok is False when nothing could be shown (no picture, the file unreadable, or no
    look is kept and none could be made now): the caller then treats the call as FAILED and the text says why, keeping the measured numbers. It never opens the picture for painting (`open` starts a NEW
    blank canvas) and never touches the open canvas's remembered description.
    """
    import brush_looks as _bl
    pic, why = _bl.choose(args, directory=_DIR)
    if pic is None:
        return "No canvas is open and {}. `open` starts a new blank canvas.".format(why), False
    name = os.path.basename(pic["file"])
    try:
        from PIL import Image
        img = Image.open(pic["file"]).convert("RGB")
    except Exception as e:
        return "No canvas is open; the saved picture {} could not be read ({}).".format(name, type(e).__name__), False
    sha = _bl.sha12(img)
    measure = pic.get("measure") or _bl.measure_whole(img)
    stored = _bl.stored_look(pic["file"])
    if stored and _vision_refused(stored.get("text")):
        stored = None                                            # a kept "I can't see your image" is not a look; try a fresh one
    ok = True
    if stored:
        text = stored["text"]
        source = ("the look held when it was saved ({}; it was made at or before then)".format(_when(stored.get("at"))) if stored.get("source") == "save"
                  else "a later look at the file, made {}".format(_when(stored.get("at"))))
        _bl.note_view(pic["file"])                               # a kept look was READ: a later statement that she has not looked since saving would be false
    else:
        fresh = _look({}, img, strict=False, note=False)
        if str(fresh).startswith("("):
            text, source, ok = None, "none could be made now: " + _tidy_reason(fresh), False
        else:
            _bl.note_look(sha, fresh, source="later", file=pic["file"], title=pic.get("title"), measure=measure)
            text, source = " ".join(str(fresh).split()), "made now, from the saved file"
    lines = []
    if not ok:                                                   # the reason first: a caller that shows only the first line must not show what reads like a successful look
        lines.append("No look could be made of the saved picture {!r}: {}.".format(pic.get("title") or "untitled", source.replace("none could be made now: ", "").rstrip(".")))
    lines += ["A SAVED PICTURE (the canvas is not open): {!r}".format(pic.get("title") or "untitled"),
              "  {}; saved {}; {}. {}.".format(name, _when(pic.get("saved_at")), "{} stroke(s)".format(pic["strokes"]) if pic.get("strokes") else "strokes not recorded", why[:1].upper() + why[1:]),
              "LOOK ({}): {}".format(source, text if text else "(no description)")]
    if text:
        lines.append("  (a description by the vision model, the same model that writes my words; only the numbers below are measured from the pixels)")
    lines.append("MEASURED FROM THE PIXELS: mean colour {} spread {} coverage {} luminance {}".format(measure.get("mean_rgb"), measure.get("std_rgb"), measure.get("coverage"), measure.get("luminance")))
    try:
        import word_ledger as _wl
        mine = [r for r in _wl.rows(kind="paint", root=_ROOT, pictures=_bl.pictures(directory=_DIR)) if r.get("outcome") == "finished" and (r.get("item") or {}).get("file") == name]
        lines.append(_word_line(mine[-1]) if mine else "WHAT I SAID WHEN IT WAS SAVED: no word on record for this picture")
    except Exception:
        pass
    if ok:
        lines.append("`open` starts a NEW blank canvas; a saved picture cannot be reopened for painting.")
    return "\n".join(lines), ok


def _look_saved(args):
    return _look_saved_result(args)[0]


def cmd_look(_args):
    st = _load()
    if not st or not st.get("open"):
        if [str(a) for a in (_args or [])][:1] == ["--canvas"]:       # the painting loop asks about the OPEN canvas only: a closed one is not a reason to look at a saved picture
            return "No canvas is open."
        return _look_saved(_args)
    return _report(st, "Looking at the canvas as it stands.")


def cmd_status(_args):
    st = _load()
    if not st or not st.get("open"):
        return "No canvas is open. `EXECUTE_TOOL: brush.py | open` to start one."
    return _report(st, "Canvas {!r} is open.".format(st.get("title")), look=False)


def cmd_undo(_args):
    st = _load()
    if not st or not st.get("open"):
        return "No canvas is open."
    if not st["strokes"]:
        return "Nothing to undo yet.\n\n" + _menu(st)
    gone = st["strokes"].pop()
    _save_state(st)
    # Taking a stroke back is an event. The log said it stood; a record of
    # intention and effect that omits "I took that back" is not a record of
    # effect. The stroke's own tuple stays -- it was a true measurement when it
    # was made, and deleting it to match a later decision would be falsifying
    # the evidence.
    try:
        import brush_predictor as _bp_undo
        _bp_undo.log_undo(st, gone)
    except Exception:
        pass
    _refresh_canvas_state(st)
    return _report(st, "Took back the last stroke ({}).".format(gone["shape"]),
                   look=False)


def cmd_save(_args):
    st = _load()
    if not st or not st.get("open"):
        return "No canvas is open, so there is nothing to save."
    if not st["strokes"]:
        return "The canvas is still blank. Put a stroke down, or `abandon`."
    _opts = [str(a).strip() for a in (_args or []) if str(a).strip()]
    _draft = any(a.lower().lstrip("-") == "draft" for a in _opts)
    if _draft:
        # P4 (22 Oct 2026): `save --draft --title <name>` names the draft as she gives it.
        _name, _rest = _draft_name(_opts)
        return _save_draft(st, [a for a in _rest if a.lower().lstrip("-") != "draft"], name=_name)
    _unused = [a for a in _opts if a.lower().lstrip("-") != "draft"]
    _unused_note = (" save takes one option, --draft; not used: {}.".format(", ".join(_unused))) if _unused else ""
    os.makedirs(_SAVED, exist_ok=True)
    safe = "".join(c for c in str(st.get("title") or "untitled")
                   if c.isalnum() or c in " -_").strip().replace(" ", "_") or "untitled"
    # A title long enough to push the path past what Windows will open would
    # lose the picture at the last step, after all the work of painting it.
    safe = safe[:60].rstrip("_-") or "untitled"
    out = os.path.join(_SAVED, "{}_{}.png".format(time.strftime("%Y%m%d_%H%M%S"), safe))
    try:
        _finished = _render(st, out)
    except Exception as e:
        return "Could not save: {}: {}\n\n{}".format(type(e).__name__, e, _menu(st))
    # The picture has just been rendered to be saved; looking at it is looking
    # at THAT image, not a reason to build it a second time.
    seen = _look(st, _finished)
    # Keep what is known about the picture from OUTSIDE her wording (brush_looks): the look made now, numbers measured from the pixels, the file and time. Before this the look was shown once and
    # overwritten by the next one; a later question about the picture then had nothing to read. A failed note loses a note, never the painting.
    try:
        import brush_looks as _bl_save
        _bl_save.note_save(_bl_save.sha12(_finished), file=out, title=st.get("title"), saved_at=time.time(), strokes=len(st["strokes"]),
                           text=seen, ok=not str(seen).startswith("("), measure=_bl_save.measure_whole(_finished))
    except Exception:
        pass
    # The picture is done and nothing waits on the next stroke, so this is where
    # the slow half of learning belongs: go back over every wash logged so far
    # and refit. Correcting one at a time keeps the running error honest but
    # never settles the weights -- measured, it leaves the model unable to tell
    # a faint wash from a heavy one. Never on a stroke; that wait is what v1
    # took out.
    try:
        import brush_predictor as _bp
        if _bp.needs_consolidation(_bp.load_artifact()):
            _bp.consolidate()
    except Exception:
        # Learning is not allowed to cost her the painting she just finished.
        pass
    st["open"] = False
    st["saved_to"] = out
    st["closed_ts"] = time.time()
    _save_state(st)
    _refresh_canvas_state(st)
    return ("Saved: {}\n{} stroke(s), {}x{}.{}\nWhat the finished picture looks "
            "like:\n  {}\n\nThe canvas is closed. `open` starts a new one."
            .format(out, len(st["strokes"]), st["width"], st["height"], _unused_note, seen))


_TITLE_OPTS = ("--title", "--name", "-t")


def _draft_name(opts):
    """P4: the name she gives a draft, from `--title <words>` (or --name, or --title=<words>).

    The words after the option, up to the next --option, are the name, read whole; surrounding
    quotes and markdown are stripped. Returns (name or '', the other options). No name = ''.
    """
    name, rest, i = [], [], 0
    found = False
    while i < len(opts):
        a = opts[i]
        low = a.lower()
        hit = next((o for o in _TITLE_OPTS if low == o or low.startswith(o + "=")), None)
        if hit and not found:
            found = True
            if "=" in a:
                name.append(a.split("=", 1)[1])
            i += 1
            while i < len(opts) and not opts[i].startswith("--"):
                name.append(opts[i])
                i += 1
            continue
        rest.append(a)
        i += 1
    text = " ".join(" ".join(name).split()).strip().strip("*_`").strip().strip("\"'\u201c\u201d\u2018\u2019").strip()
    if found and not text:
        rest.append("--title")   # the option with no name after it: reported as not used, with the form
    return text, rest


def strokes_sig(st):
    """A short signature of the strokes on a canvas (P4): a turn-end copy can tell a draft she already kept."""
    import hashlib
    try:
        return hashlib.sha1(json.dumps(st.get("strokes") or [], sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    except Exception:
        return ""


def _save_draft(st, unused=(), name=""):
    """save --draft (22 Oct 2026): a draft copy (PNG + state JSON) under brush/drafts/saved; the canvas stays open.

    P4: `--title <name>` names the draft file and its record; the canvas keeps its own title."""
    d = os.path.join(_DIR, "drafts", "saved")
    os.makedirs(d, exist_ok=True)
    label = name or st.get("title") or "untitled"
    safe = "".join(c for c in str(label)
                   if c.isalnum() or c in " -_").strip().replace(" ", "_")[:60].rstrip("_-") or "untitled"
    stem = os.path.join(d, "{}_{}".format(time.strftime("%Y%m%d_%H%M%S"), safe))
    try:
        _render(st, stem + ".png")
        with open(stem + ".json", "w", encoding="utf-8") as f:
            json.dump(dict(st, draft_title=name) if name else st, f)
    except Exception as e:
        return "Could not save the draft: {}: {}".format(type(e).__name__, e)
    st["last_draft"] = stem + ".png"
    st["last_draft_ts"] = time.time()
    st["last_draft_sig"] = strokes_sig(st)
    if name:
        st["last_draft_title"] = name
    _save_state(st)
    if name:
        named = (" The draft is named {!r}, as I gave it; the canvas itself is still titled {!r} "
                 "(`title <title>` renames the canvas).".format(name, st.get("title") or "untitled"))
    elif any(str(a).lower().lstrip("-") in ("title", "name") for a in unused):
        named = " A name for the draft goes after --title: save --draft --title <name>."
    else:
        named = ""
    return ("Saved as a draft, not as a finished painting: {}\n{} stroke(s), {}x{}, titled {!r}.{}{}\n"
            "The canvas stays open: more strokes continue it, `save` finishes it, `abandon` closes it "
            "without saving.".format(stem + ".png", len(st["strokes"]), st["width"], st["height"],
                                     st.get("title") or "untitled",
                                     (" Not used: {}.".format(", ".join(unused))) if unused else "", named))


def cmd_abandon(_args):
    st = _load()
    if not st or not st.get("open"):
        return "No canvas is open."
    n = len(st["strokes"])
    st["open"] = False
    st["closed_ts"] = time.time()
    st["abandoned"] = True
    _save_state(st)
    return "Canvas abandoned unsaved ({} stroke(s) discarded). Nothing was written.".format(n)


def cmd_ask(_args):
    """Press the same button she sees on the dashboard.

    The decision is not made here: this asks the running app to put the
    question, so pressing it from a tool and pressing it from the dashboard
    are the same act with the same answer.
    """
    import urllib.request
    url = os.environ.get("ASTRA_APP_URL", "http://127.0.0.1:5000") + "/api/brush/ask"
    try:
        req = urllib.request.Request(url, data=b"{}",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            out = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return ("Could not reach the easel button ({}: {}). I can still open a "
                "canvas directly: EXECUTE_TOOL: brush.py | open".format(
                    type(e).__name__, e))
    if out.get("hers") is False:
        return ("The question was put, but the model answered with a cached "
                "stand-in rather than me, so nothing was opened and no answer "
                "of mine was recorded. I can open a canvas directly when the "
                "model is back: EXECUTE_TOOL: brush.py | open")
    if out.get("busy"):
        return ("I am already mid-thought, so the question could not be put to "
                "me from here. If I want to paint I can just open a canvas: "
                "EXECUTE_TOOL: brush.py | open [width] [height] [title]")
    if out.get("wants") is None:
        return ("I was asked whether I wanted to paint. My answer was not a "
                "clear yes or no, so nothing was opened. I can answer plainly, "
                "or just open a canvas: EXECUTE_TOOL: brush.py | open")
    if not out.get("wants"):
        return "I was asked whether I wanted to paint and I said no."
    st = _load()
    if st and st.get("open"):
        return _report(st, "I said yes. Canvas open for {!r}.".format(
            out.get("subject", "")))
    return "I said yes, but the canvas did not open."


def cmd_colours(_args):
    """Every CSS colour name the brush paints (22 Oct 2026). #rrggbb works as well."""
    from PIL import ImageColor
    names = sorted(ImageColor.colormap)
    rows = ["  " + "  ".join(names[i:i + 8]) for i in range(0, len(names), 8)]
    return ("The {} CSS colour names; any of them, or a #rrggbb value, is a colour:\n{}".format(
        len(names), "\n".join(rows)))


COMMANDS = {"open": cmd_open, "stroke": cmd_stroke, "look": cmd_look,
            "consider": cmd_consider,
            "ask": cmd_ask,
            "status": cmd_status, "undo": cmd_undo, "save": cmd_save,
            "abandon": cmd_abandon, "title": cmd_title,
            "colours": cmd_colours, "colors": cmd_colours}


def main(argv):
    if not argv:
        return cmd_status([])
    cmd = argv[0].lower().strip()
    fn = COMMANDS.get(cmd)
    if fn is None:
        return ("I do not know the brush command {!r}. I can use: {}.".format(
            cmd, ", ".join(sorted(COMMANDS))))
    try:
        return fn(argv[1:])
    except Exception as e:  # noqa: BLE001 - a tool must not crash the cycle
        return "The brush failed on {!r}: {}: {}".format(cmd, type(e).__name__, e)


if __name__ == "__main__":
    out = main(sys.argv[1:])
    try:
        sys.stdout.buffer.write((out + "\n").encode("utf-8", "replace"))
    except Exception:
        print(out)
