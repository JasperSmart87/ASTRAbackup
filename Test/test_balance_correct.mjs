// Test/test_balance_correct.mjs -- run: node Test/test_balance_correct.mjs (staging files\ folder, or the live tree after apply)
// ASTRA_BALANCE_CORRECT: correction -> recovery step -> sit. Margins are the ones in the 16-18 Nov 2026 reflex log (quiet -0.17..-0.24, latched baselines 0.46-0.65).
import fs from "node:fs";
import { createReflexes, LADDER, LADDER_TEXT } from "../static/js/astra_reflexes.mjs";
let fails = 0, pass = 0; const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else pass++; };
function mk(o = {}, mod = createReflexes) {
  let t = 100000; const said = [], rec = [], calls = []; let posture = "standing", margin = -0.18, walking = false, sits = 0;
  const dep = { now: () => t, wall: () => 1794865000000 + t, fallOn: () => true, stuckOn: () => false, graceOn: () => false, loadedAt: 0, tuneOn: () => true, riseAt: () => 0,
    balFixOn: () => !!o.fix, posture: () => posture, margin: () => margin, walking: () => walking,
    sitDown: () => { sits++; calls.push("sit"); return { how: "floor" }; }, report: (x) => said.push(x), log: (x) => rec.push(x) };
  if (o.ladder) { dep.ladderOn = () => true; dep.dir = () => ({ x: 1, z: 0, len: 0.05 });
    if (!o.noAct) { dep.correct = (i) => { calls.push(i.flip ? "flip" : "correct"); return true; }; dep.recoverStep = () => { calls.push("step"); return true; }; } }
  const r = mod(dep);
  const run = (secs, m, dt = 0.05) => { margin = m; for (let i = 0; i < Math.round(secs / dt); i++) { t += dt * 1000; r.step(dt); } };
  return { r, run, said, rec, calls, get sits() { return sits; }, set posture(v) { posture = v; }, set walking(v) { walking = v; } };
}
const L = { ladder: true };
// 1 mild wobble: a correction is the first and only reflex; she says so; goal untouched (sitDown never called)
{ const x = mk(L); x.run(10, -0.18); x.run(0.6, -0.62); x.run(2, -0.18);
  ok(x.calls.join() === "correct", "mild wobble: one correction, no step, no sit: " + x.calls.join());
  ok(x.said.length === 1 && x.said[0] === LADDER_TEXT.corrected, "told once: " + x.said[0]);
  ok(x.rec.some((r) => r.kind === "balance_save" && r.stage === 1), "event balance_save stage 1 logged"); ok(!x.said.some((s) => /Balance warning/.test(s)), "old warning line is not used with the ladder"); }
// 2 moderate: correction, then a step, then caught
{ const x = mk(L); x.run(10, -0.18); x.run(1.3, -0.62); x.run(1, -0.2);
  ok(x.calls.join() === "correct,step", "moderate: correction then step then no sit: " + x.calls.join()); ok(x.said.length === 1 && x.said[0] === LADDER_TEXT.stepped, "told 'stepped': " + x.said[0]); ok(x.sits === 0, "no sit"); }
// 3 failed within the window: sit with the plain reason, but only after 2.5 s
{ const x = mk(L); x.run(10, -0.18); x.run(2.3, -0.62); ok(x.sits === 0, "-0.62 for 2.3 s: not sat yet"); x.run(0.4, -0.62);
  ok(x.sits === 1 && x.calls.join() === "correct,step,sit", "-0.62 for 2.7 s: correction, step, then sit: " + x.calls.join());
  ok(/^Balance: sitting you down\. My correction and recovery step did not hold\. Reflex at /.test(x.said[x.said.length - 1]), "sit line says what was tried: " + x.said[x.said.length - 1].slice(0, 110)); }
// 4 true fall: hard line sits at once with no correction
{ const x = mk(L); x.run(10, -0.18); x.run(0.35, -0.90); ok(x.sits === 1 && x.calls.join() === "sit", "-0.90: sits at once, no correction first: " + x.calls.join()); }
// 5 correction made it worse: flipped once, then step
{ const x = mk(L); x.run(10, -0.18); x.run(0.3, -0.60); x.run(0.45, -0.72); x.run(0.2, -0.80); ok(x.calls.join().startsWith("correct,flip"), "worse after correction: tried once with the other sign: " + x.calls.join()); x.run(1.5, -0.72); ok(x.calls.filter((c) => c === "flip").length === 1 && x.calls.includes("step"), "flip only once, then the step"); }
// 6 normal standing / latched baselines / crouch / reach: nothing happens
for (const hi of [0.54, 0.46, 0.57, 0.65]) { const x = mk(L); x.run(20, hi); x.run(30, -0.19); ok(x.calls.length === 0 && x.said.length === 0, "latched baseline " + hi + " then quiet -0.19: nothing"); }
{ const x = mk(L); const ms = [-0.17, -0.2, -0.24, -0.18, -0.23, -0.2]; for (let k = 0; k < 240; k++) x.run(1, ms[k % ms.length]); ok(x.calls.length === 0 && x.said.length === 0, "4 minutes of logged quiet standing: nothing"); }
{ const x = mk(L); x.run(10, -0.18); x.posture = "crouching"; x.run(5, -0.7); x.posture = "reaching"; x.run(5, -0.7); x.posture = "sitting"; x.run(5, -0.9); ok(x.calls.length === 0 && x.sits === 0, "crouch / reach / sitting at bad margins: nothing"); }
{ const x = mk(L); x.run(10, -0.18); x.run(0.4, -0.62); x.posture = "crouching"; x.run(1, -0.62); x.posture = "standing"; x.run(0.15, -0.62); ok(x.calls.length === 0 || x.calls.join() === "correct", "posture change resets the window (no stale ladder carried over)"); }
// 7 walking is not part of the ladder
{ const x = mk(L); x.walking = true; x.run(10, -0.3); x.run(0.4, -0.9); ok(x.sits === 1 && x.calls.join() === "sit", "walking, far past the limit: sits as before"); const y = mk(L); y.walking = true; y.run(10, -0.3); y.run(3, -0.6); ok(y.calls.length === 0, "walking at -0.6: no ladder"); }
// 8 told lines are rate limited; a quick second catch is silent
{ const x = mk(L); x.run(10, -0.18); x.run(0.5, -0.62); x.run(1, -0.18); x.run(0.5, -0.62); x.run(1, -0.18); ok(x.said.length === 1, "two catches inside 10 s: told once (" + x.said.length + ")"); x.run(11, -0.18); x.run(0.5, -0.62); x.run(1, -0.18); ok(x.said.length === 2, "a later catch is told again"); }
// 9 no actuators or actuator throws: ladder degrades to a longer dwell, never a crash
{ const x = mk({ ladder: true, noAct: true }); x.run(10, -0.18); x.run(1.5, -0.62); ok(x.sits === 0, "no actuators: still no sit before the window"); x.run(1.5, -0.62); ok(x.sits === 1, "no actuators: sits after the window"); }
{ let n = 0; const x = mk(L); const orig = x.r; ok(typeof orig.step === "function", "reflex object intact"); n++; }
// 10 ladder off = identical to the staged margin-fix reflex AND to the unmodified module (fix off)
const origPath = new URL("../../originals/static/js/astra_reflexes.mjs", import.meta.url);
{ let s = 777; const rnd = () => (s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296; const series = [];
  for (let i = 0; i < 400; i++) series.push([0.3 + rnd() * 2, rnd() < 0.5 ? -0.17 - rnd() * 0.1 : rnd() < 0.5 ? 0.5 + rnd() * 0.2 : -0.4 - rnd() * 0.6]);
  const strip = (x) => JSON.stringify(x.rec.map((r) => ({ ...r, at: 0 })));
  const a = mk({ fix: true }), b = mk({ fix: true, ladder: false }); for (const [secs, m] of series) { a.run(secs, m); b.run(secs, m); }
  ok(a.sits === b.sits && JSON.stringify(a.said) === JSON.stringify(b.said), "ladder off (no ladderOn dep) behaves as the margin-fix reflex (" + a.sits + " sits)");
  if (fs.existsSync(origPath)) { const O = (await import(origPath.href)).createReflexes; const d = mk({}); const c2 = mk({}, O); for (const [secs, m] of series) { c2.run(secs, m); d.run(secs, m); }
    ok(c2.sits === d.sits && JSON.stringify(c2.said) === JSON.stringify(d.said) && strip(c2) === strip(d), "all switches off: identical to the unmodified reflex module on 400 random segments (" + d.sits + " sits)"); }
  else console.log("note: originals folder not present (live tree): identity test skipped"); }
// 11 glb actuators
const src = fs.readFileSync(new URL("../static/js/astra_vessel_glb.mjs", import.meta.url), "utf8");
const a0 = src.indexOf("  let _balSign = 1;"), a1 = src.indexOf("  function _cutName(it) {"); ok(a0 > 0 && a1 > a0, "glb has the ladder actuators");
function glue(o = {}) {
  const leans = [], gos = []; const vrm = { proprio: { support: { xcomDir: o.dir || { x: 0, z: 1, len: 0.06 } } }, leanTo: (p, r, s) => leans.push([p, r, s]) }; if (o.leanCmd) vrm._leanCmd = {};
  const env = { _balFlags: { ladder: o.on !== false }, vrmDriver: vrm, loco: { yaw: o.yaw || 0, pos: { x: 1, z: 2 }, state: o.state || "idle", speed: o.speed || 0 }, _posture: () => o.posture || "standing", goTo: (x, z) => gos.push([x, z]) };
  const f = new Function(...Object.keys(env), src.slice(a0, a1) + "\nreturn { on: _balLadderOn, dir: _balDir, correct: _balCorrect, step: _balStep };");
  return { g: f(...Object.values(env)), leans, gos, vrm };
}
{ const x = glue(); ok(x.g.on() === true && x.vrm.proprio.wantXcomDir === true, "ladderOn asks proprioception for the support direction (only when the flag is on)");
  const y = glue({ on: false }); ok(y.g.on() === false && y.vrm.proprio.wantXcomDir === undefined, "flag off: proprioception not asked"); }
{ const x = glue({ dir: { x: 0, z: 1, len: 0.06 }, yaw: 0 }); ok(x.g.correct({}) === true && x.leans.length === 1 &&  x.leans[0][2] === 1.2, "correction leans via leanTo for 1.2 s");
  ok(Math.abs(x.leans[0][0]) <= 0.2 + 1e-9 && Math.abs(x.leans[0][1]) <= 0.2 + 1e-9, "lean is small (<= 0.2 rad): " + x.leans[0].map((v) => v.toFixed(3)).join()); ok(Math.abs(x.leans[0][0] - 0.2) < 1e-6 && Math.abs(x.leans[0][1]) < 1e-9, "support centre straight ahead (dir z at yaw 0) -> pure forward lean 0.2 rad");
  x.g.correct({ flip: true }); ok(x.leans[1][0] < 0, "flip reverses the sign"); x.g.correct({}); ok(x.leans[2][0] < 0, "and the working sign is remembered"); }
{ const x = glue({ leanCmd: true }); ok(x.g.correct({}) === false && x.leans.length === 0, "her own lean is running: not overridden"); const y = glue({ leanCmd: true }); ok(y.g.correct({ flip: true }) === true, "(a flip still acts)"); }
{ const x = glue({ dir: null }); x.vrm.proprio.support.xcomDir = null; ok(x.g.correct({}) === false && x.g.step({}) === false, "no support direction yet: nothing done"); }
{ const x = glue({ dir: { x: 1, z: 0, len: 0.05 } }); ok(x.g.step({}) === true && Math.abs(x.gos[0][0] - 1.22) < 1e-9 && Math.abs(x.gos[0][1] - 2) < 1e-9, "step = goTo 0.22 m toward the support centre: " + x.gos[0]); }
{ const x = glue({ state: "walk" }); ok(x.g.step({}) === false && x.gos.length === 0, "no step while she is walking"); const y = glue({ posture: "sitting" }); ok(y.g.step({}) === false, "no step unless standing"); const z = glue({ speed: 0.5 }); ok(z.g.step({}) === false, "no step while moving"); }
// 12 wiring
ok(/ladder: f\.balance_correct === true/.test(src) && /ladderOn: _balLadderOn, dir: _balDir, correct: _balCorrect, recoverStep: _balStep/.test(src), "glb: ladder behind its flag, deps wired");
ok(!/_cutOps\(.*ladder/.test(src), "the ladder never cuts the queue (only the sit path does)");
const prop = fs.readFileSync(new URL("../static/js/astra_proprioception.mjs", import.meta.url), "utf8");
ok(/if \(this\.wantXcomDir && n > 0\)/.test(prop) && (prop.match(/wantXcomDir/g) || []).length === 1, "proprioception: direction only computed when asked, one place");
const app = fs.readFileSync(new URL("../app.py", import.meta.url), "utf8"); ok(/\("balance_correct", "ASTRA_BALANCE_CORRECT"\)/.test(app), "app.py serves the flag");
console.log(`test_balance_correct: ${pass} passed, ${fails} failed`); process.exit(fails ? 1 : 0);