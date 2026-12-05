/**
 * Seated rest support (staged, not applied).
 *
 * A supported seated posture — pelvis on a seat or chair collider, or
 * sitting on the floor — carries the hips, knees and trunk so those joints
 * can fall under FATIGUE_FLOOR and recover. Upright sitting does not carry
 * the neck or the arms. Standing, kneeling and an unsupported crouch are
 * unchanged.
 *
 * Seat records are either an axis-aligned box ({ min, max }) or a top plane
 * with a footprint ({ x, y, z, hx, hz }). y / max.y is the seat top.
 * Floor-level sits (top below SEAT_MIN_TOP) are omitted here; floorGeometry
 * already treats pelvisNearFloor as sitting.
 */

export const SEAT_Y_SLOP = 0.10;
export const SEAT_HIP_BAND = 0.28;   // same scale as pelvisNearFloor vs leg
export const SEAT_ANCHOR_Y_MIN = 0.2;
export const SEAT_ANCHOR_Y_MAX = 0.85;
export const SEAT_MIN_TOP = 0.15;
export const SEATED_JOINT = /Hip|Knee|^trunk$/;

export function seatCarriesJoint(joint) {
  return SEATED_JOINT.test(String(joint || ""));
}

export function seatSupportRestOn(settings) {
  if (!settings || settings.loaded !== true) return true;
  return settings.seat_support_rest !== false;
}

/** True when the hip centre is on this seat collider. */
export function hipsOnSeatCollider(hips, seat, leg) {
  if (!hips || !seat || !(leg > 0)) return false;
  if (![hips.x, hips.y, hips.z].every(Number.isFinite)) return false;
  let top, minX, maxX, minZ, maxZ;
  if (seat.min && seat.max
      && [seat.min.x, seat.min.z, seat.max.x, seat.max.y, seat.max.z].every(Number.isFinite)) {
    top = seat.max.y;
    minX = Math.min(seat.min.x, seat.max.x);
    maxX = Math.max(seat.min.x, seat.max.x);
    minZ = Math.min(seat.min.z, seat.max.z);
    maxZ = Math.max(seat.min.z, seat.max.z);
  } else if ([seat.x, seat.y, seat.z].every(Number.isFinite)) {
    const hx = Number.isFinite(seat.hx) && seat.hx > 0 ? seat.hx : 0.3;
    const hz = Number.isFinite(seat.hz) && seat.hz > 0 ? seat.hz : hx;
    top = seat.y;
    minX = seat.x - hx; maxX = seat.x + hx;
    minZ = seat.z - hz; maxZ = seat.z + hz;
  } else {
    return false;
  }
  if (hips.x < minX || hips.x > maxX || hips.z < minZ || hips.z > maxZ) return false;
  const band = (Number.isFinite(leg) ? leg : 0.8) * SEAT_HIP_BAND;
  return hips.y >= top - SEAT_Y_SLOP && hips.y <= top + band;
}

/** Set pelvisOnSeat / seated / seatId on a floorGeometry object. */
export function applySeatGeometry(g, hips, seats, leg) {
  if (!g) return g;
  g.pelvisOnSeat = false;
  g.seatId = null;
  if (Array.isArray(seats)) {
    for (const seat of seats) {
      if (hipsOnSeatCollider(hips, seat, leg)) {
        g.pelvisOnSeat = true;
        g.seatId = seat && seat.id ? seat.id : null;
        break;
      }
    }
  }
  // Floor sitting is a supported seat too; reclined lying is not "seated".
  g.seated = !!(g.pelvisOnSeat || (g.pelvisNearFloor && !g.reclined));
  return g;
}

/**
 * Build a seat record from a room thing that has use.sit.
 * Skips floor-level sits (trees on the grass): pelvisNearFloor covers those.
 */
export function seatFromThing(th) {
  if (!th || !th.use || !th.use.sit) return null;
  const sit = th.use.sit;
  const pos = th.object3d && th.object3d.position;
  const at = sit.at || pos;
  if (!at || !Number.isFinite(at.x) || !Number.isFinite(at.z)) return null;
  const surfaceY = Number.isFinite(sit.surfaceY) ? sit.surfaceY : 0;
  const anchorY = pos && Number.isFinite(pos.y) ? pos.y : null;
  let top = surfaceY;
  if (Number.isFinite(anchorY) && anchorY >= SEAT_ANCHOR_Y_MIN && anchorY <= SEAT_ANCHOR_Y_MAX) {
    top = Math.max(top, anchorY);
  }
  if (!(top >= SEAT_MIN_TOP)) return null;
  const r = Number.isFinite(th.radius) && th.radius > 0 ? th.radius : 0.3;
  return { id: th.id || null, x: at.x, y: top, z: at.z, hx: r, hz: r };
}

export function seatsFromThings(things) {
  const out = [];
  if (!Array.isArray(things)) return out;
  for (const th of things) {
    const s = seatFromThing(th);
    if (s) out.push(s);
  }
  return out;
}

export default {
  SEAT_Y_SLOP, SEAT_HIP_BAND, SEATED_JOINT,
  seatCarriesJoint, seatSupportRestOn, hipsOnSeatCollider,
  applySeatGeometry, seatFromThing, seatsFromThings,
};
