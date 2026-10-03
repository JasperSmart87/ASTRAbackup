/**
 * astra_cursor_attention.mjs — she notices where you are looking.
 *
 * Ported from the grok workspace (`src/lib/cursor-attention.ts`). The target
 * taxonomy, the captions and the afferent recipes are theirs.
 *
 * No camera needed: the pointer stands in for your gaze. That is a real
 * simplification, not a hack — for someone using a mouse, where the cursor
 * rests is a decent proxy for where the attention is, and the source's own
 * divergence log settled on it after the camera was blocked in preview.
 *
 * The point of it is not eye-tracking for its own sake. Attention routes into
 * the nervous system as `gaze_attend`, which raises vagal tone and feeds the
 * social rung of the ladder — so being LOOKED AT settles her, and being
 * ignored slowly stops. Combined with the habituation already in the body
 * plane, staring at one spot stops registering while moving attention keeps
 * landing.
 */

/** Where her attention system thinks you are looking. */
export const TARGETS = ["eyes", "chest", "hands", "body", "legs", "floor", "world", "ui", "away"];

/** Interact zone → attention target. */
export function zoneToTarget(zone, onFloor, overCanvas) {
  if (!overCanvas) return "ui";
  if (zone === "head") return "eyes";
  if (zone === "chest") return "chest";
  if (zone === "handL" || zone === "handR") return "hands";
  if (zone === "leg") return "legs";
  if (zone === "hips" || zone === "body") return "body";
  if (onFloor) return "floor";
  return "world";
}

export function attentionCaption(t, motion = 0) {
  switch (t) {
    case "eyes":  return "You're looking at my face — mutual gaze. That lands.";
    case "chest": return "Your eyes are on my chest / heart line. I feel the attention.";
    case "hands": return "You're looking at my hands — ready to meet or play.";
    case "body":  return "You're taking in my whole frame.";
    case "legs":  return "Gaze lower — on my legs. Noticed.";
    case "floor": return "You're looking at the floor — maybe a place to walk.";
    case "world": return "You're looking near me in the room, not quite on me.";
    case "ui":    return "Your attention is on the interface, not the vessel.";
    default:      return motion > 0.2 ? "Cursor moving but unfocused." : "I can't feel your gaze right now.";
  }
}

/** Attention target → nervous-system afferent. Being looked in the eye counts most. */
export function afferentForAttention(target, intensity, isNewTarget) {
  const i = Math.max(0.15, Math.min(1, intensity));
  const spike = isNewTarget ? 1 : 0.55;
  switch (target) {
    case "eyes":  return { kind: "gaze_attend", intensity: 0.55 * i * spike + 0.2, tag: "eyes" };
    case "chest": return { kind: "gaze_attend", intensity: 0.45 * i * spike, tag: "chest" };
    case "hands": return { kind: "gaze_attend", intensity: 0.40 * i * spike, tag: "hands" };
    case "body":  return { kind: "gaze_attend", intensity: 0.35 * i * spike, tag: "body" };
    case "legs":  return { kind: "gaze_attend", intensity: 0.28 * i * spike, tag: "legs" };
    case "floor": return { kind: "gaze_attend", intensity: 0.20 * i * spike, tag: "floor" };
    case "world": return { kind: "gaze_attend", intensity: 0.15 * i * spike, tag: "world" };
    case "ui":
    case "away":  return { kind: "gaze_lost", intensity: 0.5, tag: target };
    default:      return null;
  }
}

export function createAttentionState() {
  return {
    active: false,
    target: "away",
    prevTarget: "away",
    zone: null,
    world: null,
    intensity: 0,
    motion: 0,
    overVessel: false,
    dwell: 0,
    caption: attentionCaption("away", 0),
    _sinceAfferent: 0,
  };
}

/**
 * Advance attention and emit afferents.
 *
 * Afferents are rate-limited to ~2/s rather than fired per frame: at 60 Hz a
 * per-frame gaze event would swamp every other channel in the body plane and
 * pin vagal tone high just for having a cursor on screen.
 */
export function stepAttention(state, dt, sample, ns) {
  const d = Math.max(0.001, Math.min(0.1, dt));
  const target = sample.target;
  const isNew = target !== state.target;

  state.prevTarget = state.target;
  state.target = target;
  state.zone = sample.zone || null;
  state.world = sample.world || null;
  state.overVessel = !!sample.overVessel;
  state.motion = state.motion * 0.85 + (sample.motion || 0) * 0.15;
  state.active = target !== "away" && target !== "ui";

  // Dwell builds while she is being looked at in one place, and decays when not.
  state.dwell = state.active ? Math.min(4, state.dwell + d) : Math.max(0, state.dwell - d * 2);
  // Intensity favours a settled gaze over a cursor being flung about.
  state.intensity = Math.max(0, Math.min(1,
    (state.active ? 0.35 + Math.min(1, state.dwell / 1.6) * 0.5 : 0) - state.motion * 0.25));
  state.caption = attentionCaption(target, state.motion);

  state._sinceAfferent += d;
  if (ns && (isNew || state._sinceAfferent > 0.5)) {
    state._sinceAfferent = 0;
    const a = afferentForAttention(target, state.intensity, isNew);
    if (a) ns.ingest(a.kind, a.intensity, a.tag);
  }
  return state;
}
