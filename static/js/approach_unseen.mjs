/** Plan an approach/hand_contact/take when the target is not in the current
sight cone, or is in view but has no depth yet.

A thing known in the room (world position, pad resolvePlace, or last-known
bearing) is not "unseen". The page should turn/scan toward that place, re-look
to get depth, then walk, the same way a pad go-line walks to resolvePlace.
If the target leaves the cone while she walks, re-look toward the last-known
place and keep going; unseen/lost is only for a name with no known place.
*/
export const SEEK_VERBS = Object.freeze(["approach", "hand_contact", "take"]);
/** Kept as a published name; walkStop no longer uses this as the stand-off. */
export const WALK_SHORT_M = 0.45;
/** Kept as a published name; already-close is reachHorizM, not this constant. */
export const ALREADY_CLOSE_M = 0.55;
/** A thing whose world y is at least this sits on a raised surface, not the floor. */
export const RAISED_Y_M = 0.45;
/** Legacy name. Do not use as "already close enough to reach"; a desk-height
 *  thing 1.05 m away is past a real arm. reachHorizM is the stand-off. */
export const RAISED_CLOSE_M = 1.05;
/** Legacy name. Do not use as already-close: a 1.25 m gap is past a real
 *  arm even with a lean. A stalled route proceeds only when no closer
 *  walkable stand remains, or the 3D gap is already within arm-and-lean. */
export const STALLED_REACH_M = 1.25;
/** Typical standing torso (spine) bend lowers the shoulder this far, metres.
 *  Measured on the live config.vrm with the driver's _applyBend (+X, 70°
 *  shared across spine/chest/upperChest): 0.10 m, not the earlier 0.28 m
 *  planning figure. */
export const DEFAULT_BEND_DROP_M = 0.10;
/** Alias: spine-flexion share of a downward reach posture. */
export const POSTURE_SPINE_DROP_M = 0.10;
/** Knee squat (hips down, feet planted) lowers the shoulder this far, metres.
 *  Live config.vrm hip-to-ankle vertical is 0.86 m; 0.76 m leaves ~0.10 m
 *  folded. A floor pick-up needs this, not a 0.26 m half-crouch. */
export const POSTURE_CROUCH_DROP_M = 0.76;
/** Spine bend then squat, the most a standing posture may lower the shoulder. */
export const MAX_POSTURE_DROP_M = POSTURE_SPINE_DROP_M + POSTURE_CROUCH_DROP_M;
/** Wrist-to-mid-fingertip when the rig has no finger bones, metres. */
export const DEFAULT_HAND_M = 0.16;
/** Unmeasured fallback: typical shoulder-to-fingertip length, not a thing-specific constant. */
export const DEFAULT_ARM_M = 0.55;
/** Unmeasured standing shoulder height fallback, metres. */
export const DEFAULT_SHOULDER_Y_M = 1.30;
/** reachToPoint elbow margin (0.97) times a little headroom (0.9). */
export const STANCE_K = 0.97 * 0.9;
/** Fingertip / contact slop for a surface grasp, metres. */
export const GRASP_SLOP_M = 0.03;
/** Full-lean forward shoulder travel, metres, companion to DEFAULT_BEND_DROP_M (0.10 m drop at max spine lean). */
export const DEFAULT_LEAN_FORWARD_M = 0.18;
/** Fallback torso length when a live clavicle-to-shoulder is unavailable, metres. */
export const DEFAULT_TORSO_LEAN_M = 0.35;
/** Max spine lean used to scale a 0..1 bend into forward reach, radians (70°). */
export const LEAN_MAX_RAD = 70 * Math.PI / 180;

/**
 * Extra horizontal reach from a lean / spine bend, 0 at upright, DEFAULT_LEAN_FORWARD_M
 * (or a live torso * sin(max angle)) at full bend. This is added to the measured
 * arm for a surface grasp; it is not a STANCE_K haircut.
 */
export function leanForwardReachM(bend = 0, torsoM) {
  const b = Math.max(0, Math.min(1, Number(bend) || 0));
  if (Number.isFinite(torsoM) && torsoM > 0.08) return torsoM * Math.sin(LEAN_MAX_RAD * b);
  return DEFAULT_LEAN_FORWARD_M * b;
}

/**
 * Real touch reach: measured arm plus lean forward plus a small grasp slop.
 * Walk stand-off planning may still use STANCE_K; a grasp contact test must not.
 */
export function touchReachM(opts = {}) {
  const arm = (opts.armReach > 0.1) ? opts.armReach : DEFAULT_ARM_M;
  const lean = leanForwardReachM(opts.leanBend, opts.torsoM);
  const slop = opts.graspSlop != null ? Math.max(0, opts.graspSlop) : GRASP_SLOP_M;
  return Math.max(0.05, arm + lean + slop);
}

/**
 * The object's own size for a surface grasp: an explicit radius, a small own
 * box's half-extent, or known.radius / size. A furniture-sized box (bed,
 * desk, canopy) is not this object's size and is ignored.
 */
export function objectReachRadius(known, opts = {}) {
  if (opts && Number.isFinite(opts.radius) && opts.radius >= 0) return Math.max(0, opts.radius);
  const box = opts && opts.box;
  if (box && box.min && box.max) {
    const hx = 0.5 * Math.abs(box.max.x - box.min.x);
    const hy = 0.5 * Math.abs(box.max.y - box.min.y);
    const hz = 0.5 * Math.abs(box.max.z - box.min.z);
    if ([hx, hy, hz].every(Number.isFinite) && hx < 0.8 && hz < 0.8 && hy < 0.8) {
      return Math.max(hx, hz);
    }
  }
  if (known && Number.isFinite(known.radius) && known.radius >= 0) return known.radius;
  if (known && Number.isFinite(known.size) && known.size >= 0) return known.size / 2;
  return 0;
}

/**
 * True when a reach-retry book (or last intent) says this id was given up
 * this turn. The book's givenUp flag lives on byId[id], not on the book root.
 */
export function receiptCommandId(rec) {
  if (!rec || typeof rec !== "object") return null;
  if (rec.command_id != null && rec.command_id !== "") return String(rec.command_id);
  return null;
}

export function receiptTakeAttempt(rec) {
  if (!rec || typeof rec !== "object") return null;
  if (rec.take_attempt_id != null && rec.take_attempt_id !== "") return String(rec.take_attempt_id);
  return null;
}

/**
 * A give-up or out-of-reach receipt is stale when it belongs to a
 * superseded take or command. Drop it rather than let it override a
 * later hold or a current take.
 */
export function staleTakeReceipt(receipt, current) {
  if (!receipt || typeof receipt !== "object") return false;
  const give = !!(receipt.givenUpThisTurn || receipt.givenUp || receipt.outcome === "out-of-reach"
    || /no progress for \d+ s|could not reach|give-up|given up/i.test(String(receipt.said || receipt.text || "")));
  if (!give) return false;
  const cur = current && typeof current === "object" ? current : {};
  const recCmd = receiptCommandId(receipt);
  const curCmd = receiptCommandId(cur);
  const recTake = receiptTakeAttempt(receipt);
  const curTake = receiptTakeAttempt(cur);
  if (curTake && recTake && recTake !== curTake) return true;
  if (curCmd && recCmd && recCmd !== curCmd) return true;
  // An unlabelled leftover give-up cannot override a current take or hold.
  if ((curCmd || curTake || cur.heldId || cur.holding) && !recCmd && !recTake) return true;
  const recId = receipt.id != null ? String(receipt.id) : "";
  const curId = cur.id != null ? String(cur.id) : (cur.heldId != null ? String(cur.heldId) : "");
  if (curId && recId && recId !== curId) return true;
  return false;
}

export function takeGivenUpThisTurn(book, want, lastIntent, current) {
  const w = (want && want !== "it") ? String(want) : "";
  const cur = current && typeof current === "object" ? current : { id: w };
  if (lastIntent && lastIntent.givenUpThisTurn) {
    if (staleTakeReceipt(lastIntent, { ...cur, id: cur.id || w })) {
      /* superseded give-up */
    } else {
      const id = lastIntent.id != null ? String(lastIntent.id) : "";
      if (!w || !id || id === w) return true;
    }
  }
  const recs = book && book.byId;
  if (recs) {
    if (w && recs[w] && recs[w].givenUp) return true;
    if (!w) {
      for (const id of Object.keys(recs)) {
        if (recs[id] && recs[id].givenUp) return true;
      }
    }
  }
  return !!(book && book.givenUp && (!w || book.id === w || book.target === w));
}
/** Do not stand inside the mesh. */
export const BODY_CLEAR_M = 0.12;
/** Minimum reach-hold after the walk, seconds. */
export const TAKE_REACH_HOLD_S = 4;
/** Walking speed used to size a take/approach walk budget, m/s. */
export const TAKE_WALK_MPS = 0.35;

/**
 * Horizontal metres from her feet to the thing's centre at which the 3D
 * gap from her shoulder to the live mesh is within measured arm reach.
 * Uses real arm length, shoulder height, target height and radius when
 * given; never a ball-only constant.
 */
export function reachHorizM(known, opts = {}) {
  const arm = (opts.armReach > 0.1) ? opts.armReach : DEFAULT_ARM_M;
  const k = opts.stanceK != null ? opts.stanceK : STANCE_K;
  const reach = Math.max(0.05, k * arm);
  const radius = Number.isFinite(opts.radius) ? Math.max(0, opts.radius) : 0;
  const clear = opts.bodyClear != null ? opts.bodyClear : BODY_CLEAR_M;
  const minHoriz = clear + radius;
  const shY0 = Number.isFinite(opts.shoulderY) ? opts.shoulderY
    : (opts.loco && Number.isFinite(opts.loco.y) && opts.loco.y >= -0.05 ? opts.loco.y : DEFAULT_SHOULDER_Y_M);
  const ty = (known && Number.isFinite(known.y)) ? known.y : null;
  if (ty == null) return Math.max(minHoriz, reach);
  /* A downward lean is opt-in (opts.bendDrop). Default 0 keeps unbent
   * walk math stable; the page passes DEFAULT_BEND_DROP_M so a desk-height
   * thing is approached from a stance the bent torso can actually reach. */
  const bendDrop = opts.bendDrop != null ? Math.max(0, opts.bendDrop) : 0;
  const shY = (ty < shY0) ? (shY0 - Math.min(bendDrop, shY0 - ty)) : shY0;
  const dy = Math.abs(ty - shY);
  const span = reach + radius;
  const horiz = Math.sqrt(Math.max(0, span * span - dy * dy));
  return Math.max(minHoriz, horiz);
}

/**
 * Lower the standing shoulder toward a target below it: spine first, then
 * a knee crouch, never past the target or past MAX_POSTURE_DROP_M. High
 * targets are not lowered toward. Pure; the page applies the same shares.
 */
export function posturePlan(input = {}) {
  const arm = (input.armReach > 0.1) ? input.armReach : DEFAULT_ARM_M;
  const k = input.stanceK != null ? input.stanceK : STANCE_K;
  const reach = Math.max(0.05, k * arm);
  const radius = Number.isFinite(input.radius) ? Math.max(0, input.radius) : 0;
  const shY0 = Number.isFinite(input.shoulderY) ? input.shoulderY : DEFAULT_SHOULDER_Y_M;
  const ty = Number.isFinite(input.targetY) ? input.targetY : shY0;
  const horiz = Number.isFinite(input.horiz) ? Math.max(0, input.horiz) : 0;
  const spineMax = input.spineDrop != null ? Math.max(0, input.spineDrop) : POSTURE_SPINE_DROP_M;
  const crouchMax = input.crouchDrop != null ? Math.max(0, input.crouchDrop) : POSTURE_CROUCH_DROP_M;
  const maxDrop = input.bendDrop != null ? Math.max(0, input.bendDrop) : (spineMax + crouchMax);
  const span = reach + radius;
  const standingGap = Math.max(0, Math.hypot(horiz, ty - shY0) - radius);
  const below = Math.max(0, shY0 - ty);
  /* Shoulder height that makes the 3D gap equal arm reach, if it exists. */
  let needDrop = 0;
  if (below > 0 && standingGap > reach) {
    const vertAtReach = Math.sqrt(Math.max(0, span * span - horiz * horiz));
    const targetShY = ty + vertAtReach;
    needDrop = Math.max(0, shY0 - targetShY);
  }
  const useDrop = Math.min(needDrop, maxDrop, below);
  const spineDrop = Math.min(useDrop, spineMax);
  const crouchDrop = Math.min(Math.max(0, useDrop - spineDrop), crouchMax);
  const drop = spineDrop + crouchDrop;
  const shY = shY0 - drop;
  const gap = Math.max(0, Math.hypot(horiz, ty - shY) - radius);
  const reachable = gap <= reach + 0.02;
  return {
    reachable,
    drop,
    spineDrop,
    crouchDrop,
    spineBend: spineMax > 1e-6 ? spineDrop / spineMax : 0,
    crouch: crouchMax > 1e-6 ? crouchDrop / crouchMax : 0,
    shoulderY: shY,
    standingShoulderY: shY0,
    gap,
    standingGap,
    reach,
    horiz,
    vert: ty - shY0,
    vertAfter: ty - shY,
  };
}

/** True when the 3D shoulder-to-target gap is within arm reach after posture. */
export function canReachFromStance(loco, known, opts = {}) {
  if (!loco || !known || !Number.isFinite(known.x) || !Number.isFinite(known.z)) return false;
  const horiz = Math.hypot(known.x - loco.x, known.z - loco.z);
  if (!Number.isFinite(known.y)) {
    return horiz < alreadyCloseM(known, Object.assign({ loco }, opts));
  }
  const o = Object.assign({ loco }, opts || {});
  const shY = Number.isFinite(o.shoulderY) ? o.shoulderY
    : (o.loco && Number.isFinite(o.loco.y) && o.loco.y >= -0.05 ? o.loco.y : DEFAULT_SHOULDER_Y_M);
  const plan = posturePlan({
    armReach: o.armReach, stanceK: o.stanceK, radius: o.radius,
    shoulderY: shY, targetY: known.y, horiz,
    bendDrop: o.bendDrop, spineDrop: o.spineDrop, crouchDrop: o.crouchDrop,
  });
  return plan.reachable;
}

/**
 * Shoulder-to-nearest-surface shortfall from a LIVE pose (seated or
 * standing). shortBy, horizShort and vertShort are components of the
 * same leftover (gap minus arm reach), so the total is consistent with
 * them. Pass the live shoulder height; never a standing cache, a hand
 * gap, or a mesh centre that has not had its radius (or box) applied.
 */
export function reachShortFromPose(loco, known, opts = {}) {
  if (!loco || !known || !Number.isFinite(known.x) || !Number.isFinite(known.z)) return null;
  const arm = (opts.armReach > 0.1) ? opts.armReach : DEFAULT_ARM_M;
  const radius = objectReachRadius(known, opts);
  const residual = Number.isFinite(opts.reachResidual) ? Math.max(0, opts.reachResidual) : 0;
  const reach = (opts.contactReach === false)
    ? Math.max(0.05, (opts.stanceK != null ? opts.stanceK : STANCE_K) * arm - residual)
    : Math.max(0.05, touchReachM(opts) - residual);
  const shY = Number.isFinite(opts.shoulderY) ? opts.shoulderY
    : (Number.isFinite(loco.y) && loco.y >= -0.05 ? loco.y : DEFAULT_SHOULDER_Y_M);
  const shx = loco.x, shz = loco.z;
  let px, py, pz;
  const box = opts.box;
  const ownBox = box && box.min && box.max
      && [box.min.x, box.min.y, box.min.z, box.max.x, box.max.y, box.max.z].every(Number.isFinite)
      && Math.abs(box.max.x - box.min.x) < 1.6 && Math.abs(box.max.z - box.min.z) < 1.6;
  if (ownBox) {
    px = Math.min(box.max.x, Math.max(box.min.x, shx));
    py = Math.min(box.max.y, Math.max(box.min.y, shY));
    pz = Math.min(box.max.z, Math.max(box.min.z, shz));
  } else {
    const ty = Number.isFinite(known.y) ? known.y : shY;
    const dx0 = known.x - shx, dy0 = ty - shY, dz0 = known.z - shz;
    const d = Math.hypot(dx0, dy0, dz0);
    if (!(d > 1e-9) || d <= radius) {
      px = shx; py = shY; pz = shz;
    } else {
      const f = (d - radius) / d;
      px = shx + dx0 * f; py = shY + dy0 * f; pz = shz + dz0 * f;
    }
  }
  const dx = px - shx, dy = py - shY, dz = pz - shz;
  const horiz = Math.hypot(dx, dz);
  const vert = dy;
  const gap = Math.hypot(dx, dy, dz);
  const leftover = Math.max(0, gap - reach);
  let horizShort = 0, vertShort = 0;
  if (leftover > 0 && gap > 1e-9) {
    horizShort = leftover * (horiz / gap);
    vertShort = leftover * (Math.abs(vert) / gap);
  }
  return {
    shortBy: +leftover.toFixed(3),
    horizShort: +horizShort.toFixed(3),
    vertShort: +vertShort.toFixed(3),
    gap: +gap.toFixed(3),
    reach: +reach.toFixed(3),
    horiz: +horiz.toFixed(3),
    vert: +vert.toFixed(3),
    shoulderY: +shY.toFixed(3),
    nearest: { x: px, y: py, z: pz },
  };
}

/** True when the hand can touch the object's near surface from this pose. */

/**
 * World-frame aim point for a reach. The nearest surface is the same
 * point reachShortFromPose uses. A proposed optical or box-clamp point
 * may supply xz when it is still on the object, but a target height
 * that disagrees with the object's world y (or that is below the floor)
 * is rejected — that is how a REACH_POSTURE targetY of -1.43 used to
 * appear, and how a grasp could fail while the geometric shortfall was 0.
 */
export const WORLD_Y_FLOOR_MIN_M = -0.05;
export const AIM_Y_OBJECT_SLACK_M = 0.40;
export const HAND_WIDTH_M = 0.075;

export function worldAimPoint(loco, known, opts = {}) {
  if (!known || !Number.isFinite(known.x) || !Number.isFinite(known.z)) return null;
  const meas = reachShortFromPose(loco && Number.isFinite(loco.x) ? loco : { x: known.x, z: known.z }, known, opts);
  let x, y, z;
  if (meas && meas.nearest && Number.isFinite(meas.nearest.x)) {
    x = meas.nearest.x;
    y = meas.nearest.y;
    z = meas.nearest.z;
  } else {
    x = known.x;
    y = Number.isFinite(known.y) ? known.y : 0.05;
    z = known.z;
  }
  const proposed = opts.proposed;
  const radius = objectReachRadius(known, opts);
  if (proposed && Number.isFinite(proposed.x) && Number.isFinite(proposed.z)) {
    const xz = Math.hypot(proposed.x - known.x, proposed.z - known.z);
    if (xz <= Math.max(0.6, radius + 0.3)) {
      x = proposed.x;
      z = proposed.z;
    }
    if (Number.isFinite(proposed.y)) y = proposed.y;
  }
  const ky = Number.isFinite(known.y) ? known.y : null;
  if (ky != null && Number.isFinite(y) && Math.abs(y - ky) > AIM_Y_OBJECT_SLACK_M) y = ky;
  if (!Number.isFinite(y) || y < WORLD_Y_FLOOR_MIN_M) {
    y = (ky != null && ky >= WORLD_Y_FLOOR_MIN_M) ? ky : 0.05;
  }
  return { x, y, z };
}

/**
 * One measure for reach and grasp: geometric in-reach (arm + lean + slop
 * to the near surface) plus whether the hand has made contact with that
 * same world-frame surface. A zero shortfall with no contact is not a
 * reach shortfall.
 */
export function graspContact(hand, loco, known, opts = {}) {
  if (!known || !Number.isFinite(known.x) || !Number.isFinite(known.z)) return null;
  const meas = reachShortFromPose(loco && Number.isFinite(loco.x) ? loco : { x: known.x, z: known.z }, known, opts);
  const aim = worldAimPoint(loco, known, opts);
  const radius = objectReachRadius(known, opts);
  const slop = (opts.graspSlop != null ? opts.graspSlop : GRASP_SLOP_M)
    + (opts.handWidth != null ? opts.handWidth : HAND_WIDTH_M);
  let handGap = null;
  if (hand && Number.isFinite(hand.x) && Number.isFinite(hand.z) && aim) {
    const hy = Number.isFinite(hand.y) ? hand.y : aim.y;
    handGap = Math.hypot(hand.x - aim.x, hy - aim.y, hand.z - aim.z);
  }
  if (hand && Number.isFinite(hand.x) && Number.isFinite(known.y)) {
    const hy = Number.isFinite(hand.y) ? hand.y : known.y;
    const toCentre = Math.hypot(hand.x - known.x, hy - known.y, hand.z - known.z);
    const toSurf = Math.max(0, toCentre - radius);
    handGap = handGap == null ? toSurf : Math.min(handGap, toSurf);
  }
  let handHorizGap = null, handVertGap = null;
  if (hand && Number.isFinite(hand.x) && Number.isFinite(hand.z) && aim) {
    handHorizGap = Math.hypot(hand.x - aim.x, hand.z - aim.z);
    const hy = Number.isFinite(hand.y) ? hand.y : aim.y;
    handVertGap = Number.isFinite(aim.y) ? (hy - aim.y) : 0;
  }
  const shortBy = meas && Number.isFinite(meas.shortBy) ? meas.shortBy : null;
  const geomInReach = shortBy != null && shortBy <= 1e-6;
  const contacted = handGap != null && handGap <= slop;
  /* Achieved in-reach requires the measured hand gap, not only the
   * shoulder-sphere prediction. A 0.00 m geometric shortfall with a
   * 0.22 m hand gap is not in reach (wr_ubs64_place1 19:21:55–19:29:21). */
  const inReach = !!(geomInReach && (handGap == null || handGap <= slop));
  return Object.assign({}, meas || {}, {
    aim, handGap, handHorizGap, handVertGap, inReach, geomInReach, contacted, slop, shortBy,
  });
}

/** True when a live hand-to-contact gap contradicts a predicted in-reach. */
export function measuredReachMiss(info = {}) {
  const slop = Number.isFinite(info.slop) ? info.slop : (GRASP_SLOP_M + HAND_WIDTH_M);
  const gap = Number(info.handGap);
  if (info.contacted || !Number.isFinite(gap)) return false;
  return gap > slop;
}

/** Honest receipt for a take: geometric short, or a measured hand miss. */
export function graspOrShortSaid(info = {}) {
  if (info && info.contacted) {
    return { said: "the hand closed on it", shortBy: 0, horizShort: 0, vertShort: 0, negative: false, kind: "contact" };
  }
  const gap = Number.isFinite(info.handGap) ? info.handGap : null;
  if (measuredReachMiss(info)) {
    const pred = (Number.isFinite(info.shortBy) && info.shortBy <= 1e-6)
      ? " (the reach model predicted no shortfall)"
      : "";
    return {
      said: "hand gap " + gap.toFixed(2) + " m, not in reach" + pred,
      shortBy: +gap.toFixed(3),
      horizShort: Number.isFinite(info.handHorizGap) ? +Math.max(0, info.handHorizGap).toFixed(3) : 0,
      vertShort: Number.isFinite(info.handVertGap) ? +Math.abs(info.handVertGap).toFixed(3) : 0,
      negative: true,
      kind: "hand-short",
      inReach: false,
    };
  }
  const geomInReach = !!(info && (info.geomInReach
    || (Number.isFinite(info.shortBy) && info.shortBy <= 1e-6 && info.kind !== "walk-stall" && info.kind !== "hand-short")));
  if (geomInReach && gap == null) {
    return {
      said: "in reach (shortfall 0.00 m) but the hand did not make contact",
      shortBy: 0,
      horizShort: 0,
      vertShort: 0,
      negative: true,
      kind: "no-contact",
    };
  }
  return Object.assign({ kind: info.kind || "short" }, takeShortSaid(info));
}

/**
 * A trunk that sticks (typically colliding with a mattress or desk while
 * leaning) must adapt the posture — kneel, or reduce the lean — and must
 * not abort the reach.
 */
export const REACH_CORRECT_MIN_M = 0.05;
export const REACH_SCOOT_MAX_M = 0.45;

/**
 * After a reach attempt, if the measured hand-to-contact gap is bigger
 * than the grasp threshold, size a correction by that gap: scoot or step
 * closer by about the horizontal gap, or a deeper kneel / crawl / lower
 * lean for a vertical miss. A correction is not itself a counted failed
 * reach. General for any object height.
 */
export function reachCloseLoopAction(info = {}, tried = {}) {
  const slop = Number.isFinite(info.slop) ? info.slop : (GRASP_SLOP_M + HAND_WIDTH_M);
  const gap = Number(info.handGap);
  if (info.contacted || !Number.isFinite(gap) || gap <= slop) {
    return { action: "none", counted: false };
  }
  const bodyHoriz = Number.isFinite(info.horiz) ? info.horiz : null;
  const horiz = Number.isFinite(info.handHorizGap) ? Math.max(0, info.handHorizGap)
    : (bodyHoriz != null && bodyHoriz > REACH_CORRECT_MIN_M ? bodyHoriz : 0);
  const vert = Number.isFinite(info.handVertGap) ? Math.abs(info.handVertGap)
    : (Number.isFinite(info.vertShort) ? Math.max(0, info.vertShort) : 0);
  const closeXz = bodyHoriz != null && bodyHoriz <= 0.20;
  const needVert = (vert >= REACH_CORRECT_MIN_M) || (closeXz && gap >= REACH_CORRECT_MIN_M) || (horiz < REACH_CORRECT_MIN_M && gap >= REACH_CORRECT_MIN_M);
  const needHoriz = (horiz >= REACH_CORRECT_MIN_M) && !closeXz;
  const stepOf = (m) => Math.max(REACH_CORRECT_MIN_M, Math.min(REACH_SCOOT_MAX_M, Number(m) || gap));
  const tryScoot = needHoriz && !tried.scoot;
  const tryKneel = needVert && !tried.deeperKneel;
  const tryCrawl = needVert && !!(tried.deeperKneel || info.crouching || info.alreadyLow) && !tried.crawl;
  const tryLean = needVert && !tried.lowerLean && (tried.crawl || (Number.isFinite(info.targetY) && info.targetY > 0.30));
  if (tryKneel && (needVert && (!tryScoot || vert >= horiz || closeXz))) {
    return { action: "deeper-kneel", drop: stepOf(vert || gap), counted: false, preferKneel: true };
  }
  if (tryScoot) {
    return { action: "scoot-close", step: stepOf(horiz || gap), counted: false, preferKneel: false };
  }
  if (tryKneel) {
    return { action: "deeper-kneel", drop: stepOf(vert || gap), counted: false, preferKneel: true };
  }
  if (tryCrawl) {
    return { action: "crawl", step: stepOf(Math.max(horiz, vert, gap * 0.5)), counted: false, preferKneel: true };
  }
  if (tryLean) {
    return { action: "lower-lean", drop: stepOf(vert || gap), counted: false, preferKneel: false };
  }
  return { action: "count-fail", counted: true };
}

/** Height bands for reach-model calibration (floor, mattress, desk, higher). */
export function reachHeightBand(y) {
  if (!Number.isFinite(y) || y < 0.25) return "floor";
  if (y < 0.70) return "bed";
  if (y < 1.15) return "desk";
  return "high";
}

export function createReachCalibrator() {
  return { byBand: Object.create(null), log: [] };
}

/**
 * A failed reach is a signal: when the hand gap is bigger than the
 * predicted leftover, the shoulder-sphere model overstated reach at
 * that height. Running-mean residual is subtracted from later predictions.
 */
export function noteReachOutcome(cal, sample = {}) {
  if (!cal) return null;
  const row = {
    targetY: sample.targetY, shoulderY: sample.shoulderY,
    predictedReach: sample.predictedReach, predictedShort: sample.predictedShort,
    gap: sample.gap, handGap: sample.handGap, contacted: !!sample.contacted,
    band: reachHeightBand(sample.targetY),
  };
  cal.log.push(row);
  const slop = Number.isFinite(sample.slop) ? sample.slop : (GRASP_SLOP_M + HAND_WIDTH_M);
  if (row.contacted) return row;
  if (!Number.isFinite(row.handGap) || row.handGap <= slop) return row;
  const predR = Number(row.predictedReach);
  const d = Number(row.gap);
  const g = row.handGap;
  let over = 0;
  if (Number.isFinite(predR) && Number.isFinite(d)) {
    /* Achieved reach is how far the hand actually got toward the surface.
     * Residual must eat the model's surplus, or the same pose still claims
     * shortfall 0.00 after a 0.22 m hand miss. */
    over = predR - (d - g);
  } else {
    const pred = Number.isFinite(row.predictedShort) ? Math.max(0, row.predictedShort) : 0;
    over = g - pred;
  }
  if (!(over > 0)) return row;
  const rec = cal.byBand[row.band] || { n: 0, residual: 0 };
  rec.n += 1;
  rec.residual += (over - rec.residual) / rec.n;
  cal.byBand[row.band] = rec;
  return row;
}

export function calibratedReachResidual(cal, targetY) {
  const rec = cal && cal.byBand && cal.byBand[reachHeightBand(targetY)];
  return rec && rec.n > 0 && Number.isFinite(rec.residual) ? rec.residual : 0;
}

export function trunkCollisionAdapt(input = {}) {

  const limb = input.limb || "trunk";
  if (limb !== "trunk") return { action: "none", abort: false };
  const lean = Number.isFinite(input.leanAmount) ? input.leanAmount : 0;
  if (input.triedKneel) {
    if (lean > 0.35) return { action: "reduce-lean", leanAmount: Math.min(0.35, lean * 0.5), abort: false };
    return { action: "none", abort: false };
  }
  if (input.reaching || input.onSurface) {
    return { action: "kneel", leanAmount: Math.min(0.35, lean), abort: false };
  }
  if (lean > 0.35) return { action: "reduce-lean", leanAmount: 0.35, abort: false };
  return { action: "none", abort: false };
}

export function canTouchNearSurface(loco, known, opts = {}) {
  const info = reachShortFromPose(loco, known, opts);
  return !!(info && info.shortBy <= 0);
}

/** True only when the 3D gap after posture is within the arm.
 *  A blocked or furniture-edge stand is not "already close" if she still
 *  cannot reach. No-y last-known places fall back to horizontal reach. */
export function isAlreadyClose(loco, known, opts = {}) {
  if (!loco || !known || !Number.isFinite(known.x) || !Number.isFinite(known.z)) return false;
  const o = Object.assign({ loco }, opts || {});
  if (Number.isFinite(known.y)) return canReachFromStance(loco, known, o);
  const b = bearingFromPositions(loco, known);
  return !!(b && b.dist < alreadyCloseM(known, o));
}

/**
 * World-space shoulder-to-fingertip length from live bone positions.
 * Starts at the upper-arm / glenohumeral origin (rig leftArm / VRM
 * leftUpperArm), not the clavicle (leftShoulder): the 3D gap is measured
 * from that same point. Segment lengths are summed so a bent elbow or a
 * curled finger does not shorten the chain. getWorldPos must return world
 * metres (scene / armature scale already applied).
 */
export function measureArmReach(getWorldPos) {
  if (typeof getWorldPos !== "function") return null;
  const sides = {
    left: {
      shoulder: ["leftArm", "leftUpperArm"],
      clavicle: ["leftShoulder"],
      elbow: ["leftForeArm", "leftLowerArm"],
      wrist: ["leftHand"],
      fingers: [
        ["leftIndexProximal", "leftIndexIntermediate", "leftIndexDistal"],
        ["leftMiddleProximal", "leftMiddleIntermediate", "leftMiddleDistal"],
        ["leftIndexDistal"],
        ["leftMiddleDistal"],
      ],
    },
    right: {
      shoulder: ["rightArm", "rightUpperArm"],
      clavicle: ["rightShoulder"],
      elbow: ["rightForeArm", "rightLowerArm"],
      wrist: ["rightHand"],
      fingers: [
        ["rightIndexProximal", "rightIndexIntermediate", "rightIndexDistal"],
        ["rightMiddleProximal", "rightMiddleIntermediate", "rightMiddleDistal"],
        ["rightIndexDistal"],
        ["rightMiddleDistal"],
      ],
    },
  };
  function pos(names) {
    for (const n of names) {
      try {
        const p = getWorldPos(n);
        if (p && Number.isFinite(p.x) && Number.isFinite(p.y) && Number.isFinite(p.z)) return p;
      } catch (_) {}
    }
    return null;
  }
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z); }
  let best = null;
  for (const side of ["left", "right"]) {
    const names = sides[side];
    const sh = pos(names.shoulder), el = pos(names.elbow), wr = pos(names.wrist);
    if (!sh || !el || !wr) continue;
    const upper = dist(sh, el), lower = dist(el, wr);
    if (!(upper > 0.08 && lower > 0.08) || upper + lower > 1.2) continue;
    let hand = 0;
    for (const chain of names.fingers) {
      let prev = wr, sum = 0, ok = true;
      for (const n of chain) {
        const p = pos([n]);
        if (!p) { ok = false; break; }
        sum += dist(prev, p);
        prev = p;
      }
      if (ok && sum > 0.04 && sum < 0.28) hand = Math.max(hand, sum);
    }
    if (!(hand > 0.04)) hand = DEFAULT_HAND_M;
    const arm = upper + lower + hand;
    if (!best || arm > best.arm) {
      const cl = pos(names.clavicle);
      best = {
        arm, shoulderY: sh.y, side, upper, lower, hand,
        clavicleToShoulder: cl ? dist(cl, sh) : 0,
        from: "world-chain",
      };
    }
  }
  return best;
}

/** Seconds the take/approach walk may run, from the floor-route length. */
export function takeWalkBudgetS(routeM) {
  const m = Number.isFinite(routeM) ? Math.max(0, routeM) : 0;
  return Math.max(8, Math.ceil(m / TAKE_WALK_MPS) + 4);
}

/** A failed take's negative signal: always names the distance shortfall. */
export function takeShortSaid(info = {}) {
  const name = String(info.id || "it").replace(/_/g, " ");
  const shortBy = Number.isFinite(info.shortBy) ? info.shortBy
    : (Number.isFinite(info.gap) && Number.isFinite(info.reach)
      ? Math.max(0, info.gap - info.reach)
      : (Number.isFinite(info.gap) && Number.isFinite(info.arm)
        ? Math.max(0, info.gap - STANCE_K * info.arm)
        : null));
  const bits = [];
  if (info.why) bits.push(String(info.why));
  if (shortBy != null) {
    let s = "shortfall " + shortBy.toFixed(2) + " m past arm reach";
    const extra = [];
    if (Number.isFinite(info.arm)) extra.push("arm " + info.arm.toFixed(2) + " m");
    if (Number.isFinite(info.gap)) extra.push("gap " + info.gap.toFixed(2) + " m");
    if (Number.isFinite(info.horizShort)) extra.push("horizontal shortfall " + info.horizShort.toFixed(2) + " m");
    if (Number.isFinite(info.vertShort)) extra.push("vertical shortfall " + info.vertShort.toFixed(2) + " m");
    if (extra.length) s += " (" + extra.join(", ") + ")";
    bits.push(s);
  } else if (Number.isFinite(info.dist)) {
    bits.push("still " + info.dist.toFixed(2) + " m from " + name);
  }
  const said = bits.filter(Boolean).join("; ") || ("take short: could not close on " + name);
  const horizShort = Number.isFinite(info.horizShort) ? +info.horizShort.toFixed(3) : null;
  const vertShort = Number.isFinite(info.vertShort) ? +info.vertShort.toFixed(3) : null;
  return { said, shortBy: shortBy != null ? +shortBy.toFixed(3) : null, horizShort, vertShort, negative: true };
}

/** bed_lie_fix (Wren, 1 Dec 2026). Is a walk still pending for this intent, so a seated or lying body must stand?
 * A furniture use (sit, lie, sleep, use) has its own walk only while its phase is "walk" or "turn"; once it reaches
 * "act" the pose is set and "hold" is the use itself. Before this, any intent with verb lie/sit counted as a pending
 * walk for its whole life, so the per-frame stand-to-walk check stood her up the frame after she lay down ("stood up
 * from the bed after 0 s: a walk for lie bed started", 82 times 27 Nov - 1 Dec; no lie held 10 s or more since 27 Nov).
 * Seek verbs and place/drop/put stay pending as before. */
export function seekWalkPending(intended) {
  if (!intended) return false;
  if (isSeekVerb(intended.verb)) return true;
  const v = String(intended.verb || intended.act || "");
  if (intended.use === true && (v === "sit" || v === "lie" || v === "sleep" || v === "use"))
    return intended.phase === "walk" || intended.phase === "turn";
  return v === "place" || v === "drop" || v === "put" || v === "use" || v === "sit" || v === "lie" || v === "sleep";
}

export function isSeekVerb(verb) {
  return SEEK_VERBS.includes(String(verb || ""));
}

/** Yaw/pitch from loco to a known place. Yaw 0 is +Z, matching loco goTo(sin, cos). */
export function bearingFromPositions(loco, known) {
  if (!loco || !known) return null;
  const dx = known.x - loco.x;
  const dz = known.z - loco.z;
  const horiz = Math.hypot(dx, dz);
  if (!Number.isFinite(horiz)) return null;
  const yaw = Math.atan2(dx, dz);
  const dy = (known.y != null && loco.y != null) ? (known.y - loco.y) : 0;
  const pitch = horiz > 1e-6 ? Math.atan2(dy, horiz) : 0;
  return { yaw, pitch, dist: horiz };
}

export function isRaised(known) {
  return !!(known && Number.isFinite(known.y) && known.y >= RAISED_Y_M);
}

/** How close is close enough to stop walking and reach, from real arm reach. */
export function alreadyCloseM(known, opts = {}) {
  const o = Object.assign({}, opts);
  return reachHorizM(known, o) + 0.05;
}

function _isWalkable(x, z, opts) {
  if (typeof opts.walkable !== "function") return true;
  try { return !!opts.walkable(x, z); } catch (_) { return true; }
}

function _ringStands(known, r, n) {
  const pts = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    pts.push({ x: known.x + r * Math.sin(a), z: known.z + r * Math.cos(a) });
  }
  return pts;
}

/**
 * Nearest walkable stand around a thing, at arm-and-lean range if the floor
 * allows, otherwise the closest free floor (a furniture edge). Returns null
 * when she is already as close as the floor and her reach allow.
 */

function _standExcluded(p, list) {
  if (!p || !list || !list.length) return false;
  for (const e of list) {
    if (!e || !Number.isFinite(e.x) || !Number.isFinite(e.z)) continue;
    const r = Number.isFinite(e.r) ? e.r : 0.15;
    if (Math.hypot(p.x - e.x, p.z - e.z) < r) return true;
  }
  return false;
}

export function nearestReachStand(loco, known, opts = {}) {
  const o = Object.assign({ loco }, opts || {});
  const b = bearingFromPositions(loco, known);
  if (!b) return null;
  const stand = reachHorizM(known, o);
  const close = alreadyCloseM(known, o);
  const hereOk = _isWalkable(loco.x, loco.z, o);
  if (hereOk && isAlreadyClose(loco, known, o)) return null;

  const cands = [];
  if (b.dist > 1e-3) {
    const stop = Math.max(0, b.dist - stand);
    const d = Math.max(1e-3, b.dist);
    cands.push({ x: loco.x + ((known.x - loco.x) / d) * stop, z: loco.z + ((known.z - loco.z) / d) * stop });
  }
  const radii = [stand, stand + 0.10, stand + 0.20, stand + 0.35, stand + 0.50, 0.55, 0.70, 0.90, 1.10];
  const seenR = new Set();
  for (const r of radii) {
    const rr = Math.round(r * 100) / 100;
    if (!(rr > 0.05) || rr > 1.25 || seenR.has(rr)) continue;
    seenR.add(rr);
    cands.push.apply(cands, _ringStands(known, rr, 12));
  }
  if (typeof o.clamp === "function") {
    try {
      const c = o.clamp(known.x, known.z);
      if (c && Number.isFinite(c.x) && Number.isFinite(c.z)) cands.push({ x: c.x, z: c.z });
    } catch (_) {}
  }

  const usable = cands.filter((p) => Number.isFinite(p.x) && Number.isFinite(p.z) && _isWalkable(p.x, p.z, o) && !_standExcluded(p, o.excludeStands));
  if (!usable.length) {
    /* No mapped stand: keep the radial stop when the floor is unknown. */
    if (typeof o.walkable !== "function" && typeof o.clamp !== "function") {
      if (b.dist < close) return null;
      const stop = Math.max(0, b.dist - stand);
      const d = Math.max(1e-3, b.dist);
      return { x: loco.x + ((known.x - loco.x) / d) * stop, z: loco.z + ((known.z - loco.z) / d) * stop, dist: b.dist, stand };
    }
    /* Every candidate is blocked and she cannot get closer: act from here. */
    return null;
  }
  usable.sort((a, c) => {
    const da = Math.hypot(a.x - known.x, a.z - known.z);
    const dc = Math.hypot(c.x - known.x, c.z - known.z);
    if (Math.abs(da - dc) > 0.04) return da - dc;
    return Math.hypot(a.x - loco.x, a.z - loco.z) - Math.hypot(c.x - loco.x, c.z - loco.z);
  });
  const best = usable[0];
  const bestToT = Math.hypot(best.x - known.x, best.z - known.z);
  if (hereOk && isAlreadyClose(loco, known, o)) return null;
  /* A closer legal stand: walk there. If she is already at the closest
   * walkable point but still cannot reach, do not call that already close;
   * return the geometric arm-reach stand so she keeps closing the gap. */
  if (!(hereOk && b.dist <= bestToT + 0.03)) {
    return { x: best.x, z: best.z, dist: b.dist, stand: bestToT };
  }
  /* Already at the closest walkable stand. For a floor thing, a conservative
   * clamp must not freeze her 1 m away: offer the geometric arm-reach stand.
   * Raised furniture keeps the free edge (do not walk onto the table). */
  if (isAlreadyClose(loco, known, o)) return null;
  if (isRaised(known)) return null;
  const stop = Math.max(0, b.dist - stand);
  const d = Math.max(1e-3, b.dist);
  const geo = {
    x: loco.x + ((known.x - loco.x) / d) * stop,
    z: loco.z + ((known.z - loco.z) / d) * stop,
    dist: b.dist,
    stand,
  };
  if (_standExcluded(geo, o.excludeStands)) {
    const other = usable.find((p) => Math.hypot(p.x - loco.x, p.z - loco.z) > 0.12);
    if (!other) return null;
    return { x: other.x, z: other.z, dist: b.dist, stand: Math.hypot(other.x - known.x, other.z - known.z) };
  }
  return geo;
}

export function walkStop(loco, known, short, opts = {}) {
  const b = bearingFromPositions(loco, known);
  if (!b) return null;
  const o = Object.assign({ loco }, opts || {});
  if (typeof o.walkable === "function" || typeof o.clamp === "function") {
    return nearestReachStand(loco, known, o);
  }
  if (isAlreadyClose(loco, known, o)) return null;
  const stand = (Number.isFinite(short) && short !== WALK_SHORT_M)
    ? short
    : reachHorizM(known, o);
  const stop = Math.max(0, b.dist - stand);
  const dx = known.x - loco.x, dz = known.z - loco.z;
  const d = Math.max(1e-3, Math.hypot(dx, dz));
  return { x: loco.x + (dx / d) * stop, z: loco.z + (dz / d) * stop, dist: b.dist, stand };
}

/** A goTo that clamps back to her current stand is not a walk. */
export const WALK_MOVE_M = 0.08;
/** Unheld poses at or below this height are floor things (a desk palette is not). */
export const FLOOR_OBJECT_Y_M = 0.20;
/** Clearance kept around a solid furniture footprint when tightening floor rects. */
export const FURNITURE_STAND_CLEAR_M = 0.18;
export const CRYSTAL_RADIUS_M = 0.11;
export const ROOM_M = 6;

/**
 * After the floor clamp, would this walkTo actually move her?
 * A geometric stand inside a furniture hole that snaps back to her
 * current spot is not a walk (the 1.00 m bed-edge stall).
 */
export function effectiveWalkTo(loco, walkTo, opts = {}) {
  if (!loco || !walkTo || !Number.isFinite(walkTo.x) || !Number.isFinite(walkTo.z)) return null;
  if (!Number.isFinite(loco.x) || !Number.isFinite(loco.z)) return null;
  let dest = { x: walkTo.x, z: walkTo.z };
  if (typeof opts.clamp === "function") {
    try {
      const c = opts.clamp(dest.x, dest.z);
      if (c && Number.isFinite(c.x) && Number.isFinite(c.z)) dest = { x: c.x, z: c.z };
    } catch (_) {}
  }
  if (typeof opts.walkable === "function") {
    try { if (!opts.walkable(dest.x, dest.z)) return null; } catch (_) {}
  }
  const move = Math.hypot(dest.x - loco.x, dest.z - loco.z);
  const minMove = opts.minMove != null ? opts.minMove : WALK_MOVE_M;
  if (!(move >= minMove)) return null;
  return Object.assign({}, walkTo, { x: dest.x, z: dest.z, move });
}

export function walkWouldMove(loco, walkTo, opts = {}) {
  return !!effectiveWalkTo(loco, walkTo, opts);
}

/**
 * An unheld floor-height pose that sits in a no-stand hole (under the
 * bed, inside a nav keep-out) is moved onto the nearest standable floor.
 * Raised things (a palette on the desk) are left alone.
 */
export function snapFloorToStandable(pose, opts = {}) {
  const q = _xyz(pose);
  if (!q) return null;
  const yMax = opts.floorYMax != null ? opts.floorYMax : FLOOR_OBJECT_Y_M;
  if (q.y > yMax) return [q.x, q.y, q.z];
  if (typeof opts.clamp !== "function") return [q.x, q.y, q.z];
  let c;
  try { c = opts.clamp(q.x, q.z); } catch (_) { c = null; }
  if (!c || !Number.isFinite(c.x) || !Number.isFinite(c.z)) return [q.x, q.y, q.z];
  if (Math.hypot(c.x - q.x, c.z - q.z) <= WALK_MOVE_M) return [q.x, q.y, q.z];
  const y = opts.floorY != null ? opts.floorY : FLOOR_Y_M;
  return [+c.x.toFixed(3), y, +c.z.toFixed(3)];
}

/**
 * Literal ROOM=6 bedroom floor used by the live vessel: three walkable
 * rectangles plus furniture keep-out circles. Crystals and the ball are
 * not obstacles. legacy:true is the ubturnlook29 union (north strip at
 * z=2.2) that left a 1.00 m hole around a bed-center floor pose.
 */
export function liveBedroomGround(opts = {}) {
  const ROOM = opts.room != null ? opts.room : ROOM_M;
  const half = ROOM / 2;
  const legacy = opts.legacy === true;
  const rects = legacy ? [
    { x0: -(half - 0.35), x1: half - 0.6, z0: -(half - 0.35), z1: 0.05 },
    { x0: -0.5, x1: 1.62, z0: -0.4, z1: half - 0.35 },
    { x0: -(half - 0.35), x1: -0.5, z0: 2.2, z1: half - 0.35 },
  ] : [
    { x0: -(half - 0.35), x1: half - 0.6, z0: -(half - 0.35), z1: 0.27 },
    { x0: -0.63, x1: 1.62, z0: -0.4, z1: half - 0.35 },
    { x0: -(half - 0.35), x1: -0.63, z0: 2.13, z1: half - 0.35 },
  ];
  const bedX = -ROOM / 2 + 0.09 + 2.05 / 2 + 0.05;
  const bedZ = 1.2;
  const obstacles = [
    { x: bedX - 0.775, z: bedZ - 1.1, r: 0.42 },
    { x: bedX - 0.775, z: bedZ + 1.1, r: 0.42 },
    { x: 1.15, z: 0.75, r: 0.32 },
    { x: ROOM / 2 - 0.4, z: 2.4, r: 0.75 },
  ];
  function region(x, z) {
    for (const r of rects) if (x >= r.x0 && x <= r.x1 && z >= r.z0 && z <= r.z1) return "room";
    return null;
  }
  function standable(p) {
    return !!region(p.x, p.z) && obstacles.every((o) => Math.hypot(p.x - o.x, p.z - o.z) >= o.r);
  }
  function clamp(x, z) {
    let best = { x, z }, bd = Infinity, found = false;
    for (const r of rects) {
      const q = {
        x: Math.max(r.x0 + 0.06, Math.min(r.x1 - 0.06, x)),
        z: Math.max(r.z0 + 0.06, Math.min(r.z1 - 0.06, z)),
      };
      for (let k = 0; k < 3; k++) {
        let moved = false;
        for (const o of obstacles) {
          const dx = q.x - o.x, dz = q.z - o.z, d = Math.hypot(dx, dz);
          if (d >= o.r) continue;
          const nx = d > 1e-6 ? dx / d : 1, nz = d > 1e-6 ? dz / d : 0;
          q.x = o.x + nx * (o.r + 0.05); q.z = o.z + nz * (o.r + 0.05); moved = true;
        }
        if (!moved) break;
      }
      const d = Math.hypot(q.x - x, q.z - z);
      if (standable(q) && d < bd) { bd = d; best = q; found = true; }
    }
    return found ? best : { x, z };
  }
  return {
    rects, obstacles, bedX, bedZ,
    region, standable, clamp,
    walkable: (x, z) => standable({ x, z }),
  };
}

function _distTxt(b) {
  return b && Number.isFinite(b.dist) ? b.dist.toFixed(2) + " m" : "last-known place";
}

function _walkOrStuckReceipt(id, walkTo, already, b, closer) {
  if (walkTo) return { event: "approach", step: "walk", text: "walking toward " + id + " from its last-known place" };
  if (already) return { event: "approach", step: "close", text: "already close to " + id + " at its last-known place; looking toward it" };
  if (closer && (closer.action === "mount" || closer.kind === "mount")) {
    const mid = (closer.mount && (closer.mount.id || closer.mount)) || "the surface";
    return { event: "approach", step: "mount", text: "climbing onto " + mid + " to reach " + id };
  }
  if (closer && (closer.kind === "surface" || closer.action === "scoot" || closer.action === "kneel" || closer.action === "crawl" || closer.action === "lean")) {
    return { event: "approach", step: "surface", text: (closer.said || ("moving across the surface to reach " + id)) };
  }
  return { event: "approach", step: "stuck", text: "no closer walkable stand for " + id + "; still " + _distTxt(b) + " away" };
}

function _bearingAndWalk(loco, known, opts) {
  const b = known ? bearingFromPositions(loco || { x: 0, z: 0 }, known) : null;
  let walkTo = known ? walkStop(loco || { x: 0, z: 0 }, known, undefined, opts || {}) : null;
  if (walkTo) walkTo = effectiveWalkTo(loco || { x: 0, z: 0 }, walkTo, opts || {}) || null;
  const closer = known ? closerStandIncludingMount(loco || { x: 0, z: 0 }, known, opts || {}) : null;
  return { b, walkTo, closer };
}

function _lookDepthReceipts(id, hasKnown, b, walkTo, already, closer) {
  const distTxt = _distTxt(b);
  const receipts = [
    { event: "look", step: "scan", text: "turning toward " + id + " to get its distance" + (hasKnown ? " (known in the room, " + distTxt + ")" : "") },
    { event: "look", step: "re-look", text: "re-look toward " + id + " so it has a depth" },
  ];
  if (hasKnown) receipts.push(_walkOrStuckReceipt(id, walkTo, !!already, b, closer));
  return receipts;
}

/**
 * @param {{ inSight: boolean, knownPos: {x,y?,z}|null, locoPos: {x,y?,z}, id: string, verb?: string }} input
 * @returns {{ kind: "seen"|"scan-and-walk"|"unseen", bearingYaw?: number, bearingPitch?: number, dist?: number, walkTo?: object|null, receipts: Array<{event:string,step:string,text:string}> }}
 */
export function planUnseenApproach(input = {}) {
  const id = String(input.id || "it");
  if (input.inSight) return { kind: "seen", receipts: [] };
  const known = input.knownPos;
  const loco = input.locoPos;
  const hasKnown = !!(known && typeof known.x === "number" && typeof known.z === "number");
  if (!hasKnown) {
    return {
      kind: "unseen",
      receipts: [{
        event: "look",
        step: "unseen",
        text: id + " is not in view and has no known place in the room; nothing moved",
      }],
    };
  }
  const { b, walkTo, closer } = _bearingAndWalk(loco, known, input);
  const distTxt = _distTxt(b);
  const receipts = [
    { event: "look", step: "scan", text: "turning toward " + id + " (known in the room, " + distTxt + ", not in view)" },
    { event: "look", step: "re-look", text: "re-look toward " + id + " at its last-known place" },
  ];
  const already = isAlreadyClose(loco || { x: 0, z: 0 }, known, input);
  receipts.push(_walkOrStuckReceipt(id, walkTo, already, b, closer));
  if (!walkTo && !already && closer && (closer.action === "mount" || closer.kind === "mount" || closer.kind === "surface")) {
    return {
      kind: "mount-or-surface",
      action: closer.action,
      bearingYaw: b ? b.yaw : 0,
      bearingPitch: b ? b.pitch : 0,
      dist: b ? b.dist : null,
      walkTo: closer.stand || null,
      closer,
      receipts,
    };
  }
  return {
    kind: walkTo ? "scan-and-walk" : (already ? "scan-and-walk" : "no-progress"),
    bearingYaw: b ? b.yaw : 0,
    bearingPitch: b ? b.pitch : 0,
    dist: b ? b.dist : null,
    walkTo,
    receipts,
  };
}

/**
 * Plan the first move for a seek verb (approach / take / hand_contact).
 * inSight with depth still walks into arm reach when she is not already
 * close (kind "walk-to-reach"); already within reach stays "seen".
 * inSight without depth looks and, if a
 * known place exists, may walk while re-looking — it does not fail as
 * no-depth on the first frame. Not in sight uses planUnseenApproach.
 *
 * hasDepth defaults to true when inSight is true, so existing
 * planUnseenApproach callers keep the same "seen" result.
 *
 * @param {{ inSight: boolean, hasDepth?: boolean, knownPos: {x,y?,z}|null, locoPos: {x,y?,z}, id: string, verb?: string }} input
 */
export function planSeek(input = {}) {
  const id = String(input.id || "it");
  const inSight = !!input.inSight;
  const hasDepth = input.hasDepth !== false && input.hasDepth !== 0;
  const known = input.knownPos;
  const hasKnown = !!(known && typeof known.x === "number" && typeof known.z === "number");

  if (inSight && (input.hasDepth == null ? true : hasDepth)) {
    const { b, walkTo } = _bearingAndWalk(input.locoPos, hasKnown ? known : null, input);
    if (walkTo) {
      return {
        kind: "walk-to-reach",
        bearingYaw: b ? b.yaw : 0,
        bearingPitch: b ? b.pitch : 0,
        dist: b ? b.dist : null,
        walkTo,
        receipts: [
          { event: "approach", step: "walk", text: "walking into reach of " + id },
        ],
      };
    }
    if (hasKnown && isAlreadyClose(input.locoPos || { x: 0, z: 0 }, known, input)) {
      return { kind: "seen", receipts: [] };
    }
    if (hasKnown) {
      const closer = closerStandIncludingMount(input.locoPos || { x: 0, z: 0 }, known, input);
      if (closer && (closer.action === "mount" || closer.kind === "mount" || closer.kind === "surface")) {
        return {
          kind: "mount-or-surface",
          action: closer.action,
          bearingYaw: b ? b.yaw : 0,
          bearingPitch: b ? b.pitch : 0,
          dist: b ? b.dist : null,
          walkTo: closer.stand || null,
          closer,
          receipts: [_walkOrStuckReceipt(id, null, false, b, closer)],
        };
      }
      return {
        kind: "no-progress",
        bearingYaw: b ? b.yaw : 0,
        bearingPitch: b ? b.pitch : 0,
        dist: b ? b.dist : null,
        walkTo: null,
        receipts: [_walkOrStuckReceipt(id, null, false, b, closer)],
      };
    }
    return { kind: "seen", receipts: [] };
  }
  if (inSight && input.hasDepth === false) {
    const { b, walkTo, closer } = _bearingAndWalk(input.locoPos, hasKnown ? known : null, input);
    const already = hasKnown && isAlreadyClose(input.locoPos || { x: 0, z: 0 }, known, input);
    if (!walkTo && !already && closer && (closer.action === "mount" || closer.kind === "mount" || closer.kind === "surface")) {
      return {
        kind: "mount-or-surface",
        action: closer.action,
        bearingYaw: b ? b.yaw : 0,
        bearingPitch: b ? b.pitch : 0,
        dist: b ? b.dist : null,
        walkTo: closer.stand || null,
        closer,
        receipts: _lookDepthReceipts(id, hasKnown, b, walkTo, already, closer),
      };
    }
    return {
      kind: "look-depth",
      bearingYaw: b ? b.yaw : 0,
      bearingPitch: b ? b.pitch : 0,
      dist: b ? b.dist : null,
      walkTo,
      closer,
      receipts: _lookDepthReceipts(id, hasKnown, b, walkTo, already, closer),
    };
  }
  return planUnseenApproach(input);
}

/**
 * What to do on later ticks of a seek intent.
 * @returns {{ action: "proceed"|"walk-on"|"re-look"|"re-acquire"|"lost", bearingYaw?: number, bearingPitch?: number, walkTo?: object|null, receipts: Array, said?: string }}
 * Already close at a known place proceeds even without optical depth, so a
 * take can reach from that place instead of timing out as no-depth.
 */
export function keepSeeking(input = {}) {
  const id = String(input.id || "it");
  const inSight = !!input.inSight;
  const hasDepth = input.hasDepth === true;
  const known = input.knownPos;
  const loco = input.locoPos;
  const hasKnown = !!(known && typeof known.x === "number" && typeof known.z === "number");

  // In sight with depth but no place yet: the page aims from the live mesh.
  if (inSight && hasDepth && !hasKnown) return { action: "proceed", receipts: [] };

  // Never proceed just because the thing is in sight with depth. That left
  // a take reaching from 0.60 m away. Walk into arm-and-lean reach first.
  // Act from here only when the 3D gap after posture is within the arm —
  // a furniture edge with no closer stand is not "already close" if she
  // still cannot reach.
  const closeOpts = Object.assign({}, input);
  if (hasKnown && isAlreadyClose(loco || { x: 0, z: 0 }, known, closeOpts)) {
    return { action: "proceed", receipts: [] };
  }

  if (inSight && hasDepth && hasKnown) {
    const { b, walkTo } = _bearingAndWalk(loco, known, closeOpts);
    if (walkTo) {
      return {
        action: "walk-on",
        bearingYaw: b ? b.yaw : 0,
        bearingPitch: b ? b.pitch : 0,
        walkTo,
        receipts: [{ event: "approach", step: "walk", text: "walking into reach of " + id }],
      };
    }
    return {
      action: "no-progress",
      bearingYaw: b ? b.yaw : 0,
      bearingPitch: b ? b.pitch : 0,
      walkTo: null,
      dist: b ? b.dist : null,
      receipts: [_walkOrStuckReceipt(id, null, false, b)],
    };
  }

  if (inSight && !hasDepth) {
    const plan = planSeek(Object.assign({}, input, { inSight: true, hasDepth: false, knownPos: known, locoPos: loco, id, verb: input.verb }));
    return {
      action: "re-look",
      bearingYaw: plan.bearingYaw,
      bearingPitch: plan.bearingPitch,
      walkTo: plan.walkTo,
      receipts: plan.receipts,
    };
  }

  if (!inSight && hasKnown) {
    const plan = planUnseenApproach(Object.assign({}, input, { inSight: false, knownPos: known, locoPos: loco, id, verb: input.verb }));
    const already = isAlreadyClose(loco || { x: 0, z: 0 }, known, closeOpts);
    const stuck = !plan.walkTo && !already;
    return {
      action: stuck ? "no-progress" : "re-acquire",
      bearingYaw: plan.bearingYaw,
      bearingPitch: plan.bearingPitch,
      walkTo: plan.walkTo,
      dist: plan.dist,
      receipts: [
        { event: "look", step: "re-acquire", text: id + " went out of view; re-looking toward its last-known place" },
        { event: "look", step: "re-look", text: "re-look toward " + id + " at its last-known place" },
        _walkOrStuckReceipt(id, plan.walkTo, already, { dist: plan.dist }),
      ],
    };
  }

  return {
    action: "lost",
    receipts: [{
      event: "look",
      step: "lost",
      text: id + " went out of view and has no known place in the room",
    }],
    said: "sight: went out of view",
  };
}

/**
 * When the look-depth budget ends: a known place is enough to act, on
 * every seek path (approach, take, hand_contact). no-depth / unseen /
 * lost only when there is no known place left.
 */
export function seekAfterLookBudget(input = {}) {
  const inSight = !!input.inSight;
  const known = input.knownPos;
  const loco = input.locoPos || { x: 0, z: 0 };
  const hasKnown = !!(known && typeof known.x === "number" && typeof known.z === "number");
  const verb = String(input.verb || "");
  if (hasKnown) {
    if (isAlreadyClose(loco, known, input)) return { action: "act-here", receipts: [] };
    const raw = walkStop(loco, known, undefined, input);
    const walkTo = raw ? effectiveWalkTo(loco, raw, input) : null;
    if (walkTo) return { action: "walk-on", walkTo, receipts: [] };
    /* A geometric stand that the floor clamp would send back to her
     * current spot is not a walk, and not already close: report stuck. */
    const b = bearingFromPositions(loco, known);
    return {
      action: "no-progress",
      walkTo: null,
      dist: b ? b.dist : null,
      receipts: [_walkOrStuckReceipt(String(input.id || "it"), null, false, b)],
    };
  }
  const outcome = inSight ? "no-depth" : (verb === "approach" ? "unseen" : "lost");
  return { action: "fail", outcome, receipts: [] };
}

/** Hold / pose consistency on wake and live (ubturnlook28). */
export const HOLD_Y_MIN_M = 0;
export const HOLD_Y_MAX_M = 2.4;
export const HOLD_NEAR_HAND_M = 0.8;
export const HOLD_NEAR_BODY_M = 1.25;
export const MAP_RADIUS_M = 18;
export const FLOOR_Y_M = 0.05;
export const HOLD_LOCAL_OFFSET = Object.freeze({ x: 0.04, y: -0.03, z: 0.06 });

function _xyz(p) {
  if (!p) return null;
  if (Array.isArray(p) && p.length >= 3) {
    const x = +p[0], y = +p[1], z = +p[2];
    return Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z) ? { x, y, z } : null;
  }
  const x = +p.x, y = +p.y, z = +p.z;
  return Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z) ? { x, y, z } : null;
}

export function poseOffMap(p, opts = {}) {
  const q = _xyz(p);
  if (!q) return true;
  const yMin = opts.yMin != null ? opts.yMin : -0.05;
  const yMax = opts.yMax != null ? opts.yMax : 2.5;
  if (q.y < yMin || q.y > yMax) return true;
  const radius = opts.mapRadius != null ? opts.mapRadius : MAP_RADIUS_M;
  if (Math.hypot(q.x, q.z) > radius) return true;
  if (typeof opts.contains === "function" && !opts.contains(q.x, q.z)) return true;
  return false;
}

export function handIsVerified(hand, body, opts = {}) {
  const h = _xyz(hand);
  if (!h) return false;
  if (h.y < HOLD_Y_MIN_M + 0.15 || h.y > HOLD_Y_MAX_M) return false;
  if (poseOffMap(h, opts)) return false;
  const b = body && (body.x != null || body.z != null || Array.isArray(body))
    ? { x: body.x != null ? +body.x : +body[0], z: body.z != null ? +body.z : +body[body.length > 2 ? 2 : 1] }
    : null;
  if (b && Number.isFinite(b.x) && Number.isFinite(b.z)) {
    if (Math.hypot(h.x - b.x, h.z - b.z) > HOLD_NEAR_BODY_M) return false;
  }
  return true;
}

export function floorPoseNear(body, ahead = 0.3, yaw = 0, opts = {}) {
  const x0 = body ? (body.x != null ? +body.x : +body[0]) : 0;
  const z0 = body ? (body.z != null ? +body.z : +body[body.length > 2 ? 2 : 1]) : 0;
  const x = (Number.isFinite(x0) ? x0 : 0) + Math.sin(yaw || 0) * ahead;
  const z = (Number.isFinite(z0) ? z0 : 0) + Math.cos(yaw || 0) * ahead;
  const pose = [+x.toFixed(3), FLOOR_Y_M, +z.toFixed(3)];
  if (opts && typeof opts.clamp === "function") {
    const s = snapFloorToStandable(pose, opts);
    if (s) return s;
  }
  return pose;
}

/**
 * One source of truth for a held thing after the body is placed.
 * Reattach only when the live hand is with the body at a sensible height.
 * Otherwise drop at a floor pose near her. Never keep an off-map / mid-air pose.
 */
export function wakeHoldPlan(input = {}) {
  const heldId = input.heldId || input.held || null;
  const pose = _xyz(input.pose);
  const body = input.body || null;
  const hand = _xyz(input.hand);
  const liveAttached = input.liveAttached === true;
  const yaw = input.yaw || 0;
  if (!heldId) {
    if (pose && poseOffMap(pose)) {
      return { action: "clamp", heldId: null, pose: floorPoseNear(body, 0.3, yaw), why: "unheld pose off-map" };
    }
    return { action: "none", heldId: null, why: "nothing held" };
  }
  const verified = handIsVerified(hand, body);
  if (liveAttached && pose && verified) {
    const gap = Math.hypot(pose.x - hand.x, pose.y - hand.y, pose.z - hand.z);
    if (gap <= HOLD_NEAR_HAND_M && !poseOffMap(pose)) {
      return { action: "ok", heldId, why: "hold agrees with the live hand" };
    }
  }
  if (verified) {
    return {
      action: "reattach",
      heldId,
      localOffset: { ...HOLD_LOCAL_OFFSET },
      why: liveAttached ? "held pose drifted from the hand" : "live hand verified after the body was placed",
    };
  }
  return {
    action: "drop",
    heldId: null,
    releasedId: heldId,
    pose: floorPoseNear(body, 0.3, yaw),
    said: "dropped the " + String(heldId).replace(/_/g, " ") + " (hold could not be verified on wake)",
    why: "hand not verified or pose off-map; release at the floor near her",
  };
}

/** Seconds a live session used to wait on an unverified hand before release.
 *  Kept as a lower bound for *far-hand* evidence; a missing or lagging pose
 *  no longer releases when this elapses. */
export const HOLD_RECHECK_S = 3;
/** A live hold is never dropped on the first failed check. */
export const HOLD_RECHECK_MIN_CHECKS = 2;
/** A fresh take receipt verifies the hold for this many seconds. */
export const FRESH_TAKE_VERIFY_S = 8;
/** Consecutive fresh observes of a verified hand far from the object. */
export const HOLD_FAR_CHECKS = 3;
/** Gap at which a verified hand is positively far from the held object. */
export const HOLD_FAR_HAND_M = 1.5;
/** Minimum elapsed seconds of far-hand evidence before a live release. */
export const HOLD_FAR_S = 2;
/** Grace after stand-up / sit / lie starts: the hold follows the hand bone. */
export const HOLD_TRANSITION_GRACE_S = 8;

/** True during a posture change or locomotion, when hand or object poses may lag. */
export function holdInTransition(input = {}) {
  if (input.transitioning) return true;
  if (input.standingUp || input.sittingDown || input.postureChanging) return true;
  if (input.walking || input.locomoting || input.hasTarget) return true;
  if ((Number(input.speed) || 0) > 0.05) return true;
  const blend = Number(input.poseBlend);
  if (Number.isFinite(blend) && blend < 0.95 && (input.poseId || input.postureChanging !== false)) return true;
  return false;
}

/**
 * Live-session hold plan. The wake drop (wakeHoldPlan action "drop") runs
 * only on a real wake. During a session: a fresh take receipt verifies the
 * hold; a posture or walk keeps the object on the hand bone; a missing or
 * lagging pose re-checks and extends the window. Release only after
 * holdShouldRelease() sees positive far-hand evidence, not because the
 * hand was unverified for a few seconds (17:18:48: a sleep-bed stand-up
 * dropped a verified hold after the 3 s window).
 */
export function liveHoldPlan(input = {}) {
  const heldId = input.heldId || input.held || null;
  if (!heldId) return { action: "none", heldId: null, why: "nothing held" };
  if (input.freshTake) {
    return { action: "ok", heldId, why: "a fresh take receipt verifies the hold", cause: "fresh" };
  }
  const pose = _xyz(input.pose);
  const body = input.body || null;
  const hand = _xyz(input.hand);
  const liveAttached = input.liveAttached === true;
  const verified = handIsVerified(hand, body);
  const transitioning = holdInTransition(input);
  if (transitioning) {
    if (hand) {
      return {
        action: "reattach",
        heldId,
        localOffset: { ...HOLD_LOCAL_OFFSET },
        why: "posture or walk: the hold follows the hand bone",
        cause: "transition",
      };
    }
    return {
      action: "recheck",
      heldId,
      why: "hand pose missing during a posture or walk; extend the recheck, do not release",
      cause: "lag",
    };
  }
  if (liveAttached && pose && verified) {
    const gap = Math.hypot(pose.x - hand.x, pose.y - hand.y, pose.z - hand.z);
    if (gap <= HOLD_NEAR_HAND_M && !poseOffMap(pose)) {
      return { action: "ok", heldId, why: "hold agrees with the live hand", cause: "ok" };
    }
    if (gap > HOLD_FAR_HAND_M && !poseOffMap(pose)) {
      return {
        action: "recheck",
        heldId,
        why: "verified hand is far from the object",
        cause: "far",
        gap,
      };
    }
  }
  if (!verified || !pose) {
    return {
      action: "recheck",
      heldId,
      why: !pose
        ? "held pose missing or lagging; extend the recheck, do not release"
        : "hand not yet verified; extend the recheck, do not release",
      cause: "lag",
    };
  }
  if (verified) {
    const gap = pose ? Math.hypot(pose.x - hand.x, pose.y - hand.y, pose.z - hand.z) : null;
    if (gap != null && gap > HOLD_FAR_HAND_M && !poseOffMap(pose)) {
      return {
        action: "recheck",
        heldId,
        why: "verified hand is far from the object",
        cause: "far",
        gap,
      };
    }
    return {
      action: "reattach",
      heldId,
      localOffset: { ...HOLD_LOCAL_OFFSET },
      why: "live hand verified; reattach the held mesh",
      cause: "drift",
    };
  }
  return {
    action: "recheck",
    heldId,
    why: "hand not yet verified; extend the recheck, do not release",
    cause: "lag",
  };
}

/** True only on positive far-hand evidence over several fresh observes.
 *  A missing, lagging, or unverified pose, or a posture/walk transition,
 *  extends the window and must not release. */
export function holdShouldRelease(state, nowS, opts = {}) {
  if (!state || !Number.isFinite(state.startedAtS)) return false;
  if (state.transitioning) return false;
  const cause = state.cause || "";
  if (cause && cause !== "far") return false;
  if (cause !== "far" && !state.farChecks) return false;
  const now = Number.isFinite(nowS) ? nowS : 0;
  const windowS = opts.windowS != null ? opts.windowS : HOLD_FAR_S;
  const minChecks = opts.farChecks != null ? opts.farChecks : (opts.minChecks != null ? opts.minChecks : HOLD_FAR_CHECKS);
  const n = state.farChecks != null ? state.farChecks : 0;
  return n >= minChecks && (now - state.startedAtS) >= windowS;
}

export function liveHoldDropSaid(heldId) {
  return "dropped the " + String(heldId).replace(/_/g, " ") + " (the hold could not be verified)";
}

/** Poses whose body is on the floor or a seat: sit, kneel, lay, sleep. */
export const GROUNDED_POSES = Object.freeze(["sit", "lay", "sleep", "kneel"]);

export function isGroundedPose(poseId) {
  const p = String(poseId || "");
  return GROUNDED_POSES.indexOf(p) >= 0;
}

function _seatedNow(input = {}) {
  return !!(input.seated || input.pinned || input.useHeld || input.padSitting
    || input.grounded || isGroundedPose(input.poseId));
}

function _walkPending(input = {}) {
  return !!(input.walkPending || input.hasMovingTarget || input.seekIntent);
}

/**
 * A walk or take issued while seated must stand up first.
 * Sit/lie state, a missing stand-up, or a posture lock must not keep her
 * parked when there is a dest that would actually move.
 */
export function shouldStandToWalk(input = {}) {
  return _seatedNow(input) && _walkPending(input);
}

/**
 * The per-frame sit/sleep park (goTo self) is for staying put mid-pose.
 * It must not run when a walk is pending — that cancelled every take
 * issued while she was sitting on the floor.
 */
export function shouldParkGroundedLoco(input = {}) {
  if (shouldStandToWalk(input)) return false;
  if (input.queueMoves) return false;
  return !!(input.grounded || isGroundedPose(input.poseId));
}

/**
 * Seated, almost still, with a walk still pending: a no-progress stall
 * that must count toward the walk-stall give-up, just as a standing
 * clamp-to-here stall does.
 */
export function seatedWalkStall(input = {}) {
  const speed = Number(input.speed);
  const still = !Number.isFinite(speed) || speed < 0.04;
  return !!(still && shouldStandToWalk(input));
}

/** Inclusive cap: this many reach attempts on one target in one turn, then stop. */
export const REACH_RETRY_CAP = 4;
/** Shorts within this many metres (and a similar axis split) count as identical. */
export const IDENTICAL_SHORT_EPS_M = 0.12;
/** After this many consistent identical shorts, give up even if the cap remains. */
export const IDENTICAL_SHORT_GIVE_UP = 3;
/** A new turn also starts after this quiet gap once she is idle. */
export const REACH_RETRY_TURN_GAP_S = 120;

export function createReachRetryBook() {
  return { byId: Object.create(null), turnKey: null, lastAt: 0 };
}

/** Start a fresh retry budget when a new turn begins (idle after thinking, or a new turn key). */
export function noteReachRetryTurn(book, info = {}) {
  if (!book) return book;
  const atS = Number.isFinite(info.atS) ? info.atS : 0;
  const cog = String(info.cog || "");
  const prev = String(info.prevCog || "");
  const turnKey = info.turnKey != null ? String(info.turnKey) : null;
  function keepGivenUp(nextKey) {
    const kept = Object.create(null);
    const src = book.byId || Object.create(null);
    for (const id of Object.keys(src)) {
      if (src[id] && src[id].givenUp) kept[id] = src[id];
    }
    book.byId = kept;
    if (nextKey != null) book.turnKey = nextKey;
  }
  if (turnKey && book.turnKey && turnKey !== book.turnKey) {
    /* A new user/chat turn may retry. Mid-turn vessel idle must not. */
    book.byId = Object.create(null);
    book.turnKey = turnKey;
  } else if (turnKey && !book.turnKey) {
    book.turnKey = turnKey;
  } else if (prev && /think|speak/i.test(prev) && /^idle$/i.test(cog)) {
    keepGivenUp(turnKey || book.turnKey || null);
  } else if (atS && book.lastAt && (atS - book.lastAt) >= REACH_RETRY_TURN_GAP_S && /^idle$/i.test(cog)) {
    keepGivenUp(book.turnKey || null);
  }
  if (atS) book.lastAt = atS;
  return book;
}

/** Structured negative signal after an honest give-up, for the log and learning. */
export function reachGiveUpSignal(info = {}) {
  const sig = cannotReachSaid(info);
  return {
    kind: "reach-give-up",
    id: String(info.id || "it"),
    negative: true,
    thisTurn: true,
    said: sig.said,
    shortBy: sig.shortBy,
    horizShort: sig.horizShort,
    vertShort: sig.vertShort,
    n: sig.n,
    givenUp: true,
  };
}

export function clearReachRetry(book, id) {
  if (book && book.byId) delete book.byId[String(id || "")];
}

export function reachRetryBlocked(book, id, atS, turnKey) {
  noteReachRetryTurn(book, { atS, turnKey });
  const rec = book && book.byId ? book.byId[String(id || "")] : null;
  return !!(rec && (rec.givenUp || rec.n >= REACH_RETRY_CAP));
}

/** Honest "I could not reach it" line with the measured shortfall and the try count. */
export function cannotReachSaid(info = {}) {
  const name = String(info.id || "it").replace(/_/g, " ");
  const n = Number.isFinite(info.n) ? info.n : 0;
  const sig = graspOrShortSaid(info);
  const stall = info.kind === "walk-stall" || info.why === "no closer walkable stand";
  const inReachFail = !stall && !measuredReachMiss(info) && sig.kind !== "hand-short"
    && (sig.kind === "no-contact" || info.inReach
    || (Number.isFinite(info.shortBy) && info.shortBy <= 1e-6));
  const tries = stall
    ? (n === 1 ? "1 try" : n + " tries")
    : (n === 1 ? "1 reach" : n + " reaches");
  const distBit = Number.isFinite(info.dist) ? "still " + Number(info.dist).toFixed(2) + " m away" : "";
  let said;
  if (stall) {
    said = ("could not reach the " + name + " after " + tries
      + (distBit ? "; " + distBit : "")
      + ", no closer walkable stand; no further reach this turn");
  } else if (inReachFail) {
    said = ("could not grasp the " + name + " after " + tries
      + (sig.said ? "; " + sig.said : "")
      + "; no further reach this turn");
  } else {
    said = ("could not reach the " + name + " after " + tries
      + (sig.said ? "; " + sig.said : "")
      + "; no further reach this turn");
  }
  return { said, shortBy: sig.shortBy, horizShort: sig.horizShort, vertShort: sig.vertShort, negative: true, n, givenUp: true, dist: info.dist, kind: sig.kind, inReach: !!inReachFail };
}

function _similarShort(a, b) {
  if (!a || !b) return false;
  let compared = false;
  for (const k of ["shortBy", "horizShort", "vertShort"]) {
    if (Number.isFinite(a[k]) && Number.isFinite(b[k])) {
      compared = true;
      if (Math.abs(a[k] - b[k]) > IDENTICAL_SHORT_EPS_M) return false;
    }
  }
  return compared;
}

/**
 * After a failed reach or a no-progress walk-stall: re-plan the stand,
 * change posture, or give up. A stall that never starts a reach still
 * counts. Repeated identical shorts must not keep retrying the same doomed reach.
 */
export function nextAfterFailedReach(book, ev = {}) {
  if (!book) book = createReachRetryBook();
  if (!book.byId) book.byId = Object.create(null);
  const id = String(ev.id || "it");
  const atS = Number.isFinite(ev.atS) ? ev.atS : 0;
  noteReachRetryTurn(book, ev);
  if (ev.target && ev.lastTarget
      && Number.isFinite(ev.target.x) && Number.isFinite(ev.lastTarget.x)) {
    const dx = ev.target.x - ev.lastTarget.x;
    const dz = (ev.target.z || 0) - (ev.lastTarget.z || 0);
    const dy = (ev.target.y || 0) - (ev.lastTarget.y || 0);
    if (Math.hypot(dx, dy, dz) > 0.25) clearReachRetry(book, id);
  } else if (ev.target && book.byId[id] && book.byId[id].target
      && Number.isFinite(ev.target.x) && Number.isFinite(book.byId[id].target.x)) {
    const prev = book.byId[id].target;
    const gap = Math.hypot(ev.target.x - prev.x, (ev.target.y || 0) - (prev.y || 0), (ev.target.z || 0) - (prev.z || 0));
    if (gap > 0.25) clearReachRetry(book, id);
  }
  let rec = book.byId[id];
  if (!rec) {
    rec = book.byId[id] = {
      n: 0, identical: 0, last: null, stands: [],
      triedReplan: false, triedMaxPosture: false, givenUp: false, target: null,
    };
  }
  rec.lastAt = atS;
  book.lastAt = atS;
  if (!rec.tried) rec.tried = { scoot: false, deeperKneel: false, crawl: false, lowerLean: false };
  const loop = reachCloseLoopAction(ev, rec.tried);
  if (loop && loop.action && loop.action !== "none" && loop.action !== "count-fail") {
    if (loop.action === "scoot-close") rec.tried.scoot = true;
    if (loop.action === "deeper-kneel") { rec.tried.deeperKneel = true; rec.triedMaxPosture = true; }
    if (loop.action === "crawl") { rec.tried.crawl = true; rec.triedMaxPosture = true; }
    if (loop.action === "lower-lean") rec.tried.lowerLean = true;
    const name = id.replace(/_/g, " ");
    const gapBit = Number.isFinite(ev.handGap) ? ("hand gap " + Number(ev.handGap).toFixed(2) + " m") : "measured gap";
    let said;
    if (loop.action === "scoot-close") {
      said = "hand not in contact (" + gapBit + "); stepping about " + loop.step.toFixed(2) + " m closer to the " + name;
    } else if (loop.action === "deeper-kneel") {
      said = "hand not in contact (" + gapBit + "); kneeling deeper to close the gap to the " + name;
    } else if (loop.action === "crawl") {
      said = "hand not in contact (" + gapBit + "); crawling closer to the " + name;
    } else {
      said = "hand not in contact (" + gapBit + "); lowering the lean to close the gap to the " + name;
    }
    return {
      action: loop.action, n: rec.n, identical: rec.identical, cap: REACH_RETRY_CAP,
      givenUp: false, counted: false, forceMaxPosture: loop.action !== "scoot-close",
      preferKneel: !!loop.preferKneel, step: loop.step, drop: loop.drop,
      inReach: false, kind: "hand-short",
      excludeStands: rec.stands.slice(),
      said, shortBy: Number.isFinite(ev.handGap) ? ev.handGap : ev.shortBy,
      horizShort: ev.handHorizGap, vertShort: ev.handVertGap, negative: true,
    };
  }
  rec.n += 1;
  const cur = { shortBy: ev.shortBy, horizShort: ev.horizShort, vertShort: ev.vertShort };
  if (rec.last && _similarShort(rec.last, cur)) rec.identical += 1;
  else rec.identical = 1;
  rec.last = cur;
  if (ev.stand && Number.isFinite(ev.stand.x) && Number.isFinite(ev.stand.z)) {
    rec.stands.push({ x: ev.stand.x, z: ev.stand.z });
  }
  if (ev.target) rec.target = ev.target;
  if (ev.maxPosture) rec.triedMaxPosture = true;

  const pack = (action, extra) => {
    const name = id.replace(/_/g, " ");
    let said;
    const stall = ev.kind === "walk-stall" || ev.why === "no closer walkable stand";
    const distBit = Number.isFinite(ev.dist) ? ev.dist.toFixed(2) + " m away" : "";
    const sig = graspOrShortSaid(ev);
    const inReachFail = !stall && !measuredReachMiss(ev) && sig.kind !== "hand-short"
      && (sig.kind === "no-contact" || ev.inReach
      || (Number.isFinite(ev.shortBy) && ev.shortBy <= 1e-6));
    if (action === "give-up") said = cannotReachSaid(Object.assign({}, ev, { n: rec.n, inReach: false })).said;
    else if (action === "replan-stand") {
      said = stall
        ? ("no closer walkable stand" + (distBit ? "; still " + distBit : "") + "; trying a different stand for the " + name)
        : (inReachFail
          ? ("in reach but the hand did not make contact; trying a different stand for the " + name + "; " + sig.said)
          : ("reach short; trying a different stand for the " + name + "; " + sig.said));
    } else {
      said = stall
        ? ("no closer walkable stand" + (distBit ? "; still " + distBit : "") + "; changing posture to get lower for the " + name)
        : (inReachFail
          ? ("in reach but the hand did not make contact; changing posture (kneel or a smaller lean) for the " + name + "; " + sig.said)
          : ("reach short; changing posture to get lower for the " + name + "; " + sig.said));
    }
    return Object.assign({
      action, n: rec.n, identical: rec.identical, cap: REACH_RETRY_CAP,
      givenUp: action === "give-up", forceMaxPosture: action !== "replan-stand",
      preferKneel: !!inReachFail && action === "change-posture",
      inReach: !!inReachFail, kind: sig.kind,
      excludeStands: rec.stands.slice(),
      said, shortBy: sig.shortBy, horizShort: sig.horizShort, vertShort: sig.vertShort, negative: true,
    }, extra || {});
  }

  const inReachFail = !measuredReachMiss(ev) && ev.kind !== "hand-short"
    && (ev.kind === "no-contact" || ev.inReach === true
    || (ev.kind !== "walk-stall" && ev.why !== "no closer walkable stand"
      && Number.isFinite(ev.shortBy) && ev.shortBy <= 1e-6));
  if (inReachFail) {
    if (!rec.triedMaxPosture) {
      rec.triedMaxPosture = true;
      rec.triedReplan = true;
      return pack("change-posture", { forceMaxPosture: true, preferKneel: true });
    }
    if (rec.n >= REACH_RETRY_CAP || rec.identical >= IDENTICAL_SHORT_GIVE_UP) {
      rec.givenUp = true;
      return pack("give-up");
    }
    if (rec.n < REACH_RETRY_CAP) {
      return pack("change-posture", { forceMaxPosture: true, preferKneel: true });
    }
    rec.givenUp = true;
    return pack("give-up");
  }

  if (rec.n >= REACH_RETRY_CAP || rec.identical >= IDENTICAL_SHORT_GIVE_UP) {
    rec.givenUp = true;
    return pack("give-up");
  }
  /* A floor reach that is already crouched or already close in xz must
   * keep lowering / close the hand, not walk to a new stand (that stand-up
   * both aborted the close at 0.02–0.03 m and sat her on a static margin). */
  const alreadyFloorReach = !!(ev.alreadyLow || ev.crouching
    || (Number.isFinite(ev.liveShoulderY) && ev.liveShoulderY < 0.75)
    || (Number.isFinite(ev.horiz) && ev.horiz <= 0.20 && ev.handGap != null)
    || (Number.isFinite(ev.handGap) && ev.handGap <= 0.40 && ev.crouching));
  if (!rec.triedReplan) {
    rec.triedReplan = true;
    if (alreadyFloorReach) {
      rec.triedMaxPosture = true;
      return pack("change-posture", { forceMaxPosture: true, preferKneel: true });
    }
    return pack("replan-stand", { forceMaxPosture: false });
  }
  if (!rec.triedMaxPosture) {
    rec.triedMaxPosture = true;
    return pack("change-posture", { forceMaxPosture: true });
  }
  /* Shorts changed: one more stand replan before the cap, not a silent loop. */
  if (rec.n < REACH_RETRY_CAP) {
    return pack("replan-stand", { forceMaxPosture: rec.triedMaxPosture });
  }
  rec.givenUp = true;
  return pack("give-up");
}

/** Next walkable stand around the thing, excluding stands that already failed. */
export function alternateReachStand(loco, known, opts = {}) {
  const cur = (loco && Number.isFinite(loco.x) && Number.isFinite(loco.z))
    ? [{ x: loco.x, z: loco.z, r: 0.15 }] : [];
  const prev = Array.isArray(opts.excludeStands) ? opts.excludeStands : [];
  return nearestReachStand(loco, known, Object.assign({}, opts, { excludeStands: prev.concat(cur) }));
}

/** Horizontal metres from her live position to the target's live pose. */
export function liveHorizDist(from, target) {
  if (!from || !target || !Number.isFinite(from.x) || !Number.isFinite(target.x)
      || !Number.isFinite(from.z) || !Number.isFinite(target.z)) return null;
  return Math.hypot(from.x - target.x, from.z - target.z);
}

/**
 * Supporting-surface height for placing on furniture. Prefers a sit/lie
 * surfaceY (the mattress, a seat) over the group's AABB max (a headboard
 * or lamp would float the object). Horizontal slabs (wide, modest height)
 * are next; AABB max is last.
 */
/**
 * Real support height at a place xz. A downward ray hit (hitY) wins;
 * otherwise the furniture's declared lie/sleep surfaceY, then a modest
 * wide slab, then sit.surfaceY. Never the group AABB max (a headboard
 * or lamp would float the thing above the real top face).
 */
export function supportHeightAtXz(info = {}) {
  if (Number.isFinite(info.hitY)) return Number(info.hitY);
  const use = info.use || {};
  const ys = [];
  for (const k of ["lie", "sleep"]) {
    const y = use[k] && use[k].surfaceY;
    if (Number.isFinite(y)) ys.push(y);
  }
  if (ys.length) return Math.max(...ys);
  const slabs = (info.slabs || []).filter((s) => {
    const thick = Number(s.maxY) - Number(s.minY);
    return Number.isFinite(s.maxY) && Number.isFinite(s.area) && s.area > 0.2 && thick < 0.5;
  });
  if (slabs.length) return Math.max(...slabs.map((s) => s.maxY));
  const sitY = use.sit && use.sit.surfaceY;
  if (Number.isFinite(sitY)) return sitY;
  return null;
}

export function supportTopY(info = {}) {
  return supportHeightAtXz(info);
}

/** Resting Y after gravity meets the support: support height plus the thing's radius. */
export function settleOntoSupport(supportY, radius = 0.02) {
  if (!Number.isFinite(supportY)) return null;
  const r = Number.isFinite(radius) ? Math.max(0, radius) : 0.02;
  return supportY + r;
}

/** A just-placed object may drop at most this far onto the support beneath it.
 *  Not a general settle: only the place-release backstop uses this. */
export const PLACE_DROP_MAX_M = 1.2;
export const PLACE_CONTACT_SLACK_M = 0.04;
export const DEFAULT_ARRIVE_RADIUS_M = 0.8;

/** Target rest Y: the support top plus the object's own half-height (radius). */
export function placeRestY(supportY, radius = 0.02) {
  return settleOntoSupport(supportY, radius);
}

/** True when the landing Y is on the support (rest height, with slack). */
export function placeContactOk(landingY, supportY, radius = 0.02, slack = PLACE_CONTACT_SLACK_M) {
  const rest = placeRestY(supportY, radius);
  if (!Number.isFinite(landingY) || !Number.isFinite(rest)) return false;
  const s = Number.isFinite(slack) ? slack : PLACE_CONTACT_SLACK_M;
  return Math.abs(landingY - rest) <= s;
}

/**
 * Backstop for a just-placed release: if the object is mid-air above a
 * support directly beneath it, snap Y down to the rest height, but only
 * when the drop is within PLACE_DROP_MAX_M. Returns the Y to use, or
 * null when no bounded drop should run (already in contact, too far,
 * or below the support). Does not change XZ. Not a general settle.
 */
export function boundedPlaceDropY(landingY, supportY, radius = 0.02, maxDrop = PLACE_DROP_MAX_M) {
  const rest = placeRestY(supportY, radius);
  if (!Number.isFinite(landingY) || !Number.isFinite(rest)) return null;
  if (placeContactOk(landingY, supportY, radius)) return landingY;
  const drop = landingY - rest;
  const cap = Number.isFinite(maxDrop) ? maxDrop : PLACE_DROP_MAX_M;
  if (drop > 0 && drop <= cap) return rest;
  return null;
}

/** Arrive radius for a named place: the declared r, or for a furniture
 *  footprint, at least centre-to-corner plus a short edge stand. */
export function arriveRadiusFor(place = {}, face = null) {
  const base = (place && Number.isFinite(place.r) && place.r > 0) ? place.r : DEFAULT_ARRIVE_RADIUS_M;
  const f = face || (place && place.face) || null;
  if (f && [f.minX, f.maxX, f.minZ, f.maxZ].every(Number.isFinite)) {
    const hx = (Number(f.maxX) - Number(f.minX)) / 2;
    const hz = (Number(f.maxZ) - Number(f.minZ)) / 2;
    return Math.max(base, Math.hypot(hx, hz) + 0.20);
  }
  return base;
}

/** Already-there / arrived only from a live measured distance inside the
 *  arrive radius. A leftover routeLeft of ~0 (standing still, or
 *  routeLeft reading loco.target rather than this goal) must not count. */
export function alreadyAtByLiveDistance(liveM, arriveRadius = DEFAULT_ARRIVE_RADIUS_M) {
  const r = Number.isFinite(arriveRadius) && arriveRadius > 0 ? arriveRadius : DEFAULT_ARRIVE_RADIUS_M;
  return Number.isFinite(liveM) && liveM <= r;
}

/**
 * The render group for a room thing. Furniture is registered as an empty
 * eye-anchor on object3d, with the real group on object3d.userData.self
 * (astra_room.mjs anchor()). Some things use .mesh, .group or .root.
 * Raycasts and slab walks must use this, never the empty anchor alone.
 */
export function thingRenderRoot(th) {
  if (!th) return null;
  const a = th.object3d || th.anchor || null;
  if (a && a.userData && a.userData.self) return a.userData.self;
  if (th.mesh) return th.mesh;
  if (th.group) return th.group;
  if (th.root) return th.root;
  if (th.model) return th.model;
  return a || null;
}

/** Whether xz lies on a top face (inclusive, with optional slack). */
export function xzOnTopFace(x, z, face = {}, slack = 0) {
  if (!Number.isFinite(x) || !Number.isFinite(z) || !face) return false;
  const s = Number.isFinite(slack) ? slack : 0;
  const minX = Number(face.minX), maxX = Number(face.maxX);
  const minZ = Number(face.minZ), maxZ = Number(face.maxZ);
  if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || maxX <= minX || maxZ <= minZ) return false;
  return x >= minX - s && x <= maxX + s && z >= minZ - s && z <= maxZ + s;
}

/**
 * Declared support height when xz is over a known furniture top face.
 * Uses supportHeightAtXz (lie/sleep/sit surfaceY, then modest slabs),
 * then an explicit face.surfaceY. Never the group AABB max (a headboard).
 */
export function declaredSupportAtXz(things, x, z) {
  if (!Number.isFinite(x) || !Number.isFinite(z)) return null;
  let best = null;
  for (const th of things || []) {
    if (!th) continue;
    const face = th.face || th.topFace || null;
    if (!xzOnTopFace(x, z, face)) continue;
    const fromUse = supportHeightAtXz({ use: th.use, slabs: th.slabs });
    const fromFace = Number.isFinite(face && face.surfaceY) ? Number(face.surfaceY) : null;
    const y = Number.isFinite(fromUse) ? fromUse : fromFace;
    if (Number.isFinite(y) && (best == null || y > best)) best = y;
  }
  return best;
}

/**
 * Resolve a support height. A ray hit on furniture wins; then a declared
 * top-face height when xz is over that furniture; then an *actual* floor
 * mesh hit. A miss is null — never a silent floor 0.
 */
export function resolveSupportY({ hitY, declaredY, floorHitY } = {}) {
  if (Number.isFinite(hitY)) return Number(hitY);
  if (Number.isFinite(declaredY)) return Number(declaredY);
  if (Number.isFinite(floorHitY)) return Number(floorHitY);
  return null;
}

/**
 * A free point on the top face near her, inset from the rim — not the
 * furniture centre (which can be out of reach in the interior).
 */
export function pickReachablePlaceXz(loco, face = {}, opts = {}) {
  const margin = Number.isFinite(opts.margin) ? opts.margin : 0.12;
  const minX = Number(face.minX), maxX = Number(face.maxX);
  const minZ = Number(face.minZ), maxZ = Number(face.maxZ);
  if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || maxX <= minX || maxZ <= minZ) return null;
  const inset = Math.min(margin, (maxX - minX) / 4, (maxZ - minZ) / 4);
  const x0 = minX + inset, x1 = maxX - inset, z0 = minZ + inset, z1 = maxZ - inset;
  const clamp = (x, z) => ({
    x: Math.min(x1, Math.max(x0, x)),
    z: Math.min(z1, Math.max(z0, z)),
  });
  const target = opts.target;
  if (target && Number.isFinite(target.x) && Number.isFinite(target.z)) {
    const radius = Number.isFinite(opts.radius) ? Math.max(0, opts.radius) : 0;
    const clear = opts.bodyClear != null ? opts.bodyClear : BODY_CLEAR_M;
    const minDist = clear + radius;
    const reach = reachHorizM(target, opts);
    const want = Math.min(Math.max(minDist, 0.18), Number.isFinite(reach) && reach > 0 ? reach : 0.40);
    const lx = Number(loco && loco.x), lz = Number(loco && loco.z);
    let dx, dz;
    if (Number.isFinite(lx) && Number.isFinite(lz) && Math.hypot(lx - target.x, lz - target.z) > 1e-4) {
      dx = lx - target.x; dz = lz - target.z;
    } else {
      const toMinZ = Math.abs(target.z - z0), toMaxZ = Math.abs(z1 - target.z);
      const toMinX = Math.abs(target.x - x0), toMaxX = Math.abs(x1 - target.x);
      if (Math.min(toMinZ, toMaxZ) <= Math.min(toMinX, toMaxX)) {
        dx = 0; dz = (toMinZ <= toMaxZ) ? -1 : 1;
      } else {
        dx = (toMinX <= toMaxX) ? -1 : 1; dz = 0;
      }
    }
    const span = Math.hypot(dx, dz) || 1;
    const spot = clamp(target.x + dx / span * want, target.z + dz / span * want);
    const d = Math.hypot(spot.x - target.x, spot.z - target.z);
    if (d < minDist - 0.02 && d > 1e-4) {
      return clamp(target.x + (spot.x - target.x) / d * minDist, target.z + (spot.z - target.z) / d * minDist);
    }
    return spot;
  }
  const lx = Number(loco && loco.x), lz = Number(loco && loco.z);
  const x = Number.isFinite(lx) ? Math.min(x1, Math.max(x0, lx)) : (x0 + x1) / 2;
  const z = Number.isFinite(lz) ? Math.min(z1, Math.max(z0, lz)) : (z0 + z1) / 2;
  return { x, z };
}


/** Object-radius inset plus a small rim so a placed thing rests inside the top. */
export const SURFACE_PLACE_RADIUS_SLACK_M = 0.02;

/**
 * The usable top-face footprint, never a tall furniture AABB (headboard,
 * nightstands, a chair bolted into the desk group). Prefer a declared
 * face, then the modest slab whose top is closest to the declared
 * support height, then the highest modest slab. An AABB is used only
 * when it is itself a shallow box (height < 0.5 m).
 */
export function surfaceFootprint(info = {}) {
  const declared = info.face || info.topFace || null;
  if (faceOk(declared)) return copyFace(declared, info.id);
  const surfaceY = declaredSurfaceY(info);
  const slabs = (info.slabs || []).filter((s) => slabFaceOk(s));
  if (slabs.length) {
    let best = null, bestScore = Infinity;
    for (const s of slabs) {
      const top = Number(s.maxY);
      const score = Number.isFinite(surfaceY) ? Math.abs(top - surfaceY) : -top;
      if (!best || score < bestScore || (score === bestScore && (s.area || 0) > (best.area || 0))) {
        best = s;
        bestScore = score;
      }
    }
    if (best) return copyFace(best, info.id);
  }
  const aabb = info.aabb || info.box || null;
  if (aabb && faceOk(aabb)) {
    const h = Number(aabb.maxY) - Number(aabb.minY);
    if (!Number.isFinite(h) || h < 0.5) return copyFace(aabb, info.id);
  }
  return faceOk(declared) ? copyFace(declared, info.id) : null;
}

function declaredSurfaceY(info) {
  if (Number.isFinite(info.surfaceY)) return Number(info.surfaceY);
  const use = info.use || {};
  for (const k of ["lie", "sleep", "sit"]) {
    const y = use[k] && use[k].surfaceY;
    if (Number.isFinite(y)) return Number(y);
  }
  const f = info.face || info.topFace;
  if (f && Number.isFinite(f.surfaceY)) return Number(f.surfaceY);
  return null;
}

function faceOk(f) {
  if (!f) return false;
  const minX = Number(f.minX != null ? f.minX : f.min_x);
  const maxX = Number(f.maxX != null ? f.maxX : f.max_x);
  const minZ = Number(f.minZ != null ? f.minZ : f.min_z);
  const maxZ = Number(f.maxZ != null ? f.maxZ : f.max_z);
  return [minX, maxX, minZ, maxZ].every(Number.isFinite) && maxX > minX && maxZ > minZ;
}

function slabFaceOk(s) {
  if (!s) return false;
  const thick = Number(s.maxY) - Number(s.minY);
  if (!Number.isFinite(s.maxY) || (Number.isFinite(thick) && thick >= 0.5)) return false;
  const area = Number(s.area);
  if (Number.isFinite(area) && area <= 0.2) return false;
  return faceOk(s);
}

function copyFace(f, id) {
  const minX = Number(f.minX != null ? f.minX : f.min_x);
  const maxX = Number(f.maxX != null ? f.maxX : f.max_x);
  const minZ = Number(f.minZ != null ? f.minZ : f.min_z);
  const maxZ = Number(f.maxZ != null ? f.maxZ : f.max_z);
  const out = { minX, maxX, minZ, maxZ };
  if (id || f.id) out.id = id || f.id;
  if (Number.isFinite(f.surfaceY)) out.surfaceY = Number(f.surfaceY);
  if (Number.isFinite(f.maxY)) out.maxY = Number(f.maxY);
  if (Number.isFinite(f.area)) out.area = Number(f.area);
  return out;
}

/** A reachable point inside the footprint, inset by the object radius. */
export function surfacePlaceTarget(from, face, opts = {}) {
  const radius = Number.isFinite(opts.radius) ? Math.max(0, opts.radius) : 0;
  const extra = Number.isFinite(opts.margin) ? Math.max(0, opts.margin) : SURFACE_PLACE_RADIUS_SLACK_M;
  const margin = radius + extra;
  return pickReachablePlaceXz(from || {}, face, { margin });
}

/** A floor point just outside a furniture footprint, nearest the body or hand. */
export function floorBesideTarget(from, face, opts = {}) {
  if (!faceOk(face)) return null;
  const clear = Number.isFinite(opts.edgeClear) ? opts.edgeClear : 0.18;
  const radius = Number.isFinite(opts.radius) ? Math.max(0, opts.radius) : 0;
  const gap = clear + radius;
  const lx = Number(from && (from.x != null ? from.x : from.X));
  const lz = Number(from && (from.z != null ? from.z : from.Z));
  const cx = (face.minX + face.maxX) / 2, cz = (face.minZ + face.maxZ) / 2;
  const px = Number.isFinite(lx) ? lx : cx, pz = Number.isFinite(lz) ? lz : cz;
  const midX = (Math.max(face.minX, Math.min(face.maxX, px)));
  const midZ = (Math.max(face.minZ, Math.min(face.maxZ, pz)));
  const toMinZ = Math.abs(pz - face.minZ), toMaxZ = Math.abs(face.maxZ - pz);
  const toMinX = Math.abs(px - face.minX), toMaxX = Math.abs(face.maxX - px);
  let x, z;
  if (Math.min(toMinZ, toMaxZ) <= Math.min(toMinX, toMaxX)) {
    x = midX;
    z = (toMinZ <= toMaxZ) ? face.minZ - gap : face.maxZ + gap;
  } else {
    z = midZ;
    x = (toMinX <= toMaxX) ? face.minX - gap : face.maxX + gap;
  }
  return { x, z };
}

export function placeApproachNeeded(loco, target, opts = {}) {
  if (!target || !Number.isFinite(target.x) || !Number.isFinite(target.z)) return false;
  const lx = Number(loco && loco.x), lz = Number(loco && loco.z);
  if (!Number.isFinite(lx) || !Number.isFinite(lz)) return true;
  const dist = Math.hypot(lx - target.x, lz - target.z);
  let reach = 0.55;
  try {
    const r = reachHorizM({ x: target.x, z: target.z, y: target.y }, opts);
    if (Number.isFinite(r) && r > 0) reach = r;
  } catch (_) {}
  const radius = Number.isFinite(opts.radius) ? opts.radius : 0;
  return dist > reach + radius + 0.05;
}

/**
 * After a stand is chosen for a place-on-surface, decide whether a walk
 * would actually move her. A stand the floor clamp snaps back to her
 * current feet, or that is already within WALK_MOVE_M, is not a walk:
 * waiting for an arrival that never comes leaves "walking to the bed to
 * place" stuck (wr_ubs65_place1 19:59–20:08). General for any furniture.
 */
/**
 * ubturnlook71: when the floor will not take her any closer (the clamped stand
 * is where she already is), a held object is placed on the nearest point of the
 * surface top that is within arm plus full lean, instead of a refusal. Any
 * object, any surface. Returns {x, z, reachM, distM} or null.
 */
/**
 * ubturnlook74: the crouch the page overlay may still add on top of the driver's own squat.
 * The driver (setCrouch) already lowers the root by its crouch x 0.76 m; the pad-motion
 * overlay lowered it again by max(reach, pad) x 0.76 m, so with the controller held a take
 * sank her hips to -0.56 m (two drops) and the hand never came near the object (wr_ubs72_place2).
 * Total crouch is max(reach, pad, driver), never a sum. Pure; any object, any surface.
 */
export function overlayCrouchAmount(reach = 0, pad = 0, driver = 0) {
  const c = (v) => { const n = Number(v === true ? 1 : v); return Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 0; };
  const want = Math.max(c(reach), c(pad));
  return Math.max(0, want - c(driver));
}

export function placeFromHere(loco, face, stand, opts = {}) {
  if (!loco || !face || !Number.isFinite(loco.x) || !Number.isFinite(loco.z)) return null;
  if (![face.minX, face.maxX, face.minZ, face.maxZ].every(Number.isFinite)) return null;
  let s = stand && Number.isFinite(stand.x) && Number.isFinite(stand.z) ? { x: stand.x, z: stand.z } : { x: loco.x, z: loco.z };
  if (typeof opts.clamp === "function") {
    try { const c = opts.clamp(s.x, s.z); if (c && Number.isFinite(c.x) && Number.isFinite(c.z)) s = { x: c.x, z: c.z }; } catch (_) {}
  }
  const stuckM = Number.isFinite(opts.stuckM) ? opts.stuckM : WALK_MOVE_M * 2;
  if (Math.hypot(s.x - loco.x, s.z - loco.z) > stuckM) return null;
  const r = Number.isFinite(opts.radius) ? Math.max(0, opts.radius) : 0;
  const inset = Math.min(r + 0.02, (face.maxX - face.minX) / 2, (face.maxZ - face.minZ) / 2);
  const x = Math.max(face.minX + inset, Math.min(face.maxX - inset, loco.x));
  const z = Math.max(face.minZ + inset, Math.min(face.maxZ - inset, loco.z));
  const distM = Math.hypot(x - loco.x, z - loco.z);
  let reach = 0.55;
  try { const h = reachHorizM({ x, z, y: (Number.isFinite(face.y) ? face.y : 0.5) + r }, Object.assign({ bendDrop: DEFAULT_BEND_DROP_M }, opts)); if (Number.isFinite(h) && h > 0) reach = h; } catch (_) {}
  const reachM = reach + leanForwardReachM(1, opts.torsoM) + r;
  return distM <= reachM ? { x, z, reachM, distM } : null;
}

export function placeApproachWalk(loco, stand, opts = {}) {
  if (!stand || !Number.isFinite(stand.x) || !Number.isFinite(stand.z)) {
    return { action: "none" };
  }
  const dest = effectiveWalkTo(loco, stand, opts);
  if (dest) return { action: "walk", stand: dest, step: dest.move };
  if (loco && Number.isFinite(loco.x) && Number.isFinite(loco.z)
      && Math.hypot(stand.x - loco.x, stand.z - loco.z) <= (opts.minMove != null ? opts.minMove : WALK_MOVE_M)) {
    return { action: "already", stand: { x: stand.x, z: stand.z } };
  }
  return { action: "none" };
}

/**
 * Word a place from the actual landing, after the drop. "on X" only when
 * the landing is inside X's footprint (object-radius slack). Otherwise
 * name the surface it is on, or the floor, honestly.
 */
export function landingSurfaceId(landing, surfaces = [], opts = {}) {
  if (!landing || !Number.isFinite(landing.x) || !Number.isFinite(landing.z)) return null;
  const radius = Number.isFinite(opts.radius) ? opts.radius : 0;
  const slack = Number.isFinite(opts.slack) ? opts.slack : Math.max(0, radius * 0.25);
  let best = null, bestArea = Infinity;
  for (const s of surfaces || []) {
    const face = s && s.minX != null ? s : (s && (s.face || s.topFace));
    const id = (s && s.id) || (face && face.id);
    if (!id || !xzOnTopFace(landing.x, landing.z, face, slack)) continue;
    const area = (Number(face.maxX) - Number(face.minX)) * (Number(face.maxZ) - Number(face.minZ));
    if (!best || area < bestArea) { best = id; bestArea = area; }
  }
  if (best) return best;
  const floorY = Number.isFinite(opts.floorY) ? opts.floorY : 0;
  if (Number.isFinite(landing.y) && landing.y <= floorY + 0.20) return "floor";
  return null;
}

export function placeLandingSaid(kind, dest, landing, surfaces = [], opts = {}) {
  const thing = String(kind || "thing").replace(/_/g, " ");
  const want = String(dest || "").toLowerCase().trim().replace(/^(?:the|my)\s+/, "").replace(/\s+/g, "_");
  const floorBeside = /^floor($|_)/.test(want) || (opts.floorBeside === true);
  const on = landingSurfaceId(landing, surfaces, opts);
  const label = (id) => String(id || "").replace(/_/g, " ");
  if (floorBeside) {
    if (on && on !== "floor") return "placed the " + thing + " on the " + label(on);
    const mark = opts.landmark || (want.match(/floor_(?:beside|next_to|by|near)_(?:the_)?(.+)$/) || [])[1];
    if (mark) return "placed the " + thing + " on the floor beside the " + label(mark);
    return "placed the " + thing + " on the floor";
  }
  if (on && (on === want || label(on) === label(want))) return "placed the " + thing + " on the " + label(want);
  if (on === "floor") {
    if (want && want !== "floor") return "placed the " + thing + " on the floor beside the " + label(want);
    return "placed the " + thing + " on the floor";
  }
  if (on) return "placed the " + thing + " on the " + label(on);
  if (landing && [landing.x, landing.y, landing.z].every(Number.isFinite)) {
    return "placed the " + thing + " at [" + landing.x.toFixed(3) + ", " + landing.y.toFixed(3) + ", " + landing.z.toFixed(3) + "]";
  }
  return "placed the " + thing;
}

/** Desk top face (astra_room.mjs): deskX = ROOM/2-0.09-0.325, deskZ=1.0, yaw=-π/2, W=1.4 D=0.65. */
export function liveDeskTopFace() {
  const ROOM = 6, deskX = ROOM / 2 - 0.09 - 0.65 / 2, deskZ = 1.0, W = 1.4, D = 0.65;
  return {
    id: "desk",
    minX: deskX - D / 2, maxX: deskX + D / 2,
    minZ: deskZ - W / 2, maxZ: deskZ + W / 2,
  };
}

/**
 * Floor-route stands around a furniture top face: just outside the face,
 * then clamped onto walkable floor. Never a point on the interior of the
 * face — that is a no-stand hole the router cannot reach. Prefer the
 * stand nearest the target that is within arm-plus-lean and actually
 * routable from where she is. On-surface scoot / lean / kneel happens
 * after she arrives at this edge, not as the walk destination.
 */
export function furnitureEdgeCandidates(face = {}, opts = {}) {
  const minX = Number(face.minX), maxX = Number(face.maxX);
  const minZ = Number(face.minZ), maxZ = Number(face.maxZ);
  if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || maxX <= minX || maxZ <= minZ) return [];
  const clear = Number.isFinite(opts.edgeClear) ? opts.edgeClear : 0.10;
  const step = Number.isFinite(opts.step) ? Math.max(0.08, opts.step) : 0.15;
  const pts = [];
  for (let x = minX; x <= maxX + 1e-9; x += step) {
    pts.push({ x, z: minZ - clear, side: "minZ" });
    pts.push({ x, z: maxZ + clear, side: "maxZ" });
  }
  for (let z = minZ; z <= maxZ + 1e-9; z += step) {
    pts.push({ x: minX - clear, z, side: "minX" });
    pts.push({ x: maxX + clear, z, side: "maxX" });
  }
  pts.push({ x: minX - clear, z: minZ - clear, side: "corner" });
  pts.push({ x: maxX + clear, z: minZ - clear, side: "corner" });
  pts.push({ x: minX - clear, z: maxZ + clear, side: "corner" });
  pts.push({ x: maxX + clear, z: maxZ + clear, side: "corner" });
  return pts;
}

function _nearExcluded(x, z, stands, eps) {
  for (const s of stands || []) {
    if (s && Number.isFinite(s.x) && Number.isFinite(s.z) && Math.hypot(s.x - x, s.z - z) < eps) return true;
  }
  return false;
}

export function pickRoutableEdgeStand(loco, face, target, opts = {}) {
  const walkable = typeof opts.walkable === "function" ? opts.walkable : null;
  const clamp = typeof opts.clamp === "function" ? opts.clamp : null;
  const route = typeof opts.route === "function" ? opts.route : null;
  const exclude = Array.isArray(opts.excludeStands) ? opts.excludeStands : [];
  const snapMax = Number.isFinite(opts.snapMax) ? opts.snapMax : 0.45;
  const arm = (opts.armReach > 0.1) ? opts.armReach : DEFAULT_ARM_M;
  const leanReach = Number.isFinite(opts.leanReach) ? opts.leanReach : (arm + 0.35);
  const raw = furnitureEdgeCandidates(face, opts);
  const cands = [];
  const seen = new Set();
  for (const p of raw) {
    if (!Number.isFinite(p.x) || !Number.isFinite(p.z)) continue;
    let q = { x: p.x, z: p.z };
    if (clamp) {
      let c;
      try { c = clamp(q.x, q.z); } catch (_) { c = null; }
      if (!c || !Number.isFinite(c.x) || !Number.isFinite(c.z)) continue;
      if (Math.hypot(c.x - q.x, c.z - q.z) > snapMax) continue;
      q = { x: c.x, z: c.z };
    }
    if (walkable) {
      try { if (!walkable(q.x, q.z)) continue; } catch (_) { continue; }
    }
    const key = q.x.toFixed(2) + "," + q.z.toFixed(2);
    if (seen.has(key)) continue;
    seen.add(key);
    if (_nearExcluded(q.x, q.z, exclude, 0.15)) continue;
    const already = !!(loco && Number.isFinite(loco.x) && Number.isFinite(loco.z)
      && Math.hypot(q.x - loco.x, q.z - loco.z) < WALK_MOVE_M);
    let routeLen = already ? 0 : (loco && Number.isFinite(loco.x)
      ? Math.hypot(q.x - loco.x, q.z - loco.z) : 0);
    if (route && !already && loco && Number.isFinite(loco.x)) {
      let r;
      const direct = opts.face !== false && (opts.surfaceFace || face)
        ? sameSideDirectRoute({ x: loco.x, z: loco.z }, q, (opts.surfaceFace || face), opts)
        : null;
      if (direct && Number.isFinite(direct.len)) {
        r = direct;
      } else {
        try { r = route({ x: loco.x, z: loco.z }, q); } catch (_) { r = null; }
      }
      if (r == null) {
        // A same-side hop with no long-way route still counts: do not drop
        // the near edge just because the around-the-furniture graph failed.
        const hop = Math.hypot(q.x - loco.x, q.z - loco.z);
        if (hop <= NEAR_SIDE_DIRECT_M && furnitureSideOf({ x: loco.x, z: loco.z }, face) &&
            furnitureSideOf(q, face) === furnitureSideOf({ x: loco.x, z: loco.z }, face)) {
          routeLen = hop;
          r = { len: hop };
        } else {
          continue;
        }
      }
      if (typeof r === "number") {
        if (!Number.isFinite(r)) continue;
        routeLen = r;
      } else if (typeof r === "object") {
        if (r.len == null || !Number.isFinite(r.len)) continue;
        routeLen = r.len;
      }
    }
    const dTarget = (target && Number.isFinite(target.x) && Number.isFinite(target.z))
      ? Math.hypot(q.x - target.x, q.z - target.z) : routeLen;
    const locoSide = (loco && Number.isFinite(loco.x)) ? furnitureSideOf({ x: loco.x, z: loco.z }, face) : null;
    const sameSide = !!(locoSide && (p.side === locoSide || furnitureSideOf(q, face) === locoSide));
    cands.push({
      x: q.x, z: q.z, side: p.side, routeLen, dTarget,
      within: dTarget <= leanReach + 0.05, already, sameSide,
    });
  }
  if (!cands.length) return null;
  const hasNearSame = cands.some((c) => (c.sameSide || c.already) && (c.routeLen <= NEAR_SIDE_DIRECT_M || c.already));
  cands.sort((a, b) => {
    if (hasNearSame) {
      const aOk = (a.sameSide || a.already) && (a.routeLen <= NEAR_SIDE_DIRECT_M || a.already);
      const bOk = (b.sameSide || b.already) && (b.routeLen <= NEAR_SIDE_DIRECT_M || b.already);
      if (aOk !== bOk) return aOk ? -1 : 1;
    }
    if (a.already !== b.already) return a.already ? -1 : 1;
    if (Math.abs(a.routeLen - b.routeLen) > 0.20) return a.routeLen - b.routeLen;
    if (a.within !== b.within) return a.within ? -1 : 1;
    if (Math.abs(a.dTarget - b.dTarget) > 0.04) return a.dTarget - b.dTarget;
    return a.routeLen - b.routeLen;
  });
  return cands[0];
}

/** Next-best routable edge after a route failure; never null just because the first edge failed. */
export function nextRoutableEdgeStand(loco, face, target, opts = {}) {
  const failed = opts.failedStand;
  const prev = Array.isArray(opts.excludeStands) ? opts.excludeStands.slice() : [];
  if (failed && Number.isFinite(failed.x) && Number.isFinite(failed.z)) prev.push(failed);
  return pickRoutableEdgeStand(loco, face, target, Object.assign({}, opts, { excludeStands: prev }));
}

/** Raised / overhead reach when the thing is high and close in xz to a floor stand. */
export function overheadReachPlan(loco, target, opts = {}) {
  if (!target || !Number.isFinite(target.y)) return null;
  const shoulderY = Number.isFinite(opts.shoulderY) ? opts.shoulderY : 1.30;
  const overhead = Number.isFinite(opts.overheadReach) ? opts.overheadReach : 0.70;
  const arm = Number.isFinite(opts.armReach) ? opts.armReach : 0.42;
  const horiz = liveHorizDist(loco, target);
  let fromStand = horiz;
  const walkTo = walkStop(loco || { x: 0, z: 0 }, target, undefined, opts);
  if (walkTo && Number.isFinite(target.x) && Number.isFinite(target.z)) {
    fromStand = Math.hypot(walkTo.x - target.x, walkTo.z - target.z);
  }
  if (!Number.isFinite(fromStand) || fromStand > arm + 0.20) return null;
  // High enough that a standing forward reach is short, but within a raised arm
  // (a headboard top at ~1.22 m is around the shoulder, not above the head).
  if (target.y < 0.90) return null;
  if (target.y > shoulderY + overhead) return null;
  return {
    action: "overhead-reach",
    live: horiz,
    fromStand,
    said: "reaching up for " + ((target && target.id) || "it"),
  };
}

export const ON_SURFACE_CROSS = Object.freeze(["lean", "kneel", "crawl"]);

/**
 * Command metadata only. Never puts a command id in `id` — that field
 * is reserved for a target thing. Reads command_id, or a legacy origin.id
 * when it is not the target.
 */
export function commandMeta(origin = {}, targetId) {
  const o = origin || {};
  const meta = {};
  if (o.source != null && o.source !== "") meta.source = o.source;
  if (o.holdIntent) meta.holdIntent = true;
  if (o.auto) meta.auto = true;
  if (o.carry) meta.carry = o.carry;
  if (o.hold) meta.hold = o.hold;
  if (o.holdIntent === false) meta.holdIntent = false;
  let cid = o.command_id;
  if (cid == null || cid === "") {
    if (o.id != null && o.id !== "" && o.id !== targetId) cid = o.id;
  }
  if (cid != null && cid !== "") meta.command_id = cid;
  return meta;
}

/**
 * Build a pending take / approach / reach intent. The target thing ID is
 * written last so command metadata can never overwrite it.
 */
export function pendingWithTarget(targetId, origin = {}, extra = {}) {
  const meta = commandMeta(origin, targetId);
  const out = { ...meta, ...(extra || {}) };
  out.id = targetId;
  return out;
}

export function commandIdOf(origin) {
  if (!origin) return null;
  if (origin.command_id != null && origin.command_id !== "") return origin.command_id;
  return null;
}

/** Whether a pose at y is already resting on supportY (underside near the top). */
export function poseHasSupport(y, supportY, radius = 0.02, slack = 0.05) {
  if (!Number.isFinite(y) || !Number.isFinite(supportY)) return false;
  const under = y - (Number.isFinite(radius) ? Math.max(0, radius) : 0);
  return Math.abs(under - supportY) <= slack;
}

/**
 * If the unheld pose has no support under it, the Y it should settle to.
 * Null when already supported or when no support height is known.
 */
export function unsupportedSettleY(y, supportY, radius = 0.02) {
  if (!Number.isFinite(supportY) || !Number.isFinite(y)) return null;
  if (poseHasSupport(y, supportY, radius)) return null;
  return settleOntoSupport(supportY, radius);
}

/** ASTRA_GENERAL_SETTLE (build 80): same rest height as unsupportedSettleY, but never more than
 *  GENERAL_SETTLE_MAX_M (the place-release cap). Null when already supported, too far, or below. XZ unchanged. */
export const GENERAL_SETTLE_MAX_M = PLACE_DROP_MAX_M;
export function boundedGeneralSettleY(y, supportY, radius = 0.02, maxDrop = GENERAL_SETTLE_MAX_M) {
  if (poseHasSupport(y, supportY, radius)) return null;
  const rest = settleOntoSupport(supportY, radius);
  if (!Number.isFinite(y) || !Number.isFinite(rest)) return null;
  const drop = y - rest;
  const cap = Number.isFinite(maxDrop) ? maxDrop : GENERAL_SETTLE_MAX_M;
  if (drop > 0 && drop <= cap) return rest;
  return null;
}


/** Metres to report for a goal or arrival: live pose, never the stand or route gap. */
export function reportedTargetMetres(liveM, routeLeft) {
  if (Number.isFinite(liveM)) return liveM;
  if (Number.isFinite(routeLeft)) return routeLeft;
  return null;
}

/**
 * If a receipt claims a short stand/route distance as the distance to the
 * named target, replace it with the live measured metres.
 */
export function honestTargetMetres(said, liveM) {
  if (said == null || !Number.isFinite(liveM)) return said;
  const n = liveM.toFixed(2);
  let s = String(said);
  s = s.replace(/arrived at ([a-z0-9_ -]+)\s*\(\s*[\d.]+\s*m\s*\)/i,
    (_m, name) => "arrived at " + String(name).trim() + " (" + n + " m)");
  s = s.replace(/(->\s*[^\s,]+,\s*)[\d.]+(\s*m)/, "$1" + n + "$2");
  return s;
}

export function cannotReachFromEdgeSaid(id, liveM) {
  const name = String(id || "it");
  const n = Number.isFinite(liveM) ? liveM.toFixed(2) : null;
  return n
    ? "I cannot reach " + name + " from here: it is " + n + " m away"
    : "I cannot reach " + name + " from here";
}

/**
 * After the nearest walkable stand is reached (or none closer remains):
 * reach if already in measured arm range; otherwise climb onto a
 * sit/lie-able surface when that is offered, or give up with the live
 * distance to the target's pose (never a stand-point gap).
 */
export function afterEdgePlan(loco, target, opts = {}) {
  const live = liveHorizDist(loco, target);
  const tid = (target && target.id) || "it";
  if (opts.onSurface) {
    /* A 2 cm leftover can still miss if she reaches without leaning.
     * Lean / kneel / crawl first; "already close" is a reach only after
     * that repertoire has been tried. */
    const raw = opts.surfaceCross;
    const repertoire = raw === true ? ON_SURFACE_CROSS.slice()
      : (Array.isArray(raw) ? raw.filter(Boolean) : ON_SURFACE_CROSS.slice());
    const arm = Number.isFinite(opts.armReach) ? opts.armReach : 0.42;
    const leanRange = Number.isFinite(opts.leanReach) ? opts.leanReach : arm + 0.35;
    if (!opts.triedLean && repertoire.includes("lean") && Number.isFinite(live) && live <= leanRange) {
      return { action: "lean", live, said: "leaning across to reach " + tid };
    }
    if (!opts.triedKneel && repertoire.includes("kneel")) {
      return { action: "kneel", live, said: "kneeling to reach " + tid };
    }
    if (!opts.triedCrawl && repertoire.includes("crawl") && Number.isFinite(live) && live > (arm + 0.08)) {
      return { action: "crawl", live, said: "crawling closer across the surface to reach " + tid };
    }
    if (target && isAlreadyClose(loco || { x: 0, z: 0 }, target, opts)) {
      return { action: "reach", live };
    }
    return { action: "give-up", live, said: cannotReachFromEdgeSaid(tid, live) };
  }
  if (target && isAlreadyClose(loco || { x: 0, z: 0 }, target, opts)) {
    return { action: "reach", live };
  }
  const walkTo = target ? walkStop(loco || { x: 0, z: 0 }, target, undefined, opts) : null;
  const dest = walkTo ? effectiveWalkTo(loco || { x: 0, z: 0 }, walkTo, opts) : null;
  if (dest) return { action: "walk", stand: dest, live };
  const overhead = opts.allowOverhead === false ? null : overheadReachPlan(loco, target, opts);
  if (overhead) return overhead;
  if (opts.mountable) {
    const mid = (opts.mountable && (opts.mountable.id || opts.mountable)) || "the surface";
    return {
      action: "mount",
      live,
      mount: opts.mountable,
      said: "climbing onto " + mid + " to reach " + tid,
    };
  }
  return { action: "give-up", live, said: cannotReachFromEdgeSaid(tid, live) };
}

/**
 * Real bed top face (astra_room.mjs): bed at bedX=-1.835, bedZ=1.2, yaw=π/2,
 * mattress W=1.5 L=2.05. After that yaw the mattress xz is
 * x in [bedX - L/2, bedX + L/2], z in [bedZ - W/2, bedZ + W/2].
 */
export function liveBedTopFace() {
  const bedX = -1.835, bedZ = 1.2, L = 2.05, W = 1.5;
  return {
    id: "bed",
    minX: bedX - L / 2, maxX: bedX + L / 2,
    minZ: bedZ - W / 2, maxZ: bedZ + W / 2,
  };
}


/** Max straight-line gap, metres, at which a sit/mount on the same
 *  furniture side must stay on that side's walkable strip and must not
 *  be sent around the furniture (wr_ubs49_place1 11:26:24: 4.37 m
 *  around the bed for a 0.53 m gap). */
export const NEAR_SIDE_DIRECT_M = 1.0;
/** Walk-budget floor, seconds, so a short hop is not given a tight cap. */
export const SHORT_HOP_MIN_BUDGET_S = 12;
/** A take with no progress event for this many seconds fails honestly. */
export const TAKE_SILENCE_WATCHDOG_S = 15;
/** Closing distance that counts as take progress, metres (ubturnlook69). */
export const TAKE_PROGRESS_CLOSE_M = 0.05;
/** Hard ceiling on one take, seconds, however much it keeps closing in. */
export const TAKE_TOTAL_BUDGET_S = 90;

/**
 * Real progress for the take watchdog (ubturnlook69). The silence watchdog
 * only counted discrete substep notes, so the approach walk to an object on
 * a raised surface (bed top y 0.765) was cut off 15 s after dispatch while
 * she was still closing in (wr_ubs67 09:58:34, wr_ubs68 10:34:10). Progress is
 * a new best body-to-target horizontal distance or a new best hand-to-target
 * 3D gap, each by at least TAKE_PROGRESS_CLOSE_M. Best-so-far, so circling or
 * jitter never counts. General: any object, any support height.
 * @returns {{progress:boolean, best:{body:number|null, hand:number|null}, why:string}}
 */
export function takeWatchProgress(best, sample, closeM = TAKE_PROGRESS_CLOSE_M) {
  const b = { body: best && Number.isFinite(best.body) ? best.body : null,
              hand: best && Number.isFinite(best.hand) ? best.hand : null };
  const s = sample || {};
  const t = s.target;
  if (!t || !Number.isFinite(t.x) || !Number.isFinite(t.z)) return { progress: false, best: b, why: "" };
  let why = "";
  const body = s.body;
  if (body && Number.isFinite(body.x) && Number.isFinite(body.z)) {
    const d = Math.hypot(body.x - t.x, body.z - t.z);
    if (b.body == null) b.body = d;
    else if (d <= b.body - closeM) { b.body = d; why = "closing body " + d.toFixed(2) + " m"; }
  }
  const hand = s.hand;
  if (hand && Number.isFinite(hand.x) && Number.isFinite(hand.z)) {
    const ty = Number.isFinite(t.y) ? t.y : (Number.isFinite(hand.y) ? hand.y : 0);
    const hy = Number.isFinite(hand.y) ? hand.y : ty;
    const g = Math.hypot(hand.x - t.x, hy - ty, hand.z - t.z);
    if (b.hand == null) b.hand = g;
    else if (g <= b.hand - closeM) { b.hand = g; why = why || ("closing hand " + g.toFixed(2) + " m"); }
  }
  return { progress: !!why, best: b, why };
}
/** Sit / kneel / crawl / lean / remount tries before an honest give-up. */
export const TAKE_SUBSTEP_RETRY_CAP = 4;

/**
 * Which exterior side of a furniture face a floor point sits on.
 * A point in the walkable strip just outside an edge counts as that
 * edge, so the front strip south of the mattress is "minZ".
 */
export function furnitureSideOf(p, face, slack) {
  if (!p || !face) return null;
  const x = Number(p.x), z = Number(p.z);
  const minX = Number(face.minX), maxX = Number(face.maxX);
  const minZ = Number(face.minZ), maxZ = Number(face.maxZ);
  if (![x, z, minX, maxX, minZ, maxZ].every(Number.isFinite) || maxX <= minX || maxZ <= minZ) return null;
  const s = Number.isFinite(slack) ? slack : 0.30;
  const midX = (minX + maxX) / 2, midZ = (minZ + maxZ) / 2;
  const dMinZ = z - minZ, dMaxZ = maxZ - z, dMinX = x - minX, dMaxX = maxX - x;
  // Outside or in the band just beyond the face: pick the nearest edge.
  const outsideZ = z < minZ + s || z > maxZ - s;
  const outsideX = x < minX + s || x > maxX - s;
  if (z <= minZ + s && dMinZ <= dMaxZ && (z <= midZ || !outsideX || z < minZ)) return "minZ";
  if (z >= maxZ - s && dMaxZ <= dMinZ && (z >= midZ || !outsideX || z > maxZ)) return "maxZ";
  if (x <= minX + s && dMinX <= dMaxX && (x <= midX || !outsideZ || x < minX)) return "minX";
  if (x >= maxX - s && dMaxX <= dMinX && (x >= midX || !outsideZ || x > maxX)) return "maxX";
  if (z <= midZ && Math.abs(dMinZ) <= Math.abs(dMaxZ)) return "minZ";
  if (z > midZ) return "maxZ";
  return "minZ";
}

function _walkableAt(x, z, opts) {
  if (typeof opts.walkable === "function") {
    try { return !!opts.walkable(x, z); } catch (_) { return false; }
  }
  return true;
}

function _clampAt(x, z, opts) {
  if (typeof opts.clamp === "function") {
    try {
      const c = opts.clamp(x, z);
      if (c && Number.isFinite(c.x) && Number.isFinite(c.z)) return { x: c.x, z: c.z };
    } catch (_) {}
  }
  return { x, z };
}

function _samplesWalkable(from, to, opts, n) {
  const steps = Math.max(4, n || 8);
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const x = from.x + (to.x - from.x) * t;
    const z = from.z + (to.z - from.z) * t;
    const q = _clampAt(x, z, opts);
    if (!_walkableAt(q.x, q.z, opts)) return false;
    // A clamp that jumps off the segment (into another strip) is not a direct path.
    if (Math.hypot(q.x - x, q.z - z) > 0.20) return false;
  }
  return true;
}

/**
 * When from and to are on the same furniture side and the gap is a
 * short hop (under NEAR_SIDE_DIRECT_M, or already within a step of
 * the edge), the route is the strip itself: a straight or along-strip
 * walk, never a path around the furniture.
 * Returns { len, via, kind } or null when this rule does not apply.
 */
export function sameSideDirectRoute(from, to, face, opts = {}) {
  if (!from || !to || !face) return null;
  if (![from.x, from.z, to.x, to.z].every(Number.isFinite)) return null;
  const side = furnitureSideOf(from, face, opts.sideSlack);
  if (!side || furnitureSideOf(to, face, opts.sideSlack) !== side) return null;
  const a = _clampAt(from.x, from.z, opts);
  const b = _clampAt(to.x, to.z, opts);
  const straight = Math.hypot(b.x - a.x, b.z - a.z);
  const nearEdge = straight <= (opts.minMove != null ? opts.minMove : WALK_MOVE_M) * 2
    || straight <= NEAR_SIDE_DIRECT_M
    || straight <= (Number.isFinite(opts.stepRange) ? opts.stepRange : 0.60);
  if (!nearEdge && straight > NEAR_SIDE_DIRECT_M) return null;
  if (!_walkableAt(a.x, a.z, opts) || !_walkableAt(b.x, b.z, opts)) return null;
  if (straight <= (opts.minMove != null ? opts.minMove : WALK_MOVE_M)) {
    return { len: 0, via: [], kind: "already", x: b.x, z: b.z };
  }
  if (_samplesWalkable(a, b, opts, 10)) {
    return { len: straight, via: [], kind: "direct", x: b.x, z: b.z };
  }
  // Straight line clips the face or a keep-out: stay on this side's strip
  // (constant the free axis just outside the face).
  const clear = Number.isFinite(opts.edgeClear) ? opts.edgeClear : 0.12;
  let mid = { x: (a.x + b.x) / 2, z: (a.z + b.z) / 2 };
  if (side === "minZ") mid.z = Math.min(a.z, b.z, Number(face.minZ) - clear);
  else if (side === "maxZ") mid.z = Math.max(a.z, b.z, Number(face.maxZ) + clear);
  else if (side === "minX") mid.x = Math.min(a.x, b.x, Number(face.minX) - clear);
  else if (side === "maxX") mid.x = Math.max(a.x, b.x, Number(face.maxX) + clear);
  mid = _clampAt(mid.x, mid.z, opts);
  if (furnitureSideOf(mid, face, opts.sideSlack) !== side) return null;
  if (!_walkableAt(mid.x, mid.z, opts)) return null;
  if (_samplesWalkable(a, mid, opts, 8) && _samplesWalkable(mid, b, opts, 8)) {
    const len = Math.hypot(mid.x - a.x, mid.z - a.z) + Math.hypot(b.x - mid.x, b.z - mid.z);
    if (len <= Math.max(NEAR_SIDE_DIRECT_M * 1.5, straight * 2.5) && len < 2.5) {
      return { len, via: [mid], kind: "strip", x: b.x, z: b.z };
    }
  }
  return null;
}

/** Seconds allowed for a sit/mount walk: never tighter than SHORT_HOP_MIN_BUDGET_S. */
export function sitWalkBudgetS(routeM, straightM) {
  const m = Math.max(
    Number.isFinite(routeM) ? routeM : 0,
    Number.isFinite(straightM) ? straightM : 0,
    0
  );
  return Math.max(SHORT_HOP_MIN_BUDGET_S, Math.ceil(m / 0.25) + 4);
}

/**
 * After a take-owned sub-step fails, the next alternative or an honest
 * give-up. Pure: the vessel applies the action and writes the receipt.
 */
export function nextTakeSubstep(state) {
  const st = state || {};
  const n = (st.n | 0) + 1;
  const cap = Number.isFinite(st.cap) ? st.cap : TAKE_SUBSTEP_RETRY_CAP;
  const id = st.id || (st.target && st.target.id) || "it";
  if (n > cap) {
    return {
      n, action: "give-up",
      said: "could not reach the " + id + " after " + cap + " tries; no further reach this turn",
    };
  }
  const loco = st.loco || { x: 0, z: 0 };
  const face = st.face;
  const target = st.target;
  const opts = Object.assign({}, st.opts || {}, {
    excludeStands: st.failedStands || [],
    failedStand: st.failedStand,
  });
  if (face) {
    const edge = nextRoutableEdgeStand(loco, face, target, opts) || pickRoutableEdgeStand(loco, face, target, opts);
    if (edge && Number.isFinite(edge.x)) {
      const direct = sameSideDirectRoute(loco, edge, face, opts);
      const straight = Math.hypot(edge.x - (loco.x || 0), edge.z - (loco.z || 0));
      const around = Number.isFinite(edge.routeLen) && edge.routeLen > Math.max(2.0, straight * 3);
      if (direct || !around) {
        return { n, action: "mount", stand: edge, said: "trying another edge of the furniture to reach " + id };
      }
    }
  }
  const order = ["kneel", "lean", "crawl", "reach"];
  const want = order[Math.min(n - 1, order.length - 1)];
  if (want !== "reach") {
    return { n, action: want, said: want + "ing from here to reach " + id };
  }
  return { n, action: "reach", said: "reaching for the " + id + " from here" };
}

/** One scoot/crawl step length across a furniture top, metres. */
export const SURFACE_SCOOT_M = 0.30;

/**
 * A position on the furniture top that is closer to the target than
 * where she is, clamped to the top face. Used once she has mounted.
 */
export function onSurfaceCloserStand(loco, target, face, opts = {}) {
  if (!loco || !target || !face) return null;
  if (!Number.isFinite(loco.x) || !Number.isFinite(loco.z)
      || !Number.isFinite(target.x) || !Number.isFinite(target.z)) return null;
  const minX = Number(face.minX), maxX = Number(face.maxX);
  const minZ = Number(face.minZ), maxZ = Number(face.maxZ);
  if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || maxX <= minX || maxZ <= minZ) return null;
  const inset = Number.isFinite(opts.surfaceInset) ? opts.surfaceInset : 0.08;
  const step = Number.isFinite(opts.surfaceStep) ? opts.surfaceStep : SURFACE_SCOOT_M;
  const dx = target.x - loco.x, dz = target.z - loco.z;
  const d = Math.hypot(dx, dz);
  if (!(d > WALK_MOVE_M)) return null;
  const move = Math.min(step, Math.max(0, d - 0.02));
  let x = loco.x + (dx / Math.max(d, 1e-6)) * move;
  let z = loco.z + (dz / Math.max(d, 1e-6)) * move;
  x = Math.max(minX + inset, Math.min(maxX - inset, x));
  z = Math.max(minZ + inset, Math.min(maxZ - inset, z));
  const nextD = Math.hypot(x - target.x, z - target.z);
  if (Math.hypot(x - loco.x, z - loco.z) < WALK_MOVE_M) return null;
  if (!(nextD < d - 1e-4)) return null;
  return { x, z, dTarget: nextD, move, kind: "surface" };
}

/**
 * Next stand toward a target: a closer floor stand if one exists,
 * otherwise an on-surface scoot if she is already on the furniture,
 * otherwise a mount edge if the furniture under the target is mountable.
 * "No closer walkable stand" is only honest when none of these exist
 * (wr_ubs48_place1 10:34:23 gave up at 0.93 m while the bed was mountable).
 */
export function closerStandIncludingMount(loco, target, opts = {}) {
  if (!target || !Number.isFinite(target.x) || !Number.isFinite(target.z)) return null;
  const o = opts || {};
  const face = o.surfaceFace || o.face || (o.mountable && o.mountable.face) || null;
  if (!o.onSurface) {
    const floorWalk = walkStop(loco || { x: 0, z: 0 }, target, undefined, o);
    const floorDest = floorWalk ? effectiveWalkTo(loco || { x: 0, z: 0 }, floorWalk, o) : null;
    if (floorDest) return { kind: "floor", action: "walk", stand: floorDest };
  }
  if (o.onSurface) {
    const surf = face ? onSurfaceCloserStand(loco || { x: 0, z: 0 }, target, face, o) : null;
    if (surf) return { kind: "surface", action: "scoot", stand: surf, said: "crawling closer across the surface to reach " + ((target && target.id) || "it") };
    const edge = afterEdgePlan(loco, target, o);
    if (edge && edge.action && edge.action !== "give-up" && edge.action !== "walk") {
      return { kind: "surface", action: edge.action, stand: edge.stand || (loco && { x: loco.x, z: loco.z }) || null, plan: edge, said: edge.said };
    }
    return null;
  }
  if (o.mountable) {
    const mid = (o.mountable && (o.mountable.id || o.mountable)) || "the surface";
    const edge = face ? pickRoutableEdgeStand(loco || { x: 0, z: 0 }, face, target, o) : null;
    return {
      kind: "mount",
      action: "mount",
      stand: edge && Number.isFinite(edge.x) ? edge : null,
      mount: o.mountable,
      said: "climbing onto " + mid + " to reach " + ((target && target.id) || "it"),
    };
  }
  return null;
}

/**
 * A take of a target on or over furniture owns its mount / kneel / crawl
 * / reach / dismount sub-steps. A later take, seek, place, or drop for
 * that same target must not supersede them. A genuinely different
 * command still may. (wr_ubs48_place1 10:33:38: the take's own
 * walk-into-reach re-entry superseded the edge-mount sit 0.53 m from
 * its spot.)
 */
export function maySupersedeTakeSubstep(state = {}, incoming = {}) {
  const pend = state.pendingMountId
    || (state.pendingMountTake && state.pendingMountTake.id)
    || "";
  const act = String(state.intendedAct || "").toLowerCase();
  const verb = String(state.intendedVerb || "").toLowerCase();
  const sub = !!(pend
    || act === "sit" || act === "lie" || act === "kneel" || act === "crawl"
    || act === "scoot" || act === "lean"
    || ((verb === "sit" || verb === "lie") && state.ownedTakeId));
  if (!sub && !state.onSurfaceOwned) return true;
  const ownedId = String(pend || state.ownedTakeId || "");
  const newVerb = String(incoming.verb || incoming.action || "").toLowerCase().replace(/\s+/g, "_");
  const newId = incoming.id != null ? String(incoming.id) : "";
  const sameTarget = !ownedId || !newId || ownedId === newId;
  if ((newVerb === "take" || newVerb === "hand_contact" || newVerb === "pick"
      || newVerb === "seek" || newVerb === "approach" || newVerb === "look"
      || newVerb === "place" || newVerb === "drop" || newVerb === "put_down"
      || newVerb === "putdown") && sameTarget) return false;
  return true;
}
