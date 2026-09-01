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
from astra_tools import brush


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
    return d


def _open_canvas(w=96, h=96, title="test"):
    brush.cmd_open([str(w), str(h), title])
    return brush._load()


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


def test_the_real_workspace_is_never_written_by_these_tests(sandbox):
    """The sandbox fixture is load-bearing, so it is asserted, not assumed."""
    real = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(brush.__file__))), "astra_workspace", "brush")
    assert os.path.abspath(bp._LOG) != os.path.abspath(
        os.path.join(real, "sensorimotor.jsonl"))
    assert os.path.abspath(brush._STATE) != os.path.abspath(
        os.path.join(real, "canvas.json"))
