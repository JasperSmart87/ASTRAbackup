/* test_arm_pose_headless.mjs -- the real VrmDriver on config.vrm, in the page's load order (Wren, 17 Nov 2026).
 * Run from the app root:  node Test/test_arm_pose_headless.mjs  [flags=on|off]
 * Checks that in every held pose her arms are NOT at the bind pose (90 deg out, straight elbow), that she sits with bent knees,
 * that ASTRA_SLEEP_SLACK carries a sleeper whole, that the soft sleep pose is soft, that the stand-up hands the arms back without
 * a snap, and that one settings object serves every import URL. */
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { readFileSync, existsSync } from "node:fs";
import { resolveObjectURL } from "node:buffer";
import assert from "node:assert/strict";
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
const NEW_ON = process.argv[2] !== "flags=off";
globalThis.self = globalThis; globalThis.window = globalThis;
globalThis.document = { createElementNS: () => ({ style: {}, getContext: () => null }), createElement: () => ({ style: {}, getContext: () => null }) };
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
globalThis.ProgressEvent = class { constructor(t, o = {}) { this.type = t; Object.assign(this, o); } };
globalThis.Request = class { constructor(url, opts = {}) { this.url = String(url); Object.assign(this, opts); } };
const flagsPath = new URL("./arm_flags_live.json", import.meta.url);
const FLAGS = existsSync(flagsPath) ? JSON.parse(readFileSync(flagsPath, "utf8")) : {};
FLAGS.room_normalized_bones = true;
for (const k of ["sleep_slack", "sleep_soft_pose", "wake_arms"]) FLAGS[k] = NEW_ON;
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
const viewer = new THREE.Vector3(0, 1.4, 3);
let T = 0;
function step(action, secs, each) {
  for (let i = 0; i < Math.round(secs * 30); i++) {
    T += 1 / 30;
    driver.update(1 / 30, T, { profile: prof(action), mood: { cog: {} }, palette: {}, cognitive: {}, loco: { pos: new THREE.Vector3(0, 0, 0), target: null }, frame: F, viewer, mode: "room" });
    root.updateMatrixWorld(true);
    if (each) each();
  }
}
const read = () => { const p = driver.proprio; const d = p.dof || {};
  return { eL: d.leftArmElev * D, eR: d.rightArmElev * D, kL: d.leftElbow * D, kR: d.rightElbow * D, knee: Math.min(d.leftKnee * D, d.rightKnee * D),
    hL: p.hold && p.hold.leftShoulder, hR: p.hold && p.hold.rightShoulder, pose: driver.gait.poseId }; };
const f1 = (x) => (Number.isFinite(x) ? x.toFixed(1) : "nan");

say("-- one settings object for every URL");
ok(stA.settings === stB.settings, "astra_settings.mjs?v=eh3 and ?v=eh2 are the same settings object");
ok(normalizedBonesOn() === true && driver._rigNbAtBuild === true, "room_normalized_bones was ON when the Rig was built");

say("-- held poses: no bind arms");
step("idle", 2);
const idle = read(); say("idle", JSON.stringify(Object.fromEntries(Object.entries(idle).map(([k, v]) => [k, typeof v === "number" ? +v.toFixed(1) : v]))));
ok(idle.eL < 60 && idle.eR < 60, `idle: arms hang (elev ${f1(idle.eL)} / ${f1(idle.eR)}, bind would be 90)`);
const seen = {};
for (const pose of ["sit", "speak", "lay", "think", "sleep"]) {
  driver.setPose(pose);
  step(pose === "speak" ? "speak" : "idle", pose === "sleep" ? 6 : 4);
  const r = seen[pose] = read();
  say(pose, "elev", f1(r.eL), f1(r.eR), "elbow", f1(r.kL), f1(r.kR), "knee", f1(r.knee), "hold", r.hL, r.hR);
  ok(r.pose === pose, `${pose}: reached`);
  const authored = pose === "sleep" && !NEW_ON;   // flags off: the sleep pose keeps its authored raised arm (not the bind pose)
  const atBind = (e, k) => Math.abs(e - 90) < 8 && k < 6;
  ok(!atBind(r.eL, r.kL) && !atBind(r.eR, r.kR), `${pose}: neither arm is at the bind pose (90 deg out, straight)`);
  ok(r.eL < 75 && r.eR < 75 || pose === "think" || authored, `${pose}: arms below 75 deg (${f1(r.eL)} / ${f1(r.eR)})`);
  ok(r.kL > 8 && r.kR > 8 || pose === "think" || pose === "lay" || authored, `${pose}: both elbows bent (${f1(r.kL)} / ${f1(r.kR)})`);
}
ok(seen.sit.knee > 45, `sit: knees flexed (${f1(seen.sit.knee)} deg; straight legs read ~2)`);

if (NEW_ON) {
  say("-- ASTRA_SLEEP_SOFT_POSE / ASTRA_SLEEP_SLACK");
  ok(seen.sleep.eL < 55 && seen.sleep.eR < 55, `sleep: soft arms, not raised (${f1(seen.sleep.eL)} / ${f1(seen.sleep.eR)})`);
  ok(seen.sleep.kL > 20 && seen.sleep.kR > 20, `sleep: elbows softly bent (${f1(seen.sleep.kL)} / ${f1(seen.sleep.kR)})`);
  step("dream", 3);
  const p = driver.proprio, sn = p.snapshot ? p.snapshot() : null;
  say("sleep slack", "asleepSlack", sn && sn.asleepSlack, "holdLoad", p.holdLoad.leftShoulder, p.holdLoad.rightShoulder, "hold", p.hold.leftShoulder, "strain", p.strain.leftArmElev);
  ok(sn && sn.asleepSlack === true, "asleep and lying: she is carried whole (asleepSlack)");
  ok(p.hold.leftShoulder <= 0.05 && p.hold.rightShoulder <= 0.05, `asleep: shoulder hold ~0 (${p.hold.leftShoulder} / ${p.hold.rightShoulder})`);
  ok(p.holdLoad.leftShoulder <= 0.05 && p.holdLoad.leftElbow <= 0.05, "asleep: hold load ~0");
  p.fatigue.leftShoulder = 0.8; step("dream", 5);
  say("fatigue after 5 s asleep", p.fatigue.leftShoulder);
  ok(p.fatigue.leftShoulder < 0.8 - 5 * 0.8 * 0.02, `asleep: fatigue is paid back fast (0.8 -> ${p.fatigue.leftShoulder} in 5 s)`);
}

if (NEW_ON) {
  say("-- forced lay: slack only while dreaming (heat rest)");
  driver.setPose("lay"); step("idle", 4);
  ok(driver.proprio.snapshot().asleepSlack === false && driver.proprio.hold.leftShoulder > 0.3, "awake in lay: not slack (hold " + driver.proprio.hold.leftShoulder + ")");
  step("dream", 3);
  ok(driver.proprio.snapshot().asleepSlack === true && driver.proprio.hold.leftShoulder <= 0.05, "dreaming in a forced lay: carried whole (hold " + driver.proprio.hold.leftShoulder + ")");
}
say("-- stand-up hand-off: no arm snap");function maxArmStep(from, action) {
  driver.setPose(from); step(from === "sleep" ? "dream" : "idle", 5);
  const keys = ["leftArm", "leftForeArm", "rightArm", "rightForeArm"]; const prev = {}; let worst = 0, worstAt = -1, frame = 0, final;
  const qa = new THREE.Quaternion();
  const snap = () => { for (const k of keys) prev[k] = driver.rig.bones[k].quaternion.clone(); };
  snap(); driver.setPose(null);
  step(action, 4, () => { frame++; for (const k of keys) { const q = driver.rig.bones[k].quaternion; const a = prev[k].angleTo(q); if (a > worst) { worst = a; worstAt = frame; } prev[k].copy(q); } });
  return { worst: worst * D, at: worstAt };
}
const MAX_STEP_DEG = 12;   // per 1/30 s frame; the hand-off before this fix jumped by more than that
for (const from of ["lay", "sleep"]) {
  const r = maxArmStep(from, "idle");
  say(from, "-> stand: largest arm bone step", f1(r.worst), "deg in one frame (frame", r.at + ")");
  ok(r.worst < MAX_STEP_DEG, `${from} -> stand: no arm snap (largest step ${f1(r.worst)} deg per frame)`);
}
say(`DONE ${n} checks (new flags ${NEW_ON ? "on" : "off"})`);
