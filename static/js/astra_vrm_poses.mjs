/**
 * astra_vrm_poses.mjs — Pose library for the VRM vessel — 20+ named poses with transition memory.
 *
 * Ported from astra-complete.zip (src/lib/*.ts) by transpiling the
 * TypeScript to ESM and rewriting module specifiers to /static/js/ paths.
 * Behaviour is unchanged from the source package.
 */
const HANG = 1.48;
const REST_BONES = {
  hips: { x: 0.02, y: 0, z: 0 },
  spine: { x: 0.04, y: 0, z: 0 },
  chest: { x: 0.02, y: 0, z: 0 },
  neck: { x: 0, y: 0, z: 0 },
  head: { x: 0, y: 0, z: 0 },
  leftUpperLeg: { x: 0.04, z: 0.03 },
  rightUpperLeg: { x: 0.04, z: -0.03 },
  leftLowerLeg: { x: 0.08 },
  rightLowerLeg: { x: 0.08 },
  leftFoot: { x: -0.04 },
  rightFoot: { x: -0.04 },
  leftShoulder: { z: -0.05 },
  rightShoulder: { z: 0.05 },
  leftUpperArm: { z: -HANG, x: 0.05, y: 0.05 },
  rightUpperArm: { z: HANG, x: 0.05, y: -0.05 },
  leftLowerArm: { x: 0.2 },
  rightLowerArm: { x: 0.2 },
  leftHand: { x: -0.08, z: 0.05 },
  rightHand: { x: -0.08, z: -0.05 }
};
function withArms(base, left, right, lFore = 0.35, rFore = 0.35) {
  return {
    ...base,
    leftUpperArm: { z: -HANG * 0.85, ...left },
    rightUpperArm: { z: HANG * 0.85, ...right },
    leftLowerArm: { x: lFore },
    rightLowerArm: { x: rFore }
  };
}
const POSES = {
  rest: {
    id: "rest",
    label: "Rest",
    group: "stance",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: REST_BONES,
    hint: "Neutral standing base"
  },
  idle: {
    id: "idle",
    label: "Idle",
    group: "stance",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1.15,
    bones: {
      ...REST_BONES,
      // Slightly softer A-pose ready for weight-shift idle
      hips: { x: 0.015, y: 0, z: 0.02 },
      spine: { x: 0.035, y: 0, z: 0 },
      chest: { x: 0.018, y: 0, z: 0 },
      leftUpperLeg: { x: 0.05, z: 0.04 },
      rightUpperLeg: { x: 0.03, z: -0.02 },
      leftLowerLeg: { x: 0.1 },
      rightLowerLeg: { x: 0.06 },
      leftUpperArm: { z: -HANG, x: 0.04, y: 0.08 },
      rightUpperArm: { z: HANG, x: 0.04, y: -0.08 },
      leftLowerArm: { x: 0.22 },
      rightLowerArm: { x: 0.22 }
    },
    hint: "Alive idle \u2014 breath, weight shift, micro motion"
  },
  walk: {
    id: "walk",
    label: "Walk",
    group: "locomotion",
    walkBlend: 1,
    rootY: 0,
    rootPitch: 0,
    breath: 0.6,
    bones: REST_BONES,
    hint: "Footstep IK walk cycle"
  },
  stroll: {
    id: "stroll",
    label: "Stroll",
    group: "locomotion",
    walkBlend: 0.65,
    rootY: 0,
    rootPitch: 0,
    breath: 0.75,
    bones: REST_BONES,
    hint: "Easy half-speed walk"
  },
  sit: {
    id: "sit",
    label: "Sit",
    group: "ground",
    walkBlend: 0,
    // Library sign (Rig: swing=-lib.x): upperLeg.x negative → thighs forward.
    // HOTFIX 2026-08-03 video: -0.62 sank avatar / lost camera framing.
    rootY: -0.52,
    rootPitch: 0,
    breath: 0.9,
    bones: {
      ...REST_BONES,
      hips: { x: 0.18, y: 0, z: 0 },
      spine: { x: 0.1 },
      chest: { x: 0.05 },
      leftUpperLeg: { x: -1.25, z: 0.08 },
      rightUpperLeg: { x: -1.25, z: -0.08 },
      leftLowerLeg: { x: 1.55 },
      rightLowerLeg: { x: 1.55 },
      leftFoot: { x: 0.12 },
      rightFoot: { x: 0.12 },
      leftUpperArm: { z: -HANG * 0.75, x: 0.1, y: 0.12 },
      rightUpperArm: { z: HANG * 0.75, x: 0.1, y: -0.12 },
      leftLowerArm: { x: 0.45 },
      rightLowerArm: { x: 0.45 }
    },
    hint: "Seated on floor / low surface"
  },
  lay: {
    id: "lay",
    label: "Lay",
    group: "ground",
    walkBlend: 0,
    // hip_world_y ≈ footOffsetY (≈0.96) + rootY. Target hips ~0.16 m on floor.
    // rootY -0.55 left hips at ~0.41 m (horizontal float — video frame defect).
    rootY: -0.80,
    rootPitch: Math.PI / 2 - 0.08,
    breath: 0.7,
    bones: {
      hips: { x: 0, y: 0, z: 0 },
      spine: { x: 0.04 },
      chest: { x: 0.02 },
      neck: { x: 0.1 },
      head: { x: 0.05 },
      leftUpperLeg: { x: 0.08, z: 0.12 },
      rightUpperLeg: { x: 0.12, z: -0.1 },
      leftLowerLeg: { x: 0.15 },
      rightLowerLeg: { x: 0.25 },
      leftFoot: { x: 0.1 },
      rightFoot: { x: 0.1 },
      leftUpperArm: { z: -0.9, x: -0.4, y: 0.3 },
      rightUpperArm: { z: 0.9, x: -0.35, y: -0.25 },
      leftLowerArm: { x: 0.4 },
      rightLowerArm: { x: 0.35 }
    },
    hint: "On her back, relaxed"
  },
  sleep: {
    id: "sleep",
    label: "Sleep",
    group: "ground",
    walkBlend: 0,
    // Slightly higher than lay: RestlessSleep shifts limbs after settle and
    // can drive a foot under the floor if rootY is too deep. Margin ~6 cm.
    rootY: -0.76,
    rootPitch: Math.PI / 2 - 0.05,
    breath: 0.45,
    bones: {
      hips: { x: 0.05 },
      spine: { x: 0.06 },
      chest: { x: 0.03 },
      neck: { x: 0.2, y: 0.15 },
      head: { x: 0.12, y: 0.2 },
      /* Legs lying down, not held up behind her.
       *
       * These were +0.2 / +0.35 at the hip and +0.4 / +0.55 at the knee. She
       * sleeps PRONE — rootPitch is ~pi/2 about X, which maps her forward axis
       * to world DOWN and her back to world UP — so a positive x here is hip
       * EXTENSION, and extension in a face-down body lifts the leg toward the
       * ceiling. Measured with RestlessSleep neutralised so the pose was the
       * only thing writing: hip 0.208, knee 0.265, ankle 0.415, and the right
       * ankle at 0.532 against hips at 0.204. Both shins pointed near vertical.
       * The pose was not a sleep curl, it was a half-somersault.
       *
       * A small NEGATIVE x lays them down along the floor instead, and the
       * knees keep a slight bend. Chosen against the runtime rather than the
       * still: measured over every RestlessSleep position, this is the only
       * variant whose toes never go under the boards. A prettier asymmetric
       * version — one knee drawn up — put the opposite toe at −0.028 in three
       * positions out of five, because RestlessSleep's own per-position leg
       * deltas add to whatever is authored here and it curls her further.
       *
       * The asymmetry is left to RestlessSleep on purpose. It already varies
       * the legs per position, so the base pose is the neutral it composes
       * onto, and authoring a curl here fights it rather than helping.
       */
      leftUpperLeg: { x: -0.10, z: 0.15 },
      rightUpperLeg: { x: -0.10, z: -0.05 },
      leftLowerLeg: { x: 0.05 },
      rightLowerLeg: { x: 0.05 },
      leftUpperArm: { z: -0.7, x: -0.7, y: 0.5 },
      rightUpperArm: { z: 1.1, x: 0.2, y: -0.1 },
      leftLowerArm: { x: 1.1 },
      rightLowerArm: { x: 0.25 }
    },
    hint: "Side-ish sleep curl"
  },
  think: {
    id: "think",
    label: "Think",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.85,
    bones: {
      ...REST_BONES,
      spine: { x: 0.1 },
      neck: { x: 0.14, y: -0.1 },
      head: { x: 0.2, y: -0.12 },
      // Hand clearly to chin — video showed only a slight arm out
      rightShoulder: { z: 0.12 },
      rightUpperArm: { z: 0.75, x: -1.05, y: -0.65 },
      rightLowerArm: { x: 1.55 },
      rightHand: { x: -0.25, z: -0.15 },
      leftUpperArm: { z: -HANG, x: 0.05, y: 0.1 }
    },
    hint: "Hand to chin, pondering"
  },
  speak: {
    id: "speak",
    label: "Speak",
    group: "social",
    walkBlend: 0.15,
    rootY: 0,
    rootPitch: 0,
    breath: 1.1,
    bones: withArms(
      {
        ...REST_BONES,
        spine: { x: 0.05 },
        chest: { x: 0.04 },
        head: { x: -0.04 }
      },
      { x: 0.1, y: -0.35, z: -HANG * 0.75 },
      { x: 0.08, y: 0.15, z: HANG * 0.9 },
      0.45,
      0.3
    ),
    hint: "Talking with light gestures"
  },
  wave: {
    id: "wave",
    label: "Wave",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: {
      ...REST_BONES,
      spine: { x: 0.04, y: 0.12 },
      head: { y: 0.14, x: -0.05 },
      // Wave: raise but NOT highFive (x < 1.95). Strong elbow for hand-by-head.
      rightShoulder: { z: 0.3 },
      rightUpperArm: { z: 0.2, x: -1.45, y: -0.4 },
      rightLowerArm: { x: 1.2 },
      rightHand: { x: 0.15, z: -0.35, y: 0.15 },
      leftUpperArm: { z: -HANG, x: 0.04 },
      leftLowerArm: { x: 0.25 },
      leftHand: { x: -0.06, z: 0.04 }
    },
    hint: "Right arm raised to wave"
  },
  bow: {
    id: "bow",
    label: "Bow",
    group: "social",
    walkBlend: 0,
    rootY: -0.01,
    /* rootPitch is ZERO, and that is the whole fix.
     *
     * It used to be 0.38, which pitches the ENTIRE body about the root — and
     * in pose mode the root sits at hip height, so everything below the hips
     * swings backwards and upwards around it. Measured on the live rig: her
     * ankles went to z −0.38 and rose to y 0.207 against 0.098 standing, so
     * she bowed by rocking onto her toes with both feet a third of a metre
     * behind her and her centre of mass 35 cm in front of them. The side
     * capture is unambiguous — a diagonal line, falling forwards, held up
     * only by the renderer. The old comment here said "without floating
     * feet"; the feet were floating 11 cm.
     *
     * A bow is a hip hinge with a counterweight: the torso goes forward, the
     * hips go BACK, and the feet do not move. So the fold now lives in the
     * spine, `rootZ` supplies the counterweight, and the femurs are counter-
     * rotated to hold the feet where she was standing.
     */
    rootPitch: 0,
    /* Hips 10 cm back over her heels. Without this the fold alone carries her
     * centre of mass past her toes and the balance margin goes negative — a
     * pose that measures as falling over however good it looks. */
    rootZ: -0.10,
    breath: 0.7,
    bones: {
      ...REST_BONES,
      /* The fold, distributed high.
       *
       * Total matters more than placement for depth, but placement is the
       * whole difference between a bow and a hunch: 1.25 in the lumbar spine
       * read as stooping to pick something up, and moving that share up into
       * the chest gives a straighter back and a carried head at the same 39°
       * of trunk inclination. */
      hips: { x: 0.45 },
      spine: { x: 1.05 },
      chest: { x: 0.80 },
      neck: { x: 0.18 },
      head: { x: 0.20 },
      /* Femurs counter-rotated so the legs stay vertical under a pelvis that
       * has tipped and moved back. Tuned against the measurement, not the
       * geometry: it lands her ankles within 8 mm of where idle puts them. */
      leftUpperLeg: { x: -0.24, z: 0.03 },
      rightUpperLeg: { x: -0.24, z: -0.03 },
      leftUpperArm: { z: -HANG * 0.9, x: -0.9, y: 0.12 },
      rightUpperArm: { z: HANG * 0.9, x: -0.9, y: -0.12 },
      leftLowerArm: { x: 0.1 },
      rightLowerArm: { x: 0.1 }
    },
    hint: "Respectful forward bow"
  },
  listen: {
    id: "listen",
    label: "Listen",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.9,
    // 3/4 deep train: was near-idle. Stronger lean-in + head turn.
    bones: {
      ...REST_BONES,
      hips: { y: 0.06 },
      spine: { x: 0.14, y: 0.18 },
      chest: { x: 0.1, y: 0.14 },
      neck: { x: 0.08, y: 0.28 },
      head: { x: 0.06, y: 0.32 },
      leftUpperArm: { z: -HANG * 0.85, y: 0.15 },
      rightUpperArm: { z: HANG * 0.7, x: 0.2, y: -0.25 },
      rightLowerArm: { x: 0.7 }
    },
    hint: "Lean in, attentive"
  },
  celebrate: {
    id: "celebrate",
    label: "Celebrate",
    group: "gesture",
    // User rec 20260804: arms hung when celebrate selected — kill walk blend steal
    walkBlend: 0,
    rootY: 0.02,
    rootPitch: 0,
    breath: 1.2,
    bones: {
      ...REST_BONES,
      hips: { x: -0.05 },
      spine: { x: -0.08 },
      chest: { x: -0.05 },
      head: { x: -0.12 },
      // Strong library raise (x ~ -2) if recipe path misses on some models
      leftShoulder: { z: 0.15 },
      rightShoulder: { z: 0.15 },
      leftUpperArm: { z: -0.15, x: -2.0, y: 0.15 },
      rightUpperArm: { z: 0.15, x: -2.0, y: -0.15 },
      leftLowerArm: { x: 0.08 },
      rightLowerArm: { x: 0.08 },
      leftHand: { x: 0.05 },
      rightHand: { x: 0.05 }
    },
    hint: "Both arms up, joy"
  },
  slump: {
    id: "slump",
    label: "Slump",
    group: "stance",
    walkBlend: 0,
    // Heavier collapse on 3/4 (was still upright-ish). rootPitch stays 0.
    rootY: -0.04,
    rootPitch: 0,
    breath: 0.55,
    bones: {
      ...REST_BONES,
      /* The collapse, deepened — and it is only affordable because the feet
       * were fixed first.
       *
       * Measured as authored: trunk inclination 8°, head barely forward of
       * where idle puts it. The old comment here says "heavier collapse (was
       * still upright-ish)", and it was still upright-ish. There was no room
       * to deepen it because the pose was already falling over: balance
       * margin −0.54. With the femurs corrected below the margin comes back
       * to 0.75, and spending some of that buys a real droop — 22° of trunk
       * inclination, the head 20 cm forward of idle instead of 7.
       *
       * Deliberately shallower than `bow` (39°, head at y 1.35 against 1.39
       * here). A bow is something she does; a slump is something that happens
       * to her, and if the two silhouettes converge she only has one of them.
       */
      hips: { x: 0.22 },
      spine: { x: 0.52 },
      chest: { x: 0.55 },
      neck: { x: 0.44 },
      head: { x: 0.38 },
      /* Femurs counter-rotated, and this is the actual bug.
       *
       * These were +0.12, i.e. tilted forward at the hip — and the pelvis is
       * ALSO folded 0.22, which rotates the whole leg chain with it. The two
       * compound: 0.34 rad of forward leg tilt, which swings the feet
       * BACKWARDS out from under her. Measured: ankles 11 cm behind where she
       * was standing, centre of mass 7 cm past the back edge of her own feet,
       * balance margin −0.54. She was not slumping, she was toppling
       * backwards slowly enough that nobody looked.
       *
       * Unlike `bow` this needs no `rootZ`: her centre of mass hardly moves in
       * a slump (0.011 against idle's −0.016). Nothing had gone forward — the
       * ground had gone backwards. Put the feet back and the pose is balanced
       * with a margin to spare.
       */
      leftUpperLeg: { x: -0.20, z: 0.06 },
      rightUpperLeg: { x: -0.20, z: -0.06 },
      leftLowerLeg: { x: 0.22 },
      rightLowerLeg: { x: 0.22 },
      leftUpperArm: { z: -HANG * 0.92, x: 0.2, y: 0.25 },
      rightUpperArm: { z: HANG * 0.92, x: 0.2, y: -0.25 },
      leftLowerArm: { x: 0.4 },
      rightLowerArm: { x: 0.4 }
    },
    hint: "Tired, heavy posture"
  },
  kneel: {
    id: "kneel",
    label: "Kneel",
    group: "ground",
    walkBlend: 0,
    // Knight kneel: torso upright, right knee planted, left foot forward.
    // Video 1344: previous values read as a crouch-collapse from behind.
    rootY: -0.38,
    rootPitch: 0,
    breath: 0.85,
    bones: {
      ...REST_BONES,
      hips: { x: 0.12, y: 0.04, z: 0.02 },
      spine: { x: 0.08 },
      chest: { x: 0.04 },
      neck: { x: 0.04 },
      head: { x: 0.02 },
      // Right (down): thigh nearly vertical → large forward flex; shin folded under
      // lib x: upperLeg negative → Rig swing +flex (kneeling thigh)
      rightUpperLeg: { x: -1.45, z: -0.06 },
      rightLowerLeg: { x: 2.25 },
      rightFoot: { x: 0.55 },
      // Left (forward plant): thigh half-flex, shin more upright, foot flat ahead
      leftUpperLeg: { x: -0.85, z: 0.12 },
      leftLowerLeg: { x: 1.35 },
      leftFoot: { x: 0.08 },
      // Hands lightly on front thigh — readable kneel, not T-rest
      leftUpperArm: { z: -0.85, x: 0.45, y: 0.35 },
      rightUpperArm: { z: 0.85, x: 0.4, y: -0.3 },
      leftLowerArm: { x: 0.95 },
      rightLowerArm: { x: 0.9 },
      leftHand: { x: 0.15, z: 0.1 },
      rightHand: { x: 0.15, z: -0.1 }
    },
    hint: "Knight kneel — one knee down, upright torso"
  },
  handsHips: {
    id: "handsHips",
    label: "Hands on hips",
    group: "stance",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: {
      ...REST_BONES,
      spine: { x: 0.02 },
      chest: { x: -0.02 },
      leftUpperArm: { z: -0.95, x: 0.35, y: 0.55 },
      rightUpperArm: { z: 0.95, x: 0.35, y: -0.55 },
      leftLowerArm: { x: 1.1 },
      rightLowerArm: { x: 1.1 },
      leftHand: { x: 0.2, z: 0.15 },
      rightHand: { x: 0.2, z: -0.15 }
    },
    hint: "Confident akimbo"
  },
  lookLeft: {
    id: "lookLeft",
    label: "Look left",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: {
      ...REST_BONES,
      spine: { y: 0.12 },
      chest: { y: 0.15 },
      neck: { y: 0.35 },
      head: { y: 0.45, x: -0.02 }
    },
    hint: "Glance left"
  },
  lookRight: {
    id: "lookRight",
    label: "Look right",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: {
      ...REST_BONES,
      spine: { y: -0.12 },
      chest: { y: -0.15 },
      neck: { y: -0.35 },
      head: { y: -0.45, x: -0.02 }
    },
    hint: "Glance right"
  },
  reach: {
    id: "reach",
    label: "Reach",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.9,
    bones: {
      ...REST_BONES,
      spine: { x: 0.15 },
      chest: { x: 0.12 },
      rightUpperArm: { z: 0.4, x: -1.35, y: -0.4 },
      rightLowerArm: { x: 0.15 },
      rightHand: { x: 0.1 },
      leftUpperArm: { z: -HANG, x: 0.05 }
    },
    hint: "Reach forward with right hand"
  },
  point: {
    id: "point",
    label: "Point",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    bones: {
      ...REST_BONES,
      spine: { y: -0.1, x: 0.04 },
      head: { y: -0.12, x: -0.05 },
      // Point: forward reach (not overhead), soft elbow, index via hand shape.
      rightShoulder: { z: 0.12 },
      rightUpperArm: { z: 0.4, x: -1.2, y: -0.55 },
      rightLowerArm: { x: 0.25 },
      rightHand: { x: -0.2, z: -0.15, y: -0.1 },
      leftUpperArm: { z: -HANG * 0.98, x: 0.02 },
      leftLowerArm: { x: 0.25 },
      leftHand: { x: -0.04, z: 0.04 }
    },
    hint: "Point toward camera-right"
  },
  shy: {
    id: "shy",
    label: "Shy",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.8,
    // Library-only arms (no GESTURE_ARM_RECIPES). Raise gate needs |x|>0.55
    // and |z|<0.75 so ViaRig maps mid raise + high elbow (hands meet mid-chest).
    // 2026-08-04: recipe path always read as dual open shrug.
    bones: {
      ...REST_BONES,
      spine: { x: 0.12, y: 0.08 },
      chest: { x: 0.04 },
      neck: { x: 0.18, y: 0.14 },
      head: { x: 0.22, y: 0.2 },
      // x large + z small → raise; lowerArm.x high → elbow flex (hands in front)
      leftShoulder: { z: 0.08 },
      rightShoulder: { z: -0.08 },
      leftUpperArm: { x: -1.05, z: -0.12, y: 0.45 },
      rightUpperArm: { x: -1.05, z: 0.12, y: -0.45 },
      leftLowerArm: { x: 1.55 },
      rightLowerArm: { x: 1.55 },
      leftHand: { x: 0.15, z: 0.1 },
      rightHand: { x: 0.15, z: -0.1 }
    },
    hint: "Hands together, bashful"
  },
  curious: {
    id: "curious",
    label: "Curious",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1.05,
    // 3/4 deep train: bigger head tilt + lean so not idle-clone.
    bones: {
      ...REST_BONES,
      spine: { x: 0.08, y: -0.14 },
      chest: { y: -0.08 },
      neck: { x: -0.1, y: -0.28, z: 0.1 },
      head: { x: -0.14, y: -0.35, z: 0.14 },
      leftUpperArm: { z: -HANG * 0.8, y: 0.2 },
      rightUpperArm: { z: HANG * 0.65, x: -0.3, y: -0.35 },
      rightLowerArm: { x: 0.9 }
    },
    hint: "Head tilt, interested"
  },
  nod: {
    id: "nod",
    label: "Nod",
    group: "gesture",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1,
    // Static hold of mid-nod (motion is temporal); clear chin-down on 3/4.
    bones: {
      ...REST_BONES,
      neck: { x: 0.32 },
      head: { x: 0.42 }
    },
    hint: "Affirmative nod hold"
  },
  guard: {
    id: "guard",
    label: "Guard",
    group: "stance",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.85,
    // Library-only: dual mid-forward raise + solid elbow = fists in front of chest.
    // Old large |z| failed raise gate → attenuated hang; recipes → open shrug.
    bones: {
      ...REST_BONES,
      hips: { x: 0.06 },
      spine: { x: 0.06 },
      leftUpperLeg: { x: 0.12, z: 0.1 },
      rightUpperLeg: { x: -0.04, z: -0.08 },
      leftLowerLeg: { x: 0.2 },
      rightLowerLeg: { x: 0.1 },
      leftShoulder: { z: 0.1 },
      rightShoulder: { z: -0.1 },
      leftUpperArm: { x: -1.2, z: -0.18, y: 0.35 },
      rightUpperArm: { x: -1.2, z: 0.18, y: -0.35 },
      leftLowerArm: { x: 1.4 },
      rightLowerArm: { x: 1.4 },
      leftHand: { x: -0.1, z: 0.05 },
      rightHand: { x: -0.1, z: -0.05 }
    },
    hint: "Ready stance, guarded"
  },
  offer: {
    id: "offer",
    label: "Offer",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 0.95,
    bones: {
      ...REST_BONES,
      spine: { x: 0.08 },
      leftUpperArm: { z: -0.7, x: -0.55, y: 0.35 },
      rightUpperArm: { z: 0.7, x: -0.55, y: -0.35 },
      leftLowerArm: { x: 0.15 },
      rightLowerArm: { x: 0.15 },
      leftHand: { x: 0.2 },
      rightHand: { x: 0.2 }
    },
    hint: "Both palms open, offering"
  },
  fistBump: {
    id: "fistBump",
    label: "Fist bump",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1.05,
    bones: {
      ...REST_BONES,
      hips: { x: 0.04 },
      // Torso lean from import 45z (spine/chest/head engage with arm)
      spine: { x: 0.08, y: -0.05 },
      chest: { x: 0.05 },
      neck: { x: -0.04, y: -0.05 },
      head: { x: -0.05, y: -0.07 },
      // Right fist mid-torso, palm-up contact (orientation gate palmY ≥ 0.2)
      rightShoulder: { z: 0.18 },
      rightUpperArm: { z: 0.40, x: -1.20, y: -0.55 },
      rightLowerArm: { x: 1.35 },
      rightHand: { x: 0.12, y: 0.55, z: -0.12 },
      leftUpperArm: { z: -HANG * 0.9, x: 0.08, y: 0.1 },
      leftLowerArm: { x: 0.35 },
      leftHand: { x: -0.05, z: 0.05 }
    },
    hint: "Right fist forward — contact ready"
  },
  highFive: {
    id: "highFive",
    label: "High five",
    group: "social",
    walkBlend: 0,
    rootY: 0,
    rootPitch: 0,
    breath: 1.1,
    bones: {
      ...REST_BONES,
      spine: { x: 0.08 },
      chest: { x: 0.06 },
      head: { x: -0.06 },
      rightShoulder: { z: 0.28 },
      rightUpperArm: { z: 0.0, x: -2.0, y: -0.15 },
      rightLowerArm: { x: 0.05 },
      rightHand: { x: 0.15, z: 0.05 },
      leftUpperArm: { z: -HANG * 0.95, x: 0.05 }
    },
    hint: "Open palm high — high five"
  }
};
const POSE_LIST = Object.values(POSES);
const POSE_GROUPS = [
  { id: "locomotion", label: "Move" },
  { id: "stance", label: "Stand" },
  { id: "ground", label: "Ground" },
  { id: "gesture", label: "Gesture" },
  { id: "social", label: "Social" }
];
function poseFromAction(action) {
  const map = {
    idle: "idle",
    walk: "walk",
    stroll: "stroll",
    pace: "walk",
    bounce: "celebrate",
    wave: "wave",
    think: "think",
    slump: "slump",
    celebrate: "celebrate",
    dream: "sleep",
    speak: "speak",
    fist_bump: "fistBump",
    fistBump: "fistBump",
    high_five: "highFive",
    highFive: "highFive",
    bow: "bow",
    nod: "nod",
    offer: "offer",
    listen: "listen",
    curious: "curious"
  };
  return map[action] ?? "rest";
}
function blendBones(a, b, t) {
  const out = {};
  const keys = /* @__PURE__ */ new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    const ea = a[k] ?? {};
    const eb = b[k] ?? {};
    out[k] = {
      x: (ea.x ?? 0) + ((eb.x ?? 0) - (ea.x ?? 0)) * t,
      y: (ea.y ?? 0) + ((eb.y ?? 0) - (ea.y ?? 0)) * t,
      z: (ea.z ?? 0) + ((eb.z ?? 0) - (ea.z ?? 0)) * t
    };
  }
  return out;
}
/* ASTRA_SLEEP_SOFT_POSE (Wren, 17 Nov 2026; her words: "soft, relaxed ... supported ... melting into the mattress").
 * The authored sleep arms (one up at 0.7/-0.7 over a 1.1 elbow, the other at 1.1) trip the raise gate; these are soft,
 * bent arms that rest along the body. Swapped IN PLACE so POSES.sleep.bones, which the sleep path holds, follows. */
const SLEEP_ARMS_ORIG = {};
const SLEEP_ARMS_SOFT = {
  leftUpperArm: { z: -1.15, x: 0.08, y: 0.12 },
  rightUpperArm: { z: 1.15, x: 0.08, y: -0.12 },
  leftLowerArm: { x: 0.6 },
  rightLowerArm: { x: 0.5 }
};
for (const k of Object.keys(SLEEP_ARMS_SOFT)) SLEEP_ARMS_ORIG[k] = POSES.sleep.bones[k];
function setSleepSoftArms(on) {
  Object.assign(POSES.sleep.bones, on ? SLEEP_ARMS_SOFT : SLEEP_ARMS_ORIG);
}
export {
  setSleepSoftArms,
  SLEEP_ARMS_SOFT,
  POSES,
  POSE_GROUPS,
  POSE_LIST,
  blendBones,
  poseFromAction
};
