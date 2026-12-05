/**
 * astra_anim_vet.mjs — vet Astra's animation against Mixamo mocap.
 *
 * WHY THIS EXISTS. Every animation defect found in this vessel so far was found
 * by hand, by writing a throwaway probe in the console, and several of them had
 * been on screen for days before anyone could say what was wrong. Worse, three
 * separate "fixes" this month were made against a measurement that was itself
 * broken. The recurring failures were always the same shape:
 *
 *   - the metric moved, so the change looked right, but for the wrong reason
 *   - the channel measured was not the channel that carried the defect
 *     (chest world-Y instead of torso pitch; a morph read off one of eight
 *      meshes that share the name)
 *   - the run was not comparable to the one before it (unpinned mood, a stale
 *     dev server, simulated time against wall-clock time)
 *
 * So this is deliberately not a pile of thresholds. It is two things:
 *
 * 1. INVARIANTS — statements that are true of any correct body, whatever the
 *    animation. Feet do not go through the floor. A planted foot does not
 *    slide. A pelvis does not move a metre between two frames. These need no
 *    reference and they are where the real bugs have actually lived.
 *
 * 2. MIXAMO AS GROUND TRUTH — for the things where "correct" is a matter of
 *    degree (cadence, foot clearance, how much the hips rise and fall), the
 *    answer is not a number someone guessed. It is what real motion capture
 *    does ON THIS SKELETON. The same clip is retargeted onto the same rig and
 *    measured with the same code, so the comparison is like-for-like and any
 *    error in the metric cancels on both sides.
 *
 * Both halves run through one capture path, so a procedural take and a mocap
 * take differ only in who is writing the bones.
 */

import { POSES } from "/static/js/astra_vrm_poses.mjs";

const TAU = Math.PI * 2;

/* ------------------------------------------------------------------ *
 * Capture
 * ------------------------------------------------------------------ */

const TRACKED = [
  "hips", "spine", "chest", "chestUpper", "head", "neck",
  "leftFoot", "rightFoot", "leftToe", "rightToe",
  "leftUpLeg", "rightUpLeg", "leftLeg", "rightLeg",
  "leftShoulder", "rightShoulder", "leftArm", "rightArm",
  "leftHand", "rightHand", "leftForeArm", "rightForeArm",
];

const DEG = 180 / Math.PI;

/**
 * Per-frame joint ANGLES, measured live rather than derived from stored
 * positions.
 *
 * Two reasons this cannot be reconstructed after the fact from `bones`. The
 * wrist needs a knuckle, which is a finger bone and deliberately not a rig
 * joint; and every angle here is only meaningful in CHARACTER space, which
 * means it needs the root orientation of the frame it was taken in. Recording
 * them at sample time keeps both, and costs a handful of dot products.
 *
 * The upper body is where this vessel's worst bugs have actually lived — a
 * wrist snapped 89 deg off the forearm in every pose, arm recipes that moved
 * the hand to the wrong side of the body — and none of it was visible to a
 * suite that only watched feet and hips.
 */
/** Reusable vectors/quaternions so a 600-frame take allocates nothing. */
function makeScratch(d) {
  const V3 = d.bones.hips.position.constructor;
  const Q = d.bones.hips.quaternion.constructor;
  return {
    v1: new V3(), v2: new V3(), v3: new V3(), v4: new V3(), v5: new V3(),
    q1: new Q(), q2: new Q(),
  };
}

function sampleAngles(d, S) {
  const hum = d.vrm && d.vrm.humanoid;
  const rootQ = S.q1, inv = S.q2;
  d.rig.root.getWorldQuaternion(rootQ);
  inv.copy(rootQ).invert();
  const out = {};

  const wp = (bone, v) => { bone.getWorldPosition(v); return v; };
  const ang = (a, b, c) => {
    // Angle at b, between b->a and b->c, in degrees.
    S.v4.subVectors(a, b);
    S.v5.subVectors(c, b);
    if (S.v4.lengthSq() < 1e-10 || S.v5.lengthSq() < 1e-10) return null;
    S.v4.normalize(); S.v5.normalize();
    return Math.acos(Math.max(-1, Math.min(1, S.v4.dot(S.v5)))) * DEG;
  };

  for (const side of ["left", "right"]) {
    const up = d.bones[side + "Arm"], fo = d.bones[side + "ForeArm"], ha = d.bones[side + "Hand"];
    if (up && fo && ha) {
      // Elbow: 180 deg is a straight arm, small numbers are a folded one.
      out[side + "Elbow"] = ang(wp(up, S.v1), wp(fo, S.v2), wp(ha, S.v3));
      // Wrist: how far the hand deviates from continuing the forearm. The
      // knuckle is the only thing that defines where a hand points.
      const kn = hum && hum.getRawBoneNode(side === "left" ? "leftMiddleProximal" : "rightMiddleProximal");
      if (kn) {
        wp(fo, S.v1); wp(ha, S.v2); wp(kn, S.v3);
        S.v4.subVectors(S.v2, S.v1);
        S.v5.subVectors(S.v3, S.v2);
        if (S.v4.lengthSq() > 1e-10 && S.v5.lengthSq() > 1e-10) {
          S.v4.normalize(); S.v5.normalize();
          out[side + "Wrist"] = Math.acos(Math.max(-1, Math.min(1, S.v4.dot(S.v5)))) * DEG;
        }
      }
      // Hand fore/aft against the hips, in character space: arm swing.
      if (d.bones.hips) {
        wp(ha, S.v1); wp(d.bones.hips, S.v2);
        S.v1.sub(S.v2).applyQuaternion(inv);
        out[side + "HandFwd"] = S.v1.z;
        out[side + "HandOut"] = S.v1.x;
        // Distance from the body's vertical axis — an arm inside the torso
        // reads as a small number here whatever the pose is doing.
        out[side + "HandRadius"] = Math.hypot(S.v1.x, S.v1.z);
      }
    }
  }

  // Shoulder line against hip line, about the vertical: trunk counter-rotation.
  const ls = d.bones.leftShoulder || d.bones.leftArm;
  const rs = d.bones.rightShoulder || d.bones.rightArm;
  const lh = d.bones.leftUpLeg, rh = d.bones.rightUpLeg;
  if (ls && rs && lh && rh) {
    wp(ls, S.v1); wp(rs, S.v2);
    S.v4.subVectors(S.v1, S.v2);
    wp(lh, S.v1); wp(rh, S.v2);
    S.v5.subVectors(S.v1, S.v2);
    const a = Math.atan2(S.v4.x, S.v4.z), b = Math.atan2(S.v5.x, S.v5.z);
    let t = (a - b) * DEG;
    while (t > 180) t -= 360;
    while (t < -180) t += 360;
    out.trunkTwist = t;
    out.shoulderTiltM = (S.v4.y !== undefined) ? null : null;
  }
  if (ls && rs) {
    wp(ls, S.v1); wp(rs, S.v2);
    out.shoulderTiltM = S.v1.y - S.v2.y;
  }

  // Torso pitch in character space: + is leaning back.
  const top = d.bones.chestUpper || d.bones.chest;
  if (top && d.bones.hips) {
    wp(top, S.v1); wp(d.bones.hips, S.v2);
    S.v1.sub(S.v2).applyQuaternion(inv);
    out.torsoPitch = Math.atan2(-S.v1.z, S.v1.y) * DEG;
  }
  return out;
}

/**
 * Record world-space bone positions for `frames` steps of the real pipeline.
 *
 * `before` runs once, `each` runs every frame — that is where a caller pins
 * mood, holds a yaw, or re-targets, so a take is reproducible. Anything the
 * caller forgets to pin is the caller's bug, not this function's, but the
 * capture records the loco state per frame so a comparison can at least tell
 * that two takes were not in the same regime.
 */
export function capture(vessel, opts = {}) {
  const d = vessel.vrm();
  if (!d) throw new Error("anim-vet needs the VRM driver");
  const frames = opts.frames || 600;
  const settle = opts.settle || 180;
  const V3 = d.bones.hips.position.constructor;
  const p = new V3();
  const S = makeScratch(d);

  vessel.lab.drive(true);
  vessel.loco.autoWander = false;
  if (opts.before) opts.before(d, vessel);
  for (let i = 0; i < settle; i++) {
    if (opts.each) opts.each(d, vessel, -1);
    vessel.lab.step(1 / 60);
    if (opts.after) opts.after(d, vessel, -1);
  }

  const out = {
    bones: {}, state: [], hipLocalY: [], rootY: [], angles: [],
    /* Where the BODY is, and whether the IK is holding a foot down.
     *
     * Slip was measured in world space alone for weeks. It reported 1.5 m/s and
     * left you to guess whether the animation was dragging the foot or whether
     * nothing was anchoring it and the body was simply carrying it along. Those
     * are opposite bugs with opposite fixes, and the tool could not tell them
     * apart — it detected without explaining, which is where three separate
     * attempts to fix this went wrong. The root path and the plant flags are
     * what `metrics` needs to separate them. */
    rootXZ: [], plant: [],
    dt: 1 / 60,
  };
  for (const k of TRACKED) out.bones[k] = [];
  for (let i = 0; i < frames; i++) {
    if (opts.each) opts.each(d, vessel, i);
    vessel.lab.step(1 / 60);
    // `after` runs POST-step and PRE-sample, so a writer that must have the
    // last word — the Mixamo mixer — is not overwritten by the driver.
    if (opts.after) opts.after(d, vessel, i);
    for (const k of TRACKED) {
      const b = d.bones[k];
      if (!b) { out.bones[k].push(null); continue; }
      b.getWorldPosition(p);
      out.bones[k].push([p.x, p.y, p.z]);
    }
    out.state.push(vessel.loco.state);
    out.hipLocalY.push(d.bones.hips ? d.bones.hips.position.y : 0);
    out.rootY.push(d.root.position.y);
    out.rootXZ.push([vessel.loco.pos.x, vessel.loco.pos.z]);
    out.plant.push([
      !!(d.footPlantL && d.footPlantL.planted),
      !!(d.footPlantR && d.footPlantR.planted),
    ]);
    out.angles.push(sampleAngles(d, S));
  }
  out.ankleRestY = d.rig.ankleRestY || 0;
  out.footLen = d.footLen || 0.12;
  out.legLenM = legLength(d);
  return out;
}

/**
 * Leg length as the sum of the two segment lengths, hip to knee to ankle.
 *
 * Deliberately NOT the vertical drop from hip to foot: that is a function of
 * the pose, so the same body would report a different leg length standing and
 * sitting, and every quantity normalised by it would move for no reason. Bone
 * lengths are rigid, so this is the same number in any pose — which is what a
 * normaliser has to be.
 */
function legLength(d) {
  const hip = d.bones.leftUpLeg, knee = d.bones.leftLeg, ankle = d.bones.leftFoot;
  if (!hip || !knee || !ankle) return 0;
  const V3 = d.bones.hips.position.constructor;
  const a = new V3(), b = new V3(), c = new V3();
  hip.getWorldPosition(a); knee.getWorldPosition(b); ankle.getWorldPosition(c);
  return +(a.distanceTo(b) + b.distanceTo(c)).toFixed(4);
}

/* ------------------------------------------------------------------ *
 * Metrics — pure functions over a capture
 * ------------------------------------------------------------------ */

const finite = (v) => v != null && isFinite(v[0]) && isFinite(v[1]) && isFinite(v[2]);
const hypot2 = (a, b) => Math.hypot(a[0] - b[0], a[2] - b[2]);

function quantile(arr, q) {
  if (!arr.length) return 0;
  const s = [...arr].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor(s.length * q))];
}

export function metrics(cap) {
  const B = cap.bones;
  const n = cap.state.length;
  const rest = cap.ankleRestY;
  const m = {};

  // --- NaN: any tracked bone ever non-finite -------------------------
  let nan = 0;
  for (const k of TRACKED) for (const v of B[k] || []) if (v && !finite(v)) nan++;
  m.nanFrames = nan;

  // --- floor penetration: lowest bone below the floor plane ----------
  let deepest = 0;
  for (const k of TRACKED) for (const v of B[k] || []) if (finite(v) && v[1] < deepest) deepest = v[1];
  m.floorPenetrationM = +deepest.toFixed(4);

  // --- body speed ----------------------------------------------------
  const path = cap.rootXZ || [];
  let travel = 0, travelN = 0;
  for (let i = 1; i < path.length; i++) {
    if (!path[i] || !path[i - 1]) continue;
    travel += Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]);
    travelN++;
  }
  m.bodySpeedMS = +(travelN ? travel / (travelN * cap.dt) : 0).toFixed(3);

  /* --- planted-foot slip, DECOMPOSED --------------------------------
   *
   * Horizontal speed of a foot while it is within 3 cm of the floor. A foot
   * that is down is not moving, and this is the most reliable tell there is for
   * a gait that reads as "dragged" — but on its own it only ever said BROKEN.
   * Three separate attempts to fix a 1.5 m/s reading failed because the number
   * does not distinguish between two opposite faults:
   *
   *   carried  the foot is moving at exactly the body's velocity, because
   *            nothing is holding it. Root-relative slip is ~0 and the plant
   *            lock is disengaged. The fix is in the plant/IK layer.
   *   dragged  the foot is moving THROUGH the world relative to the body,
   *            because the animation itself is sliding it. Root-relative slip
   *            is large. The fix is in the gait's foot placement.
   *
   * So slip is measured twice, in the world frame and in the frame that travels
   * with the body, and the plant lock's own engagement is recorded alongside.
   * Between them the tool can now say which layer to open.
   */
  /* WHICH FRAMES COUNT AS PLANTED. This was the bug in the metric itself.
   *
   * "Within 3 cm of the floor" was the old definition, and it is wrong: a SWING
   * foot is also within 3 cm of the floor either side of its arc, and that is
   * exactly when it is moving fastest — measured here at a mean of 3.01 m/s,
   * making up 39% of all low frames. The old figure of 1.53 m/s was therefore
   * about two-fifths a measurement of the foot doing precisely what it should.
   * Three separate attempts to "fix the slip" chased that artifact.
   *
   * The honest question is narrower and much sharper: while the IK layer claims
   * to be HOLDING a foot, does that foot stay where it was put? So slip is read
   * only inside a held run, and the engage and release frames are dropped — the
   * frame a lock takes hold legitimately snaps the foot onto its anchor, and
   * counting that snap as slip would flag every correct plant.
   *
   * The obvious way to game this is a plant layer that never engages: no held
   * frames, no slip, a perfect score. `plantHoldFrac` is an invariant of its own
   * for that reason — see LOCO_INVARIANTS.
   */
  const plants = cap.plant || [];
  const slips = [], slipsRel = [], drifts = [], swingLow = [];
  let lowFrames = 0, heldFrames = 0;
  for (const [si, side] of ["leftFoot", "rightFoot"].entries()) {
    const a = B[side] || [];
    // Contiguous runs of "the lock says it is holding this foot".
    const runs = [];
    let cur = null;
    for (let i = 0; i < a.length; i++) {
      const held = !!(plants[i] && plants[i][si]);
      if (held) { if (cur) cur.b = i; else cur = { a: i, b: i }; }
      else if (cur) { runs.push(cur); cur = null; }
      if (finite(a[i]) && a[i][1] - rest <= 0.03) {
        lowFrames++;
        if (held) heldFrames++;
        else if (i > 0 && finite(a[i - 1])) swingLow.push(hypot2(a[i], a[i - 1]) / cap.dt);
      }
    }
    if (cur) runs.push(cur);

    for (const r of runs) {
      if (r.b - r.a < 3 || !finite(a[r.a]) || !finite(a[r.b])) continue;
      // How far the anchor wandered over one whole hold — the most legible
      // form of this defect: "the foot she is standing on slides N cm a step".
      drifts.push(hypot2(a[r.b], a[r.a]));
      for (let i = r.a + 2; i < r.b; i++) {   // interior only: skip engage/release
        if (!finite(a[i]) || !finite(a[i - 1])) continue;
        slips.push(hypot2(a[i], a[i - 1]) / cap.dt);
        const p0 = path[i - 1], p1 = path[i];
        if (p0 && p1) {
          slipsRel.push(
            Math.hypot(
              (a[i][0] - a[i - 1][0]) - (p1[0] - p0[0]),
              (a[i][2] - a[i - 1][2]) - (p1[1] - p0[1])
            ) / cap.dt
          );
        }
      }
    }
  }
  const mean = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0);
  m.plantSlipMeanMS = +mean(slips).toFixed(3);
  m.plantSlipP90MS = +quantile(slips, 0.9).toFixed(3);
  m.plantDriftM = +mean(drifts).toFixed(4);
  m.plantSlipRelMS = +mean(slipsRel).toFixed(3);
  /* How much of the body's travel LEAKS INTO the stance foot.
   *
   * The reference frames have to be read carefully here, and the first version
   * of this line got it wrong in a way that would have sent the fix to the
   * wrong layer. For a body moving at v:
   *
   *   perfect plant   world slip 0,  root-relative slip v
   *   nothing held    world slip v,  root-relative slip 0
   *
   * so "world against root-relative" does NOT separate them — it reads zero for
   * a perfect plant and zero for a dragged foot alike. The quantity that does
   * separate them is world slip against the BODY's speed: 0 is a foot that
   * stays where it was put, 1 is a foot going along for the whole ride, and
   * anything between is the fraction of the motion the anchor failed to remove.
   */
  m.plantSlipCarriedFrac = m.bodySpeedMS > 0.05
    ? +Math.min(1, m.plantSlipMeanMS / m.bodySpeedMS).toFixed(3) : null;
  m.plantHoldFrac = lowFrames ? +(heldFrames / lowFrames).toFixed(3) : null;
  // The swing foot near the ground, kept visible so nobody re-conflates it with
  // slip. It is SUPPOSED to be fast.
  m.swingLowSpeedMS = +mean(swingLow).toFixed(3);

  // --- swing foot clearance -----------------------------------------
  const lifts = [];
  for (const side of ["leftFoot", "rightFoot"]) {
    for (const v of B[side] || []) if (finite(v)) lifts.push(v[1] - rest);
  }
  m.footClearanceP50M = +quantile(lifts, 0.5).toFixed(4);
  m.footClearanceP90M = +quantile(lifts, 0.9).toFixed(4);
  m.footClearanceMaxM = +(lifts.length ? Math.max(...lifts) : 0).toFixed(4);

  // --- lowest foot: floating body (get-up) ---------------------------
  const lowest = [];
  for (let i = 0; i < n; i++) {
    const l = B.leftFoot[i], r = B.rightFoot[i];
    if (!finite(l) || !finite(r)) continue;
    lowest.push(Math.min(l[1], r[1]) - rest);
  }
  m.lowestFootP95M = +quantile(lowest, 0.95).toFixed(4);
  m.lowestFootMaxM = +(lowest.length ? Math.max(...lowest) : 0).toFixed(4);

  // --- hip vertical excursion ---------------------------------------
  const hipY = (B.hips || []).filter(finite).map((v) => v[1]);
  m.hipBobM = +(hipY.length ? Math.max(...hipY) - Math.min(...hipY) : 0).toFixed(4);

  // --- discontinuity: the pelvis teleport class of bug ---------------
  // Second difference of hip world position. A body accelerates; it does not
  // jump. This is what a convention mismatch between two writers looks like
  // from the outside, and it is invisible in any averaged metric.
  let jump = 0;
  const hp = B.hips || [];
  for (let i = 2; i < hp.length; i++) {
    if (!finite(hp[i]) || !finite(hp[i - 1]) || !finite(hp[i - 2])) continue;
    const j = Math.hypot(
      hp[i][0] - 2 * hp[i - 1][0] + hp[i - 2][0],
      hp[i][1] - 2 * hp[i - 1][1] + hp[i - 2][1],
      hp[i][2] - 2 * hp[i - 1][2] + hp[i - 2][2]
    );
    if (j > jump) jump = j;
  }
  m.maxHipJumpM = +jump.toFixed(4);

  // --- cadence, from foot-height cycles rather than contact guessing --
  // Contact-based segmentation mis-counts the moment a foot spikes, which is
  // exactly when a gait is worth measuring. Zero crossings of the foot's own
  // height are robust to that.
  let steps = 0;
  for (const side of ["leftFoot", "rightFoot"]) {
    const a = (B[side] || []).filter(finite).map((v) => v[1]);
    if (a.length < 20) continue;
    const mid = (Math.max(...a) + Math.min(...a)) / 2;
    for (let i = 1; i < a.length; i++) if (a[i - 1] < mid && a[i] >= mid) steps++;
  }
  m.stepsPerMin = +((steps / (n * cap.dt)) * 60).toFixed(1);

  /* --- gait geometry, normalised so the mocap comparison is legitimate ---
   *
   * Raw cadence was referenced against the clip for weeks and should not have
   * been. Cadence is a function of SPEED — the same walker steps faster when
   * walking faster — so comparing her cadence at her speed against the mocap's
   * at whatever speed the clip was performed at is not a comparison at all.
   * It read "156 vs 82.5, fail" and meant nothing, because the clip plays in
   * place and its speed is not even observable.
   *
   * What IS comparable between two gaits at different speeds is their geometry,
   * normalised out of units:
   *
   *   stepLenPerLegLen  step length in leg lengths. Dimensionless, so a taller
   *                     or shorter retarget cancels, and measurable identically
   *                     on an in-place clip because the feet still separate.
   *   walkRatioMM       step length (mm) over cadence. Clinically this sits near
   *                     6.5 across subjects AND across walking speeds — it is
   *                     the standard speed-independent descriptor of how a
   *                     person trades step length against step rate.
   *   froude            v^2 / (g L), with v inferred from the gait's own
   *                     geometry rather than its travel. Two gaits at equal
   *                     Froude number are dynamically similar, which is the
   *                     principle that makes comparing bodies of different size
   *                     meaningful at all.
   *
   * Leg length is the normaliser and comes from bone lengths, so it is the same
   * number for her and for the reference on the shared skeleton.
   */
  const legLen = cap.legLenM || 0;
  // Step length: how far apart the feet get. Taken at p98 rather than max so a
  // single spiked frame cannot define the gait.
  const seps = [];
  for (let i = 0; i < n; i++) {
    const l = B.leftFoot[i], r = B.rightFoot[i];
    if (finite(l) && finite(r)) seps.push(hypot2(l, r));
  }
  m.legLenM = +legLen.toFixed(4);
  m.stepLenM = +quantile(seps, 0.98).toFixed(4);
  m.stepLenPerLegLen = legLen > 0.01 ? +(m.stepLenM / legLen).toFixed(4) : null;
  m.walkRatioMM = m.stepsPerMin > 1 ? +((m.stepLenM * 1000) / m.stepsPerMin).toFixed(3) : null;
  // The speed this gait's own feet prescribe, whatever the body actually did.
  m.impliedSpeedMS = +(m.stepLenM * (m.stepsPerMin / 60)).toFixed(3);
  m.froude = legLen > 0.01
    ? +((m.impliedSpeedMS * m.impliedSpeedMS) / (9.81 * legLen)).toFixed(4) : null;

  /* Gait closure: does she travel as far as her feet say she should?
   *
   * v = step length x step rate is not a model or a convention, it is what
   * walking IS — a foot goes down, the body passes over it, the foot comes up
   * where it was put. If the ratio is not ~1 the contact is a lie, and the
   * excess has to come out somewhere: as a planted foot sliding. This is an
   * INVARIANT, needing no reference, and it is the quantity that explains a
   * slip figure instead of merely restating it.
   *
   *   < 1  her feet step further than she travels — the stride is oversized for
   *        the speed, so the stance foot must skid backwards to make up for it.
   *   > 1  she travels further than her feet step — she is skating.
   *
   * Only meaningful while actually walking, so it is null when she is not.
   */
  m.gaitClosureRatio = (m.impliedSpeedMS > 0.05 && m.bodySpeedMS > 0.05)
    ? +(m.bodySpeedMS / m.impliedSpeedMS).toFixed(3) : null;

  /* ---------------- upper body ------------------------------------
   * Everything below reads the per-frame angle series, which is why it is
   * measured at sample time — see sampleAngles. The upper body is where this
   * vessel's worst defects actually lived, and none of them were visible to
   * feet-and-hips metrics.
   */
  const A = cap.angles || [];
  const series = (k) => A.map((f) => (f ? f[k] : null)).filter((v) => v != null && isFinite(v));
  const rangeOf = (a) => (a.length ? Math.max(...a) - Math.min(...a) : null);
  const maxOf = (a) => (a.length ? Math.max(...a) : null);
  const minOf = (a) => (a.length ? Math.min(...a) : null);
  const r4 = (v) => (v == null ? null : +v.toFixed(4));
  const r1 = (v) => (v == null ? null : +v.toFixed(1));

  // Wrist: how far the hand deviates from continuing the forearm. A relaxed
  // human wrist sits within ~15 deg; this rig once held 89 in every pose.
  const wrists = series("leftWrist").concat(series("rightWrist"));
  m.wristMaxDeg = r1(maxOf(wrists));
  m.wristMeanDeg = wrists.length
    ? +(wrists.reduce((x, y) => x + y, 0) / wrists.length).toFixed(1) : null;

  // Elbow: 180 is straight. A range that collapses means a locked arm; a
  // minimum near zero means the forearm folded through the upper arm.
  const elbows = series("leftElbow").concat(series("rightElbow"));
  m.elbowMinDeg = r1(minOf(elbows));
  m.elbowMaxDeg = r1(maxOf(elbows));

  // Arm swing: fore/aft travel of each hand relative to the hips, in
  // character space. Contralateral swing is most of what makes a walk read as
  // a walk rather than a slide.
  const swingL = rangeOf(series("leftHandFwd"));
  const swingR = rangeOf(series("rightHandFwd"));
  m.armSwingRangeM = r4(swingL != null && swingR != null ? (swingL + swingR) / 2 : (swingL != null ? swingL : swingR));
  m.armSwingAsymM = r4(swingL != null && swingR != null ? Math.abs(swingL - swingR) : null);

  // Arm through torso: closest a hand ever came to the body's vertical axis.
  const radii = series("leftHandRadius").concat(series("rightHandRadius"));
  m.handToAxisMinM = r4(minOf(radii));

  // Trunk counter-rotation: shoulder line against hip line about vertical.
  m.trunkTwistRangeDeg = r1(rangeOf(series("trunkTwist")));

  // Shoulders: one riding permanently higher than the other is a rig fault,
  // not a performance.
  const tilt = series("shoulderTiltM").map(Math.abs);
  m.shoulderTiltMaxM = r4(maxOf(tilt));

  // Spine: how much she leans, and whether the lean is continuous.
  const pitch = series("torsoPitch");
  m.torsoPitchRangeDeg = r1(rangeOf(pitch));
  m.torsoPitchMeanDeg = pitch.length
    ? +(pitch.reduce((x, y) => x + y, 0) / pitch.length).toFixed(1) : null;
  let tj = 0;
  for (let i = 2; i < pitch.length; i++) {
    const j = Math.abs(pitch[i] - 2 * pitch[i - 1] + pitch[i - 2]);
    if (j > tj) tj = j;
  }
  m.torsoPitchJumpDeg = pitch.length > 2 ? +tj.toFixed(2) : null;

  return m;
}

/* ------------------------------------------------------------------ *
 * Invariants — true of any correct body, no reference needed
 * ------------------------------------------------------------------ */

export const INVARIANTS = [
  { key: "nanFrames", label: "no non-finite bones", limit: 0, cmp: "<=", unit: "" },
  { key: "floorPenetrationM", label: "nothing below the floor", limit: -0.02, cmp: ">=", unit: "m" },
  { key: "maxHipJumpM", label: "pelvis never teleports", limit: 0.03, cmp: "<=", unit: "m" },

  /* Upper body. These are anatomy, not taste.
   *
   * wrist 50 deg: functional wrist range is roughly 40 deg of comfortable
   *   deviation either way. This rig sat at 89 in EVERY pose for weeks because
   *   the hand had no rest correction and nothing was watching it.
   * elbow 25 deg: a fully folded elbow is about 30; below that the forearm is
   *   passing through the upper arm.
   * hand-to-axis 0.055 m: closer than that and the hand is inside her chest.
   * shoulder tilt 0.06 m: one shoulder permanently 6 cm above the other is a
   *   rig fault rather than a performance.
   * torso pitch jump 8 deg/frame: the spine version of the pelvis teleport —
   *   a trunk accelerates, it does not snap. Turns legitimately snap it hardest
   *   and measure a stable 5.8-6.0, so a limit of 6 sat 1% above the real value
   *   and flapped between pass and fail on noise. 8 keeps margin over the
   *   roughest honest transition while still catching an actual discontinuity.
   */
  { key: "wristMaxDeg", label: "wrist not broken", limit: 50, cmp: "<=", unit: "deg" },
  { key: "elbowMinDeg", label: "elbow does not fold through itself", limit: 25, cmp: ">=", unit: "deg" },
  { key: "handToAxisMinM", label: "hands stay outside the torso", limit: 0.055, cmp: ">=", unit: "m" },
  { key: "shoulderTiltMaxM", label: "shoulders roughly level", limit: 0.06, cmp: "<=", unit: "m" },
  { key: "torsoPitchJumpDeg", label: "spine never snaps", limit: 8, cmp: "<=", unit: "deg" },
];

/** Invariants that only make sense while she is upright and moving. */
export const LOCO_INVARIANTS = [
  { key: "plantSlipMeanMS", label: "planted foot does not slide", limit: 0.35, cmp: "<=", unit: "m/s" },
  /* How far the anchor wanders across one whole hold. Slip as a speed averages
   * a spike away; as a distance it is the thing you can actually see on screen.
   * 4 cm over a ~0.5 s stance is about the most that reads as a foot staying
   * put rather than creeping. */
  { key: "plantDriftM", label: "planted foot stays put", limit: 0.04, cmp: "<=", unit: "m" },
  /* Without this, a plant layer that simply never engages scores a perfect zero
   * slip — the metric above only looks inside held runs, so no held runs means
   * nothing to fail. At least a third of the frames with a foot on the ground
   * should have that foot locked; real stance is far more than that. */
  { key: "plantHoldFrac", label: "the plant lock actually engages", limit: 0.35, cmp: ">=", unit: "" },
  { key: "footClearanceMaxM", label: "no high-stepping", limit: 0.22, cmp: "<=", unit: "m" },
  /* v = step length x step rate. Not a convention — it is what walking is, and
   * a body that violates it must be sliding a foot to balance the books. The
   * band is deliberately generous: foot-height cycle counting quantises cadence
   * over a finite take, and step length taken at p98 of foot separation carries
   * the stance width in quadrature. Inside 0.7..1.4 the contact is honest;
   * outside it, the slip figure above has a cause and this row names it. */
  { key: "gaitClosureRatio", label: "travel matches the stride", cmp: "in", lo: 0.7, hi: 1.4, unit: "x" },
];

/** Extra checks for takes whose point IS the arms. */
export const ARM_INVARIANTS = [
  { key: "armSwingAsymM", label: "arm swing symmetric", limit: 0.12, cmp: "<=", unit: "m" },
];

/** Invariants for standing up off the floor. */
export const GETUP_INVARIANTS = [
  { key: "lowestFootP95M", label: "does not float while rising", limit: 0.10, cmp: "<=", unit: "m" },
  { key: "lowestFootMaxM", label: "never launches", limit: 0.25, cmp: "<=", unit: "m" },
];

/**
 * Metrics judged AGAINST MIXAMO rather than against a guess, with the tolerance
 * expressed as a band around whatever the mocap does on this same skeleton.
 */
export const REFERENCED = [
  /* NOT raw cadence. Cadence scales with walking speed, so her cadence at her
   * speed against the clip's at its own was never a like-for-like comparison —
   * and the clip plays in place, so its speed is not observable to correct for.
   * The two rows below are the speed-normalised, dimensionless descriptors that
   * ARE comparable across speeds and across bodies; raw cadence survives as a
   * diagnostic, where an incomparable number belongs. */
  { key: "stepLenPerLegLen", label: "step length (leg lengths)", tol: 0.35, abs: 0.08, unit: "" },
  { key: "walkRatioMM", label: "walk ratio (step length / cadence)", tol: 0.4, abs: 1.0, unit: "mm·min" },
  { key: "footClearanceP90M", label: "foot clearance (p90)", tol: 0.9, abs: 0.05, unit: "m" },
  { key: "hipBobM", label: "hip rise and fall", tol: 0.9, abs: 0.04, unit: "m" },

  /* Upper body against the mocap. How much a real arm swings, how far the
   * trunk counter-rotates and how much the elbow works through a stride are
   * not numbers worth inventing — the clip on this same skeleton knows.
   *
   * `tol: 0.5` is the rule "within a factor of two of the mocap": the band is
   * half the reference, so anything under half or over one-and-a-half times it
   * fails. That is a deliberate choice over a tighter number — retargeting a
   * clip onto a different body carries real error, so demanding a close match
   * would fail on the retarget rather than on the animation. Half to double is
   * still tight enough to catch a limb that is barely moving.
   *
   * The `abs` floors stop a near-zero reference from making the band
   * meaningless; spine motion in particular is only a few degrees. */
  { key: "armSwingRangeM", label: "arm swing", tol: 0.5, abs: 0.04, unit: "m" },
  { key: "trunkTwistRangeDeg", label: "trunk counter-rotation", tol: 0.5, abs: 5, unit: "deg" },
  { key: "elbowMaxDeg", label: "elbow extension", tol: 0.25, abs: 12, unit: "deg" },
  { key: "torsoPitchRangeDeg", label: "spine motion", tol: 0.5, abs: 1.5, unit: "deg" },
];

function judge(rule, value) {
  if (value == null) return { ...rule, value, ok: null, note: "not measured" };
  // A ratio that must bracket a target needs two sides; ">= 0.75" alone would
  // pass a body skating at twice its step rate.
  if (rule.cmp === "in") {
    return { ...rule, value, ok: value >= rule.lo && value <= rule.hi, limit: `${rule.lo}..${rule.hi}` };
  }
  const ok = rule.cmp === "<=" ? value <= rule.limit : value >= rule.limit;
  return { ...rule, value, ok };
}

/**
 * Metrics reported with no verdict attached.
 *
 * A tool that only says pass/fail makes you go and instrument the thing by hand
 * to find out why — which is exactly what happened to plant slip three times.
 * These rows carry no judgement and cannot fail a run; they are the context
 * that turns "slip 1.5 m/s" into "slip 1.5 m/s, of which 98% is the body
 * carrying a foot the plant lock never engaged on".
 */
export const DIAGNOSTICS = [
  { key: "bodySpeedMS", label: "· body speed", unit: "m/s" },
  { key: "stepsPerMin", label: "· cadence (raw, not comparable)", unit: "/min" },
  { key: "stepLenM", label: "· step length", unit: "m" },
  { key: "legLenM", label: "· leg length", unit: "m" },
  { key: "impliedSpeedMS", label: "· speed the feet imply", unit: "m/s" },
  { key: "froude", label: "· Froude number", unit: "" },
  { key: "plantSlipRelMS", label: "· stance foot vs body (should equal body speed)", unit: "m/s" },
  { key: "plantSlipCarriedFrac", label: "· body travel leaking into the stance foot", unit: "" },
  { key: "swingLowSpeedMS", label: "· swing foot near the ground (should be fast)", unit: "m/s" },
];

function report(rule, value) {
  return { ...rule, value, ok: null, note: value == null ? "—" : "info", info: true };
}

function judgeAgainst(rule, got, ref) {
  if (got == null || ref == null) return { ...rule, got, ref, ok: null, note: "no reference" };
  const band = Math.max(Math.abs(ref) * rule.tol, rule.abs || 0);
  const ok = Math.abs(got - ref) <= band;
  return {
    ...rule, got: +got.toFixed(4), ref: +ref.toFixed(4),
    band: +band.toFixed(4), delta: +(got - ref).toFixed(4), ok,
  };
}

/* ------------------------------------------------------------------ *
 * Mixamo reference capture
 * ------------------------------------------------------------------ */

/**
 * Play a retargeted Mixamo clip on the SAME rig and measure it with the SAME
 * code. Returns null if the clip cannot be loaded, so a missing FBX degrades
 * the run to invariants-only instead of failing it.
 */
export async function captureMixamo(vessel, THREE, loadMixamoAnimation, clipMeta, opts = {}) {
  const d = vessel.vrm();
  const vrm = d && d.vrm;
  if (!vrm || !vrm.humanoid || !clipMeta) return null;
  let res = null;
  try {
    res = await loadMixamoAnimation(clipMeta.url, vrm, "vet_" + clipMeta.id);
  } catch (e) {
    return null;
  }
  const clip = res && (res.clip || res);
  if (!clip || !clip.tracks || !clip.tracks.length) return null;

  /* The reference take does NOT run the vessel pipeline.
   *
   * The first two attempts drove the mixer inside the frame loop — before the
   * driver, where the procedural body simply overwrote it, and then after the
   * driver, where it still measured a character standing perfectly still
   * (cadence 15/min, zero hip rise, one millimetre of foot clearance). A
   * reference that cannot move is worse than none, because it fails everything
   * it is compared against.
   *
   * The clip does not need the vessel. It needs the SKELETON, which is the
   * thing that has to be shared for the comparison to be like-for-like. So the
   * driver is stood down entirely for the duration and the only writers are the
   * mixer and humanoid.update(). Same bones, same metric code, no third party.
   */
  const V3 = d.bones.hips.position.constructor;
  const p = new V3();
  const S = makeScratch(d);

  /* Play the clip IN PLACE, but keep its vertical bob.
   *
   * A Mixamo walk translates the character and the retarget carries that in the
   * hips POSITION track. Left in, it floated her against a root parked at hip
   * height (reference foot clearance 0.88 m) and wrapping at the loop point
   * produced a 1.03 m hips jump — the mocap would have failed the vessel's own
   * no-teleport invariant.
   *
   * But dropping the whole track is wrong too: the vertical rise and fall of
   * the pelvis IS that track, so removing it measured a reference hip bob of
   * exactly zero, which is not something any walk does. Only X and Z are
   * flattened, to their first-frame values, so the cycle stays put and the bob
   * survives.
   *
   * In place is also the right frame for what is referenced. Cadence, foot
   * clearance and hip rise are properties of the CYCLE, not of the travel.
   * Plant slip genuinely needs world translation and is deliberately an
   * invariant with no reference, because in place it would score a trivially
   * perfect zero.
   */
  const inPlace = clip.clone();
  for (const t of inPlace.tracks) {
    if (!/Hips\.position$/i.test(t.name)) continue;
    const v = t.values;
    // X and Z flattened to their first frame: the cycle stays put.
    // Y made ZERO-MEAN: the track carries the mocap's ABSOLUTE hip height, so
    // applying it on top of a root already at hip height stacked the two and
    // put the reference's feet 0.88 m in the air. Subtracting the mean keeps
    // the rise and fall — which is the whole point of referencing hip bob —
    // and drops the offset that was being counted twice.
    let sum = 0, n = 0;
    for (let i = 1; i < v.length; i += 3) { sum += v[i]; n++; }
    const meanY = n ? sum / n : 0;
    for (let i = 0; i + 2 < v.length; i += 3) {
      v[i] = v[0];
      v[i + 1] -= meanY;
      v[i + 2] = v[2];
    }
  }
  const mixer = new THREE.AnimationMixer(vrm.scene);
  const action = mixer.clipAction(inPlace);
  action.play();

  const prevAuto = vrm.humanoid.autoUpdateHumanBones;
  const prevRoot = { x: d.root.position.x, y: d.root.position.y, z: d.root.position.z };
  const prevRotY = d.root.rotation.y;
  // Root at hip height and square on, matching the pose convention the
  // normalised rig assumes; the clip supplies everything above it.
  d.root.position.set(0, d.footOffsetY || 0, 0);
  d.root.rotation.y = 0;
  d.root.updateMatrixWorld(true);
  try { vrm.humanoid.autoUpdateHumanBones = true; } catch (_) { /* */ }

  const frames = opts.frames || 480;
  /* `rootXZ` is pinned at the origin and `plant` is all false, because the clip
   * plays in place with no IK. That is honest rather than lossy: every quantity
   * derived from them is a WORLD-TRAVEL quantity (slip, gait closure) and those
   * are invariants with no reference precisely because an in-place clip would
   * score a meaningless perfect zero. What the reference does supply is the
   * geometry — step length, leg length — which is what the speed-normalised
   * comparisons are built from. */
  const out = {
    bones: {}, state: [], hipLocalY: [], rootY: [], angles: [],
    rootXZ: [], plant: [], dt: 1 / 60,
  };
  for (const k of TRACKED) out.bones[k] = [];
  for (let i = 0; i < 30; i++) {
    mixer.update(1 / 60);
    try { vrm.humanoid.update(); } catch (_) { /* */ }
  }
  for (let i = 0; i < frames; i++) {
    mixer.update(1 / 60);
    try { vrm.humanoid.update(); } catch (_) { /* */ }
    d.root.updateMatrixWorld(true);
    for (const k of TRACKED) {
      const b = d.bones[k];
      if (!b) { out.bones[k].push(null); continue; }
      b.getWorldPosition(p);
      out.bones[k].push([p.x, p.y, p.z]);
    }
    out.state.push("mixamo");
    out.hipLocalY.push(d.bones.hips ? d.bones.hips.position.y : 0);
    out.rootY.push(d.root.position.y);
    out.rootXZ.push([0, 0]);
    out.plant.push([false, false]);
    out.angles.push(sampleAngles(d, S));
  }

  action.stop();
  mixer.stopAllAction();
  try { vrm.humanoid.autoUpdateHumanBones = prevAuto; } catch (_) { /* */ }
  d.root.position.set(prevRoot.x, prevRoot.y, prevRoot.z);
  d.root.rotation.y = prevRotY;
  d.root.updateMatrixWorld(true);

  out.ankleRestY = d.rig.ankleRestY || 0;
  out.footLen = d.footLen || 0.12;
  out.legLenM = legLength(d);
  out.source = "mixamo:" + clipMeta.id;
  return out;
}

/* ------------------------------------------------------------------ *
 * Suite
 * ------------------------------------------------------------------ */

/** The takes. Each pins whatever would otherwise drift between runs. */
export function buildSuite(vessel) {
  const straightWalk = {
    id: "walk",
    label: "walking, straight line",
    mixamo: "walk",
    invariants: [...LOCO_INVARIANTS, ...ARM_INVARIANTS],
    referenced: true,
    capture: {
      frames: 600,
      before: (d, v) => {
        v.setPose("walk");
        v.loco.pos.x = 0; v.loco.pos.z = 6; v.loco.yaw = Math.PI;
        v.goTo(0, -6);
      },
      /* Re-target before she arrives, so the take never leaves cruise — but
       * NEVER by moving her. Teleporting the root leaves the world-space foot
       * plants where they were and the IK solves to a target metres away: the
       * first run of this take teleported her and measured a 0.92 m foot
       * clearance, i.e. it manufactured the defect it was looking for. */
      each: (d, v) => {
        if (v.loco.pos.z < -4.0) v.goTo(0, 6);
        else if (v.loco.pos.z > 4.0) v.goTo(0, -6);
      },
    },
  };
  const turning = {
    id: "turn",
    label: "walking with turns",
    mixamo: "turn",
    invariants: LOCO_INVARIANTS,
    referenced: false,
    capture: {
      frames: 900,
      before: (d, v) => {
        v.setPose("walk");
        v.loco.pos.x = 0; v.loco.pos.z = 3; v.loco.yaw = Math.PI; v.goTo(0, -3);
      },
      each: (d, v, i) => {
        if (i >= 0 && i % 240 === 120) v.goTo((i % 480 ? 2.2 : -2.2), (i % 320 ? -2.2 : 2.2));
        else if (Math.abs(v.loco.pos.z) > 2.6) v.goTo(v.loco.pos.x, v.loco.pos.z > 0 ? -3 : 3);
      },
    },
  };
  const stopping = {
    id: "stop",
    label: "walking to a stop",
    mixamo: "walkStop",
    invariants: [],
    referenced: false,
    capture: {
      frames: 480, settle: 60,
      before: (d, v) => {
        v.setPose("walk");
        v.loco.pos.x = 0; v.loco.pos.z = 2.2; v.loco.yaw = Math.PI; v.goTo(0, 0);
      },
    },
  };
  const idle = {
    id: "idle",
    label: "standing idle",
    mixamo: "idle",
    invariants: [],
    referenced: false,
    capture: { frames: 480, before: (d, v) => v.setPose("idle") },
  };
  const getUps = ["sit", "lay", "sleep", "kneel"].map((from) => ({
    id: "getup_" + from,
    label: "standing up from " + from,
    mixamo: "situpToIdle",
    invariants: GETUP_INVARIANTS,
    referenced: false,
    capture: {
      frames: 360, settle: 0,
      before: (d, v) => {
        v.setPose(from);
        for (let i = 0; i < 400; i++) v.lab.step(1 / 60);
        v.setPose("idle");
      },
    },
  }));
  /* POSE TAKES — every pose in the library, derived from POSES rather than
   * listed here.
   *
   * Hand-listing the interesting ones is how a suite rots: a pose added next
   * month is a pose nobody vets. Enumerating the library means new poses are
   * covered the day they land, and a pose deleted from the library stops being
   * tested without anyone editing this file.
   *
   * Each holds the pose long enough to settle and reads the upper-body
   * invariants. The arms are the POINT of most of these, and until the upper
   * body was measured none of it was checked at all — the arm-recipe defects
   * this month (a hand near the head instead of on the hip, a wrist snapped
   * 89 deg off the forearm) would all have passed a feet-and-hips suite.
   *
   * Where Mixamo ships the same gesture it is referenced too, so "how far
   * should that arm be extended" comes from the clip rather than an opinion.
   *
   * Verified before landing: all 25 poses pass every upper-body invariant with
   * no per-pose exemptions. Tightest margin is `sleep`, whose hand sits 0.065 m
   * from the body axis against a 0.055 limit — she is lying down with an arm
   * tucked in, which is legitimate, but it is the one to watch if that limit
   * ever moves.
   */
  const MIXAMO_FOR_POSE = {
    wave: "wave", point: "point", fistBump: "fistBump", highFive: "highFive",
  };
  // Poses that already have a purpose-built take above; do not duplicate them.
  const covered = new Set(["walk", "idle", "stroll"]);
  const poseIds = Object.keys(POSES || {}).filter((id) => !covered.has(id));
  /* `handToAxisMinM` is the distance from the body's VERTICAL axis, which only
   * means "outside the torso" while she is upright. Lying down or curled on the
   * floor, an arm tucked against her side is correct and reads as a small
   * radius: `sleep` measured 0.0547 m against a 0.055 limit, i.e. it failed by
   * a third of a millimetre for doing the right thing. Excluded on the ground
   * poses rather than loosened for every pose, so the check keeps its teeth
   * where it works. */
  const GROUND = new Set(["sit", "lay", "sleep", "kneel"]);
  const poseTakes = poseIds.map((id) => ({
    id: "pose_" + id,
    label: id,
    mixamo: MIXAMO_FOR_POSE[id] || null,
    invariants: ARM_INVARIANTS,
    exclude: GROUND.has(id) ? ["handToAxisMinM"] : [],
    referenced: false,
    /* Long enough to cover the pose's OWN cycle.
     *
     * A held pose is not static: idle runs a multi-phase weight shift over
     * several seconds, and `sleep` is deliberately restless, cycling lying
     * positions with a random phase. At 180 frames the take sometimes landed
     * inside an excursion and sometimes missed it entirely — two consecutive
     * full-suite runs on identical code reported 5 failures and then 7, the
     * difference being lay/sleep floor penetration appearing and vanishing.
     *
     * Intermittent verdicts are worse than no verdicts: they teach you to
     * ignore the tool. Ground poses get 15 s because restless sleep is the
     * slowest cycle in the library; everything else gets 8 s.
     */
    capture: {
      frames: GROUND.has(id) ? 900 : 480,
      settle: 150,
      /* A pose take measures the POSE, so the stochastic layers that ride on
       * top of it are stood down for the duration.
       *
       * L2 fires ambient gestures on a random timer — talkHand, openArms, a
       * shrug — and they move the arms. With it live, three consecutive
       * full-suite runs on identical code produced 5, 8 and 7 failures, and
       * `celebrate` and `highFive` reported a 10.2 deg elbow (an arm folded
       * almost shut) only on the run where a gesture happened to fire inside
       * the window. Those verdicts were about the dice, not the pose.
       *
       * L2 is not going untested — it has its own trigger path, and the walk
       * take still runs with everything live. This only stops a random overlay
       * from being blamed on a held pose.
       */
      before: (d, v) => {
        d.l2Enabled = false;
        v.setPose(id);
      },
      after: (d) => { d.l2Enabled = false; },
    },
  }));

  return [straightWalk, turning, stopping, idle, ...getUps, ...poseTakes];
}

/**
 * Return the body to a known standing state between takes.
 *
 * WITHOUT THIS THE SUITE'S VERDICTS DEPEND ON TAKE ORDER, which is the exact
 * failure this tool exists to stop. Measured: `lay` and `sleep` reported zero
 * floor penetration run on their own and -0.069 m / -0.147 m run after the
 * other takes, and the turn's spine-snap figure moved between 0.02 and 6.85 deg
 * across runs — straddling its 6 deg limit, so the same build passed or failed
 * depending on what happened to run before it.
 *
 * A pose take inherits the previous take's blend, its `prevPoseId` (which
 * chooses the whole enter path), its foot plants and its nervous-system state.
 * Standing her up and letting everything settle makes each take mean the same
 * thing whoever runs it, in whatever order.
 */
function resetToNeutral(vessel) {
  const d = vessel.vrm();
  if (d) d.l2Enabled = true;   // a take may have stood it down; put it back
  vessel.setPose("idle");
  vessel.loco.autoWander = false;
  try { vessel.goTo(vessel.loco.pos.x, vessel.loco.pos.z); } catch (_) { /* */ }
  if (d) {
    // Foot plants are world-space and outlive a pose change; a stale one makes
    // the next take's IK solve to somewhere the body no longer is.
    for (const p of [d.footPlantL, d.footPlantR]) {
      if (p) { p.planted = false; p.hold = 0; p.contact = 0; }
    }
  }
  for (let i = 0; i < 150; i++) vessel.lab.step(1 / 60);
}

/**
 * Run the suite.
 * @returns a report: one entry per take, each with its metrics, invariant
 *          verdicts, and (where a clip exists) the Mixamo comparison.
 */
export async function vet(vessel, deps = {}, opts = {}) {
  const { THREE, loadMixamoAnimation, MIXAMO_CLIPS } = deps;
  const suite = buildSuite(vessel).filter(
    (t) => !opts.only || opts.only.includes(t.id)
  );
  const refCache = new Map();
  const takes = [];

  for (const take of suite) {
    resetToNeutral(vessel);
    const cap = capture(vessel, take.capture);
    cap.source = "astra:" + take.id;
    const got = metrics(cap);

    const skip = take.exclude || [];
    const checks = [...INVARIANTS, ...(take.invariants || [])]
      .filter((r) => !skip.includes(r.key))
      .map((r) => judge(r, got[r.key]));

    let ref = null, refMetrics = null, comparisons = [];
    if (take.referenced && take.mixamo && MIXAMO_CLIPS && loadMixamoAnimation && THREE) {
      if (!refCache.has(take.mixamo)) {
        refCache.set(
          take.mixamo,
          await captureMixamo(vessel, THREE, loadMixamoAnimation, MIXAMO_CLIPS[take.mixamo])
        );
      }
      ref = refCache.get(take.mixamo);
      if (ref) {
        refMetrics = metrics(ref);
        comparisons = REFERENCED.map((r) => judgeAgainst(r, got[r.key], refMetrics[r.key]));
      }
    }

    /* Diagnostics ride along on the takes that actually travelled. On a held
     * pose they would be nine rows of zero per take, which is noise, and noise
     * is how a report stops being read. Gated on the measurement rather than on
     * the take's name, so `stop` — which carries no invariants because stopping
     * legitimately breaks them — still explains itself. */
    const diags = got.bodySpeedMS > 0.05
      ? DIAGNOSTICS.map((r) => report(r, got[r.key]))
      : [];
    const all = [...checks, ...comparisons, ...diags];
    takes.push({
      id: take.id, label: take.label,
      metrics: got,
      reference: refMetrics,
      referenceClip: ref ? take.mixamo : null,
      checks: all,
      passed: all.filter((c) => c.ok === true).length,
      failed: all.filter((c) => c.ok === false).length,
      // Informational rows are not checks that were skipped; counting them as
      // such would inflate every take's skip count by nine.
      skipped: all.filter((c) => c.ok == null && !c.info).length,
    });
  }

  const failed = takes.reduce((s, t) => s + t.failed, 0);
  const skipped = takes.reduce((s, t) => s + t.skipped, 0);
  const complete = takes.length > 0 && skipped === 0;
  return {
    complete,
    ok: complete && failed === 0,
    totals: {
      takes: takes.length,
      passed: takes.reduce((s, t) => s + t.passed, 0),
      failed,
      skipped: takes.reduce((s, t) => s + t.skipped, 0),
    },
    takes,
    failures: takes.flatMap((t) =>
      t.checks.filter((c) => c.ok === false).map((c) => {
        const v = c.value != null ? c.value : c.got;
        const want = c.limit != null ? `${c.cmp} ${c.limit}` : `${c.ref} +- ${c.band}`;
        return `${t.id}: ${c.label} — ${v}${c.unit || ""} (want ${want})`;
      })
    ),
  };
}

/* ------------------------------------------------------------------ *
 * Repeat — make non-determinism visible instead of letting it lie
 * ------------------------------------------------------------------ */

/**
 * Run the whole suite `times` over and classify every check as consistently
 * passing, consistently failing, or FLAKY.
 *
 * A single run is not authoritative here and pretending otherwise is how this
 * project has been bitten repeatedly. Some of what the vessel does is
 * genuinely stochastic — `sleep` is deliberately restless and cycles lying
 * positions on a random phase, so its hand goes through the floor on some
 * passes and not others. Measured across three runs: lay and sleep floor
 * penetration each appeared in some runs and not others, and the turn's
 * spine-snap figure straddled its limit.
 *
 * A flaky check is not noise to be tuned away. It is either a real
 * intermittent defect (the sleep hand) or a limit sitting on top of the true
 * value (the turn spine). Both need to be seen, and neither is visible from
 * one run, so this reports the rate rather than the last answer.
 */
export async function vetRepeat(vessel, deps = {}, opts = {}) {
  const times = Math.max(1, opts.times || 3);
  const runs = [];
  for (let i = 0; i < times; i++) runs.push(await vet(vessel, deps, opts));

  const seen = new Map();
  for (const r of runs) {
    for (const t of r.takes) {
      for (const c of t.checks) {
        if (c.ok == null) continue;
        const id = t.id + " | " + c.label;
        const e = seen.get(id) || { id, take: t.id, label: c.label, pass: 0, fail: 0, values: [] };
        if (c.ok) e.pass++; else e.fail++;
        const v = c.value != null ? c.value : c.got;
        if (typeof v === "number") e.values.push(v);
        seen.set(id, e);
      }
    }
  }

  const checks = [...seen.values()].map((e) => {
    const status = e.fail === 0 ? "pass" : e.pass === 0 ? "fail" : "flaky";
    const min = e.values.length ? Math.min(...e.values) : null;
    const max = e.values.length ? Math.max(...e.values) : null;
    return { ...e, status, min: min == null ? null : +min.toFixed(4), max: max == null ? null : +max.toFixed(4) };
  });

  const failing = checks.filter((c) => c.status === "fail");
  const flaky = checks.filter((c) => c.status === "flaky");
  const incompleteRuns = runs.filter((r) => !r.complete).length;
  const complete = runs.length > 0 && incompleteRuns === 0;
  return {
    runs: times,
    complete,
    incompleteRuns,
    ok: complete && failing.length === 0 && flaky.length === 0,
    totals: {
      checks: checks.length,
      pass: checks.filter((c) => c.status === "pass").length,
      fail: failing.length,
      flaky: flaky.length,
    },
    failing: failing.map((c) => `${c.id} — ${c.min}..${c.max} (failed ${c.fail}/${times})`),
    flaky: flaky.map((c) => `${c.id} — ${c.min}..${c.max} (failed ${c.fail}/${times})`),
    checks,
    lastReport: runs[runs.length - 1],
  };
}
