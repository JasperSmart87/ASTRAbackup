/**
 * astra_hand_kinematics.mjs — Kinesthetic hand + finger drive for Astra VRM.
 *
 * STUDY (summary of human upper-limb chain, applied to UniVRM bones)
 * ------------------------------------------------------------------
 * Shoulder (glenohumeral, 3 DOF)
 *   flexion / extension, abduction / adduction, internal / external rotation.
 *   In our Rig: swing ≈ flexion, roll ≈ abduction, twist ≈ axial rotation.
 *
 * Elbow (hinge, ~1 DOF)
 *   Flexion ~0–145°. Almost no abduction. Carrying angle is small (~10–15°)
 *   and absorbed as rest pose. Map: forearm swing = −flex.
 *
 * Forearm radioulnar (1 DOF)
 *   Pronation / supination ~80–90° each. Map: forearm twist.
 *
 * Wrist (2 DOF)
 *   Flexion ~80°, extension ~70°, radial/ulnar deviation ~15–30°.
 *   Map: hand swing = flex/ext, hand roll = deviation, hand twist = small.
 *
 * Fingers (per digit cascade)
 *   MCP flex ~0–90°, PIP ~0–100°, DIP ~0–80°.
 *   Thumb: CMC opposition + MCP/IP flex (mapped as metacarpal + proximal + distal).
 *   UniVRM humanoid names on Astra.vrm (confirmed from GLB humanBones):
 *     {left,right}{Thumb,Index,Middle,Ring,Little}{Metacarpal?,Proximal,Intermediate,Distal}
 *     (Thumb uses Metacarpal instead of Intermediate.)
 *
 * Natural rest
 *   Slight MCP flex (~15–25°), PIP more than DIP, thumb lightly opposed — not
 *   a flat board hand. Fist: MCP ~70–90, PIP ~90–100, DIP ~70–80, thumb over.
 *   Point: index extended (all 0), other digits curled, thumb mid-opposed.
 *
 * Coupling rule (Bernstein / synergy)
 *   Distal joints rarely move alone. When we curl a finger, PIP ≥ MCP, DIP ≈ 0.7·PIP.
 *   Wrist extends slightly when fingers flex (tenodesis-like readability).
 */

import { normalizedBonesOn } from "/static/js/astra_vrm_humanoid.mjs";

const FINGER_CHAIN = {
  thumb: ["ThumbMetacarpal", "ThumbProximal", "ThumbDistal"],
  index: ["IndexProximal", "IndexIntermediate", "IndexDistal"],
  middle: ["MiddleProximal", "MiddleIntermediate", "MiddleDistal"],
  ring: ["RingProximal", "RingIntermediate", "RingDistal"],
  little: ["LittleProximal", "LittleIntermediate", "LittleDistal"],
};

/** Degrees → radians helper for authoring. */
const D = Math.PI / 180;
/**
 * Finger curl axis (mocap-suit GLB 2026-08-04 visual):
 * Z-only writes set bone.rotation.z correctly in metrics but fingers still read
 * as open/splayed in closeRightHand. Dual-axis flex (primary X + secondary Z)
 * matches VRoid bind better on this asset.
 * Sign: positive curl values fold into palm; right hand mirrors via sideSign.
 */
// 2026-08-04: Z-only wrote metrics but fingers stayed open on mocap-suit.
// Primary X with SIGN=-1 closes fist (visual closeRightHand + front).
// Secondary Z keeps old VRoid convention partially active.
const FINGER_CURL_SIGN = -1;
/** Primary flex axis for MCP/PIP/DIP. */
const FINGER_CURL_AXIS = "z";
/** Secondary flex (smear) so either bind convention still closes a fist. */
const FINGER_CURL_SECONDARY = "";
// Higher secondary helps glove mesh read closed (2026-08-04 tight pass).
const FINGER_CURL_SECONDARY_SCALE = 0.95;

/**
 * Hand shape recipes. Values are MCP/PIP/DIP flex in radians (positive = curl).
 * Thumb: [metacarpal opposition-ish, MCP, IP].
 * 2026-08-04 hand pass: stronger curls — closeRightHand showed limp/open fingers.
 */
export const HAND_SHAPES = {
  /** Soft natural rest — never board-flat. */
  rest: {
    wrist: { flex: 6 * D, deviate: 0, twist: 0 },
    thumb: [0.35, 0.3, 0.22],
    index: [0.28, 0.38, 0.26],
    middle: [0.32, 0.42, 0.28],
    ring: [0.34, 0.45, 0.3],
    little: [0.3, 0.4, 0.26],
  },
  /** Closed fist — overshoot for glove mesh (closeRightHand still showed gaps). */
  fist: {
    wrist: { flex: -4 * D, deviate: 0, twist: 0 },
    thumb: [1.4, 1.55, 1.4],
    index: [1.75, 2.15, 1.8],
    middle: [1.8, 2.2, 1.85],
    ring: [1.8, 2.2, 1.85],
    little: [1.75, 2.1, 1.75],
  },
  /** Index straight; other digits max curl so silhouette is one finger out. */
  point: {
    wrist: { flex: -8 * D, deviate: -8 * D, twist: 8 * D },
    thumb: [1.25, 1.35, 1.15],
    index: [0.0, 0.0, 0.0],
    middle: [1.7, 2.05, 1.65],
    ring: [1.75, 2.1, 1.7],
    little: [1.7, 2.0, 1.6],
  },
  /** Open palm (offer / high-five / celebrate) — splay, almost zero curl. */
  open: {
    wrist: { flex: -12 * D, deviate: 0, twist: 0 },
    thumb: [0.45, 0.12, 0.08],
    index: [0.02, 0.02, 0.01],
    middle: [0.02, 0.02, 0.01],
    ring: [0.03, 0.03, 0.02],
    little: [0.04, 0.04, 0.02],
  },
  /** Soft curl for speak / listen / walk (alive, not claw, not board). */
  soft: {
    wrist: { flex: 4 * D, deviate: 0, twist: 0 },
    thumb: [0.4, 0.35, 0.25],
    index: [0.45, 0.55, 0.38],
    middle: [0.5, 0.62, 0.42],
    ring: [0.52, 0.65, 0.44],
    little: [0.48, 0.58, 0.4],
  },
  /** Pinch / think near chin — thumb+index meet, others more curled. */
  pinch: {
    wrist: { flex: 8 * D, deviate: 6 * D, twist: 0.12 },
    thumb: [0.75, 0.7, 0.55],
    index: [0.7, 0.9, 0.6],
    middle: [0.95, 1.2, 0.85],
    ring: [1.05, 1.3, 0.95],
    little: [1.0, 1.25, 0.9],
  },
  /** Wave — relaxed open with slight MCP flex (not a rigid board). */
  wave: {
    wrist: { flex: -10 * D, deviate: 10 * D, twist: 0 },
    thumb: [0.4, 0.22, 0.14],
    index: [0.08, 0.1, 0.06],
    middle: [0.1, 0.12, 0.08],
    ring: [0.12, 0.14, 0.08],
    little: [0.14, 0.16, 0.1],
  },
  /** Hands-on-hips: flat-ish palm against hip, slight curl. */
  hips: {
    wrist: { flex: 12 * D, deviate: 0, twist: 0 },
    thumb: [0.45, 0.35, 0.25],
    index: [0.35, 0.45, 0.3],
    middle: [0.4, 0.5, 0.34],
    ring: [0.42, 0.52, 0.36],
    little: [0.38, 0.48, 0.32],
  },
  /** Semi-open ready hands (not used as pose id — pose guard → fist). */
  ready: {
    wrist: { flex: -6 * D, deviate: 0, twist: 0 },
    thumb: [0.5, 0.35, 0.25],
    index: [0.25, 0.32, 0.22],
    middle: [0.28, 0.36, 0.24],
    ring: [0.3, 0.38, 0.26],
    little: [0.28, 0.34, 0.22],
  },
};

/** Map pose library ids → hand shape names (both hands same). */
export const POSE_HAND_SHAPE = {
  rest: "rest",
  idle: "soft",
  walk: "soft",
  stroll: "soft",
  sit: "soft",
  lay: "soft",
  sleep: "soft",
  think: "pinch",
  speak: "soft",
  wave: "wave",
  bow: "soft",
  listen: "soft",
  celebrate: "open",
  slump: "soft",
  kneel: "soft",
  handsHips: "hips",
  lookLeft: "soft",
  lookRight: "soft",
  reach: "open",
  point: "point",
  shy: "soft",
  curious: "soft",
  nod: "soft",
  guard: "fist",
  offer: "open",
  fistBump: "fist",
  highFive: "open",
};

/**
 * Per-side hand shapes for one-handed gestures.
 * point: only right points; left stays soft rest (not a dual open shrug).
 */
export const POSE_HAND_SHAPE_SIDES = {
  point: { left: "rest", right: "point" },
  wave: { left: "rest", right: "wave" },
  fistBump: { left: "rest", right: "fist" },
  highFive: { left: "rest", right: "open" },
  think: { left: "rest", right: "pinch" },
  reach: { left: "rest", right: "open" },
  offer: { left: "open", right: "open" },
  celebrate: { left: "open", right: "open" },
  handsHips: { left: "hips", right: "hips" },
  // guard/shy use POSE_HAND_SHAPE (both hands same) when not listed here
  speak: { left: "soft", right: "rest" },
};

function humanBones(vrm, name) {
  /** Return both raw + normalized when present (write both). */
  if (!vrm || !vrm.humanoid) return [];
  const out = [];
  try {
    const raw = vrm.humanoid.getRawBoneNode?.(name);
    const norm = vrm.humanoid.getNormalizedBoneNode?.(name);
    // Switch on: write the normalised node only. Sync copies it onto the
    // raw skinned bone. Writing raw here too zeros a Blender rest (thumbs
    // ~127 deg) and races the copy. Off: both, as today.
    if (normalizedBonesOn()) {
      if (norm) out.push(norm);
      else if (raw) out.push(raw);
    } else {
      if (raw) out.push(raw);
      if (norm && norm !== raw) out.push(norm);
    }
  } catch (_) { /* */ }
  return out;
}

/**
 * Apply one side's fingers. Curl is local Z on this VRoid (chain along −X).
 * @param {object} vrm three-vrm instance
 * @param {"left"|"right"} side
 * @param {object} shape HAND_SHAPES entry
 * @param {number} weight 0..1
 */
/**
 * Write finger flex onto a bone. Primary axis + optional secondary so either
 * VRoid bind (Z-curl) or X-curl suit still closes a fist.
 * Right hand mirrors primary when axis is Z; X uses sideSign on secondary.
 */
function writeFingerCurl(b, amount, sideSign) {
  const primary = FINGER_CURL_SIGN * amount;
  const secondary = primary * FINGER_CURL_SECONDARY_SCALE;
  b.rotation.x = 0;
  b.rotation.y = 0;
  b.rotation.z = 0;
  if (FINGER_CURL_AXIS === "z") {
    b.rotation.z = primary * sideSign;
    if (FINGER_CURL_SECONDARY === "x") b.rotation.x = secondary;
  } else {
    // X primary: right hand often needs inverted flex to fold into palm.
    b.rotation.x = primary * (sideSign < 0 ? -1 : 1);
    if (FINGER_CURL_SECONDARY === "z") b.rotation.z = secondary * sideSign;
  }
  b.updateMatrix?.();
  if (b.rotation) b.quaternion.setFromEuler(b.rotation);
}

function applySide(vrm, side, shape, weight, shapeName) {
  const w = Math.max(0, Math.min(1, weight));
  if (w < 1e-3) return;
  // Right hand: mirror so both fists close the same way in character space.
  const sideSign = side === "left" ? 1 : -1;

  // Wrist: small additive flex/deviate after arm recipe. ADDITIVE assumed the
  // recipe rewrites the wrist base every frame -- when no recipe does (library
  // poses, idle), a bare += INTEGRATES: the hand rotated endlessly, one wrist
  // increment per frame, until Jasper watched it spin (2026-08-17). The add is
  // now delta-tracked per bone: last frame's contribution is removed before
  // this frame's is applied, so the write is idempotent whatever the base does.
  if (shape.wrist) {
    const wr = shape.wrist;
    for (const hand of humanBones(vrm, side + "Hand")) {
      const prev = hand.userData._wristAdd || { x: 0, y: 0, z: 0 };
      const add = { x: (wr.flex || 0) * w,
                    y: (wr.twist || 0) * w * sideSign,
                    z: (wr.deviate || 0) * w * sideSign };
      hand.rotation.x += add.x - prev.x;
      hand.rotation.y += add.y - prev.y;
      hand.rotation.z += add.z - prev.z;
      hand.userData._wristAdd = add;
      hand.updateMatrix?.();
      if (hand.rotation) hand.quaternion.setFromEuler(hand.rotation);
    }
  }

  for (const [digit, chain] of Object.entries(FINGER_CHAIN)) {
    const curls = shape[digit];
    if (!curls) continue;
    for (let i = 0; i < chain.length; i++) {
      const boneName = side + chain[i];
      const nodes = humanBones(vrm, boneName);
      if (!nodes.length) continue;
      const c = (curls[i] != null ? curls[i] : curls[curls.length - 1]) * w;
      for (const b of nodes) {
        // Point: keep index dead-straight.
        if (shapeName === "point" && digit === "index") {
          b.rotation.x = 0;
          b.rotation.y = 0;
          b.rotation.z = 0;
          b.updateMatrix?.();
          if (b.rotation) b.quaternion.setFromEuler(b.rotation);
          continue;
        }
        writeFingerCurl(b, c, sideSign);
        // Thumb: opposition so it wraps over the fist / pinch.
        if (digit === "thumb" && i === 0) {
          // Measured 2026-09-10 (thumb-crumple): the metacarpal frame is
          // bone along X, palm along Y, so abduction is -Y*side and flex is
          // Z*FINGER_CURL_SIGN*side; any X write twists the thumb about its
          // own length and folds it into the palm.
          b.rotation.y = -0.75 * w * sideSign;
          if (shapeName === "fist" || shapeName === "pinch") {
            // Extra wrap toward palm, on the flex axis.
            b.rotation.z += 0.4 * w * FINGER_CURL_SIGN * sideSign;
          }
          b.updateMatrix?.();
          if (b.rotation) b.quaternion.setFromEuler(b.rotation);
        }
        // Fist / point (non-index): overshoot PIP/DIP — glove mesh under-reads mid flex.
        if (
          (shapeName === "fist" || shapeName === "point") &&
          digit !== "thumb" &&
          digit !== "index" &&
          i > 0
        ) {
          const boost = (shapeName === "fist" ? 0.25 : 0.2) * w;
          b.rotation.z += boost * FINGER_CURL_SIGN * sideSign;
          b.updateMatrix?.();
          if (b.rotation) b.quaternion.setFromEuler(b.rotation);
        }
        // Open / wave: slight splay at MCP so palm reads wide, not mitten.
        if (
          i === 0 &&
          digit !== "thumb" &&
          (shapeName === "open" || shapeName === "wave")
        ) {
          const splay =
            0.1 * (digit === "index" ? -1 : digit === "little" ? 1 : digit === "ring" ? 0.4 : 0);
          b.rotation.y += splay * w * sideSign;
          b.updateMatrix?.();
          if (b.rotation) b.quaternion.setFromEuler(b.rotation);
        }
      }
    }
  }
}

/**
 * Drive both hands from a named shape or pose id.
 * One-handed gestures use POSE_HAND_SHAPE_SIDES so left does not mirror the
 * active hand (point used to look like a dual open shrug).
 * @param {object} vrm
 * @param {string} poseOrShape pose library id or HAND_SHAPES key
 * @param {number} [weight=1]
 */
export function applyHandShape(vrm, poseOrShape, weight = 1) {
  if (!vrm) return;
  const sides = POSE_HAND_SHAPE_SIDES[poseOrShape];
  if (sides) {
    for (const side of ["left", "right"]) {
      const sn = sides[side] || "rest";
      const shape = HAND_SHAPES[sn] || HAND_SHAPES.rest;
      applySide(vrm, side, shape, weight, sn);
    }
    return;
  }
  // Prefer pose→shape map over HAND_SHAPES keys: pose id "guard" must not
  // steal HAND_SHAPES.guard (semi-open) when POSE_HAND_SHAPE.guard = "fist".
  const shapeName =
    POSE_HAND_SHAPE[poseOrShape]
      ? POSE_HAND_SHAPE[poseOrShape]
      : HAND_SHAPES[poseOrShape]
        ? poseOrShape
        : "rest";
  const shape = HAND_SHAPES[shapeName] || HAND_SHAPES.rest;
  applySide(vrm, "left", shape, weight, shapeName);
  applySide(vrm, "right", shape, weight, shapeName);
}

/**
 * Kinesthetic elbow preference: given upper-arm raise amount, return natural
 * elbow flex (radians). Raised arms rarely stay fully extended (hyperextension
 * looks robotic). Soft floor ~0.25 rad when raised.
 */
export function naturalElbowFlex(raise01, baseFlex = 0.35) {
  const r = Math.max(0, Math.min(1, raise01));
  // More raise → slightly more flex (counterbalance / readiness).
  return baseFlex + r * 0.35;
}

/**
 * Diagnostic dump for tooling / debug HUD.
 */
export function handSummary(vrm) {
  const out = { left: {}, right: {} };
  for (const side of ["left", "right"]) {
    for (const chain of Object.values(FINGER_CHAIN)) {
      for (const part of chain) {
        const b = humanBones(vrm, side + part)[0];
        out[side][part] = b
          ? +b.rotation[FINGER_CURL_AXIS].toFixed(3)
          : null;
      }
    }
  }
  return out;
}

export default {
  HAND_SHAPES,
  POSE_HAND_SHAPE,
  applyHandShape,
  naturalElbowFlex,
  handSummary,
};
