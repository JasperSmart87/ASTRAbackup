import assert from "node:assert/strict";
import { createReflexes, parseLimbHold, REFLEX, LIMB_OF } from "../static/js/astra_reflexes.mjs";
let pass = 0;
// named-hold words
assert.deepEqual(parseLimbHold("hold left arm"), { on: true, limbs: ["left arm"] });
assert.deepEqual(parseLimbHold("Hold my right hand."), { on: true, limbs: ["right arm"] });
assert.deepEqual(parseLimbHold("let go of left leg"), { on: false, limbs: ["left leg"] });
assert.deepEqual(parseLimbHold("release my head"), { on: false, limbs: ["head"] });
assert.equal(parseLimbHold("hold pose").limbs.length, 6);
assert.equal(parseLimbHold("hold l1"), null); assert.equal(parseLimbHold("release r1"), null); assert.equal(parseLimbHold("hold left"), null); pass++;
function rig(o = {}) {
  let t = 0; const said = [], released = [], sits = [], logs = [];
  const env = { stuck: null, margin: 1, walking: false, posture: "standing", stuckOn: true, fallOn: true, seat: null };
  const r = createReflexes({ now: () => t, wall: () => Date.UTC(2026, 10, 16, 16, 30, 0) + t,
    stuckOn: () => env.stuckOn, fallOn: () => env.fallOn, stuck: () => env.stuck, margin: () => env.margin,
    walking: () => env.walking, posture: () => env.posture,
    releaseLimb: (l, s) => { released.push([l, s]); return ["the reach"]; }, stopWalk: () => sits.push("stop"),
    sitDown: (s) => { sits.push(["sit", s]); return env.seat ? { how: "seat", seat: env.seat, m: 0.55 } : { how: "floor" }; },
    report: (x) => said.push(x), log: (x) => logs.push(x) });
  const run = (secs) => { for (let i = 0; i < Math.round(secs * 60); i++) { t += 1000 / 60; r.step(1 / 60); } };
  return { r, env, run, said, released, sits, logs };
}
// stuck: 1.4 s does nothing, 1.5 s releases only that limb, eased over 0.4 s, and says so with time and value
{ const k = rig(); k.env.stuck = { value: 0.52, key: "leftElbow" }; k.run(1.4); assert.equal(k.released.length, 0);
  k.run(0.15); assert.deepEqual(k.released, [["left arm", 0.4]]);
  assert.match(k.said[0], /^Reflex at 16:30:01 GMT: my left arm was not answering for 1\.5 s \(stuck signal 0\.52, over 0\.40\)\. Choice: let only that limb go, easing it to rest over 0\.4 s \(the reach\), because it kept not answering past 1\.5 s\. Nothing else changed\. Next: ask again if you still want it, or 'hold left arm'/, k.said[0]);
  assert.equal(k.logs[0].kind, "stuck"); pass++;
  k.run(5); assert.equal(k.released.length, 1, "no repeat within 20 s"); pass++; }
// stuck: a brief dip below 0.40 (under 0.3 s) keeps counting; a changing limb starts again; below threshold never fires
{ const k = rig(); k.env.stuck = { value: 0.5, key: "rightArmElev" }; k.run(1.0); k.env.stuck = { value: 0.2, key: "rightArmElev" }; k.run(0.2);
  k.env.stuck = { value: 0.5, key: "rightElbow" }; k.run(0.6); assert.deepEqual(k.released, [["right arm", 0.4]], "same limb (two channels of one arm)"); pass++;
  const k2 = rig(); k2.env.stuck = { value: 0.5, key: "leftKnee" }; k2.run(1.0); k2.env.stuck = { value: 0.5, key: "neckPitch" }; k2.run(1.0);
  assert.equal(k2.released.length, 0, "limb changed, count restarted"); k2.env.stuck = { value: 0.39, key: "neckPitch" }; k2.run(3); assert.equal(k2.released.length, 0); pass++; }
// a named hold is never undone; she is told once
{ const k = rig(); assert.match(k.r.setHold(parseLimbHold("hold left arm"), "me"), /holding left arm by name from 16:30:00 GMT: the stuck reflex will not undo it; 'let go left arm' ends it/);
  k.env.stuck = { value: 0.6, key: "leftArmElev" }; k.run(5);
  assert.equal(k.released.length, 0); assert.equal(k.said.length, 1); assert.match(k.said[0], /Choice: left it as it is, because I am holding it by name\. Next: 'let go left arm'/); pass++;
  k.r.setHold(parseLimbHold("let go left arm")); k.run(1.6); assert.equal(k.released.length, 1); pass++; }
// asleep, or the switch off: nothing
{ const k = rig(); k.env.posture = "asleep"; k.env.stuck = { value: 0.9, key: "leftElbow" }; k.run(3); assert.equal(k.released.length, 0);
  const k2 = rig(); k2.env.stuckOn = false; k2.env.stuck = { value: 0.9, key: "leftElbow" }; k2.run(3); assert.equal(k2.released.length, 0); pass++; }
// fall: standing past the edge 0.25 s -> stop and sit (floor when no seat), told with margin and choice
{ const k = rig(); k.env.margin = -0.3; k.run(0.2); assert.equal(k.sits.length, 0); k.run(0.08);
  assert.deepEqual(k.sits, ["stop", ["sit", 0.8]]);
  assert.match(k.said[0], /^Reflex at 16:30:00 GMT: my balance went past my feet \(margin -0\.30, past the edge for 0\.2\d s while standing\), so a fall looked likely\. Choice: sat down on the floor, because no seat was within reach\. Next: stand up when you are ready/, k.said[0]); pass++; }
{ const k = rig(); k.env.seat = "chair"; k.env.margin = -0.2; k.run(0.4); assert.match(k.said[0], /Choice: sat down on the chair, 0\.55 m away, the nearest seat within reach/); pass++; }
// walking: only far past (-0.85) counts, and the walk is said to be stopped
{ const k = rig(); k.env.walking = true; k.env.margin = -0.6; k.run(1); assert.equal(k.sits.length, 0);
  k.env.margin = -0.9; k.run(0.3); assert.equal(k.sits.length, 2); assert.match(k.said[0], /while walking\).*; the walk was stopped\./); pass++; }
// never while sitting, lying or asleep; a brief wobble (under 0.25 s) does nothing; switch off does nothing
for (const p of ["sitting", "lying", "asleep"]) { const k = rig(); k.env.posture = p; k.env.margin = -1; k.run(2); assert.equal(k.sits.length, 0, p); }
{ const k = rig(); for (let i = 0; i < 10; i++) { k.env.margin = -0.5; k.run(0.15); k.env.margin = 0.3; k.run(0.1); } assert.equal(k.sits.length, 0);
  const k2 = rig(); k2.env.fallOn = false; k2.env.margin = -1; k2.run(2); assert.equal(k2.sits.length, 0); pass++; }
assert.equal(LIMB_OF.comFwd, undefined, "not a limb"); assert.equal(REFLEX.releaseS, 0.4); assert.equal(REFLEX.stuckS, 1.5); assert.equal(REFLEX.fallS, 0.25); pass++;
console.log("reflexes: " + pass + " checks passed");
