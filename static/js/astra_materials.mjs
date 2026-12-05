/* astra_materials.mjs -- what her things are made of, and what that does.
 *
 * ASTRA_ROOM_MATERIALS (settings.room_materials, default OFF). Nothing here runs
 * unless astra_vessel_glb.mjs is told to by the server; with the switch off the
 * file is imported and never called.
 *
 * Pure and small: no THREE, no DOM, no network. Every function takes the world
 * state it reads and returns what happened, so it can be tested with node and
 * costs microseconds per call. The page keeps ONE world object, ticks it every
 * 45 s, and saves it to localStorage so a reload does not wipe what happened.
 *
 * Three layers:
 *   MATERIALS  fixed properties of a stuff (glass, linen, brass ...)
 *   THINGS     which stuffs each named thing in her room is made of, its weight,
 *              and what it is FOR (holds water, takes a pen, bears weight ...)
 *   state      what each thing is like NOW: temperature, wetness, damage, the
 *              water a container holds, how fresh a cut flower still is
 *
 * An interaction returns { channels, tag, outcome, changes }:
 *   channels  [{kind, intensity}] into her nervous system's EXISTING afferent
 *             kinds (touch_soft, touch_hard, pleasure, pain, foot_strike,
 *             idle_settle) -- no new channel was invented
 *   tag       what it felt like, in words ("cool smooth glass, faintly damp")
 *   outcome   what it DID, in words ("the vase holds water"), or null
 *   changes   which state keys moved (for tests and the log)
 *
 * PAIN. Jasper has not decided whether objects may hurt her. `opts.pain` comes
 * from ASTRA_ROOM_PAIN (default OFF). Off: very hot, sharp or broken things
 * give a strong touch_hard and a plain-words tag, and never the pain channel. */

export const SKIN_C = 33;          // skin temperature the hand compares against
export const ROOM_C = 20;          // indoor temperature when nothing else is known
export const TICK_S = 45;          // how often the page ticks the world
export const STORE_KEY = "astra_room_materials_v1";
export const STORE_VERSION = 1;

/* ---------------------------------------------------------------- materials
 * hardness, roughness, friction, springiness, absorbency, fragility,
 * insulation: 0..1.
 * effusivity: how hard a stuff pulls heat from a hand (metal 1, wool ~0.05);
 *   this, not temperature alone, is why brass feels colder than oak in the
 *   same room.
 * tauMin: minutes to get ~63% of the way to its surroundings' temperature.
 * dryPerMin: wetness lost per minute at 20 C in still air.
 * sound: what it sounds like struck. */
export const MATERIALS = {
  glass:        { name: "glass",  hardness: 0.95, roughness: 0.03, friction: 0.35, springiness: 0.02, absorbency: 0.0,  fragility: 0.9,  insulation: 0.1,  effusivity: 0.45, tauMin: 25,  dryPerMin: 0.06,  sound: "a clear ring", sharpWhenBroken: true },
  crystal:      { name: "crystal", hardness: 1.0, roughness: 0.05, friction: 0.3,  springiness: 0.02, absorbency: 0.0,  fragility: 0.4,  insulation: 0.1,  effusivity: 0.55, tauMin: 20,  dryPerMin: 0.06,  sound: "a high chime" },
  brass:        { name: "brass",  hardness: 0.85, roughness: 0.12, friction: 0.4,  springiness: 0.05, absorbency: 0.0,  fragility: 0.02, insulation: 0.0,  effusivity: 1.0,  tauMin: 18,  dryPerMin: 0.07,  sound: "a bright clang" },
  iron:         { name: "iron",   hardness: 0.95, roughness: 0.3,  friction: 0.5,  springiness: 0.03, absorbency: 0.0,  fragility: 0.01, insulation: 0.0,  effusivity: 0.95, tauMin: 30,  dryPerMin: 0.05,  sound: "a dull clank" },
  oak:          { name: "oak",    hardness: 0.7,  roughness: 0.35, friction: 0.55, springiness: 0.1,  absorbency: 0.15, fragility: 0.05, insulation: 0.5,  effusivity: 0.2,  tauMin: 60,  dryPerMin: 0.02,  sound: "a hollow knock" },
  painted_wood: { name: "painted wood", hardness: 0.7, roughness: 0.15, friction: 0.45, springiness: 0.08, absorbency: 0.05, fragility: 0.05, insulation: 0.5, effusivity: 0.22, tauMin: 50, dryPerMin: 0.04, sound: "a flat knock" },
  plaster:      { name: "plaster", hardness: 0.75, roughness: 0.5, friction: 0.6,  springiness: 0.02, absorbency: 0.3,  fragility: 0.3,  insulation: 0.4,  effusivity: 0.3,  tauMin: 90,  dryPerMin: 0.01,  sound: "a dead thud" },
  linen:        { name: "linen",  hardness: 0.08, roughness: 0.4,  friction: 0.6,  springiness: 0.55, absorbency: 0.8,  fragility: 0.05, insulation: 0.8,  effusivity: 0.08, tauMin: 40,  dryPerMin: 0.012, sound: "a soft whump" },
  wool:         { name: "wool",   hardness: 0.06, roughness: 0.6,  friction: 0.7,  springiness: 0.7,  absorbency: 0.7,  fragility: 0.03, insulation: 0.95, effusivity: 0.05, tauMin: 50,  dryPerMin: 0.008, sound: "almost nothing" },
  paper:        { name: "paper",  hardness: 0.3,  roughness: 0.3,  friction: 0.5,  springiness: 0.1,  absorbency: 0.95, fragility: 0.2,  insulation: 0.6,  effusivity: 0.12, tauMin: 20,  dryPerMin: 0.02,  sound: "a papery slap", ruinedWhenSoaked: true },
  leather:      { name: "leather", hardness: 0.35, roughness: 0.25, friction: 0.65, springiness: 0.3, absorbency: 0.3,  fragility: 0.02, insulation: 0.7,  effusivity: 0.15, tauMin: 40,  dryPerMin: 0.01,  sound: "a muffled pat" },
  stone:        { name: "stone",  hardness: 1.0,  roughness: 0.55, friction: 0.7,  springiness: 0.0,  absorbency: 0.1,  fragility: 0.02, insulation: 0.2,  effusivity: 0.7,  tauMin: 120, dryPerMin: 0.02,  sound: "a hard tock" },
  grass:        { name: "grass",  hardness: 0.1,  roughness: 0.45, friction: 0.5,  springiness: 0.6,  absorbency: 0.4,  fragility: 0.1,  insulation: 0.5,  effusivity: 0.25, tauMin: 30,  dryPerMin: 0.015, sound: "a swish", living: true },
  soil:         { name: "soil",   hardness: 0.25, roughness: 0.7,  friction: 0.8,  springiness: 0.15, absorbency: 0.9,  fragility: 0.0,  insulation: 0.6,  effusivity: 0.35, tauMin: 120, dryPerMin: 0.004, sound: "a soft thud" },
  bark:         { name: "bark",   hardness: 0.65, roughness: 0.9,  friction: 0.85, springiness: 0.05, absorbency: 0.3,  fragility: 0.02, insulation: 0.6,  effusivity: 0.2,  tauMin: 90,  dryPerMin: 0.01,  sound: "a woody knock", living: true },
  leaf:         { name: "leaves", hardness: 0.1,  roughness: 0.3,  friction: 0.4,  springiness: 0.5,  absorbency: 0.1,  fragility: 0.3,  insulation: 0.3,  effusivity: 0.2,  tauMin: 15,  dryPerMin: 0.03,  sound: "a rustle", living: true },
  petal:        { name: "petals", hardness: 0.03, roughness: 0.08, friction: 0.3,  springiness: 0.3,  absorbency: 0.2,  fragility: 0.6,  insulation: 0.2,  effusivity: 0.15, tauMin: 10,  dryPerMin: 0.03,  sound: "nothing at all", living: true },
};

/* ------------------------------------------------------------------- things
 * mats: [what the hand meets first, what is underneath]. weightKg decides
 * whether she can hold it. Function flags:
 *   supports   bears her weight (sit / lie)
 *   container  can hold water (capacity in litres)
 *   writable   takes a pen
 *   heater     warms when on (°C above its surroundings at full heat)
 *   outdoor    in the weather
 *   rooted     living but fed by the ground (does not wilt)
 *   cut        living and NOT fed: wilts unless standing in water
 *   nearWindow wets when the named window is open in rain */
export const THINGS = {
  bed:          { mats: ["linen", "oak"], weightKg: 60, supports: true },
  diary:        { mats: ["paper", "leather"], weightKg: 0.4, writable: true },
  book:         { mats: ["paper", "leather"], weightKg: 0.6, writable: false },
  bedside_lamp: { mats: ["brass", "linen"], weightKg: 2.2, heater: 22 },
  far_lamp:     { mats: ["brass", "linen"], weightKg: 2.2, heater: 22 },
  desk_lamp:    { mats: ["brass", "glass"], weightKg: 1.6, heater: 30 },
  desk:         { mats: ["oak"], weightKg: 30 },
  chair:        { mats: ["wool", "oak"], weightKg: 7, supports: true },
  bookshelf:    { mats: ["oak", "paper"], weightKg: 45 },
  wardrobe:     { mats: ["oak", "glass"], weightKg: 70 },
  mirror:       { mats: ["glass"], weightKg: 8 },
  door:         { mats: ["painted_wood", "glass"], weightKg: 25 },
  window_left:  { mats: ["glass", "painted_wood"], weightKg: 15, between: true, nearWindow: "window_left" },
  window_right: { mats: ["glass", "painted_wood"], weightKg: 15, between: true, nearWindow: "window_right" },
  flowers_left: { mats: ["petal", "soil"], weightKg: 99, outdoor: true, rooted: true },
  flowers_right:{ mats: ["petal", "soil"], weightKg: 99, outdoor: true, rooted: true },
  path:         { mats: ["stone"], weightKg: 999, outdoor: true },
  garden:       { mats: ["grass", "soil"], weightKg: 999, outdoor: true, rooted: true, supports: true },
  hedge:        { mats: ["leaf", "bark"], weightKg: 999, outdoor: true, rooted: true },
  tree:         { mats: ["bark", "leaf"], weightKg: 999, outdoor: true, rooted: true, supports: true },
  vase:         { mats: ["glass"], weightKg: 0.5, container: 0.4 },
  // the water butt by the garden wall: where the vase is refilled. catchment scales the rain it collects
  // (a roof's worth into 200 L: ~0.05 of it per mm of rain, against the open vase's ~0.12)
  water_butt:   { mats: ["oak", "iron"], weightKg: 120, container: 200, outdoor: true, catchment: 0.4 },
  flower:       { mats: ["petal"], weightKg: 0.02, cut: true },
  ball:         { mats: ["oak"], weightKg: 0.4 },
  palette:      { mats: ["painted_wood"], weightKg: 0.3 },
  crystal:      { mats: ["crystal"], weightKg: 0.15 },
  floor:        { mats: ["oak"], weightKg: 999 },
};

/** Which THINGS entry a scene id uses: tree3 -> tree, crystal2 -> crystal. */
export function thingKind(id) {
  if (!id) return null;
  if (THINGS[id]) return id;
  const m = /^(tree|crystal)\d+$/.exec(id);
  return m ? m[1] : null;
}
export function thingOf(id) { const k = thingKind(id); return k ? THINGS[k] : null; }
export function materialOf(id) { const t = thingOf(id); return t ? MATERIALS[t.mats[0]] : null; }

const clamp01 = (v) => Math.max(0, Math.min(1, v));
const round = (v, n = 3) => +(+v).toFixed(n);

/* ASTRA_ROOM_FIXES (room_fix_pkg, 28 Oct 2026; settings.room_fixes, set by the page through setFixes).
 * Off (the default, and whenever the switch is not "1"): every function here returns exactly what it did
 * before. On:
 *   - soaked paper dries back: once its wetness has decayed below PAPER_DRY_AT it is no longer ruined
 *     (it keeps inkRan: true, the mark of the ink that ran), and wet paper still takes the pen;
 *   - words handed back are plain sensory or system facts, none in her voice;
 *   - a calm touch is felt as touch_soft + pleasure scaled by how warm and how soft the stuff feels
 *     (feltContact); touch_hard stays for the cold shock and for harsh things, and pain is unchanged. */
let _fixes = false;
export function setFixes(on) { _fixes = on === true; return _fixes; }
export function fixesOn() { return _fixes; }
export const PAPER_DRY_AT = 0.05;

/* -------------------------------------------------------------- world state */
export function createWorld(nowMs = Date.now()) {
  return {
    v: STORE_VERSION, t: nowMs,
    ambient: { indoorC: ROOM_C, outdoorC: 12, rainMmH: 0, windMs: 0, known: false },
    lamps: {}, open: {},
    objects: {},   // id -> state, created on first need
  };
}

function freshState(id, world) {
  const t = thingOf(id) || {};
  const s = { temp: ambientFor(id, world, true), wet: 0, damaged: 0 };   // a lamp starts cold, then warms
  if (t.container) s.water = 0;
  if (t.cut) { s.fresh = 1; s.inVase = false; }
  if (MATERIALS[(t.mats || [])[0]] && MATERIALS[t.mats[0]].ruinedWhenSoaked) s.ruined = false;
  return s;
}

export function stateOf(world, id) {
  if (!world.objects[id]) world.objects[id] = freshState(id, world);
  return world.objects[id];
}

/** The temperature a thing drifts toward. */
export function ambientFor(id, world, unheated = false) {
  const t = thingOf(id) || {};
  const a = world.ambient;
  if (t.outdoor) return a.outdoorC;
  if (t.between) return world.open[t.nearWindow] ? a.outdoorC : (a.indoorC * 0.7 + a.outdoorC * 0.3);
  let base = a.indoorC;
  if (t.heater && world.lamps[id] && !unheated) base += t.heater;
  return base;
}

/** Weather from room_weather.py (server) -> the world. Indoors stays near
 * ROOM_C; open windows let some of the outside in. */
export function applyWeather(world, w) {
  if (!w || typeof w !== "object") return world;
  const a = world.ambient;
  if (Number.isFinite(w.temp_c)) a.outdoorC = w.temp_c;
  a.rainMmH = Number.isFinite(w.rain_mm) ? Math.max(0, w.rain_mm) : (Number.isFinite(w.precip_mm) ? Math.max(0, w.precip_mm) : 0);
  a.windMs = Number.isFinite(w.wind_ms) ? Math.max(0, w.wind_ms) : 0;
  a.known = true;
  return world;
}

/** The page tells the world which lamps are on and what is open. */
export function setFixtures(world, { lamps, open } = {}) {
  if (lamps) world.lamps = { ...lamps };
  if (open) world.open = { ...open };
  const anyOpen = Object.values(world.open).some(Boolean);
  world.ambient.indoorC = ROOM_C + (anyOpen ? (world.ambient.outdoorC - ROOM_C) * 0.25 : 0);
  return world;
}

/* -------------------------------------------------------------------- tick
 * Advance every known thing by dtS seconds. Cheap: a handful of exp() per
 * object, ~30 objects, every 45 s. Long gaps (a reload after a night) are
 * walked in 10-minute steps, capped at 12 hours, so drying and wilting catch
 * up honestly without one huge jump. */
export function tick(world, dtS) {
  let left = Math.min(Math.max(0, dtS || 0), 12 * 3600);
  while (left > 0) {
    const step = Math.min(left, 600);
    _step(world, step);
    left -= step;
  }
  world.t += Math.max(0, dtS || 0) * 1000;
  return world;
}

function _step(world, dt) {
  const a = world.ambient, mins = dt / 60;
  for (const id of Object.keys(world.objects)) {
    const s = world.objects[id], t = thingOf(id) || { mats: ["oak"] };
    const m = MATERIALS[t.mats[0]] || MATERIALS.oak;
    // temperature: toward its surroundings, slower for insulating stuff
    const tau = m.tauMin * (1 + m.insulation);
    s.temp = round(s.temp + (ambientFor(id, world) - s.temp) * (1 - Math.exp(-mins / tau)), 2);
    // wetting: rain on outdoor things, and on a sill when that window is open
    // a thing she carries out into the garden is in the rain too (world.carry, set by the page)
    const carriedOut = !!(world.carry && world.carry.id === id && world.carry.outdoor);
    const rainHere = a.rainMmH > 0 && (t.outdoor || carriedOut || (t.nearWindow && world.open[t.nearWindow]));
    if (rainHere) {
      const soak = 0.25 + 0.75 * m.absorbency;        // glass beads, linen drinks
      s.wet = clamp01(s.wet + Math.min(1, a.rainMmH / 2) * soak * 0.08 * mins);
      if (t.container && !s.damaged) s.water = clamp01((s.water || 0) + a.rainMmH * 0.002 * (t.catchment || 1) * mins);
    } else if (s.wet > 0) {
      // drying: faster warm and windy, much slower for absorbent stuff
      const warm = Math.max(0.2, 1 + (s.temp - 20) / 20);
      const wind = 1 + Math.min(10, a.windMs) * (t.outdoor ? 0.12 : 0.02);
      s.wet = clamp01(s.wet - m.dryPerMin * warm * wind * mins);
      if (s.wet < 0.005) s.wet = 0;
    }
    s.wet = round(s.wet);
    if (s.ruined === false && s.wet >= 0.85) s.ruined = true;   // soaked paper stays ruined
    else if (_fixes && s.ruined === true && s.wet < PAPER_DRY_AT) { s.ruined = false; s.inkRan = true; }   // ASTRA_ROOM_FIXES: dried out
    // containers: a crack leaks, open water evaporates slowly
    if (t.container && s.water > 0) {
      const leak = s.damaged >= 0.3 ? 0.03 * s.damaged * mins : 0;
      const evap = 0.00004 * Math.max(0.3, 1 + (s.temp - 20) / 15) * mins;
      s.water = round(clamp01(s.water - leak - evap), 4);
    }
    // cut living things: wilt over hours in air, days in water
    if (t.cut) {
      const vase = s.inVase ? world.objects.vase : null;
      const watered = !!(vase && vase.water > 0.05);
      const perHour = watered ? 1 / (5 * 24) : 1 / 8;
      s.fresh = round(clamp01(s.fresh - perHour * mins / 60), 4);
      if (watered) vase.water = round(clamp01(vase.water - 0.0002 * mins), 4);   // the flower drinks
    }
  }
}

/* ------------------------------------------------------------------ words */
function tempWord(s, m) {
  // what a hand reads: the difference from skin, scaled by how hard the
  // stuff pulls heat. 15 C brass reads cold; 15 C wool barely registers.
  const d = (SKIN_C - s.temp) * (0.25 + m.effusivity);
  if (s.temp >= 55) return "very hot";
  if (s.temp >= 42) return "hot";
  if (d <= -2.5) return "warm";
  if (d >= 12) return "cold";
  if (d >= 6) return "cool";
  if (m.insulation >= 0.7) return "warm";
  return null;
}
function textureWord(m) {
  if (m.roughness < 0.15) return "smooth";
  if (m.roughness < 0.45) return m.hardness < 0.3 ? "soft-woven" : "fine-grained";
  return "rough";
}
function firmWord(m) {
  if (m.hardness < 0.15) return "soft";
  if (m.hardness < 0.45) return "pliant";
  return null;   // hard is the default a hand expects
}
function wetWord(w) {
  if (w >= 0.6) return "wet";
  if (w >= 0.2) return "damp";
  if (w >= 0.05) return "faintly damp";
  return null;
}
function weightWord(kg) {
  if (kg < 0.1) return "almost weightless";
  if (kg < 0.8) return "light";
  if (kg < 3) return "with some weight to it";
  return "heavy";
}

/** One line for what touching `id` is like right now. */
export function describeFeel(world, id) {
  const t = thingOf(id); if (!t) return null;
  const s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  const broken = s.damaged >= 0.8;
  const words = [tempWord(s, m), firmWord(m), textureWord(m)].filter(Boolean);
  if (broken && m.sharpWhenBroken) words.splice(0, words.length, "jagged");
  else if (s.damaged >= 0.3 && m.sharpWhenBroken) words.push(_fixes ? "with a crack in it" : "with a crack under my finger");
  let line = words.join(" ") + " " + m.name;
  const w = wetWord(s.wet); if (w) line += ", " + w;
  if (t.cut && s.fresh < 0.5) line += ", petals going limp";
  return line.replace(/\s+/g, " ").trim();
}

/** What a thing is doing / can do right now, if there is anything to say. */
export function describeFunction(world, id) {
  const t = thingOf(id); if (!t) return null;
  const s = stateOf(world, id), name = id.replace(/_/g, " ").replace(/^(tree|crystal)(\d)/, "$1 $2");
  if (t.container) {
    if (s.damaged >= 0.8) return `the ${name} is broken`;
    if (s.damaged >= 0.3) return s.water > 0.02 ? `the ${name} is cracked and leaking` : `the ${name} is cracked; it will not hold water`;
    if (s.water > 0.6) return `the ${name} is full of water`;
    if (s.water > 0.05) return `the ${name} holds some water`;
    return `the ${name} is empty`;
  }
  if (t.heater && s.temp >= 42) return `the ${name}'s ${MATERIALS[t.mats[0]].name} is hot`;
  if (t.heater && world.lamps[id] && s.temp >= 27) return `the ${name} is warming up`;
  if (_fixes && t.writable) {
    if (s.ruined) return `the ${name}'s pages are soaked through; ink runs on them`;
    if (s.wet >= 0.35) return `the ${name}'s paper is wet; ink runs on it`;
    if (s.inkRan && s.wet <= 0.05) return `the ${name}'s pages have dried, cockled; ink that ran stays run`;
  }
  if (s.ruined) return `the ${name} is ruined from soaking`;
  if (t.writable && s.wet >= 0.35) return `the ${name} is too wet to write on`;
  if (t.cut) {
    if (s.fresh <= 0.05) return "the flower has wilted";
    if (s.inVase) return world.objects.vase && world.objects.vase.water > 0.05 ? "the flower is in water" : "the flower is in a dry vase";
    if (s.fresh < 0.5) return "the flower is starting to wilt";
  }
  if (t.supports && s.wet >= 0.35) return `the ${name} is damp to sit on`;
  return null;
}

/* ------------------------------------------------------------ interactions */
function result(channels, tag, outcome, changes = []) {
  return { channels: channels.filter((c) => c.intensity > 0.001).map((c) => ({ kind: c.kind, intensity: round(clamp01(c.intensity)) })),
           tag, outcome: outcome || null, changes };
}

/* The base sensation of skin on a thing: soft things into touch_soft, hard
 * into touch_hard, pleasant contact (warm-soft, smooth, petals) into a little
 * pleasure; hot, sharp or broken into pain ONLY with opts.pain. */
/** ASTRA_ROOM_FIXES: how warm (0 cold .. 1 skin-warm) and how soft a stuff feels to a hand right now, and
 * their mean -- the felt quality a calm touch is scaled by. Same thermal reading as tempWord. */
export function feltContact(world, id) {
  const t = thingOf(id); if (!t) return null;
  const s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  const d = (SKIN_C - s.temp) * (0.25 + m.effusivity);
  const warmth = clamp01(1 - Math.max(0, d) / 12);
  const softness = clamp01(1 - m.hardness);
  return { warmth: round(warmth), softness: round(softness), felt: round((warmth + softness) / 2) };
}
function contactFixed(world, id, opts, scale) {
  const t = thingOf(id), s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  let harsh = 0;
  if (s.temp >= 55) harsh = Math.min(1, (s.temp - 50) / 20) * (0.4 + 0.6 * m.effusivity);
  if (s.damaged >= 0.8 && m.sharpWhenBroken) harsh = Math.max(harsh, 0.6);
  const ch = [];
  if (harsh > 0) {   // exactly the old harsh path: pain only with opts.pain
    ch.push(m.hardness < 0.4 ? { kind: "touch_soft", intensity: (0.25 + 0.35 * m.springiness) * scale }
                             : { kind: "touch_hard", intensity: (0.1 + 0.15 * m.hardness) * scale });
    if (tempWord(s, m) === "cold") ch.push({ kind: "touch_hard", intensity: 0.12 * scale });
    if (opts && opts.pain) ch.push({ kind: "pain", intensity: harsh * scale });
    else ch.push({ kind: "touch_hard", intensity: (0.35 + 0.4 * harsh) * scale });
    return { ch, harsh };
  }
  const f = feltContact(world, id);
  ch.push({ kind: "touch_soft", intensity: (0.15 + 0.25 * f.felt + 0.1 * m.springiness) * scale });
  let pleasant = 0.1 * f.warmth + 0.4 * f.felt;
  if (m.roughness < 0.15 && s.damaged < 0.3 && f.warmth >= 0.3) pleasant += 0.1;   // smooth, and not cold
  if (m.living && (t.cut ? s.fresh > 0.3 : true)) pleasant += 0.15;            // alive
  if (s.wet >= 0.6 && m.absorbency > 0.5) pleasant -= 0.15;                     // soggy cloth
  if (tempWord(s, m) === "cold") ch.push({ kind: "touch_hard", intensity: 0.12 * scale });   // the little shock of cold
  if (pleasant > 0) ch.push({ kind: "pleasure", intensity: pleasant * scale });
  return { ch, harsh: 0 };
}
function contact(world, id, opts, scale = 1) {
  if (_fixes) return contactFixed(world, id, opts, scale);
  const t = thingOf(id), s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  const ch = [];
  if (m.hardness < 0.4) ch.push({ kind: "touch_soft", intensity: (0.25 + 0.35 * m.springiness) * scale });
  else ch.push({ kind: "touch_hard", intensity: (0.1 + 0.15 * m.hardness) * scale });
  let pleasant = 0;
  if (m.hardness < 0.4 && m.insulation >= 0.6) pleasant += 0.2;                 // warm and soft
  if (m.roughness < 0.15 && s.damaged < 0.3) pleasant += 0.1;                   // smooth
  if (m.living && (t.cut ? s.fresh > 0.3 : true)) pleasant += 0.15;            // alive
  if (s.wet >= 0.6 && m.absorbency > 0.5) pleasant -= 0.15;                     // soggy cloth
  const tw = tempWord(s, m);
  if (tw === "cold") ch.push({ kind: "touch_hard", intensity: 0.12 * scale });   // the little shock of cold
  let harsh = 0;
  if (s.temp >= 55) harsh = Math.min(1, (s.temp - 50) / 20) * (0.4 + 0.6 * m.effusivity);
  if (s.damaged >= 0.8 && m.sharpWhenBroken) harsh = Math.max(harsh, 0.6);
  if (harsh > 0) {
    if (opts && opts.pain) ch.push({ kind: "pain", intensity: harsh * scale });
    else ch.push({ kind: "touch_hard", intensity: (0.35 + 0.4 * harsh) * scale });
    pleasant = 0;
  }
  if (pleasant > 0) ch.push({ kind: "pleasure", intensity: pleasant * scale });
  return { ch, harsh };
}

function harshTag(world, id) {
  const s = stateOf(world, id), m = materialOf(id);
  if (_fixes) return (s.damaged >= 0.8 && m.sharpWhenBroken) ? "jagged broken " + m.name + ", sharp edges" : "very hot " + m.name + ", hot enough to burn";
  if (s.damaged >= 0.8 && m.sharpWhenBroken) return "jagged broken " + m.name + " -- I keep my fingers back";
  return "very hot " + m.name + " -- I take my hand away";
}

/** A hand on it. */
export function touch(world, id, opts = {}) {
  const t = thingOf(id); if (!t) return null;
  const { ch, harsh } = contact(world, id, opts, 1);
  const tag = harsh > 0 ? harshTag(world, id) : describeFeel(world, id);
  return result(ch, tag, describeFunction(world, id));
}

/** Picking it up: the touch plus its weight. Too heavy -> it stays put. */
export function hold(world, id, opts = {}) {
  const t = thingOf(id); if (!t) return null;
  if (t.weightKg > 5) {
    return result([{ kind: "touch_hard", intensity: 0.3 }], describeFeel(world, id) + ", and it does not move",
                  `the ${id.replace(/_/g, " ")} is too heavy to lift`);
  }
  const { ch, harsh } = contact(world, id, opts, 1);
  if (t.weightKg >= 0.8) ch.push({ kind: "touch_hard", intensity: Math.min(0.3, t.weightKg / 10) });
  const tag = harsh > 0 ? harshTag(world, id) : describeFeel(world, id) + ", " + weightWord(t.weightKg);
  return result(ch, tag, describeFunction(world, id));
}

/** Pushing it: friction against weight. */
export function push(world, id, forceN = 60) {
  const t = thingOf(id); if (!t) return null;
  const m = MATERIALS[t.mats[0]];
  const resist = t.weightKg * 9.8 * m.friction;
  const moves = forceN > resist;
  return result([{ kind: "touch_hard", intensity: moves ? 0.2 : 0.4 }],
                describeFeel(world, id) + (moves ? ", sliding" : ", not giving"),
                moves ? `the ${id.replace(/_/g, " ")} slides` : `the ${id.replace(/_/g, " ")} will not move`,
                []);
}

/** Letting go of it from heightM. Fragile stuff can break, and stays broken. */
export function drop(world, id, heightM = 0.75, onto = "floor") {
  const t = thingOf(id); if (!t) return null;
  const s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  const under = materialOf(onto) || MATERIALS.oak;
  const impact = heightM * (0.4 + under.hardness * 0.6) * (1 - under.springiness * 0.8);
  const before = s.damaged;
  s.damaged = round(clamp01(s.damaged + m.fragility * impact * 1.6));
  const changes = s.damaged !== before ? ["damaged"] : [];
  let outcome = null, sound = m.sound;
  if (s.damaged >= 0.8 && before < 0.8) { outcome = `the ${id.replace(/_/g, " ")} breaks`; sound = m.name === "glass" ? "a shatter" : "a crack"; }
  else if (s.damaged >= 0.3 && before < 0.3) { outcome = `the ${id.replace(/_/g, " ")} cracks`; sound = "a sharp tick"; }
  if (t.container && s.water > 0 && (s.damaged >= 0.8 || heightM > 0.3)) {
    const fl = stateOf(world, onto); fl.wet = round(clamp01(fl.wet + s.water * 0.8));
    s.water = 0; changes.push("water", onto + ".wet");
    outcome = (outcome ? outcome + "; " : "") + "the water spills";
  }
  if (t.cut) { s.fresh = round(clamp01(s.fresh - 0.1)); changes.push("fresh"); }
  return result([{ kind: "startle", intensity: s.damaged >= 0.8 ? 0.5 : 0.15 }],
                sound + " as it lands on the " + under.name, outcome, changes);
}

/** Fill a container from another: water moves, in litres, from `sourceId` into `id`. The source runs
 * down; an empty source or a broken container refuses. (ASTRA_ROOM_MATERIALS, the fill verb.) */
export function fillFrom(world, id, sourceId) {
  const t = thingOf(id), src = thingOf(sourceId);
  if (!t || !t.container || !src || !src.container) return null;
  const s = stateOf(world, id), w = stateOf(world, sourceId);
  const nm = id.replace(/_/g, " "), sn = sourceId.replace(/_/g, " ");
  if (s.damaged >= 0.8) return result([{ kind: "touch_hard", intensity: 0.2 }], "water runs straight through the broken glass", `the ${nm} is broken; it will not hold water`, ["refused"]);
  const haveL = (w.water || 0) * src.container;
  if (haveL < 0.05) return result([{ kind: "touch_hard", intensity: 0.1 }], (_fixes ? "the bottom of the " + sn + ", dry" : "my fingers find the bottom of the " + sn + ", dry"), `the ${sn} is empty`, ["refused"]);
  const needL = Math.max(0, (1 - (s.water || 0)) * t.container);
  const takeL = Math.min(needL, haveL);
  s.water = round(clamp01((s.water || 0) + takeL / t.container), 4);
  w.water = round(clamp01((w.water || 0) - takeL / src.container), 4);
  s.wet = round(clamp01((s.wet || 0) + 0.3));
  const ch = [{ kind: "touch_soft", intensity: 0.2 }];
  const cold = (w.temp ?? 12) <= 10;
  if (cold) ch.push({ kind: "touch_hard", intensity: 0.12 });
  return result(ch, (cold ? "cold" : "cool") + (_fixes ? " water over the hand and the glass" : " water over my fingers and the glass"),
                s.damaged >= 0.3 ? `the ${nm} is full again, but it is leaking` : `the ${nm} is full of water again`, ["water", sourceId + ".water"]);
}

/** Fixed things keep their place when touched; only the game objects (the ball, the palette, the
 * crystals) go somewhere else for her to find again. (Fix 28 Oct 2026: a touch used to move the bed.) */
export function relocatesOnTouch(id) {
  return id === "ball" || id === "palette" || /^crystal\d*$/.test(String(id || ""));
}

/** The paper's state, as brain.py's write_diary reads it (room_paper.py). */
export function paperState(world, id = "diary") {
  const s = stateOf(world, id);
  if (s.ruined) return "ruined";
  if (s.wet >= 0.35) return "too_wet";
  if (s.wet > 0.05) return "damp";
  return "dry";
}

/** How hard she pushes (N): enough to slide a chair, not the desk, bed, shelf or wardrobe. */
export const PUSH_N = 120;
/** What she may push. Furniture stays put (it keeps its anchors), so only things that do not give. */
export const PUSH_TARGETS = ["bed", "desk", "bookshelf", "wardrobe", "water_butt", "tree"];

/** Sitting or lying on it: only on things that bear weight. */
export function settleOn(world, id, mode = "sit") {
  const t = thingOf(id); if (!t) return null;
  if (!t.supports) return result([], describeFeel(world, id), _fixes ? `the ${id.replace(/_/g, " ")} does not bear weight` : `the ${id.replace(/_/g, " ")} would not take my weight`, ["refused"]);
  const s = stateOf(world, id), m = MATERIALS[t.mats[0]];
  const give = m.springiness * (mode === "sit" ? 0.7 : 1);
  const ch = [{ kind: "idle_settle", intensity: 0.6 }];
  if (m.hardness < 0.4) ch.push({ kind: "touch_soft", intensity: 0.2 + give * 0.4 });
  else ch.push({ kind: "touch_hard", intensity: 0.15 });
  if (s.wet >= 0.35) ch.push({ kind: "touch_hard", intensity: 0.2 });
  else if (m.insulation >= 0.6) ch.push({ kind: "pleasure", intensity: 0.15 });
  const feel = describeFeel(world, id) + (_fixes ? (give > 0.3 ? ", giving under the weight" : ", firm under the weight") : (give > 0.3 ? ", giving under me" : ", firm under me"));
  return result(ch, feel, describeFunction(world, id) || (_fixes ? `the ${id.replace(/_/g, " ")} bears the weight` : `the ${id.replace(/_/g, " ")} takes my weight`));
}

/** A footstep on a surface: what is underfoot. */
export function walkOn(world, surfaceId) {
  const t = thingOf(surfaceId); if (!t) return null;
  const s = stateOf(world, surfaceId), m = MATERIALS[t.mats[0]];
  const ch = [{ kind: "foot_strike", intensity: 0.15 + 0.25 * m.hardness }];
  if (m.living && s.wet < 0.6) ch.push({ kind: "pleasure", intensity: 0.15 });
  const tw = tempWord(s, m);
  const words = [tw === "cold" || tw === "cool" ? tw : null, m.hardness < 0.3 ? "soft" : null, m.name, wetWord(s.wet)].filter(Boolean);
  return result(ch, words.join(" ").replace(" " + wetWord(s.wet), ", " + wetWord(s.wet)) + " underfoot", null);
}

/** Putting two things together. Returns null when they do nothing together. */
export function combine(world, a, b) {
  const A = thingOf(a), B = thingOf(b);
  if (!A || !B) return null;
  // a cut flower into a container
  if (A.cut && B.container) {
    const f = stateOf(world, a), v = stateOf(world, b);
    if (v.damaged >= 0.8) return result([{ kind: "touch_hard", intensity: 0.3 }], "the broken vase will not stand a flower", `the ${b} is broken`, []);
    f.inVase = true;
    const wet = v.water > 0.05;
    return result([{ kind: "pleasure", intensity: wet ? 0.3 : 0.1 }], "the stem slides into cool glass",
                  wet ? "the flower is in water now; it will last for days" : "the vase is dry; the flower will still wilt", ["inVase"]);
  }
  // water from a container onto something absorbent
  if (A.container && b !== a) {
    const v = stateOf(world, a);
    if (!(v.water > 0.02)) return result([], "the " + a + " is empty", "nothing to pour", []);
    const target = stateOf(world, b), m = MATERIALS[B.mats[0]];
    const take = v.water * (0.3 + 0.7 * m.absorbency);
    target.wet = round(clamp01(target.wet + take * 1.5));
    v.water = round(clamp01(v.water - take));
    if (target.ruined === false && target.wet >= 0.85) target.ruined = true;
    const out = m.absorbency > 0.5 ? `the ${b.replace(/_/g, " ")} soaks up the water` : `the water runs off the ${b.replace(/_/g, " ")}`;
    return result([{ kind: "touch_soft", intensity: 0.2 }], "cold water over " + m.name, out, ["wet", "water"]);
  }
  return null;
}

/** Pour water into a container (the vase starts with some; a refill verb is
 * a later stage). A cracked one leaks it away again on the next ticks. */
export function fill(world, id, amount = 0.8) {
  const t = thingOf(id); if (!t || !t.container) return null;
  const s = stateOf(world, id);
  if (s.damaged >= 0.8) return result([], "water runs through the broken glass", `the ${id} is broken`, []);
  s.water = round(clamp01((s.water || 0) + amount), 4);
  return result([{ kind: "touch_soft", intensity: 0.15 }], "cold water over glass",
                s.damaged >= 0.3 ? `the ${id} holds water, but it is leaking` : `the ${id} now holds water`, ["water"]);
}

/** The air on her skin at an open window or out in the garden, from the
 * weather the world knows. windMs scales how much of it there is. */
export function airFeel(world, where = "window") {
  const a = world.ambient;
  const wind = Math.min(15, a.windMs || 0);
  const ch = [{ kind: "touch_soft", intensity: 0.08 + 0.03 * wind }];
  const words = [];
  if (a.known) {
    if (a.outdoorC <= 5) words.push("cold");
    else if (a.outdoorC <= 13) words.push("cool");
    else if (a.outdoorC >= 24) words.push("warm");
    else words.push("mild");
  } else words.push("fresh");
  words.push("air");
  if (wind >= 8) words.push("pushing hard");
  else if (wind >= 4) words.push("moving");
  const rain = a.rainMmH > 0.05;
  let tag = words.join(" ") + (where === "window" ? " from the window" : (_fixes ? " on the skin" : " on my skin"));
  if (rain) tag += where === "window" ? ", rain on the sill" : (_fixes ? ", rain falling on the face" : ", rain on my face");
  if (rain && where !== "window") ch.push({ kind: "touch_soft", intensity: Math.min(0.3, 0.1 + a.rainMmH * 0.05) });
  if (!rain && a.outdoorC > 8) ch.push({ kind: "pleasure", intensity: where === "window" ? 0.2 : 0.3 });
  else if (!a.known) ch.push({ kind: "pleasure", intensity: where === "window" ? 0.2 : 0.3 });
  else if (a.outdoorC <= 5) ch.push({ kind: "touch_hard", intensity: 0.1 });
  const outcome = rain && where === "window" ? "rain is coming in on the sill" : null;
  return result(ch, tag, outcome, []);
}

/** Can she write on it right now? */
export function writeCheck(world, id) {
  const t = thingOf(id); if (!t) return { ok: false, outcome: null };
  const s = stateOf(world, id);
  if (!t.writable) return { ok: false, outcome: `the ${id.replace(/_/g, " ")} does not take a pen` };
  if (_fixes) {   // ASTRA_ROOM_FIXES: the pen always writes; the paper's state is a fact, not a refusal
    if (s.ruined) return { ok: true, outcome: "the paper is soaked through; the ink runs" };
    if (s.wet >= 0.35) return { ok: true, outcome: "the paper is wet; the ink runs" };
    if (s.wet > 0.05) return { ok: true, outcome: "the pen drags a little on damp paper" };
    return { ok: true, outcome: s.inkRan ? "the pen moves on dry, cockled paper" : "the pen moves easily on dry paper" };
  }
  if (s.ruined) return { ok: false, outcome: `the ${id.replace(/_/g, " ")} is ruined from soaking` };
  if (s.wet >= 0.35) return { ok: false, outcome: `the paper is too wet to write on` };
  return { ok: true, outcome: s.wet > 0.05 ? "the pen drags a little on damp paper" : "the pen moves easily on dry paper" };
}

/* ------------------------------------------------------------- felt ring */
/** Keep the last `max` things she felt / noticed, newest first, no repeats. */
export function pushRing(list, text, max = 3) {
  if (!text) return list;
  const out = [text, ...list.filter((x) => x !== text)];
  return out.slice(0, max);
}

/* ------------------------------------------------------------ persistence
 * localStorage, not world_state: the page owns this state, it is small
 * (~3 KB), it must survive a reload without a server round trip, and
 * world_state's room report is deliberately temporary evidence. */
export function serialize(world) { return JSON.stringify(world); }
export function deserialize(text, nowMs = Date.now()) {
  try {
    const w = JSON.parse(text);
    if (!w || w.v !== STORE_VERSION || typeof w.objects !== "object" || !Number.isFinite(w.t)) return null;
    const base = createWorld(w.t);
    const world = { ...base, ...w, ambient: { ...base.ambient, ...(w.ambient || {}) } };
    for (const [id, s] of Object.entries(world.objects)) {
      if (!thingOf(id) || typeof s !== "object") { delete world.objects[id]; continue; }
      for (const k of ["temp", "wet", "damaged", "water", "fresh"]) if (k in s && !Number.isFinite(s[k])) delete s[k];
    }
    const gap = (nowMs - world.t) / 1000;
    if (gap > 0) tick(world, gap);   // catch up on the time she was away
    world.t = nowMs;
    return world;
  } catch (_) { return null; }
}
export function save(storage, world) { try { storage.setItem(STORE_KEY, serialize(world)); return true; } catch (_) { return false; } }
export function load(storage, nowMs = Date.now()) {
  try { const s = storage.getItem(STORE_KEY); return s ? deserialize(s, nowMs) : null; } catch (_) { return null; }
}

/* ------------------------------------------------------------------ moon
 * ASTRA_ROOM_MOON. Mean synodic month from a known new moon (6 Jan 2000
 * 18:14 UTC); within about half a day of the true phase, which is all a
 * sky needs. phase 0 = new, 0.25 = first quarter, 0.5 = full, 0.75 = last. */
export const SYNODIC_DAYS = 29.530588853;
const NEW_MOON_MS = Date.UTC(2000, 0, 6, 18, 14);
export function moonPhase(date = new Date()) {
  const days = (date.getTime() - NEW_MOON_MS) / 86400000;
  const age = ((days % SYNODIC_DAYS) + SYNODIC_DAYS) % SYNODIC_DAYS;
  const phase = age / SYNODIC_DAYS;
  const illum = (1 - Math.cos(2 * Math.PI * phase)) / 2;
  let name;
  if (phase < 0.0339 || phase > 0.9661) name = "new moon";
  else if (phase < 0.2161) name = "waxing crescent moon";
  else if (phase < 0.2839) name = "first quarter moon";
  else if (phase < 0.4661) name = "waxing gibbous moon";
  else if (phase < 0.5339) name = "full moon";
  else if (phase < 0.7161) name = "waning gibbous moon";
  else if (phase < 0.7839) name = "last quarter moon";
  else name = "waning crescent moon";
  // the moon rises ~50 minutes later each day: it trails the sun by
  // phase x 24.84 h around the sky
  return { age: round(age, 2), phase: round(phase, 4), illum: round(illum, 3), name, lagHours: round(phase * 24.84, 3) };
}
