/**
 * astra_ik.mjs — two-bone IK + foot plant (from astra-vessel zip two-bone-ik.ts)
 * Keeps stance feet planted so walk does not skate.
 */
import * as THREE from "three";
import { GAIT, cycleFraction, stanceAt } from "/static/js/astra_rig.mjs";

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function angleFromCosines(a, b, opp) {
  const cos = (a * a + b * b - opp * opp) / (2 * a * b);
  return Math.acos(clamp(cos, -1, 1));
}

/* ------------------------------------------------------------------ *
 * Scratch objects.
 * ------------------------------------------------------------------ *
 * twoBoneIK runs twice per frame, every frame, for as long as the vessel is
 * open. It used to allocate 18 THREE objects per call (8 `new`, 10 `.clone()`),
 * which is ~2,160 objects/second of garbage at 60 fps. That does not cost much
 * throughput, but it hands the collector a steady drip of short-lived objects,
 * and the resulting minor-GC pauses are exactly the kind of intermittent hitch
 * you notice on an avatar that is otherwise moving smoothly.
 *
 * These are module-scope and reused. The function is not reentrant as a result,
 * which is fine: it is synchronous, single-threaded, and never calls back out.
 */
const _ikA = new THREE.Vector3();
const _ikB = new THREE.Vector3();
const _ikC = new THREE.Vector3();
const _ikT = new THREE.Vector3();
const _ikAc = new THREE.Vector3();
const _ikN = new THREE.Vector3();
const _ikMid = new THREE.Vector3();
const _ikAb = new THREE.Vector3();
const _ikAbD = new THREE.Vector3();
const _ikBc = new THREE.Vector3();
const _ikBcD = new THREE.Vector3();
const _ikRootDelta = new THREE.Quaternion();
const _ikRootW0 = new THREE.Quaternion();
const _ikRootW1 = new THREE.Quaternion();
const _ikMidDelta = new THREE.Quaternion();
const _ikMidW0 = new THREE.Quaternion();
const _ikMidW1 = new THREE.Quaternion();
const _ikParentQ = new THREE.Quaternion();

function setWorldQuaternion(bone, worldQ) {
  if (bone.parent) {
    bone.parent.getWorldQuaternion(_ikParentQ);
    bone.quaternion.copy(_ikParentQ.invert().multiply(worldQ));
  } else {
    bone.quaternion.copy(worldQ);
  }
  bone.updateMatrix();
}

/**
 * Analytic two-bone IK. Mutates root and mid local rotations.
 * Allocation-free — see the scratch block above.
 */
export function twoBoneIK(root, mid, tip, target, pole, weight = 1) {
  if (!root || !mid || !tip || weight <= 1e-4) return false;

  root.updateWorldMatrix(true, false);
  mid.updateWorldMatrix(true, false);
  tip.updateWorldMatrix(true, false);

  const a = root.getWorldPosition(_ikA);
  const b = mid.getWorldPosition(_ikB);
  const c = tip.getWorldPosition(_ikC);
  const t = _ikT.copy(target);

  const lab = a.distanceTo(b);
  const lbc = b.distanceTo(c);
  if (lab < 1e-6 || lbc < 1e-6) return false;

  const maxReach = lab + lbc - 1e-4;
  const minReach = Math.abs(lab - lbc) + 1e-4;
  const lat = clamp(a.distanceTo(t), minReach, maxReach);

  const ac = _ikAc.copy(t).sub(a);
  if (ac.lengthSq() < 1e-10) return false;
  ac.normalize();

  const n = _ikN.copy(pole).sub(a);
  n.addScaledVector(ac, -n.dot(ac));
  if (n.lengthSq() < 1e-10) {
    n.set(0, 1, 0).cross(ac);
    if (n.lengthSq() < 1e-10) n.set(1, 0, 0).cross(ac);
  }
  n.normalize();

  const angleA = angleFromCosines(lab, lat, lbc);
  const midPos = _ikMid.copy(a)
    .addScaledVector(ac, lab * Math.cos(angleA))
    .addScaledVector(n, lab * Math.sin(angleA));

  const ab = _ikAb.copy(b).sub(a);
  if (ab.lengthSq() < 1e-10) return false;
  ab.normalize();
  const abDesired = _ikAbD.copy(midPos).sub(a).normalize();
  const rootDelta = _ikRootDelta.setFromUnitVectors(ab, abDesired);

  const rootWorld0 = root.getWorldQuaternion(_ikRootW0);
  const rootWorld1 = _ikRootW1.copy(rootWorld0).premultiply(rootDelta);

  const bc = _ikBc.copy(c).sub(b);
  if (bc.lengthSq() < 1e-10) return false;
  bc.normalize();
  // bc is consumed immediately by setFromUnitVectors, so rotating it in place
  // is safe and saves the separate `bcAfter` vector.
  bc.applyQuaternion(rootDelta);
  const bcDesired = _ikBcD.copy(t).sub(midPos);
  if (bcDesired.lengthSq() < 1e-10) return false;
  bcDesired.normalize();
  const midDelta = _ikMidDelta.setFromUnitVectors(bc, bcDesired);

  const midWorld0 = mid.getWorldQuaternion(_ikMidW0);
  const midWorld1 = _ikMidW1.copy(midWorld0).premultiply(rootDelta).premultiply(midDelta);

  if (weight < 1) {
    rootWorld1.slerp(rootWorld0, 1 - weight);
    midWorld1.slerp(midWorld0, 1 - weight);
  }

  setWorldQuaternion(root, rootWorld1);
  root.updateWorldMatrix(true, true);
  // midWorld1 must be read before this point is disturbed — setWorldQuaternion
  // only touches _ikParentQ, so the scratch quaternions stay valid.
  setWorldQuaternion(mid, midWorld1);
  mid.updateWorldMatrix(true, true);
  return true;
}

/**
 * Foot-plant tunables, in one place so they can be swept from the gait probe
 * without editing and reloading. Every value here was set by measurement --
 * see .claude/skills/gait-animation-debugging/SKILL.md before changing one.
 */
export const IK_TUNING = {
  plantEnter: 0.45,     // contact score needed to latch a plant
  /* UNUSED. Release is judged on `releaseHeight` / `reachRelease` only.
   * The contact score deliberately has no say once a foot is planted: it is
   * hgt * still, and BOTH factors legitimately hit zero inside a correct
   * stance (the foot rises out of the band during rollover, and its vertical
   * speed spikes at heel strike). Consulting it here unplanted a weight-bearing
   * foot on 36% of stance frames. Kept only so a swept config that still sets
   * it does not throw. */
  plantExit: 0.15,
  /* Fraction of the solve given up per frame once a plant lets go, so the leg
   * returns to FK over ~5 frames instead of snapping. This ramps the RESULT,
   * never the target — see the release block in applyFootIK. */
  releaseRamp: 0.22,
  releaseHeight: 0.11,  // metres above floor before a planted foot lets go
  contactBand: 0.045,   // metres above floor counted as "low"
  contactStillMS: 0.27, // vertical speed window for "not moving"
  contactMoveFloorMS: 0.25, // horizontal speed tolerated before contact fades
  contactMoveMS: 0.85,      // horizontal speed window for "not travelling"
  latchFlatMin: 0.35,       // horizontal stillness required to LATCH a plant
  /* Fraction of leg length at which a planted foot must let go.
   *
   * A leg cannot stay on a spot the hip has walked past. Release was judged
   * only on the FK foot's HEIGHT, which says nothing about how far the plant
   * has fallen behind, so a plant could be held while the body kept going --
   * and the solve answered by straightening the whole limb to point at it.
   *
   * Geometry of this rig: hips ride ~0.79 m above the plant, against an 0.867 m
   * leg, so the leg is already 0.91 extended standing still and reaches ~0.93
   * at the end of a 0.32 m stride. 0.98 sits above every honest step and below
   * the lock-out. `plant.reachReleased` counts each release so "does this fire
   * during normal walking" stays measurable.
   */
  reachRelease: 0.98,
  /* Ankle height above which a SOLVE RESULT is rejected outright.
   *
   * Not a gait parameter -- a sanity bound. Ordinary swing peaks near 0.20 m
   * and the rocker never aims above floor + footLen * 1.05 (0.127 m here), so
   * 0.45 leaves better than double the headroom any real step needs while
   * still catching the pathological turn solves that reached 1.15 m. If this
   * ever fires during normal walking the number is wrong, not the guard --
   * `plant.solveRejected` counts it so that is checkable rather than assumed.
   */
  solveCeiling: 0.45,
};

export function createFootPlant() {
  return {
    planted: false, pos: new THREE.Vector3(), hold: 0,
    prevY: null, prevX: null, prevZ: null, contact: 0,
    /* Release ramp. Separate from `hold` on purpose: `hold` is binary (a foot
     * is planted or it is not) and drives WHERE the target is, while `release`
     * is continuous and drives only HOW MUCH of the solve survives. Blending
     * those two jobs into one number is what made the foot buzz. */
    release: 0, lastTarget: new THREE.Vector3(),
  };
}

/**
 * How much this foot is really on the ground, from its own kinematics.
 *
 * Contact used to be inferred purely from gait phase, which meant the IK and
 * the FK cycle each carried their own model of when a foot was down. Any drift
 * between them — a retuned knee curve, a different stride, a stroll multiplier —
 * silently desynchronised the two, and the symptom was always the same: the IK
 * pinned a foot that was still swinging and dragged it across the floor.
 *
 * A foot is on the ground when it is LOW and NOT MOVING VERTICALLY. That is
 * observable from the FK solve itself, costs one subtraction, and cannot go out
 * of sync with the animation by construction. Phase is kept only as a weak
 * prior so a foot hovering low mid-stride is not mistaken for a plant.
 */
function contactWeight(fk, floorY, plant, dt) {
  const band = IK_TUNING.contactBand;       // within a few cm of the floor
  const hgt = 1 - clamp((fk.y - floorY) / band, 0, 1);
  if (hgt <= 0) return 0;
  if (plant.prevY == null) return hgt;
  const vy = Math.abs(fk.y - plant.prevY) / Math.max(dt, 1e-3);
  const still = 1 - clamp((vy - 0.08) / IK_TUNING.contactStillMS, 0, 1);

  // HORIZONTAL stillness matters at least as much as vertical, and leaving it
  // out is why the drag concentrated in early stance. At heel strike the foot
  // is descending slowly (low vy, looks "still") but is still travelling
  // FORWARD fast. Latching there captures a plant the foot immediately leaves,
  // and it then gets dragged to catch up. Measured slip by stance window:
  //     early (heel rocker)      1.58 m/s
  //     mid   (foot flat)        0.45 m/s
  //     late  (forefoot rocker)  0.95 m/s
  // against a 1.23 m/s walk -- early stance was the worst by 3.5x.
  // ...but it must gate the LATCH ONLY, never the hold. Folding it into the
  // continuous contact score collapsed duty factor 0.80 -> 0.43 and brought
  // back a 33% flight phase, because a foot mid-rollover is legitimately
  // translating and kept failing the test. Reported separately.
  let flat = 1;
  if (plant.prevX != null) {
    const vh = Math.hypot(fk.x - plant.prevX, fk.z - plant.prevZ) / Math.max(dt, 1e-3);
    flat = 1 - clamp((vh - IK_TUNING.contactMoveFloorMS) / IK_TUNING.contactMoveMS, 0, 1);
  }
  plant.flat = flat;
  const t = hgt * still;
  return t * t * (3 - 2 * t);
}

/**
 * Plant stance foot on floorY and IK-solve the leg.
 * side: +1 left, -1 right
 */
export function applyFootIK({
  root, mid, tip, fkFoot, stance, floorY, forward, side, plant,
  maxWeight = 0.92, clearance = 0.016, dt = 1 / 60,
  roll = -1, footLen = 0.14,
}) {
  if (!root || !mid || !tip || !plant) return 0;

  // Physical contact, with gait phase as a weak prior only (never a veto below
  // 0.12, so a correct plant is not thrown away by a mistimed phase).
  const c = contactWeight(fkFoot, floorY, plant, dt);
  plant.prevY = fkFoot.y;
  plant.prevX = fkFoot.x;
  plant.prevZ = fkFoot.z;
  // The prior must never be able to veto a plant on its own: with a floor of
  // 0.12 and a plant threshold of 0.35, a mistimed phase held `contact` under
  // the threshold through real contact, so the plant re-captured at the live
  // FK foot every frame and the "planted" foot tracked the skate exactly
  // (measured: IK slip 1.26 m/s vs FK slip 1.21 m/s — the IK was doing
  // nothing). Geometry alone is now sufficient to plant; phase only sharpens.
  plant.contact = c * Math.max(0.62, Math.min(1, stance * 1.6));

  /* --- plant latch -----------------------------------------------------
   * A single threshold made the plant FLICKER: contact hovers around it, so
   * `hold` decayed and rebuilt several times per stance, and because the IK
   * target is lerp(fkFoot -> plant, hold), a low hold collapses the target
   * back onto the free-running FK foot, which is travelling with the body.
   *
   * Measured, splitting stance frames by hold:
   *     hold > 0.95  (63% of frames)   slip 0.57 m/s
   *     hold <= 0.95 (37% of frames)   slip 2.01 m/s
   * against a 1.25 m/s walk. Reach was NOT the discriminator -- in-reach
   * frames slipped 1.38 and out-of-reach frames 0.99. Authority was.
   *
   * So: hysteresis (latch on hard, release reluctantly), and full authority
   * the instant we latch. Setting hold = 1 on capture cannot pop, because
   * plant.pos IS the current foot position at that moment, so the target
   * equals the FK foot on the frame it is taken.
   */
  const PLANT_ENTER = IK_TUNING.plantEnter;
  // Release is judged on HEIGHT, not on the contact score.
  //
  // `contact` is computed from the FK foot -- the free-running pose, before IK.
  // During stance the FK foot does not stay down (that is the entire reason IK
  // exists here), so it keeps drifting out of the 4.5 cm contact band and
  // dropping `contact` under any exit threshold. The latch then released a foot
  // that was still bearing weight, hold decayed, and the target collapsed back
  // onto the FK foot. Hold-full sat at 63% of stance and those partial frames
  // slipped at 2.0 m/s.
  //
  // Entering still needs the tight geometric test. Leaving only needs the foot
  // to be unambiguously in the air.
  const RELEASE_HEIGHT = IK_TUNING.releaseHeight;
  const airborne = fkFoot.y > floorY + RELEASE_HEIGHT;

  /* ...and it also has to let go once the hip has walked past it.
   *
   * Height alone is not enough, because `airborne` reads the FK foot while the
   * failure is about the PLANT. Measured mid-walk, left foot planted with
   * hold = 1: ankle at 0.432 m, toe at 0.295 m, ground lift 0, the other foot
   * correctly down at 0.097. Hip at 0.885 and ankle at 0.432 puts the ankle
   * 0.74 m HORIZONTALLY from the hip -- the leg stretched out straight, aiming
   * at a spot the body had left. The target was clamped to 0.224 the whole
   * time, so the solve was not overshooting; it was reaching for something out
   * of range, and a straight leg pointed at a distant low target lands its
   * ankle up near hip height.
   *
   * That is why the solve-result guard never fired: at 0.43 the ankle is
   * nowhere near its 0.45 ceiling, yet the leg is already horizontal. The
   * ceiling catches the rare pathological solve; this catches the systematic
   * one, and it is a physical law rather than a threshold -- past full
   * extension the foot MUST break contact.
   */
  const hip = root.getWorldPosition(new THREE.Vector3());
  const knee = mid.getWorldPosition(new THREE.Vector3());
  // Segment lengths are rigid, so this is exact and pose-independent.
  const legLen = hip.distanceTo(knee) + knee.distanceTo(fkFoot);
  plant.legLen = legLen;
  plant.overrun = plant.planted
    ? hip.distanceTo(plant.pos) / Math.max(1e-3, legLen)
    : 0;
  const outOfReach = plant.planted && plant.overrun > IK_TUNING.reachRelease;
  if (outOfReach) plant.reachReleased = (plant.reachReleased || 0) + 1;

  /* The hold test must not consult `contact` — see the note on `plantExit`.
   * Latching still needs the full geometric test (the other branch, and it is
   * deliberately strict). Leaving needs only what the comment on RELEASE_HEIGHT
   * always said it needed: the foot unambiguously in the air, or the hip walked
   * past the plant. Both stay valid under IK; `contact` does not, because it is
   * computed from the free-running FK foot. */
  const engaged = plant.planted
    ? (!airborne && !outOfReach)
    : (plant.contact > PLANT_ENTER && (plant.flat ?? 1) > IK_TUNING.latchFlatMin);

  if (engaged) {
    if (!plant.planted) {
      plant.planted = true;
      plant.pos.set(fkFoot.x, floorY, fkFoot.z);
    } else {
      plant.pos.y = floorY;
    }
    // Binary by design. A planted foot is fully planted; there is no such
    // thing as 60% of a contact with the floor.
    plant.hold = 1;
    plant.release = 1;
  } else {
    /* Release is instant. There is no ramp.
     *
     * `hold` used to decay 0.12/frame, so a released plant took EIGHT frames to
     * reach planted = false. Through every one of them the target is
     * lerp(fkFoot -> plant.pos, hold) — the foot neither pinned nor free, with
     * the FK end of that lerp travelling with the body. At a 0.73 s stride that
     * is ~18% of the cycle at partial authority, and it is what made a planted
     * foot BUZZ. It is a ramp, not a threshold, which is why moving thresholds
     * never touched it: releaseHeight swept 0.11 -> 0.005 and a gait-timed
     * release (roll >= 0) both left the behaviour unchanged or worse.
     *
     * An earlier note here recorded that changing the decay RATE (0.12 -> 0.34)
     * did nothing. That is consistent — the problem was never how fast the ramp
     * ran, it was that a ramp existed at all. Any partial hold aims the foot at
     * a blend of two places, and neither of them is where the foot should be.
     *
     * Killing it outright DID stop the buzz (jitter 0.72 -> 0.37) but snapped
     * the ankle up to 0.47 m on the release frame, because the leg went from
     * the IK solution to the raw FK pose in one step. So the ramp comes back —
     * on the RESULT, not the target. `release` decays while `plant.pos` stays
     * frozen where it was, and twoBoneIK slerps its own output toward the
     * untouched FK pose as the weight falls. The foot goes pinned -> free
     * without ever once being aimed at a blend of two places. */
    plant.planted = false;
    plant.hold = 0;
    plant.release = Math.max(0, plant.release - IK_TUNING.releaseRamp);
  }

  const target = new THREE.Vector3();
  const releasing = !plant.planted && plant.release > 0;
  if (plant.planted) {
    /* --- foot rollover ------------------------------------------------
     * The ankle is NOT what touches the ground. A real foot contacts at the
     * heel — behind and below the ankle — rolls through flat, and leaves from
     * the toe, ahead of and below it. That is what lets a leg cover a stride
     * without the hip having to drop: the effective limb is longer at both
     * ends of stance.
     *
     * Pinning the ankle itself at floor level, as this did, removes that
     * margin entirely. Her hips sit at exactly leg-length above the ankle, so
     * mid-stance was already full extension and the foot could only be down
     * for an instant either side of it. Measured consequence: zero
     * double-support frames in 400 — no moment with both feet on the ground,
     * which makes it a run, not a walk.
     *
     * `roll` is 0 at heel strike, 1 at toe-off (-1 while swinging). The
     * CONTACT POINT stays world-fixed; the ankle travels over it.
     */
    let ax = plant.pos.x, az = plant.pos.z, ay = floorY;
    if (roll >= 0) {
      const heelBack = footLen * 0.36;   // heel behind the ankle
      const toeFwd = footLen;            // toe ahead of the ankle
      // Ankle rides forward over the contact point, heel-to-toe.
      // Linear `roll` moved the ankle too early/far in late stance
      // (skill: walk late-stance slip 1.11 m/s). Real rollover is
      // back-loaded: slow through foot-flat, fast at push-off.
      const rock = roll * roll;
      const along = -heelBack + (heelBack + toeFwd) * rock;
      // ...and lifts at both ends: heel raised at contact, ankle high at push-off.
      // Determinant 4 of gait (Saunders/Inman/Eberhart 1953, the "ankle
      // rocker"): the ankle's centre of rotation is ELEVATED at heel strike,
      // LOWERED at foot flat, and elevated again at push-off. That double
      // elevation is what lets a leg span a stride it could not otherwise
      // reach -- effective limb length is longest exactly when the foot is
      // furthest from the hip.
      //
      // This raised the ankle 0.127 m at push-off but only 0.030 m at heel
      // strike, so heel strike was the binding constraint: 81% of stance
      // frames wanted 0.866 m of reach against 0.829 m of leg, and the foot
      // lagged its plant by the same 8.6 cm it was short. Both ends now lift.
      const heelLift = 1 - Math.min(1, roll / 0.25);
      const toeLift = Math.max(0, (roll - 0.62) / 0.38);
      const lift = footLen * (heelLift * heelLift * 0.58 + toeLift * toeLift * 1.05);
      ax += forward.x * along;
      az += forward.z * along;
      ay = floorY + lift;
    }
    /* Full authority. The target is the plant, not a blend toward the FK foot.
     *
     * That lerp was the buzz: the FK end of it travels with the body, so any
     * `hold` below 1 aimed the ankle at a moving point somewhere between where
     * the foot IS and where it SHOULD BE — and `hold` dropped below 1 on 36% of
     * stance frames. Authority now leaves through `weight` instead, which
     * blends the SOLVE RESULT toward the FK pose and never moves the target. */
    target.set(ax, ay, az);
    /* Never command a CONTACTING ankle higher than the rocker model itself
     * asks for.
     *
     * `lift` above is the ankle-rocker elevation and tops out at
     * footLen * 1.05 -- 0.127 m on this rig. Measured ankle height over 1200
     * frames of straight walking matched that exactly at the 90th percentile
     * (0.127 / 0.145 m). But the 99th percentile was 0.30-0.32 m and the peak
     * 0.35 m, i.e. two and a half times anything this function ever targets.
     * The excess comes in through the lerp: when the foot is only partly in
     * contact, (1 - h) of the FK foot's own height passes through, and if the
     * plant is out of reach the two-bone solve swings the whole limb to point
     * at it. Turning the foot IK off dropped the peak from 0.339 m to 0.107 m,
     * which is what identified this as the source rather than the gait.
     *
     * Clamping the RESULT rather than `ay` is deliberate. (With the lerp gone
     * the two coincide, but the clamp belongs on what is commanded.) */
    const ceilY = floorY + footLen * 1.05;
    if (target.y > ceilY) target.y = ceilY;
    plant.lastTarget.copy(target);
  } else if (releasing && plant.lastTarget.distanceTo(fkFoot) <= legLen) {
    // Frozen where the plant left it. The foot lets go by losing authority,
    // not by having its target walked somewhere else.
    target.copy(plant.lastTarget);
  } else {
    /* Reached when there is no plant, or when a `release` outlived the plant
     * that set it. astra_vrm_driver clears `planted` and `hold` directly when
     * the body changes hands between the walk and pose paths, and it has no
     * reason to know about a field added here — so a mode switch can leave a
     * live ramp aimed at a world position from before the switch, and the
     * solve would haul the leg out to reach it. A frozen target further away
     * than the leg is long is never a real release, so drop it and let FK have
     * the frame, rather than requiring every caller to remember a new field. */
    plant.release = 0;
    target.copy(fkFoot);
    target.y = Math.max(fkFoot.y, floorY + clearance);
  }

  /* Authority, and the only place a partial value is legitimate.
   *
   * planted  -> full; a foot on the floor is on the floor.
   * releasing -> the ramp, decaying to zero over ~5 frames.
   * neither  -> the old approach term, so a foot settling toward the ground
   *             still gets some help before it latches. */
  const authority = plant.planted
    ? 0.98
    : (plant.release > 0 ? plant.release * 0.98 : plant.contact * 0.6);
  const weight = Math.min(maxWeight, authority * maxWeight);
  if (weight < 0.02) return 0;

  const up = new THREE.Vector3(0, 1, 0);
  const right = new THREE.Vector3().crossVectors(forward, up);
  if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
  else right.normalize();

  const pole = hip
    .clone()
    .addScaledVector(forward, 0.75)
    .addScaledVector(right, side * 0.22)
    .addScaledVector(up, -0.08);

  /* GUARD THE RESULT, not just the target.
   *
   * The ceiling above bounds where the solve is AIMED. It does not bound where
   * the solve LANDS, and during turns those came apart: measured at the worst
   * frame, target y = 0.097 (ankle height, and reachable -- hip-to-plant 0.795
   * against a 0.829 leg) while the ankle finished at 1.15 m, above her own
   * hips at 0.94. A solve that misses a reachable target by a metre has not
   * solved anything, and the result read as her kicking her leg over her head
   * mid-pivot.
   *
   * It is rare rather than constant, which is why it needed a guard instead of
   * a redesign. Over five runs a turn, IK on, peaks at a median 0.284 m and a
   * max 0.294 m against 0.217 / 0.244 with the IK off -- the ordinary cost of
   * the solve is about 7 cm. The metre-high frames are an occasional
   * pathological solve, and single-run A/B badly overstated them.
   *
   * So: if the solve puts the ankle somewhere no gait ever asks for, undo it
   * and let FK have the frame. This cannot degrade the normal path -- it only
   * fires on results the rest of this file already treats as impossible -- and
   * a dropped frame of IK is invisible next to a leg over the head.
   */
  const _q0 = root.quaternion.clone();
  const _q1 = mid.quaternion.clone();
  twoBoneIK(root, mid, tip, target, pole, weight);
  tip.updateWorldMatrix(true, false);
  const _tipY = tip.getWorldPosition(new THREE.Vector3()).y;
  if (_tipY > floorY + IK_TUNING.solveCeiling) {
    root.quaternion.copy(_q0);
    mid.quaternion.copy(_q1);
    root.updateWorldMatrix(false, true);
    plant.solveRejected = (plant.solveRejected || 0) + 1;
  }
  return weight;
}

/**
 * Continuous stance weight from gait phase.
 *
 * Delegates to the gait cycle convention in astra_rig.mjs. It used to carry
 * its own copy — left contact at cycle fraction 0, stance 0.00-0.60 — while
 * poseWalk actually put the left foot on the floor over 0.15-0.80. The IK
 * consequently planted a foot that was still swinging and released one that
 * was still loaded, dragging the plant across the floor: measured stance slip
 * 0.61 m/s under a 1.27 m/s walk. There is now exactly one definition.
 */
export function stanceWeights(phase) {
  const f = cycleFraction(phase);
  return {
    L: stanceAt(f, GAIT.heelStrike),
    R: stanceAt(f, (GAIT.heelStrike + 0.5) % 1),
    u: f,
  };
}
