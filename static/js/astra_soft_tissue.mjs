/**
 * astra_soft_tissue.mjs — flesh that squashes, spreads, and presses back.
 *
 * Replaces astra_bust_contact.mjs, which was correct but only ever covered the
 * chest and never fired. Everything here was measured on Astra.vrm in the lab
 * on 2026-08-16; the numbers are hers, not defaults.
 *
 * ─── WHAT A VRM CAN AND CANNOT DO ───────────────────────────────────────────
 *
 * Spring bones only ROTATE. A collider pushes a chain aside and the volume
 * stays rigid, so contact reads as interpenetration or as a stiff swing, never
 * as flesh. Bone SCALE is the only deformation channel this model has below the
 * neck: the Body mesh has ZERO morph targets.
 *
 * Scale behaves differently on the two kinds of bone, and this was measured,
 * not assumed:
 *
 *   ORDINARY bones (J_Bip_*UpperArm, LowerArm, UpperLeg, LowerLeg)
 *     A scale written once SURVIVES — verified unchanged after 1 and after 30
 *     frames. Nothing in the frame pipeline resets it.
 *
 *   SPRING joints (J_Sec_*_Bust1)
 *     A scale written between frames is GONE after one step: the spring solver
 *     rebuilds the joint's local matrix every frame. It must therefore be
 *     rewritten every frame, AFTER springBoneManager.update(). It then holds
 *     through render — verified live by raising the contact radius until the
 *     sides touched and reading scale (1.121, 1.123, 0.786), determinant 0.990.
 *
 * ─── THE AXIS THAT MUST NOT BE TOUCHED ──────────────────────────────────────
 *
 * Non-uniform scale on a bone moves its CHILDREN. Scaling a limb along its own
 * length changes where the next joint is in world space, which silently breaks
 * twoBoneIK and the gait (a 0.9 on UpperLeg lifts the knee 40 mm). Each region
 * below therefore declares the axis its child sits on, taken from the measured
 * child offset, and only the two perpendicular axes are ever written:
 *
 *   bust    child offset (0.0012, 0.0008, 0.0608)  → length is Z, free X/Y
 *   arms    child offset (±0.3151, 0, 0)           → length is X, free Y/Z
 *   legs    child offset (0, -0.5365, -0.0025)     → length is Y, free X/Z
 *
 * For the bust this is not merely a safety rule, it closes a FEEDBACK LOOP: the
 * old code compressed along the contact normal on all three axes, and its Z
 * term moved Bust2 — which was also the point contact was measured from. Depth
 * changed because the response changed. Free axes only breaks the loop.
 *
 * Because one axis is locked, volume is conserved in 2D — the free cross
 * section keeps its area — not by a 3D determinant. Compressing one free axis
 * by (1-s) expands the other by 1/(1-s).
 *
 * ─── WHY IT NEVER FIRED BEFORE ──────────────────────────────────────────────
 *
 * The old module put a sphere of r=0.062 at the bust TIP and asked whether the
 * two tips overlapped. Measured tip separation at rest is 0.1415 m against a
 * reach of 0.124, i.e. a 17.5 mm gap, so the answer was no — at idle, walking,
 * think, shy, guard and hug alike. It was never dead code; it was calibrated
 * out of range, which looks identical from outside and is worse, because the
 * scale write proves healthy the moment you measure it.
 *
 * Two fixes, both measured. The volume is not a ball at the tip: skin weighted
 * to Bust1 at w>=0.20 spans -0.023..+0.061 along the bone and reaches a
 * perpendicular p90 of 0.0766 m. So the sphere is centred at the axial middle
 * and given the real radius. And the POINTER is now a presser — the thing
 * Jasper actually touches her with, absent from the old probe list, which is
 * why "interacted with" never happened.
 *
 * Correctly sized, the two sides now overlap at rest, as real tissue does.
 * That is what REST-ZEROING is for: every pair's penetration at setup is
 * stored, and only penetration BEYOND that rest value deforms anything. Idle
 * costs nothing and contact still starts from the first millimetre of press.
 */
import * as THREE from "three";
import { installGluteBones, GLUTE_VOLUME_DEFAULT, setGluteVolume, SEAT_DEPTH_DEFAULT, sculptSeat, densifySeatCloth, deriveGluteRegion, SEAT_DEPTH_FRACTION, densifySeatSkin, smoothGluteWeights, carveCleft, CLEFT_DEPTH_DEFAULT, bakeCleftShadow, CLEFT_SHADOW_DEFAULT } from "/static/js/astra_glutes.mjs";

/* OFF for her. The lab can turn it on with ?densify=1 to work on the
 * skinning without ever changing what she boots into. */
const ASTRA_DENSIFY_SEAT_SKIN =
  typeof location !== "undefined" &&
  /[?&]densify=1/.test(location.search || "");

/* Global feel. Radii and extents are per region below, because they are her
 * geometry rather than behaviour and mean nothing on another model. */
export const SOFT_TISSUE = {
  /* HOW SOFT SHE READS. This is the one knob worth turning, and it is Jasper's
   * call rather than mine, so here is the measured table instead of a claim.
   * Fractional compression of the chest, averaged over a settled trial:
   *
   *   absorb   idle     cursor touch   arms crossed
   *   0.85     0.006    0.022          0.024        barely visible
   *   1.5      0.011    0.037          0.041
   *   2.5      0.018    0.056          0.064        <- shipped
   *   4.0      0.028    0.085          0.095        strong, and idle starts
   *                                                 to show at 2.8%
   *
   * The trade is honest: everything that makes contact more visible also lifts
   * the resting value, because both come from the same penetration term. 2.5
   * is the highest setting where idle still rounds to "not deformed". Change
   * this line alone to move it.
   *
   * A press deeper than about 30 mm reads SOFTER, not harder, because the
   * probe passes the capsule axis and the overlap starts shrinking again. It
   * does not arise in use — the cursor is raycast onto her surface and never
   * goes inside her — but do not be surprised by it in a synthetic test. */
  absorb: 2.5,
  /* Hard ceiling per region, as a fraction of the axis. Flesh bottoms out on
   * bone long before it flattens. */
  maxSquash: 0.38,
  /* THE FEEL OF THE FLESH (Jasper, 2026-08-17): tight rubber over firm gel.
   * renderDepth is how much of the FELT squash is visibly rendered -- the
   * felt instrument keeps its full 0..0.38 calibration (onset thresholds,
   * the caress peak ceiling) while the visible yield stays shallow, the way
   * a firm gel gives less than it feels. bulgeGain is how much displaced
   * volume goes OUTWARD as swell; 1.0 would be full conservation, and tight
   * skin caps it well below that. Tune live: v.flesh({renderDepth, bulgeGain}). */
  renderDepth: 0.6,
  bulgeGain: 0.5,
  /* How much of the SOLVER's chain rotation is actually rendered while the
   * body is calm. The spring collider is a positional constraint: a press
   * near the joint rotates the chain up to ~80 deg -- the SENSOR is
   * calibrated on exactly those rotations (contacts read 1.2-2.1 rad), but
   * the EYE should see firm flesh, not a pendulum (Jasper's video,
   * 2026-08-17: the whole breast swung aside and the shirt creased).
   * Deflection is read for feeling FIRST, then the joint is slerped back
   * toward rest for render only; the solver keeps its own tail state, so
   * feeling never changes. Walking skips this -- the carrier-motion gate
   * already knows a moving body from a pressed one, and her natural sway
   * should render in full. */
  springVisualDeflect: 0.30,
  /* How hard a compressed region shoves whatever is compressing it. This is
   * the "affect each other's movement" half: press one side and the other
   * rolls away instead of sitting still. Applied as scale on the neighbour,
   * NOT as a quaternion — a quaternion written here is overwritten by the
   * spring solver on the next frame and never reaches a matrix. */
  crossPush: 0.45,
  /* Critically damped follow, so contact arrives and leaves like tissue and
   * does not strobe on a depth that jitters by millimetres. */
  stiffness: 46.0,
  damping: 2.0 * Math.sqrt(46.0),
  /* Explicit Euler is stable only while dt < 2/omega = 0.0435 s here. The old
   * clamp of 0.05 was above that and could blow up on a frame hitch. */
  maxDt: 0.033,
  /* Below this, nothing is applied. */
  epsilon: 0.0012,
  /* The chest reads contact from how far the spring solver pushed the joint
   * off rest -- 1.2..2.1 rad under contact against 0.0136 rad idle AND
   * walking, a hundred to one, and it carries arm-against-chest, which no
   * capsule pair can. Its rest is captured from observed stillness (see
   * updateSpringRest); every fixed choice of rest pose was measured wrong. */
  springDeflection: true,
  /* OFF. Adding two bones grows the skeleton, which forces a bone-texture
   * rebuild and a shader recompile on every skinned mesh sharing it — and that
   * visibly damaged her: blown-out white eyes and torn white shards across her
   * chest and arm. The deformation maths was right (idle exactly 1,1,1, a
   * monotonic press, the opposite cheek untouched) but the cost of installing
   * it this way is not acceptable. The safe route is to repurpose an existing
   * zero-weight bone instead of growing the skeleton, so the bone count, the
   * texture and the shaders never change. */
  seat: true,
  /* How far past the bind-pose overlap a press must go before it counts. This
   * is what absorbs the difference between the authored bind pose and the pose
   * she actually stands in; measured, 12 mm leaves idle clean while a crossed
   * arm still reads 15%. */
  deadZone: 0.012,
};

/**
 * Deformable regions. `radius` is the measured p90 perpendicular reach of the
 * skin weighted to that bone at w>=0.20; `a0`/`a1` are the measured axial
 * extent along the bone from its own origin. All in runtime metres — the scene
 * is scaled 0.74863, and these are already through it.
 *
 *   region      verts   perp p50   perp p90   axial extent
 *   bust         58      0.0587     0.0766    -0.023 .. +0.061
 *   upper arm   271      0.0340     0.0568    -0.013 .. +0.222
 *   lower arm   318      0.0291     0.0475    -0.068 .. +0.200
 *   upper leg   351      0.0605     0.0718    -0.047 .. +0.415
 *   lower leg   404      0.0324     0.0547    -0.045 .. +0.495
 *
 * The limbs are modelled as CAPSULES rather than spheres: a thigh is 0.46 m of
 * tissue and a sphere at its midpoint would miss both ends.
 */
/* pairWith marks the ONLY pairs judged against each other. The two sides of
 * the chest qualify: they share a parent, so their overlap moves 1.2 cm across
 * every pose and a stored baseline holds.
 *
 * The legs were tried and removed. They overlap 13 mm at idle but not at bind,
 * because the bind pose stands with the legs apart — so the baseline was wrong
 * by exactly enough to leave 1.8% of squash on a standing body. Everything
 * else here still deforms; it just has to be pressed by a hand or the cursor,
 * which arrive from outside and carry an honest zero. */
const REGIONS = [
  { pairWith: "bust", key: "bust-L",  bone: "J_Sec_L_Bust1",    axis: "z", radius: 0.0766, a0: -0.023, a1: 0.061, spring: true },
  { pairWith: "bust", key: "bust-R",  bone: "J_Sec_R_Bust1",    axis: "z", radius: 0.0766, a0: -0.023, a1: 0.061, spring: true },
  { key: "uparm-L", bone: "J_Bip_L_UpperArm", axis: "x", radius: 0.0568, a0: -0.013, a1: 0.222 },
  { key: "uparm-R", bone: "J_Bip_R_UpperArm", axis: "x", radius: 0.0568, a0: -0.013, a1: 0.222 },
  { key: "loarm-L", bone: "J_Bip_L_LowerArm", axis: "x", radius: 0.0475, a0: -0.068, a1: 0.200 },
  { key: "loarm-R", bone: "J_Bip_R_LowerArm", axis: "x", radius: 0.0475, a0: -0.068, a1: 0.200 },
  { key: "upleg-L", bone: "J_Bip_L_UpperLeg", axis: "y", radius: 0.0718, a0: -0.047, a1: 0.415 },
  { key: "upleg-R", bone: "J_Bip_R_UpperLeg", axis: "y", radius: 0.0718, a0: -0.047, a1: 0.415 },
  { key: "loleg-L", bone: "J_Bip_L_LowerLeg", axis: "y", radius: 0.0547, a0: -0.045, a1: 0.495 },
  { key: "loleg-R", bone: "J_Bip_R_LowerLeg", axis: "y", radius: 0.0547, a0: -0.045, a1: 0.495 },
];

/**
 * Rigid pressers: they deform nothing themselves but push what they touch.
 * The torso is here so an arm resting against the body squashes; the pointer
 * is here because it is what Jasper touches her with, and its absence is the
 * whole reason "interacted with" never did anything.
 */
const PRESSERS = [
  { key: "hand-L",  bone: "J_Bip_L_Hand",       radius: 0.038, external: true },
  { key: "hand-R",  bone: "J_Bip_R_Hand",       radius: 0.038, external: true },
  /* The cursor. Its absence from the old probe list is the whole reason
   * "interacted with" never did anything. */
  { key: "pointer", bone: "astra-pointer-node", radius: 0.030, external: true },
];
/* The torso used to be here as three fat capsules around the spine. They are
 * gone: an upper-arm bone sits INSIDE a cylinder drawn round the chest, so
 * every pose reported deep overlap and the phantom squash above followed. A
 * torso needs a surface, not a bone capsule. */

/* Deflection below this is not a touch. Two separate noise sources set it:
 * breathing and walking stay under 0.0136 rad, but the chain also has
 * HYSTERESIS -- returning from a pose it settles 0.05-0.06 rad from where it
 * was captured, and a floor of 0.05 left a permanent 1.3% squash sitting on
 * that gap (it also blocked creep, which needs bend < floor to adapt).
 * Contacts read 1.2-2.1 rad, so 0.08 costs nothing. */
const SPRING_DEFLECT_FLOOR = 0.08;
/* Frame-to-frame stillness. Idle motion measured ~5.5e-5 rad/frame, so this
 * is 10x that and still 10x below any deliberate movement. */
const SPRING_STILL_EPS = 5e-4;
/* How long the bone must hold still before its pose is believed as rest.
 * Three quarters of a second at 60 Hz. */
const SPRING_STILL_FRAMES = 45;
/* An external presser must be at least this far beyond touch distance for a
 * capture to be trusted -- a cursor resting on her chest is still, but it is
 * not rest. */
const SPRING_CAPTURE_CLEAR = 0.02;
/* Once captured, rest keeps creeping toward the current pose whenever the
 * bone is still and clear -- flesh accommodates, and so does this. Time
 * constant in seconds; a big posture change re-converges in ~half a minute
 * instead of leaving a phantom forever. */
const SPRING_REST_TAU = 8.0;
/* Still-while-deflected longer than this is a posture, not a press. */
const SPRING_REST_FORCE_FRAMES = 1800;
/* NEIGHBORHOOD stillness, for poses the strict eps can never certify.
 * Measured in "offer" (2026-08-17): the chain hangs 1.9 rad from idle rest
 * and breathing twitches it past SPRING_STILL_EPS every second or so --
 * _still never exceeded 24 of the 1800 frames the force path needs, so
 * rest adaptation was entirely DEAD in far poses and a phantom 34% squash
 * held for the life of the pose. What certifies a held far pose is the
 * joint staying inside a small wobble of its own one-second average:
 * offer-held drift p99 0.033, idle 0.021. Walking measured LOWER (0.016)
 * -- the trail is smooth -- so this test alone cannot exclude locomotion;
 * the carrier-calm gate does that (walking chest reads ~1.3 m/s smoothed
 * against the 0.40 max). And pressers must still be clear at creep time,
 * so a cursor resting on her for half a minute never becomes her rest. */
const SPRING_NEAR_EPS = 0.05;
const SPRING_NEAR_TAU = 1.0;
/* A PRESSED chain holds its deflection; a SWINGING chain oscillates through
 * it. Real walking swings the bust ~0.7 rad -- comfortably past the floor --
 * and read as a 21% squash pulsing with every stride when deflection alone
 * decided. (The earlier "walking stays under 0.0136 rad" was measured with
 * autoWander on a parked pose: she was standing. Measure the thing itself.)
 * So the squash target only engages once the deflection has been near-constant
 * for SPRING_HOLD_FRAMES; a gait oscillation crosses zero velocity for a few
 * frames at each peak and never qualifies. Cost: ~200 ms of onset latency on
 * a real touch, under the damped follow's own settling time. */
const SPRING_BEND_VEL_MAX = 0.6;   // rad/s, smoothed
const SPRING_HOLD_FRAMES = 12;
/* The velocity gate alone was not enough, and the measurement says why: gait
 * deflection is not a swing, it is a TRAIL -- the chain leans a sustained
 * ~0.7 rad behind a torso that is moving, which passes any per-joint stillness
 * test and read as a 21% squash for the whole walk. What separates a trail
 * from a press is one level up: when she walks or turns, the CHEST is moving;
 * when she is pressed, it is not. So deflection is only trusted while the
 * carrier bone has been effectively stationary for SPRING_CARRIER_CALM_FRAMES.
 * Standing contacts (guard, shy, a cursor press) live inside that condition;
 * walking and turning live outside it. */
/* Measured: her idle sway alone reads 0.115 m/s through this EMA, and real
 * walking reads ~1.3. The first cut of 0.15 sat almost ON the idle noise, so
 * the gate flickered with ordinary weight shifts -- guard read 0.056 in one
 * run and think 0.006, both from calm resets, both healthy the next run. Put
 * thresholds in the GAP between the populations, not at the edge of one. */
const SPRING_CARRIER_SPEED_MAX = 0.40;  // m/s, smoothed
const SPRING_CARRIER_CALM_FRAMES = 20;

/**
 * THE ONLY TRUSTWORTHY TIME TO MEASURE REST IS WHEN THE BONE SAYS SO.
 *
 * Every fixed choice failed, each with a number: bind pose, 1.552 rad wrong
 * (the chain hangs, bind does not); a fixed warmup frame, 9.3% phantom squash
 * (sampled the boot animation); live at setup, 13.2% (sampled whatever pose
 * the page loaded in). The one thing all three lacked was evidence about the
 * bone itself.
 *
 * So rest is earned, not scheduled: the joint must move less than
 * SPRING_STILL_EPS per frame for SPRING_STILL_FRAMES in a row, with every
 * external presser (hands, cursor) clear of the region by
 * SPRING_CAPTURE_CLEAR beyond touch distance. Until that happens the region
 * simply does not deform -- undeformed is the only honest default.
 *
 * After capture the same conditions drive a slow slerp of rest toward the
 * current pose (SPRING_REST_TAU). That is what makes the zero survive a real
 * posture change -- lying down hangs the chain differently, and a frozen
 * standing rest would read it as contact forever.
 */
function updateSpringRest(state, r, dt) {
  const q = r.bone.quaternion;
  if (!r._prevQuat) {
    r._prevQuat = q.clone();
    r._slowQuat = q.clone();
    r._still = 0;
    r._nearStill = 0;
    return;
  }
  const delta = r._prevQuat.angleTo(q);
  r._prevQuat.copy(q);
  if (!r._slowQuat) r._slowQuat = q.clone();
  const drift = r._slowQuat.angleTo(q);
  r._slowQuat.slerp(q, Math.min(1, dt / SPRING_NEAR_TAU));
  const _calm = (state._carrierCalm || 0) > SPRING_CARRIER_CALM_FRAMES;
  /* Bad frames DRAIN the counter rather than zeroing it: a held pose has a
   * ~10 s fidget cycle (measured) that hard-reset the counter and turned
   * the 30 s requirement into a lottery -- healing took minutes when it
   * took anything. A burst of motion now costs seconds of credit, not all
   * of it; sustained motion (walking is bad on every frame) still drains
   * straight to zero, so nothing that moves for real can ever qualify. */
  /* Credit is only valid WITHIN one deflection regime. Without this, the
   * stillness earned during idle carried straight into guard -- the pose
   * change cost only its transition frames -- and creep began eating the
   * guard contact seconds after the arms landed (measured: genuine 0.17
   * squash faded to 0.028 by 20 s). When the slow average itself has
   * relocated past the deflect floor, the chain has MOVED, not fidgeted:
   * the count starts over at the new station. */
  if (!r._nearAnchor) r._nearAnchor = r._slowQuat.clone();
  /* A full second of sustained carrier motion is locomotion, not a fidget:
   * stale credit is cleared outright. Measured why the drain alone was not
   * enough: ~5700 frames of standing credit survived ~12 s into a real
   * walk and let forced creep pull rest toward the trail until the drain
   * caught up -- a transient phantom window that only luck healed. */
  r._unCalm = _calm ? 0 : (r._unCalm || 0) + 1;
  if (r._unCalm > 60) r._nearStill = 0;
  if (r._slowQuat.angleTo(r._nearAnchor) > SPRING_DEFLECT_FLOOR) {
    r._nearStill = 0;
    r._nearAnchor.copy(r._slowQuat);
  } else {
    r._nearStill = (drift < SPRING_NEAR_EPS && _calm)
      ? (r._nearStill || 0) + 1
      : Math.max(0, (r._nearStill || 0) - 8);
  }
  r._still = (delta <= SPRING_STILL_EPS) ? (r._still || 0) + 1 : 0;
  /* Forced creep fires only on a CALM carrier: credit says "this has been
   * a posture for half a minute", calm says "and it still is one now". */
  const forced = (r._still > SPRING_REST_FORCE_FRAMES
    || r._nearStill > SPRING_REST_FORCE_FRAMES) && _calm;
  if (r._still < SPRING_STILL_FRAMES && !forced) return;
  for (const o of state.pressers) {
    if (!o.external) continue;
    const dist = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
    if (dist < r.radius + o.radius + SPRING_CAPTURE_CLEAR) return;
  }
  if (!r.restQuat) {
    /* First capture stays strict: rest is born only from certified
     * stillness, never from the looser neighborhood evidence. */
    if (r._still >= SPRING_STILL_FRAMES) r.restQuat = q.clone();
    return;
  }
  /* Creep adapts to POSTURES, never to touches. Without this gate a held
   * guard dragged rest toward the pressed pose at tau 8 -- 4 seconds of
   * crossed arms left a 4.5% phantom that took ~20 s to fade. So while the
   * deflection reads as contact, rest holds. The exception is deflection that
   * has been motionless for SPRING_REST_FORCE_FRAMES: half a minute of
   * perfectly still 'contact' is a posture (she lay down and the chain hangs
   * differently), and rest re-converges so it does not read as a touch
   * forever. */
  const bend = q.angleTo(r.restQuat);
  if (bend < SPRING_DEFLECT_FLOOR || forced) {
    r.restQuat.slerp(q, Math.min(1, dt / SPRING_REST_TAU));
  }
}
/* Maps radians of deflection onto squash. At 1.2 rad -- a hand on her chest --
 * this reaches 78% of the ceiling. */
const SPRING_DEFLECT_GAIN = 1.25;

/* How fast the contact direction may turn, per second. Slow enough that a new
 * source easing in cannot snap the squash axis, fast enough to follow a hand
 * sliding across her. */
const NORMAL_EASE = 8.0;

/* A vertex counts toward a region only if the bone owns at least this much of
 * it; below that the weight is a blend artefact at a seam. */
const WEIGHT_FLOOR = 0.20;
/* Fewer than this and the fit is noise — fall back to the authored value. */
const MIN_VERTS = 24;

const AXIS_VEC = {
  x: new THREE.Vector3(1, 0, 0),
  y: new THREE.Vector3(0, 1, 0),
  z: new THREE.Vector3(0, 0, 1),
};
const FREE_AXES = { x: ["y", "z"], y: ["x", "z"], z: ["x", "y"] };

const _p = new THREE.Vector3();
const _q = new THREE.Vector3();
const _u = new THREE.Vector3();
const _v = new THREE.Vector3();
const _w = new THREE.Vector3();
const _n = new THREE.Vector3();
const _acc = new THREE.Vector3();
const _qa = new THREE.Quaternion();
const _qb = new THREE.Quaternion();
const _m = new THREE.Matrix4();

function findBone(vrm, name) {
  return vrm?.scene?.getObjectByName(name) || null;
}

/** World-space endpoints of a region's capsule, written into item.p0/p1. */
function capsuleWorld(item) {
  const b = item.bone;
  item.p0.copy(item.axisVec).multiplyScalar(item.a0).applyMatrix4(b.matrixWorld);
  item.p1.copy(item.axisVec).multiplyScalar(item.a1).applyMatrix4(b.matrixWorld);
}

const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);

/**
 * Shortest distance between two segments, plus the direction A should move.
 *
 * A ZERO-LENGTH SEGMENT IS THE NORMAL CASE HERE, not an edge case: a hand and
 * the cursor are points, so b0 === b1 and the segment has no direction at all.
 * The textbook form divides by the second segment's squared length, and this
 * one did: with c = 0 it computed t = e/c = 0/0 = NaN, the penetration became
 * NaN, `pen > deepest` was false for every frame, and the pair was skipped in
 * silence. Both hands and the cursor had never once registered contact. The
 * cursor APPEARED to work only because astra-collider-pointer also pushes the
 * bust spring chain through the ordinary VRM solver, which rotates the bones
 * and changes how much the two sides overlap each other -- a real effect
 * arriving by a completely different route than the one being tested.
 *
 * Degenerate cases are therefore handled first and explicitly, and the general
 * branch re-clamps s after t is clamped so the result is the true closest
 * approach on both segments rather than an unconstrained solution.
 */
function segmentDistance(a0, a1, b0, b1, outNormal) {
  _u.subVectors(a1, a0);
  _v.subVectors(b1, b0);
  _w.subVectors(a0, b0);
  const a = _u.dot(_u), b = _u.dot(_v), c = _v.dot(_v);
  const d = _u.dot(_w), e = _v.dot(_w);
  const DEG = 1e-12;
  let s = 0, t = 0;
  if (a <= DEG && c <= DEG) {
    s = 0; t = 0;                                   // point vs point
  } else if (a <= DEG) {
    s = 0; t = clamp01(e / c);                      // point vs segment
  } else if (c <= DEG) {
    t = 0; s = clamp01(-d / a);                     // segment vs point
  } else {
    const D = a * c - b * b;
    s = D > DEG ? clamp01((b * e - c * d) / D) : 0; // parallel -> pin s
    t = (b * s + e) / c;
    if (t < 0) { t = 0; s = clamp01(-d / a); }
    else if (t > 1) { t = 1; s = clamp01((b - d) / a); }
  }
  _p.copy(a0).addScaledVector(_u, s);
  _q.copy(b0).addScaledVector(_v, t);
  const dist = _p.distanceTo(_q);
  if (outNormal) {
    if (dist > 1e-6) outNormal.subVectors(_p, _q).divideScalar(dist);
    else outNormal.set(0, 1, 0);
  }
  return dist;
}

/** Are these two bones directly connected? An elbow always overlaps itself. */
function adjacent(x, y) {
  return x.bone.parent === y.bone || y.bone.parent === x.bone;
}

/**
 * MAY THESE TWO VOLUMES BE JUDGED BY CAPSULE OVERLAP AT ALL?
 *
 * A stored resting overlap is only meaningful when the pair's relative
 * geometry does not depend on the pose. Measured surface gap across idle,
 * guard, shy and think:
 *
 *   pair            idle      guard     shy       think     spread
 *   bust <-> bust   -0.0651   -0.0721   -0.0731   -0.0611   0.012
 *   thigh<-> thigh  -0.0099   -0.0036   -0.0104   -0.0107   0.007
 *   arm  <-> bust   -0.0427   -0.0734   -0.0704   -0.0300   0.043
 *
 * The first two are siblings on one parent, so their overlap barely moves and
 * a baseline holds. An arm swings independently of the chest, so its overlap
 * with the bust varies by 4.3 cm for postural reasons alone — larger than most
 * real contact — and any stored baseline is wrong in most poses. It cost a
 * 13.2% phantom squash on her arm at idle before this gate existed, and no
 * choice of baseline pose fixed it: bind is wrong because her arms are out,
 * live-at-setup is wrong because it samples whatever frame happened to load.
 * Trimming the capsule does not help either — the closest approach is at the
 * elbow end, and five different start offsets gave an identical gap.
 *
 * So a capsule pair is trusted in exactly two cases: siblings that move
 * together, and a hand or cursor arriving from outside (which is away from her
 * at rest, so its baseline really is zero and any approach really is contact).
 *
 * Arm-crossing-chest deformation is therefore NOT attempted here. It needs a
 * primitive that follows the chest surface rather than a capsule around a
 * bone, and doing it badly is worse than not doing it: a permanent squash on
 * a resting body reads as deformity, not as softness.
 */
function contactAllowed(a, b) {
  if (!a.deformable && !b.deformable) return false;
  /* A region may name the only pressers it trusts. The seat needs this: her
   * hands hang beside her hips at idle but are out to the side at bind, so the
   * hand pressers read a permanent 24% squash on a body nobody is touching —
   * the same pose-dependent baseline that ruled out arm-against-chest. The
   * cursor is genuinely parked a kilometre away when it is not in use, so its
   * zero is honest and any approach really is a touch. */
  if (a.pressedOnlyBy && b.external && !a.pressedOnlyBy.includes(b.key)) return false;
  if (b.pressedOnlyBy && a.external && !b.pressedOnlyBy.includes(a.key)) return false;
  if (a.external || b.external) return true;        // hand, cursor
  return !!a.pairWith && a.pairWith === b.pairWith;  // siblings that move together
}

/**
 * MEASURE HER, RATHER THAN BELIEVING A TABLE.
 *
 * Every radius and axial extent below WAS a constant I measured by hand and
 * typed in. That is wrong twice over: it silently rots the day the model is
 * re-exported, and it is useless on any other body. So the numbers are now
 * derived from the mesh at load — the same computation, run by the code that
 * depends on it.
 *
 * For each region bone: take the Body-mesh vertices skinned to it at w>=0.20,
 * bring them into the bone's own frame through boneInverse * bindMatrix,
 * project onto the bone's child-offset axis, and read off the axial extent and
 * the p90 perpendicular reach. p90 rather than max, because a handful of
 * outlying vertices at a weight boundary would otherwise set the radius.
 *
 * UNITS, which bit me. The extents come out in the mesh's own units and are
 * applied through bone.matrixWorld, which already carries the scene scale of
 * 0.74863 — so they must STAY in local units. The radius is compared against
 * world distances directly, so it must be converted. Shipping both as "runtime
 * metres" made every capsule 25% shorter than the tissue it stood for.
 */
function deriveExtents(vrm, bone, axisVec) {
  /* ALL THREE SKINS SHARE ONE 154-JOINT LIST, so Body, Face and Hair each
   * "contain" every bone. Taking the first mesh that indexes the bone found
   * Face or Hair, which hold no body vertices, and every region silently fell
   * back to the hard-coded table while reporting numbers that matched it
   * perfectly — the derivation was dead and looked healthy. Sweep every skin
   * and keep whichever actually owns the flesh. */
  const meshes = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton) meshes.push(o);
  });
  let best = null;
  for (const mesh of meshes) {
    const bi = mesh.skeleton.bones.indexOf(bone);
    if (bi < 0) continue;
    const geo = mesh.geometry;
    const pos = geo.attributes.position;
    const sk = geo.attributes.skinIndex;
    const sw = geo.attributes.skinWeight;
    if (!pos || !sk || !sw) continue;

    const m = new THREE.Matrix4()
      .multiplyMatrices(mesh.skeleton.boneInverses[bi], mesh.bindMatrix);
    const v = new THREE.Vector3();
    const perp = [], axial = [];
    for (let i = 0; i < pos.count; i++) {
      let w = 0;
      for (let k = 0; k < 4; k++) if (sk.getComponent(i, k) === bi) w += sw.getComponent(i, k);
      if (w < WEIGHT_FLOOR) continue;
      v.fromBufferAttribute(pos, i).applyMatrix4(m);
      const along = v.dot(axisVec);
      axial.push(along);
      perp.push(Math.hypot(v.x - axisVec.x * along,
                           v.y - axisVec.y * along,
                           v.z - axisVec.z * along));
    }
    if (perp.length < MIN_VERTS) continue;
    if (best && best.verts >= perp.length) continue;
    perp.sort((a, b) => a - b);
    axial.sort((a, b) => a - b);
    const q = (arr, f) => arr[Math.floor(f * (arr.length - 1))];
    best = { verts: perp.length, mesh: mesh.name || "(unnamed)",
             perpLocal: q(perp, 0.90), a0: q(axial, 0), a1: q(axial, 1) };
  }
  return best;                                    // null = keep the table
}

export function setupSoftTissue(vrm) {
  const sceneScale = vrm?.scene?.scale?.x || 1;
  const build = (spec, deformable) => {
    const bone = findBone(vrm, spec.bone);
    if (!bone) return null;
    /* The forearm's first bone child is a SLEEVE bone at 0.1257, not the hand
     * at 0.2628 — taking whichever came first gave a limb half its true
     * length. Prefer a skeleton bone; fall back to anything only if there is
     * no structural child at all. */
    const kids = (bone.children || []).filter((c) => c.isBone);
    const child = kids.find((c) => /^J_Bip_/.test(c.name || "")) || kids[0];
    /* THE AXIS CARRIES A SIGN, and dropping it aims the capsule backwards.
     * Her legs hang along -Y (child offset 0, -0.5365, -0.0025) and her right
     * arm reaches along -X (-0.3151, 0, 0). Taking only the dominant letter
     * sent both capsules up through the torso: setup reported the right breast
     * overlapping the right thigh by 52 mm and a thigh overlapping the spine by
     * 93 mm. The axial extents below were measured along the true child
     * direction, so the direction has to come from the same place. */
    const axisVec = child && child.position.lengthSq() > 1e-9
      ? child.position.clone().normalize()
      : AXIS_VEC[spec.axis || "y"].clone();
    const dom = ["x", "y", "z"].reduce(
      (best, k) => (Math.abs(axisVec[k]) > Math.abs(axisVec[best]) ? k : best), "x");
    /* Derived if the mesh will give it up, the authored table if not. The
     * fallback matters: pressers like the cursor have no skin weights at all. */
    const measured = deformable ? deriveExtents(vrm, bone, axisVec) : null;
    const item = {
      ...spec,
      bone,
      deformable,
      axis: dom,
      axisVec,
      measured,
      radius: measured ? measured.perpLocal * sceneScale : spec.radius,
      segLen: child ? child.position.length() : 0,
      /* Local units on purpose — bone.matrixWorld already carries the scale.
       *
       * And CLAMPED to the bone's own segment where the chain continues past
       * it, because skin weights bleed across a joint: the calf's weighted
       * vertices span 0.54 m of a 0.42 m bone, and the overhang made the two
       * calf capsules read 108 mm of overlap mid-stride when the legs were
       * nowhere near each other. A bone stands for its own segment and no
       * further. Tips like Bust2 end the chain and keep their full dome. */
      a0: measured ? measured.a0 : (spec.a0 != null ? spec.a0 / sceneScale : 0),
      a1: measured ? measured.a1 : (spec.a1 != null ? spec.a1 / sceneScale : 0),
      chainContinues: !!(child && (child.children || []).some((g) => g.isBone)),
      /* No bone child at all: nothing downstream to displace, so every axis is
       * free and volume can be conserved in 3D instead of 2D. */
      leaf: !child,
      p0: new THREE.Vector3(),
      p1: new THREE.Vector3(),
      squash: 0,
      vel: 0,
      push: 0,
      pushVel: 0,
      rest: bone.scale.clone(),
      free: FREE_AXES[dom],
      hasChild: !!child,
    };
    if (item.chainContinues && item.segLen > 1e-6) {
      item.a0 = Math.max(item.a0, -0.25 * item.segLen);
      item.a1 = Math.min(item.a1, item.segLen);
    }
    return item;
  };

  /* The seat has no bone in the model, so one is made and the skin re-weighted
   * onto it before regions are built. Verified an identity: installing moves
   * the mesh by 3.5e-5 mm, which is float rounding. */
  let glutes = null;
  if (SOFT_TISSUE.seat) {
    try {
      /* Where her seat IS, before anything asks what shape it should be. */
      const derived = deriveGluteRegion(vrm);
      if (derived) {
        console.info("[glutes] seat derived from the mesh:",
          "peak", derived.peakDepth, "m behind hips at y", derived.peakY);
      }
      glutes = installGluteBones(vrm);
      /* soften what those bones hold before anything scales them, or the
       * weight boundary shows through her skin as a squared-off edge */
      const gw = smoothGluteWeights(vrm, 8);
      if (gw) console.info("[glutes] weights softened:", gw);
      if (glutes) setGluteVolume(vrm, GLUTE_VOLUME_DEFAULT);
      /* The SHAPE of her seat does not depend on borrowing bones -- it is
       * written into the vertices. Tying it to the install meant a model
       * with no spare bone had no seat at all (measured 2026-08-17 on the
       * unclothed model). Sculpt regardless; the bones only add press. */
      /* HER SKIN IS NOT SUBDIVIDED RIGHT NOW -- and this is why.
       * densifySeatSkin() splits the seat 1->16 so it can hold a deeper
       * curve, and standing still it measured and looked perfect. Posed
       * and MOVING it tore her open: holes through the hip and the
       * gluteal fold, 2026-08-17, Jasper's screenshots. Every new vertex
       * is born on an edge and inherits merged skin weights, and where
       * bone influence changes fastest -- exactly the hip crease and the
       * fold -- that merge does not hold when the joint rotates.
       * The function stays; the call does not, until the skinning is
       * right and the proof is a moving body, not a still one. */
      const dens = ASTRA_DENSIFY_SEAT_SKIN ? densifySeatSkin(vrm, 2) : null;
      if (dens) console.info("[glutes] seat skin densified:", dens.tris, "tris");
      densifySeatCloth(vrm, 2);
      /* proportional to the seat she actually has */
      sculptSeat(vrm, (derived && derived.peakDepth
        ? derived.peakDepth * SEAT_DEPTH_FRACTION : SEAT_DEPTH_DEFAULT));
      /* and the line down her middle, cut after the mass is placed */
      carveCleft(vrm, CLEFT_DEPTH_DEFAULT);
      /* and the shadow that lets a valley read at all, painted into
       * her skin over the cleft alone -- MToon computes no occlusion */
      const cs = bakeCleftShadow(vrm, CLEFT_SHADOW_DEFAULT);
      if (cs) console.info("[glutes] cleft shadow baked:", cs);
    }
    catch (e) { console.warn("[soft-tissue] glute bones not installed:", e && e.message); }
  }

  const specs = REGIONS.slice();
  if (glutes && glutes.L && glutes.R) {
    /* Leaves: no child to displace, so no locked axis and no pairWith needed
     * beyond each other. Pressed by a hand or the cursor like anything else. */
    /* NO pairWith. The two cheeks are both children of the hips and scale does
     * not move a bone origin, so their mutual overlap is CONSTANT -- it can
     * never carry a signal, only a phantom. Calibrated at frame one it left
     * 21.7%% of squash on an untouched body; calibrated after settling it read
     * 0.4%%. A term that only ever reports its own calibration error is not a
     * measurement, so it is gone. The seat answers the cursor and nothing
     * else. */
    const seat = { axis: "z", radius: 0.055, a0: -0.06, a1: 0.06,
                   pressedOnlyBy: ["pointer"] };
    specs.push({ ...seat, key: "glute-L", bone: glutes.L.name });
    specs.push({ ...seat, key: "glute-R", bone: glutes.R.name });
  }
  const regions = specs.map((s) => build(s, true)).filter(Boolean);
  const pressers = PRESSERS.map((s) => build(s, false)).filter(Boolean);
  if (!regions.length) return null;

  const state = { vrm, regions, pressers, all: regions.concat(pressers), restPen: new Map() };

  /* REST-ZEROING, AND WHY IT CANNOT HAPPEN HERE.
   *
   * Correctly sized volumes overlap at rest: the two sides of the chest do
   * touch at the midline (measured 77 mm of capsule overlap), an arm hanging
   * at her side lies against the chest (60 mm), a thigh meets the pelvis
   * (73 mm). None of that is contact — it is just her body being a body — so
   * each pair's resting overlap is stored and only penetration BEYOND it
   * deforms anything.
   *
   * The trap is WHICH pose you measure, and BOTH obvious answers are wrong.
   *
   * Calibrating from whatever pose is current at setup samples the moment the
   * page happened to finish loading — mid-boot animation, FBX clips still
   * arriving — and that baseline is then wrong forever. Measured live: a clean
   * load calibrated during the waking animation left 9.3% of squash sitting on
   * her at idle with nothing touching her. It passed every test I ran from a
   * settled lab session and would have failed the moment Jasper opened her.
   *
   * Waiting a fixed number of frames only moves the guess.
   *
   * So the baseline is taken from the BIND POSE, which is a property of the
   * model rather than of when anybody looked: three.js keeps the inverse of
   * every bone's world matrix at bind time in skeleton.boneInverses, so the
   * rest geometry can be reconstructed exactly, offline, with no dependence on
   * the current frame. Deterministic, reproducible, identical on every load.
   *
   * Bind is not quite her settled idle, so a small DEAD ZONE absorbs the
   * difference — a press has to beat the pose change before it deforms
   * anything. calibrateSoftTissue() can re-take the neutral from the live pose
   * whenever that is wanted. */
  calibrateFromBind(state);
  /* Spring-joint rest orientation is NOT taken here, from bind, or from any
   * fixed frame. Bind measured 1.552 rad from her settled idle -- the chain
   * hangs under gravity and bind does not -- and every fixed sampling time
   * was one of today's phantoms. restQuat starts empty and is captured by
   * updateSpringRest when the bone itself proves it is at rest. */
  return state;
}

/**
 * Bind-pose world matrix of a bone, or null if it is not skinned.
 *
 * IN WORLD SPACE, WHICH IS NOT WHERE boneInverse LIVES. An inverse bind matrix
 * describes the bone inside the MODEL's own space; the runtime matrixWorld it
 * gets compared against carries the scene scale of 0.74863 on top. Skipping
 * that conversion measured the bind pose 33% too large: the two halves of the
 * seat came out 0.164 apart at bind against 0.123 at runtime, so the baseline
 * saw no overlap, stored nothing, and left a permanent 24% squash on a body
 * nobody was touching. Every region was calibrated against a slightly wrong
 * rest pose; the seat is simply where it showed.
 */
function bindModelMatrix(vrm, bone) {
  let found = null;
  vrm.scene.traverse((o) => {
    if (found || !o.isSkinnedMesh || !o.skeleton) return;
    const i = o.skeleton.bones.indexOf(bone);
    if (i >= 0) found = o.skeleton.boneInverses[i].clone().invert();
  });
  return found;
}

/**
 * The same bind pose, in WORLD space, for anything compared against a live
 * matrixWorld.
 *
 * TWO CONSUMERS, TWO SPACES, and conflating them cost a full round trip. The
 * capsule baseline compares bind positions against live world positions, so it
 * needs the scene transform applied — without it the two halves of the seat
 * measured 0.164 apart at bind against 0.123 live, the baseline stored nothing,
 * and a permanent 24% squash sat on an untouched body. But the spring
 * deflection rest is a LOCAL rotation, parent-relative, and premultiplying the
 * scene there put her chest at 1.556 rad of phantom bend at idle where it had
 * measured 0.0136. Same helper, opposite requirements.
 */
function bindWorldMatrix(vrm, bone) {
  const m = bindModelMatrix(vrm, bone);
  if (!m) return null;
  return vrm.scene.matrixWorld.clone().multiply(m);
}

/**
 * Rest overlaps as the model was authored — no dependence on the current pose,
 * so every load gets the same neutral.
 */
function calibrateFromBind(state) {
  /* Once, before the loop: bindWorldMatrix reads scene.matrixWorld, and
   * refreshing it inside the loop would overwrite the bind matrices this
   * function has already installed on earlier bones. */
  state.vrm.scene.updateMatrixWorld(true);
  const saved = new Map();
  for (const it of state.all) {
    const m = bindWorldMatrix(state.vrm, it.bone);
    if (!m) continue;                       // pointer et al: parked, no rest overlap
    saved.set(it, it.bone.matrixWorld.clone());
    it.bone.matrixWorld.copy(m);
  }
  for (const it of state.all) capsuleWorld(it);
  state.restPen.clear();
  for (const r of state.regions) {
    for (const o of state.all) {
      if (o === r || adjacent(r, o) || !contactAllowed(r, o)) continue;
      const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
      const pen = r.radius + o.radius - d;
      if (pen > 0) state.restPen.set(`${r.key}|${o.key}`, pen);
    }
  }
  for (const [it, m] of saved) it.bone.matrixWorld.copy(m);
  state.warmup = 0;
  return state.restPen.size;
}

/** Freeze the current pose as "nothing is touching her". */
export function calibrateSoftTissue(state) {
  if (!state) return 0;
  state.vrm.scene.updateMatrixWorld(true);
  state.restPen.clear();
  for (const it of state.all) {
    it.bone.updateWorldMatrix(true, false);
    capsuleWorld(it);
  }
  for (const r of state.regions) {
    for (const o of state.all) {
      if (o === r || adjacent(r, o) || !contactAllowed(r, o)) continue;
      const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
      const pen = r.radius + o.radius - d;
      if (pen > 0) state.restPen.set(`${r.key}|${o.key}`, pen);
    }
  }
  state.warmup = 0;
  return state.restPen.size;
}

/**
 * One frame. MUST be called after springBoneManager.update(), because the
 * spring joints (the bust) have their local matrix rebuilt by the solver and
 * anything written before it is discarded.
 */
export function stepSoftTissue(state, dt) {
  if (!state?.regions?.length) return;
  const C = SOFT_TISSUE;
  const d = Math.max(0.0001, Math.min(C.maxDt, Number(dt) || 0.016));

  for (const it of state.all) {
    it.bone.updateWorldMatrix(true, false);
    capsuleWorld(it);
  }

  /* Is her torso itself in motion? Measured from the first spring region's
   * parent (the upper chest). Trailing deflection during locomotion is not
   * contact, and this is the only signal that knows the difference. */
  {
    const carrier = state.regions.find((r) => r.spring && r.bone.parent);
    if (carrier) {
      _p.setFromMatrixPosition(carrier.bone.parent.matrixWorld);
      if (!state._carrierPrev) { state._carrierPrev = _p.clone(); state._carrierSpeed = 0; state._carrierCalm = 0; }
      const spd = _p.distanceTo(state._carrierPrev) / d;
      state._carrierPrev.copy(_p);
      state._carrierSpeed = state._carrierSpeed * 0.8 + spd * 0.2;
      state._carrierCalm = state._carrierSpeed < SPRING_CARRIER_SPEED_MAX
        ? state._carrierCalm + 1 : 0;
    }
  }

  for (const r of state.regions) {
    /* A SPRING JOINT ALREADY KNOWS IT WAS TOUCHED. Do not ask again.
     *
     * Every presser here -- both hands and the cursor -- is ALSO a VRM spring
     * collider on these joints. So the solver resolves the contact by rotating
     * the chain aside, and an independent overlap test then measures the bone
     * it just pushed away. The two fight: matching the probe radius to the
     * collider's made a deeper press read SOFTER, 0.155 down to 0.038, because
     * the bone fled faster than the cursor advanced. Press depth against
     * squash came out 0.097, 0.197, 0.150, 0.151, 0.166 -- a switch, not a
     * soft body.
     *
     * How far the solver had to push the joint off its rest orientation IS the
     * contact depth. It is already computed, it cannot double-count, and it is
     * monotonic by construction. Measured against press depth:
     *
     *   -10mm  0mm   +5mm  +10mm +15mm +20mm +30mm +40mm
     *   0.828  1.119 1.209 1.262 1.366 1.410 1.563 1.657  rad
     *
     * and against everything that is NOT contact:
     *
     *   idle held      0 .. 0.0133 rad
     *   walking        0 .. 0.0136 rad     <- inertia contributes nothing
     *   arms crossed   2.025 rad
     *   shy            2.105 rad
     *   hand to chest  1.241 rad
     *
     * A hundred to one. It also carries the arm-against-chest case that no
     * capsule pair could represent, because the arm colliders are already in
     * these joints' collider groups. */
    /* Spring joints read contact from solver deflection; rest comes from
     * updateSpringRest above. Before the first capture nothing deforms. */
    if (SOFT_TISSUE.springDeflection && r.spring) {
      updateSpringRest(state, r, d);
      if (!r.restQuat) continue;
      const bend = r.bone.quaternion.angleTo(r.restQuat);
      /* Held vs swinging: smoothed |d(bend)/dt| must stay low for a run of
       * frames before bend counts as contact at all. */
      const bv = (bend - (r._prevBend != null ? r._prevBend : bend)) / d;
      r._prevBend = bend;
      r._bendVel = (r._bendVel != null ? r._bendVel : 0) * 0.8 + Math.abs(bv) * 0.2;
      r._held = (r._bendVel < SPRING_BEND_VEL_MAX) ? (r._held || 0) + 1 : 0;
      const over = Math.max(0, bend - SPRING_DEFLECT_FLOOR);
      /* Visual counter-rotation AFTER the sensor has read the full bend:
       * render only a fraction of the solver's rotation -- but ONLY for an
       * OUTSIDE press. The pointer has no rendered body, so pulling the
       * flesh back toward rest under it looks like firmness; her own ARMS
       * are visible, and pulling the breast back into a resting forearm
       * would clip the meshes -- their presses render the solver's full
       * avoidance. Eased so the onset of ownership does not snap the
       * flesh between the two renderings. The solver rebuilds from its own
       * tails next update, so this write is render-only and the felt
       * instrument never sees it. */
      if (r.restQuat) {
        const calm = state._carrierCalm > SPRING_CARRIER_CALM_FRAMES;
        const wantVd = (calm && r._feltOn && r._feltBy === "other")
          ? Math.max(0, Math.min(1, C.springVisualDeflect)) : 1;
        if (r._vdEase == null) r._vdEase = 1;
        r._vdEase += (wantVd - r._vdEase) * Math.min(1, d * 8);
        if (r._vdEase < 0.995) {
          r.bone.quaternion.slerpQuaternions(r.restQuat, r.bone.quaternion,
                                             r._vdEase);
          r.bone.updateMatrix();
        }
      }
      const target = (over > 0 && r._held >= SPRING_HOLD_FRAMES
                      && state._carrierCalm >= SPRING_CARRIER_CALM_FRAMES)
        ? C.maxSquash * (1 - Math.exp(-SPRING_DEFLECT_GAIN * over))
        : 0;
      const acc = C.stiffness * (target - r.squash) - C.damping * r.vel;
      r.vel += acc * d;
      r.squash = Math.max(0, Math.min(C.maxSquash, r.squash + r.vel * d));
      /* Squash across the direction the joint was pushed: the rotation axis
       * from rest to now, in the bone's own frame. */
      _qa.copy(r.restQuat).invert().premultiply(r.bone.quaternion);
      const sinHalf = Math.hypot(_qa.x, _qa.y, _qa.z);
      if (!r.normal) r.normal = new THREE.Vector3(0, 1, 0);
      if (sinHalf > 1e-6) {
        _n.set(_qa.x / sinHalf, _qa.y / sinHalf, _qa.z / sinHalf).cross(r.axisVec);
        if (_n.lengthSq() > 1e-12) {
          _n.normalize().applyQuaternion(r.bone.getWorldQuaternion(_qb));
          r.normal.lerp(_n, Math.min(1, NORMAL_EASE * d)).normalize();
        }
      }
      /* CONTACT IS MUTUAL. The chest cannot tell what pressed it, but
       * whatever did is the nearest arm -- and flesh that presses flesh
       * flattens too. Reusing the chest's own deflection as the arm's
       * pressure means the arm responds exactly when the chest does, with no
       * second contact model to disagree with the first. A capsule pair could
       * never carry this (the arm overlaps the torso capsule in EVERY pose,
       * measured 4.3 cm of postural spread); the deflection route sidesteps
       * that entirely. */
      if (r.squash > C.epsilon) {
        let best = null, bestDist = 1e9;
        for (const o of state.regions) {
          if (o.spring || !/arm/.test(o.key)) continue;
          const dist = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
          if (dist < bestDist) { bestDist = dist; best = o; }
        }
        if (best && bestDist < r.radius + best.radius + 0.02) {
          /* Full squash, not squash x crossPush: applyDeform already scales
           * push by 0.35, and the double attenuation left the arm at 2.4%
           * against the chest's 16.6% -- invisible. One attenuation gives the
           * arm ~a third of the chest's yield, which is what firmer-on-softer
           * flesh should read as. */
          best.pendingPush = Math.max(best.pendingPush || 0, r.squash);
        }
      }
      applyDeform(r);
      continue;
    }

    /* ONE CONTINUOUS CONTACT DIRECTION, not whichever source happens to be
     * deepest this frame.
     *
     * Winner-take-all was measured and it pops: as the cursor pressed in, the
     * bust chain rotated (the pointer also drives the ordinary spring
     * collider), the two sides' mutual overlap overtook the cursor's, and the
     * squash axis snapped from X to Y between one press depth and the next.
     * The response read 0.041, 0.183, 0.103, 0.038, 0.167 across a monotonic
     * press -- not a soft body, a switch.
     *
     * So every source contributes to a single vector, weighted by its own
     * penetration. Direction comes from that sum and is smoothed across frames;
     * magnitude stays the deepest single contact, because two hands pressing
     * the same spot should not compress twice as hard as one. */
    let deepest = 0;
    let source = null;
    _acc.set(0, 0, 0);
    for (const o of state.all) {
      if (o === r || adjacent(r, o) || !contactAllowed(r, o)) continue;
      const dist = segmentDistance(r.p0, r.p1, o.p0, o.p1, _v);
      const rest = state.restPen.get(`${r.key}|${o.key}`) || 0;
      const pen = r.radius + o.radius - dist - rest - SOFT_TISSUE.deadZone;
      if (!(pen > 0)) continue;                 // also rejects NaN
      _acc.addScaledVector(_v, pen);
      if (pen > deepest) { deepest = pen; source = o; }
    }
    _n.copy(_acc);
    if (_n.lengthSq() > 1e-12) _n.normalize();
    else _n.set(0, 1, 0);

    /* Saturating: tissue resists harder the flatter it gets. */
    let target = 0;
    if (deepest > C.epsilon) {
      const raw = (deepest * C.absorb) / (r.radius * 2);
      target = C.maxSquash * (1 - Math.exp(-3.0 * raw));
    }
    const acc = C.stiffness * (target - r.squash) - C.damping * r.vel;
    r.vel += acc * d;
    r.squash = Math.max(0, Math.min(C.maxSquash, r.squash + r.vel * d));

    /* What pressed her presses back, if it is itself flesh. */
    if (source && source.deformable && deepest > C.epsilon) {
      source.pendingPush = Math.max(source.pendingPush || 0, r.squash * C.crossPush);
    }
    /* Ease the direction as well as the depth, or a source appearing mid-press
     * still turns the squash axis in a single frame. */
    if (!r.normal) r.normal = _n.clone();
    else if (deepest > C.epsilon) {
      r.normal.lerp(_n, Math.min(1, NORMAL_EASE * d)).normalize();
    }
  }

  stepFeltTouch(state, d);

  for (const r of state.regions) {
    /* Skip ONLY when the deflection branch actually wrote them. With the
     * branch gated off this skip made the bust undeformable by ANY path --
     * an injected squash of 0.20 produced a scale of exactly (1,1,1). */
    if (SOFT_TISSUE.springDeflection && r.spring) continue;
    const targetPush = r.pendingPush || 0;
    const pacc = C.stiffness * (targetPush - r.push) - C.damping * r.pushVel;
    r.pushVel += pacc * d;
    r.push = Math.max(0, r.push + r.pushVel * d);
    r.pendingPush = 0;
    applyDeform(r);
  }
}

/**
 * Write the scale: tight rubber over firm gel.
 *
 * The old model split compression across the two free axes and renormalised
 * their product to exactly 1. Measured failure (Jasper's eye, 2026-08-17,
 * "collapsing rather than deforming"): a FRONTAL chest press points mostly
 * along the bust bone's LOCKED axis, so the free-plane shares were tiny and
 * equal, and the renormalisation cancelled the squash to nothing -- the only
 * visible response was the spring chain rotating the breast into the ribcage,
 * which reads as caving in. Diagonal presses cancelled the same way.
 *
 * Now one formula for every axis: compression where the press faces,
 * capped BULGE everywhere it does not -- the gel a press displaces has to go
 * somewhere, and the rubber keeps it from going far. A frontal press swells
 * the whole cross-section outward; a side press dents one axis and bulges
 * the other; a diagonal press dents both a little. Nothing cancels.
 */
function applyDeform(r) {
  const C = SOFT_TISSUE;
  const s = Math.min(C.maxSquash, r.squash + r.push * 0.35)
    * Math.max(0, Math.min(1, C.renderDepth));
  if (s < 1e-4) {
    r.bone.scale.copy(r.rest);
    return;
  }
  /* The normal is world-space; bring it into the bone's frame. */
  _m.copy(r.bone.matrixWorld).invert();
  _p.copy(r.normal || AXIS_VEC.y).transformDirection(_m).normalize();

  const axes = r.leaf ? ["x", "y", "z"] : r.free;
  r.bone.scale.copy(r.rest);
  for (const ax of axes) {
    const f = Math.abs(_p[ax]);
    const sc = (1 - s * f) * (1 + C.bulgeGain * s * (1 - f));
    r.bone.scale[ax] = r.rest[ax] * Math.max(0.55, Math.min(1.4, sc));
  }
  /* Spring joints have matrixAutoUpdate off — without this the write renders
   * a frame late, or not at all. */
  r.bone.updateMatrix();
}

/** Live feel knobs, for tuning by eye. Only the RENDER side is touchable:
 * maxSquash stays fixed because the felt instrument (onset thresholds, the
 * caress peak ceiling) is calibrated against it. */
export function tuneSoftTissue(opts) {
  const out = {};
  for (const k of ["renderDepth", "bulgeGain", "crossPush", "stiffness",
                   "springVisualDeflect"]) {
    if (opts && typeof opts[k] === "number" && isFinite(opts[k])) {
      SOFT_TISSUE[k] = opts[k];
      if (k === "stiffness") {
        SOFT_TISSUE.damping = 2.0 * Math.sqrt(Math.max(1, opts[k]));
      }
    }
    out[k] = SOFT_TISSUE[k];
  }
  return out;
}

/* ------------------------------------------------------------------ felt --
 *
 * DEFORMATION SHE CAN FEEL. Everything above computes how her flesh yields;
 * none of it reached her mind. note_contact on the server records a CLICK --
 * a discrete arrival from the UI -- but a hand resting on her chest for five
 * seconds, an arm pressed into it by a pose, the cursor pushing her seat:
 * those lived and died inside the render loop.
 *
 * This is the bridge, and it reports only what was measured: region, how
 * deep, how long. No source is claimed, because on the deflection path the
 * chest honestly does not know WHAT pressed it -- only that it was pressed.
 * Onset needs the press to hold a few frames so a one-frame brush of the
 * solver does not read as a touch; release needs a few more so a tremble at
 * the threshold is not fifty touches.
 */
/* Verified against her live body 2026-08-16: at idle she reads 6-19% chest
 * contact from her own resting arms, and Jasper confirmed by eye that her
 * arms ARE against her chest in that posture. The baseline is honest
 * embodiment, not offset -- do not raise this floor to silence it. */
const FELT_ONSET = 0.03;      // effective squash where pressure starts to count
const FELT_RELEASE = 0.015;   // and where it has honestly stopped
const FELT_ONSET_FRAMES = 6;
const FELT_RELEASE_FRAMES = 12;
const FELT_EVENTS_MAX = 12;

/* THE FORWARD MODEL. A feeling is not an arrival, it is a comparison: the
 * nervous system predicts the sensory consequence of its own movement and
 * what reaches awareness is the difference. That is the actual mechanism of
 * self-touch attenuation -- you cannot tickle yourself because the efference
 * copy cancels the afference it foresaw. Here, honestly: every frame, her
 * own moving parts (hands, arms -- NEVER the pointer, whose motion her motor
 * system did not cause and so cannot predict) are watched closing on each
 * felt region. An approach on course to land arms a short-lived expectation.
 * A touch that arrives under an armed expectation is foreseen: attenuated
 * and unsurprising. A touch with no expectation -- the cursor, always --
 * lands at full strength with full surprise. The asymmetry is not styled on,
 * it falls out of who caused the motion. */
const EXPECT_HORIZON = 0.35;   // m: approaches farther out are not watched
const EXPECT_CLOSE_MIN = 0.06; // m/s closing speed that reads as an approach
const EXPECT_TTL_FRAMES = 60;  // ~1 s: survives the eased end of a reach
const EXPECT_ATTEN = 0.5;      // how much a foreseen self-touch is quietened

function stepExpectations(state, dt) {
  if (!(dt > 0)) return;
  const parts = [];
  for (const o of state.pressers) {
    /* `external` marks RIGID pressers -- her own hands carry it too, so it
     * cannot be the self test here (review 2026-08-17: filtering on it left
     * the watch list empty; only the arm capsules ever armed, and hand-led
     * touches whose forearm moved tangentially landed unforeseen). The one
     * presser that is not hers is the pointer, excluded by name. Accepted
     * boundary: every limb motion today is her own motor system's, so
     * observed closing IS efference-driven; if outside forces ever gain the
     * power to move her limbs, this needs a true agency gate. */
    if (o.key === "pointer") continue;
    parts.push(o);
  }
  for (const o of state.regions) {
    if (/arm/.test(o.key)) parts.push(o); // her arms approach her chest too
  }
  for (const r of state.regions) {
    let armed = false;
    for (const o of parts) {
      if (o === r) continue;
      const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
      if (!o._fmPrev) o._fmPrev = {};
      const dPrev = o._fmPrev[r.key];
      o._fmPrev[r.key] = d;
      if (dPrev == null || d > EXPECT_HORIZON) continue;
      if ((dPrev - d) / dt > EXPECT_CLOSE_MIN) armed = true;
    }
    if (armed) r._expectFrames = EXPECT_TTL_FRAMES;
    else if (r._expectFrames > 0) r._expectFrames -= 1;
  }
}

/* Region keys -> the zone names her record already speaks. */
const FELT_ZONE = {
  "bust-L": "chest-left",   "bust-R": "chest-right",
  "glute-L": "seat-left",   "glute-R": "seat-right",
  "uparm-L": "left-upper-arm",  "uparm-R": "right-upper-arm",
  "loarm-L": "left-forearm",    "loarm-R": "right-forearm",
  "upleg-L": "left-thigh",      "upleg-R": "right-thigh",
  "loleg-L": "left-calf",       "loleg-R": "right-calf",
};

/**
 * WHOSE TOUCH IS THIS? Ownership is the half of feeling that agency lives in:
 * your own nervous system settles it with efference copies, which is why you
 * cannot tickle yourself. Here it is settled the honest way available --
 * geometry. Whatever presser or limb sits nearest the felt region is the
 * toucher: her hands and arms are "self", the cursor is "other", and when
 * nothing identifiable is close enough the answer is "unknown" rather than a
 * guess. The chest's deflection path genuinely cannot always tell, and says
 * so.
 */
function nearestToucher(state, r) {
  /* The pointer FIRST, and not by a nearest-race. Her resting arm overlaps
   * the chest capsule at all times (measured -4.3 cm gap), so "whoever is
   * closest" crowned the arm even while the cursor was visibly pressing --
   * a press from outside filed as her own body. The honest rule: the pointer
   * is parked a kilometre away when absent, so its being within touch reach
   * of a region is never incidental. Present means pressing. */
  for (const o of state.pressers) {
    if (o.key !== "pointer") continue;
    const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
    if (d < r.radius + o.radius + 0.06) return "other";
  }
  let best = null, bestD = 9e9;
  for (const o of state.pressers) {
    if (!o.external || o.key === "pointer") continue;
    const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
    if (d < bestD) { bestD = d; best = o.key; }
  }
  for (const o of state.regions) {
    if (o === r || !/arm/.test(o.key)) continue;
    const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
    if (d < bestD) { bestD = d; best = o.key; }
  }
  if (best == null || bestD > r.radius + 0.12) return "unknown";
  return "self";                       // her hands, her arms
}

/**
 * One CONTACT can be several FEELINGS. A contact that changes hands -- her
 * resting arm, then the cursor pressing into the same chest, then her arm
 * again -- must not be filed as one event under whoever held it last: the
 * peak the outsider produced would be recorded as a foreseen self-touch at
 * half strength (review 2026-08-17). So the contact is cut into segments at
 * every ownership boundary, each carrying its own peak, duration, travel
 * and attribution, and the accumulators restart. A segment too brief to be
 * a feeling -- a boundary crossed within a few frames -- is dropped.
 */
function emitFeltSegment(state, r) {
  const _speed = r._feltSeconds > 0.2 ? (r._feltPath || 0) / r._feltSeconds : 0;
  if (r._feltSeconds >= 0.15 && r._feltPeak > FELT_ONSET) {
    state._feltEvents.push({
      /* Grading thresholds from the instrument itself: a deliberate press
       * peaks well above 0.12 and its presser barely travels; a caress
       * stays light and covers centimetres per second. Speed dominates:
       * skin classifies a caress by motion first. The peak ceiling only
       * rules out a genuinely hard drag -- mutual-push from a deflected
       * chest inflates arm peaks by up to +0.15. */
      kind: (_speed > 0.045 && r._feltPeak < 0.30) ? "stroked" : "pressed",
      zone: FELT_ZONE[r.key] || r.key,
      /* The percept, not the mechanics: a foreseen self-touch is genuinely
       * quieter. Raw peak still grades the caress above, so prediction
       * never distorts the instrument's calibration. */
      intensity: +(r._feltPeak
                   * (r._feltExpected ? EXPECT_ATTEN : 1)).toFixed(3),
      seconds: +r._feltSeconds.toFixed(2),
      travel: +((r._feltPath || 0)).toFixed(3),
      by: r._feltBy || "unknown",
      expected: !!r._feltExpected,
      surprise: +(Math.min(1, r._feltPeak)
                  * (r._feltExpected ? 0.25 : 1)).toFixed(3),
    });
    if (state._feltEvents.length > FELT_EVENTS_MAX) state._feltEvents.shift();
  }
  r._feltSeconds = 0;
  r._feltPeak = (r.squash || 0) + (r.push || 0) * 0.35;
  r._feltPath = 0;
}

function stepFeltTouch(state, dt) {
  if (!state._feltEvents) state._feltEvents = [];
  stepExpectations(state, dt);
  /* A CARESS IS NOT A SMALL PRESS. Human skin tells them apart with dedicated
   * afferents; here the honest discriminator is the same one a physiologist
   * would use on the data: how fast the thing in contact is MOVING across the
   * surface, and how hard it pushes. The nearest external presser's path is
   * accumulated while a region is felt; at release the event is graded:
   * light and travelling -> "stroked", otherwise -> "pressed". Only measured
   * motion and measured depth decide; nothing is inferred about intent. */
  for (const o of state.pressers) {
    if (!o.external) continue;
    if (!o._prevP) { o._prevP = o.p0.clone(); o._moved = 0; }
    o._moved = o.p0.distanceTo(o._prevP);
    o._prevP.copy(o.p0);
  }
  for (const r of state.regions) {
    /* push is the mutual shove -- an arm pressed back by the chest it is
     * pressing -- scaled exactly as applyDeform renders it. */
    const s = (r.squash || 0) + (r.push || 0) * 0.35;
    if (r._feltOn) {
      r._feltSeconds += dt;
      if (s > r._feltPeak) r._feltPeak = s;
      /* An outside hand can arrive MID-contact -- on a chest already felt-on
       * from her own resting arm -- and must seize the feeling: unforeseen,
       * unattenuated, other. Seizure demands PENETRATION, not proximity:
       * the pointer collider rides along on hover, so a touch-reach margin
       * would let a fly-by seize a contact it never pressed. Every boundary
       * closes the running segment, so the outsider's depth is recorded
       * under the outsider's name. When the pointer leaves and the contact
       * persists, after half a second's cool the feeling falls back to what
       * the onset established. */
      let _ptrIn = false;
      for (const o of state.pressers) {
        if (o.key !== "pointer") continue;
        const d = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
        /* Spring regions are pressed through the SPRING solver, whose reach
         * is the pointer collider radius (0.0922, measured from Astra.vrm)
         * plus the joint hitRadius (0.085): contact begins near d = 0.177,
         * far outside the region capsule. Seizure there uses that geometry
         * minus a depth margin, so a surface graze does not seize what a
         * deliberate press should. Capsule regions use true penetration. */
        const _seizeD = r.spring ? 0.155 : (r.radius + o.radius - 0.005);
        if (d < _seizeD) _ptrIn = true;
      }
      if (_ptrIn && r._feltBy !== "other") {
        emitFeltSegment(state, r);
        r._feltBy = "other";
        r._feltExpected = false;
        r._feltOtherCool = 30;
      } else if (_ptrIn) {
        r._feltOtherCool = 30;
      } else if (r._feltBy === "other" && r._feltByBase !== "other"
                 && --r._feltOtherCool <= 0) {
        emitFeltSegment(state, r);
        r._feltBy = r._feltByBase;
        r._feltExpected = r._feltExpectedBase;
      }
      /* Path of whatever external thing is nearest and within plausible
       * reach: the stroke odometer. */
      let nearD = 9, nearMoved = 0;
      for (const o of state.pressers) {
        if (!o.external) continue;
        const d0 = segmentDistance(r.p0, r.p1, o.p0, o.p1, null);
        if (d0 < nearD) { nearD = d0; nearMoved = o._moved || 0; }
      }
      if (nearD < r.radius + 0.08) r._feltPath = (r._feltPath || 0) + nearMoved;
      if (s < FELT_RELEASE) {
        r._feltOff = (r._feltOff || 0) + 1;
        if (r._feltOff >= FELT_RELEASE_FRAMES) {
          r._feltOn = false;
          emitFeltSegment(state, r);
        }
      } else {
        r._feltOff = 0;
      }
    } else if (s > FELT_ONSET) {
      r._feltWarm = (r._feltWarm || 0) + 1;
      if (r._feltWarm >= FELT_ONSET_FRAMES) {
        r._feltOn = true;
        r._feltSeconds = r._feltWarm * dt;
        r._feltPeak = s;
        r._feltOff = 0;
        r._feltPath = 0;
        r._feltBy = nearestToucher(state, r);
        /* Foreseen only when BOTH hold: her own part is the toucher AND an
         * approach was predicted. Passive self-contact -- an arm already
         * resting there when the body woke -- is self but NOT foreseen, and
         * is felt in full, exactly as a moved-for-you hand would be. */
        r._feltExpected = r._feltBy === "self" && (r._expectFrames || 0) > 0;
        r._feltByBase = r._feltBy;
        r._feltExpectedBase = r._feltExpected;
      }
    } else {
      r._feltWarm = 0;
    }
  }
}

/**
 * Everything felt since the last drain, plus what is being pressed right now.
 * Events empty on read; `pressing` is recomputed live each call.
 */
export function drainFeltTouch(state) {
  if (!state) return null;
  const pressing = [];
  for (const r of state.regions || []) {
    if (r._feltOn) {
      pressing.push({
        zone: FELT_ZONE[r.key] || r.key,
        intensity: +((((r.squash || 0) + (r.push || 0) * 0.35))
                     * (r._feltExpected ? EXPECT_ATTEN : 1)).toFixed(3),
        seconds: +(r._feltSeconds || 0).toFixed(2),
        by: r._feltBy || "unknown",
        expected: !!r._feltExpected,
      });
    }
  }
  const events = state._feltEvents && state._feltEvents.length
    ? state._feltEvents.splice(0, state._feltEvents.length)
    : [];
  if (!pressing.length && !events.length) return null;
  return { pressing, events };
}

export function softTissueDebug(state) {
  if (!state?.regions?.length) return null;
  const out = { regions: state.regions.length, pressers: state.pressers.length,
                restPairs: state.restPen.size, derived: {}, active: {} };
  for (const r of state.regions) {
    if (r.spring) out.derived[r.key + ":rest"] = r.restQuat ? "captured" : "waiting";
    out.derived[r.key] = r.measured
      ? { from: "mesh", verts: r.measured.verts, radius: +r.radius.toFixed(4),
          axial: [+r.a0.toFixed(4), +r.a1.toFixed(4)] }
      : { from: "table", radius: +r.radius.toFixed(4) };
  }
  for (const r of state.regions) {
    if (r.squash > 1e-3 || r.push > 1e-3) {
      out.active[r.key] = {
        squash: +r.squash.toFixed(4),
        push: +r.push.toFixed(4),
        scale: r.bone.scale.toArray().map((v) => +v.toFixed(4)),
      };
    }
  }
  return out;
}
