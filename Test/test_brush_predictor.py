"""Gates for the brush forward model.

Covers gate 2 (mechanism), gate 3 (tuple integrity) and gate 4 (persistence)
from the Brush v1 plan. Gates 5-7 -- online prequential scoring, frozen
transfer, ablation -- need REAL wash data across several canvases and are run
by tools/brush_eval.py against sensorimotor.jsonl, not from here. A synthetic
result must never be allowed to stand in for those.

Every test runs against a sandbox directory. Nothing here may touch
astra_workspace/brush/, which holds her actual canvas and paintings.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")
pytest.importorskip("PIL")

import brush_predictor as bp
import canvas_state as cs
from astra_tools import brush

# Captured before any fixture stubs it out, so the caching test can exercise
# the real thing.
_REAL_LOOK = brush._look


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Point both modules at a throwaway directory.

    Her canvas, her paintings and any learning she has already done live in
    astra_workspace/brush/. A test that writes there would destroy work.
    """
    d = tmp_path / "brush"
    d.mkdir()
    monkeypatch.setattr(bp, "_DIR", str(d))
    monkeypatch.setattr(bp, "_MODEL", str(d / "predictor.joblib"))
    monkeypatch.setattr(bp, "_LOCK", str(d / "predictor.lock"))
    monkeypatch.setattr(bp, "_LOG", str(d / "sensorimotor.jsonl"))
    monkeypatch.setattr(brush, "_DIR", str(d))
    monkeypatch.setattr(brush, "_STATE", str(d / "canvas.json"))
    monkeypatch.setattr(brush, "_PNG", str(d / "canvas.png"))
    monkeypatch.setattr(brush, "_SAVED", str(d / "paintings"))
    # canvas_state writes too. Leaving it unpatched put test state into her
    # real workspace; the guard test below now covers every module that writes.
    monkeypatch.setattr(cs, "_DIR", str(d))
    monkeypatch.setattr(cs, "_STATE", str(d / "canvas_state.json"))
    # No test may reach for the vision model. Every cmd_open was paying ~2.5s
    # for a refused connection, which is both slow and a dependency on whether
    # LM Studio happens to be up. The fast path under test never looks anyway.
    monkeypatch.setattr(brush, "_look",
                        lambda st, img=None: "(eyes are not used in tests)")
    return d


def _open_canvas(w=96, h=96, title="test"):
    brush.cmd_open([str(w), str(h), title])
    return brush._load()


def test_native_grouped_coordinates_paint_the_requested_line(sandbox):
    import daily_tools
    from PIL import Image
    _open_canvas()
    result = daily_tools.execute('paint', {'command': 'stroke',
        'args': ['line', '0 0', '95 95', 'black']})
    assert result['canvas']['stroke_count'] == 1
    assert 'WHAT I CAN DO NEXT' not in result['text']
    with Image.open(brush._PNG).convert('RGB') as pixels:
        assert pixels.getpixel((48, 48)) == (0, 0, 0)
        assert pixels.getpixel((10, 80)) == (255, 255, 255)


def test_native_open_cannot_replace_unfinished_work(sandbox, monkeypatch):
    # 20261020-2000: ASTRA_PAINT_OPEN_IDEMPOTENT (default 1, 2026-10-07 tools audit) reports the open canvas
    # instead of raising; either way the unfinished work must not be replaced. Both forms pinned.
    import daily_tools
    _open_canvas()
    daily_tools.execute('paint', {'command': 'stroke', 'args': ['dot', '48', '48', '20', 'navy']})
    before = brush._load()
    out = daily_tools.execute('paint', {'command': 'open', 'args': ['96', '96', 'Another canvas']})
    assert out.get('already_open') is True and 'already open' in out['text']
    assert brush._load() == before
    monkeypatch.setenv('ASTRA_PAINT_OPEN_IDEMPOTENT', '0')
    with pytest.raises(ValueError, match='already open'):
        daily_tools.execute('paint', {'command': 'open', 'args': ['96', '96', 'Another canvas']})
    assert brush._load() == before


def test_native_rectangle_name_paints_the_requested_area(sandbox):
    import daily_tools
    from PIL import Image
    _open_canvas()
    result = daily_tools.execute('paint', {'command': 'stroke',
        'args': ['rectangle', '10 10 50 50', 'black']})
    assert result['canvas']['stroke_count'] == 1
    with Image.open(brush._PNG).convert('RGB') as pixels:
        assert pixels.getpixel((30, 30)) == (0, 0, 0)
        assert pixels.getpixel((70, 70)) == (255, 255, 255)


def _read_log(sandbox):
    p = os.path.join(str(sandbox), "sensorimotor.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# --------------------------------------------------------------- gate 2
def _synthetic(n, seed):
    """Composited arrays measured with the production measure().

    Not a formula chosen to be learnable: the images are really blended and
    really measured, so coverage (a threshold count) is as awkward a target
    here as it is on the canvas.
    """
    from PIL import Image
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        w = h = 48
        base = np.ones((h, w, 3), dtype=np.float32)
        for _m in range(int(rng.integers(0, 6))):
            x0, y0 = rng.integers(0, w - 8, 2)
            ww, hh = rng.integers(4, 20, 2)
            base[y0:y0 + hh, x0:x0 + ww, :] = rng.random(3).astype(np.float32)
        col = rng.random(3).astype(np.float32)
        alpha = float(rng.random())
        after = base * (1.0 - alpha) + col.reshape(1, 1, 3) * alpha
        roi = [0, 0, w, h]
        before = bp.measure(Image.fromarray((base * 255).astype("uint8"), "RGB"),
                            roi, "white")
        obs = bp.measure(Image.fromarray((after * 255).astype("uint8"), "RGB"),
                         roi, "white")
        out.append((before,
                    {"colour_rgb": [float(c) for c in col], "alpha": alpha},
                    int(rng.integers(0, 4)), obs))
    return out


def _fit_and_score(samples, test, raw=False):
    """A model built HERE, for this test only. The production artifact is never
    touched -- seeding it with synthetic blends would make gate 5 meaningless."""
    from sklearn.linear_model import SGDRegressor
    from sklearn.multioutput import MultiOutputRegressor

    def feat(b, a, nw):
        if raw:
            return (list(b["mean_rgb"]) + list(b["std_rgb"]) + [b["coverage"]]
                    + list(a["colour_rgb"]) + [a["alpha"], float(nw)])
        return bp.features(b, a, nw)

    m = MultiOutputRegressor(SGDRegressor(
        learning_rate="constant", eta0=bp.ETA0, penalty=None,
        random_state=bp.SEED, shuffle=False))
    for b, a, nw, o in samples:            # one at a time, as update() does
        m.partial_fit(np.asarray([feat(b, a, nw)], dtype=np.float64),
                      np.asarray([bp.target_vector(o)], dtype=np.float64))
    errs = []
    for b, a, nw, o in test:
        p = np.clip(m.predict(np.asarray([feat(b, a, nw)], dtype=np.float64))[0],
                    0.0, 1.0)
        errs.append(float(np.abs(p - np.asarray(bp.target_vector(o))).mean()))
    return float(np.mean(errs))


def test_mechanism_learns_alpha_blending_and_beats_both_baselines():
    """Gate 2: the pinned hyperparameters actually learn, one sample at a time."""
    train, test = _synthetic(500, 1), _synthetic(150, 2)
    got = _fit_and_score(train, test)

    tv = np.asarray([bp.target_vector(o) for _b, _a, _n, o in test])
    persistence = float(np.mean([
        np.abs(np.asarray(bp.target_vector(b)) - np.asarray(bp.target_vector(o))).mean()
        for b, _a, _n, o in test]))
    running_mean = float(np.abs(tv - tv.mean(axis=0)).mean())

    assert got < persistence, "no better than assuming the wash changes nothing"
    assert got < running_mean, "no better than predicting the average canvas"
    assert got < 0.10, "MAE {:.4f} is too high for a rule this simple".format(got)


def test_learning_curve_falls_with_more_samples():
    """More strokes must mean less error, or nothing is being learned."""
    train, test = _synthetic(500, 3), _synthetic(150, 4)
    early = _fit_and_score(train[:40], test)
    late = _fit_and_score(train, test)
    assert late < early, "error did not fall: {:.4f} -> {:.4f}".format(early, late)


def test_interaction_terms_beat_raw_features():
    """The claim in features(): alpha blending is not linear in the raw inputs."""
    train, test = _synthetic(500, 5), _synthetic(150, 6)
    assert _fit_and_score(train, test) < _fit_and_score(train, test, raw=True)


def test_pinned_hyperparameters_are_the_measured_ones():
    """These were chosen by a sweep. Moving them silently invalidates the gates."""
    assert bp.ETA0 == 0.05
    assert bp.SEED == 0
    assert bp.COLD_START_N == 12


# --------------------------------------------------------------- gate 3
def test_one_stroke_writes_exactly_one_tuple_that_matches_the_canvas(sandbox):
    """Gate 3: action, index and image hashes all agree with the real state."""
    _open_canvas()
    out = brush.cmd_stroke(["dot", "40", "40", "9", "crimson"])
    assert "laid down" in out

    log = _read_log(sandbox)
    assert len(log) == 1, "expected exactly one tuple, got {}".format(len(log))
    rec = log[0]
    st = brush._load()

    assert rec["meta"]["valid_observation"] is True
    assert rec["meta"]["stroke_index"] == 1 == len(st["strokes"])
    assert rec["action"]["shape"] == "dot" == st["strokes"][0]["shape"]
    assert rec["action"]["shape_one_hot"][bp.SHAPES.index("dot")] == 1
    assert rec["meta"]["canvas_id"] == bp.canvas_id(st)
    assert rec["meta"]["feature_version"] == bp.FEATURE_VERSION

    # The hashes must name the images either side of THIS stroke.
    before_st = dict(st, strokes=[])
    assert rec["meta"]["before_pixels_sha256"] == bp.pixels_sha256(
        brush._render(before_st))
    assert rec["meta"]["after_pixels_sha256"] == bp.pixels_sha256(
        brush._render(st))
    assert rec["meta"]["before_pixels_sha256"] != rec["meta"]["after_pixels_sha256"]

    # A dot is not a wash, so v1 offers no prediction for it.
    assert rec["predicted"] is None
    assert rec["meta"]["model_updated"] is False


def test_every_stroke_is_recorded_but_only_washes_train(sandbox):
    _open_canvas()
    brush.cmd_stroke(["dot", "20", "20", "6", "teal"])
    brush.cmd_stroke(["line", "5", "5", "80", "80", "navy", "2"])
    brush.cmd_stroke(["wash", "gold", "40"])

    log = _read_log(sandbox)
    assert [r["action"]["shape"] for r in log] == ["dot", "line", "wash"]
    assert [r["meta"]["model_updated"] for r in log] == [False, False, True]
    assert bp.load_artifact()["n_samples"] == 1


def test_wash_roi_is_the_whole_canvas_and_a_dot_roi_is_local(sandbox):
    st = _open_canvas(96, 96)
    assert bp.stroke_roi(st, {"shape": "wash", "args": []}) == [0, 0, 96, 96]
    roi = bp.stroke_roi(st, {"shape": "dot", "args": [40, 40, 5], "width": 0})
    x0, y0, x1, y1 = bp._clamp_roi(roi, 96, 96)
    assert (x1 - x0) * (y1 - y0) < 96 * 96, "a dot must not measure the whole canvas"
    assert x0 <= 40 <= x1 and y0 <= 40 <= y1


def test_a_failed_measurement_is_logged_as_invalid_not_dropped(sandbox, monkeypatch):
    """Evidence about a failure is still evidence. It must never train."""
    _open_canvas()
    monkeypatch.setattr(bp, "measure",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = brush.cmd_stroke(["dot", "30", "30", "5", "olive"])

    assert "laid down" in out, "the stroke itself must survive"
    assert len(brush._load()["strokes"]) == 1
    log = _read_log(sandbox)
    assert len(log) == 1
    assert log[0]["meta"]["valid_observation"] is False
    assert "boom" in log[0]["meta"].get("invalid_reason", "")
    assert bp.load_artifact()["n_samples"] == 0


def test_lock_timeout_keeps_the_stroke_and_the_tuple(sandbox, monkeypatch):
    """Learning may be dropped when the lock is busy. Evidence may not be."""
    import filelock

    class _Busy:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            raise filelock.Timeout("held")

        def __exit__(self, *a):
            return False

    _open_canvas()
    monkeypatch.setattr(filelock, "FileLock", _Busy)
    out = brush.cmd_stroke(["wash", "teal", "40"])

    assert "laid down" in out
    assert len(brush._load()["strokes"]) == 1
    log = _read_log(sandbox)
    assert len(log) == 1
    assert log[0]["meta"]["model_updated"] is False
    assert log[0]["meta"]["valid_observation"] is True, "it was measured fine"
    assert bp.load_artifact()["n_samples"] == 0


# --------------------------------------------------------------- cold start
def test_nothing_is_predicted_while_cold(sandbox):
    """Below COLD_START_N there is no honest number to give, so none is given."""
    st = _open_canvas()
    art = bp.load_artifact()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    action = bp.action_of(st, {"shape": "wash", "args": [], "colour": "teal",
                               "alpha": 40})
    assert bp.predict(art, before, action, 0) is None
    assert "warming" in bp.feedback_line(art)


def test_prediction_starts_once_enough_washes_are_learned(sandbox):
    st = _open_canvas()
    for i in range(bp.COLD_START_N):
        brush.cmd_stroke(["wash", ["teal", "gold", "navy"][i % 3],
                          str(20 + (i * 7) % 60)])
    art = bp.load_artifact()
    assert art["n_samples"] == bp.COLD_START_N

    st = brush._load()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    action = bp.action_of(st, {"shape": "wash", "args": [], "colour": "crimson",
                               "alpha": 60})
    pred = bp.predict(art, before, action, bp.COLD_START_N)
    assert pred is not None
    for v in bp.target_vector(pred):
        assert 0.0 <= v <= 1.0, "predictions are shown clipped, and scored clipped"
    assert "warming" not in bp.feedback_line(art)


# --------------------------------------------------------------- gate 4
def test_the_predictor_survives_a_new_process(sandbox):
    """Gate 4: a fresh interpreter reloads it and predicts the same thing."""
    st = _open_canvas()
    for i in range(bp.COLD_START_N):
        brush.cmd_stroke(["wash", ["teal", "gold", "navy"][i % 3],
                          str(20 + (i * 7) % 60)])

    st = brush._load()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    action = bp.action_of(st, {"shape": "wash", "args": [], "colour": "crimson",
                               "alpha": 60})
    here = bp.predict(bp.load_artifact(), before, action, 3)
    assert here is not None

    payload = json.dumps({"model": str(sandbox / "predictor.joblib"),
                          "before": before, "action": action, "nw": 3})
    child = subprocess.run(
        [sys.executable, "-c",
         "import json,sys;"
         "sys.path.insert(0, r'{root}');"
         "import brush_predictor as bp;"
         "a=json.loads(sys.stdin.read());"
         "bp._MODEL=a['model'];"
         "print(json.dumps(bp.predict(bp.load_artifact(), a['before'],"
         " a['action'], a['nw'])))".format(root=os.path.dirname(
             os.path.dirname(os.path.abspath(brush.__file__)))),
         ],
        input=payload, capture_output=True, text=True, timeout=180)
    assert child.returncode == 0, child.stderr
    there = json.loads(child.stdout.strip())
    assert there is not None, "a new process could not load the predictor"
    assert bp.mae(here, there) < 1e-9, "same input, same model, different answer"


def test_a_changed_feature_version_discards_stale_coefficients(sandbox, monkeypatch):
    """Coefficients fitted on a different vector must not be scored as if valid."""
    st = _open_canvas()
    for i in range(3):
        brush.cmd_stroke(["wash", "teal", str(30 + i * 5)])
    assert bp.load_artifact()["n_samples"] == 3
    monkeypatch.setattr(bp, "FEATURE_VERSION", bp.FEATURE_VERSION + 1)
    assert bp.load_artifact()["n_samples"] == 0


# --------------------------------------------------------------- the world
def test_std_rgb_falls_as_a_wash_gets_stronger(sandbox):
    """The regularity gate 6 asks the model to learn, confirmed to exist first.

    If washing did not actually mute variation, the transfer test would be
    asking for a rule that is not there.
    """
    st = _open_canvas()
    brush.cmd_stroke(["dot", "25", "25", "12", "navy"])
    brush.cmd_stroke(["dot", "70", "70", "12", "gold"])
    base = brush._load()
    roi = [0, 0, 96, 96]
    spreads = []
    for alpha in (20, 90, 200):
        trial = dict(base, strokes=list(base["strokes"]) + [
            {"shape": "wash", "args": [], "colour": "white", "alpha": alpha}])
        m = bp.measure(brush._render(trial), roi, "white")
        spreads.append(sum(m["std_rgb"]) / 3.0)
    assert spreads[0] > spreads[1] > spreads[2], (
        "a stronger wash must flatten the canvas more: {}".format(spreads))


# --------------------------------------------------------------- deciding
# Alphas SPANNING the usable range. An earlier version of this helper used
# 20..76 and the chooser then got an alpha-220 candidate wrong -- correctly, on
# 12 samples that never went near it. Training data has to cover what will be
# asked about; see test_a_narrow_band_cannot_judge_an_alpha_it_never_saw.
_SPREAD = [20, 45, 70, 95, 120, 145, 170, 195, 220, 230, 60, 110]


def _warm(alphas=None):
    """Lay enough real washes, across the range, for an opinion to be worth it."""
    for i, a in enumerate(alphas or _SPREAD):
        brush.cmd_stroke(["wash", ["teal", "gold", "navy"][i % 3], str(a)])


def test_target_distance_counts_only_the_keys_i_named():
    """Asking for a colour says nothing about flatness. Scoring the silence
    would invent a preference that was never expressed."""
    state = {"mean_rgb": [0.5, 0.5, 0.5], "std_rgb": [0.4, 0.4, 0.4],
             "coverage": 1.0}
    assert bp.target_distance(state, {"mean_rgb": [0.5, 0.5, 0.5]}) == 0.0
    # std is miles off, but it was not asked about
    assert bp.target_distance(state, {"mean_rgb": [0.5, 0.5, 0.5],
                                      "std_rgb": [0.0, 0.0, 0.0]}) > 0.0
    assert bp.target_distance(state, {}) is None


def test_wash_action_matches_what_the_model_was_trained_on(sandbox):
    """A candidate is imagined, not laid -- but it must produce the same
    feature vector as a real wash, or the model is scoring a different thing."""
    st = _open_canvas()
    real = bp.action_of(st, {"shape": "wash", "args": [], "colour": "teal",
                             "alpha": 90})
    imagined = bp.wash_action("teal", 90)
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    assert bp.features(before, real, 0) == bp.features(before, imagined, 0)


def test_choose_refuses_to_advise_while_cold(sandbox):
    st = _open_canvas()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    pick, ranked = bp.choose(bp.load_artifact(), before,
                             [bp.wash_action("teal", 200),
                              bp.wash_action("gold", 20)],
                             {"mean_rgb": [0.1, 0.5, 0.5]})
    assert pick is None and ranked == []


def test_choose_returns_a_real_ordering(sandbox):
    _open_canvas()
    _warm()
    st = brush._load()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    cands = [bp.wash_action(c, a) for c, a in
             (("teal", 200), ("gold", 20), ("navy", 120), ("crimson", 60))]
    pick, ranked = bp.choose(bp.load_artifact(), before, cands,
                             {"mean_rgb": [0.1, 0.5, 0.5]})
    assert pick is not None
    assert len(ranked) == len(cands)
    assert [r[1] for r in ranked] == sorted(r[1] for r in ranked)
    assert ranked[0][0] == pick
    assert sorted(r[0] for r in ranked) == list(range(len(cands)))


def test_choose_prefers_the_wash_that_gets_nearer_what_was_asked_for(sandbox):
    """The whole point of v2: the prediction has to change which one wins."""
    _open_canvas()
    _warm()
    st = brush._load()
    roi = [0, 0, 96, 96]
    before = bp.measure(brush._render(st), roi, "white")

    cands = [bp.wash_action("teal", 220), bp.wash_action("gold", 20)]
    target = {"mean_rgb": [0.14, 0.57, 0.57]}          # strongly teal

    # Ground truth: lay each one and look.
    truth = []
    for c in cands:
        trial = dict(st, strokes=list(st["strokes"]) + [
            {"shape": "wash", "args": [], "colour": c["colour"],
             "alpha": c["alpha_255"]}])
        truth.append(bp.target_distance(
            bp.measure(brush._render(trial), roi, "white"), target))
    best = truth.index(min(truth))

    pick, _ranked = bp.choose(bp.load_artifact(), before, cands, target)
    assert pick == best, (
        "picked candidate {} but {} actually lands nearer ({})".format(
            pick, best, [round(x, 4) for x in truth]))


def test_a_narrow_band_cannot_judge_an_alpha_it_never_saw(sandbox):
    """The limit, pinned rather than papered over.

    COLD_START_N counts samples, not coverage. Warmed only on faint washes, the
    model is "warm" by the counter and still wrong about a heavy one -- and it
    is wrong QUIETLY, which is why outside_experience() exists.
    """
    _open_canvas()
    _warm([20 + (i * 7) % 60 for i in range(bp.COLD_START_N)])   # 20..76 only
    art = bp.load_artifact()
    assert art["n_samples"] >= bp.COLD_START_N, "warm by the counter"
    assert art["alpha_max"] < 0.35, "and yet it has only ever laid faint washes"

    heavy = bp.wash_action("teal", 220)
    assert 0 in bp.outside_experience(art, [heavy]), (
        "an alpha of {:.2f} against a range of {:.2f}..{:.2f} must be flagged"
        .format(heavy["alpha"], art["alpha_min"], art["alpha_max"]))


def test_outside_experience_passes_what_it_has_seen(sandbox):
    _open_canvas()
    _warm()
    art = bp.load_artifact()
    seen = bp.wash_action("teal", 120)          # squarely inside 20..230
    assert bp.outside_experience(art, [seen]) == []


def test_choosing_never_lays_a_stroke(sandbox):
    """It ranks. She paints. Nothing here may put paint on the canvas."""
    _open_canvas()
    _warm()
    st_before = brush._load()
    n_before = len(st_before["strokes"])
    log_before = len(_read_log(sandbox))
    before = bp.measure(brush._render(st_before), [0, 0, 96, 96], "white")

    bp.choose(bp.load_artifact(), before,
              [bp.wash_action("teal", 200), bp.wash_action("gold", 20)],
              {"mean_rgb": [0.1, 0.5, 0.5]})

    assert len(brush._load()["strokes"]) == n_before
    assert len(_read_log(sandbox)) == log_before


# --------------------------------------------------- consolidation / consider
def _practise(n_canvases=8):
    """Experience across several canvases, marks and washes interleaved.

    Washing one canvas over and over teaches only wash-over-flat: after the
    first couple there is nothing left to mute, so the model never sees a wash
    land on real contrast. That skew already spoiled the drill data once, and a
    test built the same way teaches the same wrong lesson.
    """
    cols = ["teal", "gold", "navy", "crimson", "olive", "seagreen"]
    laid = 0
    for c in range(n_canvases):
        brush.cmd_open(["96", "96", "practise {}".format(c)])
        for r in range(3):          # _wash_tally allows three per canvas
            brush.cmd_stroke(["dot", str(18 + r * 26), str(22 + r * 24),
                              str(9 + r * 5), cols[(c + r) % len(cols)]])
            brush.cmd_stroke(["wash", cols[(c + r + 2) % len(cols)],
                              str(_SPREAD[laid % len(_SPREAD)])])
            laid += 1
        brush.cmd_abandon([])


def _marks_then_washes(n_canvases=8):
    """Practise, then open a fresh canvas with contrast on it to advise about."""
    _practise(n_canvases)
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "15", "navy"])
    brush.cmd_stroke(["dot", "68", "62", "17", "crimson"])


def _mean_of(pred):
    return sum(pred["mean_rgb"]) / 3.0


def test_online_alone_cannot_tell_one_strength_from_another(sandbox):
    """The defect, pinned. This is why `consider` consolidates first.

    One pass per sample cannot resolve 22 weights, so the alpha interactions
    stay near zero and a faint wash and a heavy one predict almost the same
    canvas. Measured on the decision task that difference is the whole task:
    gap -8%, top-1 7% against 11% chance -- worse than guessing.
    """
    _open_canvas()
    _marks_then_washes()
    st = brush._load()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    art = bp.load_artifact()
    assert int(art["consolidated_at"]) == 0, "online only, never replayed"

    faint = bp.predict(art, before, bp.wash_action("teal", 20), 0)
    heavy = bp.predict(art, before, bp.wash_action("teal", 230), 0)
    online_spread = abs(_mean_of(faint) - _mean_of(heavy))

    ok, info = bp.consolidate()
    assert ok, info
    art2 = bp.load_artifact()
    faint2 = bp.predict(art2, before, bp.wash_action("teal", 20), 0)
    heavy2 = bp.predict(art2, before, bp.wash_action("teal", 230), 0)
    replayed_spread = abs(_mean_of(faint2) - _mean_of(heavy2))

    assert replayed_spread > online_spread, (
        "replay did not separate the strengths: {:.4f} -> {:.4f}".format(
            online_spread, replayed_spread))


def test_after_replay_a_heavier_wash_lands_nearer_its_own_colour(sandbox):
    """The directional truth a chooser needs: more teal means more teal."""
    _open_canvas()
    _marks_then_washes()
    assert bp.consolidate()[0]
    st = brush._load()
    before = bp.measure(brush._render(st), [0, 0, 96, 96], "white")
    art = bp.load_artifact()

    from PIL import ImageColor
    teal = [c / 255.0 for c in ImageColor.getrgb("teal")[:3]]

    def distance_to_teal(alpha):
        p = bp.predict(art, before, bp.wash_action("teal", alpha), 0)
        return sum(abs(a - b) for a, b in zip(p["mean_rgb"], teal)) / 3.0

    assert distance_to_teal(230) < distance_to_teal(20)


def test_consolidate_refuses_below_cold_start(sandbox):
    _open_canvas()
    brush.cmd_stroke(["wash", "teal", "40"])
    ok, info = bp.consolidate()
    assert ok is False
    assert "wash" in info["reason"]


def test_consolidate_records_the_range_it_has_actually_laid(sandbox):
    _open_canvas()
    _marks_then_washes()
    assert bp.consolidate()[0]
    art = bp.load_artifact()
    assert art["alpha_min"] == pytest.approx(20 / 255.0, abs=1e-6)
    assert art["alpha_max"] == pytest.approx(230 / 255.0, abs=1e-6)
    assert bp.needs_consolidation(art) is False


def test_consider_refuses_while_cold(sandbox):
    _open_canvas()
    out = brush.cmd_consider(["teal"])
    assert "before I will say" in out
    # The menu always lists `stroke wash`, so its presence proves nothing. What
    # must be absent is a recommendation.
    assert "Nearest is" not in out
    assert "If I want this canvas" not in out


def test_consider_hands_back_a_command_and_lays_nothing(sandbox):
    """It advises. She paints. That division is the whole design."""
    _open_canvas()
    _marks_then_washes()
    st_before = brush._load()
    n_before = len(st_before["strokes"])
    log_before = len(_read_log(sandbox))

    out = brush.cmd_consider(["teal", "0.4"])
    assert "EXECUTE_TOOL: brush.py | stroke wash teal" in out
    assert "Nothing is on the canvas until I put it there." in out
    assert len(brush._load()["strokes"]) == n_before, "consider laid a stroke"
    assert len(_read_log(sandbox)) == log_before, "consider wrote a tuple"


def test_consider_refuses_a_colour_it_does_not_have(sandbox):
    _open_canvas()
    _marks_then_washes()
    assert "do not have a colour" in brush.cmd_consider(["moonsilver"])


def test_consider_says_when_it_replayed(sandbox):
    _open_canvas()
    _marks_then_washes()
    out = brush.cmd_consider(["teal", "0.4"])
    assert "went back over" in out, "it must say the model was replayed"


def test_consider_advice_matches_what_actually_happens(sandbox):
    """End to end: take its recommendation and check the canvas agrees."""
    _open_canvas()
    _marks_then_washes()
    st = brush._load()
    roi = [0, 0, 96, 96]
    before = bp.measure(brush._render(st), roi, "white")
    brush.cmd_consider(["teal", "0.4"])          # forces consolidation
    art = bp.load_artifact()

    from PIL import ImageColor
    tc = [c / 255.0 for c in ImageColor.getrgb("teal")[:3]]
    amount = 0.4
    target = {"mean_rgb": [b * (1 - amount) + c * amount
                           for b, c in zip(before["mean_rgb"], tc)],
              "std_rgb": [s * (1 - amount) for s in before["std_rgb"]]}
    cands = [bp.wash_action("teal", a) for a in brush.CONSIDER_ALPHAS]
    pick, _ = bp.choose(art, before, cands, target)

    truth = []
    for c in cands:
        trial = dict(st, strokes=list(st["strokes"]) + [
            {"shape": "wash", "args": [], "colour": "teal",
             "alpha": c["alpha_255"]}])
        truth.append(bp.target_distance(
            bp.measure(brush._render(trial), roi, "white"), target))

    order = sorted(range(len(truth)), key=lambda i: truth[i])
    assert pick in order[:3], (
        "advised {} but the three nearest are {}".format(
            cands[pick]["alpha_255"], [cands[i]["alpha_255"] for i in order[:3]]))


def test_finishing_a_painting_consolidates(sandbox):
    """Rest is where the slow half of learning belongs.

    Without this, the only thing that ever replayed was `consider`. Everything
    else she sees -- the recent-error line after each wash, the prediction in
    each tuple -- came from the one-pass model that cannot tell a faint wash
    from a heavy one. If she never asked, she never got the better model.
    """
    _open_canvas()
    _practise()                       # washes across several canvases
    _open_canvas()
    brush.cmd_stroke(["dot", "40", "40", "14", "navy"])
    brush.cmd_stroke(["wash", "teal", "70"])
    assert bp.needs_consolidation(bp.load_artifact()) is True

    out = brush.cmd_save([])
    assert "Saved:" in out, out[:200]
    assert bp.needs_consolidation(bp.load_artifact()) is False, (
        "finishing a picture must replay what it taught")


def test_a_stroke_never_consolidates(sandbox):
    """Replay is the slow half. Paying it mid-picture puts back the wait that
    was taken out of the stroke path."""
    _open_canvas()
    _practise()
    _open_canvas()
    brush.cmd_stroke(["wash", "teal", "70"])
    assert bp.needs_consolidation(bp.load_artifact()) is True, (
        "a stroke must leave consolidation for rest")


# ------------------------------------------------------- the shared state
class _FakeEyes:
    """A vision endpoint that answers instantly and counts being asked."""

    def __init__(self, text="two marks on white"):
        self.text = text
        self.calls = 0

    def __call__(self, req, timeout=None):
        self.calls += 1
        outer = self

        class _R:
            def read(self):
                return json.dumps({"choices": [
                    {"message": {"content": outer.text}}]}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return _R()


def test_a_stroke_writes_the_shared_state(sandbox):
    """Every field the circuit needs, from what was already measured."""
    _open_canvas()
    brush.cmd_stroke(["dot", "40", "40", "12", "teal"])
    s = cs.read()
    assert s is not None, "no state was written"
    for k in ("features", "marks", "goal", "uncertainty", "last_action",
              "prediction_error", "attention", "actions"):
        assert k in s, "missing {}".format(k)
    assert s["marks"]["n"] == 1
    assert s["marks"]["by_shape"]["dot"] == 1
    assert s["last_action"]["shape"] == "dot"
    assert s["goal"]["title"] == "test"
    assert s["uncertainty"]["cold"] is True
    assert "wash" in s["actions"]["available"]


def test_the_state_agrees_with_the_tuple_it_came_from(sandbox):
    """Assembled from the same measurement, not a second one."""
    _open_canvas()
    _practise()
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "12", "navy"])
    brush.cmd_stroke(["wash", "teal", "70"])
    rec = _read_log(sandbox)[-1]
    s = cs.read()
    assert s["observed"] == rec["observed"]
    assert s["prediction_error"] == rec["error"]
    assert s["last_action"]["alpha"] == rec["action"]["alpha"]


def test_the_state_knows_when_a_wash_is_no_longer_available(sandbox):
    """The guard is part of what is actually available, not a footnote."""
    _open_canvas()
    for i in range(3):
        brush.cmd_stroke(["dot", str(20 + i * 20), "40", "8", "gold"])
        brush.cmd_stroke(["wash", "teal", str(40 + i * 20)])
    brush.cmd_stroke(["dot", "80", "80", "8", "navy"])   # fresh mark on top
    s = cs.read()
    assert "wash" not in s["actions"]["available"], (
        "three glazes laid and fresh marks on top -- a fourth is refused")


def test_look_does_not_re_ask_about_an_unchanged_canvas(sandbox, monkeypatch):
    """The consumer that is allowed to act, and why it is safe.

    Identical pixels cannot produce a different answer, so reusing the words
    loses nothing and saves the one genuinely expensive call in the loop.
    """
    import urllib.request
    eyes = _FakeEyes()

    # Set the canvas up FIRST, while _look is still the fixture's stub.
    # cmd_open reports with look=True, so restoring the real one any earlier
    # spends a call on the blank canvas and the count starts at 1.
    _open_canvas()
    brush.cmd_stroke(["dot", "40", "40", "12", "teal"])
    monkeypatch.setattr(brush, "_look", _REAL_LOOK)
    monkeypatch.setattr(urllib.request, "urlopen", eyes)
    st = brush._load()

    first = brush._look(st)
    assert eyes.calls == 1
    again = brush._look(st)
    assert eyes.calls == 1, "it asked twice about an identical canvas"
    assert again == first

    brush.cmd_stroke(["dot", "75", "70", "12", "gold"])
    brush._look(brush._load())
    assert eyes.calls == 2, "the canvas changed and it did not look"


def test_a_reused_description_always_belongs_to_that_exact_image(sandbox,
                                                                 monkeypatch):
    """The reuse is keyed on the image hash, so it can never describe another
    canvas. Worth asserting: handing back the wrong description would be a lie
    told confidently."""
    import urllib.request
    eyes = _FakeEyes("first canvas")
    monkeypatch.setattr(brush, "_look", _REAL_LOOK)
    monkeypatch.setattr(urllib.request, "urlopen", eyes)

    _open_canvas()
    brush.cmd_stroke(["dot", "40", "40", "12", "teal"])
    brush._look(brush._load())
    sha, text = cs.last_description()
    assert text == "first canvas"
    assert sha == bp.pixels_sha256(brush._render(brush._load()))

    eyes.text = "second canvas"
    brush.cmd_stroke(["dot", "75", "70", "12", "gold"])
    assert brush._look(brush._load()) == "second canvas"


# ------------------------------------------------- intention and effect
def test_a_refused_stroke_is_recorded_as_something_that_did_not_happen(sandbox):
    """The log must hold what she tried, not only what the world allowed.

    Without this the evidence file answers "what happened?" and can never
    answer "did my action produce the change I expected?", because every
    action that produced nothing has been filtered out of it.
    """
    _open_canvas()
    out = brush.cmd_stroke(["dot", "40", "40", "9", "moonsilver"])
    assert "do not have a colour" in out

    log = _read_log(sandbox)
    assert len(log) == 1, "a refusal left no trace"
    rec = log[0]
    assert rec["happened"] is False
    assert rec["intent"]["shape"] == "dot"
    assert "moonsilver" in rec["intent"]["raw"]
    assert "moonsilver" in rec["refused"]
    assert len(brush._load()["strokes"]) == 0, "nothing was painted"


def test_a_refusal_trains_nothing_and_is_skipped_by_every_reader(sandbox):
    """A stroke that was never laid has no outcome to learn from."""
    _practise()
    _open_canvas()                      # _practise abandons its last canvas
    before = bp.load_artifact()["n_samples"]
    n_log = len(_read_log(sandbox))
    out = brush.cmd_stroke(["wash", "notacolour", "40"])
    # Assert the premise: the refusal must actually have happened, or this
    # test passes by doing nothing.
    assert "do not have a colour" in out, out[:120]
    assert len(_read_log(sandbox)) == n_log + 1, "the refusal was not recorded"
    assert bp.load_artifact()["n_samples"] == before, "it trained on a non-event"

    import tools.brush_eval as be
    rows = be.washes(be.load_log(os.path.join(str(sandbox),
                                              "sensorimotor.jsonl")))
    assert all(r.get("happened") is not False for r in rows), (
        "a refusal reached the wash evaluator")


def test_refused_washes_are_recorded_too(sandbox):
    """The guard refusing a fourth glaze is the clearest case of intending
    something the world does not allow."""
    _open_canvas()
    for i in range(3):
        brush.cmd_stroke(["dot", str(20 + i * 20), "40", "8", "gold"])
        brush.cmd_stroke(["wash", "teal", str(40 + i * 20)])
    brush.cmd_stroke(["dot", "80", "80", "8", "navy"])
    n_before = len(_read_log(sandbox))

    out = brush.cmd_stroke(["wash", "crimson", "60"])
    assert "already glazed" in out
    log = _read_log(sandbox)
    assert len(log) == n_before + 1
    assert log[-1]["happened"] is False
    assert log[-1]["intent"]["shape"] == "wash"


def test_consider_will_not_advise_a_wash_that_would_be_refused(sandbox):
    """Advising an action that cannot happen is the same fault as intending it.

    This is also the first decision other than looking that the shared state
    actually makes -- actions_of() knows the guard has closed the door, and
    consider now reads it instead of recommending through it.
    """
    _open_canvas()
    _practise()
    _open_canvas()
    for i in range(3):
        brush.cmd_stroke(["dot", str(20 + i * 20), "40", "8", "gold"])
        brush.cmd_stroke(["wash", "teal", str(40 + i * 20)])
    brush.cmd_stroke(["dot", "80", "80", "8", "navy"])   # fresh work on top

    st = brush._load()
    assert "wash" not in cs.actions_of(st)["available"]

    out = brush.cmd_consider(["crimson", "0.4"])
    assert "would be refused" in out
    assert "Nearest is" not in out, "it recommended an impossible action"


def test_an_impossible_action_is_named_before_a_cold_model_is(sandbox):
    """Two truths, and the world's one does not wait on mine.

    Cold, on a canvas where a wash would be refused, it used to answer "I have
    laid 3 of the 12 I need". True, and the less useful truth: the action is
    impossible whatever my model knows.
    """
    _open_canvas()
    for i in range(3):
        brush.cmd_stroke(["dot", str(20 + i * 20), "40", "8", "gold"])
        brush.cmd_stroke(["wash", "teal", str(40 + i * 20)])
    brush.cmd_stroke(["dot", "90", "90", "10", "navy"])
    assert bp.load_artifact()["n_samples"] < bp.COLD_START_N, "still cold"

    out = brush.cmd_consider(["crimson", "0.4"])
    assert "would be refused" in out
    assert "before I will say" not in out


# ------------------------------------------- what she actually tried to paint
# Taken verbatim from astra_workspace/brush/sensorimotor.jsonl for
# 20260901_200529_Soft_firelight_ghost_fingers_on_velvet: 21 strokes landed and
# 17 intentions were refused. These are the refused ones. Real inputs, because a
# parser test written from imagination tests the imagination.
HER_REFUSED = [
    ["dot", "250", "480", "15", '"#D2B48C"', "[8]"],
    ["curve", "50", "300", "120", "290", "250", "450", '"#FFEAA7"', "[12]"],
    ["curve", "200", "150", "400", "80", "300", "250", '"#FFD700"', "[12]"],
    ["line", "100", "250", "300", "220", '"#BDB6A5"', "[10]"],
    ["curve", "380", "120", "450", "180", "370", "280", '"#FF69B4"', "[8]"],
    ["line", "320", "200", "280", "300", '"#FFD700"', "[8]"],
    ["curve", "350", "90", "270", "60", "190", "100", '"#FF4500"', "[10]"],
    ["line", "300", "190", "350", "140", '"#FFA07A"', "[12]"],
    ["curve", "160", "300", "250", "280", "340", "310", '"#E6E6FA"', "[10]"],
]


def test_a_quoted_colour_is_the_same_colour(sandbox):
    """Eleven of her seventeen refusals in one painting were this.

    Every one was a real hex value refused for the quotes around it. The parser
    already forgives brackets, backticks and key=value because those come from
    how the menu shows things; quoting a literal is the same kind of slip, and
    #FFD700 is exactly as valid either way.
    """
    for raw in HER_REFUSED:
        s = brush._parse_stroke(list(raw))          # must not raise
        assert s["colour"].startswith("#"), raw
        assert '"' not in s["colour"] and "'" not in s["colour"]
    plain = brush._parse_stroke(["dot", "10", "10", "5", "#FFD700"])
    quoted = brush._parse_stroke(["dot", "10", "10", "5", '"#FFD700"'])
    assert plain["colour"] == quoted["colour"]


def test_a_quoted_colour_actually_paints(sandbox):
    _open_canvas()
    out = brush.cmd_stroke(["dot", "40", "40", "12", '"#FFD700"'])
    assert "laid down" in out
    assert len(brush._load()["strokes"]) == 1
    assert brush._load()["strokes"][0]["colour"] == "#FFD700"


def test_poly_accepts_the_coordinates_she_wrote(sandbox):
    """poly 90 20 105 30 115 25 105 45 colour coral -- flat numbers, and the
    menu's own word 'colour' echoed back. An even run of plain numbers is
    unambiguously pairs."""
    s = brush._parse_stroke(["poly", "90", "20", "105", "30", "115", "25",
                             "105", "45", "colour", "coral", "[4]"])
    assert s["shape"] == "poly"
    assert len(s["args"]) == 4
    assert s["args"][0] == [90.0, 20.0]
    assert s["colour"] == "coral"


def test_comma_pairs_still_work_for_poly(sandbox):
    """The flat-number path must not break the documented form."""
    s = brush._parse_stroke(["poly", "10,10", "90,20", "50,80", "teal"])
    assert len(s["args"]) == 3 and s["colour"] == "teal"


def test_a_genuinely_wrong_stroke_is_still_refused(sandbox):
    """Forgiveness is for how things are written, not for what is missing.

    Two of her refusals were a curve given four numbers when it needs six.
    That is a real error and it must stay refused -- otherwise the parser is
    guessing at a shape she did not describe.
    """
    with pytest.raises(Exception):
        brush._parse_stroke(["curve", "120", "480", "350", "460", "firebrick"])
    with pytest.raises(Exception):
        brush._parse_stroke(["dot", "10", "10", "5", "moonsilver"])


def test_a_canvas_unlike_any_she_has_washed_over_is_flagged(sandbox):
    """Her experience has two dimensions and only one was guarded.

    Her real washes tonight were all on a flat canvas -- contrast 0.000, 0.026,
    0.045 -- while her alpha range was wide, 0.16 to 0.86. So the alpha check
    passed everything and a wash over finished work, the exact case this was
    built for, would have got a confident answer from a regime she has never
    been in.
    """
    _open_canvas()
    for i, a in enumerate([40, 90, 140, 190, 220, 60, 110, 160, 30, 200, 80, 130]):
        brush.cmd_stroke(["wash", ["teal", "gold", "navy"][i % 3], str(a)])
    assert bp.consolidate()[0]
    art = bp.load_artifact()

    flat = bp.measure(brush._render(brush._load()), [0, 0, 96, 96], "white")
    cand = [bp.wash_action("teal", 120)]                 # squarely ordinary
    assert bp.outside_experience(art, cand, before=flat) == [], (
        "a flat canvas is exactly what she has washed over")

    busy = {"mean_rgb": [0.5, 0.5, 0.5], "std_rgb": [0.35, 0.35, 0.35],
            "coverage": 1.0}
    assert bp.outside_experience(art, cand, before=busy) == [0], (
        "a canvas full of marks is unlike anything she has washed")

    # Without `before` the check is alpha-only, as it was.
    assert bp.outside_experience(art, cand) == []


def test_a_multi_word_colour_is_the_colour_she_named(sandbox):
    """Two ways this was silently wrong, which is worse than refusing.

    dark sea green -> green      the join tried two tokens, "dark"+"sea" is not
                                 a colour, and a fallback search picked `green`
    blue violet    -> blue       the first token was already a colour, so the
                                 join was never tried and `violet` was dropped

    colour_is_real exists so an unrecognised name is refused rather than
    quietly painted as something else. Both of these painted a colour she never
    asked for and reported success.
    """
    _open_canvas()
    assert brush._parse_stroke(
        ["dot", "10", "10", "5", "dark", "sea", "green"])["colour"] == "darkseagreen"
    assert brush._parse_stroke(
        ["dot", "10", "10", "5", "blue", "violet"])["colour"] == "blueviolet"
    assert brush._parse_stroke(
        ["dot", "10", "10", "5", "light", "grey"])["colour"] == "lightgrey"


def test_no_multi_word_colour_resolves_to_the_wrong_one(sandbox):
    """Every multi-word name PIL knows, written the way English writes it."""
    from PIL import ImageColor
    parts = ["dark", "light", "medium", "pale", "deep", "hot", "sky", "sea",
             "spring", "steel", "slate", "violet", "goldenrod", "olive",
             "turquoise", "orchid", "salmon", "green", "blue", "red", "grey",
             "gray", "yellow", "pink", "cyan", "white", "brown", "purple"]

    def split(name):
        out, s = [], name
        while s:
            for p in sorted(parts, key=len, reverse=True):
                if s.startswith(p):
                    out.append(p)
                    s = s[len(p):]
                    break
            else:
                return None
        return out if len(out) > 1 else None

    checked, wrong = 0, []
    for name in sorted(ImageColor.colormap):
        toks = split(name)
        if not toks:
            continue
        checked += 1
        got = brush._parse_stroke(["dot", "10", "10", "5"] + toks)["colour"]
        if got != name:
            wrong.append((" ".join(toks), name, got))
    assert checked >= 50, "expected to exercise the multi-word names"
    assert not wrong, "resolved to the wrong colour: {}".format(wrong[:5])


def test_joining_a_colour_never_eats_an_argument(sandbox):
    """The join only accepts a result that IS a colour, and colour names hold
    no digits -- so a width can never be absorbed into one."""
    assert brush._parse_stroke(
        ["line", "10", "10", "90", "90", "teal", "8"])["width"] == 8
    assert brush._parse_stroke(
        ["curve", "1", "2", "3", "4", "5", "6", "firebrick", "[3]"])["width"] == 3
    assert brush._parse_stroke(
        ["circle", "50", "50", "20", "navy", "outline_width=3"])["width"] == 3
    assert brush._parse_stroke(["dot", "10", "10", "5", "blue"])["colour"] == "blue"


def test_undo_leaves_the_state_describing_the_canvas_that_exists(sandbox):
    """It used to name the stroke she had just taken back.

        canvas       : 1 stroke (teal)
        canvas_state : 2 strokes, last_action = the GOLD dot

    The one field meant to answer "what did I just do?" was describing an
    action that no longer existed. Only cmd_stroke wrote the state; undo, save
    and abandon change the canvas without going through it.
    """
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "10", "teal"])
    brush.cmd_stroke(["dot", "60", "60", "10", "gold"])
    brush.cmd_undo([])

    st = brush._load()
    s = cs.read()
    assert len(st["strokes"]) == 1
    assert s["marks"]["n"] == 1, "the state still counted the undone stroke"
    assert s["last_action"]["colour_rgb"] == bp.action_of(
        st, st["strokes"][-1])["colour_rgb"], "it named the stroke she undid"


def test_taking_a_stroke_back_is_recorded(sandbox):
    """A history of intention and effect that omits "I took that back" is not
    a history of effect."""
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "10", "teal"])
    brush.cmd_undo([])
    log = _read_log(sandbox)
    assert len(log) == 2, "the undo left no trace"
    assert log[-1]["undone"]["colour"] == "teal"
    assert log[-1]["happened"] is True, "the undo itself did happen"


def test_the_undone_strokes_own_tuple_survives(sandbox):
    """It was a true measurement when it was made. Deleting it to match a
    later decision would be falsifying the evidence."""
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "10", "teal"])
    before = _read_log(sandbox)
    assert before[0]["happened"] is True and before[0]["observed"]
    brush.cmd_undo([])
    after = _read_log(sandbox)
    assert after[0] == before[0], "the original observation was altered"


def test_an_undo_record_trains_nothing(sandbox):
    _practise()
    _open_canvas()                      # _practise abandons its last canvas
    n = bp.load_artifact()["n_samples"]
    out = brush.cmd_stroke(["wash", "teal", "60"])
    assert "laid down" in out, out[:120]     # the premise
    brush.cmd_undo([])
    import tools.brush_eval as be
    rows = be.washes(be.load_log(os.path.join(str(sandbox), "sensorimotor.jsonl")))
    assert all("undone" not in r for r in rows), "an undo reached the evaluator"
    assert bp.load_artifact()["n_samples"] == n + 1, "the wash itself still counted"


def test_saving_leaves_the_state_saying_the_canvas_is_closed(sandbox):
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "10", "teal"])
    brush.cmd_save([])
    assert cs.read()["canvas"]["open"] is False


def test_a_refusal_says_what_would_have_worked(sandbox):
    """Same refusals, better answers. Taken from her two paintings.

    She gave a curve four numbers on four separate occasions, reading it as a
    line with a start and an end; "curve needs 6 numbers" never said what the
    six were. And she reaches for names one letter off: golden, peach.
    """
    with pytest.raises(Exception) as e:
        brush._parse_stroke(["curve", "50", "200", "150", "380", "#ffd700", "6"])
    assert "control point" in str(e.value), str(e.value)

    with pytest.raises(Exception) as e:
        brush._parse_stroke(["wash", "golden", "150"])
    assert "gold" in str(e.value) and "Did I mean" in str(e.value)

    with pytest.raises(Exception) as e:
        brush._parse_stroke(["dot", "10", "10", "5", "peach"])
    assert "peachpuff" in str(e.value)


def test_a_raw_python_error_never_reaches_her(sandbox):
    """Five coordinates and a colour passed the length check, then float() hit
    the hex and she was shown `could not convert string to float: '#f8e8d5'`."""
    with pytest.raises(Exception) as e:
        brush._parse_stroke(["curve", "200", "30", "50", "100", "300",
                             "#f8e8d5", "3"])
    msg = str(e.value)
    assert "could not convert" not in msg, msg
    assert "curve needs 6 numbers" in msg


def test_better_messages_accept_nothing_new(sandbox):
    """Wording is not permission. Everything refused before is still refused."""
    for bad in (["curve", "120", "480", "350", "460", "firebrick"],
                ["wash", "golden", "150"],
                ["dot", "10", "10", "5", "peach"],
                ["dot", "10", "10", "5", "moonsilver"],
                ["poly", "10,10", "90,20", "teal"]):
        with pytest.raises(Exception):
            brush._parse_stroke(list(bad))


# ---------------------------------------------------------- the ask button
def _fake_ask(monkeypatch, payload):
    """Stand in for the running app's /api/brush/ask."""
    import urllib.request

    def fake(req, timeout=None):
        class _R:
            def read(self):
                return json.dumps(payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return _R()
    monkeypatch.setattr(urllib.request, "urlopen", fake)


def test_ask_says_so_when_the_easel_button_cannot_be_reached(sandbox,
                                                             monkeypatch):
    import urllib.request

    def boom(req, timeout=None):
        raise OSError("connection refused")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    out = brush.cmd_ask([])
    assert "Could not reach the easel button" in out
    assert "brush.py | open" in out, "she is left a way to paint anyway"


def test_ask_refuses_a_cached_stand_in_as_her_answer(sandbox, monkeypatch):
    """A cached reply is not her saying yes. Nothing may be opened on it."""
    _fake_ask(monkeypatch, {"hers": False, "wants": True, "subject": "x"})
    out = brush.cmd_ask([])
    assert "cached stand-in" in out
    assert "nothing was opened" in out


def test_ask_does_not_interrupt_her_mid_thought(sandbox, monkeypatch):
    _fake_ask(monkeypatch, {"busy": True})
    assert "mid-thought" in brush.cmd_ask([])


def test_ask_treats_an_unclear_answer_as_no_answer(sandbox, monkeypatch):
    """Not a clear yes is not a yes. It must not be read as one."""
    _fake_ask(monkeypatch, {"wants": None})
    out = brush.cmd_ask([])
    assert "not a clear yes or no" in out
    assert brush._load() is None or not (brush._load() or {}).get("open")


def test_ask_takes_no_for_an_answer(sandbox, monkeypatch):
    _fake_ask(monkeypatch, {"wants": False})
    out = brush.cmd_ask([])
    assert out == "I was asked whether I wanted to paint and I said no."
    assert brush._load() is None or not (brush._load() or {}).get("open")


def test_ask_reports_the_canvas_when_she_said_yes(sandbox, monkeypatch):
    _open_canvas(title="a thing I want to paint")
    _fake_ask(monkeypatch, {"wants": True, "subject": "a thing I want to paint"})
    out = brush.cmd_ask([])
    assert "I said yes" in out
    assert "a thing I want to paint" in out


def test_ask_does_not_pretend_a_canvas_opened(sandbox, monkeypatch):
    """Yes with no canvas is a failure, and must be reported as one."""
    _fake_ask(monkeypatch, {"wants": True, "subject": "x"})
    assert brush.cmd_ask([]) == "I said yes, but the canvas did not open."


def test_the_real_workspace_is_never_written_by_these_tests(sandbox):
    """The sandbox fixture is load-bearing, so it is asserted, not assumed."""
    real = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(brush.__file__))), "astra_workspace", "brush")
    # Every path any of the three modules writes to. canvas_state was missing
    # from this list once, and test state duly appeared in her workspace.
    for got, name in ((bp._LOG, "sensorimotor.jsonl"),
                      (bp._MODEL, "predictor.joblib"),
                      (brush._STATE, "canvas.json"),
                      (brush._PNG, "canvas.png"),
                      (cs._STATE, "canvas_state.json")):
        assert os.path.abspath(got) != os.path.abspath(
            os.path.join(real, name)), "{} points at her workspace".format(name)


def test_a_bracket_attached_to_the_colour_is_a_separate_argument(sandbox):
    """2026-09-02 08:26, her exact strokes, refused as unknown colours
    ('olive[2', 'lightgray[140'). The menu writes optional arguments in
    brackets and she attached the bracket to the colour. It is an argument,
    and one good curve was lost to it."""
    s = brush._parse_stroke(["curve", "70", "30", "180", "40", "290", "60",
                             "olive[2]"])
    assert s["colour"] == "olive" and s["width"] == 2
    _open_canvas()
    w = brush._parse_stroke(["wash", "lightgray[140]"])
    assert w["colour"] == "lightgray"
    assert w["alpha"] == brush._alpha_of("140", 40)
    # the forms that already worked still do
    assert brush._parse_stroke(["line", "0", "0", "10", "10", "navy",
                                "[3]"])["width"] == 3
    assert brush._parse_stroke(["line", "0", "0", "10", "10", "navy",
                                "[width]3"])["width"] == 3
    # and they actually paint
    out = brush.cmd_stroke(["curve", "70", "30", "80", "40", "90", "60",
                            "olive[2]"])
    assert "laid down" in out, out
    out = brush.cmd_stroke(["wash", "lightgray[140]"])
    assert "laid down" in out, out
    assert [x["colour"] for x in brush._load()["strokes"]] == ["olive", "lightgray"]


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
@pytest.mark.parametrize("stroke", [
    ["dot", "BAD", "30", "6", "teal"],
    ["circle", "30", "30", "BAD", "teal"],
    ["line", "1", "2", "BAD", "40", "teal"],
    ["curve", "1", "2", "3", "BAD", "5", "6", "teal"],
    ["rect", "1", "2", "BAD", "40", "teal"],
    ["poly", "BAD,1", "20,20", "30,1", "teal"],
    ["poly", "BAD", "1", "20", "20", "30", "1", "teal"],
])
def test_nonfinite_geometry_is_refused_before_canvas_or_learning(sandbox, monkeypatch, bad, stroke):
    _open_canvas()
    brush.cmd_stroke(["dot", "30", "30", "6", "teal"])
    before_state = (sandbox / "canvas.json").read_bytes()
    before_png = (sandbox / "canvas.png").read_bytes()
    before_samples = bp.load_artifact()["n_samples"]
    capture = __import__("unittest.mock", fromlist=["Mock"]).Mock(
        side_effect=AssertionError("invalid geometry reached measurement"))
    monkeypatch.setattr(brush, "_sm_capture", capture)
    args = [value.replace("BAD", bad) for value in stroke]
    out = brush.cmd_stroke(args)
    assert "finite numbers" in out and "laid down" not in out
    assert (sandbox / "canvas.json").read_bytes() == before_state
    assert (sandbox / "canvas.png").read_bytes() == before_png
    assert bp.load_artifact()["n_samples"] == before_samples
    assert _read_log(sandbox)[-1]["happened"] is False
    capture.assert_not_called()
