/**
 * Analytic two-bone inverse kinematics.
 *
 * Solves root → mid → tip so the tip reaches a world-space target.
 * Pole vector fixes the mid-joint plane (knee / elbow bend).
 *
 * Law-of-cosines placement + world-quaternion look-at, same family as
 * Unity Animation Rigging / Unreal Control Rig two-bone constraints.
 */

import * as THREE from "three";

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

/** Angle at the vertex between sides a,b opposite `opp` (law of cosines). */
function angleFromCosines(a: number, b: number, opp: number) {
  const cos = (a * a + b * b - opp * opp) / (2 * a * b);
  return Math.acos(clamp(cos, -1, 1));
}

function setWorldQuaternion(bone: THREE.Bone, worldQ: THREE.Quaternion) {
  if (bone.parent) {
    const parentQ = bone.parent.getWorldQuaternion(new THREE.Quaternion());
    bone.quaternion.copy(parentQ.invert().multiply(worldQ));
  } else {
    bone.quaternion.copy(worldQ);
  }
  bone.updateMatrix();
}

/**
 * Analytic two-bone IK. Mutates `root` and `mid` local rotations.
 *
 * @param root  Upper bone (hip / shoulder)
 * @param mid   Lower bone (knee / elbow)
 * @param tip   End effector (foot / hand) — read for length only
 * @param target World-space tip target
 * @param pole   World-space pole (knee bend hint)
 * @param weight 0 = leave FK, 1 = full IK
 */
export function twoBoneIK(
  root: THREE.Bone,
  mid: THREE.Bone,
  tip: THREE.Bone,
  target: THREE.Vector3,
  pole: THREE.Vector3,
  weight = 1,
): boolean {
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

  // Pole projected onto plane ⊥ AC
  const ap = pole.clone().sub(a);
  let n = ap.addScaledVector(ac, -ap.dot(ac));
  if (n.lengthSq() < 1e-10) {
    n = new THREE.Vector3(0, 1, 0).cross(ac);
    if (n.lengthSq() < 1e-10) n.set(1, 0, 0).cross(ac);
  }
  n.normalize();

  // Mid joint sits on the circle around AC at distance lab from A
  const angleA = angleFromCosines(lab, lat, lbc);
  const midPos = a
    .clone()
    .addScaledVector(ac, lab * Math.cos(angleA))
    .addScaledVector(n, lab * Math.sin(angleA));

  // Root: rotate so current AB aims at midPos
  const ab = b.clone().sub(a);
  if (ab.lengthSq() < 1e-10) return false;
  ab.normalize();
  const abDesired = midPos.clone().sub(a).normalize();
  const rootDelta = new THREE.Quaternion().setFromUnitVectors(ab, abDesired);

  const rootWorld0 = root.getWorldQuaternion(new THREE.Quaternion());
  const rootWorld1 = rootWorld0.clone().premultiply(rootDelta);

  // Mid: after rootDelta, BC is rotated; aim tip at target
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

/** Alias */
export const solveTwoBoneIK = twoBoneIK;

/* ─── Foot plant + leg IK ─────────────────────────────────────────── */

export interface FootPlantState {
  planted: boolean;
  pos: THREE.Vector3;
  hold: number;
}

export function createFootPlant(): FootPlantState {
  return { planted: false, pos: new THREE.Vector3(), hold: 0 };
}

export interface FootIKInput {
  root: THREE.Bone;
  mid: THREE.Bone;
  tip: THREE.Bone;
  /** FK foot world position after gait */
  fkFoot: THREE.Vector3;
  /** 0..1 stance / heel weight */
  stance: number;
  floorY: number;
  /** Character forward (world unit) */
  forward: THREE.Vector3;
  /** +1 left, −1 right */
  side: number;
  plant: FootPlantState;
  maxWeight?: number;
  clearance?: number;
}

/**
 * Plant stance feet on the floor and two-bone-solve the leg.
 * @returns applied IK weight
 */
export function applyFootIK(input: FootIKInput): number {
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
    clearance = 0.018,
  } = input;

  // Plant earlier and hold harder so stance feet don't skate
  const nearFloor = fkFoot.y < floorY + 0.2;
  if (stance > 0.22 && nearFloor) {
    if (!plant.planted) {
      plant.planted = true;
      plant.pos.set(fkFoot.x, floorY, fkFoot.z);
      plant.hold = 1;
    } else {
      // Lock XZ at first plant — only refresh Y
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
    // Strong plant lock (0.96) — FK only bleeds in slightly during unload
    target.set(
      THREE.MathUtils.lerp(fkFoot.x, plant.pos.x, h * 0.96),
      floorY,
      THREE.MathUtils.lerp(fkFoot.z, plant.pos.z, h * 0.96),
    );
  } else {
    target.copy(fkFoot);
    target.y = Math.max(fkFoot.y, floorY + clearance);
  }

  const weight = Math.min(
    maxWeight,
    Math.max(stance * 0.55, plant.hold * 0.98) * maxWeight,
  );
  if (weight < 0.02) return 0;

  const hip = root.getWorldPosition(new THREE.Vector3());
  const up = new THREE.Vector3(0, 1, 0);
  const right = new THREE.Vector3().crossVectors(forward, up);
  if (right.lengthSq() < 1e-6) right.set(1, 0, 0);
  else right.normalize();

  // Pole ahead of character + slight outward so knees don't invert
  const pole = hip
    .clone()
    .addScaledVector(forward, 0.75)
    .addScaledVector(right, side * 0.22)
    .addScaledVector(up, -0.08);

  twoBoneIK(root, mid, tip, target, pole, weight);
  return weight;
}

export function measureChainLengths(root: THREE.Bone, mid: THREE.Bone, tip: THREE.Bone) {
  const a = root.getWorldPosition(new THREE.Vector3());
  const b = mid.getWorldPosition(new THREE.Vector3());
  const c = tip.getWorldPosition(new THREE.Vector3());
  return { upper: a.distanceTo(b), lower: b.distanceTo(c), total: a.distanceTo(b) + b.distanceTo(c) };
}
