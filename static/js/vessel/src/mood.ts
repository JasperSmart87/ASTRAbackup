/** Astra emotional state — shared by UI chrome and the 3D vessel. */

export type MoodTone = "buoyant" | "warm" | "even" | "subdued" | "raw";
export type CognitiveState = "idle" | "thinking" | "dreaming" | "speaking";

export interface MoodState {
  valence: number; // -1 .. 1
  arousal: number; // 0 .. 1
  curiosity: number; // 0 .. 1
}

export interface MoodPalette {
  tone: MoodTone;
  label: string;
  energy: string;
  /** Hex for aura / emissive */
  primary: string;
  secondary: string;
  rim: string;
  skinTint: string;
  eyeGlow: number;
  posture: number; // -1 slumped .. 1 upright
  breathRate: number; // Hz-ish scale
  floatAmp: number;
  smile: number; // -1 frown .. 1 smile
  browRaise: number;
  eyeOpen: number; // 0 closed .. 1 open
}

export function toneFromValence(v: number): MoodTone {
  if (v > 0.45) return "buoyant";
  if (v > 0.15) return "warm";
  if (v > -0.15) return "even";
  if (v > -0.45) return "subdued";
  return "raw";
}

export function energyLabel(arousal: number): string {
  if (arousal > 0.55) return "energised";
  if (arousal > 0.25) return "restless";
  return "settled";
}

export function moodLine(mood: MoodState): string {
  const tone = toneFromValence(mood.valence);
  const energy = energyLabel(mood.arousal);
  const spark = mood.curiosity > 0.55 ? ", curious" : "";
  return `mood: ${tone} and ${energy}${spark}`;
}

const TONE_COLORS: Record<
  MoodTone,
  { primary: string; secondary: string; rim: string; skinTint: string }
> = {
  buoyant: {
    primary: "#3fb950",
    secondary: "#7de0a8",
    rim: "#5eead4",
    skinTint: "#f0d4c4",
  },
  warm: {
    primary: "#d29922",
    secondary: "#f0c060",
    rim: "#ffc48a",
    skinTint: "#e8c8b0",
  },
  even: {
    primary: "#58a6ff",
    secondary: "#a78bfa",
    rim: "#9bb8ff",
    skinTint: "#e4c8b8",
  },
  subdued: {
    primary: "#7c6fa8",
    secondary: "#a78bfa",
    rim: "#6b7a99",
    skinTint: "#c8b0a4",
  },
  raw: {
    primary: "#f85149",
    secondary: "#ff7896",
    rim: "#ff6b8a",
    skinTint: "#d8a898",
  },
};

export function paletteFromMood(
  mood: MoodState,
  cognitive: CognitiveState = "idle",
): MoodPalette {
  const tone = toneFromValence(mood.valence);
  const colors = TONE_COLORS[tone];
  const a = mood.arousal;
  const v = mood.valence;
  const c = mood.curiosity;

  let posture = v * 0.55 + a * 0.15;
  let breathRate = 0.35 + a * 0.55;
  let floatAmp = 0.02 + Math.max(0, c - 0.4) * 0.04;
  let smile = Math.max(-1, Math.min(1, v * 1.2));
  let browRaise = c * 0.6 - Math.max(0, -v) * 0.4;
  let eyeOpen = 0.72 + a * 0.18 - Math.max(0, -v) * 0.15;
  let eyeGlow = 0.15 + c * 0.35 + Math.max(0, v) * 0.2;

  if (cognitive === "thinking") {
    breathRate += 0.25;
    browRaise += 0.35;
    eyeOpen = Math.min(1, eyeOpen + 0.08);
    posture += 0.12;
    eyeGlow += 0.2;
  } else if (cognitive === "dreaming") {
    floatAmp += 0.08;
    breathRate = 0.28;
    eyeOpen = 0.35;
    smile *= 0.4;
    eyeGlow = 0.45;
    posture -= 0.08;
  } else if (cognitive === "speaking") {
    breathRate += 0.1;
    smile += 0.08;
  }

  return {
    tone,
    label: tone,
    energy: energyLabel(a),
    primary: colors.primary,
    secondary: colors.secondary,
    rim: colors.rim,
    skinTint: colors.skinTint,
    eyeGlow: Math.min(1, eyeGlow),
    posture: Math.max(-1, Math.min(1, posture)),
    breathRate,
    floatAmp,
    smile: Math.max(-1, Math.min(1, smile)),
    browRaise: Math.max(-0.5, Math.min(1, browRaise)),
    eyeOpen: Math.max(0.15, Math.min(1, eyeOpen)),
  };
}

export function clampMood(m: MoodState): MoodState {
  return {
    valence: Math.max(-1, Math.min(1, m.valence)),
    arousal: Math.max(0, Math.min(1, m.arousal)),
    curiosity: Math.max(0, Math.min(1, m.curiosity)),
  };
}

export function blendMood(a: MoodState, b: MoodState, t: number): MoodState {
  return clampMood({
    valence: a.valence + (b.valence - a.valence) * t,
    arousal: a.arousal + (b.arousal - a.arousal) * t,
    curiosity: a.curiosity + (b.curiosity - a.curiosity) * t,
  });
}
