/* astra_object_touch.mjs -- ASTRA_HAND_CONTACT / ASTRA_OBJECT_PROFILES (object_touch_pkg, 29 Oct 2026).
 *
 * Pure: no THREE, no DOM. Given the catalogue (static/js/astra_object_profiles.json), the live
 * material state of a thing (astra_materials.mjs world, when ASTRA_ROOM_MATERIALS is on) and which
 * hand arrived, it writes the plain-fact sensation of a hand on a thing in her own space:
 *     "Left hand on crystal1: hard, smooth, cool, light."
 * Facts about the thing and the hand only -- never what she wants, feels about it, or should do.
 * object_profiles.py touch_words() uses the same word rules; the tests compare the two.
 */

export const SKIN_C = 33;     // astra_materials.mjs SKIN_C
export const LIFT_MAX_KG = 5; // astra_materials.mjs hold(): heavier does not lift

export async function loadCatalogue(fetchFn, url = "/static/js/astra_object_profiles.json") {
  try {
    const r = await fetchFn(url, { cache: "no-store" });
    if (!r || !r.ok) return null;
    return await r.json();
  } catch (_) { return null; }
}

export function profileFor(cat, id) {
  if (!cat || !cat.objects || !id) return null;
  let key = cat.objects[id] ? id : null;
  if (!key) {
    for (const p of cat.patterns || []) {
      try { if (new RegExp(p.match).test(id)) { key = p.object; break; } } catch (_) { /* skip */ }
    }
  }
  if (!key) return null;
  const row = JSON.parse(JSON.stringify(cat.objects[key]));
  row.identity = Object.assign({}, row.identity || {}, { id });
  return row;
}

export function weightWord(kg) {
  if (kg < 0.1) return "almost weightless";
  if (kg < 0.8) return "light";
  if (kg < 3) return "with some weight to it";
  if (kg <= LIFT_MAX_KG) return "heavy";
  return "too heavy to lift";
}

/* astra_materials.mjs tempWord(), with the room-temperature word from the catalogue when there is
 * no live temperature. */
export function warmthWord(touch, tempC) {
  if (typeof tempC !== "number") {
    const w = touch && touch.warmth_at_room;
    return w && w !== "neutral" ? w : null;
  }
  if (tempC >= 55) return "very hot";
  if (tempC >= 42) return "hot";
  const d = (SKIN_C - tempC) * (0.25 + (touch.effusivity || 0));
  if (d <= -2.5) return "warm";
  if (d >= 12) return "cold";
  if (d >= 6) return "cool";
  if ((touch.insulation || 0) >= 0.7) return "warm";
  return null;
}

function wetWord(w) {
  if (w >= 0.6) return "wet";
  if (w >= 0.2) return "damp";
  if (w >= 0.05) return "faintly damp";
  return null;
}

/** Feel words for a profile; `live` = {temp, wet, damaged} from the materials world, or null. */
export function feelWords(profile, live = null) {
  const t = profile && profile.touch;
  if (!t) return [];
  const h = +t.hardness || 0, r = +t.roughness || 0, s = +t.springiness || 0;
  const sharp = !!(profile.safety && profile.safety.sharp_when_broken);
  if (live && sharp && live.damaged >= 0.8) {
    const out = ["jagged", "broken"];
    const ww = wetWord(live.wet || 0); if (ww) out.push(ww);
    return out;
  }
  const out = [h < 0.15 ? "soft" : h < 0.45 ? "pliant" : "hard"];
  if (s >= 0.5 && h < 0.45) out.push("springy");
  out.push(r < 0.15 ? "smooth" : r < 0.45 ? "fine-grained" : "rough");
  const w = warmthWord(t, live && typeof live.temp === "number" ? live.temp : undefined);
  if (w) out.push(w);
  if (live) {
    const ww = wetWord(live.wet || 0); if (ww) out.push(ww);
    if (sharp && live.damaged >= 0.3) out.push("cracked");
  }
  if (typeof t.weight_kg === "number") out.push(weightWord(t.weight_kg));
  return out;
}

export function handWord(side) {
  return side === "left" ? "Left hand" : side === "right" ? "Right hand" : "A hand";
}

/** The reached line. fn = astra_materials describeFunction() text or null. */
export function contactLine({ id, side, profile, live = null, fn = null }) {
  const words = feelWords(profile, live);
  const feel = words.length ? words.join(", ") : "contact (no catalogue entry for its feel)";
  let line = `${handWord(side)} on ${id}: ${feel}.`;
  let said = `${handWord(side).toLowerCase()} on it: ${feel}`;
  if (fn) {
    const f = String(fn).trim().replace(/[.!\s]+$/, "");
    line += " " + f.charAt(0).toUpperCase() + f.slice(1) + ".";
    said += "; " + f;
  }
  return { line, said };
}

export function outOfReachLine(id, profile) {
  const where = profile && profile.identity && profile.identity.where;
  return where === "sky" ? `${id} is in the sky, beyond any hand's reach` : `${id} is beyond any hand's reach`;
}

export function shortLine(id, side, shortBy) {
  const cm = typeof shortBy === "number" && shortBy > 0.005 ? Math.round(shortBy * 100) + " cm short of " : "not closed on ";
  return `${handWord(side).toLowerCase()} stopped ${cm}${id}`;
}

export const HAND_ACTION = {
  name: "hand_contact", aliases: ["touch_thing", "hand_on"],
  desc: "put a hand on a thing nearby (steps closer first if needed); hand: left, right or either",
  params: { id: { type: "thing_id" }, hand: { type: "enum", values: ["either", "left", "right"] } },
  op: "hand_contact", hold: 5.0,
};
