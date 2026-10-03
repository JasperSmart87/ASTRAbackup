/**
 * astra_anim_l2.mjs — L2 additive upper-body gesture layer.
 *
 * Ported from the grok workspace (`src/lib/vrm-anim-l2.ts`). Astra had no
 * equivalent: every gesture was a whole-body POSE, so she could either stand
 * in `idle` or stand in `talkHand`, never talk with her hands while walking.
 * This layer runs on top of whatever L0 (pose library or procedural walk)
 * produced and only ever touches spine, chest, shoulders, arms, neck and head
 * — never hips or legs — so foot timing and plant survive untouched.
 *
 * WHAT CHANGED IN THE PORT, and why it could not be copied across as-is:
 *
 * The source writes NORMALIZED humanoid eulers additively. On this stack that
 * would be silently discarded: `applyVrmGait` deliberately skips
 * `humanoid.update()` ("that copies normalised over our raw poses and kills
 * them"), so nothing would ever carry a normalised write down to the raw
 * bones. Deltas go through `Rig.nudge` instead, which composes a character-
 * space rotation onto the bone's CURRENT orientation.
 *
 * Euler → character-space mapping, matching `applyBoneMapViaRig`:
 *
 *     swing = -e.x     (+swing is forward; library -x is a forward raise)
 *     roll  =  e.z     (abduction, about the forward axis)
 *     twist =  e.y
 *
 * Bones are nudged proximal-first. That ordering is load-bearing: each delta
 * is measured against the bone's current world orientation, so a child must be
 * nudged after the parent that moves it, or the parent's contribution gets
 * counted twice.
 */

/** Full-body poses whose silhouette L2 would fight. */
export const MUTE_POSES = new Set([
  "wave", "celebrate", "bow", "lay", "sleep", "sit", "kneel",
  "highFive", "fistBump", "point", "handsHips", "guard", "shy", "offer",
]);

/** VRM humanoid name → Astra rig key, proximal-first. */
const BONE_ORDER = [
  ["spine", "spine"],
  ["chest", "chest"],
  ["upperChest", "chestUpper"],
  ["leftShoulder", "leftShoulder"],
  ["rightShoulder", "rightShoulder"],
  ["leftUpperArm", "leftArm"],
  ["rightUpperArm", "rightArm"],
  ["leftLowerArm", "leftForeArm"],
  ["rightLowerArm", "rightForeArm"],
  ["leftHand", "leftHand"],
  ["rightHand", "rightHand"],
];

/**
 * Neck and head are applied separately, AFTER `face.apply()`.
 *
 * AstraFace owns the head, neck and eyes and runs last in the post-pass, so a
 * nod written before it is overwritten and the gesture silently does nothing —
 * which is exactly how a layer like this ends up "working" in the numbers and
 * invisible on screen.
 */
const HEAD_ORDER = [
  ["neck", "neck"],
  ["head", "head"],
];

const GESTURE_DUR = {
  wave: 1.4, nod: 0.55, recoil: 0.45, shrug: 0.9, point: 1.0,
  listen: 1.1, cheer: 0.85, emphasis: 0.7, openArms: 1.0, talkHand: 0.85,
};

export function createL2State() {
  return {
    active: null,
    weight: 0,
    t: 0,
    dur: 0.5,
    peak: 0.85,
    side: 1,
    label: "l2:off",
    ambientT: 2.5 + Math.random() * 2,
    speakT: 0,
    /** Set by an explicit trigger; lets one gesture ignore the mute set. */
    forced: false,
  };
}

/**
 * Per-gesture euler deltas, `u` is 0..1 through the gesture.
 * Kept in the source's own units so the tuning transfers.
 */
function gestureDeltas(g, u, side) {
  const pulse = Math.sin(Math.min(1, Math.max(0, u)) * Math.PI);
  const s = side;

  switch (g) {
    case "talkHand": {
      if (s > 0) {
        return {
          spine: { x: 0.03 * pulse, y: 0.04 * pulse },
          chest: { x: 0.02 * pulse },
          rightShoulder: { y: -0.08 * pulse },
          rightUpperArm: { x: -0.55 * pulse, y: -0.45 * pulse, z: 0.35 * pulse },
          rightLowerArm: { x: 0.85 * pulse },
          rightHand: { x: -0.1 * pulse, z: -0.15 * pulse },
          leftUpperArm: { x: 0.06 * pulse, z: -0.04 * pulse },
        };
      }
      return {
        spine: { x: 0.03 * pulse, y: -0.04 * pulse },
        chest: { x: 0.02 * pulse },
        leftShoulder: { y: 0.08 * pulse },
        leftUpperArm: { x: -0.55 * pulse, y: 0.45 * pulse, z: -0.35 * pulse },
        leftLowerArm: { x: 0.85 * pulse },
        leftHand: { x: -0.1 * pulse, z: 0.15 * pulse },
        rightUpperArm: { x: 0.06 * pulse, z: 0.04 * pulse },
      };
    }
    case "emphasis":
      return {
        spine: { x: 0.06 * pulse },
        chest: { x: 0.08 * pulse },
        leftShoulder: { y: 0.1 * pulse },
        rightShoulder: { y: -0.1 * pulse },
        leftUpperArm: { x: -0.25 * pulse, y: 0.2 * pulse, z: -0.2 * pulse },
        rightUpperArm: { x: -0.25 * pulse, y: -0.2 * pulse, z: 0.2 * pulse },
        leftLowerArm: { x: 0.35 * pulse },
        rightLowerArm: { x: 0.35 * pulse },
        head: { x: -0.06 * pulse },
      };
    case "nod":
      return {
        neck: { x: 0.18 * pulse },
        head: { x: 0.28 * pulse },
        spine: { x: 0.04 * pulse },
      };
    case "wave": {
      const flutter = Math.sin(u * Math.PI * 4) * 0.22 * pulse;
      return {
        spine: { y: 0.06 * pulse, x: 0.03 * pulse },
        chest: { y: 0.04 * pulse },
        head: { y: 0.1 * pulse, x: -0.04 * pulse },
        rightShoulder: { y: -0.12 * pulse },
        rightUpperArm: {
          x: -1.45 * pulse,
          y: -0.25 * pulse + flutter,
          z: 0.2 * pulse + flutter * 0.5,
        },
        rightLowerArm: { x: 0.4 * pulse },
        rightHand: { z: -0.2 * pulse + flutter * 0.3 },
      };
    }
    case "openArms":
      return {
        spine: { x: -0.04 * pulse },
        chest: { x: -0.03 * pulse },
        leftShoulder: { y: 0.14 * pulse },
        rightShoulder: { y: -0.14 * pulse },
        leftUpperArm: { x: -0.35 * pulse, y: 0.55 * pulse, z: -0.55 * pulse },
        rightUpperArm: { x: -0.35 * pulse, y: -0.55 * pulse, z: 0.55 * pulse },
        leftLowerArm: { x: 0.2 * pulse },
        rightLowerArm: { x: 0.2 * pulse },
        head: { x: -0.05 * pulse },
      };
    case "recoil":
      return {
        spine: { x: -0.08 * pulse, y: 0.05 * s * pulse },
        chest: { x: -0.05 * pulse },
        neck: { x: -0.06 * pulse },
        head: { x: -0.1 * pulse, y: 0.08 * s * pulse },
        leftShoulder: { y: 0.12 * pulse },
        rightShoulder: { y: -0.12 * pulse },
        leftUpperArm: { x: 0.15 * pulse, z: -0.25 * pulse },
        rightUpperArm: { x: 0.15 * pulse, z: 0.25 * pulse },
      };
    case "shrug":
      return {
        spine: { x: 0.04 * pulse },
        leftShoulder: { y: 0.22 * pulse, x: -0.08 * pulse },
        rightShoulder: { y: -0.22 * pulse, x: -0.08 * pulse },
        leftUpperArm: { x: 0.12 * pulse, z: -0.15 * pulse },
        rightUpperArm: { x: 0.12 * pulse, z: 0.15 * pulse },
        neck: { x: 0.05 * pulse },
        head: { x: 0.08 * pulse },
      };
    case "point": {
      const arm =
        s > 0
          ? {
              rightShoulder: { y: -0.1 * pulse },
              rightUpperArm: { x: -0.95 * pulse, y: -0.35 * pulse, z: 0.25 * pulse },
              rightLowerArm: { x: 0.15 * pulse },
              rightHand: { x: -0.1 * pulse },
              leftUpperArm: { x: 0.05 * pulse },
            }
          : {
              leftShoulder: { y: 0.1 * pulse },
              leftUpperArm: { x: -0.95 * pulse, y: 0.35 * pulse, z: -0.25 * pulse },
              leftLowerArm: { x: 0.15 * pulse },
              leftHand: { x: -0.1 * pulse },
              rightUpperArm: { x: 0.05 * pulse },
            };
      return {
        spine: { y: 0.06 * s * pulse, x: 0.03 * pulse },
        chest: { y: 0.04 * s * pulse },
        head: { y: 0.12 * s * pulse, x: -0.04 * pulse },
        ...arm,
      };
    }
    case "listen":
      return {
        spine: { x: 0.02 * pulse, y: 0.05 * s * pulse },
        neck: { x: 0.04 * pulse, y: 0.14 * s * pulse },
        head: { x: 0.06 * pulse, y: 0.18 * s * pulse, z: -0.04 * s * pulse },
        leftUpperArm: { x: 0.04 * pulse },
        rightUpperArm: { x: 0.04 * pulse },
      };
    case "cheer":
      return {
        spine: { x: -0.06 * pulse },
        chest: { x: -0.04 * pulse },
        leftUpperArm: { x: -1.55 * pulse, y: 0.2 * pulse, z: -0.25 * pulse },
        rightUpperArm: { x: -1.55 * pulse, y: -0.2 * pulse, z: 0.25 * pulse },
        leftLowerArm: { x: 0.35 * pulse },
        rightLowerArm: { x: 0.35 * pulse },
        head: { x: -0.12 * pulse },
      };
    default:
      return {};
  }
}

function startGesture(state, g, peak = 0.82) {
  state.active = g;
  state.t = 0;
  state.dur = GESTURE_DUR[g] ?? 0.85;
  state.peak = peak;
  state.side = Math.random() > 0.45 ? 1 : -1;
}

/**
 * Advance the layer.
 *
 * @param {object} state    from createL2State
 * @param {object} opts
 * @param {number} opts.dt
 * @param {number} [opts.speaking]  0..1, AstraFace's own speech envelope
 * @param {string} [opts.poseId]    current L0 pose, for the mute set
 * @param {boolean} [opts.walking]
 * @param {object} [opts.mood]      { valence, arousal, curiosity }
 * @param {string} [opts.trigger]   force a gesture this frame
 */
export function stepL2(state, opts = {}) {
  const dt = Math.min(0.05, Math.max(0.001, opts.dt || 0));
  const muted = !!opts.muted || (!!opts.poseId && MUTE_POSES.has(opts.poseId));
  const speaking = opts.speaking || 0;

  if (opts.trigger) {
    /* An EXPLICIT trigger overrides the mute set, for the length of that one
     * gesture.
     *
     * The mute set exists so ambient gestures do not fight a full-body pose.
     * But an interact zone triggers a gesture AND sets a pose in the same
     * frame — head pat fires `nod` then sets `shy`, hand touch fires `wave`
     * then sets `highFive` — and both of those poses are in the mute set, so
     * the gesture was cancelled by the pose that asked for it. Measured: head
     * and handL touches reported l2 = null while chest and leg, whose poses
     * are not muted, played theirs. If something asked for this gesture by
     * name, it gets to run. */
    startGesture(state, opts.trigger,
      opts.trigger === "wave" || opts.trigger === "cheer" ? 0.95 : 0.82);
    state.forced = true;
    /* TWO WRITERS ON ONE ARM (2026-09-10). A touch fires its L2 gesture AND
     * sets an arm pose: highFive + wave put -1.45 rad of wave on top of an
     * arm already overhead and the hand went behind her head; fistBump +
     * wave folded the fist up to her face. When the pose that goes with the
     * trigger owns the arms, the gesture keeps its body and head -- the
     * lean, the turn of the head, the flutter -- and leaves the arms to
     * the pose. */
    state.armsMuted = !!(opts.armPose && MUTE_POSES.has(opts.armPose));
  } else if (!muted && speaking > 0.15) {
    // The source drives gestures off a SpeechPlan's authored cue list, which
    // this stack does not have — AstraFace exposes a speech envelope instead.
    // Beat gestures land every ~1.5 s of continuous speech, which is roughly
    // the observed rate of co-speech "beats" in conversational gesture.
    state.speakT -= dt;
    if (!state.active && state.speakT <= 0) {
      const roll = Math.random();
      startGesture(state, roll < 0.62 ? "talkHand" : roll < 0.85 ? "emphasis" : "nod",
        0.55 + speaking * 0.25);
      state.speakT = 1.2 + Math.random() * 1.1;
    }
  } else if (!muted && !state.active && !opts.walking && opts.mood) {
    state.ambientT -= dt;
    if (state.ambientT <= 0) {
      const m = opts.mood;
      const roll = Math.random();
      let g = null;
      if (m.valence > 0.35 && roll < 0.35) g = "nod";
      else if (m.valence > 0.5 && roll < 0.5) g = "openArms";
      else if (m.curiosity > 0.55 && roll < 0.45) g = "listen";
      else if (m.arousal > 0.55 && m.valence < -0.15 && roll < 0.4) g = "shrug";
      else if (m.arousal < 0.25 && roll < 0.3) g = "nod";
      else if (roll < 0.2) g = "talkHand";
      if (g) startGesture(state, g, 0.45 + Math.random() * 0.2);
      state.ambientT = 3.2 + Math.random() * 4.5 - (m.arousal || 0) * 1.5;
    }
  }

  if (muted && !state.forced) {
    state.weight += (0 - state.weight) * Math.min(1, dt * 8);
    if (state.weight < 0.02) {
      state.weight = 0;
      state.active = null;
      state.label = "l2:muted";
    } else {
      state.label = `l2:mute-fade ${(state.weight * 100).toFixed(0)}%`;
    }
    return state;
  }

  if (!state.active) {
    state.weight += (0 - state.weight) * Math.min(1, dt * 6);
    state.label = "l2:off";
    return state;
  }

  state.t += dt;
  const u = state.t / Math.max(1e-4, state.dur);
  const env = Math.sin(Math.min(1, Math.max(0, u)) * Math.PI);
  state.weight += (state.peak * env - state.weight) * Math.min(1, dt * 12);

  if (u >= 1 && state.weight < 0.04) {
    state.active = null;
    state.weight = 0;
    state.t = 0;
    state.forced = false;   // the override lasts one gesture, not forever
    state.armsMuted = false;
    state.label = "l2:off";
  } else {
    state.label = `l2:${state.active} ${(state.weight * 100).toFixed(0)}%`;
  }
  return state;
}

function applyOrder(rig, state, order) {
  if (!rig || !state.active || state.weight < 0.01) return;
  const u = state.dur > 1e-4 ? state.t / state.dur : 0;
  const map = gestureDeltas(state.active, u, state.side);
  const w = state.weight;
  for (const [vrmName, key] of order) {
    const e = map[vrmName];
    if (!e || !rig.bones[key]) continue;
    if (state.armsMuted && /Shoulder|UpperArm|LowerArm|Hand/.test(vrmName)) continue;
    rig.nudge(key, -(e.x || 0) * w, (e.z || 0) * w, (e.y || 0) * w);
  }
}

/** Spine/chest/shoulders/arms. Runs after L0, before the floor guards. */
export function applyL2Body(rig, state) {
  applyOrder(rig, state, BONE_ORDER);
}

/** Neck/head. MUST run after `face.apply()`, which owns those bones. */
export function applyL2Head(rig, state) {
  applyOrder(rig, state, HEAD_ORDER);
}
