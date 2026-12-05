/* astra_skin.mjs -- ASTRA_SKIN_SENSE (11 Nov 2026). Pure; unused when the switch is off.
 *
 * A short per-region skin state (wetness, temperature, pressure, texture).
 * The vessel ticks it and puts world.skin on the snapshot. Pain stays out.
 * Rain is never drawn from here.
 */

export const SKIN_C = 33;
export const ROOM_C = 20;
export const REGIONS = Object.freeze(["face", "palms", "thighs", "feet", "back"]);
export const DRY_TAU_S = 120;
export const TEMP_TAU_S = 28;
export const WET_PER_MMH = 0.0035;   // wet += rain_mm/h * this * exposure * dt
export const INDOOR_AIR = 0.15;      // garden 1; doorway (door open) 0.55; indoors damped

const clamp01 = (v) => Math.max(0, Math.min(1, Number(v) || 0));

export function ease(cur, target, dt, tau) {
  const c = Number(cur), t = Number(target), d = Number(dt), k = Number(tau);
  if (!Number.isFinite(c)) return Number.isFinite(t) ? t : 0;
  if (!Number.isFinite(t) || !Number.isFinite(d) || d <= 0) return c;
  if (!Number.isFinite(k) || k <= 0) return t;
  return c + (t - c) * (1 - Math.exp(-d / k));
}

/** Wetness rises in rain when exposed, and otherwise dries with a time constant. */
export function wetStep(wet, rainMmH, exposure, dt, humidity = 50) {
  let w = clamp01(wet);
  const rain = Math.max(0, Number(rainMmH) || 0);
  const exp = clamp01(exposure);
  if (rain > 0.02 && exp > 0.2) {
    w = Math.min(1, w + rain * WET_PER_MMH * exp * Math.max(0, Number(dt) || 0));
  } else {
    const humid = Number.isFinite(Number(humidity)) ? Number(humidity) : 50;
    const tau = DRY_TAU_S * (1 + Math.max(0, (humid - 50) / 200));
    w = ease(w, 0, dt, tau);
  }
  return +clamp01(w).toFixed(4);
}

/** How much of the outdoor air, rain and wind reaches the skin. */
export function exposureOf(zone, doorOpen) {
  if (zone === "garden") return 1;
  if ((zone === "doorway" || zone === "door") && doorOpen) return 0.55;
  return INDOOR_AIR;
}

export function pressureOf(posture, weightKg = 0) {
  const w = Math.max(0, Number(weightKg) || 0);
  const hold = Math.min(1, w > 0 ? 0.15 + w / 5 : 0);
  const p = { face: 0, palms: hold, thighs: 0, feet: 0, back: 0 };
  if (posture === "sit") { p.thighs = 0.7; p.back = 0.28; p.feet = 0.15; }
  else if (posture === "lie") { p.back = 0.8; p.thighs = 0.4; p.feet = 0; }
  else { p.feet = 0.45; }
  return p;
}

export function windWords(ms) {
  const v = Math.max(0, Number(ms) || 0);
  if (v < 0.5) return null;
  if (v < 3.4) return "light breeze";
  if (v < 8) return "breeze";
  if (v < 13.9) return "windy";
  return "very windy";
}

export function wetWord(w) {
  if (w >= 0.6) return "wet";
  if (w >= 0.2) return "damp";
  return null;
}

export function create(now = 0) {
  const regions = {};
  for (const id of REGIONS) regions[id] = { wet: 0, tempC: SKIN_C, pressure: 0, texture: null, contact: null, trend: null };
  return { t: now, regions, airC: ROOM_C, line: "", notable: false };
}

function _name(id) {
  return String(id || "").replace(/_/g, " ");
}

function _contactFor(region, contacts) {
  if (!contacts) return null;
  for (const c of contacts) if (c && c.region === region) return c;
  return null;
}

export function airAt(weather, exposure) {
  const exp = clamp01(exposure);
  if (weather && Number.isFinite(Number(weather.temp_c))) {
    const out = Number(weather.temp_c);
    return +(ROOM_C + (out - ROOM_C) * exp).toFixed(2);
  }
  return ROOM_C;
}

function _targetTemp(region, airC, contact) {
  if (!contact || !Number.isFinite(Number(contact.tempC))) return airC;
  let ct = Number(contact.tempC);
  if (contact.lampOn && Number.isFinite(Number(contact.hotAboveC)) && ct > Number(contact.hotAboveC)) {
    ct = Number(contact.hotAboveC);   // feel the heat; do not go past the catalogue mark into pain
  }
  const eff = clamp01(contact.effusivity == null ? 0.25 : contact.effusivity);
  const w = 0.3 + 0.7 * eff;
  return airC + (ct - airC) * w;
}

/* Rain the skin can feel. The weather feed rounds drizzle to 0.1 mm/h (or 0.0 while its WMO code
 * still says drizzle or rain), which wetted her far too slowly to ever notice: real drizzle is felt
 * at once and dampens skin within a minute or two. A wet code or any measured rain counts as at
 * least DRIZZLE_MMH for wetting. */
export const DRIZZLE_MMH = 0.6;
const WET_CODES = new Set([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99]);
export function rainOf(wx) {
  if (!wx) return 0;
  const mm = (Number(wx.rain_mm) || 0) + (Number(wx.showers_mm) || 0);
  const coded = WET_CODES.has(Number(wx.code));
  if (mm <= 0 && !coded) return 0;
  return Math.max(mm, DRIZZLE_MMH);
}
export function rainWord(wx, rain) {
  const c = Number(wx && wx.code);
  if (c >= 51 && c <= 57) return "drizzle";
  if (rain >= 4) return "heavy rain";
  if (rain >= 1) return "rain";
  return "light rain";
}

export function step(state, dt, input = {}) {
  if (!state || !state.regions) return state;
  const zone = input.zone || "bedroom";
  const exp = exposureOf(zone, !!input.doorOpen);
  const wx = input.weather || null;
  const rain = rainOf(wx);
  const humid = wx && Number.isFinite(Number(wx.humidity_pct)) ? Number(wx.humidity_pct) : (wx && Number.isFinite(Number(wx.humidity)) ? Number(wx.humidity) : 50);
  const airC = airAt(wx, exp);
  state.airC = airC;
  const press = pressureOf(input.posture || "stand", input.weightKg || 0);
  const contacts = input.contacts || [];
  const rainExp = (zone === "garden" || ((zone === "doorway" || zone === "door") && input.doorOpen)) ? exp : 0;
  state.rainOn = rain > 0 && rainExp > 0.2 ? rainWord(wx, rain) : null;   // felt at once, before any wetness builds

  for (const id of REGIONS) {
    const r = state.regions[id];
    const c = _contactFor(id, contacts);
    r.contact = c && c.id ? c.id : null;
    r.texture = (c && c.texture) || null;
    r.pressure = +clamp01(press[id] || 0).toFixed(3);
    const exposed = (id === "face" || id === "palms" || id === "feet" || (id === "back" && rainExp > 0.8)) ? rainExp : 0;
    r.wet = wetStep(r.wet, rain, id === "back" ? exposed * 0.35 : exposed, dt, humid);
    const target = _targetTemp(id, airC, c);
    const eff = c && Number.isFinite(Number(c.effusivity)) ? Number(c.effusivity) : 0.2;
    const tau = TEMP_TAU_S / (0.35 + 0.65 * clamp01(eff));
    const before = r.tempC;
    r.tempC = +ease(r.tempC, target, dt, tau).toFixed(2);
    const d = r.tempC - before;
    r.trend = Math.abs(d) < 0.02 ? null : (d < 0 ? "cooling" : "warming");
  }

  state.line = composeLine(state, input);
  state.notable = !!state.line;
  return state;
}

export function composeLine(state, input = {}) {
  if (!state || !state.regions) return "";
  const parts = [];
  const zone = input.zone || "bedroom";
  const exp = exposureOf(zone, !!input.doorOpen);
  const wx = input.weather || null;
  const sit = input.sittingOn || null;
  const carry = input.carrying || null;

  if (state.rainOn) parts.push(state.rainOn + " on face and hands");
  const order = ["palms", "thighs", "back", "feet", "face"];
  const touching = input.touching || null;   // touch_felt_pkg: a palm resting on a touched thing
  const contactOf = { palms: carry || touching, thighs: sit, back: sit, feet: (zone === "garden" ? "garden" : "floor"), face: null };
  for (const id of order) {
    const r = state.regions[id];
    if (!r) continue;
    const bits = [];
    const ww = wetWord(r.wet);
    if (ww) bits.push(ww);
    const delta = Math.abs((r.tempC || SKIN_C) - SKIN_C);
    if ((r.trend === "cooling" || r.trend === "warming") && (ww || r.pressure >= 0.45 || delta >= 1.5)) bits.push(r.trend);
    else if (delta >= 2.5) bits.push(r.tempC < SKIN_C ? "cool" : "warm");
    const thing = r.contact || contactOf[id];
    if (r.pressure >= 0.45 && thing && id !== "feet") bits.push("pressed by the " + _name(thing));
    else if (r.pressure >= 0.45 && id === "feet") bits.push(thing === "garden" ? "on the grass" : "on the " + _name(thing));
    else if (r.pressure >= 0.45) bits.push("pressed");
    else if (id === "palms" && touching && !carry && thing === touching) bits.push("on the " + _name(thing));
    if (r.texture && thing && (id === "palms" || id === "thighs" || id === "back")) {
      if (!bits.some((b) => b.indexOf("pressed") >= 0)) bits.push(r.texture);
    }
    if (bits.length) parts.push(id + " " + bits.join(", "));
  }

  if (wx && Number.isFinite(Number(wx.temp_c)) && exp >= 0.2) {
    let air = "air " + Math.round(Number(wx.temp_c)) + " °C";
    const feltWind = (Number(wx.wind_ms) || 0) * exp;
    const ww = windWords(feltWind);
    if (ww) air += ", " + ww + " on face";
    parts.push(air);
  } else if (state.regions.face && wetWord(state.regions.face.wet)) {
    /* already in the face clause */
  }

  return parts.join("; ");
}

export function snapshot(state) {
  if (!state) return null;
  const regions = {};
  for (const id of REGIONS) {
    const r = state.regions[id];
    regions[id] = {
      wet: r.wet, tempC: r.tempC, pressure: r.pressure,
      ...(r.texture ? { texture: r.texture } : {}),
      ...(r.contact ? { contact: r.contact } : {}),
    };
  }
  return { line: state.line || "", regions };
}
