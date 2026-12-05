/**
 * astra_idle_emotion.mjs — mood → idle body-language style.
 *
 * Ported from the incoming workspace (`src/lib/vrm-idle-emotion.ts`). Astra's
 * idle (`sampleIdleMotion`) had FIXED amplitudes: she shifted her weight,
 * breathed and glanced at exactly the same rate and depth whether she was
 * buoyant or raw. This turns those constants into a per-mood style, so idle
 * reads differently for each emotional state instead of being one loop with a
 * mood-coloured face on top.
 *
 * TONE MAPPING — the one real difference from the source.
 *
 * The source keys its table on circumplex quadrant tones (joyful, content,
 * even, depleted, tense), derived from valence AND arousal. Astra's mood core
 * keys on valence alone (buoyant, warm, even, subdued, raw) and the dashboard
 * renders those names, so renaming them is not free. This module therefore
 * derives the quadrant itself from (valence, arousal) and leaves
 * `astra_mood_core.mjs` untouched:
 *
 *        arousal ^
 *                |  tense      |  joyful
 *                |-------------+-------------
 *                |  depleted   |  content
 *                +---------------------> valence
 *
 * with a neutral `even` band through the middle of the valence axis.
 */

const clamp01 = (t) => Math.max(0, Math.min(1, t));

/** Base style per circumplex quadrant. Values carried over from the source. */
const TONE_BASE = {
  joyful: {
    amp: 1.15, weightAmp: 0.85, breathAmp: 1.1, lookAmp: 1.05, lookSpeed: 1.15,
    phaseScale: 0.85, posture: 0.06, tension: 0.05, fidget: 0.15, armLife: 1.25,
    swaySpeed: 1.2, stretchBias: 0.55, settleBias: 0.15, glanceBias: 0.35,
    bounce: 0.55, headBias: -0.03,
  },
  content: {
    amp: 0.95, weightAmp: 0.65, breathAmp: 0.95, lookAmp: 0.85, lookSpeed: 0.9,
    phaseScale: 1.15, posture: 0.02, tension: 0.06, fidget: 0.05, armLife: 0.95,
    swaySpeed: 0.85, stretchBias: 0.22, settleBias: 0.45, glanceBias: 0.35,
    bounce: 0.15, headBias: -0.01,
  },
  even: {
    amp: 0.92, weightAmp: 0.7, breathAmp: 0.95, lookAmp: 0.85, lookSpeed: 0.95,
    phaseScale: 1.05, posture: 0.0, tension: 0.1, fidget: 0.06, armLife: 0.95,
    swaySpeed: 0.95, stretchBias: 0.22, settleBias: 0.4, glanceBias: 0.35,
    bounce: 0.12, headBias: 0.0,
  },
  depleted: {
    amp: 0.7, weightAmp: 0.42, breathAmp: 0.78, lookAmp: 0.5, lookSpeed: 0.65,
    phaseScale: 1.4, posture: -0.08, tension: 0.2, fidget: 0.03, armLife: 0.6,
    swaySpeed: 0.65, stretchBias: 0.06, settleBias: 0.7, glanceBias: 0.18,
    bounce: 0.02, headBias: 0.08,
  },
  tense: {
    amp: 1.08, weightAmp: 0.95, breathAmp: 1.18, lookAmp: 0.95, lookSpeed: 1.4,
    phaseScale: 0.72, posture: -0.03, tension: 0.4, fidget: 0.58, armLife: 0.95,
    swaySpeed: 1.45, stretchBias: 0.1, settleBias: 0.12, glanceBias: 0.48,
    bounce: 0.22, headBias: 0.04,
  },
};

/** Circumplex quadrant from valence × arousal. */
export function idleToneFromMood(mood) {
  const v = mood && typeof mood.valence === "number" ? mood.valence : 0;
  const a = mood && typeof mood.arousal === "number" ? mood.arousal : 0.35;
  if (v > 0.15) return a > 0.45 ? "joyful" : "content";
  if (v < -0.15) return a > 0.45 ? "tense" : "depleted";
  return "even";
}

export const NEUTRAL_IDLE_STYLE = { id: "even", label: "even idle", ...TONE_BASE.even };

/**
 * Fold the nervous system's efferent over a mood-derived idle style.
 *
 * Mood decides what KIND of idle she is doing. The body decides how much of
 * her is available to do it with — a shutdown body cannot produce a joyful
 * idle at full size, and a startled one goes briefly rigid whatever mood says.
 *
 * Applied as multipliers and offsets on the existing style rather than a
 * separate layer, so there is exactly one place that owns idle amplitude.
 */
export function applyEfferentToIdleStyle(style, eff) {
  if (!eff) return style;
  const s = { ...style };
  s.amp *= eff.motionScale;
  s.weightAmp *= eff.motionScale;
  // Breath DEPTH is the nervous system's, not the mood's.
  //
  // sampleIdleMotion builds its own breath term from the mood style's
  // breathAmp, so without this line the NS drove only the RATE while the mood
  // drove the depth -- and the `tense` mood style has the LARGEST breathAmp of
  // the five (1.18), so a frightened Astra would breathe faster and deeper.
  // Fear is fast and SHALLOW.
  //
  // Squared to widen the separation: eff.breathAmp spans ~0.75 to ~1.10, which
  // is only a 1.5x range, and rapid shallow breathing drops tidal volume by
  // more than that. Measured on her torso pitch afterwards: 2.03x deeper when
  // calm, against 3.4x faster when tense.
  s.breathAmp *= eff.breathAmp * eff.breathAmp;
  // Muscle tension shortens the stride of every idle motion and closes posture.
  s.armLife *= 1 - eff.muscleTension * 0.35;
  s.stretchBias *= 1 - eff.muscleTension * 0.5;
  s.posture += eff.postureBias;
  // Fidget is the body's, not the mood's: high sympathetic drive is restless
  // even when valence is fine.
  s.fidget = Math.max(0, Math.min(1, s.fidget * 0.5 + eff.idleFidget * 0.6));
  s.settleBias = Math.max(0, Math.min(1, s.settleBias + (1 - eff.motionScale) * 0.5));
  // A startle jolt freezes her briefly — small, fast, and over in under a
  // second, but it is the difference between flinching and not.
  if (eff.startleMotor > 0.01) {
    const j = eff.startleMotor;
    s.amp *= 1 - j * 0.55;
    s.lookSpeed *= 1 + j * 1.5;   // eyes snap even as the body stills
    s.posture -= j * 0.05;
  }
  s.id = style.id;
  s.label = style.label + " / " + eff.mode;
  return s;
}

/**
 * @param {object} mood       { valence, arousal, curiosity }
 * @param {string} cognitive  "idle" | "thinking" | "dreaming" | "speaking"
 */
export function idleStyleFromMood(mood, cognitive = "idle") {
  if (!mood) return { ...NEUTRAL_IDLE_STYLE };
  const named = (mood && typeof mood.idle === "string" && TONE_BASE[mood.idle]) ? mood.idle : null;
  const tone = named || idleToneFromMood(mood);
  const base = { ...TONE_BASE[tone] };
  const a = typeof mood.arousal === "number" ? mood.arousal : 0.35;
  const c = typeof mood.curiosity === "number" ? mood.curiosity : 0.3;

  // Fine-scale arousal on top of the quadrant base.
  base.phaseScale *= 1.12 - a * 0.3;
  base.fidget = clamp01(base.fidget + a * 0.28);
  base.weightAmp *= 0.88 + a * 0.25;
  base.swaySpeed *= 0.92 + a * 0.28;
  base.bounce *= 0.75 + a * 0.45;

  base.glanceBias = clamp01(base.glanceBias + c * 0.35);
  base.lookAmp *= 0.85 + c * 0.4;
  base.lookSpeed *= 0.9 + c * 0.25;

  let id = tone;
  let label = tone + " idle";

  if (cognitive === "thinking") {
    id = "thinking"; label = "thinking idle";
    base.amp *= 0.75; base.weightAmp *= 0.55; base.lookAmp *= 0.7;
    base.lookSpeed *= 0.85; base.phaseScale *= 1.15; base.posture += 0.02;
    base.headBias += 0.05; base.armLife *= 0.7; base.stretchBias *= 0.3;
    base.settleBias = clamp01(base.settleBias + 0.25);
    base.fidget = clamp01(base.fidget * 0.5 + 0.08); base.bounce *= 0.3;
  } else if (cognitive === "dreaming") {
    id = "dreaming"; label = "dream idle";
    base.amp *= 0.55; base.weightAmp *= 0.35; base.breathAmp *= 0.75;
    base.lookAmp *= 0.4; base.lookSpeed *= 0.5; base.phaseScale *= 1.6;
    base.posture -= 0.04; base.fidget *= 0.2; base.armLife *= 0.5;
    base.stretchBias = 0.05; base.settleBias = 0.8; base.bounce = 0.08;
    base.headBias += 0.02;
  } else if (cognitive === "speaking") {
    id = "speaking"; label = "speak stance";
    // Speech owns the upper body via L2; idle steps back so they do not fight.
    base.amp *= 0.5; base.weightAmp *= 0.4; base.lookAmp *= 0.5;
    base.armLife *= 0.6; base.fidget *= 0.4; base.stretchBias = 0.05;
  }

  return { id, label, ...base };
}
