import assert from "node:assert/strict";
import { createImpulses, stepImpulses, answerOffer, APPETITES } from "../static/js/astra_impulse.mjs";
const full = () => Object.fromEntries(Object.keys(APPETITES).map(k => [k, 1]));
const rp = Object.entries(APPETITES).find(([, a]) => a.pressureFrom);
function run(levelsFn, ns, n = 3) {
  const s = createImpulses(); let u = null;
  for (let i = 0; i < n; i++) { Object.assign(s.levels, levelsFn()); u = stepImpulses(s, ns, 0.016) || u; }
  return [s, u];
}
const nsFull = { events: [] }; if (rp) nsFull[rp[1].pressureFrom] = 0;
// 1. contact past takeover -> OFFER, not involuntary
let [s, u] = run(() => ({ ...full(), contact: 0 }), nsFull);
assert.ok(u && u.offered && u.involuntary === false && u.offer_id, "offer raised");
console.log("offer:", u.said, u.offer_id);
// 2. yield -> next step acts, as chosen
assert.ok(answerOffer(s, { seq: u.offer_id, choice: "yield" }));
s.levels.contact = 0; s.refractory = 0; s.urge = null;
const u2 = stepImpulses(s, nsFull, 0.016);
assert.ok(u2 && u2.involuntary && u2.chosen && !u2.offered, "yield acts");
// 3. own intention holds offer off
[s, u] = run(() => ({ ...full(), contact: 0 }), nsFull, 1);
const s3 = createImpulses(); s3.ownIntention = true; Object.assign(s3.levels, { ...full(), contact: 0 });
assert.equal(stepImpulses(s3, nsFull, 0.016), null);
// 4. switch off -> previous involuntary takeover
const s4 = createImpulses(); s4.choiceEnabled = false; Object.assign(s4.levels, { ...full(), contact: 0 });
const u4 = stepImpulses(s4, nsFull, 0.016); assert.ok(u4 && u4.involuntary && !u4.offered);
// 5. rest still involuntary
if (rp) { const s5 = createImpulses(); const ns5 = { events: [], [rp[1].pressureFrom]: 1 };
  Object.assign(s5.levels, full()); const u5 = stepImpulses(s5, ns5, 0.016);
  assert.ok(u5 && u5.appetite === rp[0] && u5.involuntary && !u5.offered, "rest unchanged"); }
// 6. not_now -> no action
const s6 = createImpulses(); Object.assign(s6.levels, { ...full(), move: 0 });
const o6 = stepImpulses(s6, nsFull, 0.016); assert.ok(o6.offered);
answerOffer(s6, { seq: o6.offer_id, choice: "not_now" }); s6.takeoverCool = 0; s6.refractory = 0; s6.urge = null;
assert.equal(stepImpulses(s6, nsFull, 0.016), null);
console.log("ALL OK");
