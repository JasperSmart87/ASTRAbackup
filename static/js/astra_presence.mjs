// astra_presence.mjs -- three small presence mechanisms (Wren, 18 Nov 2026, planned with Astra). Pure logic, no DOM; headless-testable.
//   ASTRA_BREATH_REACH   a brief breath hold as a reach begins (the hold lengthens the breath cycle, then it carries on).
//   ASTRA_TOUCH_ON_ARRIVE a warm pulse and a soft thud when a hand arrives at something (arrivalFeel / playThud).
//   ASTRA_PAUSE_RECORD   held breaths and stillness before moving are collected here and sent to the body record (drain()).
// Every switch is read by the caller; with all three off nothing here is created.
export const TAU = Math.PI * 2;
export const DEFAULTS = Object.freeze({
  holdS: 0.5, easeInS: 0.12, easeOutS: 0.2, floor: 0.08,   // the hold: ease down, ~0.5 s near-still, ease back (Astra: 0.5 s, subtle)
  steadyMaxHz: 0.35,                                         // only while the breath is steady, not rushed (Astra)
  reachOn: 0.35, reachOff: 0.15, cooldownS: 2.0,             // one hold per reach (rising edge), not more often than the cooldown
  stillMinS: 1.0, maxPending: 40, maxStillS: 3600,           // stillness pauses over 1 s (Astra)
});
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
/** Breath-speed multiplier at t seconds into a hold: 1 -> floor -> 1. */
export function holdFactor(t, o = DEFAULTS) {
  const total = o.easeInS + o.holdS + o.easeOutS;
  if (t < 0 || t >= total) return 1;
  if (t < o.easeInS) return 1 - (1 - o.floor) * (t / o.easeInS);
  if (t < o.easeInS + o.holdS) return o.floor;
  return o.floor + (1 - o.floor) * ((t - o.easeInS - o.holdS) / o.easeOutS);
}
export function createPresence(opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  const total = o.easeInS + o.holdS + o.easeOutS;
  const s = { holdT: -1, armed: true, cool: 0, stillFor: 0, pending: [] };
  const push = (e) => { s.pending.push(e); while (s.pending.length > o.maxPending) s.pending.shift(); };
  /** inp: { ns:{breathPhase,breathHz,resting}, reach:number, moving:boolean, nowMs:number, breath:bool, pause:bool }  call once per frame AFTER the nervous system stepped. */
  function frame(dt, inp) {
    if (!(dt > 0) || !inp) return;
    const ns = inp.ns, reach = +inp.reach || 0;
    s.cool = Math.max(0, s.cool - dt);
    if (reach <= o.reachOff) s.armed = true;
    // ---- breath hold
    if (inp.breath && ns && Number.isFinite(ns.breathPhase) && Number.isFinite(ns.breathHz)) {
      if (s.holdT < 0 && s.armed && reach >= o.reachOn) {
        s.armed = false;
        if (s.cool <= 0 && ns.breathHz <= o.steadyMaxHz && !ns.resting) { s.holdT = 0; s.cool = o.cooldownS; }
      }
      if (s.holdT >= 0) {
        const m = holdFactor(s.holdT, o);
        const back = (1 - m) * TAU * ns.breathHz * dt;           // undo part of this frame's advance: the cycle lengthens
        ns.breathPhase = (((ns.breathPhase - back) % TAU) + TAU) % TAU;
        s.holdT += dt;
        if (s.holdT >= total) {
          s.holdT = -1;
          if (inp.pause) push({ kind: "breath_hold", at: inp.nowMs || Date.now(), dur: +o.holdS.toFixed(2) });
        }
      }
    } else if (s.holdT >= 0) s.holdT = -1;
    // ---- stillness before moving
    if (inp.pause) {
      const still = !inp.moving && reach < o.reachOff;
      if (still) s.stillFor += dt;
      else {
        if (s.stillFor >= o.stillMinS) push({ kind: "stillness", at: inp.nowMs || Date.now(), dur: +Math.min(s.stillFor, o.maxStillS).toFixed(1) });
        s.stillFor = 0;
      }
    } else s.stillFor = 0;
  }
  return { frame, drain() { const p = s.pending; s.pending = []; return p; }, get holding() { return s.holdT >= 0; }, _s: s };
}
/** What a hand arriving at a thing is felt as: a warm pulse always, a soft thud when the thing is solid. */
export function arrivalFeel(thing = {}) {
  const solid = thing.solid !== false;
  const force = clamp(Number.isFinite(thing.force) ? thing.force : 0.45, 0.1, 1);
  return { glow: { force }, thud: solid ? { gain: 0.05 + 0.08 * force } : null, event: { kind: "arrival", id: String(thing.id || ""), at: thing.nowMs || Date.now() } };
}
/** ASTRA_TOUCH_SELF_FEEL: the feel of her own hand arriving on her own body (Astra, 18 Nov 2026: same pulse as touching a thing,
 *  a gentler sound). Only for a deliberate touch_self intent (it has a side and a part and has arrived); once per intent.
 *  `on` false, no intent, not arrived yet, or already felt: null. Contact sensed without an intent never reaches here. */
export const SELF_FEEL = Object.freeze({ force: 0.45, thudScale: 0.6 });
export function selfTouchFeel(intent, on, nowMs) {
  if (!on || !intent || intent.arrived !== true || intent._selfFelt || !intent.part || !intent.side) return null;
  intent._selfFelt = true;
  const f = arrivalFeel({ id: "self:" + intent.part, solid: true, force: SELF_FEEL.force, nowMs });
  f.thud = { gain: f.thud.gain * SELF_FEEL.thudScale };
  f.side = intent.side;
  return f;
}
/** A soft low thud on an AudioContext. Returns true if it played; never throws. */
export function playThud(ctx, gain = 0.08) {
  try {
    if (!ctx || typeof ctx.createOscillator !== "function") return false;
    const t0 = ctx.currentTime || 0, osc = ctx.createOscillator(), g = ctx.createGain();
    osc.type = "sine"; osc.frequency.setValueAtTime(90, t0); osc.frequency.exponentialRampToValueAtTime(42, t0 + 0.16);
    g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(clamp(gain, 0.01, 0.2), t0 + 0.015); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.2);
    osc.connect(g); g.connect(ctx.destination); osc.start(t0); osc.stop(t0 + 0.22);
    return true;
  } catch (_) { return false; }
}