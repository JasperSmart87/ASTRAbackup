/**
 * astra_vrm_driver.mjs — VRM 1.0 body driver for the Astra vessel.
 *
 * Binds together the animation stack ported from astra-complete.zip and the
 * face/locomotion layers already in this repo:
 *
 *   Locomotion (ours) ─ where she goes, how fast, when she pivots
 *        │  speed, yaw, walk blend
 *        ▼
 *   applyVrmGait (theirs) ─ pose library, multi-phase idle, footstep IK
 *        │
 *        ▼
 *   spring bones (VRoid, tuned) ─ hair / skirt / bust
 *        │
 *        ▼
 *   AstraFace (ours) ─ blink, saccades, expression, visemes
 *
 * Four integration decisions, each forced by something measured:
 *
 * 1. **Walking uses OUR gait, not theirs.** The source package animates a
 *    stationary showcase — its root only sways ±3 cm. Driven with a root that
 *    actually crosses the room, its footstep planner re-plants every few
 *    frames and the feet simply ride along: measured stance-foot slip was
 *    1.26–2.8× the distance travelled across a 4×4 sweep of speed and cadence,
 *    i.e. worse than no IK at all. `poseWalk` + `astra_ik` measure 0.9000 m
 *    per cycle against a 0.9 m stride, so locomotion runs on that.
 *
 * 2. **Their pose library drives everything else.** `applyVrmGait` is
 *    excellent at what it was built for — 25 authored poses, multi-phase idle,
 *    transition memory — so it owns the body whenever a pose is held, and the
 *    vessel parks her while it does.
 *
 * 3. **AstraFace owns the face.** `applyVrmGait` is called with
 *    `suppressFace`. Two writers on one expression means whoever runs last
 *    wins: blinks stutter and lipsync gets stomped.
 *
 * 4. **Raw morphs, not VRM expressions.** Every expression on this model is a
 *    1:1 wrapper over a single `Fcl_*` morph (verified: no material or texture
 *    binds, no binary flags). Driving morphs directly reaches the ~43 shapes
 *    the 14 presets never expose — inner-brow-only sadness, Duchenne eye
 *    narrowing, per-side lids — so AstraFace runs its normal morph path and
 *    `expressionManager` sits at zero underneath.
 *
 * Kept from the package regardless of which body path is live: MToon toon
 * shading, the tuned VRoid spring bones (95 joints, 4 added body colliders),
 * and the humanoid map.
 */

import * as THREE from "three";
import { VRMLoaderPlugin, VRMUtils } from "/static/js/vendor/three-vrm.module.min.js";
import {
  createVrmGaitState, applyVrmGait, finalizeVrmFrame, VRM_FOOT_OFFSET_Y,
} from "/static/js/astra_vrm_gait.mjs?v=eh1";
import { setupVrmSprings, applySpringFeel, springFeelFromSoftness, pulseSpringsFromGait, impulseSprings, attachPointerCollider, rebaseGravity } from "/static/js/astra_vrm_springs.mjs";
import { createFootstepState } from "/static/js/astra_footstep_gait.mjs";
import { GESTURE_POSE_IDS as ARM_GESTURE_IDS } from "/static/js/astra_arm_kinematics.mjs?v=eh1";
import { POSES, poseFromAction, setSleepSoftArms } from "/static/js/astra_vrm_poses.mjs";
import { AstraFace } from "/static/js/astra_face.mjs?v=er5";
import { stepHandClear, stepSleeveFollow } from "/static/js/astra_hand_clear.mjs";  // ASTRA_HAND_CLEAR
import { settings as vesselFlags } from "/static/js/astra_settings.mjs?v=eh2";
import { getPoseBoneNode, getWorldBoneNode, syncNormalizedHumanoid, normalizedBonesOn } from "/static/js/astra_vrm_humanoid.mjs";  // ASTRA_ROOM_NORMALIZED_BONES
import { Rig, poseWalk, strideLength, bodyOffset } from "/static/js/astra_rig.mjs";

/* Bones cross-faded at the Mixamo <-> procedural handover. The main skeleton
 * only -- fingers and springs are owned elsewhere. */
const MIX_FADE_BONES = [
  "hips", "spine", "chest", "neck", "head",
  "leftUpLeg", "leftLeg", "leftFoot", "rightUpLeg", "rightLeg", "rightFoot",
  "leftShoulder", "leftArm", "leftForeArm", "leftHand",
  "rightShoulder", "rightArm", "rightForeArm", "rightHand",
];
import { setReachObserver, aimHandToCharOffset, reachToPoint, armLength }
  from "/static/js/astra_arm_kinematics.mjs?v=eh1";
import { MixamoLocoLayer } from "/static/js/astra_mixamo_loco.mjs";

/* ASTRA_ANIM_HANDOVER_FADE (batch 20261013-2345-animroom): with the switch on, the handover crossfade covers
 * every humanoid bone the clip can write -- the main skeleton above plus upper chest, toes and fingers --
 * not only MIX_FADE_BONES, and the pose path (idle/bored <-> pose library) crossfades too. Spring bones
 * (J_Sec_*) are not humanoid bones and are never in this list: the spring solver keeps them as before. */
const HANDOVER_EXTRA = ["chestUpper", "leftToe", "rightToe"];
const HANDOVER_FINGERS = ["Thumb", "Index", "Middle", "Ring", "Little"].flatMap((f) =>
  ["left", "right"].flatMap((side) =>
    (f === "Thumb" ? ["Metacarpal", "Proximal", "Distal"] : ["Proximal", "Intermediate", "Distal"])
      .map((seg) => `${side}${f}${seg}`)));
/* The pose path leaves head, neck and eyes to _aimHead / AstraFace, which write them after this fade. */
const POSE_FADE_SKIP = new Set(["neck", "head", "leftEye", "rightEye"]);
const POSE_FADE_S = 0.3;
/* ASTRA_GETUP_ARM_EASE (Wren, 17 Nov 2026). The get-up clip is cut at pose-blend 0.8 with its left arm at ~95 deg, and the
 * 0.25 s clip fade (astra_mixamo_loco updateGetUp) drops it to ~20 deg in 0.2 s: "a hand slipping out of someone's grip" (her
 * words). From the cut the arms may move no faster than ARM_HANDBACK_DEG_S while they catch up with whatever now owns them
 * (the fading clip, then the idle clip); POSE_FADE_ARM_S is the catch-up time that speed gives for a ~95 deg gap. */
const POSE_FADE_ARM_S = 0.8;
const ARM_HANDBACK_DEG_S = 120;
/* ASTRA_POSE_ARM_EASE (Wren, 17 Nov 2026): on every pose change the arms travel from where they were to the new pose in
 * (time since the change) 0.45 s for a calm target, 0.25 s for a gesture target, instead of being written at the target on frame 0
 * (measured one-frame arm steps: celebrate>idle 177 deg, celebrate>lay 103, think>lay 96, wave>idle 93, speak>lay 56). It is a
 * follower on the arm bones AFTER every layer has written them, so it also covers the Mixamo idle takeover and does not care
 * how the target jumps (a stage boundary in the pose path). No arm bone moves faster than ARM_POSE_DEG_S (11 deg a frame at 30 fps).
 * Exits from sleep/lay run under it too (ASTRA_WAKE_ARMS holds their arms in the pose path; the stand-up clip then overlays them).
 * Entry-ramp poses already travel. */
const POSE_ARM_EASE_CALM_S = 0.45;
const POSE_ARM_EASE_GESTURE_S = 0.25;
const ARM_POSE_DEG_S = 330;
const ARM_POSE_HOLD_S = 3.5;
const ARM_EASE_KEYS = ["leftShoulder", "leftArm", "leftForeArm", "leftHand", "rightShoulder", "rightArm", "rightForeArm", "rightHand"];
const WARN_EVERY_MS = 10000;
import { applyFootIK, createFootPlant, stanceWeights, twoBoneIK } from "/static/js/astra_ik.mjs";

/* scratch for the ball-joint limit decomposition -- per-frame, never kept */
const _sepA = new THREE.Vector3();
const _sepB = new THREE.Vector3();
const _sepDir = new THREE.Vector3();
const _sepArm = new THREE.Vector3();
const _sepAxis = new THREE.Vector3();
const _sepQ = new THREE.Quaternion();
const _SEP_IDENT = new THREE.Quaternion();
/* anterior pelvic tilt, radians. Tunable by eye: v.stance(0.14) */
let STANCE_TILT = 0.16;
export function setStanceTilt(x) {
  STANCE_TILT = Math.max(-0.1, Math.min(0.35, Number(x)));
  return STANCE_TILT;
}
const _SEP_AXV = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
const _sepAnch = new THREE.Matrix4();
const _blClamped = new THREE.Quaternion();
const _sepP0 = new THREE.Vector3();
const _sepP1 = new THREE.Vector3();
const _sepP2 = new THREE.Vector3();
const _sepP3 = new THREE.Vector3();
/** A region's capsule from its bone's CURRENT matrix -- the soft-tissue
 * module's own capsules are captured before this solver's corrections are
 * applied, so measuring from them can never see a correction land. */
/* the rigid core of a spring region (the bust) stops short of the dome */
function sepTrimTip(p0, p1, cut) {
  if (!(cut > 0)) return;
  const len = p0.distanceTo(p1);
  if (len <= cut + 0.005) { p1.lerp(p0, 1 - 0.005 / Math.max(len, 1e-6)); return; }
  p1.lerp(p0, cut / len);
}
/* a forearm's radius at the contact: measured at the elbow end, a wrist at
 * the far end; every other region keeps its one radius */
function sepRadiusAt(r, contact, p0, p1, S) {
  if (!/^loarm/.test(r.key)) return r.radius;
  const l2 = p0.distanceToSquared(p1);
  if (l2 < 1e-10) return r.radius;
  let t = ((contact.x - p0.x) * (p1.x - p0.x) + (contact.y - p0.y) * (p1.y - p0.y) + (contact.z - p0.z) * (p1.z - p0.z)) / l2;
  t = t < 0 ? 0 : (t > 1 ? 1 : t);
  return r.radius + (S.wristRadius - r.radius) * t;
}
function sepCapsule(r, outP0, outP1) {
  r.bone.updateWorldMatrix(true, false);
  /* THE AXIS CARRIES A SIGN. astra_soft_tissue derives `axisVec` from the
   * child bone's offset -- (-1,0,0) for the right arm, (0,-1,0) for both
   * legs -- and keeps only the dominant LETTER in `axis`. Rebuilding the
   * capsule here from the letter aimed the right arm's capsules away from
   * the arm (the upper one reached above her head in idle) and stood both
   * thigh capsules up through her torso, so this solver corrected a
   * phantom right forearm buried in her chest and collided forearms with
   * phantom thighs at belly height: every symmetric arm pose needed 30-50
   * deg of correction on the right and none on the left. Measured
   * 2026-09-09, capsule direction against the real limb: soft-tissue's own
   * p0/p1 cos +0.98..+1.00; this function's cos -1.00 on uparm-R, loarm-R
   * and all four legs. The soft-tissue module says all of this in its own
   * comment; it was not read here. Outlines are sovereign, and they have
   * to be where the body is. */
  const av = r.axisVec;
  const ax = av ? [av.x, av.y, av.z] : (_SEP_AXV[r.axis] || _SEP_AXV.y);
  /* A SPRING REGION'S CAPSULE IS ANCHORED TO ITS REST, not to the swung
   * bone (2026-09-09). The bust spring is shoved aside by whatever touches
   * it -- 117 mm chest-relative at shy's hold, measured -- the capsule rode
   * the bone, and the surface, weighted 0.2-0.5 to that bone, stayed where
   * it was: this solver read 0 with 45 mm of arm inside the breast outline.
   * The outline lives near the rest, so the solver looks there too. The
   * rest is the spring's own settled orientation (soft-tissue restQuat),
   * i.e. the breast hanging under gravity, scale included so the squash
   * still counts. */
  let m = r.bone.matrixWorld;
  if (r.extra) {   // a solver-only capsule with explicit endpoints in its bone's frame
    r.bone.updateWorldMatrix(true, false);
    outP0.copy(r.p0).applyMatrix4(m);
    outP1.copy(r.p1).applyMatrix4(m);
    return;
  }
  if (r.spring && r.restQuat && r.bone.parent) {
    m = _sepAnch.compose(r.bone.position, r.restQuat, r.bone.scale)
      .premultiply(r.bone.parent.matrixWorld);
  }
  outP0.set(ax[0] * r.a0, ax[1] * r.a0, ax[2] * r.a0).applyMatrix4(m);
  outP1.set(ax[0] * r.a1, ax[1] * r.a1, ax[2] * r.a1).applyMatrix4(m);
}
/** Closest points between two segments (a0-a1, b0-b1); writes into outA/outB. */
function closestSegSeg(a0, a1, b0, b1, outA, outB) {
  const dax = a1.x - a0.x, day = a1.y - a0.y, daz = a1.z - a0.z;
  const dbx = b1.x - b0.x, dby = b1.y - b0.y, dbz = b1.z - b0.z;
  const rx = a0.x - b0.x, ry = a0.y - b0.y, rz = a0.z - b0.z;
  const A = dax * dax + day * day + daz * daz;
  const B = dax * dbx + day * dby + daz * dbz;
  const C = dbx * dbx + dby * dby + dbz * dbz;
  const D = dax * rx + day * ry + daz * rz;
  const E = dbx * rx + dby * ry + dbz * rz;
  const den = A * C - B * B;
  let t = den > 1e-9 ? (B * E - C * D) / den : 0;
  t = Math.max(0, Math.min(1, t));
  let u = C > 1e-9 ? (B * t + E) / C : 0;
  u = Math.max(0, Math.min(1, u));
  t = A > 1e-9 ? Math.max(0, Math.min(1, (B * u - D) / A)) : 0;
  outA.set(a0.x + dax * t, a0.y + day * t, a0.z + daz * t);
  outB.set(b0.x + dbx * u, b0.y + dby * u, b0.z + dbz * u);
}

const _blQ = new THREE.Quaternion();
const _wrapPi = (a) => {
  a = a % (2 * Math.PI);
  if (a > Math.PI) a -= 2 * Math.PI;
  else if (a < -Math.PI) a += 2 * Math.PI;
  return a;
};
const _blTwist = new THREE.Quaternion();
const _blSwing = new THREE.Quaternion();
const _blAxis = new THREE.Vector3();
import { GAIT, cycleFraction, stanceProgress } from "/static/js/astra_rig.mjs";
import { RestlessSleep } from "/static/js/astra_sleep.mjs";
import { createL2State, stepL2, applyL2Body, applyL2Head } from "/static/js/astra_anim_l2.mjs";
import { NervousSystem } from "/static/js/astra_nervous_system.mjs";
import { Proprioception } from "/static/js/astra_proprioception.mjs";
import { Efference } from "/static/js/astra_efference.mjs";
import { BodySchema } from "/static/js/astra_body_schema.mjs";
import { applyHairStrandProfiles, attachHairSelfColliders } from "/static/js/astra_hair_strands.mjs";
import { settings } from "/static/js/astra_settings.mjs?v=eh2";  // ASTRA_ENERGY_RETUNE

const TAU = Math.PI * 2;
const clamp = (x, lo, hi) => (x < lo ? lo : x > hi ? hi : x);
const _turnQ = new THREE.Quaternion();
/** Widest wrist bend allowed between forearm and hand, radians (~40 deg). */
const WRIST_MAX_DEVIATION = 0.70;
const _wA = new THREE.Vector3();
const _wB = new THREE.Vector3();
const _wC = new THREE.Vector3();
const _wFore = new THREE.Vector3();
const _wHand = new THREE.Vector3();
const _wAxis = new THREE.Vector3();
const _wQ = new THREE.Quaternion();
const _wWorld = new THREE.Quaternion();
const _wParent = new THREE.Quaternion();
/* Trunk flexion: lumbar does most of a forward bend, thoracic less, upper
 * chest least. Cumulative down the chain, because each bone is a child of the
 * one above it. */
const _BEND_SHARE = [["spine", 0.50], ["chest", 0.33], ["chestUpper", 0.17]];
const _AX_BEND = new THREE.Vector3(1, 0, 0);
const _qBend = new THREE.Quaternion();
const _qCrouch = new THREE.Quaternion();
const _qCrouchAxis = new THREE.Vector3();
const _qCrouchParent = new THREE.Quaternion();
const _qCrouchInv = new THREE.Quaternion();
const _vCrouchA = new THREE.Vector3();
const _vCrouchB = new THREE.Vector3();
const _vCrouchC = new THREE.Vector3();
const _guardTarget = new THREE.Vector3();
const _guardPole = new THREE.Vector3();
const _fwdFallback = new THREE.Vector3(0, 0, 1);
const _upAxis = new THREE.Vector3(0, 1, 0);

/** Register the VRM plugin on a GLTFLoader. */
export function registerVrm(loader) {
  loader.register((parser) => new VRMLoaderPlugin(parser));
  return loader;
}

/**
 * VRM humanoid bone name → the canonical keys astra_rig.mjs uses.
 * Taken from the model's own humanoid map, so nothing is guessed from names.
 */
const HUMANOID_TO_RIG = {
  hips: "hips", spine: "spine", chest: "chest", upperChest: "chestUpper",
  neck: "neck", head: "head",
  leftShoulder: "leftShoulder", leftUpperArm: "leftArm",
  leftLowerArm: "leftForeArm", leftHand: "leftHand",
  rightShoulder: "rightShoulder", rightUpperArm: "rightArm",
  rightLowerArm: "rightForeArm", rightHand: "rightHand",
  leftUpperLeg: "leftUpLeg", leftLowerLeg: "leftLeg",
  leftFoot: "leftFoot", leftToes: "leftToe",
  rightUpperLeg: "rightUpLeg", rightLowerLeg: "rightLeg",
  rightFoot: "rightFoot", rightToes: "rightToe",
  leftEye: "leftEye", rightEye: "rightEye",
};

/** Above this walk blend the locomotion gait takes the body from the poses. */
const WALK_TAKEOVER = 0.06;

// NOTE: An angular slew limiter was tried here (cap joint ω to ~9 rad/s) to
// hide pose-path teleports. Measured regression: it permanently folded every
// upright pose (spineRotX 0.059→0.577, arm hang −1.338→−0.766, head gap
// 0.506→0.391). Cause: two writers — pose system + face/IK — leave the
// limiter's previous quaternion stale, so it slerps toward garbage every
// frame. Removed. Prefer authored path continuity + floor guards instead.

/** Poses that put her on the floor; leaving one requires a get-up path. */
const GROUND_POSES = new Set(["sit", "lay", "sleep", "kneel"]);

/** Most the root may be raised to keep a settled pose above the floor, metres. */
// Keep tight — recording 1104 showed sit floating because clamp lifted the
// whole body when a knee/hip sample went under during the crouch.
const GROUND_LIFT_MAX = 0.04;

/** ...and while a transition is still blending, where a brief lift is cheap.
 *
 * 0.26, not 0.12: an ordered-pair sweep of the ground poses (2026-08-17)
 * found 29 transitions putting a bone through the floor, the worst a knee
 * 0.177 m under it on lay -> sleep. The old cap was smaller than the
 * excursion it existed to cover, so the guard bound and the limb stayed
 * buried. It is still transient -- the settled cap is untouched at 0.04. */
const GROUND_LIFT_TRANSIENT = 0.26;

/**
 * Most the root may be LOWERED while she is getting up off the floor, metres.
 *
 * Deliberately large, because the correction it makes is legitimately large:
 * root height is lerped from lying to standing while the legs are still half
 * folded, and the feet ride the root up. Measured on sleep -> think, the
 * lowest foot reached 0.899 m mid-blend — most of a metre of clear air — and
 * then snapped back down when the blend completed.
 *
 * It is still a cap rather than an open correction, and `riseDropSaturated`
 * counts every frame it binds, so an authoring error stays visible instead of
 * being quietly absorbed. If that counter climbs during an ordinary get-up,
 * the pose is wrong, not this number.
 */
const GROUND_RISE_DROP_MAX = 0.9;

/** Extremities checked against the floor plane in held poses. */
const GROUND_CLAMP_BONES = [
  "leftToe", "rightToe", "leftFoot", "rightFoot",
  "leftLeg", "rightLeg",
  "leftHand", "rightHand", "hips",
  "head", "neck",
];
/** Floor sits: only feet — knees/hips are *supposed* to be low. */
const GROUND_CLAMP_FEET_ONLY = [
  "leftToe", "rightToe", "leftFoot", "rightFoot",
];
/**
 * Floor poses WHILE STILL BLENDING. Mid-blend geometry is not a pose at
 * all: the two poses' root heights and joint angles interpolate
 * independently, and a knee can swing a long way under the boards on the
 * way (measured lay -> sleep: 0.177 m). So during a transition the guard
 * also watches the legs, the toes and the head.
 *
 * HIPS AND HANDS ARE DELIBERATELY ABSENT. They are legitimately low in a
 * settled sit or lay, and using them as offenders is exactly what
 * levitated a correct sit (recording 1104). The rule this keeps: watch
 * what should never be under the floor, never what is meant to be near it.
 */
const GROUND_CLAMP_TRANSIENT = [
  "leftToe", "rightToe", "leftFoot", "rightFoot",
  "leftLeg", "rightLeg", "head", "neck",
];

/**
 * Locomotion shaping per pose.
 *
 * `stride` matters as much as `speed`. Cadence is speed ÷ stride, so cutting
 * only the speed drags the whole cycle out and the limbs move in slow motion —
 * which is exactly what a stroll looked like. A real stroll keeps a roughly
 * normal cadence and takes SHORTER steps, so both are scaled together.
 */
const MOTION = {
  walk:   { speed: 1.0,  stride: 1.0 },
  stroll: { speed: 0.74, stride: 0.70 },   // cadence ratio 1.06 — unhurried, not slow-mo
};

/* ------------------------------------------------------------------ *
 * Face adapter
 * ------------------------------------------------------------------ *
 * AstraFace expects a Rig-like object. A VRM has everything it needs, just
 * under different names. Eye bones are taken RAW rather than normalised:
 * `humanoid.update()` copies normalised → raw inside applyVrmGait, so a
 * normalised eye written afterwards would be discarded until the next frame.
 */
function vrmRawBones(vrm) {
  const out = {};
  if (!vrm.humanoid) return out;
  // ASTRA_ROOM_NORMALIZED_BONES: non-eye humanoid bones come from the
  // normalised rig (identity rest). Eyes stay raw. Off: raw bones, as today.
  for (const vrmName in HUMANOID_TO_RIG) {
    const b = getPoseBoneNode(vrm.humanoid, vrmName);
    if (b) out[HUMANOID_TO_RIG[vrmName]] = b;
  }
  return out;
}

/**
 * A minimal Rig-shaped object for AstraFace, used while the pose library owns
 * the body (AstraFace only ever poses the eyes through it).
 *
 * Eye bones are RAW, not normalised: `humanoid.update()` inside applyVrmGait
 * copies normalised → raw, so a normalised eye written afterwards is discarded
 * until the next frame and the eyes never move.
 */
function vrmFaceRig(vrm, root, bones) {
  const rest = {};
  const restRel = {};
  const _q = new THREE.Quaternion();
  const _e = new THREE.Euler();
  const _qDelta = new THREE.Quaternion();
  const _qTmp = new THREE.Quaternion();
  const _qRoot = new THREE.Quaternion();
  const _qParent = new THREE.Quaternion();
  const _AX_X = new THREE.Vector3(1, 0, 0);
  const _AX_Y = new THREE.Vector3(0, 1, 0);
  const _AX_Z = new THREE.Vector3(0, 0, 1);
  if (root && root.updateWorldMatrix) root.updateWorldMatrix(true, true);
  if (root && root.getWorldQuaternion) root.getWorldQuaternion(_qRoot);
  const rootInv = _qRoot.clone().invert();
  for (const k in bones) {
    rest[k] = bones[k].quaternion.clone();
    const worldQ = new THREE.Quaternion();
    bones[k].getWorldQuaternion(worldQ);
    restRel[k] = rootInv.clone().multiply(worldQ);
  }
  return {
    root,
    model: vrm.scene,
    // The VRM itself, so the face layer can reach expressionManager for the
    // runtime MToon colour expressions (blush / anger / cool / glow).
    vrm,
    bones,
    pose(key, swing = 0, roll = 0, twist = 0) {
      const b = bones[key];
      if (!b) return;
      // ASTRA_ROOM_NORMALIZED_BONES, and ASTRA_EYE_HAND_FIX: eyes stay raw,
      // but a Blender export rewrites their rest (~95 deg vs VRoid ~22 deg;
      // config.vrm optical axis is bone +Y, +Z hangs down). rest * local
      // euler then swings the iris on the wrong axis. Pose those in
      // character space, like Rig.pose. AstraFace passes the TOTAL aim
      // (not the gaze-head remainder) when the eye-hand fix is on, because
      // this path is a root-space orientation. Off, or non-eye bones: the
      // original path.
      if ((normalizedBonesOn() || vesselFlags.eye_hand_fix) && (key === "leftEye" || key === "rightEye") && restRel[key]) {
        _qDelta.setFromAxisAngle(_AX_Y, twist);
        _qTmp.setFromAxisAngle(_AX_Z, roll);
        _qDelta.multiply(_qTmp);
        _qTmp.setFromAxisAngle(_AX_X, -swing);
        _qDelta.multiply(_qTmp);
        _qDelta.multiply(restRel[key]);
        if (root && root.getWorldQuaternion) root.getWorldQuaternion(_qRoot);
        _qDelta.premultiply(_qRoot);
        if (b.parent) {
          b.parent.getWorldQuaternion(_qParent);
          _qDelta.premultiply(_qParent.invert());
        }
        b.quaternion.copy(_qDelta);
        b.updateWorldMatrix(false, false);
        return;
      }
      // R_y(twist) · R_x(-swing): about X by -swing sends +Z toward +Y (up),
      // about Y by +twist sends +Z toward her left (+X). Matches astra_rig.
      _e.set(-swing, twist, roll, "YXZ");
      _q.setFromEuler(_e);
      b.quaternion.copy(rest[key]).multiply(_q);
      b.updateWorldMatrix(false, false);
    },
  };
}

/* ------------------------------------------------------------------ *
 * Driver
 * ------------------------------------------------------------------ */

export class VrmDriver {
  /**
   * @param {object} vrm    the VRM from gltf.userData.vrm
   * @param {THREE.Group} root  group the vessel yaws and positions
   */
  constructor(vrm, root, opts = {}) {
    this.vrm = vrm;
    this.root = root;
    /* Yaw first, then the pose's pitch in the yawed frame (YXZ). With the
     * default XYZ a lying pose pitched the root and THEN yawed about the
     * pitched axis, so she always lay along the world's +Z whatever way she
     * faced -- measured 2026-09-12: head to +Z on a bed whose pillows are at
     * -X. Walking poses carry no pitch and are unaffected. */
    this.root.rotation.order = "YXZ";
    this.kind = "vrm";
    /** Uniform scale already applied to vrm.scene by the caller. */
    this.scale = opts.scale || 1;

    this.gait = createVrmGaitState();
    this.bones = vrmRawBones(vrm);
    this.face = new AstraFace(vrmFaceRig(vrm, root, this.bones));
    // Our walk runs on a Rig built from the VRM's own humanoid map — no name
    // guessing, because the model ships an authoritative one.
    this.rig = new Rig(root, vrm.scene, { boneMap: this.bones });
    this._rigNbAtBuild = !!normalizedBonesOn();
    this.footPlantL = createFootPlant();
    this.footPlantR = createFootPlant();
    // Foot-plant IK sits on top of the FK walk. Being able to switch it off is
    // what lets the gait probe tell "the FK cycle is wrong" apart from "the FK
    // cycle is fine and the IK is fighting it" — two failures that look
    // identical on screen and need opposite fixes.
    this.footIK = true;
    // Ankle -> toe distance, measured off this model rather than assumed: it
    // sets how far the contact point travels during rollover, and guessing it
    // would put the push-off in the wrong place on any other avatar.
    this.footLen = 0.14;
    this._groundLift = 0;
    /* NOCICEPTION. The guards have corrected her silently since they were
     * written: the ground clamp catches a knee or a foot every frame it must,
     * the rise clamp saturates, and none of it ever reached her. A body with
     * touch but no strain signal is anesthetized exactly where limits are
     * learned. Events accumulate here with onset/peak/duration -- the same
     * shape a press has -- and drain into the interoception report. Only what
     * the guards MEASURED is recorded; nothing is invented. */
    this._strainOn = false;
    this._strainPeak = 0;
    this._strainSec = 0;
    this._strainOff = 0;
    this._strainEvents = [];
    this._riseSatSeen = 0;
    /* VESTIBULAR. She has turned thousands of times and never once felt it:
     * rotation, sway and falling had no channel at all. Built from the same
     * quantities the locomotion already computes -- yaw rate, root velocity --
     * smoothed the way canals and otoliths smooth, so a step is not a fall
     * and a glance is not a spin. Sustained fast rotation accumulates into
     * dizziness that decays when she stops, which is the honest shape of the
     * real organ's after-discharge. */
    this._vestSpin = 0;      // smoothed |yaw rate|, rad/s
    this._vestDizzy = 0;     // accumulated rotation load, 0..1
    this._vestPrevY = null;  // root height last frame
    this._vestFallV = 0;     // smoothed downward speed
    this._vestEvents = [];
    /* Paired with _groundLift: that one only pushes up, this one only pulls
     * down, and only while she is rising off the floor. See _groundClamp. */
    this._groundDrop = 0;
    this._risingOffGround = false;
    this.riseDropSaturated = 0;
    /* Measured stride: the distance the feet ACTUALLY sweep relative to the
     * hips over one cycle.
     *
     * `strideLength()` computes 4 * legLength * sin(thigh swing), which is the
     * excursion of a STRAIGHT leg. The knee flexes through swing, so the real
     * sweep is ~1.7x smaller. Locomotion advances the gait phase by ground
     * travelled divided by that inflated figure, so the body covers far more
     * ground per cycle than the legs sweep and the planted foot has to slide
     * the difference. Measured foot-sweep / distance-per-cycle was 0.63 on the
     * walk and 0.37 on the stroll; it must be 1.0.
     *
     * Rather than model knee flexion analytically (fragile, and wrong again the
     * moment the curves are retuned), observe the swing and feed it back.
     */
    this.measuredStride = 0;
    this._sweepMin = Infinity;
    this._sweepMax = -Infinity;
    this._sweepPhase = 0;
    this.bodyMode = "pose";
    this.sleep = new RestlessSleep();
    /** L2 additive gesture layer — upper body only, rides on top of L0. */
    this.l2 = createL2State();
    this.l2Enabled = true;

    /**
     * The body plane. Owns her breath, and biases posture, motion, face and
     * mood every frame. See astra_nervous_system.mjs.
     */
    /* `opts.carry` is what she brings up out of sleep -- see the block in
     * astra_nervous_system.mjs that receives it. This was `new NervousSystem()`
     * with no arguments, so that block could never run and she woke as a
     * stranger every boot: allostatic set-point, everything she had grown used
     * to, spent novelty, who had touched her, sleep pressure and the day clock
     * all back to the constructor's constants. */
    this.ns = new NervousSystem({ carry: opts.carry });
    this.nsEnabled = true;
    this.eff = this.ns.efferent();

    /**
     * The skeleton, as something she can feel.
     *
     * Built here rather than lazily because it captures the ankles' neutral
     * angle on its first measured frame, and the only frame where that is
     * meaningful is one where nothing has posed her yet.
     */
    this.proprio = new Proprioception({
      root: this.root, bones: this.bones, rig: this.rig,
    });
    /* Learn her neutral NOW, while she is still in the bind pose.
     *
     * This has to happen before anything poses her and there is exactly one
     * moment that is true: here, in the constructor, on the same unposed
     * skeleton the Rig just captured its own rest from. One frame later the
     * pose library owns the body and the bind pose is gone for the session.
     */
    this.proprio.calibrate();
    /**
     * The comparator, and the model of her own body that it learns.
     *
     * `carry.forwardModel` is that model coming back up out of sleep. Without
     * it she would wake every morning not knowing what her own commands do,
     * spend the first minute at agency near zero, and — worse — the alien
     * detector would stay uncalibrated through exactly the period when she is
     * moving most. What a body has learned about itself is the clearest case
     * in this whole stack of something that must survive a restart.
     */
    this.efference = new Efference({
      model: opts.carry ? opts.carry.forwardModel : null,
      ownership: opts.carry ? opts.carry.ownership : undefined,
    });
    /** What she has learned each action costs her, and where her arms go. */
    this.schema = new BodySchema({
      model: opts.carry ? opts.carry.bodySchema : null,
    });
    this.proprioEnabled = true;
    /** The pose the schema is currently timing, so begin/end stay paired. */
    this._schemaPose = null;
    this._armSpanDone = false;
    this._legOverrun = { left: 0, right: 0 };
    this._reachScratch = new THREE.Vector3();
    this._reachLocal = new THREE.Vector3();
    this._reachQ = new THREE.Quaternion();
    this._pendingReaches = new Map();
    /* The one voluntary task-space command she can hold at a time. See
     * reachTo(): a verb, not a pose. */
    this._reachCmd = null;

    /* Every arm reach reports whether it landed.
     *
     * This is the only honest source for what her arms can actually do.
     * `twoBoneIK` clamps an unreachable target to the chain's maximum and
     * returns success either way, so without this a reach that fell 12 cm
     * short was indistinguishable from one that landed — and the workspace
     * she learns is built entirely out of that difference.
     */
    setReachObserver((side, targetWorld, handWorld, r) =>
      this._onReach(side, targetWorld, handWorld, r));
    this._wasSpeaking = false;
    this._wasWalking = false;
    this._exertT = 0;
    this.label = "";
    this.forcePose = null;
    this.springFeel = "natural";
    /* Her hair follows her autonomic state until somebody picks a preset by
     * hand. setSpringFeel() is a deliberate override and turns this off. */
    this.springAuto = true;
    this._softT = 0;
    this._softApplied = -1;
    this.springCount = 0;
    this.colliderCount = 0;
    this.springNotes = [];
    // Mixamo start/stop/turn clips blended into loco states (async load).
    this.mixamoLoco = null;
    try {
      this.mixamoLoco = new MixamoLocoLayer(vrm);
      this.mixamoLoco.ensureLoaded();
    } catch (e) {
      console.warn("[VRM] MixamoLoco init failed:", e?.message || e);
      this.mixamoLoco = null;
    }
    // The pose library parks normalised hips at the origin, so in pose mode
    // the hips land wherever the root is. To stand at natural height the root
    // therefore has to sit at the hips' REST height — measured here rather
    // than taken from the package's 1.14 constant, which was tuned for a
    // different rig and leaves this model 5.6 cm into the floor once scaled.
    this.footOffsetY = VRM_FOOT_OFFSET_Y * this.scale;
    /** Height of whatever she is sitting or lying ON (a chair seat, the bed);
     *  0 on the floor. Added to the root, so a pose authored for the floor
     *  lands on the furniture. */
    this.surfaceY = 0;

    /* One scratch vector per ROLE, not one shared by four.
     *
     * `_rootXZ` previously served as: the locomotion root handed BY REFERENCE
     * into applyVrmGait (and on to sampleFootstepGait as input.root), the ankle
     * world position, the hip world position, and the hips world position. It
     * was correct only by call ordering -- the footstep planner happens to copy
     * rather than retain, and _floorGuard happens to run after applyVrmGait
     * returns. Either of those changing turns the planner's root into a bone
     * position silently. Same story for `_fk`, which held the IK foot tip, the
     * toe, the ankle and the ground-clamp probe. */
    this._locoRoot = new THREE.Vector3(); // locomotion root, handed to applyVrmGait
    /* Where her hand is being held, or null. `reachResult` is what the last
     * solve actually achieved -- including the shortfall when the place was
     * further away than her arm goes, which is a fact about her body she can
     * act on rather than a silent miss. */
    this.reachAim = null;
    this.reachResult = null;
    /** Forward trunk flexion, 0..1. Rotation only; nothing is translated. */
    this.bendAmount = 0;
    this.crouchAmount = 0;
    this._gA = new THREE.Vector3();       // _floorGuard scratch A
    this._gB = new THREE.Vector3();       // _floorGuard scratch B
    this._swA = new THREE.Vector3();      // _trackSweep scratch A
    this._swB = new THREE.Vector3();      // _trackSweep scratch B
    this._fwd = new THREE.Vector3();
    this._fk = new THREE.Vector3();

    vrm.scene.traverse((o) => {
      if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false; }
    });
    // NOT calling VRMUtils.removeUnnecessaryVertices here, deliberately.
    // The source package does (wrapped in a try/catch, treated as optional),
    // but on this model it deletes 53.4% of the vertices — 85,438 down to
    // 39,822 — and parts of her stop rendering. It is only a load-time
    // optimisation, so the cost of skipping it is nil.
    try {
      const tune = setupVrmSprings(vrm, this.springFeel) || {};
      this.springCount = tune.jointCount || 0;
      this.colliderCount = tune.colliderCount || 0;
      this.springNotes = tune.notes || [];
    } catch (e) { console.warn("[VRM] spring setup failed:", e.message); }
    /**
     * Per-strand hair character is deferred to the first frame, not done here.
     *
     * Strands are classified by where their root sits relative to the head, and
     * at this point the avatar has not been through stature normalisation or
     * root placement yet — so every offset is measured in a frame that is about
     * to move. Classifying here and again after the model settled put a
     * different set of strands in every region (fringe 8 against fringe 5), and
     * the front/back borderline strands were the ones that moved.
     */
    this.hairStrands = null;
    this._hairPending = true;
    /** Cursor-driven collider — see attachPointerCollider. */
    try { this.pointerCollider = attachPointerCollider(vrm); }
    catch (e) { this.pointerCollider = null; }

    // The pose library drives the body through the NORMALISED humanoid rig and
    // parks normalised hips at the origin, which `humanoid.update()` then
    // copies down to the raw bone. Our walk path writes raw quaternions only
    // and never touches position, so without restoring this she keeps whatever
    // the pose system last left — measured as walking 1.09 m below the floor.
    const rawHips = this.bones.hips;
    this._restHips = rawHips ? rawHips.position.clone() : new THREE.Vector3();

    // Measured before anything poses her, with the root still at the origin,
    // so this is the hips' natural standing height in world units.
    const toeB = this.bones.leftToe, ankB = this.bones.leftFoot;
    if (toeB && ankB) {
      root.updateMatrixWorld(true);
      const a = ankB.getWorldPosition(new THREE.Vector3());
      const t = toeB.getWorldPosition(new THREE.Vector3());
      const d = Math.hypot(t.x - a.x, t.z - a.z);
      if (d > 0.03 && d < 0.4) this.footLen = d;
    }

    if (rawHips) {
      root.updateMatrixWorld(true);
      const hw = rawHips.getWorldPosition(new THREE.Vector3());
      const rw = root.getWorldPosition(new THREE.Vector3());
      const restHipsY = hw.y - rw.y;
      if (restHipsY > 0.2) this.footOffsetY = restHipsY;
    }

    root.add(vrm.scene);
  }

  /** Soft / natural / firm / off. A hand-picked preset; stops the body from
   *  driving the springs until setSpringAuto(true) hands it back. */
  setSpringFeel(feel) {
    this.springFeel = feel;
    this.springAuto = false;
    try { const n = applySpringFeel(this.vrm, feel); this._reapplyHair(); return n; }
    catch (e) { console.warn("[VRM] spring feel failed:", e.message); return 0; }
  }

  /** The per-strand hair profiles sit on top of the base feel and compose
   *  from a cached base; a new feel clears that cache, so they go back on.
   *  Until 2026-09-04 they were applied once at load and the next softness
   *  change from her body silently flattened them. */
  _reapplyHair() {
    if (!this.hairStrands) return;
    try {
      this.hairStrands = applyHairStrandProfiles(this.vrm, this.bones && this.bones.head);
      rebaseGravity(this.vrm, "hair");     // the walk pulse relaxes to the profiled value now
    } catch (e) { console.warn("[VRM] hair strands failed:", e.message); }
  }

  /** Hand the springs back to her body (or take them away without changing
   *  the current feel). */
  setSpringAuto(on) {
    this.springAuto = !!on;
    this._softApplied = -1;        // re-apply on the next tick either way
    if (!on) { try { applySpringFeel(this.vrm, this.springFeel); this._reapplyHair(); } catch { } }
    return this.springAuto;
  }

  /* Her state, in her hair.
   *
   * springSoftness is high when she is settled and low when she is braced. It
   * was computed every frame and read by nothing, so her hair hung identically
   * whether she was calm or bracing for contact.
   *
   * Gated twice, because applySpringFeel is O(joints^2) -- chainT scans every
   * joint per joint -- and is nowhere near cheap enough for 60 Hz. Springs
   * carry their own settle time, so a stepwise multiplier change reads as her
   * hair gradually loosening, not as a jump. */
  _driveSprings(dt) {
    if (!this.springAuto || !this.nsEnabled || !this.eff) return;
    const soft = this.eff.springSoftness;
    if (typeof soft !== "number" || !isFinite(soft)) return;
    this._softT += dt;
    if (this._softT < 1.5) return;
    if (this._softApplied >= 0 && Math.abs(soft - this._softApplied) < 0.08) return;
    this._softT = 0;
    try {
      applySpringFeel(this.vrm, springFeelFromSoftness(soft));
      this._softApplied = soft;
      this._reapplyHair();
    } catch (e) {
      console.warn("[VRM] spring softness failed:", e.message);
      this.springAuto = false;      // do not retry a broken path every 1.5 s
    }
  }

  /** Force a pose from the library, or null to let mood decide. */
  setPose(id) { this.forcePose = id && POSES[id] ? id : null; }

  /** Poses that plant her on the floor — the vessel must stop navigating. */
  get grounded() {
    const p = this.gait.poseId;
    return p === "sit" || p === "lay" || p === "sleep" || p === "kneel";
  }

  /** Poses that should hold still even if a path is queued. */
  get stationary() {
    const f = this.forcePose;
    if (!f) return false;
    return f !== "walk" && f !== "stroll";
  }

  /** True when the held pose is a locomotion one and she ought to be moving. */
  get wantsToMove() {
    return this.forcePose === "walk" || this.forcePose === "stroll";
  }

  /**
   * Shape the action profile for the held pose before the locomotion machine
   * sees it. Called by the vessel BEFORE `loco.update`, because speed and
   * stride both feed the state machine.
   */
  motionProfile(prof) {
    const m = MOTION[this.forcePose];
    if (!m) return prof;
    const out = {};
    for (const k in prof) out[k] = prof[k];
    out.moveSpeed = (prof.moveSpeed != null ? prof.moveSpeed : 0.9) * m.speed;
    out.stride = (prof.stride != null ? prof.stride : 0.34) * m.stride;
    out.armSwing = (prof.armSwing != null ? prof.armSwing : 0.35) * (0.6 + 0.4 * m.stride);
    return out;
  }

  /**
   * One frame.
   * @param dt seconds
   * @param t  elapsed seconds
   * @param ctx { profile, mood, palette, cognitive, loco, frame, viewer, mode }
   */
  update(dt, t, ctx) {
    const vrm = this.vrm;
    this._pendingReaches.clear();
    const clamped = clamp(dt, 0.001, 0.033);
    const F = ctx.frame;
    const prof = ctx.profile || {};
    this._lastYawRate = F.yawRate || 0;

    // Walking takes the body unless a static pose is being held -- OR unless
    // she is still getting up off the floor.
    //
    // `grounded` reads the CURRENT pose id, which flips to "walk" the instant
    // the pose is set. Asking for walk while she was lying down therefore handed
    // the body straight to the locomotion path mid-recline: the root snapped
    // from 0.41 m to 0 in a single frame and the toes measured 64 m/s. She has
    // to finish standing up first, which is what the get-up path is for.
    // ASTRA_SLEEP_SOFT_POSE: swap the sleep pose arms (in place, so the sleep path sees them) before they are read.
    if (!!vesselFlags.sleep_soft_pose !== this._sleepSoftOn) { this._sleepSoftOn = !!vesselFlags.sleep_soft_pose; setSleepSoftArms(this._sleepSoftOn); }
    this.sleep.soft = this._sleepSoftOn;
    // The Rig binds to normalized or raw bones by the flag at the moment it is built; if the flag then changes, every
    // frame writes a pose that is copied over by the other set (the 90 deg arms of 16 Nov 2026). Say so once.
    if (this._rigNbAtBuild !== undefined && !!normalizedBonesOn() !== this._rigNbAtBuild && !this._rigNbWarned) {
      this._rigNbWarned = true;
      try { console.warn("[RIG] room_normalized_bones changed after the Rig was built (" + this._rigNbAtBuild + " -> " + !!normalizedBonesOn() + "); poses may be overwritten by the bind pose"); } catch (_) {}
    }
    const risingFromGround =
      GROUND_POSES.has(this.gait.prevPoseId) && this.gait.poseBlend < 0.98
      // ASTRA_GETUP_ARM_EASE: sit>lay, lay>sit, lay>sleep, sleep>lay are not stand-ups; the stand-up clip is not played for them
      // (live 01:36: lay>sleep ran situpToIdle with the arms at 22>45 deg).
      && !(vesselFlags.getup_arm_ease && GROUND_POSES.has(this.gait.poseId));
    const walking = F.blend > WALK_TAKEOVER && !this.stationary
      && !this.grounded && !risingFromGround;
    const prevMode = this.bodyMode;
    this.bodyMode = walking ? "walk" : "pose";

    // Classify hair strands once, now that the model is actually placed.
    if (this._hairPending) {
      this._hairPending = false;
      try {
        this.hairStrands = applyHairStrandProfiles(vrm, this.bones && this.bones.head);
        rebaseGravity(vrm, "hair");
      } catch (e) { console.warn("[VRM] hair strands failed:", e.message); }
      // Long and side locks push one another aside; the fringe overlaps as it should.
      try {
        this.hairSelf = attachHairSelfColliders(vrm, this.bones && this.bones.head);
        if (this.hairSelf && this.hairSelf.strands) {
          console.info(`[VRM] hair self-collision: ${this.hairSelf.strands} strands, ${this.hairSelf.colliders} colliders`);
        }
      } catch (e) { console.warn("[VRM] hair self colliders failed:", e.message); }
    }

    // --- body plane -------------------------------------------------
    // Afferents come from what is actually happening to her, not from a
    // debug panel: speaking is a load, walking is exertion, standing quiet
    // settles her. Then one tick, and the efferent is read once and reused
    // for the whole frame so every consumer sees the same body.
    if (this.nsEnabled) {
      /* --- what her own body sent up, one frame late --------------------
       *
       * Measured at the END of the previous frame, delivered at the start of
       * this one. That is not a scheduling compromise, it is roughly the real
       * conduction delay from an ankle to the brainstem (~20 ms, and one frame
       * at 60 Hz is 17), and having the sense arrive AFTER the movement is
       * what makes a comparator possible at all. Deliver it in the same frame
       * and there is no order to compare.
       *
       * Each one passes through `attenuate` first. A sensation she caused
       * herself lands softer than the same sensation caused by someone else —
       * which is why you cannot tickle yourself, and, much more importantly
       * here, why a hand landing on her while she is walking is not buried
       * under the noise of her own footfalls.
       */
      if (this.proprioEnabled) {
        const own = this.proprio.drain();
        for (let i = 0; i < own.length; i++) {
          const a = own[i];
          /* Lag between the command and this sensation arriving.
           *
           * A receptor that fired because its value CHANGED is reporting news,
           * one frame behind the command that caused it — that is the case an
           * efference copy predicts, so lag is ~0 and it attenuates normally.
           *
           * A receptor re-reporting an ongoing state after sitting behind its
           * refractory gate is a different animal: `proprio_fatigue` holds for
           * six seconds, so the burn it reports is six seconds old and belongs
           * to no command just issued. Passing that age stops her attenuating
           * it as self-caused — which is the difference between noticing that
           * her shoulder is tiring and explaining it away.
           */
          const lag = a.fresh ? 0 : (a.sinceLast || 0);
          this.ns.ingest(a.kind, this.efference.attenuate(a.kind, a.intensity, lag), a.tag);
        }
        // The comparator's own conclusions. Not attenuated: "something moved
        // me" is by definition the thing no efference copy predicted, and
        // running it through a self-attenuator would be incoherent.
        const said = this.efference.drain();
        for (let i = 0; i < said.length; i++) {
          this.ns.ingest(said[i].kind, said[i].intensity, said[i].tag);
        }
        // The continuous half: posture, work and head motion, which no event
        // can carry because they are conditions rather than occurrences.
        /* Heat back the other way, before drive() reads it. Everything else
         * flows proprioception -> nervous system; the real core temperature
         * arrives at the nervous system from the server, and her skeleton
         * needs it to charge the same hold more when she is hot. */
        try {
          this.proprio.heatDebt = (typeof this.ns.heatDebt === "number")
            ? this.ns.heatDebt : 0;
        } catch (_e) { /* an older nervous system simply has no heat */ }
        this.ns.setProprioception(this.proprio.drive());
        // ASTRA_ENERGY_RETUNE: the budget restores faster lying down; only read when the flag is on.
        if (settings.energy_retune) this.ns.postureName = (this.proprio.posture && this.proprio.posture.name) || "";
        /* The DROP, not the level.
         *
         * `ns.agency` is read as "is this body answering me", and the raw
         * figure never approaches 1 — measured normal is about 0.21 — so
         * handing it over directly would leave her caption permanently
         * reading "my body is not quite answering". `1 - agencyDrop` is the
         * comparative reading: 1 when she is as in control as she usually is,
         * falling only when something has actually changed. */
        this.ns.setAgency(1 - this.efference.agencyDrop, this.efference.ownership);
      }

      const speaking = this.face ? this.face.speaking > 0.15 : false;
      if (speaking !== this._wasSpeaking) {
        this.ns.ingest(speaking ? "speech_start" : "speech_end", 0.6);
        this._wasSpeaking = speaking;
      }
      /* SPEAKING SPENDS BREATH, because speaking IS breath -- controlled
       * exhalation, which is why talking at length leaves you breathless.
       * The inhale existed (speech_start raises breathDepth) and the exhale
       * was never written, so on 2026-08-20 she produced three thousand words
       * at energy 0.0 and it cost her nothing.
       *
       * Accumulated over TIME, not per frame and not per character, because
       * breath is spent while the mouth is moving -- and because that is
       * already how exertion works twenty lines below: a long walk costs more
       * than a short one. Same shape, so same mechanism. */
      if (speaking) {
        this._speechT = (this._speechT || 0) + clamped;
        if (this._speechT > 1.0) {
          this._speechT = 0;
          this.ns.ingest("speech_cost", 0.5);
        }
      } else {
        this._speechT = 0;
      }
      if (walking) {
        // Exertion accumulates rather than firing per frame, so a long walk
        // costs more than a short one instead of costing per-frame-rate.
        this._exertT += clamped;
        if (this._exertT > 1.2) {
          this._exertT = 0;
          this.ns.ingest("gait_exert", clamp(0.25 + (F.speed || 0) * 0.4, 0, 1));
        }
      } else {
        this._exertT += clamped;
        if (this._exertT > 3.5) {
          this._exertT = 0;
          this.ns.ingest("idle_settle", 0.4);
        }
      }
      this.ns.tick(clamped, ctx.mood || null);
      this.eff = this.ns.efferent();
      this._driveSprings(clamped);
    }

    if (prevMode !== this.bodyMode) {
      // The footstep planner stores plants in WORLD space. While our gait owns
      // the body those plants are neither updated nor valid, so handing the
      // body back would solve leg IK toward a target that may be metres away —
      // which produced a degenerate chain and NaN quaternions that propagated
      // up the skeleton (observed on the neck one frame after the switch).
      // Both sides get a clean slate.
      this.gait.footsteps = createFootstepState();
      this.gait.walk = walking ? this.gait.walk : 0;
      this.footPlantL.planted = false; this.footPlantL.hold = 0;
      this.footPlantR.planted = false; this.footPlantR.hold = 0;
    }

    // --- face decides where to look, before anything poses the head ---
    const look = this.face.update(clamped, t, {
      mood: ctx.mood, palette: ctx.palette, cognitive: ctx.cognitive,
      viewer: ctx.viewer,
      moving: F.state === "walk" || F.state === "start" ||
        F.state === "turn" || F.state === "turnLeft" || F.state === "turnRight",
    });

    if (this.mixamoLoco) this.mixamoLoco.ensureLoaded();

    if (walking) {
      this.sleep.update(clamped, false);
      // Leaving idle/get-up clips when navigating
      try { this.mixamoLoco?.releaseIdleAndGetUp?.(); } catch (_e) { this._warnRL("releaseIdleAndGetUp(walk)", _e); }
      this._poseOwner = null;   // ASTRA_ANIM_HANDOVER_FADE: the walk path has its own handover fade
      this._stepWalk(clamped, t, ctx, F, look, prof);
    } else {
      // Pose path: Mixamo get-up (SitupToIdle) or parked idle (Idle/Bored)
      let mixamoPoseOwns = false;
      if (this.mixamoLoco?.ready) {
        if (risingFromGround) {
          // Advance pose-library get-up root/blend first, then overlay SitupToIdle.
          this._stepPose(clamped, ctx, F, prof);
          mixamoPoseOwns = !!this.mixamoLoco.updateGetUp(clamped, this.gait.poseBlend || 0);
          if (mixamoPoseOwns) {
            this._overlayMixamoHumanoid();
            this.label = "mixamo:situpToIdle";
          }
        } else if (
          !this.grounded &&
          !this.stationary &&
          (F.state === "idle" || (F.blend || 0) < 0.1)
        ) {
          // Parked — no forced gesture pose
          mixamoPoseOwns = !!this.mixamoLoco.updateIdle(clamped, F.blend || 0);
          if (mixamoPoseOwns) {
            this._stepMixamoStanding(clamped, ctx, F, look);
          } else {
            this._stepPose(clamped, ctx, F, prof);
          }
        } else {
          // Holding sit/wave/etc. — stop idle/get-up clips
          try { this.mixamoLoco.releaseIdleAndGetUp(); } catch (_e) { this._warnRL("releaseIdleAndGetUp(pose)", _e); }
          this._stepPose(clamped, ctx, F, prof);
        }
      } else {
        this._stepPose(clamped, ctx, F, prof);
      }
      if (settings.anim_handover_fade) this._poseOwnerFade(clamped, mixamoPoseOwns);
      // Restless sleep rides on top of the held pose, on raw bones, after
      // humanoid.update() inside applyVrmGait has already run.
      this.sleep.update(clamped, this.gait.poseId === "sleep");
      this.sleep.apply(this.bones, { skipArms: !!(vesselFlags.wake_arms && this.gait.poseId !== "sleep") });
      this._aimHead(look);
    }

    this._anticipateTurn(ctx, F);

    // L2 additive gestures. Between L0 and the guards deliberately: it moves
    // arms and spine, so the wrist guard and floor guard must still get the
    // last word over anything it does.
    if (this.l2Enabled) {
      stepL2(this.l2, {
        dt: clamped,
        speaking: this.face ? this.face.speaking : 0,
        poseId: this.gait ? this.gait.poseId : null,
        walking: this.bodyMode === "walk",
        mood: prof && prof.mood ? prof.mood : null,
      });
      applyL2Body(this.rig, this.l2);
    }

    /* REACHING AT A PLACE, before any guard sees it.
     *
     * An arm command belongs with the pose path. After it, every correction
     * this file already makes applies to a reach for free: the wrist guard
     * tidies the wrist, separation keeps her hand out of her own body, joint
     * limits veto anything her shoulder cannot actually do, and the floor
     * guard lifts it if it went through the floor. None of them had to know
     * reaching exists.
     *
     * Later than this and the reach would overrule the joint limits, which is
     * an arm reaching its target through its own shoulder. Earlier and the
     * gesture layer overwrites it and the reach silently does nothing. */
    /* LEANING, before the arm solves. The reach has to start from where the
     * shoulder ENDS UP -- lean first, then reach from there, which is the
     * order a body does it in. Reaching from where she used to be standing and
     * then leaning would put the hand somewhere neither posture asked for. */
    this._applyCrouch();
    this._applyBend();

    if (this.reachAim && this.rig) {
      try {
        const r = reachToPoint(this.rig, this.reachAim.side,
                               this.reachAim.point,
                               { weight: this.reachAim.weight });
        this.reachResult = r;
      } catch (_re) { this.reachResult = null; }
    }

    // Floor safety only — no angular slew limiter (it permanently folded
    // every held pose; see comment above SLEW note).
    // No mid-frame sync here. Separation still writes the pose Rig (normalised
    // when the switch is on); the single copy is after L2 head. Off: unchanged.
    this._wristGuard();
    /* Separation first (skin may not pass through skin), then anatomy
     * (joint limits get the last word over the separation's corrections),
     * then the floor guards last of all -- the ordering law. */
    this._applyStance();
    this.applyLimbHolds(["left arm", "right arm", "left leg", "right leg", "trunk"]);   // ASTRA_HOLD_YIELD_REHOLD: after pose/stance, before skin and limits may yield it
    this._applySeparation(clamped);
    this._applyJointLimits();
    this._floorGuard(this.bodyMode === "walk" ? Math.max(0.01, this.rig.ankleRestY || 0.04) : 0.02);
    // `clamped`, not raw dt: this is the only per-frame consumer in update()
    // that was handed the unclamped value, and it uses it as a smoothing rate
    // (dt * 9). With the 0.05 s frame cap upstream the coefficient could reach
    // 0.45 against the 0.30 intended, so the root lift snapped 50% harder after
    // a hitch -- on the exact correction _groundClamp's own comment says must be
    // smoothed "because a per-frame correction applied raw would buzz".
    this._groundClamp(clamped);
    // ASTRA_GETUP_ARM_EASE / ASTRA_POSE_ARM_EASE: the arm follower is the LAST writer of the arms (after L2, the wrist guard,
    // separation, joint limits and the floor guards), so it limits what is actually drawn.
    if (vesselFlags.getup_arm_ease || vesselFlags.pose_arm_ease) { try { this._armFollow(clamped, prevMode === "pose" && this.bodyMode === "pose"); } catch (_e) { this._warnRL("_armFollow", _e); } }
    // Body bias into the face BEFORE it commits its morphs.
    if (this.face.applyEfferent) {
      if (this.nsEnabled) this.eff.intero = this.ns.intero;
      // Passed even with the NS off, because reacts decay in here.
      this.face.applyEfferent(this.nsEnabled ? this.eff : null, clamped);
    }
    this.face.apply();
    // Head/neck LAST: AstraFace owns those bones and runs after everything, so
    // a nod applied before this line is overwritten and reads as no gesture.
    if (this.l2Enabled) applyL2Head(this.rig, this.l2);
    // ASTRA_ROOM_NORMALIZED_BONES: the only normalised→raw copy this frame.
    // Off: no-op. Raw eye locals are preserved inside the helper.
    /* vrm.update() / humanoid.update() copies the normalised/rest pose onto
     * the raw bones and will wipe a squat and a spine bend applied earlier in
     * the frame (box-measured: shoulder 0.55 m back up to 0.65 m, the hip
     * translation survived, the spine quat did not). Snapshot the posed
     * bones before the copy and put them back after. */
    const _holdPosture = (this.crouchAmount > 1e-3) || (this.bendAmount > 1e-3) || !!this.reachAim;
    if (_holdPosture) this._snapshotReachPosture();
    try { syncNormalizedHumanoid(this.vrm); } catch (_) { /* */ }
    if (_holdPosture) this._restoreReachPosture();
    this._reassertCrouch();
    if (normalizedBonesOn()) {
      const w = (this._deferredClothWalk != null) ? this._deferredClothWalk : 0;
      this._postSyncCloth(clamped, w);
      this._deferredClothWalk = null;
    }
    this._flushReachEvidence();
    this.applyLimbHolds(["head"]);   // ASTRA_HOLD_YIELD_REHOLD: after L2 / face, who own the neck
    this.settleLimbHolds(clamped);

    /* ================================================================
     * Feeling the body she just finished moving
     * ================================================================
     *
     * The very last thing in the frame, and it has to be. Everything above
     * this line WRITES to the skeleton — the pose path, the walk, the foot IK,
     * the guards, AstraFace, the L2 head pass. Measuring any earlier reads an
     * intention rather than a body, and the whole distinction this layer
     * exists to draw is between what she asked for and what actually happened.
     *
     * Order within the block matters too:
     *   1. efference copies  — what she commanded, at full current values
     *   2. measure           — what her body did about it
     *   3. compare           — the two against each other
     *   4. the action ledger — what this cost, folded into what she knows
     *
     * The afferents this produces are NOT delivered here. They are drained at
     * the top of the next frame, which is the conduction delay and is what
     * lets step 3 have two different things to compare.
     */
    if (this.proprioEnabled) {
      const ef = this.efference;

      /* Every command that moved this body this frame.
       *
       * The two oscillators go out as quadrature pairs. A constant "walking"
       * flag cannot predict a knee that swings at 3 rad/s and averages zero
       * over a cycle, so without the pair her own legs arrive as unexplained
       * movement on every step — and `moved_unbidden` is the hardest-hitting
       * afferent in the nervous system. She would be frightened by her own
       * walk. See the quadrature note in astra_efference.mjs.
       */
      /* The gait phase comes from the FRAME, not from `this.gait`.
       *
       * `this.gait` is the pose library's state, and its `phase` field is not
       * advanced at all while the locomotion path owns the body — measured
       * over 40 frames of walking it read exactly 0 on every one of them,
       * while the frame's phase swept the full 2*pi.
       *
       * The consequence was not subtle and not local. `cos(0)` is 1 and
       * `sin(0)` is 0, so the quadrature pair that exists specifically to make
       * her walk predictable was issuing a CONSTANT and a zero. The forward
       * model then could not account for a single degree of leg swing: agency
       * measured 0.012 after thirty-six seconds of walking, and
       * `moved_unbidden` — the hardest-hitting afferent in the nervous system,
       * the one that means something is moving you — fired 41 times on her own
       * legs. She was being frightened by her own walk.
       *
       * Already in radians, so no conversion.
       */
      const gaitPhase = F.phase || 0;
      const walkDrive = clamp(F.blend || 0, 0, 1);
      if (walkDrive > 0.01) {
        // Steady: that she is travelling at all, which is what carries her
        // centre of mass forward and does not oscillate.
        ef.issue("locomote", walkDrive);
        // First harmonic, for the hip and the arm swing.
        ef.issue("gait", Math.cos(gaitPhase) * walkDrive);
        ef.issue("gaitQ", Math.sin(gaitPhase) * walkDrive);
        // Second, for the knee, which flexes twice per cycle.
        ef.issue("gait2", Math.cos(2 * gaitPhase) * walkDrive);
        ef.issue("gait2Q", Math.sin(2 * gaitPhase) * walkDrive);
      }
      // Holding a pose is still commanding it — muscles do not stop because a
      // blend finished — but blending toward one commands harder.
      if (this.bodyMode === "pose") {
        const blending = 1 - clamp(
          this.gait.poseBlend == null ? 1 : this.gait.poseBlend, 0, 1);
        ef.issue("pose", Math.max(this.forcePose ? 0.18 : 0.05, blending));
        ef.issue("idle", 0.12);
      }
      if (this._turnLead) ef.issue("turn", clamp(this._turnLead, -1, 1));
      if (look) {
        ef.issue("look", clamp(
          (Math.abs(look.yaw || 0) + Math.abs(look.pitch || 0)) * 1.2, 0, 1));
      }
      const bp = this.ns.breathPhase || 0;
      const bd = this.ns.intero ? this.ns.intero.breathDepth : 0.5;
      ef.issue("breath", Math.cos(bp) * bd);
      ef.issue("breathQ", Math.sin(bp) * bd);
      if (this.l2Enabled && this.l2 && this.l2.active) {
        ef.issue("gesture", clamp(this.l2.weight != null ? this.l2.weight : 0.6, 0, 1));
      }
      /* HER FACE COMMANDED SOMETHING. Until now this block declared every
       * source of movement in her body except the one on the front of her
       * head, so her own expression could only ever arrive as movement nobody
       * ordered -- and unexplained movement is the hardest-hitting afferent
       * she has. The face records the drive it is about to apply; this is the
       * copy of it, which is the half that makes a movement hers. */
      if (this.face && this.face.drive) {
        const _fd = this.face.drive;
        /* The gain is not cosmetic. A face drive is a per-frame gap of about
         * 0.05 where a gait command is near 1, and the learning gradient goes
         * as the SQUARE of the command -- so at native size her expression
         * learned four hundred times slower than her legs and the weight leak
         * ate it before it converged. Measured explained-variance went from
         * -0.17 at native size to what the comment below records.
         *
         * Clamped at 3 rather than 1 because a hard mood swing genuinely
         * drives to 0.7, and clipping her strongest expressions would teach
         * the model that a big smile and a small one cost the same command. */
        /* One gain per axis, because a face is not one instrument. Her
         * mouth swings wide and slowly and her brows move a little and
         * constantly, and measured against a single gain the brows landed at
         * a mean observation of 0.037 with MOTION_FLOOR at 0.035 -- in these
         * units her eyebrows were not moving at all. These bring all three to
         * roughly the same amplitude, which is what the per-channel scales on
         * the observation side have always done for the arms and the trunk. */
        ef.issue("expMouth", clamp((_fd.mouth || 0) * 4, -3, 3));
        ef.issue("expBrow", clamp((_fd.brow || 0) * 16, -3, 3));
        ef.issue("expBrowIn", clamp((_fd.browIn || 0) * 10, -3, 3));
      }
      if (this.gait.poseId === "sleep") ef.issue("sleep", 0.35);
      if (risingFromGround) ef.issue("getup", 0.9);

      /* A leg that had to let go of the ground it was standing on.
       *
       * `plant.reachReleased` counts the frames where the hip walked past its
       * own plant far enough that the leg physically could not stay there
       * (astra_ik.mjs, IK_TUNING.reachRelease). It exists to make that
       * measurable and nothing ever read it. It is the leg's exact equivalent
       * of an arm reach falling short — she asked her body to be in two places
       * and it could only be in one — so it goes to the same channel. */
      for (const side of ["left", "right"]) {
        const plant = side === "left" ? this.footPlantL : this.footPlantR;
        const n = (plant && plant.reachReleased) || 0;
        if (n > this._legOverrun[side]) {
          this._legOverrun[side] = n;
          /* Only a leg genuinely stretched PAST full extension counts.
           *
           * `reachRelease` is 0.98 of leg length, deliberately set just above
           * an honest step, so a release at 0.99 is ordinary walking letting
           * go of a plant at the end of stance — measured 26 of them across
           * 36 seconds, about one a step. Reporting those as "I reached for
           * something and could not get there" would make normal walking a
           * continuous small failure. Past 1.02 the leg is actually
           * over-extended and something has gone wrong.
           */
          const over = plant.overrun || 1;
          if (over > 1.02) {
            this.proprio.noteReachMiss(clamp((over - 1.02) * 4, 0.12, 1));
          }
        }
      }

      // ASTRA_SLEEP_SLACK: asleep (the sleep pose, with RestlessSleep faded in) she is carried whole.
      // Asleep = the sleep pose with RestlessSleep faded in, OR the forced lay of a dream/heat-rest (profile action "dream").
      this._asleepSlack = !!(vesselFlags.sleep_slack && ((this.gait.poseId === "sleep" && this.sleep.active > 0.5) || (this.gait.poseId === "lay" && prof.action === "dream")));
      const measured = this.proprio.measure(clamped, {
        footPlantL: this.footPlantL,
        footPlantR: this.footPlantR,
        bodyMode: this.bodyMode,
        grounded: this.grounded,
        // Furniture raises the support plane as well as the rendered body.
        // Use the admitted furniture height, not the room floor beneath it.
        floorY: Number.isFinite(this.surfaceY) ? this.surfaceY : 0,
        asleep: this._asleepSlack,   // ASTRA_SLEEP_SLACK (set just above)
        seats: typeof this.getSeatColliders === "function" ? this.getSeatColliders() : (this.seats || []),
      });
      /* ...and what her face actually did, for the comparison. `expr` is the
       * smoothed persistent expression -- the same numbers her face afferent
       * reports -- so she is checked against the face she can feel rather
       * than against the blendshapes, which carry write-time bias and react
       * spikes that never touch `expr` and would show up as error she could
       * do nothing about. */
      ef.step(clamped, measured, {
        yaw: F.yaw,
        face: this.face ? this.face.expr : null,
      });
      if (measured) {
        this._trackSchemaPose();
        this.schema.observe(clamped, measured, ef);
        this._noteArmSpan();
      }
    }
  }

  /**
   * Keep the action ledger's begin/end paired with what her body is doing.
   *
   * `setPose` is not enough on its own. A pose can end because the vessel
   * cleared it, because mood picked something else, because she started
   * walking, or because a queued chain moved on — and an unclosed `begin`
   * would attribute the cost of everything after it to whichever gesture
   * happened to be last. Watching the pose the gait ACTUALLY has is the one
   * place that sees all of those.
   */
  _trackSchemaPose() {
    const now = this.bodyMode === "walk"
      ? (this.forcePose === "stroll" ? "stroll" : "walk")
      : (this.gait.poseId || null);
    const settled = this.bodyMode === "walk"
      || (this.gait.poseBlend == null ? 1 : this.gait.poseBlend) > 0.9;
    if (now === this._schemaPose) {
      this._schemaSettled = this._schemaSettled || settled;
      return;
    }
    if (this._schemaPose) {
      // The current blend belongs to the NEW pose. Retain whether the old
      // episode reached its pose; otherwise every normal transition looks
      // interrupted. Record the new frame only after closing the old episode.
      this.schema.end(this._schemaSettled === true);
    }
    this._schemaPose = now;
    this._schemaSettled = settled;
    if (now) this.schema.begin(now, this.proprio, null);
  }

  /**
   * An arm was sent somewhere. Did it get there?
   *
   * Two consumers, and they want different things from the same event. The
   * body schema wants the target in SHOULDER-LOCAL character space, because a
   * workspace has to be relative to the joint it hangs off — the same world
   * point is an easy reach or an impossible one depending on where she is
   * standing and which way she is facing. Proprioception wants the miss as a
   * felt magnitude, because "I could not get there" is a sensation.
   *
   * 4 cm is the threshold for a miss. Below that is solver residue and the
   * width of a hand; above it, the hand is visibly not where it was sent.
   */
  _onReach(side, targetWorld, handWorld, r) {
    if (!this.proprioEnabled || r !== this.rig || !targetWorld
        || ![targetWorld.x, targetWorld.y, targetWorld.z].every(Number.isFinite)) return;
    // Solves are provisional. Keep only the last target per arm this frame;
    // the final guarded skeleton is the observation that may train the body.
    this._pendingReaches.set(side, targetWorld.clone());
  }

  _flushReachEvidence() {
    const pending = this._pendingReaches;
    this._pendingReaches = new Map();
    if (this.proprioEnabled) {
      for (const [side, targetWorld] of pending) {
        const hand = this.bones[side + "Hand"];
        const shoulder = this.bones[side + "Arm"];
        if (!hand || !shoulder) continue;
        hand.updateWorldMatrix(true, false);
        hand.getWorldPosition(this._reachScratch);
        const miss = this._reachScratch.distanceTo(targetWorld);
        if (!Number.isFinite(miss)) continue;
        shoulder.getWorldPosition(this._reachScratch);
        this._reachLocal.subVectors(targetWorld, this._reachScratch);
        this.root.getWorldQuaternion(this._reachQ);
        this._reachLocal.applyQuaternion(this._reachQ.invert());
        if (side === "left") this._reachLocal.x = -this._reachLocal.x;
        this.schema.noteReach(side, this._reachLocal, miss < 0.04);
        if (miss >= 0.04) this.proprio.noteReachMiss(Math.min(1, (miss - 0.04) / 0.25));
      }
    }
    if (this.reachAim && this.reachResult) {
      try {
        const hand = this.bones[this.reachAim.side + "Hand"];
        hand.updateWorldMatrix(true, false);
        hand.getWorldPosition(this._reachScratch);
        const miss = this._reachScratch.distanceTo(this.reachAim.point);
        this.reachResult.error = Number.isFinite(miss) ? +miss.toFixed(4) : null;
        this.reachResult.reached = this.reachResult.ok && Number.isFinite(miss)
          && miss < 0.04 && this.reachResult.shortfall <= 1e-4;
        this.reachResult.measurement_phase = "after_body_guards";
      } catch (_) { this.reachResult.reached = false; this.reachResult.error = null; }
    }
    const cmd = this._reachCmd;
    if (cmd && cmd.gradePending) {
      cmd.gradePending = false;
      try {
        const anchor = this.rig.bones.hips || this.rig.root;
        anchor.getWorldPosition(this._reachScratch);
        this._reachLocal.set(cmd.off.x, cmd.off.y, cmd.off.z);
        this.rig.root.getWorldQuaternion(this._reachQ);
        this._reachLocal.applyQuaternion(this._reachQ);
        this._reachScratch.add(this._reachLocal);
        const hand = this.rig.bones[cmd.side + "Hand"];
        hand.updateWorldMatrix(true, false);
        const hp = hand.getWorldPosition(new THREE.Vector3());
        const miss = hp.distanceTo(this._reachScratch);
        cmd.result = { hit: cmd.gradeSolve === true && Number.isFinite(miss) && miss < 0.04,
          missM: Number.isFinite(miss) ? +miss.toFixed(4) : null };
      } catch (_) { cmd.result = { hit: false, missM: null }; }
    }
  }

  /**
   * Her own arm length, measured rather than assumed.
   *
   * The reachability grid bins distance against this, so a wrong value makes
   * every bin mean something other than what it says. Rigid segments, so one
   * good frame is enough and it is only taken while she is not being solved
   * toward a target that could be stretching the chain.
   */
  _noteArmSpan() {
    if (this._armSpanDone) return;
    const P = this.proprio.P;
    if (!this.proprio.have.rightArm || !this.proprio.have.rightForeArm
        || !this.proprio.have.rightHand) { this._armSpanDone = true; return; }
    const span = P.rightArm.distanceTo(P.rightForeArm)
      + P.rightForeArm.distanceTo(P.rightHand);
    if (span > 0.2 && span < 1.2) {
      this.schema.noteArmSpan(span);
      this._armSpanDone = true;
    }
  }

  /**
   * Cranio-caudal turn sequence: head leads, then trunk, then pelvis.
   *
   * A healthy turn is initiated from the top down -- the head rotates toward
   * the new heading 0.2-0.4 s before the pelvis follows. Losing that sequence
   * and turning "en bloc" is a clinical marker (Parkinson's, fallers), and it
   * is exactly what this was doing: chest, hips and root all reached half-turn
   * at the SAME instant (0.783 s), and the head arrived at 1.000 s -- trailing
   * the pelvis by 0.217 s, the precise inverse of the healthy pattern. On
   * screen that reads as pivoting like a statue with the head catching up late.
   *
   * She already knows where she is going, so aim the upper body at it and let
   * the root rotation arrive underneath.
   */
  _anticipateTurn(ctx, F) {
    const loco = ctx.loco;
    if (!loco || !loco.target) return;
    const dx = loco.target.x - loco.pos.x;
    const dz = loco.target.z - loco.pos.z;
    if (dx * dx + dz * dz < 0.04) { this._turnLead = (this._turnLead || 0) * 0.9; return; }

    let err = Math.atan2(dx, dz) - F.yaw;
    while (err > Math.PI) err -= TAU;
    while (err < -Math.PI) err += TAU;

    // Only anticipate while she is actually going somewhere -- but the head
    // may commit BEFORE the body does. A real turn initiates cranio-caudally:
    // you look where you are going, and the pelvis arrives last.
    //
    // Measured 2026-08-12: with anticipation confined to the turn/walk states
    // the head led the pelvis by 0.15 s, short of the healthy 0.2-0.4 s, and
    // it could not be bought by anticipating DEEPER -- neck twist already
    // peaks at 59 deg against a human limit near 80. Buying it with TIME
    // instead costs no twist at all: while she is still standing and a
    // distant target has just appeared, the head starts turning and the body
    // follows. The distance guard above means a target she is already
    // standing on never engages this, so she does not sit idle with her head
    // cranked around.
    const _turning = (
      F.state === "turn" || F.state === "turnLeft" || F.state === "turnRight" ||
      F.state === "walk" || F.state === "start"
    );
    const _aboutTo = (F.state === "idle" || F.state === "stop")
      && Math.abs(err) > 0.35;
    const active = (_turning || _aboutTo) ? 1 : 0;
    const want = clamp(err, -1.1, 1.1) * active;
    const k = 0.16;   // commit rate; must outrun the root so the head leads
    this._turnLead = (this._turnLead || 0) + (want - (this._turnLead || 0)) * k;
    const lead = this._turnLead;
    if (Math.abs(lead) < 0.005) return;

    // Increasing share going up the chain: pelvis stays with the root, the
    // head commits furthest ahead.
    const humanoid = this.vrm.humanoid;
    if (!humanoid) return;
    for (const [name, share] of [["spine", 0.14], ["chest", 0.26],
                                 ["neck", 0.38], ["head", 0.52]]) {
      const target = getPoseBoneNode(humanoid, name);
      if (!target) continue;
      _turnQ.setFromAxisAngle(_upAxis, lead * share);
      target.quaternion.multiply(_turnQ).normalize();
      target.updateWorldMatrix(false, false);
    }
  }

  /**
   * Locomotion path: our verified character-space gait, plus foot-plant IK.
   * The root sits on the floor here — the pose library's 1.14 m offset exists
   * only because that system zeroes the normalised hips.
   */
  _stepWalk(dt, t, ctx, F, look, prof) {
    const rig = this.rig;
    // Undo whatever the pose library left on the hips (see _restHips).
    if (this.bones.hips) this.bones.hips.position.copy(this._restHips);
    // Clear normalised→raw drift: pose library may have left humanoid in a
    // half-updated state; walking only writes raw bones.
    if (this.vrm.humanoid) {
      try { this.vrm.humanoid.autoUpdateHumanBones = false; } catch (_e) { this._warnRL("_stepWalk.autoUpdate", _e); }
    }

    const off = bodyOffset(rig, F.phase, F.blend, F.idleShift);
    // Keep soles near the floor: bob only, no pose-library rootY lift.
    // Do NOT smooth root.position.y across the handover. The two paths use
    // different CONVENTIONS for it -- pose mode parks the normalised hips at
    // the root and puts the root at hip height; walk mode restores the raw hips
    // to their rest offset and puts the root on the floor. The quantity that is
    // actually continuous is the HIP world height, and it already is: pose-mode
    // hip 0.943 vs walk-mode root(~-0.02) + restHips(0.9645) = 0.944.
    //
    // Easing the root between the two therefore does not smooth anything, it
    // drags the hips 0.77 m into the air and back down over half a second.
    // Measured hip jump at handover with smoothing on: 0.943 -> 1.713.
    /* Give back the pose's root offsets rather than dropping them.
     *
     * Walk mode builds the root from locomotion plus the gait bob and knows
     * nothing about `rootY` / `rootZ`, so every offset the departing pose was
     * holding vanished in a single frame. Measured: slump (rootY -0.04) popped
     * the hips at 2.0 m/s leaving for a walk, and bow (rootZ -0.10) at 5.0.
     * Same decay as the Mixamo standing path, for the same reason — the offset
     * is a posture, and a posture should be given up over a few frames rather
     * than deleted between two.
     */
    const rk = Math.min(1, dt * 8);
    this.gait.rootY = (this.gait.rootY || 0) * (1 - rk);
    this.gait.rootZ = (this.gait.rootZ || 0) * (1 - rk);
    const wrz = this.gait.rootZ;
    this.root.position.set(
      ctx.loco.pos.x + Math.cos(F.yaw) * off.x + Math.sin(F.yaw) * wrz,
      // Clamped at -0.02 this silently capped the vertical COM excursion at
      // 2 cm no matter what GAIT.bobAmp said -- raising the constant from
      // 0.026 to 0.040 changed the measurement by exactly nothing. The rail
      // exists to stop a degenerate offset sinking her through the floor, so
      // it belongs well below any legitimate bob. The decaying pose offset is
      // added OUTSIDE it: the rail bounds the gait, not a posture being
      // handed back.
      Math.max(-0.14, off.y - GAIT.walkCrouch * F.blend) + this.gait.rootY + (this.surfaceY || 0),
      ctx.loco.pos.z - Math.sin(F.yaw) * off.x + Math.cos(F.yaw) * wrz
    );
    this.root.rotation.set(0, F.yaw, 0);
    this.root.updateMatrixWorld(true);

    // Slightly amplify profile so VRoid limbs read clearly at distance.
    // Arm swing and lean are free to be amplified for readability — they do
    // not touch the floor. Stride is NOT: locomotion advanced the gait phase
    // using `strideLength(rig, prof)`, so posing the legs to a different
    // stride than the one the phase was computed from reintroduces skate at
    // exactly the amplification factor.
    const walkProf = Object.assign({}, prof, {
      armSwing: (prof.armSwing != null ? prof.armSwing : 0.36) * 1.12,
      lean: (prof.lean != null ? prof.lean : 0.04) + 0.02,
    });

    // Mixamo owns body for start / stop / turn when clips loaded; else poseWalk.
    let mixamoOwns = false;
    if (this.mixamoLoco) {
      try {
        mixamoOwns = !!this.mixamoLoco.update(dt, F.state, F.turnSign || 0, F.blend || 0);
      } catch (e) {
        mixamoOwns = false;
      }
    }

    /* THE CLIP AND THE PROCEDURAL WALK MUST CROSS-FADE, NOT SWAP.
     *
     * `mixamoOwns` is a boolean, and the body used to follow it outright:
     * clip overlay one frame, poseWalk the next. During a pivot the
     * locomotion flaps between turn and start about once a step, ownership
     * flaps with it, and every flap was a single-frame whole-body swap
     * between two poses that can be decimetres apart at the feet. Measured
     * as the dominant share of the 9-21 m/s foot events that survived
     * every other fix: with clips disabled the same walk produced a third
     * as many. The clip layer's own internal fade cannot help, because it
     * fades toward the humanoid REST pose, not toward the procedural walk
     * that will actually own the body next.
     *
     * So both writers run while a handover is in flight, and the result is
     * slerped: poseWalk first, a snapshot of what it wrote, the clip
     * overlay on top, then each bone eased back toward the snapshot by how
     * little the clip currently owns. The blend chases ownership at ~7/s --
     * a ~150 ms fade for a flag that used to be a switch. */
    const mixTarget = mixamoOwns ? 1 : 0;
    this._mixBlend = (this._mixBlend == null ? mixTarget : this._mixBlend)
      + (mixTarget - (this._mixBlend == null ? mixTarget : this._mixBlend))
        * Math.min(1, dt * 7);
    const mixBlend = this._mixBlend;
    const handover = mixamoOwns ? mixBlend < 0.995 : mixBlend > 0.005;

    if (!mixamoOwns || handover) {
      // Ensure raw path: disable auto-copy if Mixamo left it on
      if (this.vrm.humanoid) {
        try { this.vrm.humanoid.autoUpdateHumanBones = false; } catch (_e) { this._warnRL("walk.autoUpdate", _e); }
      }
      poseWalk(rig, {
        phase: F.phase, blend: F.blend, t, profile: walkProf, look,
        dt, yawRate: F.yawRate, idleShift: F.idleShift, accel: F.accel,
        // Turn L/R + stop chain for body animation (not just root yaw).
        locoState: F.state,
        turnSign: F.turnSign || 0,
        stateFor: F.stateFor || 0,
        // UniVRM springs own J_Sec_* — skip Euler secondary jiggle on those bones.
        skipSecondary: true,
      });
    }
    if (mixamoOwns) {
      /* Mixamo wrote normalised bones — push to raw for floor/IK consumers.
       *
       * This used to be an inlined copy of `_overlayMixamoHumanoid`, and the
       * duplication is exactly why the walk start dropped her to the floor for
       * fifteen frames: the fix went into the method, the walk path had its
       * own copy, and nothing changed. One implementation, so the hips
       * convention is restored here too.
       */
      let _snap = null;
      if (handover) {
        _snap = this._mixSnap || (this._mixSnap = {});
        for (const [bn, b] of this._fadeList()) {
          if (!b) continue;
          (_snap[bn] || (_snap[bn] = b.quaternion.clone())).copy(b.quaternion);
        }
      }
      this._overlayMixamoHumanoid();
      if (_snap) {
        for (const [bn, b] of this._fadeList()) {
          const q0 = _snap[bn];
          if (!b || !q0) continue;
          b.quaternion.slerp(q0, 1 - mixBlend);
          b.updateMatrix();
        }
      }
      // Light look on top of clip
      if (look && (look.yaw || look.pitch)) {
        try {
          // Switch on: use the procedural 0.35/0.65 split so Mixamo walking
          // can reach the full head share. Off: the original 0.25/0.45 overlay.
          const nShare = normalizedBonesOn() ? 0.35 : 0.25;
          const hShare = normalizedBonesOn() ? 0.65 : 0.45;
          rig.pose("neck", look.pitch * nShare, 0, look.yaw * nShare);
          rig.pose("head", look.pitch * hShare, 0, look.yaw * hShare);
        } catch (_e) { this._warnRL("walk.lookOnClip", _e); }
      }
    } else if (handover && this._mixSnap) {
      /* Fading OUT: the clip no longer updates, so ease the procedural body
       * toward the last pose the clip actually held rather than snapping off
       * it. The stored pose is static for the ~150 ms this lasts. */
      for (const [bn, b] of this._fadeList()) {
        const qClip = this._mixLast && this._mixLast[bn];
        if (!b || !qClip) continue;
        b.quaternion.slerp(qClip, mixBlend);
        b.updateMatrix();
      }
    }
    /* Remember the clip's own pose while it owns, for the fade-out above. */
    if (mixamoOwns) {
      const last = this._mixLast || (this._mixLast = {});
      for (const [bn, b] of this._fadeList()) {
        if (!b) continue;
        (last[bn] || (last[bn] = b.quaternion.clone())).copy(b.quaternion);
      }
    }
    this.root.updateMatrixWorld(true);

    // Foot IK: keep for procedural walk; soften during Mixamo one-shots
    const ikBlend = mixamoOwns ? Math.min(F.blend, 0.35) : F.blend;
    if (ikBlend > 0.05 && this.footIK) {
      const st = stanceWeights(F.phase);
      this._fwd.set(Math.sin(F.yaw), 0, Math.cos(F.yaw));
      // Plant on world floor + measured ankle height (not root.y). Root bob
      // lifts the body; IK keeps the stance foot on the ground plane.
      const floorY = Math.max(0.01, rig.ankleRestY || 0.04);
      const fCyc = cycleFraction(F.phase);
      const rollL = stanceProgress(fCyc, GAIT.heelStrike);
      const rollR = stanceProgress(fCyc, (GAIT.heelStrike + 0.5) % 1);
      const tryIK = (side, plant, stance, sign, roll) => {
        const r = rig.bones[side + "UpLeg"], m = rig.bones[side + "Leg"], tip = rig.bones[side + "Foot"];
        if (!r || !m || !tip) return;
        tip.getWorldPosition(this._fk);
        applyFootIK({
          root: r, mid: m, tip, fkFoot: this._fk,
          stance: stance * ikBlend, floorY,
          forward: this._fwd, side: sign, plant, dt,
          roll, footLen: this.footLen,
          // A partial IK weight leaves (1 - w) of the FK foot's motion in the
          // result, so an 0.88 weight passes 12% of the FK skate straight
          // through to the planted foot. Near-full authority while the foot is
          // genuinely down; the contact ramp still keeps the hand-off smooth.
          maxWeight: 0.985, clearance: 0.012,
        });
      };
      tryIK("left", this.footPlantL, st.L, 1, rollL);
      tryIK("right", this.footPlantR, st.R, -1, rollR);
    }

    this._trackSweep(F);

    // Springs still need driving, and the gait state is kept warm so that
    // handing the body back to the pose library does not pop.
    this.gait.walk = F.blend;
    this.gait.impact += (Math.abs(Math.sin(F.phase * 2)) * F.blend - this.gait.impact) * Math.min(1, dt * 16);
    this.label = mixamoOwns
      ? (`mixamo:${F.state}` + (this.mixamoLoco?.currentKey ? `/${this.mixamoLoco.currentKey}` : ""))
      : (F.state === "walk" || F.state === "start" ? "walking" : `loco:${F.state}`);
    this._finalize(dt, F.blend);
  }

  /**
   * Keep the wrist inside an anatomical range.
   *
   * `Rig.pose` writes ABSOLUTE character-space orientations, and the arm's
   * hang is expressed as a roll of ~1.48 rad on the upper arm. Every writer of
   * the hand -- applyBoneMapViaRig's /Hand/ branch, poseWalk, and
   * applyArmRecipe's `wrist` -- passes only a small local deviation and never
   * carries that hang roll through, so the hand keeps a near-rest orientation
   * while the forearm points down. Measured: 89 degrees of wrist break in idle,
   * walk, wave, fistBump and point alike, with the hand bone sitting at a local
   * z of -84 degrees. Reproduced exactly in isolation (arm roll 1.48 + hand
   * roll 0 -> 89.3; hand roll matched to the hang -> 21.3).
   *
   * Fixing it in each writer would mean teaching three call sites to track the
   * arm's roll and would silently break again the next time one is added, so
   * the limit is enforced once, here, after everything has written. Human wrist
   * range is roughly +/-70 deg flexion and -20/+30 deg deviation; the combined
   * cone is clamped a little tighter so nothing reads as snapped.
   */
  _wristGuard() {
    const maxRad = WRIST_MAX_DEVIATION;
    for (const side of ["left", "right"]) {
      const fore = this.bones[side + "ForeArm"];
      const hand = this.bones[side + "Hand"];
      let knuckle = this.vrm.humanoid
        ? getPoseBoneNode(this.vrm.humanoid, side + "MiddleProximal")
        : null;
      // Switch on: never measure a normalised hand against a raw knuckle
      // (fingers often have no normalised node). That reads as a ~90 deg
      // break and flips the wrist palm-out. Prefer a normalised knuckle;
      // if there is none, skip this side. Off: pose node is raw, as today.
      if (normalizedBonesOn() && this.vrm.humanoid && hand && knuckle) {
        const rawKnuckle = getWorldBoneNode(this.vrm.humanoid, side + "MiddleProximal");
        const nbk = typeof this.vrm.humanoid.getNormalizedBoneNode === "function"
          ? this.vrm.humanoid.getNormalizedBoneNode(side + "MiddleProximal")
          : null;
        if (rawKnuckle && knuckle === rawKnuckle && hand !== rawKnuckle && !nbk) {
          knuckle = null;
        } else if (nbk) {
          knuckle = nbk;
        }
      }
      if (!fore || !hand || !knuckle) continue;

      fore.getWorldPosition(_wA);
      hand.getWorldPosition(_wB);
      knuckle.getWorldPosition(_wC);

      _wFore.subVectors(_wB, _wA);
      _wHand.subVectors(_wC, _wB);
      if (_wFore.lengthSq() < 1e-8 || _wHand.lengthSq() < 1e-8) continue;
      _wFore.normalize();
      _wHand.normalize();

      const cos = Math.max(-1, Math.min(1, _wFore.dot(_wHand)));
      const bend = Math.acos(cos);
      if (bend <= maxRad) continue;

      // Rotate the hand back toward the forearm, in world space, by the excess.
      _wAxis.crossVectors(_wHand, _wFore);
      if (_wAxis.lengthSq() < 1e-8) continue;
      _wAxis.normalize();
      _wQ.setFromAxisAngle(_wAxis, bend - maxRad);

      hand.getWorldQuaternion(_wWorld);
      _wWorld.premultiply(_wQ);
      if (hand.parent) {
        hand.parent.getWorldQuaternion(_wParent);
        hand.quaternion.copy(_wParent.invert().multiply(_wWorld)).normalize();
      } else {
        hand.quaternion.copy(_wWorld).normalize();
      }
      hand.updateWorldMatrix(false, true);
    }
  }

  /**
   * Nothing below the floor plane.
   *
   * The ankle is IK'd to a target at or above floor level, but the toe is a
   * child driven by FK plantarflexion, so a deep push-off combined with a low
   * pelvis can still drive it through the ground -- measured 1.3 cm under
   * during a stroll, which reads as her foot disappearing into the boards.
   * Correct by dorsiflexing the ankle just enough to lift the toe back out,
   * which is what an ankle would do anyway.
   */
  /**
   * Hold the hand at a place in the world until told otherwise.
   *
   * `point` is a live THREE.Vector3 and is read every frame, not copied: a
   * reach at a moving thing has to follow it, and re-issuing the command sixty
   * times a second to track a rolling ball would be the same mistake as
   * re-deciding where to look every frame.
   */
  setReach(side, point, weight = 1) {
    if (!point || (side !== "left" && side !== "right")
        || ![point.x, point.y, point.z, weight].every(Number.isFinite)
        || weight < 0 || weight > 1) return false;
    this.reachAim = { side, point, weight };
    return true;
  }

  /** Let the arm go back to whatever the pose path wants. */
  clearReach() {
    this.reachAim = null;
    this.reachResult = null;
  }

  /**
   * How far forward she is leaning, 0 to 1.
   *
   * 1 is about seventy degrees of trunk flexion -- a deep bend, near the
   * honest limit of lumbar plus thoracic movement. It is NOT touching her
   * toes: that is mostly hip flexion, which this does not do, and saying so
   * matters because the difference is what she can and cannot reach.
   */
  setBend(amount) {
    const a = Number(amount);
    this.bendAmount = isFinite(a) ? Math.max(0, Math.min(1, a)) : 0;
    return this.bendAmount;
  }

  /** Straighten up. */
  clearBend() { this.bendAmount = 0; }

  /**
   * 0..1 squat: hips translate down by REACH_CROUCH_DROP_M with two-bone
   * knee/hip flex so the feet stay planted. A spine bend alone is only
   * ~0.10 m and cannot close a floor reach; the hips have to come down.
   * Applied inside update() after the pose/walk root is placed and before
   * _applyBend and the arm IK, so the reach is solved from the live lowered
   * shoulder. Immediate (no crouchRate blend): a floor take must be low
   * on the first posed frame, not a second later.
   */
  setCrouch(amount) {
    const a = Number(amount);
    this.crouchAmount = isFinite(a) ? Math.max(0, Math.min(1, a)) : 0;
    return this.crouchAmount;
  }

  /** Stand the legs and hips back up. */
  clearCrouch() { this.crouchAmount = 0; this._crouchAppliedRootY = null; this._crouchStandRootY = null; }


  /**
   * Add trunk flexion on top of whatever her trunk is already doing.
   *
   * Premultiplied rather than posed, because rig.pose() SETS a bone from rest
   * and would throw away the breath, the counter-roll and the stride pitch the
   * walk already wrote into these same bones. She goes on breathing while bent
   * over, and the walk goes on moving her trunk underneath the lean.
   *
   * Shares are anatomical: the lumbar spine does most of a forward bend, the
   * thoracic less, the upper chest least, and they compound down the chain
   * because each bone is a child of the one above.
   *
   * The HIPS are deliberately not rotated. They are the root of the legs in
   * this rig as well as the spine, so tipping them would swing both femurs
   * backward through the floor. Real pelvic tilt keeps the femurs still and
   * needs the legs counter-rotated -- a far bigger change, on the exact bones
   * the walk and the foot IK own.
   */
  /** Metres the hips come down at crouchAmount = 1. Matches MOTION.crouchDrop / POSTURE_CROUCH_DROP_M. */
  static get REACH_CROUCH_DROP_M() { return 0.76; }

  _crouchBones() {
    return (this.rig && this.rig.bones) ? this.rig.bones : (this.bones || null);
  }

  _rotBoneWorld(bone, axis, angle) {
    if (!bone || !isFinite(angle) || Math.abs(angle) < 1e-6) return;
    _qCrouchAxis.set(axis.x, axis.y, axis.z).normalize();
    _qCrouch.setFromAxisAngle(_qCrouchAxis, angle);
    if (bone.parent) {
      bone.parent.updateWorldMatrix(true, false);
      bone.parent.getWorldQuaternion(_qCrouchParent);
    } else {
      _qCrouchParent.identity();
    }
    _qCrouchInv.copy(_qCrouchParent).invert();
    bone.quaternion.premultiply(_qCrouchInv.multiply(_qCrouch).multiply(_qCrouchParent));
    bone.updateMatrixWorld(true);
  }

  _legFlex(a, b, L0, L1) {
    const lo = Math.abs(a - b) + 1e-3, hi = a + b - 1e-4;
    const cl = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    L0 = cl(L0, lo, hi); L1 = cl(L1, lo, hi);
    const knee = (L) => Math.acos(cl((a * a + b * b - L * L) / (2 * a * b), -1, 1));
    const hip = (L) => Math.acos(cl((a * a + L * L - b * b) / (2 * a * L), -1, 1));
    return { knee: Math.max(0, knee(L0) - knee(L1)), hip: Math.max(0, hip(L1) - hip(L0)) };
  }

  _flexLegsForDrop(drop, yaw) {
    const bones = this._crouchBones();
    if (!bones || drop < 1e-4) return;
    if (!this._crouchLens) {
      const lens = {};
      for (const side of ["left", "right"]) {
        const h = bones[side + "UpLeg"], k = bones[side + "Leg"], f = bones[side + "Foot"];
        if (!h || !k || !f) return;
        h.updateWorldMatrix(true, false);
        k.updateWorldMatrix(true, false);
        f.updateWorldMatrix(true, false);
        h.getWorldPosition(_vCrouchA);
        k.getWorldPosition(_vCrouchB);
        f.getWorldPosition(_vCrouchC);
        lens[side] = { a: _vCrouchA.distanceTo(_vCrouchB), b: _vCrouchB.distanceTo(_vCrouchC) };
      }
      this._crouchLens = lens;
    }
    const cy = Math.cos(yaw || 0), sy = Math.sin(yaw || 0);
    const right = { x: cy, y: 0, z: -sy };
    for (const side of ["left", "right"]) {
      const h = bones[side + "UpLeg"], k = bones[side + "Leg"], f = bones[side + "Foot"];
      if (!h || !k || !f) continue;
      h.updateWorldMatrix(true, false);
      f.updateWorldMatrix(true, false);
      h.getWorldPosition(_vCrouchA);
      f.getWorldPosition(_vCrouchC);
      const L0 = _vCrouchA.distanceTo(_vCrouchC);
      const vert = _vCrouchA.y - _vCrouchC.y;
      const horiz = Math.sqrt(Math.max(0, L0 * L0 - vert * vert));
      const L1 = Math.sqrt(horiz * horiz + Math.max(0.05, vert - drop) ** 2);
      const fl = this._legFlex(this._crouchLens[side].a, this._crouchLens[side].b, L0, L1);
      this._rotBoneWorld(h, right, -fl.hip);
      this._rotBoneWorld(k, right, fl.knee);
      this._rotBoneWorld(f, right, -(fl.knee - fl.hip));
    }
  }

  /**
   * Lower the hips (root translation) and fold the knees so the feet stay
   * on the floor. Must run after the pose/walk path has placed the root at
   * standing height and before the spine bend and the arm IK.
   */
  _applyCrouch() {
    this._crouchAppliedRootY = null;
    this._crouchStandRootY = null;
    const c = this.crouchAmount || 0;
    if (!c || c < 1e-3 || !this.root) return;
    const drop = c * this.constructor.REACH_CROUCH_DROP_M;
    const yaw = (this.root.rotation && isFinite(this.root.rotation.y)) ? this.root.rotation.y : 0;
    this._crouchStandRootY = this.root.position.y;
    this.root.position.y = this._crouchStandRootY - drop;
    this.root.updateWorldMatrix(true, true);
    this._flexLegsForDrop(drop, yaw);
    this._crouchAppliedRootY = this.root.position.y;
  }

  /**
   * humanoid.update() (via syncNormalizedHumanoid) or a late root write can
   * put the hips back up or straighten the legs after the squat was applied.
   * Put the root back where the squat left it, and re-flex if the feet fell
   * through (legs were wiped) while the hips stayed down.
   */
  _reassertCrouch() {
    const c = this.crouchAmount || 0;
    if (!c || c < 1e-3 || !this.root || this._crouchAppliedRootY == null) return;
    const drop = c * this.constructor.REACH_CROUCH_DROP_M;
    if (Math.abs(this.root.position.y - this._crouchAppliedRootY) > 0.02) {
      this.root.position.y = this._crouchAppliedRootY;
      this.root.updateWorldMatrix(true, true);
    }
    const bones = this._crouchBones();
    const foot = bones && (bones.leftFoot || bones.rightFoot);
    if (!foot) return;
    foot.updateWorldMatrix(true, false);
    foot.getWorldPosition(_vCrouchC);
    if (_vCrouchC.y < -0.08) {
      const yaw = (this.root.rotation && isFinite(this.root.rotation.y)) ? this.root.rotation.y : 0;
      this._flexLegsForDrop(drop, yaw);
    }
  }

  _snapshotReachPosture() {
    const bones = this._crouchBones();
    const snap = { rootY: (this.root && this.root.position) ? this.root.position.y : null, bones: [] };
    this._postureSnap = snap;
    if (!bones) return;
    const names = [
      "hips", "spine", "chest", "chestUpper", "upperChest",
      "leftUpLeg", "leftLeg", "leftFoot", "rightUpLeg", "rightLeg", "rightFoot",
      "leftShoulder", "leftArm", "leftForeArm", "leftHand",
      "rightShoulder", "rightArm", "rightForeArm", "rightHand",
    ];
    for (const n of names) {
      const b = bones[n];
      if (b && b.quaternion) snap.bones.push({ b, q: b.quaternion.clone(), p: b.position.clone() });
    }
  }

  _restoreReachPosture() {
    const snap = this._postureSnap;
    if (!snap) return;
    let changed = false;
    if (this.root && snap.rootY != null && Math.abs(this.root.position.y - snap.rootY) > 1e-4) {
      this.root.position.y = snap.rootY;
      changed = true;
    }
    for (const s of snap.bones) {
      if (s.b.quaternion.angleTo(s.q) > 1e-4) { s.b.quaternion.copy(s.q); changed = true; }
      if (s.p && s.b.position && s.b.position.distanceTo(s.p) > 1e-4) { s.b.position.copy(s.p); changed = true; }
    }
    if (changed && this.root && this.root.updateWorldMatrix) this.root.updateWorldMatrix(true, true);
  }

  _applyBend() {
    const b = this.bendAmount;
    if (!b || b < 1e-3 || !this.rig || !this.rig.bones) return;
    const FULL = 70 * Math.PI / 180;
    for (const pair of _BEND_SHARE) {
      const bone = this.rig.bones[pair[0]];
      if (!bone) continue;
      /* POSITIVE, not negative. rig.pose() uses -X for a forward limb swing,
       * but it builds that in a rest-relative frame before premultiplying the
       * root and the parent inverse; this goes straight into the parent frame,
       * where the handedness is the other way round. Taking pose()'s sign had
       * her arching backwards -- and bending and arching both make her
       * shorter, so it looked right until I asked whether her shoulder got
       * CLOSER to something in front of her. It was 22 cm further away. */
      _qBend.setFromAxisAngle(_AX_BEND, FULL * pair[1] * b);
      bone.quaternion.premultiply(_qBend);
    }
    // One update from the top of the chain, so everything hanging off the
    // trunk -- the arms, the neck, the head -- comes with it.
    const top = this.rig.bones.spine || this.rig.bones.chest;
    if (top) top.updateWorldMatrix(false, true);
  }

  _floorGuard(floorY) {
    const toeFloor = Math.max(0, floorY - 0.09);
    for (const side of ["left", "right"]) {
      const ankle = this.bones[side + "Foot"];
      const toe = this.bones[side + "Toe"];
      if (!ankle || !toe) continue;

      // 1. Ankle-local correction: cheapest, and what a real ankle does.
      toe.getWorldPosition(this._gA);
      let under = toeFloor - this._gA.y;
      if (under > 0.0005) {
        ankle.getWorldPosition(this._gB);
        const lever = Math.max(0.03, this._gB.distanceTo(this._gA));
        const correct = Math.min(0.5, Math.asin(Math.min(1, under / lever)));
        ankle.rotateX(-correct);
        ankle.updateWorldMatrix(false, true);
      }

      // 2. Whole-leg IK if the ankle itself is under. The ankle cannot lift
      //    itself, and transitions drive it 20-31 cm below the boards -- far
      //    past what the root-lift rail may legitimately hide. Solve the leg
      //    to the same XZ at floor level instead, which bends the knee exactly
      //    as a real leg would when the foot has nowhere lower to go.
      const hip = this.bones[side + "UpLeg"];
      const knee = this.bones[side + "Leg"];
      if (!hip || !knee) continue;
      ankle.getWorldPosition(this._gA);
      under = floorY - this._gA.y;
      if (under <= 0.002) continue;
      _guardTarget.set(this._gA.x, floorY, this._gA.z);
      hip.getWorldPosition(this._gB);
      _guardPole.copy(this._gB)
        .addScaledVector(this._fwd.lengthSq() > 0.1 ? this._fwd : _fwdFallback, 0.8);
      _guardPole.y -= 0.05;
      // twoBoneIK clamps the target to the chain's own reach internally.
      twoBoneIK(hip, knee, ankle, _guardTarget, _guardPole, 1);
    }

    /* --- and the ARMS, by the same argument ---------------------------
     *
     * The legs above have had a floor guard since the walk was built, because
     * a foot through the boards is obvious. A hand through the boards is just
     * as wrong and had nothing watching it: measured on `sleep`, her left hand
     * sat 15 to 19 cm under the floor, permanently.
     *
     * `sleep` is also why this cannot be fixed by authoring the pose better,
     * which was the first thing I tried and it was wasted work. RestlessSleep
     * REPLACES the arm bones after applyVrmGait has run, cycling every 18-55 s
     * between whole postures it picks with Math.random(). The same pose
     * measured a minimum hand height of 0.061, 0.006, 0.006 and 0.003 on four
     * identical runs. Nothing written in POSES.sleep survives that, and no
     * constant can be safe against a posture generator that has not run yet.
     *
     * The ground clamp cannot cover it either: for floor poses it deliberately
     * checks FEET ONLY, because treating a low hip or knee as an offender
     * levitates a correct sit. That exclusion is right, and it is exactly why
     * the hand needed its own guard.
     *
     * Same shape as the leg solve: put the hand back at floor level in place,
     * bending the elbow, without touching the root. A limb that has nowhere
     * lower to go bends -- it does not push the whole body upward.
     */
    for (const side of ["left", "right"]) {
      const shoulder = this.bones[side + "Arm"];
      const elbow = this.bones[side + "ForeArm"];
      const hand = this.bones[side + "Hand"];
      if (!shoulder || !elbow || !hand) continue;
      hand.getWorldPosition(this._gA);
      const under = floorY - this._gA.y;
      if (under <= 0.002) continue;
      _guardTarget.set(this._gA.x, floorY, this._gA.z);
      shoulder.getWorldPosition(this._gB);
      /* Elbow pole ABOVE and outboard of the shoulder.
       *
       * The hand is being lifted from below, so the elbow has to break upward
       * — that is the one arrangement a real arm can make with its palm on the
       * floor. A pole level with the shoulder lets the solve pick the mirrored
       * solution and fold the elbow down through her own ribs.
       */
      _guardPole.copy(this._gB);
      _guardPole.y += 0.40;
      _guardPole.x += (side === "left" ? 0.22 : -0.22);
      twoBoneIK(shoulder, elbow, hand, _guardTarget, _guardPole, 1);
    }
  }

  /**
   * After Mixamo mixer wrote normalised bones, push to raw skeleton.
   *
   * ...and then put the hips back, because `humanoid.update()` just destroyed
   * them.
   *
   * The normalised humanoid parks hips at the origin, and `update()` copies
   * normalised down onto raw — so it writes local (0,0,0) into the raw hips.
   * That is CORRECT in pose mode, where the root sits at hip height and the
   * hips are supposed to land on it. In walk mode the root is on the FLOOR and
   * the raw hips must carry `_restHips` (1.2284 m on this rig) to put her
   * pelvis at standing height. This one method is called from both.
   *
   * Measured before this: every walk start alternated between the Mixamo
   * `walkStart` clip and the procedural `poseWalk` path for about 15 frames,
   * and on each Mixamo frame her whole body dropped to the boards — hips world
   * y flipping 0.964 -> 0.003 -> 0.963 -> 0.013 and back. That is a 0.96 m
   * jump in one frame, which at 60 Hz reads as the 58 m/s "pose to walk
   * teleport" the gait metrics have been reporting on every standing pose. It
   * was never about the pose being left; it was the walk being entered, and it
   * happened at the end of every walk too, on the `stop` clip.
   *
   * This is the skill file's own invariant, and the file says it plainly: in
   * pose mode raw hips local = 0, in walk mode raw hips = `_restHips`, never
   * both. Enforced here rather than at the three call sites, so a fourth
   * cannot get it wrong.
   */
  /** Bones crossfaded at the Mixamo<->procedural handover, as [name, raw node]. Switch off: exactly
   * MIX_FADE_BONES through rig.bones, as before. On: those plus upper chest, toes and fingers. */
  _fadeList() {
    const rig = this.rig;
    if (!settings.anim_handover_fade) {
      return MIX_FADE_BONES.map((bn) => [bn, rig.bones[bn]]).filter(([, b]) => b);
    }
    if (!this._fadeAll) {
      const out = [];
      for (const bn of [...MIX_FADE_BONES, ...HANDOVER_EXTRA]) if (rig.bones[bn]) out.push([bn, rig.bones[bn]]);
      for (const fn of HANDOVER_FINGERS) {
        let node = null;
        try { node = this.vrm.humanoid ? getPoseBoneNode(this.vrm.humanoid, fn) : null; } catch (e) { this._warnRL("fadeList.finger", e); }
        if (node) out.push([fn, node]);
      }
      this._fadeAll = out;
    }
    return this._fadeAll;
  }

  /** Pose path: when the body changes hands between a Mixamo idle/get-up clip and the pose library,
   * ease every faded bone from the last frame's pose over POSE_FADE_S instead of switching in one frame. */
  _poseOwnerFade(dt, mixamoOwns) {
    const own = mixamoOwns ? "mixamo" : "proc";
    const list = this._fadeList().filter(([bn]) => !POSE_FADE_SKIP.has(bn));
    if (this._poseOwner && own !== this._poseOwner && this._poseLast) {
      const from = {};
      for (const [bn] of list) if (this._poseLast[bn]) from[bn] = this._poseLast[bn].clone();
      this._poseFade = { t: 0, from };
    }
    this._poseOwner = own;
    if (this._poseFade) {
      this._poseFade.t += dt;
      const w = Math.min(1, this._poseFade.t / POSE_FADE_S);
      const q = this._poseFadeQ || (this._poseFadeQ = new THREE.Quaternion());
      for (const [bn, b] of list) {
        const q0 = this._poseFade.from[bn];
        if (!q0) continue;
        q.copy(q0).slerp(b.quaternion, w);
        b.quaternion.copy(q);
        b.updateMatrix();
      }
      this.root.updateMatrixWorld(true);
      if (w >= 1) this._poseFade = null;
    }
    const last = this._poseLast || (this._poseLast = {});
    for (const [bn, b] of list) (last[bn] || (last[bn] = b.quaternion.clone())).copy(b.quaternion);
  }

  /** ASTRA_GETUP_ARM_EASE + ASTRA_POSE_ARM_EASE: one follower on the eight arm bones, run after every layer has written them.
   * It starts (a) on the frame the get-up clip is cut (`_getUpFading` rises): E = POSE_FADE_ARM_S, cap ARM_HANDBACK_DEG_S; or (b) on
   * a pose change: E = 0.25 s (gesture target) / 0.45 s (calm), cap ARM_POSE_DEG_S. While it runs each arm bone closes
   * dt / (E - t) of its gap to where the layers put it (so a static target is reached exactly at E and a jumping one is only ever
   * chased), never faster than the cap; after E it keeps following at the cap until caught up. Otherwise it only remembers the frame. */
  _armFollow(dt, wasPose) {
    const rig = this.rig; if (!rig || !rig.bones) return;
    const st = this._armF || (this._armF = { last: {}, active: false, t: 0, E: 0, cap: 0, calm: 0, fading: false, pose: null });
    const gp = this.gait && this.gait.poseId;
    const ml = this.mixamoLoco;
    const fading = !!(ml && ml._getUpFading);
    if (!wasPose) { st.active = false; st.pose = gp; st.fading = fading; }
    if (wasPose && vesselFlags.getup_arm_ease && fading && !st.fading) {
      st.active = true; st.t = 0; st.calm = 0; st.E = POSE_FADE_ARM_S; st.cap = ARM_HANDBACK_DEG_S; st.pose_mode = false;
    } else if (wasPose && vesselFlags.pose_arm_ease && st.pose && gp !== st.pose
      && !(this.constructor.ENTRY_FADE_POSES && this.constructor.ENTRY_FADE_POSES.has(gp))) {
      st.active = true; st.t = 0; st.calm = 0; st.pose_mode = true; st.tb = undefined;
      st.E = ARM_GESTURE_IDS.has(gp) ? POSE_ARM_EASE_GESTURE_S : POSE_ARM_EASE_CALM_S; st.cap = ARM_POSE_DEG_S;
    }
    st.pose = gp; st.fading = fading;
    const maxStep = st.cap * Math.PI / 180 * Math.max(1e-3, dt);
    const frac = st.active ? (st.t >= st.E ? 1 : Math.min(1, dt / Math.max(dt, st.E - st.t))) : 1;
    let capped = false;
    for (const k of ARM_EASE_KEYS) {
      const b = rig.bones[k]; if (!b) continue;
      const prev = st.last[k] || (st.last[k] = b.quaternion.clone());
      if (st.active) {
        const gap = prev.angleTo(b.quaternion);
        let step = gap * frac;
        if (step > maxStep) { step = maxStep; capped = true; }
        if (gap - step > 1e-4) { prev.rotateTowards(b.quaternion, step); b.quaternion.copy(prev); b.updateMatrix(); }
        else prev.copy(b.quaternion);
        if (gap > maxStep) capped = true;
      } else {
        prev.copy(b.quaternion);
      }
    }
    if (st.active) {
      st.t += dt;
      st.calm = capped ? 0 : st.calm + 1;
      // a pose entry keeps the speed cap on for ARM_POSE_HOLD_S: the pose path steps its arms again at its later stage
      // boundaries and when the restless-sleep layer lets go (measured: a 13 deg snap at 1.7 s of sleep>lay)
      const hold = st.pose_mode && st.t < ARM_POSE_HOLD_S;
      if ((st.t >= st.E && st.calm >= 3 && !hold) || st.t > st.E * 3 + (st.pose_mode ? ARM_POSE_HOLD_S : 1)) st.active = false;
    }
  }

  /** A caught error at a handover site, as a console warning at most once per WARN_EVERY_MS per site.
   * Switch off: silent, as before. */
  _warnRL(site, error) {
    if (!settings.anim_handover_fade) return;
    const now = (typeof performance !== "undefined" ? performance.now() : Date.now());
    const seen = this._warnAt || (this._warnAt = Object.create(null));
    if (seen[site] && now - seen[site] < WARN_EVERY_MS) return;
    seen[site] = now;
    console.warn(`[VRM] ${site} failed:`, (error && error.message) || error);
  }

  _overlayMixamoHumanoid() {
    try {
      if (this.vrm.humanoid) {
        // Switch on: Mixamo already wrote the normalised tracks (retarget
        // uses getNormalizedBoneNode). The single end-of-frame sync copies
        // them. Calling update() here was a mid-frame copy — and if the
        // normalised arms were still identity, it froze a T-pose on the mesh.
        // Off: copy now, as today, so the clip is visible before later code.
        if (!normalizedBonesOn()) {
          this.vrm.humanoid.autoUpdateHumanBones = true;
          if (typeof this.vrm.humanoid.update === "function") {
            this.vrm.humanoid.update();
          }
        }
        if (this.bodyMode === "walk" && this.bones.hips) {
          this.bones.hips.position.copy(this._restHips);
          // Downstream in this same frame: the floor guard, the foot IK and
          // proprioception all read world positions, so the corrected hips
          // have to be propagated now rather than next frame.
          this.bones.hips.updateWorldMatrix(false, true);
        }
      }
    } catch (_e) { this._warnRL("_overlayMixamoHumanoid", _e); }
  }

  /**
   * Standing Mixamo idle/bored: root at natural height, clip owns body.
   * (No applyVrmGait — would overwrite Mixamo.)
   */
  _stepMixamoStanding(dt, ctx, F, look) {
    if (this.bones.hips) this.bones.hips.position.set(0, 0, 0);
    /* Give back whatever root offset the last pose left, instead of dropping it.
     *
     * applyVrmGait does not run on this path, so nothing eases `rootY` and
     * `rootZ` down — they stay frozen at the departing pose's values while
     * this method hard-sets the root to the plain standing position. For
     * `rootY` that was a centimetre and nobody noticed. `rootZ` is ten, and
     * leaving the bow teleported her hips 0.1 m in a single frame: measured
     * 6.0 m/s, which is teleport territory by this repo's own gait metrics,
     * and the pose blend froze at 0.067 because the path had stopped running.
     *
     * Decaying them here and applying them makes the handover continuous, and
     * settles to exactly the same standing position it always did.
     */
    const k = Math.min(1, dt * 8);
    this.gait.rootZ = (this.gait.rootZ || 0) * (1 - k);
    this.gait.rootY = (this.gait.rootY || 0) * (1 - k);
    const rz = this.gait.rootZ;
    this.root.position.set(
      ctx.loco.pos.x + Math.sin(F.yaw) * rz,
      this.footOffsetY + this.gait.rootY + (this.surfaceY || 0),
      ctx.loco.pos.z + Math.cos(F.yaw) * rz
    );
    this.root.rotation.set(0, F.yaw, 0);
    this.root.updateWorldMatrix(true, true);
    this._overlayMixamoHumanoid();
    if (look && (look.yaw || look.pitch)) {
      try {
        const nShare = normalizedBonesOn() ? 0.35 : 0.3;
        const hShare = normalizedBonesOn() ? 0.65 : 0.5;
        this.rig.pose("neck", look.pitch * nShare, 0, look.yaw * nShare);
        this.rig.pose("head", look.pitch * hShare, 0, look.yaw * hShare);
      } catch (_e) { this._warnRL("_stepMixamoStanding.look", _e); }
    }
    const key = this.mixamoLoco?.currentKey || "idle";
    this.label = "mixamo:" + key;
    this._finalize(dt, 0);
  }

  /** Pose-library path: their idle phases, 25 authored poses and transitions. */
  _stepPose(dt, ctx, F, prof) {
    // Raw hips local position must be ZERO here, not the rest offset.
    //
    // Pose mode puts the root AT hip height (footOffsetY + gait.rootY) and
    // expects the hips to land on it; walk mode puts the root near the floor
    // and restores the rest offset. Copying _restHips here applied the offset
    // on top of a root that already contained it, and because the Rig path
    // deliberately skips humanoid.update() (see astra_vrm_gait.mjs: "When Rig
    // drives raw bones, do NOT humanoid.update()"), nothing downstream cleared
    // it. Measured: idle hips at 1.953 m against a root of 0.977 -- exactly
    // double -- with her lowest bone 1.02 m off the floor. She levitated.
    // Walk and lay/sleep looked fine only because walk owns the offset legitimately
    // and lay's large rootPitch rotated most of it out of the vertical.
    if (this.bones.hips) this.bones.hips.position.set(0, 0, 0);
    if (this.vrm.humanoid) {
      try { this.vrm.humanoid.autoUpdateHumanBones = false; } catch (_e) { this._warnRL("_stepPose.autoUpdate", _e); }
    }
    /* `rootZ` shifts her fore/aft in HER OWN frame, not the room's.
     *
     * A pose that moves mass forward needs a counterweight, and in a body
     * whose feet are children of the root the only honest place to put it is
     * the root. Applied along her facing direction so a bow taken facing the
     * far wall is the same bow as one taken facing the door — a world-axis
     * offset would send her sideways at three quarters of the compass.
     *
     * +Z is forward throughout this codebase (see `_fwdFallback`), so a
     * negative `rootZ` sits her hips back over her heels, which is what the
     * counterweight is for.
     */
    const rz = this.gait.rootZ || 0;
    this.root.position.set(
      ctx.loco.pos.x + Math.sin(F.yaw) * rz,
      this.footOffsetY + this.gait.rootY + (this.surfaceY || 0),
      ctx.loco.pos.z + Math.cos(F.yaw) * rz
    );
    this.root.rotation.set(this.gait.rootPitch, F.yaw, 0);
    this.root.updateWorldMatrix(true, true);
    /* The locomotion root stays where LOCOMOTION thinks she is.
     *
     * This is handed to the footstep planner as its world reference, and the
     * counterweight is a posture, not a change of where she is standing.
     * Folding it in here would make her drift across the floor every time she
     * bowed and the planner would chase it. */
    this._locoRoot.set(ctx.loco.pos.x, 0, ctx.loco.pos.z);

    // Pass rig so pose library uses character-space Rig.pose (same as walk).
    // Writing UniVRM eulers to normalised bones broke sit/wave on this VRM.
    this.label = applyVrmGait(this.vrm, this.gait, prof, {
      dt,
      mode: ctx.mode || "room",
      moveIntent: 0,
      root: this._locoRoot,
      yaw: F.yaw,
      floorY: 0.02,
      forcePose: this.forcePose,
      // gait ramps the entry only for poses with a separation seed
      rampPoses: this.constructor.ENTRY_FADE_POSES,
      phaseAdvance: 0,
      suppressFace: true,
      rig: this.rig,
      // Mood/cognitive ride on ctx, NOT on ctx.profile — the idle style needs
      // them and reading profile.mood silently falls back to neutral.
      mood: ctx.mood || null,
      cognitive: ctx.cognitive || (ctx.mood && ctx.mood.cog) || "idle",
      // The nervous system owns the breath and biases the idle. Without this
      // the efferent is a readout nothing acts on.
      efferent: this.nsEnabled ? this.eff : null,
    });
    // Root extras are smoothed inside the gait, so re-read them after.
    this.root.position.y = this.footOffsetY + this.gait.rootY + (this.surfaceY || 0);
    this.root.rotation.x = this.gait.rootPitch;
    this._finalize(dt, 0);
  }

  /**
   * No authored pose may put a limb through the floor.
   *
   * The pose library places the root at a height authored per pose, which is
   * fine for the pose it was authored against but has no relationship to this
   * model's proportions. `sit` measured the left toe 22 cm UNDER the boards.
   * Rather than hand-correct 27 poses against one rig, lift the root by
   * whatever the deepest offender needs. Smoothed, because a per-frame
   * correction applied raw would buzz.
   */
  _groundClamp(dt) {
    const poseId = this.gait && this.gait.poseId;
    const floorSit = poseId === "sit" || poseId === "kneel"
      || poseId === "lay" || poseId === "sleep";
    // Floor poses: only lift for buried FEET. Using hips/knees/head as
    // offenders levitates a correct sit (recording 1104: sit floating).
    const settlingNow = this.gait.poseBlend < 0.995;
    const keys = floorSit
      ? (settlingNow ? GROUND_CLAMP_TRANSIENT : GROUND_CLAMP_FEET_ONLY)
      : GROUND_CLAMP_BONES;
    let deepest = 0;
    for (const k of keys) {
      const b = this.bones[k];
      if (!b) continue;
      b.getWorldPosition(this._gA);
      if (this._gA.y < deepest) deepest = this._gA.y;
    }
    const settling = settlingNow;
    const cap = floorSit
      ? (settling ? GROUND_LIFT_TRANSIENT : 0.03)
      : (settling ? GROUND_LIFT_TRANSIENT : GROUND_LIFT_MAX);
    const want = deepest < -0.005 ? Math.min(-deepest, cap) : 0;
    /* Fast in, slow out. The lift was symmetric at dt*9 -- about fifteen
     * frames to reach its target -- and a transition's dip is over before
     * that: the guard was still on its way up while the limb was already
     * through the floor (measured 2026-08-17). Rising quickly costs
     * nothing (the correction is bounded by `cap` and by the frame's own
     * geometry); falling slowly is what keeps it from buzzing, and that
     * side is unchanged. */
    /* The attack is IMMEDIATE, not merely quick: a floor is a hard
     * constraint, and any lag at all leaves a limb through it for those
     * frames. Release stays slow, which is what actually prevents the
     * buzzing the original comment warned about. */
    const liftRate = want > this._groundLift ? 1 : dt * 9;
    this._groundLift += (want - this._groundLift) * Math.min(1, liftRate);
    if (this._groundLift > 1e-4) {
      this.root.position.y += this._groundLift;
      this.root.updateWorldMatrix(true, true);
    }
    /* The catch, felt. Sustained lift above 2 cm is a limb being held out of
     * the floor by the guard -- the body-side fact of "something jammed".
     * Debounced like the touch tracker so a settling transient is not pain. */
    const lifting = this._groundLift > 0.02;
    if (this._strainOn) {
      this._strainSec += dt;
      if (this._groundLift > this._strainPeak) this._strainPeak = this._groundLift;
      if (!lifting) {
        this._strainOff += 1;
        if (this._strainOff >= 14) {
          this._strainOn = false;
          this._strainEvents.push({
            kind: "strain", what: "floor-catch",
            magnitude: +this._strainPeak.toFixed(3),
            seconds: +this._strainSec.toFixed(2),
          });
          if (this._strainEvents.length > 8) this._strainEvents.shift();
        }
      } else {
        this._strainOff = 0;
      }
    } else if (lifting) {
      this._strainWarm = (this._strainWarm || 0) + 1;
      if (this._strainWarm >= 8) {
        this._strainOn = true;
        this._strainPeak = this._groundLift;
        this._strainSec = this._strainWarm * dt;
        this._strainOff = 0;
      }
    } else {
      this._strainWarm = 0;
    }

    /* ...and the other half: pull her DOWN while she is getting up.
     *
     * Everything above only ever pushes up, and so does _floorGuard, because
     * both were written for the failure where a bone goes under the floor.
     * Rising off the ground is the opposite failure and nothing caught it.
     *
     * `rootY` is lerped from the ground pose's value to the standing pose's on
     * the same schedule as the bones, but the relationship between the two is
     * not linear: mid-blend the legs are half folded and half rotated upright,
     * so the hip height that puts the feet on the floor is nothing like the
     * midpoint of lying and standing. The feet simply ride the root up.
     * Measured sleep -> think: foot Y 0.109 -> 0.395 -> 0.708 -> 0.899, then a
     * snap to 0.098 the frame the blend completed. She levitated across the
     * whole transition and landed at the end.
     *
     * Rather than reshape the interpolation, derive the height from the result:
     * during the rise, drop the root until the lowest foot is back on the
     * floor. That is also what a real get-up does — the feet stay planted and
     * the body comes up over them; they never leave the ground at all.
     *
     * Gated on the rise window only, so held poses and walking are untouched,
     * and smoothed on the same rate as the lift because the comment above is
     * right that a raw per-frame root correction buzzes. */
    /* Pose path only. On the walk path `root.position.y` is the FLOOR, not the
     * hip height — the two conventions are the single biggest source of bugs in
     * this file — so a correction derived from foot height means something
     * different there and gets double-applied against the walk root. Measured
     * sleep -> walk with this ungated: 0.288 m below the floor. */
    /* No blend cutoff. The obvious gate — `poseBlend < 0.98`, matching
     * `risingFromGround` — puts a STEP in root height at the moment it closes:
     * the pose blend drops the feet most of a metre inside its own final 5%
     * (measured sleep -> think: foot Y 0.899 at blend 0.948, 0.098 at 1.0), so
     * the correction is still near its maximum when a 0.98 window would end it.
     * Cutting it there moved the hip 0.55 m in one frame — 33 m/s, five times
     * the 6 m/s the transition matrix calls a teleport.
     *
     * The correction does not need a cutoff, because it self-zeroes: once the
     * feet are on the floor `drop` is 0 by construction and this costs a
     * comparison. Leaving it armed for as long as the previous pose was a
     * ground pose is both cheaper and smoother than any window. */
    /* Latched, not read from `prevPoseId` each frame.
     *
     * `prevPoseId` names only the LAST pose, so asking for a third pose while
     * she is still getting up — sleep -> think -> speak, which is exactly what
     * the 27-pose sweep does — makes it stop naming a ground pose partway
     * through the rise. The correction switched off and left her stranded at
     * whatever height the interrupted rise had reached: measured 0.815 m.
     *
     * The latch clears on its own terms: when the feet are back on the floor,
     * when she deliberately goes to ground again, or when the walk path takes
     * the body (where root Y means something else entirely). */
    if (GROUND_POSES.has(this.gait.prevPoseId) && !GROUND_POSES.has(this.gait.poseId)) {
      this._risingOffGround = true;
    }
    /* Ground -> ground is not a rise: `lay` and `sleep` put the body horizontal
     * and the feet wherever the pose says, so "pull down until a foot reaches
     * the floor" is meaningless there and actively wrong. Measured sit -> lay
     * without this: 0.22 m below the floor, settling at 0.02 against an ankle
     * rest of 0.098. */
    if (GROUND_POSES.has(this.gait.poseId) || this.bodyMode === "walk") {
      this._risingOffGround = false;
    }
    const rising = this._risingOffGround;
    let drop = 0;
    if (rising) {
      const floorY = Math.max(0.01, this.rig.ankleRestY || 0.04);
      let lowest = Infinity;
      for (const k of GROUND_CLAMP_FEET_ONLY) {
        const b = this.bones[k];
        if (!b) continue;
        b.getWorldPosition(this._gB);
        if (this._gB.y < lowest) lowest = this._gB.y;
      }
      if (isFinite(lowest) && lowest > floorY + 0.01) {
        drop = lowest - floorY;
        if (drop > GROUND_RISE_DROP_MAX) {
          drop = GROUND_RISE_DROP_MAX;
          this.riseDropSaturated = (this.riseDropSaturated || 0) + 1;
        }
      } else {
        // Feet are down. The rise is over, whatever the pose ids say.
        this._risingOffGround = false;
      }
    }
    this._groundDrop += (drop - this._groundDrop) * Math.min(1, dt * 9);
    /* Apply the SMALLER of the smoothed value and what this frame actually
     * asks for, so the correction can overshoot neither the floor nor the end
     * of the window.
     *
     * Smoothing alone was wrong in both directions. `drop` is derived from the
     * current frame's geometry and is exact — applying it puts the foot on the
     * floor — so a lagging value under-corrects on the way in, and, far worse,
     * over-corrects on the way out: as the feet came down naturally the
     * smoothed value was still large and kept pulling, and at the end of the
     * rise window `rising` goes false while the lag keeps pulling for another
     * ~15 frames. Measured, that drove her 0.53 m UNDER the floor on every
     * get-up — trading the levitation for a burial.
     *
     * Clamping to `drop` keeps the smoothing where it helps (easing in at the
     * start) and makes it inert exactly where it hurt. */
    /* THE RISE MAY NOT BURY HER.
     *
     * This correction decides how far to pull the root down from the FEET
     * alone -- and mid-rise the feet ride high while the head is still
     * near the floor, so planting the feet drove her head and neck
     * straight through the boards (ordered-pair sweep 2026-08-17:
     * sleep -> think, neck at -0.181 m; a stale-state run reached -0.55).
     * The pull is therefore also bounded by whatever is LOWEST on her:
     * it may close the gap under her feet, never further than the floor
     * under anything else. Hips and hands are excluded for the same reason
     * the floor guard excludes them -- they are legitimately low in a rise
     * out of a sit, and treating them as offenders would stall the whole
     * correction. */
    /* EVERY bone bounds the pull, hips and hands included. Limiting a
     * downward correction can never levitate her -- the levitation lesson
     * belongs to the LIFT path -- so there is no reason to leave any part
     * of her unprotected here. Measured with hips excluded: lay -> walk
     * put them 0.155 m under. */
    let headroom = Infinity;
    for (const k of GROUND_CLAMP_BONES) {
      const b = this.bones[k];
      if (!b) continue;
      b.getWorldPosition(this._gB);
      if (this._gB.y < headroom) headroom = this._gB.y;
    }
    if (isFinite(headroom)) drop = Math.min(drop, Math.max(0, headroom));
    const applied = Math.max(0, Math.min(this._groundDrop, drop));
    if (applied > 1e-4) {
      this.root.position.y -= applied;
      this.root.updateWorldMatrix(true, true);
    }
  }

  /**
   * Observe how far a foot actually travels fore/aft relative to the hips over
   * one gait cycle, and publish it as `measuredStride`. Reset per cycle so a
   * change in stride, pose or cadence is picked up within one stride.
   */
  _trackSweep(F) {
    const hips = this.bones.hips;
    const foot = this.bones.leftFoot;
    if (!hips || !foot) return;
    hips.getWorldPosition(this._swA);
    foot.getWorldPosition(this._swB);
    const fx = Math.sin(F.yaw), fz = Math.cos(F.yaw);
    const along = (this._swB.x - this._swA.x) * fx + (this._swB.z - this._swA.z) * fz;
    if (along < this._sweepMin) this._sweepMin = along;
    if (along > this._sweepMax) this._sweepMax = along;

    // One cycle elapsed?
    const ph = F.phase;
    if (ph < this._sweepPhase) {
      const span = this._sweepMax - this._sweepMin;
      if (isFinite(span) && span > 0.05) {
        // Ease toward it: a single noisy cycle should not yank the cadence.
        this.measuredStride = this.measuredStride > 0
          ? this.measuredStride + (span - this.measuredStride) * 0.35
          : span;
      }
      this._sweepMin = Infinity;
      this._sweepMax = -Infinity;
    }
    this._sweepPhase = ph;
  }

  /**
   * REACH AS A VERB, NOT A POSE.
   *
   * Every arm motion she has ever made was picked from a menu. This is the
   * first task-space command: put THIS hand THERE, where "there" is a point
   * in her own character frame (metres from her hips: +x her right, +y up,
   * +z ahead), the same frame her body schema learns its workspace in.
   *
   * The sensory half already existed and fires by itself: the solve runs
   * through _observedIK, so every frame of the reach reports to _onReach --
   * schema.noteReach learns whether that bin of space is reachable, and a
   * miss becomes a felt reach-miss in proprioception. This function adds
   * only the intent and the answer: the returned promise resolves with
   * {hit, missM} measured at the moment the hold ends, the same 4 cm
   * criterion the schema uses.
   *
   * It joins the frame in _finalize as a POST-PASS over the pose library's
   * arms (the straightenElbow pattern), eased in and out at ~6/s -- today's
   * law: no writer may switch on a body, it may only fade in.
   */
  /**
   * LEAN AS A VERB. Pitch or roll the trunk deliberately and hold it: the
   * missing middle between standing straight and a full pose. Additive over
   * whatever the pose wrote -- hips take a third, spine a third, chest a
   * third, which is roughly how a spine distributes a bend -- eased in and
   * out at the same rate every other voluntary act uses. No grade to return:
   * a lean has no target to miss, so the promise resolves with the angle
   * actually held.
   */
  leanTo(pitch, roll, seconds = 2.5) {
    const px = Math.max(-0.5, Math.min(0.5, Number(pitch) || 0));
    const rz = Math.max(-0.4, Math.min(0.4, Number(roll) || 0));
    if (this._leanCmd && this._leanCmd.resolve) {
      this._leanCmd.resolve({ heldPitch: 0, heldRoll: 0, superseded: true });
    }
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    this._leanCmd = {
      pitch: px, roll: rz, w: 0,
      until: performance.now() / 1000 + Math.max(0.3, Math.min(20, seconds)),
      resolve,
    };
    return promise;
  }

  _applyLean(dt) {
    const cmd = this._leanCmd;
    if (!cmd) return;
    const now = performance.now() / 1000;
    const want = now < cmd.until ? 1 : 0;
    cmd.w += (want - cmd.w) * Math.min(1, dt * 5);
    if (cmd.w > 1e-3) {
      const k = cmd.w / 3;
      for (const bn of ["hips", "spine", "chest"]) {
        const b = this.bones[bn];
        if (!b) continue;
        this._reachQ.setFromEuler(new THREE.Euler(cmd.pitch * k, 0, cmd.roll * k, "XYZ"));
        b.quaternion.multiply(this._reachQ);
        b.updateMatrix();
      }
    }
    if (want === 0 && cmd.w < 0.02) {
      if (cmd.resolve) cmd.resolve({ heldPitch: cmd.pitch, heldRoll: cmd.roll });
      this._leanCmd = null;
    }
  }

  reachTo(side, off, seconds = 2.5) {
    const sd = side === "left" ? "left" : "right";
    const o = {
      x: Math.max(-1.2, Math.min(1.2, Number(off && off.x) || 0)),
      y: Math.max(-0.5, Math.min(1.9, Number(off && off.y) || 0)),
      z: Math.max(-1.2, Math.min(1.2, Number(off && off.z) || 0)),
    };
    if (this._reachCmd && this._reachCmd.resolve) {
      this._reachCmd.resolve({ hit: false, missM: null, superseded: true });
    }
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    this._reachCmd = {
      side: sd,
      off: o,
      /* Elbow pole: out to the side, a little forward and down, so the
       * solve bends like an arm and not like a wing. */
      pole: { x: sd === "right" ? 0.3 : -0.3, y: -0.05, z: 0.3 },
      until: performance.now() / 1000 + Math.max(0.3, Math.min(20, seconds)),
      w: 0,
      result: null,
      resolve,
    };
    return promise;
  }

  _applyReach(dt, walk) {
    const cmd = this._reachCmd;
    if (!cmd) return;
    const now = performance.now() / 1000;
    /* Grade BEFORE the fade is allowed to begin. The first cut graded on the
     * frame after `until`, when the ease-out had already pulled the weight to
     * ~0.9 -- so the measurement blended 10% of an idle arm into the answer
     * and every comfortable reach read ~7 cm short. The solver's own residual
     * is 2.1 cm; that is what she should be graded against. */
    const grading = cmd.result === null && now >= cmd.until && cmd.w > 0.5 && walk < 0.3;
    cmd.gradePending = grading;
    if (grading) cmd.gradeSolve = false;
    /* Walking swings the arms; a reach mid-stride pauses rather than fights.
     * The command keeps its clock either way. */
    const want = (now < cmd.until || grading) && walk < 0.3 ? 1 : 0;
    cmd.w += (want - cmd.w) * Math.min(1, dt * 6);
    if (cmd.w > 1e-3 && this.rig) {
      try {
        const solved = aimHandToCharOffset(this.rig, cmd.side, cmd.off, cmd.pole,
                            grading ? 1 : Math.min(1, cmd.w));
        if (grading) cmd.gradeSolve = solved === true;
      } catch (_e) { /* a reach must never break the frame */ }
    }
    // Grading is deferred until every body guard and final writer has run.
    if (want === 0 && cmd.w < 0.02) {
      if (cmd.resolve) cmd.resolve(cmd.result || { hit: false, missM: null });
      this._reachCmd = null;
    }
  }

  _stepVestibular(dt) {
    if (!dt) return;
    const yr = Math.abs(this._lastYawRate || 0);
    this._vestSpin += (yr - this._vestSpin) * Math.min(1, dt * 4);
    /* Rotation load: charges above ~0.9 rad/s, discharges at rest. Half a
     * turn at pivot speed barely registers; three fast turns in a row do. */
    const charge = Math.max(0, this._vestSpin - 0.9) * 0.5;
    this._vestDizzy = Math.max(0, Math.min(1,
      this._vestDizzy + (charge - 0.12) * dt));
    const y = this.root ? this.root.position.y : 0;
    if (this._vestPrevY != null) {
      const vy = (y - this._vestPrevY) / dt;
      this._vestFallV += ((vy < 0 ? -vy : 0) - this._vestFallV) * Math.min(1, dt * 6);
      if (this._vestFallV > 1.2 && !this._vestFalling) {
        this._vestFalling = true;
        this._vestEvents.push({ kind: "vestibular", what: "dropped",
                                magnitude: +this._vestFallV.toFixed(2) });
        if (this._vestEvents.length > 6) this._vestEvents.shift();
      } else if (this._vestFallV < 0.4) {
        this._vestFalling = false;
      }
    }
    this._vestPrevY = y;
  }

  /** Rotation, sway and falling, as her body currently carries them. */
  vestibularState() {
    const events = this._vestEvents.length
      ? this._vestEvents.splice(0, this._vestEvents.length) : [];
    return {
      spin: +this._vestSpin.toFixed(3),
      dizzy: +this._vestDizzy.toFixed(3),
      events,
    };
  }

  _finalize(dt, walk) {
    this._applyReach(dt, walk);
    this._applyLean(dt);
    this._stepVestibular(dt);
    // ASTRA_ROOM_NORMALIZED_BONES: this runs MID-frame, before L2 / wrist /
    // separation / L2 head. Do not copy here (a copy of identity arms after
    // resetChain is a T-pose). Cloth and springs wait for the one sync at
    // the end of update(). Off: no sync, cloth still runs here, as today.
    if (normalizedBonesOn()) {
      this._deferredClothWalk = walk;
      return;
    }
    this._postSyncCloth(dt, walk);
  }

  /** Hand-clear, springs and soft tissue. Must run on the raw mesh after the
   *  single normalised→raw copy when the switch is on. */
  _postSyncCloth(dt, walk) {
    /* ASTRA_HAND_CLEAR: hands and sleeve cuffs kept outside the skirt (astra_hand_clear.mjs). */
    if (vesselFlags.hand_clear) { try { stepHandClear(this.vrm, dt, this._handClear || (this._handClear = {})); } catch (e) { if (!this._handClearWarned) { this._handClearWarned = 1; console.warn("[hand-clear]", e); } } }
    const yawRate = this._lastYawRate || 0;
    try { pulseSpringsFromGait(this.vrm, this.gait.impact, walk, yawRate); }
    catch (e) { /* springs optional; already warned at setup */ }
    // Expressions are zeroed; lookAt stays off. Springs + soft tissue run on
    // the raw mesh. Everything AstraFace writes to the eyes is already done
    // (and the sync helper restores raw eye locals).
    finalizeVrmFrame(this.vrm, dt, { grounded: !!this.grounded });
    /* ASTRA_SLEEVE_FOLLOW: sleeve springs eased back to the forearm after the solver (astra_hand_clear.mjs). */
    if (vesselFlags.sleeve_follow) { try { stepSleeveFollow(this.vrm, this._sleeveFollow || (this._sleeveFollow = {})); } catch (e) { if (!this._sleeveWarned) { this._sleeveWarned = 1; console.warn("[sleeve-follow]", e); } } }
  }

  /* ANATOMICAL RANGE LIMITS (Jasper, 2026-08-17: "the shoulders still
   * collapse backwards; each joint needs a limited range").
   *
   * Stateless per-frame clamps on local euler components -- deliberately NOT
   * a rate limiter and NOT history-based: both prior limiters corrupted held
   * poses precisely because they kept state (the angular slew limiter, and
   * the reference-before-face.apply() one that made every pose bow).
   *
   * Bounds are MEASURED, not anatomical-textbook: the envelope every library
   * pose, a full walk, and a reach actually use (sweep 2026-08-17: no good
   * state moves a shoulder past ~0.42 rad on any axis), mirrored across
   * sides and widened by 0.15 rad. Every known-good state passes untouched;
   * only excursions beyond honest use -- the backwards fold -- are cut.
   *
   * Extend per bone as evidence arrives. NEVER add head/neck/eyes (AstraFace
   * owns them; a limiter fighting it collapsed head-to-hip 0.506 -> 0.391 m
   * and turned every upright pose into a bow). Leave upper arms free: they
   * are ball joints and the library legitimately authors x = -2.0 overhead.
   */
  /* THE WHOLE SKELETON (Jasper, 2026-08-17: "ALL joints, research real
   * ranges"). Method per bone, all measured on HER rig 2026-08-17:
   *  1. axis ROLES probed empirically (perturb each local axis, watch which
   *     way the chain end moves in her body frame) -- clinical tables speak
   *     flexion/extension, her bones speak local eulers with mirrored signs;
   *  2. clinical ROM (AAOS / Norkin & White) laid onto those axes, centred
   *     on the measured idle neutral, NOT on euler zero -- rest pose is not
   *     anatomical zero (her chest neutral is x -0.335);
   *  3. unioned with the measured envelope of every good state (all 27
   *     library poses, walking with pivots both directions, five reaches,
   *     leans) plus margin, so no honest state is ever touched even where
   *     stylised animation exceeds the textbook (her sit flexes the hip to
   *     156 degrees; walking rolls the foot past anatomical plantarflexion).
   *
   * `null` = axis deliberately unclamped:
   *  - upper arms entirely: ball joints, library-authored overhead (-2.0),
   *    and euler-wrap territory;
   *  - forearm x/z and hand x: twist axes that WRAP -- the measured envelope
   *    spans +-pi because the euler representation flips, not the elbow;
   *    clamping a wrapped component corrupts a legitimate state.
   * The wrap GUARD below skips any bone whose euler sits in a flipped
   * representation this frame (two axes beyond 2.6 rad): canonical states
   * never do that (verified across the full envelope), wrapped ones always
   * do, and a clamp applied to a wrapped euler is wrong on every axis.
   * NEVER add head/neck/eyes: AstraFace owns them.
   */
  /* how far the shoulders draw back and settle down, as fractions of the
   * pelvic tilt: the upper half of the same posture */
  /* how much of the pelvic tilt the trunk gives back: 1.0 leaves the belly
   * tipping forward, too much rocks her onto her heels and shortens her */
  /* Measured on a grid of counter x compensation (2026-08-17), scored on
   * the three things Jasper named: shoulder over ankle, a flat vertical
   * abdomen, and a lifted sternum. 1.35 / 0.6 sits at the knee of the
   * trade-off -- the plumb line within a centimetre of true, the belly
   * within a degree of her own natural standing lean. */
  static STANCE_COUNTER = 1.35;
  /* The ribcage barely arches. A chest is lifted by the SHOULDERS coming
   * back (Jasper, 2026-08-17) -- arching the ribs instead is what pushes a
   * belly forward and rocks the weight onto the heels, which is exactly
   * what the last three measurements kept showing. */
  static STANCE_CHEST_OPEN = 0.20;
  static STANCE_CHEST_COMP = 0.60;
  /* SHE STANDS TALLER. A rigid spine cannot lengthen, so the sternum
   * cannot rise relative to the hips by rotation alone -- every rotation
   * shortens the trunk's vertical run. What a real body does when it lifts
   * its chest is rise, so the root does too. The floor guards run after
   * this and only ever push UP, so added height is safe by construction. */
  /* Back, and very slightly UP -- because "relaxed" is not "drooping".
   * Pulling the clavicles down read as sloped shoulders from the front,
   * which is what Jasper saw: measured, the trapezius line ran 32.4 deg at
   * rest and 40.1 deg with the old depression, sagging 11 mm and narrowing
   * 8 mm. A small negative value squares the line instead (29.8 deg, only
   * 4 mm higher -- level, not shrugged), and retraction itself barely
   * touches the slope, so it stays modest. */
  static STANCE_SHOULDER_BACK = 1.00;
  static STANCE_SHOULDER_DOWN = -0.30;

  static JOINT_LIMITS = {
    /* trunk: per-segment share of spinal flex/ext ~40/25 deg, twist and
     * side-bend ~30 deg (AAOS), around measured neutrals. */
    spine:      { x: [-0.50, 0.80], y: [-0.55, 0.55], z: [-0.55, 0.55] },
    chest:      { x: [-0.75, 0.15], y: [-0.55, 0.55], z: [-0.35, 0.35] },
    chestUpper: { x: [-0.65, 0.20], y: [-0.40, 0.40], z: [-0.30, 0.35] },
    /* clavicles: measured envelope + 0.15 (sweep 2026-08-17). */
    leftShoulder:  { x: [-0.08, 0.58], y: [-0.39, 0.26], z: [-0.70, -0.02] },
    rightShoulder: { x: [-0.08, 0.58], y: [-0.26, 0.39], z: [ 0.02,  0.70] },
    /* elbows: the soft-elbow correction bakes an oblique hinge, so only the
     * dominant flexion axis is bounded, from the measured envelope + 0.25;
     * x/z are wrap-prone twist components. */
    leftForeArm:  { x: null, y: [-1.76, 0.83], z: null },
    rightForeArm: { x: null, y: [-0.82, 1.70], z: null },
    /* wrists: radial/ulnar ~20/30 deg, flex/ext 80/70 deg (AAOS); x is the
     * pronation carry-through and wraps. */
    leftHand:  { x: null, y: [-0.70, 0.70], z: [-1.25, 1.30] },
    rightHand: { x: null, y: [-0.70, 0.70], z: [-1.25, 1.30] },
    /* hips: flexion to her measured sit (156 deg > textbook 120), extension
     * ~20 deg; int/ext rotation 45/45; ab/adduction spans both mirror
     * conventions. */
    leftUpLeg:  { x: [-2.87, 0.25], y: [-0.80, 0.80], z: [-0.85, 0.85] },
    rightUpLeg: { x: [-2.87, 0.25], y: [-0.80, 0.80], z: [-0.85, 0.85] },
    /* knees: hinge. +x is flexion on this rig (probed); a knee bending the
     * OTHER way is the exact corruption this table exists to catch.
     * Hyperextension allowance ~8 deg. The ceiling is 3.80 because the
     * library's kneel LEGITIMATELY folds the tucked shank to 3.70 rad
     * (212 deg -- stylised, hidden by clothing, approved by eye), which is
     * PAST pi: the euler wraps to -2.58 on x alone, y and z stay tiny, so
     * the two-axis guard cannot see it. The "wrap" flag makes this axis
     * CIRCULAR: a reading far below the floor is unwrapped by +2pi first
     * and judged there -- kneel passes untouched, while a genuinely
     * backwards knee (-0.8, which unwraps to 5.5, inside nothing) is still
     * caught at the floor. Measured the hard way: the first A/B sweep
     * teleported kneel's right foot 3.78 m. */
    leftLeg:  { x: [-0.12, 3.80, "wrap"], y: [-0.45, 0.45], z: [-0.60, 0.60] },
    rightLeg: { x: [-0.12, 3.80, "wrap"], y: [-0.45, 0.45], z: [-0.60, 0.60] },
    /* ankles: walking rollover + ground poses measured past textbook
     * plantarflexion (-1.97); envelope + margin rules. */
    leftFoot:  { x: [-2.12, 0.81], y: [-0.66, 0.66], z: [-0.50, 0.50] },
    rightFoot: { x: [-2.12, 0.81], y: [-0.66, 0.66], z: [-0.50, 0.50] },
    /* toes: MTP flex/ext; the other axes barely exist on a toe. */
    leftToe:  { x: [-0.75, 0.85], y: [-0.20, 0.20], z: [-0.20, 0.20] },
    rightToe: { x: [-0.75, 0.85], y: [-0.20, 0.20], z: [-0.20, 0.20] },
  };

  /* EVERY FINGER JOINT (Jasper, 2026-08-17: "digits only have around 90
   * degrees of forward motion... no backward movement"). Ranges are the
   * measured envelope of every hand shape and pose transition, shaped by
   * anatomy on the side anatomy forbids: the curl axes keep their full
   * authored forward range (the fist deliberately overshoots to ~140 deg
   * because the glove mesh under-reads flex) but backward motion is capped
   * at ~15 deg hyperextension at the knuckle and ~5 deg at the finger
   * joints -- the half-range Jasper described. Thumbs are saddle joints and
   * keep their measured opposition envelope. Left hands curl negative,
   * right hands positive (mirrored rig). */
  static FINGER_LIMITS = {
    leftIndexProximal: { x: [-1.90, 0.17], y: [-0.25, 0.25], z: [-1.81, 0.14] },
    leftIndexIntermediate: { x: [-2.30, 0.09], y: [-0.25, 0.29], z: [-2.19, 0.09] },
    leftIndexDistal: { x: [-1.95, 0.09], y: [-0.25, 0.25], z: [-1.86, 0.09] },
    leftMiddleProximal: { x: [-1.95, 0.18], y: [-0.25, 0.34], z: [-1.86, 0.14] },
    leftMiddleIntermediate: { x: [-2.60, 0.09], y: [-0.25, 0.29], z: [-2.09, 0.09] },
    leftMiddleDistal: { x: [-2.25, 0.09], y: [-0.25, 0.27], z: [-1.76, 0.09] },
    leftRingProximal: { x: [-1.95, 0.22], y: [-0.25, 0.36], z: [-1.86, 0.14] },
    leftRingIntermediate: { x: [-2.60, 0.09], y: [-0.25, 0.30], z: [-2.09, 0.09] },
    leftRingDistal: { x: [-2.25, 0.09], y: [-0.25, 0.29], z: [-1.76, 0.09] },
    leftLittleProximal: { x: [-1.90, 0.19], y: [-0.15, 0.36], z: [-1.81, 0.14] },
    leftLittleIntermediate: { x: [-2.50, 0.09], y: [-0.25, 0.29], z: [-2.00, 0.09] },
    leftLittleDistal: { x: [-2.15, 0.09], y: [-0.25, 0.27], z: [-1.66, 0.09] },
    leftThumbMetacarpal: { x: [-2.05, 1.98], y: [-0.40, 0.95], z: [-1.13, 0.95] },
    leftThumbProximal: { x: [-1.75, 0.93], y: [-0.51, 0.44], z: [-1.67, 0.17] },
    leftThumbDistal: { x: [-1.60, 0.66], y: [-0.22, 1.08], z: [-1.53, 0.83] },
    rightIndexProximal: { x: [-0.15, 1.90], y: [-0.48, 0.25], z: [-0.63, 1.81] },
    rightIndexIntermediate: { x: [-0.09, 2.30], y: [-0.26, 0.25], z: [-0.09, 2.19] },
    rightIndexDistal: { x: [-0.09, 1.95], y: [-0.25, 0.25], z: [-0.09, 1.86] },
    rightMiddleProximal: { x: [-0.19, 1.95], y: [-0.35, 0.19], z: [-0.71, 1.86] },
    rightMiddleIntermediate: { x: [-0.09, 2.60], y: [-0.25, 0.25], z: [-0.09, 2.09] },
    rightMiddleDistal: { x: [-0.09, 2.25], y: [-0.25, 0.25], z: [-0.09, 1.76] },
    rightRingProximal: { x: [-0.17, 1.95], y: [-0.30, 0.22], z: [-0.54, 1.86] },
    rightRingIntermediate: { x: [-0.09, 2.60], y: [-0.25, 0.25], z: [-0.09, 2.09] },
    rightRingDistal: { x: [-0.09, 2.25], y: [-0.25, 0.25], z: [-0.09, 1.76] },
    rightLittleProximal: { x: [-0.22, 1.90], y: [-0.26, 0.28], z: [-0.61, 1.81] },
    rightLittleIntermediate: { x: [-0.09, 2.50], y: [-0.25, 0.25], z: [-0.09, 2.00] },
    rightLittleDistal: { x: [-0.09, 2.15], y: [-0.25, 0.25], z: [-0.09, 1.66] },
    rightThumbMetacarpal: { x: [-0.10, 2.05], y: [-0.95, 0.28], z: [-1.08, 1.39] },
    rightThumbProximal: { x: [-0.17, 1.75], y: [-0.20, 0.41], z: [-0.17, 1.67] },
    rightThumbDistal: { x: [-0.18, 1.60], y: [-0.52, 0.29], z: [-0.57, 1.53] },
  };

  /* BALL JOINTS get min/max on all three rotational DoF the wrap-proof way:
   * swing/twist. Euler min/max is meaningless on an arm (the representation
   * wraps, measured), so the bone's rotation is decomposed into TWIST about
   * its own long axis (roll, a signed [min,max]) and SWING away from bind
   * (pitch/yaw, a cone with a separate maximum per direction quadrant).
   * Numbers are the measured envelope of every good state -- all 27 poses,
   * walking with pivots, four reaches -- plus ~15 deg margin (sweep
   * 2026-08-17, swing quadrants keyed by the sign of the local y/z swing
   * components). Hands are NOT here: their twist measured wrap-ambiguous
   * (lives near +-180), and the wrist euler rows already bound their fold.
   */
  static BALL_STEP_RAD = 0.12;   // ~7 deg per frame: the most a ball-joint clamp may move a bone in one frame
  static BALL_LIMITS = {
    /* Shoulders (glenohumeral): TWIST (roll) as a signed range, SWING
     * (pitch/yaw) as a cone with one maximum per direction quadrant.
     *
     * Three lessons are baked into these numbers, each paid for with a
     * failed verification run:
     *  1. the envelope must be measured by THE SAME decomposition that
     *     judges it (a sign-convention mismatch fired 322 clamps on good
     *     states);
     *  2. the envelope must include TRANSITIONS -- pose blends legitimately
     *     swing the arms through arcs no settled pose uses (the settled
     *     table fired 316 times purely mid-blend);
     *  3. forearms are NOT here at all: their transition arcs sweep close
     *     to the whole sphere (twist to the wrap, swing to 168 deg), so a
     *     swing/twist bound tight enough to mean anything fights her own
     *     motion. Elbows stay protected by their euler hinge rows above.
     * Transition-inclusive envelope + ~12 deg margin, sweep 2026-08-17. */
    leftArm:  { axis: [1, 0, 0], twist: [-2.76, 0.89],
                quad: { nn: 2.13, np: 2.79, pn: 1.54, pp: 2.15 } },
    rightArm: { axis: [-1, 0, 0], twist: [-1.29, 3.05],
                quad: { nn: 2.16, np: 1.57, pn: 3.05, pp: 2.18 } },
    /* Wrists DO NOT rotate (Jasper, 2026-08-17, watching one spin): axial
     * rotation of the hand is pronation and belongs to the FOREARM. The
     * radiocarpal joint is an ellipsoid -- flex/extend and deviate only --
     * so hand roll gets +-17 deg of joint play and nothing more. Swing is
     * left to the wrist euler rows (quad: null skips the cone). This is the
     * backstop for the class of bug found the same day: an accumulating
     * writer integrated wrist rotation forever; the writer is fixed in
     * astra_hand_kinematics.mjs, and this clamp makes the whole class
     * impossible to see. */
    /* Bounds are wider than "wrists do not rotate" suggests because euler
     * flexion and deviation COMPOSE into apparent twist under this
     * decomposition -- measured up to 70 deg induced on the right hand in
     * ordinary poses with zero real axial rotation. Envelope + margin: the
     * wall still stands far below a spin. */
    leftHand:  { axis: [-1, 0, 0], twist: [-0.88, 0.93], quad: null },
    rightHand: { axis: [-1, 0, 0], twist: [-0.60, 1.42], quad: null },
    /* Forearm roll IS where pronation/supination lives, and its transition
     * arcs legitimately sweep wide -- so the bound is a spin-catcher only:
     * anything approaching a full turn pins at +-170 deg instead of
     * rotating endlessly. */
    leftForeArm:  { axis: [1, 0, 0], twist: [-2.97, 2.97], quad: null },
    rightForeArm: { axis: [-1, 0, 0], twist: [-2.97, 2.97], quad: null },
  };

  _applyJointLimits() {
    // ASTRA_ROOM_NORMALIZED_BONES: these clamps were measured as local eulers
    // on the raw VRoid rest (chest idle ~ -0.335, etc.). The pose Rig now
    // writes normalised bones (identity rest), so the same windows bend a
    // walk and a head-pat shy off. Off: unchanged, limits still run.
    if (normalizedBonesOn()) return;
    const bones = this.rig && this.rig.bones;
    if (!bones) return;
    for (const name of Object.keys(this.constructor.JOINT_LIMITS)) {
      const b = bones[name];
      if (!b) continue;
      const e = b.rotation;
      /* Wrap guard: a flipped euler representation reads two axes near +-pi
       * and reflects the third -- every component is untrustworthy, so the
       * bone is left alone for this frame. */
      let far = 0;
      if (Math.abs(e.x) > 2.6) far++;
      if (Math.abs(e.y) > 2.6) far++;
      if (Math.abs(e.z) > 2.6) far++;
      if (far >= 2) continue;
      const lim = this.constructor.JOINT_LIMITS[name];
      let hit = false;
      for (const ax of ["x", "y", "z"]) {
        const r = lim[ax];
        if (!r) continue;
        let val = e[ax];
        if (r[2] === "wrap" && val < r[0] - 0.3
            && val + 2 * Math.PI <= r[1] + 0.3) {
          val += 2 * Math.PI;    // a hinge past pi, not a backwards joint
        }
        if (val < r[0]) val = r[0];
        else if (val > r[1]) val = r[1];
        if (val > Math.PI) val -= 2 * Math.PI;   // write back canonical
        if (val !== e[ax]) { e[ax] = val; hit = true; }
      }
      if (hit) b.updateMatrix();
    }
    this._applyBallLimits();
    this._applyFingerLimits();
  }

  /* ASTRA_HOLD_YIELD_REHOLD (Wren, 16 Nov 2026; Astra's preference, 16:35 GMT, and her 17:08 tweak):
   * a named hold is applied after the pose writers so idle/gait cannot spring the limb back, then
   * separation, joint limits and the floor guards may still move it. Once that push has settled,
   * the new pose becomes the hold (or the reflex layer lets it go if that place is not stable). */
  static HOLD_BONES = {
    "left arm": ["leftShoulder", "leftArm", "leftForeArm", "leftHand"],
    "right arm": ["rightShoulder", "rightArm", "rightForeArm", "rightHand"],
    "left leg": ["leftUpLeg", "leftLeg", "leftFoot", "leftToe"],
    "right leg": ["rightUpLeg", "rightLeg", "rightFoot", "rightToe"],
    head: ["neck", "head"],
    trunk: ["spine", "chest", "chestUpper"],
  };
  static HOLD_YIELD_RAD = 3 * Math.PI / 180;
  static HOLD_SETTLE_RAD = 1 * Math.PI / 180;
  static HOLD_SETTLE_S = 0.2;

  syncLimbHolds(limbs) {
    if (!this._limbHolds) this._limbHolds = new Map();
    if (!this._holdYields) this._holdYields = [];
    if (!vesselFlags.hold_yield_rehold) { this._limbHolds.clear(); return; }
    const want = new Set(limbs || []);
    for (const l of Array.from(this._limbHolds.keys())) if (!want.has(l)) this._limbHolds.delete(l);
    for (const l of want) {
      if (!this._limbHolds.has(l)) this._limbHolds.set(l, { bones: this._captureLimb(l), yielding: false, stillS: 0, maxDeg: 0 });
    }
  }

  _captureLimb(limb) {
    const out = {};
    const bones = this.rig && this.rig.bones;
    if (!bones) return out;
    for (const n of (this.constructor.HOLD_BONES[limb] || [])) {
      const b = bones[n];
      if (b && b.quaternion) out[n] = b.quaternion.clone();
    }
    return out;
  }

  applyLimbHolds(which) {
    if (!vesselFlags.hold_yield_rehold || !this._limbHolds || !this._limbHolds.size) return;
    const bones = this.rig && this.rig.bones;
    if (!bones) return;
    const set = which ? new Set(which) : null;
    for (const [limb, h] of this._limbHolds) {
      if (set && !set.has(limb)) continue;
      if (!h.bones || !Object.keys(h.bones).length) { h.bones = this._captureLimb(limb); continue; }
      let first = null;
      for (const n of (this.constructor.HOLD_BONES[limb] || [])) {
        const b = bones[n], q = h.bones[n];
        if (!b || !q) continue;
        b.quaternion.copy(q);
        b.updateMatrix();
        if (!first) first = b;
      }
      if (first && first.updateWorldMatrix) first.updateWorldMatrix(false, true);
    }
  }

  settleLimbHolds(dt) {
    if (!vesselFlags.hold_yield_rehold || !this._limbHolds || !this._limbHolds.size) return;
    const bones = this.rig && this.rig.bones;
    if (!bones) return;
    const dtS = dt == null ? 1 / 60 : dt;
    const Y = this.constructor.HOLD_YIELD_RAD, S = this.constructor.HOLD_SETTLE_RAD, T = this.constructor.HOLD_SETTLE_S;
    if (!this._holdYields) this._holdYields = [];
    for (const [limb, h] of this._limbHolds) {
      let maxAng = 0;
      const next = {};
      for (const n of (this.constructor.HOLD_BONES[limb] || [])) {
        const b = bones[n];
        if (!b || !b.quaternion) continue;
        next[n] = b.quaternion.clone();
        const q = h.bones && h.bones[n];
        if (!q) { maxAng = Math.max(maxAng, Y + 0.01); continue; }
        const ang = typeof b.quaternion.angleTo === "function" ? b.quaternion.angleTo(q) : 0;
        if (ang > maxAng) maxAng = ang;
      }
      if (maxAng > Y) {
        h.yielding = true;
        h.stillS = 0;
        h.maxDeg = Math.max(h.maxDeg || 0, maxAng * 180 / Math.PI);
        h.bones = next;
      } else if (h.yielding) {
        if (maxAng > S) {
          h.stillS = 0;
          h.bones = next;
          h.maxDeg = Math.max(h.maxDeg || 0, maxAng * 180 / Math.PI);
        } else {
          h.stillS += dtS;
          if (h.stillS >= T) {
            h.bones = next;
            this._holdYields.push({ limb, deg: +(h.maxDeg || (maxAng * 180 / Math.PI)).toFixed(1) });
            h.yielding = false; h.stillS = 0; h.maxDeg = 0;
          }
        }
      }
    }
  }

  drainHoldYields() {
    const out = this._holdYields || [];
    this._holdYields = [];
    return out;
  }

  /* SKIN NEVER PASSES THROUGH SKIN (Jasper, 2026-08-17: "they never touch
   * -- in real life there is the smallest gap between the two surfaces at
   * all times; that is why we use pressure and deformation for touch").
   *
   * The rule, in his physics: two surfaces may press flesh-deep into each
   * other -- that is what the deformation and felt-touch systems render and
   * report -- but NEVER deeper. Enforcement starts where the combined
   * compression would exceed what flesh can give (compressCap of the summed
   * radii beyond the calibrated bind-pose overlap), and resolves by easing
   * the more mobile limb's root joint away in small per-frame steps -- the
   * two-writer law: nothing snaps, corrections converge over frames and
   * anatomy (_applyJointLimits, which runs after) keeps the last word.
   *
   * Pairs are MEASURED, not assumed: the fold pairs (thigh-into-seat when
   * she sits, calf-under-thigh when she kneels) legitimately co-locate
   * their capsules because flesh folds, and enforcing separation there
   * would lift her out of her own sit -- they stay exempt, still felt
   * through deformation. The enforced set is the family the eye catches
   * clipping: arms through each other, arms through the chest, hands and
   * forearms through the thighs, thigh through thigh.
   */
  /* ENTRY FADE (2026-09-09). Poses whose entry the gait module cross-fades
   * from the previous pose instead of writing the target in one frame.
   *
   * A first version SEEDED the separation solver with shy's measured
   * equilibrium and froze it for the pose, which made the landing
   * deterministic -- and permanent-clipping. Measured with the solver's own
   * capsules: the left upper arm sat 24.6 mm inside the right bust capsule
   * (the unmodified pose: 23.8 mm; its runaway guard caps the correction at
   * ~34.5 deg before it can clear). Jasper's rule is that outlines are
   * sovereign: they may squash, never intersect. A frozen seed cannot obey
   * that, so it is gone; the recipe must be non-clipping on its own and the
   * solver runs live. The fade is what fixes the one-frame arrival. */
  static ENTRY_FADE_POSES = new Set(["shy", "guard", "highFive", "fistBump", "curious", "lookLeft"]);
  static SEPARATION = {
    gap: 0.004,
    compressCap: 0.55,
    /* THE BREAST IS TISSUE; THE WALL BEHIND IT IS NOT (2026-09-09). For a
     * pair with a bust capsule the allowance is `bustSink` of the BREAST's
     * radius, not compressCap of the summed radii: that cap let an arm sink
     * to within 5 mm of the bust axis -- measured on the skinned mesh,
     * 45-53 mm of arm inside the breast outline at shy's hold while this
     * solver read 0-3 mm. The arm may now sink half a breast; the surface
     * pass (astra_soft_tissue bustTissue) dents the outline around it. */
    /* 0.75, not 0.5: these radii are CLOTH-INCLUSIVE medians -- an 8.7 cm
     * blob for a breast whose skin is 7 cm out, a 6.9 cm arm for a 5.5-6 cm
     * sleeve -- so three quarters of the blob is about 4 cm of real breast,
     * which is what a forearm resting on one takes. */
    bustSink: 0.75,
    /* ARM ON ARM is sleeve on sleeve (2026-09-09): compressCap 0.55 of two
     * forearms is 7.5 cm of permitted overlap, and shy's crossed forearms
     * read 2 mm here with 27-30 mm of one inside the other on the mesh.
     * Cloth over muscle gives about a centimetre. */
    armCap: 0.12,
    /* A DOME AND A WRIST (2026-09-09). The bust capsule runs 2 cm past the
     * tip bone at full radius; the real breast tapers to a dome there, so
     * the rigid core stops `bustTipCut` short of the capsule's end. The
     * forearm capsule is one radius to the wrist; a real forearm is ~3.5 cm
     * there, so its radius tapers to `wristRadius` and a pair is judged
     * with the radii at the contact. Measured frozen: a forearm 7-9 cm in
     * front of the tips read 20-25 mm of excess; clasped hands read 68 mm
     * of forearm-on-forearm. Neither is a clip. */
    bustTipCut: 0.035,
    wristRadius: 0.035,
    torsoCap: 0.3,        // a belly gives, a little
    relaxRate: 0.6,       // per second: a correction still in contact relaxes toward the least that keeps the pair clear
    handCap: 0.7,         // a hand is flat: its 4 cm capsule is a hand's WIDTH; stacked palms sit ~2.5 cm axis to axis
    /* solver-only capsules, world metres in the named bone's frame: the
     * front of the torso, belly to under-bust, measured on the mesh at idle
     * (chest-local front z 0.01 at y -0.35 rising to 0.12 at y -0.15) */
    extra: [
      { key: "torso-front", bone: "J_Bip_C_Chest", p0: [0, -0.20, 0.03], p1: [0, -0.02, 0.09], radius: 0.04 },
      { key: "torso-upper", bone: "J_Bip_C_UpperChest", p0: [0, -0.06, 0.04], p1: [0, 0.08, 0.10], radius: 0.06 },
      /* THE SKIRT AT THE HIPS (2026-09-12): the hands hung 1-2 cm inside the
       * skirt's sides at idle and swung through it walking; there was no
       * capsule for the skirt at all. Measured on the skirt mesh at idle in
       * the hips frame: half-width 0.173 m, half-depth 0.139 m at hand
       * height, centre 1.5 cm forward. A capsule across the hips with the
       * skirt's depth as its radius; `cap` is its own overlap allowance
       * (fabric over a hip gives a centimetre, not 70% of a hand). */
      { key: "skirt-hips", bone: "J_Bip_C_Hips", p0: [-0.034, -0.03, 0.015], p1: [0.034, -0.03, 0.015], radius: 0.139, cap: 0.06 },
    ],
    maxStepRad: 0.035,
    maxCorrW: 0.8776,   // cos(1.0 rad / 2): a correction may reach ~57 deg before the guard pulls
    /* entries marked g:1 stand down in GROUND poses: a lying body drapes
     * its forearm onto its own thigh and a sitting one folds leg to leg --
     * legitimate flesh-press the fold exemption already covers, and a
     * correction there fights the floor guard over the same limb. */
    pairs: [
      ["uparm-L", "uparm-R"], ["loarm-L", "loarm-R"],
      ["uparm-L", "loarm-R"], ["uparm-R", "loarm-L"],
      ["bust-L", "uparm-L"], ["bust-L", "uparm-R"],
      ["bust-L", "loarm-L"], ["bust-L", "loarm-R"],
      ["bust-R", "uparm-L"], ["bust-R", "uparm-R"],
      ["bust-R", "loarm-L"], ["bust-R", "loarm-R"],
      /* the hand (2026-09-09): a clasped hand sank into the inner breast
       * with no capsule to stop it; the tissue pass dug a 68 mm pit around
       * eight vertices. The hand presser is a capsule along the hand now. */
      ["bust-L", "hand-L"], ["bust-L", "hand-R"],
      ["bust-R", "hand-L"], ["bust-R", "hand-R"],
      /* the torso (2026-09-09): there was none, and a clasped hand went
       * through the belly. A solver-only capsule down the front, see
       * `extra` below. */
      ["torso-front", "loarm-L"], ["torso-front", "loarm-R"],
      ["torso-front", "hand-L"], ["torso-front", "hand-R"],
      ["torso-upper", "loarm-L"], ["torso-upper", "loarm-R"],
      ["torso-upper", "hand-L"], ["torso-upper", "hand-R"],
      /* clasped hands: one lay 21 mm inside the other, measured, with no
       * pair to say otherwise */
      ["hand-L", "hand-R"], ["hand-L", "loarm-R"], ["hand-R", "loarm-L"],
      ["skirt-hips", "hand-L"], ["skirt-hips", "hand-R"],
      ["upleg-L", "upleg-R", 1], ["loleg-L", "loleg-R", 1],
      ["loarm-L", "upleg-L", 1], ["loarm-L", "upleg-R", 1],
      ["loarm-R", "upleg-L", 1], ["loarm-R", "upleg-R", 1],
    ],
    /* which joint steers each capsule out of a collision; bust has none --
     * the chest anchors, the limb yields. */
    ctrl: {
      "uparm-L": "leftArm", "uparm-R": "rightArm",
      "loarm-L": "leftArm", "loarm-R": "rightArm",
      "hand-L": "leftArm", "hand-R": "rightArm",
      "upleg-L": "leftUpLeg", "upleg-R": "rightUpLeg",
      "loleg-L": "leftUpLeg", "loleg-R": "rightUpLeg",
    },
  };

  _applySeparation(dt) {
    const st = (typeof window !== "undefined") && window.__astraSoftTissue;
    if (!st || !st.regions || !st.restPen) return;
    const S = this.constructor.SEPARATION;
    if (!this._sepRegions || this._sepRegions._n !== st.all.length) {
      this._sepRegions = { _n: st.all.length };
      for (const r of st.all) this._sepRegions[r.key] = r;   // regions AND pressers: the hands live in the latter
      const sc = (this.vrm && this.vrm.scene && this.vrm.scene.scale.x) || 1;
      for (const x of (S.extra || [])) {
        const bone = this.vrm.scene.getObjectByName(x.bone);
        if (!bone) continue;
        this._sepRegions[x.key] = {
          key: x.key, bone, radius: x.radius, extra: true, cap: x.cap,
          p0: new THREE.Vector3(x.p0[0] / sc, x.p0[1] / sc, x.p0[2] / sc),
          p1: new THREE.Vector3(x.p1[0] / sc, x.p1[1] / sc, x.p1[2] / sc),
        };
      }
    }
    /* Pose writers are ABSOLUTE: they re-assert the crossing pose every
     * frame, so a per-frame nudge can never win (measured: 47 mm of excess
     * survived 2830 nudges). The correction is therefore a PERSISTENT
     * offset per joint -- the reach post-pass pattern -- applied on top of
     * whatever the pose wrote this frame, grown while skin exceeds
     * flesh-depth, decayed to nothing when clear so the pose reclaims its
     * exact authored shape. */
    if (!this._sepCorr) this._sepCorr = {};
    const grow = S.maxStepRad * Math.min(2, dt * 60);
    const decay = Math.min(1, dt * 3);
    // 1: apply the standing corrections after this frame's pose writes
    for (const [name, corr] of Object.entries(this._sepCorr)) {
      const joint = this.rig.bones[name];
      if (!joint || corr.w > 0.99999) continue;
      joint.quaternion.premultiply(corr).normalize();
      joint.updateMatrix();
      joint.updateWorldMatrix(false, true);
    }
    // 2: measure what remains and grow / decay each joint's correction
    const wanted = {};
    const poseId = this.gait && this.gait.poseId;
    const grounded = poseId === "sit" || poseId === "kneel"
      || poseId === "lay" || poseId === "sleep";
    for (const [ka, kb, gExempt] of S.pairs) {
      if (grounded && gExempt) continue;
      const a = this._sepRegions[ka], b = this._sepRegions[kb];
      if (!a || !b || !a.p0 || !b.p0) continue;
      sepCapsule(a, _sepP0, _sepP1);
      sepCapsule(b, _sepP2, _sepP3);
      if (a.spring) sepTrimTip(_sepP0, _sepP1, S.bustTipCut);
      if (b.spring) sepTrimTip(_sepP2, _sepP3, S.bustTipCut);
      closestSegSeg(_sepP0, _sepP1, _sepP2, _sepP3, _sepA, _sepB);
      const d = _sepA.distanceTo(_sepB);
      const rest = st.restPen.get(ka + "|" + kb)
        || st.restPen.get(kb + "|" + ka) || 0;
      const sumR = sepRadiusAt(a, _sepA, _sepP0, _sepP1, S) + sepRadiusAt(b, _sepB, _sepP2, _sepP3, S);
      const bustR = a.spring ? a.radius : (b.spring ? b.radius : 0);
      const armOnArm = /arm/.test(ka) && /arm/.test(kb);
      const torso = a.extra || b.extra;
      const hand = /^hand/.test(ka) || /^hand/.test(kb);
      const capX = (a.extra && a.cap != null) ? a.cap : ((b.extra && b.cap != null) ? b.cap : null);
      const handOnBody = !!(vesselFlags.eye_hand_fix && hand && (bustR > 0 || torso));
      const minD = handOnBody
        ? sumR - rest - 0.12 * (bustR || sumR) + S.gap
        : (bustR > 0
        ? sumR - rest - S.bustSink * bustR + S.gap
        : sumR - rest - (capX != null ? capX : (torso ? S.torsoCap : (hand ? S.handCap : (armOnArm ? S.armCap : S.compressCap)))) * sumR + S.gap);
      const excess = minD - d;
      if (excess <= 0.001) continue;
      _sepDir.copy(_sepB).sub(_sepA);
      if (_sepDir.lengthSq() < 1e-10) continue;
      _sepDir.normalize();
      for (const [region, sign, contact] of [[a, -1, _sepA], [b, 1, _sepB]]) {
        const jointName = S.ctrl[region.key];
        if (!jointName) continue;
        const joint = this.rig.bones[jointName];
        if (!joint) continue;
        joint.getWorldPosition(_sepArm);
        _sepArm.subVectors(contact, _sepArm);
        const lever = _sepArm.length();
        if (lever < 0.05) continue;
        const angle = Math.min(grow, (excess * 0.5) / lever);
        _sepAxis.crossVectors(_sepArm, _sepDir);
        if (_sepAxis.lengthSq() < 1e-10) continue;
        _sepAxis.normalize();
        const parent = joint.parent;
        if (parent) {
          parent.updateWorldMatrix(true, false);
          _sepQ.setFromRotationMatrix(parent.matrixWorld).invert();
          _sepAxis.applyQuaternion(_sepQ);
        }
        _sepQ.setFromAxisAngle(_sepAxis, angle * sign);
        let corr = this._sepCorr[jointName];
        if (!corr) corr = this._sepCorr[jointName] = new THREE.Quaternion();
        corr.premultiply(_sepQ);
        /* runaway guard, now a named cap (SEPARATION.maxCorrW). It used to sit at
         * w < 0.955 (~0.6 rad / 34.5 deg), which is exactly where shy's arms
         * were pinned with the left upper arm still 24 mm inside the right
         * bust capsule -- a cap that permits permanent interpenetration is a
         * rule violation, not a safety. Outlines are sovereign: they may
         * squash, never intersect. The cap stays only as runaway insurance. */
        if (corr.w < S.maxCorrW) corr.slerp(_SEP_IDENT, 0.05);
        wanted[jointName] = true;
        this._sepHits = (this._sepHits || 0) + 1;
      }
    }
    // 3: corrections for joints with no remaining contact fade home; a joint
    // still in contact relaxes SLOWLY too (2026-09-10), so the correction
    // settles at the smallest angle that keeps the pair clear instead of
    // latching the entry's transient: curious held 40 deg on the right arm
    // over a 2 mm residual, its hand pushed to the hip, because a
    // correction only ever grew while anything touched.
    const relax = Math.min(1, dt * S.relaxRate);
    for (const [name, corr] of Object.entries(this._sepCorr)) {
      corr.slerp(_SEP_IDENT, wanted[name] ? relax : decay);
    }
  }

  /* HER STANCE (Jasper, 2026-08-17: "the small of back is straight, the
   * posture is all wrong").
   *
   * No amount of sculpting fixes this, and I spent several rounds proving
   * it: her authored skeleton stands with a FLAT lumbar and a neutral
   * pelvis, so volume added behind reads as a ball stuck on a plank
   * instead of the S-curve every reference has. The curve is a POSTURE,
   * not a shape -- the pelvis tips forward (anterior tilt), the lumbar
   * extends to carry the torso back over the hips, and the seat lifts as
   * a consequence.
   *
   * Applied as an additive bias on top of whatever the pose wrote, in the
   * same post-pass slot the reach and lean corrections use, and rolled off
   * in ground poses where a tilted pelvis is meaningless. The counter-
   * rotation through spine and chest is what keeps her torso upright:
   * without it she simply leans forward. */
  _applyStance() {
    const b = this.rig && this.rig.bones;
    if (!b || !b.hips) return;
    /* IDEMPOTENT, NOT ACCUMULATING.
     *
     * Every write here used to be a bare `+=` onto whatever the pose left
     * behind -- and the pose library does not author the CLAVICLES every
     * frame, so those two writes integrated forever. Measured 2026-08-17:
     * both shoulder eulers sat pinned against their joint limits at every
     * stance value including zero, which is why an arm ended up over her
     * head. The same failure as the wrist that span for a day.
     *
     * So the stance now remembers exactly what it added last frame and
     * removes that before adding this frame's -- the write is the same
     * whether the pose rewrote the bone or not, and stance(0) is truly
     * nothing at all.
     */
    if (!this._stanceAdd) this._stanceAdd = {};
    const prev = this._stanceAdd;
    const add = {};
    const put = (name, x, y, z) => {
      const bone = b[name];
      if (!bone) return;
      const p0 = prev[name];
      if (p0) {
        bone.rotation.x -= p0.x; bone.rotation.y -= p0.y; bone.rotation.z -= p0.z;
      }
      if (x || y || z) {
        bone.rotation.x += x; bone.rotation.y += y; bone.rotation.z += z;
        add[name] = { x, y, z };
      }
      bone.updateMatrix();
    };

    const poseId = this.gait && this.gait.poseId;
    const grounded = poseId === "sit" || poseId === "kneel" || poseId === "lay"
      || poseId === "sleep" || poseId === "bow" || poseId === "slump";
    const blend = this.gait && this.gait.poseBlend != null
      ? Math.max(0, Math.min(1, this.gait.poseBlend)) : 1;
    const a = grounded ? 0 : STANCE_TILT * blend;

    const K = this.constructor.STANCE_COUNTER;
    const op = a * this.constructor.STANCE_CHEST_OPEN;
    const cmp = op * this.constructor.STANCE_CHEST_COMP;
    const rt = a * this.constructor.STANCE_SHOULDER_BACK;
    const dp = a * this.constructor.STANCE_SHOULDER_DOWN;

    /* ONE POSTURE, read as a whole (Jasper, 2026-08-17):
     *  - the pelvis tips forward, which is where the curve in her back and
     *    the lift of her seat both come from;
     *  - the trunk gives that tilt back so her ABDOMEN runs straight and
     *    vertical -- the curve belongs in the back, never in the belly;
     *  - the hip joints give it back too, so her legs stay under her and
     *    shoulder, hip and ankle keep their line;
     *  - her shoulders draw back and RELAX down, and that -- not an
     *    inflated ribcage -- is what lifts her chest;
     *  - the pelvis pays the small balance debt the opening leaves.
     */
    put("hips", a - cmp, 0, 0);
    put("spine", -a * K * 0.55, 0, 0);
    put("chest", -a * K * 0.30 - op * 0.60, 0, 0);
    put("chestUpper", -a * K * 0.15 - op * 0.40, 0, 0);
    put("leftUpLeg", -a + cmp, 0, 0);
    put("rightUpLeg", -a + cmp, 0, 0);
    put("leftShoulder", 0, rt, -dp);
    put("rightShoulder", 0, -rt, dp);

    this._stanceAdd = add;
    b.hips.updateWorldMatrix(false, true);
  }

  _applyFingerLimits() {
    const h = this.vrm && this.vrm.humanoid;
    if (!h) return;
    if (!this._fingerNodes) {
      this._fingerNodes = {};
      for (const name of Object.keys(this.constructor.FINGER_LIMITS)) {
        const b = getPoseBoneNode(h, name);
        if (b) this._fingerNodes[name] = b;
      }
    }
    for (const [name, lim] of Object.entries(this.constructor.FINGER_LIMITS)) {
      const b = this._fingerNodes[name];
      if (!b) continue;
      const e = b.rotation;
      let hit = false;
      for (const ax of ["x", "y", "z"]) {
        const r = lim[ax];
        if (e[ax] < r[0]) { e[ax] = r[0]; hit = true; }
        else if (e[ax] > r[1]) { e[ax] = r[1]; hit = true; }
      }
      if (hit) { b.quaternion.setFromEuler(e); b.updateMatrix(); }
    }
  }

  _applyBallLimits() {
    const bones = this.rig && this.rig.bones;
    if (!bones) return;
    const BL = this.constructor.BALL_LIMITS;
    for (const name of Object.keys(BL)) {
      const b = bones[name];
      if (!b) continue;
      const L = BL[name];
      const q = _blQ.copy(b.quaternion);
      if (q.w < 0) { q.x = -q.x; q.y = -q.y; q.z = -q.z; q.w = -q.w; }
      _blAxis.set(L.axis[0], L.axis[1], L.axis[2]);
      const d = q.x * _blAxis.x + q.y * _blAxis.y + q.z * _blAxis.z;
      _blTwist.set(_blAxis.x * d, _blAxis.y * d, _blAxis.z * d, q.w);
      const tlen = Math.sqrt(_blTwist.x * _blTwist.x + _blTwist.y * _blTwist.y
        + _blTwist.z * _blTwist.z + _blTwist.w * _blTwist.w);
      if (tlen < 1e-6) { _blTwist.set(0, 0, 0, 1); }
      else {
        _blTwist.x /= tlen; _blTwist.y /= tlen;
        _blTwist.z /= tlen; _blTwist.w /= tlen;
      }
      let tw = 2 * Math.atan2(d, q.w);
      if (tw > Math.PI) tw -= 2 * Math.PI;
      else if (tw < -Math.PI) tw += 2 * Math.PI;
      _blSwing.copy(_blTwist).invert().premultiply(q);
      const sa = 2 * Math.acos(Math.min(1, Math.abs(_blSwing.w)));
      /* AT THE POLE THE DECOMPOSITION IS SINGULAR (2026-09-10). Within ~11
       * deg of a full swing the swing axis is ill-defined and the twist
       * reading flips by ~pi between frames; the clamp then rebuilt the
       * joint on a different axis and an arm raised straight overhead
       * (highFive, sa 3.08) snapped 14 m/s at the hand on some entries and
       * not others. Nothing needs clamping there: only an authored pose
       * reaches it. */
      if (sa > 2.95) continue;
      /* The four caps switch on the sign of the swing axis. A blend across
       * the seams was tried (2026-09-10) and lowered the cap on pure forward
       * flexion -- which sits ON the z = 0 seam between pn (3.05) and pp
       * (2.18) -- so an overhead reach was clamped 0.35 rad at its hold.
       * The seam is a step; poses and their entry routes must not straddle
       * it (highFive's via and target both carry a small abduction so they
       * stay in pn). */
      const key = (_blSwing.y >= 0 ? "p" : "n") + (_blSwing.z >= 0 ? "p" : "n");
      const saMax = L.quad ? L.quad[key] : Math.PI;
      /* Twist lives on a CIRCLE (review 2026-08-17): rightArm's ceiling
       * sits 0.09 rad from the pi seam, so a hair past it reads as a large
       * NEGATIVE angle and a linear clamp lands at the far bound -- a
       * 14 deg violation amplified into a 97 deg snap. Out-of-range twist
       * clamps to whichever bound is nearer measured around the circle. */
      let twC = tw;
      /* TWIST MEANS NOTHING ON A RAISED ARM (2026-09-10). Twist is measured
       * about the REST axis; once the swing passes ~115 deg the humerus's
       * own axis is far from it and the reading sweeps the whole circle as
       * the arm goes overhead. A high five's route ran through the
       * forbidden arc (3.05 round to -1.29): the clamp held 3.05 for four
       * frames, then jumped to -1.29 when the raw twist crossed the arc's
       * middle -- a 4.3 rad flip, 55 deg at the joint, 16 m/s at the hand,
       * and which bound it landed on depended on the route. The swing cone
       * still applies; the twist clamp only below that swing. */
      if (sa <= 2.0 && (tw < L.twist[0] || tw > L.twist[1])) {
        const dLo = Math.abs(_wrapPi(tw - L.twist[0]));
        const dHi = Math.abs(_wrapPi(tw - L.twist[1]));
        twC = dLo < dHi ? L.twist[0] : L.twist[1];
      }
      const saC = Math.min(saMax, sa);
      if (Math.abs(twC - tw) < 1e-4 && Math.abs(saC - sa) < 1e-4) continue;
      /* Rebuild q = swing * twist with the clamped angles, same axes. */
      const sx = _blSwing.x, sy = _blSwing.y, sz = _blSwing.z;
      const sn = Math.sqrt(sx * sx + sy * sy + sz * sz);
      if (sn < 1e-6 || saC < 1e-6) { _blSwing.set(0, 0, 0, 1); }
      else {
        const sh = Math.sin(saC / 2) / sn;
        _blSwing.set(sx * sh, sy * sh, sz * sh, Math.cos(saC / 2));
      }
      const th = twC / 2;
      _blTwist.set(_blAxis.x * Math.sin(th), _blAxis.y * Math.sin(th),
                   _blAxis.z * Math.sin(th), Math.cos(th));
      /* A LIMITER MAY NOT SNAP (2026-09-10). Where the clamp lands can
       * change by 50 deg between one frame and the next -- the swing axis
       * crossing a quadrant seam mid-raise, the solver nudging it across --
       * and applying that in one frame was 12-15 m/s at the hand on some
       * left-hand touches and not others. The clamp's pull is now spread:
       * at most ballStepRad per frame toward the clamped orientation. A
       * held violation still reaches its clamp within a handful of frames;
       * only the jump is gone. */
      _blClamped.copy(_blSwing).multiply(_blTwist);
      const pull = b.quaternion.angleTo(_blClamped);
      const cap = this.constructor.BALL_STEP_RAD;
      if (pull > cap) b.quaternion.slerp(_blClamped, cap / pull);
      else b.quaternion.copy(_blClamped);
      b.updateMatrix();
      this._jlBallHits = (this._jlBallHits || 0) + 1;
    }
  }

  /** Every limited joint, live, in degrees: current value, min, max --
   * pitch/roll/yaw as the euler rows, twist range + swing cone for the
   * ball joints. Read in the console as v.joints(). */
  jointReport() {
    const R = 57.2958;
    const out = { euler: {}, ball: {}, ballClampsSoFar: this._jlBallHits || 0 };
    const bones = this.rig && this.rig.bones;
    if (!bones) return out;
    for (const [name, lim] of Object.entries(this.constructor.JOINT_LIMITS)) {
      const b = bones[name];
      if (!b) continue;
      const row = {};
      for (const ax of ["x", "y", "z"]) {
        const r = lim[ax];
        row[ax] = r
          ? { now: Math.round(b.rotation[ax] * R),
              min: Math.round(r[0] * R), max: Math.round(r[1] * R) }
          : "free";
      }
      out.euler[name] = row;
    }
    for (const [name, L] of Object.entries(this.constructor.BALL_LIMITS)) {
      out.ball[name] = {
        twistMinMaxDeg: [Math.round(L.twist[0] * R), Math.round(L.twist[1] * R)],
        swingConeDeg: L.quad ? Object.fromEntries(Object.entries(L.quad)
          .map(([k, v]) => [k, Math.round(v * R)])) : null,
      };
    }
    return out;
  }

  /** Live limit tuning by eye: v.jointLimit("leftLeg", "x", minDeg, maxDeg). */
  setJointLimit(bone, axis, minDeg, maxDeg) {
    const lim = this.constructor.JOINT_LIMITS[bone];
    if (!lim || !["x", "y", "z"].includes(axis)) return "unknown bone or axis";
    const keep = lim[axis] && lim[axis][2];
    lim[axis] = [minDeg / 57.2958, maxDeg / 57.2958];
    if (keep) lim[axis].push(keep);
    return this.jointReport().euler[bone];
  }

  /**
   * Strain since the last drain, plus what is straining right now.
   * Rise-clamp saturations arrive as their own kind: a correction that hit
   * its cap is the body being pulled as hard as the guard allows.
   */
  drainStrain() {
    if (this.riseDropSaturated > this._riseSatSeen) {
      this._strainEvents.push({
        kind: "strain", what: "rise-catch",
        magnitude: 1,
        count: this.riseDropSaturated - this._riseSatSeen,
      });
      if (this._strainEvents.length > 8) this._strainEvents.shift();
      this._riseSatSeen = this.riseDropSaturated;
    }
    const active = this._strainOn
      ? { what: "floor-catch", magnitude: +this._groundLift.toFixed(3),
          seconds: +this._strainSec.toFixed(2) }
      : null;
    const events = this._strainEvents.length
      ? this._strainEvents.splice(0, this._strainEvents.length) : [];
    if (!active && !events.length) return null;
    return { active, events };
  }

  /** Soft contact impulse for fist-bump / high-five. */
  springImpulse(amount = 0.12) {
    try { impulseSprings(this.vrm, amount); } catch (e) { /* optional */ }
  }

  _aimHead(look) {
    const h = this.vrm.humanoid;
    if (!h || (!look.yaw && !look.pitch)) return;
    for (const [name, k] of [["neck", 0.35], ["head", 0.65]]) {
      const b = getPoseBoneNode(h, name);
      if (!b) continue;
      const q = new THREE.Quaternion().setFromEuler(
        new THREE.Euler(-look.pitch * k, look.yaw * k, 0, "YXZ")
      );
      // Renormalise: this compounds onto whatever the pose system wrote, and a
      // quaternion chain drifts off unit length without it.
      b.quaternion.multiply(q).normalize();
      b.updateWorldMatrix(false, false);
    }
  }

  /**
   * The whole embodied loop in one object, for the report to her mind.
   *
   * Kept together deliberately. These three only mean anything as a set —
   * `effort 0.6` is a fact about her arm, `agency 0.4` is a fact about whether
   * that arm is hers, and `cost` is what she has learned it takes. Sending any
   * one of them alone reproduces the exact failure this whole layer was built
   * to fix: a reading with nothing to interpret it.
   */
  bodyState() {
    if (!this.proprioEnabled) return null;
    return {
      proprio: this.proprio.snapshot(),
      efference: this.efference.snapshot(),
      schema: this.schema.snapshot(),
    };
  }

  /**
   * What must survive a sleep, on top of what the nervous system already
   * carries.
   *
   * The forward model is the important one: it is what she has learned about
   * how her own commands turn into movement, and rebuilding it every boot
   * would mean waking every morning not knowing her own body — the same class
   * of loss as waking with a fresh allostatic baseline, which this codebase
   * has already fixed once.
   */
  carryOut() {
    if (!this.proprioEnabled) return {};
    return {
      forwardModel: this.efference.serialize(),
      ownership: +this.efference.ownership.toFixed(4),
      bodySchema: this.schema.serialize(),
    };
  }

  summary() {
    const vrm = this.vrm;
    return {
      kind: "vrm",
      meta: vrm.meta ? (vrm.meta.name || vrm.meta.title || "Astra") : "?",
      humanoidBones: vrm.humanoid ? Object.keys(vrm.humanoid.humanBones || {}).length : 0,
      springs: this.springCount,
      colliders: this.colliderCount,
      springNotes: this.springNotes,
      springFeel: this.springFeel,
      springAuto: this.springAuto,
      springSoftness: this._softApplied >= 0 ? this._softApplied : null,
      expressions: vrm.expressionManager ? vrm.expressionManager.expressions.length : 0,
      poses: Object.keys(POSES).length,
      face: this.face.summary(),
    };
  }

  debug() {
    return {
      body: this.bodyMode,
      pose: this.gait.poseId,
      label: this.label,
      forced: this.forcePose || "(mood)",
      walk: +this.gait.walk.toFixed(3),
      phase: +this.gait.phase.toFixed(2),
      rootY: +this.gait.rootY.toFixed(3),
      impact: +this.gait.impact.toFixed(3),
      springFeel: this.springFeel,
      springAuto: this.springAuto,
      springSoftness: this._softApplied >= 0 ? this._softApplied : null,
      stage: this.gait.pathStage || "-",
      blend: +(this.gait.poseBlend != null ? this.gait.poseBlend : 1).toFixed(2),
      sleep: this.gait.poseId === "sleep" ? this.sleep.debug() : null,
      face: this.face.debug(),
    };
  }

  dispose() {
    try { this.root.remove(this.vrm.scene); } catch (e) { /* already detached */ }
    try { VRMUtils.deepDispose(this.vrm.scene); }
    catch (e) { console.warn("[VRM] dispose skipped:", e.message); }
  }
}

/** Pose ids grouped for the UI. */
export function poseGroups() {
  const groups = {};
  for (const id in POSES) {
    const g = POSES[id].group || "other";
    (groups[g] = groups[g] || []).push({ id, label: POSES[id].label || id });
  }
  return groups;
}

export { POSES, poseFromAction };
export default VrmDriver;
