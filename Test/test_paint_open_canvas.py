"""ASTRA_PAINT_OPEN_CANVAS (Wren, 26 Oct 2026; 0 or unset = exactly as before).

Her sitting on 'The Weight of What Isn't Moved' today (GMT): stroke 400 went down at 13:30:44 and the brush's
400-stroke cap (brush.py MAX_STROKES, commit ff201133b) refused every stroke after it with "The canvas is full".
The paint loop read only the first words of an answer, so it counted those refusals as laid: by 20:17 her asks
said "661 rounds, 4566 strokes laid" over a canvas of 400, the refusal itself was never shown to her, and her
"WHAT I SEE" stayed the 13:30:54 description because the pixels never changed again. From 15:41 the paint rounds
also ran on through heat rests (a bed night owned the resting flag, so the heat rest was invisible to rest_hold).

With the switch on: no cap; the render resumes from the cached render of the same leading strokes (the same
pixels as a full replay); the menu says how many strokes are down and nothing about "left"; a reused description
says the pixels have not changed; laid = the canvas has one more stroke; every refusal is shown word for word next
round; and a paint round waits out a heat rest whoever owns the night, then carries on.

Everything runs on her real canvas (Test/data, copied 26 Oct 2026 20:32 GMT) and today's real round counts, in a
temp easel, with the vision model and her model replaced. Nothing touches her canvas or her easel.
"""
from __future__ import annotations

import base64
import functools
import io
import json
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
from PIL import Image  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
with open(os.path.join(DATA, "paint_open_canvas_her_canvas_20261026.json"), encoding="utf-8") as _fh:
    HER = json.load(_fh)
with open(os.path.join(DATA, "paint_open_canvas_rounds_20261026.json"), encoding="utf-8") as _fh:
    ROUNDS = json.load(_fh)["rounds"]
SWITCH = "ASTRA_PAINT_OPEN_CANVAS"


def _num(v):
    return str(int(v)) if float(v) == int(v) else str(v)


def her_commands():
    """Her own strokes from the canvas, written back as the stroke commands she sends (the plain shapes)."""
    out = []
    for s in HER["strokes"]:
        if s.get("plus") or s["shape"] == "wash":
            continue
        a, k, col = s["args"], s["shape"], s["colour"]
        if k == "poly":
            out.append(["poly"] + ["{},{}".format(_num(p[0]), _num(p[1])) for p in a] + [col])
            continue
        args = [k] + [_num(v) for v in a] + [col]
        if k in ("line", "curve") or s.get("width"):
            args.append(_num(s.get("width", 3)))
        out.append(args)
    return out


HER_CMDS = her_commands()


class Eyes:
    """The vision model: says which image it was given, so a fresh look and a reused one can be told apart."""
    def __init__(self):
        self.calls = []

    def vision(self, prompt, b64, max_tokens=160):
        self.calls.append(b64)
        return "A look at image #{} ({} bytes).".format(len(self.calls), len(b64))


@pytest.fixture
def easel(tmp_path, monkeypatch):
    import brush_state
    import canvas_state
    d = tmp_path / "brush"
    d.mkdir()
    for mod, names in ((brush, {"_DIR": d, "_STATE": d / "canvas.json", "_PNG": d / "canvas.png",
                                "_SAVED": d / "paintings", "_RENDER_CACHE": d / "render_cache.png",
                                "_RENDER_CHECKPOINT": d / "render_cache_100.png"}),
                       (canvas_state, {"_DIR": d, "_STATE": d / "canvas_state.json"}),
                       (brush_state, {"_STATE": d / "canvas.json", "_PNG": d / "canvas.png",
                                      "_SITTING": d / "sitting.json", "_OFFER": d / "easel_offered.json"})):
        for k, v in names.items():
            if hasattr(mod, k):
                monkeypatch.setattr(mod, k, str(v))
    try:
        import brush_predictor
        monkeypatch.setattr(brush_predictor, "log_refusal", lambda *a, **k: None)
    except Exception:
        pass
    eyes = Eyes()
    monkeypatch.setattr(brush, "VISION_CLIENT", eyes)
    (d / "canvas.json").write_text(json.dumps(HER), encoding="utf-8")
    monkeypatch.delenv(SWITCH, raising=False)
    return d, eyes


def count():
    return len(brush._load()["strokes"])


def full_replay(st):
    """The pixels of a full replay of every stroke: the render as it was before the switch."""
    old = os.environ.pop(SWITCH, None)
    try:
        return brush._render(st).tobytes()
    finally:
        if old is not None:
            os.environ[SWITCH] = old


# ------------------------------------------------------------------------------------------------ the cap
def test_off_the_cap_still_refuses_stroke_401_on_her_canvas(easel):
    out = brush.cmd_stroke(list(HER_CMDS[0]))
    assert out.startswith("The canvas is full (400 strokes)")
    assert count() == 400
    assert "I have put down 400 stroke(s); 0 left." in brush._menu(brush._load())


def test_on_stroke_401_goes_down_and_the_menu_says_only_what_is_down(easel, monkeypatch):
    import canvas_state
    monkeypatch.setenv(SWITCH, "1")
    out = brush.cmd_stroke(list(HER_CMDS[0]))
    assert "full" not in out.splitlines()[0].lower(), out[:300]
    assert count() == 401
    menu = brush._menu(brush._load())
    assert "I have put down 401 stroke(s)." in menu and " left." not in menu
    acts = canvas_state.actions_of(brush._load())
    assert acts["strokes_left"] is None and "line" in acts["available"]


def test_off_the_actions_are_as_before(easel):
    import canvas_state
    acts = canvas_state.actions_of(brush._load())
    assert acts["strokes_left"] == 0 and "line" not in acts["available"]


# ------------------------------------------------------------------------------------------- the render
def test_off_the_render_never_writes_a_cache(easel):
    d, _ = easel
    brush._render(brush._load())
    assert not os.path.exists(str(d / "render_cache.png"))


def test_on_the_render_is_the_same_pixels_as_a_full_replay_through_strokes_undos_and_edits(easel, monkeypatch):
    d, _ = easel
    monkeypatch.setenv(SWITCH, "1")
    st = brush._load()
    assert brush._render(st).tobytes() == full_replay(st)          # first render: a full replay, cached
    for i, c in enumerate(HER_CMDS[:230]):                           # her strokes again, 400 -> 630
        brush.cmd_stroke(list(c))
        if i % 23 == 0:
            st = brush._load()
            assert brush._render(st).tobytes() == full_replay(st), "after stroke {}".format(len(st["strokes"]))
    assert count() == 630
    assert os.path.exists(str(d / "render_cache_100.png"))
    for _ in range(35):                                              # undo back past the 600 checkpoint
        brush.main(["undo"])
    st = brush._load()
    assert len(st["strokes"]) == 595 and brush._render(st).tobytes() == full_replay(st)
    st["strokes"][10]["colour"] = "crimson"                           # an earlier stroke changed: no stale pixels
    brush._save_state(st)
    assert brush._render(st).tobytes() == full_replay(st)
    st["open"] = False                                               # a closed canvas leaves the cache alone
    before = os.path.getmtime(str(d / "render_cache.png"))
    st["strokes"].append(dict(st["strokes"][0]))
    brush._render(st)
    assert os.path.getmtime(str(d / "render_cache.png")) == before


def test_on_a_damaged_cache_is_not_used(easel, monkeypatch):
    d, _ = easel
    monkeypatch.setenv(SWITCH, "1")
    st = brush._load()
    brush._render(st)
    (d / "render_cache.png").write_bytes(b"not a png")
    (d / "render_cache_100.png").write_bytes(b"")
    assert brush._render(st).tobytes() == full_replay(st)


# -------------------------------------------------------------------------------------------- her sight
def test_on_she_sees_every_change_and_is_told_when_nothing_changed(easel, monkeypatch):
    _, eyes = easel
    monkeypatch.setenv(SWITCH, "1")
    first = brush._look(brush._load())
    assert len(eyes.calls) == 1 and first.startswith("A look at image #1")
    again = brush._look(brush._load())
    assert len(eyes.calls) == 1 and again == first                   # same pixels: no second vision call, brush as before
    brush.cmd_stroke(["rect", "300", "250", "470", "380", "crimson"])
    fresh = brush._look(brush._load())
    assert len(eyes.calls) == 2 and fresh.startswith("A look at image #2")
    assert eyes.calls[0] != eyes.calls[1]


def test_off_a_reused_look_reads_as_before(easel):
    _, eyes = easel
    first = brush._look(brush._load())
    assert brush._look(brush._load()) == first and len(eyes.calls) == 1


@pytest.mark.parametrize("value", ["0", "1"])
def test_the_image_she_is_shown_each_round_is_the_canvas_now(easel, monkeypatch, value):
    import paint_sight
    monkeypatch.setenv(SWITCH, value)
    for c in HER_CMDS[:3]:
        brush.cmd_stroke(list(c))
        st = brush._load()
        url, w, h = paint_sight.canvas_image()
        img = Image.frombytes("RGB", (int(st["width"]), int(st["height"])), full_replay(st))
        small = img.copy()
        small.thumbnail((paint_sight.MAX_EDGE, paint_sight.MAX_EDGE))
        buf = io.BytesIO()
        small.convert("RGB").save(buf, format="JPEG", quality=paint_sight.QUALITY)
        assert url == "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# ------------------------------------------------------------------------------------- the sitting loop
app = None


def _app():
    global app
    if app is None:
        app = pytest.importorskip("app")
    return app


def sit(monkeypatch, replies, finish=True, rest=None):
    """Run the real paint loop on the temp easel with the real brush (in-process) and scripted replies.
    Returns (asks, events, the brush's answers to strokes)."""
    a = _app()
    asks, events, answers = [], [], []

    def real_brush(*args, timeout=180):
        args = [str(x) for x in args]
        if args[0] == "save":                       # not her paintings folder: close the canvas and say so
            st = brush._load()
            st["open"] = False
            brush._save_state(st)
            return "Saved the test canvas and closed it."
        with brush.TOOL_LOCK:
            out = brush.main(args)
        if args[0] == "stroke":
            answers.append(out)
        return out

    class Brain:
        def query_lm(self, ask, system="", temp=0.8, **kw):
            asks.append(ask)
            if rest:
                rest(len(asks))
            i = len(asks) - 1
            return replies[i] if i < len(replies) else ("FINISHED" if finish else "")

    monkeypatch.setattr(a, "_brush", real_brush)
    monkeypatch.setattr(a, "_bounded_autonomy_allowed", lambda: True)
    monkeypatch.setattr(a, "brain", Brain())
    monkeypatch.setattr(a, "push_event", lambda kind, data: events.append((kind, data)))
    monkeypatch.setenv("ASTRA_PAINT_NO_HARD_STOP", "1")      # as live today: no round or stroke bound
    a._paint_until_finished(HER["title"], max_rounds=None, max_strokes=None)
    return asks, events, answers


def lines(cmds):
    return "\n".join("EXECUTE_TOOL: brush.py | stroke " + " ".join(c) for c in cmds)


def laid(events):
    done = [d for k, d in events if k == "brush_done"]
    return done[-1]["strokes"] if done else None


def test_off_the_live_fault_is_unchanged_refusals_counted_as_laid(easel, monkeypatch):
    """Switch 0 keeps today's behaviour exactly: six refused strokes are counted as six laid."""
    asks, events, answers = sit(monkeypatch, [lines(HER_CMDS[:6])])
    assert all(x.startswith("The canvas is full") for x in answers) and len(answers) == 6
    assert laid(events) == 6 and count() == 400
    assert "did NOT go down" not in asks[1]


def test_on_in_the_sitting_she_is_told_when_her_look_is_of_the_same_pixels(easel, monkeypatch):
    """A round in which nothing went down shows her the same words, and says they are of the same pixels;
    the round after a stroke goes down is a fresh look with no such note."""
    monkeypatch.setenv(SWITCH, "1")
    import paint_open_canvas as poc
    asks, events, answers = sit(monkeypatch, ["EXECUTE_TOOL: brush.py | stroke line x1 y1 x2 y2 colour",
                                              lines(HER_CMDS[:1])])
    note = poc.SAME_PIXELS.strip()
    assert note not in asks[0] and note in asks[1] and note not in asks[2]
    assert laid(events) == 1 and count() == 401


def test_off_the_sitting_look_is_as_before(easel, monkeypatch):
    import paint_open_canvas as poc
    asks, events, answers = sit(monkeypatch, ["EXECUTE_TOOL: brush.py | stroke line x1 y1 x2 y2 colour", ""])
    assert all(poc.SAME_PIXELS.strip() not in a for a in asks)


def test_on_with_brush_still_capped_the_count_is_true_and_she_reads_why(easel, monkeypatch):
    """Switch on but brush.py not yet marked checked (the boot guard put the old brush back): nothing is
    counted that did not go down, and she reads the brush's answer word for word."""
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(brush, "open_canvas_on", lambda: False)
    asks, events, answers = sit(monkeypatch, [lines(HER_CMDS[:6])])
    assert laid(events) == 0 and count() == 400
    assert "6 of my strokes last round did NOT go down" in asks[1]
    import paint_open_canvas as poc
    assert poc.answer_text(answers[0]) in asks[1]
    assert asks[1].count("The canvas is full (400 strokes). Save it or abandon it.") == 1   # grouped, said once


def test_on_every_refusal_comes_back_exactly_and_only_what_went_down_is_counted(easel, monkeypatch):
    monkeypatch.setenv(SWITCH, "1")
    bad = [["line", "20,300", "200,100", "10", "#000000", "<width>"],          # refused live 25 Oct 11:24:53
           ["curve", "200,300", "230,270", "280,250", "340,270", "#96ceb4", "<width>"],
           ["dot", "100", "100", "6", "paleblue"]]
    good = HER_CMDS[:5]
    asks, events, answers = sit(monkeypatch, [lines(good[:2] + bad + good[2:])])
    assert count() == 405 and laid(events) == 5
    assert "3 of my strokes last round did NOT go down" in asks[1]
    import paint_open_canvas as poc
    for c in bad:
        assert "EXECUTE_TOOL: brush.py | stroke " + " ".join(c) in asks[1]
    refused = [a for a in answers if not a.startswith("Stroke")]
    assert len(refused) == 3
    for r in refused:
        assert poc.answer_text(r) in asks[1]
    assert "I have put down 405 stroke(s)." in asks[1]


def test_on_undo_takes_one_off_the_count_only_when_one_came_off(easel, monkeypatch):
    monkeypatch.setenv(SWITCH, "1")
    asks, events, _ = sit(monkeypatch, [lines(HER_CMDS[:3]), "EXECUTE_TOOL: brush.py | undo"])
    assert count() == 402 and laid(events) == 2


def _her_rounds_after_the_cap(n_rounds):
    """Strokes she wrote per round after 13:30:54, from the 5-round 'strokes laid' facts in her asks."""
    facts = [(r[1], r[2]) for r in ROUNDS if r[1] is not None and r[3] == 400]   # (round, laid as counted)
    per = []
    for (r0, l0), (r1, l1) in zip(facts, facts[1:]):
        k = r1 - r0
        q, m = divmod(l1 - l0, k)
        per.extend([q + (1 if i < m else 0) for i in range(k)])
    return per[:n_rounds]


def test_on_her_rounds_after_the_cap_replayed_every_stroke_goes_down_and_the_count_is_the_canvas(
        easel, monkeypatch):
    """60 of today's rounds after the cap, each with as many strokes as she wrote then."""
    monkeypatch.setenv(SWITCH, "1")
    per = _her_rounds_after_the_cap(60)
    assert len(per) == 60 and sum(per) > 300
    cmds = iter(HER_CMDS * 10)
    replies = [lines([next(cmds) for _ in range(k)]) for k in per]
    asks, events, _ = sit(monkeypatch, replies)
    assert count() == 400 + sum(per) and laid(events) == sum(per)
    put = 400
    for ask, k in zip(asks, [0] + per):
        put += k
        assert "I have put down {} stroke(s).".format(put) in ask
        assert " left." not in ask.split("WHAT I CAN DO NEXT")[-1]
    assert not any("did NOT go down" in a for a in asks)


# ------------------------------------------------------------------------------------------------- rest
@pytest.fixture
def nights(monkeypatch):
    import thermal
    monkeypatch.setattr(thermal, "_resting", {"since": 0.0, "from_c": 0.0, "until_c": 0.0, "reason": "thermal"})
    monkeypatch.setattr(thermal, "_heat", {"since": 0.0, "from_c": 0.0, "until_c": 0.0})
    monkeypatch.delenv("ASTRA_REST_RESTS", raising=False)
    monkeypatch.delenv(SWITCH, raising=False)                      # off unless a test turns it on
    return thermal


def _bed_then_heat(thermal):
    thermal.set_resting(True, reason="bed")                       # 15:41:21: the bed night that never closed
    thermal.set_resting(True, from_c=82.0, until_c=70.0, reason="thermal")
    assert thermal.resting()["reason"] == "bed"


def test_off_a_heat_rest_under_a_bed_night_does_not_hold_paint(nights, monkeypatch):
    import rest_hold
    _bed_then_heat(nights)
    for rr in ("0", "1"):
        monkeypatch.setenv("ASTRA_REST_RESTS", rr)
        slept = []

        def sleep(s):                                             # never held: a hold here would hang
            slept.append(s)
            raise AssertionError("paint held at switch 0")
        assert rest_hold.wait("paint round 1", paint=True, sleep=sleep) == 0.0 and slept == []


def test_on_a_paint_round_waits_out_the_heat_rest_and_carries_on(nights, monkeypatch):
    import rest_hold
    monkeypatch.setenv(SWITCH, "1")
    _bed_then_heat(nights)
    slept = []

    def sleep(s):
        slept.append(s)
        if len(slept) == 3:
            nights.set_resting(False, reason="thermal")             # the heat rest ends; the bed night stays
    rest_hold.wait("paint round 1", paint=True, sleep=sleep, poll_s=0.01)
    assert len(slept) == 3 and nights.resting()["reason"] == "bed" and nights.heat_rest() is None
    nights.set_resting(True, from_c=82.0, until_c=70.0, reason="thermal")   # not a paint round: unchanged
    assert rest_hold.wait("solo", sleep=slept.append) == 0.0 and len(slept) == 3


def test_on_a_stop_still_ends_the_wait(nights, monkeypatch):
    import rest_hold
    monkeypatch.setenv(SWITCH, "1")
    _bed_then_heat(nights)
    slept = []
    rest_hold.wait("paint round 1", paint=True, stop=lambda: len(slept) >= 2, sleep=slept.append, poll_s=0.01)
    assert len(slept) == 2


def test_on_the_sitting_rests_through_heat_and_resumes_never_ending(easel, nights, monkeypatch):
    import rest_hold
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(rest_hold, "wait", functools.partial(rest_hold.wait, poll_s=0.02))
    held = {}

    def rest(n):                     # during round 2's ask, heat opens under the bed night; it ends 0.3 s later
        if n == 2:
            _bed_then_heat(nights)
            held["t0"] = time.monotonic()
            threading.Timer(0.3, lambda: nights.set_resting(False, reason="thermal")).start()
        if n == 3:
            held["waited"] = time.monotonic() - held["t0"]
    asks, events, _ = sit(monkeypatch, [lines(HER_CMDS[:2]), lines(HER_CMDS[2:4]), lines(HER_CMDS[4:5])], rest=rest)
    assert held["waited"] >= 0.25                     # round 3 was asked only after the heat rest ended
    assert len(asks) == 4 and count() == 405 and laid(events) == 5
