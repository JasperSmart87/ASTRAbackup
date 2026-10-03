/**
 * astra_vessel_actions.mjs — Mood → vessel action profile mapping and room waypoints.
 *
 * Ported from astra-complete.zip (src/lib/*.ts) by transpiling the
 * TypeScript to ESM and rewriting module specifiers to /static/js/ paths.
 * Behaviour is unchanged from the source package.
 */
import { toneFromValence } from "/static/js/astra_mood_core.mjs";
const BASE = {
  buoyant: {
    action: "bounce",
    label: "light bounce",
    moveSpeed: 1.15,
    stepBob: 0.022,
    stride: 0.38,
    knee: 0.5,
    armSwing: 0.4,
    lean: -0.02,
    headPitch: -0.04,
    wanderInterval: [3.5, 6],
    gestureChance: 0.12
  },
  warm: {
    action: "stroll",
    label: "easy stroll",
    moveSpeed: 1.0,
    stepBob: 0.02,
    stride: 0.34,
    knee: 0.44,
    armSwing: 0.34,
    lean: 0.02,
    headPitch: 0,
    wanderInterval: [5, 9],
    gestureChance: 0.08
  },
  even: {
    action: "walk",
    label: "steady walk",
    moveSpeed: 1.1,
    stepBob: 0.018,
    stride: 0.36,
    knee: 0.46,
    armSwing: 0.36,
    lean: 0.04,
    headPitch: 0,
    wanderInterval: [4.5, 8],
    gestureChance: 0.06
  },
  subdued: {
    action: "slump",
    label: "slow drift",
    moveSpeed: 0.75,
    stepBob: 0.01,
    stride: 0.28,
    knee: 0.34,
    armSwing: 0.2,
    lean: 0.12,
    headPitch: 0.12,
    wanderInterval: [7, 12],
    gestureChance: 0.03
  },
  raw: {
    action: "pace",
    label: "restless pace",
    moveSpeed: 1.2,
    stepBob: 0.02,
    stride: 0.4,
    knee: 0.52,
    armSwing: 0.42,
    lean: 0.08,
    headPitch: 0.06,
    wanderInterval: [2.5, 4.5],
    gestureChance: 0.1
  }
};
function profileFromMood(mood, cognitive) {
  const tone = toneFromValence(mood.valence);
  const base = { ...BASE[tone] };
  const a = mood.arousal;
  base.moveSpeed *= 0.75 + a * 0.55;
  base.stride *= 0.85 + a * 0.3;
  base.armSwing *= 0.8 + a * 0.35;
  base.stepBob *= 0.8 + a * 0.4;
  if (cognitive === "thinking") {
    return {
      ...base,
      action: "think",
      label: "thinking",
      moveSpeed: 0,
      stride: 0.05,
      armSwing: 0.05,
      lean: 0.08,
      headPitch: 0.14,
      gestureChance: 0
    };
  }
  if (cognitive === "dreaming") {
    return {
      ...base,
      action: "dream",
      label: "dreaming",
      moveSpeed: 0.15,
      stepBob: 0.05,
      stride: 0.12,
      knee: 0.25,
      armSwing: 0.15,
      lean: -0.04,
      headPitch: -0.06,
      wanderInterval: [8, 14],
      gestureChance: 0
    };
  }
  if (cognitive === "speaking") {
    return {
      ...base,
      action: "speak",
      label: "speaking",
      moveSpeed: 0.25,
      stride: 0.15,
      armSwing: 0.35,
      lean: 0.02,
      headPitch: -0.02,
      gestureChance: 0.2
    };
  }
  if (cognitive === "idle") {
    return {
      ...base,
      action: "idle",
      label: "idle breath",
      moveSpeed: 0,
      stride: 0.04,
      armSwing: 0.08,
      lean: 0.02,
      headPitch: 0,
      stepBob: 6e-3,
      gestureChance: 0.02
    };
  }
  if (mood.curiosity > 0.6) {
    base.moveSpeed *= 1.05;
    base.gestureChance += 0.04;
  }
  return base;
}
/* Nine places in the room, and what to call them.
 *
 * Authored as bare coordinates and used by nothing -- Locomotion.wander() threw
 * uniform noise into a 6.7 m square instead, so she paced a box: no spot in the
 * room meant anything, she never came back to the same place twice, and "where
 * are you" had no answer but two floats.
 *
 * Names are the point as much as the coordinates. A body that can say "over by
 * the left wall" has a room; one that reports (-1.1, 0.4) has a coordinate
 * space. `radius` is the authored extent, so callers can scale the whole
 * arrangement to whatever room they actually have without the shape changing.
 */
const WAYPOINT_RADIUS = 1.8;
/* Her places, in metres of her actual home (astra_room.mjs, ROOM = 6):
 * the bed's head is on the -X wall, the desk and wardrobe on +X, the doors
 * to the garden on -Z. The garden runs on past the doors. With a shaped
 * ground under her these are used unscaled. */
const ROOM_WAYPOINTS = [
  { at: [0.3, -0.4], name: "the middle of the room" },
  { at: [-0.2, 1.2], name: "beside the bed" },
  { at: [1.35, 0.9], name: "at the desk" },
  { at: [2.1, -1.3], name: "in front of the bookshelf" },
  { at: [1.3, 2.3], name: "in front of the wardrobe" },
  { at: [0, -2.2], name: "at the garden doors" },
  { at: [-2.0, -2.3], name: "by the left window" },
  { at: [2.0, -2.3], name: "by the right window" },
  { at: [0, -3.9], name: "on the doorstep" },
  { at: [0.3, -6.0], name: "on the garden path" },
  { at: [-1.6, -5.6], name: "among the flowers" },
  { at: [-3.8, -8.2], name: "under the near tree" },
  { at: [1.5, -9.5], name: "in the middle of the lawn" },
  { at: [-0.5, -13.5], name: "at the far end of the lawn" },
  { at: [4.5, -12.5], name: "over by the hedge" }
];

/** Nearest named place to a point, with how far off it she actually is. */
function placeAt(x, z, scale = 1) {
  let best = ROOM_WAYPOINTS[0];
  let bestD = Infinity;
  for (const w of ROOM_WAYPOINTS) {
    const d = (w.at[0] * scale - x) ** 2 + (w.at[1] * scale - z) ** 2;
    if (d < bestD) { bestD = d; best = w; }
  }
  return { name: best.name, at: best.at, distance: Math.sqrt(bestD) };
}
/**
 * A place to walk to that is not the one she is standing in.
 *
 * @param current [x, z] where she is now
 * @param scale   multiply the authored layout by this (the waypoints top out
 *                at WAYPOINT_RADIUS; a bigger room wants the same arrangement
 *                spread over it, not nine points huddled in the middle)
 * @param jitter  metres of slop around the anchor, so she returns to her places
 *                without snapping to the identical millimetre every time
 */
function pickWaypoint(current, scale = 1, jitter = 0, rng = Math.random) {
  const minGap = 0.6 * scale * scale;
  let best = ROOM_WAYPOINTS[0];
  let tries = 0;
  do {
    best = ROOM_WAYPOINTS[Math.floor(rng() * ROOM_WAYPOINTS.length)];
    tries++;
  } while (
    tries < 8 &&
    (best.at[0] * scale - current[0]) ** 2 +
    (best.at[1] * scale - current[1]) ** 2 < minGap
  );
  const jx = jitter ? (rng() * 2 - 1) * jitter : 0;
  const jz = jitter ? (rng() * 2 - 1) * jitter : 0;
  return { x: best.at[0] * scale + jx, z: best.at[1] * scale + jz, name: best.name };
}
export {
  ROOM_WAYPOINTS,
  WAYPOINT_RADIUS,
  placeAt,
  pickWaypoint,
  profileFromMood
};
