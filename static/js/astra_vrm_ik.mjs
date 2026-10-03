/**
 * astra_vrm_ik.mjs — Two-bone IK + foot planting used by the VRM gait (superset of astra_ik.mjs).
 *
 * Ported from astra-complete.zip (src/lib/*.ts) by transpiling the
 * TypeScript to ESM and rewriting module specifiers to /static/js/ paths.
 * Behaviour is unchanged from the source package.
 */
import * as THREE from "three";
function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}
function angleFromCosines(a, b, opp) {
  const cos = (a * a + b * b - opp * opp) / (2 * a * b);
  return Math.acos(clamp(cos, -1, 1));
}
function setWorldQuaternion(bone, worldQ) {
  if (bone.parent) {
    const parentQ = bone.parent.getWorldQuaternion(new THREE.Quaternion());
    bone.quaternion.copy(parentQ.invert().multiply(worldQ));
  } else {
    bone.quaternion.copy(worldQ);
  }
  bone.updateMatrix();
}
function twoBoneIK(root, mid, tip, target, pole, weight = 1) {
  if (weight <= 1e-4) return false;
  root.updateWorldMatrix(true, false);
  mid.updateWorldMatrix(true, false);
  tip.updateWorldMatrix(true, false);
  const a = root.getWorldPosition(new THREE.Vector3());
  const b = mid.getWorldPosition(new THREE.Vector3());
  const c = tip.getWorldPosition(new THREE.Vector3());
  const t = target.clone();
  const lab = a.distanceTo(b);
  const lbc = b.distanceTo(c);
  if (lab < 1e-6 || lbc < 1e-6) return false;
  const maxReach = lab + lbc - 1e-4;
  const minReach = Math.abs(lab - lbc) + 1e-4;
  const lat = clamp(a.distanceTo(t), minReach, maxReach);
  const ac = t.clone().sub(a);
  if (ac.lengthSq() < 1e-10) return false;
  ac.normalize();
  const ap = pole.clone().sub(a);
  let n = ap.addScaledVector(ac, -ap.dot(ac));
  if (n.lengthSq() < 1e-10) {
    n = new THREE.Vector3(0, 1, 0).cross(ac);
    if (n.lengthSq() < 1e-10) n.set(1, 0, 0).cross(ac);
  }
  n.normalize();
  const angleA = angleFromCosines(lab, lat, lbc);
  const midPos = a.clone().addScaledVector(ac, lab * Math.cos(angleA)).addScaledVector(n, lab * Math.sin(angleA));
  const ab = b.clone().sub(a);
  if (ab.lengthSq() < 1e-10) return false;
  ab.normalize();
  const abDesired = midPos.clone().sub(a).normalize();
  const rootDelta = new THREE.Quaternion().setFromUnitVectors(ab, abDesired);
  const rootWorld0 = root.getWorldQuaternion(new THREE.Quaternion());
  const rootWorld1 = rootWorld0.clone().premultiply(rootDelta);
  const bc = c.clone().sub(b);
  if (bc.lengthSq() < 1e-10) return false;
  bc.normalize();
  const bcAfter = bc.clone().applyQuaternion(rootDelta);
  const bcDesired = t.clone().sub(midPos);
  if (bcDesired.lengthSq() < 1e-10) return false;
  bcDesired.normalize();
  const midDelta = new THREE.Quaternion().setFromUnitVectors(bcAfter, bcDesired);
  const midWorld0 = mid.getWorldQuaternion(new THREE.Quaternion());
  const midWorldAfterRoot = midWorld0.clone().premultiply(rootDelta);
  const midWorld1 = midWorldAfterRoot.clone().premultiply(midDelta);
  if (weight < 1) {
    rootWorld1.slerp(rootWorld0, 1 - weight);
    midWorld1.slerp(midWorld0, 1 - weight);
  }
  setWorldQuaternion(root, rootWorld1);
  root.updateWorldMatrix(true, true);
  setWorldQuaternion(mid, midWorld1);
  mid.updateWorldMatrix(true, true);
  return true;
}
const solveTwoBoneIK = twoBoneIK;
function createFootPlant() {
  return { planted: false, pos: new THREE.Vector3(), hold: 0 };
}
function applyFootIK(input) {
  const {
    root,
    mid,
    tip,
    fkFoot,
    stance,
    floorY,
    forward,
    side,
    plant,
    maxWeight = 0.9,
    clearance = 0.018
  } = input;
  const nearFloor = fkFoot.y < floorY + 0.2;
  if (stance > 0.22 && nearFloor) {
    if (!plant.planted) {
      plant.planted = true;
      plant.pos.set(fkFoot.x, floorY, fkFoot.z);
      plant.hold = 1;
    } else {
      plant.pos.y = floorY;
      plant.hold = Math.min(1, plant.hold + 0.28);
    }
  } else {
    plant.hold = Math.max(0, plant.hold - 0.1);
    if (plant.hold <= 0.01) {
      plant.planted = false;
      plant.hold = 0;
    }
  }
  const target = new THREE.Vector3();
  if (plant.planted && plant.hold > 0) {
    const h = plant.hold;
    target.set(
      THREE.MathUtils.lerp(fkFoot.x, plant.pos.x, h * 0.96),
      floorY,
      THREE.MathUtils.lerp(fkFoot.z, plant.pos.z, h * 0.96)
    );
  } else {
    target.copy(fkFoot);
    target.y = Math.max(fkFoot.y, floorY + clearance);
  }
  const weight = Math.min(
    maxWeight,
    Math.max(stance * 0.55, plant.hold * 0.98) * maxWeight
  );
  if (weight < 0.02) return 0;
  const hip = root.getWorldPosition(new THREE.Vector3());
  const up = new THREE.Vector3(0, 1, 0);
  const right = new THREE.Vector3().crossVectors(forward, up);
  if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
  else right.normalize();
  const pole = hip.clone().addScaledVector(forward, 0.75).addScaledVector(right, side * 0.22).addScaledVector(up, -0.08);
  twoBoneIK(root, mid, tip, target, pole, weight);
  return weight;
}
function applyFootTargetIK(root, mid, tip, target, forward, side, weight) {
  if (weight < 0.02) return 0;
  const hip = root.getWorldPosition(new THREE.Vector3());
  const up = new THREE.Vector3(0, 1, 0);
  const right = new THREE.Vector3().crossVectors(forward, up);
  if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
  else right.normalize();
  const pole = hip.clone().addScaledVector(forward, 0.85).addScaledVector(right, side * 0.22).addScaledVector(up, -0.05);
  twoBoneIK(root, mid, tip, target, pole, Math.min(1, weight));
  return weight;
}
function measureChainLengths(root, mid, tip) {
  const a = root.getWorldPosition(new THREE.Vector3());
  const b = mid.getWorldPosition(new THREE.Vector3());
  const c = tip.getWorldPosition(new THREE.Vector3());
  return { upper: a.distanceTo(b), lower: b.distanceTo(c), total: a.distanceTo(b) + b.distanceTo(c) };
}
function clampFootTarget(root, mid, tip, target, maxFrac = 0.94, minY) {
  const hip = root.getWorldPosition(new THREE.Vector3());
  const midP = mid.getWorldPosition(new THREE.Vector3());
  const tipP = tip.getWorldPosition(new THREE.Vector3());
  const reach = (hip.distanceTo(midP) + midP.distanceTo(tipP)) * maxFrac;
  const d = target.distanceTo(hip);
  if (d > reach && d > 1e-5) {
    target.lerpVectors(hip, target, reach / d);
  }
  if (minY !== void 0) target.y = Math.max(target.y, minY);
  return target;
}
export {
  applyFootIK,
  applyFootTargetIK,
  clampFootTarget,
  createFootPlant,
  measureChainLengths,
  solveTwoBoneIK,
  twoBoneIK
};
