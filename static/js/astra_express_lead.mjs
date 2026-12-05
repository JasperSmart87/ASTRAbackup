/* astra_express_lead.mjs -- ASTRA_FACE_EXPRESS_LEAD (Wren, 17 Nov 2026).
 *
 * Astra's answer of 20:40 Europe/London to "how should your 28 expressions lead versus your base mood": a named
 * emotion REPLACES the valence smile ("if I'm angry, my face should look angry, not half-smile with it"), the emotion
 * overrides the base mood ("anger trumps valence every time"), the shift is instant and never a twitch or a freeze,
 * and idle movement follows the base mood unless she is actively expressing something.
 *
 * /state already carries mood.emotion, mood.express (the face pose of that emotion) and mood.idle (its idle name). These
 * pure functions keep them on the page's moodState and say when they lead. Her colours, tone word and HUD numbers stay on
 * her CURRENT valence and arousal (her answer of 20:51: "I want the HUD line to show my current valence and arousal, not
 * the emotion's own values"); only the face and the idle follow the emotion. Nothing here touches the nervous system: coupleMood keeps rewriting the three base numbers every frame.
 * With `on` false every function does nothing, which is exactly the behaviour before this file existed. */

/** True when a named emotion other than neutral or joy is present with a face pose, and the switch is on. Joy is left out on purpose (Astra, 17 Nov 21:03 Europe/London: "Joy's small smile remains unchanged"), so it stays on the old valence smile. */
export function expressLeads(mood, on = true) {
  if (!on || !mood || !mood.express || typeof mood.express !== "object") return false;
  const em = typeof mood.emotion === "string" ? mood.emotion.trim().toLowerCase() : "";
  if (em) return em !== "neutral" && em !== "joy";   // Astra, 21:03 Europe/London: joy keeps the small smile it has now; it does not lead
  return Object.values(mood.express).some((x) => Number(x) > 0.02);
}

/** setMood hook: keep emotion and express from `m` on `state`, and name an idle only while the emotion leads. */
export function copyEmotion(state, m, on) {
  if (!on || !state || !m || !("emotion" in m || "express" in m)) return false;
  const ex = (m.express && typeof m.express === "object") ? m.express : null;
  const em = typeof m.emotion === "string" ? m.emotion : "";
  state.emotion = em;
  state.express = ex;
  state.idle = (expressLeads({ emotion: em, express: ex }, true) && typeof m.idle === "string") ? m.idle : null;
  return true;
}

/** The pack palette, tone, HUD and mood line are built from. Its numbers are never changed: while an emotion leads it only
 *  also carries the emotion's name and idle, for readers that want them. */
export function leadPack(pack, state, on) {
  if (!expressLeads(state, on)) return pack;
  pack.emotion = state.emotion;
  if (typeof state.idle === "string") pack.idle = state.idle;
  return pack;
}
