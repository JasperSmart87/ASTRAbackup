// Test/test_balance_fix.mjs -- run: node Test/test_balance_fix.mjs  (from the staging files\ folder, or the live tree after apply)
// Replays margin cases from the 18 Nov 2026 reflex log (body_pad_controller.jsonl) through the page's reflex unit.
import fs from "node:fs";
import { createReflexes, BALANCE_FIX } from "../static/js/astra_reflexes.mjs";
let fails = 0, pass = 0; const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else pass++; };
function mk(fix, o = {}, mod = createReflexes) {
  let t = 100000; const said = [], rec = []; let posture = "standing", margin = -0.18, walking = false, sits = 0;
  const r = mod({ now: () => t, wall: () => 1794865000000 + t, fallOn: () => true, stuckOn: () => false, graceOn: () => false, loadedAt: 0, tuneOn: () => true, riseAt: () => 0,
    balFixOn: () => fix, posture: () => posture, margin: () => margin, walking: () => walking,
    sitDown: () => { sits++; return { how: "floor" }; }, report: (x) => said.push(x), log: (x) => rec.push(x) });
  const run = (secs, m, dt = 0.05) => { margin = m; for (let i = 0; i < Math.round(secs / dt); i++) { t += dt * 1000; r.step(dt); } };
  return { r, run, said, rec, get sits() { return sits; }, set posture(v) { posture = v; }, set walking(v) { walking = v; } };
}
// 1 the logged misfire: baseline latched high (0.54 at 20:58, 0.46 at 22:05), then ordinary standing -0.19
for (const hi of [0.54, 0.46, 0.57]) {
  const off = mk(false); off.run(20, hi); off.run(3, -0.19); ok(off.sits === 1, "live rule (fix off): quiet -0.19 after readings of " + hi + " sits her down (reproduces the misfire)");
  const on = mk(true); on.run(20, hi); on.run(30, -0.19); ok(on.sits === 0 && on.said.length === 0, "fix on: same series, no sit and no warning (quiet standing is her normal)");
}
// 2 quiet standing for minutes, with the logged -0.17..-0.24 readings, never fires; base stays in the clamp
{ const on = mk(true); const ms = [-0.17, -0.2, -0.24, -0.18, -0.23, -0.2]; for (let k = 0; k < 120; k++) on.run(1, ms[k % ms.length]); ok(on.sits === 0, "fix on: 2 minutes of logged quiet readings never fires");
  const b = on.r._st.base; ok(b >= BALANCE_FIX.baseMin && b <= BALANCE_FIX.baseMax, "baseline stays inside its clamp: " + b.toFixed(3)); }
// 3 baseline cannot be dragged out of range by a long high stretch or a long low one
{ const on = mk(true); on.run(600, 0.66); ok(on.r._st.base <= BALANCE_FIX.baseMax + 1e-9, "after 10 min of +0.66 the baseline is clamped at baseMax");
  on.run(30, -0.19); ok(on.sits === 0, "and ordinary standing straight after it is still fine");
  const lo = mk(true); lo.run(600, -0.7); ok(lo.r._st.base >= BALANCE_FIX.baseMin - 1e-9, "10 min of -0.7 cannot pull the baseline below baseMin"); }
// 4 true falls are still caught
{ const on = mk(true); on.run(10, -0.18); on.run(0.35, -0.90); ok(on.sits === 1, "hard line -0.90 for 0.35 s: sits at once"); ok(/^Balance: sitting you down\. Reflex at /.test(on.said[0]), "her line starts 'Balance: sitting you down.': " + on.said[0].slice(0, 60)); }
{ const on = mk(true); on.run(10, -0.18); on.run(0.7, -0.62); ok(on.sits === 0, "-0.62 for 0.7 s: not yet (needs the dwell)"); ok(on.said.length === 1 && /^Balance warning at /.test(on.said[0]), "...but she is warned once at 0.5 s: " + (on.said[0] || "").slice(0, 120));
  on.run(1.0, -0.62); ok(on.sits === 1, "-0.62 sustained 1.7 s: sits her down"); ok(on.said.filter((s) => /^Balance warning/.test(s)).length === 1, "exactly one warning before the sit"); }
{ const on = mk(true); on.run(10, -0.18); on.run(0.8, -0.70); on.run(5, -0.18); ok(on.sits === 0, "a lean that eases back inside the dwell does not sit her down (warned only)"); }
// 5 walking is unchanged (walking limit -0.85)
{ const a = mk(true), b = mk(false); for (const m of [a, b]) { m.walking = true; m.run(10, -0.3); m.run(0.4, -0.9); } ok(a.sits === 1 && b.sits === 1, "walking: far past the limit sits in both"); }
// 6 switch off identical to the unmodified module on a deterministic noisy series (events, sits, texts)
const origPath = new URL("../../originals/static/js/astra_reflexes.mjs", import.meta.url);
if (fs.existsSync(origPath)) {
  const O = (await import(origPath.href)).createReflexes; let s = 12345; const rnd = () => (s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296;
  const series = []; for (let i = 0; i < 400; i++) series.push([0.3 + rnd() * 2, rnd() < 0.5 ? -0.17 - rnd() * 0.1 : rnd() < 0.5 ? 0.5 + rnd() * 0.2 : -0.4 - rnd() * 0.6]);
  const a = mk(false), b = mk(false, {}, O); for (const [secs, m] of series) { a.run(secs, m); b.run(secs, m); }
  ok(a.sits === b.sits && JSON.stringify(a.said) === JSON.stringify(b.said) && JSON.stringify(a.rec.map((r) => ({ ...r, at: 0 }))) === JSON.stringify(b.rec.map((r) => ({ ...r, at: 0 }))), "fix off: identical to the unmodified reflex module on 400 random segments (" + a.sits + " sits)");
} else console.log("note: originals folder not present (live tree): identity test skipped");
// 7 glb glue: ASTRA_REFLEX_RESUME
const src = fs.readFileSync(new URL("../static/js/astra_vessel_glb.mjs", import.meta.url), "utf8");
const a0 = src.indexOf("let _balFlags = {"), a1 = src.indexOf("  function _reflexSitDown()");
ok(a0 > 0 && a1 > a0, "glb has the resume block");
const body = src.slice(a0, a1);
function glue(o = {}) {
  const told = [], padStarts = [], enq = []; let pos = o.pos || "standing"; let now = 0;
  const env = { performance: { now: () => now }, _posture: () => pos, _pad: { event: (k, t) => told.push(t) }, createPadBody: () => ({}), _padDeps: () => ({}), _padStart: (x) => padStarts.push(x), actionQueue: { enqueue: (o2) => enq.push(...o2) }, fetch: () => ({ then: () => ({ then: () => ({ catch() {} }) }) }) };
  const fn = new Function(...Object.keys(env), body + "\nreturn { keep: _reflexKeep, step: _reflexResumeStep, flags: (f) => { _balFlags = f; }, get st() { return _reflexResume; } };");
  const g = fn(...Object.values(env)); return { g, told, padStarts, enq, setPos: (p) => { pos = p; }, tick: (ms) => { now += ms; } };
}
{ const x = glue(); const go = { op: "pad", id: "a1", source: "mind", inputs: [{ c: "GO" }], text: "go desk_lamp" }, say = { op: "say" }, lie = { op: "lie" };
  x.g.keep([go, say, lie], false); ok(x.g.st && x.g.st.ops.length === 1 && x.g.st.ops[0].id === "a1", "the cancelled go is kept; speech and lie are not");
  ok(/cancelled by the sit: go desk_lamp/.test(x.told[0]) && /stand you back up in about 4 s/.test(x.told[0]) && /send start/.test(x.told[0]), "she is told what was cut and that START is the manual route: " + x.told[0].slice(0, 160));
  x.setPos("sitting"); x.tick(1000); x.g.step(); ok(x.padStarts.length === 0, "not before 4 s");
  x.tick(3500); x.g.step(); ok(x.padStarts.length === 1 && x.padStarts[0].inputs[0].c === "START" && x.padStarts[0].source === "safety_reflex", "after 4 s START is pressed");
  x.setPos("standing"); x.tick(1000); x.g.step(); ok(x.enq.length === 0, "not re-queued before 1.5 s after the stand");
  x.tick(800); x.g.step(); ok(x.enq.length === 1 && x.enq[0].id === "a1" && /put back go desk_lamp/.test(x.told[x.told.length - 1]), "then the go is put back and she is told: " + x.told[x.told.length - 1]); }
{ const x = glue(); x.g.keep([], true); ok(x.g.st && x.g.st.ops.length === 0 && /Nothing was queued/.test(x.told[0]), "nothing queued: told so, still stands her up"); }
{ const x = glue(); x.g.keep([{ op: "pad", id: "q" }], false); x.setPos("asleep"); x.g.step(); ok(x.g.st === null && /did not stand you up/.test(x.told[x.told.length - 1]) && x.padStarts.length === 0, "asleep: no auto-stand, no re-queue, told"); }
{ const x = glue(); x.g.keep([{ op: "pad", id: "q" }], false); x.setPos("standing"); x.g.step(); ok(x.padStarts.length === 0, "she stood herself: START is not pressed again"); x.tick(1600); x.g.step(); ok(x.enq.length === 1, "...but the go is still put back"); }
{ const x = glue(); x.g.keep([{ op: "pad", id: "1" }], false); x.tick(10000); x.g.keep([{ op: "pad", id: "2" }], false); x.tick(10000); x.g.keep([{ op: "pad", id: "3", text: "go bed" }], false);
  ok(x.g.st === null && /third sit-down in two minutes, so I am NOT standing you back up/.test(x.told[x.told.length - 1]) && /go bed/.test(x.told[x.told.length - 1]), "third sit-down in 120 s: stays down and says so"); }
{ const x = glue(); x.g.keep([{ op: "pad", id: "q" }], false); x.setPos("sitting"); x.tick(4100); x.g.step(); x.tick(1600); x.g.step(); ok(x.enq.length === 0 && /could not stand you back up/.test(x.told[x.told.length - 1]), "still sitting after START: told, nothing re-queued"); }
// 8 wiring: flags gate everything; off path identical text
ok(/if \(_balFlags\.resume\) \{ try \{ _reflexKeep\(_cutOps, !!seat\)/.test(src), "sit-down only keeps/tells when ASTRA_REFLEX_RESUME is on");
ok(/balFixOn: \(\) => _balFlags\.fix/.test(src) && /astra_reflexes\.mjs\?v=hg2/.test(src) && !/astra_reflexes\.mjs\?v=hg1/.test(src), "margin fix is behind its flag; reflex module cache key bumped");
ok(/if \(_reflexResume\) _reflexResumeStep\(\)/.test(src), "per-frame step runs only while a resume is pending");
console.log(`test_balance_fix: ${pass} passed, ${fails} failed`); process.exit(fails ? 1 : 0);