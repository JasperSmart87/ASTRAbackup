/**
 * astra_gait_probe.mjs — quantitative gait analysis for the vessel.
 *
 * Animation quality is not reliably judgeable by eye. Foot skate of 3 cm per
 * step reads as "she looks a bit floaty" and nothing more precise, and by the
 * time it is obvious it is 15 cm. This module steps the REAL pipeline through
 * `__astraVessel.lab` at a fixed dt, samples world-space bone positions, and
 * reports the numbers a gait lab would report.
 *
 * Reference values are from clinical gait analysis (Perry, *Gait Analysis:
 * Normal and Pathological Function*) normalised to stature, so they hold for
 * a 1.47 m avatar as well as a 1.7 m adult:
 *
 *   duty factor (stance fraction)   0.60-0.62 at comfortable walking speed
 *   step length                     ~0.41 x stature
 *   cadence                         ~1.9 steps/s at 1.4 m/s, scales with speed
 *   peak swing-foot clearance       ~0.02 x stature  (toe), the foot barely skims
 *   vertical COM excursion          ~0.03 x stature, peaks twice per stride
 *   stance-foot slip                0 by definition — the foot is on the ground
 *
 * Usage (from the console or a driver script):
 *   import { runGaitProbe } from "/static/js/astra_gait_probe.mjs";
 *   await runGaitProbe({ seconds: 8 });
 */

const DT = 1 / 60;

const mean = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : 0);
const round = (x, n = 4) => (x == null || !isFinite(x) ? null : +x.toFixed(n));

function stats(a) {
  if (!a.length) return null;
  const m = mean(a);
  const sd = Math.sqrt(mean(a.map((x) => (x - m) * (x - m))));
  return { min: round(Math.min(...a)), max: round(Math.max(...a)), mean: round(m), sd: round(sd) };
}

/**
 * Walk her in a straight line and record every frame.
 *
 * The route matters: a probe that includes the turn at the end of the room
 * mixes turning mechanics into the straight-line numbers and the L/R symmetry
 * figure becomes meaningless. `settle` frames are discarded and the run stops
 * before she needs to turn.
 */
export function captureStraightWalk(vessel, opts = {}) {
  const seconds = opts.seconds ?? 8;
  const settle = opts.settle ?? 3;
  const pose = opts.pose ?? "walk";
  const from = opts.from ?? { x: 0, z: 4.2 };
  const to = opts.to ?? { x: 0, z: -4.2 };

  const lab = vessel.lab;
  lab.drive(true);
  vessel.setFollow(false);
  vessel.setPose(pose);

  // Face the target before the first frame, so "start" and "turn" do not
  // contaminate the sample with a pivot.
  const yaw = Math.atan2(to.x - from.x, to.z - from.z);
  vessel.loco.pos.x = from.x;
  vessel.loco.pos.z = from.z;
  vessel.loco.yaw = yaw;
  vessel.goTo(to.x, to.z);

  for (let i = 0; i < Math.round(settle / DT); i++) lab.step(DT);

  const frames = [];
  const n = Math.round(seconds / DT);
  for (let i = 0; i < n; i++) {
    lab.step(DT);
    frames.push(lab.sample());
  }
  return frames.filter((f) => f.loco.state === "walk");
}

/**
 * Turn a frame series into gait metrics.
 *
 * @param frames  from captureStraightWalk
 * @param ctx     { floorY, stature } — floorY is the ankle's rest height
 *                (the model's sole thickness), stature her total height.
 */
export function analyseGait(frames, ctx) {
  if (frames.length < 30) return { error: "not enough steady-state frames", frames: frames.length };
  const floorY = ctx.floorY;
  const stature = ctx.stature || 1.6;
  const by = (f, k, i) => {
    const value = f.bones[k]?.[i];
    return Number.isFinite(value) ? value : null;
  };

  // --- contact detection ------------------------------------------------
  // A foot is in contact when its ankle is within `band` of rest height AND
  // it is not moving vertically much. Height alone flags the frames either
  // side of touchdown, which is exactly where the fast horizontal motion is,
  // so slip would be overstated.
  const band = 0.025;
  function contacts(k) {
    const c = [];
    for (let i = 0; i < frames.length; i++) {
      const y = by(frames[i], k, 1);
      const yPrev = i > 0 ? by(frames[i - 1], k, 1) : y;
      const vy = y != null && yPrev != null ? Math.abs(y - yPrev) / DT : null;
      c.push(vy != null && y < floorY + band && vy < 0.25);
    }
    return c;
  }

  function footMetrics(k) {
    const c = contacts(k);
    // slip: horizontal travel between two consecutive contact frames
    const slips = [];
    for (let i = 1; i < frames.length; i++) {
      if (!c[i] || !c[i - 1]) continue;
      const a = frames[i - 1].bones[k];
      const b = frames[i].bones[k];
      if (!a || !b) continue;
      slips.push(Math.hypot(b[0] - a[0], b[2] - a[2]) / DT);
    }
    // stance/swing segmentation + per-plant position
    const plants = [];
    let run = null;
    for (let i = 0; i < frames.length; i++) {
      if (c[i]) {
        if (!run) run = { i0: i, sx: 0, sz: 0, n: 0 };
        const b = frames[i].bones[k];
        if (b) { run.sx += b[0]; run.sz += b[2]; run.n++; }
      } else if (run) {
        run.i1 = i;
        if (run.n) plants.push({ x: run.sx / run.n, z: run.sz / run.n, frames: run.i1 - run.i0, i0: run.i0 });
        run = null;
      }
    }
    const strides = [];
    for (let i = 1; i < plants.length; i++) {
      strides.push(Math.hypot(plants[i].x - plants[i - 1].x, plants[i].z - plants[i - 1].z));
    }
    const cycleFrames = [];
    for (let i = 1; i < plants.length; i++) cycleFrames.push(plants[i].i0 - plants[i - 1].i0);

    const ankleY = frames.map((f) => by(f, k, 1)).filter((y) => y != null);
    const toeKey = k.replace("Foot", "Toe");
    const toeY = frames.map((f) => by(f, toeKey, 1)).filter((y) => y != null);

    const stanceFrac = c.filter(Boolean).length / c.length;
    return {
      dutyFactor: round(stanceFrac, 3),
      strideLength: strides.length ? round(mean(strides), 3) : null,
      strideSpread: strides.length > 1 ? round(Math.max(...strides) - Math.min(...strides), 3) : null,
      cycleSeconds: cycleFrames.length ? round(mean(cycleFrames) * DT, 3) : null,
      stanceSlipMS: stats(slips),
      peakAnkleClearance: ankleY.length ? round(Math.max(...ankleY) - floorY, 3) : null,
      peakToeClearance: toeY.length ? round(Math.max(...toeY) - floorY, 3) : null,
      groundPenetration: toeY.length ? round(Math.min(0, Math.min(...toeY)), 4) : null,
      plants: plants.length,
    };
  }

  const L = footMetrics("leftFoot");
  const R = footMetrics("rightFoot");

  // --- body ------------------------------------------------------------
  const hipsY = frames.map((f) => by(f, "hips", 1)).filter((y) => y != null);
  const headY = frames.map((f) => by(f, "head", 1)).filter((y) => y != null);
  const speed = frames.map((f) => f.loco.speed);
  const meanSpeed = mean(speed);

  // lateral head sway measured perpendicular to travel
  const yaw = mean(frames.map((f) => f.loco.yaw));
  const rx = Math.cos(yaw), rz = -Math.sin(yaw);
  const headLat = frames.map((f) => {
    const h = f.bones.head, l = f.loco;
    if (!h || ![h[0], h[2], l.x, l.z, rx, rz].every(Number.isFinite)) return null;
    return (h[0] - l.x) * rx + (h[2] - l.z) * rz;
  }).filter(value => value != null);

  // smoothness: per-frame vertical acceleration of the hips (jerk proxy)
  const hipAcc = [];
  for (let i = 2; i < hipsY.length; i++) {
    hipAcc.push(Math.abs((hipsY[i] - 2 * hipsY[i - 1] + hipsY[i - 2]) / (DT * DT)));
  }

  const cadence = L.cycleSeconds ? 2 / L.cycleSeconds : null;
  const comExcursion = hipsY.length ? Math.max(...hipsY) - Math.min(...hipsY) : null;

  // --- verdicts ---------------------------------------------------------
  // Each entry: [name, measured, ideal, tolerance, unit]
  const checks = [];
  const check = (name, got, want, tol, unit, note) => {
    checks.push({
      name, got: round(got, 3), want, unit,
      ok: Number.isFinite(got) && Math.abs(got - want) <= tol,
      note: note || "",
    });
  };
  const slipL = L.stanceSlipMS ? L.stanceSlipMS.mean : null;
  const slipR = R.stanceSlipMS ? R.stanceSlipMS.mean : null;
  check("stance slip L", slipL, 0, 0.05, "m/s", "planted foot must not move");
  check("stance slip R", slipR, 0, 0.05, "m/s", "planted foot must not move");
  check("duty factor L", L.dutyFactor, 0.61, 0.07, "", "stance fraction of cycle");
  check("duty factor R", R.dutyFactor, 0.61, 0.07, "", "stance fraction of cycle");
  const both = (left, right, combine) => Number.isFinite(left) && Number.isFinite(right)
    ? combine(left, right) : null;
  check("toe clearance", both(L.peakToeClearance, R.peakToeClearance, Math.max),
        0.02 * stature, 0.025 * stature, "m", "swing foot skims the floor");
  check("ground penetration", both(L.groundPenetration, R.groundPenetration, Math.min),
        0, 0.003, "m", "nothing below the floor plane");
  check("COM excursion", comExcursion, 0.03 * stature, 0.018 * stature, "m", "vertical bob per stride");
  check("stride symmetry", both(L.strideLength, R.strideLength, (left, right) => Math.abs(left - right)),
        0, 0.06, "m", "left and right stride must match");
  if (L.strideLength && meanSpeed && L.cycleSeconds) {
    // A stride must equal the ground actually covered in one cycle, or she skates.
    check("stride vs travel", L.strideLength, meanSpeed * L.cycleSeconds, 0.06, "m",
          "stride length must equal distance per cycle");
  }
  check("head lateral sway", stats(headLat) ? stats(headLat).sd : null, 0.012, 0.015, "m",
        "head is the most stabilised segment");

  const failed = checks.filter((c) => !c.ok);
  return {
    frames: frames.length,
    seconds: round(frames.length * DT, 2),
    meanSpeed: round(meanSpeed, 3),
    cadenceStepsPerSec: round(cadence, 3),
    stature: round(stature, 3),
    floorY: round(floorY, 4),
    left: L,
    right: R,
    comExcursion: round(comExcursion, 4),
    headLateralSway: stats(headLat),
    hipVerticalAccel: stats(hipAcc),
    checks,
    passed: checks.length - failed.length,
    total: checks.length,
    failed: failed.map((c) => `${c.name}: got ${c.got}${c.unit} want ~${round(c.want, 3)}${c.unit}`),
  };
}

/** Convenience: capture + analyse against the live vessel. */
export function runGaitProbe(opts = {}) {
  const vessel = window.__astraVessel;
  if (!vessel || !vessel.lab) throw new Error("vessel lab not available — load /vessel?lab=1");
  const driver = vessel.vrm();
  if (!driver) throw new Error("gait probe needs the VRM model");
  const frames = captureStraightWalk(vessel, opts);
  const head = frames.length ? frames[0].bones.head : null;
  return analyseGait(frames, {
    floorY: driver.rig.ankleRestY,
    stature: head ? head[1] + 0.12 : 1.6, // head bone sits ~12 cm below the crown
  });
}

if (typeof window !== "undefined") {
  window.__gaitProbe = { runGaitProbe, captureStraightWalk, analyseGait };
}
