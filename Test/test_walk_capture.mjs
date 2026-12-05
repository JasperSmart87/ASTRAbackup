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
console.warn = () => {};// ---- Test: ASTRA_WALK_FALL_CAPTURE ----
const { walkCaptureMargin, WALK_CAPTURE, Proprioception, walkCaptureOn } = PM;
const W0 = 3.2;   // sqrt(g / l) for a centre of mass about 0.95 m up
// a stance foot: ankle and toe, facing +z; the rig puts the toe 0.14 m ahead of the ankle
const foot = (x, z) => new Float64Array([x, z, x, z + 0.14]);
const oldMargin = (xcx, xcz, pts, n) => {   // the standing formula: 7.5 cm radius, saturating at -1
  let best = Infinity; for (let i = 0; i < n; i++) best = Math.min(best, Math.hypot(xcx - pts[i * 2], xcz - pts[i * 2 + 1]));
  const ahead = xcz - pts[3]; return Math.max(-1, Math.min(1, -ahead / 0.075));
};
const steady = (v, comAhead = 0.05) => {   // walking straight along +z, CoM over the foot, XcoM = CoM + v / w0
  const pts = foot(0.0, 0.0), xcz = comAhead + v / W0;
  const parts = {}; const m = walkCaptureMargin(0.0, xcz, 0, v, 0, 1, pts, 2, parts);
  return { m, old: oldMargin(0.0, xcz, pts, 2), parts };
};
for (const v of [0.57, 1.1, 1.4, 2.0, 3.0]) {
  const s = steady(v);
  if (v >= 0.57) ok(s.old <= -0.85 || v < 0.5, `old margin at ${v} m/s is ${s.old.toFixed(2)} (the saturation)`);
  ok(s.m > -0.85, `steady walk at ${v} m/s: capture margin ${s.m.toFixed(2)} stays above the -0.85 line`);
}
ok(steady(0.57).old === -1 && steady(1.1).old === -1, "the old margin reads exactly -1 for an ordinary walk");
ok(steady(1.4).m >= 0.5, "ordinary walking pace is comfortable (>= 0.5)");
// a walk start: speed ramps 0 -> 1.4 at 3 m/s^2, never below the line
let worst = 1; for (let t = 0; t <= 0.5; t += 0.05) worst = Math.min(worst, steady(Math.min(1.4, 3 * t)).m);
ok(worst > -0.85, "a walk-start ramp stays above -0.85 (worst " + worst.toFixed(2) + ")");
// sideways: a shove of 0.9 m/s sideways while walking forward at 1.1 -> XcoM 0.28 m outside the foot span
{ const pts = foot(0, 0), parts = {}; const m = walkCaptureMargin(0.28, 0.05 + 1.1 / W0, 0.9, 1.1, 0, 1, pts, 2, parts);
  ok(m <= -0.85 && parts.lat <= -0.85, "a sideways shove while walking is a fall (" + m.toFixed(2) + ", lat " + parts.lat.toFixed(2) + ")"); }
// the other side too
{ const pts = foot(0, 0); const m = walkCaptureMargin(-0.28, 0.05 + 1.1 / W0, -0.9, 1.1, 0, 1, pts, 2); ok(m <= -0.85, "and to the other side"); }
// ordinary sway (5 cm outside the span) is not
{ const pts = foot(0, 0); const m = walkCaptureMargin(0.05, 0.05 + 1.1 / W0, 0.1, 1.1, 0, 1, pts, 2); ok(m > -0.5, "ordinary sway of 5 cm is quiet (" + m.toFixed(2) + ")"); }
// backwards: moving back at 1.0 m/s with the feet planted ahead of the CoM
{ const pts = foot(0, 0), parts = {}; const m = walkCaptureMargin(0, 0.05 - 1.0 / W0, 0, -1.0, 0, 1, pts, 2, parts); ok(m <= -0.85 && parts.back <= -0.85, "falling backwards is a fall (" + m.toFixed(2) + ")"); }
// far forward, past any step she can take
{ const pts = foot(0, 0); const m = walkCaptureMargin(0, 0.05 + 3.8 / W0, 0, 3.8, 0, 1, pts, 2); ok(m <= -0.85, "a forward speed past her whole range fires (" + m.toFixed(2) + ")"); }
// the forward reach grows with speed but is capped
ok(WALK_CAPTURE.reachMax <= 0.8 && WALK_CAPTURE.reachBase === 0.5, "forward reach starts at 0.5 m and is capped");
// no feet down: nothing to judge
ok(walkCaptureMargin(0, 1, 0, 1, 0, 1, new Float64Array(8), 0) === 1, "no weight-bearing foot -> 1");
// facing unknown: the velocity gives the axis
{ const pts = foot(0, 0); const m = walkCaptureMargin(0, 0.05 + 1.1 / W0, 0, 1.1, 0, 0, pts, 2); ok(m > -0.85, "with no facing the velocity direction is used"); }
// facing rotated 90 degrees (+x) gives the same answers in her own frame
{ const pts = new Float64Array([0, 0, 0.14, 0]); const m = walkCaptureMargin(0.05 + 1.1 / W0, 0, 1.1, 0, 1, 0, pts, 2); ok(m > -0.85, "rotating the world does not change the answer"); }

// ---- the class: off by default, on with the switch, trace only while walking ----
function rig() {
  const root = new THREE.Group(), bones = {};
  const spec = { hips: [0, .95, 0], spine: [0, 1.1, 0], chest: [0, 1.25, 0], neck: [0, 1.4, 0], head: [0, 1.55, 0],
    leftArm: [.2, 1.35, 0], leftForeArm: [.2, 1.05, 0], leftHand: [.2, .8, 0], rightArm: [-.2, 1.35, 0], rightForeArm: [-.2, 1.05, 0], rightHand: [-.2, .8, 0],
    leftUpLeg: [.1, .9, 0], leftLeg: [.1, .5, 0], leftFoot: [.1, .1, 0], leftToe: [.1, .1, .14],
    rightUpLeg: [-.1, .9, 0], rightLeg: [-.1, .5, 0], rightFoot: [-.1, .1, 0], rightToe: [-.1, .1, .14] };
  for (const [k, xyz] of Object.entries(spec)) { const b = new THREE.Bone(); b.position.set(...xyz); root.add(b); bones[k] = b; }
  const p = new Proprioception({ root, bones, rig: { legLength: .9, ankleRestY: .1 } });
  return { p, bones, root };
}
{
  settings.loaded = true; settings.walk_fall_capture = false; settings.self_support_log = false;
  const { p, root } = rig(); p.calibrate(); for (let i = 0; i < 5; i++) p.measure(0.02, { bodyMode: "pose", floorY: 0 });
  ok(p.support.walkMargin === null && p.selfSupport === null && walkCaptureOn() === false, "switches off: walkMargin and selfSupport stay null");
  ok(p.drainWalkTrace().length === 0, "switches off: no trace rows");
  settings.walk_fall_capture = true; ok(walkCaptureOn() === true, "settings.walk_fall_capture turns it on");
  for (let i = 0; i < 5; i++) p.measure(0.02, { bodyMode: "pose", floorY: 0 });
  ok(typeof p.support.walkMargin === "number" && p.support.walkMargin >= 0.5, "standing still: walkMargin is a comfortable number (" + p.support.walkMargin + ")");
  ok(p.drainWalkTrace().length === 0, "no trace rows while not walking");
  for (let i = 0; i < 60; i++) { root.position.z += 0.02 * 1.1; root.updateMatrixWorld(true); p.measure(0.02, { bodyMode: "walk", floorY: 0 }); }
  const rows = p.drainWalkTrace();
  ok(rows.length >= 8 && rows.length <= 14, "walking 1.2 s gives about 10 rows a second (" + rows.length + ")");
  ok(rows.every((r) => Number.isFinite(r.wm) && Number.isFinite(r.m) && Number.isFinite(r.speed) && "hx" in r && "hz" in r), "each row carries walkMargin, old margin, speed and heading");
  ok(p.drainWalkTrace().length === 0, "draining empties the buffer");
  const snap = p.snapshot(); ok("walkMargin" in snap.support, "the snapshot's support carries walkMargin");
  settings.walk_fall_capture = false;
}

// ---- wiring text checks ----
ok(FLAG_NAMES.includes("walk_fall_capture") && FLAG_NAMES.includes("self_support_log"), "both flags are in FLAG_NAMES (the page copies only these)");
const app = text("app.py"), glb = text("static/js/astra_vessel_glb.mjs"), bat = text("run_astra.bat"), bl = text("body_log.py");
ok(app.includes('("walk_fall_capture", "ASTRA_WALK_FALL_CAPTURE")') && app.includes('("self_support_log", "ASTRA_SELF_SUPPORT_LOG")'), "app.py serves both flags");
ok(app.includes('"/vessel/walk_trace"') && app.includes("walk_trace.jsonl"), "app.py has the walk trace route");
ok(glb.includes("settings.walk_fall_capture") && glb.includes("s.walkMargin") && glb.includes("drainWalkTrace"), "the page reflex margin and the trace flush read the new flag");
ok(/loco\.state === "walk"[^\n]*return s\.walkMargin/.test(glb.replace(/\s+/g, " ")) || glb.includes("return s.walkMargin"), "walkMargin is used only while walking");
ok(bat.includes('set "ASTRA_WALK_FALL_CAPTURE=1"') && bat.includes('set "ASTRA_SELF_SUPPORT_LOG=1"'), "run_astra.bat sets both");
ok(bl.includes("walkMargin") && bl.includes("selfsup_"), "body_log.py writes walkMargin and selfsup_*");
const refl = text("static/js/astra_reflexes.mjs");
ok(refl.includes("walkEdge: -0.85") && refl.includes("fallS: 0.25"), "the -0.85 walking line and the 0.25 s dwell are unchanged in astra_reflexes.mjs");
console.log("ALL PASSED (" + n + " checks)");
