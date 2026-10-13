/**
 * astra_vrm_pose_paths.mjs — Multi-stage pose transition paths — every move walks waypoints from the live pose.
 *
 * Ported from astra-vrm-altered.zip (src/lib/*.ts): TypeScript transpiled to
 * ESM with module specifiers rewritten to /static/js/ paths.
 */
import {
  POSES,
  blendBones
} from "/static/js/astra_vrm_poses.mjs";
const HANG = 1.48;
function sm(t) {
  const x = Math.max(0, Math.min(1, t));
  return x * x * (3 - 2 * x);
}
function lerp(a, b, t) {
  return a + (b - a) * t;
}
function bones(partial) {
  const base = POSES.rest.bones;
  const out = {};
  const keys = /* @__PURE__ */ new Set([
    ...Object.keys(base),
    ...Object.keys(partial)
  ]);
  for (const k of keys) {
    out[k] = {
      x: partial[k]?.x ?? base[k]?.x ?? 0,
      y: partial[k]?.y ?? base[k]?.y ?? 0,
      z: partial[k]?.z ?? base[k]?.z ?? 0
    };
  }
  return out;
}
// Library sign: upperLeg.x NEGATIVE = thighs forward (Rig maps swing=-lib.x).
// Recording 1048: positive X sat her on her heels backwards.
// Library upperLeg.x NEGATIVE = thighs forward (Rig swing = -lib.x).
const CROUCH_PREP = bones({
  hips: { x: 0.28 },
  spine: { x: 0.16 },
  chest: { x: 0.08 },
  neck: { x: 0.05 },
  head: { x: 0.03 },
  leftUpperLeg: { x: -0.65, z: 0.06 },
  rightUpperLeg: { x: -0.65, z: -0.06 },
  leftLowerLeg: { x: 1.05 },
  rightLowerLeg: { x: 1.05 },
  leftFoot: { x: 0.1 },
  rightFoot: { x: 0.1 },
  leftUpperArm: { z: -HANG * 0.85, x: 0.15, y: 0.1 },
  rightUpperArm: { z: HANG * 0.85, x: 0.15, y: -0.1 },
  leftLowerArm: { x: 0.35 },
  rightLowerArm: { x: 0.35 }
});
const SQUAT_LOW = bones({
  hips: { x: 0.35 },
  spine: { x: 0.18 },
  chest: { x: 0.08 },
  neck: { x: 0.06 },
  leftUpperLeg: { x: -1.1, z: 0.08 },
  rightUpperLeg: { x: -1.1, z: -0.08 },
  leftLowerLeg: { x: 1.55 },
  rightLowerLeg: { x: 1.55 },
  leftFoot: { x: 0.15 },
  rightFoot: { x: 0.15 },
  leftUpperArm: { z: -HANG * 0.75, x: 0.25, y: 0.15 },
  rightUpperArm: { z: HANG * 0.75, x: 0.25, y: -0.15 },
  leftLowerArm: { x: 0.4 },
  rightLowerArm: { x: 0.4 }
});
const SIT_PLANT = bones({
  hips: { x: 0.2 },
  spine: { x: 0.12 },
  chest: { x: 0.05 },
  leftUpperLeg: { x: -1.2, z: 0.08 },
  rightUpperLeg: { x: -1.2, z: -0.08 },
  leftLowerLeg: { x: 1.5 },
  rightLowerLeg: { x: 1.5 },
  leftFoot: { x: 0.12 },
  rightFoot: { x: 0.12 },
  leftUpperArm: { z: -HANG * 0.75, x: 0.12, y: 0.12 },
  rightUpperArm: { z: HANG * 0.75, x: 0.12, y: -0.12 },
  leftLowerArm: { x: 0.45 },
  rightLowerArm: { x: 0.45 }
});
const RECLINE = bones({
  hips: { x: 0.05 },
  spine: { x: 0.08 },
  chest: { x: 0.05 },
  neck: { x: 0.12 },
  head: { x: 0.08 },
  leftUpperLeg: { x: -0.35, z: 0.12 },
  rightUpperLeg: { x: -0.3, z: -0.1 },
  leftLowerLeg: { x: 0.55 },
  rightLowerLeg: { x: 0.5 },
  leftUpperArm: { z: -1, x: -0.15, y: 0.25 },
  rightUpperArm: { z: 1, x: -0.1, y: -0.2 },
  leftLowerArm: { x: 0.4 },
  rightLowerArm: { x: 0.35 }
});
const ENTER_PATHS = {
  // —— GROUND ——
  // Begin: crouch → lower hips → plant seat → settle
  sit: [
    { at: 0.28, rootY: -0.22, rootPitch: 0.03, bones: CROUCH_PREP, stage: "bend knees" },
    { at: 0.58, rootY: -0.4, rootPitch: 0.02, bones: SQUAT_LOW, stage: "lower hips" },
    { at: 0.9, rootY: -0.52, rootPitch: 0, bones: SIT_PLANT, stage: "plant seat" },
    {
      at: 1.2,
      rootY: POSES.sit.rootY,
      rootPitch: POSES.sit.rootPitch,
      bones: POSES.sit.bones,
      stage: "settle sit"
    }
  ],
  // Begin: crouch → sit-prep → recline pitch → flat on back
  // rootY ends at POSES.lay.rootY (~-0.80). With footOffsetY ≈ 0.96 the hips
  // land near 0.16 m (on the floor). Older -0.55 left hips at 0.41 m mid-air.
  lay: [
    { at: 0.3, rootY: -0.16, rootPitch: 0.06, bones: CROUCH_PREP, stage: "crouch" },
    { at: 0.58, rootY: -0.4, rootPitch: 0.12, bones: SQUAT_LOW, stage: "get down" },
    { at: 0.9, rootY: -0.64, rootPitch: 0.55, bones: SIT_PLANT, stage: "hip to floor" },
    { at: 1.28, rootY: -0.76, rootPitch: 1.15, bones: RECLINE, stage: "roll back" },
    {
      at: 1.7,
      rootY: POSES.lay.rootY,
      rootPitch: POSES.lay.rootPitch,
      bones: POSES.lay.bones,
      stage: "on back"
    }
  ],
  // Lay path then curl for sleep — final rootY slightly higher than lay so
  // RestlessSleep limb shifts do not bury a foot under the boards.
  sleep: [
    { at: 0.28, rootY: -0.16, rootPitch: 0.06, bones: CROUCH_PREP, stage: "crouch" },
    { at: 0.55, rootY: -0.4, rootPitch: 0.15, bones: SQUAT_LOW, stage: "get down" },
    { at: 0.88, rootY: -0.64, rootPitch: 0.7, bones: RECLINE, stage: "recline" },
    {
      at: 1.25,
      rootY: POSES.lay.rootY,
      rootPitch: 1.35,
      bones: POSES.lay.bones,
      stage: "on back"
    },
    {
      at: 1.75,
      rootY: POSES.sleep.rootY,
      rootPitch: POSES.sleep.rootPitch,
      bones: POSES.sleep.bones,
      stage: "curl sleep"
    }
  ],
  // Knight kneel path: weight → free right knee → plant → upright settle
  kneel: [
    {
      at: 0.28,
      rootY: -0.05,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.06, z: 0.05 },
        spine: { x: 0.05 },
        leftUpperLeg: { x: -0.15, z: 0.08 },
        rightUpperLeg: { x: -0.25, z: -0.1 },
        leftLowerLeg: { x: 0.25 },
        rightLowerLeg: { x: 0.45 },
        leftUpperArm: { z: -HANG * 0.95, x: 0.12, y: 0.12 },
        rightUpperArm: { z: HANG * 0.95, x: 0.12, y: -0.12 }
      }),
      stage: "weight shift"
    },
    {
      at: 0.65,
      rootY: -0.2,
      rootPitch: 0.02,
      bones: bones({
        hips: { x: 0.1, y: 0.03 },
        spine: { x: 0.08 },
        leftUpperLeg: { x: -0.55, z: 0.1 },
        rightUpperLeg: { x: -1.1, z: -0.08 },
        leftLowerLeg: { x: 0.9 },
        rightLowerLeg: { x: 1.85 },
        leftUpperArm: { z: -0.95, x: 0.3, y: 0.25 },
        rightUpperArm: { z: 0.95, x: 0.28, y: -0.22 },
        leftLowerArm: { x: 0.7 },
        rightLowerArm: { x: 0.65 }
      }),
      stage: "knee down"
    },
    {
      at: 1.15,
      rootY: POSES.kneel.rootY,
      rootPitch: POSES.kneel.rootPitch,
      bones: POSES.kneel.bones,
      stage: "kneel settle"
    }
  ],
  // —— GESTURES ——
  // Wave: get the arm UP early — old "lift elbow" kept z≈0.8 (still hanging)
  // so the recording only showed a slight side arm.
  wave: [
    {
      at: 0.18,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.04, y: 0.06 },
        rightShoulder: { z: 0.18 },
        rightUpperArm: { z: 0.55, x: -1.1, y: -0.25 },
        rightLowerArm: { x: 0.7 },
        leftUpperArm: { z: -HANG, x: 0.05 }
      }),
      stage: "lift elbow"
    },
    {
      at: 0.38,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.04, y: 0.1 },
        head: { y: 0.1, x: -0.04 },
        rightShoulder: { z: 0.22 },
        rightUpperArm: { z: 0.1, x: -1.65, y: -0.28 },
        rightLowerArm: { x: 0.4 },
        leftUpperArm: { z: -HANG, x: 0.05 }
      }),
      stage: "raise arm"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.wave.bones,
      stage: "wave hold"
    }
  ],
  // Begin: soft hinge → deep fold → hold bow
  // Arms MUST counter-rotate as the torso folds. Local +x on upper arms
  // (relative hang) becomes world-up once chest tips forward ~1.25 rad —
  // measured hands at head height. Negative x keeps hands toward the floor.
  bow: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.15 },
        spine: { x: 0.25 },
        chest: { x: 0.15 },
        neck: { x: 0.12 },
        head: { x: 0.12 },
        leftUpperArm: { z: -HANG * 0.92, x: -0.35, y: 0.1 },
        rightUpperArm: { z: HANG * 0.92, x: -0.35, y: -0.1 },
        leftLowerArm: { x: 0.15 },
        rightLowerArm: { x: 0.15 }
      }),
      stage: "hinge"
    },
    {
      at: 0.55,
      rootY: -0.02,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.4 },
        spine: { x: 0.55 },
        chest: { x: 0.35 },
        neck: { x: 0.25 },
        head: { x: 0.28 },
        leftUpperArm: { z: -HANG * 0.9, x: -0.7, y: 0.12 },
        rightUpperArm: { z: HANG * 0.9, x: -0.7, y: -0.12 },
        leftLowerArm: { x: 0.12 },
        rightLowerArm: { x: 0.12 }
      }),
      stage: "fold"
    },
    {
      at: 0.72,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.bow.bones,
      stage: "bow hold"
    }
  ],
  // —— SOCIAL CONTACT ——
  // Fist bump: load → raise fist → contact hold
  // Import 45z + palm-up vetting: load → raise knuckles forward → palm-up contact
  fistBump: [
    {
      at: 0.18,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.06, y: -0.04 },
        chest: { x: 0.03 },
        head: { x: -0.03, y: -0.04 },
        rightUpperArm: { z: HANG * 0.7, x: -0.35, y: -0.25 },
        rightLowerArm: { x: 0.7 },
        rightHand: { x: 0.1, y: 0.35, z: -0.1 },
        leftUpperArm: { z: -HANG, x: 0.05 }
      }),
      stage: "load arm"
    },
    {
      at: 0.38,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.1, y: -0.06 },
        chest: { x: 0.06 },
        head: { x: -0.04, y: -0.06 },
        rightUpperArm: { z: 0.7, x: -0.85, y: -0.45 },
        rightLowerArm: { x: 0.5 },
        // palm-up bias during raise (import silhouette + orientation gate)
        rightHand: { x: 0.15, y: 0.55, z: -0.15 },
        leftUpperArm: { z: -HANG * 0.9, x: 0.08 }
      }),
      stage: "raise fist"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.fistBump.bones,
      stage: "contact"
    }
  ],
  highFive: [
    {
      at: 0.2,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.04 },
        rightUpperArm: { z: HANG * 0.5, x: -0.6, y: -0.2 },
        rightLowerArm: { x: 0.5 },
        leftUpperArm: { z: -HANG, x: 0.05 }
      }),
      stage: "lift"
    },
    {
      at: 0.4,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.06 },
        rightUpperArm: { z: 0.35, x: -1.25, y: -0.3 },
        rightLowerArm: { x: 0.25 },
        leftUpperArm: { z: -HANG * 0.95, x: 0.05 }
      }),
      stage: "raise palm"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.highFive.bones,
      stage: "high five"
    }
  ],
  // Begin: crouch load → explode arms up
  celebrate: [
    {
      at: 0.24,
      rootY: -0.04,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.12 },
        spine: { x: 0.1 },
        leftUpperLeg: { x: 0.2 },
        rightUpperLeg: { x: 0.2 },
        leftLowerLeg: { x: 0.35 },
        rightLowerLeg: { x: 0.35 },
        leftUpperArm: { z: -HANG * 0.9, x: 0.2 },
        rightUpperArm: { z: HANG * 0.9, x: 0.2 }
      }),
      stage: "load"
    },
    {
      at: 0.48,
      rootY: 0.04,
      rootPitch: 0,
      bones: bones({
        hips: { x: -0.08 },
        spine: { x: -0.1 },
        head: { x: -0.12 },
        leftUpperArm: { z: -0.35, x: -1.4, y: 0.15 },
        rightUpperArm: { z: 0.35, x: -1.4, y: -0.15 },
        leftLowerArm: { x: 0.3 },
        rightLowerArm: { x: 0.3 }
      }),
      stage: "arms up"
    },
    {
      at: 0.65,
      rootY: POSES.celebrate.rootY,
      rootPitch: 0,
      bones: POSES.celebrate.bones,
      stage: "celebrate"
    }
  ],
  // Begin: hand rises from side → to chin
  think: [
    {
      at: 0.24,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.05 },
        neck: { x: 0.06 },
        rightUpperArm: { z: HANG * 0.5, x: -0.35, y: -0.3 },
        rightLowerArm: { x: 1 },
        leftUpperArm: { z: -HANG }
      }),
      stage: "raise hand"
    },
    {
      at: 0.45,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.08 },
        neck: { x: 0.12, y: -0.06 },
        head: { x: 0.12, y: -0.08 },
        rightUpperArm: { z: 0.7, x: -0.75, y: -0.5 },
        rightLowerArm: { x: 1.25 },
        leftUpperArm: { z: -HANG }
      }),
      stage: "to chin"
    },
    {
      at: 0.6,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.think.bones,
      stage: "think hold"
    }
  ],
  // Begin: weight forward → arm extend
  reach: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.08 },
        chest: { x: 0.06 },
        rightUpperArm: { z: HANG * 0.45, x: -0.55, y: -0.25 },
        rightLowerArm: { x: 0.5 },
        leftUpperArm: { z: -HANG }
      }),
      stage: "prep"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.reach.bones,
      stage: "reach out"
    }
  ],
  point: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { y: -0.05 },
        rightUpperArm: { z: HANG * 0.5, x: -0.4, y: -0.4 },
        rightLowerArm: { x: 0.55 },
        leftUpperArm: { z: -HANG }
      }),
      stage: "arm prep"
    },
    {
      at: 0.52,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.point.bones,
      stage: "point"
    }
  ],
  // Begin: arms out → onto hips
  handsHips: [
    {
      at: 0.3,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        leftUpperArm: { z: -1.15, x: 0.2, y: 0.35 },
        rightUpperArm: { z: 1.15, x: 0.2, y: -0.35 },
        leftLowerArm: { x: 0.7 },
        rightLowerArm: { x: 0.7 }
      }),
      stage: "elbows out"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.handsHips.bones,
      stage: "hands on hips"
    }
  ],
  shy: [
    {
      at: 0.32,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.06, y: 0.05 },
        head: { x: 0.1, y: 0.1 },
        leftUpperArm: { z: -1.1, x: 0.25, y: 0.35 },
        rightUpperArm: { z: 1.1, x: 0.25, y: -0.35 },
        leftLowerArm: { x: 0.85 },
        rightLowerArm: { x: 0.85 }
      }),
      stage: "draw in"
    },
    {
      at: 0.58,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.shy.bones,
      stage: "shy hold"
    }
  ],
  // Begin: spine → neck → head cascade
  lookLeft: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { y: 0.08 },
        chest: { y: 0.1 },
        neck: { y: 0.18 },
        head: { y: 0.2 }
      }),
      stage: "spine turn"
    },
    {
      at: 0.48,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.lookLeft.bones,
      stage: "look left"
    }
  ],
  lookRight: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { y: -0.08 },
        chest: { y: -0.1 },
        neck: { y: -0.18 },
        head: { y: -0.2 }
      }),
      stage: "spine turn"
    },
    {
      at: 0.48,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.lookRight.bones,
      stage: "look right"
    }
  ],
  // Soft prep then nod hold (nod animation adds pulse later)
  nod: [
    {
      at: 0.22,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        neck: { x: -0.06 },
        head: { x: -0.08 }
      }),
      stage: "prep up"
    },
    {
      at: 0.42,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.nod.bones,
      stage: "nod"
    }
  ],
  // —— STANCE / SOCIAL ——
  // Collapse in stages
  slump: [
    {
      at: 0.35,
      rootY: -0.02,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.1 },
        spine: { x: 0.12 },
        chest: { x: 0.08 },
        neck: { x: 0.1 },
        head: { x: 0.12 },
        /* Counter-rotated slightly, so the feet stay put through the middle of
         * the entry too — not just at the end of it.
         *
         * Without these the waypoint falls back to REST_BONES' +0.04 femurs,
         * which compound with the 0.1 pelvis fold and slide her feet for the
         * middle third of the descent. Tuned by measurement and NOT by scaling
         * the final −0.20 to this stage's share of the fold: that reasoning
         * gives −0.09, and −0.09 measured 8.1 cm of travel, worse than leaving
         * it alone. The blend from REST is not linear in the thing that moves
         * feet, so the value has to be found rather than derived.
         *
         * At −0.02 peak foot travel through the whole entry is 2.7 cm, which
         * is less than the 3.8 cm her feet wander during idle itself. Below
         * the pose's own noise floor is where tuning stops.
         */
        leftUpperLeg: { x: -0.02, z: 0.06 },
        rightUpperLeg: { x: -0.02, z: -0.06 },
        leftUpperArm: { z: -HANG, x: 0.12, y: 0.15 },
        rightUpperArm: { z: HANG, x: 0.12, y: -0.15 }
      }),
      stage: "shoulders drop"
    },
    {
      at: 0.7,
      rootY: POSES.slump.rootY,
      rootPitch: 0,
      bones: POSES.slump.bones,
      stage: "slump"
    }
  ],
  guard: [
    {
      at: 0.3,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.04 },
        leftUpperLeg: { x: 0.1, z: 0.08 },
        rightUpperLeg: { x: 0.02, z: -0.06 },
        leftUpperArm: { z: -1.1, x: 0.15, y: 0.25 },
        rightUpperArm: { z: 1.1, x: 0.15, y: -0.25 },
        leftLowerArm: { x: 0.6 },
        rightLowerArm: { x: 0.6 }
      }),
      stage: "ready step"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.guard.bones,
      stage: "guard"
    }
  ],
  offer: [
    {
      at: 0.3,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.05 },
        leftUpperArm: { z: -1, x: -0.2, y: 0.2 },
        rightUpperArm: { z: 1, x: -0.2, y: -0.2 },
        leftLowerArm: { x: 0.35 },
        rightLowerArm: { x: 0.35 }
      }),
      stage: "open arms"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.offer.bones,
      stage: "offer"
    }
  ],
  listen: [
    {
      at: 0.32,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.06, y: 0.08 },
        chest: { y: 0.05 },
        neck: { y: 0.1 },
        head: { y: 0.12 }
      }),
      stage: "lean in"
    },
    {
      at: 0.55,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.listen.bones,
      stage: "listen"
    }
  ],
  speak: [
    {
      at: 0.28,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.04 },
        head: { x: -0.02 },
        leftUpperArm: { z: -HANG * 0.85, x: 0.08, y: -0.2 },
        rightUpperArm: { z: HANG * 0.9, x: 0.05 },
        leftLowerArm: { x: 0.35 }
      }),
      stage: "engage"
    },
    {
      at: 0.5,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.speak.bones,
      stage: "speak"
    }
  ],
  curious: [
    {
      at: 0.3,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        spine: { x: 0.04, y: -0.06 },
        neck: { y: -0.1 },
        head: { y: -0.12, z: 0.04 }
      }),
      stage: "tilt"
    },
    {
      at: 0.52,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.curious.bones,
      stage: "curious"
    }
  ],
  // —— LOCOMOTION / STANCE (lighter) ——
  // Begin: settle weight → ready to step
  walk: [
    {
      at: 0.22,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.04, z: -0.04 },
        spine: { x: 0.06 },
        leftUpperLeg: { x: 0.12, z: 0.04 },
        rightUpperLeg: { x: -0.08, z: -0.03 },
        leftLowerLeg: { x: 0.15 },
        rightLowerLeg: { x: 0.25 },
        leftUpperArm: { z: -HANG, x: 0.08, y: 0.15 },
        rightUpperArm: { z: HANG, x: 0.08, y: -0.2 }
      }),
      stage: "weight to lead"
    },
    {
      at: 0.42,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.walk.bones,
      stage: "walk ready"
    }
  ],
  stroll: [
    {
      at: 0.25,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.03 },
        spine: { x: 0.04 },
        leftUpperLeg: { x: 0.08 },
        rightUpperLeg: { x: -0.04 },
        leftUpperArm: { z: -HANG, x: 0.05 },
        rightUpperArm: { z: HANG, x: 0.05 }
      }),
      stage: "ease forward"
    },
    {
      at: 0.45,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.stroll.bones,
      stage: "stroll"
    }
  ],
  idle: [
    {
      at: 0.3,
      rootY: 0,
      rootPitch: 0,
      bones: bones({
        hips: { x: 0.02, z: 0.02 },
        leftUpperLeg: { x: 0.05, z: 0.03 },
        rightUpperLeg: { x: 0.03, z: -0.02 }
      }),
      stage: "settle"
    },
    {
      at: 0.5,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.idle.bones,
      stage: "idle"
    }
  ],
  rest: [
    {
      at: 0.4,
      rootY: 0,
      rootPitch: 0,
      bones: POSES.rest.bones,
      stage: "rest"
    }
  ]
};
const ENTER_DURATION_SEC = {
  rest: 0.4,
  idle: 0.5,
  walk: 0.42,
  stroll: 0.45,
  sit: 1.15,
  lay: 1.7,
  sleep: 1.75,
  think: 0.6,
  speak: 0.5,
  wave: 0.58,
  bow: 0.72,
  listen: 0.55,
  celebrate: 0.65,
  slump: 0.7,
  kneel: 1.1,
  handsHips: 0.55,
  lookLeft: 0.48,
  lookRight: 0.48,
  reach: 0.55,
  point: 0.52,
  shy: 0.58,
  curious: 0.52,
  nod: 0.42,
  guard: 0.55,
  offer: 0.55,
  // From workspace import 45z (TS vessel): social gesture enter totals
  highFive: 0.55,
  fistBump: 0.52,
};
const EXIT_DURATION_SEC = {
  lay: 1.55,
  sleep: 1.6,
  sit: 0.95, // import: slightly faster sit get-up (was 1.05)
  kneel: 1
};
const SAME_POSE_SEC = 0.28;
const PAIR_DURATION_SEC = {
  "walk>sit": 1,
  "stroll>sit": 1.05,
  "walk>lay": 1.55,
  "stroll>lay": 1.6,
  "idle>lay": 1.7,
  "rest>lay": 1.7,
  "sit>lay": 1.25, // import: more time for sit→lay rootPitch unwind
  "lay>sit": 1.05,
  "sleep>sit": 1.1,
  "sit>sleep": 1.2,
  "lay>sleep": 0.85,
  "sleep>lay": 0.7,
  "walk>wave": 0.5,
  "idle>wave": 0.58,
  "walk>bow": 0.65,
  "idle>bow": 0.72,
  "walk>highFive": 0.52,
  "idle>highFive": 0.55,
  "walk>fistBump": 0.48,
  "idle>fistBump": 0.52,
  "walk>handsHips": 0.5,
  "idle>handsHips": 0.55,
  "lay>walk": 1.65,
  "sit>walk": 1.15, // import
  "kneel>walk": 1.2,
  "lay>idle": 1.55,
  "sleep>idle": 1.6,
  "sit>idle": 0.95, // import
  "kneel>idle": 1
};
function pathTotalFromKeys(keys, fallback) {
  if (!keys?.length) return fallback;
  return Math.max(fallback, ...keys.map((k) => k.at));
}
function pathDuration(from, to) {
  if (from === to) return SAME_POSE_SEC;
  const pairKey = `${from}>${to}`;
  if (PAIR_DURATION_SEC[pairKey] != null) return PAIR_DURATION_SEC[pairKey];
  const ground = /* @__PURE__ */ new Set(["sit", "lay", "sleep", "kneel"]);
  if (ground.has(from) && !ground.has(to)) {
    return EXIT_DURATION_SEC[from] ?? 1;
  }
  // Floor↔floor needs time to unwind rootPitch from ≈π/2
  if (ground.has(from) && ground.has(to) && from !== to) {
    if ((from === "lay" || from === "sleep") && to === "sit") return 1.05;
    if (from === "sit" && (to === "lay" || to === "sleep")) return 1.15;
    return 0.9;
  }
  const keys = ENTER_PATHS[to];
  const table = ENTER_DURATION_SEC[to] ?? 0.5;
  return pathTotalFromKeys(keys, table);
}
const GROUND = /* @__PURE__ */ new Set(["sit", "lay", "sleep", "kneel"]);
const STANDING = /* @__PURE__ */ new Set([
  "idle",
  "rest",
  "walk",
  "stroll",
  "slump",
  "handsHips",
  "guard",
  "wave",
  "highFive",
  "fistBump",
  "bow",
  "think",
  "speak",
  "listen",
  "celebrate",
  "lookLeft",
  "lookRight",
  "reach",
  "point",
  "shy",
  "curious",
  "nod",
  "offer"
]);
const GET_UP_FROM_LAY = [
  // Start from the actual floor height (POSES.lay.rootY), not a stale -0.55
  // mid-air plateau. Get-up from floating height is what the video frame showed.
  {
    at: 0.35,
    rootY: POSES.lay.rootY + 0.04,
    rootPitch: 1,
    bones: RECLINE,
    stage: "roll side"
  },
  {
    at: 0.75,
    rootY: -0.38,
    rootPitch: 0.35,
    bones: SIT_PLANT,
    stage: "push to sit"
  },
  {
    at: 1.15,
    rootY: -0.18,
    rootPitch: 0.08,
    bones: CROUCH_PREP,
    stage: "stand crouch"
  },
  {
    at: 1.55,
    rootY: 0,
    rootPitch: 0,
    bones: POSES.idle.bones,
    stage: "stand"
  }
];
const GET_UP_FROM_SIT = [
  /* Phase 1 -- FLEXION MOMENTUM.
   *
   * Standing up is four phases (flexion momentum, momentum transfer,
   * extension, stabilisation). Phase 1 is the trunk pitching forward to throw
   * the centre of mass out over the feet while the seat still carries the
   * weight; only then can the hips leave it. Without it the body simply
   * translates upward, which reads as being levitated out of the chair.
   *
   * This path began at rootY -0.22, already well above the seated height, so
   * the hips started rising on the first frame: measured trunk flexion peaked
   * 0.38 s AFTER lift-off, exactly backwards. This stage holds the seat height
   * and pitches the trunk instead.
   */
  {
    at: 0.16,
    rootY: POSES.sit.rootY,
    rootPitch: 0.28,
    bones: SIT_PLANT,
    stage: "lean forward"
  },
  {
    at: 0.42,
    rootY: -0.28,
    rootPitch: 0.14,
    bones: SQUAT_LOW,
    stage: "momentum transfer"
  },
  {
    at: 0.72,
    rootY: -0.1,
    rootPitch: 0.04,
    bones: CROUCH_PREP,
    stage: "extend legs"
  },
  {
    at: 1.05,
    rootY: 0,
    rootPitch: 0,
    bones: POSES.idle.bones,
    stage: "stand"
  }
];
function stageTimings(to, fromPose) {
  let authored = ENTER_PATHS[to] ?? [];
  if (fromPose && GROUND.has(fromPose) && STANDING.has(to) && !GROUND.has(to)) {
    authored = fromPose === "lay" || fromPose === "sleep" ? GET_UP_FROM_LAY : GET_UP_FROM_SIT;
  }
  return [
    { stage: "begin", at: 0 },
    ...authored.map((k) => ({ stage: k.stage, at: k.at }))
  ];
}
/** Ground→ground: must roll rootPitch off π/2 before "sit" bones read as sitting. */
const LAY_TO_SIT = [
  {
    at: 0.35,
    rootY: -0.55,
    rootPitch: 0.9,
    bones: RECLINE,
    stage: "roll up"
  },
  {
    at: 0.7,
    rootY: -0.48,
    rootPitch: 0.2,
    bones: SIT_PLANT,
    stage: "to seat"
  },
  {
    at: 1.05,
    rootY: POSES.sit.rootY,
    rootPitch: 0,
    bones: POSES.sit.bones,
    stage: "sit"
  }
];
const SIT_TO_LAY = [
  {
    at: 0.35,
    rootY: -0.45,
    rootPitch: 0.35,
    bones: SIT_PLANT,
    stage: "lean back"
  },
  {
    at: 0.7,
    rootY: -0.62,
    rootPitch: 0.95,
    bones: RECLINE,
    stage: "recline"
  },
  {
    at: 1.1,
    rootY: POSES.lay.rootY,
    rootPitch: POSES.lay.rootPitch,
    bones: POSES.lay.bones,
    stage: "on back"
  }
];

function sampleEnterPath(to, u, from, fromPose) {
  const pose = POSES[to];
  let authored = ENTER_PATHS[to] ?? [
    {
      at: ENTER_DURATION_SEC[to] ?? 0.5,
      rootY: pose.rootY,
      rootPitch: pose.rootPitch,
      bones: pose.bones,
      stage: pose.label
    }
  ];
  // Standing get-up from floor poses
  if (fromPose && GROUND.has(fromPose) && STANDING.has(to) && !GROUND.has(to)) {
    if (fromPose === "lay" || fromPose === "sleep") {
      authored = GET_UP_FROM_LAY.map(
        (k, i2, arr) => i2 === arr.length - 1 ? { ...k, rootY: pose.rootY, rootPitch: pose.rootPitch, bones: pose.bones, stage: "stand" } : k
      );
    } else {
      authored = GET_UP_FROM_SIT.map(
        (k, i2, arr) => i2 === arr.length - 1 ? { ...k, rootY: pose.rootY, rootPitch: pose.rootPitch, bones: pose.bones, stage: "stand" } : k
      );
    }
  }
  // Floor↔floor: do not reuse the standing "sit crouch" path while rootPitch
  // is still ~π/2 — that is the horizontal-float sit in the recording.
  if (fromPose && GROUND.has(fromPose) && GROUND.has(to) && fromPose !== to) {
    if ((fromPose === "lay" || fromPose === "sleep") && to === "sit") {
      authored = LAY_TO_SIT;
    } else if (fromPose === "sit" && (to === "lay" || to === "sleep")) {
      authored = to === "sleep"
        ? [
            ...SIT_TO_LAY.slice(0, -1),
            {
              at: 1.2,
              rootY: POSES.sleep.rootY,
              rootPitch: POSES.sleep.rootPitch,
              bones: POSES.sleep.bones,
              stage: "sleep"
            }
          ]
        : SIT_TO_LAY;
    } else if ((fromPose === "lay" || fromPose === "sleep") && (to === "lay" || to === "sleep")) {
      authored = [
        {
          at: 0.55,
          rootY: pose.rootY,
          rootPitch: pose.rootPitch,
          bones: pose.bones,
          stage: pose.label
        }
      ];
    } else if (to === "kneel" || fromPose === "kneel") {
      authored = [
        {
          at: 0.35,
          rootY: (from.rootY + pose.rootY) * 0.5,
          rootPitch: pose.rootPitch * 0.5,
          bones: blendBones(from.bones || POSES.rest.bones, pose.bones, 0.5),
          stage: "shift"
        },
        {
          at: 0.85,
          rootY: pose.rootY,
          rootPitch: pose.rootPitch,
          bones: pose.bones,
          stage: pose.label
        }
      ];
    }
  }
  const keys = [
    {
      at: 0,
      rootY: from.rootY,
      rootPitch: from.rootPitch,
      rootZ: from.rootZ ?? 0,
      bones: from.bones,
      stage: "begin"
    }
  ];
  for (const k of authored) {
    // `rootZ` defaults to 0 on every authored waypoint that predates it, which
    // is all of them. Without the coalesce the lerp below hits `undefined` and
    // propagates NaN into the root position, which takes the whole skeleton
    // with it.
    keys.push({ ...k, at: Math.max(0.02, k.at), rootZ: k.rootZ ?? 0 });
  }
  const last = keys[keys.length - 1];
  last.rootY = pose.rootY;
  last.rootPitch = pose.rootPitch;
  last.rootZ = pose.rootZ ?? 0;
  last.bones = pose.bones;
  const totalSec = Math.max(last.at, 0.05);
  const norm = keys.map((k) => ({ ...k, tNorm: Math.min(1, k.at / totalSec) }));
  norm[norm.length - 1].tNorm = 1;
  const tn = Math.max(0, Math.min(1, u));
  let i = 0;
  while (i < norm.length - 2 && norm[i + 1].tNorm < tn) i++;
  const a = norm[i];
  const b = norm[i + 1] ?? a;
  const span = Math.max(1e-5, b.tNorm - a.tNorm);
  const local = sm(Math.max(0, Math.min(1, (tn - a.tNorm) / span)));
  return {
    bones: blendBones(a.bones, b.bones, local),
    rootY: lerp(a.rootY, b.rootY, local),
    rootPitch: lerp(a.rootPitch, b.rootPitch, local),
    rootZ: lerp(a.rootZ ?? 0, b.rootZ ?? 0, local),
    stage: local < 0.5 ? a.stage : b.stage,
    segment: i
  };
}
export {
  ENTER_DURATION_SEC,
  ENTER_PATHS,
  EXIT_DURATION_SEC,
  PAIR_DURATION_SEC,
  SAME_POSE_SEC,
  pathDuration,
  sampleEnterPath,
  stageTimings
};
