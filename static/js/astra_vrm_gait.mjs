/**
 * astra_vrm_gait.mjs — VRM gait driver: multi-phase idle, pose paths, footstep IK walk.
 *
 * Ported from astra-vrm-altered.zip (src/lib/*.ts): TypeScript transpiled to
 * ESM with module specifiers rewritten to /static/js/ paths.
 */
import * as THREE from "three";
import {
  createFootstepState,
  sampleFootstepGait
} from "/static/js/astra_footstep_gait.mjs";
import { applyFootTargetIK, clampFootTarget } from "/static/js/astra_vrm_ik.mjs";
import {
  setupSoftTissue,
  stepSoftTissue,
} from "/static/js/astra_soft_tissue.mjs?v=base1";
import { poseGlutes } from "/static/js/astra_glutes.mjs";
import { getPoseBoneNode } from "/static/js/astra_vrm_humanoid.mjs";  // ASTRA_ROOM_NORMALIZED_BONES

/* Soft-tissue contact state, one per VRM. A WeakMap rather than a field on
 * the driver because the spring step here is a free function and never sees
 * the driver -- and because it must die with the model, not outlive it. */
const _softTissue = new WeakMap();
import {
  POSES,
  blendBones
} from "/static/js/astra_vrm_poses.mjs";
import {
  sampleEnterPath,
  pathDuration
} from "/static/js/astra_vrm_pose_paths.mjs";
import {
  idleStyleFromMood,
  applyEfferentToIdleStyle,
  NEUTRAL_IDLE_STYLE
} from "/static/js/astra_idle_emotion.mjs";
import {
  applyHandShape,
  naturalElbowFlex
} from "/static/js/astra_hand_kinematics.mjs";
import {
  applyArmRecipe,
  applyGestureArms,
  aimHandToCharOffset,
  GESTURE_ARM_RECIPES,
  GESTURE_POSE_IDS,
  straightenElbow,
} from "/static/js/astra_arm_kinematics.mjs?v=eh1";
import { chestContactWorld } from "/static/js/astra_chest_surface.mjs?v=eh1";
import { settings as vesselFlags } from "/static/js/astra_settings.mjs?v=eh2";
import { reachToPoint } from "/static/js/astra_arm_kinematics.mjs?v=eh1";
const TAU = Math.PI * 2;
const ARM_VRM_KEYS = new Set([
  "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
  "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
]);
function clamp01(t) {
  return Math.max(0, Math.min(1, t));
}
/* ASTRA_WAKE_ARMS (Wren, 17 Nov 2026): leaving the sleep or lay pose the arms ease from where they were to the new pose
 * in the first WAKE_ARM_DONE of the transition, instead of being written at the target on frame 0 (or carrying the
 * sleep arms through the whole stand-up). Poses that ramp their own arms (rampOn) are left alone. */
const WAKE_ARM_FROM = new Set(["sleep", "lay"]);
const WAKE_ARM_DONE = 0.4;
function sm(t) {
  const x = clamp01(t);
  return x * x * (3 - 2 * x);
}
function lerp(a, b, t) {
  return a + (b - a) * t;
}
function createVrmGaitState() {
  return {
    phase: 0,
    walk: 0,
    blinkT: 2.2 + Math.random(),
    stepHz: 1.6,
    breath: Math.random() * TAU,
    lookYaw: 0,
    lookPitch: 0,
    actionLabel: "idle",
    impact: 0,
    footsteps: createFootstepState(),
    poseId: "idle",
    poseBlend: 1,
    forcePose: null,
    rootY: 0,
    rootPitch: 0,
    /* Fore/aft shift of the whole body in HER frame, metres, negative = back.
     *
     * The counterweight a standing pose needs when it moves mass forward.
     * Without it a bow can only be built by rotating the body about a pivot at
     * hip height, which swings the feet backwards and off the floor — measured
     * on the authored bow: feet 32 cm behind where she was standing and 11 cm
     * in the air, centre of mass 35 cm in front of them. */
    rootZ: 0,
    idleT: Math.random() * 10,
    idlePhase: 1,
    idlePhaseT: 2 + Math.random() * 1.2,
    idleWeight: -0.2,
    fromBones: {},
    fromRootY: 0,
    fromRootPitch: 0,
    prevPoseId: "idle",
    transitionT: 0,
    transitionDur: 0.45,
    lastBones: {},
    pathStage: "idle"
  };
}
function nb(vrm, name) {
  return vrm.humanoid?.getNormalizedBoneNode(name) ?? null;
}
function raw(vrm, name) {
  return vrm.humanoid?.getRawBoneNode(name) ?? null;
}
/** Pose-path bone: normalised when ASTRA_ROOM_NORMALIZED_BONES is on, else raw (today). */
function poseNode(vrm, name) {
  return getPoseBoneNode(vrm && vrm.humanoid, name);
}
const BONES = [
  "hips",
  "spine",
  "chest",
  "upperChest",
  "neck",
  "head",
  "leftUpperLeg",
  "leftLowerLeg",
  "leftFoot",
  "rightUpperLeg",
  "rightLowerLeg",
  "rightFoot",
  "leftShoulder",
  "leftUpperArm",
  "leftLowerArm",
  "leftHand",
  "rightShoulder",
  "rightUpperArm",
  "rightLowerArm",
  "rightHand"
];
function resetChain(vrm) {
  for (const n of BONES) {
    const b = nb(vrm, n);
    if (!b) continue;
    b.rotation.set(0, 0, 0);
    b.quaternion.identity();
    if (n === "hips") b.position.set(0, 0, 0);
  }
}
/**
 * VRM humanoid bone name → astra_rig canonical key.
 * Pose-library eulers were authored for UniVRM normalised bones. On this
 * Astra.vrm export those axes do NOT match (sit +X folded the legs under the
 * body; wave never raised the arm). The walk path already works via Rig.pose
 * (character-space). Map library eulers → Rig swing/roll/twist instead.
 */
const VRM_TO_RIG = {
  hips: "hips",
  spine: "spine",
  chest: "chest",
  upperChest: "chestUpper",
  neck: "neck",
  head: "head",
  leftUpperLeg: "leftUpLeg",
  leftLowerLeg: "leftLeg",
  leftFoot: "leftFoot",
  leftToes: "leftToe",
  rightUpperLeg: "rightUpLeg",
  rightLowerLeg: "rightLeg",
  rightFoot: "rightFoot",
  rightToes: "rightToe",
  leftShoulder: "leftShoulder",
  leftUpperArm: "leftArm",
  leftLowerArm: "leftForeArm",
  leftHand: "leftHand",
  rightShoulder: "rightShoulder",
  rightUpperArm: "rightArm",
  rightLowerArm: "rightForeArm",
  rightHand: "rightHand",
};
const HANG_LIB = 1.48;

/**
 * Apply pose-library bone map.
 * Prefer Rig (character-space) when provided — measured correct for this VRM.
 * Fallback: write normalised eulers (legacy).
 *
 * Library → Rig mapping (empirical from walk + video):
 *  - legs: swing = -lib.x  (lib sit x=-1.15 → swing +1.15 = thighs forward)
 *          knee  : swing = -lib.x for lower leg (lib +1.5 flex → Rig -1.5)
 *  - arms: lib hang is |z|≈1.48 at rest; Rig rest-correction already hangs.
 *          hang residual: ( |lib.z| - HANG ) ≈ 0 at rest
 *          swing ≈ -lib.x  (wave lib x=-1.9 → arm raise)
 *          roll  ≈ sign(lib.z) * (HANG - |lib.z|) * 0.15 + lib-side
 *          twist ≈ lib.y
 */
function applyBoneMap(vrm, map, weight = 1, rig = null) {
  if (rig && typeof rig.pose === "function") {
    applyBoneMapViaRig(rig, map, weight);
    return;
  }
  for (const name of BONES) {
    const e = map[name];
    if (!e) continue;
    const b = nb(vrm, name);
    if (!b) continue;
    b.rotation.x = (e.x ?? 0) * weight;
    b.rotation.y = (e.y ?? 0) * weight;
    b.rotation.z = (e.z ?? 0) * weight;
  }
}

function applyBoneMapViaRig(rig, map, weight = 1) {
  const w = weight;
  // Detect a "raise arm" gesture from library values (wave / highFive / think).
  // Recording 1104: weak unhang mapping left wave looking like idle arms.
  const rua = map.rightUpperArm;
  const lua = map.leftUpperArm;
  // HOTFIX 2026-08-03 video: bow/fistBump/point read as rest — raise gate
  // required |z|<0.55 (fistBump z=0.55 failed); large |x| is forward raise.
  const rightRaise = !!(rua && (
    (Math.abs(rua.z ?? HANG_LIB) < 0.75 && Math.abs(rua.x ?? 0) > 0.55) ||
    (Math.abs(rua.x ?? 0) > 0.85)
  ));
  const leftRaise = !!(lua && (
    (Math.abs(lua.z ?? HANG_LIB) < 0.75 && Math.abs(lua.x ?? 0) > 0.55) ||
    (Math.abs(lua.x ?? 0) > 0.85)
  ));
  // highFive only (lib x≈−2.0). Wave is x≈−1.9 — must NOT use overhead path.
  const rightHigh = rua && Math.abs(rua.z ?? HANG_LIB) < 0.25 && Math.abs(rua.x ?? 0) > 1.95;

  for (const vrmName of BONES) {
    const e = map[vrmName];
    if (!e) continue;
    const key = VRM_TO_RIG[vrmName];
    if (!key || !rig.bones[key]) continue;

    const lx = (e.x ?? 0) * w;
    const ly = (e.y ?? 0) * w;
    const lz = (e.z ?? 0) * w;

    // --- Arms (Rig rest already hangs; pose() is delta from that hang) ---
    if (/Arm|Shoulder|Hand|ForeArm/.test(key)) {
      const isLeft = key.startsWith("left");
      const side = isLeft ? -1 : 1;
      const raise = isLeft ? leftRaise : rightRaise;
      const high = !isLeft && rightHigh;

      if (/Shoulder/.test(key)) {
        if (raise) rig.pose(key, high ? 0.55 : 0.2, side * (high ? 0.35 : 0.25), 0);
        else rig.pose(key, -lx * 0.25, side * Math.max(0, HANG_LIB - Math.abs(lz)) * 0.15, ly * 0.2);
        continue;
      }
      if (/ForeArm/.test(key)) {
        // Elbow hinge: MATCH poseWalk — positive swing = flex (hand forward/up).
        // highFive: skip hang soft-elbow correction (poseNoCorrection) so the
        // arm stays straight after the upper-arm raise.
        if (high) {
          if (typeof rig.poseNoCorrection === "function") {
            rig.poseNoCorrection(key, 0.04, 0, 0);
          } else {
            rig.pose(key, 0.04, 0, 0);
          }
          continue;
        }
        // Prefer authored lowerArm.x as elbow flex when present (wave 0.65, point 0.35).
        // Cap naturalElbowFlex so wave does not lock straight (side-view reach FAIL).
        const fromLib = Math.abs(lx);
        const raise01 = raise ? Math.min(1, Math.abs((map.rightUpperArm || map.leftUpperArm || {}).x || 0) / 1.4) : 0;
        let flex = fromLib > 0.05
          ? Math.max(fromLib, 0.35)
          : Math.max(naturalElbowFlex(raise01, raise ? 0.32 : 0.2), 0.35);
        // Wave needs a clearly bent elbow (hand by head, not a straight reach).
        if (raise && fromLib >= 0.55) flex = Math.max(flex, Math.min(1.55, fromLib + 0.35));
        rig.pose(key, flex, 0, ly * 0.35);
        continue;
      }
      if (/Hand/.test(key)) {
        // Wrist deviation is relative to the forearm, never absolute — the
        // arm branches above may have swung the forearm anywhere.
        const put = rig.poseFollow ? rig.poseFollow.bind(rig) : rig.pose.bind(rig);
        // highFive: open palm toward partner (+Z). Extension + small twist.
        if (high) {
          put(key, -0.55, side * 0.05, side * 0.35);
          continue;
        }
        put(key, -lx * 0.4, lz * 0.3, ly * 0.3);
        continue;
      }
      // Upper arm
      if (raise) {
        // Character-space: +swing opens the arm forward/up from hang.
        // high ≈ overhead high-five (PASS: swing 3.05 + straightenElbow).
        // wave/point use mid raise + elbow from library lowerArm.
        const swing = high
          ? 3.05
          : 1.2 + Math.min(0.9, Math.abs(lx) * 0.55);
        const roll = side * (high ? 0.08 : 0.28);
        const twist = high ? -0.05 : (ly || (isLeft ? 0.1 : -0.2));
        rig.pose(key, swing, roll, twist);
      } else {
        // Forward / social arms (bow, offer, listen) — keep lib.x swing.
        const unhang = Math.max(0, HANG_LIB - Math.abs(lz));
        const swing = -lx * 0.95 + unhang * 0.15;
        const roll = side * (unhang * 0.25 + Math.max(0, Math.abs(lz) - HANG_LIB * 0.5) * 0.2) + ly * 0.15;
        rig.pose(key, swing, roll, ly * 0.4);
      }
      continue;
    }

    // --- Legs ---
    if (/UpLeg|Leg|Foot|Toe/.test(key)) {
      if (/UpLeg/.test(key)) {
        // swing = -lib.x → sit lib x=-1.25 → thighs forward (video 1104 sit OK shape)
        rig.pose(key, -lx, (lz || 0) * 0.7, (ly || 0) * 0.4);
      } else if (key === "leftLeg" || key === "rightLeg") {
        rig.pose(key, -lx, 0, 0);
      } else {
        rig.pose(key, -lx * 0.5, (lz || 0) * 0.3, (ly || 0) * 0.2);
      }
      continue;
    }

    // Spine / hips / head
    rig.pose(key, -lx, (lz || 0) * 0.5, (ly || 0));
  }
}
const VRM_FOOT_OFFSET_Y = 1.14;
function resolvePoseId(state, profile, force) {
  if (force) return force;
  if (state.forcePose) return state.forcePose;
  if (profile.action === "think") return "think";
  if (profile.action === "dream") return "sleep";
  if (profile.action === "speak") return "speak";
  if (profile.action === "wave") return "wave";
  if (profile.action === "celebrate") return "celebrate";
  if (profile.action === "slump") return "slump";
  if (profile.action === "bounce") return "celebrate";
  if (profile.action === "idle") return "idle";
  if (profile.action === "walk") return "walk";
  return "idle";
}
const IDLE_STANCE = /* @__PURE__ */ new Set([
  "idle",
  "rest",
  "listen",
  "handsHips",
  "curious",
  "shy",
  "guard",
  "offer",
  "lookLeft",
  "lookRight"
]);
/**
 * @param {object} [style] from `idleStyleFromMood` — turns the fixed constants
 *        below into per-mood ones. Omitted / null keeps the neutral behaviour
 *        exactly as it was, so nothing that does not pass a mood changes.
 */
function sampleIdleMotion(state, dt, amp = 1, style = null) {
  const S = style || NEUTRAL_IDLE_STYLE;
  amp *= S.amp;
  state.idleT += dt * S.swaySpeed;
  state.idlePhaseT -= dt;
  if (state.idlePhaseT <= 0) {
    state.idlePhase = (state.idlePhase + 1) % 6;
    const durs = [2.4, 2.2, 1.8, 2.2, 2.4, 1.6];
    state.idlePhaseT =
      durs[state.idlePhase] * (0.9 + Math.random() * 0.25) * S.phaseScale;
  }
  const t = state.idleT;
  const continuous = Math.sin(t * 0.42) * 0.28 + Math.sin(t * 0.17) * 0.12;
  const weightTargets = [0.05, -0.62, -0.3, 0.62, 0.22, 0];
  const wT = (weightTargets[state.idlePhase] ?? 0) * 0.65 + continuous * 0.55;
  state.idleWeight += (wT - state.idleWeight) * Math.min(1, dt * 2.2);
  const wt = state.idleWeight * amp * S.weightAmp;
  // Fidget is a fast, small tremor — high arousal and tense moods only. It is
  // deliberately an order of magnitude below the weight shift: visible as
  // restlessness, never as a shake.
  const fidget = S.fidget * Math.sin(t * 7.3) * 0.006;
  const breath = Math.sin(state.breath) * S.breathAmp;
  const breath2 = Math.sin(state.breath * 0.5) * S.breathAmp;
  const sway = Math.sin(t * 0.55) * 0.018 * amp;
  const swayY = Math.sin(t * 0.37) * 0.012 * amp;
  const armL = (Math.sin(t * 0.7 + 0.4) * 0.04 * amp + fidget) * S.armLife;
  const armR = (Math.sin(t * 0.65 - 0.3) * 0.04 * amp - fidget) * S.armLife;
  const kneeL = 0.06 + Math.max(0, -wt) * 0.1 + breath * 8e-3;
  const kneeR = 0.06 + Math.max(0, wt) * 0.1 + breath * 8e-3;
  let lookY = Math.sin(t * 0.22) * 0.12;
  let lookP = Math.sin(t * 0.18) * 0.03 - 0.01;
  if (state.idlePhase === 2) {
    lookY = -0.28 + Math.sin(t * 1.2) * 0.04;
    lookP = 0.02;
  } else if (state.idlePhase === 5) {
    lookP = 0.08 + Math.sin(t * 2) * 0.02;
    lookY = Math.sin(t * 0.5) * 0.06;
  }
  lookY *= S.lookAmp;
  lookP = lookP * S.lookAmp + S.headBias;
  state.lookYaw += (lookY - state.lookYaw) * Math.min(1, dt * 1.8 * S.lookSpeed);
  state.lookPitch += (lookP - state.lookPitch) * Math.min(1, dt * 1.5 * S.lookSpeed);
  // stretchBias: a joyful mood reaches into the micro-stretch phase, a depleted
  // one barely bothers. settleBias damps it further on the quiet tones.
  const stretch =
    (state.idlePhase === 5
      ? sm(1 - Math.min(1, Math.abs(state.idlePhaseT - 1.1) / 1.1))
      : 0) *
    (0.45 + S.stretchBias) *
    (1 - S.settleBias * 0.35);
  // posture is a signed lift/slump on the torso: + lifts the chest, - rounds it.
  const bones = {
    hips: {
      x: 0.012 + breath * 0.01 + stretch * 0.04 - S.posture * 0.15,
      y: swayY * 0.6,
      z: wt * 0.06 + sway
    },
    spine: {
      x: 0.03 + breath * 0.018 + stretch * 0.06 - S.posture,
      y: -swayY * 0.4 + state.lookYaw * 0.08,
      z: -wt * 0.03 - sway * 0.5
    },
    chest: {
      x: breath * 0.016 + stretch * 0.05 - S.posture * 0.6,
      y: swayY * 0.5 + state.lookYaw * 0.05,
      z: -wt * 0.015
    },
    upperChest: {
      x: breath * 0.01 + stretch * 0.03,
      y: state.lookYaw * 0.04
    },
    neck: {
      x: state.lookPitch * 0.35 + breath * 6e-3,
      y: state.lookYaw * 0.45,
      z: -wt * 0.02
    },
    head: {
      x: state.lookPitch * 0.65 + breath * 4e-3,
      y: state.lookYaw * 0.7,
      z: -wt * 0.015
    },
    // Weight shift: loaded side straighter, free side soft knee
    leftUpperLeg: {
      x: 0.04 + Math.max(0, -wt) * 0.05 + breath * 4e-3,
      z: 0.03 + Math.max(0, wt) * 0.02
    },
    rightUpperLeg: {
      x: 0.04 + Math.max(0, wt) * 0.05 + breath * 4e-3,
      z: -0.03 - Math.max(0, -wt) * 0.02
    },
    leftLowerLeg: { x: kneeL },
    rightLowerLeg: { x: kneeR },
    leftFoot: { x: -0.03 - Math.max(0, -wt) * 0.02 },
    rightFoot: { x: -0.03 - Math.max(0, wt) * 0.02 },
    leftShoulder: {
      z: -0.05 - breath * 0.01,
      y: armL * 0.3,
      x: stretch * 0.04
    },
    rightShoulder: {
      z: 0.05 + breath * 0.01,
      y: armR * 0.3,
      x: stretch * 0.04
    },
    leftUpperArm: {
      z: -1.48,
      x: 0.04 + armL + breath * 0.012 + stretch * 0.08,
      y: 0.06 + armL * 1.2 + wt * 0.04
    },
    rightUpperArm: {
      z: 1.48,
      x: 0.04 + armR + breath * 0.012 + stretch * 0.08,
      y: -0.06 + armR * 1.2 - wt * 0.04
    },
    leftLowerArm: { x: 0.2 + armL * 0.4 + breath2 * 0.02 },
    rightLowerArm: { x: 0.2 + armR * 0.4 + breath2 * 0.02 },
    leftHand: { x: -0.08 + armL * 0.15, z: 0.05 },
    rightHand: { x: -0.08 + armR * 0.15, z: -0.05 }
  };
  const hipsPos = {
    x: wt * 0.012 + sway * 0.4,
    // bounce: a light rise-and-fall on the buoyant tones. Kept at millimetre
    // scale — the vertical channel is shared with the walk bob and the ground
    // clamp, and anything larger here reads as floating rather than as mood.
    y: breath * 6e-3 + Math.abs(wt) * 4e-3 + S.bounce * Math.sin(t * 1.9) * 0.004,
    z: 0
  };
  return { bones, hipsPos, weight: wt, styleId: S.id };
}
function transitionDuration(from, to) {
  return pathDuration(from, to);
}
function cloneBones(map) {
  const out = {};
  for (const k of Object.keys(map)) {
    const e = map[k];
    if (!e) continue;
    out[k] = { x: e.x ?? 0, y: e.y ?? 0, z: e.z ?? 0 };
  }
  return out;
}
// ENTRY-RAMP FADES. `applyBoneMap(map, w)` and `applyArmRecipe(rec, w)`
// scale their authored values toward ZERO -- the bind pose -- so a weight
// ramp from 0 detours through rest on the way in. From idle that unfolds
// the elbow (0.32 -> 0) and re-folds it: measured 7 m/s on frame 0 with the
// weights ramped, against 1.4 for the torso. These fade from where she WAS
// to where she is going, and are applied at full weight; at t = 1 they are
// exactly the target, so the landing writes are unchanged.
function _fadeMap(from, to, t) {
  const out = {};
  for (const k of Object.keys(to)) {
    const b = to[k] || {}, a = (from && from[k]) || { x: 0, y: 0, z: 0 };
    out[k] = { x: (a.x ?? 0) + ((b.x ?? 0) - (a.x ?? 0)) * t,
               y: (a.y ?? 0) + ((b.y ?? 0) - (a.y ?? 0)) * t,
               z: (a.z ?? 0) + ((b.z ?? 0) - (a.z ?? 0)) * t };
  }
  return out;
}
// Only plain rollSigned recipes fade in recipe space; anything with an aim
// or a shoulder falls back to the weighted path.
function _plainSide(s) {
  return !!s && !!s.upper && s.upper.rollSigned === true && !s.aim && !s.aimHand
    && !s.aimForearm && !s.aimChain && !s.aimHandOffset
    && (!s.shoulder || s.shoulder.rollSigned === true);
}
// An aimed hand's SEED is plain; the aim rides on top of the fade (below).
function _seedSide(s) {
  if (!s || !s.aimHandOffset) return s;
  return { shoulder: s.shoulder, upper: s.upper, elbow: s.elbow, forearmTwist: s.forearmTwist, wrist: s.wrist };
}
function _lerpSide(a, b, t) {
  const L = (x, y) => (x || 0) + ((y || 0) - (x || 0)) * t;
  const au = a.upper || {}, bu = b.upper || {}, aw = a.wrist || {}, bw = b.wrist || {};
  const as = a.shoulder, bs = b.shoulder;
  const out = {
    upper: { swing: L(au.swing, bu.swing), roll: L(au.roll, bu.roll), twist: L(au.twist, bu.twist), rollSigned: true },
    elbow: L(a.elbow != null ? a.elbow : 0.28, b.elbow != null ? b.elbow : 0.28),
    forearmTwist: L(a.forearmTwist, b.forearmTwist),
    wrist: { swing: L(aw.swing, bw.swing), roll: L(aw.roll, bw.roll), twist: L(aw.twist, bw.twist) },
  };
  if (as || bs) {
    const s0 = as || {}, s1 = bs || {};
    out.shoulder = { swing: L(s0.swing, s1.swing), roll: L(s0.roll, s1.roll), twist: L(s0.twist, s1.twist), rollSigned: true };
  }
  return out;
}
function lerpRecipes(a, b, t) {
  if (!a || !b) return null;
  const bl = _seedSide(b.left), br = _seedSide(b.right);
  if (!_plainSide(a.left) || !_plainSide(a.right) || !_plainSide(bl) || !_plainSide(br)) return null;
  return { left: _lerpSide(a.left, bl, t), right: _lerpSide(a.right, br, t) };
}
function applyVrmGait(vrm, state, profile, opts) {
  const dt = Math.min(0.033, Math.max(1e-3, opts.dt));
  const floorY = opts.floorY ?? 0.02;
  if (opts.forcePose !== void 0) state.forcePose = opts.forcePose;
  const poseId = resolvePoseId(state, profile, opts.forcePose);
  if (poseId !== state.poseId) {
    state.prevPoseId = state.poseId;
    state.fromBones = cloneBones(
      Object.keys(state.lastBones).length ? state.lastBones : POSES[state.poseId]?.bones ?? {}
    );
    state.fromRootY = state.rootY;
    state.fromRootPitch = state.rootPitch;
    state.fromRootZ = state.rootZ;
    /* the arms as they actually are (raw quaternions): idle's arms come from
     * a RECIPE, its library eulers are somewhere else, and a library-armed
     * target faded from those snapped the forearms 5.7 m/s on frame 0 */
    state.fromArmQ = {};
    if (opts.rig && opts.rig.bones) {
      for (const k of ["leftShoulder", "leftArm", "leftForeArm", "leftHand", "rightShoulder", "rightArm", "rightForeArm", "rightHand"]) {
        const b = opts.rig.bones[k];
        if (b) state.fromArmQ[k] = b.quaternion.clone();
      }
    }
    state.poseId = poseId;
    state.poseBlend = 0;
    state.transitionT = 0;
    state.transitionDur = pathDuration(state.prevPoseId, poseId);
    state.pathStage = "begin";
  }
  const pose = POSES[poseId];
  state.transitionT += dt;
  const rawT = state.transitionDur > 1e-4 ? clamp01(state.transitionT / state.transitionDur) : 1;
  state.poseBlend = rawT;
  const arrive = lerp(0.15, 1, state.poseBlend);
  const intent = clamp01(opts.moveIntent) * pose.walkBlend * arrive;
  const speedNorm = clamp01(
    Math.max(profile.moveSpeed, intent > 0.8 ? 0.8 : 0) / 0.9
  );
  const targetW = intent * lerp(0.15, 1, Math.max(speedNorm, intent > 0.8 ? 0.9 : 0));
  const ease = targetW > state.walk ? 3.6 : 4.2;
  state.walk += (targetW - state.walk) * Math.min(1, dt * ease);
  if (state.walk < 0.01) state.walk = 0;
  const w = state.walk;
  const wi = sm(w);
  const stepHz = lerp(1.4, 1.85, wi) * (0.92 + speedNorm * 0.12);
  // ASTRA EDIT — distance-driven cadence.
  // Upstream advances the phase at a fixed step rate, correct for the source
  // package because its root motion is stationary (it walks on the spot). Here
  // the locomotion state machine moves the root at a variable speed, so a fixed
  // cadence desynchronises stride from ground travel and the feet skate. When
  // the caller supplies `phaseAdvance` (radians for this frame, from distance
  // actually covered) we use that instead.
  if (w > 0.02) {
    const adv = typeof opts.phaseAdvance === "number" && isFinite(opts.phaseAdvance)
      ? opts.phaseAdvance
      : dt * stepHz * Math.PI;
    state.phase = (state.phase + adv) % TAU;
  }
  state.stepHz = stepHz;
  // The nervous system owns the breath when it is running.
  //
  // This used to advance at a hardcoded 1.05-1.45 rad/s regardless of anything
  // she was feeling, which is why the source's `breathRate` was a readout that
  // changed nothing: startle her and the number moved while her chest kept
  // rising at exactly the same rate. Now the NS drives phase and depth, so fear
  // makes her breathing fast and shallow and rest makes it slow and full, and
  // you can see it on her.
  const eff = opts.efferent || null;
  if (eff) {
    state.breath = eff.breathPhase;
  } else {
    state.breath += dt * lerp(1.05, 1.45, 1 - wi) * pose.breath;
  }
  const breath = Math.sin(state.breath) * pose.breath * (eff ? eff.breathAmp : 1);
  state.blinkT -= dt;
  let blinkAmt = 0;
  if (state.blinkT <= 0.1 && state.blinkT > 0) blinkAmt = sm(1 - state.blinkT / 0.1);
  else if (state.blinkT <= 0) {
    blinkAmt = 1;
    state.blinkT = 2.4 + Math.random() * 3;
  }
  state.lookYaw += (Math.sin(state.breath * 0.2) * 0.14 - state.lookYaw) * dt * 1.4;
  state.lookPitch += (Math.sin(state.breath * 0.16) * 0.035 - 0.015 - state.lookPitch) * dt * 1.2;
  const plan = sampleFootstepGait(state.footsteps, {
    phase: state.phase,
    dt,
    root: opts.root,
    yaw: opts.yaw,
    floorY,
    walk: w,
    scales: {
      stride: 0.28 * Math.max(0.85, profile.stride / 0.34),
      hipWidth: 0.09,
      clearance: 0.095 * Math.max(0.85, profile.knee / 0.45),
      sway: 1.15,
      armAmp: Math.max(0.9, profile.armSwing / 0.35),
      bobAmp: 0.022
    }
  });
  state.impact += (Math.max(plan.heelL, plan.heelR) - state.impact) * Math.min(1, dt * 16);
  resetChain(vrm);
  const pathSample = sampleEnterPath(
    poseId,
    state.poseBlend,
    {
      bones: Object.keys(state.fromBones).length ? state.fromBones : cloneBones(pose.bones),
      rootY: state.fromRootY,
      rootPitch: state.fromRootPitch,
      rootZ: state.fromRootZ ?? 0
    },
    state.prevPoseId
  );
  state.pathStage = pathSample.stage;
  // Root pitch lag was the mid-air horizontal sit/slump bug: after lay/sleep
  // (rootPitch ≈ π/2) a short ease left her lying flat while the UI already
  // said "sit". Snap when settled; ease hard when the target pitch is far.
  const pitchErr = Math.abs(pathSample.rootPitch - state.rootPitch);
  const rootEase = pitchErr > 0.4 ? 18
    : (poseId === "lay" || poseId === "sleep" ? 12 : 10);
  state.rootY += (pathSample.rootY - state.rootY) * Math.min(1, dt * rootEase);
  state.rootPitch += (pathSample.rootPitch - state.rootPitch) * Math.min(1, dt * rootEase);
  /* Eased much harder than rootY, deliberately.
   *
   * `pathSample.rootZ` is ALREADY smoothstepped along the entry path, so this
   * second first-order chase adds lag and nothing else. On rootY that lag is
   * harmless because its paths are long and multi-stage; on a 10 cm fore/aft
   * shift inside a 0.72 s bow it is not. Measured with the shared rate: the
   * eased value had only reached −0.051 of its −0.10 target when the
   * exactness snap below fired at blend 0.995, so the hips jumped 4.9 cm in a
   * single frame — 2.93 m/s, over the 2 m/s the pre-commit gate allows.
   *
   * At 30 it converges within about six frames, the snap has nothing left to
   * do, and the shift still arrives smoothly rather than instantaneously.
   * rootY and rootPitch keep their own rate untouched: that one was tuned
   * against the lay/sleep mid-air bug and is not mine to move.
   */
  state.rootZ += ((pathSample.rootZ ?? 0) - state.rootZ) * Math.min(1, dt * 30);
  if (state.poseBlend >= 0.995) {
    state.rootY = pose.rootY;
    state.rootPitch = pose.rootPitch;
    state.rootZ = pose.rootZ ?? 0;
  }
  let bones = { ...pathSample.bones };
  if (wi > 0.05) {
    const list = plan.pelvisList * Math.PI / 180;
    const yawH = plan.pelvisYaw * Math.PI / 180;
    const shYaw = plan.shoulderYaw * Math.PI / 180;
    const lean = profile.lean * lerp(0.2, 1, wi);
    const hang = 1.48;
    const walkBones = {
      hips: {
        x: 0.025 + lean * 0.65 + plan.heelL * 0.012 + plan.heelR * 0.012,
        y: yawH * 0.85,
        z: list
      },
      spine: {
        x: 0.035 + lean * 0.4 + breath * 0.014,
        y: -yawH * 0.4 + shYaw * 0.25,
        z: -list * 0.4
      },
      chest: {
        x: breath * 0.012 + lean * 0.1,
        y: shYaw * 0.45,
        z: -list * 0.15
      },
      upperChest: { x: breath * 6e-3, y: shYaw * 0.25 },
      neck: {
        x: profile.headPitch * 0.3 + breath * 6e-3,
        y: state.lookYaw * 0.3 - shYaw * 0.12
      },
      head: {
        x: state.lookPitch + profile.headPitch * 0.25,
        y: state.lookYaw * 0.6,
        z: -list * 0.1
      },
      leftUpperLeg: { x: 0.08 * wi, z: 0.03 * wi },
      rightUpperLeg: { x: 0.08 * wi, z: -0.03 * wi },
      leftLowerLeg: { x: 0.22 + 0.1 * wi },
      rightLowerLeg: { x: 0.22 + 0.1 * wi },
      leftFoot: { x: -0.05 * wi },
      rightFoot: { x: -0.05 * wi },
      leftShoulder: { z: -0.06, y: plan.leftArm * 0.05 },
      rightShoulder: { z: 0.06, y: plan.rightArm * 0.05 },
      leftUpperArm: {
        z: -hang,
        x: plan.leftArm * 0.2,
        y: plan.leftArm * 0.62
      },
      rightUpperArm: {
        z: hang,
        x: plan.rightArm * 0.2,
        y: plan.rightArm * 0.62
      },
      leftLowerArm: { x: 0.2 + plan.leftElbow * 0.55 },
      rightLowerArm: { x: 0.2 + plan.rightElbow * 0.55 },
      leftHand: { x: -0.1, z: 0.06 },
      rightHand: { x: -0.1, z: -0.06 }
    };
    bones = blendBones(bones, walkBones, wi);
  } else if (IDLE_STANCE.has(poseId) || poseId === "idle" || poseId === "rest") {
    const arrive2 = sm(state.poseBlend);
    const idleAmp = (poseId === "idle" || poseId === "rest" ? 1 : 0.55) * arrive2;
    // Mood-styled idle: same loop, per-emotion amplitude/tempo/posture.
    // Falls back to the neutral style when no mood is supplied, so callers
    // that pass no profile behave exactly as before.
    const mood = opts.mood || (profile && profile.mood) || null;
    let style = mood
      ? idleStyleFromMood(mood, opts.cognitive || (profile && profile.cognitive) || "idle")
      : NEUTRAL_IDLE_STYLE;
    // Body plane over the top of the emotion plane. Mood says what kind of
    // idle; the nervous system says how much body is available to do it with.
    if (opts.efferent) style = applyEfferentToIdleStyle(style, opts.efferent);
    const idle = sampleIdleMotion(state, dt, idleAmp * pose.breath, style);
    bones = blendBones(bones, idle.bones, poseId === "idle" ? 0.92 : 0.75);
    state._idleHips = idle.hipsPos;
    state.idleStyle = idle.styleId;
  } else {
    const h = bones.hips ?? {};
    const sp = bones.spine ?? {};
    const ch = bones.chest ?? {};
    const nk = bones.neck ?? {};
    const hd = bones.head ?? {};
    bones = {
      ...bones,
      hips: { ...h, x: (h.x ?? 0) + breath * 8e-3 },
      spine: { ...sp, x: (sp.x ?? 0) + breath * 0.014 },
      chest: { ...ch, x: (ch.x ?? 0) + breath * 0.01 },
      neck: {
        ...nk,
        x: (nk.x ?? 0) + state.lookPitch * 0.2,
        y: (nk.y ?? 0) + state.lookYaw * 0.35
      },
      head: {
        ...hd,
        x: (hd.x ?? 0) + state.lookPitch * 0.5,
        y: (hd.y ?? 0) + state.lookYaw * 0.55
      }
    };
    if (poseId === "wave") {
      const flutter = Math.sin(state.breath * 6) * 0.35;
      const rua = bones.rightUpperArm ?? {};
      bones.rightUpperArm = {
        ...rua,
        z: (rua.z ?? 0.15) + flutter * 0.25,
        y: (rua.y ?? -0.3) + flutter * 0.15
      };
    }
    if (poseId === "nod") {
      const n = Math.sin(state.breath * 3.2) * 0.12;
      const hd2 = bones.head ?? {};
      const nk2 = bones.neck ?? {};
      bones.head = { ...hd2, x: (hd2.x ?? 0.28) + n };
      bones.neck = { ...nk2, x: (nk2.x ?? 0.22) + n * 0.6 };
    }
    if (poseId === "speak") {
      const g = Math.sin(state.breath * 4.5) * 0.12;
      const lua = bones.leftUpperArm ?? {};
      bones.leftUpperArm = {
        ...lua,
        y: (lua.y ?? -0.35) + g,
        x: (lua.x ?? 0.1) + g * 0.4
      };
    }
    state._idleHips = null;
  }
  state.lastBones = cloneBones(bones);
  // Prefer Rig when the vessel passes one (correct character-space for Astra.vrm).
  // Gesture poses: body from library, arms from kinesthetic recipes (video 1344).
  // ENTRY RAMP, only for poses the driver has a separation seed for
  // (opts.rampPoses). Measured 2026-09-09 from asserted idle: shy entered
  // at 14.9-15.1 m/s at the hand against a 6 m/s teleport threshold,
  // because the body is written at 1 and the recipe arms floored at 0.5 on
  // frame 0. Ramping those weights from zero fixes the onset (19 -> 4) but
  // moves where a body-contact pose LANDS -- the landing is the recipe
  // composed with `_sepCorr`, which accumulates along the entry path. The
  // driver now seeds and freezes that accumulator for listed poses, which
  // is what makes this ramp safe; for every other pose `rampOn` is false
  // and every line below is byte-identical to before.
  const rampOn = !!(opts.rampPoses && opts.rampPoses.has(poseId));
  const _pb = state.poseBlend || 0;
  const pw = rampOn ? (_pb >= 0.85 ? 1 : sm(Math.min(1, _pb / 0.85))) : 1;
  const useRecipe = opts.rig && GESTURE_POSE_IDS.has(poseId);
  if (useRecipe) {
    const bodyOnly = {};
    for (const k of Object.keys(bones)) {
      if (!ARM_VRM_KEYS.has(k)) bodyOnly[k] = bones[k];
    }
    applyBoneMap(vrm, rampOn ? _fadeMap(state.fromBones, bodyOnly, pw) : bodyOnly, 1, opts.rig);
    try {
      // Full weight once mostly settled — partial blend made every gesture
      // look like the same soft shrug in capture stills.
      const aw = rampOn ? pw
        : (state.poseBlend >= 0.85 ? 1 : sm(Math.max(state.poseBlend || 0, 0.5)));
      /* a recipe with a `via` enters on the quaternion path below (written
       * at full weight, slerped from where she was through the via): an
       * aimed hand ramped by IK weight flipped its forearm 91 deg at blend
       * 0.3 -- setFromUnitVectors near 180 deg (highFive, 2026-09-10) */
      const _tgtRec = GESTURE_ARM_RECIPES[poseId];
      const _hasVia = !!(_tgtRec && ((_tgtRec.left && _tgtRec.left.via) || (_tgtRec.right && _tgtRec.right.via)));
      const _fade = (rampOn && !_hasVia)
        ? lerpRecipes(GESTURE_ARM_RECIPES[state.prevPoseId], GESTURE_ARM_RECIPES[poseId], pw)
        : null;
      if (_fade) {
        applyArmRecipe(opts.rig, "left", _fade.left, 1);
        applyArmRecipe(opts.rig, "right", _fade.right, 1);
        /* AN AIMED HAND RIDES ON THE FADE (2026-09-09). The seed faded in
         * above; the two-bone IK toward the authored hand target is applied
         * on top at the blend weight, so at 0 she is exactly where she was
         * and at 1 this is byte-identical to applyArmRecipe(target). Falling
         * back to the weight ramp instead detoured through bind pose: 5.6
         * m/s at the hand on frame 0. */
        const _tgt = GESTURE_ARM_RECIPES[poseId];
        for (const _side of ["left", "right"]) {
          const _recS = _tgt && _tgt[_side];
          if (_recS && _recS.aimHandOn && vesselFlags.eye_hand_fix) {
            const _p = chestContactWorld(opts.rig, _side, _recS.aimHandOn.region || "underBust");
            if (_p) reachToPoint(opts.rig, _side, _p, { weight: pw, margin: 0.08 });
            else if (_recS.aimHandOffset) aimHandToCharOffset(opts.rig, _side, _recS.aimHandOffset.target || {}, _recS.aimHandOffset.pole || {}, pw);
          } else {
            const _a = _recS && _recS.aimHandOffset;
            if (_a) aimHandToCharOffset(opts.rig, _side, _a.target || {}, _a.pole || {}, pw);
          }
        }
      } else if (rampOn && state.fromArmQ) {
        /* A recipe the fade cannot interpolate (highFive aims its upper arm)
         * is written at FULL weight and its arms slerped back toward where
         * they were. Weighting the recipe itself walks aimBone's
         * setFromUnitVectors through its 180-degree singularity: the upper
         * arm flipped 97 deg in one frame at blend 0.73, 15.5 m/s at the
         * hand, on a left-hand touch (measured 2026-09-10). */
        /* a side with a `via` arm goes THROUGH it: first half of the blend
         * from where she was to the via, second half from the via to the
         * target. Straight slerp from hanging to overhead cartwheels the
         * arm out through T-pose (highFive on a left-hand touch, 2026-09-10). */
        const _rec = GESTURE_ARM_RECIPES[poseId];
        const _viaQ = {};
        if (pw < 1 && _rec) {
          for (const _side of ["left", "right"]) {
            const _v = _rec[_side] && _rec[_side].via;
            if (!_v) continue;
            applyArmRecipe(opts.rig, _side, _v, 1);
            for (const k of [_side + "Arm", _side + "ForeArm", _side + "Hand"]) {
              const b = opts.rig.bones[k];
              if (b) _viaQ[k] = b.quaternion.clone();
            }
          }
        }
        applyGestureArms(opts.rig, poseId, 1);
        if (pw < 1) {
          for (const k of Object.keys(state.fromArmQ)) {
            const b = opts.rig.bones[k];
            if (!b) continue;
            if (_viaQ[k]) {
              if (pw < 0.5) b.quaternion.copy(_viaQ[k]).slerp(state.fromArmQ[k], 1 - pw * 2);
              else b.quaternion.slerp(_viaQ[k], 1 - (pw - 0.5) * 2);
            } else {
              b.quaternion.slerp(state.fromArmQ[k], 1 - pw);
            }
            b.updateMatrix();
          }
        }
      } else {
        applyGestureArms(opts.rig, poseId, aw);
      }
    } catch (_) { /* */ }
    // Overhead poses: re-straighten after recipe (soft-elbow rest can re-fold)
    /* straightenElbow REPLACES the forearm (its weight is only a gate), so
     * switching it on at 0.7 turned the forearm 146 deg in one frame -- 23
     * m/s at the hand on frame 23 of highFive, measured 2026-09-10. It is
     * blended in across 0.35 -> 0.95 by slerping the forearm back (0.55 -> 0.85
     * still unfolded 146 deg in nine frames: 7.5 m/s). */
    /* a recipe that AUTHORS a bent elbow (highFive since 2026-09-10: elbow
     * 1.5, forearm up, palm to the partner) is not straightened -- that
     * post-pass is what turned the high five into a stiff-armed salute */
    const _bent = !!(GESTURE_ARM_RECIPES[poseId] && GESTURE_ARM_RECIPES[poseId].right && (GESTURE_ARM_RECIPES[poseId].right.elbow || 0) > 0.5);
    if ((poseId === "celebrate" || poseId === "highFive") && !_bent) {
      const _ew = Math.max(0, Math.min(1, (_pb - 0.35) / 0.60));
      if (_ew > 0) {
        try {
          for (const side of (poseId === "celebrate" ? ["left", "right"] : ["right"])) {
            const fb = opts.rig.bones[side + "ForeArm"];
            const q0 = fb ? fb.quaternion.clone() : null;
            straightenElbow(opts.rig, side, 1);
            if (fb && _ew < 1) { fb.quaternion.slerp(q0, 1 - _ew); fb.updateMatrix(); }
          }
        } catch (_) { /* */ }
      }
    }
  } else {
    /* a library-armed touch pose (highFive, lookLeft) used to write its
     * whole bone map at 1 on frame 0: 27.5 m/s at the hand, measured. On
     * the fade it comes from where she was. */
    /* the BODY fades in euler space; the ARMS are written at their target
     * from frame 0 and slerped back toward where they were (below), because
     * the raise gate in applyBoneMapViaRig is a step on the eulers -- a
     * faded highFive crossed it at poseBlend 0.77 and snapped 23 m/s */
    let _map = bones;
    if (rampOn) {
      _map = _fadeMap(state.fromBones, bones, pw);
      for (const k of ARM_VRM_KEYS) if (bones[k]) _map[k] = bones[k];
    }
    applyBoneMap(vrm, _map, 1, opts.rig || null);
    if (rampOn && pw < 1 && state.fromArmQ && opts.rig && opts.rig.bones) {
      for (const k of Object.keys(state.fromArmQ)) {
        const b = opts.rig.bones[k];
        if (!b) continue;
        b.quaternion.slerp(state.fromArmQ[k], 1 - pw);
        b.updateMatrix();
      }
    }
    /* ramped across 0.35 -> 0.95 rather than switched on at 0.75: as a step
     * it was a second snap in the middle of the blend, 23 m/s at the hand on
     * frame 23, exactly where poseBlend crosses it (measured 2026-09-10) */
    const _ew = Math.max(0, Math.min(1, (_pb - 0.35) / 0.60));
    if (opts.rig && poseId === "highFive" && _ew > 0 && !(GESTURE_ARM_RECIPES.highFive && GESTURE_ARM_RECIPES.highFive.right && (GESTURE_ARM_RECIPES.highFive.right.elbow || 0) > 0.5)) {
      try {
        const fb = opts.rig.bones.rightForeArm; const q0 = fb ? fb.quaternion.clone() : null;
        straightenElbow(opts.rig, "right", 1);
        if (fb && _ew < 1) { fb.quaternion.slerp(q0, 1 - _ew); fb.updateMatrix(); }
      } catch (_) { /* */ }
    }
  }
  if (vesselFlags.wake_arms && !rampOn && opts.rig && opts.rig.bones && state.fromArmQ
      && WAKE_ARM_FROM.has(state.prevPoseId) && !WAKE_ARM_FROM.has(poseId)) {
    const _wpb = Number.isFinite(state.poseBlend) ? state.poseBlend : 1;
    if (_wpb < WAKE_ARM_DONE) {
      const _wa = sm(_wpb / WAKE_ARM_DONE);
      for (const k of Object.keys(state.fromArmQ)) {
        const b = opts.rig.bones[k];
        if (!b) continue;
        b.quaternion.slerp(state.fromArmQ[k], 1 - _wa);
        b.updateMatrix();
      }
    }
  }
  // Kinesthetic hands/fingers AFTER arm chain (fingers are children of hand).
  try {
    const hw = rampOn ? pw : sm(Math.max(state.poseBlend || 0, 0.35));
    applyHandShape(vrm, poseId, hw);
  } catch (_) { /* finger bones optional on non-VRoid */ }
  // Only touch normalised hip position when NOT using Rig — Rig writes raw bones
  // and owns their local positions from rest capture.
  if (!opts.rig) {
    const hips = nb(vrm, "hips");
    if (hips) {
      if (wi > 0.05) {
        hips.position.y = plan.pelvisY * 0.5;
        hips.position.x = plan.pelvisShift;
      } else {
        const ih = state._idleHips;
        if (ih) {
          hips.position.x = ih.x;
          hips.position.y = ih.y;
          hips.position.z = ih.z;
        } else {
          hips.position.set(0, 0, 0);
        }
      }
    }
  }
  // ASTRA EDIT — `suppressFace` hands the face to AstraFace.
  // Upstream drives blink/happy/aa from the pose here. AstraFace has a far more
  // developed model (physiological blink, saccades, FACS expression, visemes),
  // and two writers on one expression fight: whichever runs last wins, so
  // blinks stutter and lipsync gets stomped.
  const expr = opts.suppressFace ? null : vrm.expressionManager;
  // Expression manager is zeroed in finalizeVrmFrame when suppressFace is on.
  // Never set blink/happy here under suppressFace — happy → Fcl_ALL_Joy closes
  // the eyes on this VRoid (seen in the screen recording on point/celebrate).
  if (expr) {
    expr.setValue("blink", clamp01(blinkAmt));
    let happy = 0.05;
    if (poseId === "celebrate" || poseId === "wave") happy = 0.45;
    else if (poseId === "speak") happy = 0.28;
    else if (poseId === "shy") happy = 0.2;
    else if (poseId === "idle" || poseId === "rest") happy = 0.12;
    else if (poseId === "sleep" || poseId === "slump") happy = 0.02;
    else happy = clamp01(0.04 + speedNorm * 0.1);
    expr.setValue("happy", happy);
    if (poseId === "speak") {
      expr.setValue("aa", 0.12 + Math.abs(Math.sin(state.breath * 5)) * 0.28);
    } else if (poseId === "sleep") {
      expr.setValue("aa", 0.05);
      expr.setValue("blink", 0.85);
    } else {
      expr.setValue("aa", 0);
    }
  }
  // When Rig drives raw bones, do NOT humanoid.update() — that copies
  // normalised (identity after resetChain) over our raw poses and kills them.
  // ASTRA_ROOM_NORMALIZED_BONES: also skip here. resetChain has just zeroed
  // the normalised arms to a T-pose identity; a copy now would stamp that
  // onto the mesh. One sync, after every writer, lives in VrmDriver.update.
  if (!opts.rig) {
    const humanoid = vrm.humanoid;
    if (humanoid) {
      humanoid.autoUpdateHumanBones = true;
      humanoid.update();
      humanoid.autoUpdateHumanBones = false;
    }
  } else if (vrm.humanoid) {
    try { vrm.humanoid.autoUpdateHumanBones = false; } catch { /* */ }
  }
  vrm.scene.updateWorldMatrix(true, true);
  /* Lab tap A: thigh locals as the FK pass left them, before any IK. */
  if (typeof window !== "undefined" && window.__gaitDebug && window.__gaitDebug.tap) {
    const _l = poseNode(vrm, "leftUpperLeg"), _r = poseNode(vrm, "rightUpperLeg");
    window.__gaitDebug.A = [_l && _l.quaternion.toArray(), _r && _r.quaternion.toArray()];
  }
  if (wi > 0.04 && pose.walkBlend > 0.05) {
    const forward = new THREE.Vector3(Math.sin(opts.yaw), 0, Math.cos(opts.yaw));
    const lUp = poseNode(vrm, "leftUpperLeg");
    const lLo = poseNode(vrm, "leftLowerLeg");
    const lFt = poseNode(vrm, "leftFoot");
    const rUp = poseNode(vrm, "rightUpperLeg");
    const rLo = poseNode(vrm, "rightLowerLeg");
    const rFt = poseNode(vrm, "rightFoot");
    /* THE IK WEIGHT MUST NEVER DIP AT A SEAM. stanceWeight reaches zero at
     * the phase wrap exactly where swingWeight starts from zero, so at every
     * heel strike the max() below collapsed to the 0.55*wi floor for a few
     * frames -- ~0.27 during starts and turns. The leg was handed back to the
     * FK pose at the one moment the plan is most certain (the foot is AT the
     * plant), then re-grabbed: measured as 19-38 degree single-frame thigh
     * snaps, feet jumping 9-21 m/s, twice per stride per leg, worst at mid
     * walk-blend where FK and plan disagree most. Slew-limiting the plan
     * TARGETS did not touch these -- the discontinuity was in the WEIGHT.
     *
     * Fix: per-leg weight rises instantly (a grab must not lag a heel strike)
     * but falls through a ~120 ms low-pass, so a seam dip never reaches the
     * bone while a genuine walk-end release still fades smoothly. */
    /* Lab bisection knob: window.__gaitDebug.forceW pins the per-leg IK
     * weight (1 = IK owns the legs outright, 0 = pure FK). Diagnostic only --
     * it is how the residual turn spikes were finally attributed. Unset in
     * production and costs one property read. */
    const _dbgW = (typeof window !== "undefined" && window.__gaitDebug)
      ? window.__gaitDebug.forceW : void 0;
    const relax = Math.min(1, dt * 8);
    if (lUp && lLo && lFt) {
      clampFootTarget(lUp, lLo, lFt, plan.leftFoot, 0.93, floorY);
      const wRawL = Math.min(
        0.98,
        Math.max(plan.stanceL * 0.96, plan.swingL * 0.9, 0.55 * wi)
      );
      state._wLs = Math.max(wRawL, (state._wLs ?? wRawL) + (wRawL - (state._wLs ?? wRawL)) * relax);
      applyFootTargetIK(lUp, lLo, lFt, plan.leftFoot, forward, 1,
        _dbgW !== void 0 ? _dbgW : Math.min(0.98, state._wLs));
    }
    if (rUp && rLo && rFt) {
      clampFootTarget(rUp, rLo, rFt, plan.rightFoot, 0.93, floorY);
      const wRawR = Math.min(
        0.98,
        Math.max(plan.stanceR * 0.96, plan.swingR * 0.9, 0.55 * wi)
      );
      state._wRs = Math.max(wRawR, (state._wRs ?? wRawR) + (wRawR - (state._wRs ?? wRawR)) * relax);
      applyFootTargetIK(rUp, rLo, rFt, plan.rightFoot, forward, -1,
        _dbgW !== void 0 ? _dbgW : Math.min(0.98, state._wRs));
    }
  }
  state._ik = {
    pose: poseId,
    walk: w
  };
  /* Lab tap B: thigh locals as applyVrmGait returns them. */
  if (typeof window !== "undefined" && window.__gaitDebug && window.__gaitDebug.tap) {
    const _l = poseNode(vrm, "leftUpperLeg"), _r = poseNode(vrm, "rightUpperLeg");
    window.__gaitDebug.B = [_l && _l.quaternion.toArray(), _r && _r.quaternion.toArray()];
  }
  if (state.poseBlend < 0.98) {
    const left = Math.max(0, state.transitionDur - state.transitionT);
    state.actionLabel = `${pose.label} \xB7 ${state.pathStage} \xB7 ${left.toFixed(1)}s`;
  } else {
    state.actionLabel = pose.label;
  }
  return state.actionLabel;
}
function finalizeVrmFrame(vrm, dt, opts) {
  const clamped = Math.min(0.033, Math.max(1e-3, dt));
  // Do NOT run lookAt.update here. Bone-type lookAt rewrites eye quaternions
  // and can leave lids looking wrong when combined with morph blinks. AstraFace
  // owns eye aim via raw eye bones after this returns.
  try {
    if (vrm.lookAt) {
      // Keep lookAt target neutral / disabled so it does not fight us.
      try { vrm.lookAt.autoUpdate = false; } catch { /* */ }
    }
  } catch {
  }
  // AstraFace owns all face morphs. Zero the VRM expression manager every
  // frame. happy → Fcl_ALL_Joy on this model, which fully closes the eyes.
  try {
    const expr = vrm.expressionManager;
    if (expr && typeof expr.setValue === "function") {
      const known = [
        "neutral", "aa", "ih", "ou", "ee", "oh",
        "blink", "blinkLeft", "blinkRight",
        "happy", "angry", "sad", "relaxed", "surprised", "sorrow",
      ];
      for (const n of known) {
        try { expr.setValue(n, 0); } catch { /* preset missing */ }
      }
      const map = expr.expressionMap || expr._expressionMap;
      if (map && typeof map.forEach === "function") {
        map.forEach((_v, name) => {
          try { expr.setValue(name, 0); } catch { /* */ }
        });
      }
      expr.update?.();
    }
  } catch {
  }
  try {
    let st = _softTissue.get(vrm);
    if (st === undefined) {
      st = setupSoftTissue(vrm);
      _softTissue.set(vrm, st);
      try { window.__astraSoftTissue = st; } catch (_e) { /* headless */ }
    }
  } catch {
  }
  /* flesh_law: occupied space (flesh pose) then cloth springs. */
  try {
    poseGlutes(vrm, clamped, opts || {});
  } catch {
  }
  try {
    vrm.springBoneManager?.update(clamped);
  } catch {
  }
  /* AFTER the spring solve, never before: it reads the positions the solver
   * just produced and writes SCALE, a channel the solver does not touch, so
   * the two compose instead of fighting. Springs rotate the chain aside;
   * this is what makes contact deform rather than merely displace. */
  try {
    const st = _softTissue.get(vrm);
    if (st) stepSoftTissue(st, clamped);
  } catch {
  }
  // Leave autoUpdate off after walk frames so normalised humanoid does not
  // stomp raw bone poses we just wrote. Pose path turns it on inside applyVrmGait.
  if (vrm.humanoid) {
    try { vrm.humanoid.autoUpdateHumanBones = false; } catch { /* */ }
  }
}
function stepRootMotion(pos, yaw, state, opts) {
  const dt = opts.dt;
  const w = state.walk;
  const grounded = state.poseId === "sit" || state.poseId === "lay" || state.poseId === "sleep" || state.poseId === "kneel";
  if (grounded) {
    yaw.current += (0 - yaw.current) * Math.min(1, dt * 2);
    pos.x += (0 - pos.x) * Math.min(1, dt * 3);
    pos.z += (0 - pos.z) * Math.min(1, dt * 3);
    return;
  }
  if (opts.mode === "room" && w > 0.08) {
    yaw.current += (Math.sin(state.phase * 0.5) * 0.1 - yaw.current) * Math.min(1, dt * 2);
    pos.x += (Math.sin(state.phase) * 0.03 * w - pos.x) * Math.min(1, dt * 3);
    pos.z += (0 - pos.z) * Math.min(1, dt * 3);
  } else {
    yaw.current += (0 - yaw.current) * Math.min(1, dt * 2.5);
    pos.x += (0 - pos.x) * Math.min(1, dt * 3);
    pos.z += (0 - pos.z) * Math.min(1, dt * 3);
  }
}
export {
  VRM_FOOT_OFFSET_Y,
  applyVrmGait,
  createVrmGaitState,
  finalizeVrmFrame,
  stepRootMotion
};
