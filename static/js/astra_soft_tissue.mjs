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
import { installGluteBones, bindCoverToOccupant, encloseCover, GLUTE_VOLUME_DEFAULT, setGluteVolume, SEAT_DEPTH_DEFAULT, sculptSeat, densifySeatCloth, deriveGluteRegion, SEAT_DEPTH_FRACTION, densifySeatSkin, smoothGluteWeights, carveCleft, CLEFT_DEPTH_DEFAULT, bakeCleftShadow, CLEFT_SHADOW_DEFAULT } from "/static/js/astra_glutes.mjs";
import { attachFleshColliders } from "/static/js/astra_vrm_springs.mjs";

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
  springVisualDeflect: 0.55,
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
  /* BUST TISSUE (2026-09-09). The breast is a SURFACE, and this is the
   * surface. Everything else in this file moves bones: the spring swings
   * the breast, the squash scales it. Measured on the skinned mesh at shy's
   * hold that left 45-53 mm of arm inside the breast outline while the
   * capsule solver read 0-3 mm, and at plain idle the hanging upper arms
   * already sat 26-33 mm inside the outer edge of each breast. Jasper's
   * rule: outlines are sovereign, they may squash, never intersect -- and
   * "rotating the bust bone is lazy". See stepBustTissue. */
  bustTissue: {
    on: true,
    gap: 0.003,            // world m: skin never quite touches skin
    skinUnderCloth: 0.006, // world m: the skin under the top keeps this much more, so the two never coincide
    ring: 0.16,            // MODEL units: how far around each breast axis the region reaches (150 verts a side)
    sigma: 0.03,           // MODEL units: bulge kernel width (~2 cm)
    bulgeGain: 0.5,        // fraction of displaced volume that reappears around the dent
    bulgeCap: 0.6,         // no bulge taller than this fraction of the deepest dent
    omega: 22,             // rad/s: recovery frequency (~3.5 Hz)
    zeta: 0.35,            // damping ratio: under-damped, so it wobbles once on the way back
    handLen: 0.08,         // world m: hand capsule from the wrist toward the middle finger
    handR: 0.040,          // world m
    shoulderUp: 0.06,      // world m: the upper-arm capsule reaches this far past the joint, over the deltoid
    maxCompress: 0.09,     // world m: no vertex compresses deeper than a breast; past this the POSE is wrong
    bandLo: -0.17,         // MODEL units below Bust1: the region's floor -- just past the crop top's hem (-0.154), which a clasped forearm presses. -0.15 left the hem rigid (the arm read 18-27 mm inside it); -0.30 reached the waist and a hanging sleeve dented it 32 mm
    bandHi: 0.06,          // MODEL units above Bust1: its ceiling -- below the shoulder crease, where the sleeve enters the torso by design
    reach: 0.08,           // world m: an arm vertex further than this from a breast vertex is not touching it
    nearArm: 0.13,         // world m: breast vertices further than this from every arm BONE skip the search
  },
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
  /* a capsule along the hand, not a sphere at the wrist (2026-09-09): the
   * separation solver now pairs it with the bust, and a wrist is not where
   * a clasped hand meets a breast */
  { key: "hand-L",  bone: "J_Bip_L_Hand",       radius: 0.040, a0: 0, a1: 0.09, external: true },
  { key: "hand-R",  bone: "J_Bip_R_Hand",       radius: 0.040, a0: 0, a1: 0.09, external: true },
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
      /* soften what those bones hold so a press does not show a hard edge.
       * Do NOT sculpt, densify, carve, or rest-scale the seat: the VRM mesh
       * is the shape. The bones only jiggle. */
      const gw = smoothGluteWeights(vrm, 8);
      if (gw) console.info("[glutes] weights softened:", gw);
      if (glutes) {
        const cover = bindCoverToOccupant(vrm, glutes);
        if (cover && cover.verts) {
          console.info("[flesh] cover verts bound to occupant:", cover.verts);
        }
        const enc = encloseCover(vrm, glutes);
        if (enc && enc.verts) {
          console.info("[flesh] cover enclosed occupant:", enc.verts);
        }
        setGluteVolume(vrm, 1);
      }
      try {
        const n = attachFleshColliders(vrm);
        if (n) console.info("[flesh] cloth colliders on flesh bones:", n);
      } catch (ce) {
        console.warn("[glutes] cloth colliders skipped:", ce && ce.message);
      }
      console.info("[glutes] authored mesh kept; jiggle bones only");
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
    const seat = { axis: "z", radius: 0.09, a0: -0.05, a1: 0.05,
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

/* ------------------------------------------------------------ bust tissue --
 * THE BREAST IS A SURFACE, NOT A HINGE (Jasper, 2026-09-09: "rotating the
 * bust bone is lazy"; "bust should deform and move as breast tissue should
 * and fall back afterwards"; "nothing should be clipping in to anything").
 *
 * This pass works on the VERTICES of the breast region -- skin and top, they
 * share one buffer -- every frame, after every bone write:
 *   1. skin each vertex from its BASE position (the authored mesh);
 *   2. a vertex inside an arm volume is pushed out to the arm's surface plus
 *      a skin gap -- inward and sideways, never forward through the arm,
 *      because flesh the arm has passed was shoved aside, not carried;
 *   3. the volume those dents displace reappears as a bulge on the
 *      neighbours (normalised Gaussian kernel, bulgeGain of it);
 *   4. a vertex in contact snaps -- an arm is rigid -- but a released one
 *      recovers on an under-damped spring (omega, zeta), so the breast falls
 *      back with one visible wobble instead of teleporting home;
 *   5. the displacement is written into BIND space through the exact inverse
 *      of that vertex's blended skin matrix, so the GPU lands it where it was
 *      solved, and the region's normals are rebuilt from the deformed
 *      triangles (as a delta on the authored normals) so toon shading shows
 *      the dent and a resting breast shades exactly as authored.
 * The wall behind the breast stays rigid in the driver's solver
 * (SEPARATION.bustSink): an arm sinks into breast, never through it. */
const _btV = new THREE.Vector3();
const _btW = new THREE.Vector3();
const _btN = new THREE.Vector3();
const _btR = new THREE.Vector3();
const _btQ = new THREE.Vector3();
const _btD = new THREE.Vector3();
const _btE = new THREE.Vector3();
const _btM = new THREE.Matrix4();
const _btT = new THREE.Matrix4();
const _btA = new THREE.Matrix4();
const _btM3 = new THREE.Matrix3();
const _btI3 = new THREE.Matrix3();
/* the temporal loop's own: no helper below may touch these */
const _btS1 = new THREE.Vector3();
const _btS2 = new THREE.Vector3();
const _btS3 = new THREE.Vector3();

function bustClosestOnSegment(a, b, p, out) {
  _btE.subVectors(b, a);
  const l2 = _btE.lengthSq();
  let t = 0;
  if (l2 > 1e-12) {
    t = ((p.x - a.x) * _btE.x + (p.y - a.y) * _btE.y + (p.z - a.z) * _btE.z) / l2;
    t = t < 0 ? 0 : (t > 1 ? 1 : t);
  }
  out.copy(a).addScaledVector(_btE, t);
}

/* distance along u (unit) from q, inside a sphere (c, R), to its surface */
function bustSphereExit(q, c, u, R) {
  _btD.subVectors(q, c);
  const b = _btD.dot(u);
  const disc = b * b - (_btD.lengthSq() - R * R);
  if (disc <= 0) return 0;
  return -b + Math.sqrt(disc);
}

/* Push q out of the ARM MESH: against the three nearest skinned arm vertices
 * (a point is inside only when it is behind all three planes -- one plane
 * lies at every crease), along the arm's own surface normal at the contact
 * with its outward component removed: flesh the arm has passed was shoved
 * aside, never carried round to its front. Straight in when there is
 * nowhere sideways. Capped: a vertex asked to go deeper than a breast is a
 * pose the solver should not have allowed, not a dent. Returns the distance
 * moved. */
function bustExitMesh(q, nrmW, B, count, gap, maxMove) {
  const AP = B.armP, AN = B.armN;
  const reach2 = B.reach2;
  let moved = 0;
  for (let it = 0; it < 3 && moved < maxMove; it++) {
    let b1 = -1, b2 = -1, b3 = -1, d1 = Infinity, d2 = Infinity, d3 = Infinity;
    const qx = q.x, qy = q.y, qz = q.z;
    const cs = B.cell, G = B.grid;
    const cx = Math.floor(qx / cs), cy = Math.floor(qy / cs), cz = Math.floor(qz / cs);
    let seen = 0;
    for (let ix = -1; ix <= 1; ix++) for (let iy = -1; iy <= 1; iy++) for (let iz = -1; iz <= 1; iz++) {
      const list = G.get(bustCellKey(cx + ix, cy + iy, cz + iz));
      if (!list) continue;
      for (let li = 0; li < list.length; li++) {
        const a = list[li], o = a * 3;
        const dx = AP[o] - qx, dy = AP[o + 1] - qy, dz = AP[o + 2] - qz;
        const d = dx * dx + dy * dy + dz * dz;
        seen++;
        if (d < d1) { d3 = d2; b3 = b2; d2 = d1; b2 = b1; d1 = d; b1 = a; }
        else if (d < d2) { d3 = d2; b3 = b2; d2 = d; b2 = a; }
        else if (d < d3) { d3 = d; b3 = a; }
      }
    }
    if (seen < 3) break;   // nothing of the arm within a cell of here
    if (b1 < 0 || d1 > reach2) break;
    let depth = Infinity, nx = 0, ny = 0, nz = 0;
    for (const b of [b1, b2, b3]) {
      if (b < 0) continue;
      const o = b * 3;
      const dd = -((qx - AP[o]) * AN[o] + (qy - AP[o + 1]) * AN[o + 1] + (qz - AP[o + 2]) * AN[o + 2]);
      if (dd < depth) { depth = dd; nx = AN[o]; ny = AN[o + 1]; nz = AN[o + 2]; }
    }
    const need = depth + gap;
    if (need <= 1e-4) break;
    _btR.set(nx, ny, nz);
    const outward = _btR.dot(nrmW);
    if (outward > 0) _btR.addScaledVector(nrmW, -outward);
    if (_btR.lengthSq() < 0.09) _btR.copy(nrmW).negate();
    _btR.normalize();
    /* the directed exit can run nearly tangent to the arm; after the third
     * try the contact normal itself gets the last word */
    if (it === 2) { _btR.set(nx, ny, nz); }
    const rate = Math.max(0.3, _btR.x * nx + _btR.y * ny + _btR.z * nz);
    let t = need / rate;
    if (moved + t > maxMove) t = maxMove - moved;
    q.addScaledVector(_btR, t);
    moved += t;
  }
  return moved;
}

/* Is q anywhere near an arm at all? Bone segments with a generous radius:
 * most breast vertices are nowhere near an arm most of the time, and the
 * nearest-vertex search above is the expensive part of this pass. */
function bustNearArm(q, segs, r) {
  for (let i = 0; i < segs.length; i++) {
    const s = segs[i];
    bustClosestOnSegment(s.p0, s.p1, q, _btQ);
    if (q.distanceTo(_btQ) < r) return true;
  }
  return false;
}

/* The arms this frame: every second arm-chain vertex, skinned, with its
 * normal, into B.armP / B.armN; the bone segments for the cull. A side
 * whose bones are all far from the chest is skipped. Returns the count. */
function bustArmCloud(state, B) {
  const vrm = state.vrm;
  const h = vrm.humanoid;
  const raw = (nm, fb) => (h && h.getRawBoneNode ? h.getRawBoneNode(nm) : null) || vrm.scene.getObjectByName(fb);
  const chest = raw("upperChest", "J_Bip_C_UpperChest") || raw("chest", "J_Bip_C_Chest");
  const cp = chest ? _btE.setFromMatrixPosition(chest.matrixWorld).clone() : null;
  B.segs.length = 0;
  let n = 0;
  for (const s of ["L", "R"]) {
    const side = s === "L" ? "left" : "right";
    const ua = raw(`${side}UpperArm`, `J_Bip_${s}_UpperArm`);
    const la = raw(`${side}LowerArm`, `J_Bip_${s}_LowerArm`);
    const hd = raw(`${side}Hand`, `J_Bip_${s}_Hand`);
    if (!ua || !la || !hd) continue;
    const pu = new THREE.Vector3().setFromMatrixPosition(ua.matrixWorld);
    const pl = new THREE.Vector3().setFromMatrixPosition(la.matrixWorld);
    const ph = new THREE.Vector3().setFromMatrixPosition(hd.matrixWorld);
    if (cp && pu.distanceTo(cp) > 0.45 && pl.distanceTo(cp) > 0.45 && ph.distanceTo(cp) > 0.45) continue;
    const up = pu.clone().sub(pl);
    const ps = up.lengthSq() > 1e-8 ? pu.clone().addScaledVector(up.normalize(), 0.08) : pu.clone();
    B.segs.push({ p0: ps, p1: pl }, { p0: pl, p1: ph }, { p0: ph, p1: ph.clone().addScaledVector(ph.clone().sub(pl).normalize(), 0.1) });
    const idx = B.armIdx[s];
    for (let j = 0; j < idx.length; j++) {
      bustSkinIndex(B, idx[j], _btV, _btN);
      B.armP[n * 3] = _btV.x; B.armP[n * 3 + 1] = _btV.y; B.armP[n * 3 + 2] = _btV.z;
      B.armN[n * 3] = _btN.x; B.armN[n * 3 + 1] = _btN.y; B.armN[n * 3 + 2] = _btN.z;
      n++;
    }
  }
  /* 6 cm grid over the cloud: the nearest-three search reads ~30 candidates
   * instead of the whole arm */
  const G = B.grid; G.clear();
  const cs = B.cell;
  for (let a = 0; a < n; a++) {
    const key = bustCellKey(Math.floor(B.armP[a * 3] / cs), Math.floor(B.armP[a * 3 + 1] / cs), Math.floor(B.armP[a * 3 + 2] / cs));
    let list = G.get(key); if (!list) { list = []; G.set(key, list); }
    list.push(a);
  }
  return n;
}
function bustCellKey(ix, iy, iz) { return ((ix + 4096) * 8192 + (iy + 4096)) * 8192 + (iz + 4096); }

/* Skin vertex i (any vertex) from the BASE mesh: world position and normal.
 * Leaves the blended matrix in _btM. */
/* per frame, per bone: world * bindMatrixInverse-side product, once */
function bustBoneMatrix(B, b) {
  const F = B.frames;
  if (B.boneStamp[b] !== F) {
    _btT.multiplyMatrices(B.sk.bones[b].matrixWorld, B.sk.boneInverses[b]);
    B.boneMats.set(_btT.elements, b * 16);
    B.boneStamp[b] = F;
  }
  return b * 16;
}
function bustSkinIndex(B, i, outP, outN) {
  const e = _btA.elements;
  for (let q = 0; q < 16; q++) e[q] = 0;
  const BM = B.boneMats;
  for (let c = 0; c < 4; c++) {
    const w = B.sw.getComponent(i, c);
    if (!w) continue;
    const o = bustBoneMatrix(B, B.si.getComponent(i, c));
    for (let q = 0; q < 16; q++) e[q] += BM[o + q] * w;
  }
  _btM.multiplyMatrices(_btA, B.body.bindMatrix)
    .premultiply(B.body.bindMatrixInverse)
    .premultiply(B.body.matrixWorld);
  outP.fromArray(B.base, i * 3).applyMatrix4(_btM);
  outN.fromArray(B.baseN, i * 3).transformDirection(_btM);
}

/* Skin region vertex k, and keep the 3x3 of its blended skin matrix (forward
 * and inverse) so a world displacement can be written into bind space
 * exactly. */
function bustSkin(B, k, outP, outN) {
  bustSkinIndex(B, B.idx[k], outP, outN);
  _btM3.setFromMatrix4(_btM);
  _btM3.toArray(B.fwd, k * 9);
  _btI3.copy(_btM3).invert().toArray(B.inv, k * 9);
}

function bustMul3(arr, o, x, y, z, out) {
  out.set(arr[o] * x + arr[o + 3] * y + arr[o + 6] * z,
          arr[o + 1] * x + arr[o + 4] * y + arr[o + 7] * z,
          arr[o + 2] * x + arr[o + 5] * y + arr[o + 8] * z);
  return out;
}

/* Face-normal accumulation over the region's triangles from a position
 * buffer (only region vertices ever move). */
function bustAccumulateNormals(B, P, out) {
  out.fill(0);
  const T = B.tris, slot = B.slot;
  for (let t = 0; t < T.length; t += 3) {
    const a = T[t] * 3, b = T[t + 1] * 3, c = T[t + 2] * 3;
    const abx = P[b] - P[a], aby = P[b + 1] - P[a + 1], abz = P[b + 2] - P[a + 2];
    const acx = P[c] - P[a], acy = P[c + 1] - P[a + 1], acz = P[c + 2] - P[a + 2];
    const nx = aby * acz - abz * acy, ny = abz * acx - abx * acz, nz = abx * acy - aby * acx;
    for (let q = 0; q < 3; q++) {
      const k = slot[T[t + q]];
      if (k < 0) continue;
      out[k * 3] += nx; out[k * 3 + 1] += ny; out[k * 3 + 2] += nz;
    }
  }
}

export function setupBustTissue(state) {
  const C = SOFT_TISSUE.bustTissue;
  if (!C || !C.on || !state || !state.vrm) return null;
  const vrm = state.vrm;
  const all = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton && o.geometry && o.geometry.getAttribute("skinIndex")) all.push(o);
  });
  if (!all.length) return null;
  const body = all.find((m) => /^Body/i.test(m.name || "")) || all[0];
  const g = body.geometry;
  const pos = g.getAttribute("position"), nrm = g.getAttribute("normal");
  const si = g.getAttribute("skinIndex"), sw = g.getAttribute("skinWeight");
  if (!pos || !nrm || !si || !sw || pos.isInterleavedBufferAttribute || nrm.isInterleavedBufferAttribute) return null;
  const meshes = all.filter((m) => m.geometry.getAttribute("position") === pos);
  const sk = body.skeleton;
  const names = sk.bones.map((b) => b.name);
  const axes = [];
  for (const s of ["L", "R"]) {
    const i1 = names.indexOf(`J_Sec_${s}_Bust1`), i2 = names.indexOf(`J_Sec_${s}_Bust2`);
    if (i1 < 0 || i2 < 0) continue;
    const b1 = new THREE.Matrix4().copy(sk.boneInverses[i1]).invert();
    const b2 = new THREE.Matrix4().copy(sk.boneInverses[i2]).invert();
    const o = new THREE.Vector3().setFromMatrixPosition(b1);
    const ax = new THREE.Vector3().setFromMatrixPosition(b2).sub(o);
    const len = ax.length();
    if (len < 1e-6) continue;
    axes.push({ o, ax: ax.normalize(), len });
  }
  if (!axes.length) return null;
  const N = pos.count;
  const base = new Float32Array(pos.array);
  const baseN = new Float32Array(nrm.array);
  /* the region: everything around the breast axes that is NOT arm -- the
   * sleeve and deltoid sit inside the ring near the shoulder and were being
   * dented against themselves. The arms are the colliders, every second
   * vertex of each chain, fingers included. */
  const armRe = { L: /^J_Bip_L_(UpperArm|LowerArm|Hand|Index|Middle|Ring|Little|Thumb)/,
                  R: /^J_Bip_R_(UpperArm|LowerArm|Hand|Index|Middle|Ring|Little|Thumb)/ };
  const idx = [];
  const armIdx = { L: [], R: [] };
  {
    const p = new THREE.Vector3(), rel = new THREE.Vector3();
    for (let i = 0; i < N; i++) {
      let aL = 0, aR = 0;
      for (let c = 0; c < 4; c++) {
        const w = sw.getComponent(i, c);
        if (!w) continue;
        const nm = names[si.getComponent(i, c)] || "";
        if (armRe.L.test(nm)) aL += w; else if (armRe.R.test(nm)) aR += w;
      }
      if (aL >= 0.5) { if ((i & 1) === 0) armIdx.L.push(i); continue; }
      if (aR >= 0.5) { if ((i & 1) === 0) armIdx.R.push(i); continue; }
      if (aL + aR >= 0.3) continue;
      p.fromBufferAttribute(pos, i).applyMatrix4(body.bindMatrix);
      for (const a of axes) {
        if (p.y < a.o.y + C.bandLo || p.y > a.o.y + C.bandHi) continue;
        rel.subVectors(p, a.o);
        const along = rel.dot(a.ax);
        if (along < -0.06 || along > a.len + 0.09) continue;
        const perp = rel.addScaledVector(a.ax, -along).length();
        if (perp < C.ring) { idx.push(i); break; }
      }
    }
  }
  if (!idx.length || !armIdx.L.length || !armIdx.R.length) return null;
  const n = idx.length;
  const slot = new Int32Array(N).fill(-1);
  for (let k = 0; k < n; k++) slot[idx[k]] = k;
  const cloth = new Uint8Array(n);
  const tris = [];
  for (const m of meshes) {
    const mats = Array.isArray(m.material) ? m.material : [m.material];
    const isCloth = mats.some((x) => /CLOTH|Tops|Bottoms/i.test((x && x.name) || ""));
    const ib = m.geometry.index;
    if (!ib) continue;
    for (let t = 0; t < ib.count; t += 3) {
      const a = ib.getX(t), b = ib.getX(t + 1), c = ib.getX(t + 2);
      const ka = slot[a], kb = slot[b], kc = slot[c];
      if (ka < 0 && kb < 0 && kc < 0) continue;
      tris.push(a, b, c);
      if (isCloth) { if (ka >= 0) cloth[ka] = 1; if (kb >= 0) cloth[kb] = 1; if (kc >= 0) cloth[kc] = 1; }
    }
  }
  const area = new Float32Array(n);
  {
    const pa = new THREE.Vector3(), pb = new THREE.Vector3(), pc = new THREE.Vector3();
    for (let t = 0; t < tris.length; t += 3) {
      pa.fromArray(base, tris[t] * 3); pb.fromArray(base, tris[t + 1] * 3); pc.fromArray(base, tris[t + 2] * 3);
      const A = pb.sub(pa).cross(pc.sub(pa)).length() * 0.5 / 3;
      for (let q = 0; q < 3; q++) { const k = slot[tris[t + q]]; if (k >= 0) area[k] += A; }
    }
  }
  const sig2 = C.sigma * C.sigma, norm = 1 / (2 * Math.PI * sig2), reach2 = 9 * sig2;
  const nb = new Array(n);
  for (let k = 0; k < n; k++) {
    const list = [];
    const i = idx[k];
    const x = base[i * 3], y = base[i * 3 + 1], z = base[i * 3 + 2];
    for (let j = 0; j < n; j++) {
      const jj = idx[j];
      const dx = base[jj * 3] - x, dy = base[jj * 3 + 1] - y, dz = base[jj * 3 + 2] - z;
      const d2 = dx * dx + dy * dy + dz * dz;
      if (d2 > reach2) continue;
      list.push(j, Math.exp(-d2 / (2 * sig2)) * norm * area[j]);
    }
    nb[k] = Float32Array.from(list);
  }
  /* a triangle spanning an arm sags L^2 / 8R below the chord: each vertex
   * carries the sagitta of its longest edge (world metres, R = a 5 cm arm)
   * as extra gap, so the arm cannot bulge through the middle of a triangle
   * whose corners are all clear of it */
  const sag = new Float32Array(n);
  {
    const sc = (vrm.scene && vrm.scene.scale && vrm.scene.scale.x) || 1;
    const maxEdge = new Float32Array(n);
    for (let t = 0; t < tris.length; t += 3) {
      for (let q = 0; q < 3; q++) {
        const ia = tris[t + q], ib = tris[t + ((q + 1) % 3)];
        const L = Math.hypot(base[ia * 3] - base[ib * 3], base[ia * 3 + 1] - base[ib * 3 + 1], base[ia * 3 + 2] - base[ib * 3 + 2]) * sc;
        const ka = slot[ia], kb = slot[ib];
        if (ka >= 0 && L > maxEdge[ka]) maxEdge[ka] = L;
        if (kb >= 0 && L > maxEdge[kb]) maxEdge[kb] = L;
      }
    }
    for (let k = 0; k < n; k++) sag[k] = Math.min(0.02, (maxEdge[k] * maxEdge[k]) / (8 * 0.05));
  }
  const B = {
    body, meshes, pos, nrm, si, sw, sk, base, baseN, idx, slot, cloth, tris, nb, n, area, sag,
    boneMats: new Float32Array(sk.bones.length * 16), boneStamp: new Int32Array(sk.bones.length).fill(-1),
    disp: new Float32Array(n * 3), vel: new Float32Array(n * 3), tgt: new Float32Array(n * 3),
    dent: new Float32Array(n), touch: new Uint8Array(n),
    world: new Float32Array(n * 3), wn: new Float32Array(n * 3),
    fwd: new Float32Array(n * 9), inv: new Float32Array(n * 9),
    nacc: new Float32Array(n * 3), nrest: new Float32Array(n * 3),
    armIdx, armP: new Float32Array((armIdx.L.length + armIdx.R.length) * 3), grid: new Map(), cell: 0.06,
    armN: new Float32Array((armIdx.L.length + armIdx.R.length) * 3), segs: [], reach2: C.reach * C.reach,
    active: false, maxDent: 0, frames: 0,
  };
  bustAccumulateNormals(B, base, B.nrest);
  for (let k = 0; k < n; k++) {
    const l = Math.hypot(B.nrest[k * 3], B.nrest[k * 3 + 1], B.nrest[k * 3 + 2]) || 1;
    B.nrest[k * 3] /= l; B.nrest[k * 3 + 1] /= l; B.nrest[k * 3 + 2] /= l;
  }
  try { pos.setUsage(THREE.DynamicDrawUsage); nrm.setUsage(THREE.DynamicDrawUsage); } catch (_u) { /* older three */ }
  console.info("[bust-tissue] region:", n, "verts,", tris.length / 3, "tris; cloth verts:", cloth.reduce((a, b) => a + b, 0),
    "; arm verts L/R:", armIdx.L.length, armIdx.R.length);
  return B;
}

export function stepBustTissue(state, dt) {
  if (!state) return;
  const C = SOFT_TISSUE.bustTissue;
  if (!C || !C.on) return;
  if (state.bust === undefined) {
    try { state.bust = setupBustTissue(state); }
    catch (e) { state.bust = null; console.warn("[bust-tissue] off:", e && e.message); }
  }
  const B = state.bust;
  if (!B) return;
  const n = B.n;
  if (!B.hreq) { B.hreq = new Float32Array(n); B.raw = new Float32Array(n * 3); }
  const d = Math.max(0.0005, Math.min(SOFT_TISSUE.maxDt, Number(dt) || 0.016));
  state.vrm.scene.updateMatrixWorld(true);
  B.frames++;   // stamps this frame's bone matrices (bustBoneMatrix)
  const count = bustArmCloud(state, B);
  const near = count > 0;
  if (!near && !B.active) return;
  const W = B.world, WN = B.wn, T = B.tgt, RAW = B.raw, disp = B.disp, vel = B.vel, hreq = B.hreq, touch = B.touch;
  const P = B.pos.array, NA = B.nrm.array, base = B.base;
  const segs = B.segs, nearR = C.nearArm;
  let maxDent = 0;
  // 1: skin from base; the raw exit of each vertex from the arms
  for (let k = 0; k < n; k++) {
    bustSkin(B, k, _btV, _btN);
    W[k * 3] = _btV.x; W[k * 3 + 1] = _btV.y; W[k * 3 + 2] = _btV.z;
    WN[k * 3] = _btN.x; WN[k * 3 + 1] = _btN.y; WN[k * 3 + 2] = _btN.z;
    const gap = C.gap + B.sag[k] + (B.cloth[k] ? 0 : C.skinUnderCloth);
    _btW.copy(_btV);
    const h = (near && bustNearArm(_btW, segs, nearR)) ? bustExitMesh(_btW, _btN, B, count, gap, C.maxCompress) : 0;
    hreq[k] = h;
    touch[k] = h > 0 ? 1 : 0;
    if (h > maxDent) maxDent = h;
    RAW[k * 3] = _btW.x - _btV.x; RAW[k * 3 + 1] = _btW.y - _btV.y; RAW[k * 3 + 2] = _btW.z - _btV.z;
  }
  // 2 + 3: the field is the blurred raw exit -- neighbours never tear apart --
  // and the displaced volume bulges the vertices the arm is not touching
  const cap = C.bulgeCap * maxDent;
  for (let k = 0; k < n; k++) {
    let x = 0, y = 0, z = 0, wsum = 0, vol = 0;
    if (maxDent > 0) {
      const list = B.nb[k];
      for (let q = 0; q < list.length; q += 2) {
        const j = list[q], w = list[q + 1];
        wsum += w;
        const hj = hreq[j];
        if (hj > 0) { x += RAW[j * 3] * w; y += RAW[j * 3 + 1] * w; z += RAW[j * 3 + 2] * w; vol += hj * w; }
      }
    }
    if (wsum > 0) { x /= wsum; y /= wsum; z /= wsum; }
    const b = (!touch[k] && vol > 0) ? Math.min(C.bulgeGain * vol, cap) : 0;
    T[k * 3] = x + WN[k * 3] * b; T[k * 3 + 1] = y + WN[k * 3 + 1] * b; T[k * 3 + 2] = z + WN[k * 3 + 2] * b;
    // the smoothing may have left a vertex inside an arm: the outline wins
    if (near && (touch[k] || b > 0 || x !== 0 || y !== 0 || z !== 0)) {
      _btW.set(W[k * 3] + T[k * 3], W[k * 3 + 1] + T[k * 3 + 1], W[k * 3 + 2] + T[k * 3 + 2]);
      if (bustNearArm(_btW, segs, nearR)) {
        _btN.set(WN[k * 3], WN[k * 3 + 1], WN[k * 3 + 2]);
        const gap = C.gap + B.sag[k] + (B.cloth[k] ? 0 : C.skinUnderCloth);
        if (bustExitMesh(_btW, _btN, B, count, gap, C.maxCompress) > 0) {
          T[k * 3] = _btW.x - W[k * 3]; T[k * 3 + 1] = _btW.y - W[k * 3 + 1]; T[k * 3 + 2] = _btW.z - W[k * 3 + 2];
        }
      }
    }
  }
  // 2b: THE MIDDLE OF A TRIANGLE IS SURFACE TOO. The top's hem triangles are
  // long; an arm bulged through the middle of one whose corners were all
  // clear (four forearm vertices 27 mm inside, measured). Each edge midpoint
  // and centroid is tested against the arm and the push it needs goes to
  // its corners, then the corners are re-checked.
  if (near) {
    if (!B.ex) B.ex = new Float32Array(n * 3);
    const EX = B.ex; EX.fill(0);
    const TR = B.tris, slot = B.slot;
    const give = (k, dx, dy, dz) => { const o = k * 3; if (dx * dx + dy * dy + dz * dz > EX[o] * EX[o] + EX[o + 1] * EX[o + 1] + EX[o + 2] * EX[o + 2]) { EX[o] = dx; EX[o + 1] = dy; EX[o + 2] = dz; } };
    for (let t = 0; t < TR.length; t += 3) {
      const ka = slot[TR[t]], kb = slot[TR[t + 1]], kc = slot[TR[t + 2]];
      if (ka < 0 || kb < 0 || kc < 0) continue;
      const ks = [ka, kb, kc];
      const anySkin = !B.cloth[ka] || !B.cloth[kb] || !B.cloth[kc];
      const gap = C.gap + (anySkin ? C.skinUnderCloth : 0);
      for (let m = 0; m < 4; m++) {
        let x = 0, y = 0, z = 0, nx = 0, ny = 0, nz = 0, cnt = 0;
        const parts = m < 3 ? [ks[m], ks[(m + 1) % 3]] : ks;
        for (const k of parts) { const o = k * 3; x += W[o] + T[o]; y += W[o + 1] + T[o + 1]; z += W[o + 2] + T[o + 2]; nx += WN[o]; ny += WN[o + 1]; nz += WN[o + 2]; cnt++; }
        _btW.set(x / cnt, y / cnt, z / cnt);
        if (!bustNearArm(_btW, segs, nearR)) continue;
        _btN.set(nx, ny, nz); if (_btN.lengthSq() > 1e-12) _btN.normalize(); else _btN.set(0, 0, 1);
        const x0 = _btW.x, y0 = _btW.y, z0 = _btW.z;
        if (bustExitMesh(_btW, _btN, B, count, gap, C.maxCompress) > 0) {
          for (const k of parts) give(k, _btW.x - x0, _btW.y - y0, _btW.z - z0);
        }
      }
    }
    for (let k = 0; k < n; k++) {
      const o = k * 3;
      if (EX[o] === 0 && EX[o + 1] === 0 && EX[o + 2] === 0) continue;
      T[o] += EX[o]; T[o + 1] += EX[o + 1]; T[o + 2] += EX[o + 2];
      touch[k] = 1;
      if (hreq[k] <= 0) hreq[k] = Math.hypot(EX[o], EX[o + 1], EX[o + 2]);
      if (hreq[k] > maxDent) maxDent = hreq[k];
      _btW.set(W[o] + T[o], W[o + 1] + T[o + 1], W[o + 2] + T[o + 2]);
      _btN.set(WN[o], WN[o + 1], WN[o + 2]);
      const gap = C.gap + B.sag[k] + (B.cloth[k] ? 0 : C.skinUnderCloth);
      if (bustExitMesh(_btW, _btN, B, count, gap, C.maxCompress) > 0) { T[o] = _btW.x - W[o]; T[o + 1] = _btW.y - W[o + 1]; T[o + 2] = _btW.z - W[o + 2]; }
    }
  }
  // 4 + 5: contact snaps, release springs back; the outline holds either way
  const w0 = C.omega, zeta = C.zeta;
  let active = false;
  for (let k = 0; k < n; k++) {
    const o3 = k * 3, o9 = k * 9;
    /* _btS1 = displacement, _btS2 = velocity, _btS3 = target -- all world;
     * the helpers below scratch _btD/_btE/_btQ/_btR, never these */
    bustMul3(B.fwd, o9, disp[o3], disp[o3 + 1], disp[o3 + 2], _btS1);
    bustMul3(B.fwd, o9, vel[o3], vel[o3 + 1], vel[o3 + 2], _btS2);
    _btS3.set(T[o3], T[o3 + 1], T[o3 + 2]);
    if (touch[k]) {
      _btS1.copy(_btS3); _btS2.set(0, 0, 0);
    } else {
      _btQ.subVectors(_btS3, _btS1).multiplyScalar(w0 * w0).addScaledVector(_btS2, -2 * zeta * w0);
      _btS2.addScaledVector(_btQ, d);
      _btS1.addScaledVector(_btS2, d);
      if (near && _btS1.lengthSq() > 1e-10) {
        _btW.set(W[o3] + _btS1.x, W[o3 + 1] + _btS1.y, W[o3 + 2] + _btS1.z);
        if (bustNearArm(_btW, segs, nearR)) {
          _btN.set(WN[o3], WN[o3 + 1], WN[o3 + 2]);
          const gap = C.gap + B.sag[k] + (B.cloth[k] ? 0 : C.skinUnderCloth);
          if (bustExitMesh(_btW, _btN, B, count, gap, C.maxCompress) > 0) {
            _btS1.set(_btW.x - W[o3], _btW.y - W[o3 + 1], _btW.z - W[o3 + 2]);
            _btS2.set(0, 0, 0);
          }
        }
      }
    }
    if (_btS1.lengthSq() < 1e-10 && _btS2.lengthSq() < 1e-8) { _btS1.set(0, 0, 0); _btS2.set(0, 0, 0); }
    else active = true;
    bustMul3(B.inv, o9, _btS1.x, _btS1.y, _btS1.z, _btQ);
    disp[o3] = _btQ.x; disp[o3 + 1] = _btQ.y; disp[o3 + 2] = _btQ.z;
    bustMul3(B.inv, o9, _btS2.x, _btS2.y, _btS2.z, _btQ);
    vel[o3] = _btQ.x; vel[o3 + 1] = _btQ.y; vel[o3 + 2] = _btQ.z;
    const i3 = B.idx[k] * 3;
    P[i3] = base[i3] + disp[o3]; P[i3 + 1] = base[i3 + 1] + disp[o3 + 1]; P[i3 + 2] = base[i3 + 2] + disp[o3 + 2];
  }
  B.active = active;
  B.maxDent = maxDent;
  B.pos.needsUpdate = true;
  // normals: authored + (deformed - rest), so an untouched breast shades exactly as authored
  bustAccumulateNormals(B, P, B.nacc);
  for (let k = 0; k < n; k++) {
    const o3 = k * 3, i3 = B.idx[k] * 3;
    const l = Math.hypot(B.nacc[o3], B.nacc[o3 + 1], B.nacc[o3 + 2]) || 1;
    const x = B.baseN[i3] + B.nacc[o3] / l - B.nrest[o3];
    const y = B.baseN[i3 + 1] + B.nacc[o3 + 1] / l - B.nrest[o3 + 1];
    const z = B.baseN[i3 + 2] + B.nacc[o3 + 2] / l - B.nrest[o3 + 2];
    const m = Math.hypot(x, y, z) || 1;
    NA[i3] = x / m; NA[i3 + 1] = y / m; NA[i3 + 2] = z / m;
  }
  B.nrm.needsUpdate = true;
}

/* Lab readout: deepest dent this frame, region size, whether anything is displaced. */
export function bustTissueDebug(state) {
  const B = state && state.bust;
  if (!B) return null;
  let touched = 0;
  for (let k = 0; k < B.n; k++) if (B.touch[k]) touched++;
  return { verts: B.n, touched, maxDent_mm: +(B.maxDent * 1000).toFixed(1), active: B.active, frames: B.frames };
}
