/**
 * wr_test_fall_grace.mjs -- unit tests for the 30 Nov 2026 fall-settle fix.
 * Run: node wr_test_fall_grace.mjs
 */
import { reloadGraceHolds, standSettleHolds, FALL_RELOAD_SETTLE_S, FALL_STAND_SETTLE_S, floorSitClass } from "./static/js/astra_fall_settle.mjs";
import { hasFallDynamics, isSensorLimit, createReflexes, REFLEX, REFLEX_TUNE } from "./static/js/astra_reflexes.mjs";

let failed = 0, passed = 0;
function eq(name, a, b) {
  const ok = Object.is(a, b) || (a === b);
  if (ok) { passed++; console.log("  ok  " + name); }
  else { failed++; console.log("  FAIL " + name + ": got " + JSON.stringify(a) + " expected " + JSON.stringify(b)); }
}
function ok(name, cond) { eq(name, !!cond, true); }

console.log("helpers");
ok("flags not ready holds even if grace is off", reloadGraceHolds({ now: 9000, bornAt: 0, graceOn: false, flagsReady: false, fallValid: true, realAt: 0, fallGraceS: 1 }));
ok("flags ready + grace off does not hold", !reloadGraceHolds({ now: 9000, bornAt: 0, graceOn: false, flagsReady: true, fallValid: true, realAt: 0, fallGraceS: 1 }));
ok("grace on holds for 8s after birth", reloadGraceHolds({ now: FALL_RELOAD_SETTLE_S * 1000 - 1, bornAt: 0, graceOn: true, flagsReady: true, fallValid: true, realAt: 0, fallGraceS: 1 }));
ok("grace on releases after 8s if valid", !reloadGraceHolds({ now: FALL_RELOAD_SETTLE_S * 1000 + 50, bornAt: 0, graceOn: true, flagsReady: true, fallValid: true, realAt: 0, fallGraceS: 1 }));
ok("grace on holds until first real reading", reloadGraceHolds({ now: 20000, bornAt: 0, graceOn: true, flagsReady: true, fallValid: false, realAt: 0, fallGraceS: 1 }));
ok("grace on holds 1s after first real reading", reloadGraceHolds({ now: 20050, bornAt: 0, graceOn: true, flagsReady: true, fallValid: true, realAt: 20000, fallGraceS: 1 }));
ok("stand settle holds for 8s after rise", standSettleHolds({ now: 5000, riseAt: 1000, settleS: FALL_STAND_SETTLE_S }));
ok("stand settle releases after 8s", !standSettleHolds({ now: 1000 + FALL_STAND_SETTLE_S * 1000 + 10, riseAt: 1000, settleS: FALL_STAND_SETTLE_S }));
ok("stand settle ignores missing riseAt", !standSettleHolds({ now: 1000, riseAt: 0, settleS: FALL_STAND_SETTLE_S }));
ok("floor sit still classifies a reclined lay", floorSitClass({ hipHeight: 0.16, upright: 0.2, headHeight: 0.3, leg: 0.8 }).supported);
ok("sensor limit at -1.00", isSensorLimit(-1) && isSensorLimit(-0.995) && !isSensorLimit(-0.90));

console.log("hasFallDynamics");
ok("ordinary walk speed is not a fall", !hasFallDynamics({ speed: 0.9, walking: true }));
ok("the same speed without walking is a fall", hasFallDynamics({ speed: 0.9 }));
ok("support lost is still a fall while walking", hasFallDynamics({ walking: true, supportLost: true, speed: 0.4 }));
ok("still feet planted, no speed, not a fall", !hasFallDynamics({ speed: 0.05, vx: 0, vz: 0, vy: 0 }));

function harness(extra = {}) {
  let t = 100000;
  const st = {
    flagsReady: true,
    graceOn: true,
    tuneOn: true,
    fallOn: true,
    balFixOn: true,
    walking: false,
    posture: "standing",
    margin: 0.4,
    riseAt: 0,
    dynamics: { speed: 0, vx: 0, vz: 0, vy: 0 },
    sits: 0,
    reports: [],
  };
  Object.assign(st, extra);
  const r = createReflexes({
    now: () => t,
    wall: () => t,
    loadedAt: 100000,
    flagsReady: () => st.flagsReady,
    graceOn: () => st.graceOn,
    tuneOn: () => st.tuneOn,
    fallOn: () => st.fallOn,
    balFixOn: () => st.balFixOn,
    walking: () => st.walking,
    posture: () => st.posture,
    margin: () => st.margin,
    riseAt: () => st.riseAt,
    dynamics: () => st.dynamics,
    sitDown: () => { st.sits += 1; return { how: "floor" }; },
    stopWalk: () => {},
    report: (text) => st.reports.push(text),
  });
  return {
    st,
    step(dt, { t: tNew, ...fields } = {}) {
      if (tNew != null) t = tNew;
      Object.assign(st, fields);
      r.step(dt);
    },
    setT(v) { t = v; },
  };
}

function pump(h, seconds, dt = 0.05, fields = {}) {
  const n = Math.round(seconds / dt);
  for (let i = 0; i < n; i++) {
    h.setT((h._t = (h._t ?? 100000) + dt * 1000));
    h.step(dt, fields);
  }
}

console.log("createReflexes: settings race and reload grace");
{
  const h = harness({ flagsReady: false, margin: -0.92, dynamics: { speed: 0.8 } });
  // 2 s of "falling" before flags arrive must not sit her
  for (let i = 0; i < 40; i++) { h.setT(100000 + (i + 1) * 50); h.step(0.05); }
  eq("no sit while flags are not ready", h.st.sits, 0);
}

{
  const h = harness({ flagsReady: true, graceOn: true, margin: -0.92 });
  // 7 s after birth, still in reload settle
  for (let i = 0; i < 140; i++) { h.setT(100000 + (i + 1) * 50); h.step(0.05); }
  eq("no sit during 8s reload settle even at hard line", h.st.sits, 0);
}

console.log("createReflexes: walk-end residual xCOM is not a sit");
{
  const h = harness({ flagsReady: true, graceOn: true, walking: false, margin: -0.92, riseAt: 100000 + 20000, dynamics: { speed: 0.4 } });
  // born 100000, jump past reload grace (20s later) but within 8s of a walk end
  const t0 = 100000 + 20000;
  for (let i = 0; i < 40; i++) { h.setT(t0 + (i + 1) * 50); h.step(0.05); } // 2 s
  eq("no sit in 8s after walk end at hard-line residual xCOM", h.st.sits, 0);
}

console.log("createReflexes: a true fall after settle still sits her");
{
  const h = harness({ flagsReady: true, graceOn: true, walking: false, margin: 0.5, riseAt: 0, dynamics: { speed: 0 } });
  const t0 = 100000 + 20000; // past reload settle; no recent rise
  // 2 s of quiet standing first so the 1 s post-real-reading grace is over
  for (let i = 0; i < 40; i++) { h.setT(t0 + (i + 1) * 50); h.step(0.05, { margin: 0.5 }); }
  eq("quiet standing does not sit", h.st.sits, 0);
  for (let i = 0; i < 12; i++) { h.setT(t0 + 2000 + (i + 1) * 50); h.step(0.05, { margin: -0.92, dynamics: { speed: 0.05 } }); }
  ok("after settle, a hard-line margin sits her", h.st.sits >= 1);
}

console.log("createReflexes: ordinary standing at -0.18 does not sit (margin fix on)");
{
  const h = harness({ flagsReady: true, graceOn: true, margin: -0.18, riseAt: 0, dynamics: { speed: 0 } });
  const t0 = 100000 + 20000;
  for (let i = 0; i < 80; i++) { h.setT(t0 + (i + 1) * 50); h.step(0.05); }
  eq("ordinary standing -0.18 does not sit", h.st.sits, 0);
}

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
