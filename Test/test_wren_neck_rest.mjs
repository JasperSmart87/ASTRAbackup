// Wren 21 Oct 2026, ASTRA_NECK_SUPPORT_REST. Run from the repo root (needs "three" resolvable): node Test/test_wren_neck_rest.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  return next(spec, ctx);
}`));
const P = await import(root + "static/js/astra_proprioception.mjs");
const { settings, FLAG_NAMES } = await import(root + "static/js/astra_settings.mjs");
const { Proprioception, neckSupportRestOn, stepJointFatigue, feltFatigue } = P;
let warned = 0; console.warn = () => { warned++; };

assert.ok(FLAG_NAMES.includes("neck_support_rest"));
settings.loaded = false; settings.neck_support_rest = false;
assert.equal(neckSupportRestOn(), true); neckSupportRestOn(); assert.equal(warned, 1, "unloaded -> ON, warned once");
settings.loaded = true; assert.equal(neckSupportRestOn(), false);
settings.neck_support_rest = true; assert.equal(neckSupportRestOn(), true);

// Integrator: rest 0 is the original formula exactly.
const oldStep = (cur, hl, st, k, d) => { const load = Math.min(1, hl * 0.8 + st * 0.6); return  +Math.min(1, Math.max(0, load > 0.12 ? cur + (load - 0.12) * 0.0365 * k * d : cur - 0.018 * d)).toFixed(4); };
for (const [cur, hl, st] of [[0, 0.07, 1], [0.5, 0.5, 0.3], [0.9, 0.05, 0], [0.3, 0, 0.2], [1, 1, 1]]) {
  assert.equal(stepJointFatigue(cur, hl, st, 0.33, 1 / 60, 0), oldStep(cur, hl, st, 0.33, 1 / 60));
}
const run = (rest, L, secs, start = 0, k = 0.33) => { let f = start; for (let i = 0; i < secs * 60; i++) f = stepJointFatigue(f, L[0], L[1], k, 1 / 60, rest); return f; };
// Lying, head turned 90 deg on the pillow: holdLoad 0.9*0.08, neckTwist strain 1.0.
const lyingLoad = [0.9 * 0.08, 1.0];
// Sitting, head turned and unsupported: holdLoad is the raw hold (no relief), same strain.
const sittingLoad = [0.3, 1.0];
assert.equal(run(0, lyingLoad, 300), 1, "old: neck pinned at 1.0 within 5 min");
assert.equal(run(1, lyingLoad, 300), 0, "supported: never builds");
// Eases gradually, not instantly: from 1.0, still stiff after 20 s, clear by ~1 min.
const e20 = run(1, lyingLoad, 20, 1), e60 = run(1, lyingLoad, 60, 1);
assert.ok(e20 > 0.6 && e20 < 0.7, `eased to ${e20} after 20 s`); assert.equal(e60, 0);
// Sitting/standing (never reclined -> rest 0) still fatigues, identical to before.
{ let f = 0, g = 0; for (let i = 0; i < 120 * 60; i++) { f = stepJointFatigue(f, 0.3, 1, 0.33, 1 / 60, 0); g = oldStep(g, 0.3, 1, 0.33, 1 / 60); } assert.equal(f, g); }
assert.ok(run(0, sittingLoad, 120) > 0.6, "sitting, head unsupported: still fatigues (as before; toFixed(4) at 60 Hz quantises the step)");
// Partial support (an arm half resting) sits between.
const half = run(0.5, [0.2, 1], 60, 0, 1), full0 = run(0, [0.2, 1], 60, 0, 1);
assert.ok(half > 0 && half < full0);
assert.equal(feltFatigue(0.9, 1), 0); assert.equal(feltFatigue(0.9, 0), 0.9); assert.ok(Math.abs(feltFatigue(0.8, 0.5) - 0.4) < 1e-9);

// Class-level: _emit chooses the felt fatigue and skips a carried neck.
const p = new Proprioception({});
const emitOnce = (rest) => {
  p.strain = {}; p.hold = { neck: 0.9, leftElbow: 0 }; p.holdLoad = { neck: 0.07, leftElbow: 0 };
  p.fatigue = { neck: 0.95, leftElbow: 0.5 }; p.restSupport = { neck: rest, leftElbow: 0 };
  p._gateAt = {}; p._gateVal = {}; p._pending = []; p.t += 10;
  p._emit(1 / 60, { bodyMode: "idle" });
  return p._pending.filter(e => e.kind === "proprio_fatigue");
};
let ev = emitOnce(1); assert.equal(ev.length, 1); assert.equal(ev[0].tag, "leftElbow", "carried neck not reported; elbow is");
ev = emitOnce(0); assert.equal(ev[0].tag, "neck", "unsupported neck still reported");
settings.neck_support_rest = false; ev = emitOnce(1); assert.equal(ev[0].tag, "neck", "switch off: old behaviour");
settings.neck_support_rest = true;
console.log("test_wren_neck_rest: all assertions passed");
