// Test/test_presence_fix2.mjs -- run: node Test/test_presence_fix2.mjs  (from the staging files\ folder)
import fs from "node:fs";
import { selfTouchFeel, arrivalFeel, SELF_FEEL } from "../static/js/astra_presence.mjs";
import * as mod from "../static/js/astra_presence.mjs";
let pass = 0, fail = 0; const ok = (c, n, x = "") => { if (c) pass++; else { fail++; console.log("FAIL", n, x); } };
const mk = (o = {}) => ({ part: "chest", side: "right", arrived: true, ...o });
// gating: on, deliberate (side+part), arrived, once
ok(selfTouchFeel(mk(), false, 1) === null, "switch off: nothing");
ok(selfTouchFeel(null, true, 1) === null && selfTouchFeel(undefined, true, 1) === null, "no intent (incidental contact): nothing");
ok(selfTouchFeel(mk({ arrived: false }), true, 1) === null, "not arrived (cut off / short of the part): nothing");
ok(selfTouchFeel({ arrived: true }, true, 1) === null, "no side/part: nothing");
{ const it = mk(); const a = selfTouchFeel(it, true, 5), b = selfTouchFeel(it, true, 6);
  ok(a && b === null, "once per intent");
  // same pulse as a thing, gentler sound
  const thing = arrivalFeel({ id: "bed", solid: true });
  ok(a.glow.force === thing.glow.force && a.glow.force === SELF_FEEL.force, "same pulse force as touching a thing");
  ok(a.thud.gain < thing.thud.gain && Math.abs(a.thud.gain - thing.thud.gain * SELF_FEEL.thudScale) < 1e-9 && a.thud.gain > 0.01, "thud gentler than a thing's, still audible");
  ok(a.side === "right" && a.event.id === "self:chest" && a.event.at === 5, "carries side and id"); }
// arrivalFeel itself unchanged for things
{ const f = arrivalFeel({ id: "x" }); ok(f.glow.force === 0.45 && Math.abs(f.thud.gain - 0.086) < 1e-9, "arrivalFeel default unchanged"); }
// glue: run the glb's own _selfFeel with stubs
const src = fs.readFileSync(new URL("../static/js/astra_vessel_glb.mjs", import.meta.url), "utf8");
const m = src.match(/function _selfFeel\(it\) \{[\s\S]*?\n  \}\n/); ok(!!m, "glb has _selfFeel");
const mkGlue = (flags) => { const log = { glow: [], thud: [] };
  const bone = { updateWorldMatrix() {}, getWorldPosition(v) { v.x = 1; } };
  const THREE = { Vector3: class { constructor() { this.x = 0; } } };
  const bodyExtras = { onTouch: (v, f) => log.glow.push(f) };
  const window = { AudioContext: class { constructor() { this.state = "running"; } } };
  const pm = { selfTouchFeel: mod.selfTouchFeel, playThud: (c, g) => { log.thud.push(g); return true; } };
  const fn = new Function("_presFlags", "_presMod", "_selfBone", "THREE", "bodyExtras", "window", "_thudCtx", m[0] + "\nreturn _selfFeel;");
  return { fn: fn(flags, pm, (n) => (n === "rightHand" ? bone : null), THREE, bodyExtras, window, null), log }; };
{ const g = mkGlue({ self: false }); g.fn(mk()); ok(g.log.glow.length === 0 && g.log.thud.length === 0, "glue: flag off = no pulse, no sound"); }
{ const g = mkGlue({ self: true }); const it = mk(); g.fn(it); g.fn(it); ok(g.log.glow.length === 1 && g.log.thud.length === 1, "glue: deliberate arrived self-touch = one pulse + one thud", JSON.stringify(g.log));
  const g2 = mkGlue({ self: true }); g2.fn(mk({ arrived: false })); g2.fn(null); ok(g2.log.glow.length === 0 && g2.log.thud.length === 0, "glue: not arrived / no intent = nothing"); }
// call sites: only inside the self flag; nothing else in glb calls it
const calls = [...src.matchAll(/_selfFeel\(/g)].length; ok(calls === 3, "_selfFeel: the definition + two call sites (arrival trigger, completion)", String(calls));
ok(/_presFlags\.self && _selfSt\.intent && _selfSt\.intent\.arrived/.test(src), "arrival trigger is gated on the flag and an intent that arrived");
ok(/ok && _presFlags\.self/.test(src), "completion call is gated on arrived + flag");
ok(!/_selfFeel\(/.test(src.split("function _stepSelfTouch")[1].split("// No touch of hers running")[1] || ""), "contact sensed without an intent never calls it");
ok(src.includes('astra_presence.mjs?v=pres2') && !src.includes('astra_presence.mjs?v=pres1'), "presence module cache key bumped");
console.log(`test_presence_fix2: ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);