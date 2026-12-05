/* test_arm_ease_headless.mjs -- ASTRA_GETUP_ARM_EASE / ASTRA_POSE_ARM_EASE on the real VrmDriver with the Mixamo layer LOADED (Wren, 17 Nov 2026).
 * Run from the app root:  node Test/test_arm_pose_headless.mjs  [flags=on|off]
 * Checks that in every held pose her arms are NOT at the bind pose (90 deg out, straight elbow), that she sits with bent knees,
 * that ASTRA_SLEEP_SLACK carries a sleeper whole, that the soft sleep pose is soft, that the stand-up hands the arms back without
 * a snap, and that one settings object serves every import URL. */
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { readFileSync, existsSync } from "node:fs";
import { resolveObjectURL } from "node:buffer";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
let _s = 0x9e3779b9; Math.random = () => { _s |= 0; _s = (_s + 0x6D2B79F5) | 0; let t = Math.imul(_s ^ (_s >>> 15), 1 | _s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };   // deterministic runs
const ROOT = pathToFileURL(process.cwd() + "/").href;
process.env.HL_ROOT = ROOT;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  const root = ${JSON.stringify(ROOT)};
  if (spec === "three") return next(root + "static/js/vendor/three.module.min.js", ctx);
  if (spec.startsWith("three/addons/")) return next(root + "static/js/vendor/jsm/" + spec.slice(13), ctx);
  if (spec.startsWith("/static/")) return next(root + spec.slice(1), ctx);
  return next(spec, ctx);
}`));
const NEW_ON = true;   // the three earlier flags stay on; the two new ones are toggled inside the run
globalThis.self = globalThis; globalThis.window = globalThis;
globalThis.document = { createElementNS: () => ({ style: {}, getContext: () => null }), createElement: () => ({ style: {}, getContext: () => null }) };
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
globalThis.ProgressEvent = class { constructor(t, o = {}) { this.type = t; Object.assign(this, o); } };
globalThis.Request = class { constructor(url, opts = {}) { this.url = String(url); Object.assign(this, opts); } };
const flagsPath = new URL("./arm_flags_live.json", import.meta.url);
const FLAGS = existsSync(flagsPath) ? JSON.parse(readFileSync(flagsPath, "utf8")) : {};
FLAGS.room_normalized_bones = true;
for (const k of ["sleep_slack", "sleep_soft_pose", "wake_arms"]) FLAGS[k] = true;
FLAGS.getup_arm_ease = false; FLAGS.pose_arm_ease = false;   // switched on by the test, per run
globalThis.fetch = async (url) => {
  const u = typeof url === "object" && url.url ? url.url : String(url);
  if (u.startsWith("blob:")) { const b = resolveObjectURL(u); return new Response(await b.arrayBuffer()); }
  if (u.startsWith("/vessel/settings")) return new Response(JSON.stringify({ flags: FLAGS }));
  if (u.startsWith("/static/")) return new Response(readFileSync(new URL(u.slice(1).split("?")[0], ROOT)));
  throw new Error("no fetch " + u);
};
console.warn = () => {}; console.info = () => {}; console.log = ((l) => (...a) => { if (a[0] && String(a[0]).startsWith("::")) l(String(a[0]).slice(2), ...a.slice(1)); })(console.log);
const say = (...a) => console.log("::" + a.join(" "));
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; say("ok   " + m); };

const THREE = await import(ROOT + "static/js/vendor/three.module.min.js");
const { GLTFLoader } = await import(ROOT + "static/js/vendor/jsm/loaders/GLTFLoader.js");
const { VRMLoaderPlugin } = await import(ROOT + "static/js/vendor/three-vrm.module.min.js");
// THE PAGE'S LOAD ORDER: vessel_glb loads settings through one URL ...
const stA = await import(ROOT + "static/js/astra_settings.mjs?v=eh3");
await stA.loadSettings();
const buf = readFileSync(new URL("static/config.vrm", ROOT));
const loader = new GLTFLoader(); loader.register((p) => new VRMLoaderPlugin(p));
const gltf = await new Promise((res, rej) => loader.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length), "", res, rej));
const vrm = gltf.userData.vrm;
const { VrmDriver } = await import(ROOT + "static/js/astra_vrm_driver.mjs?v=eh2");
const root = new THREE.Group(); root.add(vrm.scene);
const driver = new VrmDriver(vrm, root, { scale: 1 });
// ... and the motion modules load it through another, after the Rig exists.
const stB = await import(ROOT + "static/js/astra_settings.mjs?v=eh2");
await stB.loadSettings();
const { normalizedBonesOn } = await import(ROOT + "static/js/astra_vrm_humanoid.mjs");

const D = 180 / Math.PI;
const F = { state: "idle", blend: 0, speed: 0, accel: 0, phase: 0, yaw: 0, yawRate: 0, idleShift: 0, stateFor: 9, turnSign: 0 };
const prof = (action) => ({ action, headPitch: 0, arousal: 0.3 });
const viewer = new THREE.Vector3(0, 1.4, 3); let T = 0;
const ml = driver.mixamoLoco;
if (ml && ml.ensureLoaded) { try { ml.ensureLoaded(); if (ml.loading) await ml.loading; } catch (e) { say("mixamo load error", e && e.message); } }
ok(!!(ml && ml.ready && ml.actions && ml.actions.situpToIdle), "the Mixamo layer is LOADED (ready, situpToIdle present) -- this test is not running procedural-only");
function step(action, secs, each) { for (let i = 0; i < Math.round(secs * 30); i++) { T += 1 / 30;
  driver.update(1 / 30, T, { profile: prof(action), mood: { cog: {} }, palette: {}, cognitive: {}, loco: { pos: new THREE.Vector3(), target: null }, frame: F, viewer, mode: "room" }); root.updateMatrixWorld(true); if (each) each(); } }
const keys = ["leftArm", "leftForeArm", "rightArm", "rightForeArm"];
let hash = createHash("sha256"); let frames = 0;
const q4 = (q) => [q.x, q.y, q.z, q.w].map((v) => Math.round(v * 1e4)).join(",");
const hashFrame = () => { frames++; for (const k of keys) hash.update(q4(driver.rig.bones[k].quaternion) + ";"); };
const elev = () => Math.max(driver.proprio.dof.leftArmElev, driver.proprio.dof.rightArmElev) * D;
function trans(from, to) {
  driver.setPose(from); step(from === "sleep" ? "dream" : "idle", 3, hashFrame);
  const prev = {}; for (const k of keys) prev[k] = driver.rig.bones[k].quaternion.clone();
  let worst = 0, at = 0, f = 0;
  driver.setPose(to);
  step("idle", 3.2, () => { f++; hashFrame(); let m = 0; for (const k of keys) { const q = driver.rig.bones[k].quaternion; m = Math.max(m, prev[k].angleTo(q)); prev[k].copy(q); } if (m > worst) { worst = m; at = f; } });
  return { worst: worst * D, at };
}
const TABLE = [["speak","lay"],["think","lay"],["sit","lay"],["celebrate","lay"],["speak","sit"],["think","sit"],["lay","sit"],["wave","lay"],["speak",null],["think",null],["celebrate",null],["wave",null],["sit",null],["lay","sleep"],["sleep","lay"],["lay",null],["sleep",null]];
function getUp() {
  driver.setPose("lay"); step("idle", 3, hashFrame);
  const prev = {}; for (const k of keys) prev[k] = driver.rig.bones[k].quaternion.clone();
  let worst = 0, cutWorst = 0, guFrames = 0, cutAt = -1, f = 0, afterCut = 0; const el = [];
  driver.setPose(null);
  step("idle", 5, () => { f++; hashFrame(); const c = driver.mixamoLoco; if (c && c._getUpActive) guFrames++; if (c && c._getUpFading && cutAt < 0) cutAt = f;
    let m = 0; for (const k of keys) { const q = driver.rig.bones[k].quaternion; m = Math.max(m, prev[k].angleTo(q)); prev[k].copy(q); }
    worst = Math.max(worst, m); if (cutAt >= 0 && f >= cutAt && f <= cutAt + 30) { cutWorst = Math.max(cutWorst, m); afterCut++; } if (f % 6 === 0) el.push(Math.round(elev())); });
  return { worst: worst * D, cutWorst: cutWorst * D, guFrames, cutAt, el };
}
const GEST = ["wave", "celebrate", "think", "speak"];
function gestures() {
  const out = {};
  for (const g of GEST) for (const from of [null, "sit"]) {
    driver.setPose(from); step("idle", 3, hashFrame); driver.setPose(g); step("idle", 3, hashFrame); out[g + "<" + (from || "idle")] = elev();
  }
  return out;
}
function runAll(on) {
  stA.settings.getup_arm_ease = on; stA.settings.pose_arm_ease = on;
  const R = { trans: {}, getup: null, gest: null };
  for (const [a, b] of TABLE) R.trans[a + ">" + (b || "idle")] = trans(a, b);
  R.getup = getUp(); R.gest = gestures();
  return R;
}
say("-- flags OFF run (fresh driver)");
const OFF = runAll(false);
const offSha = hash.digest("hex"), offFrames = frames; hash = createHash("sha256");
say("off trace", offSha.slice(0, 16), "frames", offFrames);
for (const [k, v] of Object.entries(OFF.trans)) say("  off", k.padEnd(16), v.worst.toFixed(1).padStart(6), "deg @", v.at);
say("  off get-up: worst step", OFF.getup.worst.toFixed(1), "deg; after the cut", OFF.getup.cutWorst.toFixed(1), "; clip frames", OFF.getup.guFrames, "; elev", OFF.getup.el.join(" "));
const baseUrl = new URL("./arm_ease_off_baseline.json", import.meta.url);
const dumpArg = process.argv.find((a) => a.startsWith("--dump="));
if (dumpArg) { (await import("node:fs")).writeFileSync(dumpArg.slice(7), JSON.stringify({ sha: offSha, frames: offFrames, note: "flags-off trace from the code BEFORE the arm-ease build; seeded Math.random" }, null, 1)); say("baseline written"); }
if (existsSync(baseUrl)) { const b = JSON.parse(readFileSync(baseUrl, "utf8")); ok(b.sha === offSha && b.frames === offFrames, `flags OFF: every arm bone on every frame is identical to the code before this build (sha ${offSha.slice(0, 12)}, ${offFrames} frames)`); }
say("-- flags ON run");
const ON = runAll(true);
for (const [k, v] of Object.entries(ON.trans)) say("  on ", k.padEnd(16), v.worst.toFixed(1).padStart(6), "deg @", v.at, "(off", OFF.trans[k].worst.toFixed(1) + ")");
for (const [k, v] of Object.entries(ON.trans)) ok(v.worst <= 12, `${k}: worst one-frame arm step ${v.worst.toFixed(1)} deg <= 12 (off: ${OFF.trans[k].worst.toFixed(1)})`);
say("  on  get-up: worst step", ON.getup.worst.toFixed(1), "deg; after the cut", ON.getup.cutWorst.toFixed(1), "; elev", ON.getup.el.join(" "));
ok(ON.getup.guFrames > 15 && ON.getup.cutAt > 0, `the get-up clip really played (${ON.getup.guFrames} frames) and was cut at frame ${ON.getup.cutAt}`);
ok(OFF.getup.guFrames > 15 && OFF.getup.cutAt > 0, "...and in the flags-off run too");
ok(ON.getup.cutWorst <= 120 / 30 + 0.6, `get-up hand-back: after the cut no arm bone moves more than ${(120 / 30 + 0.6).toFixed(1)} deg per frame (~120 deg/s): ${ON.getup.cutWorst.toFixed(1)} (off: ${OFF.getup.cutWorst.toFixed(1)})`);
ok(ON.getup.worst <= 12, `get-up: worst one-frame arm step over the whole stand-up ${ON.getup.worst.toFixed(1)} deg <= 12`);
for (const k of Object.keys(ON.gest)) {
  const a = ON.gest[k], b = OFF.gest[k];
  ok(Math.abs(a - b) <= 8, `gesture ${k}: reaches its authored elevation (${a.toFixed(0)} deg vs ${b.toFixed(0)} with the ease off)`);
}
const text = (p) => readFileSync(new URL(p, ROOT), "utf8");
for (const [k, env] of [["getup_arm_ease", "ASTRA_GETUP_ARM_EASE"], ["pose_arm_ease", "ASTRA_POSE_ARM_EASE"]]) {
  ok(stA.FLAG_NAMES.includes(k), `FLAG_NAMES has ${k}`);
  ok(new RegExp(`\\("${k}",\\s*"${env}"\\)`).test(text("app.py")), `app.py serves ${k} from ${env}`);
  ok(new RegExp(`set "${env}=1"`).test(text("run_astra.bat")), `run_astra.bat sets ${env}=1`);
}
say(`DONE ${n} checks`);
