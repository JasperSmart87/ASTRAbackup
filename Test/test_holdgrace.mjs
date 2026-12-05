import assert from "node:assert/strict";
import { createReflexes, parseLimbHold, REFLEX, LIMB_OF, HOLD_BONES } from "../static/js/astra_reflexes.mjs";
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
  const env = { stuck: null, margin: 1, walking: false, posture: "standing", stuckOn: true, fallOn: true, graceOn: false, yieldOn: true, seat: null, support: { left: 1, right: 1, stable: true } };
  Object.assign(env, o);
  const r = createReflexes({ now: () => t, wall: () => Date.UTC(2026, 10, 16, 16, 30, 0) + t, loadedAt: 0,
    stuckOn: () => env.stuckOn, fallOn: () => env.fallOn, graceOn: () => env.graceOn, yieldOn: () => env.yieldOn,
    stuck: () => env.stuck, margin: () => env.margin, walking: () => env.walking, posture: () => env.posture,
    support: () => env.support,
    releaseLimb: (l, s) => { released.push([l, s]); return ["the reach"]; }, stopWalk: () => sits.push("stop"),
    sitDown: (s) => { sits.push(["sit", s]); return env.seat ? { how: "seat", seat: env.seat, m: 0.55 } : { how: "floor" }; },
    report: (x) => said.push(x), log: (x) => logs.push(x) });
  const run = (secs) => { for (let i = 0; i < Math.round(secs * 60); i++) { t += 1000 / 60; r.step(1 / 60); } };
  return { r, env, run, said, released, sits, logs, get t() { return t; } };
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

// ASTRA_FALL_RELOAD_GRACE: ignore until a real reading, then an extra 1 s; switch off keeps old behaviour
assert.equal(REFLEX.fallGraceS, 1);
{ const k = rig(); k.env.graceOn = true; k.env.margin = -0.3; k.run(0.9); assert.equal(k.sits.length, 0, "inside 1 s after the first real reading");
  k.run(0.4); assert.deepEqual(k.sits, ["stop", ["sit", 0.8]], "fires after 1 s grace once the reading is real"); pass++; }
{ const k = rig(); k.env.graceOn = true; k.env.margin = -1; k.run(8); assert.equal(k.sits.length, 0, "default -1.00 never counts");
  k.env.margin = 0.4; k.run(0.1); k.env.margin = -0.3; k.run(0.9);
  assert.equal(k.sits.length, 0, "still inside the extra 1 s after the first real reading");
  k.run(0.3); assert.deepEqual(k.sits, ["stop", ["sit", 0.8]], "fires only after real-plus-1s, then a real fall"); pass++; }
{ const k = rig(); k.env.graceOn = true; k.env.margin = 0.4; k.run(1.2); k.env.margin = -1; k.run(1);
  assert.equal(k.sits.length, 0, "exact -1.00 stays invalid even after a real reading");
  k.env.margin = -0.3; k.run(0.3); assert.equal(k.sits.length, 2, "a real margin after that still sits"); pass++; }
{ const k = rig(); k.env.margin = -0.3; k.run(0.3); assert.equal(k.sits.length, 2, "grace off: unchanged"); pass++; }

// ASTRA_HOLD_YIELD_REHOLD: re-hold when stable; let go a standing leg that is mid-air or unsupported; tell her once
assert.ok(HOLD_BONES["left arm"].includes("leftArm"));
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me");
  const text = k.r.tellYield("left arm", 12.5);
  assert.match(text, /^At 16:30:00 GMT something pushed my left arm; I yielded and I am holding it again where it ended up\. 'let go left arm' ends it\.$/);
  assert.equal(k.r.isHeld("left arm"), true);
  assert.equal(k.r.tellYield("left arm", 8), "", "no repeat within the told gap");
  assert.equal(k.logs[0].kind, "hold_yield"); assert.equal(k.logs[0].choice, "re-held"); pass++; }
{ const k = rig(); k.r.setHold(parseLimbHold("hold left leg"), "me"); k.env.support = { left: 0, right: 1, stable: true };
  const text = k.r.tellYield("left leg", 20);
  assert.match(text, /I let go instead of holding it again, because that was not a stable place to keep it/);
  assert.equal(k.r.isHeld("left leg"), false);
  assert.equal(k.logs[0].choice, "released (unstable)"); pass++; }
{ const k = rig(); k.r.setHold(parseLimbHold("hold right leg"), "me"); k.env.support = { left: 1, right: 0.8, stable: false };
  k.r.tellYield("right leg", 9); assert.equal(k.r.isHeld("right leg"), false, "unstable body: let the held leg go"); pass++; }
{ const k = rig(); k.r.setHold(parseLimbHold("hold left leg"), "me"); k.env.posture = "sitting"; k.env.support = { left: 0, right: 0, stable: true };
  k.r.tellYield("left leg", 5); assert.equal(k.r.isHeld("left leg"), true, "sitting: a raised leg may still be held"); pass++; }
{ const k = rig(); k.env.yieldOn = false; k.r.setHold(parseLimbHold("hold left arm"), "me");
  assert.equal(k.r.tellYield("left arm", 10), "", "switch off"); pass++; }

// ASTRA_SLEEP_SLACK: named holds are not applied, and a push does not re-hold, while slack-asleep
{ const k = rig(); k.r.setHold(parseLimbHold("hold left arm"), "me");
  assert.deepEqual(k.r.heldList(), ["left arm"]);
  k.r.setSleepSlack(true);
  assert.deepEqual(k.r.heldList(), [], "holds are not applied while slack-asleep");
  assert.equal(k.r.tellYield("left arm", 12), "", "no re-hold while slack-asleep");
  k.r.setSleepSlack(false);
  assert.deepEqual(k.r.heldList(), ["left arm"], "the named hold is remembered after sleep");
  const text = k.r.tellYield("left arm", 12);
  assert.match(text, /I am holding it again where it ended up/); pass++; }

console.log("holdgrace: " + pass + " checks passed");
