/**
 * astra_tune.mjs — hand-tuning console toolkit for Astra's vessel.
 *
 * The animation pipeline can be measured automatically, but it cannot be
 * *judged* automatically: a fist bump passed every position metric with the
 * palm facing the floor. The eye is the gate. This module exists so the eye
 * can drive the numbers directly, at about two seconds a change, instead of
 * through an edit / restart / recapture cycle that costs minutes.
 *
 * Load it once, in the vessel page console (the page must be `?lab=1`):
 *
 *   await import("/static/js/astra_tune.mjs")
 *   T.help()
 *
 * Why this works at all: every module here is imported by URL, so importing
 * the same URL from the console hands back the *same* live objects the
 * running vessel is using. `applyGestureArms` re-reads the recipe every
 * frame, so `T.arm(...)` shows up on the next frame with no reload.
 */

import * as THREE from "three";
import { GESTURE_ARM_RECIPES } from "/static/js/astra_arm_kinematics.mjs";
import { POSES } from "/static/js/astra_vrm_poses.mjs";

const V = () => window.__astraVessel;
const H = () => V().vrm().vrm.humanoid;

const _v = new THREE.Vector3();
const _a = new THREE.Vector3();
const _b = new THREE.Vector3();
const _c = new THREE.Vector3();

/* Pristine copies, taken before anything is touched, so `reset` always has a
 * truth to go back to even after an hour of nudging. */
const PRISTINE_ARM = structuredClone(GESTURE_ARM_RECIPES);
const PRISTINE_BODY = structuredClone(POSES);

/* Every change, so a bad guess is one `T.undo()` away rather than a reload. */
const history = [];

const ARM_BONES = [
  "leftUpperArm", "leftLowerArm", "leftHand",
  "rightUpperArm", "rightLowerArm", "rightHand",
];
const LOW_BONES = [
  "leftFoot", "rightFoot", "leftToes", "rightToes", "hips",
];

/* ------------------------------------------------------------------ *
 * bone reading
 * ------------------------------------------------------------------ */

function world(name) {
  const b = H().getRawBoneNode?.(name);
  if (!b) return null;
  b.updateWorldMatrix(true, false);
  b.getWorldPosition(_v);
  return { x: +_v.x.toFixed(3), y: +_v.y.toFixed(3), z: +_v.z.toFixed(3) };
}

/** Angle at the elbow in degrees. 180 = straight, 90 = square. */
function elbowAngle(side) {
  const h = H();
  const up = h.getRawBoneNode?.(side + "UpperArm");
  const lo = h.getRawBoneNode?.(side + "LowerArm");
  const hd = h.getRawBoneNode?.(side + "Hand");
  if (!up || !lo || !hd) return null;
  for (const b of [up, lo, hd]) b.updateWorldMatrix(true, false);
  up.getWorldPosition(_a); lo.getWorldPosition(_b); hd.getWorldPosition(_c);
  const u = _a.clone().sub(_b).normalize();
  const f = _c.clone().sub(_b).normalize();
  return +(THREE.MathUtils.radToDeg(Math.acos(THREE.MathUtils.clamp(u.dot(f), -1, 1)))).toFixed(1);
}

/**
 * Where the palm and the fingers actually point.
 *
 * Position alone is a liar — fistBump sat at the right height, with the right
 * arm extension, palm down. `palmY` and `fingerZ` are what catch that.
 * palmY > 0 = palm up; fingerZ > 0 = knuckles/fingertips pointing forward.
 */
function orientation(side) {
  const h = H();
  const hand = h.getRawBoneNode?.(side + "Hand");
  if (!hand) return null;
  hand.updateWorldMatrix(true, false);
  hand.getWorldPosition(_a);
  const idx = h.getRawBoneNode?.(side + "IndexProximal");
  const lit = h.getRawBoneNode?.(side + "LittleProximal") || h.getRawBoneNode?.(side + "RingProximal");
  const finger = new THREE.Vector3();
  const palm = new THREE.Vector3();
  if (idx) {
    idx.updateWorldMatrix(true, false);
    idx.getWorldPosition(_b);
    finger.copy(_b).sub(_a);
    finger.lengthSq() < 1e-8 ? finger.set(0, 0, 1) : finger.normalize();
  } else {
    finger.setFromMatrixColumn(hand.matrixWorld, 0).normalize();
  }
  if (lit) {
    lit.updateWorldMatrix(true, false);
    lit.getWorldPosition(_c);
    palm.copy(_c).sub(_a).cross(finger);
    palm.lengthSq() < 1e-8
      ? palm.setFromMatrixColumn(hand.matrixWorld, 1).normalize()
      : palm.normalize();
  } else {
    palm.setFromMatrixColumn(hand.matrixWorld, 1).normalize();
  }
  return {
    palmY: +palm.y.toFixed(3), palmZ: +palm.z.toFixed(3),
    fingerY: +finger.y.toFixed(3), fingerZ: +finger.z.toFixed(3),
  };
}

/* armMax needs an idle baseline. Measured once, lazily, then cached — posing
 * idle mid-session to re-measure would throw away whatever you were looking at. */
let _idleArms = null;
function idleBaseline() {
  if (_idleArms) return _idleArms;
  const v = V();
  const wasDriving = true;
  v.lab.drive(wasDriving);
  const prev = v.vrm().gait.poseId;
  v.setPose("idle");
  for (let i = 0; i < 150; i++) v.lab.step(1 / 60);
  _idleArms = {};
  for (const n of ARM_BONES) _idleArms[n] = world(n);
  v.setPose(prev === "idle" ? null : prev);
  for (let i = 0; i < 90; i++) v.lab.step(1 / 60);
  return _idleArms;
}

/* ------------------------------------------------------------------ *
 * path plumbing — "wave.right.upper.swing" → live object
 * ------------------------------------------------------------------ */

function dig(root, path, create = false) {
  const parts = String(path).split(".");
  let cur = root;
  for (let i = 0; i < parts.length - 1; i++) {
    if (cur[parts[i]] == null) {
      if (!create) throw new Error(`no such path: ${path} (stopped at "${parts[i]}")`);
      cur[parts[i]] = {};
    }
    cur = cur[parts[i]];
  }
  return { obj: cur, key: parts[parts.length - 1] };
}

function write(root, kind, path, value) {
  const { obj, key } = dig(root, path, true);
  const before = obj[key];
  obj[key] = value;
  history.push({ kind, path, before, after: value });
  return { path, from: before, to: value };
}

/**
 * Camera distance per view. `lab.camera(view, dist)` takes dist literally, so
 * handing a close-up the whole-body 2.3 m parks it 2.3 m from the hand and you
 * get another full-body shot — which reads as "the close-up says nothing" when
 * in fact the close-up never happened. `undefined` lets each view use its own
 * default: 0.55 for a hand, 2.8 for overhead.
 */
function framing(view, whole = 2.3) {
  return /^(close|top)/.test(view) ? undefined : whole;
}

/* ------------------------------------------------------------------ *
 * the toolkit
 * ------------------------------------------------------------------ */

const T = {
  THREE,
  recipes: GESTURE_ARM_RECIPES,
  poses: POSES,

  help() {
    console.log(`
ASTRA HAND-TUNING CONSOLE  (page must be  /vessel?lab=1)

  SEE IT
    T.pose("wave")            set pose, settle 2 s, print metrics
    T.list()                  every pose id, and which system owns its arms
    T.live(true|false)        true = real-time playback, false = manual frames
    T.f(n)                    advance n frames (manual mode) and re-measure
    T.look("threeQuarterRight", 2.3)
                              front | back | side | sideRight | threeQuarterRight
                              | top | closeRightHand | closeFeet | closeHips
    T.shot("try1")            save front + 3/4 + side PNGs to _captures/

  CHANGE IT  (live — next frame, no reload)
    T.arm("wave.right.upper.swing", 2.0)     arm recipe  (gesture poses)
    T.body("sit.rootY", -0.5)                pose library (torso, legs, root)
    T.body("highFive.bones.rightUpperArm.x", -2.05)
    T.nudge("wave.right.elbow", +0.1)        relative bump to an arm value
    T.undo()                                 step back one change
    T.reset("wave")  /  T.resetAll()         back to what shipped

  MEASURE IT
    T.m()                     metrics for the frame on screen
    T.get("wave")             the live recipe / pose entry, printed
    T.report("wave")          paste-this-back block: recipe + metrics

  MOVE HER
    T.walk(6)                 walk, and print the turn→start→walk→stop chain
    T.walkTo(1.5, -3, 8)      walk to a spot
    T.strip("gait", 24)       24 consecutive frames to _captures/ — frame by frame
    T.say("hello")            speech + lipsync + speaking posture
    T.interact("fist_bump")   fist_bump | high_five | wave | bow

  swing 0=hang  1.3=mid-forward  1.7=wave  2.0=face  3.05=overhead
  elbow 0=straight  1.45=square  |  palmY>0 palm up  |  fingerZ>0 pointing at camera
`);
    return T.check();
  },

  /** Things that silently eat your changes. Worth one look at the start. */
  check() {
    const out = { lab: !!(V() && V().lab), pose: V()?.vrm()?.gait?.poseId ?? null, warnings: [] };
    if (!location.search.includes("lab=1")) out.warnings.push("page is not ?lab=1 — snapshot() will come back blank");
    if (V()?.loco?.autoWander) out.warnings.push("autoWander is ON — she will walk off mid-measurement (T.pose() turns it off)");
    fetch("/static/js/astra_arm_ml_recipes.json?v=" + Date.now())
      .then((r) => r.json())
      .then((j) => {
        const k = Object.keys(j || {});
        if (k.length) {
          console.warn(
            `[tune] astra_arm_ml_recipes.json overrides these poses: ${k.join(", ")}.\n` +
            `       T.arm() edits will do NOTHING for them until that file is emptied to {}.`
          );
        }
      })
      .catch(() => {});
    return out;
  },

  list() {
    const rows = Object.keys(POSES).map((id) => ({
      pose: id,
      group: POSES[id].group,
      arms: GESTURE_ARM_RECIPES[id] ? "recipe  → T.arm()" : "library → T.body()",
      hint: POSES[id].hint || "",
    }));
    console.table(rows);
    return rows.length;
  },

  /**
   * Hold a pose and measure it.
   *
   * Settles under the lab clock rather than trusting a wall-clock wait —
   * the browser pane throttles rAF when it is not visible, and a pose caught
   * mid-blend measures as a soft shrug no matter what you authored.
   */
  pose(id, settle = 2.0) {
    const v = V();
    v.loco.autoWander = false;
    v.lab.drive(true);
    /* Pin her to the origin facing forward. Without this, two poses looked at
     * back to back are framed from different angles and at different distances,
     * and the silhouettes are not comparable — which is how a batch of stills
     * can quietly disagree with the same batch captured in another order. */
    v.loco.pos.x = 0; v.loco.pos.z = 0; v.loco.yaw = 0;
    v.goTo(0, 0);
    v.setPose(id ?? null);
    const n = Math.max(1, Math.round(settle * 60));
    for (let i = 0; i < n; i++) v.lab.step(1 / 60);
    return T.m();
  },

  /** true = rAF drives it (real-time, needs the window visible). */
  live(on = true) {
    V().loco.autoWander = false;
    return { rafDriven: !V().lab.drive(!on) };
  },

  /** Advance n frames by hand. This is the frame-by-frame lane. */
  f(n = 1, dt = 1 / 60) {
    const v = V();
    v.lab.drive(true);
    for (let i = 0; i < n; i++) v.lab.step(dt);
    return T.m();
  },

  look(view = "threeQuarterRight", dist) {
    V().lab.camera(view, dist != null ? dist : framing(view));
    V().lab.render();
    return view;
  },

  /**
   * Three views to disk. Never sign a gesture off on front alone — front hides
   * a side-T point and every palm-roll error there is.
   */
  async shot(tag = "shot", views = ["front", "threeQuarterRight", "sideRight"], size = [420, 700]) {
    const v = V();
    v.lab.resize(size[0], size[1]);
    const saved = [];
    for (const view of views) {
      v.lab.camera(view, framing(view));
      const dataUrl = v.lab.snapshot();
      const r = await fetch("/dev/save", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: `${tag}_${view}.png`.replace(/[^A-Za-z0-9_.-]/g, "_"), dataUrl }),
      });
      const j = await r.json().catch(() => ({}));
      saved.push(j.path || j.error);
    }
    console.log(saved.join("\n"));
    return saved;
  },

  /** Everything worth knowing about the frame on screen. */
  m() {
    const v = V();
    const base = idleBaseline();
    let armMax = 0;
    for (const n of ARM_BONES) {
      const now = world(n), was = base[n];
      if (!now || !was) continue;
      const d = Math.hypot(now.x - was.x, now.y - was.y, now.z - was.z);
      if (d > armMax) armMax = d;
    }
    let minY = Infinity;
    for (const n of LOW_BONES) { const p = world(n); if (p && p.y < minY) minY = p.y; }
    const rh = world("rightHand"), lh = world("leftHand"), hips = world("hips");
    const o = orientation("right");
    /* handX/handZ are measured FROM THE HIPS, not from world origin. Raw world
     * X is her position in the room: the same handsHips pose read |x| = 0.19
     * standing at the centre and 1.84 after a walk, and the second number would
     * have passed a lateral gate that the pose was actually failing.
     * handY stays world — the floor is genuinely y = 0. */
    const out = {
      pose: v.vrm().gait.poseId,
      handY: rh ? rh.y : null,
      handX: rh && hips ? +Math.abs(rh.x - hips.x).toFixed(3) : null,
      handZ: rh && hips ? +(rh.z - hips.z).toFixed(3) : null,
      armMax: +armMax.toFixed(3),
      elbowR: elbowAngle("right"),
      elbowL: elbowAngle("left"),
      palmY: o?.palmY, fingerZ: o?.fingerZ,
      sepX: rh && lh ? +Math.abs(rh.x - lh.x).toFixed(3) : null,
      hipY: hips ? hips.y : null,
      minY: +minY.toFixed(3),
    };
    /* Both of these have shipped, so they get called out where you are looking.
     * minY is the toe JOINT, not the sole: standing flat measures ~0.05, not 0. */
    if (out.minY < -0.03) out.FLAG = "floor penetration";
    else if (out.minY > 0.35) out.FLAG = "levitating";
    return out;
  },

  /** Arm recipe. Live: takes effect on the next frame. */
  arm(path, value) {
    if (value === undefined) return dig(GESTURE_ARM_RECIPES, path).obj[dig(GESTURE_ARM_RECIPES, path).key];
    const id = String(path).split(".")[0];
    if (!GESTURE_ARM_RECIPES[id]) {
      throw new Error(`"${id}" has no arm recipe — its arms come from the pose library. Use T.body("${id}.bones....") instead.`);
    }
    const r = write(GESTURE_ARM_RECIPES, "arm", path, value);
    return { ...r, ...T.f(6) };
  },

  /** Pose library: torso, legs, root height/pitch, and library-owned arms. */
  body(path, value) {
    if (value === undefined) { const d = dig(POSES, path); return d.obj[d.key]; }
    const r = write(POSES, "body", path, value);
    return { ...r, ...T.f(6) };
  },

  nudge(path, delta) {
    const cur = dig(GESTURE_ARM_RECIPES, path);
    const now = cur.obj[cur.key];
    if (typeof now !== "number") throw new Error(`${path} is not a number (${typeof now})`);
    return T.arm(path, +(now + delta).toFixed(4));
  },

  undo() {
    const h = history.pop();
    if (!h) return "nothing to undo";
    const root = h.kind === "arm" ? GESTURE_ARM_RECIPES : POSES;
    const { obj, key } = dig(root, h.path, true);
    obj[key] = h.before;
    return { undone: h.path, back_to: h.before, ...T.f(6) };
  },

  reset(id) {
    if (PRISTINE_ARM[id]) GESTURE_ARM_RECIPES[id] = structuredClone(PRISTINE_ARM[id]);
    if (PRISTINE_BODY[id]) POSES[id] = structuredClone(PRISTINE_BODY[id]);
    return { reset: id, ...T.f(30) };
  },

  resetAll() {
    for (const k of Object.keys(PRISTINE_ARM)) GESTURE_ARM_RECIPES[k] = structuredClone(PRISTINE_ARM[k]);
    for (const k of Object.keys(PRISTINE_BODY)) POSES[k] = structuredClone(PRISTINE_BODY[k]);
    history.length = 0;
    return { reset: "all", ...T.f(30) };
  },

  get(id) {
    const out = { pose: id, arms: GESTURE_ARM_RECIPES[id] ? "recipe" : "library" };
    if (GESTURE_ARM_RECIPES[id]) out.recipe = structuredClone(GESTURE_ARM_RECIPES[id]);
    const p = POSES[id];
    if (p) out.body = { rootY: p.rootY, rootPitch: p.rootPitch, walkBlend: p.walkBlend, breath: p.breath, bones: structuredClone(p.bones) };
    console.log(JSON.stringify(out, null, 2));
    return out;
  },

  /**
   * The handoff. Copy the whole block into chat and it is enough to patch the
   * source exactly — what changed, what it measures, and what you saw.
   */
  report(id) {
    const p = POSES[id] || {};
    const block = [
      `POSE: ${id}   (arms: ${GESTURE_ARM_RECIPES[id] ? "recipe" : "library"})`,
      `METRICS: ${JSON.stringify(T.m())}`,
      GESTURE_ARM_RECIPES[id]
        ? `RECIPE:\n${JSON.stringify(GESTURE_ARM_RECIPES[id], null, 2)}`
        : `BODY: rootY=${p.rootY} rootPitch=${p.rootPitch}\nBONES:\n${JSON.stringify(p.bones, null, 2)}`,
      `CHANGED THIS SESSION:\n${history.filter((h) => h.path.startsWith(id + ".")).map((h) => `  ${h.path}: ${JSON.stringify(h.before)} -> ${JSON.stringify(h.after)}`).join("\n") || "  (nothing)"}`,
    ].join("\n\n");
    console.log(block);
    return block;
  },

  /**
   * Walk her somewhere, and report the state chain on the way.
   *
   * The order here is load-bearing. While a pose is forced — and while she is
   * still getting up off the floor — the vessel cancels any destination every
   * frame (`loco.goTo(loco.pos.x, loco.pos.z)`), because wandering off mid-bow
   * looks absurd. Call `goTo` before that clears and it is silently erased:
   * she stands still and nothing in the log says why. So: release the pose,
   * step until the body is actually free, *then* aim her.
   */
  walkTo(x = 0, z = -3, seconds = 6, dt = 1 / 60) {
    const v = V();
    v.lab.drive(true);
    v.loco.autoWander = false;
    v.setPose(null);
    for (let i = 0; i < 240; i++) {                 // up to 4 s to stand up
      const d = v.vrm();
      if (!d.grounded && !d.stationary) break;
      v.lab.step(dt);
    }
    v.goTo(x, z);
    const trace = [];
    let last = null;
    const n = Math.round(seconds / dt);
    for (let i = 0; i < n; i++) {
      v.lab.step(dt);
      if (v.loco.state !== last) {
        last = v.loco.state;
        trace.push({ t: +(i * dt).toFixed(2), state: last, speed: +v.loco.speed.toFixed(2) });
      }
    }
    const s = v.lab.sample();
    return { ...T.m(), chain: trace, loco: s.loco };
  },

  walk(seconds = 6) { return T.walkTo(0, -3, seconds); },

  /**
   * A strip of consecutive frames from one camera — the frame-by-frame lane.
   *
   * Use >= 16 frames per gait cycle for stills. 8 is too coarse to see the
   * foot roll through; 30 is what shows drag. Look at these in a viewer with
   * arrow keys, not one at a time.
   */
  async strip(tag = "strip", frames = 24, dt = 1 / 60, view = "sideRight", size = [420, 700]) {
    const v = V();
    v.lab.drive(true);
    v.lab.resize(size[0], size[1]);
    v.lab.camera(view, framing(view, 2.6));
    const saved = [];
    for (let i = 0; i < frames; i++) {
      v.lab.step(dt);
      v.lab.camera(view, framing(view, 2.6));                       // re-park: she is moving
      const dataUrl = v.lab.snapshot();
      const name = `${tag}_${view}_${String(i).padStart(3, "0")}.png`.replace(/[^A-Za-z0-9_.-]/g, "_");
      const r = await fetch("/dev/save", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, dataUrl }),
      });
      const j = await r.json().catch(() => ({}));
      saved.push(j.path || j.error);
    }
    console.log(`${saved.length} frames → ${saved[0]}`);
    return saved.length;
  },

  say: (t) => V().say(t),
  interact: (k) => V().interact(k || "fist_bump"),
  sample: () => V().lab.sample(),
  history: () => history.slice(),
};

window.T = T;
console.log("[tune] T is ready — run T.help()");

export default T;
export { T };
