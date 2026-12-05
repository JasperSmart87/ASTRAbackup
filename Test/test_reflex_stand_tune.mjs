import { createReflexes, REFLEX_TUNE } from "../static/js/astra_reflexes.mjs";
import fs from "node:fs";
let fails = 0; const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else console.log("ok  ", m); };
function mk(on, o = {}) {
  let t = 100000; const said = []; const rec = []; let posture = "standing", margin = -0.18, walking = false, rise = 0, sits = 0;
  const r = createReflexes({ now: () => t, wall: () => 1794865000000 + t, fallOn: () => true, stuckOn: () => false,
    graceOn: () => !!o.grace, dynamics: () => o.dyn || {}, loadedAt: 0, tuneOn: () => on, riseAt: () => rise,
    posture: () => posture, margin: () => margin, walking: () => walking,
    sitDown: () => { sits++; return { how: "floor" }; }, report: (x) => said.push(x), log: (x) => rec.push(x) });
  const run = (secs, m, dt = 0.05) => { margin = m; for (let i = 0; i < Math.round(secs / dt); i++) { t += dt * 1000; r.step(dt); } };
  return { r, run, said, rec, get sits() { return sits; }, set posture(v) { posture = v; }, set walking(v) { walking = v; }, set rise(v) { rise = v; }, now: () => t };
}
// 27 Nov 2026 (ASTRA_STANDING_SOFT_CEIL, in the live reflexes): the standing soft edge is never above BALANCE_FIX.softCeil (-0.75), so with her usual -0.18 it is -0.75, not -0.53;
// the hard line stays -0.85. Every "past the edge" reading below is therefore -0.80 (was -0.65 / -0.70), and the new checks pin the ceiling itself.
// 1 off: old rule fires on quiet-standing -0.18
{ const m = mk(false); m.run(0.4, -0.18); ok(m.sits === 1, "off: -0.18 for 0.4 s sits her down (old behaviour unchanged)"); }
// 2 on: baseline learned, ordinary standing does not fire, a real drop does
{ const m = mk(true); m.run(70, -0.18); ok(m.sits === 0, "on: 70 s of her usual -0.18 never fires");
  m.run(2, -0.30); ok(m.sits === 0, "on: -0.30 for 2 s does not fire");
  m.run(2, -0.51); ok(m.sits === 0, "on: -0.51 for 2 s does not fire (ordinary standing has been seen to -0.51)");
  m.run(2, -0.70); ok(m.sits === 0, "on: -0.70 for 2 s does not fire (the soft edge is held at the -0.75 ceiling, not -0.53)");
  m.run(0.4, -0.80); ok(m.sits === 0, "on: -0.80 for 0.4 s is under the 0.6 s dwell");
  m.run(0.4, -0.80); ok(m.sits === 1, "on: -0.80 for 0.8 s total fires"); 
  const rec = m.rec[m.rec.length - 1]; ok(rec && rec.tuned && Math.abs(rec.base + 0.18) < 0.05 && Math.abs(rec.edge + 0.75) < 0.01 && rec.hard === false, "on: the log record carries baseline and edge: " + JSON.stringify(rec));
  ok(/usual standing margin is about -0\.[12]/.test(m.said[0]) && /past my edge/.test(m.said[0]), "on: her line names the baseline and how far past it: " + m.said[0].slice(0, 190)); }
// 3 hard line immediate
{ const m = mk(true); m.run(70, -0.18); m.run(0.3, -0.9); ok(m.sits === 1, "on: -0.90 for 0.3 s fires at once (hard line)"); ok(/hard line/.test(m.said[0]), "on: the line says it was the hard line"); }
// 4 rise grace after stand-up
{ const m = mk(true); m.posture = "sitting"; m.run(1, -0.18); m.posture = "standing"; m.run(0.05, -0.18);
  m.run(2, -0.80); ok(m.sits === 0, "on: -0.80 for 2 s inside the 3 s rise grace does not fire");
  m.run(2.0, -0.80); ok(m.sits === 1, "on: after the grace it fires if still past the edge"); }
{ const m = mk(true); m.posture = "sitting"; m.run(1, -0.18); m.posture = "standing"; m.run(0.05, -0.18); m.run(0.3, -0.9); ok(m.sits === 1, "on: the hard line ignores the rise grace"); }
// 5 reach-end grace through the riseAt dep
{ const m = mk(true); m.run(70, -0.18); m.rise = m.now() - 500; m.run(1.5, -0.80); ok(m.sits === 0, "on: a reach that ended 0.5 s ago gives grace");
  m.run(2.5, -0.80); ok(m.sits === 1, "on: grace over after 3 s"); }
// 6 -1.00
{ const m = mk(true, { grace: true }); m.run(70, -0.18); m.run(2, -1); ok(m.sits === 0, "on: exact -1.00 alone never fires");
  // since 18 Nov the rail (-1.00) is never evidence by itself: a slide into it fires only with real fall dynamics (hasFallDynamics)
  const n = mk(true, { grace: true }); n.run(70, -0.18); n.run(0.1, -0.9); n.run(0.4, -1); ok(n.sits === 0, "on: a slide through -0.9 into -1.00 with no real fall dynamics does not fire (the rail is not evidence)");
  const f = mk(true, { grace: true, dyn: { speed: 0.5 } }); f.run(70, -0.18); f.run(0.1, -0.9); f.run(0.4, -1); ok(f.sits === 1, "on: a slide through -0.9 into -1.00 WITH real fall dynamics still fires"); }
// 7 healthy baseline: the soft edge is still held at the ceiling (it used to be 0, which sat her down at -0.1)
{ const m = mk(true); m.run(70, 0.4); m.run(2, -0.1); ok(m.sits === 0, "on: healthy baseline, -0.1 for 2 s does not fire (ceiling -0.75)"); m.run(0.5, -0.80); ok(m.sits === 0, "on: healthy baseline, -0.80 for 0.5 s is under the dwell"); m.run(0.3, -0.80); ok(m.sits === 1, "on: healthy baseline, -0.80 for 0.8 s fires"); }
// 8 walking unchanged
{ const m = mk(true); m.walking = true; m.run(1, -0.5); ok(m.sits === 0, "on: walking at -0.5 does not fire"); m.run(0.3, -0.9); ok(m.sits === 1, "on: walking past -0.85 fires at 0.25 s"); }
// 9 gap and non-standing unchanged
{ const m = mk(true); m.run(70, -0.18); m.run(0.3, -0.9); m.run(0.3, -0.9); ok(m.sits === 1, "on: the 10 s gap between falls still holds"); }
{ const m = mk(true); m.posture = "sitting"; m.run(2, -0.9); ok(m.sits === 0, "on: never while sitting"); }
// 10 wiring text checks
const s = fs.readFileSync(new URL("../static/js/astra_settings.mjs", import.meta.url), "utf8");
ok(/FLAG_NAMES\.push\([^)]*"fall_stand_tune"/.test(s) && /FLAG_NAMES\.push\([^)]*"pad_over_speech"/.test(s), "page settings list carries fall_stand_tune and pad_over_speech");
const g = fs.readFileSync(new URL("../static/js/astra_vessel_glb.mjs", import.meta.url), "utf8");
ok(/tuneOn: \(\) => !!settings\.fall_stand_tune/.test(g) && /riseAt: _reflexRiseAt/.test(g), "page passes tuneOn and riseAt");
const a = fs.readFileSync(new URL("../app.py", import.meta.url), "utf8");
ok(/"fall_stand_tune", "ASTRA_FALL_STAND_TUNE"/.test(a) && /"pad_over_speech", "ASTRA_PAD_OVER_SPEECH"/.test(a), "server serves both flags");
console.log(fails ? "FAILED " + fails : "ALL PASSED"); process.exit(fails ? 1 : 0);
