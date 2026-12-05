import { ActionQueue } from "../static/js/astra_vessel_queue.mjs";
let fails = 0; const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else console.log("ok  ", m); };
function mk(on) {
  const started = [];
  const q = new ActionQueue((op) => started.push(op.op + ":" + (op.id)));
  q.padOverSpeech = () => on;
  let speaking = false; const pads = [];
  const api = { isSpeaking: () => speaking, say: () => { speaking = true; }, setPose: () => {}, lookAtViewer: () => {},
    isPoseSettled: () => true, pad: (thing, hold, item) => { pads.push(item.id); return true; } };
  return { q, started, api, pads, setSpeaking: (v) => { speaking = v; } };
}
const tick = (m, n, dt = 0.05) => { for (let i = 0; i < n; i++) m.q.update(dt, m.api); };
const sleepMs = (ms) => new Promise(r => setTimeout(r, ms));
// 1 OFF: pad waits behind speech (today's behaviour)
{ const m = mk(false); m.q.enqueue([{ op: "say", text: "a long reply", id: "s1" }, { op: "pad", id: "p1", inputs: "x", hold: 0.5 }]);
  tick(m, 10); ok(m.pads.length === 0, "off: pad does not start while she is speaking");
  await sleepMs(200); m.setSpeaking(false); tick(m, 10); ok(m.pads.length === 1, "off: pad starts after the speech ends"); }
// 2 ON: pad starts beside speech, speech still current
{ const m = mk(true); m.q.enqueue([{ op: "say", text: "a long reply", id: "s1" }, { op: "pad", id: "p1", inputs: "x", hold: 0.5 }, { op: "pad", id: "p2", inputs: "y", hold: 0.5 }]);
  tick(m, 6); ok(m.pads.join() === "p1", "on: first pad starts during speech, second waits its turn: " + m.pads.join());
  ok(m.q.current && m.q.current.op === "say", "on: speech is still the current op");
  ok(m.q.length === 3, "on: length counts speech + press + queued pad = " + m.q.length);
  await sleepMs(0); tick(m, 20); ok(m.pads.join() === "p1,p2", "on: second pad starts once the first press's hold ends: " + m.pads.join());
  ok(m.q.current && m.q.current.op === "say", "on: speech was not cut");
  await sleepMs(200); m.setSpeaking(false); tick(m, 30); ok(!m.q.current && !m.q.over && m.q.length === 0, "on: everything drains cleanly"); }
// 3 ON: a pad queued BEHIND a pose is not touched (only speech lets a press go ahead)
{ const m = mk(true); m.q.enqueue([{ op: "pose", id: "w1", pose: "wave", hold: 5 }, { op: "pad", id: "p1", inputs: "x", hold: 0.5 }]);
  tick(m, 5); ok(m.pads.length === 0, "on: a pose in front still holds the press (unchanged)"); }
// 4 ON: a stop jumps and ends a running press
{ const m = mk(true); m.q.jumpOn = () => true; m.q.padKind = (it) => (it.inputs === "O" ? "stop" : null); m.q.atOnce = () => true;
  m.q.enqueue([{ op: "say", text: "talk", id: "s1" }, { op: "pad", id: "p1", inputs: "x", hold: 10 }]);
  tick(m, 6); ok(m.pads.join() === "p1" && m.q.over, "on: long press running beside speech");
  m.q.enqueue({ op: "pad", id: "p2", inputs: "O", hold: 0.3 }); tick(m, 3);
  ok(m.pads.join() === "p1,p2", "on: a stop does not wait for the running press: " + m.pads.join()); }
// 5 ON: buffered stop (someone else's) keeps its buffer and is not rushed
{ const m = mk(true); m.q.jumpOn = () => true; m.q.padKind = (it) => (it.inputs === "O" ? "stop" : null); m.q.atOnce = () => false;
  m.q.enqueue([{ op: "say", text: "talk", id: "s1" }]); tick(m, 3);
  m.q.enqueue({ op: "pad", id: "p9", inputs: "O", by: "someone" }); tick(m, 5);
  ok(m.pads.length === 0, "on: a buffered stop is not rushed ahead of its buffer"); }
// 6 receipts note + rejected pad
{ const m = mk(true); m.api.pad = () => false; m.q.enqueue([{ op: "say", text: "t", id: "s1" }, { op: "pad", id: "p1", hold: 1 }]);
  tick(m, 4); ok(!m.q.over && m.q.length === 1, "on: a rejected press frees at once"); }
{ const m = mk(true); m.q.enqueue([{ op: "say", text: "t", id: "s1" }, { op: "pad", id: "p1", hold: 1 }]);
  ok(typeof m.q.q[1]._ahead === "string" && m.q.q[1]._ahead.includes("say"), "queued pad remembers what was ahead: " + m.q.q[1]._ahead); }
console.log(fails ? "FAILED " + fails : "ALL PASSED"); process.exit(fails ? 1 : 0);


