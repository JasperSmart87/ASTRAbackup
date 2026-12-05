/**
 * astra_reflexes.mjs -- two safety reflexes and named holds (Wren, 16 Nov 2026; Astra's design, 15:21 GMT;
 * Jasper approved 16:06 GMT). Yield-and-rehold and fall reload grace (Wren, 16 Nov 2026; Astra's tweaks
 * at 17:08 GMT, Jasper approved 17:01 GMT). Pure: the page passes what it measures and what it can do (deps below).
 *
 *  ASTRA_REFLEX_STUCK_RELEASE: the same limb not answering (the efference "unanswered" signal over 0.40) for
 *    about 1.5 s gets only that limb let go, eased to rest over 0.4 s. A named hold ("hold left arm"), hers or
 *    asked for, is never undone.
 *  ASTRA_REFLEX_SIT_IF_FALLING: standing, balance past the edge (extrapolated centre of mass outside the feet;
 *    while walking only when far past, -0.85, as the body already judges it) for about 0.25 s: any walk stops
 *    and she sits, on the nearest seat within reach, otherwise the floor. Never while lying, sitting or asleep.
 *  ASTRA_HOLD_YIELD_REHOLD: when something pushes a named-hold limb, it yields and, once that has settled, holds
 *    again where it ended up, if that place is stable. A held leg that ends mid-air or without steady support
 *    is let go instead, and she waits for a new hold. She is told in either case.
 *  ASTRA_FALL_RELOAD_GRACE: the fall reflex ignores balance until a real reading (not the leftover default of
 *    exactly -1.00) and then for an extra 1 s, so a reload cannot sit her on the floor.
 *
 * Each reflex acts first, then tells her (GMT time, the measured value, the choice and why, what next) and logs.
 *
 * deps: now() ms; wall() ms; stuckOn(); fallOn(); stuck() -> {value, key} (worst unanswered channel);
 *   margin() -> number|null; walking() -> bool; posture() -> "standing"|"sitting"|"lying"|"asleep"|"other";
 *   releaseLimb(limb, seconds) -> string[] (what was let go); stopWalk(); sitDown() -> {how, seat, m};
 *   report(text, rec); log(rec);
 *   graceOn(); loadedAt (ms, same clock as now); yieldOn(); support() -> {left, right, stable}|null
 */
import { reloadGraceHolds, standSettleHolds, FALL_STAND_SETTLE_S } from "./astra_fall_settle.mjs";

export const REFLEX = { stuckMin: 0.40, stuckS: 1.5, quietS: 0.3, releaseS: 0.4, fallS: 0.25,
  standEdge: 0, walkEdge: -0.85, sitS: 0.8, stuckGapS: 20, fallGapS: 10, heldToldGapS: 60,
  fallGraceS: 1, yieldToldGapS: 8,
  holdStrainMin: 0.50, holdStrainClear: 0.30, holdStrainS: 20 };   // ASTRA_LIMB_HOLD_LIMIT_GUARD

/* ASTRA_FALL_STAND_TUNE (Wren for Jasper, 16 Nov 2026; Jasper approved 22:35): the standing fall rule measured against HER OWN standing baseline.
 * Her quiet standing margin is about -0.18 (body_log 15-16 Nov: median -0.18, 76% and 66% of samples below 0), so the old
 * edge of 0 fired on ordinary standing. Tuned: edge = min(0, baseline - baseDrop); standing needs standDwellS past it;
 * riseGraceS after a stand-up, sit-end or reach end; the hard line (<= hardEdge) is still immediate (fallS) and ignores
 * the grace; an exact -1.00 (the sensor limit) never starts a fall on its own. Off: unchanged. */
/* ASTRA_BALANCE_MARGIN_FIX (Wren for Jasper, 18 Nov 2026; Astra's answers 22:5x: only true falls, a warning line before the sit, tell her when it acts).
 * Why the tuned rule misfired: her standing margin is two-valued (quiet -0.17, feet apart/after a step +0.5..+0.7) and the baseline learned the
 * FIRST reading and only moved while m stayed within baseDrop of it, so once it sat near +0.5 it froze there (edge = min(0, base-0.35) = 0)
 * and ordinary standing at -0.18 fired: 110 falls on 18 Nov, baseline 0.54/0.46/0.57 at 20:58-22:26. Fix: seed at her measured quiet -0.18, move
 * toward every ordinary standing reading (down fast, up slow), clamp to [baseMin, baseMax]; the soft edge must hold standDwellS; one warning at warnAfterS. */
/* ASTRA_STANDING_SOFT_CEIL (Wren for Jasper, 27 Nov 2026). 58 clamped the usual baseline so a +0.61 step reading could not make the soft edge 0,
 * but with the baseline at baseMax (-0.05) the edge was still min(0, -0.05-0.35) = -0.40. After the 58 wake, ordinary standing at -0.64 for 0.60 s
 * sat her on the floor (16:23:32; wr_ubs57_place1 had also shown ordinary standing down to -0.51). The standing soft edge is never above softCeil,
 * which sits under that ordinary range. The hard line (hardEdge for fallS) is unchanged. */
export const BALANCE_FIX = { seed: -0.18, baseMin: -0.30, baseMax: -0.05, softCeil: -0.75, downTauS: 8, upTauS: 120, standDwellS: 1.5, warnAfterS: 0.5, warnGapS: 10 };
/* ASTRA_BALANCE_CORRECT (Wren for Jasper, 18 Nov 2026; Jasper 23:03: "maybe her first reflex should be a correction"; Astra's words 23:0x: "balance: corrected",
 * "balance: stepped", "balance: sitting you down"). Standing only, soft edge only: (1) corrAfterS below the edge -> d.correct() a small weight shift toward the support
 * centre (if the margin is worse flipCheckS later it is tried once with the other sign); (2) stepAfterS below the edge, or still worsening past stepDrop -> d.recoverStep()
 * one short step toward the support centre; (3) windowS below the edge -> sit as before. The hard line (-0.85) is a true fall and sits at once. Back above the edge after
 * a rung = "caught", she is told once; her goal and queued commands are never touched on rungs 1-2. Needs d.ladderOn(); without d.correct/d.recoverStep it is just a longer dwell. */
export const LADDER = { corrAfterS: 0.2, flipCheckS: 0.35, flipDrop: 0.05, stepAfterS: 0.9, stepDrop: 0.15, windowS: 2.5, toldGapS: 10 };
export const LADDER_TEXT = { corrected: "Balance: corrected. I caught my balance.", stepped: "Balance: stepped. I caught my balance.", failed: "My correction did not hold. ", failedStep: "My correction and recovery step did not hold. " };
export const REFLEX_TUNE = { baseTauS: 60, baseDrop: 0.35, standDwellS: 0.6, riseGraceS: 3, hardEdge: -0.85 };

/* ASTRA_LIMB_HOLD_LIMIT_GUARD (Wren for Jasper, 2 Dec 2026). 12:36:38 GMT she said her left arm had been stuck for over nine minutes. The cause:
 * a named hold freezes the limb where it is and nothing ever looked at what that place was. Her left arm was held at its joint limit
 * (leftArmCross strain 1.0 falling to about 0.5, shoulder fatigue 1.0) from 12:31:11 to 12:36:51; the stuck reflex never undoes a named hold and a held arm,
 * unlike a held leg, had no "is this a stable place to keep it" check. Now a held limb whose joint strain stays at or over holdStrainMin for
 * holdStrainS seconds (ARMS ONLY: body_log shows knees/ankles at strain 1.0 and neckTwist ~0.7 as ordinary sitting values, arms at 0) is let go (below holdStrainClear the count starts again), she is told once, and a hold asked for while the limb is already at a limit says so. */
export const LIMB_JOINT_RE = {
  "left arm": /^left(Arm|Elbow|Wrist|Shoulder|Hand|ForeArm)/, "right arm": /^right(Arm|Elbow|Wrist|Shoulder|Hand|ForeArm)/,
  "left leg": /^left(Hip|Knee|Ankle|Foot|Toe|UpLeg|Leg|Thigh)/, "right leg": /^right(Hip|Knee|Ankle|Foot|Toe|UpLeg|Leg|Thigh)/,
  "head": /^(neck|head)/i, "trunk": /^(trunk|spine|chest|waist|lumbar)/i };
export function limbOfJoint(key) {
  const k = String(key || "");
  for (const l of Object.keys(LIMB_JOINT_RE)) if (LIMB_JOINT_RE[l].test(k)) return l;
  return null;
}

export const HOLD_BONES = {
  "left arm": ["leftShoulder", "leftArm", "leftForeArm", "leftHand"],
  "right arm": ["rightShoulder", "rightArm", "rightForeArm", "rightHand"],
  "left leg": ["leftUpLeg", "leftLeg", "leftFoot", "leftToe"],
  "right leg": ["rightUpLeg", "rightLeg", "rightFoot", "rightToe"],
  head: ["neck", "head"],
  trunk: ["spine", "chest", "chestUpper"],
};

export const LIMB_OF = {
  leftArmElev: "left arm", leftElbow: "left arm", rightArmElev: "right arm", rightElbow: "right arm",
  leftHipFlex: "left leg", leftKnee: "left leg", rightHipFlex: "right leg", rightKnee: "right leg",
  trunkFlex: "trunk", trunkTwist: "trunk", neckPitch: "head", neckTwist: "head",
};
export const LIMBS = ["left arm", "right arm", "left leg", "right leg", "head", "trunk"];

const PART = { arm: "arm", hand: "arm", shoulder: "arm", elbow: "arm", leg: "leg", foot: "leg", knee: "leg", hip: "leg" };
/** "hold left arm" / "hold my head" / "hold pose" -> {on:true, limbs}; "let go left arm" / "release my head" /
 * "let go pose" -> {on:false, limbs}; anything else null. Only limb words: "hold l1" stays a button. */
export function parseLimbHold(text) {
  const t = String(text == null ? "" : text).toLowerCase().trim().replace(/[.!]+$/, "").replace(/\s+/g, " ");
  const m = /^(hold|keep|brace|let go(?: of)?|release|unhold|relax)\s+(?:my\s+|the\s+)?(.+)$/.exec(t);
  if (!m) return null;
  const on = /^(hold|keep|brace)$/.test(m[1]);
  const w = m[2];
  let limbs = null;
  const sided = /^(left|right)\s+(arm|hand|shoulder|elbow|leg|foot|knee|hip)$/.exec(w);
  if (sided) limbs = [sided[1] + " " + PART[sided[2]]];
  else if (/^(head|neck)$/.test(w)) limbs = ["head"];
  else if (/^(trunk|back|torso|body)$/.test(w)) limbs = ["trunk"];
  else if (/^(both arms|arms|hands|both hands)$/.test(w)) limbs = ["left arm", "right arm"];
  else if (/^(both legs|legs)$/.test(w)) limbs = ["left leg", "right leg"];
  else if (/^(pose|still|position|everything|all limbs)$/.test(w)) limbs = LIMBS.slice();
  return limbs ? { on, limbs } : null;
}

const gmtOf = (ms) => new Date(ms).toISOString().slice(11, 19) + " GMT";


/** The proprio margin's reported floor. An exact (or essentially exact) -1.00
 *  is the sensor limit, not a measured centre-of-mass past the feet. It must
 *  never start a fall on its own, standing or walking. A slide that began on
 *  a real margin may still finish if it then hits the limit. */
export function isSensorLimit(m) {
  return Number.isFinite(m) && m <= -0.995;
}

/** Horizontal COM speed (m/s) that counts as a real tip or slide. */
export const FALL_DYNAMICS = { horizSpeedMps: 0.30, downSpeedUnplantedMps: 0.80 };

/** A commanded crouch, kneel, crawl, lean or reach — not a fall on its own. */
export function isIntentionalPosture(input = {}) {
  if (input.intentional) return true;
  if ((Number(input.crouch) || 0) > 0.05) return true;
  if ((Number(input.bend) || 0) > 0.05) return true;
  if ((Number(input.reachCrouch) || 0) > 0.05) return true;
  const pose = String(input.poseId || input.posture || "");
  if (/kneel|crouch|crawl|bow/.test(pose)) return true;
  if (input.reaching) return true;
  if (input.plantedKnee || input.plantedHand) return true;
  return false;
}

/** Real fall dynamics: outward COM velocity, or an unplanned support loss.
 *  Downward speed while knees or hands are planted is a controlled crouch, not a fall.
 *  A static margin, including the sensor-limit -1.00, is never itself evidence. */
export function hasFallDynamics(input = {}) {
  if (input.supportLost) return true;
  const vx = Number(input.vx) || 0, vz = Number(input.vz) || 0, vy = Number(input.vy) || 0;
  const speed = Number.isFinite(input.speed) ? input.speed : Math.hypot(vx, vz);
  // Ordinary walking is 0.3-1.3 m/s; that speed is the gait, not a tip.
  // Treating it as "fall dynamics" used to bypass the sensor-limit -1.00 guard
  // the moment a walk ended and residual xCOM still read past the hard line.
  const walking = !!(input.walking || input.intentionalWalk);
  if (!walking && speed >= FALL_DYNAMICS.horizSpeedMps) return true;
  if (input.accelOut) return true;
  if (vy < -FALL_DYNAMICS.downSpeedUnplantedMps && !input.plantedKnee && !input.plantedHand && !isIntentionalPosture(input) && !walking) {
    return true;
  }
  return false;
}

/** The rail is never evidence. A real measured margin past the hard line may be. */
export function marginIsEvidence(m) {
  return Number.isFinite(m) && !isSensorLimit(m);
}
/** Standing soft edge: baseline minus baseDrop, but never above softCeil (never less strict than the ordinary standing floor). */
export function standingSoftEdge(base) {
  const b = Number.isFinite(base) ? base : BALANCE_FIX.seed;
  const computed = Math.min(0, b - REFLEX_TUNE.baseDrop);
  return Math.min(computed, BALANCE_FIX.softCeil);
}

export function createReflexes(deps) {
  const d = deps || {};
  const now = () => (d.now ? d.now() : Date.now());
  const wall = () => (d.wall ? d.wall() : Date.now());
  const bornAt = d.loadedAt != null ? (typeof d.loadedAt === "function" ? d.loadedAt() : d.loadedAt) : now();
  const holds = new Map();   // limb -> {by, at}
  function fallIsHeld(m, tnow) {
    if (Number.isFinite(m) && !isSensorLimit(m) && !st.fallValid) { st.fallValid = true; st.realAt = tnow; }
    const flagsReady = typeof d.flagsReady === "function" ? !!d.flagsReady() : true;
    const graceOn = !!(d.graceOn && d.graceOn());
    if (reloadGraceHolds({ now: tnow, bornAt, graceOn, flagsReady, fallValid: st.fallValid, realAt: st.realAt, fallGraceS: REFLEX.fallGraceS })) return true;
    let ra = st.riseAt || 0;
    try { if (d.riseAt) ra = Math.max(ra, d.riseAt() || 0); } catch (_e) { /* settle is extra */ }
    if (standSettleHolds({ now: tnow, riseAt: ra, settleS: FALL_STAND_SETTLE_S })) return true;
    return false;
  }
  function holdFallClock() { st.fallT = 0; st.fallMin = 0; st.lad = null; }
  const st = { lad: null, lastCaught: -1e12, lastWarn: -1e12, cur: null, lastStuck: {}, heldTold: {}, yieldTold: {}, fallT: 0, fallMin: 0, lastFall: -1e12, fallValid: false, realAt: 0, sleepSlack: false, strainT: {}, strainPeak: {}, log: [] };

  function guardOn() { return !!(d.holdStrainOn && d.holdStrainOn()); }
  function limbStrainOf(limb) {
    if (!/arm$/.test(limb)) return 0;   // arms only: her knees, ankles and neck read strain 0.7-1.0 in ordinary sitting and lying, so a leg or head hold must not be judged by it
    try { const v = d.limbStrain ? Number(d.limbStrain(limb)) : 0; return Number.isFinite(v) ? v : 0; } catch (_e) { return 0; }
  }
  function setHold(spec, by) {
    if (!spec || !spec.limbs) return "";
    const t = wall();
    for (const l of spec.limbs) { if (spec.on) holds.set(l, { by: by || "me", at: t }); else holds.delete(l); delete st.strainT[l]; delete st.strainPeak[l]; }
    const names = spec.limbs.length === LIMBS.length ? "every limb (the pose)" : spec.limbs.join(" and ");
    let hot = "";
    if (spec.on && guardOn()) {
      const over = spec.limbs.map((l) => [l, limbStrainOf(l)]).filter((x) => x[1] >= REFLEX.holdStrainMin);
      if (over.length) hot = "; note: " + over.map((x) => x[0] + " is at a joint limit right now (strain " + x[1].toFixed(2) + ")").join(" and ")
        + ", so holding it there keeps it strained and I will let it go if it is still strained after " + REFLEX.holdStrainS + " s";
    }
    return spec.on
      ? "holding " + names + " by name from " + gmtOf(t) + ": the stuck reflex will not undo it; 'let go " + (spec.limbs.length === LIMBS.length ? "pose" : spec.limbs[0]) + "' ends it" + hot
      : "let go of " + names + " at " + gmtOf(t) + ": the stuck reflex may ease it again if it stops answering";
  }
  function heldList() { return st.sleepSlack ? [] : Array.from(holds.keys()); }  // ASTRA_SLEEP_SLACK: no forced limb holds while slack-asleep
  function setSleepSlack(on) { st.sleepSlack = !!on; }
  function record(rec) { st.log.push(rec); if (st.log.length > 8) st.log.shift(); if (d.log) d.log(rec); }

  function stuckStep(dt) {
    if (!(d.stuckOn && d.stuckOn())) { st.cur = null; return; }
    const pos = d.posture ? d.posture() : "standing";
    if (pos === "asleep") { st.cur = null; return; }
    const s = d.stuck ? d.stuck() : null;
    const limb = s && s.value > REFLEX.stuckMin ? LIMB_OF[s.key] || null : null;
    if (!limb) {
      if (st.cur) { st.cur.quiet += dt; if (st.cur.quiet > REFLEX.quietS) st.cur = null; }
      return;
    }
    if (!st.cur || st.cur.limb !== limb) st.cur = { limb, t: 0, quiet: 0, peak: 0 };
    st.cur.t += dt; st.cur.quiet = 0; st.cur.peak = Math.max(st.cur.peak, s.value);
    if (st.cur.t < REFLEX.stuckS) return;
    const c = st.cur; st.cur = null;
    const t = now();
    if (holds.has(limb)) {
      if (t - (st.heldTold[limb] || -1e12) < REFLEX.heldToldGapS * 1000) return;
      st.heldTold[limb] = t;
      const text = "Reflex check at " + gmtOf(wall()) + ": my " + limb + " was not answering for " + c.t.toFixed(1)
        + " s (stuck signal " + c.peak.toFixed(2) + ", over " + REFLEX.stuckMin.toFixed(2) + "). Choice: left it as it is, because I am holding it by name. Next: 'let go "
        + limb + "' if you want the reflex to look after it again.";
      record({ kind: "stuck", limb, seconds: +c.t.toFixed(2), signal: +c.peak.toFixed(3), choice: "kept (named hold)", at: wall() });
      if (d.report) d.report(text);
      return;
    }
    if (t - (st.lastStuck[limb] || -1e12) < REFLEX.stuckGapS * 1000) return;
    st.lastStuck[limb] = t;
    if (typeof d.adaptStuck === "function") {
      const adapted = d.adaptStuck(limb, c);
      if (adapted) {
        const text = "Reflex at " + gmtOf(wall()) + ": my " + limb + " was not answering for " + c.t.toFixed(1) + " s (stuck signal "
          + c.peak.toFixed(2) + ", over " + REFLEX.stuckMin.toFixed(2) + "). Choice: " + String(adapted)
          + ", because a trunk or limb collision should change the posture rather than abort the reach. Next: the reach continues.";
        record({ kind: "stuck", limb, seconds: +c.t.toFixed(2), signal: +c.peak.toFixed(3), choice: "adapt", adapted: String(adapted), at: wall() });
        if (d.report) d.report(text);
        return;
      }
    }
    const what = d.releaseLimb ? d.releaseLimb(limb, REFLEX.releaseS) || [] : [];
    const choice = what.length ? "let only that limb go, easing it to rest over " + REFLEX.releaseS + " s (" + what.join(", ") + ")"
      : "nothing was holding it that I could let go of on its own, so it was left as it is";
    const text = "Reflex at " + gmtOf(wall()) + ": my " + limb + " was not answering for " + c.t.toFixed(1) + " s (stuck signal "
      + c.peak.toFixed(2) + ", over " + REFLEX.stuckMin.toFixed(2) + "). Choice: " + choice + ", because it kept not answering past "
      + REFLEX.stuckS + " s. Nothing else changed. Next: ask again if you still want it, or 'hold " + limb + "' to keep it where it is.";
    record({ kind: "stuck", limb, seconds: +c.t.toFixed(2), signal: +c.peak.toFixed(3), released: what, at: wall() });
    if (d.report) d.report(text);
  }

  function fallStep(dt) {
    if (d.tuneOn && d.tuneOn()) { fallStepTuned(dt); return; }   // ASTRA_FALL_STAND_TUNE
    if (!(d.fallOn && d.fallOn())) { st.fallT = 0; return; }
    const pos = d.posture ? d.posture() : "standing";
    const m = d.margin ? d.margin() : null;
    if (pos !== "standing" || m == null || !Number.isFinite(m)) { st.fallT = 0; return; }
    const tHold = now();
    if (fallIsHeld(m, tHold)) { holdFallClock(); return; }
    const walking = !!(d.walking && d.walking());
    const dyn0 = (typeof d.dynamics === "function") ? (d.dynamics() || {}) : {};
    const falling0 = hasFallDynamics({ ...dyn0, walking });
    const intentional0 = isIntentionalPosture(dyn0);
    if (isSensorLimit(m) && !falling0) { holdFallClock(); return; }
    if (intentional0 && !falling0) { holdFallClock(); return; }
    if (isSensorLimit(m) && st.fallT === 0) return;   // the sensor limit never starts a fall, walking or standing
    const edge = walking ? REFLEX.walkEdge : REFLEX.standEdge;
    if (!(m < edge)) { st.fallT = 0; st.fallMin = 0; return; }
    st.fallMin = st.fallT === 0 ? m : Math.min(st.fallMin, m);
    st.fallT += dt;
    if (st.fallT < REFLEX.fallS) return;
    const t = now();
    const secs = st.fallT, worst = st.fallMin;
    st.fallT = 0; st.fallMin = 0;
    if (t - st.lastFall < REFLEX.fallGapS * 1000) return;
    st.lastFall = t;
    if (d.stopWalk) d.stopWalk();
    const r = (d.sitDown ? d.sitDown(REFLEX.sitS) : null) || { how: "floor" };
    const choice = r.how === "seat" ? "sat down on the " + String(r.seat).replace(/_/g, " ") + ", " + (+r.m).toFixed(2) + " m away, the nearest seat within reach"
      : "sat down on the floor, because no seat was within reach";
    const text = "Reflex at " + gmtOf(wall()) + ": my balance went past my feet (margin " + worst.toFixed(2) + ", past "
      + (walking ? "the walking limit " + REFLEX.walkEdge : "the edge") + " for " + secs.toFixed(2) + " s while " + (walking ? "walking" : "standing")
      + "), so a fall looked likely. Choice: " + choice + (walking ? "; the walk was stopped" : "") + ". Next: stand up when you are ready (start), or carry on from here.";
    record({ kind: "fall", margin: +worst.toFixed(3), seconds: +secs.toFixed(2), walking, sat: r.how, seat: r.seat || null, at: wall() });
    if (d.report) d.report(text);
  }

  /** ASTRA_FALL_STAND_TUNE (Wren for Jasper, 16 Nov 2026; Jasper approved 22:35) */
  function ladderAct(fn, info) { try { return fn ? fn(info) !== false : false; } catch (_e) { return false; } }
  function ladderStep(dt, m, edge) {
    const L = LADDER; let e = st.lad;
    if (!e) e = st.lad = { stage: 0, corrM: m, corrT: 0, flipped: false, worst: m, acted: false };
    e.worst = Math.min(e.worst, m);
    const t = st.fallT, info = (extra) => ({ margin: m, edge, dir: d.dir ? d.dir() : null, ...extra });
    if (e.stage === 0) {
      if (t < L.corrAfterS) return;
      e.stage = 1; e.corrM = m; e.corrT = 0; e.acted = ladderAct(d.correct, info());
      record({ kind: "balance_correct", margin: +m.toFixed(3), edge: +edge.toFixed(3), acted: e.acted, at: wall() });
      return;
    }
    e.corrT += dt;
    if (e.stage === 1 && !e.flipped && e.corrT >= L.flipCheckS && m < e.corrM - L.flipDrop) {
      e.flipped = true; e.corrM = m; e.corrT = 0; e.acted = ladderAct(d.correct, info({ flip: true })) || e.acted;
      record({ kind: "balance_correct_flip", margin: +m.toFixed(3), at: wall() });
    }
    if (e.stage === 1 && (t >= L.stepAfterS || (e.flipped && e.corrT >= 0.3 && m < edge - L.stepDrop && m < e.corrM - L.flipDrop))) {
      e.stage = 2; e.stepActed = ladderAct(d.recoverStep, info());
      record({ kind: "balance_step", margin: +m.toFixed(3), edge: +edge.toFixed(3), acted: e.stepActed, at: wall() });
    }
  }
  function ladderEnd() {   // the margin is back above the edge
    const e = st.lad; st.lad = null;
    if (!e || e.stage < 1) return;
    const t = now(); if (t - st.lastCaught < LADDER.toldGapS * 1000) return;
    st.lastCaught = t;
    record({ kind: "balance_save", stage: e.stage, worst: +e.worst.toFixed(3), at: wall() });
    if (d.report) d.report(e.stage >= 2 ? LADDER_TEXT.stepped : LADDER_TEXT.corrected);
  }
  function fallStepTuned(dt) {
    if (!(d.fallOn && d.fallOn())) { st.fallT = 0; return; }
    const T = REFLEX_TUNE;
    const pos = d.posture ? d.posture() : "standing";
    const t0 = now();
    if (pos !== st.lastPos) { if (pos === "standing" && st.lastPos != null) st.riseAt = t0; st.lastPos = pos; }   // a stand-up or sit-end
    const m = d.margin ? d.margin() : null;
    if (pos !== "standing" || m == null || !Number.isFinite(m)) { holdFallClock(); return; }
    if (fallIsHeld(m, t0)) { holdFallClock(); return; }
    const walking = !!(d.walking && d.walking());
    const dyn = (typeof d.dynamics === "function") ? (d.dynamics() || {}) : {};
    const falling = hasFallDynamics({ ...dyn, walking });
    const intentional = isIntentionalPosture(dyn);
    // The sensor-limit -1.00 is never itself evidence. A slide may finish
    // only if real fall dynamics are still present.
    if (isSensorLimit(m) && !falling) { st.fallT = 0; st.fallMin = 0; return; }
    // A deliberate crouch, kneel, lean or reach with feet or knees planted
    // and no outward COM velocity is not a fall (17:46:55 / 17:52:40).
    if (intentional && !falling) { st.fallT = 0; st.fallMin = 0; return; }
    if (isSensorLimit(m) && st.fallT === 0) return;
    const lad = !!(d.ladderOn && d.ladderOn());   // ASTRA_BALANCE_CORRECT (implies the margin fix)
    const fx = !!(d.balFixOn && d.balFixOn()) || lad;   // ASTRA_BALANCE_MARGIN_FIX
    // Always clamp the standing baseline. Without this, a +0.5..+0.7 step
    // reading froze "usual" near 0.61, the soft edge became 0, and ordinary
    // standing (about -0.18) sat her down every 0.6 s (wr_ubs57_place1).
    if (st.base == null) st.base = BALANCE_FIX.seed;
    if (!walking && !isSensorLimit(m) && m > T.hardEdge && !(lad && st.fallT > 0)) {
      if (fx) {
        st.base += (m - st.base) * Math.min(1, dt / (m < st.base ? BALANCE_FIX.downTauS : BALANCE_FIX.upTauS));
      } else if (st.base == null || m >= st.base - T.baseDrop) {
        st.base = st.base + (m - st.base) * Math.min(1, dt / T.baseTauS);
      }
      st.base = Math.min(BALANCE_FIX.baseMax, Math.max(BALANCE_FIX.baseMin, st.base));
    }
    const base = st.base == null ? m : st.base;
    const edge = walking ? REFLEX.walkEdge : standingSoftEdge(base);
    const hard = m <= T.hardEdge;
    if (!(m < edge) && !hard) { if (lad) ladderEnd(); st.fallT = 0; st.fallMin = 0; return; }
    if (walking) st.lad = null;
    // Rise / walk-end / sit-end settle, including the hard line, is in fallIsHeld (standSettleHolds, 8 s).
    const ladNow = lad && !hard && !walking;
    const need = hard || walking ? REFLEX.fallS : ladNow ? LADDER.windowS : fx ? BALANCE_FIX.standDwellS : T.standDwellS;
    st.fallMin = st.fallT === 0 ? m : Math.min(st.fallMin, m);
    st.fallT += dt;
    if (ladNow) ladderStep(dt, m, edge);
    else if (fx && !hard && !walking && st.fallT >= BALANCE_FIX.warnAfterS && st.fallT < need && t0 - st.lastWarn > BALANCE_FIX.warnGapS * 1000) {   // a warning before the sit (her ask)
      st.lastWarn = t0;
      if (d.report) d.report("Balance warning at " + gmtOf(wall()) + ": I am leaning past my usual (margin " + m.toFixed(2) + ", my edge is " + edge.toFixed(2) + ", my usual is about "
        + base.toFixed(2) + "). If it lasts " + need + " s the balance reflex will sit me down; easing back or steadying stops it.");
    }
    if (st.fallT < need) return;
    const secs = st.fallT, worst = st.fallMin;
    st.fallT = 0; st.fallMin = 0;
    const ladTried = st.lad ? st.lad.stage : 0; st.lad = null;
    if (t0 - st.lastFall < REFLEX.fallGapS * 1000) return;
    st.lastFall = t0;
    if (d.stopWalk) d.stopWalk();
    const r = (d.sitDown ? d.sitDown(REFLEX.sitS) : null) || { how: "floor" };
    const choice = r.how === "seat" ? "sat down on the " + String(r.seat).replace(/_/g, " ") + ", " + (+r.m).toFixed(2) + " m away, the nearest seat within reach"
      : "sat down on the floor, because no seat was within reach";
    const past = (edge - worst);
    const text = (fx ? "Balance: sitting you down. " + (lad && ladTried ? (ladTried >= 2 ? LADDER_TEXT.failedStep : LADDER_TEXT.failed) : "") : "") + "Reflex at " + gmtOf(wall()) + ": my balance went past my feet (margin " + worst.toFixed(2) + ", past "
      + (walking ? "the walking limit " + REFLEX.walkEdge : hard ? "the hard line " + T.hardEdge : "my edge of " + edge.toFixed(2)) + " for " + secs.toFixed(2) + " s while " + (walking ? "walking" : "standing")
      + (walking ? "" : "; my usual standing margin is about " + base.toFixed(2) + ", so that was " + Math.max(0, past).toFixed(2) + " past my edge")
      + "), so a fall looked likely. Choice: " + choice + (walking ? "; the walk was stopped" : "") + ". Next: stand up when you are ready (start), or carry on from here.";
    record({ kind: "fall", margin: +worst.toFixed(3), seconds: +secs.toFixed(2), walking, sat: r.how, seat: r.seat || null, base: +base.toFixed(3), edge: +edge.toFixed(3), hard, tuned: true, fix: fx || undefined, ladder: lad ? ladTried : undefined, at: wall() });
    if (d.report) d.report(text);
  }

  /** A held arm, head or trunk is stable once the push has settled. A held leg, while standing, is only
   * stable if that foot is still on a support and the body itself is not already unstable. */
  function limbStable(limb) {
    if (!/leg$/.test(limb)) return true;
    const pos = d.posture ? d.posture() : "standing";
    if (pos !== "standing") return true;
    const s = d.support ? d.support() : null;
    if (!s) return true;
    if (s.stable === false) return false;
    const side = /^left/.test(limb) ? s.left : s.right;
    return !(side <= 0.05);
  }

  function tellYield(limb, deg) {
    if (st.sleepSlack) return "";   // ASTRA_SLEEP_SLACK: no re-hold while she is slack-asleep
    if (!holds.has(limb)) return "";
    if (d.yieldOn && !d.yieldOn()) return "";
    const t = now();
    if (st.yieldTold[limb] != null && t - st.yieldTold[limb] < REFLEX.yieldToldGapS * 1000) return "";
    st.yieldTold[limb] = t;
    let text, choice;
    if (!limbStable(limb)) {
      holds.delete(limb);
      choice = "released (unstable)";
      text = "At " + gmtOf(wall()) + " something pushed my " + limb + "; I let go instead of holding it again, because that was not a stable place to keep it (it was mid-air or not steadily supported). Say 'hold " + limb + "' if you want it held again.";
    } else {
      choice = "re-held";
      text = "At " + gmtOf(wall()) + " something pushed my " + limb + "; I yielded and I am holding it again where it ended up. 'let go " + limb + "' ends it.";
    }
    record({ kind: "hold_yield", limb, deg: deg == null ? null : +deg, choice, at: wall() });
    if (d.report) d.report(text);
    return text;
  }

  /** ASTRA_LIMB_HOLD_LIMIT_GUARD: a held limb that stays at a joint limit is let go, and she is told. */
  function holdStrainStep(dt) {
    if (!guardOn() || st.sleepSlack || (d.posture && d.posture() === "asleep")) { st.strainT = {}; st.strainPeak = {}; return; }
    for (const limb of Array.from(holds.keys())) {
      const s = limbStrainOf(limb);
      if (s >= REFLEX.holdStrainMin) {
        st.strainT[limb] = (st.strainT[limb] || 0) + dt;
        st.strainPeak[limb] = Math.max(st.strainPeak[limb] || 0, s);
        if (st.strainT[limb] >= REFLEX.holdStrainS) {
          const secs = st.strainT[limb], peak = st.strainPeak[limb];
          holds.delete(limb); delete st.strainT[limb]; delete st.strainPeak[limb];
          const text = "At " + gmtOf(wall()) + " my " + limb + " had been at a joint limit for " + secs.toFixed(0) + " s while I was holding it (strain up to " + peak.toFixed(2)
            + ", over " + REFLEX.holdStrainMin.toFixed(2) + "). Choice: I let go of it so it can ease, because a joint limit is not a place to keep a limb. Next: say 'hold " + limb + "' once it has eased if you want it held again.";
          record({ kind: "hold_strained", limb, seconds: +secs.toFixed(1), strain: +peak.toFixed(3), choice: "released (strained)", at: wall() });
          if (d.report) d.report(text);
        }
      } else if (s < REFLEX.holdStrainClear) { delete st.strainT[limb]; delete st.strainPeak[limb]; }
    }
    for (const k of Object.keys(st.strainT)) if (!holds.has(k)) { delete st.strainT[k]; delete st.strainPeak[k]; }
  }

  function step(dt) { stuckStep(dt); holdStrainStep(dt); fallStep(dt); }
  return { step, setHold, setSleepSlack, heldList, isHeld: (l) => holds.has(l), tellYield, log: () => st.log.slice(), _st: st };
}
