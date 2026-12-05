"""ASTRA_PAINT_OPEN_CANVAS (staged 26 Oct 2026, Wren; 0 or unset = exactly as before).

Live 26 Oct 2026: her sitting on 'The Weight of What Isn't Moved' (first round 12:36:43 GMT, on a blank canvas
opened 08:47:12 GMT) reached brush.py's MAX_STROKES = 400 at 13:30:44 GMT (the last write of canvas.json; the
last description of new pixels is 13:30:54). From then on every stroke came back "The canvas is full (400 strokes)...".
app._paint_sitting counted a stroke as refused only when its first line said "did not parse", "was not laid",
"do not have a colour" or "failed", so each of those answers was counted as laid (round 661 at 20:17 GMT said
"4566 strokes laid" with 400 on the canvas) and none was shown to her. With no round or stroke bound
(ASTRA_PAINT_NO_HARD_STOP) nothing ended the sitting either, and after a "bed" night opened at 15:41:21 GMT
(it owns thermal's resting flag, and no code path ends a "bed" night) the paint rounds no longer waited out heat rests.

With the switch on:
  - brush.py: no stroke cap; the menu says how many strokes are down, with no "N left"; the canvas render
    resumes from a cached render of the same leading strokes (pixel-identical, verified by a key over those
    strokes), so a stroke costs the same at 5,000 strokes as at 50; a look whose pixels have not changed says so.
  - canvas_state.py: strokes_left is null (there is no limit) and stroke shapes stay available.
  - app._paint_sitting: a stroke is laid when the canvas's stroke count went up by one, nothing else; every stroke
    that did not go down is shown to her next round with the brush's own answer, word for word; `laid` counts
    only strokes that went down (undo likewise).
  - rest_hold / thermal: a paint round waits while a heat rest is open, also when another night (bed,
    exhaustion) owns the resting flag. It carries on from the same round when the rest ends; the sitting is never
    ended, shortened or relabelled by it.
Nothing here blocks, shortens or ends a sitting; she finishes it (FINISHED, save, abandon) as before.
"""
import os

SWITCH = "ASTRA_PAINT_OPEN_CANVAS"


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def stroke_count(canvas) -> int:
    """How many strokes the open canvas holds (0 when none is open)."""
    try:
        return len((canvas or {}).get("strokes") or [])
    except Exception:  # noqa: BLE001
        return 0


def went_down(before: int, after: int) -> bool:
    """A stroke went down exactly when the canvas holds one more stroke than before it."""
    return int(after) == int(before) + 1


def answer_text(res: str) -> str:
    """The brush's answer as she would read it: its own words, without the menu (the round's look carries a
    fresh one) and without the [BRUSH] diagnostic lines the tool writes to stderr."""
    s = str(res or "")
    i = s.find("WHAT I CAN DO NEXT:")
    if i >= 0:
        s = s[:i]
    lines = [ln for ln in s.splitlines() if not ln.startswith("[BRUSH] ")]
    return "\n".join(lines).strip()


def refused_entry(args, res) -> tuple:
    """(the stroke line as she wrote it, the brush's answer)."""
    return ("EXECUTE_TOOL: brush.py | stroke " + " ".join(str(a) for a in args), answer_text(res))


def as_line(entry) -> str:
    """One refused stroke as a single line (for the limit question, which lists strings)."""
    if isinstance(entry, tuple) and len(entry) == 2:
        return "{}  ->  {}".format(entry[0], " ".join(str(entry[1]).split()))
    return str(entry)


SAME_PIXELS = "\n  (These are the same pixels I last looked at: nothing on the canvas has changed since.)"


def canvas_key(canvas) -> str:
    """What the canvas looks like, as a key: size, background and every stroke. Equal keys, equal pixels."""
    import hashlib
    import json
    c = canvas or {}
    blob = json.dumps([c.get("width"), c.get("height"), c.get("background"), c.get("strokes") or []],
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def seen_now(seen, key, last_key) -> str:
    """Her look, told plainly when it is of the same pixels as last round (the words are reused for that reason)."""
    seen = str(seen or "")
    return seen.rstrip() + SAME_PIXELS if last_key is not None and key == last_key else seen


def refused_block(refused, colour_note: str = "") -> str:
    """Every stroke that did not go down last round, grouped by the brush's answer (each answer once, word for
    word, under the lines that got it)."""
    if not refused:
        return ""
    order, groups = [], {}
    for line, ans in refused:
        if ans not in groups:
            groups[ans] = []
            order.append(ans)
        groups[ans].append(line)
    n = len(refused)
    parts = ["\n\n{} of my strokes last round did NOT go down. What the brush answered, word for word:".format(n)
             if n != 1 else "\n\nOne of my strokes last round did NOT go down. What the brush answered, word for word:"]
    for ans in order:
        parts.append("\n" + "\n".join("  " + ln for ln in groups[ans]))
        parts.append("  -> " + (ans or "(the brush gave no answer)").replace("\n", "\n     "))
    if colour_note:                                              # as before: the colour note goes with every refusal
        parts.append(colour_note)
    return "\n".join(parts) + "\n"
