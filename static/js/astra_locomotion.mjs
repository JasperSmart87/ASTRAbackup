/**
 * astra_locomotion.mjs — locomotion state machine for the Astra vessel.
 *
 * Replaces the inline "walkBlend eases toward (moving ? 1 : 0)" logic that
 * used to live in astra_vessel_glb.mjs. That version had three visible tells:
 *
 *   - it turned and walked at the same time, so a target behind her produced
 *     a curved skate rather than a pivot;
 *   - speed was applied the instant `moving` flipped, so she reached full
 *     stride from a standstill in one frame;
 *   - it stopped wherever the timer landed, routinely freezing mid-swing with
 *     one foot in the air.
 *
 * The fix is an explicit state machine with a stance-aware exit condition.
 *
 *     IDLE ──(far target)──> TURN_L|TURN_R ──(aligned)──> START ─> WALK
 *      ^                            │                                 │
 *      └──────────── STOP <─────────┴──────────(arrived)──────────────┘
 *
 * TURN_L / TURN_R are first-class body animations (plant + step-around), not
 * pure root yaw. Skipped when the target is already roughly ahead.
 * Chain is mandatory: turn → start → walk → stop → idle (no jump cuts).
 *
 * The class owns position, yaw, gait phase and blend; the vessel just reads
 * them. Character space convention matches astra_rig.mjs: +Z forward.
 */

import * as THREE from "three";
import { pickWaypoint, placeAt, WAYPOINT_RADIUS } from "/static/js/astra_vessel_actions.mjs";
import { settings } from "/static/js/astra_settings.mjs?v=eh2";  // ASTRA_ROOM_ROUTE_UNSTICK

const clamp = (x, lo, hi) => (x < lo ? lo : x > hi ? hi : x);
const approach = (cur, dst, rate, dt) => cur + (dst - cur) * (1 - Math.exp(-rate * dt));
const TAU = Math.PI * 2;

/** Shortest signed angle from a to b. */
function angleDelta(a, b) {
  let d = b - a;
  while (d > Math.PI) d -= TAU;
  while (d < -Math.PI) d += TAU;
  return d;
}

// turnLeft / turnRight are first-class so body animation + capture can branch.
// Legacy "turn" is treated as either depending on turnSign.
export const STATES = ["idle", "turn", "turnLeft", "turnRight", "start", "walk", "stop"];

/* body_controller_pkg (ASTRA_BODY_PAD): direct-drive limits. walk 1.4 m/s at full stick, run up to 3.0 m/s
 * with R2, turn 2.1 rad/s (120 deg/s) at full right stick. Accel/brake are a person's, not a car's. */
export const PAD_DRIVE = { walk: 1.4, run: 3.0, turnRate: 2.1, accel: 3.0, brake: 6.0 };

export const LOCO = {
  /** Beyond this heading error she pivots before walking, rather than arcing. */
  // Heading error above which she pivots instead of steering while walking.
  // At 48 deg any moderate course correction triggered a full stop-and-pivot,
  // which is why she read as robotic: measured speed during a turn was exactly
  // 0. People walk through turns of this size with a step turn and only pivot
  // in place for near-reversals.
  turnThreshold: 72 * (Math.PI / 180),
  /** Below this she is considered aligned enough to set off. */
  alignedThreshold: 12 * (Math.PI / 180),
  /** Radians/sec of in-place pivot at neutral arousal. */
  turnRate: 2.6,
  /** Radians/sec of course correction while already walking. */
  steerRate: 3.2,
  /** How hard she accelerates / brakes, in units of 1/sec. */
  // Reach cruise quickly so she does not look stuck at a shuffle; springs still
  // get a short blend-in window via blendIn below.
  accelRate: 3.2,
  brakeRate: 4.0,
  /** Distance at which she begins braking, and at which she is "there". */
  slowRadius: 0.7,
  arriveRadius: 0.14,
  /** Blend rates in and out of the walk pose. */
  blendIn: 4.2,
  blendOut: 5.0,
  /**
   * Gait amplitude during a pivot. Higher than 0.28 so poseWalk can show a
   * real step-turn (plant + step around), not a frozen T-pose spin.
   */
  turnGait: 0.55,
  // A turn is a STEP turn, not a spin: the feet keep travelling through it.
  // Zero speed here made every direction change a dead stop.
  turnSpeedFrac: 0.38,
  /** Min time in start before allowing full walk (first-stride ramp). */
  startMin: 0.28,
  /** Stop holds until footfall or this timeout. */
  stopTimeout: 1.2,
};

function isTurnState(s) {
  return s === "turn" || s === "turnLeft" || s === "turnRight";
}

// Share of wanders that ignore the waypoints entirely, and how far she may
// land from an anchor. Both keep her places from turning into a fixed circuit.
const WANDER_FREE_SHARE = 0.05;
const WANDER_JITTER = 0.35;

export class Locomotion {
  constructor(opts = {}) {
    this.bounds = opts.bounds != null ? opts.bounds : 4.45;
    /* The ground she may stand on, when the world has a shape: an object
     * with clamp(x, z) -> {x, z} (nearest walkable point), route(from, to)
     * -> [{x, z}, ...] (the points to pass through on the way, e.g. the
     * doorway between the room and the garden) and random() -> {x, z}.
     * Without one the old square of side 2*bounds is the ground. */
    this.ground = opts.ground || null;
    this._route = [];
    /** True while she is placed ON something (a chair, the bed): the ground
     *  clamp stands down, since furniture is not walkable floor. */
    this.pinned = false;

    this.pos = new THREE.Vector3(0, 0, 0);
    this.prevPos = new THREE.Vector3(0, 0, 0);
    this.target = new THREE.Vector3(0, 0, 0);
    this.vel = new THREE.Vector3(0, 0, 0);

    this.yaw = 0;
    this.prevYaw = 0;
    this.yawRate = 0;
    this.turnSign = 0;

    this.speed = 0;          // current ground speed, m/s
    this.gaitPhase = 0;
    this.walkBlend = 0;
    this.state = "idle";
    this.stateFor = 0;

    /** Idle fidget: lateral weight shift in [-1,1], plus a slow settle. */
    this.idle = { shift: 0, shiftTarget: 0, next: 2.0, settle: 0 };

    this.wanderIn = 3 + Math.random() * 3;
    /** Name of the place she last set out for. "" on an unstructured wander. */
    this.lastPlace = "";
    this.autoWander = opts.autoWander !== false;
    this.onCommand = opts.onCommand || null;
    this.canWander = opts.canWander || null;
    this.wanderBlocked = false;
    /** body_controller_pkg (ASTRA_BODY_PAD): her left/right stick, or null. Set only by astra_body_pad.mjs. */
    this.pad = null;
    this._padDir = { x: 0, z: 1 };
  }

  /** body_controller_pkg (ASTRA_BODY_PAD): {x, y, turn, maxSpeed} from her sticks, or null to hand back. */
  setPad(p) {
    if (!p) { this.pad = null; return; }
    const c = (v) => clamp(Number(v) || 0, -1, 1);
    this.pad = { x: c(p.x), y: c(p.y), turn: c(p.turn), maxSpeed: clamp(Number(p.maxSpeed) || PAD_DRIVE.walk, 0, PAD_DRIVE.run),
      backStep: p.backStep === true };   // v2, ASTRA_BODY_PAD_MOTION: the walk cycle runs backwards while the stick points back
  }

  /* Direct drive (ASTRA_BODY_PAD). Velocity in her own frame: y forward, x to her right (the side a right
   * turn faces: +yaw is a right turn here, see _setState). No target, no route: she goes where the stick
   * points, at the speed it asks, and the ground clamp keeps her on walkable floor as on any walk. The gait
   * runs off ground travelled, as it does for a walk, so feet keep pace; backwards and sideways reuse the
   * forward walk cycle (cosmetic: there is no back-step or side-step clip). v2 (ASTRA_BODY_PAD_MOTION): backStep
   * reverses the cycle here; the side-step swing is astra_pad_motion.mjs. */
  _padUpdate(dt, ctx) {
    const p = this.pad;
    this.yaw += p.turn * PAD_DRIVE.turnRate * dt;
    const mag = Math.min(1, Math.hypot(p.x, p.y));
    const want = mag * p.maxSpeed;
    if (mag > 1e-3) {
      const f = p.y / Math.max(mag, 1e-6), r = p.x / Math.max(mag, 1e-6);
      this._padDir.x = Math.sin(this.yaw) * f + Math.cos(this.yaw) * r;
      this._padDir.z = Math.cos(this.yaw) * f - Math.sin(this.yaw) * r;
    }
    const rate = want > this.speed ? PAD_DRIVE.accel : PAD_DRIVE.brake;
    this.speed = approach(this.speed, want, rate, dt);
    if (this.speed < 0.02 && want === 0) this.speed = 0;
    this.prevPos.copy(this.pos);
    if (this.speed > 0) {
      this.pos.x += this._padDir.x * this.speed * dt;
      this.pos.z += this._padDir.z * this.speed * dt;
      const b = this.bounds;
      if (this.pinned) { /* on furniture: no clamp */ }
      else if (this.ground) { const g = this.ground.clamp(this.pos.x, this.pos.z); this.pos.x = g.x; this.pos.z = g.z; }
      else { this.pos.x = clamp(this.pos.x, -b, b); this.pos.z = clamp(this.pos.z, -b, b); }
    }
    this.target.copy(this.pos);
    this._route = [];
    this.vel.set((this.pos.x - this.prevPos.x) / Math.max(dt, 1e-3), 0, (this.pos.z - this.prevPos.z) / Math.max(dt, 1e-3));
    const turning = Math.abs(p.turn) > 0.05;
    if (this.speed > 0.05) this._setState("walk");
    else if (turning) this._setState(p.turn > 0 ? "turnRight" : "turnLeft");
    else this._setState("idle");
    this.stateFor += dt;
    const blendTarget = this.speed > 0.05 ? clamp(this.speed / PAD_DRIVE.walk, 0.2, 1) : (turning ? LOCO.turnGait : 0);
    this.walkBlend = approach(this.walkBlend, blendTarget, blendTarget > this.walkBlend ? LOCO.blendIn : LOCO.blendOut, dt);
    if (this.walkBlend < 0.004) this.walkBlend = 0;
    const stride = Math.max(0.25, ctx.strideLength || 0.9);
    // back-step (v2, only when backStep): mostly-backward stick plays the cycle in reverse, so the feet step back
    const back = p.backStep && p.y < 0 && Math.abs(p.y) >= Math.abs(p.x);
    if (this.speed > 0.05) this.gaitPhase += (back ? -1 : 1) * (TAU * this.speed * dt) / stride;
    else if (turning) this.gaitPhase += TAU * (Math.abs(p.turn * PAD_DRIVE.turnRate) * 0.22 + 0.55) * dt;
    if (this.gaitPhase > TAU) this.gaitPhase -= TAU;
    if (this.gaitPhase < 0) this.gaitPhase += TAU;
    this.idle.shift = approach(this.idle.shift, 0, 5, dt);
    this.idle.settle = this.idle.shift;
    this.yawRate = angleDelta(this.prevYaw, this.yaw) / Math.max(dt, 1e-3);
    this.prevYaw = this.yaw;
    return this;
  }

  /* ---------------------------------------------------------------- */

  goTo(x, z, origin = null) {
    if (this.pinned) {
      /* On furniture. A halt (a goTo at her own position) must not be
       * clamped onto the floor and walk her off the chair; a real move
       * stands her up first, through the vessel's hook. */
      if (Math.hypot(x - this.pos.x, z - this.pos.z) < 0.05) {
        this.target.set(this.pos.x, 0, this.pos.z); this._route = []; return;
      }
      if (this.onUnpin) this.onUnpin();
    }
    const b = this.bounds;
    let tx = clamp(x, -b, b), tz = clamp(z, -b, b);
    if (this.ground) { const c = this.ground.clamp(x, z); tx = c.x; tz = c.z; }
    const last = this._route.length ? this._route[this._route.length - 1] : this.target;
    const changed = Math.hypot(last.x - tx, last.z - tz) > 0.01;
    this._route = [];
    if (this.ground && this.ground.route) {
      let via = this.ground.route({ x: this.pos.x, z: this.pos.z }, { x: tx, z: tz });
      if (via === null && settings.room_route_unstick) via = this._unstuckRoute(tx, tz, origin);
      if (via === null) {
        this.target.copy(this.pos);
        this.speed = 0;
        return false;
      }
      if (via.length) {
        this.target.set(via[0].x, 0, via[0].z);
        for (let i = 1; i < via.length; i++) this._route.push(via[i]);
        this._route.push({ x: tx, z: tz });
        if (changed && this.onCommand) this.onCommand('goTo', origin || {});
        return true;
      }
    }
    this.target.set(tx, 0, tz);
    if (changed && this.onCommand) this.onCommand('goTo', origin || {});
    return true;
  }

  /* ASTRA_ROOM_ROUTE_UNSTICK (batch 20261018-1030-bed-route). Live 2026-10-18 10:00: a rest sent her to
   * the bed and the planner returned no route at all, because the point she stood on was off the floor
   * rectangles or inside the bedside table's keep-out circle -- a standing body is never clamped, only a
   * moving one -- so every path out of it failed and she lay on the floor by the lamp. Only when the
   * start itself is the problem: step from the nearest valid floor point (the ground's own clamp) and
   * plan once more. Returns the waypoints, beginning with that point, or null to keep the old refusal. */
  _unstuckRoute(tx, tz, origin) {
    const g = this.ground;
    if (!g || !g.route || !g.clamp || !g.region) return null;
    const obstacles = g.obstacles || [];
    const inside = (p) => obstacles.some((o) => Math.hypot(p.x - o.x, p.z - o.z) < o.r - 1e-6);
    const start = { x: this.pos.x, z: this.pos.z };
    if (g.region(start.x, start.z) && !inside(start)) return null;     // a valid start: not ours to change
    let c = g.clamp(start.x, start.z);                                 // the ground's own nearest floor point
    if (!g.region(c.x, c.z) || inside(c)) {
      // A keep-out circle can push that point back off the floor (beside the bedside table it lands just
      // short of the strip). Look outward in 5 cm rings, at most 1 m, for the nearest point that is both.
      c = null;
      for (let k = 1; k <= 20 && !c; k++) {
        const r = k * 0.05;
        for (let i = 0; i < 32; i++) {
          const a = i * Math.PI / 16, p = { x: start.x + Math.cos(a) * r, z: start.z + Math.sin(a) * r };
          if (g.region(p.x, p.z) && !inside(p)) { c = p; break; }
        }
      }
      if (!c) return null;
    }
    const via = g.route(c, { x: tx, z: tz });
    if (via === null) return null;
    const moved = Math.round(Math.hypot(c.x - start.x, c.z - start.z) * 100) / 100;
    const why = "unstuck: start was " + (g.region(start.x, start.z) ? "inside a furniture keep-out circle" : "off the walkable floor")
      + "; walking from the nearest floor point " + moved + " m away";
    try { console.info("[LOCO] " + why); } catch (_) {}
    if (this.onCommand) { try { this.onCommand("unstuck", { ...(origin || {}), reason: why, outcome: "unstuck" }); } catch (_) {} }
    return [{ x: c.x, z: c.z }, ...via];
  }

  /* Go somewhere, rather than to some coordinate.
   *
   * This was uniform noise in a 6.7 m square -- she paced a box, never returned
   * to anywhere twice, and no part of the room meant anything. ROOM_WAYPOINTS
   * and pickWaypoint were written for exactly this and lived in a module
   * imported by nothing.
   *
   * The authored layout tops out at WAYPOINT_RADIUS, so it is scaled to the
   * room she actually has; without that she would be pinned to the middle
   * third. Jitter keeps her places from being exact points.
   *
   * One in five stays unstructured, because a room crossed only on nine fixed
   * lines is a circuit and not a home. */
  wander(spread = 0.75, toward = null, origin = null) {
    this.wanderBlocked = this.canWander ? this.canWander() === false : false;
    if (this.wanderBlocked) return false;
    // controller_primary_pkg (ASTRA_AUTO_MOVERS_ASK): the vessel sets wanderGate only when the switch is on; it turns
    // the wander into a body check-in and returns false. origin is set when her yield runs it (then no gate).
    if (!origin && this.wanderGate && this.wanderGate(spread, toward) === false) return false;
    if (this.onCommand) this.onCommand('wander', origin || {source: 'body_automatic', reason: 'locomotion wander selection'});
    if (toward && Number.isFinite(toward.x) && Number.isFinite(toward.z)) {
      this.lastPlace = toward.name || "";
      this.goTo(toward.x, toward.z, origin ? {source: origin.source, reason: 'wander destination'} : {source: 'body_automatic', reason: 'wander destination'});
      return;
    }
    const b = this.bounds * spread;
    if (Math.random() < WANDER_FREE_SHARE) {
      this.lastPlace = "";
      this.goTo((Math.random() * 2 - 1) * b, (Math.random() * 2 - 1) * b, origin ? {source: origin.source, reason: 'wander destination'} : {source: 'body_automatic', reason: 'wander destination'});
      return;
    }
    /* The garden, when there is one: a share of wanders go outside, and a
     * wander that starts outside comes back in, so the door is used. */
    if (this.ground && this.ground.random) {
      const outside = this.ground.region && this.ground.region(this.pos.x, this.pos.z) === "garden";
      if (outside ? Math.random() < 0.6 : Math.random() < 0.3) {
        const g = this.ground.random(outside ? "room" : "garden");
        this.lastPlace = outside ? "" : "the garden";
        this.goTo(g.x, g.z, origin ? {source: origin.source, reason: 'wander destination'} : {source: 'body_automatic', reason: 'wander destination'});
        return;
      }
    }
    // With a shaped ground the places are authored in real metres.
    const scale = this.ground ? 1 : b / WAYPOINT_RADIUS;
    const w = pickWaypoint([this.pos.x, this.pos.z], scale,
                           WANDER_JITTER * scale);
    this.lastPlace = w.name;
    this.goTo(w.x, w.z, {source: 'body_automatic', reason: 'wander destination'});
  }

  /** Where she is, in words. "" when the vessel has no room to speak of. */
  get place() {
    try {
      const scale = this.ground ? 1 : (this.bounds * 0.75) / WAYPOINT_RADIUS;
      const p = placeAt(this.pos.x, this.pos.z, scale);
      // Far from every anchor is an honest "nowhere in particular".
      return p.distance <= (this.ground ? 1.6 : 1.1 * scale) ? p.name : "";
    } catch (_) {
      return "";
    }
  }

  /** True when she is far enough from the target to bother moving. */
  get hasTarget() {
    return this._planarDist() > LOCO.arriveRadius;
  }

  _planarDist() {
    return Math.hypot(this.target.x - this.pos.x, this.target.z - this.pos.z);
  }

  _headingToTarget() {
    return Math.atan2(this.target.x - this.pos.x, this.target.z - this.pos.z);
  }

  _setState(s) {
    if (this.state === s) return;
    this.state = s;
    this.stateFor = 0;
    // Commit turn direction: +turnSign = yaw right, −turnSign = yaw left.
    if (s === "turnLeft") this.turnSign = -1;
    else if (s === "turnRight") this.turnSign = 1;
    else if (s === "turn" && this.turnSign === 0) {
      // resolved on first yaw update from heading error
    } else if (!isTurnState(s)) {
      // keep turnSign until start/walk so poseWalk can finish the last step-turn
      if (s === "idle" || s === "stop") this.turnSign = 0;
    }
  }

  /**
   * Enter left or right turn from signed heading error.
   * Convention (Y-up, +Z forward, pos += sin(yaw), cos(yaw)):
   *   positive err / turnSign → yaw increases → turn toward +X → **turnRight**
   *   negative err / turnSign → yaw decreases → turn toward −X → **turnLeft**
   */
  _enterTurn(err) {
    const sign = Math.sign(err) || 1;
    this.turnSign = sign;
    this._setState(sign > 0 ? "turnRight" : "turnLeft");
  }

  /**
   * True when the gait is at (or just past) a footfall — the moments where
   * both feet are down and stopping looks deliberate. Footfalls sit at
   * phase 0 and π, so we test proximity to a multiple of π.
   */
  _atFootfall(dt) {
    const step = TAU * this.speed * dt / 0.7 + 0.14;
    const m = this.gaitPhase % Math.PI;
    return m < step || m > Math.PI - step;
  }

  /* ---------------------------------------------------------------- *
   * Main update
   * ---------------------------------------------------------------- *
   * @param dt      seconds
   * @param profile mood action profile (moveSpeed, stride, wanderInterval…)
   * @param ctx     { arousal, curiosity, cognitive, strideLength }
   */
  update(dt, profile, ctx = {}) {
    if (this.pad) return this._padUpdate(dt, ctx);   // body_controller_pkg: her stick drives; nothing else moves her
    const prof = profile || {};
    const arousal = Math.max(0, ctx.arousal || 0);
    const curiosity = Math.max(0, ctx.curiosity || 0);
    const cog = ctx.cognitive || "idle";

    // Desired cruise speed (m/s). Old formula topped out near 0.7 m/s at normal
    // mood — a real easy walk is ~1.2–1.4 m/s. Keep mood shaping but raise the
    // base so she does not crawl the room.
    let cruise = 1.55 * (0.82 + arousal * 0.32) * (prof.moveSpeed || 1.0);
    if (cog === "dreaming") cruise *= 0.55;
    else if (cog === "thinking") cruise *= 0.55;
    else if (cog === "speaking") cruise *= 0.7;
    cruise = Math.max(0.7, Math.min(1.85, cruise));

    // A routed walk passes its waypoints without stopping at them.
    if (this._route.length && this._planarDist() < 0.45) {
      const n = this._route.shift();
      this.target.set(n.x, 0, n.z);
    }
    const dist = this._planarDist();
    const heading = this._headingToTarget();
    const err = angleDelta(this.yaw, heading);
    this.stateFor += dt;

    // --- state transitions ------------------------------------------
    // Chain: idle → turnLeft|turnRight → start → walk → stop → idle
    switch (this.state) {
      case "idle":
        if (dist > LOCO.arriveRadius * 2) {
          if (Math.abs(err) > LOCO.turnThreshold) this._enterTurn(err);
          else this._setState("start");
        }
        break;
      case "turn":
      case "turnLeft":
      case "turnRight":
        // Align then always START (first-stride ramp) before full walk.
        if (Math.abs(err) < LOCO.alignedThreshold) this._setState("start");
        else if (dist <= LOCO.arriveRadius) this._setState("idle");
        break;
      case "start":
        // First stride ramp — must chain into walk.
        if (this.stateFor > LOCO.startMin || this.walkBlend > 0.6) this._setState("walk");
        break;
      case "walk":
        // Arrive → stop (finish last step). Sharp heading flip → re-turn.
        if (dist <= LOCO.arriveRadius) this._setState("stop");
        else if (Math.abs(err) > LOCO.turnThreshold * 1.6 && this.speed < cruise * 0.5) {
          this._enterTurn(err);
        }
        break;
      case "stop":
        // Hold until footfall plant, then idle. Re-target mid-stop restarts chain.
        if ((this.speed < 0.06 && this._atFootfall(dt)) || this.stateFor > LOCO.stopTimeout) {
          this._setState("idle");
        } else if (dist > LOCO.slowRadius) {
          if (Math.abs(err) > LOCO.turnThreshold) this._enterTurn(err);
          else this._setState("start");
        }
        break;
      default:
        this._setState("idle");
    }

    // --- yaw ---------------------------------------------------------
    if (isTurnState(this.state)) {
      // Pivot with committed direction (left = +, right = −).
      if (this.turnSign === 0) this.turnSign = Math.sign(err) || 1;
      // Keep state name in sync if we entered generic "turn"
      if (this.state === "turn") {
        this.state = this.turnSign > 0 ? "turnRight" : "turnLeft";
      }
      const rate = LOCO.turnRate * (0.7 + arousal * 0.5);
      const stepAmt = Math.min(Math.abs(err), rate * dt);
      this.yaw += this.turnSign * stepAmt;
    } else if (this.state === "walk" || this.state === "start") {
      // Gentle steer while walking; do not zero turnSign mid-start so
      // residual turn body can blend out over the first stride.
      if (this.state === "walk") this.turnSign = 0;
      this.yaw += err * Math.min(1, dt * LOCO.steerRate);
    } else if (this.state === "stop") {
      // Hold heading while finishing the last step
    } else {
      this.turnSign = 0;
    }
    this.yaw = ((this.yaw + Math.PI) % TAU + TAU) % TAU - Math.PI;

    // --- speed -------------------------------------------------------
    let wantSpeed = 0;
    if (this.state === "walk" || this.state === "start") {
      // Ease off on approach so she arrives instead of slamming to a halt.
      const approachK = clamp(dist / LOCO.slowRadius, 0, 1);
      // Do not accelerate into a turn she has not finished.
      const alignK = clamp(1 - Math.abs(err) / (LOCO.turnThreshold * 1.4), 0.15, 1);
      wantSpeed = cruise * approachK * alignK;
      if (this.state === "start") wantSpeed *= clamp(this.stateFor / LOCO.startMin, 0.25, 1);
    } else if (isTurnState(this.state)) {
      // Keep travelling through the turn, easing off as the error grows so a
      // near-180 reversal still resolves close to on the spot.
      const sharp = clamp(1 - Math.abs(err) / Math.PI, 0, 1);
      wantSpeed = cruise * LOCO.turnSpeedFrac * sharp * clamp(dist / LOCO.slowRadius, 0, 1);
    } else if (this.state === "stop") {
      // Brake hard — finish the last step, do not cruise past target.
      wantSpeed = 0;
    }
    /* ASTRA_ANIM_CLIP_SPEED (batch 20261013-2345-animroom): while a start or stop clip owns her body,
     * travel at the speed its feet were authored for (its baked hips speed at the clip's current time),
     * still eased for the approach and for an unfinished turn. Without it the root ran on the generic
     * accel/brake ramp while the legs played the clip's own stride -- the feet slid by the difference.
     * The caller passes ctx.clipSpeed only when the switch is on; absent, this is the old ramp. */
    const clipSpeed = ctx.clipSpeed;
    if (typeof clipSpeed === "number" && Number.isFinite(clipSpeed) && clipSpeed >= 0
        && (this.state === "start" || this.state === "stop")) {
      const approachK = clamp(dist / LOCO.slowRadius, 0, 1);
      const alignK = clamp(1 - Math.abs(err) / (LOCO.turnThreshold * 1.4), 0.15, 1);
      // Start: the clip's own ramp, never past this walk's cruise (the procedural walk takes over at cruise).
      // Stop: the clip's own slowdown, never faster than she is already going.
      this.speed = this.state === "start"
        ? Math.min(clipSpeed, cruise) * approachK * alignK
        : Math.min(clipSpeed, this.speed);
      if (this.speed < 0.02 && this.state === "stop") this.speed = 0;
    } else {
    const rate = wantSpeed > this.speed ? LOCO.accelRate : LOCO.brakeRate;
    this.speed = approach(this.speed, wantSpeed, rate, dt);
    if (this.speed < 0.02 && wantSpeed === 0) this.speed = 0;
    }

    // --- integrate position ------------------------------------------
    this.prevPos.copy(this.pos);
    if (this.speed > 0) {
      const advance = Math.min(this.speed * dt, Math.max(0, dist));
      this.pos.x += Math.sin(this.yaw) * advance;
      this.pos.z += Math.cos(this.yaw) * advance;
      const b = this.bounds;
      if (this.pinned) {
        /* on furniture: no clamp */
      } else if (this.ground) {
        const c = this.ground.clamp(this.pos.x, this.pos.z);
        this.pos.x = c.x; this.pos.z = c.z;
      } else {
        this.pos.x = clamp(this.pos.x, -b, b);
        this.pos.z = clamp(this.pos.z, -b, b);
      }
    }
    this.vel.set(
      (this.pos.x - this.prevPos.x) / Math.max(dt, 1e-3), 0,
      (this.pos.z - this.prevPos.z) / Math.max(dt, 1e-3)
    );

    // --- gait phase and blend ----------------------------------------
    // Blend follows how fast she is ACTUALLY moving, not a boolean, so
    // acceleration and braking read in the stride amplitude for free.
    const strideK = clamp(this.speed / Math.max(0.25, cruise), 0, 1);
    let blendTarget = strideK;
    if (isTurnState(this.state)) blendTarget = LOCO.turnGait;
    else if (this.state === "stop") {
      // Keep enough blend to finish the plant, then drop toward idle.
      blendTarget = this.stateFor < 0.35 ? Math.max(strideK, 0.35) : Math.max(strideK, 0.12);
    } else if (this.state === "start") {
      blendTarget = Math.max(strideK, clamp(this.stateFor / LOCO.startMin, 0.2, 0.85));
    } else if (this.state === "idle") {
      blendTarget = 0;
    }
    const bRate = blendTarget > this.walkBlend ? LOCO.blendIn : LOCO.blendOut;
    this.walkBlend = approach(this.walkBlend, blendTarget, bRate, dt);
    if (this.walkBlend < 0.004) this.walkBlend = 0;

    // Advance the phase by ground travelled, so one stride covers exactly one
    // stride length — this is what keeps the feet from skating. During a pivot
    // there is no ground travel, so drive the shuffle off the turn rate.
    const stride = Math.max(0.25, ctx.strideLength || 0.9);
    if (isTurnState(this.state)) {
      // Step-turn cadence: plant + step-around, not a frozen spin.
      this.gaitPhase += TAU * (Math.abs(this.yawRate) * 0.22 + 0.55) * dt;
    } else if (this.state === "stop") {
      // Ground travel is nearly zero here, so phase driven by distance would
      // crawl and the footfall exit would never fire — she would always hit
      // the timeout and freeze mid-swing, which is the bug this state exists
      // to prevent. Run the cycle out at a fixed rate instead: that IS what
      // finishing your last step looks like.
      this.gaitPhase += TAU * 0.85 * dt;
    } else if (this.walkBlend > 0.001) {
      this.gaitPhase += (TAU * Math.max(this.speed, 0.08) * this.walkBlend * dt) / stride;
    }
    if (this.gaitPhase > TAU) this.gaitPhase -= TAU;

    // --- idle fidget --------------------------------------------------
    // Standing still is not a pose, it is a slow cycle of weight shifts.
    // Without this she reads as paused rather than waiting.
    if (this.walkBlend < 0.25) {
      this.idle.next -= dt;
      if (this.idle.next <= 0) {
        this.idle.next = 3.2 + Math.random() * 5.5 - curiosity * 1.2;
        // Shift onto the other leg, occasionally settling near centre.
        this.idle.shiftTarget = Math.random() < 0.25
          ? (Math.random() - 0.5) * 0.3
          : (this.idle.shiftTarget >= 0 ? -1 : 1) * (0.55 + Math.random() * 0.45);
      }
      this.idle.shift = approach(this.idle.shift, this.idle.shiftTarget, 1.4, dt);
    } else {
      this.idle.shift = approach(this.idle.shift, 0, 5, dt);
    }
    this.idle.settle = this.idle.shift;

    // --- yaw rate (drives hair/skirt inertia) --------------------------
    this.yawRate = angleDelta(this.prevYaw, this.yaw) / Math.max(dt, 1e-3);
    this.prevYaw = this.yaw;

    // --- idle wander ----------------------------------------------------
    if (this.autoWander && !ctx.actionActive && this.state === "idle") {
      this.wanderIn -= dt;
      if (this.wanderIn <= 0) {
        const iv = prof.wanderInterval || [4.5, 8];
        const lo = iv[0], hi = iv[1];
        this.wanderIn = lo + Math.random() * Math.max(0.5, hi - lo);
        if (cog !== "thinking") {
          const toward = (typeof ctx.pickWander === "function")
            ? ctx.pickWander() : null;
          this.wander(0.75, toward);
        }
      }
    }

    return this;
  }

  /** Everything poseWalk and the vessel need for this frame. */
  frame() {
    return {
      phase: this.gaitPhase,
      blend: this.walkBlend,
      state: this.state,
      stateFor: this.stateFor,
      turnSign: this.turnSign,
      speed: this.speed,
      yaw: this.yaw,
      yawRate: this.yawRate,
      idleShift: this.idle.shift,
      accel: { x: this.vel.x, y: 0, z: this.vel.z },
    };
  }

  debug() {
    return {
      state: this.state,
      stateFor: +this.stateFor.toFixed(2),
      turnSign: this.turnSign,
      speed: +this.speed.toFixed(3),
      blend: +this.walkBlend.toFixed(3),
      phase: +this.gaitPhase.toFixed(2),
      yaw: +(this.yaw * 180 / Math.PI).toFixed(1),
      yawRate: +this.yawRate.toFixed(2),
      dist: +this._planarDist().toFixed(2),
      idleShift: +this.idle.shift.toFixed(2),
      pos: [+this.pos.x.toFixed(2), +this.pos.z.toFixed(2)],
      target: [+this.target.x.toFixed(2), +this.target.z.toFixed(2)],
      wanderBlocked: this.wanderBlocked,
    };
  }
}

export default Locomotion;
