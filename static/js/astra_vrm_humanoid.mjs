/**
 * astra_vrm_humanoid.mjs — ASTRA_ROOM_NORMALIZED_BONES (staged 2026-11-09).
 *
 * When the switch is on, humanoid pose reads/writes go through three-vrm's
 * normalised bones (identity rest, VRM T-pose axes). humanoid.update() then
 * copies that pose onto the raw skinned bones, compensating for exporters
 * that rewrite rest rotations (a Blender VRM round trip is the case this
 * was written for).
 *
 * Off: every helper is a no-op or a raw-bone pass-through, matching today.
 * Eyes stay raw even when the switch is on: AstraFace writes them after the
 * copy, and a later humanoid.update() would discard a normalised eye. The
 * sync helper therefore restores raw eye locals after the copy.
 */
import { settings } from "/static/js/astra_settings.mjs?v=eh2";

const EYE_NAMES = ["leftEye", "rightEye"];

export function normalizedBonesOn() {
  return settings.room_normalized_bones === true;
}

/**
 * Bone node to read or write for a humanoid pose.
 * Eyes always return the raw node. Off, or if normalised bones are missing,
 * this is getRawBoneNode (same as today).
 */
export function getPoseBoneNode(humanoid, name) {
  if (!humanoid || !name) return null;
  const raw = typeof humanoid.getRawBoneNode === "function"
    ? humanoid.getRawBoneNode(name)
    : (typeof humanoid.getBoneNode === "function" ? humanoid.getBoneNode(name) : null);
  if (name === "leftEye" || name === "rightEye" || !normalizedBonesOn()) return raw || null;
  const nb = typeof humanoid.getNormalizedBoneNode === "function"
    ? humanoid.getNormalizedBoneNode(name)
    : null;
  return nb || raw || null;
}

/** Always the raw skinned bone, for world-space reads (touch zones, own-eyes camera). */
export function getWorldBoneNode(humanoid, name) {
  if (!humanoid || !name) return null;
  if (typeof humanoid.getRawBoneNode === "function") return humanoid.getRawBoneNode(name) || null;
  if (typeof humanoid.getBoneNode === "function") return humanoid.getBoneNode(name) || null;
  return null;
}

/**
 * Rig-keyed map of RAW humanoid bones. Same keys the driver Rig uses.
 * World-space hit tests must use this, not the pose Rig, when the switch is
 * on: the visible mesh is on the raw skeleton.
 */
const HUMANOID_TO_RIG = {
  hips: "hips", spine: "spine", chest: "chest", upperChest: "chestUpper",
  neck: "neck", head: "head",
  leftUpperLeg: "leftUpLeg", leftLowerLeg: "leftLeg", leftFoot: "leftFoot", leftToes: "leftToe",
  rightUpperLeg: "rightUpLeg", rightLowerLeg: "rightLeg", rightFoot: "rightFoot", rightToes: "rightToe",
  leftShoulder: "leftShoulder", leftUpperArm: "leftArm", leftLowerArm: "leftForeArm", leftHand: "leftHand",
  rightShoulder: "rightShoulder", rightUpperArm: "rightArm", rightLowerArm: "rightForeArm", rightHand: "rightHand",
  leftEye: "leftEye", rightEye: "rightEye",
};

export function getRawRigBones(humanoid) {
  const out = {};
  if (!humanoid) return out;
  for (const vrmName in HUMANOID_TO_RIG) {
    const b = getWorldBoneNode(humanoid, vrmName);
    if (b) out[HUMANOID_TO_RIG[vrmName]] = b;
  }
  return out;
}

/**
 * Copy the normalised pose onto the raw skinned bones.
 * No-op when the switch is off. Raw eye locals are saved and restored so a
 * sync after AstraFace cannot freeze her eyes.
 */
export function syncNormalizedHumanoid(vrm) {
  if (!normalizedBonesOn()) return false;
  const humanoid = vrm && vrm.humanoid;
  if (!humanoid || typeof humanoid.update !== "function") return false;
  const saved = [];
  for (const name of EYE_NAMES) {
    const b = typeof humanoid.getRawBoneNode === "function" ? humanoid.getRawBoneNode(name) : null;
    if (b) saved.push([b, b.quaternion.clone(), b.position.clone()]);
  }
  const prev = humanoid.autoUpdateHumanBones;
  try {
    humanoid.autoUpdateHumanBones = true;
    humanoid.update();
  } catch (_) {
    return false;
  } finally {
    try { humanoid.autoUpdateHumanBones = prev; } catch (_) { /* */ }
    for (const [b, q, p] of saved) {
      b.quaternion.copy(q);
      b.position.copy(p);
    }
  }
  return true;
}
