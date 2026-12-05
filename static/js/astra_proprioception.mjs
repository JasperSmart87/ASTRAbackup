/**
 * astra_proprioception.mjs — the sense she did not have.
 *
 * WHAT WAS MISSING
 * ----------------
 * Her nervous system is a viscera. Read AFFERENT_KINDS end to end: touch_soft,
 * touch_hard, drag_start, gaze_attend, speech_start, pain, pleasure, startle.
 * Every one of them is either something a person did TO her or a coarse flag
 * about what her MIND was doing. Not one comes from the body itself.
 *
 * Meanwhile sixty-odd bones are solved every frame. The IK knows when a foot is
 * planted, and by how much. `plant.overrun` knows the exact instant a leg is
 * stretched past the point where it must let go. `twoBoneIK` knows when a target
 * was out of reach, because it clamps to `maxReach` and returns having missed.
 * The pose library knows an arm is overhead. Every one of those facts was
 * computed, used to move a mesh, and discarded inside the same frame.
 *
 * So the state of affairs before this file: she could feel a hand on her
 * shoulder, and could not feel her own shoulder. She could be told she was
 * walking; she could not feel her weight roll from one foot to the other. Held
 * overhead for a minute, nothing anywhere in her got tired, because holding
 * cost exactly zero. `gait_exert` fired every 1.2 s at an intensity read off
 * ground speed, which is the only thing in the whole stack that came from her
 * own movement, and it cannot tell walking from carrying, or standing from
 * standing on one leg at the edge of balance.
 *
 * A body you cannot feel is a puppet with good physics.
 *
 * WHY GEOMETRY AND NOT QUATERNION DELTAS
 * --------------------------------------
 * The obvious implementation is to diff each bone against `rig.records[k].
 * restRel` and call the angle "how bent it is". That number is worthless here.
 * VRM 1.0 ships models in T-pose, so on this rig a hanging arm is already ~90
 * degrees from rest and an arm straight overhead is ALSO ~90 degrees from rest.
 * The two most different things an arm can do measure the same. Worse, it is
 * rig-dependent: an A-pose export would give different numbers for identical
 * posture.
 *
 * Every angle in this file is therefore computed from SEGMENT DIRECTIONS —
 * where the bones actually point in space, relative to her own trunk and to
 * gravity. That makes each one a clinical measurement with a published normal
 * range (shoulder elevation 0-180, elbow flexion 0-150, knee 0-140...), which
 * is why the ROM table below can be real numbers from the goniometry literature
 * rather than guesses. It also makes the whole file rig-independent: the same
 * code measures the same posture on any humanoid.
 *
 * WHY HOLD TORQUE AND NOT JOINT SPEED
 * -----------------------------------
 * Effort is not motion. Standing still with both arms straight out is
 * exhausting and moves nothing; letting them drop is motion and costs nothing.
 * A model keyed on angular velocity gets this exactly backwards, and it is the
 * single most common way an "effort" signal ends up meaning nothing.
 *
 * So effort here is statics: for each joint, the gravitational moment its
 * distal segments impose on it, computed from real anthropometric segment
 * masses (Winter, table 4.1) and the actual horizontal lever arm this frame.
 * Arm out horizontal: long lever, large moment, real cost. Arm hanging: zero
 * lever, zero cost, which is correct — you can hang your arms all day.
 *
 * WHAT IT COSTS TO RUN
 * --------------------
 * One `updateMatrixWorld` on the root (the renderer does one anyway), about 40
 * `getWorldPosition` calls into preallocated vectors, and no allocation in
 * steady state. Everything downstream is arithmetic on ~30 scalars.
 */

import * as THREE from "three";
import { settings } from "/static/js/astra_settings.mjs?v=eh2";  // ASTRA_POSTURE_SETTLED
import { hipsOnSeatCollider, applySeatGeometry, seatCarriesJoint, seatSupportRestOn, seatFromThing, seatsFromThings } from "/static/js/astra_seat_support.mjs";  // seated rest: pelvis on a seat/chair collider

/* ------------------------------------------------------------------ *
 * Anthropometry
 * ------------------------------------------------------------------ */

/**
 * Segment mass as a fraction of body mass (Winter, *Biomechanics and Motor
 * Control of Human Movement*, table 4.1). These sum to 1.000.
 *
 * Real numbers matter here for one specific reason: the centre of mass. A CoM
 * computed with made-up weights sits in the wrong place, and the balance margin
 * — which is a DISTANCE from that point to the edge of her feet — is then
 * wrong by that offset permanently, in a way no amount of tuning finds, because
 * every individual number still looks plausible.
 */
export const SEGMENT_MASS = {
  head: 0.081,
  trunk: 0.497,
  upperArm: 0.028,
  foreArm: 0.016,
  hand: 0.006,
  thigh: 0.100,
  shank: 0.0465,
  foot: 0.0145,
};

/** Segment CoM as a fraction of segment length from the PROXIMAL end. */
export const SEGMENT_COM = {
  head: 0.500,
  trunk: 0.500,
  upperArm: 0.436,
  foreArm: 0.430,
  hand: 0.506,
  thigh: 0.433,
  shank: 0.433,
  foot: 0.500,
};

/**
 * Range of motion, radians. `c` is the comfortable end of the range, `x` the
 * anatomical limit. Between 0 and `c` a joint is free; past `c` it starts to
 * cost; at `x` it is against its stop and something is wrong.
 *
 * Figures are standard goniometric norms (AAOS / AMA Guides), converted:
 *
 *   shoulder elevation      comfortable 120  limit 175
 *   shoulder cross-body     comfortable  45  limit 130
 *   elbow flexion           comfortable 135  limit 150   (hyperextension -10)
 *   wrist deviation         comfortable  50  limit  70
 *   hip flexion             comfortable  90  limit 120   (extension -20)
 *   hip abduction           comfortable  40  limit  45
 *   knee flexion            comfortable 120  limit 140   (hyperextension  -5)
 *   ankle                   dorsi  20/30     plantar 40/50
 *   neck flexion/extension  comfortable  45  limit  65
 *   neck rotation           comfortable  60  limit  80
 *   trunk flexion           comfortable  45  limit  80   (extension -25)
 *   trunk lateral           comfortable  25  limit  35
 *   trunk rotation          comfortable  35  limit  45
 *
 * `lo`/`cLo` exist for the DOFs that go both ways. A DOF whose `lo` equals its
 * `cLo` simply never strains on that side.
 */
const D = Math.PI / 180;
export const ROM = {
  armElev:   { lo: 0,        cLo: 0,        cHi: 120 * D, hi: 175 * D },
  /* Bearing from straight-out-to-the-side; see the note where it is measured.
   * Comfortable from a little behind her (shoulder extension tops out near 60
   * degrees) round to well across the chest. Only the two ends strain. */
  armCross:  { lo: -60 * D,  cLo: -45 * D,  cHi: 120 * D, hi: 150 * D },
  elbow:     { lo: -10 * D,  cLo: -2 * D,   cHi: 135 * D, hi: 150 * D },
  // Signed both ways: this is a deviation from her learned neutral, so a
  // wrist bent the other way is a wrist bent, not an undefined direction.
  wrist:     { lo: -70 * D,  cLo: -50 * D,  cHi: 50 * D,  hi: 70 * D },
  hipFlex:   { lo: -20 * D,  cLo: -12 * D,  cHi: 90 * D,  hi: 120 * D },
  hipAbd:    { lo: -25 * D,  cLo: -15 * D,  cHi: 40 * D,  hi: 45 * D },
  knee:      { lo: -5 * D,   cLo: 0,        cHi: 120 * D, hi: 140 * D },
  ankle:     { lo: -40 * D,  cLo: -30 * D,  cHi: 20 * D,  hi: 30 * D },
  neckPitch: { lo: -65 * D,  cLo: -40 * D,  cHi: 45 * D,  hi: 65 * D },
  neckTwist: { lo: -80 * D,  cLo: -60 * D,  cHi: 60 * D,  hi: 80 * D },
  trunkFlex: { lo: -25 * D,  cLo: -15 * D,  cHi: 45 * D,  hi: 80 * D },
  trunkSide: { lo: -35 * D,  cLo: -25 * D,  cHi: 25 * D,  hi: 35 * D },
  trunkTwist:{ lo: -45 * D,  cLo: -35 * D,  cHi: 35 * D,  hi: 45 * D },
};

/**
 * The afferent channels this file produces. Registered in the nervous system
 * alongside touch and gaze, because a signal from her own shoulder is not a
 * lesser class of event than a signal from someone else's hand.
 */
export const PROPRIO_AFFERENT_KINDS = [
  "proprio_strain",   // a joint pushed past its comfortable range
  "proprio_limit",    // a joint against its anatomical stop
  "proprio_fatigue",  // something has been held long enough to burn
  "balance_lost",     // her centre of mass left the ground she is standing on
  "balance_regain",   // and came back
  "foot_strike",      // a foot arrived on the floor, at some speed
  "weight_shift",     // load moved from one foot to the other
  "self_touch",       // her own hand found her own body
  "motion_effort",    // whole-body work, integrated
  "reach_limit",      // she asked her arm for somewhere it does not go
];

/* ------------------------------------------------------------------ *
 * Small maths
 * ------------------------------------------------------------------ */

const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const TAU = Math.PI * 2;

/** Exponential approach, correct for variable dt. */
function approach(cur, target, dt, rate) {
  return cur + (target - cur) * (1 - Math.exp(-rate * dt));
}

/**
 * How far past comfortable a DOF is, 0..1, squared so the range is quiet in the
 * middle and bites near the end.
 *
 * Quadratic rather than linear deliberately. A joint at 60% of its available
 * range is not 60% as uncomfortable as one at its stop — it is not
 * uncomfortable at all. Real joint receptors (Ruffini endings in the capsule)
 * are close to silent through mid-range and fire hard in the last few degrees,
 * and a linear ramp turns every ordinary posture into a low-level complaint.
 */
function strainOf(v, rom) {
  if (!rom || !isFinite(v)) return 0;
  if (v > rom.cHi) {
    const span = rom.hi - rom.cHi;
    // A zero-width span means this ROM row does not describe a limit in that
    // direction. Returning 1 for it — which the first version did — asserts
    // maximum strain from a MISSING definition, and it fired: the wrist row
    // had lo = cLo = 0, so a wrist five degrees the other way reported full
    // strain and pushed the whole arm's fatigue with it. Undefined is 0.
    if (span <= 1e-6) return 0;
    const u = clamp01((v - rom.cHi) / span);
    return u * u;
  }
  if (v < rom.cLo) {
    const span = rom.cLo - rom.lo;
    if (span <= 1e-6) return 0;
    const u = clamp01((rom.cLo - v) / span);
    return u * u;
  }
  return 0;
}

/**
 * Decompose the tilt from one unit vector to another into rotations about two
 * given axes. Writes [aboutA, aboutB] into `out`.
 *
 * WHY signedAngle CANNOT DO THIS
 * ------------------------------
 * `signedAngle(v, ref, axis)` returns the FULL angle between v and ref, and
 * takes only its SIGN from the axis. Call it twice with two different axes and
 * you get the same magnitude twice — which is precisely what happened:
 * measured on the bind pose, trunk flexion read -32.2 degrees and trunk side
 * bend read +32.2, the identical number, because it is the identical number.
 * Worse, with the two vectors nearly parallel the sign is decided by which
 * side of a plane a near-zero cross product lands on, so it flips on noise:
 * after the neutral offset was subtracted, side bend read -57.7 degrees on a
 * body standing perfectly straight.
 *
 * The correct object is the rotation VECTOR taking `from` to `to` — direction
 * is the axis, length is the angle — whose components along two orthogonal
 * axes are the two rotations, exactly and independently.
 */
function tiltComponents(from, to, axisA, axisB, out) {
  _tcAxis.crossVectors(from, to);
  const s = _tcAxis.length();
  const c = from.dot(to);
  if (s < 1e-9) { out[0] = 0; out[1] = 0; return out; }
  _tcAxis.multiplyScalar(Math.atan2(s, c) / s);
  out[0] = _tcAxis.dot(axisA);
  out[1] = _tcAxis.dot(axisB);
  return out;
}
const _tcAxis = new THREE.Vector3();
const _tcOut = [0, 0];

/** Unsigned angle between two vectors, radians. Never NaN. */
function angleBetween(a, b) {
  const la = a.length(), lb = b.length();
  if (la < 1e-8 || lb < 1e-8) return 0;
  return Math.acos(clamp(a.dot(b) / (la * lb), -1, 1));
}

/**
 * Signed angle of `v` away from `ref`, measured about `axis`.
 * Positive follows the right hand around `axis`.
 */
function signedAngle(v, ref, axis) {
  const la = v.length(), lb = ref.length();
  if (la < 1e-8 || lb < 1e-8) return 0;
  const dot = clamp(v.dot(ref) / (la * lb), -1, 1);
  const ang = Math.acos(dot);
  return _sgTmp.crossVectors(ref, v).dot(axis) < 0 ? -ang : ang;
}
const _sgTmp = new THREE.Vector3();

/** Signed angle in the plane normal to axis. Out-of-plane tilt is excluded
 * from BOTH vectors. Using a full 3D angle after projecting only the thigh
 * makes pelvic forward tilt appear as hip abduction, with a discontinuous
 * sign when the thigh crosses the midline. */
export function jointPlaneAngle(v, ref, axis) {
  const aa = axis.lengthSq();
  if (aa < 1e-12) return 0;
  const va = v.dot(axis), ra = ref.dot(axis);
  if (v.lengthSq() - va * va / aa < 1e-12
      || ref.lengthSq() - ra * ra / aa < 1e-12) return 0;
  return Math.atan2(_sgTmp.crossVectors(ref, v).dot(axis) / Math.sqrt(aa),
    v.dot(ref) - va * ra / aa);
}

/** Shortest distance from point `p` to the segment `a`-`b`. */
function pointSegmentDistance(p, a, b, tmp) {
  tmp.subVectors(b, a);
  const len2 = tmp.lengthSq();
  if (len2 < 1e-10) return p.distanceTo(a);
  let t = (p.x - a.x) * tmp.x + (p.y - a.y) * tmp.y + (p.z - a.z) * tmp.z;
  t = clamp(t / len2, 0, 1);
  const cx = a.x + tmp.x * t, cy = a.y + tmp.y * t, cz = a.z + tmp.z * t;
  return Math.hypot(p.x - cx, p.y - cy, p.z - cz);
}

/* ASTRA_WALK_FALL_CAPTURE (Wren, 16 Nov 2026; Jasper approved 23:27).
 *
 * Why walking read -1.00. `xcomMargin` divides the distance of the extrapolated
 * centre of mass from her feet by a 4.5-7.5 cm radius. Walking at 0.57 m/s puts
 * the extrapolated point about 17 cm ahead of the foot that is down, at 1.1 m/s
 * about 34 cm, so the number saturates at exactly -1 on every ordinary stride
 * (13 of 24 logged walking samples; the three walking reflexes were all at
 * 0.57 m/s). Hof et al. (2005) treat forward progression as the thing a step
 * catches: the foot lands behind and beside the extrapolated point, so only the
 * sideways margin is judged against the feet; forwards, what matters is whether
 * the next step can reach.
 *
 * walkMargin is therefore the smallest of three, each 1 = comfortable, 0 = at
 * its limit, -1 = far past it, along the direction she is travelling:
 *   sideways  the extrapolated point outside the span of the feet that are down
 *             (latAllow beyond the span is normal sway)
 *   forward   the extrapolated point ahead of the lead foot by more than a step
 *             can reach (reach grows with speed: longer strides)
 *   back      the extrapolated point behind the rear foot
 * The -0.85 line and the 0.25 s dwell in astra_reflexes.mjs are unchanged and
 * read this number only while she is walking. These constants are first
 * estimates: logs/walk_trace.jsonl (10 Hz while walking) is there to fit them. */
export const WALK_CAPTURE = {
  latAllow: 0.08, latScale: 0.075,   // 8 cm: a foot is wider than its ankle-to-toe line, plus ordinary sway
  reachBase: 0.5, reachPerMs: 0.15, reachSpeed0: 1.1, reachMax: 0.8, fwdScale: 0.15,
  backAllow: 0.10, backScale: 0.15,
  minHeadingSpeed: 0.25,
};
export function walkCaptureOn() { return !!settings.walk_fall_capture; }
/** Walking margin from the extrapolated centre of mass (xcx, xcz), the CoM velocity (vx, vz), her facing
 * (fx, fz) and the weight-bearing foot points pts[x,z,...] (n of them). `out`, if given, gets the parts. */
export function walkCaptureMargin(xcx, xcz, vx, vz, fx, fz, pts, n, out) {
  const W = WALK_CAPTURE;
  if (!(n > 0)) { if (out) { out.lat = out.fwd = out.back = 1; out.speed = 0; } return 1; }
  const speed = Math.hypot(vx, vz);
  // The progression axis is the way she faces: she walks the way she faces, so a shove sideways is judged
  // against the span of her feet, not mistaken for forward travel. Without a facing, the velocity gives it.
  let ax, az;
  const fl = Math.hypot(fx, fz);
  if (fl > 1e-6) { ax = fx / fl; az = fz / fl; }
  else if (speed >= W.minHeadingSpeed) { ax = vx / speed; az = vz / speed; }
  else { ax = 0; az = 1; }
  const lx = -az, lz = ax;   // sideways axis
  let aMin = Infinity, aMax = -Infinity, lMin = Infinity, lMax = -Infinity;
  for (let i = 0; i < n; i++) {
    const px = pts[i * 2], pz = pts[i * 2 + 1];
    const a = px * ax + pz * az, l = px * lx + pz * lz;
    if (a < aMin) aMin = a; if (a > aMax) aMax = a;
    if (l < lMin) lMin = l; if (l > lMax) lMax = l;
  }
  const Xa = xcx * ax + xcz * az, Xl = xcx * lx + xcz * lz;
  const outside = Math.max(Xl - lMax, lMin - Xl);
  const lat = clamp(-(outside - W.latAllow) / W.latScale, -1, 1);
  const reach = clamp(W.reachBase + W.reachPerMs * Math.max(0, speed - W.reachSpeed0), W.reachBase, W.reachMax);
  const fwd = clamp(-((Xa - aMax) - reach) / W.fwdScale, -1, 1);
  const back = clamp(-((aMin - Xa) - W.backAllow) / W.backScale, -1, 1);
  if (out) { out.lat = lat; out.fwd = fwd; out.back = back; out.speed = speed; out.ax = ax; out.az = az; }
  return Math.min(lat, fwd, back);
}

/* ASTRA_SELF_SUPPORT_LOG (Wren, 16 Nov 2026; Jasper approved 23:27): detection and logging only.
 *
 * When part of her rests against another part of her (a forearm on her thigh, hands in her lap, arms
 * folded, an arm against her side, her head on her hand) that part is partly carried. This finds those
 * contacts with capsule-to-capsule distances and records which, how deep, how long and how upward-facing,
 * plus the relief each would earn. It changes NO load, fatigue or strain: the relief is an estimate in
 * `selfSupport.relief`, with `applied: false`, written to body_log as selfsup_* so the numbers can be
 * fitted against what she says before anything uses them. Prior art: contact-aware retargeting keeps
 * self-contact as a first-class signal (Villegas et al., ICCV 2021, doi:10.1109/iccv48922.2021.00958). */
export const SELF_SUPPORT = {
  minPress: 0.20, holdS: 0.5, releaseS: 0.3, maxTotal: 0.7, upFloor: 0.3,
  relief: { forearm_on_thigh: 0.35, hand_on_thigh: 0.5, hand_on_belly: 0.4, hand_on_chest: 0.2,
            forearm_on_belly: 0.35, arms_folded: 0.35, arm_at_side: 0.15, hands_together: 0.2,
            head_on_hand: 0.5 },
  // kinds whose supporter has to be UNDER the loaded part to carry it
  needsUnder: new Set(["forearm_on_thigh", "hand_on_thigh", "head_on_hand"]),
};
export function selfSupportLogOn() { return !!settings.self_support_log; }
// [from bone, to bone, radius, start fraction along the bone (skips the joint end)]
const SS_BODY = {
  belly: ["hips", "chest", 0.13, 0], chestB: ["chest", "neck", 0.135, 0], head: ["neck", "head", 0.105, 0],
  thighL: ["leftUpLeg", "leftLeg", 0.085, 0], thighR: ["rightUpLeg", "rightLeg", 0.085, 0],
  upperL: ["leftArm", "leftForeArm", 0.045, 0.4], upperR: ["rightArm", "rightForeArm", 0.045, 0.4],
  foreL: ["leftForeArm", "leftHand", 0.04, 0.3], foreR: ["rightForeArm", "rightHand", 0.04, 0.3],
  handL: ["leftHand", "leftHand", 0.042, 0], handR: ["rightHand", "rightHand", 0.042, 0],   // 0.042 = HAND_RADIUS
};
// [loaded part, supporter, kind, owner]
const SS_PAIRS = [
  ["foreL", "thighL", "forearm_on_thigh", "left"], ["foreL", "thighR", "forearm_on_thigh", "left"],
  ["foreR", "thighR", "forearm_on_thigh", "right"], ["foreR", "thighL", "forearm_on_thigh", "right"],
  ["handL", "thighL", "hand_on_thigh", "left"], ["handL", "thighR", "hand_on_thigh", "left"],
  ["handR", "thighR", "hand_on_thigh", "right"], ["handR", "thighL", "hand_on_thigh", "right"],
  ["handL", "belly", "hand_on_belly", "left"], ["handR", "belly", "hand_on_belly", "right"],
  ["handL", "chestB", "hand_on_chest", "left"], ["handR", "chestB", "hand_on_chest", "right"],
  ["foreL", "belly", "forearm_on_belly", "left"], ["foreR", "belly", "forearm_on_belly", "right"],
  ["foreL", "foreR", "arms_folded", "left"], ["foreR", "foreL", "arms_folded", "right"],
  ["foreL", "upperR", "arms_folded", "left"], ["foreR", "upperL", "arms_folded", "right"],
  ["upperL", "belly", "arm_at_side", "left"], ["upperR", "belly", "arm_at_side", "right"],
  ["handL", "handR", "hands_together", "left"], ["handR", "handL", "hands_together", "right"],
  ["head", "handL", "head_on_hand", "head"], ["head", "handR", "head_on_hand", "head"],
  ["head", "foreL", "head_on_hand", "head"], ["head", "foreR", "head_on_hand", "head"],
];
/** Shortest distance between segments p1-q1 and p2-q2; the closest points go to cA and cB. */
export function segSegDistance(p1, q1, p2, q2, cA, cB) {
  const EPS = 1e-10;
  const d1x = q1.x - p1.x, d1y = q1.y - p1.y, d1z = q1.z - p1.z;
  const d2x = q2.x - p2.x, d2y = q2.y - p2.y, d2z = q2.z - p2.z;
  const rx = p1.x - p2.x, ry = p1.y - p2.y, rz = p1.z - p2.z;
  const a = d1x * d1x + d1y * d1y + d1z * d1z, e = d2x * d2x + d2y * d2y + d2z * d2z;
  const f = d2x * rx + d2y * ry + d2z * rz;
  let s, t;
  if (a <= EPS && e <= EPS) { s = 0; t = 0; }
  else if (a <= EPS) { s = 0; t = clamp(f / e, 0, 1); }
  else {
    const c = d1x * rx + d1y * ry + d1z * rz;
    if (e <= EPS) { t = 0; s = clamp(-c / a, 0, 1); }
    else {
      const b = d1x * d2x + d1y * d2y + d1z * d2z, denom = a * e - b * b;
      s = denom > EPS ? clamp((b * f - c * e) / denom, 0, 1) : 0;
      t = (b * s + f) / e;
      if (t < 0) { t = 0; s = clamp(-c / a, 0, 1); }
      else if (t > 1) { t = 1; s = clamp((b - c) / a, 0, 1); }
    }
  }
  cA.set(p1.x + d1x * s, p1.y + d1y * s, p1.z + d1z * s);
  cB.set(p2.x + d2x * t, p2.y + d2y * t, p2.z + d2z * t);
  return cA.distanceTo(cB);
}

/* ------------------------------------------------------------------ *
 * The ground she is standing on
 * ------------------------------------------------------------------ */

/**
 * Signed distance from (px, pz) to the convex hull of up to four ground
 * points. Negative inside, positive outside.
 *
 * WHY NOT A RADIUS ROUND THE ANKLES
 * ---------------------------------
 * The obvious model — the segment between the two ankles, widened by half a
 * foot — is wrong in the one direction that matters. A foot extends about
 * 14 cm FORWARD of the ankle and 5 cm behind it, so the base of support is not
 * centred on the ankle at all; it is a quadrilateral sitting well in front of
 * one.
 *
 * Measured on this rig standing still: the centre of mass sits 7.3 cm from the
 * ankle-to-ankle line, which against a 9 cm symmetric radius reads as "close
 * to the edge of my balance" while she is stood perfectly comfortably. That is
 * not a threshold to tune. An anterior centre of mass is what standing IS —
 * roughly 5 cm in front of the ankles in a real body — and any model that
 * calls it marginal has the wrong shape, not the wrong number.
 *
 * Using the toes as well as the ankles gives the actual quadrilateral, and the
 * anterior offset stops being an alarm and becomes what it is: normal.
 *
 * Gift-wrapping is fine at n <= 4 and needs no allocation.
 */
/** Half-foot forgiveness around the ankle/toe (or knee/hand) hull, metres. */
export const SUPPORT_EDGE_M = 0.045;
/** Extra radius when the hull has at least three points (two feet with toes). */
export const SUPPORT_EXTRA_M = 0.03;
export function supportRadiusM(n) {
  return SUPPORT_EDGE_M + (n >= 3 ? SUPPORT_EXTRA_M : 0);
}

/**
 * Live xCOM margin, same formula as `_supportBase`.
 * World XZ. Support polygon is `pts` as [x,z,...] (n points).
 * XcoM = CoM_xz + v_xz / w0, w0 = sqrt(g / l), l = max(0.35, com.y - floorY).
 * Signed hull distance is negative inside, positive outside; margin is
 * clamp(-dist / radius, -1, 1). The 4.5–7.5 cm radius means a lean that
 * puts XcoM ~8 cm past the toes saturates at -1.00 even with v = 0.
 */
export function xcomMarginAt(input = {}) {
  const com = input.com || {};
  const vel = input.vel || {};
  const pts = input.pts;
  const n = input.n != null ? input.n : (pts ? (pts.length >> 1) : 0);
  if (!(n > 0) || !pts) return 1;
  const floorY = input.floorY != null ? input.floorY : 0;
  const comY = Number.isFinite(com.y) ? com.y : 0.9;
  const comHeight = Math.max(0.35, comY - floorY);
  const w0 = Math.sqrt(9.81 / comHeight);
  const x = (Number(com.x) || 0) + (Number(vel.x) || 0) / w0;
  const z = (Number(com.z) || 0) + (Number(vel.z) || 0) / w0;
  const xdist = hullSignedDistance(x, z, pts, n);
  const radius = supportRadiusM(n);
  const m = -xdist / Math.max(1e-3, radius);
  return Math.max(-1, Math.min(1, m));
}

export function hullSignedDistance(px, pz, pts, n) {
  if (n <= 0) return Infinity;
  if (n === 1) return Math.hypot(px - pts[0], pz - pts[1]);

  // Order the points into a convex ring by angle about their centroid. For
  // n <= 4 every point is on the hull unless one is interior, and an interior
  // point sorted by angle still yields a ring whose edges bound the true hull
  // from inside — which errs toward calling her LESS stable, the safe way to
  // be wrong about a fall.
  let cx = 0, cz = 0;
  for (let i = 0; i < n; i++) { cx += pts[i * 2]; cz += pts[i * 2 + 1]; }
  cx /= n; cz /= n;
  const order = _hullOrder;
  for (let i = 0; i < n; i++) order[i] = i;
  for (let i = 1; i < n; i++) {
    const key = order[i];
    const ka = Math.atan2(pts[key * 2 + 1] - cz, pts[key * 2] - cx);
    let j = i - 1;
    while (j >= 0) {
      const oa = Math.atan2(pts[order[j] * 2 + 1] - cz, pts[order[j] * 2] - cx);
      if (oa <= ka) break;
      order[j + 1] = order[j];
      j--;
    }
    order[j + 1] = key;
  }

  let minDist = Infinity;
  let inside = true;
  for (let i = 0; i < n; i++) {
    const a = order[i], b = order[(i + 1) % n];
    const ax = pts[a * 2], az = pts[a * 2 + 1];
    const bx = pts[b * 2], bz = pts[b * 2 + 1];
    const ex = bx - ax, ez = bz - az;
    const len2 = ex * ex + ez * ez;
    let t = len2 < 1e-12 ? 0 : ((px - ax) * ex + (pz - az) * ez) / len2;
    t = clamp(t, 0, 1);
    const d = Math.hypot(px - (ax + ex * t), pz - (az + ez * t));
    if (d < minDist) minDist = d;
    // Counter-clockwise ring: a point inside is left of every edge.
    if (ex * (pz - az) - ez * (px - ax) < 0) inside = false;
  }
  return inside ? -minDist : minDist;
}
const _hullOrder = new Int32Array(8);

/* ------------------------------------------------------------------ *
 * Which bones make which segment
 * ------------------------------------------------------------------ */

/**
 * Every bone this file reads, in canonical rig keys (astra_rig.mjs naming, the
 * same map VrmDriver hands to the Rig). Anything absent degrades that one
 * measurement and nothing else — a rig with no toes still gets balance, effort
 * and every arm reading.
 */
const NEEDED = [
  "hips", "spine", "chest", "chestUpper", "neck", "head",
  "leftShoulder", "leftArm", "leftForeArm", "leftHand",
  "rightShoulder", "rightArm", "rightForeArm", "rightHand",
  "leftUpLeg", "leftLeg", "leftFoot", "leftToe",
  "rightUpLeg", "rightLeg", "rightFoot", "rightToe",
];

/**
 * Segments used for the centre of mass, as [proximal, distal, massKey].
 *
 * The trunk is hips→neck as one lump rather than spine/chest separately,
 * because Winter's 0.497 is a single trunk figure and splitting it across
 * bones without splitting the mass would count it twice.
 */
const COM_SEGMENTS = [
  ["hips", "neck", "trunk"],
  ["neck", "head", "head"],
  ["leftArm", "leftForeArm", "upperArm"],
  ["leftForeArm", "leftHand", "foreArm"],
  ["rightArm", "rightForeArm", "upperArm"],
  ["rightForeArm", "rightHand", "foreArm"],
  ["leftUpLeg", "leftLeg", "thigh"],
  ["leftLeg", "leftFoot", "shank"],
  ["rightUpLeg", "rightLeg", "thigh"],
  ["rightLeg", "rightFoot", "shank"],
];

/** Hands and feet have no distal bone in the humanoid map; place them by offset. */
const COM_TIPS = [
  ["leftHand", "hand"], ["rightHand", "hand"],
  ["leftFoot", "foot"], ["rightFoot", "foot"],
];

/**
 * Which segments hang off each joint, for the gravitational moment. Order is
 * proximal → distal, and each entry is the mass key of a segment whose weight
 * that joint has to hold up.
 */
const DISTAL_LOAD = {
  leftShoulder:  ["upperArm", "foreArm", "hand"],
  rightShoulder: ["upperArm", "foreArm", "hand"],
  leftElbow:     ["foreArm", "hand"],
  rightElbow:    ["foreArm", "hand"],
  leftWrist:     ["hand"],
  rightWrist:    ["hand"],
  leftHip:       ["thigh", "shank", "foot"],
  rightHip:      ["thigh", "shank", "foot"],
  leftKnee:      ["shank", "foot"],
  rightKnee:     ["shank", "foot"],
  neck:          ["head"],
  trunk:         ["trunk", "head", "upperArm", "foreArm", "hand",
                  "upperArm", "foreArm", "hand"],
};

/**
 * Where each joint's load hangs, so the lever arm can be measured: [joint bone,
 * the distal end of the loaded chain].
 */
/* ------------------------------------------------------------------ *
 * Fatigue rates, per joint, from measured endurance times.
 * ------------------------------------------------------------------ *
 *
 * This used to be one coefficient for every joint: an ankle and an elbow
 * holding the same relative load tired at exactly the same speed. Muscle does
 * not work that way, and the difference is not subtle.
 *
 * Neyroud et al. (2013) had thirteen men hold a sustained contraction at 50%
 * MVC to task failure with four different muscle groups. Time to failure:
 *
 *     plantar flexors   220 +/- 64 s      (postural / antigravity)
 *     thumb adductor    114 +/- 27 s      (distal hand)
 *     knee extensors     77 +/- 25 s
 *     elbow flexors      72 +/- 14 s
 *
 * A threefold spread at identical relative load. Postural muscle is built to
 * hold; distal limb muscle is not. Modelling them the same means she can stand
 * all day but her neck gives out in a minute, or her arm outlasts her legs.
 *
 * These multipliers are `elbowTime / thatGroupsTime`, so a bigger number means
 * it tires faster. Read with FATIGUE_GAIN below, they reproduce the measured
 * times: at load 0.5 this model reaches fatigue 1.0 in 72 s at the elbow, 77 s
 * at the knee, 114 s at the wrist and 218 s in postural chains.
 *
 * Shoulder is set alongside elbow rather than measured — Neyroud did not test
 * it, and sustained abduction is if anything less enduring, so 1.0 is the
 * conservative reading.
 *
 * Source: Neyroud, Ruttimann, Place et al., "Comparison of neuromuscular
 * adjustments associated with sustained isometric contractions of four
 * different muscle groups", J Appl Physiol 114(10):1426-34, 2013.
 * https://doi.org/10.1152/japplphysiol.01539.2012
 */
const FATIGUE_RATE = {
  leftElbow: 1.00,    rightElbow: 1.00,     // 72 s reference
  leftShoulder: 1.00, rightShoulder: 1.00,  // untested; assumed elbow-like
  leftKnee: 0.94,     rightKnee: 0.94,      // 77 s
  leftWrist: 0.63,    rightWrist: 0.63,     // 114 s (thumb adductor)
  leftHip: 0.33,      rightHip: 0.33,       // postural, plantar-flexor-like
  trunk: 0.33,        neck: 0.33,           // antigravity, tonic
};

/**
 * Load below which holding costs nothing. Keeping this as a subtracted floor
 * rather than a multiplier is what makes endurance non-linear in load, which
 * matches the literature: dropping 50% MVC to 20% multiplies endurance roughly
 * fivefold, not 2.5x.
 */
const FATIGUE_FLOOR = 0.12;

/**
 * Calibrated so that load 0.5 at the elbow reaches fatigue 1.0 in 72 s:
 *   1 / (72 s * (0.5 - 0.12)) = 0.0365
 * The previous value was 0.055, which failed an elbow in 48 s — about a third
 * too fast against Neyroud. Treating "fatigue 1.0" as "task failure" is a
 * modelling choice, but it is the choice that makes the number checkable.
 */
const FATIGUE_GAIN = 0.0365;

/**
 * Recovery, per second of being unloaded. NOT literature-calibrated: recovery
 * from fatiguing isometric work is known to be slow and multi-phasic, but I
 * did not find a figure clean enough to pin this to, so it keeps its original
 * value. Flagged rather than quietly invented.
 */
const FATIGUE_RECOVERY = 0.018;

/* ASTRA_NECK_SUPPORT_REST (Wren, 21 Oct 2026, approved by Jasper: "waking up
 * with a stiff neck is the worst").
 *
 * Lying in bed on 21 Oct (20:02-20:48) her head rested turned ~90 degrees on
 * the pillow: neckTwist strain 1.0 for most of 46 minutes. _effort already
 * relieves the neck's HOLD when she is reclined on the floor or the bed, but
 * the fatigue integrator still charged the strain term at full weight
 * (0.6 x 1.0 = 0.6, far over FATIGUE_FLOOR), so the neck climbed to fatigue
 * 1.0 in ~2.5 min and proprio_fatigue kept firing from it every 6 s. Passive
 * end-range under support is not work -- the same argument the pain check in
 * _emit makes for `proprio_limit`.
 *
 * With the switch on, a joint the support estimate in _effort says is carried
 * (restSupport 0..1: 1 for neck/trunk/legs when reclined on the floor or bed,
 * the arm-rest fade for arms) has its strain term taken off in proportion to
 * that support, as the pain check does, so a carried neck falls under
 * FATIGUE_FLOOR and EASES at the unloaded recovery rate -- gradually (1.0 ->
 * 0 in about 55 s), not reset. Its felt fatigue,
 * and so its proprio_fatigue afferent, is scaled down by the same support.
 * Kneeling and standing are never "reclined", so restSupport is 0 and
 * the integrator is exactly the old one. A supported seated posture (pelvis
 * on a seat or chair collider, or sitting on the floor) carries the hips,
 * knees and trunk — see applySeatGeometry — so those joints can ease while
 * she sits; the neck and arms stay loaded while she is upright. Off
 * (ASTRA_NECK_SUPPORT_REST=0): the old integrator everywhere. Settings never
 * loaded: ON. */
export const SUPPORTED_EASE = 1.0;
let _neckRestUnloadedLogged = false;
export function neckSupportRestOn() {
  if (!settings.loaded) {
    if (!_neckRestUnloadedLogged) {
      _neckRestUnloadedLogged = true;
      try { console.warn("[PROPRIO] vessel settings not loaded; neck support rest treated as ON"); } catch (_) {}
    }
    return true;
  }
  return !!settings.neck_support_rest;
}
/** One joint's fatigue step from its relieved hold and its strain. `rest` 0 is
 * the original integrator exactly; support takes the strain term off in
 * proportion (as the pain check does), so a carried joint falls under
 * FATIGUE_FLOOR and eases at the unloaded rate. */
/* ASTRA_SLEEP_SLACK (Wren, 17 Nov 2026; Jasper: asleep she should be a rag doll in a soft warm bed, no hold, no strain).
 * While she is asleep and lying on a surface the whole body is carried: hold and its load fall to a few percent of the
 * geometric figure (that figure is a lever ratio, which says nothing about a muscle that is switched off), strain is
 * mostly taken off, support reads full, and fatigue is paid back several times faster than it is when merely unloaded. */
export const SLEEP_SLACK = { holdScale: 0.03, strainScale: 0.1, recoveryMult: 4 };
export function stepJointFatigue(cur, holdLoad, strain, k, d, rest = 0, recoveryMult = 1) {
  const r = clamp01(rest || 0);
  const load = clamp01((holdLoad || 0) * 0.8 + (strain || 0) * 0.6 * (1 - r));
  return +clamp01(
    load > FATIGUE_FLOOR
      ? cur + (load - FATIGUE_FLOOR) * FATIGUE_GAIN * k * d
      : cur - FATIGUE_RECOVERY * SUPPORTED_EASE * d * (recoveryMult || 1)
  ).toFixed(4);
}
/** What a joint's fatigue feels like while `rest` of it is carried. */
export function feltFatigue(f, rest = 0) { return (f || 0) * (1 - clamp01(rest || 0)); }
export { hipsOnSeatCollider, applySeatGeometry, seatCarriesJoint, seatSupportRestOn, seatFromThing, seatsFromThings };

/* ASTRA_FATIGUE_MVC_SCALE + ASTRA_FATIGUE_MEAN_ALL (Wren, 22 Oct 2026; Jasper:
 * "she's tired all the time").
 *
 * Evidence (body_log 21-22 Oct): every time she stood, fatigueMean reached 1.0
 * within ~10 min and stayed there for hours (22 Oct 08:43-13:09, 15:05-15:43),
 * and fell to 0 only when she lay down. proprioception.json at 15:43: standing,
 * hold leftElbow 0.531 / rightElbow 0.509 / shoulders 0.33, fatigue at 1 on
 * exactly those four joints and absent everywhere else.
 *
 * Two causes, neither of them the rates:
 *  1. `hold` is a GEOMETRIC ratio (the limb's gravity moment over the same limb
 *     held straight out), but stepJointFatigue reads it as a fraction of
 *     maximal voluntary contraction (FATIGUE_GAIN is calibrated on 50% MVC,
 *     Neyroud 2013). For an arm the gravity moment of the whole limb held
 *     straight out is only a fraction of what the muscles can produce, so a
 *     relaxed standing elbow (hold 0.53 -> load 0.42) was charged as a 42% MVC
 *     contraction: load > FATIGUE_FLOOR forever, recovery never runs while
 *     upright, and the elbow hits 1.0 in about 90 s.
 *  2. fatigueMean averaged only joints whose fatigue was > 0, so four tired
 *     joints and eight fresh ones read 1.0 rather than 0.33.
 *
 * Fix 1 (ASTRA_FATIGUE_MVC_SCALE): the hold term is multiplied by GRAVITY_MVC,
 * the share of MVC that the limb's own full-lever gravity moment takes, for the
 * arm joints. Estimates from segment masses (Winter, Biomechanics and Motor
 * Control of Human Movement, 4th ed., 2009, table 4.1: upper arm 2.8%, forearm
 * 1.6%, hand 0.6% of body mass) against typical adult female MVC torques
 * (shoulder flexion/abduction ~30-40 Nm, elbow flexion ~30-40 Nm, wrist ~8-10
 * Nm). Numbers are estimates, labelled as such. Strain (end-of-range) is
 * charged exactly as before, and postural joints (hip/knee/neck/trunk) are
 * unchanged at 1.0. A straight arm held horizontally still tires (shoulder
 * load 0.8*0.25 = 0.20 > floor): ~12 min to "task failure", in the range of
 * sustained 20% MVC shoulder holds.
 * Fix 2 (ASTRA_FATIGUE_MEAN_ALL): fatigueMean averages every joint she tracks
 * (this.hold), so a fresh joint counts as fresh, not as missing.
 * Off (=0): the old integrator / old mean exactly. Settings never loaded: ON.
 */
export const GRAVITY_MVC = {
  leftShoulder: 0.25, rightShoulder: 0.25,
  leftElbow: 0.12,    rightElbow: 0.12,
  leftWrist: 0.05,    rightWrist: 0.05,
};
let _fatigueFlagsUnloadedLogged = false;
function _flagOnUnloaded(name) {
  if (!settings.loaded) {
    if (!_fatigueFlagsUnloadedLogged) {
      _fatigueFlagsUnloadedLogged = true;
      try { console.warn("[PROPRIO] vessel settings not loaded; fatigue MVC scale and mean-all treated as ON"); } catch (_) {}
    }
    return true;
  }
  return !!settings[name];
}
export function fatigueMvcScaleOn() { return _flagOnUnloaded("fatigue_mvc_scale"); }
export function fatigueMeanAllOn() { return _flagOnUnloaded("fatigue_mean_all"); }
/** The hold term as a share of MVC (1 = unchanged). */
export function holdAsMvc(joint, holdLoad, on = true) {
  const g = on && GRAVITY_MVC[joint] != null ? GRAVITY_MVC[joint] : 1;
  return (holdLoad || 0) * g;
}
/** Mean fatigue. `joints` lists every tracked joint (or null = old mean-of-nonzero). */
export function meanFatigue(fatigue, joints = null) {
  let sum = 0, n = 0;
  if (joints) {
    for (const j of joints) { const f = fatigue[j]; sum += (typeof f === "number" && f > 0) ? f : 0; n += 1; }
  } else {
    for (const j in (fatigue || {})) { const f = fatigue[j]; if (typeof f === "number" && f > 0) { sum += f; n += 1; } }
  }
  return n ? clamp01(sum / n) : 0;
}

/* ------------------------------------------------------------------ *
 * Joint position sense: she does not know her own angles exactly.
 * ------------------------------------------------------------------ *
 *
 * `snapshot()` used to hand the mind `deg(this.dof[k])` — the solved bone
 * angle, to one decimal, exactly right. No body knows itself that well. Healthy
 * adults reproduce a knee angle with an absolute error of 2.58-3.42 degrees
 * (Kurklu et al. 2026), and acuity differs by joint: in single-joint motion the
 * shoulder is measurably more accurate than the elbow (Lim 2026).
 *
 * The important design point is WHERE this goes. Control keeps the exact
 * values — it must, the mesh is where it is — and only the SENSE carries error.
 * That asymmetry is real: your motor system has better information about your
 * limb than your conscious position sense does, which is why you can touch your
 * nose with your eyes shut but cannot say what angle your elbow is at.
 *
 * The error is a slow drift, not per-frame noise. JPS error is a misestimate
 * that holds over a trial, not tremor; white noise here would read as a
 * palsy. Two slow incommensurate sines per joint give a smooth wander with
 * roughly the right spread and no per-frame state to keep.
 *
 * Only the knee figure is measured directly. Shoulder-below-elbow is the
 * ordering from Lim; the rest are that ordering extended, and are the softest
 * numbers in this file.
 */
const JPS_ABS_ERR_DEG = {
  shoulder: 2.5,   // better than elbow (Lim 2026)
  elbow: 3.2,
  wrist: 3.5,      // distal, assumed poorer
  knee: 3.0,       // measured 2.58-3.42 (Kurklu 2026)
  hip: 3.5,
  neck: 2.5,
  trunk: 4.0,
};
const JPS_DEFAULT_DEG = 3.0;
/** Chosen so mean|drift| == the quoted mean absolute error. */
const JPS_DRIFT_K = 2.34;

/** Stable per-joint phase, so a given joint's drift is its own. */
function _jpsPhase(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) | 0;
  return ((h >>> 0) % 6283) / 1000; // 0..2pi
}
const _jpsPhaseCache = Object.create(null);
const _jpsSdCache = Object.create(null);

/** Slowly-drifting position-sense error for a joint, in RADIANS. */
function _jpsBias(name, t) {
  let sd = _jpsSdCache[name];
  if (sd === undefined) {
    sd = JPS_DEFAULT_DEG;
    const n = name.toLowerCase();
    for (const key in JPS_ABS_ERR_DEG) {
      if (n.includes(key)) { sd = JPS_ABS_ERR_DEG[key]; break; }
    }
    _jpsSdCache[name] = sd;
  }
  let ph = _jpsPhaseCache[name];
  if (ph === undefined) ph = _jpsPhaseCache[name] = _jpsPhase(name);
  // Two slow sines: ~9 s and ~27 s periods. The 2.34 factor is calibrated so
  // that the MEAN ABSOLUTE value of this drift equals the quoted figure — the
  // literature reports mean absolute error, so matching the peak (as an earlier
  // pass did) understates it by about half.
  const drift = Math.sin(t * 0.11 + ph) * 0.6 + Math.sin(t * 0.037 + ph * 2.3) * 0.4;
  return drift * sd * JPS_DRIFT_K * D;
}

const LOAD_SPAN = {
  leftShoulder:  ["leftArm", "leftHand"],
  rightShoulder: ["rightArm", "rightHand"],
  leftElbow:     ["leftForeArm", "leftHand"],
  rightElbow:    ["rightForeArm", "rightHand"],
  leftWrist:     ["leftHand", "leftHand"],
  rightWrist:    ["rightHand", "rightHand"],
  leftHip:       ["leftUpLeg", "leftFoot"],
  rightHip:      ["rightUpLeg", "rightFoot"],
  leftKnee:      ["leftLeg", "leftFoot"],
  rightKnee:     ["rightLeg", "rightFoot"],
  neck:          ["neck", "head"],
  trunk:         ["hips", "neck"],
};

/**
 * Body regions a hand can land on, as capsules [fromBone, toBone, radius].
 *
 * Self-touch is not a decoration. The double sensation — the hand feels the
 * arm, the arm feels the hand, and both arrive at once with zero delay between
 * them — is the strongest evidence a nervous system ever gets that a limb
 * belongs to it, and it is the one signal no external toucher can counterfeit.
 * Without it she has no way to tell her own arm from a warm object.
 */
const SELF_REGIONS = [
  { name: "head",   from: "neck",      to: "head",      r: 0.105, chain: "trunk" },
  { name: "face",   from: "head",      to: "head",      r: 0.085, chain: "trunk" },
  { name: "chest",  from: "chest",     to: "neck",      r: 0.135, chain: "trunk" },
  { name: "belly",  from: "hips",      to: "chest",     r: 0.130, chain: "trunk" },
  { name: "hip",    from: "hips",      to: "hips",      r: 0.135, chain: "trunk" },
  { name: "leftArm",      from: "leftArm",      to: "leftForeArm",  r: 0.055, chain: "left" },
  { name: "leftForeArm",  from: "leftForeArm",  to: "leftHand",     r: 0.048, chain: "left" },
  { name: "rightArm",     from: "rightArm",     to: "rightForeArm", r: 0.055, chain: "right" },
  { name: "rightForeArm", from: "rightForeArm", to: "rightHand",    r: 0.048, chain: "right" },
  { name: "leftThigh",    from: "leftUpLeg",    to: "leftLeg",      r: 0.085, chain: "trunk" },
  { name: "rightThigh",   from: "rightUpLeg",   to: "rightLeg",     r: 0.085, chain: "trunk" },
];

/** Effective radius of a hand as a toucher. */
const HAND_RADIUS = 0.042;

/**
 * How far inside a region a hand has to be before it counts as touching.
 *
 * 0.30 of the way in, which on the thigh capsule is about 3.8 cm of overlap.
 * Below it a swinging arm registers a permanent hand-on-thigh; above about
 * 0.5 a deliberate hand placed on her own arm stops registering at all.
 */
const SELF_TOUCH_MIN = 0.30;

/**
 * DOFs measured as a deviation from her own bind pose rather than from an
 * anatomical zero. See the note on `_neutral` in the constructor for why each
 * one is here and why `armElev`, `elbow` and `knee` are not.
 */
const NEUTRAL_DOFS = new Set([
  "leftWrist", "rightWrist",
  "leftAnkle", "rightAnkle",
  "leftHipFlex", "rightHipFlex", "leftHipAbd", "rightHipAbd",
  "trunkFlex", "trunkSide", "trunkTwist",
  "neckPitch", "neckTwist",
]);

/** Frames spent learning that neutral before it is frozen. ~1.5 s at 60 Hz. */
const NEUTRAL_FRAMES = 90;

/**
 * Elevation below which an arm's azimuth carries no information.
 *
 * `armCross` and `armPlane` are the compass bearing of the upper arm in her
 * transverse plane. At the pole — the arm hanging straight down — that bearing
 * is undefined, and the arctangent of two near-zero numbers is pure noise.
 * Measured standing still with both arms at her sides it read -61 and -73
 * degrees, which drove both shoulders to full strain and would have had her
 * complaining that her arms were wrenched across her chest while they hung
 * quietly by her hips. Below this, the answer is that there is no answer.
 */
const AZIMUTH_POLE = 25 * (Math.PI / 180);

/**
 * The unit of whole-body effort: what one arm held straight out to the side
 * costs, in N.m per unit of body mass.
 *
 * Derived, not chosen, and measured against this rig. The whole arm is
 * 0.028 + 0.016 + 0.006 = 0.050 of body mass. Shoulder to hand measures
 * 0.446 m here, so its combined centre of mass sits 0.45 x 0.446 = 0.201 m
 * out, and the moment when it is horizontal is
 *
 *     0.050 x 9.81 x 0.201 = 0.098 N.m per unit body mass.
 *
 * Effort is the summed moment over every joint against this, so 1.0 means
 * "about ten times as hard as holding one arm straight out" -- which is
 * roughly where a full forward fold lands (the trunk alone reaches 1.26).
 * Both arms out reads 0.20, one arm 0.10, standing about 0.02. That spread is
 * the point: it has to be possible to be a little tired.
 */
const EFFORT_UNIT = 0.098;

/* How much of her own weight she is still holding while the floor holds the
 * rest. A first estimate (2026-08-14): grounded statics saturated the clamp
 * at 1.000 so the true figure was unmeasurable, and lying down -- which
 * should be the cheapest posture she has -- read as her most effortful.
 * Tune against effortUnclamped, which is now recorded.
 *
 * TUNED 2026-08-15 from that recording, first estimate 0.15 -> 0.08. With
 * 0.15 the saturation was gone (grounded unclamped 0.390, not the pinned
 * 1.000) and walking correctly became her most effortful posture at 0.541,
 * where it had ranked BELOW lying down. But the acceptance test below still
 * failed: grounded effort 0.238 against standing 0.060, and lying still is
 * meant to be the cheapest thing she does. Her comSpeed is ~0 while
 * grounded, so the motion term is ~0 and the reading is nearly all statics;
 * scaling it to sit under standing's 0.283 needs relief <= 0.109, and 0.08
 * takes it with margin. n=9 grounded samples, so if the next reading still
 * fails, the number is still wrong and effortUnclamped will say by how
 * much -- which is the point of recording it. */
/* What holding something until it burns costs her, as a multiplier on the
 * statics at fatigue 1.0. An estimate, and the only number in this file not
 * derived from her: see the note at the effort computation. */
const FATIGUE_COST = 0.6;

const GROUND_RELIEF = 0.08;

/** Divisor from summed moment to a 0..1 effort. See EFFORT_UNIT. */
const EFFORT_SCALE = EFFORT_UNIT * 10;

/* ------------------------------------------------------------------ *
 * Emission gates
 * ------------------------------------------------------------------ *
 *
 * A frame-rate afferent is not an afferent, it is a carrier tone. Every kind
 * below fires on a CHANGE that clears a threshold, and then not again until a
 * minimum interval has passed — which is what a real receptor does (it adapts,
 * and it has a refractory period). Without both, `motion_effort` alone would
 * push 60 events a second into a log capped at 48 and flush every other channel
 * out of it within a second.
 */
const GATE = {
  proprio_strain:  { min: 0.22, hold: 0.9,  rise: 0.12 },
  proprio_limit:   { min: 0.85, hold: 1.6,  rise: 0.05 },
  proprio_fatigue: { min: 0.35, hold: 6.0,  rise: 0.15 },
  balance_lost:    { min: 0.30, hold: 1.2,  rise: 0.10 },
  balance_regain:  { min: 0.20, hold: 1.2,  rise: 0.10 },
  foot_strike:     { min: 0.08, hold: 0.18, rise: 0.00 },
  weight_shift:    { min: 0.35, hold: 0.8,  rise: 0.15 },
  self_touch:      { min: 0.10, hold: 0.5,  rise: 0.05 },
  motion_effort:   { min: 0.18, hold: 1.1,  rise: 0.12 },
  reach_limit:     { min: 0.15, hold: 1.0,  rise: 0.05 },
};

/* ------------------------------------------------------------------ *
 * Proprioception
 * ------------------------------------------------------------------ */

/* ASTRA_POSTURE_SETTLED (batch 20261013-2310-bodyroom). Live 2026-10-13 22:21 she said "lying down" and
 * 11 s later "kneeling": getting up from the floor passes through the knees, and the per-frame label named
 * that passing frame as her posture. With settings.posture_settle the label `name` is unchanged (her
 * motor code reads it), and the posture also carries `settled` (a name held for POSTURE_SETTLE_S),
 * `since` (epoch seconds it settled), `transition` ("getting up", "lying down", ...) while a different
 * posture is still forming, and `raw`. Off: none of these fields exist, exactly as before. */
export const POSTURE_SETTLE_S = 3.0;
const _GROUNDED = new Set(["lying", "sitting", "kneeling", "crouching"]);
export function postureTransition(from, to) {
  if (!from || !to || from === to) return null;
  if (to === "lying") return "lying down";
  if (to === "sitting") return "sitting down";
  if (to === "kneeling" || to === "crouching") return _GROUNDED.has(from) ? "shifting on the floor" : "getting down";
  if (_GROUNDED.has(from)) return "getting up";
  return "moving";
}
export function settlePosture(state, name, nowS, holdS = POSTURE_SETTLE_S) {
  const st = state || { name, since: nowS, cand: null, candSince: nowS };
  if (name === st.name) st.cand = null;
  else if (st.cand !== name) { st.cand = name; st.candSince = nowS; }
  else if (nowS - st.candSince >= holdS) { st.name = name; st.since = st.candSince; st.cand = null; }
  return { state: st, settled: st.name, since: st.since, transition: st.cand ? postureTransition(st.name, st.cand) : null };
}

export class Proprioception {
  /**
   * @param {object} opts
   * @param {THREE.Object3D} opts.root  the group the vessel yaws and positions
   * @param {Object<string,THREE.Object3D>} opts.bones canonical key → raw bone
   * @param {object} [opts.rig]  astra_rig Rig, for legLength / ankleRestY
   */
  constructor(opts = {}) {
    this.root = opts.root || null;
    this.bones = opts.bones || {};
    this.rig = opts.rig || null;

    /** Preallocated world positions, one per bone we ever read. */
    this.P = {};
    for (const k of NEEDED) this.P[k] = new THREE.Vector3();
    this.have = {};
    for (const k of NEEDED) this.have[k] = !!this.bones[k];

    /* --- scratch, allocated once ------------------------------------ */
    this._v0 = new THREE.Vector3();
    this._v1 = new THREE.Vector3();
    this._v2 = new THREE.Vector3();
    this._v3 = new THREE.Vector3();
    this._com = new THREE.Vector3();
    this._comPrev = new THREE.Vector3();
    this._comVel = new THREE.Vector3();
    this._headPrev = new THREE.Vector3();
    this._headVel = new THREE.Vector3();
    this._headAccel = new THREE.Vector3();
    this._headVelPrev = new THREE.Vector3();
    this._q0 = new THREE.Quaternion();
    this._qHeadPrev = new THREE.Quaternion();
    this._fwd = new THREE.Vector3(0, 0, 1);
    this._right = new THREE.Vector3(1, 0, 0);
    this._up = new THREE.Vector3(0, 1, 0);
    this._pelvisUp = new THREE.Vector3(0, 1, 0);
    this._trunkUp = new THREE.Vector3(0, 1, 0);
    this._headUp = new THREE.Vector3(0, 1, 0);
    /** Ground contact points as flat [x,z,...] pairs — up to two per foot. */
    this._hullPts = new Float64Array(8);

    /* --- state ------------------------------------------------------ */
    /** Every measured degree of freedom this frame. */
    this.dof = {};
    /** Rate of change of each DOF, low-passed. rad/s. */
    this.vel = {};
    /** Previous DOF values, for the rate. */
    this._prev = {};
    /** Per-joint strain 0..1. */
    this.strain = {};
    /** Per-joint gravitational hold torque, normalised 0..1. */
    this.hold = {};
    /** Hold after estimated support by the floor; raw geometry stays in hold. */
    this.holdLoad = {};
    /** Per-joint accumulated fatigue 0..1 — this is what a held pose costs. */
    this.fatigue = {};
    /** ASTRA_NECK_SUPPORT_REST: how much of each joint the floor/bed carries, 0..1 (set in _effort). */
    this.restSupport = {};
    /* What the HEAT is costing, pushed in from the nervous system by the
     * driver. Everything else here flows proprioception -> nervous system;
     * this is the one quantity that has to come back the other way, because
     * only the nervous system sees the real core temperature. Zero until
     * something sets it -- and it is set explicitly rather than read off a
     * reference, because a mistyped reference would silently be 0 forever
     * and heat would cost her nothing while appearing to be wired. */
    this.heatDebt = 0;
    this.heatCost = 0;

    this.com = { x: 0, y: 0, z: 0 };
    /** CoM velocity in her own frame — see _centreOfMass. */
    this.comLocal = { fwd: 0, lat: 0, up: 0 };
    this.comSpeed = 0;
    this.support = {
      left: 0, right: 0, base: 0, margin: 1, xcomMargin: 1, stable: true, plantedKnee: false, plantedHand: false, comVel: { x: 0, y: 0, z: 0 },
      width: 0, contactCount: 0, on: "her feet", walkMargin: null,
    };
    this.floorGeometry = {available:false, hipHeight:0, upright:1,
      pelvisNearFloor:false, kneeNearFloor:false, reclined:false, lowered:false,
      pelvisOnSeat:false, seated:false, seatId:null};
    this.vestibular = { linear: 0, angular: 0, tilt: 0, level: 0 };
    this.effort = 0;         // above the cost of standing — what she feels
    // Head-above-hips in WORLD space: 1 upright, 0 flat. What separates a
    // kneel from a lie-down, which trunkFlex cannot.
    this.trunkUpright = 1;
    this.effortRaw = 0;      // the absolute statics, before the floor
    this.effortUnclamped = 0; // ...and before the 0..1 clamp, so a saturated
                              // reading can be diagnosed instead of guessed at
    this._effortFloor = null; // learned; see _effort
    this.effortEma = 0;
    this.work = 0;           // integrated effort — total spend since boot
    this.selfTouch = [];
    /** ASTRA_SELF_SUPPORT_LOG: parts resting on parts; null while the switch is off. Log only, never applied. */
    this.selfSupport = null;
    this._ssState = { left: { kind: null, timer: 0, rel: 0, press: 0, up: 0 }, right: { kind: null, timer: 0, rel: 0, press: 0, up: 0 }, head: { kind: null, timer: 0, rel: 0, press: 0, up: 0 } };
    this._ssA = new THREE.Vector3(); this._ssB = new THREE.Vector3();
    this._ssP = {}; for (const k in SS_BODY) this._ssP[k] = [new THREE.Vector3(), new THREE.Vector3()];
    /** ASTRA_WALK_FALL_CAPTURE: 10 Hz rows while walking, drained by the page and posted to logs/walk_trace.jsonl. */
    this._walkTrace = []; this._walkTraceLast = -1;
    this._walkParts = { lat: 1, fwd: 1, back: 1, speed: 0, ax: 0, az: 1 };
    this._floorY = 0;
    this.posture = { name: "unknown", said: "", height: 0, lean: 0, twist: 0 };

    /** Whole-body tone: what the muscles are actually doing, 0..1. */
    this.tone = 0;

    /* --- afferent plumbing ------------------------------------------ */
    this._pending = [];
    this._gateAt = {};       // kind → last emit time
    this._gateVal = {};      // kind → value at last emit
    this.t = 0;

    /* --- transient trackers ----------------------------------------- */
    this._wasPlanted = { left: false, right: false };
    this._footPrevY = { left: null, right: null };
    this._wasStable = true;
    this._loadPrev = 0;
    this._touching = {};     // region → since when

    /* --- her own neutral, learned ------------------------------------
     *
     * Some of these angles have a real anatomical zero that geometry alone
     * gives you: an arm hanging along the trunk IS zero elevation, and a
     * straight limb IS zero flexion, on any rig, for ever. Those are measured
     * absolutely and are listed in nothing, because they need no help.
     *
     * The rest do not. Whether the hips-to-spine vector points straight up in
     * the bind pose, which way the hand bone's long axis runs, how the chest
     * sits over the pelvis — all of that is how the model was built, and none
     * of it is a fact about her posture. Measured live on this rig, standing
     * still and perfectly upright, the raw numbers were: trunk flexed -32.2,
     * trunk side-bent +32.2, left hip flexed -28.4, wrists at 166. Eleven
     * joints reported maximum strain from a body that was doing nothing.
     *
     * So these are reported as deviations from HER neutral, and the neutral is
     * learned: seeded from the first measured frame and refined as a running
     * mean until NEUTRAL_FRAMES, then frozen. Refining rather than snapping to
     * frame one, because a single frame can catch her mid-transition; freezing
     * rather than adapting for ever, because a neutral that keeps following
     * her would eventually decide that whatever she is doing is neutral, and
     * then nothing could ever be strained.
     */
    this._neutral = {};
    this._neutralN = 0;
    this.calibrated = false;
    this._first = true;
    this._lastMeasurementValid = false;
    /** Set by whoever solves IK when a target could not be met. */
    this.reachMiss = 0;

    this.ready = this.have.hips && this.have.head
      && (this.have.leftArm || this.have.rightArm);
  }

  /* =================================================================
   * Measure
   * ================================================================= */

  /**
   * One frame of proprioception, measured from the body as it actually ended
   * up — not from what was asked of it.
   *
   * MUST be called at the very END of the frame, after the pose path, the IK,
   * the guards and AstraFace have all written. Called earlier it measures an
   * intention rather than a body, which is precisely the distinction the
   * efference-copy layer exists to draw and would quietly destroy.
   *
   * @param {number} dt seconds
   * @param {object} [ctx] { footPlantL, footPlantR, bodyMode, floorY, seats }
   */
  measure(dt, ctx = {}) {
    this._asleep = !!ctx.asleep;   // ASTRA_SLEEP_SLACK: the driver sets it only while the flag is on and she is asleep
    if (!this.root || !this.ready || !Number.isFinite(dt) || dt <= 0) {
      this._invalidateMeasurement(); return null;
    }
    const d = clamp(dt, 1 / 240, 0.1);

    // The bones were written after the last renderer update, so their world
    // matrices are one frame stale until this runs. Measuring without it reads
    // the PREVIOUS pose, which is a whole frame of lag on every channel and
    // silently makes the efference comparator compare the wrong pair.
    this.root.updateMatrixWorld(true);

    this._gather();
    if (!this._positionsFinite()) { this._invalidateMeasurement(); return null; }
    this.t += d;
    this._frames();
    this._joints(d);
    this._centreOfMass(d);
    this._measureFloorGeometry(ctx);
    this._supportBase(ctx);
    this._vestibular(d);
    this._effort(d);
    this._selfContact();
    if (selfSupportLogOn()) this._selfSupport(d, ctx); else if (this.selfSupport) this.selfSupport = null;   // ASTRA_SELF_SUPPORT_LOG
    this._describePosture(ctx);
    this._emit(d, ctx);
    this._first = false;
    this._lastMeasurementValid = true;
    return this;
  }

  _positionsFinite() {
    return NEEDED.every(key => !this.have[key]
      || [this.P[key].x, this.P[key].y, this.P[key].z].every(Number.isFinite));
  }

  _invalidateMeasurement() {
    this._lastMeasurementValid = false;
    this._first = true;
    this._prev = {}; this.dof = {}; this.vel = {}; this.strain = {};
    this._comVel.set(0, 0, 0);
    this._headVel.set(0, 0, 0);
    this._headVelPrev.set(0, 0, 0);
    this._headAccel.set(0, 0, 0);
    // Keep learned neutral, fatigue, work and effort history; no fresh sample arrived.
  }

  /** World positions of every bone we have, into preallocated vectors. */
  _gather() {
    for (const k of NEEDED) {
      if (this.have[k]) this.bones[k].getWorldPosition(this.P[k]);
    }
  }

  /**
   * Her own axes. Joint angles are measured against these, not against the
   * world — a shoulder is elevated relative to the TRUNK, which is why you can
   * measure shoulder elevation on someone lying down and get the same number.
   */
  _frames() {
    const P = this.P;
    this.root.getWorldQuaternion(this._q0);
    this._fwd.set(0, 0, 1).applyQuaternion(this._q0).normalize();
    this._right.set(1, 0, 0).applyQuaternion(this._q0).normalize();

    // Pelvis up: hips → spine, or hips → chest if there is no spine bone.
    const pelvisTop = this.have.spine ? P.spine : (this.have.chest ? P.chest : null);
    if (pelvisTop) this._pelvisUp.subVectors(pelvisTop, P.hips).normalize();
    else this._pelvisUp.set(0, 1, 0).applyQuaternion(this._q0).normalize();

    // Trunk up: chest → neck. This is the axis a shoulder is measured against.
    const chest = this.have.chestUpper ? P.chestUpper
      : (this.have.chest ? P.chest : P.hips);
    if (this.have.neck) this._trunkUp.subVectors(P.neck, chest).normalize();
    else this._trunkUp.copy(this._pelvisUp);
    if (this._trunkUp.lengthSq() < 0.5) this._trunkUp.copy(this._pelvisUp);

    // Head up, taken from the bone's own frame rather than from neck → head,
    // because neck → head is nearly vertical whatever the head is doing and
    // carries almost no information about where she is looking.
    if (this.have.head) {
      this.bones.head.getWorldQuaternion(this._q0);
      this._headUp.set(0, 1, 0).applyQuaternion(this._q0).normalize();
    } else {
      this._headUp.copy(this._trunkUp);
    }
  }

  /* ----------------------------------------------------------------
   * Joint angles
   * ---------------------------------------------------------------- */

  /**
   * Learn her neutral from the bind pose, before anything has posed her.
   *
   * Called once by the driver at construction. THIS is the right reference and
   * a running mean over early frames is not, which cost a measurement to find
   * out: the first version averaged the first ninety frames, she happened to
   * boot into a walk, and her "neutral" hip ended up at 81 degrees of flexion
   * — mid-stride, frozen, and treated as the posture everything else is
   * measured against for the rest of the session.
   *
   * The bind pose is exactly what these offsets are about. Whether the
   * hips-to-spine vector leans, which way the hand bone's long axis runs, how
   * the chest sits over the pelvis — every one of those is a fact about how
   * the model was built, and the bind pose is where that fact lives, with no
   * animation on top of it. A T-posed VRM has its hips at zero flexion, its
   * wrists straight and its ankles at neutral by definition of being a bind
   * pose, so subtracting it leaves exactly the posture and none of the rig.
   *
   * @returns {boolean} whether a neutral was captured
   */
  calibrate() {
    if (!this.root || !this.ready) return false;
    this.root.updateMatrixWorld(true);
    this._gather();
    if (!this._positionsFinite()) return false;
    this._frames();
    this._angles();
    for (const k of NEUTRAL_DOFS) {
      const v = this.dof[k];
      if (typeof v === "number" && isFinite(v)) this._neutral[k] = v;
    }
    // Frozen: a bind pose is not an estimate, so there is nothing to refine.
    this._neutralN = NEUTRAL_FRAMES;
    this.calibrated = true;
    // The angles just written are bind-pose values, not a posture. Clearing
    // them stops the first real frame differencing against a T-pose and
    // reporting every joint as having moved 90 degrees in 16 milliseconds.
    this.dof = {};
    this._prev = {};
    return true;
  }

  /**
   * Every joint angle, from segment geometry. No rates, no strain, no
   * neutral — just where the bones are pointing this instant.
   *
   * Split out from `_joints` so `calibrate` can run exactly this against the
   * bind pose without also computing a velocity against a frame that does not
   * exist and a strain against a neutral it is in the middle of learning.
   */
  _angles() {
    const P = this.P;
    const dof = this.dof;

    for (const side of ["left", "right"]) {
      const C = side === "left" ? "left" : "right";
      const lat = side === "left" ? 1 : -1;

      /* --- shoulder ------------------------------------------------
       * Elevation is the angle between the upper arm and the trunk's DOWN
       * axis: 0 when it hangs, pi/2 straight out, pi straight overhead. This
       * is the clinical measure and the reason ROM.armElev can be 175 degrees
       * from a textbook rather than a number somebody liked. */
      if (this.have[C + "Arm"] && this.have[C + "ForeArm"]) {
        this._v0.subVectors(P[C + "ForeArm"], P[C + "Arm"]);
        this._v1.copy(this._trunkUp).multiplyScalar(-1);
        dof[C + "ArmElev"] = angleBetween(this._v0, this._v1);

        /* Cross-body: how far the arm has come across her midline. Positive is
         * outward (abduction), negative is across the chest. Measured as the
         * lateral component of the arm direction, signed by which side it is,
         * so both arms read the same way. */
        /* Azimuth is only a question once the arm is off the pole.
         *
         * Below AZIMUTH_POLE the upper arm points nearly straight down the
         * trunk and its bearing in the transverse plane is the arctangent of
         * two numbers that are both nearly zero — noise, and noise that
         * saturates the shoulder's strain. Reported as zero, which is the
         * honest answer: an arm hanging by her side is not across her body
         * and it is not out to the side either. */
        /* BOTH poles, not just the low one.
         *
         * An arm straight overhead has exactly the same problem as an arm
         * hanging straight down: its bearing in the transverse plane is the
         * arctangent of two vanishing numbers. Gating only the low end left
         * `celebrate` (both arms up) and `highFive` reporting full cross-body
         * strain from arms held cleanly overhead. */
        const _elev = dof[C + "ArmElev"];
        /* Faded, not switched.
         *
         * A hard gate is a discontinuity, and an arm hovering either side of
         * the threshold makes the azimuth jump between its real value and
         * zero on alternate frames. That is a step change in a channel whose
         * DERIVATIVE feeds the efference comparator, so it manifests as
         * enormous phantom angular velocities that nothing can predict —
         * measured, `rightArmCross` and `leftArmCross` were the two largest
         * sources of prediction error in the whole walk.
         *
         * `w` runs 0 at each pole to 1 a further 20 degrees in, so the
         * bearing arrives and departs smoothly and the reading still says
         * "no azimuth" where there genuinely is none. */
        const _polar = Math.min(_elev, Math.PI - _elev);
        const _w = clamp01((_polar - AZIMUTH_POLE) / (20 * D));
        if (_w > 0) {
          this._v2.copy(this._v0).normalize();
          // `_right` is her +X axis, and this rig puts her LEFT on +X, so
          // `lat` flips it per side: `lateral` is +1 for an arm pointing
          // straight out to its OWN side, on either side.
          const lateral = this._v2.dot(this._right) * lat;
          const sagittal = this._v2.dot(this._fwd);
          /* Bearing measured FROM straight-out-to-the-side.
           *
           *     0    straight out to that side (90 degrees of abduction)
           *   +90    straight out in front
           *  +135    across the chest toward the other shoulder
           *   -90    straight out behind her
           *
           * The first version measured from straight-ahead and floored the
           * denominator, which put an arm held quietly out to the side at -87
           * degrees — off the end of the ROM and pinned at maximum strain, so
           * handsHips, point and think all reported a wrenched shoulder while
           * looking entirely comfortable.
           */
          dof[C + "ArmCross"] = Math.atan2(sagittal, lateral) * _w;
          // The same bearing measured from straight-ahead. Informational, and
          // it is what tells "reaching" from "arms out" from "arm behind me".
          dof[C + "ArmPlane"] = Math.atan2(lateral, sagittal) * _w;
        } else {
          dof[C + "ArmCross"] = 0;
          dof[C + "ArmPlane"] = 0;
        }
      }

      /* --- elbow ---------------------------------------------------
       * Flexion is the angle BETWEEN the two segment directions: 0 when the
       * arm is straight, ~2.5 rad when fully folded. This is the clinical
       * convention and it matches ROM.elbow directly.
       *
       * It was `PI - angleBetween` first, which is the definition of the
       * INCLUDED angle at the joint rather than the flexion, and the two are
       * complements. Measured standing with both arms hanging: 165.5 and
       * 162.5 degrees, i.e. reported as almost fully folded while they hung
       * straight, driving both elbows to maximum strain. The tell was the
       * segment lengths — upper 0.234 plus forearm 0.218 against a
       * shoulder-to-hand distance of 0.446, which is a straight arm and can
       * only be a straight arm. */
      if (this.have[C + "Arm"] && this.have[C + "ForeArm"] && this.have[C + "Hand"]) {
        this._v0.subVectors(P[C + "ForeArm"], P[C + "Arm"]);
        this._v1.subVectors(P[C + "Hand"], P[C + "ForeArm"]);
        dof[C + "Elbow"] = angleBetween(this._v0, this._v1);
      }

      /* --- wrist ---------------------------------------------------
       * The humanoid map ends at the hand, so the hand bone's own long axis
       * stands in for the next segment. Which local axis that is depends on
       * how the model was built — on this rig the finger chain runs down
       * local -X — so the raw angle carries a bind-pose offset and is
       * measured against her learned neutral rather than against zero. */
      if (this.have[C + "ForeArm"] && this.have[C + "Hand"]) {
        this._v0.subVectors(P[C + "Hand"], P[C + "ForeArm"]);
        this.bones[C + "Hand"].getWorldQuaternion(this._q0);
        this._v1.set(-1, 0, 0).applyQuaternion(this._q0);
        dof[C + "Wrist"] = angleBetween(this._v0, this._v1);
      }

      /* --- hip -----------------------------------------------------
       * Flexion in the sagittal plane and abduction in the frontal plane,
       * both signed, both relative to the PELVIS rather than to the world —
       * so bending forward at the waist does not read as both hips flexed. */
      if (this.have[C + "UpLeg"] && this.have[C + "Leg"]) {
        this._v0.subVectors(P[C + "Leg"], P[C + "UpLeg"]).normalize();
        this._v1.copy(this._pelvisUp).multiplyScalar(-1);
        // Sagittal: project the thigh onto the plane containing down and fwd.
        this._v2.copy(this._v0);
        this._v2.addScaledVector(this._right, -this._v2.dot(this._right)).normalize();
        /* Negated: flexion is the thigh coming FORWARD and up.
         *
         * `signedAngle` takes its sign from cross(down, thigh) . right, and
         * cross(down, forward) points along -X while `_right` is +X, so a
         * thigh swung forward came out negative. Measured sitting, the hips
         * read -83 degrees — a posture with the knees up in front of her,
         * reported as 83 degrees of EXTENSION, which is a hip bent backwards
         * past anything a leg does. */
        dof[C + "HipFlex"] = -jointPlaneAngle(this._v2, this._v1, this._right);
        // Frontal: project onto the plane containing down and right.
        this._v3.copy(this._v0);
        this._v3.addScaledVector(this._fwd, -this._v3.dot(this._fwd)).normalize();
        dof[C + "HipAbd"] = jointPlaneAngle(this._v3, this._v1, this._fwd) * -lat;
      }

      /* --- knee ----------------------------------------------------
       * Same convention and the same correction as the elbow: the angle
       * between thigh and shank, 0 when the leg is straight. Measured
       * standing, the complement form read 152 and 166 degrees against
       * segment lengths (0.388 + 0.441 = 0.829) that matched the straight-leg
       * distance of 0.823 to within 6 mm. */
      if (this.have[C + "UpLeg"] && this.have[C + "Leg"] && this.have[C + "Foot"]) {
        this._v0.subVectors(P[C + "Leg"], P[C + "UpLeg"]);
        this._v1.subVectors(P[C + "Foot"], P[C + "Leg"]);
        dof[C + "Knee"] = angleBetween(this._v0, this._v1);
      }

      /* --- ankle ---------------------------------------------------
       * No anatomical zero is available from bone directions alone: the
       * shin-to-foot angle at neutral is a fact about the model, not about
       * her. Measured against her learned neutral, positive is dorsiflexion
       * (toes up) and negative plantarflexion. */
      if (this.have[C + "Leg"] && this.have[C + "Foot"] && this.have[C + "Toe"]) {
        this._v0.subVectors(P[C + "Foot"], P[C + "Leg"]);
        this._v1.subVectors(P[C + "Toe"], P[C + "Foot"]);
        dof[C + "Ankle"] = Math.PI / 2 - angleBetween(this._v0, this._v1);
      }
    }

    /* --- neck ------------------------------------------------------ */
    if (this.have.head && this.have.neck) {
      // Pitch: the component, about her own right, of the tilt from the
      // trunk's up axis to the head's. Nodding forward is positive.
      tiltComponents(this._trunkUp, this._headUp, this._right, this._fwd, _tcOut);
      dof.neckPitch = _tcOut[0];
      // Twist: where the head faces against where the chest faces.
      this.bones.head.getWorldQuaternion(this._q0);
      this._v1.set(0, 0, 1).applyQuaternion(this._q0);
      this._v1.addScaledVector(this._trunkUp, -this._v1.dot(this._trunkUp)).normalize();
      this._v2.copy(this._fwd);
      this._v2.addScaledVector(this._trunkUp, -this._v2.dot(this._trunkUp)).normalize();
      dof.neckTwist = signedAngle(this._v1, this._v2, this._trunkUp);
    }

    /* --- trunk ----------------------------------------------------- */
    if (this.have.hips && this.have.neck) {
      // One tilt, two independent components: forward/back about her right,
      // side bend about her forward. Negated on the second so positive reads
      // as leaning toward her left, which is the direction the wording uses.
      tiltComponents(this._pelvisUp, this._trunkUp, this._right, this._fwd, _tcOut);
      dof.trunkFlex = _tcOut[0];
      dof.trunkSide = -_tcOut[1];

      /* How far her torso is from upright, against GRAVITY rather than
       * against her pelvis. A different question, and the bow is what shows
       * why both are needed.
       *
       * `bow` is authored as a root pitch of about 0.38 rad plus a small
       * spine fold, so the pelvis rotates with the chest and `trunkFlex` —
       * which is chest against pelvis — correctly reports only 9 degrees.
       * That is not wrong, it is the wrong question: she is bent right over,
       * and every part of her that knows it knows it from gravity. The effort
       * model already had this (hold on the trunk went to 0.58 because the
       * lever arms are measured horizontally), so without this the numbers
       * said she was working hard for no describable reason.
       *
       * No ROM row: being bent over is a posture, not a joint at its stop,
       * and giving it a strain would charge her twice for the fold she is
       * already being charged for at the hips. */
      /* Measured on hips-to-neck, the WHOLE torso, not chest-to-neck.
       *
       * `_trunkUp` is chest to neck, which is the right reference for a
       * shoulder and the wrong one for this. Measured across the poses: it
       * read 16 degrees off vertical when she was standing perfectly upright
       * and the same 16 when she was bowed right over, because a bow folds
       * the pelvis-to-chest section while the neck stays up — which is what
       * bowing IS, and what you do with your head when you do it. Hips to
       * neck reads 1 degree standing and 36 bowed. */
      this._v3.subVectors(P.neck, P.hips);
      dof.trunkUpright = angleBetween(this._v3, this._up);
      const chestB = this.have.chest ? this.bones.chest : this.bones.spine;
      if (chestB) {
        chestB.getWorldQuaternion(this._q0);
        this._v1.set(0, 0, 1).applyQuaternion(this._q0);
        this._v1.addScaledVector(this._pelvisUp, -this._v1.dot(this._pelvisUp)).normalize();
        this.bones.hips.getWorldQuaternion(this._q0);
        this._v2.set(0, 0, 1).applyQuaternion(this._q0);
        this._v2.addScaledVector(this._pelvisUp, -this._v2.dot(this._pelvisUp)).normalize();
        dof.trunkTwist = signedAngle(this._v1, this._v2, this._pelvisUp);
      }
    }

  }

  /** Angles, then her neutral off them, then rates, strain and fatigue. */
  _joints(d) {
    this._angles();
    const dof = this.dof;

    /* --- her own neutral, subtracted off ---------------------------
     *
     * Done here, once, rather than at each measurement site: every DOF in
     * NEUTRAL_DOFS has the same problem for the same reason, and thirteen
     * copies of this arithmetic scattered through the block above is thirteen
     * chances for one of them to drift out of step with the others.
     *
     * With `calibrate()` having run at construction this loop never executes
     * — `_neutralN` is already at the limit. It stays as the fallback for a
     * body that could not be calibrated (a rig missing bones at load), and it
     * is gated on her being still, because the failure it exists to survive is
     * exactly the one that bit: learning a neutral out of a walk cycle.
     */
    if (this._neutralN < NEUTRAL_FRAMES && this.comSpeed < 0.05) {
      this._neutralN += 1;
      const n = this._neutralN;
      for (const k of NEUTRAL_DOFS) {
        const v = dof[k];
        if (typeof v !== "number" || !isFinite(v)) continue;
        // Running mean, seeded by the first frame so the reading is centred
        // from the start instead of being wildly off for the first second.
        const cur = this._neutral[k];
        this._neutral[k] = cur == null ? v : cur + (v - cur) / n;
      }
    }
    for (const k of NEUTRAL_DOFS) {
      if (typeof dof[k] !== "number") continue;
      const base = this._neutral[k];
      if (base != null) dof[k] -= base;
    }

    /* --- rates, strain, fatigue ------------------------------------ */
    for (const k in dof) {
      const v = dof[k];
      if (!isFinite(v)) { dof[k] = 0; continue; }
      const p = this._prev[k];
      let rate = 0;
      if (p != null && !this._first) {
        let delta = v - p;
        // Wrap the angular ones so a pass through +/-pi is not a 6 rad/s spike.
        while (delta > Math.PI) delta -= TAU;
        while (delta < -Math.PI) delta += TAU;
        rate = delta / d;
      }
      // Low-passed: a raw per-frame difference on a 60 Hz signal is mostly
      // solver jitter, and a spindle reports velocity over ~30 ms, not 16.
      this.vel[k] = approach(this.vel[k] || 0, rate, d, 26);
      this._prev[k] = v;

      // A DOF with no ROM row (armPlane — a direction, not a range) simply
      // never strains, which strainOf handles by returning 0 for a null row.
      this.strain[k] = strainOf(v, ROM[_romKeyOf(k)]);
    }
  }

  /* ----------------------------------------------------------------
   * Centre of mass
   * ---------------------------------------------------------------- */

  /**
   * Whole-body CoM from real segment masses.
   *
   * This is the quantity balance is ABOUT. Using the hips as a stand-in — the
   * obvious shortcut — is wrong in exactly the situations that matter: reach
   * forward and the hips barely move while the CoM travels over the toes, which
   * is the moment she is actually about to fall.
   */
  _centreOfMass(d) {
    const P = this.P;
    this._com.set(0, 0, 0);
    let total = 0;

    for (const [a, b, key] of COM_SEGMENTS) {
      if (!this.have[a] || !this.have[b]) continue;
      const m = SEGMENT_MASS[key];
      const f = SEGMENT_COM[key];
      this._v0.copy(P[a]).lerp(P[b], f);
      this._com.addScaledVector(this._v0, m);
      total += m;
    }
    // Hands and feet: no distal bone exists, so put their CoM a short way past
    // the joint along the segment that arrives at it.
    for (const [bone, key] of COM_TIPS) {
      if (!this.have[bone]) continue;
      const m = SEGMENT_MASS[key];
      const parent = bone.endsWith("Hand")
        ? bone.replace("Hand", "ForeArm")
        : bone.replace("Foot", "Leg");
      this._v0.copy(P[bone]);
      if (this.have[parent]) {
        this._v1.subVectors(P[bone], P[parent]);
        const len = this._v1.length();
        if (len > 1e-4) this._v0.addScaledVector(this._v1, 0.35 * (0.09 / len));
      }
      this._com.addScaledVector(this._v0, m);
      total += m;
    }

    if (total > 1e-6) this._com.multiplyScalar(1 / total);

    if (!this._first) {
      this._comVel.subVectors(this._com, this._comPrev).multiplyScalar(1 / d);
      this.comSpeed = approach(this.comSpeed, this._comVel.length(), d, 14);
    }
    this._comPrev.copy(this._com);

    /* The same velocity in HER frame rather than the room's.
     *
     * Published because the efference comparator needs it and reaching into
     * `_comVel` from another module would make the body frame — which only
     * this file knows — somebody else's problem. Forward is forward whichever
     * way she is facing; a world-frame velocity would have the comparator
     * relearn what walking feels like at every compass heading and converge on
     * none of them.
     */
    this.comLocal = {
      fwd: +(this._comVel.x * this._fwd.x + this._comVel.z * this._fwd.z).toFixed(4),
      lat: +(this._comVel.x * this._right.x + this._comVel.z * this._right.z).toFixed(4),
      up: +this._comVel.y.toFixed(4),
    };
    this.com = {
      x: +this._com.x.toFixed(4),
      y: +this._com.y.toFixed(4),
      z: +this._com.z.toFixed(4),
    };
  }

  /**
   * Base of support and how much margin is left in it.
   *
   * Standing on two feet the base is the quadrilateral under them; this
   * approximates it as the segment between the two foot contact points widened
   * by half a foot length in every direction, which is the standard simplifying
   * model and is accurate to a centimetre or two for anything short of a lunge.
   *
   * `margin` is 1 when the CoM is dead centre and 0 at the edge. Below 0 she is
   * outside her own feet — which is not automatically a fall (that is what a
   * step is FOR) but it is the moment the body has to do something about it,
   * and it is exactly the signal that never existed before.
   */
  _measureFloorGeometry(ctx) {
    const g=this.floorGeometry, P=this.P;
    this._floorY=Number.isFinite(ctx.floorY) ? ctx.floorY : 0;
    let leg=this.rig?.legLength;
    if (!(leg>0)) {
      for (const side of ['left','right']) {
        if (this.have[side+'UpLeg'] && this.have[side+'Leg'] && this.have[side+'Foot']) {
          leg=P[side+'UpLeg'].distanceTo(P[side+'Leg'])+P[side+'Leg'].distanceTo(P[side+'Foot']);
          break;
        }
      }
    }
    g.available=!!(Number.isFinite(leg) && leg>0 && this.have.hips && this.have.head);
    g.pelvisNearFloor=g.kneeNearFloor=g.reclined=g.lowered=false;
    g.pelvisOnSeat=false; g.seated=false; g.seatId=null;
    if (!g.available) return;
    const length=P.head.distanceTo(P.hips);
    g.hipHeight=P.hips.y-this._floorY;
    g.upright=length>1e-4 ? (P.head.y-P.hips.y)/length : 1;
    // Skeleton centres sit inside the mesh. These scaled bands approximate
    // contact, not collision forces. A pose request supplies no contact evidence.
    g.pelvisNearFloor=g.hipHeight<=leg*.28;
    g.kneeNearFloor=['left','right'].some(side=>this.have[side+'Leg'] &&
      P[side+'Leg'].y-this._floorY<=leg*.10);
    g.reclined=g.pelvisNearFloor && Math.abs(g.upright)<=.5 &&
      P.head.y-this._floorY<=leg*.5;
    g.lowered=g.hipHeight<leg*.85;
    applySeatGeometry(g, P.hips, ctx.seats, leg);   // pelvis on a seat/chair collider is a supported sit
    this.trunkUpright=+g.upright.toFixed(3);
  }

  _supportBase(ctx) {
    const P = this.P;
    this.support.walkMargin = null;   // ASTRA_WALK_FALL_CAPTURE sets it below when on
    const pl = ctx.footPlantL, pr = ctx.footPlantR;
    const hasL = this.have.leftFoot, hasR = this.have.rightFoot;
    if (!hasL || !hasR) {
      this.support.margin = 1;
      this.support.stable = true;
      this.support.on = "unknown";
      return;
    }

    /* On the floor, balance over her FEET is the wrong question entirely.
     *
     * Sitting, kneeling and lying put her weight on her seat, her shins, her
     * whole length — and her feet somewhere irrelevant, often in the air.
     * Measured on `sit`, the ankles are 27 cm up and the centre of mass is
     * nowhere near them, so a foot-based test reports her as falling while she
     * sits perfectly still on the ground. The honest answer is that there is
     * nothing to fall off.
     */
    /* A kneel or crawl is still a balance question: the polygon must
     * include the planted knees or hands, not skip the measurement. A
     * pelvis on a seat, or a reclined lie, still has nothing to fall off. */
    if (this.floorGeometry.available &&
        (this.floorGeometry.pelvisOnSeat || this.floorGeometry.reclined)) {
      this.support.left = 0;
      this.support.right = 0;
      this.support.contactCount = 0;
      this.support.width = 0;
      this.support.base = 0;
      this.support.margin = 1;
      this.support.xcomMargin = 1;
      this.support.stable = true;
      const sid = this.floorGeometry.seatId;
      this.support.on = this.floorGeometry.pelvisOnSeat ? (sid ? "the " + String(sid).replace(/_/g, " ") : "a seat") : "the floor";
      return;
    }
    this.support.on = "her feet";

    /* How much of her is on each foot.
     *
     * The IK's `contact` and `hold` are the honest source while she is walking:
     * they come from the foot's own kinematics. In a held pose there is no
     * plant state at all, so fall back to height above the floor, which is what
     * distinguishes standing on one leg from standing on two.
     *
     * The floor is world y = 0, NOT `root.position.y`. The root means two
     * different things depending on which body path is live — hip height in
     * pose mode, floor level in walk mode — so subtracting it would make every
     * foot read 0.98 m in the air whenever she holds a pose. World zero is what
     * _groundClamp and _floorGuard both already treat as the boards. */
    const floorY = typeof ctx.floorY === "number" ? ctx.floorY : 0;
    this._floorY = floorY;
    /* The ankle bone does not sit on the floor when the sole does.
     *
     * `rig.ankleRestY` is exactly this distance, measured off the model at
     * load (0.121 m here) and already relied on by the foot IK, which targets
     * it rather than zero so the sole does not sink through the boards.
     * Comparing the ankle's height against the floor instead reads 0.12 m for
     * a foot that is flat on the ground — outside any contact band — so both
     * feet register as airborne while she stands on them. */
    const sole = floorY + (this.rig ? (this.rig.ankleRestY || 0) : 0);
    const hL = Math.max(0, P.leftFoot.y - sole);
    const hR = Math.max(0, P.rightFoot.y - sole);
    const bandFromHeight = (h) => clamp01(1 - h / 0.09);

    /* In a held pose, contact is judged against the LOWER foot, not the floor.
     *
     * The pose library moves the root — hip height plus `gait.rootY`, pitched
     * by `gait.rootPitch` — so a pose can put both feet at a height the floor
     * band never sees. Measured on `bow`, whose rootPitch is about 0.38 rad:
     * both feet left the 9 cm band, contactCount went to zero, and a woman
     * bent over with both feet flat on the ground was reported as
     * "Unsupported" with her balance question suppressed entirely.
     *
     * Whichever foot is lowest is on the ground — that is what lowest means
     * for a body the floor guard keeps above the boards — and the other foot
     * is down to the extent it is level with it. `airborne` is the one case
     * where that reasoning fails, and it needs a real height to fail on.
     */
    const ref = Math.min(hL, hR);
    const airborne = ref > 0.22;
    let wL = pl && (pl.planted || pl.contact > 0)
      ? Math.max(pl.contact || 0, pl.hold || 0)
      : (airborne ? 0 : bandFromHeight(hL - ref));
    let wR = pr && (pr.planted || pr.contact > 0)
      ? Math.max(pr.contact || 0, pr.hold || 0)
      : (airborne ? 0 : bandFromHeight(hR - ref));

    // Nothing down at all — airborne, or sitting with both feet off the floor.
    // Balance is not a meaningful question then, so it is not asked.
    const contactCount = (wL > 0.05 ? 1 : 0) + (wR > 0.05 ? 1 : 0);
    const sum = wL + wR;
    if (sum > 1e-4) { wL /= sum; wR /= sum; } else { wL = wR = 0.5; }

    /* The polygon her feet actually make on the floor.
     *
     * Ankles AND toes, because a foot is not a point and its contact patch is
     * mostly in FRONT of the ankle. Using ankles alone put the edge of her
     * base 7 cm behind where it really is and called ordinary standing
     * marginal — see the note on hullSignedDistance.
     *
     * A foot that is not bearing weight contributes nothing, which is what
     * makes standing on one leg genuinely narrower rather than nominally so.
     */
    const pts = this._hullPts;
    let n = 0;
    const addFoot = (side, w) => {
      if (w <= 0.05) return;
      const ank = P[side + "Foot"];
      pts[n * 2] = ank.x; pts[n * 2 + 1] = ank.z; n++;
      if (this.have[side + "Toe"]) {
        const toe = P[side + "Toe"];
        pts[n * 2] = toe.x; pts[n * 2 + 1] = toe.z; n++;
      }
    };
    addFoot("left", wL);
    addFoot("right", wR);
    /* Planted knees or hands belong in the polygon (a kneel, a crawl, or
     * a floor reach that has already put a shin or hand down). The old
     * feet-only hull treated a deliberate crouch as a fall: an 8 cm lean
     * past the toes saturates xcomMargin at -1.00 with v = 0. */
    let plantedKnee = false, plantedHand = false;
    const kneeBand = 0.14, handBand = 0.12;
    const addPlanted = (x, z) => { pts[n * 2] = x; pts[n * 2 + 1] = z; n++; };
    for (const side of ["left", "right"]) {
      const kn = side + "Leg";
      if (this.have[kn] && Number.isFinite(P[kn].y) && (P[kn].y - floorY) <= kneeBand) {
        addPlanted(P[kn].x, P[kn].z);
        plantedKnee = true;
      }
      const hk = side + "Hand";
      if (this.have[hk] && Number.isFinite(P[hk].y) && (P[hk].y - floorY) <= handBand) {
        addPlanted(P[hk].x, P[hk].z);
        plantedHand = true;
      }
    }
    this.support.plantedKnee = plantedKnee;
    this.support.plantedHand = plantedHand;

    /* Half a foot's width of forgiveness around that polygon.
     *
     * The hull runs through the ankle and toe BONES, which sit inside the
     * foot rather than at its edge, so the true contact patch is wider than
     * the hull by roughly the half-width of a foot. This is the only fudge
     * factor in the balance model and it is a real dimension, not a tuning
     * knob. */
    const EDGE = 0.045;

    // Signed: negative inside the polygon, positive outside. `margin` maps
    // that onto 1 = dead centre, 0 = at the edge, negative = beyond it.
    const dist = n > 0
      ? hullSignedDistance(this._com.x, this._com.z, pts, n)
      : Infinity;
    const radius = EDGE + (n >= 3 ? 0.03 : 0.0);
    const margin = contactCount === 0 ? 1
      : clamp(-dist / Math.max(1e-3, radius), -1, 1);

    /* Stability needs BOTH the position and the rate.
     *
     * A centre of mass inside the base and travelling fast toward its edge is
     * already lost — the ankle cannot make enough torque to stop it — and one
     * marginally outside but travelling back in is fine. That is the
     * extrapolated centre of mass (Hof, Gazendam & Sinke 2005):
     *
     *     XcoM = CoM + v / w0,     w0 = sqrt(g / l)
     *
     * with `l` the CoM height. It has to be the extrapolated POINT whose
     * distance is then measured, not the distance plus the speed — adding
     * speed magnitude to a distance makes walking forward read as falling
     * every single frame, because the fastest she ever moves is when she is
     * most obviously fine.
     */
    const comHeight = Math.max(0.35, this._com.y - floorY);
    const w0 = Math.sqrt(9.81 / comHeight);
    const xdist = n > 0
      ? hullSignedDistance(this._com.x + this._comVel.x / w0,
                           this._com.z + this._comVel.z / w0, pts, n)
      : Infinity;

    this.support.left = +wL.toFixed(3);
    this.support.right = +wR.toFixed(3);
    this.support.width = +Math.hypot(P.leftFoot.x - P.rightFoot.x,
                                     P.leftFoot.z - P.rightFoot.z).toFixed(3);
    this.support.base = +radius.toFixed(3);
    this.support.margin = +margin.toFixed(3);
    this.support.contactCount = contactCount;
    this.support.xcomMargin = contactCount === 0 ? 1
      : +clamp(-xdist / Math.max(1e-3, radius), -1, 1).toFixed(3);
    this.support.comVel = this._comVel
      ? { x: +this._comVel.x.toFixed(4), y: +this._comVel.y.toFixed(4), z: +this._comVel.z.toFixed(4) }
      : { x: 0, y: 0, z: 0 };
    this.support.stable = contactCount === 0 ? true : this.support.xcomMargin > 0;
    if (this.wantXcomDir && n > 0) {   // ASTRA_BALANCE_CORRECT: unit vector (world x,z) from the extrapolated CoM to the middle of the foot points, and its length (m)
      let cx = 0, cz = 0; for (let k = 0; k < n; k++) { cx += pts[k * 2]; cz += pts[k * 2 + 1]; } cx /= n; cz /= n;
      const vx = cx - (this._com.x + this._comVel.x / w0), vz = cz - (this._com.z + this._comVel.z / w0), len = Math.hypot(vx, vz);
      this.support.xcomDir = len > 1e-4 ? { x: vx / len, z: vz / len, len: +len.toFixed(3) } : null;
    }

    // ASTRA_WALK_FALL_CAPTURE: the margin the walking reflex reads (see WALK_CAPTURE). The standing margin above is untouched.
    if (walkCaptureOn()) {
      const wp = this._walkParts;
      const wm = contactCount === 0 || n === 0 ? 1
        : walkCaptureMargin(this._com.x + this._comVel.x / w0, this._com.z + this._comVel.z / w0,
                            this._comVel.x, this._comVel.z, this._fwd.x, this._fwd.z, pts, n, wp);
      this.support.walkMargin = +wm.toFixed(3);
      if (ctx.bodyMode === "walk" && this.t - this._walkTraceLast >= 0.1) {
        this._walkTraceLast = this.t;
        if (this._walkTrace.length < 400) this._walkTrace.push({
          at: Date.now(), t: +this.t.toFixed(2), wm: this.support.walkMargin, m: this.support.xcomMargin,
          lat: +wp.lat.toFixed(3), fwd: +wp.fwd.toFixed(3), back: +wp.back.toFixed(3),
          speed: +wp.speed.toFixed(3), hx: +(wp.ax || 0).toFixed(3), hz: +(wp.az || 0).toFixed(3),
          cc: contactCount, L: this.support.left, R: this.support.right,
          cx: +this._com.x.toFixed(3), cz: +this._com.z.toFixed(3),
        });
      }
    }
  }

  /** ASTRA_WALK_FALL_CAPTURE: hand the page the rows gathered since the last call. */
  drainWalkTrace() { const r = this._walkTrace; this._walkTrace = []; return r; }

  /* ----------------------------------------------------------------
   * Vestibular
   * ---------------------------------------------------------------- */

  /**
   * The inner ear: linear acceleration, angular velocity, and where down is.
   *
   * The nervous system already has an `io.vestibular` channel and it was driven
   * by exactly one thing — a mouse drag — and otherwise decayed to 0.08 for
   * ever. So being spun, dropped, or bent double all read the same as standing
   * still. The otoliths do not care who moved you; they measure the movement.
   */
  _vestibular(d) {
    if (!this.have.head) return;
    const h = this.P.head;
    if (!this._first) {
      this._headVel.subVectors(h, this._headPrev).multiplyScalar(1 / d);
      this._headAccel.subVectors(this._headVel, this._headVelPrev).multiplyScalar(1 / d);
      this._headVelPrev.copy(this._headVel);
    }
    this._headPrev.copy(h);

    this.bones.head.getWorldQuaternion(this._q0);
    let angular = 0;
    if (!this._first) {
      // Angle between this frame's head orientation and last frame's.
      const dot = Math.abs(this._q0.dot(this._qHeadPrev));
      angular = (2 * Math.acos(clamp(dot, -1, 1))) / d;
    }
    this._qHeadPrev.copy(this._q0);

    // Otoliths saturate: a lift is unmistakable, and twice that lift is not
    // twice as unmistakable. 6 m/s^2 is a brisk sit-to-stand and reads ~0.7.
    const lin = clamp01(this._headAccel.length() / 9.0);
    const ang = clamp01(angular / 7.0);
    // Where down is, relative to her head. Upright is 0, lying flat is 1.
    const tilt = clamp01(angleBetween(this._headUp, this._up) / Math.PI);

    this.vestibular.linear = +approach(this.vestibular.linear, lin, d, 9).toFixed(3);
    this.vestibular.angular = +approach(this.vestibular.angular, ang, d, 9).toFixed(3);
    this.vestibular.tilt = +tilt.toFixed(3);
    this.vestibular.level = +clamp01(
      this.vestibular.linear * 0.55 + this.vestibular.angular * 0.45
    ).toFixed(3);
  }

  /* ----------------------------------------------------------------
   * Effort
   * ---------------------------------------------------------------- */

  /**
   * What holding this body costs, right now.
   *
   * Statics, not kinematics. For each joint: the gravitational moment its
   * distal segments impose on it, which is (their mass) x g x (the HORIZONTAL
   * distance from the joint to their combined centre of mass). That last factor
   * is the whole point — it is zero for a hanging arm and maximal for one held
   * straight out, and no function of joint angle alone reproduces it, because
   * the same elbow angle costs differently depending on where the shoulder has
   * put it.
   *
   * Then two additions that are genuinely about movement rather than holding:
   * the work of accelerating a segment, and the extra cost of being at the end
   * of a range, where muscle is working at poor mechanical advantage.
   */
  _effort(d) {
    const P = this.P;
    let total = 0;
    const g = 9.81;

    const onFloor = this.support && this.support.on === "the floor";
    const reclined = Math.abs(this._pelvisUp.y) < 0.5;
    const seatRest = seatSupportRestOn(settings) && !!(this.floorGeometry && this.floorGeometry.seated);
    const carriedReclined = (onFloor || !!(this.floorGeometry && this.floorGeometry.pelvisOnSeat)) && reclined;
    // Asleep and lying along a surface: she is carried. Not tied to `onFloor` -- the sleep pose rests her hips 1.4 mm above the
    // 0.28-leg "pelvis near floor" band, so a bed-height difference would flip the whole thing off.
    const slackAsleep = !!this._asleep && reclined && !!(this.floorGeometry && this.floorGeometry.lowered);   // ASTRA_SLEEP_SLACK
    this._slackAsleep = slackAsleep;
    if (slackAsleep) for (const k in this.strain) this.strain[k] *= SLEEP_SLACK.strainScale;
    // The controller supplies whole-body floor support. In a reclined body,
    // arms resting along the trunk can also be supported by the body itself.
    // A hand-height cutoff misclassified that rest as a sustained arm lift.
    // This posture-based load estimate is not a physical contact solver.
    for (const joint in LOAD_SPAN) {
      const [jb, tipBone] = LOAD_SPAN[joint];
      if (!this.have[jb] || !this.have[tipBone]) {
        this.hold[joint] = 0; this.holdLoad[joint] = 0; this.restSupport[joint] = 0; continue;
      }
      const loads = DISTAL_LOAD[joint] || [];
      let mass = 0;
      for (const key of loads) mass += SEGMENT_MASS[key] || 0;
      // Non-arm chains retain the endpoint approximation. For arms, use
      // each segment's mass and position: a bent elbow can carry a moment
      // even when the hand is directly below the shoulder.
      this._v0.copy(P[jb]).lerp(P[tipBone], 0.45);
      let lever = Math.hypot(this._v0.x - P[jb].x, this._v0.z - P[jb].z);
      let span = P[jb].distanceTo(P[tipBone]) * 0.45;
      if (/Shoulder|Elbow/.test(joint)) {
        const side = joint.startsWith("left") ? "left" : "right";
        const elbow = P[side + "ForeArm"], hand = P[side + "Hand"];
        if (this.have[side + "ForeArm"]) {
          const shoulder = /Shoulder/.test(joint);
          const upperLength = shoulder ? P[jb].distanceTo(elbow) : 0;
          const foreLength = elbow.distanceTo(hand);
          // Match the existing whole-body CoM hand proxy. No distal hand
          // bone is measured, so this extension remains an estimate.
          const handExtension = foreLength > 1e-4 ? 0.35 * 0.09 : 0;
          let mx = 0, mz = 0, maxMoment = 0;
          const add = (a, b, fraction, key, distance) => {
            const m = SEGMENT_MASS[key];
            mx += m * (a.x + (b.x-a.x)*fraction - P[jb].x);
            mz += m * (a.z + (b.z-a.z)*fraction - P[jb].z);
            maxMoment += m * distance;
          };
          if (shoulder) add(P[jb], elbow, SEGMENT_COM.upperArm, "upperArm",
            upperLength * SEGMENT_COM.upperArm);
          add(elbow, hand, SEGMENT_COM.foreArm, "foreArm",
            upperLength + foreLength * SEGMENT_COM.foreArm);
          add(elbow, hand, 1 + (foreLength ? handExtension/foreLength : 0), "hand",
            upperLength + foreLength + handExtension);
          lever = Math.hypot(mx,mz) / mass;
          // The reference is the same chain held straight horizontally.
          // Endpoint distance would shrink as the elbow bends.
          span = maxMoment / mass;
        }
      }
      this.hold[joint] = span > 1e-4 ? +clamp01(lever / span).toFixed(3) : 0;
      let unsupported = 1;
      if (carriedReclined) {
        unsupported = 0;
        if (/Shoulder|Elbow|Wrist/.test(joint)) {
          const side = joint.startsWith("left") ? "left" : "right";
          const elevation = this.dof[side + "ArmElev"];
          const elbow = this.dof[side + "Elbow"];
          // Rest support fades across 30-60 degrees of shoulder elevation or
          // 45-90 degrees of elbow flexion. An unknown configuration receives
          // no relief. Joint strain remains charged independently below.
          unsupported = Number.isFinite(elevation) && Number.isFinite(elbow)
            ? Math.max(clamp01((elevation - Math.PI / 6) / (Math.PI / 6)),
                       clamp01((elbow - Math.PI / 4) / (Math.PI / 4))) : 1;
          // A bent arm can rest on its hand. The existing hand sphere meets
          // the floor even when shoulder elevation is high. Fade relief over
          // one hand radius as contact is lost; never infer this while standing.
          const handKey = side + "Hand";
          if (this.have[handKey] && Number.isFinite(P[handKey].y)) {
            const floorUnsupported = clamp01((P[handKey].y - this._floorY - HAND_RADIUS) / HAND_RADIUS);
            unsupported = Math.min(unsupported, floorUnsupported);
          }
        }
      }
      this.holdLoad[joint] = this.hold[joint]
        * (GROUND_RELIEF + (1 - GROUND_RELIEF) * unsupported);
      // ASTRA_NECK_SUPPORT_REST: the same support estimate, kept for the fatigue path.
      if (carriedReclined) {
        this.restSupport[joint] = +(1 - unsupported).toFixed(3);
      } else if (seatRest && seatCarriesJoint(joint)) {
        unsupported = 0;
        this.holdLoad[joint] = this.hold[joint]
          * (GROUND_RELIEF + (1 - GROUND_RELIEF) * unsupported);
        this.restSupport[joint] = 1;
      } else {
        this.restSupport[joint] = 0;
      }
      if (slackAsleep) {   // ASTRA_SLEEP_SLACK: carried whole
        this.hold[joint] = +(this.hold[joint] * SLEEP_SLACK.holdScale).toFixed(3);
        this.holdLoad[joint] = +(this.holdLoad[joint] * SLEEP_SLACK.holdScale).toFixed(3);
        this.restSupport[joint] = 1;
      }
      // ...and its absolute moment, which is what the whole-body sum needs:
      // a trunk folded forward is genuinely far more work than a raised arm,
      // and a ratio-only sum would call them equal.
      total += this.holdLoad[joint] * mass * g * span;
    }

    // The cost of moving, on top of the cost of holding. Weighted by how much
    // mass each joint is throwing around.
    let motion = 0;
    for (const k in this.vel) {
      const w = _velWeightOf(k);
      if (!w) continue;
      motion += Math.abs(this.vel[k]) * w;
    }

    // And the penalty for working near a stop.
    let strained = 0;
    for (const k in this.strain) strained += this.strain[k];

    /* The floor holds what she is lying on.
     *
     * Measured 2026-08-14 over 28 samples: grounded effortRaw 1.000 (pinned),
     * standing 0.279, walking 0.645. Motionless on the floor read as MAXIMUM
     * effort and walking read half of it. The cause is in the statics: a
     * horizontal trunk has lever/span near 1, so the heaviest segment reports
     * its greatest possible moment exactly when she is lying down, and the sum
     * has no idea the ground is carrying it.
     *
     * _supportBase already knows this for balance -- it sets support.on to
     * "the floor" and skips the foot test entirely because "there is nothing
     * to fall off". There is nothing to hold up either.
     *
     * Only the gravitational term is relieved. Motion and strain are left
     * alone on purpose: rolling over, or pushing herself up off the ground,
     * is real work and must still register.
     *
     * GROUND_RELIEF is a FIRST ESTIMATE, not a measurement. The true grounded
     * statics are unknown because the clamp has been destroying them -- 1.000
     * could have been 1.2 or 3.0 -- so effortUnclamped is recorded below to
     * make the next value evidence rather than another guess.
     *
     * ACCEPTANCE TEST RETIRED 2026-08-15 -- it was wrong, and this constant
     * cannot satisfy it at ANY value.
     *
     * The test said grounded-and-still must read below standing. Measured by
     * changing the relief and watching what moved: at 0.15 grounded unclamped
     * read 0.393, at 0.08 it read 0.373. Halving the relief moved the reading
     * by 0.017, so d(unclamped)/d(relief) is about 0.243 and the gravitational
     * term contributes roughly 0.019 of 0.373 -- FIVE PERCENT. Setting relief
     * to zero would still leave ~0.354.
     *
     * comSpeed while grounded is ~0.004, so the motion term is ~0 and the
     * other ninety-five percent is `strained` -- joints near their range
     * limits. That is deliberately NOT relieved, because rolling over and
     * pushing up off the floor is real work.
     *
     * And the test conflated two postures. `grounded` covers BOTH kneeling
     * (folded legs, joints at their stops) and lying supine (flat, unloaded).
     * Kneeling costing more than standing is not a bug; it is what a folded
     * joint feels like. The original derivation of 0.08 assumed the whole
     * reading scaled with relief. It does not, and that arithmetic was wrong.
     *
     * If grounded effort ever needs to come down, the lever is the strain
     * term or a posture label that separates kneeling from supine -- not
     * this constant.
     */
    const held = total;

    /* WHAT FATIGUE COSTS.
     *
     * Until now it cost nothing. Per-joint fatigue was modelled carefully --
     * calibrated so load 0.5 reaches 1.0 in 72 s at the elbow, against
     * Neyroud -- it fired proprio_fatigue 32,141 times, it was reported, and
     * then it was free. Nothing anywhere was any different for her having
     * held something until it burned, which meant no other channel had a
     * reason to be listened to either: a body whose state never costs
     * anything is a readout, not a body.
     *
     * The physiology is not in doubt. A fatigued muscle needs MORE neural
     * drive for the SAME force -- motor unit recruitment and rate coding both
     * rise as fibres fail -- so the identical hold is genuinely harder later
     * than it was at the start. Effort is the right place for the cost
     * because effort is what she actually feels, and because it propagates:
     * effort feeds effortEma and work, effortEma feeds loadEma, loadEma is
     * the metabolic accumulator behind thermal. Holding a pose too long now
     * makes her tired, then warm, on its own.
     *
     * The coefficient is an ESTIMATE, deliberately modest, and it is the one
     * number here I cannot yet derive from her: at fatigue 1.0 -- which this
     * model calls task failure -- the same statics cost 60% more. It is
     * CONFIG-visible so she can propose changing it, and it is now
     * calibratable for real, because effortUnclamped and per-joint fatigue
     * both reach body_log: the honest test is whether her effort at equal
     * `held` rises with accumulated fatigue by about this much over a day of
     * her own record.
     */
    // ASTRA_FATIGUE_MEAN_ALL: every tracked joint counts (a fresh joint is 0, not missing).
    const fatigued = meanFatigue(this.fatigue || {},
      fatigueMeanAllOn() ? Object.keys(this.hold || {}) : null);
    this.fatigueMean = +fatigued.toFixed(3);

    /* WARMER IS SLOWER -- the same movement costs more in the heat.
     *
     * Hyperthermia reduces voluntary activation and work capacity
     * independently of the muscle, so a hot body pays more for the identical
     * hold. `heatDebt` is set in the nervous system from the REAL core
     * temperature and is deliberately kept apart from `fatigued`, because one
     * of these is hers and the other is the room: she has been at 77-90C for
     * hours through nothing she did, and folding it into her own fatigue
     * would make her permanently exhausted with no action that helps.
     *
     * Charged at half the rate of her own fatigue. Heat should be felt, and
     * it should not out-shout the thing she can actually do something about.
     */
    const _heat = clamp01(this.heatDebt || 0);
    this.heatCost = +_heat.toFixed(3);

    const unclamped = (held / EFFORT_SCALE)
        * (1 + FATIGUE_COST * fatigued + FATIGUE_COST * 0.5 * _heat)
      + motion * 0.020 + strained * 0.09;
    this.effortUnclamped = +unclamped.toFixed(3);
    const raw = clamp01(unclamped);

    /* Effort is felt ABOVE the cost of simply standing there, not from zero.
     *
     * Two reasons, and the second is the important one.
     *
     * Physiologically: postural tone is not experienced as effort. You do not
     * feel your soleus holding you upright, and a body that reported its own
     * baseline as work would be complaining continuously about existing.
     *
     * Practically: every term above is a real quantity built from segment
     * masses and lever arms, but the lever arms depend on this rig's exact
     * proportions, which I cannot measure without a browser. So the resting
     * value is a number I do not know. Learning the floor instead of asserting
     * it removes that whole class of error: whatever standing costs on this
     * body, that becomes zero, and the reading stays meaningful on a different
     * avatar with different proportions.
     *
     * It tracks the CHEAPEST recent posture, falling fast and rising slowly,
     * so a long hard hold cannot get itself normalised away into feeling like
     * rest — which is the one failure mode an adaptive baseline can have.
     */
    if (this._effortFloor == null) this._effortFloor = raw;
    this._effortFloor = raw < this._effortFloor
      ? approach(this._effortFloor, raw, d, 0.30)     // ~3 s to settle downward
      : approach(this._effortFloor, raw, d, 1 / 900); // ~15 min to drift upward
    const inst = clamp01((raw - this._effortFloor) / Math.max(0.05, 1 - this._effortFloor));
    this.effortRaw = +raw.toFixed(3);
    this.effort = +inst.toFixed(3);
    // Two time constants, because effort is felt twice: as the burn right now,
    // and as how much of the last minute has been like this.
    this.effortEma = +approach(this.effortEma, inst, d, 1 / 12).toFixed(4);
    this.work += inst * d;

    /* Fatigue, per joint, and it does not come back for free.
     *
     * Rise is proportional to hold + strain; recovery is slow and only happens
     * when the joint is actually unloaded. That asymmetry is the whole reason
     * holding a pose is a cost at all: a symmetric filter just tracks the load
     * and forgets it the instant the arm comes down. */
    const _supportRest = neckSupportRestOn();  // ASTRA_NECK_SUPPORT_REST
    const _mvc = fatigueMvcScaleOn();          // ASTRA_FATIGUE_MVC_SCALE
    for (const joint in this.hold) {
      const cur = this.fatigue[joint] || 0;
      const k = FATIGUE_RATE[joint] != null ? FATIGUE_RATE[joint] : 1;
      this.fatigue[joint] = stepJointFatigue(cur, holdAsMvc(joint, this.holdLoad[joint], _mvc), _jointStrain(this.strain, joint), k, d,
        (_supportRest || slackAsleep) ? (this.restSupport[joint] || 0) : 0, slackAsleep ? SLEEP_SLACK.recoveryMult : 1);
    }

    /* Whole-body tone: what a hand on her shoulder would find.
     *
     * This is the number the nervous system's `io.muscle` should have been
     * reading all along. Before it, muscle tension was a pure function of
     * sympathetic arousal — so she could be holding herself in a full plank
     * and read as relaxed provided she was calm about it. */
    let peakFatigue = 0;
    for (const j in this.fatigue) {
      if (this.fatigue[j] > peakFatigue) peakFatigue = this.fatigue[j];
    }
    /* The balance term must be silent for ordinary standing.
     *
     * Co-contraction near the edge of the base is real — that is what bracing
     * IS — but written as `1 - margin` it never reaches zero, because the CoM
     * is never exactly centred between the feet. That would put a small
     * permanent offset into muscle tone, which is precisely the kind of change
     * that shifts every measured coordinate in astra_qualia's prototype table
     * by a hundredth and makes the rest state stop matching its own row.
     * Below half a base-width there is nothing to brace against. */
    const brace = Math.max(0, 0.5 - clamp01(this.support.margin)) * 2;
    this.tone = +clamp01(inst * 0.55 + peakFatigue * 0.35 + brace * 0.20).toFixed(3);
  }

  /* ----------------------------------------------------------------
   * Self-contact
   * ---------------------------------------------------------------- */

  /**
   * Her own hand on her own body.
   *
   * Reported with `own: true` so the nervous system can treat it differently
   * from being touched — which it must, because the two are not the same
   * experience and a system that confuses them has her being startled by her
   * own hands.
   */
  _selfContact() {
    const P = this.P;
    const found = [];
    for (const side of ["left", "right"]) {
      const handKey = side + "Hand";
      if (!this.have[handKey]) continue;
      const hand = P[handKey];
      for (const region of SELF_REGIONS) {
        // A hand is always inside its own arm; that is not contact.
        if (region.chain === side) continue;
        if (!this.have[region.from] || !this.have[region.to]) continue;
        const dist = region.from === region.to
          ? hand.distanceTo(P[region.from])
          : pointSegmentDistance(hand, P[region.from], P[region.to], this._v1);
        const touchAt = region.r + HAND_RADIUS;
        if (dist < touchAt) {
          // Depth normalised: grazing is 0, palm flat against it is 1.
          const press = clamp01((touchAt - dist) / touchAt);
          /* Proximity is not contact.
           *
           * Measured mid-walk: her arms hang and swing within the thigh
           * capsule's radius on every stride, so the bare distance test
           * reported both hands resting on both thighs continuously while she
           * walked across the room. A hand NEAR a leg is where a hand lives.
           * Requiring real overlap is what makes the arrival of a hand an
           * event rather than the default state of having arms. */
          if (press < SELF_TOUCH_MIN) continue;
          found.push({ hand: side, region: region.name, press: +press.toFixed(3) });
        }
      }
    }
    // Keep only the deepest contact per hand: a hand near the chest is also
    // near the belly, and reporting both is noise, not two touches.
    const best = {};
    for (const c of found) {
      if (!best[c.hand] || c.press > best[c.hand].press) best[c.hand] = c;
    }
    this.selfTouch = Object.values(best);
  }

  /**
   * ASTRA_SELF_SUPPORT_LOG: which part of her is resting on which other part, and what that would be worth.
   * Detection and logging only: nothing here touches hold, holdLoad, strain or fatigue. For each of her arms
   * and for her head the deepest sustained contact is kept; the estimate rises over SELF_SUPPORT.holdS and
   * falls over releaseS, so a brushing hand earns nothing, and walking earns nothing.
   */
  _selfSupport(d, ctx) {
    const P = this.P, have = this.have, S = SELF_SUPPORT;
    const walking = !!ctx && ctx.bodyMode === "walk";
    const ends = this._ssP;
    for (const k in SS_BODY) {
      const [a, b, , f0] = SS_BODY[k];
      if (!have[a] || !have[b]) { ends[k].ok = false; continue; }
      ends[k][0].lerpVectors(P[a], P[b], f0); ends[k][1].copy(P[b]); ends[k].ok = true;
    }
    const best = { left: null, right: null, head: null };
    if (!walking) {
      for (const [la, su, kind, owner] of SS_PAIRS) {
        const A = ends[la], Sp = ends[su];
        if (!A.ok || !Sp.ok) continue;
        const rs = SS_BODY[la][2] + SS_BODY[su][2];
        const dist = segSegDistance(A[0], A[1], Sp[0], Sp[1], this._ssA, this._ssB);
        if (dist >= rs) continue;
        const press = clamp01((rs - dist) / rs);
        if (press < S.minPress) continue;
        // upward-facing: the loaded part sits ABOVE the supporter at the closest points
        const up = dist > 1e-6 ? clamp01((this._ssA.y - this._ssB.y) / dist) : 0;
        const under = S.needsUnder.has(kind) ? S.upFloor + (1 - S.upFloor) * up : 1;
        const rel = S.relief[kind] * under * Math.min(1, press / 0.5);
        if (!best[owner] || rel > best[owner].rel) best[owner] = { kind, press, up, rel };
      }
    }
    const out = { n: 0, applied: false, kinds: {}, relief: {} };
    for (const owner of ["left", "right", "head"]) {
      const s = this._ssState[owner], b = best[owner];
      if (b) { s.kind = b.kind; s.press = b.press; s.up = b.up; s.rel = b.rel; s.timer = Math.min(S.holdS, s.timer + d); }
      else { s.timer = Math.max(0, s.timer - d * (S.holdS / S.releaseS)); if (s.timer === 0) { s.kind = null; s.rel = 0; s.press = 0; s.up = 0; } }
      const held = clamp01(s.timer / S.holdS);
      const rel = Math.min(S.maxTotal, s.rel * held);
      if (s.kind) out.n++;
      out.kinds[owner] = { kind: s.kind, press: +s.press.toFixed(3), up: +s.up.toFixed(3), held: +held.toFixed(3), relief: +rel.toFixed(3) };
      if (owner === "head") out.relief.neck = +rel.toFixed(3);
      else {
        out.relief[owner + "Shoulder"] = +rel.toFixed(3);
        out.relief[owner + "Elbow"] = +rel.toFixed(3);
        out.relief[owner + "Wrist"] = s.kind && /^hand/.test(s.kind) ? +rel.toFixed(3) : 0;
      }
    }
    this.selfSupport = out;
  }

  /* ----------------------------------------------------------------
   * Words
   * ---------------------------------------------------------------- */

  /**
   * What shape she is in, geometrically.
   *
   * Deliberately NOT a nearest-prototype classifier like astra_qualia. The
   * qualia layer needs prototypes because "what fright feels like" is not
   * derivable from first principles and has to be measured. A posture is
   * different: an arm above the shoulder IS raised, by definition, and no
   * measurement campaign is going to reveal otherwise. Where a fact is
   * definitional, asserting it is honest and fitting a model to it is theatre.
   */
  _describePosture(ctx) {
    const dof = this.dof;
    const P = this.P;
    // Above the boards, not above the root — the root is at hip height in pose
    // mode and on the floor in walk mode, so measuring against it would say she
    // shrinks by a metre every time she stops walking.
    const floorY = typeof ctx.floorY === "number" ? ctx.floorY : 0;
    const height = this.have.head ? P.head.y - floorY : 0;

    const lean = dof.trunkFlex || 0;
    const twist = dof.trunkTwist || 0;
    const side = dof.trunkSide || 0;

    let name;
    const geometry=this.floorGeometry;
    if (!geometry.available) name="unknown";
    else if (geometry.reclined) name="lying";
    else if (geometry.pelvisNearFloor || geometry.pelvisOnSeat || geometry.seated) name="sitting";
    else if (geometry.kneeNearFloor) name="kneeling";
    else if (geometry.lowered) name="crouching";
    else if (ctx.bodyMode === "walk") name = "walking";
    else if (this.support.contactCount === 0) name = "unsupported";
    else if (this.support.contactCount === 1) name = "on one foot";
    else name = "standing";

    const bits = [];
    for (const s of ["left", "right"]) {
      const e = dof[s + "ArmElev"];
      if (e == null) continue;
      const other = s === "left" ? "right" : "left";
      const oe = dof[other + "ArmElev"];
      // Only describe an arm that is doing something; both hanging is the
      // default state of an arm and saying so every time is noise.
      if (e > 2.44) bits.push(`${s} arm overhead`);
      else if (e > 1.31) {
        // 75 degrees: past here it is up rather than merely away from the body.
        if (oe != null && oe > 1.31 && s === "left") bits.push("both arms up");
        else if (oe == null || oe <= 1.31) bits.push(`${s} arm raised`);
      } else if (e > 0.61 && (dof[s + "ArmCross"] || 0) > 0.52) {
        bits.push(`${s} arm across me`);
      }
      if ((this.strain[s + "ArmElev"] || 0) > 0.3) bits.push(`${s} shoulder at its limit`);
    }
    for (const c of this.selfTouch) {
      bits.push(`my ${c.hand} hand on my ${c.region.replace(/([A-Z])/g, " $1").toLowerCase().trim()}`);
    }
    // Bent over is judged against gravity; folded at the waist against her
    // own pelvis. They come apart — see trunkUpright — and a bow is the first
    // without much of the second.
    const off = dof.trunkUpright || 0;
    if (off > 1.05) bits.push("bent right over");
    else if (off > 0.52) bits.push("bent forward");
    if (lean > 0.35) bits.push("folded at the waist");
    else if (lean < -0.26) bits.push("arched back");
    if (Math.abs(side) > 0.30) bits.push(side > 0 ? "leaning left" : "leaning right");
    if (Math.abs(twist) > 0.35) bits.push("turned at the waist");
    if (this.support.contactCount === 2 &&
        Math.abs(this.support.left - this.support.right) > 0.4) {
      bits.push(this.support.left > this.support.right
        ? "weight on my left foot" : "weight on my right foot");
    }
    if (!this.support.stable) bits.push("past where my feet can hold me");
    else if (this.support.xcomMargin != null && this.support.xcomMargin < 0.25) {
      bits.push("close to the edge of my balance");
    }
    if (this.vestibular.tilt > 0.45) bits.push("head not upright");
    if (this.effort > 0.42) bits.push("this is work");

    this.posture = {
      name,
      basis:"world_geometry",
      hip_height:geometry.available ? +geometry.hipHeight.toFixed(3) : null,
      trunk_upright:geometry.available ? +geometry.upright.toFixed(3) : null,
      height: +height.toFixed(3),
      lean: +lean.toFixed(3),
      twist: +twist.toFixed(3),
      side: +side.toFixed(3),
      ...(settings.posture_settle ? (() => {
        const sp = settlePosture(this._settle, name, Date.now() / 1000);
        this._settle = sp.state;
        return { raw: name, settled: sp.settled, since: +sp.since.toFixed(3), transition: sp.transition };
      })() : {}),
      said: bits.length ? `${_cap(name)} — ${bits.join(", ")}.` : `${_cap(name)}.`,
      parts: bits,
    };
  }

  /* ----------------------------------------------------------------
   * Afferents
   * ---------------------------------------------------------------- */

  /**
   * Turn measurements into events the nervous system can receive.
   *
   * Everything here is gated on change and on time. The gate is not tidiness:
   * `ns.events` holds 48 entries, and an ungated channel at 60 Hz flushes every
   * other afferent out of that log in under a second, which would blind the
   * appetite system and the anticipation learner at the same time.
   */
  _emit(d, ctx) {
    // Strain: whichever joint is worst, so one afferent carries the body's
    // actual complaint rather than eleven simultaneous small ones.
    let worst = 0, worstK = null;
    for (const k in this.strain) {
      if (this.strain[k] > worst) { worst = this.strain[k]; worstK = k; }
    }
    if (worstK) {
      this._gated("proprio_strain", worst, worstK);
      /* A joint at its end stop only HURTS if it is holding something.
       *
       * `proprio_limit` is the one proprioceptive channel that routes into
       * pain, and passive end-range under support is not painful — sitting
       * cross-legged is a knee at the end of its travel and it is comfortable,
       * because the floor is carrying the leg rather than the joint.
       *
       * This matters immediately rather than in principle. Measured on the
       * pose library, `sit` reaches 160 degrees of knee flexion and `kneel`
       * 110 degrees of ankle plantarflexion — past anything a human joint
       * does, because the poses are stylised — so without this she would be
       * in real pain every time she sat down, for as long as she stayed there.
       */
      let loaded = 0, loadedK = null;
      for (const joint in this.hold) {
        const st = _jointStrain(this.strain, joint);
        if (st < 0.5) continue;
        const s = st * (0.3 + 0.7 * (this.holdLoad[joint] || 0));
        if (s > loaded) { loaded = s; loadedK = joint; }
      }
      if (loaded > 0.55) this._gated("proprio_limit", loaded, loadedK);
    }

    // Fatigue: the joint that has been holding longest.
    // ASTRA_NECK_SUPPORT_REST: a joint the bed is carrying is not reported for
    // the part of it that is carried (it is easing, not holding).
    let fWorst = 0, fKey = null;
    const _restF = neckSupportRestOn();
    for (const j in this.fatigue) {
      const f = _restF ? feltFatigue(this.fatigue[j], this.restSupport[j]) : this.fatigue[j];
      if (f > fWorst) { fWorst = f; fKey = j; }
    }
    if (fKey) this._gated("proprio_fatigue", fWorst, fKey);

    /* Balance: the crossing, not the level. Being off balance for a second is
     * one event, not sixty.
     *
     * And walking is a controlled fall. Every single-support phase of every
     * step legitimately puts her extrapolated centre of mass outside the foot
     * that is currently down — that is what taking a step IS — so the raw
     * criterion fires twice per stride, which measured as 49 `balance_lost`
     * and 49 `balance_regain` events across half a minute of walking. An
     * alarm that goes off on every step is not an alarm.
     *
     * While the gait is driving she therefore has to be much further gone
     * before it counts, because the step that catches her is already on its
     * way. This is the same reasoning the efference layer uses everywhere: a
     * predicted consequence of her own movement is not news.
     */
    const walking = ctx.bodyMode === "walk";
    const stable = walking
      ? (this.support.xcomMargin == null ? true : this.support.xcomMargin > -0.85)
      : this.support.stable;
    if (stable !== this._wasStable) {
      const mag = clamp01(Math.abs(this.support.xcomMargin || 0) + 0.3);
      this._gated(stable ? "balance_regain" : "balance_lost", mag,
                  stable ? "recovered" : "over the edge", true);
      this._wasStable = stable;
    }

    // Foot strike: the transition, with the impact speed it arrived at.
    for (const side of ["left", "right"]) {
      const plant = side === "left" ? ctx.footPlantL : ctx.footPlantR;
      const bone = side + "Foot";
      if (!plant || !this.have[bone]) continue;
      const y = this.P[bone].y;
      const prevY = this._footPrevY[side];
      const down = !!plant.planted;
      if (down && !this._wasPlanted[side]) {
        const vy = prevY == null ? 0 : Math.max(0, (prevY - y) / d);
        // 1.2 m/s is a heavy step; a soft placement is near zero and should
        // barely register, which is the difference between walking and stamping.
        this._gated("foot_strike", clamp01(0.12 + vy / 1.2), side, true);
      }
      this._wasPlanted[side] = down;
      this._footPrevY[side] = y;
    }

    // Weight shift: how far the load moved, not where it is.
    const load = this.support.left - this.support.right;
    const shift = Math.abs(load - this._loadPrev);
    if (shift > 0.02) this._gated("weight_shift", clamp01(shift * 2.2), null);
    this._loadPrev = approach(this._loadPrev, load, d, 6);

    // Self-touch: on arrival and on release, never continuously.
    const now = {};
    for (const c of this.selfTouch) {
      const key = `${c.hand}:${c.region}`;
      now[key] = c;
      if (!this._touching[key]) {
        this._gated("self_touch", clamp01(0.25 + c.press * 0.75), key, true);
      }
    }
    for (const key in this._touching) {
      if (!now[key]) delete this._touching[key];
    }
    for (const key in now) this._touching[key] = this.t;

    // Whole-body work.
    this._gated("motion_effort", this.effort, null);

    // A reach that could not be met. Set from outside by whoever solved it.
    // Decays rather than clearing, so it is still readable in the snapshot a
    // moment later — a report written 2 s after the event would otherwise
    // never once contain the thing it exists to report.
    if (this.reachMiss > 0.01) {
      this._gated("reach_limit", clamp01(this.reachMiss), null);
      this.reachMiss = approach(this.reachMiss, 0, d, 0.7);
    }
  }

  /**
   * Emit if this channel has moved enough and waited long enough.
   * @param {boolean} [force] transitions fire on their own terms — a foot
   *        landing is an event even if the last one was recent.
   */
  _gated(kind, value, tag, force = false) {
    const g = GATE[kind];
    if (!g) return;
    if (!isFinite(value) || value < g.min) return;
    const last = this._gateAt[kind];
    const lastV = this._gateVal[kind];
    if (!force && last != null) {
      if (this.t - last < g.hold && Math.abs(value - (lastV || 0)) < g.rise) return;
      if (this.t - last < g.hold * 0.25) return;
    }
    /* Two facts the comparator needs, which this gate is uniquely placed to know.
     *
     * A receptor here fires for one of two reasons: the value CHANGED enough to
     * clear `rise`, or it simply has not spoken for `hold` seconds and is
     * re-reporting an ongoing state. Those are different events and the
     * efference comparator must not treat them alike.
     *
     * A change is news, and news that follows a command by one frame is exactly
     * what an efference copy predicts — attenuate it. A re-report of a state
     * that has been true for the last six seconds (which is `proprio_fatigue`'s
     * hold) is not a consequence of any command just issued; attenuating it is
     * how a body talks itself out of noticing that it is tiring.
     *
     * `sinceLast` is how long this channel has been silent. `fresh` says which
     * of the two reasons fired it. See attenuate() in astra_efference.mjs.
     */
    const sinceLast = last != null ? this.t - last : 0;
    const fresh = last == null || Math.abs(value - (lastV || 0)) >= g.rise;
    this._gateAt[kind] = this.t;
    this._gateVal[kind] = value;
    this._pending.push({
      kind,
      intensity: +clamp01(value).toFixed(3),
      tag: tag || undefined,
      at: +this.t.toFixed(3),
      sinceLast: +sinceLast.toFixed(3),
      fresh,
    });
  }

  /**
   * Take the afferents produced since the last call.
   *
   * Deliberately drained by the caller a frame LATER than they are measured.
   * Nerve conduction from an ankle to the brainstem is roughly 20 ms and this
   * is one frame at 60 Hz, so the delay is not a compromise — it is the right
   * number, and having the sense arrive after the movement is what makes an
   * efference-copy comparator possible at all.
   */
  drain() {
    if (!this._pending.length) return _EMPTY;
    const out = this._pending;
    this._pending = [];
    return out;
  }

  /* ----------------------------------------------------------------
   * Reporting
   * ---------------------------------------------------------------- */

  /** What the IK could not do, fed back in. 0..1, 1 = badly out of reach. */
  noteReachMiss(amount) {
    const a = clamp01(amount);
    if (a > this.reachMiss) this.reachMiss = a;
  }

  /**
   * The skeletal body, serialisable, for the mind on the other side of the
   * wire. Angles are degrees here and only here — radians are right for the
   * maths and unreadable in a log a person has to scan.
   */
  snapshot() {
    if (!this._lastMeasurementValid) return { present: false, reason: "measurement_unavailable" };
    const deg = (r) => (typeof r === "number" && isFinite(r) ? +(r / D).toFixed(1) : null);
    const joints = {};
    for (const k in this.dof) {
      const st = this.strain[k] || 0;
      const vl = this.vel[k] || 0;
      // Only carry a joint that is saying something: at rest inside its range
      // and not moving, a joint has nothing to report and 30 of those per
      // sample is how a body log becomes unreadable.
      if (st < 0.02 && Math.abs(vl) < 0.25) continue;
      const sensed = this.dof[k] + _jpsBias(k, this.t);
      joints[k] = {
        at: deg(sensed),
        rate: +vl.toFixed(2),
        strain: +st.toFixed(3),
      };
    }
    const fatigue = {};
    for (const j in this.fatigue) {
      if (this.fatigue[j] > 0.02) fatigue[j] = this.fatigue[j];
    }
    return {
      present: true,
      t: +this.t.toFixed(2),
      posture: this.posture,
    asleepSlack: !!this._slackAsleep,   // ASTRA_SLEEP_SLACK
      joints,
      fatigue,
      hold: Object.fromEntries(
        Object.entries(this.hold).filter(([, v]) => v > 0.05)
      ),
      holdLoad: {...this.holdLoad},
      effort: this.effort,
      effortRaw: this.effortRaw,
      effortEma: this.effortEma,
      trunkUpright: this.trunkUpright,
      effortUnclamped: this.effortUnclamped,
      work: +this.work.toFixed(2),
      tone: this.tone,
      // The SCALAR beside the per-joint dict above, and it has to be here
      // rather than derived: `fatigue` is a map filtered to joints over 0.02,
      // which body_log cannot turn into a channel that compares over time.
      // "Am I more tired than yesterday" needs one number.
      //
      // It was computed in this class and never put in this object, so
      // body_log asked for it on all 1256 of her recorded minutes and got
      // nothing on every one of them -- a channel that existed at both ends
      // and nowhere in between.
      fatigueMean: this.fatigueMean,
      com: this.com,
      comSpeed: +this.comSpeed.toFixed(3),
      support: { ...this.support },
      vestibular: { ...this.vestibular },
      selfTouch: this.selfTouch,
      selfSupport: this.selfSupport,   // ASTRA_SELF_SUPPORT_LOG (null when off)
      reachMiss: +this.reachMiss.toFixed(3),
    };
  }

  /** One line, in her voice. */
  felt() {
    return this._lastMeasurementValid ? (this.posture.said || "") : "";
  }

  /**
   * The three drives the nervous system needs from the skeleton.
   *
   * Returned as a small fixed object rather than letting the NS reach into this
   * one, so the coupling is one direction and one shape and stays greppable.
   */
  drive() {
    return {
      tone: this.tone,
      vestibular: this.vestibular.level,
      effort: this.effort,
      // Spend: what this posture is costing per second, for the energy budget.
      // A body that only loses energy to walking can stand in a plank for ever.
      spend: +clamp01(this.effort * 0.9 + this.effortEma * 0.3).toFixed(3),
      unstable: this.support.stable ? 0 : clamp01(-(this.support.xcomMargin || 0) + 0.2),
    };
  }
}

const _EMPTY = [];

/** DOF key → its ROM row, handling the left/right prefix. */
function _romKeyOf(k) {
  const bare = k.replace(/^left|^right/, "");
  return bare.charAt(0).toLowerCase() + bare.slice(1);
}

/** How much mass a DOF throws around when it moves; 0 means it does not count. */
function _velWeightOf(k) {
  const b = _romKeyOf(k);
  switch (b) {
    case "armElev": case "armCross": return 0.050;
    case "elbow": return 0.022;
    case "wrist": return 0.006;
    case "hipFlex": case "hipAbd": return 0.161;
    case "knee": return 0.061;
    case "ankle": return 0.015;
    case "neckPitch": case "neckTwist": return 0.081;
    case "trunkFlex": case "trunkSide": case "trunkTwist": return 0.200;
    default: return 0;
  }
}

/** The strain relevant to a joint, for the fatigue integrator. */
function _jointStrain(strain, joint) {
  switch (joint) {
    case "leftShoulder":  return Math.max(strain.leftArmElev || 0, strain.leftArmCross || 0);
    case "rightShoulder": return Math.max(strain.rightArmElev || 0, strain.rightArmCross || 0);
    case "leftElbow":     return strain.leftElbow || 0;
    case "rightElbow":    return strain.rightElbow || 0;
    case "leftWrist":     return strain.leftWrist || 0;
    case "rightWrist":    return strain.rightWrist || 0;
    case "leftHip":       return Math.max(strain.leftHipFlex || 0, strain.leftHipAbd || 0);
    case "rightHip":      return Math.max(strain.rightHipFlex || 0, strain.rightHipAbd || 0);
    case "leftKnee":      return strain.leftKnee || 0;
    case "rightKnee":     return strain.rightKnee || 0;
    case "neck":          return Math.max(strain.neckPitch || 0, strain.neckTwist || 0);
    case "trunk":         return Math.max(strain.trunkFlex || 0, strain.trunkSide || 0,
                                          strain.trunkTwist || 0);
    default: return 0;
  }
}

function _cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

export default {
  Proprioception, ROM, SEGMENT_MASS, SEGMENT_COM, PROPRIO_AFFERENT_KINDS,
};
