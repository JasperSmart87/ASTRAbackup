import { createPadBody, parseGoal, parsePad } from "../static/js/astra_body_pad.mjs";
import assert from "node:assert/strict";
function mk(mid) {
  let t = 0; const calls = [];
  const loco = { pos: { x: 0, z: 0 }, yaw: 0, speed: 1.0, state: "walk", hasTarget: true, target: null,
    goTo(x, z) { calls.push([x, z]); this.target = { x, z }; }, setPad() {} };
  const pb = createPadBody({ now: () => t, loco, midCorrect: () => mid, where: () => "in the bedroom, 1.2 m from the desk",
    resolvePlace: () => ({ id: "crystal4", label: "crystal4", x: 0, z: 5, r: 0.3 }), navTo: () => true,
    routeLeft: () => 5, distanceTo: () => 5 });
  return { pb, calls, loco, tick: (ms) => { t += ms; } };
}
let pass = 0;
for (const mid of [true, false]) {
  const m = mk(mid);
  m.pb.start([], {}, parseGoal("go crystal4 because I want to see it"));
  m.tick(500); m.pb.frame(0.5);
  m.loco.speed = 1.0;
  const before = m.calls.length;
  m.pb.start(parsePad("o").inputs, {}, null);
  for (let i = 0; i < 4; i++) { m.tick(100); m.pb.frame(0.1); }
  const ev = m.pb.eventsSince(0).map((e) => e.text).join(" | ");
  const last = m.calls[m.calls.length - 1];
  if (mid) {
    assert.match(ev, /goal not done, dropped on the way: "go crystal4/, ev);
    assert.match(ev, /Why: O was pressed\. Where: in the bedroom, 1\.2 m from the desk\. Next: "go resume" walks on to crystal4/, ev);
    assert.ok(last && last[1] > 0 && last[1] <= 0.35 + 1e-9, "eases forward, at most 0.35 m: " + JSON.stringify(last)); pass += 2;
  } else {
    assert.match(ev, /goal dropped \(O was pressed\)/, ev);
    assert.deepEqual(last, [0, 0]); pass += 2;
  }
  assert.ok(m.calls.length > before); pass += 1;
}
// replaced: new goal mid-walk
{ const m = mk(true); m.pb.start([], {}, parseGoal("go crystal4")); m.tick(500); m.pb.frame(0.5);
  m.pb.start([], {}, parseGoal("go bed")); m.tick(100); m.pb.frame(0.1);
  const ev = m.pb.eventsSince(0).map((e) => e.text).join(" | ");
  assert.match(ev, /replaced on the way.*Next: now heading for the new goal/, ev); pass += 1; }
// not moving: plain stop in place
{ const m = mk(true); m.loco.speed = 0; m.pb.start(parsePad("o").inputs, {}, null); m.tick(100); m.pb.frame(0.1);
  const last = m.calls[m.calls.length - 1]; assert.deepEqual(last, [0, 0]); pass += 1; }
{ const m = mk(true); m.loco.speed = 0; m.pb._st.lastGoal = { words: "go bed", state: "done", ended: 0 };
  m.tick(7000); m.pb.start(parsePad("o").inputs, {}, null); m.tick(100); m.pb.frame(0.1);
  assert.match(m.pb._st.lines.join(" | "), /nothing was walking: "go bed" had already arrived 7 s before/, m.pb._st.lines.join(" | ")); pass += 1; }
{ const m = mk(true); m.pb.start([], {}, parseGoal("go crystal4")); m.tick(500); m.pb.frame(0.5); m.loco.speed = 0.8;
  m.pb.start(parsePad("o").inputs, {}, null); m.tick(100); m.pb.frame(0.1);
  assert.match(m.pb._st.lines.join(" | "), /eased to a stop over about 0\.32 m/); pass += 1; }
{ const m = mk(false); m.loco.speed = 0; m.pb._st.lastGoal = { words: "go bed", state: "done", ended: 0 };
  m.pb.start(parsePad("o").inputs, {}, null); m.tick(100); m.pb.frame(0.1);
  assert.doesNotMatch(m.pb._st.lines.join(" | "), /nothing was walking/); pass += 1; }
console.log(pass + "/11 pass");

