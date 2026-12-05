import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { readFileSync } from "node:fs";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  if (spec === "three") return next(${JSON.stringify(root)} + "static/js/vendor/three.module.min.js", ctx);
  return next(spec, ctx);
}`));
const PM = await import(root + "static/js/astra_proprioception.mjs");
const { settings, FLAG_NAMES } = await import(root + "static/js/astra_settings.mjs?v=eh2");
const THREE = await import(root + "static/js/vendor/three.module.min.js");
const text = (p) => readFileSync(new URL(p, root), "utf8");
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; console.log("ok   " + m); };
console.warn = () => {};// ---- Test: ASTRA_SELF_SUPPORT_LOG ----
const { segSegDistance, SELF_SUPPORT, selfSupportLogOn, Proprioception } = PM;
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const cA = V(0, 0, 0), cB = V(0, 0, 0);
ok(Math.abs(segSegDistance(V(0, 0, 0), V(1, 0, 0), V(0, 1, 0), V(1, 1, 0), cA, cB) - 1) < 1e-9, "parallel segments: distance 1");
ok(Math.abs(segSegDistance(V(-1, 0, 0), V(1, 0, 0), V(0, 0.5, -1), V(0, 0.5, 1), cA, cB) - 0.5) < 1e-9 && Math.abs(cA.x) < 1e-9, "crossing segments 0.5 apart; closest points found");
ok(Math.abs(segSegDistance(V(0, 0, 0), V(1, 0, 0), V(3, 0, 0), V(4, 0, 0), cA, cB) - 2) < 1e-9, "collinear gap of 2");
ok(Math.abs(segSegDistance(V(0, 0, 0), V(0, 0, 0), V(0, 0, 1), V(0, 0, 3), cA, cB) - 1) < 1e-9, "a point against a segment");
ok(segSegDistance(V(0, 0, 0), V(0, 0, 0), V(0, 0, 0), V(0, 0, 0), cA, cB) === 0, "two points on each other");
ok(segSegDistance(V(0, 0, 0), V(1, 1, 1), V(1, 1, 1), V(2, 0, 0), cA, cB) < 1e-9, "segments that touch at an end");

settings.loaded = true;
ok(selfSupportLogOn() === false, "off unless the flag is on"); settings.self_support_log = true; ok(selfSupportLogOn() === true, "on with settings.self_support_log");
// a sitting body: thighs horizontal at y 0.5, forward along +z
function sitter() {
  const p = new Proprioception();
  const pos = { hips: [0, .55, 0], chest: [0, 1.0, 0], neck: [0, 1.4, 0], head: [0, 1.55, 0],
    leftUpLeg: [.1, .5, 0], leftLeg: [.1, .5, .4], rightUpLeg: [-.1, .5, 0], rightLeg: [-.1, .5, .4],
    leftArm: [.22, 1.35, 0], leftForeArm: [.25, 1.05, 0], leftHand: [.25, .8, 0],
    rightArm: [-.22, 1.35, 0], rightForeArm: [-.25, 1.05, 0], rightHand: [-.25, .8, 0] };
  for (const [k, xyz] of Object.entries(pos)) { p.have[k] = true; p.P[k].set(...xyz); }
  return p;
}
const run = (p, secs, ctx = { bodyMode: "pose" }) => { for (let i = 0; i < Math.round(secs / 0.1); i++) p._selfSupport(0.1, ctx); return p.selfSupport; };
{
  const p = sitter(); const s0 = run(p, 1);
  ok(s0.n === 0 && s0.applied === false && s0.relief.leftShoulder === 0, "arms hanging clear of the body: no contact, nothing applied");
  // left forearm laid along the left thigh
  p.P.leftForeArm.set(.1, .6, .1); p.P.leftHand.set(.1, .6, .38);
  const s1 = run(p, 0.3); ok(s1.kinds.left.held < 1 && s1.kinds.left.relief < 0.2, "a brief touch earns little (held " + s1.kinds.left.held + ")");
  const s2 = run(p, 1);
  ok(s2.kinds.left.kind === "forearm_on_thigh" || s2.kinds.left.kind === "hand_on_thigh", "forearm along the thigh is found (" + s2.kinds.left.kind + ")");
  ok(s2.kinds.left.relief >= 0.2 && s2.kinds.left.relief <= 0.5, "sustained: relief is a share, not all (" + s2.kinds.left.relief + ")");
  ok(s2.relief.leftShoulder === s2.relief.leftElbow && s2.relief.rightShoulder === 0, "left shoulder and elbow only; the right arm earns nothing");
  ok(s2.kinds.left.up > 0.8, "the thigh is under the forearm (up " + s2.kinds.left.up + ")");
  ok(s2.relief.leftShoulder <= SELF_SUPPORT.maxTotal, "never above the cap");
  // hand lifted away: the estimate falls away within about a third of a second
  p.P.leftForeArm.set(.25, 1.05, 0); p.P.leftHand.set(.25, .8, 0);
  const s3 = run(p, 0.4); ok(s3.kinds.left.relief === 0 && s3.kinds.left.kind === null, "lifted away: released within 0.4 s");
  // walking earns nothing even with the same contact
  p.P.leftForeArm.set(.1, .6, .1); p.P.leftHand.set(.1, .6, .38);
  const s4 = run(p, 1.5, { bodyMode: "walk" }); ok(s4.n === 0 && s4.relief.leftShoulder === 0, "walking: a swinging hand on a thigh earns nothing");
  // head on hand: right hand under the chin
  const q = sitter(); q.P.rightHand.set(0, 1.33, .05); q.P.rightForeArm.set(-.1, 1.2, .1);
  const s5 = run(q, 1.2); ok(s5.kinds.head.kind === "head_on_hand" && s5.relief.neck >= 0.2, "head on hand: the neck's estimate is a share (" + s5.relief.neck + ")");
  ok(s5.relief.neck <= 0.5, "head on hand is at most the table value, never weightless");
}
// no side effects: loads and fatigue are exactly what they were
{
  const p = sitter(); p.have.leftHand = true; p.support.on = "her feet";
  p._effort(0.05); const before = JSON.stringify([p.hold, p.holdLoad, p.restSupport, p.fatigue, p.strain]);
  p.P.leftForeArm.set(.1, .6, .1); p.P.leftHand.set(.1, .6, .38); run(p, 2);
  const after = JSON.stringify([p.hold, p.holdLoad, p.restSupport, p.fatigue, p.strain]);
  ok(before === after, "detection changes no hold, holdLoad, restSupport, fatigue or strain");
}
const src = text("static/js/astra_proprioception.mjs");
const effort = src.slice(src.indexOf("  _effort(d) {"), src.indexOf("  _effort(d) {") + 14000);
ok(!/selfSupport|_ssState/.test(effort), "_effort does not read the self-support estimate (log only)");
// off: the class does not even build it
{ settings.self_support_log = false; const r = new Proprioception(); ok(r.selfSupport === null, "off: selfSupport is null"); }
// wiring
ok(FLAG_NAMES.includes("self_support_log"), "self_support_log is in FLAG_NAMES");
const app = text("app.py"), bat = text("run_astra.bat"), bl = text("body_log.py");
ok(app.includes('("self_support_log", "ASTRA_SELF_SUPPORT_LOG")'), "app.py serves self_support_log");
ok(bat.includes('set "ASTRA_SELF_SUPPORT_LOG=1"'), "run_astra.bat sets ASTRA_SELF_SUPPORT_LOG");
ok(bl.includes("selfsup_") && bl.includes("_ss.get(\"kinds\")"), "body_log.py writes selfsup_*");
console.log("ALL PASSED (" + n + " checks)");
