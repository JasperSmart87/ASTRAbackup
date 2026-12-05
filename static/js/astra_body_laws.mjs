// astra_body_laws.mjs -- STAGED, pure (no DOM, no THREE). Wren, 19 Nov 2026. Switch: ASTRA_BODY_LAWS (off by default; nothing imports state from here when off).
// The same grip / weight / slip / balance / effort / contact-gap laws as the trainer mirror (unified/body_params.py + unified_env.py), so the
// feedback she is told is what the body really did. Tags: MEASURED = read from her vessel file/code, DERIVED, ASSUMED = my number until read off her rig.
export const LAWS = Object.freeze({
  SHOULDER_H: 1.412,        // MEASURED (config.vrm)
  ARM_WRIST: 0.438,         // MEASURED (config.vrm)
  HAND_TIP: 0.09,           // ASSUMED fingertip beyond the wrist
  BEND_DROP_MAX: 0.50,      // DERIVED (pad crouch 0.26 m + trunk flex)
  LEAN_MAX: 0.30,           // ASSUMED
  BODY_KG: 55.0,            // ASSUMED
  ARM_KG: 3.5,              // ASSUMED
  FOOT_HALF: 0.12,          // ASSUMED
  LIFT_MAX_KG: 5.0,         // MEASURED (her holdLift rule)
  TOUCH_GAP: 0.04,          // hand gap that counts as contact
  AIM_CONE: 0.8,            // rad
  SLIP_WINDOW_S: 0.25,
  SLIP_MARGIN: 0.02,        // grip counts as low when below need - 0.02
  RATE_BEND: 1.5, RATE_EXT: 2.5, RATE_GRIP: 4.0,   // ASSUMED slew per second
});
export const REACH = LAWS.ARM_WRIST + LAWS.HAND_TIP;
export const AIM_TAPER = 0.20;  // ASTRA_REACH_TAPER (build 80): linear falloff past AIM_CONE, rad
/** Reach scale from facing error. taper=false restores the hard AIM_CONE cutoff. */
export function reachAimScale(ferr, taper = true) {
  const cone = LAWS.AIM_CONE;
  if (!(ferr > cone)) return 1;
  if (!taper) return 0;
  if (ferr >= cone + AIM_TAPER) return 0;
  return 1 - (ferr - cone) / AIM_TAPER;
}
export const gripNeed = (kg) => Math.min(1.0, 0.15 + 0.17 * kg);                 // ASSUMED law: 5 kg needs full grip
export const bendDrop = (b) => LAWS.BEND_DROP_MAX * b;
export const bendLean = (b) => LAWS.LEAN_MAX * b;
// centre-of-mass offset from the feet centre (m): bend, an arm held out with a load, the arm itself, walking speed
export const comOffset = (b, e, massHeld, speed) => 0.12 * b + (massHeld / LAWS.BODY_KG) * (e * REACH * 0.6) + 0.02 * e + 0.03 * speed;
export const balanceMarginM = (com) => LAWS.FOOT_HALF + 0.05 - com;              // < 0 -> she falls
export const effortOf = (b, e, massHeld) => (LAWS.ARM_KG + massHeld) * e * REACH * 9.81 / 50.0 + 0.3 * b * (1.0 + massHeld / 5.0);
const angDelta = (a, b) => Math.atan2(Math.sin(b - a), Math.cos(b - a));
/** hand gap to a contact point {x,z,h} from a body {x,z,yaw} with bend b, reach e. Returns {gap, dist3, ferr, scale}.
 *  opts.taper (default true, ASTRA_REACH_TAPER) applies a 0.20 rad falloff past AIM_CONE; false is the hard cutoff. */
export function handGap(body, b, e, pt, opts) {
  const sx = body.x + Math.sin(body.yaw) * bendLean(b), sz = body.z + Math.cos(body.yaw) * bendLean(b), sh = LAWS.SHOULDER_H - bendDrop(b);
  const hd = Math.hypot(pt.x - sx, pt.z - sz), dist3 = Math.hypot(hd, pt.h - sh);
  const ferr = Math.abs(angDelta(body.yaw, Math.atan2(pt.x - body.x, pt.z - body.z)));
  const taper = !(opts && opts.taper === false);
  const scale = reachAimScale(ferr, taper);
  return { gap: Math.max(0.0, dist3 - e * REACH * scale), dist3, ferr, scale };
}
const slew = (cur, tgt, rate, dt) => cur + Math.max(-rate * dt, Math.min(rate * dt, tgt - cur));
/** Fresh state. massHeld = 0 until something is in the hand. */
export function newLawsState() { return { b: 0, e: 0, g: 0, massHeld: 0, lowT: 0, peakEffort: 0, peakCom: 0, effortSum: 0, slipped: false, fell: false, why: null }; }
/** One step: slew the three channels toward cmd {bend,reach,grip} (each 0..1), then run slip window + balance. dt in seconds. */
export function stepLaws(s, cmd, dt, speed = 0) {
  s.b = slew(s.b, Math.max(0, cmd.bend || 0), LAWS.RATE_BEND, dt);
  s.e = slew(s.e, Math.max(0, cmd.reach || 0), LAWS.RATE_EXT, dt);
  s.g = slew(s.g, Math.max(0, cmd.grip || 0), LAWS.RATE_GRIP, dt);
  const eff = effortOf(s.b, s.e, s.massHeld); s.effortSum += eff * dt; s.peakEffort = Math.max(s.peakEffort, eff);
  const com = comOffset(s.b, s.e, s.massHeld, speed); s.peakCom = Math.max(s.peakCom, com);
  if (com > LAWS.FOOT_HALF + 0.05 && !s.fell) { s.fell = true; s.why = "balance lost: leaned too far" + (s.massHeld > 0.5 ? " with a load" : ""); }
  if (s.massHeld > 0 && !s.slipped) {
    const need = gripNeed(s.massHeld);
    if (s.g < need - LAWS.SLIP_MARGIN) s.lowT += dt; else s.lowT = 0;
    if (s.lowT >= LAWS.SLIP_WINDOW_S) { s.slipped = true; s.why = "slipped: grip too weak for " + s.massHeld.toFixed(1) + " kg"; }
  }
  return s;
}
/** The plain-words result that goes back to her. kind: grip | touch | refuse | arrive | fail */
export function feedbackLine(s, o) {
  o = o || {};
  const kg = (s.massHeld || o.weightKg || 0);
  const thing = String(o.thing || o.id || "").trim();
  const of = thing ? " the " + thing : "";
  if (o.refused) return "too heavy (" + Number(o.weightKg).toFixed(1) + " kg, limit " + LAWS.LIFT_MAX_KG + " kg)";
  if (s.slipped) return "failed to grip" + of + ": slipped (" + kg.toFixed(2) + " kg needed a firmer grip, I had " + s.g.toFixed(2) + " of " + gripNeed(kg).toFixed(2) + ")";
  if (s.fell) return "failed: " + s.why;
  if (o.held) return "gripped" + of + " firmly, " + kg.toFixed(2) + " kg (effort peak " + s.peakEffort.toFixed(2) + ", balance margin " + (balanceMarginM(s.peakCom) * 100).toFixed(1) + " cm)";
  if (o.touched) return "touched" + (thing ? " the " + thing : " it") + (o.gapCm != null ? " (hand gap " + o.gapCm.toFixed(1) + " cm)" : "");
  return o.why ? "failed: " + o.why : "nothing happened";
}
/** The felt-state fields added to her report when ASTRA_BODY_LAWS is on (empty object otherwise by the caller). */
export function feltFields(s) {
  if (!s || !(s.massHeld > 0)) return {};
  return { grip: +s.g.toFixed(2), gripNeed: +gripNeed(s.massHeld).toFixed(2), effort: +effortOf(s.b, s.e, s.massHeld).toFixed(2),
           balanceMarginCm: +(balanceMarginM(comOffset(s.b, s.e, s.massHeld, 0)) * 100).toFixed(1), holdSlipped: !!s.slipped };
}
