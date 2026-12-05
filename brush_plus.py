"""More brush strokes, read the way I actually write them (ASTRA_PAINT_STROKES_PLUS).

brush.py keeps its seven shapes exactly as they were. When a stroke does NOT
parse there, and the switch is on, this module gets a second look at it:

  * key=value and bracket forms of the old shapes ("shape=rect coordinates=...",
    "line start=(30,35) end=(370,35) colour=green", "x1=0 y1=75 ...") are
    rewritten into the old positional form and handed back to brush.py's own
    parser, so they come out as ordinary strokes with every old guard intact;
  * new forms (gradient, text, ellipse, arc, many-point curves and paths,
    dashed lines, spray, blur, fill, see-through marks, blend modes, and a
    `custom` stroke built from primitives) become a "plus" stroke: a short
    list of primitive ops that render() composes onto the canvas.

Nothing here evaluates my text as code: it is tokenised, numbers are read with
float(), colours are checked against PIL's list, and a custom stroke may only
use the primitives named in PRIMITIVES. Unknown colours are still refused, never
painted as something else.
"""
from __future__ import annotations

import json
import math
import os
import random
import re

SWITCH = "ASTRA_PAINT_STROKES_PLUS"


def on():
    return os.environ.get(SWITCH, "0").strip() == "1"


# ------------------------------------------------------------------ limits
MAX_OPS = 24
MAX_POINTS = 400
MAX_WIDTH = 200
MAX_BLUR = 40
MAX_TEXT = 200
MAX_SPRAY = 3000
MAX_FONT = 400

PRIMITIVES = ("path", "curve", "poly", "rect", "ellipse", "arc", "text",
              "gradient", "spray", "blur", "fill", "wash")

FORMS = (
    "STROKES I CAN USE (an example of each):\n"
    "  line 10 20 200 40 navy 4   (more points = a path; dash=6,4 dashes it)\n"
    "  curve 20 80 100 10 180 80 crimson 3   (4+ points: smooth curve through them)\n"
    "  bezier 10 90 40 10 120 10 150 90 plum 2\n"
    "  dot 64 64 5 gold | circle 64 64 30 teal 2 | ellipse 100 60 50 20 orchid\n"
    "  rect 0 25 400 75 green [outline] | poly 10,10 90,20 50,80 coral\n"
    "  arc 64 64 30 0 180 steelblue 3   (cx cy r start end)\n"
    "  text 40 60 24 black \"1.6s\"   (x y size colour words)\n"
    "  gradient 0 0 400 100 green blue [vertical | angle=45]   (fills that box)\n"
    "  gradient linear green blue start=(0,50) end=(400,50) [region=0,0,400,100 | width=6]\n"
    "  gradient radial 200 50 60 gold navy\n"
    "  wash linen 60 | spray 120 80 25 darkgreen 200 | blur 0 0 200 100 4 | fill 50 50 skyblue\n"
    "  any stroke: alpha=0.5 blur=2 blend=multiply colour=gradient(green,blue)\n"
    "  custom path 10,10 80,60 150,20 colour=teal width=5 smooth ; ellipse 80 80 30 15 gold alpha=0.6\n"
    "  key=value works too: shape=rect coordinates=0,25,400,75 colour=green\n"
)

# ASTRA_PAINT_NEUTRAL_EXAMPLES (Wren, 20 Oct 2026; Jasper approved 22:47 BST; default off): the same forms with no real
# colour named, so no example suggests what to paint. Off = FORMS above, word for word.
NEUTRAL_SWITCH = "ASTRA_PAINT_NEUTRAL_EXAMPLES"
FORMS_NEUTRAL = (
    "STROKES I CAN USE (an example of each; <colour> is any CSS colour name or #rrggbb, my own choice):\n"
    "  line 10 20 200 40 <colour> 4   (more points = a path; dash=6,4 dashes it)\n"
    "  curve 20 80 100 10 180 80 <colour> 3   (4+ points: smooth curve through them)\n"
    "  bezier 10 90 40 10 120 10 150 90 <colour> 2\n"
    "  dot 64 64 5 <colour> | circle 64 64 30 <colour> 2 | ellipse 100 60 50 20 <colour>\n"
    "  rect 0 25 400 75 <colour> [outline] | poly 10,10 90,20 50,80 <colour>\n"
    "  arc 64 64 30 0 180 <colour> 3   (cx cy r start end)\n"
    "  text 40 60 24 <colour> \"<words>\"   (x y size colour words)\n"
    "  gradient 0 0 400 100 <colour1> <colour2> [vertical | angle=45]   (fills that box)\n"
    "  gradient linear <colour1> <colour2> start=(0,50) end=(400,50) region=0,0,400,100 | width=6 | whole\n"
    "  gradient radial 200 50 60 <colour1> <colour2>   (a gradient with no box, region or whole is refused)\n"
    "  wash <colour> 60 | spray 120 80 25 <colour> 200 | blur 0 0 200 100 4 | fill 50 50 <colour>\n"
    "  any stroke: alpha=0.5 blur=2 blend=multiply colour=gradient(<colour1>,<colour2>)\n"
    "  custom path 10,10 80,60 150,20 colour=<colour> width=5 smooth ; ellipse 80 80 30 15 <colour> alpha=0.6\n"
    "  key=value works too: shape=rect coordinates=0,25,400,75 colour=<colour>\n"
)


def neutral_on():
    """Always on (Wren, 22 Oct 2026; Jasper asked 15:46 BST; her own tool, fixed directly with no switch): no example
    names a colour or a title, so nothing in her brush's help suggests what to paint. The green/blue examples were
    where the gradient loop began. ASTRA_PAINT_NEUTRAL_EXAMPLES no longer turns this off; FORMS is kept for reference."""
    return True


CURVE_OLD = "(4+ points: smooth curve through them)"


def curve_words():
    """ASTRA_BRUSH_COUNT_FACT: the curve as brush.py draws it. 6 numbers are read first by brush.py's own form, a curve
    that bends toward the middle point; 8, 10, 12 ... are drawn through every point only with ASTRA_BRUSH_ALL_POINTS."""
    w = "(6 numbers: start, a point it bends toward, end"
    if os.environ.get("ASTRA_BRUSH_ALL_POINTS", "0").strip().lower() in ("1", "on", "true", "yes"):
        w += "; 8, 10, 12 ...: a smooth curve through every point"
    return w + ")"


def forms():
    f = FORMS_NEUTRAL if neutral_on() else FORMS
    if os.environ.get("ASTRA_BRUSH_COUNT_FACT", "0").strip() == "1":   # fix_r23
        f = f.replace(CURVE_OLD, curve_words())
    if os.environ.get("ASTRA_WASH_FORMS", "0").strip().lower() in ("1", "on", "true", "yes"):
        # ASTRA_WASH_FORMS (Wren, 25 Oct 2026; default 0): each form is a stroke; say so, and show the wash as
        # it runs. 25 Oct 16:35 she sent `wash lightblue 170` as written here and it was refused as no command.
        f = f.replace("STROKES I CAN USE (", "STROKES I CAN USE -- each runs as EXECUTE_TOOL: brush.py | stroke "
                      "<one of these> (", 1)
        f = f.replace("  wash <colour> 60 | ", "  wash <colour> <alpha 0-255> | ", 1)
        f += ("  EXECUTE_TOOL: brush.py | stroke wash <colour> <alpha 0-255>   (covers the whole canvas; "
              "alpha may also be 0-1)\n")
    if os.environ.get("ASTRA_BRUSH_HER_VALUES", "0").strip().lower() in ("1", "on", "true", "yes"):
        # ASTRA_BRUSH_HER_VALUES (Wren, 25 Oct 2026; default 0): numbers in place of the <...> number forms; the
        # colour stays <colour>. 19:54-19:55 she wrote `<2>`, `<10>`, `<3>` after these forms and the menu's [<width>].
        f = f.replace("stroke <one of these> (", "stroke and then one of these (", 1)
        f = f.replace("  wash <colour> <alpha 0-255> | ", "  wash <colour> 60 | ", 1)
        f = f.replace("stroke wash <colour> <alpha 0-255>   (covers the whole canvas; alpha may also be 0-1)",
                      "stroke wash <colour> 60   (alpha 0-255, or 0-1; covers the whole canvas)", 1)
    if alpha_on():   # ASTRA_BRUSH_ALPHA
        f = f.replace("  any stroke: alpha=0.5 blur=2", "  any stroke: alpha=<0..1> blur=2", 1)
        f = f.replace("ellipse 80 80 30 15 <colour> alpha=0.6", "ellipse 80 80 30 15 <colour> alpha=<0..1>", 1)
        f = f.replace("ellipse 80 80 30 15 gold alpha=0.6", "ellipse 80 80 30 15 gold alpha=<0..1>", 1)
        f += ALPHA_FORMS
    return f


# ASTRA_BRUSH_ALPHA (fix_r24, 2 Nov 2026; default 0 = as before): rgba(r,g,b,a) is one colour even with commas or
# spaces in it, #rgba / #rrggbbaa keep their opacity, and the help shows opacity as values to choose, not numbers.
def alpha_on():
    return os.environ.get("ASTRA_BRUSH_ALPHA", "0").strip() == "1"


ALPHA_FORMS = ("  opacity: alpha=<0..1> (or <0..255>, or <0..100>%) on any stroke, or a colour carrying it: "
               "rgba(<r>,<g>,<b>,<0..1>), #rrggbbaa, #rgba\n"
               "  (1, 255 or 100% is solid; the values in <...> are mine to choose, none is a fixed number)\n")


def _alpha_norm(text):
    """`rgba( 0, 0, 255, 0.2 )` -> `rgba(0,0,255,0.2)`, so it is read as one colour."""
    return re.sub(r"(?i)\b(rgba?)\s*\(([^()]*)\)", lambda m: m.group(1) + "(" + re.sub(r"\s+", "", m.group(2)) + ")",
                  str(text))


def _own_colours():
    return "<colour1> <colour2> (CSS names or #rrggbb)" if neutral_on() else "green blue or #00ff00 #0000ff"


def _custom_example():
    if neutral_on():
        return "custom path 10,10 80,60 colour=<colour> width=4 ; ellipse 50 50 20 10 <colour>"
    return "custom path 10,10 80,60 colour=teal width=4 ; ellipse 50 50 20 10 gold"

_WIDTH_WORDS = {"hairline": 1, "thin": 1, "fine": 1, "medium": 3, "normal": 3,
                "thick": 6, "bold": 8, "heavy": 10, "wide": 10}
_BLENDS = ("normal", "multiply", "screen", "add", "darken", "lighten", "overlay")
_SHAPE_ALIASES = {
    "rectangle": "rect", "square": "rect", "box": "rect",
    "polygon": "poly", "triangle": "poly", "shape": "poly",
    "oval": "ellipse", "circle": "circle", "dot": "dot", "point": "dot",
    "bezier": "bezier", "spline": "curve", "polyline": "line", "path": "line",
    "linear_gradient": "gradient", "lineargradient": "gradient", "grad": "gradient",
    "radial_gradient": "gradient", "radialgradient": "gradient",
    "gradient_vertical": "gradient", "gradient_horizontal": "gradient",
    "label": "text", "write": "text", "caption": "text", "words": "text",
    "splatter": "spray", "stipple": "spray", "spatter": "spray",
    "soften": "blur", "smudge": "blur", "smooth": "blur",
    "flood": "fill", "bucket": "fill", "floodfill": "fill",
    "glaze": "wash", "any": "custom", "compose": "custom", "composite": "custom",
}
_KNOWN = {"line", "curve", "bezier", "dot", "circle", "ellipse", "rect", "poly",
          "arc", "text", "gradient", "wash", "spray", "blur", "fill", "band", "custom"}
_NOISE = {"colour", "color", "fill", "filled", "solid", "linear", "radial",
          "horizontal", "vertical", "diagonal", "outline", "smooth", "closed",
          "radius", "width", "size", "at", "to", "from", "with", "and", "px",
          "coordinates", "coords", "points", "start", "end", "pie", "font",
          "arial", "sans", "serif", "mark", "dashed", "dotted", "left", "right",
          "up", "down", "top", "bottom", "deg", "degrees", "alpha", "opacity"}
_NUM = r"[-+]?\d+(?:\.\d+)?"


class Refusal(ValueError):
    pass


NO_SUCH_COLOUR = None   # brush.py hands in its own refusal (with the near misses)


def _no_colour(name):
    if NO_SUCH_COLOUR is not None:
        return NO_SUCH_COLOUR(name)
    return Refusal("There is no colour called {!r}: a colour is any CSS colour name or a #rrggbb value, and this is "
                   "neither, so it was not painted.".format(name))


# ASTRA_STROKE_REFUSAL_COUNTS (Wren, 27 Oct 2026; staged, default off): an odd count for line/curve/bezier was
# refused as "bezier got an odd count of coordinates (7): every point is an x and a y" and a short arc as
# "arc needs cx cy r start_angle end_angle", without her numbers or which one was left over / missing. With the
# switch at exactly "1" both refusals list the numbers, say how they were read and what the shape takes, and end
# "Nothing was painted; no number was dropped or moved." Facts only; nothing is drawn differently. Off: the old text.
def _refusal_counts_on():
    return os.environ.get("ASTRA_STROKE_REFUSAL_COUNTS", "0").strip() == "1"


def _gn(v):
    return "{:g}".format(float(v))


_TAKES = {
    "line": "4 numbers (two points: a straight line), or 6, 8, 10 ... (a path of straight pieces through every point)",
    "curve": "4 numbers (two points, drawn straight), 6 (start x y, a control point x y that it bends toward, then end "
             "x y), or 8, 10, 12 ... (a smooth curve through every point)",
    "bezier": "4 numbers (two points, drawn straight), 6 (start, one control point, end: a quadratic curve), 8 (start, "
              "two control points, end: a cubic curve), or 10, 12, 14 ... (a smooth curve through every point)",
}


def _odd_count_text(shape, pts, P):
    where = "before the colour" if list(pts) == list(P.pre) else "as coordinates"
    full = len(pts) // 2
    pairs = " ".join("{},{}".format(_gn(pts[i]), _gn(pts[i + 1])) for i in range(0, len(pts) - 1, 2))
    return ("{s} got {n} numbers {w} ({lst}). Points are read as x y pairs from the first number, so these are "
            "{k} point{pl} ({pairs}) and the last number, {last}, is left without a pair. {s} takes {takes}, then a "
            "colour, then an optional width. Nothing was painted; no number was dropped or moved.").format(
                s=shape, n=len(pts), w=where, lst=" ".join(_gn(v) for v in pts), k=full, pl="" if full == 1 else "s",
                pairs=pairs, last=_gn(pts[-1]), takes=_TAKES.get(shape, "an even count of numbers"))


_ARC_FIELDS = ("cx", "cy", "r", "start", "end")


def _arc_short_text(nums, P):
    where = "before the colour" if list(nums) == list(P.pre) else "for its numbers"
    got = ", ".join("{} {}".format(f, _gn(v)) for f, v in zip(_ARC_FIELDS, nums))
    miss = list(_ARC_FIELDS[len(nums):])
    miss_txt = miss[0] if len(miss) == 1 else ", ".join(miss[:-1]) + " and " + miss[-1]
    text = ("arc got {n} number{pl} {w}{lst}{read}; {m} {isare} missing. arc takes 5 numbers before the colour -- "
            "cx cy r start end: the centre x y, the radius, then the start and end angles in degrees -- then a "
            "colour, then an optional width.").format(
                n=len(nums), pl="" if len(nums) == 1 else "s", w=where,
                lst=" ({})".format(" ".join(_gn(v) for v in nums)) if nums else "",
                read=", read in order as {}".format(got) if nums else "", m=miss_txt,
                isare="is" if len(miss) == 1 else "are")
    post = list(getattr(P, "post", []) or [])
    if post and where == "before the colour":
        text += (" The number{pl} after the colour ({lst}) {isare} not part of cx cy r start end: after the colour, "
                 "the first number is read as the width.").format(pl="" if len(post) == 1 else "s",
                                                 lst=" ".join(_gn(v) for v in post),
                                                 isare="is" if len(post) == 1 else "are")
    return text + " Nothing was painted; no number was dropped or moved."


DEFAULTS = []   # what the last parse filled in because the stroke did not say (22 Oct 2026); brush.py names them
AREA_ASK = ("a gradient needs its area, and none was given: the box x1 y1 x2 y2 before the colours "
            "(gradient 0 0 400 100 <colour1> <colour2>), or region=x1,y1,x2,y2, or the word whole for the whole "
            "canvas. Nothing was painted.")


# --------------------------------------------------------------- colours
def colour(tok):
    """(colour, alpha or None) for something I wrote as a colour, else None."""
    from PIL import ImageColor
    s = str(tok).strip().strip(" \"'`*[](){},;").strip()
    if not s:
        return None
    low = s.lower()
    if low in ("transparent", "clear", "none"):
        return ("#000000", 0)
    if alpha_on():   # ASTRA_BRUSH_ALPHA: #rgba / #rrggbbaa keep their opacity
        hm = re.fullmatch(r"#([0-9a-fA-F]{4}|[0-9a-fA-F]{8})", s)
        if hm:
            h = hm.group(1).lower()
            if len(h) == 4:
                h = "".join(ch * 2 for ch in h)
            return ("#" + h[:6], int(h[6:], 16))
    m = re.fullmatch(r"(\d{1,3})%\s*(.+)", s)
    if m:
        c = colour(m.group(2))
        if c:
            return (c[0], int(round(255 * min(100, int(m.group(1))) / 100.0)))
    m = re.fullmatch(r"rgba?\s*\((.*)\)", low) or re.fullmatch(r"rgba?\s*[:=]?\s*(.*)", low)
    if m and low.startswith("rgb"):
        vals = re.findall(_NUM, m.group(1))
        if len(vals) >= 3:
            rgb = [max(0, min(255, int(float(v)))) for v in vals[:3]]
            a = None
            if len(vals) > 3:
                f = float(vals[3])
                a = int(round(f * 255)) if f <= 1 else max(0, min(255, int(f)))
            return ("#{:02x}{:02x}{:02x}".format(*rgb), a)
    for cand in (s, s.replace(" ", ""), s.replace("_", "").replace("-", "").replace(" ", "")):
        try:
            ImageColor.getrgb(cand)
            if cand.startswith("#") or not re.fullmatch(r"[0-9a-fA-F]+", cand):
                return (cand, None)
        except Exception:
            pass
    if s.startswith("#"):
        name = s[1:]
        try:
            ImageColor.getrgb(name)
            if not re.fullmatch(r"[0-9a-fA-F]+", name):
                return (name, None)
        except Exception:
            pass
    if re.fullmatch(r"[0-9a-fA-F]{6}", s) and re.search(r"[a-fA-F]", s) or re.fullmatch(r"0{6}|[0-9]{6}", s):
        return ("#" + s.lower(), None)
    return None


def rgba(c, alpha=255):
    from PIL import ImageColor
    r, g, b = ImageColor.getrgb(str(c))[:3]
    return (r, g, b, max(0, min(255, int(alpha))))


def alpha_of(v, default=255):
    try:
        f = float(str(v).strip().rstrip("%"))
    except Exception:
        return default
    if str(v).strip().endswith("%"):
        f = f / 100.0
    if f <= 1.0:
        f *= 255.0
    return max(0, min(255, int(round(f))))


# ------------------------------------------------------------- tokenising
_TOKEN = re.compile(r"""
    (?P<kv>[A-Za-z_][\w-]*\s*[=:]\s*(?:\([^)]*\)?|\[[^\]]*\]?|\{[^}]*\}?|"[^"]*"?|'[^']*'?|[^\s;]+)) |
    (?P<group>\([^)]*\)|\[[^\]]*\]|\{[^}]*\}) |
    (?P<quote>"[^"]*"|'[^']*'|\u201c[^\u201d]*\u201d) |
    (?P<word>[^\s;]+)
""", re.X)
_KEYLIKE = {"width", "outline_width", "outline", "alpha", "opacity", "size", "radius",
            "colour", "color", "fill", "angle", "blur", "dash", "blend", "count", "r"}


def tokens(text):
    """[(kind, key, value)] from one stroke's text. Never evaluates anything."""
    out, pending = [], None
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        raw = m.group(kind)
        if pending is not None:
            out.append(("kv", pending, raw.strip(",").strip()))
            pending = None
            continue
        if kind == "kv":
            k, v = re.split(r"\s*[=:]\s*", raw, maxsplit=1)
            k = k.lower().replace("-", "_")
            v = v.strip().rstrip(",").strip()
            if v == "":
                pending = k
                continue
            out.append(("kv", k, v))
        elif kind == "word" and raw.endswith(":") and raw[:-1].lower() in _KEYLIKE:
            pending = raw[:-1].lower()
        elif kind == "quote":
            out.append(("quote", None, raw[1:-1]))
        elif kind == "group":
            out.append(("group", None, raw[1:-1]))
        else:
            w = raw.strip(",")
            if w:
                out.append(("word", None, w))
    return out


def nums_in(s):
    return [float(x) for x in re.findall(_NUM, str(s))]


class Parsed(object):
    def __init__(self, text):
        if alpha_on():   # ASTRA_BRUSH_ALPHA
            text = _alpha_norm(text)
        self.text = text
        self.kv = {}
        self.pre = []        # numbers before the first colour
        self.post = []       # numbers after it
        self.colours = []    # [(colour, alpha)]
        self.words = []      # leftover words, in order
        self.quotes = []
        self.unknown = []    # words that looked like a colour but are not one
        self.gradient_word = False
        self.quoted_colours = []
        toks = tokens(text)
        seen_colour = False
        i = 0
        while i < len(toks):
            kind, key, val = toks[i]
            if kind == "kv":
                self.kv.setdefault(key, val)
                if "gradient" in key:
                    self.gradient_word = True
                    self.words.append("gradient")
                    for p in re.split(r"[\s,;()]+", val):
                        if colour(p):
                            self.colours.append(colour(p))
                            seen_colour = True
                i += 1
                continue
            if kind == "quote":
                self.quotes.append(val)
                if colour(val) and not re.search(r"\s", val.strip()):
                    self.colours.append(colour(val))
                    seen_colour = True
                i += 1
                continue
            if kind == "group":
                parts = [p for p in re.split(r"[,\s]+", val) if p.strip()]
                cs = [colour(p) for p in parts]
                ns = nums_in(val)
                if parts and all(cs):
                    self.colours.extend(c for c in cs if c)
                    seen_colour = True
                else:
                    (self.post if seen_colour else self.pre).extend(ns)
                i += 1
                continue
            # a word: try the longest run of words that names a colour
            got = None
            for n in (4, 3, 2):
                run = toks[i:i + n]
                if len(run) == n and all(t[0] == "word" for t in run):
                    joined = "".join(t[2] for t in run)
                    if not re.search(r"\d", joined):
                        c = colour(joined)
                        if c:
                            got = (c, n)
                            break
            if got:
                self.colours.append(got[0])
                seen_colour = True
                i += got[1]
                continue
            if alpha_on() and re.match(r"(?i)rgba?\(", val) and colour(val):   # ASTRA_BRUSH_ALPHA: one colour
                self.colours.append(colour(val))
                seen_colour = True
                i += 1
                continue
            if "gradient" in val.lower() and not re.fullmatch(r"(?i)[a-z_-]*gradient[a-z_-]*", val):
                # linear_gradient(green,blue), linear_gradient_to_#0000FF, gradient:green->blue
                for p in re.split(r"[\s,;:()\[\]_>]+|-(?=[#a-zA-Z])", val):
                    c = colour(p) if p and p.lower() not in ("to", "linear", "radial", "gradient") else None
                    if c:
                        self.colours.append(c)
                        seen_colour = True
                self.words.append("gradient")
                self.gradient_word = True
            elif "," in val and not re.fullmatch(r"(?:" + _NUM + r"[,;]?)+", val) and any(
                    re.fullmatch(_NUM, p) for p in val.split(",")):
                for p in [q for q in val.split(",") if q]:
                    if re.fullmatch(_NUM, p):
                        (self.post if seen_colour else self.pre).append(float(p))
                    elif colour(p):
                        self.colours.append(colour(p))
                        seen_colour = True
                    else:
                        self.unknown.append(p)
            elif re.fullmatch(r"(?:" + _NUM + r"[,;]?)+", val):
                (self.post if seen_colour else self.pre).extend(nums_in(val))
            elif "," in val and all(colour(p) for p in val.split(",") if p):
                self.colours.extend(colour(p) for p in val.split(",") if p)
                seen_colour = True
            elif colour(val):
                self.colours.append(colour(val))
                seen_colour = True
            elif re.fullmatch(r"(" + _NUM + r")(deg|°)", val.lower()):
                self.kv.setdefault("angle", val[:-3] if val.lower().endswith("deg") else val[:-1])
            elif re.fullmatch(_NUM + r"%", val):
                self.kv.setdefault("alpha", val)
            else:
                low = val.lower().strip("[]()")
                self.words.append(low)
                if (low not in _NOISE and low not in _WIDTH_WORDS and low not in _BLENDS
                        and re.fullmatch(r"#?[a-z]+", low)):
                    self.unknown.append(val)
            i += 1

    def word(self, *names):
        return any(n in self.words for n in names)

    def num(self, *keys):
        for k in keys:
            if k in self.kv:
                ns = nums_in(self.kv[k])
                if ns:
                    return ns[0]
        return None

    def kv_colours(self, *keys):
        out = []
        for k in keys:
            if k in self.kv:
                v = self.kv[k]
                if alpha_on() and re.match(r"(?i)\s*rgba?\(", v) and colour(v):   # ASTRA_BRUSH_ALPHA
                    out.append(colour(v))
                    continue
                g = re.fullmatch(r"\s*(?:linear[_-]?gradient|gradient|radial[_-]?gradient)\s*\((.*)\)\s*", v, re.I)
                parts = re.split(r"[,\s]+", g.group(1) if g else v.strip("[](){}"))
                for p in parts:
                    if p.lower() in ("to", "and", "then"):
                        continue
                    c = colour(p)
                    if c:
                        out.append(c)
                    elif p and not re.fullmatch(_NUM, p):
                        self.unknown.append(p)
        return out

    def all_colours(self):
        kvc = self.kv_colours("colour", "color", "colours", "colors", "fill", "from", "to", "stops", "gradient")
        return kvc + self.colours if kvc else list(self.colours)

    def gradient_colour(self):
        for k in ("colour", "color", "fill"):
            v = self.kv.get(k, "")
            if re.match(r"\s*(linear[_-]?gradient|gradient|radial[_-]?gradient)", v, re.I):
                return True
        return (self.gradient_word or any("gradient" in w for w in self.words)) and len(self.all_colours()) >= 2

    def width(self, default):
        w = self.num("width", "thickness", "stroke_width", "line_width", "outline_width", "outline", "weight")
        if w is None:
            for x in self.words:
                if x in _WIDTH_WORDS:
                    w = _WIDTH_WORDS[x]
                    break
        if w is None and self.post:
            w = self.post[0]
        if w is None:
            if default:
                DEFAULTS.append("width {} (none given)".format(default))
            return default
        return max(0, min(MAX_WIDTH, int(round(w if w >= 1 or w == 0 else 1))))

    def alpha(self, default=255):
        for k in ("alpha", "opacity", "transparency", "strength"):
            if k in self.kv:
                return alpha_of(self.kv[k], default)
        return default

    def points(self, order):
        """Coordinates from keys if I gave them that way, else my plain numbers."""
        for k in ("coordinates", "coords", "points", "pts", "xy", "position", "pos", "at", "centre", "center", "box", "bounds"):
            if k in self.kv and nums_in(self.kv[k]):
                return nums_in(self.kv[k]) + self.pre
        if "start" in self.kv or "end" in self.kv:
            out = nums_in(self.kv.get("start", ""))
            for k in ("control", "ctrl", "via", "through", "mid"):
                out += nums_in(self.kv.get(k, ""))
            return out + nums_in(self.kv.get("end", ""))
        keyed = []
        for a, b in order:
            if a in self.kv and b in self.kv:
                keyed += [self.num(a), self.num(b)]
        return keyed or list(self.pre)


def _clampf(v, lo, hi):
    return max(lo, min(hi, float(v)))


# ----------------------------------------------------------------- parse
# ASTRA_PAINT_FINITE_GUARD (20261020-2000, default off): live tests 20 Oct 2026 -- "dot nan 30 6 teal" was refused
# by the old parser ("coordinates ... must be finite numbers") and then painted by this second look as a dot at
# (30, 6): 'nan' is not a number token here, so it was dropped and the other numbers moved up one place. On: a
# stroke naming nan/inf anywhere is refused before either second-look path, with the old parser's wording.
_NONFINITE = re.compile(r"(?i)(?<![a-z])[-+]?(?:nan|inf(?:inity)?)(?![a-z])")


def _finite_guard(args):
    if os.environ.get("ASTRA_PAINT_FINITE_GUARD", "0").strip() != "1":
        return
    words = " ".join(str(a) for a in (args or []))
    if _NONFINITE.search(words):
        shape = (str(args[0]).lower() if args else "stroke")
        raise ValueError("{} coordinates and sizes must be finite numbers".format(shape))


def rewrite_old(args):
    """A key=value or bracket form of one of the seven old shapes, rewritten
    into the positional tokens brush.py already reads; None when it is not one."""
    _finite_guard(args)
    text, shape = _shape_and_text(args)
    if shape not in ("line", "curve", "dot", "circle", "rect", "poly", "wash"):
        return None
    P = Parsed(text)
    if P.gradient_colour() or P.unknown and not P.all_colours():
        return None
    cols = P.all_colours()
    if shape == "wash":
        if len(cols) != 1 or len(P.post) > 1 or P.pre and not _covers(P.pre):
            return None
        a = P.alpha(None) if any(k in P.kv for k in ("alpha", "opacity")) else None
        if a is None and P.post:
            a = alpha_of(P.post[0], 40)
        if a is None and cols[0][1] is not None:
            a = cols[0][1]
        return ["wash", cols[0][0]] + ([str(a)] if a is not None else [])
    order = {"line": [("x1", "y1"), ("start_x", "start_y"), ("x2", "y2"), ("end_x", "end_y")],
             "curve": [("x1", "y1"), ("cx", "cy"), ("x2", "y2")],
             "dot": [("x", "y"), ("cx", "cy")], "circle": [("x", "y"), ("cx", "cy")],
             "rect": [("x1", "y1"), ("x2", "y2")], "poly": []}[shape]
    pts = P.points(order)
    need = {"line": 4, "curve": 6, "dot": 3, "circle": 3, "rect": 4}.get(shape)
    if shape in ("dot", "circle") and len(pts) == 2:
        r = P.num("r", "radius", "size")
        if r is None and P.post:
            r = P.post.pop(0)
        if r is None:
            return None
        pts = pts + [r]
    if not cols:
        return None
    if shape == "poly":
        if len(pts) < 6 or len(pts) % 2:
            return None
        return ["poly"] + ["{},{}".format(_g(pts[i]), _g(pts[i + 1])) for i in range(0, len(pts), 2)] + [cols[0][0]]
    if len(pts) != need:
        return None
    if cols[0][1] not in (None, 255) or P.alpha(255) != 255 or "dash" in P.kv or "blur" in P.kv or "blend" in P.kv:
        return None
    w = P.width(None)
    return [shape] + [_g(x) for x in pts] + [cols[0][0]] + ([str(w)] if w is not None else [])


COVER_W = COVER_H = None


def _covers(ns):
    """Does this box cover (nearly) the whole canvas? Then it is a glaze, not an area wash."""
    if len(ns) < 4 or not COVER_W:
        return False
    b = _box(ns)
    cw = max(0, min(b[2], COVER_W) - max(b[0], 0))
    ch = max(0, min(b[3], COVER_H) - max(b[1], 0))
    return cw * ch >= 0.95 * COVER_W * COVER_H


def _g(x):
    return "{:g}".format(float(x))


def _shape_and_text(args):
    text = " ".join(str(a) for a in args).strip()
    m = re.match(r"\s*shape\s*[=:]?\s*([A-Za-z_]+)[,\s]*", text, re.I)
    if m:
        name = m.group(1).lower()
        text = text[m.end():]
    else:
        first = re.match(r"\s*([A-Za-z_]+)[,\s]*", text)
        name = first.group(1).lower() if first else ""
        text = text[first.end():] if first else text
    name = name.strip("_")
    shape = _SHAPE_ALIASES.get(name, name)
    if name.startswith("gradient") or name.endswith("gradient"):
        shape = "gradient"
        if "vertical" in name:
            text += " vertical"
        if "radial" in name:
            text += " radial"
    return text, shape


# ASTRA_PAINT_MULTI_SHAPE_SPLIT (2026-10-19, Jasper approved; default off): one stroke command holding
# several shapes -- ["gradient", "0 0 400 400 green blue vertical", "text", "200 150 30 black \"1.2s\""]
# -- was read as ONE shape: the gradient took the text's "black" as a third stop and the text was
# dropped ("(ignored: text)"); a rect/line followed by text went down with the text silently lost.
# With the switch on, a later shape name that is followed by its own coordinates starts a new
# segment (also after ";", "then" or ","); each segment parses its own colours and options and all
# of them draw, in order, as one stroke (one undo). Words that are options of the shape before
# ("fill", "wash", "gradient" with no coordinates after them, "rect" inside a wash/fill/blur/spray)
# never split. Off: exactly the old reading.
_SPLIT_SHAPES = {"line", "curve", "bezier", "dot", "circle", "ellipse", "oval", "rect", "rectangle",
                 "square", "box", "poly", "polygon", "triangle", "arc", "text", "gradient",
                 "linear_gradient", "radial_gradient", "spray", "path", "polyline"}
_AREA_FIRST = {"wash", "fill", "blur", "spray", "custom", "band"}
_STARTS_WITH_NUM = re.compile(r"\s*[\[(]?\s*-?\d")


def _multi_split_on():
    return os.environ.get("ASTRA_PAINT_MULTI_SHAPE_SPLIT", "0").strip() == "1"


def split_shapes(args):
    """[[args of segment 1], [args of segment 2], ...] when one stroke command names several shapes,
    else None. Only with ASTRA_PAINT_MULTI_SHAPE_SPLIT=1."""
    if not _multi_split_on() or not args:
        return None
    if any("[TOOL_CALLS]" in str(x) or "[ARGS]" in str(x) for x in args):
        return None  # a garbled call that swallowed the next tool calls: read it the old way, never repeat it
    # one element per piece; inside an element, split at ";" / "then" / "," before a shape word,
    # never inside quotes
    pieces = []
    for a in [str(x) for x in args]:
        quoted = []
        masked = re.sub(r'"[^"]*"|\'[^\']*\'', lambda m: quoted.append(m.group(0)) or "\x00%d\x00" % (len(quoted) - 1), a)
        parts = re.split(r"\s*(?:;|\bthen\b|,)\s*(?=(?:" + "|".join(sorted(_SPLIT_SHAPES, key=len, reverse=True)) + r")\b\s+[\[(]?-?\d)", masked, flags=re.I)
        for p in parts:
            p = re.sub(r"\x00(\d+)\x00", lambda m: quoted[int(m.group(1))], p)
            if p.strip():
                pieces.append(p.strip())
    if not pieces:
        return None
    first = pieces[0].split()[0].lower().strip(",;") if pieces[0].split() else ""
    if _SHAPE_ALIASES.get(first, first) in _AREA_FIRST or first in _AREA_FIRST:
        return None
    segs, cur = [], []
    for i, p in enumerate(pieces):
        words = p.split()
        head = words[0].lower().strip(",;") if words else ""
        rest = " ".join(words[1:]) if len(words) > 1 else (pieces[i + 1] if i + 1 < len(pieces) else "")
        starts = head in _SPLIT_SHAPES and bool(_STARTS_WITH_NUM.match(rest))
        if cur and starts:
            segs.append(cur)
            cur = []
        cur.append(p)
    segs.append(cur)
    return segs if len(segs) > 1 else None


def _parse_multi(segs, width, height):
    parsed, dupes = [], 0
    for seg in segs:
        one = _parse_one(seg, width, height)
        if any(one["ops"] == p["ops"] for p in parsed):
            dupes += 1  # the same shape written twice (a garbled call repeats itself): draw it once
            continue
        parsed.append(one)
    if len(parsed) == 1:
        if dupes:
            parsed[0]["note"] = "; ".join(x for x in (parsed[0].get("note"), "a repeated copy of this shape was skipped") if x)
        return parsed[0]
    ops = [o for p in parsed for o in p["ops"]]
    head = parsed[0]
    out = _stroke(head["shape"], ops, width, height)
    parts = []
    for p in parsed:
        bit = "{} {}".format(p["shape"], p.get("label") or p.get("colour", ""))
        if p.get("note"):
            bit += " [{}]".format(p["note"])
        parts.append(bit.strip())
    out["note"] = "drew {} shapes as one stroke: {}{}".format(len(parsed), "; ".join(parts),
                                                             "; a repeated shape was skipped" if dupes else "")
    out["parts"] = len(parsed)
    if head.get("label"):
        out["label"] = head["label"]
    return out


def parse(args, width, height):
    """A plus stroke dict for a stroke the old parser refused. Raises Refusal."""
    del DEFAULTS[:]
    _finite_guard(args)
    segs = split_shapes(args)  # ASTRA_PAINT_MULTI_SHAPE_SPLIT; None when off or a single shape
    if segs:
        return _parse_multi(segs, width, height)
    return _parse_one(args, width, height)


def _parse_one(args, width, height):
    text, shape = _shape_and_text(args)
    if shape not in _KNOWN:
        if shape == "clear" and _honest_on():  # ASTRA_PAINT_HONEST: there is no clear command
            raise Refusal("there is no clear command: undo takes back the last stroke, abandon closes the canvas "
                          "without saving, and a wash covers the whole canvas")
        if shape in ("consider", "undo", "look", "save", "clear", "abandon", "open"):
            raise Refusal("{!r} is a paint command of its own, not a stroke shape: use it as the "
                          "command, not inside stroke".format(shape))
        raise Refusal("unknown shape {!r}".format(shape))
    if shape == "custom":
        ops = custom_ops(text, width, height)
        return _stroke("custom", ops, width, height)
    if _honest_on():  # ASTRA_PAINT_HONEST: say what the stroke did not use or covered, instead of a silent success
        _P = _HonestParsed(text)
        ops, note = shape_ops(shape, _P, width, height)
        note = _honest_note(shape, _P, ops, note, width, height)
    else:
        ops, note = shape_ops(shape, Parsed(text), width, height)
    if shape == "wash":
        # Never "wash": that name means a whole-canvas glaze to the glaze guard and the wash predictor.
        shape = "gradient" if any(o.get("gradient") for o in ops) else "area_wash"
    if shape == "band":
        shape = "rect"
    return _stroke(shape, ops, width, height, note)


# ASTRA_PAINT_HONEST (Wren, 20 Oct 2026; Jasper approved 10:27 BST; default off): a stroke that parsed reported a plain
# success even when parts of it were not used -- 'label="1.2s"' on a gradient, quoted words on a shape that draws no
# text, coordinates beyond the four a gradient reads -- or when a flat/missing box made a gradient fill the WHOLE
# canvas over everything under it. With the switch on the receipt note says so, in facts; nothing is drawn
# differently. 'clear' is refused as what it is (there is no clear command). Off: exactly the old messages.
def _honest_on():
    return os.environ.get("ASTRA_PAINT_HONEST", "0").strip() == "1"


class _UsedKeys(dict):
    def __init__(self, *a):
        dict.__init__(self, *a)
        self.used = set()

    def __contains__(self, k):
        self.used.add(k)
        return dict.__contains__(self, k)

    def __getitem__(self, k):
        self.used.add(k)
        return dict.__getitem__(self, k)

    def get(self, k, d=None):
        self.used.add(k)
        return dict.get(self, k, d)


class _HonestParsed(Parsed):
    def __init__(self, text):
        Parsed.__init__(self, text)
        self.kv = _UsedKeys(self.kv)


def _honest_note(shape, P, ops, note, width, height):
    bits = []
    try:
        unused = [k for k in P.kv if k not in P.kv.used and "gradient" not in k and k not in ("colour", "color", "colours", "colors")]
        for k in unused[:4]:
            bits.append("{}={} was not used".format(k, str(dict.get(P.kv, k))[:30]))
        if shape != "text" and P.quotes:
            bits.append("the quoted words {} were not drawn: a {} draws no text; text is its own shape "
                        "(text x y size colour \"words\", or join shapes with ;)".format(
                            ", ".join('"{}"'.format(q[:30]) for q in P.quotes[:3]), shape))
        if shape == "gradient":
            nums = list(P.pre) + list(P.post)
            radial = any((o.get("gradient") or {}).get("kind") == "radial" for o in ops)
            room = 3 if radial else 4
            if len(nums) > room and not any(k in P.kv for k in ("start", "end")):
                extra = nums[room:]
                bits.append("{} number(s) after the first {} were not used ({})".format(
                    len(extra), room, " ".join("{:g}".format(n) for n in extra[:6])))
            for o in ops:
                if o.get("op") == "path" and o.get("gradient") and not (P.num("width", "thickness", "line_width")):
                    bits.append("x1 y1 x2 y2 lie on one line, so this is a gradient LINE {}px wide, not a filled box "
                                "(a box needs two different corners)".format(o.get("width")))
                    break
                if o.get("op") == "rect" and [float(v) for v in o.get("box", [])] == [0.0, 0.0, float(width), float(height)]:
                    bits.append("this gradient fills the whole {}x{} canvas and covers every mark under it".format(width, height))
                    break
    except Exception:  # noqa: BLE001 - the note is an addition; the stroke stands either way
        return note
    if not bits:
        return note
    return "; ".join(x for x in (note, "; ".join(bits)) if x)


# ASTRA_PAINT_GRADIENT_LABEL (2026-10-18, Jasper approved; default off): a gradient stroke was reported by its
# first stop only ("Stroke 1 laid down: gradient green." at 17:21 for green -> blue), though both colours were
# stored and drawn. With the switch on, a gradient stroke carries a display label naming every stop
# ("green→blue"; a stop at alpha 0 reads "clear") and brush.cmd_stroke prints it. "colour" is unchanged.
# Off: no label key, the message is exactly as before.
def _gradient_label_on():
    return os.environ.get("ASTRA_PAINT_GRADIENT_LABEL", "0").strip() == "1"


def _gradient_label(ops):
    if not _gradient_label_on():
        return None
    g = next((o["gradient"] for o in ops if isinstance(o, dict) and isinstance(o.get("gradient"), dict)), None)
    stops = g.get("stops") if g else None
    if not stops or len(stops) < 2:
        return None
    names = []
    for stop in stops[:12]:
        c, a = (stop[0], stop[1]) if isinstance(stop, (list, tuple)) and len(stop) >= 2 else (stop, None)
        names.append("clear" if a == 0 else str(c))
    return "→".join(names)[:120]


def _stroke(kind, ops, width, height, note=None):
    if not ops:
        raise Refusal("nothing to draw")
    if len(ops) > MAX_OPS:
        raise Refusal("a stroke can hold at most {} primitives; I gave {}".format(MAX_OPS, len(ops)))
    first = next((o.get("colour") for o in ops if o.get("colour")), None)
    if first is None:
        g = next((o["gradient"] for o in ops if o.get("gradient")), None)
        first = g["stops"][0][0] if g else ""
    s = {"shape": kind, "plus": 1, "args": [], "ops": ops, "colour": first, "alpha": 255,
         "width": int(max([o.get("width", 0) or 0 for o in ops] + [0]))}
    if note:
        s["note"] = note
    label = _gradient_label(ops)  # ASTRA_PAINT_GRADIENT_LABEL
    if label:
        s["label"] = label
    return s


def _need_colour(P, what):
    cols = P.all_colours()
    if cols:
        return cols
    if P.unknown:
        raise _no_colour(P.unknown[0])
    raise Refusal("{} needs a colour, e.g. {}".format(what, _example(what)))


def _example(shape):
    for line in forms().splitlines():
        for part in line.split("|"):
            part = part.strip()
            if part.startswith(shape + " "):
                return re.split(r"\s{2,}\(", part)[0].strip()
    return "see the list below"


def _common(op, P):
    a = P.alpha(255)
    blur = P.num("blur", "soft", "softness", "feather")
    blend = (P.kv.get("blend") or P.kv.get("mode") or "").lower()
    for w in P.words:
        if w in _BLENDS and not blend:
            blend = w
    dash = nums_in(P.kv.get("dash", "")) if "dash" in P.kv else ([8, 6] if P.word("dashed") else ([2, 4] if P.word("dotted") else None))
    op["alpha"] = int(op.get("alpha", 255) * a / 255.0)
    if blur:
        op["blur"] = _clampf(blur, 0, MAX_BLUR)
    if blend and blend in _BLENDS and blend != "normal":
        op["blend"] = blend
    if dash and op["op"] in ("path", "curve"):
        op["dash"] = [max(1.0, _clampf(dash[0], 1, 400)), max(1.0, _clampf(dash[1] if len(dash) > 1 else dash[0], 1, 400))]
    return op


def _paint(op, P, cols, width, height, box=None):
    """Solid colour, or a gradient when the colour was written as one."""
    if P.gradient_colour() and len(cols) >= 2:
        x1, y1, x2, y2 = box or (0, 0, width, height)
        vertical = P.word("vertical") or P.word("down") or P.word("up")
        op["gradient"] = {"kind": "linear", "stops": [[c, 255 if a is None else a] for c, a in cols],
                          "from": [x1, y1], "to": [x1, y2] if vertical else [x2, y1]}
    else:
        c, a = cols[0]
        op["colour"] = c
        op["alpha"] = 255 if a is None else a
    return op


def _pairs(ns):
    ns = [_clampf(v, -4000, 4000) for v in ns]
    if len(ns) // 2 > MAX_POINTS:
        raise Refusal("at most {} points in one stroke".format(MAX_POINTS))
    return [[ns[i], ns[i + 1]] for i in range(0, len(ns) - 1, 2)]


def _box(ns):
    x1, y1, x2, y2 = ns[:4]
    return [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]


def shape_ops(shape, P, width, height):
    note = None
    _unk = [u for u in P.unknown if not (shape == "gradient" and u.lower() in ("whole", "everywhere", "canvas"))]
    if _unk:   # 22 Oct 2026: `whole` is a gradient's area, used, not ignored
        note = "ignored: " + ", ".join(_unk[:4])
    if shape in ("line", "curve", "bezier"):
        pts = P.points([("x1", "y1"), ("start_x", "start_y"), ("cx", "cy"), ("x2", "y2"), ("end_x", "end_y"), ("x3", "y3")])
        if len(pts) < 4:
            raise Refusal("{} needs at least two points (x y x y), e.g. {}".format(shape, _example(shape)))
        if len(pts) % 2:
            if _refusal_counts_on():   # ASTRA_STROKE_REFUSAL_COUNTS
                raise Refusal(_odd_count_text(shape, pts, P))
            raise Refusal("{} got an odd count of coordinates ({}): every point is an x and a y".format(shape, len(pts)))
        cols = _need_colour(P, shape)
        kind = "path"
        if shape == "curve" and len(pts) == 6:
            kind = "quad"
        elif shape == "bezier" and len(pts) == 8:
            kind = "cubic"
        elif shape == "bezier" and len(pts) == 6:
            kind = "quad"
        elif shape in ("curve", "bezier") and len(pts) >= 8 or P.word("smooth"):
            kind = "smooth"
        elif shape in ("curve", "bezier") and len(pts) == 4:
            note = ((note + "; ") if note else "") + "a curve through two points is drawn straight"
        op = {"op": "curve" if kind in ("quad", "cubic", "smooth") else "path",
              "mode": kind, "points": _pairs(pts), "width": P.width(3)}
        if P.word("closed"):
            op["closed"] = True
        xs = [p[0] for p in op["points"]]
        ys = [p[1] for p in op["points"]]
        _paint(op, P, cols, width, height, (min(xs), min(ys), max(xs), max(ys)))
        return [_common(op, P)], note
    if shape in ("dot", "circle", "ellipse"):
        pts = P.points([("x", "y"), ("cx", "cy")])
        rx = P.num("rx", "r", "radius", "size")
        ry = P.num("ry")
        nums = list(pts)
        if rx is None and len(nums) >= 3:
            rx = nums[2]
            if shape == "ellipse" and len(nums) >= 4 and ry is None:
                ry = nums[3]
        if rx is None and P.post and shape != "circle":
            rx = P.post.pop(0)
        if rx is None and shape == "dot":
            rx = 3
        if len(nums) < 2 or rx is None:
            raise Refusal("{} needs a centre x y and a radius, e.g. {}".format(shape, _example(shape)))
        ry = rx if ry is None else ry
        cols = _need_colour(P, shape)
        x, y = nums[0], nums[1]
        filled = shape == "dot" or P.word("fill", "filled", "solid")
        ow = 0 if filled else P.width(0)
        if shape == "ellipse" and len(nums) >= 4 and P.post:
            ow = P.width(0)
        op = {"op": "ellipse", "box": [x - abs(rx), y - abs(ry), x + abs(rx), y + abs(ry)], "width": ow}
        _paint(op, P, cols, width, height, op["box"])
        return [_common(op, P)], note
    if shape in ("rect", "band"):
        pts = P.points([("x1", "y1"), ("x2", "y2")])
        x = P.num("x")
        if len(pts) < 4 and x is not None and P.num("w", "w_") is not None:
            y = P.num("y") or 0
            pts = [x, y, x + P.num("w"), y + (P.num("h") or 0)]
        if len(pts) >= 8 and len(pts) % 2 == 0:
            return shape_ops("poly", P, width, height)
        if len(pts) < 4:
            raise Refusal("{} needs two corners x1 y1 x2 y2, e.g. {}".format(shape, _example("rect")))
        cols = _need_colour(P, shape)
        b = _box(pts)
        if shape == "band" and (b[1] == b[3] or b[0] == b[2]):
            op = {"op": "path", "mode": "path", "points": [[pts[0], pts[1]], [pts[2], pts[3]]], "width": P.width(12)}
        else:
            filled = shape == "band" or P.word("fill", "filled", "solid") or "outline" not in P.kv and not P.word("outline")
            ow = P.width(0) if not (shape == "band") else 0
            op = {"op": "rect", "box": b, "width": 0 if (filled and not P.post and P.num("width", "outline", "outline_width") is None) else ow}
        _paint(op, P, cols, width, height, b)
        return [_common(op, P)], note
    if shape == "poly":
        pts = P.points([])
        if len(pts) < 6 or len(pts) % 2:
            raise Refusal("poly needs at least 3 points like 10,10 90,20 50,80")
        cols = _need_colour(P, "poly")
        op = {"op": "poly", "points": _pairs(pts), "width": 0}
        if P.word("outline") or "outline" in P.kv:
            op["width"] = P.width(2)
        xs = [p[0] for p in op["points"]]
        ys = [p[1] for p in op["points"]]
        _paint(op, P, cols, width, height, (min(xs), min(ys), max(xs), max(ys)))
        return [_common(op, P)], note
    if shape == "arc":
        nums = P.points([("cx", "cy"), ("x", "y")])
        r = P.num("r", "radius")
        if r is not None:
            nums = nums[:2] + [r] + nums[2:]
        st, en = P.num("start", "start_angle"), P.num("end", "end_angle")
        if st is not None and en is not None:
            nums = nums[:3] + [st, en]
        if len(nums) < 5:
            if _refusal_counts_on():   # ASTRA_STROKE_REFUSAL_COUNTS
                raise Refusal(_arc_short_text(nums, P))
            raise Refusal("arc needs cx cy r start_angle end_angle, e.g. {}".format(_example("arc")))
        cols = _need_colour(P, "arc")
        x, y, rr, a0, a1 = nums[:5]
        w = P.width(int(nums[5]) if len(nums) > 5 and 0 < nums[5] <= 64 else 3)
        op = {"op": "arc", "box": [x - abs(rr), y - abs(rr), x + abs(rr), y + abs(rr)],
              "start": a0, "end": a1, "width": w, "pie": P.word("pie", "fill", "filled")}
        _paint(op, P, cols, width, height, op["box"])
        return [_common(op, P)], note
    if shape == "text":
        content = None
        for k in ("content", "text", "string", "label", "words", "message"):
            if k in P.kv:
                content = P.kv[k].strip("\"'")
                break
        if content is None and P.quotes:
            content = P.quotes[0]
        if content is None:
            left = [w for w in tokens(P.text) if w[0] == "word"]
            rest = [w[2] for w in left
                    if not colour(w[2]) and not re.fullmatch(r"(?:" + _NUM + r"[,;]?)+", w[2])
                    and w[2].lower() not in _NOISE]
            content = " ".join(rest)
        content = (content or "").strip()
        if not content:
            raise Refusal('text needs the words to write, e.g. {}'.format(_example("text")))
        pts = P.points([("x", "y")])
        if len(pts) < 2:
            raise Refusal('text needs a position x y, e.g. {}'.format(_example("text")))
        size = P.num("size", "font_size", "fontsize", "height")
        if size is None:
            size = pts[2] if len(pts) > 2 else (P.post[0] if P.post else 20)
        cols = _need_colour(P, "text")
        op = {"op": "text", "xy": [pts[0], pts[1]], "text": content[:MAX_TEXT],
              "size": int(_clampf(size, 4, MAX_FONT)), "width": 0}
        _paint(op, P, cols, width, height, (pts[0], pts[1], pts[0] + len(content) * size * 0.6, pts[1] + size))
        return [_common(op, P)], note
    if shape == "gradient":
        return _gradient_ops(P, width, height, note)
    if shape == "wash":
        cols = _need_colour(P, "wash")
        b = _box(P.pre) if len(P.pre) >= 4 else [0, 0, width, height]
        if "region" in P.kv or "box" in P.kv:
            b = _box(nums_in(P.kv.get("region") or P.kv.get("box")))
        alpha = P.alpha(alpha_of(P.post[0], 40) if P.post else 40)
        if P.gradient_colour() or len(cols) >= 2 and P.word("gradient", "linear"):
            P.words.append("gradient")
            op = {"op": "rect", "box": b, "width": 0}
            op["gradient"] = {"kind": "linear", "stops": [[c, 255 if a is None else a] for c, a in cols],
                              "from": [b[0], b[1]], "to": [b[0], b[3]] if P.word("vertical") else [b[2], b[1]]}
            op["alpha"] = 255
            op = _common(op, P)
            if not any(k in P.kv for k in ("alpha", "opacity")):
                op["alpha"] = alpha if P.post else 255
            return [op], note
        op = {"op": "rect", "box": b, "width": 0, "colour": cols[0][0], "alpha": alpha}
        return [op], note
    if shape == "spray":
        pts = P.points([("x", "y"), ("cx", "cy")])
        if len(pts) < 3:
            raise Refusal("spray needs centre x y and a radius, e.g. {}".format(_example("spray")))
        cols = _need_colour(P, "spray")
        count = P.num("count", "n", "dots", "density")
        if count is None:
            count = pts[3] if len(pts) > 3 else (P.post[0] if P.post else 120)
        dot = P.num("dot", "dot_size", "size") or 1.5
        op = {"op": "spray", "centre": [pts[0], pts[1]], "r": abs(pts[2]),
              "count": int(_clampf(count, 1, MAX_SPRAY)), "dot": _clampf(dot, 0.5, 20),
              "seed": abs(hash((round(pts[0], 2), round(pts[1], 2), round(pts[2], 2)))) % 100000, "width": 0,
              "colours": [[c, 255 if a is None else a] for c, a in cols]}
        op["colour"] = cols[0][0]
        return [_common(op, P)], note
    if shape == "blur":
        nums = P.points([("x1", "y1"), ("x2", "y2")])
        r = P.num("radius", "r", "strength", "amount")
        if len(nums) >= 5:
            b, r = _box(nums), (r or nums[4])
        elif len(nums) == 4 and r is not None:
            b = _box(nums)
        elif len(nums) == 1:
            b, r = [0, 0, width, height], (r or nums[0])
        elif len(nums) == 4:
            b, r = _box(nums), 2
        else:
            b, r = [0, 0, width, height], (r or 2)
        return [{"op": "blur", "box": b, "r": _clampf(r, 0.5, MAX_BLUR), "width": 0}], note
    if shape == "fill":
        pts = P.points([("x", "y")])
        if len(pts) < 2:
            raise Refusal("fill needs a point x y inside the area, e.g. {}".format(_example("fill")))
        cols = _need_colour(P, "fill")
        tol = P.num("tolerance", "tol", "threshold")
        op = {"op": "fill", "xy": [pts[0], pts[1]], "tolerance": _clampf(tol if tol is not None else 24, 0, 255),
              "colour": cols[0][0], "alpha": 255 if cols[0][1] is None else cols[0][1], "width": 0}
        return [_common(op, P)], note
    raise Refusal("unknown shape {!r}".format(shape))


def _gradient_ops(P, width, height, note):
    cols = P.all_colours()
    if not cols and P.unknown:
        raise _no_colour(P.unknown[0])
    if not cols:
        _named = [k + "=" + str(dict.get(P.kv, k)) for k in list(P.kv) if (colour(k) or colour(str(dict.get(P.kv, k))))] if _honest_on() else []
        if _named:  # ASTRA_PAINT_HONEST: name=value is read as a setting, so its colour never reached the gradient
            raise Refusal("gradient needs two or more colours, e.g. {}. {} {} read as setting(s), not colours: write the "
                          "colours on their own, e.g. {}".format(
                              _example("gradient"), ", ".join(_named[:3]), "was" if len(_named) == 1 else "were", _own_colours()))
        raise Refusal("gradient needs two or more colours, e.g. {}".format(_example("gradient")))
    if len(cols) == 1:
        cols = [cols[0], (cols[0][0], 0)]
        note = ((note + "; ") if note else "") + "one colour given: it fades to clear"
    stops = [[c, 255 if a is None else a] for c, a in cols]
    region = None
    for k in ("region", "box", "area", "rect", "bounds"):
        if k in P.kv and len(nums_in(P.kv[k])) >= 4:
            region = _box(nums_in(P.kv[k]))
    _whole = P.word("whole", "everywhere") or P.word("canvas") and not region   # 22 Oct 2026: the whole canvas, said
    if _whole and region is None:
        region = [0, 0, width, height]
    radial = P.word("radial") or "radius" in P.kv or "r" in P.kv
    angle = P.num("angle", "direction_deg", "rotation")
    vertical = P.word("vertical", "down", "up", "top", "bottom")
    nums = P.points([("x1", "y1"), ("x2", "y2")]) if not radial else P.points([("cx", "cy"), ("x", "y")])
    lw = P.num("width", "thickness", "line_width")
    if radial:
        r = P.num("r", "radius")
        if r is None and len(nums) >= 3:
            r = nums[2]
        b = region or [0, 0, width, height]
        cx, cy = (nums[0], nums[1]) if len(nums) >= 2 else ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
        if r is None:
            r = math.hypot(b[2] - b[0], b[3] - b[1]) / 2.0
        if region is None and len(nums) >= 2:
            b = [0, 0, width, height]
        if region is None and len(nums) < 2 and r is None:
            raise Refusal(AREA_ASK)
        if region is None:
            DEFAULTS.append("area: the whole canvas, beyond r the last colour (no region given)")
        op = {"op": "rect", "box": b, "width": 0,
              "gradient": {"kind": "radial", "stops": stops, "centre": [cx, cy], "r": max(1.0, abs(r))}}
        return [_common(op, P)], note
    has_axis = "start" in P.kv or "end" in P.kv
    if len(nums) == 3 and not has_axis:
        # three numbers read as a circle: centre and radius
        if region is None:
            DEFAULTS.append("area: the whole canvas, beyond r the last colour (no region given)")
        op = {"op": "rect", "box": region or [0, 0, width, height], "width": 0,
              "gradient": {"kind": "radial", "stops": stops, "centre": nums[:2], "r": max(1.0, abs(nums[2]))}}
        note = ((note + "; ") if note else "") + "three numbers read as a radial gradient (cx cy r)"
        return [_common(op, P)], note
    if len(nums) == 2 and not has_axis:
        a, b2 = nums
        if region is None:
            DEFAULTS.append("the band runs the full {} of the canvas (no region given)".format("width" if vertical else "height"))
        if vertical:
            box = region or [0, min(a, b2), width, max(a, b2)]
            frm, to = [0, a], [0, b2]
        else:
            box = region or [min(a, b2), 0, max(a, b2), height]
            frm, to = [a, 0], [b2, 0]
        op = {"op": "rect", "box": box, "width": 0,
              "gradient": {"kind": "linear", "stops": stops, "from": frm, "to": to}}
        return [_common(op, P)], note
    if len(nums) >= 4:
        x1, y1, x2, y2 = nums[:4]
        flat = (x1 == x2 or y1 == y2)
        if has_axis or (flat and not P.word("fill")) or lw is not None and flat:
            frm, to = [x1, y1], [x2, y2]
            if lw is not None or (flat and not has_axis):
                w = lw if lw is not None else (P.post[0] if P.post else 3)
                op = {"op": "path", "mode": "path", "points": [frm, to], "width": int(_clampf(w, 1, MAX_WIDTH)),
                      "gradient": {"kind": "linear", "stops": stops, "from": frm, "to": to}}
                return [_common(op, P)], note
            if region is None:
                raise Refusal(AREA_ASK)
            op = {"op": "rect", "box": region or [0, 0, width, height], "width": 0,
                  "gradient": {"kind": "linear", "stops": stops, "from": frm, "to": to}}
            return [_common(op, P)], note
        b = region or _box(nums)
        if flat:
            if region is None:
                DEFAULTS.append("area: the whole canvas (fill with a flat box, no region given)")
            b = region or [0, 0, width, height]
        frm, to = _direction(b, vertical, angle)
        op = {"op": "rect", "box": b, "width": 0,
              "gradient": {"kind": "linear", "stops": stops, "from": frm, "to": to}}
        return [_common(op, P)], note
    if region is None:
        raise Refusal(AREA_ASK)
    b = region or [0, 0, width, height]
    frm, to = _direction(b, vertical, angle)
    op = {"op": "rect", "box": b, "width": 0, "gradient": {"kind": "linear", "stops": stops, "from": frm, "to": to}}
    return [_common(op, P)], note


def _direction(b, vertical, angle):
    x1, y1, x2, y2 = b
    if angle is not None:
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        a = math.radians(angle)
        dx, dy = math.cos(a), math.sin(a)
        half = abs(dx) * (x2 - x1) / 2.0 + abs(dy) * (y2 - y1) / 2.0
        return [cx - dx * half, cy - dy * half], [cx + dx * half, cy + dy * half]
    if vertical:
        return [x1, y1], [x1, y2]
    return [x1, y1], [x2, y1]


def custom_ops(text, width, height):
    """Primitives joined by ';' (or a JSON list of {"op": ...} objects)."""
    text = text.strip()
    segs = []
    if text[:1] in "[{":
        try:
            data = json.loads(text)
        except ValueError as e:
            raise Refusal("the custom list is not readable JSON ({}). Simpler: primitives joined by ; -- "
                          "{}".format(e, _custom_example()))
        if isinstance(data, dict):
            data = data.get("ops") or [data]
        for d in data:
            if not isinstance(d, dict) or not d.get("op") and not d.get("shape"):
                raise Refusal("each custom item needs an op, one of: " + ", ".join(PRIMITIVES))
            name = str(d.get("op") or d.get("shape"))
            parts = [name]
            for k, v in d.items():
                if k in ("op", "shape"):
                    continue
                if isinstance(v, (list, tuple)):
                    flat = _flatten(v)
                    v = "(" + ",".join(str(x) for x in flat) + ")"
                elif isinstance(v, bool):
                    parts.append(k if v else "")
                    continue
                parts.append('{}="{}"'.format(k, v) if isinstance(v, str) and " " in v else "{}={}".format(k, v))
            segs.append(" ".join(p for p in parts if p))
    else:
        segs = [s for s in re.split(r"\s*[;|]\s*|\s+then\s+", text) if s.strip()]
    if not segs:
        raise Refusal("custom needs at least one primitive: " + ", ".join(PRIMITIVES))
    if len(segs) > MAX_OPS:
        raise Refusal("custom can hold at most {} primitives".format(MAX_OPS))
    ops = []
    for seg in segs:
        name_m = re.match(r"\s*([A-Za-z_]+)", seg)
        name = (name_m.group(1).lower() if name_m else "")
        prim = {"path": "line", "polyline": "line", "line": "line", "curve": "curve", "spline": "curve",
                "bezier": "bezier", "poly": "poly", "polygon": "poly", "rect": "rect", "rectangle": "rect",
                "ellipse": "ellipse", "circle": "circle", "dot": "dot", "arc": "arc", "text": "text",
                "gradient": "gradient", "spray": "spray", "blur": "blur", "fill": "fill", "wash": "wash"}.get(name)
        if prim is None:
            raise Refusal("custom does not know the primitive {!r}. Primitives: {}. Each can take "
                          "colour= (or colour=gradient(a,b)), width=, alpha=, blur=, blend=, dash=.".format(
                              name, ", ".join(PRIMITIVES)))
        P = Parsed(seg[name_m.end():])
        if name == "path" and P.word("smooth"):
            prim = "curve"
        got, _n = shape_ops(prim, P, width, height)
        ops.extend(got)
    return ops


def _flatten(v):
    out = []
    for x in v:
        if isinstance(x, (list, tuple)):
            out.extend(_flatten(x))
        else:
            out.append(x)
    return out


# ------------------------------------------------------------- open size
def open_keywords(args):
    """'width=400 height=100 title=X' (the form she wrote 22 times) as [w, h, title...]; else None."""
    text = " ".join(str(a) for a in args)
    if not re.search(r"\b(width|height|w|h|size|title|name)\s*[=:]", text, re.I):
        return None
    kv = {k: v for kind, k, v in tokens(text) if kind == "kv"}
    rest = [v for kind, k, v in tokens(text) if kind != "kv"]
    w = h = None
    if "size" in kv:
        ns = nums_in(kv["size"])
        if ns:
            w, h = ns[0], (ns[1] if len(ns) > 1 else ns[0])
    w = nums_in(kv.get("width", kv.get("w", "")))[:1] or ([w] if w else [])
    h = nums_in(kv.get("height", kv.get("h", "")))[:1] or ([h] if h else [])
    title = ((kv.get("title") or kv.get("name") or "") + " " + " ".join(rest)).strip().strip("\"'")
    if not w and not h:
        return None
    w = int(w[0]) if w else 512
    h = int(h[0]) if h else 512
    return [str(w), str(h)] + ([title] if title else [])


# ------------------------------------------------------------- rendering
def render(img, s):
    """Compose one plus stroke onto img (RGB). Returns the new image."""
    for op in s.get("ops") or []:
        try:
            img = _apply(img, op)
        except Exception:
            continue
    return img


def _font(size):
    from PIL import ImageFont
    for name in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, int(size))
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=int(size))
    except Exception:
        return ImageFont.load_default()


def _smooth(pts, n=12):
    if len(pts) < 3:
        return pts
    out = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(n):
            t = k / float(n)
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    out.append(tuple(pts[-1]))
    return out


def _bez(pts, n=32):
    out = []
    if len(pts) == 3:
        (x1, y1), (cx, cy), (x2, y2) = pts
        for i in range(n + 1):
            t = i / float(n)
            u = 1 - t
            out.append((u * u * x1 + 2 * u * t * cx + t * t * x2, u * u * y1 + 2 * u * t * cy + t * t * y2))
    else:
        (x1, y1), (ax, ay), (bx, by), (x2, y2) = pts[:4]
        for i in range(n + 1):
            t = i / float(n)
            u = 1 - t
            out.append((u ** 3 * x1 + 3 * u * u * t * ax + 3 * u * t * t * bx + t ** 3 * x2,
                        u ** 3 * y1 + 3 * u * u * t * ay + 3 * u * t * t * by + t ** 3 * y2))
    return out


def _dashes(pts, on, off):
    segs, cur, draw, left = [], [pts[0]], True, on
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while L - pos > 1e-9:
            step = min(left, L - pos)
            pos += step
            t = pos / L
            p = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
            if draw:
                cur.append(p)
            left -= step
            if left <= 1e-9:
                if draw and len(cur) > 1:
                    segs.append(cur)
                draw = not draw
                left = on if draw else off
                cur = [p]
    if draw and len(cur) > 1:
        segs.append(cur)
    return segs


def _mask(size, op):
    from PIL import Image, ImageDraw
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    k = op["op"]
    w = int(op.get("width", 0) or 0)
    if k in ("path", "curve"):
        pts = [tuple(p) for p in op["points"]]
        mode = op.get("mode")
        if mode == "quad" and len(pts) == 3:
            pts = _bez(pts)
        elif mode == "cubic" and len(pts) == 4:
            pts = _bez(pts)
        elif mode == "smooth":
            pts = _smooth(pts)
        if op.get("closed"):
            pts = pts + [pts[0]]
        lines = _dashes(pts, *op["dash"]) if op.get("dash") else [pts]
        for seg in lines:
            if len(seg) >= 2:
                d.line(seg, fill=255, width=max(1, w), joint="curve")
                if w >= 4:
                    r = w / 2.0
                    for (x, y) in (seg[0], seg[-1]):
                        d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    elif k == "poly":
        pts = [tuple(p) for p in op["points"]]
        if w:
            d.line(pts + [pts[0]], fill=255, width=w, joint="curve")
        else:
            d.polygon(pts, fill=255)
    elif k == "rect":
        b = op["box"]
        if w:
            d.rectangle(b, outline=255, width=w)
        else:
            d.rectangle(b, fill=255)
    elif k == "ellipse":
        if w:
            d.ellipse(op["box"], outline=255, width=w)
        else:
            d.ellipse(op["box"], fill=255)
    elif k == "arc":
        if op.get("pie"):
            d.pieslice(op["box"], op["start"], op["end"], fill=255)
        else:
            d.arc(op["box"], op["start"], op["end"], fill=255, width=max(1, w))
    elif k == "text":
        d.text(tuple(op["xy"]), op["text"], fill=255, font=_font(op["size"]))
    elif k == "spray":
        rnd = random.Random(op.get("seed", 0))
        cx, cy = op["centre"]
        r, dot = op["r"], op.get("dot", 1.5)
        for _ in range(int(op["count"])):
            a = rnd.random() * 2 * math.pi
            rr = r * math.sqrt(rnd.random())
            x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
            d.ellipse([x - dot, y - dot, x + dot, y + dot], fill=255)
    return m


def _gradient_image(size, g, box=None):
    import numpy as np
    from PIL import Image
    w, h = size
    ys, xs = np.mgrid[0:h, 0:w].astype("float32")
    if g["kind"] == "radial":
        cx, cy = g["centre"]
        t = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) / float(g["r"])
    else:
        (x1, y1), (x2, y2) = g["from"], g["to"]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        if L2 == 0:
            t = np.zeros_like(xs)
        else:
            t = ((xs - x1) * dx + (ys - y1) * dy) / L2
    t = np.clip(t, 0.0, 1.0)
    stops = [rgba(c, a) for c, a in g["stops"]]
    n = len(stops)
    pos = np.linspace(0.0, 1.0, n)
    out = np.zeros((h, w, 4), dtype="float32")
    for ch in range(4):
        out[..., ch] = np.interp(t, pos, [s[ch] for s in stops])
    return Image.fromarray(out.clip(0, 255).astype("uint8"), "RGBA")


def _apply(img, op):
    from PIL import Image, ImageChops, ImageFilter
    img = img.convert("RGB")
    size = img.size
    k = op["op"]
    if k == "blur":
        b = [int(round(v)) for v in op["box"]]
        b = [max(0, b[0]), max(0, b[1]), min(size[0], b[2]), min(size[1], b[3])]
        if b[2] - b[0] < 1 or b[3] - b[1] < 1:
            return img
        region = img.crop(b).filter(ImageFilter.GaussianBlur(op["r"]))
        img.paste(region, b[:2])
        return img
    if k == "fill":
        from PIL import ImageDraw
        flood = img.copy()
        marker = (1, 2, 3) if rgba(op["colour"])[:3] != (1, 2, 3) else (4, 5, 6)
        x, y = int(op["xy"][0]), int(op["xy"][1])
        if not (0 <= x < size[0] and 0 <= y < size[1]):
            return img
        ImageDraw.floodfill(flood, (x, y), marker, thresh=op.get("tolerance", 24))
        diff = ImageChops.difference(flood, img).convert("L").point(lambda v: 255 if v else 0)
        if marker == img.getpixel((x, y)):
            return img
        m = diff
    else:
        m = _mask(size, op)
    if op.get("blur"):
        m = m.filter(ImageFilter.GaussianBlur(op["blur"]))
    alpha = int(op.get("alpha", 255))
    if op.get("gradient"):
        paint = _gradient_image(size, op["gradient"])
    elif k == "spray" and len(op.get("colours") or []) > 1:
        # several colours: each dot takes one, deterministically
        layer = img.convert("RGBA")
        cols = op["colours"]
        n = len(cols)
        rnd_seed = op.get("seed", 0)
        for i, (c, a) in enumerate(cols):
            sub = dict(op, count=max(1, int(op["count"]) // n), seed=rnd_seed + i, colours=[[c, a]])
            layer = Image.alpha_composite(layer, _solid_layer(size, sub, _mask(size, sub), c, a * alpha // 255))
        return layer.convert("RGB")
    else:
        paint = Image.new("RGBA", size, rgba(op.get("colour", "black"), 255))
    pa = paint.getchannel("A")
    a = ImageChops.multiply(pa, m)
    if alpha < 255:
        a = a.point(lambda v: v * alpha // 255)
    paint.putalpha(a)
    blend = op.get("blend")
    base = img.convert("RGBA")
    if blend:
        rgb = paint.convert("RGB")
        fn = {"multiply": ImageChops.multiply, "screen": ImageChops.screen, "add": ImageChops.add,
              "darken": ImageChops.darker, "lighten": ImageChops.lighter,
              "overlay": getattr(ImageChops, "overlay", ImageChops.soft_light)}.get(blend)
        if fn:
            mixed = fn(img, rgb).convert("RGBA")
            mixed.putalpha(a)
            return Image.alpha_composite(base, mixed).convert("RGB")
    return Image.alpha_composite(base, paint).convert("RGB")


def _solid_layer(size, op, m, c, alpha):
    from PIL import Image, ImageChops
    paint = Image.new("RGBA", size, rgba(c, 255))
    a = m if alpha >= 255 else m.point(lambda v: v * alpha // 255)
    paint.putalpha(a)
    return paint
