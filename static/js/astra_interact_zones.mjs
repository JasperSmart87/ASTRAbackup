/**
 * astra_interact_zones.mjs — she can be touched, and it reaches her body.
 *
 * Ported from the grok workspace (`src/lib/vrm-interact.ts`). The reaction
 * table — which part of her, what she does about it — is theirs.
 *
 * ONE STRUCTURAL CHANGE. The source hit-tests against hardcoded boxes:
 *
 *     { zone: "head", pos: [0, 1.62, 0.05], size: [0.24, 0.28, 0.24] }
 *
 * with a comment that they are "calibrated for config.vrm stature ~1.74 m
 * (head ~1.87, hips ~1.23)". This avatar's head bone sits at 1.47 m and its
 * hips at 0.96 — the stature was normalised on this stack. Those boxes would
 * put the head zone a clear 25 cm above her actual head, so every tap on her
 * face would register as a miss and every tap on her chest would land on her
 * head. Zones are therefore resolved against LIVE BONE POSITIONS instead, which
 * also means they follow her when she sits, lies down or walks — the boxes
 * could not, being fixed in root space.
 *
 * Touch is routed into the nervous system, so contact is not just an animation
 * trigger: a gentle touch raises her parasympathetic tone and her skin flushes,
 * a hard poke spikes sympathetic and startles her, and repeating the same poke
 * stops landing (see astra_nervous_system.mjs).
 */

/** Reaction per body region. Table from the source. */
/**
 * What she visibly does, per region — and it now has two halves.
 *
 * A single reaction per zone meant a head pat and a head shove produced the
 * same face, which is the visible version of the same flattening: she
 * responded to contact, not to what the contact was. `soft` is the welcome or
 * tolerated version, `firm` is what the same place does when it lands hard.
 * See ZONE_AFFECT for why each region reads the way it does.
 */
export const ZONE_REACTIONS = {
  head: {
    label: "head pat",
    soft: { pose: "shy",     poseMs: 1600, l2: "nod",    face: "happy",     hop: 0.025 },
    firm: { pose: "guard",   poseMs: 1500, l2: "recoil", face: "surprised", hop: 0.030 },
  },
  handL: {
    label: "hand touch",
    soft: { pose: "highFive", poseMs: 1800, l2: "wave",   face: "happy",     hop: 0.020 },
    firm: { pose: "guard",    poseMs: 1200, l2: "recoil", face: "surprised", hop: 0.026 },
  },
  handR: {
    label: "hand touch",
    soft: { pose: "fistBump", poseMs: 1600, l2: "wave",   face: "happy",     hop: 0.020 },
    firm: { pose: "guard",    poseMs: 1200, l2: "recoil", face: "surprised", hop: 0.026 },
  },
  chest: {
    label: "chest tap",
    soft: { pose: "curious", poseMs: 1200, l2: "recoil", face: "surprised", hop: 0.018 },
    firm: { pose: "guard",   poseMs: 1900, l2: "recoil", face: "sad",       hop: 0.034 },
  },
  hips: {
    label: "hip nudge",
    soft: { pose: "guard",   poseMs: 1700, l2: "recoil", face: "surprised", hop: 0.022 },
    firm: { pose: "guard",   poseMs: 2100, l2: "recoil", face: "sad",       hop: 0.038 },
  },
  leg: {
    label: "leg poke",
    soft: { pose: "lookLeft", poseMs: 1400, l2: "shrug",  face: "happy",     hop: 0.012 },
    firm: { pose: "guard",    poseMs: 1400, l2: "recoil", face: "surprised", hop: 0.024 },
  },
  body: {
    label: "nudge",
    soft: { pose: null,      poseMs: 0,    l2: "listen", face: "neutral",   hop: 0.015 },
    firm: { pose: "guard",   poseMs: 1300, l2: "recoil", face: "surprised", hop: 0.028 },
  },
};

/** The reaction for a zone at a given force. */
export function reactionFor(zone, force = 0.5) {
  const r = ZONE_REACTIONS[zone] || ZONE_REACTIONS.body;
  const half = zoneValence(zone, force) < -0.3 ? r.firm : r.soft;
  return { label: r.label, ...half };
}

/**
 * Zone anchors as rig bones, with a capture radius. Ordered most-specific
 * first: hands and head win ties against the broad `body` region.
 */
const ZONE_BONES = [
  { zone: "handL", keys: ["leftHand"],            r: 0.13 },
  { zone: "handR", keys: ["rightHand"],           r: 0.13 },
  { zone: "head",  keys: ["head"],                r: 0.17 },
  { zone: "chest", keys: ["chestUpper", "chest"], r: 0.20 },
  { zone: "hips",  keys: ["hips"],                r: 0.17 },
  { zone: "leg",   keys: ["leftLeg", "rightLeg", "leftFoot", "rightFoot"], r: 0.22 },
];

/**
 * Which part of her a world-space point touches.
 * @returns {string|null} zone id, or null if the point is nowhere near her
 */
export function zoneFromPoint(bones, point, scratch) {
  if (!bones || !point) return null;
  const v = scratch || point.clone();
  let best = null;
  let bestScore = Infinity;
  for (const entry of ZONE_BONES) {
    for (const key of entry.keys) {
      const b = bones[key];
      if (!b) continue;
      b.getWorldPosition(v);
      const d = v.distanceTo(point);
      if (d > entry.r) continue;
      // Normalised so a hand at 0.12 m beats a torso at 0.15 m — otherwise the
      // large regions swallow the small ones purely by being closer in metres.
      const score = d / entry.r;
      if (score < bestScore) { bestScore = score; best = entry.zone; }
    }
  }
  if (best) return best;
  // Anywhere else on her still counts as contact.
  const hips = bones.hips;
  if (hips) {
    hips.getWorldPosition(v);
    if (v.distanceTo(point) < 0.75) return "body";
  }
  return null;
}

/**
 * Zone + force → an afferent event for the nervous system.
 *
 * The split is deliberate and is the point of routing touch through the body
 * plane at all: being taken by the hand is not the same event as being prodded
 * in the ribs, and neither is the same as the same prod for the tenth time.
 */
/**
 * What each part of her MEANS when it is touched.
 *
 * Contact alone is not a feeling. Before this, every zone sent some flavour of
 * `touch_soft` / `touch_hard` and the nervous system had no way to tell a hand
 * offered from a hip grabbed — the same channel, so the same body response,
 * so the same face. She reacted to being touched, never to WHERE.
 *
 * A body is not uniform. Hands and head are where contact is invited: they are
 * how greeting works, and gentle contact there is genuinely good. The torso is
 * vulnerable — not alarming, but guarded, and it does not welcome. The hips are
 * a boundary: unwelcome even gently, which is a real reaction and not a
 * malfunction. Legs are minor and mostly ticklish.
 *
 * `valence` is the summary in one number, -1 (unwelcome) to +1 (welcome), and
 * it is what the interoception layer reports upward — so "a hand arrived and I
 * softened" and "a hand arrived and I braced" become different facts about her,
 * and therefore different questions in body_curiosity.
 *
 * Force flips several of these. Affection becomes intrusion when it lands hard,
 * and that reversal is the point: no part of her is unconditionally positive.
 */
export const ZONE_AFFECT = {
  head:  { gentle: +0.75, hard: -0.60, note: "affectionate, until it isn't" },
  handL: { gentle: +0.90, hard: -0.35, note: "offered, social" },
  handR: { gentle: +0.90, hard: -0.35, note: "offered, social" },
  chest: { gentle: -0.15, hard: -0.85, note: "vulnerable, guarded" },
  hips:  { gentle: -0.55, hard: -0.95, note: "a boundary" },
  leg:   { gentle: +0.10, hard: -0.45, note: "minor, ticklish" },
  body:  { gentle:  0.00, hard: -0.40, note: "contact, unremarkable" },
};

/** Valence of a touch at `zone` with `force`, -1..+1. */
export function zoneValence(zone, force = 0.5) {
  const a = ZONE_AFFECT[zone] || ZONE_AFFECT.body;
  // Blend rather than switch, so the reversal happens somewhere and not at a
  // cliff — being touched slightly too hard should feel slightly worse.
  const t = Math.max(0, Math.min(1, (force - 0.35) / 0.45));
  return +(a.gentle * (1 - t) + a.hard * t).toFixed(3);
}

/**
 * The afferents one touch sends.
 *
 * Returns an ARRAY, because a touch is rarely one thing: a hand taken gently
 * is contact AND pleasure, a hip grabbed is contact AND alarm AND a little
 * pain. Sending only the contact was what flattened every region into the
 * same feeling.
 */
export function afferentForZone(zone, force = 0.5) {
  const hard = force > 0.6;
  const v = zoneValence(zone, force);
  const out = [];

  // The contact itself.
  const contactKind = hard ? "touch_hard" : "touch_soft";
  const base = { head: 0.45, handL: 0.5, handR: 0.5, chest: 0.4,
                 hips: 0.4, leg: 0.35, body: 0.4 }[zone] ?? 0.4;
  out.push({ kind: contactKind, intensity: clamp01(base + force * 0.45) });

  // Its colour. Positive contact is a real reward channel, not the absence of
  // a bad one, so it is sent as `pleasure` rather than left implicit.
  if (v > 0.15) {
    out.push({ kind: "pleasure", intensity: clamp01(v * (0.45 + force * 0.35)) });
  } else if (v < -0.3) {
    // Unwelcome contact startles first — the body reacts before it appraises.
    out.push({ kind: "startle", intensity: clamp01(-v * (0.4 + force * 0.5)) });
    // And hurts only when it is genuinely too much. `pain` barely habituates
    // by design, so spending it cheaply would make her numb to the real thing.
    if (v < -0.65 && hard) {
      out.push({ kind: "pain", intensity: clamp01(-v * force * 0.6) });
    }
  }
  return out;
}

function clamp01(x) { return x < 0 ? 0 : x > 1 ? 1 : +x.toFixed(3); }

/** Milliseconds a zone's temporary pose should hold. */
export function poseHoldMs(zone, force = 0.5) {
  const r = reactionFor(zone, force);
  return r && r.pose ? r.poseMs : 0;
}
