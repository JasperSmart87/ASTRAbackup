/* test_sleep_slack.mjs -- ASTRA_SLEEP_SLACK / ASTRA_SLEEP_SOFT_POSE / ASTRA_WAKE_ARMS plumbing and the pure pieces (Wren, 17 Nov 2026).
 * The end-to-end behaviour (hold ~0 asleep, soft arms, no stand-up snap) is in test_arm_pose_headless.mjs. */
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
console.warn = () => {};
const text = (p) => readFileSync(new URL(p, root), "utf8");
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; console.log("ok   " + m); };
const PM = await import(root + "static/js/astra_proprioception.mjs");
const { stepJointFatigue, SLEEP_SLACK, FATIGUE_RECOVERY, FATIGUE_FLOOR } = PM;
ok(SLEEP_SLACK.holdScale > 0 && SLEEP_SLACK.holdScale <= 0.05 && SLEEP_SLACK.strainScale <= 0.1 && SLEEP_SLACK.recoveryMult >= 2, "slack constants: hold and strain near zero, recovery faster");
const base = stepJointFatigue(0.5, 0, 0, 1, 1, 0);
const fast = stepJointFatigue(0.5, 0, 0, 1, 1, 1, SLEEP_SLACK.recoveryMult);
ok(Math.abs((0.5 - fast) - (0.5 - base) * SLEEP_SLACK.recoveryMult) < 1e-3, `recovery is ${SLEEP_SLACK.recoveryMult}x the unloaded rate (${(0.5 - base).toFixed(4)}/s -> ${(0.5 - fast).toFixed(4)}/s)`);
ok(stepJointFatigue(0.5, 0.9, 0.9, 1, 1, 0) > 0.5, "an unloaded default call is unchanged: a held, strained joint still tires");
ok(stepJointFatigue(0.5, 0, 0, 1, 1, 0, 1) === base, "recoveryMult defaults to 1: the old integrator exactly");
const S = await import(root + "static/js/astra_settings.mjs?v=eh2");
const SL = await import(root + "static/js/astra_sleep.mjs");
const rs = new SL.RestlessSleep();
ok(rs.soft === false, "RestlessSleep: soft is off by default");
const THREE = await import(root + "static/js/vendor/three.module.min.js");
function arms(soft, skip) {
  const r = new SL.RestlessSleep(); r.soft = soft; r.active = 1; r._cur.leftArm = [0.6, 0, 0.4]; r._cur.leftForeArm = [0.5, 0, 0]; r._cur.leftUpLeg = [0.3, 0, 0];
  const b = {}; for (const k of Object.keys(r._cur)) { b[k] = new THREE.Object3D(); }
  r.apply(b, skip ? { skipArms: true } : null);
  const ang = (k) => b[k].quaternion.angleTo(new THREE.Quaternion());
  return { arm: ang("leftArm"), fore: ang("leftForeArm"), leg: ang("leftUpLeg") };
}
const hard = arms(false), soft = arms(true), skip = arms(false, true);
ok(soft.arm < hard.arm * 0.4 && soft.fore < hard.fore * 0.4, `soft sleeper: arm shifts are small (${(soft.arm * 57.3).toFixed(1)} vs ${(hard.arm * 57.3).toFixed(1)} deg)`);
ok(Math.abs(soft.leg - hard.leg) < 1e-6, "soft sleeper: legs unchanged");
ok(skip.arm === 0 && skip.fore === 0 && skip.leg > 0, "skipArms leaves the arms to the pose layer, keeps the legs");
const PO = await import(root + "static/js/astra_vrm_poses.mjs");
const orig = JSON.stringify(PO.POSES.sleep.bones);
PO.setSleepSoftArms(true);
ok(PO.POSES.sleep.bones.leftUpperArm.z === PO.SLEEP_ARMS_SOFT.leftUpperArm.z && Math.abs(PO.POSES.sleep.bones.leftUpperArm.x) < 0.55, "setSleepSoftArms(true): soft arms swapped in, below the raise gate");
PO.setSleepSoftArms(false);
ok(JSON.stringify(PO.POSES.sleep.bones) === orig, "setSleepSoftArms(false): the authored sleep pose is restored exactly");
// plumbing
const names = S.FLAG_NAMES;
for (const [k, env] of [["sleep_slack", "ASTRA_SLEEP_SLACK"], ["sleep_soft_pose", "ASTRA_SLEEP_SOFT_POSE"], ["wake_arms", "ASTRA_WAKE_ARMS"]]) {
  ok(names.includes(k), `FLAG_NAMES has ${k}`);
  ok(new RegExp(`\\("${k}",\\s*"${env}"\\)`).test(text("app.py")), `app.py serves ${k} from ${env}`);
  ok(new RegExp(`set "${env}=1"`).test(text("run_astra.bat")), `run_astra.bat sets ${env}=1`);
}
const drv = text("static/js/astra_vrm_driver.mjs");
ok(/this\._asleepSlack = !!\(vesselFlags\.sleep_slack && \(\(this\.gait\.poseId === "sleep"/.test(drv) && /asleep: this\._asleepSlack/.test(drv), "the driver tells proprioception she is asleep only with ASTRA_SLEEP_SLACK on");
ok(/vesselFlags\.sleep_soft_pose/.test(drv) && /vesselFlags\.wake_arms/.test(drv), "the driver reads sleep_soft_pose and wake_arms");
ok(/vesselFlags\.wake_arms && !rampOn/.test(text("static/js/astra_vrm_gait.mjs")), "the gait eases the arms only with ASTRA_WAKE_ARMS on, never over a ramped pose");
ok(/asleepSlack/.test(text("static/js/astra_proprioception.mjs")), "the snapshot says when she is carried whole");
console.log(`DONE ${n} checks`);
