// ASTRA_LIMB_HOLD_LIMIT_GUARD (2 Dec 2026): a named-held arm that stays at a joint limit is let go and she is told.
// Run: node Test\test_hold_strain_release.mjs
import assert from "node:assert/strict";
import { createReflexes, parseLimbHold, limbOfJoint, REFLEX } from "../static/js/astra_reflexes.mjs";
let pass = 0;
function rig(o = {}) {
  let t = 0; const said = [], logs = [];
  const env = { on: true, strain: { leftArmCross: 0 }, posture: "standing" };
  const r = createReflexes({ now: () => t, wall: () => Date.UTC(2026, 11, 2, 12, 31, 12) + t,
    stuckOn: () => true, fallOn: () => true, stuck: () => null, margin: () => 1, walking: () => false, posture: () => env.posture,
    holdStrainOn: () => env.on,
    limbStrain: (limb) => { let w = 0; for (const k in env.strain) if (limbOfJoint(k) === limb && env.strain[k] > w) w = env.strain[k]; return w; },
    releaseLimb: () => [], stopWalk() {}, sitDown: () => ({ how: "floor" }), report: (x) => said.push(x), log: (x) => logs.push(x) });
  const run = (secs) => { for (let i = 0; i < Math.round(secs * 60); i++) { t += 1000 / 60; r.step(1 / 60); } };
  return { r, env, run, said, logs };
}
// joint names -> limb
assert.equal(limbOfJoint("leftArmCross"), "left arm"); assert.equal(limbOfJoint("rightElbow"), "right arm");
assert.equal(limbOfJoint("leftKnee"), "left leg"); assert.equal(limbOfJoint("neckTwist"), "head"); assert.equal(limbOfJoint("trunkFlex"), "trunk");
assert.equal(limbOfJoint("nonsense"), null); pass++;
// THE LIVE CASE: held arm at the limit (strain 1.0 then ~0.5) is let go after 20 s, told once with time, values and what next
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me"); k.env.strain.leftArmCross = 1.0;
  k.run(19); assert.equal(k.r.isHeld("left arm"), true, "not yet at 19 s"); assert.equal(k.said.length, 0);
  k.env.strain.leftArmCross = 0.52; k.run(1.5);
  assert.equal(k.r.isHeld("left arm"), false, "let go after 20 s"); assert.deepEqual(k.r.heldList(), []);
  assert.equal(k.said.length, 1);
  assert.match(k.said[0], /^At 12:31:3\d GMT my left arm had been at a joint limit for 20 s while I was holding it \(strain up to 1\.00, over 0\.50\)\. Choice: I let go of it so it can ease, because a joint limit is not a place to keep a limb\. Next: say 'hold left arm' once it has eased if you want it held again\.$/);
  assert.equal(k.logs.at(-1).kind, "hold_strained"); assert.equal(k.logs.at(-1).limb, "left arm"); assert.equal(k.logs.at(-1).choice, "released (strained)");
  k.run(30); assert.equal(k.said.length, 1, "told once"); pass++; }
// a hold on a relaxed arm stays for ever (the feature she asked for is kept)
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me"); k.env.strain.leftArmCross = 0.2; k.run(300);
  assert.equal(k.r.isHeld("left arm"), true); assert.equal(k.said.length, 0); pass++; }
// strain that comes and goes: below 0.30 starts the count again; between 0.30 and 0.50 pauses it
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me");
  k.env.strain.leftArmCross = 0.9; k.run(15); k.env.strain.leftArmCross = 0.1; k.run(1); k.env.strain.leftArmCross = 0.9; k.run(15);
  assert.equal(k.r.isHeld("left arm"), true, "restarted after dropping under 0.30");
  k.env.strain.leftArmCross = 0.4; k.run(60); assert.equal(k.r.isHeld("left arm"), true, "0.30-0.50 neither counts nor clears");
  k.env.strain.leftArmCross = 0.9; k.run(5.5); assert.equal(k.r.isHeld("left arm"), false, "15 s + 5 s"); pass++; }
// a hold asked for while the arm is at a limit says so, and still holds it
{ const k = rig(); k.env.strain.leftArmCross = 0.8; const msg = k.r.setHold(parseLimbHold("hold left arm"), "me");
  assert.match(msg, /holding left arm by name from 12:31:12 GMT: the stuck reflex will not undo it; 'let go left arm' ends it; note: left arm is at a joint limit right now \(strain 0\.80\), so holding it there keeps it strained and I will let it go if it is still strained after 20 s$/);
  assert.equal(k.r.isHeld("left arm"), true); pass++; }
// the arm's own timer is not shared: right arm relaxed stays held while the left goes
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me"); k.r.setHold(parseLimbHold("hold right arm"), "me");
  k.env.strain.leftArmCross = 0.9; k.env.strain.rightArmCross = 0.0; k.run(21);
  assert.equal(k.r.isHeld("left arm"), false); assert.equal(k.r.isHeld("right arm"), true); pass++; }
// legs, head and trunk are never judged by strain (knees/ankles/neck read 0.7-1.0 in ordinary sitting): unchanged
{ const k = rig(); k.env.strain = { leftKnee: 1.0, leftAnkle: 1.0, neckTwist: 0.9, trunkFlex: 0.9 };
  for (const w of ["hold left leg", "hold head", "hold trunk"]) k.r.setHold(parseLimbHold(w), "me");
  k.run(120); assert.deepEqual(k.r.heldList().sort(), ["head", "left leg", "trunk"]); assert.equal(k.said.length, 0); pass++; }
// switch off = exactly the old behaviour: held at the limit for ever, silent, no note on the hold
{ const k = rig(); k.env.on = false; k.env.strain.leftArmCross = 1.0; const msg = k.r.setHold(parseLimbHold("hold left arm"), "me");
  assert.doesNotMatch(msg, /note:/); k.run(300); assert.equal(k.r.isHeld("left arm"), true); assert.equal(k.said.length, 0); pass++; }
// asleep: nothing; and "let go" by her clears the count
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me"); k.env.strain.leftArmCross = 1.0; k.env.posture = "asleep"; k.run(60);
  assert.equal(k.r.isHeld("left arm"), true); k.env.posture = "standing"; k.run(10); k.r.setHold(parseLimbHold("let go left arm"));
  k.r.setHold(parseLimbHold("hold left arm"), "me"); k.run(15); assert.equal(k.r.isHeld("left arm"), true, "re-hold restarts the count"); pass++; }
// no limbStrain dep (a page without it): nothing happens, nothing throws
{ let t = 0; const r = createReflexes({ now: () => t, wall: () => 0, stuckOn: () => true, fallOn: () => true, stuck: () => null, margin: () => 1,
    walking: () => false, posture: () => "standing", holdStrainOn: () => true, releaseLimb: () => [], report() {}, log() {} });
  r.setHold(parseLimbHold("hold left arm"), "me"); for (let i = 0; i < 3600; i++) r.step(1 / 60); assert.equal(r.isHeld("left arm"), true); pass++; }
assert.equal(REFLEX.holdStrainMin, 0.5); assert.equal(REFLEX.holdStrainS, 20); pass++;
console.log("PASS", pass, "groups");
