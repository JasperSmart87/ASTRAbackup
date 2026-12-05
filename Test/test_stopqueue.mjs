import assert from "node:assert/strict";
import { ActionQueue } from "../static/js/astra_vessel_queue.mjs";
import { createPadBody, parseGoal, parsePad, padJumpKind, stopAtOnce, stopSourceLabel } from "../static/js/astra_body_pad.mjs";
let pass = 0;
// kinds and sources
assert.equal(padJumpKind({ inputs: "o" }), "stop"); assert.equal(padJumpKind({ inputs: [{ c: "O", mode: "press" }] }), "stop");
assert.equal(padJumpKind({ inputs: "go mirror" }), "goal"); assert.equal(padJumpKind({ inputs: "drop goal" }), "stop");
assert.equal(padJumpKind({ inputs: "look left" }), null); pass++;
assert.ok(stopAtOnce({ source: "astra_choice" }) && stopAtOnce({ by: "Jasper" }) && stopAtOnce({}) && stopAtOnce({ source: "external_command" }));
assert.ok(!stopAtOnce({ source: "wren_test_for_jasper" }) && !stopAtOnce({ by: "a visitor" })); pass++;
assert.equal(stopSourceLabel({ source: "wren_test_for_jasper" }), "Wren"); assert.equal(stopSourceLabel({ source: "astra_choice" }), "me (my own choice)");
assert.equal(stopSourceLabel({ by: "Jasper" }), "Jasper"); assert.equal(stopSourceLabel({}), "the system"); pass++;

function rig(on) {
  let t = 0; const calls = [];
  const loco = { pos: { x: 0, z: 0 }, yaw: 0, speed: 1.0, state: "walk", hasTarget: true, target: null,
    goTo(x, z) { calls.push([x, z]); this.target = { x, z }; }, setPad() {} };
  const pb = createPadBody({ now: () => t, loco, midCorrect: () => true, where: () => "in the bedroom, 2.1 m from the mirror",
    resolvePlace: () => ({ id: "mirror", label: "mirror", x: 0, z: 5, r: 0.3 }), navTo: () => true, routeLeft: () => 5, distanceTo: () => 5 });
  const q = new ActionQueue();
  q.jumpOn = () => on; q.padKind = padJumpKind; q.atOnce = stopAtOnce;
  const started = [];
  const api = { pad: (_, hold, item) => { started.push([t, item.inputs]);
    const origin = { source: item.source, id: item.id, label: on ? stopSourceLabel(item) : undefined };
    const g = typeof item.inputs === "string" ? parseGoal(item.inputs) : null;
    pb.start(g ? [] : parsePad(item.inputs).inputs, origin, g); return true; } };
  const step = (secs) => { for (let i = 0; i < secs * 20; i++) { t += 50; q.update(0.05, api); pb.frame(0.05); loco.speed = loco.speed || 0; } };
  return { q, pb, api, step, started, calls, loco, now: () => t };
}
// 1) off: the stop waits behind the walk's 8 s hold
{ const r = rig(false); r.q.enqueue({ op: "pad", inputs: "go mirror", source: "wren_test_for_jasper", hold: 8 }); r.step(2);
  r.q.enqueue({ op: "pad", inputs: "o", source: "wren_test_for_jasper", hold: 8 }); r.step(2);
  assert.equal(r.started.length, 1, "off: stop still waiting"); pass++; }
// 2) on, stop from Wren: jumps, ends the hold, 0.5 s buffer, then eased stop with receipt naming Wren
{ const r = rig(true); r.q.enqueue({ op: "pad", inputs: "go mirror", source: "wren_test_for_jasper", hold: 8 }); r.step(0.5);
  assert.equal(r.q.current, null, "goal walk freed the queue"); pass++;
  r.loco.speed = 1.0; const tSent = r.now();
  r.q.enqueue({ op: "pad", inputs: "o", source: "wren_test_for_jasper", hold: 8 }); r.step(0.3);
  assert.equal(r.started.length, 1, "buffer: not yet"); r.step(0.5);
  assert.equal(r.started.length, 2); const lag = r.started[1][0] - tSent; assert.ok(lag >= 450 && lag <= 700, "buffer ~0.5 s: " + lag); pass++;
  const ev = r.pb.eventsSince(0).map((e) => e.text).join(" | "); const lines = r.pb._st.lines.join(" | ");
  assert.match(ev, /goal not done, dropped on the way: "go mirror"\. Why: O was pressed by Wren\. Where: in the bedroom, 2\.1 m from the mirror\. Next: "go resume" walks on to mirror/, ev);
  assert.match(lines, /eased to a stop over about 0\.\d+ m; stop from Wren/, lines);
  const last = r.calls[r.calls.length - 1]; assert.ok(last[1] > 0 && last[1] <= 0.35 + 1e-9, JSON.stringify(last)); pass++; }
// 3) on, stop from Astra herself while an 8 s motor hold is running: lands at once
{ const r = rig(true); r.q.enqueue({ op: "pad", inputs: "look left", source: "astra_choice", hold: 8 }); r.step(0.5);
  assert.ok(r.q.current && r.q.current.op === "pad"); const tSent = r.now();
  r.q.enqueue({ op: "pad", inputs: "o", source: "astra_choice", hold: 8 }); r.step(0.1);
  assert.equal(r.started.length, 2); assert.ok(r.started[1][0] - tSent <= 100, "at once"); pass++;
  assert.match(r.pb._st.lines.join(" | "), /stop from me \(my own choice\)/); pass++; }
// 4) on, change of course mid-walk jumps; receipt says replaced by Jasper
{ const r = rig(true); r.q.enqueue({ op: "pad", inputs: "look left", hold: 8, source: "astra_choice" }); r.step(0.2);
  r.q.enqueue({ op: "pad", inputs: "go mirror", source: "astra_choice", hold: 8 }); r.step(0.5);
  r.q.enqueue({ op: "pad", inputs: "go bed", by: "Jasper", source: "external_command", hold: 8 }); r.step(0.2);
  const ev = r.pb.eventsSince(0).map((e) => e.text).join(" | ");
  assert.match(ev, /replaced on the way.*Why: a new goal was set by Jasper/, ev); pass++; }
// 5) speech is never cut by a stop
{ const q = new ActionQueue(); q.jumpOn = () => true; q.padKind = padJumpKind; q.atOnce = stopAtOnce;
  q.enqueue({ op: "say", text: "hello" }); q.update(0.05, { say() {}, isSpeaking: () => true, setPose() {} });
  q.enqueue({ op: "pad", inputs: "o" }); assert.equal(q.current.op, "say"); assert.equal(q.q[0].op, "pad"); pass++; }
console.log(pass + "/11 stop-queue pass");
