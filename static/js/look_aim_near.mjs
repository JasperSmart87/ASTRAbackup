/* Aim at a near, low object so it can enter the 10° optical-axis reticle
 * before a grasp. This replaces staged_fixes27's blind id-bind.
 *
 * A floor object ~0.8 m from a standing eye (~1.4–1.6 m) sits 55–65° down.
 * The live lookPitch cap is 35°, so she cannot look at it. This module:
 *   - raises the recommended pad look-pitch cap to 75° (covers standing
 *     1.6 m eye, 0.7 m range, plus 10° of reticle slop)
 *   - tells the pad how far to look down, and whether a lean/crouch is
 *     still needed if the cap cannot reach the required pitch
 *   - never returns a grasp target that is not on the reticle
 */
export const RETICLE_CONE_DEG = 10;
export const LOOK_PITCH_CAP = 75;
export const NEAR_M = 1.5;
export const DEFAULT_EYE_Y = 1.5;
export const DEFAULT_FLOOR_OBJ_Y = 0.1;

export function pitchDownDeg(eyeY, objY, horizM) {
  if (horizM == null || !isFinite(horizM) || horizM <= 1e-6) return null;
  if (eyeY == null || objY == null || !isFinite(eyeY) || !isFinite(objY)) return null;
  return Math.atan((eyeY - objY) / horizM) * 180 / Math.PI;
}

/** How to put a near low object on the optical axis, if it can be done. */
export function aimPlan(distanceM, opts) {
  const o = opts || {};
  const cap = o.lookPitchCap == null ? LOOK_PITCH_CAP : o.lookPitchCap;
  const eyeY = o.eyeY == null ? DEFAULT_EYE_Y : o.eyeY;
  const objY = o.objY == null ? DEFAULT_FLOOR_OBJ_Y : o.objY;
  const nearM = o.nearM == null ? NEAR_M : o.nearM;
  const cone = o.coneDeg == null ? RETICLE_CONE_DEG : o.coneDeg;
  if (distanceM == null || !isFinite(distanceM) || distanceM > nearM || distanceM < 0) {
    return { ok: false, reason: "not-near" };
  }
  const need = pitchDownDeg(eyeY, objY, distanceM);
  if (need == null) return { ok: false, reason: "no-angle" };
  const lookPitch = Math.min(cap, need);
  const leftover = need - lookPitch;
  // A lean/crouch is asked when the cap cannot get the axis within the cone.
  const lean = leftover > cone;
  // Rough lean: drop the eyes until leftover <= cone, if a modest 0.5 m drop would do it.
  let eyeDrop = 0;
  if (lean) {
    const maxDrop = o.maxEyeDrop == null ? 0.5 : o.maxEyeDrop;
    const want = Math.tan((lookPitch + cone) * Math.PI / 180) * distanceM;
    const drop = Math.max(0, (eyeY - objY) - want);
    eyeDrop = Math.min(maxDrop, drop);
  }
  const eyeAfter = eyeY - eyeDrop;
  const needAfter = pitchDownDeg(eyeAfter, objY, distanceM);
  const onAxis = needAfter != null && Math.abs(needAfter - lookPitch) <= cone;
  return {
    ok: onAxis,
    reason: onAxis ? "aim" : "still-off-axis",
    needDeg: +need.toFixed(1),
    lookPitch: +lookPitch.toFixed(1),
    lean,
    eyeDrop: +eyeDrop.toFixed(3),
    needAfterDeg: needAfter == null ? null : +needAfter.toFixed(1),
  };
}

/**
 * Aim at a near leftover arrival before grasping when the reticle is empty
 * or already names a *different* thing (23:21: a wardrobe on the optical
 * axis, with the ball she had just arrived at sitting ~60° down).
 * A far leftover is not aimed at. If the reticle already names the arrival, no aim.
 */
export function shouldAimAtArrived(reticle, lastArrived, opts) {
  const o = opts || {};
  const nearM = o.nearM == null ? NEAR_M : o.nearM;
  if (!lastArrived || !lastArrived.id) return false;
  const dist = lastArrived.distance;
  if (dist == null || !isFinite(dist) || dist > nearM || dist < 0) return false;
  if (reticle && reticle.id && String(reticle.id) === String(lastArrived.id)) return false;
  return true;
}

/**
 * After aiming, a grasp may use only a reticle hit — never a blind id bind.
 */
export function graspFromReticle(reticle, aimedId) {
  if (reticle && reticle.id) {
    return { id: reticle.id, distance: reticle.distance, named: false, from: "reticle" };
  }
  return null;
}
