/* test_bodytweaks.mjs -- WAK-35 reach taper, general settle, stage-13 hook deps. Run: node Test/test_bodytweaks.mjs */
import assert from "node:assert/strict";
import { LAWS, REACH, AIM_TAPER, reachAimScale, handGap } from "../static/js/astra_body_laws.mjs";
import { PLACE_DROP_MAX_M, settleOntoSupport, poseHasSupport, unsupportedSettleY, boundedGeneralSettleY, GENERAL_SETTLE_MAX_M } from "../static/js/approach_unseen.mjs";

let failed = 0;
function check(name, fn) {
  try { fn(); console.log("ok  " + name); }
  catch (e) { failed++; console.error("FAIL " + name + ": " + (e && e.message)); }
}

check("taper scale inside cone is 1", () => {
  assert.equal(reachAimScale(0), 1);
  assert.equal(reachAimScale(LAWS.AIM_CONE), 1);
});
check("taper scale at cone+taper and beyond is 0", () => {
  assert.equal(reachAimScale(LAWS.AIM_CONE + AIM_TAPER), 0);
  assert.equal(reachAimScale(LAWS.AIM_CONE + AIM_TAPER + 0.1), 0);
});
check("taper midpoint is 0.5", () => {
  const mid = reachAimScale(LAWS.AIM_CONE + AIM_TAPER / 2);
  assert.ok(Math.abs(mid - 0.5) < 1e-9, "mid=" + mid);
});
check("taper off is a hard cutoff", () => {
  assert.equal(reachAimScale(LAWS.AIM_CONE, false), 1);
  assert.equal(reachAimScale(LAWS.AIM_CONE + 0.01, false), 0);
});
check("handGap on-axis uses full reach", () => {
  const body = { x: 0, z: 0, yaw: 0 };
  const pt = { x: 0, z: REACH, h: LAWS.SHOULDER_H };
  const on = handGap(body, 0, 1, pt);
  assert.ok(on.scale === 1);
  assert.ok(on.gap < 0.05, "gap=" + on.gap);
});
check("handGap just past cone still has some reach", () => {
  const ferr = LAWS.AIM_CONE + AIM_TAPER / 2;
  const body = { x: 0, z: 0, yaw: 0 };
  const pt = { x: Math.sin(ferr) * REACH, z: Math.cos(ferr) * REACH, h: LAWS.SHOULDER_H };
  const tapered = handGap(body, 0, 1, pt);
  const hard = handGap(body, 0, 1, pt, { taper: false });
  assert.ok(tapered.scale > 0.4 && tapered.scale < 0.6, "scale=" + tapered.scale);
  assert.ok(tapered.gap < hard.gap, "tapered gap should be tighter than hard cutoff");
  assert.equal(hard.scale, 0);
});
check("general settle cap matches place cap", () => {
  assert.equal(GENERAL_SETTLE_MAX_M, PLACE_DROP_MAX_M);
});
check("general settle snaps within the cap", () => {
  const supportY = 0.8, r = 0.02;
  const rest = settleOntoSupport(supportY, r);
  const y = rest + 0.5;
  assert.equal(boundedGeneralSettleY(y, supportY, r), rest);
});
check("general settle does not yank from above the cap", () => {
  const supportY = 0.8, r = 0.02;
  const rest = settleOntoSupport(supportY, r);
  assert.equal(boundedGeneralSettleY(rest + GENERAL_SETTLE_MAX_M + 0.01, supportY, r), null);
});
check("general settle leaves a supported pose", () => {
  const supportY = 0.8, r = 0.02;
  const rest = settleOntoSupport(supportY, r);
  assert.equal(boundedGeneralSettleY(rest, supportY, r), null);
  assert.equal(poseHasSupport(rest, supportY, r), true);
});
check("unbounded helper still drops from far (and general does not)", () => {
  const supportY = 0.0, r = 0.02;
  const far = 5.0;
  const rest = settleOntoSupport(supportY, r);
  assert.equal(unsupportedSettleY(far, supportY, r), rest);
  assert.equal(boundedGeneralSettleY(far, supportY, r), null);
});

if (failed) { console.error(failed + " failed"); process.exit(1); }
console.log("all bodytweaks tests passed");
