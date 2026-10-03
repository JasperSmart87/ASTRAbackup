/**
 * astra_ik.mjs — two-bone IK + foot plant (from astra-vessel zip two-bone-ik.ts)
 * Keeps stance feet planted so walk does not skate.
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

/**
 * Analytic two-bone IK. Mutates root and mid local rotations.
 */
export function twoBoneIK(root, mid, tip, target, pole, weight = 1) {
  if (!root || !mid || !tip || weight <= 1e-4) return false;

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

  let n = pole.clone().sub(a);
  n.addScaledVector(ac, -n.dot(ac));
  if (n.lengthSq() < 1e-10) {
    n = new THREE.Vector3(0, 1, 0).cross(ac);
    if (n.lengthSq() < 1e-10) n.set(1, 0, 0).cross(ac);
  }
  n.normalize();

  const angleA = angleFromCosines(lab, lat, lbc);
  const midPos = a
    .clone()
    .addScaledVector(ac, lab * Math.cos(angleA))
    .addScaledVector(n, lab * Math.sin(angleA));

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

export function createFootPlant() {
  return { planted: false, pos: new THREE.Vector3(), hold: 0 };
}

/**
 * Plant stance foot on floorY and IK-solve the leg.
 * side: +1 left, -1 right
 */
export function applyFootIK({
  root, mid, tip, fkFoot, stance, floorY, forward, side, plant,
  maxWeight = 0.92, clearance = 0.016,
}) {
  if (!root || !mid || !tip || !plant) return 0;

  const nearFloor = fkFoot.y < floorY + 0.22;
  if (stance > 0.2 && nearFloor) {
    if (!plant.planted) {
      plant.planted = true;
      plant.pos.set(fkFoot.x, floorY, fkFoot.z);
      plant.hold = 1;
    } else {
      plant.pos.y = floorY;
      plant.hold = Math.min(1, plant.hold + 0.3);
    }
  } else {
    plant.hold = Math.max(0, plant.hold - 0.12);
    if (plant.hold <= 0.01) {
      plant.planted = false;
      plant.hold = 0;
    }
  }

  const target = new THREE.Vector3();
  if (plant.planted && plant.hold > 0) {
    const h = plant.hold;
    target.set(
      THREE.MathUtils.lerp(fkFoot.x, plant.pos.x, h * 0.97),
      floorY,
      THREE.MathUtils.lerp(fkFoot.z, plant.pos.z, h * 0.97)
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

  const pole = hip
    .clone()
    .addScaledVector(forward, 0.75)
    .addScaledVector(right, side * 0.22)
    .addScaledVector(up, -0.08);

  twoBoneIK(root, mid, tip, target, pole, weight);
  return weight;
}

/** Continuous stance weight from gait phase (Perry ~60% stance). */
export function stanceWeights(phase) {
  // phase in radians 0..2π; left contact at 0, right at π
  const u = ((phase % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2) / (Math.PI * 2);
  const sm = (t) => {
    const x = Math.max(0, Math.min(1, t));
    return x * x * (3 - 2 * x);
  };
  const stanceOf = (half) => {
    let s = u - half;
    if (s < 0) s += 1;
    if (s < 0.08) return sm(s / 0.08);
    if (s < 0.5) return 1;
    if (s < 0.6) return 1 - sm((s - 0.5) / 0.1);
    return 0;
  };
  return { L: stanceOf(0), R: stanceOf(0.5), u };
}
