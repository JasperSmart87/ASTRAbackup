/**
 * astra_mood.js — shared emotion → visuals/action mapping for Vessel + dashboard.
 * Inspired by astra-vessel mood.ts + vessel-actions.ts.
 * Axes match affect.py: valence [-1,1], arousal [-1,1] or [0,1], curiosity [-1,1] or [0,1].
 */
(function (global) {
  "use strict";

  function clamp(x, lo, hi) {
    return Math.max(lo, Math.min(hi, x));
  }

  function toneFromValence(v) {
    if (v > 0.45) return "buoyant";
    if (v > 0.15) return "warm";
    if (v > -0.15) return "even";
    if (v > -0.45) return "subdued";
    return "raw";
  }

  function energyLabel(arousal) {
    var a = Math.abs(arousal);
    if (a > 0.55) return "energised";
    if (a > 0.25) return "restless";
    return "settled";
  }

  function moodLine(mood) {
    mood = mood || {};
    var tone = mood.tone || toneFromValence(Number(mood.valence) || 0);
    var energy = energyLabel(Number(mood.arousal) || 0);
    var spark = (Number(mood.curiosity) || 0) > 0.55 ? ", curious" : "";
    return "mood: " + tone + " and " + energy + spark;
  }

  var TONE_COLORS = {
    buoyant: { primary: 0x3fb950, secondary: 0x7de0a8, rim: 0x5eead4, blush: 0xff8fab, glow: 0xa8f0c8, skinTint: 0xf0d4c4 },
    warm:    { primary: 0xd29922, secondary: 0xf0c060, rim: 0xffc48a, blush: 0xff9a7a, glow: 0xffd4a8, skinTint: 0xe8c8b0 },
    even:    { primary: 0x58a6ff, secondary: 0xa78bfa, rim: 0xffb7d5, blush: 0xff9ec8, glow: 0xe8b4d4, skinTint: 0xe4c8b8 },
    subdued: { primary: 0x7c6fa8, secondary: 0xa78bfa, rim: 0xa8b4d8, blush: 0xc4a0b8, glow: 0x8a9ab8, skinTint: 0xc8b0a4 },
    raw:     { primary: 0xf85149, secondary: 0xff7896, rim: 0xff7a9a, blush: 0xff5a7a, glow: 0xff90a8, skinTint: 0xd8a898 },
  };

  /** Full visual palette for procedural + portrait chrome. */
  function paletteFromMood(mood, cognitive) {
    mood = mood || {};
    cognitive = cognitive || mood.cognitive_state || mood.cog || "idle";
    var v = Number(mood.valence) || 0;
    var a = Math.max(0, Number(mood.arousal) || 0); // treat negative arousal as calm
    var c = Math.max(0, Number(mood.curiosity) || 0);
    var tone = mood.tone || toneFromValence(v);
    var colors = TONE_COLORS[tone] || TONE_COLORS.even;

    var posture = v * 0.55 + a * 0.15;
    var breathRate = 0.35 + a * 0.55;
    var floatAmp = 0.02 + Math.max(0, c - 0.4) * 0.04;
    var smile = clamp(v * 1.2, -1, 1);
    var browRaise = c * 0.6 - Math.max(0, -v) * 0.4;
    // Keep eyes clearly open at rest. Low eyeOpen used to feed squint math and
    // made lids look half-shut even when blink was 0.
    var eyeOpen = 0.88 + a * 0.1 - Math.max(0, -v) * 0.08;
    var eyeGlow = 0.15 + c * 0.35 + Math.max(0, v) * 0.2;

    if (cognitive === "thinking") {
      breathRate += 0.25;
      browRaise += 0.35;
      eyeOpen = Math.min(1, eyeOpen + 0.06);
      posture += 0.12;
      eyeGlow += 0.2;
    } else if (cognitive === "dreaming") {
      floatAmp += 0.08;
      breathRate = 0.28;
      eyeOpen = 0.7;
      smile *= 0.4;
      eyeGlow = 0.45;
      posture -= 0.08;
    } else if (cognitive === "speaking") {
      breathRate += 0.1;
      smile = clamp(smile + 0.08, -1, 1);
    } else if (cognitive === "frustrated") {
      browRaise -= 0.25;
      smile = Math.min(smile, -0.2);
      posture -= 0.15;
      breathRate += 0.2;
    }

    return {
      tone: tone,
      label: tone,
      energy: energyLabel(a),
      primary: colors.primary,
      secondary: colors.secondary,
      rim: colors.rim,
      blush: colors.blush,
      glow: colors.glow,
      skinTint: colors.skinTint,
      eyeGlow: Math.min(1, eyeGlow),
      posture: clamp(posture, -1, 1),
      breathRate: breathRate,
      floatAmp: floatAmp,
      smile: clamp(smile, -1, 1),
      browRaise: clamp(browRaise, -0.5, 1),
      eyeOpen: clamp(eyeOpen, 0.55, 1),
      cognitive: cognitive,
    };
  }

  var BASE_ACTIONS = {
    buoyant: {
      action: "bounce", label: "light bounce",
      moveSpeed: 1.15, stepBob: 0.022, stride: 0.38, knee: 0.5, armSwing: 0.4,
      lean: -0.02, headPitch: -0.04, wanderInterval: [3.5, 6], gestureChance: 0.12,
    },
    warm: {
      action: "stroll", label: "easy stroll",
      // Was 0.8 — with old cruise math this was a crawl. Stroll should still feel like walking.
      moveSpeed: 1.0, stepBob: 0.016, stride: 0.34, knee: 0.44, armSwing: 0.34,
      lean: 0.02, headPitch: 0, wanderInterval: [5, 9], gestureChance: 0.08,
    },
    even: {
      action: "walk", label: "steady walk",
      moveSpeed: 1.1, stepBob: 0.018, stride: 0.36, knee: 0.46, armSwing: 0.36,
      lean: 0.04, headPitch: 0, wanderInterval: [4.5, 8], gestureChance: 0.06,
    },
    subdued: {
      action: "slump", label: "slow drift",
      moveSpeed: 0.75, stepBob: 0.01, stride: 0.28, knee: 0.34, armSwing: 0.2,
      lean: 0.12, headPitch: 0.12, wanderInterval: [7, 12], gestureChance: 0.03,
    },
    raw: {
      action: "pace", label: "restless pace",
      moveSpeed: 1.2, stepBob: 0.02, stride: 0.4, knee: 0.48, armSwing: 0.4,
      lean: 0.08, headPitch: 0.06, wanderInterval: [2.5, 4.5], gestureChance: 0.1,
    },
  };

  function profileFromMood(mood, cognitive) {
    mood = mood || {};
    cognitive = cognitive || mood.cognitive_state || mood.cog || "idle";
    var tone = mood.tone || toneFromValence(Number(mood.valence) || 0);
    var base = BASE_ACTIONS[tone] || BASE_ACTIONS.even;
    // shallow clone
    var p = {};
    for (var k in base) p[k] = base[k];
    if (cognitive === "thinking") {
      p.action = "think"; p.label = "thinking";
      p.moveSpeed *= 0.35; p.armSwing *= 0.4; p.headPitch = -0.08; p.lean = 0.06;
    } else if (cognitive === "dreaming") {
      p.action = "dream"; p.label = "dreaming";
      p.moveSpeed *= 0.25; p.stepBob *= 0.5; p.armSwing *= 0.3; p.headPitch = 0.05;
    } else if (cognitive === "speaking") {
      p.action = "speak"; p.label = "speaking";
      p.moveSpeed *= 0.45; p.armSwing *= 1.15;
    } else if (cognitive === "celebrating" || (Number(mood.valence) || 0) > 0.75 && (Number(mood.arousal) || 0) > 0.5) {
      p.action = "celebrate"; p.label = "celebrate";
      p.moveSpeed = 1.15; p.stepBob = 0.03; p.armSwing = 0.55; p.gestureChance = 0.25;
    }
    return p;
  }

  function normalizeMood(m) {
    m = m || {};
    return {
      valence: Number(m.valence) || 0,
      arousal: Number(m.arousal) || 0,
      curiosity: Number(m.curiosity) || 0,
      tone: m.tone || toneFromValence(Number(m.valence) || 0),
      cognitive_state: m.cognitive_state || m.cog || "idle",
    };
  }

  global.AstraMood = {
    toneFromValence: toneFromValence,
    energyLabel: energyLabel,
    moodLine: moodLine,
    paletteFromMood: paletteFromMood,
    profileFromMood: profileFromMood,
    normalizeMood: normalizeMood,
    TONE_COLORS: TONE_COLORS,
  };
})(typeof window !== "undefined" ? window : globalThis);
