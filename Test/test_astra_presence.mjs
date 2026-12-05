// Test/test_astra_presence.mjs -- run: node Test/test_astra_presence.mjs  (from the staging files\ folder)
import { createPresence, holdFactor, arrivalFeel, playThud, TAU, DEFAULTS } from "../static/js/astra_presence.mjs";
let pass = 0, fail = 0; const ok = (c, n, x = "") => { if (c) pass++; else { fail++; console.log("FAIL", n, x); } };
const run = (feat, reachAt, secs, hz = 0.2, ns0 = null) => { const p = createPresence(); const ns = ns0 || { breathPhase: 0, breathHz: hz, resting: false }; let t = 0, unw = 0; const dt = 1 / 60;
  for (let i = 0; i < secs * 60; i++) { t += dt; const before = ns.breathPhase; ns.breathPhase = (ns.breathPhase + TAU * ns.breathHz * dt) % TAU; p.frame(dt, { ns, reach: t >= reachAt && t < reachAt + 1.2 ? 0.9 : 0, moving: false, nowMs: 1000 + t * 1000, ...feat }); } return { ns, p }; };
// profile
ok(holdFactor(-1) === 1 && holdFactor(5) === 1, "outside the hold the factor is 1");
ok(Math.abs(holdFactor(DEFAULTS.easeInS + 0.1) - DEFAULTS.floor) < 1e-9, "inside the hold the breath is near-still");
ok(holdFactor(0.05) < 1 && holdFactor(0.05) > DEFAULTS.floor, "eases down");
// switch off: identical phase
{ const a = run({ breath: false, pause: false }, 1, 4); const base = { breathPhase: 0, breathHz: 0.2 }; let t = 0; const dt = 1 / 60; for (let i = 0; i < 240; i++) base.breathPhase = (base.breathPhase + TAU * 0.2 * dt) % TAU;
  ok(Math.abs(a.ns.breathPhase - base.breathPhase) < 1e-9, "switch off: breath phase identical to an untouched oscillator"); ok(a.p.drain().length === 0, "switch off: nothing recorded"); }
// breath on: the cycle lengthens by about the hold
{ const a = run({ breath: true, pause: false }, 1, 4); const base = (0.2 * 4 * TAU) % TAU; const lag = ((base - a.ns.breathPhase) % TAU + TAU) % TAU; const expect = (TAU * 0.2 * (DEFAULTS.holdS + 0.5 * (DEFAULTS.easeInS + DEFAULTS.easeOutS)) * (1 - DEFAULTS.floor)) % TAU;
  ok(Math.abs(lag - expect) < 0.12 * expect + 0.02, "breath on: the phase falls behind by about the hold", `lag ${lag.toFixed(3)} expect ${expect.toFixed(3)}`); ok(a.p.drain().length === 0, "pause record off: no events even with the hold"); }
// only when steady
{ const a = run({ breath: true, pause: true }, 1, 4, 0.6); ok(a.p.drain().length === 0, "rushed breath (0.6 Hz): no hold"); const r = run({ breath: true, pause: true }, 1, 4, 0.2, { breathPhase: 0, breathHz: 0.2, resting: true }); ok(r.p.drain().length === 0, "resting: no hold"); }
// one per reach, recorded, cooldown
{ const p = createPresence(); const ns = { breathPhase: 0, breathHz: 0.2 }; const dt = 1 / 60; let t = 0; for (let i = 0; i < 60 * 9; i++) { t += dt; const reach = (t > 1 && t < 2.2) || (t > 2.6 && t < 3.6) || (t > 6 && t < 7) ? 0.9 : 0; p.frame(dt, { ns, reach, moving: false, nowMs: 5000 + t * 1000, breath: true, pause: true }); }
  const ev = p.drain().filter((e) => e.kind === "breath_hold"); ok(ev.length === 2, "two holds: the second reach inside the cooldown is skipped, the third counts", String(ev.length)); ok(ev.every((e) => e.dur === 0.5), "hold duration recorded as 0.5 s"); ok(p.drain().length === 0, "drain empties"); }
// stillness
{ const p = createPresence(); const dt = 1 / 60; let t = 0; const ns = { breathPhase: 0, breathHz: 0.2 }; for (let i = 0; i < 60 * 4; i++) { t += dt; p.frame(dt, { ns, reach: 0, moving: t > 3.0, nowMs: 9000 + t * 1000, breath: false, pause: true }); }
  const ev = p.drain(); ok(ev.length === 1 && ev[0].kind === "stillness" && ev[0].dur >= 2.9 && ev[0].dur <= 3.1, "a 3 s stillness before moving is one event", JSON.stringify(ev));
  const q = createPresence(); t = 0; for (let i = 0; i < 60 * 3; i++) { t += dt; q.frame(dt, { ns, reach: 0, moving: Math.floor(t * 2) % 2 === 1 && t > 0.4, nowMs: 1, breath: false, pause: true }); } ok(q.drain().filter((e) => e.dur >= 1).length === 0, "stillness under 1 s is not kept"); }
// pending cap
{ const p = createPresence({ maxPending: 5 }); const ns = { breathPhase: 0, breathHz: 0.2 }; const dt = 1 / 60; for (let k = 0; k < 12; k++) { for (let i = 0; i < 80; i++) p.frame(dt, { ns, reach: 0, moving: false, nowMs: k, breath: false, pause: true }); p.frame(dt, { ns, reach: 0, moving: true, nowMs: k, breath: false, pause: true }); } ok(p.drain().length <= 5, "pending list is capped"); }
// arrival
{ const f = arrivalFeel({ id: "bed", solid: true }); ok(f.glow.force > 0 && f.thud && f.thud.gain > 0.05, "arrival on a solid thing: pulse and thud"); ok(arrivalFeel({ id: "mist", solid: false }).thud === null, "not solid: pulse only");
  const calls = []; const ctx = { currentTime: 0, destination: {}, createOscillator: () => ({ type: "", frequency: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {}, start: () => calls.push("start"), stop() {} }), createGain: () => ({ gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }) };
  ok(playThud(ctx, 0.08) === true && calls.length === 1, "thud plays on a stub audio context"); ok(playThud(null) === false && playThud({}) === false, "no audio: false, no throw"); }
console.log(`astra_presence: ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);