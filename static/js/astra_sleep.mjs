/**
 * astra_sleep.mjs — restless sleep for the VRM vessel.
 *
 * The pose library holds a single `sleep` shape indefinitely, which reads as a
 * corpse rather than a sleeper. Nobody holds one position for hours: a normal
 * night involves a dozen or more major postural shifts, most of them side-to-
 * side rolls, separated by long still stretches.
 *
 * So this layers slow postural drift ON TOP of whatever the pose system has
 * already written. It runs on the RAW bones after `humanoid.update()` has
 * copied normalised → raw, exactly like the head aim, so the pose library
 * stays untouched and this can be switched off by simply not calling it.
 *
 * Hold times are deliberately COMPRESSED. A real adult makes a major postural
 * shift roughly every 20 minutes; at that rate someone watching the vessel for
 * a minute would never see her move. Holds here run 18-55 s, so a shift lands
 * within the first minute of watching without her looking agitated.
 *
 * Deltas are deliberately modest. She is already lying down — the root is
 * pitched ~90° by the pose — so these are relative adjustments within that
 * lying frame, not a re-pose from standing.
 */

import * as THREE from "three";

const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
/** Smootherstep — flatter at both ends than smoothstep, so turns start and finish gently. */
const smoother = (t) => { const x = clamp01(t); return x * x * x * (x * (x * 6 - 15) + 10); };
const lerp = (a, b, t) => a + (b - a) * t;

/**
 * Sleeping positions. Each is a map of canonical bone key → [x, y, z] euler
 * delta in radians, applied in the bone's local frame.
 *
 * Because she lies with the root pitched forward, a roll onto one side is a
 * TWIST about the spine axis (Y), not a roll about Z.
 */
const POSITIONS = [
  {
    name: "on back",
    hold: [22, 48],
    bones: {
      hips: [0, 0, 0], spine: [0, 0, 0], chest: [0, 0, 0],
      neck: [0.05, 0.10, 0], head: [0.02, 0.14, 0],
      leftArm: [0, 0, -0.22], rightArm: [0, 0, 0.22],
      leftForeArm: [0.10, 0, 0], rightForeArm: [0.10, 0, 0],
      leftUpLeg: [0, 0, -0.05], rightUpLeg: [0, 0, 0.05],
      leftLeg: [-0.06, 0, 0], rightLeg: [-0.06, 0, 0],
    },
  },
  {
    name: "curled left",
    hold: [25, 55],
    bones: {
      hips: [0, 0.34, 0.05], spine: [0.06, 0.16, 0], chest: [0.05, 0.10, 0],
      neck: [0.10, -0.16, 0], head: [0.06, -0.20, 0],
      leftArm: [0.18, 0, -0.44], rightArm: [0.30, 0, 0.10],
      leftForeArm: [0.55, 0, 0], rightForeArm: [0.75, 0, 0],
      leftUpLeg: [0.42, 0.06, -0.04], rightUpLeg: [0.62, 0.04, 0.06],
      leftLeg: [-0.55, 0, 0], rightLeg: [-0.85, 0, 0],
    },
  },
  {
    name: "curled right",
    hold: [25, 55],
    bones: {
      hips: [0, -0.34, -0.05], spine: [0.06, -0.16, 0], chest: [0.05, -0.10, 0],
      neck: [0.10, 0.16, 0], head: [0.06, 0.20, 0],
      leftArm: [0.30, 0, -0.10], rightArm: [0.18, 0, 0.44],
      leftForeArm: [0.75, 0, 0], rightForeArm: [0.55, 0, 0],
      leftUpLeg: [0.62, -0.04, -0.06], rightUpLeg: [0.42, -0.06, 0.04],
      leftLeg: [-0.85, 0, 0], rightLeg: [-0.55, 0, 0],
    },
  },
  {
    name: "sprawled",
    hold: [18, 40],
    bones: {
      hips: [0, 0.08, 0], spine: [-0.04, 0, 0], chest: [-0.03, 0, 0],
      neck: [0.02, -0.22, 0], head: [-0.04, -0.26, 0],
      leftArm: [0, 0, -0.62], rightArm: [0, 0, 0.34],
      leftForeArm: [0.30, 0, 0], rightForeArm: [0.14, 0, 0],
      leftUpLeg: [0.10, 0.10, -0.16], rightUpLeg: [0, 0, 0.06],
      leftLeg: [-0.42, 0, 0], rightLeg: [-0.04, 0, 0],
    },
  },
  {
    name: "arm over head",
    hold: [20, 45],
    bones: {
      hips: [0, -0.10, 0], spine: [-0.05, -0.05, 0], chest: [-0.04, 0, 0],
      neck: [-0.06, 0.14, 0], head: [-0.10, 0.18, 0],
      leftArm: [-0.85, 0, -0.30], rightArm: [0, 0, 0.26],
      leftForeArm: [0.60, 0, 0], rightForeArm: [0.18, 0, 0],
      leftUpLeg: [0.06, 0, -0.06], rightUpLeg: [0.16, 0, 0.08],
      leftLeg: [-0.10, 0, 0], rightLeg: [-0.30, 0, 0],
    },
  },
];

const KEYS = Object.keys(POSITIONS[0].bones);

export class RestlessSleep {
  constructor() {
    // INVARIANT: at blend === 1 the pose is `next`, so a settled state must
    // have index === next. Starting with next = 1 meant the resting target was
    // position 1 while `index` said 0, and the first shift snapped between
    // them — measured as a 24° jump in a single frame.
    this.index = 0;
    this.next = 0;
    this.blend = 1;
    this.turnDur = 2.6;
    this.holdLeft = 6;
    this.t = 0;
    this.turns = 0;
    this._cur = {};
    for (const k of KEYS) this._cur[k] = [0, 0, 0];
    this._e = new THREE.Euler();
    this._q = new THREE.Quaternion();
    this.active = 0;         // eased 0..1 so it fades in as she falls asleep
    this.soft = false;       // ASTRA_SLEEP_SOFT_POSE: arm shifts are small (she is a soft sleeper, not an arm-over-head one)
  }

  get positionName() {
    return this.blend >= 1
      ? POSITIONS[this.index].name
      : POSITIONS[this.index].name + " → " + POSITIONS[this.next].name;
  }

  reset() {
    this.index = 0; this.next = 0; this.blend = 1;
    this.holdLeft = 8 + Math.random() * 14;
    this.turns = 0; this.active = 0;
    for (const k of KEYS) {
      const a = POSITIONS[0].bones[k];
      this._cur[k] = [a[0], a[1], a[2]];
    }
  }

  /**
   * @param {number} dt seconds
   * @param {boolean} asleep whether the sleep pose is currently held
   */
  update(dt, asleep) {
    // Fade in over ~2 s so arriving at the pose does not snap into a shift.
    this.active += ((asleep ? 1 : 0) - this.active) * Math.min(1, dt * 0.7);
    if (!asleep) return;
    this.t += dt;

    if (this.blend < 1) {
      this.blend = Math.min(1, this.blend + dt / this.turnDur);
      if (this.blend >= 1) {
        this.index = this.next;
        const [lo, hi] = POSITIONS[this.index].hold;
        this.holdLeft = lo + Math.random() * (hi - lo);
        this.turns++;
      }
    } else {
      this.holdLeft -= dt;
      if (this.holdLeft <= 0) {
        // Pick a different position; neighbours in the list are the most
        // plausible next moves, but allow the occasional bigger change.
        let n = this.index;
        while (n === this.index) n = Math.floor(Math.random() * POSITIONS.length);
        this.next = n;
        this.blend = 0;
        // Rolling right over takes longer than a small adjustment.
        const far = Math.abs(n - this.index) > 1 ? 1.35 : 1;
        this.turnDur = (2.0 + Math.random() * 2.2) * far;
      }
    }

    // Resolve the current blended target.
    const A = POSITIONS[this.index].bones;
    const B = POSITIONS[this.next].bones;
    const k = smoother(this.blend);
    for (const key of KEYS) {
      const a = A[key], b = B[key], c = this._cur[key];
      c[0] = lerp(a[0], b[0], k);
      c[1] = lerp(a[1], b[1], k);
      c[2] = lerp(a[2], b[2], k);
    }
  }

  /**
   * Multiply the current offsets onto the raw bones.
   * @param {Object<string,THREE.Object3D>} bones canonical key → raw bone
   */
  apply(bones, opts = null) {
    if (this.active < 0.01) return;
    // ASTRA_WAKE_ARMS: once she has left the sleep pose the arms are the pose layer's (they ease from where they were,
    // which already carries this delta); adding it again here would be a second, unblended step.
    const skipArms = !!(opts && opts.skipArms);
    const w = this.active;
    // Slow breathing, and a faint tremor so even a "still" sleeper is not
    // frozen — a perfectly static body is the thing that reads as dead.
    const breath = Math.sin(this.t * 0.62) * 0.012;
    const micro = Math.sin(this.t * 0.21 + 1.3) * 0.008;
    for (const key of KEYS) {
      const b = bones[key];
      if (!b) continue;
      if (skipArms && /Arm$/.test(key)) continue;
      const c = this._cur[key];
      const aw = (this.soft && /Arm$/.test(key)) ? 0.3 * w : w;
      let x = c[0] * aw, y = c[1] * aw, z = c[2] * aw;
      if (key === "chest" || key === "spine") x += breath * w;
      if (key === "head") y += micro * w;
      if (x === 0 && y === 0 && z === 0) continue;
      this._e.set(x, y, z, "YXZ");
      this._q.setFromEuler(this._e);
      b.quaternion.multiply(this._q).normalize();
      b.updateWorldMatrix(false, false);
    }
  }

  debug() {
    return {
      position: this.positionName,
      settled: this.blend >= 1,
      holdLeft: +Math.max(0, this.holdLeft).toFixed(1),
      turns: this.turns,
      active: +this.active.toFixed(2),
    };
  }
}

export { POSITIONS as SLEEP_POSITIONS };
export default RestlessSleep;
