/**
 * astra_arm_kinematics.mjs — Character-space arm recipes from kinesthetics.
 *
 * STUDY (applied)
 * --------------
 * Shoulder (3 DOF): flex/ext, abd/add, int/ext rot → Rig swing / roll / twist
 * Elbow (1 DOF hinge): flex 0–145° only → ForeArm swing; soft floor when raised
 * Radioulnar (1): pro/sup → ForeArm twist
 * Wrist (2): flex/ext, deviate → Hand swing / roll (+ small twist)
 * Fingers: cascade via astra_hand_kinematics (after this chain)
 *
 * CRITICAL (video FAIL 2026-08-03 + axis sweep):
 * - Recipe roll * rig.lateral flipped highFive into mid-chest "hello".
 * - Library UniVRM eulers on RAW bones produce side-reach, not raise.
 * - Rig.pose swing raises handY (0→0.92, 3→1.35) but still caps near head.
 * - highFive uses aimArm() to point upper arm at character-space UP+forward.
 *
 * Rig.pose(name, swing, roll, twist) is character-space delta from rest hang.
 * +swing = distal end toward +Z (forward/up from hang).
 */

import * as THREE from "three";
import { naturalElbowFlex } from "/static/js/astra_hand_kinematics.mjs";
import { twoBoneIK } from "/static/js/astra_ik.mjs";
import { settings } from "/static/js/astra_settings.mjs?v=eh2";
import { chestContactWorld } from "/static/js/astra_chest_surface.mjs?v=eh1";

const D = Math.PI / 180;
const _vA = new THREE.Vector3();
const _vB = new THREE.Vector3();
const _vCur = new THREE.Vector3();
const _vDes = new THREE.Vector3();
const _vChin = new THREE.Vector3();
const _vPole = new THREE.Vector3();
const _vReach = new THREE.Vector3();

/* ------------------------------------------------------------------ *
 * Reach outcomes
 * ------------------------------------------------------------------ *
 *
 * Whether her arm got where it was sent is a fact about her body, and until
 * now it was computed and thrown away inside the same call. `twoBoneIK` clamps
 * an unreachable target to the chain's own maximum and returns `true` either
 * way, so a reach that fell 12 cm short and a reach that landed were
 * indistinguishable to every caller.
 *
 * That fact is what a body schema is built out of: the analytic answer ("the
 * arm is 0.55 m long, so anything inside 0.55 m is reachable") is wrong in
 * every direction that matters, because the shoulder cannot get behind her,
 * the elbow will not hyperextend, and whatever pose she is in has already
 * decided where the shoulder is.
 *
 * A single observer rather than a return-value change, so no existing caller
 * has to know this exists. Module-global because there is one avatar; a second
 * one would need this on the rig instead, and that is the only thing that
 * would have to change.
 */
let _reachObserver = null;

/** @param {?function(string, THREE.Vector3, THREE.Vector3, object):void} fn */
export function setReachObserver(fn) {
  _reachObserver = typeof fn === "function" ? fn : null;
  return _reachObserver;
}

/** twoBoneIK, plus telling anyone who asked how it went. */
function _observedIK(rig, side, arm, forearm, hand, target, pole, weight) {
  const ok = twoBoneIK(arm, forearm, hand, target, pole, weight);
  if (_reachObserver && ok) {
    try {
      hand.updateWorldMatrix(true, false);
      hand.getWorldPosition(_vReach);
      _reachObserver(side, target, _vReach, rig);
    } catch (_) { /* an observer must never be able to break a solve */ }
  }
  return ok;
}
const _qRoot = new THREE.Quaternion();
const _qAim = new THREE.Quaternion();
const _qTmp = new THREE.Quaternion();

/**
 * Per-side arm recipe in Rig character-space deltas.
 * @typedef {{
 *   shoulder?: { swing?: number, roll?: number, twist?: number, rollSigned?: boolean },
 *   upper: { swing: number, roll: number, twist: number, rollSigned?: boolean },
 *   elbow: number,           // flex radians (positive = flex)
 *   forearmTwist?: number,
 *   wrist?: { swing?: number, roll?: number, twist?: number },
 * }} ArmRecipe
 */

/**
 * Rest / hang-ish left arm for one-handed gestures.
 * Keep soft hang (no hangHard aim — that tucked the arm behind the back).
 */
const LEFT_HANG = {
  upper: { swing: 0.02, roll: 0.05, twist: 0.03, rollSigned: true },
  elbow: 0.25,
  wrist: { swing: 0.06 },
};

/**
 * Recipes tuned from applyBoneMapViaRig raise path + visual FAIL review.
 *
 * highFive must read as: hand ABOVE head, open palm toward camera/partner.
 * fistBump must read as: closed fist at mid-torso, elbow bent ~90°.
 * point must read as: index out, arm forward.
 * wave must read as: hand near head, elbow bent, open hand.
 */
export const GESTURE_ARM_RECIPES = {
  rest: {
    left:  { upper: { swing: 0.02, roll: 0.06, twist: 0.04, rollSigned: true }, elbow: 0.28, wrist: { swing: 0.08 } },
    right: { upper: { swing: 0.02, roll: -0.06, twist: -0.04, rollSigned: true }, elbow: 0.28, wrist: { swing: 0.08 } },
  },
  idle: {
    left:  { upper: { swing: 0.04, roll: 0.08, twist: 0.06, rollSigned: true }, elbow: 0.32, wrist: { swing: 0.1 } },
    right: { upper: { swing: 0.03, roll: -0.1, twist: -0.05, rollSigned: true }, elbow: 0.3, wrist: { swing: 0.08 } },
  },
  // highFive: library + high path + straightenElbow (omit from recipes).
  // wave/point/fistBump: recipes (library wave was a straight reach on side).

  // WAVE — raised open hand (front pass); side still slightly reach-y.
  wave: {
    left: LEFT_HANG,
    right: {
      shoulder: { swing: 0.4, roll: 0.5, twist: 0, rollSigned: true },
      upper: { swing: 1.85, roll: 0.5, twist: -0.35, rollSigned: true },
      elbow: 1.6,
      forearmTwist: 0.35,
      wrist: { swing: -0.25, roll: 0.4, twist: 0.15 },
    },
  },
  // POINT — fistBump-class forward arm; palm/edge toward camera; index out.
  point: {
    left: LEFT_HANG,
    right: {
      shoulder: { swing: 0.1, roll: 0.15, twist: 0, rollSigned: true },
      upper: { swing: 1.35, roll: 0.18, twist: -0.55, rollSigned: true },
      elbow: 0.4,
      forearmTwist: -0.55,
      wrist: { swing: -0.55, roll: -0.2, twist: -0.35 },
    },
  },
  // FIST BUMP — mid torso, elbow ~90°, fist forward toward partner.
  fistBump: {
    left: LEFT_HANG,
    right: {
      shoulder: { swing: 0.12, roll: 0.18, twist: 0, rollSigned: true },
      upper: { swing: 1.25, roll: 0.22, twist: -0.4, rollSigned: true },
      elbow: 1.45,
      forearmTwist: 0.35,
      wrist: { swing: -0.25, roll: 0, twist: 0.15 },
    },
  },
  // handsHips overwritten below after measurements (see post-block).
  // OFFER — both palms UP toward partner (gift / "here you go").
  // Palms-up is FOREARM supination (forearmTwist), not wrist roll. The old
  // roll of 0.85 rad is 49 deg of radial deviation — the human wrist reaches
  // ~20 deg radial / ~30 deg ulnar — and it was there to cancel a broken rest
  // hand. With the wrist base fixed it reads as a snapped hand: 54 deg, the
  // worst of all 27 poses. 0.22 sits inside range and the supination already
  // carries the gesture.
  offer: {
    left: {
      upper: { swing: 1.2, roll: 0.18, twist: 0.15, rollSigned: true },
      elbow: 0.5,
      forearmTwist: 0.7,
      wrist: { swing: -0.3, roll: 0.22, twist: 0.2 },
    },
    right: {
      upper: { swing: 1.2, roll: -0.18, twist: -0.15, rollSigned: true },
      elbow: 0.5,
      forearmTwist: -0.7,
      wrist: { swing: -0.3, roll: -0.22, twist: -0.2 },
    },
  },
  // THINK — two-bone IK hand → chin (pure elbow never reached chin).
  // Seed upper/elbow, then aimHand:"chin" runs twoBoneIK(Arm,ForeArm,Hand).
  think: {
    left: LEFT_HANG,
    right: {
      shoulder: { swing: 0.22, roll: 0.12, twist: 0, rollSigned: true },
      upper: { swing: 0.95, roll: 0.18, twist: -0.65, rollSigned: true },
      elbow: 1.85,
      forearmTwist: 0.4,
      aimHand: "chin",
      wrist: { swing: 0.35, roll: 0.2, twist: 0.15 },
    },
  },
  // SPEAK — one leading open hand mid; trailing near hang.
  speak: {
    left: {
      upper: { swing: 0.95, roll: 0.22, twist: 0.15, rollSigned: true },
      elbow: 1.0,
      forearmTwist: 0.2,
      wrist: { swing: -0.1, roll: 0.15 },
    },
    right: {
      upper: { swing: 0.18, roll: -0.1, twist: -0.08, rollSigned: true },
      elbow: 0.45,
      wrist: { swing: 0.05 },
    },
  },
  // BOW — arms hang soft while library folds torso (do not raise).
  bow: {
    left:  { upper: { swing: 0.25, roll: 0.08, twist: 0.05, rollSigned: true }, elbow: 0.55, wrist: { swing: 0.12 } },
    right: { upper: { swing: 0.25, roll: -0.08, twist: -0.05, rollSigned: true }, elbow: 0.55, wrist: { swing: 0.12 } },
  },
  kneel: {
    left:  { upper: { swing: 0.55, roll: 0.28, twist: 0.15, rollSigned: true }, elbow: 1.0, wrist: { swing: 0.12 } },
    right: { upper: { swing: 0.5, roll: -0.26, twist: -0.12, rollSigned: true }, elbow: 0.95, wrist: { swing: 0.12 } },
  },
  // Listen — one hand lightly raised (attend), not dual hang idle.
  listen: {
    left:  { upper: { swing: 0.08, roll: 0.1, twist: 0.08, rollSigned: true }, elbow: 0.35 },
    right: {
      upper: { swing: 0.85, roll: -0.12, twist: -0.2, rollSigned: true },
      elbow: 1.15,
      wrist: { swing: 0.12, roll: 0.1 },
    },
  },
  // REACH — same IK-forward class as point (3/4).
  reach: {
    left: LEFT_HANG,
    right: {
      shoulder: { swing: 0.12, roll: 0.08, twist: 0, rollSigned: true },
      upper: { swing: 1.15, roll: 0.08, twist: -0.25, rollSigned: true },
      elbow: 0.4,
      forearmTwist: -0.1,
      aimHand: "forward",
      wrist: { swing: -0.12, roll: 0, twist: 0 },
    },
  },
  /**
   * Celebrate — BOTH arms up in a cheer (V shape, hands above head).
   *
   * Visual postmortem 2026-08-04 (user screen + lab capture):
   *  - swing-only + soft elbow → face-cover (hands at cheeks)
   *  - aimChain to y-up on this Rig → arms collapsed to sides/hips (WORSE)
   * Working recipe class: high swing, near-zero elbow via poseNoCorrection,
   * then straightenElbow post-pass (no aimChain).
   * 2026-08-04b: increase |roll| so V opens (was still face-cover at 0.55).
   */
  celebrate: {
    left: {
      upper: { swing: 3.15, roll: 0.95, twist: 0.08, rollSigned: true },
      elbow: 0.05,
      elbowNoCorrection: true,
      forearmTwist: 0,
      wrist: { swing: 0.1, roll: 0.2 },
    },
    right: {
      upper: { swing: 3.15, roll: -0.95, twist: -0.08, rollSigned: true },
      elbow: 0.05,
      elbowNoCorrection: true,
      forearmTwist: 0,
      wrist: { swing: 0.1, roll: -0.2 },
    },
  },
  /**
   * highFive — right arm overhead open palm. Prefer recipe on mocap-suit GLB
   * (library path alone still soft-elbow face-hand). No aimChain (broke raise).
   */
  highFive: {
    left: LEFT_HANG,
    /* A HIGH FIVE, NOT A SALUTE (2026-09-10, Jasper: "her hi five looks like a
     * nazi salute"). The old arm was straight (swing 3.15, elbow 0.05, then
     * straightened again by a post-pass): a stiff arm raised forward. A high
     * five is a bent elbow: hand beside and above the head, palm to the
     * partner. Authored as a hand target (elbow ~100 deg measured). On this
     * rig the forearm's hinge is `forearmTwist` (local Y), not `elbow`,
     * which is why an Euler version never bent -- the via uses it. */
    right: {
      upper: { swing: 1.2, roll: -0.5, twist: -0.2, rollSigned: true },
      elbow: 1.4,
      aimHandOffset: { target: { x: -0.24, y: 0.60, z: -0.04 }, pole: { x: -0.45, y: -0.05, z: 0.15 } },
      wrist: { swing: -0.5, roll: 0.2, twist: 0.3 },
      via: {
        upper: { swing: 1.0, roll: -0.5, twist: -0.5, rollSigned: true },
        elbow: 0.3,
        forearmTwist: 1.6,
        wrist: { swing: -0.3, roll: 0.1 },
      },
    },
  },
};

/** Gestures that use recipes instead of library arm eulers. */

/* ---------------------------------------------------------------------------
 * Recipes added after measuring arm displacement against idle.
 *
 * Poses WITHOUT a recipe fall through to applyBoneMapViaRig's generic arm path,
 * which only opens the arm properly when it detects a "raise"
 * (|z| < 0.55 && |x| > 0.7). Anything else takes the attenuated branch:
 *
 *     swing = -lx * 0.25
 *     roll  = side * max(0, HANG_LIB - |lz|) * 0.15
 *
 * handsHips authors z = 0.95, so it fails the raise test, and 0.35 rad of
 * shoulder becomes 0.0875 rad. Measured max arm displacement vs idle was
 * 0.070 m for handsHips, 0.070 for shy, 0.066 for guard and 0.073 for slump --
 * against 0.449 for fistBump and 0.408 for think, which do have recipes.
 * They read as "she is just standing there".
 * ------------------------------------------------------------------------- */

/**
 * Hands on hips (akimbo).
 * 2026-08-04 FAIL: ML full aim → shrug at shoulders.
 * 2026-08-04b/c FAIL: high elbow flex = bicep curl (hands UP at chest), not hip.
 * Rig.pose elbow is flex toward shoulder, not "forearm down".
 * Working path: upper abduce (no upper aim), seed modest elbow, aimForearm DOWN+OUT.
 * Target: handY 0.95–1.12, |hand.x| ≥ 0.16, elbows outboard of hands.
 */
GESTURE_ARM_RECIPES.handsHips = {
  left: {
    upper: { swing: 0.05, roll: 0.88, twist: 0.35, rollSigned: true },
    elbow: 0.55,
    forearmTwist: 0.1,
    aimForearm: { x: 0.55, y: -0.82, z: -0.12 },
    wrist: { swing: 0.2, roll: 0.15, twist: 0.1 },
  },
  right: {
    upper: { swing: 0.05, roll: -0.88, twist: -0.35, rollSigned: true },
    elbow: 0.55,
    forearmTwist: -0.1,
    aimForearm: { x: -0.55, y: -0.82, z: -0.12 },
    wrist: { swing: 0.2, roll: -0.15, twist: -0.1 },
  },
};






























































































/**
 * shy / guard — INWARD roll (opposite of handsHips).
 *
 * handsHips out: left roll +0.88, right −0.88 → sepX large.
 * Prior dual recipes used same sign → dual open (sepX≈0.6).
 * Inward: left roll negative, right positive → hands toward midline.
 * Target: shy sepX < 0.28; guard sepX < 0.40; both handY ~1.15–1.35.
 */
/* SHY IS A PLACE, NOT AN ANGLE (2026-09-09). The Euler clasp above this
 * line -- upper roll 1.42 across the chest, elbow 2.08 -- put both upper
 * arms through the breasts: measured on the skinned mesh, 45-53 mm of arm
 * inside the breast outline at the hold, and the separation solver pinned
 * at its guard trying to fix it. A nine-variant sweep of that family read
 * 30-142 mm of capsule excess every time; on this body a clasp at the
 * sternum with the elbows at the ribs runs the forearms THROUGH the bust.
 *
 * So the hands are authored as where they go -- clasped just under the
 * bust, left over right, elbows at the ribs (aimHandOffset: character-space
 * metres, target from the hips, pole from the shoulder) -- and the seed
 * below is only the shape the entry fades through. Measured from asserted
 * idle: hand peak 3.0 m/s on entry (was 15), solver corrections 3-4 deg,
 * no capsule excess above 4 mm, the forearms lifting the breast underside
 * ~40 mm through the tissue pass, the breast tip swinging 28 mm at most and
 * back within 1 mm 30 frames after release. Hands ~9 cm apart at world
 * y ~1.16. Outlines are sovereign: this is the clasp this bust allows. */
GESTURE_ARM_RECIPES.shy = {
  left: {
    upper: { swing: 0.25, roll: -0.3, twist: 0.4, rollSigned: true },
    elbow: 1.9,
    aimHandOffset: { target: { x: 0.02, y: 0.185, z: 0.16 }, pole: { x: 0.3, y: -0.5, z: -0.05 } },
    aimHandOn: { region: "underBust" },
    wrist: { swing: 0.2, roll: 0.2, twist: 0.2 },
  },
  right: {
    upper: { swing: 0.25, roll: 0.3, twist: -0.4, rollSigned: true },
    elbow: 1.9,
    aimHandOffset: { target: { x: -0.02, y: 0.155, z: 0.16 }, pole: { x: -0.3, y: -0.5, z: -0.05 } },
    aimHandOn: { region: "underBust" },
    wrist: { swing: 0.2, roll: -0.2, twist: -0.2 },
  },
};

/* GUARD IS A PLACE TOO (2026-09-10). The Euler guard (upper roll 1.4
 * across the chest) put the upper arms through the breasts like shy did:
 * 14.7 m/s on entry, the right arm pinned at the solver's guard with 17 mm
 * of excess at the hold. Now: palms up and out in front of the collarbones,
 * elbows down and forward -- a fend-off -- authored as hand targets. Hold
 * measured clean: corrections 4-5 deg, no capsule excess, nothing inside
 * the breast. */
GESTURE_ARM_RECIPES.guard = {
  left: {
    upper: { swing: 0.6, roll: -0.2, twist: 0.3, rollSigned: true },
    elbow: 2.0,
    aimHandOffset: { target: { x: 0.09, y: 0.5, z: 0.24 }, pole: { x: 0.3, y: -0.45, z: 0.15 } },
    wrist: { swing: -0.6, roll: 0.3, twist: 0.4 },
  },
  right: {
    upper: { swing: 0.6, roll: 0.2, twist: -0.3, rollSigned: true },
    elbow: 2.0,
    aimHandOffset: { target: { x: -0.09, y: 0.5, z: 0.24 }, pole: { x: -0.3, y: -0.45, z: 0.15 } },
    wrist: { swing: -0.6, roll: -0.3, twist: -0.4 },
  },
};


/** Slump: shoulders dropped, arms hanging heavy and a little forward. */
// Slump — heavy hang, shoulders dropped (not open gesture hands).
GESTURE_ARM_RECIPES.slump = {
  left:  { shoulder: { swing: -0.28, roll: 0.08, twist: 0, rollSigned: true },
           upper: { swing: 0.08, roll: 0.05, twist: 0.08, rollSigned: true },
           elbow: 0.55, wrist: { swing: 0.28 } },
  right: { shoulder: { swing: -0.28, roll: -0.08, twist: 0, rollSigned: true },
           upper: { swing: 0.06, roll: -0.05, twist: -0.08, rollSigned: true },
           elbow: 0.52, wrist: { swing: 0.28 } },
};

// Curious — light right-hand inquire gesture + hang left.
/* CURIOUS, NOT THINKING (2026-09-10, Jasper: "the chest one looks like
 * thinking not curious"). The old arm brought the hand to the chin. A
 * chest tap now gets an open hand turned up in front of the chest -- "hm?"
 * -- elbow at the side, authored as a hand target. */
GESTURE_ARM_RECIPES.curious = {
  left: LEFT_HANG,
  right: {
    upper: { swing: 0.3, roll: -0.2, twist: 0.2, rollSigned: true },
    elbow: 0.3,
    forearmTwist: 1.2,
    aimHandOffset: { target: { x: -0.12, y: 0.26, z: 0.14 }, pole: { x: -0.4, y: -0.45, z: 0.05 } },
    wrist: { swing: -0.5, roll: 0.1, twist: -1.4 },
  },
};

/* SPEAK had a recipe but measured 0.018 m of arm travel -- less than `rest`
 * (0.019) and two orders below `think` (0.408), i.e. she talked with her arms
 * completely still. Opened the leading arm to a real conversational gesture;
 * the trailing arm stays near hang so it reads as one-sided, not a shrug. */
GESTURE_ARM_RECIPES.speak = {
  left:  { upper: { swing: 0.82, roll: 0.28, twist: 0.18, rollSigned: true },
           elbow: 1.05, wrist: { swing: 0.14, twist: 0.20 } },
  right: { upper: { swing: 0.22, roll: -0.14, twist: -0.10, rollSigned: true },
           elbow: 0.52, wrist: { swing: 0.08 } },
};

GESTURE_ARM_RECIPES.wave = {
  // Trained vs Mixamo Waving 3/4: shoulder-high, lateral open hand, bent elbow
  // (prior ML swing 2.4 read too high/forward; Mixamo is side-wave near head).
  left: LEFT_HANG,
  right: {
    shoulder: { swing: 0.28, roll: 0.42, twist: 0, rollSigned: true },
    upper: { swing: 1.72, roll: 0.48, twist: -0.38, rollSigned: true },
    elbow: 1.48,
    forearmTwist: 0.28,
    wrist: { swing: -0.18, roll: 0.42, twist: 0.12 },
  },
};














































































































































// POINT — two-bone IK hand → mid-chest forward (3/4 must not be side-T).
// FAIL: pure pose |x|~0.43; aimArm +Y → salute at head.
GESTURE_ARM_RECIPES.point = {
  left: LEFT_HANG,
  right: {
    shoulder: { swing: 0.12, roll: 0.1, twist: 0, rollSigned: true },
    upper: { swing: 1.2, roll: 0.1, twist: -0.35, rollSigned: true },
    elbow: 0.55,
    forearmTwist: -0.2,
    aimHand: "forward",
    wrist: { swing: -0.2, roll: 0.05, twist: -0.1 },
  },
};














































































































































GESTURE_ARM_RECIPES.fistBump = {
  // Mid fist toward partner. Mixamo Punching is a full punch — do NOT copy.
  // Keep ~90° elbow, palm-up, slight forward (3/4 PASS).
  left: LEFT_HANG,
  right: {
    shoulder: { swing: 0.14, roll: 0.14, twist: 0, rollSigned: true },
    upper: { swing: 1.4, roll: 0.16, twist: -0.32, rollSigned: true },
    elbow: 1.28,
    forearmTwist: 0.72,
    wrist: { swing: -0.06, roll: 1.12, twist: 0.42 },
  },
};

// Standing Greeting Mixamo → soft bow-greet (not overhead highFive).
// highFive recipe stays overhead; use pose "bow" / optional greet later.
// Documented in MIXAMO_TRAIN_GESTURES.md.













































































































































/* THINK IS A PLACE ON THIS CHEST (2026-11-10). The library Euler
 * ("hand to chin") was tuned on the original rest. On a stature-scaled
 * Blender VRM (~0.83) with different rests and bust bones, the same angles
 * put the right hand through the opposite upper chest. The hold is kept as
 * a hand-on-chest; the target is the measured surface, not a metre offset. */
GESTURE_ARM_RECIPES.think = {
  left: LEFT_HANG,
  right: {
    upper: { swing: 0.3, roll: 0.25, twist: -0.35, rollSigned: true },
    elbow: 1.65,
    aimHandOn: { region: "upperChest" },
    wrist: { swing: -0.2, roll: -0.15, twist: -0.2 },
  },
};

export const GESTURE_POSE_IDS = new Set(Object.keys(GESTURE_ARM_RECIPES));

/**
 * Aim bone so bone→child points along a character-space direction.
 * R_world_new = R_root · R_aim_char · R_root⁻¹ · R_world_old
 * @returns {boolean}
 */
export function aimBone(rig, boneKey, childKey, dir, weight = 1, exact = false) {
  if (!rig || !dir || weight < 1e-3) return false;
  const bone = rig.bones[boneKey];
  const child = rig.bones[childKey];
  if (!bone || !child || !rig.root) return false;

  bone.updateWorldMatrix(true, false);
  child.updateWorldMatrix(true, false);
  bone.getWorldPosition(_vA);
  child.getWorldPosition(_vB);
  _vCur.copy(_vB).sub(_vA);
  if (_vCur.lengthSq() < 1e-10) return false;
  _vCur.normalize();

  rig.root.getWorldQuaternion(_qRoot);
  // exact=true: qRootInv must NOT alias _qTmp — bone.getWorldQuaternion(_qTmp)
  // below overwrites it before use, so the documented
  // R_root·R_aim·R_root⁻¹·R_old actually computes R_root·R_aim·R_old·R_old.
  // Iterated every frame the broken math still converged near the aim,
  // which masked it — but a single application (post-seed, 2026-08-12)
  // left highFive at a right angle and celebrate 135° bent.
  // exact=false (default) KEEPS the aliased legacy math on purpose: every
  // aimForearm recipe (handsHips, shy, guard) was visually tuned against
  // it — correcting it globally put her hands out wide instead of on her
  // hips (baseline comparison 2026-08-12). Only straightenElbow, whose
  // history-free seed removed the convergence iteration, needs the truth.
  const qRootInv = exact ? _qRoot.clone().invert() : _qTmp.copy(_qRoot).invert();
  _vCur.applyQuaternion(qRootInv);

  _vDes.set(dir.x || 0, dir.y || 0, dir.z || 0);
  if (_vDes.lengthSq() < 1e-10) return false;
  _vDes.normalize();

  _qAim.setFromUnitVectors(_vCur, _vDes);
  if (weight < 0.999) {
    const id = new THREE.Quaternion();
    _qAim.copy(id.slerp(_qAim, weight));
  }

  bone.getWorldQuaternion(_qTmp);
  const qWorldNew = _qRoot.clone().multiply(_qAim).multiply(qRootInv).multiply(_qTmp);

  if (bone.parent) {
    bone.parent.getWorldQuaternion(_qTmp);
    qWorldNew.premultiply(_qTmp.invert());
  }
  bone.quaternion.copy(qWorldNew);
  bone.updateWorldMatrix(false, false);
  return true;
}

/** Aim upper arm only (bone Arm → ForeArm). */
export function aimArm(rig, side, dir, weight = 1) {
  return aimBone(rig, side + "Arm", side + "ForeArm", dir, weight);
}

/**
 * Aim upper + forearm as one straight chain toward dir (high five).
 * Order: upper first, then forearm, so elbow does not re-fold.
 */
export function aimArmChain(rig, side, dir, weight = 1) {
  const a = aimBone(rig, side + "Arm", side + "ForeArm", dir, weight);
  const b = aimBone(rig, side + "ForeArm", side + "Hand", dir, weight);
  return a || b;
}

/**
 * Two-bone IK: Arm → ForeArm → Hand toward a character-space target point.
 * Target/pole offsets are applied from a root anchor (hips or root).
 * @returns {boolean}
 */
export function aimHandToCharOffset(rig, side, targetOff, poleOff, weight = 1) {
  if (!rig || weight < 1e-3) return false;
  const arm = rig.bones[side + "Arm"];
  const forearm = rig.bones[side + "ForeArm"];
  const hand = rig.bones[side + "Hand"];
  const anchor = rig.bones.hips || rig.root;
  if (!arm || !forearm || !hand || !anchor || !rig.root) return false;

  anchor.updateWorldMatrix(true, false);
  arm.updateWorldMatrix(true, false);
  rig.root.updateWorldMatrix(true, false);
  rig.root.getWorldQuaternion(_qRoot);

  anchor.getWorldPosition(_vChin);
  _vDes.set(targetOff.x || 0, targetOff.y || 0, targetOff.z || 0);
  if (settings.eye_hand_fix && rig.root) {
    const sc = rig.root.getWorldScale(_vSh).x;
    if (sc > 1e-4) _vDes.multiplyScalar(sc);
  }
  _vDes.applyQuaternion(_qRoot);
  _vChin.add(_vDes);

  arm.getWorldPosition(_vA);
  _vPole.copy(_vA);
  _vDes.set(poleOff.x || 0, poleOff.y || 0, poleOff.z || 0);
  _vDes.applyQuaternion(_qRoot);
  _vPole.add(_vDes);

  return _observedIK(rig, side, arm, forearm, hand, _vChin, _vPole, weight);
}

/** Scratch for the world-point reach. Reused; no per-frame allocation. */
const _vReachTgt = new THREE.Vector3();
const _vReachPole = new THREE.Vector3();
const _vSh = new THREE.Vector3();
const _vEl = new THREE.Vector3();
const _vHa = new THREE.Vector3();
const _vDir = new THREE.Vector3();

/**
 * How far this arm can actually reach, in metres, measured from the rig.
 *
 * Bone-to-bone distances, because those are rigid: they do not change when the
 * arm rotates, so this is the true chain length whatever pose she is in. NOT
 * shoulder-to-hand in the current pose, and not a fraction of stature -- the
 * legs in this codebase were once measured as pelvis height and overestimated
 * the chain by 16%, which is exactly this mistake one limb over.
 */
export function armLength(rig, side) {
  if (!rig || !rig.bones) return 0;
  const arm = rig.bones[side + "Arm"];
  const forearm = rig.bones[side + "ForeArm"];
  const hand = rig.bones[side + "Hand"];
  if (!arm || !forearm || !hand) return 0;
  arm.updateWorldMatrix(true, false);
  forearm.updateWorldMatrix(true, false);
  hand.updateWorldMatrix(true, false);
  arm.getWorldPosition(_vSh);
  forearm.getWorldPosition(_vEl);
  hand.getWorldPosition(_vHa);
  return _vSh.distanceTo(_vEl) + _vEl.distanceTo(_vHa);
}

/**
 * Reach for a point in the WORLD, and say honestly whether it was reached.
 *
 * This is the one thing every other function here could not do: take a place
 * nobody wrote down in advance. It is what makes the difference between
 * performing a reach and reaching for something.
 *
 * @param {object} rig
 * @param {"left"|"right"} side
 * @param {THREE.Vector3} worldPoint  where the hand should go
 * @param {object} [opts] weight, and `margin` (how much elbow bend to keep)
 * @returns {{ok:boolean, reached:boolean, shortfall:number, error:number,
 *            reach:number, distance:number}}
 *   reached  — the point was inside the envelope and the hand went to it
 *   shortfall— metres beyond her reach; 0 when she got there
 *   error    — how far the hand ended up from where it was asked
 */
export function reachToPoint(rig, side, worldPoint, opts = {}) {
  const out = { ok: false, reached: false, shortfall: 0, error: 0, reach: 0, distance: 0 };
  if (!rig || !rig.bones || !worldPoint
      || ![worldPoint.x, worldPoint.y, worldPoint.z].every(Number.isFinite)) return out;
  const weight = typeof opts.weight === "number" ? opts.weight : 1;
  if (!Number.isFinite(weight) || weight < 1e-3 || weight > 1) return out;
  const arm = rig.bones[side + "Arm"];
  const forearm = rig.bones[side + "ForeArm"];
  const hand = rig.bones[side + "Hand"];
  if (!arm || !forearm || !hand || !rig.root) return out;

  arm.updateWorldMatrix(true, false);
  arm.getWorldPosition(_vSh);
  const reach = armLength(rig, side);
  if (!Number.isFinite(reach) || reach <= 1e-4) return out;
  // Never let the elbow lock straight. A fully extended arm is at the edge of
  // its range, reads as a lunge, and is where the soft-elbow rest correction
  // fights hardest.
  const margin = typeof opts.margin === "number" ? opts.margin : 0.97;
  if (!Number.isFinite(margin) || margin <= 0 || margin > 1) return out;
  const envelope = reach * margin;

  _vReachTgt.copy(worldPoint);
  _vDir.copy(_vReachTgt).sub(_vSh);
  const dist = _vDir.length();
  out.reach = +reach.toFixed(4);
  out.distance = +dist.toFixed(4);
  if (dist < 1e-4) return out;

  /* BEYOND MY ARM. Not an error and not a silent miss: I extend toward it as
   * far as I go and report how far short I am. That is what an arm does, and
   * the shortfall is something I can act on -- stepping closer is a real
   * answer to not being able to reach. twoBoneIK cannot tell me this itself;
   * it hits anything reachable with zero error, so an unreachable target just
   * comes back as a hand in the wrong place with no explanation. */
  if (dist > envelope) {
    out.shortfall = +(dist - envelope).toFixed(4);
    _vReachTgt.copy(_vDir).multiplyScalar(envelope / dist).add(_vSh);
  }

  /* THE ELBOW HAS TO BE TOLD WHERE TO GO. Without a pole it can sit anywhere
   * on a circle about the shoulder-to-hand axis, and it will pick somewhere no
   * shoulder does. Below and outboard, which is where a human elbow sits for a
   * forward reach. rig.lateral carries which way "out" is on this rig -- it is
   * measured per rig rather than assumed, and right is typically -1. */
  const lat = (rig.lateral && rig.lateral[side]) || (side === "right" ? -1 : 1);
  _vReachPole.set(lat * 0.45, -0.5, -0.25);
  rig.root.updateWorldMatrix(true, false);
  rig.root.getWorldQuaternion(_qRoot);
  _vReachPole.applyQuaternion(_qRoot).add(_vSh);

  const ok = _observedIK(rig, side, arm, forearm, hand,
                         _vReachTgt, _vReachPole, weight);
  out.ok = !!ok;
  if (ok) {
    hand.updateWorldMatrix(true, false);
    hand.getWorldPosition(_vHa);
    out.error = +_vHa.distanceTo(_vReachTgt).toFixed(4);
    out.reached = out.shortfall <= 1e-4 && Number.isFinite(out.error) && out.error < 0.04;
  }
  return out;
}

/**
 * Two-bone IK hand → chin (think).
 * Target: head world + char offset (down + slightly forward).
 */
export function aimHandToChin(rig, side, weight = 1) {
  if (!rig || weight < 1e-3) return false;
  const arm = rig.bones[side + "Arm"];
  const forearm = rig.bones[side + "ForeArm"];
  const hand = rig.bones[side + "Hand"];
  const head = rig.bones.head;
  if (!arm || !forearm || !hand || !head) return false;

  head.updateWorldMatrix(true, false);
  arm.updateWorldMatrix(true, false);
  head.getWorldPosition(_vChin);

  // Chin ≈ below head center, slightly forward. First pass (y=-0.11) put hand
  // over cheek; lower so fingertip rests under chin, not face-cover.
  if (rig.root) {
    rig.root.updateWorldMatrix(true, false);
    rig.root.getWorldQuaternion(_qRoot);
    _vDes.set(
      side === "right" ? -0.02 : 0.02,
      -0.15,
      0.09
    );
    _vDes.applyQuaternion(_qRoot);
    _vChin.add(_vDes);
  } else {
    _vChin.y -= 0.15;
  }

  // Pole: elbow slightly outboard + down so arm does not lock vertical over face.
  arm.getWorldPosition(_vA);
  _vPole.copy(_vA);
  if (rig.root) {
    _vDes.set(side === "right" ? -0.35 : 0.35, -0.05, 0.2);
    _vDes.applyQuaternion(_qRoot);
    _vPole.add(_vDes);
  } else {
    _vPole.x += side === "right" ? -0.35 : 0.35;
    _vPole.z += 0.2;
  }

  return _observedIK(rig, side, arm, forearm, hand, _vChin, _vPole, weight);
}

/**
 * Point/reach: hand to a point in front of mid-chest (character +Z).
 * 3/4 FAIL without this: pure pose reads side-T; aimArm +Y salute.
 */
export function aimHandForward(rig, side, weight = 1) {
  // From hips: up ~0.35m (mid chest), forward 0.42m, slight toward side.
  const lat = side === "right" ? -0.08 : 0.08;
  return aimHandToCharOffset(
    rig,
    side,
    { x: lat, y: 0.38, z: 0.45 },
    { x: side === "right" ? -0.4 : 0.4, y: 0.2, z: 0.15 },
    weight
  );
}

/**
 * Keep upper-arm pose; only un-fold the elbow.
 * Soft-elbow rest correction aims forearm slightly forward; that made highFive
 * look like a hand-at-face on the side view. Align forearm→hand with the
 * current upper→forearm world direction.
 */
export function straightenElbow(rig, side, weight = 1) {
  if (!rig || weight < 1e-3) return false;
  const arm = rig.bones[side + "Arm"];
  const forearm = rig.bones[side + "ForeArm"];
  const hand = rig.bones[side + "Hand"];
  if (!arm || !forearm || !hand || !rig.root) return false;

  arm.updateWorldMatrix(true, false);
  forearm.updateWorldMatrix(true, false);
  arm.getWorldPosition(_vA);
  forearm.getWorldPosition(_vB);
  // upper limb direction in world
  _vDes.copy(_vB).sub(_vA);
  if (_vDes.lengthSq() < 1e-10) return false;
  _vDes.normalize();

  // to character space
  rig.root.getWorldQuaternion(_qRoot);
  _vDes.applyQuaternion(_qTmp.copy(_qRoot).invert());

  // History-free seed BEFORE the aim. aimBone composes a minimal rotation
  // onto whatever the bone already carries, and its fixed-point set is a
  // CIRCLE — any roll about the aim direction satisfies it — so the roll
  // the previous take left on the forearm persisted through every later
  // frame: celebrate settled at 0° or 17.6° depending on what ran two
  // takes earlier (lab 2026-08-12; 58.2–156.2° measured 2026-08-05).
  // poseFollow REPLACES the forearm's orientation (follows the upper arm),
  // which both collapses the circle to one point and lands the aim near
  // its target so the near-180° setFromUnitVectors singularity never
  // engages. The 2026-08-05 attempt failed because poseFollow REPLACED the
  // aim; this seeds and then still aims — applyArmRecipe's own trick
  // ("Seed with upper pose so aim has a non-singular start").
  if (typeof rig.poseFollow === "function") {
    rig.poseFollow(side + "ForeArm", 0, 0, 0);
    forearm.updateWorldMatrix(true, false);
  }

  return aimBone(rig, side + "ForeArm", side + "Hand", {
    x: _vDes.x,
    y: _vDes.y,
    z: _vDes.z,
  }, weight, true);
}

/**
 * Apply one arm recipe to Rig.
 * @param {object} rig Astra Rig
 * @param {"left"|"right"} side
 * @param {ArmRecipe} recipe
 * @param {number} weight 0..1
 */
export function applyArmRecipe(rig, side, recipe, weight = 1) {
  if (!rig || !recipe || weight < 1e-3) return;
  const w = Math.max(0, Math.min(1, weight));
  const pre = side; // left | right
  // lateral only used when roll is authored as "outward magnitude"
  const lat = (rig.lateral && rig.lateral[side]) || (side === "left" ? 1 : -1);

  if (recipe.shoulder && rig.bones[pre + "Shoulder"]) {
    const s = recipe.shoulder;
    const sRoll = (s.roll || 0) * (s.rollSigned ? 1 : lat);
    rig.pose(pre + "Shoulder", (s.swing || 0) * w, sRoll * w, (s.twist || 0) * w);
  }

  // Prefer character-space aim for overhead gestures (highFive).
  let aimed = false;
  if (recipe.aim && rig.bones[pre + "Arm"] && rig.bones[pre + "ForeArm"]) {
    // Seed with upper pose so aim has a non-singular start.
    if (recipe.upper) {
      const u = recipe.upper;
      const roll = (u.roll || 0) * (u.rollSigned ? 1 : lat);
      rig.pose(pre + "Arm", (u.swing || 0) * w, roll * w, (u.twist || 0) * w);
    }
    if (recipe.aimChain) {
      // Straight arm up: do NOT re-pose forearm after this (soft-elbow correction
      // was folding highFive into a face-hand silhouette on side view).
      aimed = aimArmChain(rig, side, recipe.aim, w);
    } else {
      aimed = aimArm(rig, side, recipe.aim, w);
    }
  }
  if (!aimed && recipe.upper && rig.bones[pre + "Arm"]) {
    const u = recipe.upper;
    const roll = (u.roll || 0) * (u.rollSigned ? 1 : lat);
    rig.pose(pre + "Arm", (u.swing || 0) * w, roll * w, (u.twist || 0) * w);
  }
  // Skip recipe elbow when aimChain already straightened the forearm.
  // aimHand (chin IK) still seeds elbow then overwrites via twoBoneIK.
  if (!recipe.aimChain && !recipe.aimForearm && rig.bones[pre + "ForeArm"]) {
    // elbowNoCorrection: allow near-zero flex (overhead cheer). Soft floor
    // was forcing ≥0.1 rad and re-folding hands into the face.
    const floor = recipe.elbowNoCorrection ? 0.0 : recipe.aim ? 0.05 : 0.1;
    const flex = Math.max(floor, recipe.elbow != null ? recipe.elbow : 0.28);
    const twist = (recipe.forearmTwist || 0) * w;
    if (recipe.elbowNoCorrection && typeof rig.poseNoCorrection === "function") {
      rig.poseNoCorrection(pre + "ForeArm", flex * w, 0, twist);
    } else {
      rig.pose(pre + "ForeArm", flex * w, 0, twist);
    }
  }
  // Aim forearm→hand (handsHips: down to waist after upper abduce seed).
  if (recipe.aimForearm && !recipe.aimHand && rig.bones[pre + "ForeArm"] && rig.bones[pre + "Hand"]) {
    if (recipe.elbow != null) {
      const flex = Math.max(0.2, recipe.elbow);
      rig.pose(pre + "ForeArm", flex * w, 0, (recipe.forearmTwist || 0) * w);
    }
    aimBone(rig, pre + "ForeArm", pre + "Hand", recipe.aimForearm, w);
  }
  // Hand targets via two-bone IK after seed upper+elbow.
  if (recipe.aimHand === "chin") {
    aimHandToChin(rig, side, w);
  } else if (recipe.aimHand === "forward") {
    aimHandForward(rig, side, w);
  } else if (recipe.aimHandOffset) {
    /* A hand told WHERE to be (2026-09-09): character-space metres, target
     * from the hips, pole (where the elbow points) from the shoulder. This is
     * how a pose whose whole meaning is where the hands rest -- shy, hands
     * at the sternum -- gets authored as geometry instead of Euler guesswork
     * that lands the forearms in the breasts. */
    if (recipe.aimHandOn && settings.eye_hand_fix) {
      const p = chestContactWorld(rig, side, recipe.aimHandOn.region || "underBust");
      if (p) reachToPoint(rig, side, p, { weight: w, margin: 0.08 });
      else {
        const a = recipe.aimHandOffset || {};
        if (a && (a.target || a.pole)) aimHandToCharOffset(rig, side, a.target || {}, a.pole || {}, w);
      }
    } else {
      const a = recipe.aimHandOffset;
      aimHandToCharOffset(rig, side, a.target || {}, a.pole || {}, w);
    }
  }
  if (recipe.wrist && rig.bones[pre + "Hand"]) {
    const wr = recipe.wrist;
    // poseFollow, not pose: these recipes run AFTER aimHand/aimForearm have
    // moved the forearm, so an absolute character-space hand orientation
    // breaks the wrist by up to 107 deg (see Rig.poseFollow).
    const put = rig.poseFollow ? rig.poseFollow.bind(rig) : rig.pose.bind(rig);
    // Palm-turning is forearm pronation/supination, not a wrist motion — send
    // it to the forearm so the wrist stays straight (see Rig.twistAxial).
    if (wr.twist && rig.twistAxial) {
      rig.twistAxial(pre + "ForeArm", pre + "Hand", (wr.twist || 0) * w);
    }
    put(
      pre + "Hand",
      (wr.swing || 0) * w,
      (wr.roll || 0) * w,
      rig.twistAxial ? 0 : (wr.twist || 0) * w
    );
  }
}

/**
 * Apply both arms for a pose id if a recipe exists.
 * @returns {boolean} true if recipe applied
 */
/**
 * Optional ML-calibrated overrides loaded from /static/js/astra_arm_ml_recipes.json
 * (written by runs/arm_ml_calibrate.py). Fetched once; falls back to static recipes.
 */
let _mlRecipes = null;
let _mlLoad = null;
export function loadMlRecipes() {
  if (_mlRecipes) return Promise.resolve(_mlRecipes);
  if (_mlLoad) return _mlLoad;
  _mlLoad = fetch("/static/js/astra_arm_ml_recipes.json?v=" + Date.now())
    .then((r) => (r.ok ? r.json() : {}))
    .then((j) => {
      _mlRecipes = j || {};
      return _mlRecipes;
    })
    .catch(() => {
      _mlRecipes = {};
      return _mlRecipes;
    });
  return _mlLoad;
}

export function applyGestureArms(rig, poseId, weight = 1) {
  if (!rig) return false;
  let rec = GESTURE_ARM_RECIPES[poseId];
  // Prefer ML override when present (sync path: already loaded).
  if (_mlRecipes && _mlRecipes[poseId] && _mlRecipes[poseId].recipe) {
    rec = _mlRecipes[poseId].recipe;
  }
  if (!rec) return false;
  applyArmRecipe(rig, "left", rec.left, weight);
  applyArmRecipe(rig, "right", rec.right, weight);
  return true;
}

// Kick off optional ML recipe load (non-blocking).
if (typeof fetch === "function") {
  try { loadMlRecipes(); } catch (_) { /* */ }
}

export default {
  GESTURE_ARM_RECIPES,
  GESTURE_POSE_IDS,
  applyArmRecipe,
  applyGestureArms,
  aimArm,
  aimArmChain,
  aimBone,
  aimHandToChin,
  aimHandForward,
  aimHandToCharOffset,
  straightenElbow,
};
