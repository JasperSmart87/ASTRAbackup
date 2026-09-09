"""Grade the wash forward model against the bar the plan set for it.

Three gates, and they are meant to be able to fail:

  5  ONLINE (prequential)  Before each wash, predict; score that prediction
                           against two baselines built only from what was known
                           at that moment; THEN learn from it. Measures learning
                           during use. Not a held-out result and not reported as
                           one.
  6  TRANSFER (frozen)     Split strictly BY CANVAS: train on the earlier ~80%,
                           freeze, then score the held-out canvases with NO
                           further learning. Also checks the two directional
                           claims -- mean_rgb moves toward the wash colour, and
                           std_rgb falls as alpha rises.
  7  ABLATION              The same held-out canvases with no trained model. If
                           the numbers barely move, the model is decorative.

Everything is recomputed by replaying sensorimotor.jsonl in timestamp order, so
the verdict depends on the evidence file and not on whatever the live model
happens to hold right now.

    python tools/brush_eval.py                grade astra_workspace/brush/
    python tools/brush_eval.py --drill 40     lay real washes in a sandbox first
    python tools/brush_eval.py --log PATH     grade some other log

--drill exists because the gates need washes spread across several canvases,
colours, alphas and levels of existing contrast, and a log that lacks that
spread can pass while having learned one narrow routine. Drill strokes are real
-- real renders, real pixels, the production cmd_stroke path -- they are simply
not a painting. They go to a sandbox and never touch her canvas.
"""
from __future__ import annotations

import argparse
import json
import io
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import brush_predictor as bp  # noqa: E402

DRILL_DIR = os.path.join(_ROOT, "astra_workspace", "brush", "drill")


# ------------------------------------------------------------------ loading
def load_log(path):
    rows = []
    try:
        with io.open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except FileNotFoundError:
        return []
    return rows


def washes(rows):
    """Valid wash observations, oldest first. Nothing else can grade this model."""
    out = [r for r in rows
           if (r.get("action") or {}).get("shape") == "wash"
           and (r.get("meta") or {}).get("valid_observation")
           and r.get("observed")]
    out.sort(key=lambda r: (r.get("meta") or {}).get("timestamp") or 0.0)
    return out


def _feat(r):
    return bp.features(r["before"], r["action"],
                       (r.get("meta") or {}).get("n_washes_before") or 0)


def _targ(r):
    return bp.target_vector(r["observed"])


# ------------------------------------------------------------------ variation
def variation(rows):
    """Is there enough spread here for a result to mean anything?"""
    import numpy as np
    if not rows:
        return {"canvases": 0, "n": 0, "enough": False,
                "why": ["no valid wash observations"]}
    canvases = {(r.get("meta") or {}).get("canvas_id") for r in rows}
    alphas = np.asarray([r["action"]["alpha"] for r in rows])
    cols = np.asarray([r["action"]["colour_rgb"] for r in rows])
    contrast = np.asarray([sum(r["before"]["std_rgb"]) / 3.0 for r in rows])
    why = []
    if len(canvases) < 3:
        why.append("only {} canvas(es) -- need >= 3".format(len(canvases)))
    if len(rows) < 30:
        why.append("only {} washes -- need >= 30".format(len(rows)))
    if float(alphas.max() - alphas.min()) < 0.25:
        why.append("alpha spans only {:.2f}".format(float(alphas.ptp())))
    if float(cols.std(axis=0).mean()) < 0.10:
        why.append("wash colours barely vary")
    if float(contrast.max() - contrast.min()) < 0.05:
        why.append("before-contrast barely varies")
    # A healthy min..max hid the real problem: the mass sat near zero because
    # nearly every wash was laid over another wash. What matters is how many
    # washes actually land on a canvas with marks still showing.
    busy = float((contrast > 0.08).mean())
    if busy < 0.25:
        why.append("only {:.0%} of washes land on a canvas with marks still "
                   "showing -- need >= 25%, or the model only ever learns "
                   "wash-over-wash".format(busy))
    return {"canvases": len(canvases), "n": len(rows),
            "alpha_range": [float(alphas.min()), float(alphas.max())],
            "contrast_range": [float(contrast.min()), float(contrast.max())],
            "over_marks": busy,
            "enough": not why, "why": why}


# ------------------------------------------------------------------ gate 5
def gate5_online(rows):
    """Predict, score against causal baselines, THEN learn. In that order."""
    import numpy as np
    from sklearn.linear_model import SGDRegressor
    from sklearn.multioutput import MultiOutputRegressor

    model = MultiOutputRegressor(SGDRegressor(
        learning_rate="constant", eta0=bp.ETA0, penalty=None,
        random_state=bp.SEED, shuffle=False))
    seen, tsum = 0, np.zeros(bp.N_TARGETS)
    m_err, p_err, r_err = [], [], []

    for r in rows:
        x = np.asarray([_feat(r)], dtype=np.float64)
        y = np.asarray(_targ(r), dtype=np.float64)
        if seen >= bp.COLD_START_N:
            pred = np.clip(model.predict(x)[0], 0.0, 1.0)
            m_err.append(float(np.abs(pred - y).mean()))
            p_err.append(float(np.abs(np.asarray(bp.target_vector(r["before"]))
                                      - y).mean()))
            r_err.append(float(np.abs((tsum / seen) - y).mean()))
        model.partial_fit(x, y.reshape(1, -1))
        seen += 1
        tsum += y

    if not m_err:
        return {"scored": 0, "pass": False,
                "why": "never got past cold start ({} of {})".format(
                    seen, bp.COLD_START_N)}
    out = {"scored": len(m_err),
           "model_mae": float(np.mean(m_err)),
           "persistence_mae": float(np.mean(p_err)),
           "running_mean_mae": float(np.mean(r_err))}
    out["pass"] = (out["model_mae"] < out["persistence_mae"]
                   and out["model_mae"] < out["running_mean_mae"])
    return out


# ------------------------------------------------------------------ gates 6/7
def _replay_epochs(n):
    """Same budget rule the live consolidation uses, so the gates grade the
    model she actually gets rather than a differently-trained cousin."""
    return max(bp.MIN_EPOCHS, min(bp.MAX_EPOCHS, int(bp.REPLAY_BUDGET / max(1, n))))


def _train_on(rows, epochs=1):
    """Fit on these rows. epochs=1 is the online model; more is consolidation.

    Deliberately a parameter and not a default: gate 5 measures single-pass
    learning during use, gates 6/7/9 measure the consolidated model that is
    actually deployed, and conflating them would flatter one with the other.
    """
    import random
    import numpy as np
    from sklearn.linear_model import SGDRegressor
    from sklearn.multioutput import MultiOutputRegressor
    model = MultiOutputRegressor(SGDRegressor(
        learning_rate="constant", eta0=bp.ETA0, penalty=None,
        random_state=bp.SEED, shuffle=False))
    tsum = np.zeros(bp.N_TARGETS)
    X = [_feat(r) for r in rows]
    Y = [_targ(r) for r in rows]
    order = list(range(len(rows)))
    rng = random.Random(bp.SEED)
    for e in range(max(1, epochs)):
        if e:
            rng.shuffle(order)
        for i in order:
            model.partial_fit(np.asarray([X[i]], dtype=np.float64),
                              np.asarray([Y[i]], dtype=np.float64))
    for y in Y:
        tsum += np.asarray(y, dtype=np.float64)
    return model, (tsum / max(1, len(rows)))


def paired_alpha_check(model, rows):
    """Change only wash strength on each held-out starting canvas.

    Across-canvas correlation confounds alpha with starting contrast: even
    exact pixel outcomes can have a positive correlation on varied canvases.
    These are read-only counterfactual predictions, never training records.
    """
    import numpy as np
    checks = []
    for row in rows:
        if float(np.mean(row['before']['std_rgb'])) < .01:
            continue  # A nearly uniform canvas cannot show contrast loss.
        predictions = []
        for alpha in (.2, .4, .6, .8):
            action = dict(row['action'], alpha=alpha)
            x = bp.features(row['before'], action, (row.get('meta') or {}).get('n_washes_before', 0))
            predictions.append(float(np.clip(model.predict(np.asarray([x]))[0], 0, 1)[3:6].mean()))
        checks.append(bool(np.all(np.diff(predictions) <= 1e-6) and predictions[0] - predictions[-1] > 1e-4))
    fraction = float(np.mean(checks)) if checks else 0.0
    return {'cases': len(checks), 'fraction': fraction, 'pass': len(checks) >= 5 and fraction >= .9}


def gate6_transfer(rows):
    """Freeze, then score a canvas the model has never seen. No partial_fit."""
    import numpy as np
    order, seen = [], set()
    for r in rows:
        cid = (r.get("meta") or {}).get("canvas_id")
        if cid not in seen:
            seen.add(cid)
            order.append(cid)
    if len(order) < 2:
        return {"pass": False, "why": "need >= 2 canvases to hold one out"}

    # The last ~20% of canvases, never fewer than two. A single held-out
    # canvas gave a 3-wash test set, and a correlation over three points says
    # nothing either way.
    n_held = max(2, int(round(len(order) * 0.2)))
    held = set(order[-n_held:])
    train = [r for r in rows if (r.get("meta") or {}).get("canvas_id") not in held]
    test = [r for r in rows if (r.get("meta") or {}).get("canvas_id") in held]
    if len(train) < bp.COLD_START_N or len(test) < 5:
        return {"pass": False,
                "why": "too little to train on ({}) or too small a held-out "
                       "set ({} washes, need >= 5)".format(len(train), len(test))}

    # The deployed model is consolidated, so that is what transfer grades.
    model, mean_t = _train_on(train, epochs=_replay_epochs(len(train)))

    m_err, p_err, r_err, toward, flatten = [], [], [], [], []
    mean_err, std_err = [], []
    for r in test:
        y = np.asarray(_targ(r), dtype=np.float64)
        pred = np.clip(model.predict(
            np.asarray([_feat(r)], dtype=np.float64))[0], 0.0, 1.0)
        m_err.append(float(np.abs(pred - y).mean()))
        # Kept apart because one good half can hide a bad half: mean_rgb was
        # near perfect while std_rgb was badly under-predicted, and a single
        # averaged MAE said nothing about it.
        mean_err.append(float(np.abs(pred[0:3] - y[0:3]).mean()))
        std_err.append(float(np.abs(pred[3:6] - y[3:6]).mean()))
        p_err.append(float(np.abs(np.asarray(bp.target_vector(r["before"]))
                                  - y).mean()))
        r_err.append(float(np.abs(mean_t - y).mean()))

        # Claim 1: the patch moves TOWARD the wash colour.
        b = np.asarray(r["before"]["mean_rgb"])
        c = np.asarray(r["action"]["colour_rgb"])
        toward.append(bool(np.abs(pred[0:3] - c).mean() <= np.abs(b - c).mean() + 1e-9))
        # Claim 2: predicted spread falls as alpha rises.
        flatten.append((float(r["action"]["alpha"]), float(pred[3:6].mean())))

    corr = 0.0
    if len(flatten) >= 3:
        a = np.asarray([f[0] for f in flatten])
        s = np.asarray([f[1] for f in flatten])
        if a.std() > 1e-9 and s.std() > 1e-9:
            corr = float(np.corrcoef(a, s)[0, 1])

    paired = paired_alpha_check(model, test)
    out = {"held_out_canvases": sorted(held), "train_n": len(train),
           "test_n": len(test),
           "model_mae": float(np.mean(m_err)),
           "mean_rgb_mae": float(np.mean(mean_err)),
           "std_rgb_mae": float(np.mean(std_err)),
           "persistence_mae": float(np.mean(p_err)),
           "running_mean_mae": float(np.mean(r_err)),
           "moves_toward_wash_colour": float(np.mean(toward)),
           "alpha_vs_predicted_std_corr": corr,
           "paired_alpha": paired}
    out["pass"] = (out["model_mae"] < out["persistence_mae"]
                   and out["model_mae"] < out["running_mean_mae"]
                   and out["moves_toward_wash_colour"] >= 0.9
                   and paired['pass'])
    return out


def gate7_ablation(rows, transfer):
    """No trained model, same held-out canvas. The gap is what the model is worth."""
    import numpy as np
    held = set(transfer.get("held_out_canvases") or [])
    test = [r for r in rows if (r.get("meta") or {}).get("canvas_id") in held]
    if not test or "model_mae" not in transfer:
        return {"pass": False, "why": "no transfer result to compare against"}
    cold = bp.load_artifact()
    assert cold is not None
    # Cold start refuses to predict at all, so the honest ablation number is the
    # best you can do with no model: the persistence baseline.
    base = float(np.mean([
        np.abs(np.asarray(bp.target_vector(r["before"]))
               - np.asarray(_targ(r))).mean() for r in test]))
    gap = base - transfer["model_mae"]
    return {"no_model_mae": base, "with_model_mae": transfer["model_mae"],
            "improvement": gap, "pass": gap > 0.01}


# ------------------------------------------------------------------ gate 9
DECIDE_COLOURS = ["teal", "gold", "navy", "crimson", "olive", "plum", "sienna",
                  "skyblue", "khaki", "seagreen", "orchid", "tomato",
                  "steelblue", "firebrick", "darkcyan", "goldenrod"]

# Below this every candidate lands about the same distance from the target and
# there is nothing to choose between them.
MIN_SPREAD = 0.010


def _trial_canvas(rng, size):
    """A hypothetical canvas, built as state rather than painted.

    Never goes through cmd_stroke: these are canvases for measuring, not
    pictures, and they must not touch her canvas or her evidence log.
    """
    st = {"open": True, "width": size, "height": size, "title": "decide",
          "background": "white", "strokes": [], "opened_ts": 0.0}
    for _ in range(rng.randint(0, 8)):
        st["strokes"].append({
            "shape": "dot",
            "args": [rng.randint(6, size - 6), rng.randint(6, size - 6),
                     rng.randint(5, 24)],
            "colour": rng.choice(DECIDE_COLOURS), "alpha": 255, "width": 0})
    return st


def _pick_nearest_colour(candidates, target):
    """Closest paint colour to the wanted colour. No alpha, no canvas."""
    import numpy as np
    tc = np.asarray(target["mean_rgb"])
    return int(np.argmin([float(np.abs(np.asarray(c["colour_rgb"]) - tc).mean())
                          for c in candidates]))


def _pick_analytic(candidates, before, target):
    """The alpha-blend rule, written down rather than learned."""
    best, best_d = 0, None
    for i, c in enumerate(candidates):
        a = float(c["alpha"])
        pred = {"mean_rgb": [b * (1 - a) + col * a for b, col
                             in zip(before["mean_rgb"], c["colour_rgb"])],
                "std_rgb": [s * (1 - a) for s in before["std_rgb"]]}
        d = bp.target_distance(pred, target)
        if best_d is None or d < best_d:
            best, best_d = i, d
    return best


def _decide_condition(art, n_trials, k, seed, fixed_colour):
    """One condition of the decision test, scored against the real outcome."""
    import random
    import numpy as np
    from PIL import ImageColor
    from astra_tools import brush

    rng = random.Random(seed)
    m_reg, r_reg, n_reg, a_reg, ranks = [], [], [], [], []
    top1, beat_avg, skipped, cold = 0, 0, 0, 0

    for _ in range(n_trials):
        size = rng.choice([96, 128, 160])
        st = _trial_canvas(rng, size)
        roi = [0, 0, size, size]
        before = bp.measure(brush._render(st), roi, "white")

        if fixed_colour:
            col = rng.choice(DECIDE_COLOURS)
            alphas = [15, 30, 50, 75, 100, 130, 160, 190, 220]
            rng.shuffle(alphas)
            cands = [bp.wash_action(col, a) for a in alphas[:k]]
        else:
            cands = [bp.wash_action(rng.choice(DECIDE_COLOURS),
                                    rng.randint(15, 220)) for _ in range(k)]

        # A plausible target: a partial move from where the canvas is now
        # toward some colour. Drawn independently of the candidates, so none is
        # guaranteed to hit it.
        tc = [c / 255.0 for c in ImageColor.getrgb(rng.choice(DECIDE_COLOURS))[:3]]
        tau = rng.uniform(0.2, 0.8)
        target = {"mean_rgb": [b * (1 - tau) + c * tau
                               for b, c in zip(before["mean_rgb"], tc)],
                  "std_rgb": [s * (1 - tau) for s in before["std_rgb"]]}

        pick, _ranked = bp.choose(art, before, cands, target)
        if pick is None:
            cold += 1
            continue

        true_d = []
        for cand in cands:
            trial = dict(st, strokes=list(st["strokes"]) + [{
                "shape": "wash", "args": [], "colour": cand["colour"],
                "alpha": cand["alpha_255"]}])
            true_d.append(bp.target_distance(
                bp.measure(brush._render(trial), roi, "white"), target))

        lo, hi, avg = min(true_d), max(true_d), float(np.mean(true_d))
        if (hi - lo) < MIN_SPREAD:
            skipped += 1
            continue

        m_reg.append(true_d[pick] - lo)
        r_reg.append(avg - lo)
        n_reg.append(true_d[_pick_nearest_colour(cands, target)] - lo)
        a_reg.append(true_d[_pick_analytic(cands, before, target)] - lo)
        ranks.append(int(np.argsort(np.argsort(true_d))[pick]) + 1)
        top1 += 1 if abs(true_d[pick] - lo) < 1e-12 else 0
        beat_avg += 1 if true_d[pick] < avg else 0

    scored = len(m_reg)
    if scored < 20:
        return {"pass": False, "scored": scored, "skipped": skipped, "cold": cold,
                "why": "only {} usable trial(s); need >= 20 with a real choice "
                       "to make".format(scored)}

    model_regret = float(np.mean(m_reg))
    random_regret = float(np.mean(r_reg))
    gap = 1.0 - (model_regret / random_regret) if random_regret > 0 else 0.0
    out = {"scored": scored, "skipped_no_spread": skipped, "cold": cold, "k": k,
           "model_regret": model_regret, "random_regret": random_regret,
           "nearest_colour_regret": float(np.mean(n_reg)),
           "analytic_regret": float(np.mean(a_reg)),
           "gap_closed": gap, "top1_rate": top1 / float(scored),
           "chance_rate": 1.0 / k, "beat_average_rate": beat_avg / float(scored),
           "mean_rank": float(np.mean(ranks))}
    out["pass"] = (gap >= 0.5 and out["top1_rate"] >= 2.0 / k)
    return out


def gate9_decide(n_trials, log_path, k=6, seed=23):
    """Both conditions, against the model she actually consults."""
    rows = washes(load_log(log_path))
    if len(rows) < bp.COLD_START_N:
        return {"pass": False,
                "why": "only {} wash(es) to train on, need >= {}".format(
                    len(rows), bp.COLD_START_N)}

    # The DEPLOYED model: consolidated by replay, exactly as `consider` uses it.
    # Trained once here and then frozen -- nothing below calls partial_fit, and
    # every trial canvas is generated fresh so none appear in training.
    model, _mean = _train_on(rows, epochs=_replay_epochs(len(rows)))
    art = {"model": model, "n_samples": len(rows),
           "feature_version": bp.FEATURE_VERSION,
           "model_version": bp.MODEL_VERSION}

    mixed = _decide_condition(art, n_trials, k, seed, fixed_colour=False)
    fixed = _decide_condition(art, n_trials, k, seed + 1, fixed_colour=True)
    return {"mixed": mixed, "fixed": fixed, "train_n": len(rows),
            "epochs": _replay_epochs(len(rows)),
            # Both must hold. Choosing a colour well while being unable to
            # choose a strength is what `consider` was mistakenly built on.
            "pass": bool(mixed.get("pass") and fixed.get("pass"))}


# ----------------------------------------------------------------- gate 10
# To direct attention a signal must beat a metronome by this much at a
# realistic budget. Set before the numbers were looked at.
ATTENTION_BAR = 1.5


def gate10_attention(log_path):
    """Does any pre-action signal predict being wrong well enough to look on?

    Everything here is computed from evidence available BEFORE the stroke. The
    realised error must never be an input: a signal that reads the answer
    predicts it perfectly and directs nothing.
    """
    import numpy as np

    rows = washes(load_log(log_path))
    if len(rows) < bp.COLD_START_N + 20:
        return {"pass": False,
                "why": "only {} washes; need {} to score anything".format(
                    len(rows), bp.COLD_START_N + 20)}

    recs = []
    for i in range(bp.COLD_START_N, len(rows)):
        hist, r = rows[:i], rows[i]
        # Two fits of exactly the evidence available before this stroke. Where
        # the fast and slow models disagree, the prediction is unstable -- and
        # both already exist, so this costs nothing extra.
        online, _ = _train_on(hist, epochs=1)
        consol, _ = _train_on(hist, epochs=_replay_epochs(len(hist)))
        x = np.asarray([_feat(r)], dtype=np.float64)
        p_on = np.clip(online.predict(x)[0], 0, 1)
        p_co = np.clip(consol.predict(x)[0], 0, 1)
        y = np.asarray(_targ(r), dtype=np.float64)

        alphas = [float(h["action"]["alpha"]) for h in hist]
        a = float(r["action"]["alpha"])
        recs.append({
            "err": float(np.abs(p_co - y).mean()),
            "disagreement": float(np.abs(p_on - p_co).mean()),
            "outside": float(a > max(alphas) or a < min(alphas)),
            "few_seen": float(-len(hist)),
            "contrast": float(sum(r["before"]["std_rgb"]) / 3.0),
        })

    err = np.asarray([d["err"] for d in recs])
    total, out = err.sum(), {"scored": len(recs), "mean_error": float(err.mean()),
                             "signals": {}}
    best = None
    for name in ("disagreement", "outside", "few_seen", "contrast"):
        v = np.asarray([d[name] for d in recs])
        corr = float(np.corrcoef(v, err)[0, 1]) if v.std() > 1e-12 else 0.0
        k = max(1, len(v) // 3)
        order = np.argsort(v)
        lo, hi = float(err[order[:k]].mean()), float(err[order[-k:]].mean())
        caught = {}
        for frac in (0.2, 0.3):
            kk = max(1, int(round(len(err) * frac)))
            step = max(1, int(round(1 / frac)))
            by_sig = float(err[np.argsort(-v)[:kk]].sum() / total)
            by_fix = float(err[np.arange(0, len(err), step)[:kk]].sum() / total)
            # Front-loading needs no signal at all -- "look hard early, then
            # stop" can be written down before she picks up a brush. Error
            # decays with experience, so it is a strong baseline, and any
            # signal that cannot beat it is not carrying information about
            # WHICH stroke is risky.
            by_front = float(err[:kk].sum() / total)
            best_fixed = max(by_fix, by_front)
            caught[frac] = {"signal": by_sig, "fixed": by_fix,
                            "front": by_front, "best_fixed": best_fixed,
                            "ratio": (by_sig / best_fixed) if best_fixed > 0 else 0.0,
                            "perfect": float(err[np.argsort(-err)[:kk]].sum() / total)}
        ratio = max(c["ratio"] for c in caught.values())
        out["signals"][name] = {"corr": corr, "lo_third": lo, "hi_third": hi,
                                "caught": caught, "best_ratio": ratio}
        if best is None or ratio > best[1]:
            best = (name, ratio)

    out["best"] = best[0]
    out["best_ratio"] = best[1]
    out["pass"] = best[1] >= ATTENTION_BAR
    return out


def report_attention(path):
    print("gate 10: has anything earned the right to direct her attention?")
    print("  log: {}".format(path))
    g = gate10_attention(path)
    print("\nGATE 10  ATTENTION  {}".format(_line(g.get("pass"))))
    if g.get("why"):
        print("  {}".format(g["why"]))
        return 1
    print("  {} strokes scored, deployed-model error {:.4f}".format(
        g["scored"], g["mean_error"]))
    print("\n  {:14} {:>7} {:>9} {:>9} {:>8}".format(
        "signal", "corr", "lo-third", "hi-third", "ratio"))
    for name, s in g["signals"].items():
        print("  {:14} {:>+7.3f} {:>9.4f} {:>9.4f} {:>7.2f}x".format(
            name, s["corr"], s["lo_third"], s["hi_third"], s["best_ratio"]))
    print("\n  error caught at a fixed look budget (the test that matters)")
    print("  {:14} {:>7} {:>8} {:>9} {:>7} {:>8}".format(
        "signal", "budget", "ranked", "every-Nth", "front", "perfect"))
    for name, s in g["signals"].items():
        for frac, c in sorted(s["caught"].items()):
            print("  {:14} {:>6.0%} {:>8.0%} {:>9.0%} {:>7.0%} {:>8.0%}".format(
                name, frac, c["signal"], c["fixed"], c["front"], c["perfect"]))
    print("\n  `front` is front-loading: look hard early, then stop. It needs"
          " no signal, so anything that cannot beat it is not telling her"
          " which stroke is risky -- only that early ones are.")
    print("\n  best: {} at {:.2f}x a metronome (bar {:.1f}x)".format(
        g["best"], g["best_ratio"], ATTENTION_BAR))
    print("\nVERDICT: {}".format(
        "a signal may direct her looking" if g.get("pass") else
        "NOTHING has earned it -- looking stays on the schedule the paint\n"
        "         loop already uses. The advisory field this gate was written\n"
        "         to judge has been removed; canvas_state.py keeps the record."))
    return 0 if g.get("pass") else 1


# ------------------------------------------------------------------ drill
def drill(n_canvases):
    """Real strokes through the real path, in a sandbox, spread on purpose."""
    import random
    from astra_tools import brush

    os.makedirs(DRILL_DIR, exist_ok=True)
    bp._DIR = DRILL_DIR
    bp._MODEL = os.path.join(DRILL_DIR, "predictor.joblib")
    bp._LOCK = os.path.join(DRILL_DIR, "predictor.lock")
    bp._LOG = os.path.join(DRILL_DIR, "sensorimotor.jsonl")
    brush._DIR = DRILL_DIR
    brush._STATE = os.path.join(DRILL_DIR, "canvas.json")
    brush._PNG = os.path.join(DRILL_DIR, "canvas.png")
    brush._SAVED = os.path.join(DRILL_DIR, "paintings")

    rng = random.Random(11)
    cols = ["teal", "gold", "navy", "crimson", "olive", "plum", "sienna",
            "skyblue", "khaki", "seagreen", "orchid", "tomato"]
    laid = 0
    for c in range(n_canvases):
        size = rng.choice([96, 128, 160])
        brush.cmd_open([str(size), str(size), "drill {}".format(c)])
        # Marks and washes INTERLEAVED. Laying every mark first and then
        # washing repeatedly meant almost every wash after the first landed on
        # an already-flat canvas, and the model learned "a wash leaves the
        # canvas uniform" -- true of that routine, false of painting.
        for _round in range(rng.randint(2, 4)):
            for _ in range(rng.randint(1, 6)):
                x, y = rng.randint(5, size - 5), rng.randint(5, size - 5)
                brush.cmd_stroke(["dot", str(x), str(y),
                                  str(rng.randint(4, 22)), rng.choice(cols)])
            # _wash_tally refuses a 4th glaze over fresh marks, so a canvas
            # holds at most three of these. That guard stays; the drill simply
            # opens more canvases instead of arguing with it.
            brush.cmd_stroke(["wash", rng.choice(cols),
                              str(rng.randint(15, 220))])
            laid += 1
        brush.cmd_abandon([])
    return laid


# ------------------------------------------------------------------ report
def _line(ok):
    return "PASS" if ok else "FAIL"


def report(path):
    rows = load_log(path)
    ws = washes(rows)
    print("log: {}".format(path))
    print("  {} record(s), {} valid wash observation(s)".format(len(rows), len(ws)))

    var = variation(ws)
    print("\nDATA VARIATION  {}".format(_line(var["enough"])))
    print("  canvases={} washes={}".format(var["canvases"], var["n"]))
    if var.get("alpha_range"):
        print("  alpha {:.2f}..{:.2f}   before-contrast {:.3f}..{:.3f}".format(
            var["alpha_range"][0], var["alpha_range"][1],
            var["contrast_range"][0], var["contrast_range"][1]))
        print("  washes laid over visible marks: {:.0%}".format(
            var.get("over_marks", 0.0)))
    for w in var["why"]:
        print("  thin: {}".format(w))
    if not var["enough"]:
        print("\n  Gates 5-7 are NOT reportable on this log. A model can pass")
        print("  them on a narrow repeated routine and generalise to nothing.")

    g5 = gate5_online(ws)
    print("\nGATE 5  ONLINE (prequential)  {}".format(_line(g5.get("pass"))))
    if g5.get("why"):
        print("  {}".format(g5["why"]))
    else:
        print("  scored {} wash(es) after cold start".format(g5["scored"]))
        print("  model {:.4f}   persistence {:.4f}   running-mean {:.4f}".format(
            g5["model_mae"], g5["persistence_mae"], g5["running_mean_mae"]))

    g6 = gate6_transfer(ws)
    print("\nGATE 6  TRANSFER (frozen)  {}".format(_line(g6.get("pass"))))
    if g6.get("why"):
        print("  {}".format(g6["why"]))
    else:
        print("  held out {} canvas(es) -- {} washes; trained on {}".format(
            len(g6["held_out_canvases"]), g6["test_n"], g6["train_n"]))
        print("  model {:.4f}   persistence {:.4f}   running-mean {:.4f}".format(
            g6["model_mae"], g6["persistence_mae"], g6["running_mean_mae"]))
        print("  mean_rgb {:.4f}   std_rgb {:.4f}".format(
            g6["mean_rgb_mae"], g6["std_rgb_mae"]))
        print("  moves toward the wash colour: {:.0%}".format(
            g6["moves_toward_wash_colour"]))
        print("  across-canvas alpha/std correlation: {:+.3f}  (diagnostic only; starting contrast varies)"
              .format(g6["alpha_vs_predicted_std_corr"]))
        print("  same-canvas stronger-wash check: {:.0%} of {} cases (need >=90%, >=5 cases)"
              .format(g6['paired_alpha']['fraction'], g6['paired_alpha']['cases']))

    g7 = gate7_ablation(ws, g6)
    print("\nGATE 7  ABLATION  {}".format(_line(g7.get("pass"))))
    if g7.get("why"):
        print("  {}".format(g7["why"]))
    else:
        print("  no model {:.4f}   with model {:.4f}   improvement {:+.4f}".format(
            g7["no_model_mae"], g7["with_model_mae"], g7["improvement"]))

    ok = var["enough"] and g5.get("pass") and g6.get("pass") and g7.get("pass")
    print("\nVERDICT: {}".format(
        "the wash forward model learns and transfers" if ok
        else "NOT demonstrated"))
    return 0 if ok else 1


def _decide_block(name, g, k):
    print("\n  {}  {}".format(name, _line(g.get("pass"))))
    if g.get("why"):
        print("    {}".format(g["why"]))
        return
    print("    {} scored; {} thrown out with no real choice".format(
        g["scored"], g["skipped_no_spread"]))
    print("    regret  model {:.4f}   blind {:.4f}   nearest {:.4f}   "
          "analytic {:.4f}".format(
              g["model_regret"], g["random_regret"],
              g["nearest_colour_regret"], g["analytic_regret"]))
    print("    gap closed {:.0%} (bar 50%)   picked best {:.0%} "
          "(chance {:.0%}, bar {:.0%})   mean rank {:.2f}/{}".format(
              g["gap_closed"], g["top1_rate"], g["chance_rate"], 2.0 / k,
              g["mean_rank"], k))


def report_decide(path, n_trials, k):
    print("gate 9: does the prediction change which action is taken?")
    print("  training log: {}".format(path))
    g9 = gate9_decide(n_trials, path, k=k)
    if g9.get("why"):
        print("\nGATE 9  {}\n  {}".format(_line(False), g9["why"]))
        return 1
    print("  model: {} washes replayed {} times (as deployed)".format(
        g9["train_n"], g9["epochs"]))
    print("\nGATE 9  DECISION  {}".format(_line(g9.get("pass"))))
    _decide_block("MIXED  colour and alpha vary   -- can it choose at all",
                  g9["mixed"], k)
    _decide_block("FIXED  one colour, strength varies -- what `consider` asks",
                  g9["fixed"], k)
    print("\n  analytic is the blend rule hand-written: the ceiling, not a bar.")
    print("\nVERDICT: {}".format(
        "prediction changes the action" if g9.get("pass")
        else "prediction does NOT yet change the action"))
    return 0 if g9.get("pass") else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--drill", type=int, default=0,
                    help="lay real washes across N sandbox canvases first")
    ap.add_argument("--log", default=None, help="which sensorimotor.jsonl to grade")
    ap.add_argument("--decide", type=int, default=0,
                    help="gate 9: run N decision trials with a frozen model")
    ap.add_argument("--candidates", type=int, default=6,
                    help="how many candidate washes per decision trial")
    ap.add_argument("--attention", action="store_true",
                    help="gate 10: does any pre-action signal predict error "
                         "well enough to spend a costly look on?")
    ap.add_argument("--consolidate", action="store_true",
                    help="replay the log and refit the live model (the slow "
                         "half of learning; belongs in rest)")
    a = ap.parse_args(argv)

    path = a.log
    if a.drill:
        n = drill(a.drill)
        print("drill: {} wash(es) across {} canvas(es) -> {}\n".format(
            n, a.drill, DRILL_DIR))
        path = path or os.path.join(DRILL_DIR, "sensorimotor.jsonl")
    path = path or os.path.join(_ROOT, "astra_workspace", "brush",
                                "sensorimotor.jsonl")
    if a.attention:
        return report_attention(path)
    if a.consolidate:
        bp._LOG = path
        bp._DIR = os.path.dirname(path)
        bp._MODEL = os.path.join(bp._DIR, "predictor.joblib")
        bp._LOCK = os.path.join(bp._DIR, "predictor.lock")
        ok, info = bp.consolidate()
        print("consolidate: {}".format(
            "replayed {} wash(es) {} times".format(info.get("samples"),
                                                   info.get("epochs"))
            if ok else "did not run -- {}".format(info.get("reason"))))
        return 0 if ok else 1
    if a.decide:
        return report_decide(path, a.decide, a.candidates)
    return report(path)


if __name__ == "__main__":
    sys.exit(main())
