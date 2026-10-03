/** Emotion → vessel locomotion / body-action mapping. */

import type { CognitiveState, MoodState, MoodTone } from "./mood";
import { toneFromValence } from "./mood";

export type VesselAction =
  | "idle"
  | "walk"
  | "stroll"
  | "pace"
  | "bounce"
  | "wave"
  | "think"
  | "slump"
  | "celebrate"
  | "dream"
  | "speak";

export interface ActionProfile {
  action: VesselAction;
  label: string;
  /** 0 = still, 1 = full walk speed scale */
  moveSpeed: number;
  /** gait bounce amplitude */
  stepBob: number;
  /** leg swing radians */
  stride: number;
  /** knee flex */
  knee: number;
  /** arm swing */
  armSwing: number;
  /** spine lean forward */
  lean: number;
  /** head pitch */
  headPitch: number;
  /** how often to pick a new waypoint (seconds) */
  wanderInterval: [number, number];
  /** chance each second to fire a special gesture while moving */
  gestureChance: number;
}

const BASE: Record<MoodTone, ActionProfile> = {
  buoyant: {
    action: "bounce",
    label: "light bounce",
    moveSpeed: 1.05,
    stepBob: 0.022,
    stride: 0.38,
    knee: 0.5,
    armSwing: 0.4,
    lean: -0.02,
    headPitch: -0.04,
    wanderInterval: [3.5, 6],
    gestureChance: 0.12,
  },
  warm: {
    action: "stroll",
    label: "easy stroll",
    moveSpeed: 0.8,
    stepBob: 0.016,
    stride: 0.32,
    knee: 0.42,
    armSwing: 0.32,
    lean: 0.02,
    headPitch: 0,
    wanderInterval: [5, 9],
    gestureChance: 0.08,
  },
  even: {
    action: "walk",
    label: "steady walk",
    moveSpeed: 0.9,
    stepBob: 0.018,
    stride: 0.34,
    knee: 0.45,
    armSwing: 0.35,
    lean: 0.04,
    headPitch: 0,
    wanderInterval: [4.5, 8],
    gestureChance: 0.06,
  },
  subdued: {
    action: "slump",
    label: "slow drift",
    moveSpeed: 0.5,
    stepBob: 0.01,
    stride: 0.24,
    knee: 0.32,
    armSwing: 0.18,
    lean: 0.12,
    headPitch: 0.12,
    wanderInterval: [7, 12],
    gestureChance: 0.03,
  },
  raw: {
    action: "pace",
    label: "restless pace",
    moveSpeed: 1.1,
    stepBob: 0.02,
    stride: 0.4,
    knee: 0.52,
    armSwing: 0.42,
    lean: 0.08,
    headPitch: 0.06,
    wanderInterval: [2.5, 4.5],
    gestureChance: 0.1,
  },
};

export function profileFromMood(
  mood: MoodState,
  cognitive: CognitiveState,
): ActionProfile {
  const tone = toneFromValence(mood.valence);
  const base = { ...BASE[tone] };

  // Arousal scales speed / stride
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
      gestureChance: 0,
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
      gestureChance: 0,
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
      gestureChance: 0.2,
    };
  }

  // High curiosity → look around more (handled in animation), slightly faster
  if (mood.curiosity > 0.6) {
    base.moveSpeed *= 1.05;
    base.gestureChance += 0.04;
  }

  return base;
}

/** Room waypoints in XZ (Y is floor). Anatomically-scaled space ~ human height units. */
export const ROOM_WAYPOINTS: [number, number][] = [
  [0, 0],
  [1.6, 1.1],
  [-1.4, 1.3],
  [1.8, -1.0],
  [-1.6, -1.2],
  [0.2, 1.7],
  [-0.3, -1.6],
  [1.2, 0.2],
  [-1.1, 0.4],
];

export function pickWaypoint(
  current: [number, number],
  rng = Math.random,
): [number, number] {
  let best = ROOM_WAYPOINTS[0];
  let tries = 0;
  do {
    best = ROOM_WAYPOINTS[Math.floor(rng() * ROOM_WAYPOINTS.length)];
    tries++;
  } while (
    tries < 8 &&
    (best[0] - current[0]) ** 2 + (best[1] - current[1]) ** 2 < 0.6
  );
  return best;
}
