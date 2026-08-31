/**
 * astra_glutes.mjs — build her the bone the model never had, and skin to it.
 *
 * Every other soft-tissue region deforms a bone that already exists. The
 * buttocks cannot, and the reason is measured, not assumed. Of the 313 Body
 * vertices in the seat, ownership runs:
 *
 *     J_Bip_C_Hips     77.1%
 *     J_Bip_L/R_UpperLeg  21.5%   (10.8 / 10.7)
 *     J_Bip_C_Spine     1.3%
 *
 * and J_Bip_C_Hips is unusable in every axis, for two independent reasons:
 *
 *   - It is the humanoid root with THREE children — spine at (0, +0.086,
 *     +0.008), thighs at (+-0.099, -0.053, +0.002). Scaling X pushes her legs
 *     apart, Y changes her height, and either breaks twoBoneIK and the gait.
 *   - It owns the whole pelvis. Compressing it would flatten her belly by
 *     exactly as much as her seat.
 *
 * The VRM ships no secondary bone for it: of its 124 J_Sec_* bones, 106 are
 * hair, 12 are sleeves carrying zero weight, and 6 are the bust. So two bones
 * are made here, at load, and the skin is re-weighted onto them.
 *
 * BORROW A BONE, DO NOT ADD ONE. This is the whole design, and it was paid
 * for. An earlier cut appended two new bones, growing the skeleton from 154 to
 * 156. That makes three.js reallocate the bone matrices and rebuild the bone
 * texture, and every skinned mesh sharing that skeleton recompiles its shader.
 * It visibly wrecked her -- white blown-out eyes, torn white shards across her
 * chest and arm -- while the deformation maths underneath was perfectly sound.
 * Never change the bone count of a model that is already on screen.
 *
 * She carries eight bones with literally zero vertex weight: the sleeve
 * chains, J_Sec_L/R_LowerSleeve_01 and TipSleeve_01 with their _end leaves.
 * They have springs declared and drive nothing whatsoever, because no vertex
 * is weighted to them. The two _end leaves are borrowed: no weight, no bone
 * children, nothing observable depending on them.
 *
 * Borrowing leaves the bone count, the bone texture and every shader exactly
 * as they were. Only three things change, all plain array or transform writes
 * that the renderer picks up by itself:
 *
 *   1. the bone is reparented to the hips and moved to a cheek centroid
 *   2. its inverse-bind entry is rewritten to match that new rest pose
 *   3. seat vertices gain an influence pointing at its existing index
 *
 * Its spring joint is removed too, or the solver would go on rotating a bone
 * that now carries flesh.
 *
 * THE SKELETON YOU WANT IS STILL NOT THE FIRST ONE YOU FIND. She carries THREE
 * separate Skeleton instances — face, body, hair — and every one of them lists
 * J_Bip_C_Hips, because they all share the same 154-joint list. An earlier
 * cut of this file took the first skinned mesh that contained the hips, which
 * is a FACE mesh, appended the new bones to the face skeleton, and then wrote
 * indices 154 and 155 into the BODY geometry, whose own skeleton still held
 * 154 bones. The result was 198 weighted influences pointing past the end of
 * the array — vertices skinned to bones that did not exist — and every one of
 * them in the seat. It looked exactly like a broken export with two dropped
 * glute joints, and I believed that for a while. It was self-inflicted: a
 * clean load has maxSkinIndex 153 and no dangling influences at all, and the
 * GLB declares exactly 154 joints and 154 inverseBindMatrices.
 *
 * So the bones go into EVERY skeleton that lists the hips, keeping the indices
 * identical across all three, and only the geometries that actually contain
 * seat vertices are re-weighted.
 *
 * WHY RE-WEIGHTING CANNOT MOVE HER. Skinning evaluates
 *
 *     v' = sum_k w_k * bone_k.matrixWorld * boneInverse_k * bindMatrix * v
 *
 * and boneInverse is by definition the inverse of that bone's world matrix at
 * bind. A new bone standing at its own bind pose therefore contributes exactly
 * v, whatever weight it holds: moving weight from the hips onto it is an
 * identity operation until something deliberately scales it. That is the
 * acceptance test — install, then confirm every vertex is where it was.
 *
 * Each bone sits at the weighted CENTROID of its own cheek rather than at the
 * hips origin, because a bone scales about its own origin: pivoting at the
 * pelvis would drag the seat toward her spine, while pivoting inside the cheek
 * compresses it where it is pressed.
 *
 * Being leaves, they have no children to displace. They are the only regions
 * in the system with no locked axis, and so conserve volume in all three.
 *
 * The gluteal cleft is not modelled — it falls out. The lateral term fades to
 * zero at the midline, so that strip stays with the hips and the two sides can
 * be pressed independently without tearing across it.
 */
import * as THREE from "three";
import { SEATED_JIGGLE } from "/static/js/flesh_law.mjs";

/* Bounds in hips-local BIND space, mesh units. The scene scale of 0.74863 is
 * applied by the bone's own world matrix, so these are not runtime metres.
 * Derived from the measured seat: x +-0.119, y -0.124..0.044, z -0.107..-0.016
 * in runtime metres. */
export const GLUTE_REGION = {
  zNear: 0.02,      // the seat begins this far behind the hips origin
  zFull: 0.07,      // and is fully claimed by this depth
  /* WIDE fades on every boundary. Jasper's live captures at 1.8+ tore the
   * shorts along the two gradients that were still steep: the CLEFT (the
   * anchored midline strip beside fully swollen cheeks split the seam up
   * the middle) and the HEM (half-faded verts at the shorts' lower edge
   * flapped outward). The steeper the membership gradient, the harder the
   * low-poly cloth tears under volume -- so every fade is now long. */
  yLow: -0.19,      // the sculpt ENDS above the shorts' hem line: sculpted
  yLowFull: -0.13,  //   skin that outruns the garment's coverage shows as
                    //   ragged bare patches through the hem (measured from
                    //   the true rear at 0.04) -- the volume stays inside
                    //   the cloth, and the teardrop keeps the mass low
  yHighFull: 0.0,   // fades into the lower back above here
  yHigh: 0.05,
  /* the teardrop (Jasper, 2026-08-17: "missing volume at the bottom --
   * like the chest but firmer"): membership GAINS toward the lower half of
   * the cheek, so sculpt and swell peak where a real glute is fullest,
   * just above the fold, instead of at the geometric middle. */
  yBiasStart: 0.02, // bias ramps in below y = -this...
  yBiasFull: 0.13,  // ...and is full by y = -this
  bottomGain: 0.42,
  xCleft: 0.008,    // midline strip left to the hips: the gluteal cleft
  xFull: 0.075,
  xFadeOut: 0.11,   // the outer hip: membership starts fading here...
  xLimit: 0.16,     // ...and is gone by here. A hard cliff at this edge
                    // tore the surface under volume (measured 2026-08-17:
                    // swollen verts beside frozen ones ripped the shorts
                    // open along the line).
};

/* THE SHAPE OF THE SEAT (Jasper, 2026-08-17, with reference art: "there's
 * actual volume and curve to the form"). The glute bones sit at the meat of
 * each cheek with 198 of the 206 seat vertices following them -- flesh AND
 * the shorts, which live in the same merged geometry -- so a rest scale on
 * these bones swells the whole form outward from the cheek's own centre,
 * membership-weighted so it rounds instead of ballooning. 1.0 is the
 * authored mesh; the default adds volume; the eye owns the final number:
 * v.flesh({ gluteVolume: 1.3 }). */
/* 1.22 read as no change at all from the front, where Jasper actually
 * watches her (2026-08-17) -- the swell is rearward and the front view
 * forgives it. Fuller by his word. */
/* THE BONES LEAD NOW (Jasper, 2026-08-18, with reference: "treat them the
 * same as the chest, just bigger and firmer"). They were left neutral at 1.0
 * with the vertex sculpt carrying the shape, and that was the wrong way
 * round: a displacement field pushes each vertex on its own, so a fold can
 * close against itself, while a BONE moves the whole weighted form together
 * and the fold travels -- which is exactly why her chest has never torn.
 * With the glute weights softened first, this measured clean at every volume
 * to 2.8 and at every angle and pose tried. The eye owns the number:
 * v.flesh({ gluteVolume: 2.6 }). */
export const GLUTE_VOLUME_DEFAULT = 1.0;

export function setGluteVolume(vrm, volume) {
  /* Each seat vert follows the glute bone only by its MOVED weight
   * fraction (membership x hips share, ~0.4-0.6), so the rendered swell is
   * roughly half the nominal scale -- 1.5 nominal reads ~1.2 on skin. The
   * range runs high to compensate; the eye owns the number. */
  /* The old ceiling of 1.9 was set by the SHORTS: low-poly cloth tore past
   * it. She is unclothed now, and where the seat is subdivided the skin
   * carries sixteen times the triangles -- so the ceiling is raised and the
   * eye owns the number again. A bone carries volume the way her chest
   * does: the whole weighted form travels together, which is why it never
   * opens the fold the way a displacement field does. */
  const s = Math.max(0.8, Math.min(3.0, Number(volume) || 1));
  let n = 0;
  for (const side of ["L", "R"]) {
    const b = vrm && vrm.scene && vrm.scene.getObjectByName("J_Sec_" + side + "_Glute");
    if (!b) continue;
    b.scale.set(s, s, s);
    b.updateMatrix();
    n++;
    /* the soft-tissue instrument's rest must agree, or a volume change
     * reads as a permanent press */
    const st = (typeof window !== "undefined") && window.__astraSoftTissue;
    if (st && st.regions) {
      const r = st.regions.find((x) => x.key === "glute-" + side);
      if (r && r.rest) r.rest.set(s, s, s);
    }
  }
  return { applied: n, volume: s };
}

/* ------------------------------------------------------------------ *
 * MOTION. Shape is authored (sculpt + volume). Each cheek is a mass.
 *
 * Rear-walk reference (Jasper, Download.mp4): stance cheek lifts, swing
 * cheek drops and bounces late. That is independent mass + gravity, not
 * a stiff rotate with the pelvis. UniVRM springs were taken off these
 * bones at install. Scale stays with setGluteVolume / soft-tissue squash.
 *
 * Seat is -Z in hips bind. Thigh posterior is also -Z.
 * ------------------------------------------------------------------ */
export const GLUTE_MOTION = {
  gravity: 0.024,
  extend: 0.030,
  flexSag: 0.022,
  press: 0.14,
  omega: 13,
  zeta: 0.22,
  maxOff: 0.048,
  tilt: 12,
};

const _gDown = new THREE.Vector3();
const _gUp = new THREE.Vector3();
const _gThigh = new THREE.Vector3();
const _gFrom = new THREE.Vector3();
const _gWant = new THREE.Vector3();
const _gPush = new THREE.Vector3();
const _gErr = new THREE.Vector3();
const _gAcc = new THREE.Vector3();
const _gQ = new THREE.Quaternion();
const _gInv = new THREE.Quaternion();
const _gAx = new THREE.Vector3(1, 0, 0);

export function poseGlutes(vrm, dt, opts) {
  const hips = vrm && vrm.scene && vrm.scene.getObjectByName("J_Bip_C_Hips");
  if (!hips) return;
  const scene = vrm.scene;
  hips.updateWorldMatrix(true, false);
  hips.getWorldQuaternion(_gInv).invert();
  _gDown.set(0, -1, 0).applyQuaternion(_gInv);
  if (_gDown.lengthSq() < 1e-10) return;
  _gDown.normalize();
  _gUp.copy(_gDown).multiplyScalar(-1);

  const d = Math.max(0.0001, Math.min(0.033, Number(dt) || 0.016));
  const seated = !!(opts && opts.grounded);
  const sagK = seated ? SEATED_JIGGLE : 1;
  const cap = seated ? Math.min(GLUTE_MOTION.maxOff, 0.012) : GLUTE_MOTION.maxOff;
  const w2 = GLUTE_MOTION.omega * GLUTE_MOTION.omega;
  const damp = 2 * GLUTE_MOTION.zeta * GLUTE_MOTION.omega;
  const hum = vrm.humanoid;

  for (const side of ["L", "R"]) {
    const bone = scene.getObjectByName("J_Sec_" + side + "_Glute");
    if (!bone) continue;
    if (!bone.userData._gluteRest) {
      bone.userData._gluteRest = bone.position.clone();
      bone.userData._gluteOff = new THREE.Vector3();
      bone.userData._gluteVel = new THREE.Vector3();
    }
    const rest = bone.userData._gluteRest;
    const off = bone.userData._gluteOff;
    const vel = bone.userData._gluteVel;

    const nameUp = side === "L" ? "leftUpperLeg" : "rightUpperLeg";
    const nameLo = side === "L" ? "leftLowerLeg" : "rightLowerLeg";
    const up = (hum && hum.getRawBoneNode && hum.getRawBoneNode(nameUp))
      || scene.getObjectByName("J_Bip_" + side + "_UpperLeg");
    const lo = (hum && hum.getRawBoneNode && hum.getRawBoneNode(nameLo))
      || scene.getObjectByName("J_Bip_" + side + "_LowerLeg");

    let ext = 0;
    let flex = 0;
    if (up && lo) {
      up.updateWorldMatrix(true, false);
      lo.updateWorldMatrix(true, false);
      _gFrom.setFromMatrixPosition(up.matrixWorld);
      _gThigh.setFromMatrixPosition(lo.matrixWorld).sub(_gFrom);
      _gThigh.applyQuaternion(_gInv);
      if (_gThigh.lengthSq() > 1e-10) {
        _gThigh.normalize();
        ext = Math.max(0, -_gThigh.z);
        flex = Math.max(0, _gThigh.z);
      }
    }

    _gWant.copy(_gDown).multiplyScalar(
      (GLUTE_MOTION.gravity + GLUTE_MOTION.flexSag * flex) * sagK
    );
    _gWant.addScaledVector(_gUp, GLUTE_MOTION.extend * ext * (seated ? 0 : 1));
    const st = (typeof window !== "undefined") && window.__astraSoftTissue;
    const region = st && st.regions
      && st.regions.find((x) => x.key === "glute-" + side);
    if (region && region.squash > 0.01 && region.normal) {
      _gPush.copy(region.normal).applyQuaternion(_gInv);
      if (_gPush.lengthSq() > 1e-10) {
        _gPush.normalize();
        _gWant.addScaledVector(_gPush, region.squash * GLUTE_MOTION.press);
      }
    }
    _gErr.copy(_gWant).sub(off);
    _gAcc.copy(_gErr).multiplyScalar(w2).addScaledVector(vel, -damp);
    vel.addScaledVector(_gAcc, d);
    off.addScaledVector(vel, d);
    const n = off.length();
    if (n > cap) off.multiplyScalar(cap / n);

    bone.position.copy(rest);
    const hang = off.dot(_gDown);
    _gQ.setFromAxisAngle(_gAx, hang * GLUTE_MOTION.tilt);
    bone.quaternion.copy(_gQ);
    bone.updateMatrix();
  }
}

/* A TRUE SCULPT, NO BLENDER (Jasper, 2026-08-17: lost at Blender's front
 * door -- rightly, since stock Blender cannot even import a VRM without a
 * community add-on). Volume the bone-scale dial cannot reach lives in the
 * VERTEX POSITIONS, so this writes them: every seat vertex is displaced
 * along its own normal by membership x depth, skin and shorts together --
 * no weights involved, so nothing can tear, and the original positions are
 * cached so the sculpt is idempotent and live-dialable:
 * v.flesh({ seatDepth: 0.03 }) (metres of extra cheek, roughly). The
 * bone-scale gluteVolume dial rides on top of the sculpted shape. */
/* Jasper's console log, 2026-08-17: he walked seatDepth to 0.04 (a real
 * value) and gluteVolume to 0.4 (which clamps to the 0.8 floor) and said
 * "about right". Defaults sit on his numbers: the sculpt carries the
 * shape, the bones stay neutral. */
/* Bold, not timid. Every default I shipped was a compromise Jasper then
 * had to dial up, and "nothing is different" is what a conservative
 * default looks like from the angle he actually watches her. This is the
 * fuller end of what the mesh carries cleanly (measured: no tearing, hem
 * intact, felt-touch unchanged); dialling DOWN is the easy direction. */
/* Depth as a SHARE of her own measured seat, so the same setting travels
 * between bodies: an absolute 75 mm is modest on one and impossible on
 * another (measured 2026-08-17 -- it tore the unclothed model open, whose
 * whole seat is 112 mm deep). */
export const SEAT_DEPTH_FRACTION = 0.30;
export const SEAT_DEPTH_DEFAULT = 0.055;
const _sculptCache = new WeakMap();
/* How much further the cloth rides than the skin it covers. It was 1.35
 * when the garment had 598 triangles and its flat interpolation was
 * pierced by the skin's curve; with the seat densified 6x, the cloth
 * follows the curve itself and only needs the thickness of cloth. */
let CLOTH_LIFT = 1.08;
/* how tightly the dome hugs its axis: 2 is a broad swell, 6 a tight ball */
let DOME_POWER = 3.2;
/* the dome's angular half-widths: wider across her than up her, so the two
 * forms spread into one mass instead of standing as two spheres */
let DOME_SIGMA_UP = 0.80;
/* how far the dome's axis is tilted UP off the cheek centroid, radians:
 * the "lifted" read, rather than mass pooling at the bottom */
let DOME_AIM = 0.40;
export function setDomeAim(x) {
  DOME_AIM = Math.max(-0.5, Math.min(0.8, Number(x)));
  return DOME_AIM;
}
let DOME_SIGMA_SIDE = 1.05;
export function setDomeShape(up, side) {
  if (up != null) DOME_SIGMA_UP = Math.max(0.2, Math.min(1.6, Number(up) || 0.62));
  if (side != null) DOME_SIGMA_SIDE = Math.max(0.2, Math.min(1.8, Number(side) || 0.95));
  return { up: DOME_SIGMA_UP, side: DOME_SIGMA_SIDE };
}
/* HOW DEEP THE CLEFT RUNS, in metres either side of her centre line.
 * Anatomy anchors the tissue along the sacrum, so the skin at the midline
 * does NOT ride out with the mass beside it -- that anchoring IS the cleft.
 * Diffusing the glute weights (smoothGluteWeights) filled that valley in,
 * because a diffused weight reaches the midline and carries it outward with
 * everything else. So the glute share is tapered back to nothing across this
 * width, and the two forms part where they should. Jasper's eye owns it:
 * v.flesh({ cleft: 0.02 }). */
let CLEFT_WIDTH = 0.016;
export function setCleft(w) {
  CLEFT_WIDTH = Math.max(0, Math.min(0.05, Number(w) || 0));
  return CLEFT_WIDTH;
}
/* How many times the displacement field is averaged with its own neighbours
 * before it is applied. This is what makes a crease TRAVEL instead of CLOSE.
 * 0 restores the old behaviour exactly. */
let FIELD_SMOOTH = 12;
export function setFieldSmooth(n) {
  FIELD_SMOOTH = Math.max(0, Math.min(600, Math.round(Number(n) || 0)));
  return FIELD_SMOOTH;
}
/* THE SMOOTHING MUST REACH A DISTANCE, NOT A HOP COUNT.
 * Averaging with neighbours spreads like diffusion: the distance covered
 * goes as edge_length * sqrt(passes). Subdivide the seat and the edges are
 * a quarter as long, so the same 12 passes reach a quarter as far and the
 * fold tears open again at depth -- measured 2026-08-18, a gaping cavity at
 * 55 mm on the subdivided mesh. So the pass count is derived from the mesh
 * she actually has, to cover the same centimetres either way. */
function smoothPassesFor(meanEdge) {
  const REACH = 0.055;                       // metres the field must blend over
  if (!(meanEdge > 1e-5)) return FIELD_SMOOTH;
  const passes = Math.round((REACH / meanEdge) * (REACH / meanEdge));
  return Math.max(FIELD_SMOOTH, Math.min(600, passes));
}
/* Where a surface stops being pushed because it no longer faces the push:
 * below LO it gets nothing, above HI it gets everything. This is what keeps
 * the inner wall of the gluteal fold from climbing out through her skin. */
let FOLD_GATE_LO = -0.10;
let FOLD_GATE_HI = 0.45;
export function setFoldGate(lo, hi) {
  if (lo != null) FOLD_GATE_LO = Math.max(-1, Math.min(0.9, Number(lo)));
  if (hi != null) FOLD_GATE_HI = Math.max(FOLD_GATE_LO + 0.05, Math.min(1, Number(hi)));
  return { lo: FOLD_GATE_LO, hi: FOLD_GATE_HI };
}
/* how strongly the underside curls in under her, forming the fold */
let TUCK_STRENGTH = 0.38;
/* how much of the seat's volume carries on down into the upper thigh */
let THIGH_TAIL = 0.55;
export function setThighTail(x) {
  THIGH_TAIL = Math.max(0, Math.min(1, Number(x) || 0));
  return THIGH_TAIL;
}
/* how deeply the small of her back hollows above the seat, in field units */
let LUMBAR_DEPTH = 0.80;
export function setLumbar(x) {
  LUMBAR_DEPTH = Math.max(0, Math.min(1, Number(x) || 0));
  return LUMBAR_DEPTH;
}
export function setTuck(x) {
  TUCK_STRENGTH = Math.max(0, Math.min(1.2, Number(x) || 0));
  return TUCK_STRENGTH;
}
export function setDomePower(x) {
  DOME_POWER = Math.max(1, Math.min(10, Number(x) || 3.2));
  return DOME_POWER;
}
export function setClothLift(x) {
  CLOTH_LIFT = Math.max(1, Math.min(2.5, Number(x) || 1));
  return CLOTH_LIFT;
}

/* NORMALS AFTER A SCULPT (measured 2026-08-17: black shards all over the
 * seat). VRM's MToon draws its outline as an inverted hull expanded along
 * each vertex NORMAL, so a moved vertex with a stale normal pushes its
 * outline straight through the surface. Worse, her skin and both garments
 * SHARE one position buffer with separate index sets, so no single
 * geometry.computeVertexNormals() is correct -- it would rebuild normals
 * from one surface's triangles and wreck the others. This accumulates face
 * normals from EVERY geometry sharing the buffer, then normalises once. */
function recomputeSharedNormals(pos, geos, touched, original) {
  const nrm = geos[0].attributes.normal;
  if (!nrm) return 0;
  const N = pos.count;
  /* Authored normals are restored everywhere first: VRoid ships custom
   * smoothing that a blind recompute flattens, and only the sculpted
   * neighbourhood has any right to change. */
  if (original) for (let i = 0; i < N * 3; i++) nrm.array[i] = original[i];
  const acc = new Float32Array(N * 3);
  const pA = new THREE.Vector3(), pB = new THREE.Vector3(), pC = new THREE.Vector3();
  const cb = new THREE.Vector3(), ab = new THREE.Vector3();
  let tris = 0;
  for (const geo of geos) {
    const index = geo.index;
    if (!index) continue;
    for (let i = 0; i < index.count; i += 3) {
      const a = index.getX(i), b = index.getX(i + 1), c = index.getX(i + 2);
      pA.fromBufferAttribute(pos, a);
      pB.fromBufferAttribute(pos, b);
      pC.fromBufferAttribute(pos, c);
      cb.subVectors(pC, pB); ab.subVectors(pA, pB);
      cb.cross(ab);
      acc[a * 3] += cb.x; acc[a * 3 + 1] += cb.y; acc[a * 3 + 2] += cb.z;
      acc[b * 3] += cb.x; acc[b * 3 + 1] += cb.y; acc[b * 3 + 2] += cb.z;
      acc[c * 3] += cb.x; acc[c * 3 + 1] += cb.y; acc[c * 3 + 2] += cb.z;
      tris += 1;
    }
  }
  for (let i = 0; i < N; i++) {
    if (touched && !touched[i]) continue;
    const x = acc[i * 3], y = acc[i * 3 + 1], z = acc[i * 3 + 2];
    const l = Math.sqrt(x * x + y * y + z * z);
    if (l > 1e-9) nrm.setXYZ(i, x / l, y / l, z / l);
  }
  nrm.needsUpdate = true;
  return tris;
}


/* GIVE THE GARMENT ENOUGH GEOMETRY TO CURVE.
 *
 * Her shorts cover the seat with 598 triangles; the skin beneath them uses
 * 5446 vertices. No displacement field can make that cloth look round --
 * measured 2026-08-17: a smooth bulge on dense skin pushes through the flat
 * interpolation of a sparse cloth triangle as black starbursts, and lifting
 * the cloth clear of it only turns the seat boxy. So the cloth is SUBDIVIDED
 * where it covers the seat: every seat triangle is split 1 -> 16, with
 * position, normal, uv and skin weights interpolated at each new vertex.
 *
 * This is the Blender job, done in code at load: the file on disk is never
 * touched, the bone count never changes, and every downstream system
 * re-measures her at load anyway.
 */
export function densifySeatCloth(vrm, levels = 2) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  const targets = [];
  vrm.scene.traverse((o) => {
    if (!o.isSkinnedMesh || !o.geometry || !o.geometry.index) return;
    if (o.userData._seatDensified) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    if (!mats.some((m) => m && /CLOTH/i.test(m.name || ""))) return;
    /* A HANGING garment is not seat cloth. Her top's hem falls across the
     * upper seat, and inflating it with the glutes put a shelf on her back
     * (side capture, 2026-08-17). Only the fitted layer takes the shape. */
    if (mats.some((m) => m && /Tops/i.test(m.name || ""))) return;
    if (!o.skeleton || o.skeleton.bones.indexOf(hips) < 0) return;
    targets.push(o);
  });
  if (!targets.length) return null;

  const out = [];
  for (const mesh of targets) {
    const geo = mesh.geometry;
    const skel = mesh.skeleton;
    const hipsIdx = skel.bones.indexOf(hips);
    const toHips = new THREE.Matrix4()
      .multiplyMatrices(skel.boneInverses[hipsIdx], mesh.bindMatrix);
    const srcPos = geo.attributes.position;
    const srcNrm = geo.attributes.normal;
    const srcUv = geo.attributes.uv;
    const srcSi = geo.attributes.skinIndex;
    const srcSw = geo.attributes.skinWeight;
    const index = geo.index;

    /* --- compact to the vertices this garment actually uses ------------- */
    const remap = new Map();
    const P = [], N = [], U = [], SI = [], SW = [];
    const take = (i) => {
      let n = remap.get(i);
      if (n != null) return n;
      n = P.length / 3;
      remap.set(i, n);
      P.push(srcPos.getX(i), srcPos.getY(i), srcPos.getZ(i));
      N.push(srcNrm.getX(i), srcNrm.getY(i), srcNrm.getZ(i));
      U.push(srcUv ? srcUv.getX(i) : 0, srcUv ? srcUv.getY(i) : 0);
      for (let k = 0; k < 4; k++) {
        SI.push(srcSi ? srcSi.getComponent(i, k) : 0);
        SW.push(srcSw ? srcSw.getComponent(i, k) : 0);
      }
      return n;
    };
    let tris = [];
    for (let i = 0; i < index.count; i += 3)
      tris.push([take(index.getX(i)), take(index.getX(i + 1)), take(index.getX(i + 2))]);

    /* --- EVERY triangle, not just the seat's ---------------------------
     * Splitting only the seat left T-JUNCTIONS where split triangles meet
     * unsplit ones: the shared edge gains a midpoint on one side only, and
     * the moment that midpoint is displaced a CRACK opens along the seam --
     * the jagged tear at the hem Jasper scribbled over, 2026-08-17.
     * Uniform subdivision has no such seam anywhere. The garment is small
     * (598 triangles); even two full levels is cheap next to her hair's
     * 67,000. */

    /* --- subdivide those triangles, level by level ---------------------- */
    const edgeMid = new Map();
    const midpoint = (a, b) => {
      const key = a < b ? a * 1e6 + b : b * 1e6 + a;
      let m = edgeMid.get(key);
      if (m != null) return m;
      m = P.length / 3;
      edgeMid.set(key, m);
      P.push((P[a * 3] + P[b * 3]) / 2,
             (P[a * 3 + 1] + P[b * 3 + 1]) / 2,
             (P[a * 3 + 2] + P[b * 3 + 2]) / 2);
      const nx = (N[a * 3] + N[b * 3]) / 2,
            ny = (N[a * 3 + 1] + N[b * 3 + 1]) / 2,
            nz = (N[a * 3 + 2] + N[b * 3 + 2]) / 2;
      const nl = Math.hypot(nx, ny, nz) || 1;
      N.push(nx / nl, ny / nl, nz / nl);
      U.push((U[a * 2] + U[b * 2]) / 2, (U[a * 2 + 1] + U[b * 2 + 1]) / 2);
      /* skin weights: merge both vertices' influence maps, keep the four
       * strongest, renormalise -- a midpoint that skins differently from
       * its own edge would tear when she moves */
      const acc = new Map();
      for (const v of [a, b]) {
        for (let k = 0; k < 4; k++) {
          const w = SW[v * 4 + k];
          if (w <= 0) continue;
          const bi = SI[v * 4 + k];
          acc.set(bi, (acc.get(bi) || 0) + w / 2);
        }
      }
      const top = [...acc.entries()].sort((x, y) => y[1] - x[1]).slice(0, 4);
      let tot = 0;
      for (const e of top) tot += e[1];
      for (let k = 0; k < 4; k++) {
        SI.push(top[k] ? top[k][0] : 0);
        SW.push(top[k] && tot > 0 ? top[k][1] / tot : 0);
      }
      return m;
    };
    let added = 0;
    for (let lv = 0; lv < levels; lv++) {
      const next = [];
      for (const t of tris) {
        const [a, b, c] = t;
        const ab = midpoint(a, b), bc = midpoint(b, c), ca = midpoint(c, a);
        next.push([a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]);
        added += 3;
      }
      tris = next;
    }
    if (!added) continue;

    /* --- install the new geometry -------------------------------------- */
    const ng = new THREE.BufferGeometry();
    ng.setAttribute("position", new THREE.Float32BufferAttribute(P, 3));
    ng.setAttribute("normal", new THREE.Float32BufferAttribute(N, 3));
    if (srcUv) ng.setAttribute("uv", new THREE.Float32BufferAttribute(U, 2));
    ng.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(SI, 4));
    ng.setAttribute("skinWeight", new THREE.Float32BufferAttribute(SW, 4));
    const flat = [];
    for (const t of tris) flat.push(t[0], t[1], t[2]);
    ng.setIndex(flat);
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    if (mats.length > 1) {
      /* the base pass and MToon's outline hull both draw the whole range */
      for (let m = 0; m < mats.length; m++) ng.addGroup(0, flat.length, m);
    }
    ng.computeBoundingSphere();
    ng.computeBoundingBox();
    mesh.geometry = ng;
    mesh.userData._seatDensified = true;
    out.push({ mesh: mesh.name, tris: tris.length, verts: P.length / 3 });
  }
  return out;
}


/**
 * GIVE HER SEAT THE GEOMETRY TO HOLD A CURVE.
 *
 * Her body carries 10,934 triangles for the whole of her, and only a few
 * hundred of those cover her seat -- which is why the sculpt tears at the
 * fold past about 40 mm: there is nothing there to stretch. Her shorts had
 * the same problem and were fixed by subdividing them uniformly, but a
 * body is far too large for that (two uniform levels would be 175,000
 * triangles).
 *
 * So this refines only where the seat is, and stitches the border properly:
 * RED-GREEN refinement. Triangles over the seat are split into four (red).
 * Any triangle sharing an edge with a red one would otherwise be left with
 * a midpoint on one side only -- a T-junction, which opens as a crack the
 * moment the surface moves (measured on the shorts, 2026-08-17). Those
 * neighbours are split too: into four if they touch the refined region on
 * two edges or more, and otherwise into two along the single shared edge
 * (green). The result has no T-junctions anywhere and leaves the rest of
 * her body at its original density.
 *
 * Skin weights at every new vertex are the merged influences of the edge
 * it was born on, top four, renormalised -- a midpoint that skins
 * differently from its own edge would tear the moment she moves.
 */
export function densifySeatSkin(vrm, levels = 2) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  let mesh = null;
  vrm.scene.traverse((o) => {
    if (mesh || !o.isSkinnedMesh || !o.skeleton || !o.geometry?.index) return;
    if (o.userData._seatSkinDensified) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    if (!mats.some((m) => m && /Body.*SKIN/i.test(m.name || ""))) return;
    if (o.skeleton.bones.indexOf(hips) < 0) return;
    mesh = o;
  });
  if (!mesh) return null;

  const geo = mesh.geometry;
  const skel = mesh.skeleton;
  const hipsIdx = skel.bones.indexOf(hips);
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hipsIdx], mesh.bindMatrix);
  const srcPos = geo.attributes.position;
  const srcNrm = geo.attributes.normal;
  const srcUv = geo.attributes.uv;
  const srcSi = geo.attributes.skinIndex;
  const srcSw = geo.attributes.skinWeight;
  const index = geo.index;

  /* own copies: this geometry shares its buffers with other meshes */
  const N0 = srcPos.count;
  const P = new Array(N0 * 3), NR = new Array(N0 * 3), U = new Array(N0 * 2);
  const SI = new Array(N0 * 4), SW = new Array(N0 * 4);
  for (let i = 0; i < N0; i++) {
    P[i * 3] = srcPos.getX(i); P[i * 3 + 1] = srcPos.getY(i); P[i * 3 + 2] = srcPos.getZ(i);
    NR[i * 3] = srcNrm.getX(i); NR[i * 3 + 1] = srcNrm.getY(i); NR[i * 3 + 2] = srcNrm.getZ(i);
    U[i * 2] = srcUv ? srcUv.getX(i) : 0; U[i * 2 + 1] = srcUv ? srcUv.getY(i) : 0;
    for (let k = 0; k < 4; k++) {
      SI[i * 4 + k] = srcSi ? srcSi.getComponent(i, k) : 0;
      SW[i * 4 + k] = srcSw ? srcSw.getComponent(i, k) : 0;
    }
  }
  let tris = [];
  for (let i = 0; i < index.count; i += 3)
    tris.push([index.getX(i), index.getX(i + 1), index.getX(i + 2)]);

  const pv = new THREE.Vector3();
  const inSeat = (v) => {
    pv.set(P[v * 3], P[v * 3 + 1], P[v * 3 + 2]).applyMatrix4(toHips);
    return membership(pv, GLUTE_REGION) > 0;
  };
  const KEY = 1e7;
  const ekey = (a, b) => (a < b ? a * KEY + b : b * KEY + a);
  const mids = new Map();
  /* who each new vertex was born between -- kept so the skinning can be
   * checked against the truth: a midpoint whose weights are right lands
   * on the line between its parents no matter how the bones move. */
  const parents = [];
  const midpoint = (a, b) => {
    const k = ekey(a, b);
    let m = mids.get(k);
    if (m != null) return m;
    m = P.length / 3;
    mids.set(k, m);
    parents.push(a, b);
    P.push((P[a*3] + P[b*3]) / 2, (P[a*3+1] + P[b*3+1]) / 2, (P[a*3+2] + P[b*3+2]) / 2);
    const nx = (NR[a*3] + NR[b*3]) / 2, ny = (NR[a*3+1] + NR[b*3+1]) / 2,
          nz = (NR[a*3+2] + NR[b*3+2]) / 2;
    const nl = Math.hypot(nx, ny, nz) || 1;
    NR.push(nx / nl, ny / nl, nz / nl);
    U.push((U[a*2] + U[b*2]) / 2, (U[a*2+1] + U[b*2+1]) / 2);
    const acc = new Map();
    for (const v of [a, b]) {
      for (let k2 = 0; k2 < 4; k2++) {
        const w = SW[v * 4 + k2];
        if (w <= 0) continue;
        const bi = SI[v * 4 + k2];
        acc.set(bi, (acc.get(bi) || 0) + w / 2);
      }
    }
    const top = [...acc.entries()].sort((x, y) => y[1] - x[1]).slice(0, 4);
    let tot = 0;
    for (const e of top) tot += e[1];
    for (let k2 = 0; k2 < 4; k2++) {
      SI.push(top[k2] ? top[k2][0] : 0);
      SW.push(top[k2] && tot > 0 ? top[k2][1] / tot : 0);
    }
    return m;
  };

  let added = 0;
  for (let lv = 0; lv < levels; lv++) {
    /* 1. which triangles are over the seat */
    const red = new Uint8Array(tris.length);
    for (let i = 0; i < tris.length; i++) {
      const t = tris[i];
      if (inSeat(t[0]) || inSeat(t[1]) || inSeat(t[2])) red[i] = 1;
    }
    /* 2. closure: a neighbour touching the refined region on two edges
     *    becomes red itself, until nothing changes */
    const splitEdges = new Set();
    const addEdges = (t) => {
      splitEdges.add(ekey(t[0], t[1]));
      splitEdges.add(ekey(t[1], t[2]));
      splitEdges.add(ekey(t[2], t[0]));
    };
    for (let i = 0; i < tris.length; i++) if (red[i]) addEdges(tris[i]);
    for (let pass = 0; pass < 8; pass++) {
      let changed = false;
      for (let i = 0; i < tris.length; i++) {
        if (red[i]) continue;
        const t = tris[i];
        let n = 0;
        if (splitEdges.has(ekey(t[0], t[1]))) n++;
        if (splitEdges.has(ekey(t[1], t[2]))) n++;
        if (splitEdges.has(ekey(t[2], t[0]))) n++;
        if (n >= 2) { red[i] = 1; addEdges(t); changed = true; }
      }
      if (!changed) break;
    }
    /* 3. rebuild: red -> four, one split edge -> two, otherwise unchanged */
    const next = [];
    for (let i = 0; i < tris.length; i++) {
      const [a, b, c] = tris[i];
      if (red[i]) {
        const ab = midpoint(a, b), bc = midpoint(b, c), ca = midpoint(c, a);
        next.push([a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]);
        added += 3;
        continue;
      }
      const eab = splitEdges.has(ekey(a, b)), ebc = splitEdges.has(ekey(b, c)),
            eca = splitEdges.has(ekey(c, a));
      const n = (eab ? 1 : 0) + (ebc ? 1 : 0) + (eca ? 1 : 0);
      if (n === 0) { next.push(tris[i]); continue; }
      if (eab) { const m = midpoint(a, b); next.push([a, m, c], [m, b, c]); }
      else if (ebc) { const m = midpoint(b, c); next.push([b, m, a], [m, c, a]); }
      else { const m = midpoint(c, a); next.push([c, m, b], [m, a, b]); }
      added += 1;
    }
    tris = next;
  }
  if (!added) return null;

  const ng = new THREE.BufferGeometry();
  ng.setAttribute("position", new THREE.Float32BufferAttribute(P, 3));
  ng.setAttribute("normal", new THREE.Float32BufferAttribute(NR, 3));
  if (srcUv) ng.setAttribute("uv", new THREE.Float32BufferAttribute(U, 2));
  ng.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(SI, 4));
  ng.setAttribute("skinWeight", new THREE.Float32BufferAttribute(SW, 4));
  const flat = [];
  for (const t of tris) flat.push(t[0], t[1], t[2]);
  ng.setIndex(flat);
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  if (mats.length > 1)
    for (let m = 0; m < mats.length; m++) ng.addGroup(0, flat.length, m);
  ng.computeBoundingSphere();
  ng.computeBoundingBox();
  mesh.geometry = ng;
  mesh.userData._seatSkinDensified = true;
  mesh.userData._seatParents = Int32Array.from(parents);
  mesh.userData._seatOrigCount = N0;
  return { mesh: mesh.name, verts: P.length / 3, tris: tris.length,
           newVerts: parents.length / 2 };
}

export function sculptSeat(vrm, depthMeters) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  /* The ceiling is hers -- a fraction of the seat she already has, so it
   * scales with whichever body is loaded. But 0.36 was never anatomy: it was
   * the depth at which her ORIGINAL topology gave out, ~40 mm on a 112 mm
   * seat. So the ceiling follows the MESH. Subdivided through the seat she
   * carries sixteen times the triangles there, and the fold then measures
   * ~28 mm of clearance at every depth tried up to 95 mm -- so she may have
   * the proportion a real seat actually has. */
  const peak = GLUTE_REGION.peakDepth || 0.11;
  let dense = false;
  vrm.scene.traverse((o) => { if (o.userData && o.userData._seatSkinDensified) dense = true; });
  const cap = Math.max(0.02, Math.min(dense ? 0.16 : 0.09,
    peak * (dense ? 0.85 : 0.36)));
  const d = Math.max(0, Math.min(cap, Number(depthMeters) || 0));
  const meshes = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton && o.skeleton.bones.indexOf(hips) >= 0) meshes.push(o);
  });
  if (!meshes.length) return null;
  const skel = meshes[0].skeleton;
  const hipsIdx = skel.bones.indexOf(hips);
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hipsIdx], meshes[0].bindMatrix);
  const fromHips = toHips.clone().invert();
  const sceneScale = 0.74863;
  const dLocal = d / sceneScale;
  const p = new THREE.Vector3();
  const q = new THREE.Vector3();
  /* every geometry that shares each position buffer, so normals can be
   * rebuilt from all of the surfaces that ride on it */
  const shared = new Map();
  for (const mesh of meshes) {
    const g = mesh.geometry, ps = g?.attributes?.position;
    if (!ps) continue;
    if (!shared.has(ps)) shared.set(ps, []);
    shared.get(ps).push(g);
  }
  const seen = new Set();
  let moved = 0;

  for (const mesh of meshes) {
    const geo = mesh.geometry;
    const pos = geo?.attributes?.position;
    if (!pos || seen.has(pos)) continue;
    seen.add(pos);
    let cache = _sculptCache.get(pos);
    /* a shape dial changed: the ray field itself must be rebuilt, so the
     * cache is dropped after restoring the authored positions */
    if (cache && mesh.userData._sculptDirty) {
      for (let k = 0; k < cache.idx.length; k += 3) {
        const i = cache.idx[k], off = (k / 3) * 3;
        pos.setXYZ(i, cache.base[off], cache.base[off + 1], cache.base[off + 2]);
      }
      _sculptCache.delete(pos);
      cache = null;
      mesh.userData._sculptDirty = false;
    }
    if (!cache) {
      /* WHO IS CLOTH. Her skin carries 5446 vertices under the seat; the
       * shorts carry 376. A smooth bulge on dense skin pokes straight
       * through the FLAT interpolation of a sparse cloth triangle -- the
       * black starbursts, measured 2026-08-17. Cloth therefore rides
       * proportionally further out than the skin it covers, which is also
       * what real cloth does over a full seat. */
      const clothMask = new Uint8Array(pos.count);
      const skipMask = new Uint8Array(pos.count);
      let seatIsClothed = false;
      for (const g of (shared.get(pos) || [])) {
        const gm = meshes.find((m) => m.geometry === g);
        const mats = gm && (Array.isArray(gm.material) ? gm.material : [gm.material]);
        if (!mats || !g.index) continue;
        const isCloth = mats.some((m) => m && /CLOTH/i.test(m.name || ""));
        const isHanging = mats.some((m) => m && /Tops/i.test(m.name || ""));
        for (let i = 0; i < g.index.count; i++) {
          const vi = g.index.getX(i);
          if (isHanging) skipMask[vi] = 1;        // her top hangs; it stays
          else if (isCloth) { clothMask[vi] = 1; seatIsClothed = true; }
        }
      }
      /* ---- the anchor: one per cheek, ABOVE and IN FRONT of the seat ----
       * Every seat vertex therefore lies on a ray pointing backward and
       * downward from its anchor, which is the direction a real glute
       * swells (the top-of-seat spike came from rays that pointed UP).   */
      const c = { L: { w: 0, x: 0, y: 0, z: 0 }, R: { w: 0, x: 0, y: 0, z: 0 } };
      for (let i = 0; i < pos.count; i++) {
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        const f0 = membership(p, GLUTE_REGION);
        if (f0 <= 0) continue;
        const side = p.x >= 0 ? c.L : c.R;
        side.w += f0; side.x += p.x * f0; side.y += p.y * f0; side.z += p.z * f0;
      }
      if (c.L.w <= 0 || c.R.w <= 0) { _sculptCache.set(pos, { idx: [] }); continue; }
      const anchors = {};
      for (const key of ["L", "R"]) {
        const a = c[key];
        anchors[key] = new THREE.Vector3(
          (a.x / a.w) * 0.5,                      // toward the midline
          GLUTE_REGION.yHighFull + 0.015,         // above the whole seat
          0.03);                                  // inside the pelvis, in front
      }
      /* ---- an ANGULAR field --------------------------------------------
       * Membership is evaluated on a reference sphere around the anchor,
       * so it depends only on the DIRECTION of a vertex, never on its
       * distance. Two vertices on the same ray -- skin, and the cloth 2 mm
       * outside it -- therefore scale by exactly the same factor, and the
       * cloth can never be overtaken. That is the whole fix for the
       * shredding: not tuning, but an order-preserving field.            */
      /* the ray that points at the meat of each cheek: the dome's axis */
      const centerDir = {};
      for (const key of ["L", "R"]) {
        const a = c[key], an = anchors[key];
        centerDir[key] = new THREE.Vector3(
          a.x / a.w - an.x, a.y / a.w - an.y, a.z / a.w - an.z).normalize();
      }
      /* A local frame per cheek: the dome's own up and side. An isotropic
       * cos^n dome is a SPHERE, and two spheres side by side read exactly
       * as Jasper drew them (2026-08-17) -- two balls with a canyon
       * between, because nothing fills the middle. A real seat is a broad
       * shield: wider than deep, the two halves overlapping near the top
       * and parting only low. This frame lets the falloff be wide
       * laterally and softer vertically instead of round. */
      /* WHERE THE MASS AIMS (Jasper, 2026-08-17: the diagonal he drew
       * from the small of her back down through the seat, with "the glutes
       * are lifted slightly"). The dome's axis pointed at the cheek's
       * centroid, which pools the fullness low; tilting that axis UP swings
       * the whole form higher on her and lets it sweep down and back along
       * his line instead of hanging off the bottom. */
      for (const key of ["L", "R"]) {
        const cd = centerDir[key];
        const lift = DOME_AIM;
        if (Math.abs(lift) > 1e-4) {
          const sideAx = new THREE.Vector3()
            .crossVectors(cd, new THREE.Vector3(0, 1, 0));
          if (sideAx.lengthSq() > 1e-8) {
            sideAx.normalize();
            cd.applyAxisAngle(sideAx, -lift).normalize();
          }
        }
      }
      const frame = {};
      for (const key of ["L", "R"]) {
        const cd = centerDir[key];
        const up = new THREE.Vector3(0, 1, 0);
        up.addScaledVector(cd, -up.dot(cd));
        if (up.lengthSq() < 1e-6) up.set(0, 1, 0);
        up.normalize();
        const side = new THREE.Vector3().crossVectors(cd, up).normalize();
        frame[key] = { up, side };
      }
      let rSum = 0, rN = 0;
      for (let i = 0; i < pos.count; i++) {
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        if (membership(p, GLUTE_REGION) <= 0) continue;
        rSum += p.distanceTo(anchors[p.x >= 0 ? "L" : "R"]); rN += 1;
      }
      const rRef = rN ? rSum / rN : 0.12;
      /* Per vertex: the RAY it sits on (unit direction from its anchor) and
       * the strength of the field on that ray. Both are functions of the ray
       * ALONE -- never of distance -- so every layer stacked along one ray
       * moves by the same vector and their order and spacing survive exactly.
       * Measured why: a star-scale (displacement proportional to radius)
       * moved the far hem 167 mm for a 80 mm ask and flared the shorts into
       * a skirt, while skin and cloth on the same ray moved 120 mm and
       * 60 mm -- the inversion that shredded her. */
      const idx = [];
      const dirs = [];
      /* THE MIDLINE WAS A CLIFF.
       *
       * Which cheek a vertex belonged to was decided by the sign of its x:
       *     const key = p.x >= 0 ? "L" : "R";
       * and the two cheeks have DIFFERENT anchors, so two vertices a hair
       * apart across the centre were sent along different rays by different
       * amounts. On her original mesh almost nothing sat in that gap and the
       * jump hid inside the cleft. Subdivide the seat and the gap fills with
       * vertices -- and she splits open right down the middle. That is the
       * hole in Jasper's screenshots, 2026-08-17, and it was never the skin
       * weights: unsculpted, the subdivided seat is clean.
       *
       * Both cheeks are evaluated for EVERY vertex now and blended across
       * the middle. At x = 0 a point is its own mirror, so the two fields
       * agree in strength and the blend costs no fullness -- and their
       * directions are mirror images, so averaging them cancels the sideways
       * kick and a midline vertex travels straight back, which is what it
       * should have done all along. */
      const xBlend = Math.max(1e-4, Math.abs(anchors.L.x));
      const _ray = new THREE.Vector3();
      /* her own surface direction, in the same space as the field. toHips is
       * rigid, so its rotation carries a normal correctly. */
      const nrmAttr = geo.attributes.normal;
      const toHipsRot = new THREE.Matrix3().setFromMatrix4(toHips);
      const _nrm = new THREE.Vector3();
      const evalSide = (key, pt, out) => {
        out.f = 0; out.x = 0; out.y = 0; out.z = 0;
        const a = anchors[key];
        _ray.copy(pt).sub(a);
        const r = _ray.length();
        if (r < 1e-6 || r > rRef * 2.4) return;
        _ray.multiplyScalar(1 / r);                 // the ray
        const ux = _ray.x, uy = _ray.y, uz = _ray.z;
        const cd = centerDir[key];
        if (ux * cd.x + uy * cd.y + uz * cd.z <= 0) return;
        /* SHE IS ONLY SCULPTED BEHIND: rays must point posteriorly to carry
         * any volume, or the field wraps to her front. */
        const backFacing = smoothstep(0.08, 0.40, -uz);
        if (backFacing <= 1e-3) return;
        /* elliptical falloff about the cheek's own axis: wide across, softer
         * up and down -- a broad shield, not a ball */
        const fr = frame[key];
        const au = Math.asin(Math.max(-1, Math.min(1,
          ux * fr.up.x + uy * fr.up.y + uz * fr.up.z)));
        const as = Math.asin(Math.max(-1, Math.min(1,
          ux * fr.side.x + uy * fr.side.y + uz * fr.side.z)));
        const su = DOME_SIGMA_UP * (3.2 / DOME_POWER);
        const ss = DOME_SIGMA_SIDE * (3.2 / DOME_POWER);
        const bell = backFacing
          * Math.exp(-((au * au) / (su * su) + (as * as) / (ss * ss)));
        const teardrop = 1 + GLUTE_REGION.bottomGain
          * smoothstep(0.05, 0.55, -uy);
        /* below the fold the volume does not vanish, it becomes upper thigh;
         * under a garment it must stop earlier or the hem lifts off her legs */
        const foldA = seatIsClothed ? 0.55 : 0.72;
        const foldB = seatIsClothed ? 0.92 : 1.10;
        const tailEnd = seatIsClothed ? [0.88, 1.0] : [1.05, 1.25];
        const belowFold = smoothstep(foldA, foldB, -uy);
        const seatPart = 1 - belowFold;
        const thighPart = THIGH_TAIL * belowFold
          * (1 - smoothstep(tailEnd[0], tailEnd[1], -uy));
        const f = bell * teardrop * (seatPart + thighPart);
        /* the small of her back is its own field: rays that point up and
         * back, pulled IN toward her spine, which carves the curve above
         * the seat instead of merely failing to add to it */
        const upBack = Math.max(0, uy) * Math.max(0, -uz);
        const lumbar = -LUMBAR_DEPTH * smoothstep(0.05, 0.45, upBack)
          * (1 - smoothstep(0.55, 0.95, Math.abs(as)));
        out.f = f + lumbar;
        /* the steeper the ray the more the displacement tucks forward, so
         * the bottom of the cheek curls under her instead of jutting out */
        const tuck = TUCK_STRENGTH * smoothstep(0.18, 0.80, -uy);
        if (tuck > 1e-4) {
          const tz = uz + tuck;                     // +z is into her body
          const tl = Math.hypot(ux, uy, tz) || 1;
          out.x = ux / tl; out.y = uy / tl; out.z = tz / tl;
        } else {
          out.x = ux; out.y = uy; out.z = uz;
        }
      };
      const FX = new Float32Array(pos.count);
      const FY = new Float32Array(pos.count);
      const FZ = new Float32Array(pos.count);
      /* neighbours, WELDED BY POSITION -- a uv seam splits one point of her
       * into two vertices, and smoothing them apart would open the seam */
      let adjacency = null;
      if (FIELD_SMOOTH > 0) {
        const cell = new Map();
        const rep2 = new Int32Array(pos.count);
        for (let i = 0; i < pos.count; i++) {
          const k = Math.round(pos.getX(i) * 1e4) + "," +
                    Math.round(pos.getY(i) * 1e4) + "," +
                    Math.round(pos.getZ(i) * 1e4);
          if (!cell.has(k)) cell.set(k, i);
          rep2[i] = cell.get(k);
        }
        const sets = new Array(pos.count);
        const link = (a, b) => {
          const ra = rep2[a], rb = rep2[b];
          if (ra === rb) return;
          (sets[ra] || (sets[ra] = new Set())).add(rb);
          (sets[rb] || (sets[rb] = new Set())).add(ra);
        };
        for (const gg of (shared.get(pos) || [geo])) {
          const gi = gg.index;
          if (!gi) continue;
          for (let t = 0; t < gi.count; t += 3) {
            const a = gi.getX(t), b = gi.getX(t + 1), c = gi.getX(t + 2);
            link(a, b); link(b, c); link(c, a);
          }
        }
        adjacency = new Array(pos.count);
        for (let i = 0; i < pos.count; i++) {
          const st = sets[rep2[i]];
          adjacency[i] = st ? Array.from(st) : [];
        }
      }
      const eL = { f: 0, x: 0, y: 0, z: 0 };
      const eR = { f: 0, x: 0, y: 0, z: 0 };
      for (let i = 0; i < pos.count; i++) {
        if (skipMask[i]) continue;
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        evalSide("L", p, eL);
        evalSide("R", p, eR);
        const wL = smoothstep(-xBlend, xBlend, p.x);
        const wR = 1 - wL;
        let fTotal = eL.f * wL + eR.f * wR;
        if (Math.abs(fTotal) <= 2e-3) continue;
        const dx = eL.x * wL + eR.x * wR;
        const dy = eL.y * wL + eR.y * wR;
        const dz = eL.z * wL + eR.z * wR;
        const dl = Math.hypot(dx, dy, dz);
        if (dl < 1e-6) continue;
        /* A FOLD MUST NOT SWALLOW ITSELF.
         *
         * Displacement is a function of the ray alone, which keeps layers
         * stacked along ONE ray in order -- but the two walls of a crease
         * sit on DIFFERENT rays, and nothing kept them apart. Measured
         * 2026-08-18: at the gluteal fold the inner wall started 16 mm
         * behind the skin covering it and, at a 34 mm sculpt, finished
         * 3 mm in FRONT of it. Back-facing, so the skin pass culls it and
         * only the outline pass draws it -- the dark patch in Jasper's
         * screenshots, present with or without the subdivision.
         *
         * So a vertex is pushed only insofar as its own surface faces the
         * way it is being pushed. The outer swell gets all of it; the
         * inner wall of a fold, which looks back into her, gets almost
         * none, and can no longer climb out through its own skin. Cloth
         * shares its normal with the skin beneath it, so the layering law
         * survives. */
        if (nrmAttr) {
          _nrm.fromBufferAttribute(nrmAttr, i).applyMatrix3(toHipsRot).normalize();
          const align = (_nrm.x * dx + _nrm.y * dy + _nrm.z * dz) / dl;
          fTotal *= smoothstep(FOLD_GATE_LO, FOLD_GATE_HI, align);
          if (Math.abs(fTotal) <= 2e-3) continue;
        }
        FX[i] = (dx / dl) * fTotal;
        FY[i] = (dy / dl) * fTotal;
        FZ[i] = (dz / dl) * fTotal;
      }

      /* A CREASE MUST TRAVEL, NOT CLOSE.
       *
       * The field is a function of the ray, and a ray that does not point
       * posteriorly carries nothing -- which is right for her front, and
       * wrong inside a fold. The inner wall of the gluteal crease looks
       * FORWARD, so it received exactly zero while the skin around it moved,
       * and at a 34 mm sculpt it finished 2.8 mm out through its own
       * covering, back-facing, drawn only by the outline pass. That is the
       * dark patch, measured 2026-08-18: the fold has 17.5 mm of clearance
       * and the sculpt was spending 20 mm of it.
       *
       * Averaging the DISPLACEMENT (not the positions) with its neighbours
       * a few times lets the wall move with the surface it belongs to, so
       * the whole crease translates and keeps its own depth. Layers on one
       * ray still share a vector -- cloth and the skin under it have the
       * same neighbours -- so the ordering law holds. */
      if (FIELD_SMOOTH > 0 && adjacency) {
        /* how long her edges are here, so the blend covers a real distance */
        let eSum = 0, eN = 0;
        for (const gg of (shared.get(pos) || [geo])) {
          const gi = gg.index;
          if (!gi) continue;
          for (let t = 0; t < gi.count; t += 3) {
            const a = gi.getX(t), b = gi.getX(t + 1);
            if (FX[a] === 0 && FX[b] === 0 && FZ[a] === 0 && FZ[b] === 0) continue;
            eSum += Math.hypot(pos.getX(a) - pos.getX(b), pos.getY(a) - pos.getY(b),
                               pos.getZ(a) - pos.getZ(b));
            eN++;
          }
        }
        const passes = smoothPassesFor(eN ? eSum / eN : 0);
        const AX = new Float32Array(pos.count);
        const AY = new Float32Array(pos.count);
        const AZ = new Float32Array(pos.count);
        for (let it = 0; it < passes; it++) {
          for (let i = 0; i < pos.count; i++) {
            const nb = adjacency[i];
            if (!nb || !nb.length) { AX[i] = FX[i]; AY[i] = FY[i]; AZ[i] = FZ[i]; continue; }
            let sx = 0, sy = 0, sz = 0;
            for (let k = 0; k < nb.length; k++) {
              const j = nb[k]; sx += FX[j]; sy += FY[j]; sz += FZ[j];
            }
            const inv = 1 / nb.length;
            AX[i] = FX[i] * 0.45 + sx * inv * 0.55;
            AY[i] = FY[i] * 0.45 + sy * inv * 0.55;
            AZ[i] = FZ[i] * 0.45 + sz * inv * 0.55;
          }
          FX.set(AX); FY.set(AY); FZ.set(AZ);
        }
      }
      for (let i = 0; i < pos.count; i++) {
        const m = Math.hypot(FX[i], FY[i], FZ[i]);
        if (m <= 2e-3) continue;
        /* a negative pull became a positive magnitude with a flipped
         * direction when it was normalised -- the same displacement */
        idx.push(i, m, clothMask[i]);
        dirs.push(FX[i] / m, FY[i] / m, FZ[i] / m);
      }
      const n = idx.length / 3;
      const base = new Float32Array(n * 3);
      for (let k = 0; k < idx.length; k += 3) {
        const i = idx[k], off = (k / 3) * 3;
        base[off] = pos.getX(i);
        base[off + 1] = pos.getY(i);
        base[off + 2] = pos.getZ(i);
      }
      const nrm0 = geo.attributes.normal
        ? Float32Array.from(geo.attributes.normal.array) : null;
      cache = { idx, base, dirs: new Float32Array(dirs), anchors, rRef, nrm0 };
      _sculptCache.set(pos, cache);
    }
    if (!cache.idx.length) continue;
    for (let k = 0; k < cache.idx.length; k += 3) {
      const i = cache.idx[k], f = cache.idx[k + 1];
      const lift = cache.idx[k + 2] ? CLOTH_LIFT : 1;
      const off = (k / 3) * 3;
      p.set(cache.base[off], cache.base[off + 1], cache.base[off + 2])
        .applyMatrix4(toHips);
      q.set(cache.dirs[off], cache.dirs[off + 1], cache.dirs[off + 2])
        .multiplyScalar(f * dLocal * lift).add(p).applyMatrix4(fromHips);
      pos.setXYZ(i, q.x, q.y, q.z);
      moved += 1;
    }
    pos.needsUpdate = true;
    const geos = shared.get(pos) || [geo];
    /* the moved verts, and one ring of neighbours so the seam stays smooth */
    const touched = new Uint8Array(pos.count);
    for (let k = 0; k < cache.idx.length; k += 3) touched[cache.idx[k]] = 1;
    for (const g of geos) {
      const index = g.index;
      if (!index) continue;
      for (let i = 0; i < index.count; i += 3) {
        const a = index.getX(i), b = index.getX(i + 1), c = index.getX(i + 2);
        if (touched[a] === 1 || touched[b] === 1 || touched[c] === 1) {
          if (!touched[a]) touched[a] = 2;
          if (!touched[b]) touched[b] = 2;
          if (!touched[c]) touched[c] = 2;
        }
      }
    }
    recomputeSharedNormals(pos, geos, touched, cache.nrm0);
    for (const g of geos) g.computeBoundingSphere?.();
  }
  return { sculpted: moved, depthMeters: d };
}


/**
 * WHERE HER SEAT ACTUALLY IS -- measured, not typed in.
 *
 * Every bound in GLUTE_REGION was a number I read off ONE body and wrote
 * down. Swap the model -- which Jasper did, to an unclothed one with a
 * different mesh entirely -- and those numbers describe someone else. The
 * soft-tissue radii solved this long ago by deriving themselves from the
 * skin at load; the seat should never have been different.
 *
 * The derivation follows the surface itself. In hips-local space, walk up
 * her back in thin horizontal bands and ask, in each, how far the skin
 * reaches BEHIND the hip origin. That profile has one clear maximum -- the
 * fullest part of the buttock -- and the region is written relative to it:
 * the band where the profile is still most of its peak is the seat proper,
 * the depth thresholds come from the peak depth, and the lateral bounds
 * come from how wide the skin is at that height. Nothing is assumed about
 * scale, proportion, or which model is loaded.
 */
export function deriveGluteRegion(vrm) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  let mesh = null;
  vrm.scene.traverse((o) => {
    if (mesh || !o.isSkinnedMesh || !o.skeleton) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    if (!mats.some((m) => m && /Body.*SKIN/i.test(m.name || ""))) return;
    if (o.skeleton.bones.indexOf(hips) < 0) return;
    mesh = o;
  });
  if (!mesh) return null;
  const skel = mesh.skeleton;
  const hipsIdx = skel.bones.indexOf(hips);
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hipsIdx], mesh.bindMatrix);
  const pos = mesh.geometry.attributes.position;
  const p = new THREE.Vector3();

  /* 1. the posterior profile: deepest skin behind the hips, per 4 mm band */
  /* Bands of 8 mm, and the band's depth is the SECOND deepest vertex in it,
   * not the deepest. Measured why (2026-08-17): her back carries only four
   * to ten vertices per band, so a single stray one -- a seam, a UV split,
   * an arm brushing the window -- moved the answer by centimetres and put
   * the "peak" of her seat above her hip bone. Taking the runner-up costs
   * nothing on a smooth surface and ignores exactly one outlier. */
  const BAND = 0.008, LOW = -0.36, HIGH = 0.22;
  const nb = Math.ceil((HIGH - LOW) / BAND);
  const d1 = new Float32Array(nb);           // deepest
  const depth = new Float32Array(nb);        // runner-up: what we trust
  const width = new Float32Array(nb);
  for (let i = 0; i < pos.count; i++) {
    p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
    if (p.y < LOW || p.y >= HIGH) continue;
    if (Math.abs(p.x) > 0.16) continue;        // arms and hands are not her seat
    const d = -p.z;
    if (d <= 0) continue;
    const b = Math.floor((p.y - LOW) / BAND);
    if (d > d1[b]) { depth[b] = d1[b]; d1[b] = d; }
    else if (d > depth[b]) depth[b] = d;
    const ax = Math.abs(p.x);
    if (d > 0.02 && ax > width[b]) width[b] = ax;
  }
  /* smooth the profile: a single stray vertex is not an anatomy */
  const sm = new Float32Array(nb);
  for (let b = 0; b < nb; b++) {
    let a = 0, n = 0;
    for (let k = -3; k <= 3; k++) {
      const j = b + k;
      if (j < 0 || j >= nb) continue;
      a += depth[j]; n++;
    }
    sm[b] = n ? a / n : 0;
  }
  /* 2. the peak: the fullest part of the seat */
  let peakB = -1, peak = 0;
  for (let b = 0; b < nb; b++) {
    const y = LOW + b * BAND;
    /* the seat lives around the hip bone: above her waist is back, far
     * below is thigh, and neither is what this is measuring */
    if (y > 0.09 || y < -0.16) continue;
    if (sm[b] > peak) { peak = sm[b]; peakB = b; }
  }
  if (peakB < 0 || peak < 0.02) return null;
  const yAt = (b) => LOW + b * BAND;
  /* 3. walk out from the peak to where the form gives way */
  const walk = (dir, frac) => {
    let b = peakB;
    while (b + dir >= 0 && b + dir < nb && sm[b + dir] > peak * frac) b += dir;
    return yAt(b);
  };
  const yHighFull = walk(+1, 0.80);
  const yHigh = walk(+1, 0.45);
  const yLowFull = walk(-1, 0.80);
  const yLow = walk(-1, 0.35);
  const halfWidth = width[peakB] || 0.11;
  const R = {
    zNear: +(peak * 0.30).toFixed(4),
    zFull: +(peak * 0.72).toFixed(4),
    yLow: +Math.min(yLow, yLowFull - 0.02).toFixed(4),
    yLowFull: +yLowFull.toFixed(4),
    yHighFull: +yHighFull.toFixed(4),
    yHigh: +Math.max(yHigh, yHighFull + 0.02).toFixed(4),
    xCleft: +(halfWidth * 0.07).toFixed(4),
    xFull: +(halfWidth * 0.60).toFixed(4),
    xFadeOut: +(halfWidth * 0.92).toFixed(4),
    xLimit: +(halfWidth * 1.30).toFixed(4),
    yBiasStart: +Math.abs(yAt(peakB) * 0.25).toFixed(4),
    yBiasFull: +Math.abs(yLowFull * 0.95).toFixed(4),
    bottomGain: GLUTE_REGION.bottomGain,
    peakDepth: +peak.toFixed(4),
    peakY: +yAt(peakB).toFixed(4),
    derived: true,
  };
  for (const k of Object.keys(R)) GLUTE_REGION[k] = R[k];
  return R;
}

const smoothstep = (a, b, x) => {
  if (b === a) return x < a ? 0 : 1;
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

/** How much of a vertex belongs to the seat, 0..1, smooth at every boundary. */
function membership(p, R) {
  const ax = Math.abs(p.x);
  if (ax > R.xLimit) return 0;
  const depth = smoothstep(R.zNear, R.zFull, -p.z);
  if (depth <= 0) return 0;
  const below = smoothstep(R.yLow, R.yLowFull, p.y);
  const above = 1 - smoothstep(R.yHighFull, R.yHigh, p.y);
  const lateral = smoothstep(R.xCleft, R.xFull, ax)
    * (1 - smoothstep(R.xFadeOut, R.xLimit, ax));
  const teardrop = 1 + R.bottomGain * smoothstep(R.yBiasStart, R.yBiasFull, -p.y);
  return Math.min(1.35, depth * below * above * lateral * teardrop);
}

/**
 * Cover verts in the occupancy must follow the occupying bone.
 * Skirt panels skinned only to hips stay still while the cheeks jiggle,
 * which punches two holes in the pleats.
 */
export function bindCoverToOccupant(vrm, glutes) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips || !glutes?.L || !glutes?.R) return { verts: 0 };
  const COVER = {
    zNear: 0.0,
    zFull: 0.04,
    yLow: -0.20,
    yLowFull: -0.14,
    yHighFull: 0.04,
    yHigh: 0.10,
    yBiasStart: 0.02,
    yBiasFull: 0.13,
    bottomGain: 0.2,
    xCleft: 0.004,
    xFull: 0.07,
    xFadeOut: 0.12,
    xLimit: 0.18,
  };
  const p = new THREE.Vector3();
  const seen = new Set();
  let verts = 0;
  vrm.scene.traverse((mesh) => {
    if (!mesh.isSkinnedMesh || !mesh.skeleton) return;
    const geo = mesh.geometry;
    const pos = geo && geo.attributes && geo.attributes.position;
    const sk = geo && geo.attributes && geo.attributes.skinIndex;
    const sw = geo && geo.attributes && geo.attributes.skinWeight;
    if (!pos || !sk || !sw || seen.has(sk)) return;
    const hipsIdx = mesh.skeleton.bones.indexOf(hips);
    const iL = mesh.skeleton.bones.indexOf(glutes.L);
    const iR = mesh.skeleton.bones.indexOf(glutes.R);
    if (hipsIdx < 0 || iL < 0 || iR < 0) return;
    seen.add(sk);
    const toHips = new THREE.Matrix4()
      .multiplyMatrices(mesh.skeleton.boneInverses[hipsIdx], mesh.bindMatrix);
    for (let i = 0; i < pos.count; i++) {
      p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
      const f = membership(p, COVER);
      if (f < 0.2) continue;
      const occ = p.x >= 0 ? iL : iR;
      let has = 0;
      let hipsSlot = -1;
      let occSlot = -1;
      let weakest = 0;
      let weakW = 99;
      for (let k = 0; k < 4; k++) {
        const bi = sk.getComponent(i, k) | 0;
        const w = sw.getComponent(i, k);
        if (bi === occ) { has += w; occSlot = k; }
        if (bi === hipsIdx) hipsSlot = k;
        if (w < weakW) { weakW = w; weakest = k; }
      }
      if (has >= 0.28) continue;
      const add = Math.min(0.42, 0.2 + f * 0.35);
      if (hipsSlot >= 0) {
        const hw = sw.getComponent(i, hipsSlot);
        const take = Math.min(hw, add);
        if (take < 0.04) continue;
        sw.setComponent(i, hipsSlot, hw - take);
        if (occSlot < 0) {
          sk.setComponent(i, weakest, occ);
          sw.setComponent(i, weakest, take);
        } else {
          sw.setComponent(i, occSlot, has + take);
        }
      } else if (occSlot < 0) {
        sk.setComponent(i, weakest, occ);
        sw.setComponent(i, weakest, weakW + add);
      } else {
        sw.setComponent(i, occSlot, has + add);
      }
      let sum = 0;
      for (let k = 0; k < 4; k++) sum += sw.getComponent(i, k);
      if (sum > 1e-6) {
        for (let k = 0; k < 4; k++) sw.setComponent(i, k, sw.getComponent(i, k) / sum);
      }
      verts++;
    }
    sk.needsUpdate = true;
    sw.needsUpdate = true;
  });
  return { verts };
}

const COVER_HULL = {
  zNear: 0.0,
  zFull: 0.028,
  yLow: -0.20,
  yLowFull: -0.14,
  yHighFull: 0.06,
  yHigh: 0.12,
  yBiasStart: 0.02,
  yBiasFull: 0.13,
  bottomGain: 0.2,
  xCleft: 0.004,
  xFull: 0.09,
  xFadeOut: 0.18,
  xLimit: 0.24,
};

function matName(m) {
  return String((m && m.name) || "");
}
function isSkinMat(m) {
  const n = matName(m);
  return /SKIN|Body/i.test(n) && !/CLOTH|SKIRT/i.test(n);
}
function isCoverMat(m) {
  const n = matName(m);
  if (/Tops|Hair|Face|Eye|Brow/i.test(n)) return false;
  return /CLOTH|SKIRT|CoatSkirt|Uniform|Bottom|Short|Pant|OnePiece/i.test(n);
}

function markMatVerts(mesh, pred) {
  const pos = mesh.geometry && mesh.geometry.attributes
    && mesh.geometry.attributes.position;
  if (!pos) return null;
  const mask = new Uint8Array(pos.count);
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  const idx = mesh.geometry.index;
  const groups = (mesh.geometry.groups && mesh.geometry.groups.length)
    ? mesh.geometry.groups
    : [{ start: 0, count: idx ? idx.count : pos.count, materialIndex: 0 }];
  let n = 0;
  for (const g of groups) {
    const mat = mats[Math.min(g.materialIndex || 0, mats.length - 1)];
    if (!pred(mat)) continue;
    if (!idx) {
      for (let i = g.start; i < g.start + g.count && i < pos.count; i++) {
        mask[i] = 1; n++;
      }
    } else {
      const end = Math.min(g.start + g.count, idx.count);
      for (let i = g.start; i < end; i++) {
        const vi = idx.getX(i);
        if (!mask[vi]) { mask[vi] = 1; n++; }
      }
    }
  }
  return n ? mask : null;
}

/**
 * Cover geometry must enclose occupant geometry as a SMOOTH FIELD.
 * Snapping each cloth vert to a neighbour (especially in X) made spikes
 * on the skirt, not a shell.
 */
export function encloseCover(vrm, glutes) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return { verts: 0 };
  const p = new THREE.Vector3();
  const jobs = [];
  const CELL = 0.012;
  const X0 = -0.22, X1 = 0.22, Y0 = -0.20, Y1 = 0.12;
  const nx = Math.ceil((X1 - X0) / CELL);
  const ny = Math.ceil((Y1 - Y0) / CELL);
  const minZ = new Float32Array(nx * ny);
  const maxA = new Float32Array(nx * ny);
  const hit = new Uint8Array(nx * ny);
  minZ.fill(1);

  const cellOf = (x, y) => {
    const ix = Math.floor((x - X0) / CELL);
    const iy = Math.floor((y - Y0) / CELL);
    if (ix < 0 || iy < 0 || ix >= nx || iy >= ny) return -1;
    return iy * nx + ix;
  };

  vrm.scene.traverse((mesh) => {
    if (!mesh.isSkinnedMesh || !mesh.skeleton) return;
    const hipsIdx = mesh.skeleton.bones.indexOf(hips);
    if (hipsIdx < 0) return;
    const pos = mesh.geometry && mesh.geometry.attributes
      && mesh.geometry.attributes.position;
    if (!pos) return;
    const toHips = new THREE.Matrix4().multiplyMatrices(
      mesh.skeleton.boneInverses[hipsIdx], mesh.bindMatrix);
    const skin = markMatVerts(mesh, isSkinMat);
    const cover = markMatVerts(mesh, isCoverMat);
    if (skin) {
      for (let i = 0; i < pos.count; i++) {
        if (!skin[i]) continue;
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        if (membership(p, COVER_HULL) < 0.08) continue;
        const c = cellOf(p.x, p.y);
        if (c < 0) continue;
        if (p.z < minZ[c]) minZ[c] = p.z;
        const ax = Math.abs(p.x);
        if (ax > maxA[c]) maxA[c] = ax;
        hit[c] = 1;
      }
    }
    if (cover) jobs.push({ pos, toHips, cover });
  });
  if (!jobs.length) return { verts: 0 };

  const dilate = () => {
    const next = new Uint8Array(hit);
    const zN = new Float32Array(minZ);
    const aN = new Float32Array(maxA);
    for (let iy = 1; iy < ny - 1; iy++) {
      for (let ix = 1; ix < nx - 1; ix++) {
        const c = iy * nx + ix;
        if (hit[c]) continue;
        let z = 1, a = 0, n = 0;
        for (let oy = -1; oy <= 1; oy++) {
          for (let ox = -1; ox <= 1; ox++) {
            const k = c + oy * nx + ox;
            if (!hit[k]) continue;
            if (minZ[k] < z) z = minZ[k];
            if (maxA[k] > a) a = maxA[k];
            n++;
          }
        }
        if (!n) continue;
        next[c] = 1;
        zN[c] = z;
        aN[c] = a;
      }
    }
    hit.set(next);
    minZ.set(zN);
    maxA.set(aN);
  };
  dilate();
  dilate();

  const blur = (src, dst) => {
    dst.set(src);
    for (let iy = 1; iy < ny - 1; iy++) {
      for (let ix = 1; ix < nx - 1; ix++) {
        const c = iy * nx + ix;
        if (!hit[c]) continue;
        let s = 0, n = 0;
        for (let oy = -1; oy <= 1; oy++) {
          for (let ox = -1; ox <= 1; ox++) {
            const k = c + oy * nx + ox;
            if (!hit[k]) continue;
            s += src[k]; n++;
          }
        }
        if (n) dst[c] = s / n;
      }
    }
  };
  const zTmp = new Float32Array(minZ.length);
  const aTmp = new Float32Array(maxA.length);
  blur(minZ, zTmp); minZ.set(zTmp);
  blur(maxA, aTmp); maxA.set(aTmp);
  blur(minZ, zTmp); minZ.set(zTmp);
  blur(maxA, aTmp); maxA.set(aTmp);
  blur(minZ, zTmp); minZ.set(zTmp);
  blur(maxA, aTmp); maxA.set(aTmp);

  const sample = (x, y, arr, empty) => {
    const fx = (x - X0) / CELL;
    const fy = (y - Y0) / CELL;
    const x0 = Math.floor(fx), y0 = Math.floor(fy);
    if (x0 < 0 || y0 < 0 || x0 >= nx - 1 || y0 >= ny - 1) return empty;
    const c00 = y0 * nx + x0;
    if (!hit[c00] && !hit[c00 + 1] && !hit[c00 + nx] && !hit[c00 + nx + 1]) {
      return empty;
    }
    const tx = fx - x0, ty = fy - y0;
    const v00 = hit[c00] ? arr[c00] : empty;
    const v10 = hit[c00 + 1] ? arr[c00 + 1] : empty;
    const v01 = hit[c00 + nx] ? arr[c00 + nx] : empty;
    const v11 = hit[c00 + nx + 1] ? arr[c00 + nx + 1] : empty;
    return v00 * (1 - tx) * (1 - ty) + v10 * tx * (1 - ty)
      + v01 * (1 - tx) * ty + v11 * tx * ty;
  };

  const THICK_Z = 0.028;
  const THICK_X = 0.014;
  const MAX_STEP = 0.034;
  const fromHips = new THREE.Matrix4();
  let verts = 0;
  const done = new Set();
  for (const job of jobs) {
    if (done.has(job.pos)) continue;
    done.add(job.pos);
    fromHips.copy(job.toHips).invert();
    let local = 0;
    for (let i = 0; i < job.pos.count; i++) {
      if (!job.cover[i]) continue;
      p.fromBufferAttribute(job.pos, i).applyMatrix4(job.toHips);
      if (membership(p, COVER_HULL) < 0.04) continue;
      const bodyZ = sample(p.x, p.y, minZ, 1);
      const bodyA = sample(p.x, p.y, maxA, 0);
      if (bodyZ > 0.5 && bodyA < 0.01) continue;
      const side = p.x >= 0 ? 1 : -1;
      let dz = 0, dx = 0;
      if (bodyZ < 0.5) {
        const needZ = bodyZ - THICK_Z;
        if (p.z > needZ) dz = needZ - p.z;
      }
      if (bodyA > 0.02) {
        const needX = bodyA + THICK_X;
        if (Math.abs(p.x) < needX) dx = side * (needX - Math.abs(p.x));
      }
      dz = Math.max(-MAX_STEP, Math.min(MAX_STEP, dz));
      dx = Math.max(-MAX_STEP, Math.min(MAX_STEP, dx));
      if (Math.abs(dz) < 1e-4 && Math.abs(dx) < 1e-4) continue;
      p.z += dz;
      p.x += dx;
      p.applyMatrix4(fromHips);
      job.pos.setXYZ(i, p.x, p.y, p.z);
      local++;
      verts++;
    }
    if (local) job.pos.needsUpdate = true;
  }
  return { verts };
}

/**
 * Create J_Sec_L/R_Glute and move the seat's hip weight onto them.
 * Idempotent. Returns null rather than leaving a half-applied skeleton.
 */

/**
 * SOFTEN WHAT THE GLUTE BONES HOLD.
 *
 * Jasper, 2026-08-18, with reference: "treat them the same as the chest,
 * just bigger and firmer." A bone is the right instrument -- her chest has
 * carried volume that way all along and has never once torn, because a bone
 * moves the whole weighted form together and a fold TRAVELS with it instead
 * of closing against it.
 *
 * What stopped the glutes doing the same is the weighting. installGluteBones
 * painted them nearly binary: measured on her seat, the glute share jumps
 * 0.11 -> 0.95 across a single edge. Scale a bone across a cliff like that
 * and the cliff becomes visible -- the seat squared off with hard edges at
 * gluteVolume 2.2 and above, a bone's influence region showing through her
 * skin rather than a body.
 *
 * So the glute share is diffused over her surface: welded by position, since
 * a uv seam splits one point of her into two vertices and smoothing them
 * apart would open the seam. Weights stay normalised and capped at four
 * influences, which is all the skinning can carry.
 */
export function smoothGluteWeights(vrm, iters = 8, lambda = 0.55) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  const out = [];
  const seen = new Set();
  vrm.scene.traverse((mesh) => {
    if (!mesh.isSkinnedMesh || !mesh.skeleton || !mesh.geometry?.index) return;
    const g = mesh.geometry;
    const si = g.attributes.skinIndex, sw = g.attributes.skinWeight;
    const pos = g.attributes.position;
    if (!si || !sw || !pos || seen.has(sw)) return;
    /* the weights she was authored with, kept so this can be re-run at any
     * cleft width without compounding on its own previous pass -- Jasper
     * tunes by eye, which means dialling both ways */
    if (!mesh.userData._gluteWeights0) {
      mesh.userData._gluteWeights0 = {
        si: si.array.slice(0), sw: sw.array.slice(0) };
    } else {
      si.array.set(mesh.userData._gluteWeights0.si);
      sw.array.set(mesh.userData._gluteWeights0.sw);
    }
    const bones = mesh.skeleton.bones;
    const glute = new Set();
    bones.forEach((b, i) => { if (/_Glute$/i.test(b.name || "")) glute.add(i); });
    if (!glute.size) return;
    seen.add(sw);

    /* weld by position: one point of her, however many vertices carry it */
    const cell = new Map();
    const rep = new Int32Array(pos.count);
    for (let i = 0; i < pos.count; i++) {
      const k = Math.round(pos.getX(i) * 1e4) + "," +
                Math.round(pos.getY(i) * 1e4) + "," +
                Math.round(pos.getZ(i) * 1e4);
      if (!cell.has(k)) cell.set(k, i);
      rep[i] = cell.get(k);
    }
    const nb = new Map();
    const link = (a, b) => {
      const ra = rep[a], rb = rep[b];
      if (ra === rb) return;
      (nb.get(ra) || nb.set(ra, new Set()).get(ra)).add(rb);
      (nb.get(rb) || nb.set(rb, new Set()).get(rb)).add(ra);
    };
    const ix = g.index;
    for (let t = 0; t < ix.count; t += 3) {
      const a = ix.getX(t), b = ix.getX(t + 1), c = ix.getX(t + 2);
      link(a, b); link(b, c); link(c, a);
    }
    const wmap = (i) => {
      const m = new Map();
      for (let k = 0; k < 4; k++) {
        const w = sw.getComponent(i, k);
        if (w > 0) m.set(si.getComponent(i, k), (m.get(si.getComponent(i, k)) || 0) + w);
      }
      return m;
    };
    /* who to soften: everything the glute bones touch, plus three rings, so
     * the falloff has somewhere to go */
    let touch = new Set();
    for (let i = 0; i < pos.count; i++) {
      const m = wmap(i);
      for (const b of glute) if ((m.get(b) || 0) > 0) { touch.add(rep[i]); break; }
    }
    for (let ring = 0; ring < 3; ring++) {
      const grow = new Set(touch);
      for (const a of touch) for (const b of (nb.get(a) || [])) grow.add(b);
      touch = grow;
    }
    let W = new Map();
    for (let i = 0; i < pos.count; i++)
      if (!W.has(rep[i])) W.set(rep[i], wmap(rep[i]));
    let before = 0;
    const gShare = (m) => { let t = 0; for (const b of glute) t += (m.get(b) || 0); return t; };
    for (const [i, m] of W) {
      for (const j of (nb.get(i) || [])) {
        const d = Math.abs(gShare(m) - gShare(W.get(j) || new Map()));
        if (d > before) before = d;
      }
    }
    for (let it = 0; it < iters; it++) {
      const next = new Map();
      for (const [i, m] of W) {
        const n2 = nb.get(i);
        if (!touch.has(i) || !n2 || !n2.size) { next.set(i, m); continue; }
        const acc = new Map();
        for (const [b, w] of m) acc.set(b, w * (1 - lambda));
        for (const j of n2) {
          const mj = W.get(j);
          if (!mj) continue;
          for (const [b, w] of mj) acc.set(b, (acc.get(b) || 0) + lambda * w / n2.size);
        }
        next.set(i, acc);
      }
      W = next;
    }
    /* ---- carve the cleft back in --------------------------------------
     * The diffusion above is what makes the bones read as a body instead of
     * an influence region, but it also carried the midline out with the
     * mass. Hand that share back to the hips across CLEFT_WIDTH and the two
     * cheeks part along her centre line as the bones grow. */
    const hipsIdx = mesh.skeleton.bones.indexOf(hips);
    const toHips = new THREE.Matrix4()
      .multiplyMatrices(mesh.skeleton.boneInverses[hipsIdx], mesh.bindMatrix);
    const _p = new THREE.Vector3();
    if (CLEFT_WIDTH > 1e-4 && hipsIdx >= 0) {
      for (const [i, m] of W) {
        if (!touch.has(i)) continue;
        _p.set(pos.getX(i), pos.getY(i), pos.getZ(i)).applyMatrix4(toHips);
        if (_p.z > 0) continue;                       // her back only
        const keep = smoothstep(0, CLEFT_WIDTH, Math.abs(_p.x));
        if (keep >= 0.999) continue;
        let freed = 0;
        for (const b of glute) {
          const w = m.get(b) || 0;
          if (w <= 0) continue;
          m.set(b, w * keep);
          freed += w * (1 - keep);
        }
        if (freed > 0) m.set(hipsIdx, (m.get(hipsIdx) || 0) + freed);
      }
    }
    let wrote = 0, after = 0;
    for (let i = 0; i < pos.count; i++) {
      const m = W.get(rep[i]);
      if (!m || !touch.has(rep[i])) continue;
      const top = [...m.entries()].filter((e) => e[1] > 1e-5)
        .sort((a, b) => b[1] - a[1]).slice(0, 4);
      let tot = 0;
      for (const e of top) tot += e[1];
      for (let k = 0; k < 4; k++) {
        si.setComponent(i, k, top[k] ? top[k][0] : 0);
        sw.setComponent(i, k, top[k] && tot > 0 ? top[k][1] / tot : 0);
      }
      wrote++;
    }
    for (const [i, m] of W) {
      if (!touch.has(i)) continue;
      for (const j of (nb.get(i) || [])) {
        const d = Math.abs(gShare(m) - gShare(W.get(j) || new Map()));
        if (d > after) after = d;
      }
    }
    si.needsUpdate = true; sw.needsUpdate = true;
    out.push({ mesh: mesh.name, softened: wrote,
               worstJumpBefore: +before.toFixed(3), worstJumpAfter: +after.toFixed(3) });
  });
  return out.length ? out : null;
}


export const CLEFT_DEPTH_DEFAULT = 0.020;
/* how far the centre line is drawn IN, in metres at its deepest */
let CLEFT_DEPTH = 0.020;
export function setCleftDepth(d) {
  CLEFT_DEPTH = Math.max(0, Math.min(0.06, Number(d) || 0));
  return CLEFT_DEPTH;
}

const _carveCache = new WeakMap();

/**
 * CARVE THE CLEFT.
 *
 * Jasper, 2026-08-18: "almost perfect, can we have a deeper crease please?"
 *
 * The first thing I tried was to RELEASE her centre line -- taper the glute
 * bones' hold on it so the mass beside it would travel out and leave a
 * valley. It did nothing, and measuring said why: the midline already
 * carries a mean glute weight of 0.013. There was nothing there to let go
 * of. A cleft cannot be made by removing a hold that was never taken.
 *
 * So it is cut instead: the vertices along her centre line are drawn
 * FORWARD, into her, deepest at the midline and fading out sideways over
 * CLEFT_WIDTH and away above and below over the seat's own band. Inward is
 * the safe direction -- the fault that tore her open was a surface pushed
 * OUT through the skin covering it, and nothing pulled toward the body can
 * do that.
 *
 * Her seat carries only 130 vertices across this whole band, so how sharp
 * the groove can be is limited by what is there to bend; subdivided, it
 * has far more to work with.
 */
export function carveCleft(vrm, depthMeters) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  const d = Math.max(0, Math.min(0.06, Number(depthMeters) || 0));
  const meshes = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton && o.skeleton.bones.indexOf(hips) >= 0) meshes.push(o);
  });
  if (!meshes.length) return null;
  const skel = meshes[0].skeleton;
  const hi = skel.bones.indexOf(hips);
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hi], meshes[0].bindMatrix);
  const fromHips = new THREE.Matrix4().copy(toHips).invert();
  const p = new THREE.Vector3();
  const seen = new Set();
  let moved = 0;
  for (const mesh of meshes) {
    const geo = mesh.geometry;
    const pos = geo && geo.attributes && geo.attributes.position;
    if (!pos || seen.has(pos)) continue;
    seen.add(pos);
    let cache = _carveCache.get(pos);
    if (cache && mesh.userData._carveDirty) { _carveCache.delete(pos); cache = null; }
    if (!cache) {
      const idx = [], base = [];
      const yLow = GLUTE_REGION.yLow, yHigh = GLUTE_REGION.yHighFull;
      for (let i = 0; i < pos.count; i++) {
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        if (p.z > -0.005) continue;                       // her back only
        const side = 1 - smoothstep(0, CLEFT_WIDTH, Math.abs(p.x));
        if (side <= 1e-3) continue;
        /* strongest through the seat, gone by the small of her back and by
         * the fold, so it reads as a cleft and not as a groove up her spine */
        const up = 1 - smoothstep(yHigh - 0.01, yHigh + 0.05, p.y);
        const dn = smoothstep(yLow - 0.02, yLow + 0.06, p.y);
        const f = side * up * dn;
        if (f <= 1e-3) continue;
        idx.push(i, f);
        base.push(pos.getX(i), pos.getY(i), pos.getZ(i));
      }
      cache = { idx, base: new Float32Array(base) };
      _carveCache.set(pos, cache);
      mesh.userData._carveDirty = false;
    }
    for (let k = 0; k < cache.idx.length; k += 2) {
      const i = cache.idx[k], f = cache.idx[k + 1], off = (k / 2) * 3;
      p.set(cache.base[off], cache.base[off + 1], cache.base[off + 2])
        .applyMatrix4(toHips);
      p.z += f * d;                                       // +z is into her
      p.applyMatrix4(fromHips);
      pos.setXYZ(i, p.x, p.y, p.z);
      moved++;
    }
    pos.needsUpdate = true;
    geo.computeBoundingSphere?.();
  }
  return { carved: moved, depthMeters: d };
}


/* how dark the valley between them goes, 0..1 */
export const CLEFT_SHADOW_DEFAULT = 0.40;
let CLEFT_SHADOW = CLEFT_SHADOW_DEFAULT;
/* how wide the shadow spreads, in metres either side of centre. Wider than
 * the carve: the cut is the crease, the shadow is the valley the crease
 * sits in, and a valley has shoulders. */
let CLEFT_SHADOW_WIDTH = 0.042;

/**
 * BAKE THE VALLEY BETWEEN THEM.
 *
 * Her cleft was never shallow -- measured, 87 mm deep before anything was
 * carved. It read as a thin line because MToon shades with a hard toon ramp
 * and computes no ambient occlusion at all, so a valley of any depth returns
 * the same flat skin tone and only the outline pass ever drew it.
 *
 * Softening the ramp fixes it and changes her whole body and face with it.
 * So the darkening is painted into her SKIN instead, in uv space, over the
 * cleft alone: every triangle that carries cleft weight is rasterised into a
 * copy of her texture and multiplied down, strongest at the centre line and
 * fading out over CLEFT_SHADOW_WIDTH. Everywhere else she is untouched,
 * byte for byte.
 *
 * THEY ARE SEPARATE CHEEKS (Jasper, 2026-08-18). So the profile is not a
 * smudge down the middle: it is a valley floor with shoulders, held dark
 * across the narrow core and released with a curve either side, which is
 * what makes two forms read as two rather than one crease scratched into
 * one. The vertical extent follows the seat's own band, so it ends where
 * she ends and never runs on up her spine.
 */
export function bakeCleftShadow(vrm, strength) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  if (strength != null) CLEFT_SHADOW = Math.max(0, Math.min(0.85, Number(strength) || 0));
  const out = [];
  const done = new Set();
  vrm.scene.traverse((mesh) => {
    if (!mesh.isSkinnedMesh || !mesh.geometry?.index) return;
    const geo = mesh.geometry;
    const uv = geo.attributes.uv, pos = geo.attributes.position;
    if (!uv || !pos) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const base = mats.find((m) => m && !m.isOutline && !/Outline/i.test(m.name || ""));
    if (!base || !base.map || !base.map.image) return;
    if (!/Body/i.test(base.name || "")) return;      // her skin, not her face
    if (done.has(base)) return;
    done.add(base);
    const skel = mesh.skeleton;
    const hi = skel.bones.indexOf(hips);
    if (hi < 0) return;
    const toHips = new THREE.Matrix4()
      .multiplyMatrices(skel.boneInverses[hi], mesh.bindMatrix);

    /* the untouched original, kept so this is re-runnable at any strength */
    if (!base.userData._skinMap0) base.userData._skinMap0 = base.map;
    const src = base.userData._skinMap0;
    const img = src.image;
    const W = img.width, H = img.height;
    const cv = document.createElement("canvas");
    cv.width = W; cv.height = H;
    const ctx = cv.getContext("2d");
    ctx.drawImage(img, 0, 0);
    if (CLEFT_SHADOW <= 1e-3) {
      base.map = src;
      base.needsUpdate = true;
      out.push({ material: base.name, cleared: true });
      return;
    }

    /* per-vertex cleft weight, the same field the geometry is cut with */
    const p = new THREE.Vector3();
    const yLow = GLUTE_REGION.yLow, yHigh = GLUTE_REGION.yHighFull;
    const wOf = new Float32Array(pos.count);
    let touched = 0;
    for (let i = 0; i < pos.count; i++) {
      p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
      if (p.z > -0.005) continue;
      /* a floor with shoulders, not a spike: flat and dark across the core,
       * then released -- two cheeks, not one scratch */
      const t = Math.min(1, Math.abs(p.x) / CLEFT_SHADOW_WIDTH);
      const side = 1 - smoothstep(0.18, 1.0, t);
      if (side <= 1e-3) continue;
      const up = 1 - smoothstep(yHigh - 0.02, yHigh + 0.06, p.y);
      const dn = smoothstep(yLow - 0.03, yLow + 0.07, p.y);
      const f = side * up * dn;
      if (f <= 1e-3) continue;
      wOf[i] = f;
      touched++;
    }
    if (!touched) { out.push({ material: base.name, painted: 0 }); return; }

    /* RASTERISE IT MYSELF, INTO A MASK.
     *
     * The first version drew each triangle with canvas fills and multiply
     * compositing, and her cleft came out streaked: canvas antialiases every
     * edge, so texels along a shared edge get multiplied by BOTH triangles
     * and a dark seam appears down every one of them. A shadow made of seams
     * is not a shadow.
     *
     * So the coverage is accumulated as a MASK with max(), which cannot
     * double-count no matter how many triangles land on a texel, and the
     * skin is darkened once at the end. Dilated a little first, because uv
     * islands end on a texel boundary and a shadow that stops exactly at the
     * seam shows the seam. */
    const ix = geo.index;
    const mask = new Float32Array(W * H);
    const U = (i) => uv.getX(i) * W;
    const V = (i) => (1 - uv.getY(i)) * H;
    let painted = 0;
    for (let t = 0; t < ix.count; t += 3) {
      const a = ix.getX(t), b = ix.getX(t + 1), c = ix.getX(t + 2);
      const wa = wOf[a], wb = wOf[b], wc = wOf[c];
      if (wa <= 0 && wb <= 0 && wc <= 0) continue;
      const ax = U(a), ay = V(a), bx = U(b), by = V(b), cx = U(c), cy = V(c);
      if (Math.max(Math.abs(ax - bx), Math.abs(bx - cx), Math.abs(cx - ax)) > W * 0.5) continue;
      const minX = Math.max(0, Math.floor(Math.min(ax, bx, cx)) - 1);
      const maxX = Math.min(W - 1, Math.ceil(Math.max(ax, bx, cx)) + 1);
      const minY = Math.max(0, Math.floor(Math.min(ay, by, cy)) - 1);
      const maxY = Math.min(H - 1, Math.ceil(Math.max(ay, by, cy)) + 1);
      const den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
      if (Math.abs(den) < 1e-9) continue;
      for (let y = minY; y <= maxY; y++) {
        for (let x = minX; x <= maxX; x++) {
          const px = x + 0.5, py = y + 0.5;
          let l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / den;
          let l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den;
          let l3 = 1 - l1 - l2;
          if (l1 < -0.02 || l2 < -0.02 || l3 < -0.02) continue;
          l1 = Math.max(0, l1); l2 = Math.max(0, l2); l3 = Math.max(0, l3);
          const w = l1 * wa + l2 * wb + l3 * wc;
          const o = y * W + x;
          if (w > mask[o]) { mask[o] = w; painted++; }
        }
      }
    }
    /* only the corner of her texture the cleft actually lands in: blurring
     * a whole 2048 square for a patch this size cost 909 ms of her boot */
    let bx0 = W, bx1 = -1, by0 = H, by1 = -1;
    for (let y = 0; y < H; y++)
      for (let x = 0; x < W; x++)
        if (mask[y * W + x] > 0) {
          if (x < bx0) bx0 = x; if (x > bx1) bx1 = x;
          if (y < by0) by0 = y; if (y > by1) by1 = y;
        }
    if (bx1 < 0) { base.map = src; base.needsUpdate = true;
      out.push({ material: base.name, painted: 0 }); return; }
    const PAD = 12;
    bx0 = Math.max(0, bx0 - PAD); bx1 = Math.min(W - 1, bx1 + PAD);
    by0 = Math.max(0, by0 - PAD); by1 = Math.min(H - 1, by1 + PAD);

    /* grow it a couple of texels so island edges do not show */
    for (let pass = 0; pass < 2; pass++) {
      const cp = Float32Array.from(mask);
      for (let y = Math.max(1, by0); y <= Math.min(H - 2, by1); y++)
        for (let x = Math.max(1, bx0); x <= Math.min(W - 2, bx1); x++) {
          const o = y * W + x;
          if (cp[o] > 0) continue;
          const m = Math.max(cp[o - 1], cp[o + 1], cp[o - W], cp[o + W]);
          if (m > 0) mask[o] = m;
        }
    }
    /* and soften it, so the valley has no edge of its own */
    const R = 3;
    const tmp = new Float32Array(W * H);
    for (let y = by0; y <= by1; y++)
      for (let x = bx0; x <= bx1; x++) {
        let sum = 0, n = 0;
        for (let k = -R; k <= R; k++) {
          const xx = x + k;
          if (xx < 0 || xx >= W) continue;
          sum += mask[y * W + xx]; n++;
        }
        tmp[y * W + x] = n ? sum / n : 0;
      }
    for (let y = by0; y <= by1; y++)
      for (let x = bx0; x <= bx1; x++) {
        let sum = 0, n = 0;
        for (let k = -R; k <= R; k++) {
          const yy = y + k;
          if (yy < by0 || yy > by1) continue;
          sum += tmp[yy * W + x]; n++;
        }
        mask[y * W + x] = n ? sum / n : 0;
      }
    /* darken her skin once, in that corner only */
    const bw = bx1 - bx0 + 1, bh = by1 - by0 + 1;
    const id = ctx.getImageData(bx0, by0, bw, bh);
    const D = id.data;
    for (let y = 0; y < bh; y++)
      for (let x = 0; x < bw; x++) {
        const m = mask[(by0 + y) * W + (bx0 + x)];
        if (m <= 0.001) continue;
        const q = (y * bw + x) * 4;
        const k = 1 - CLEFT_SHADOW * m;
        D[q] = D[q] * k; D[q + 1] = D[q + 1] * k; D[q + 2] = D[q + 2] * k;
      }
    ctx.putImageData(id, bx0, by0);
    const drawn = painted;

    const tex = new THREE.CanvasTexture(cv);
    tex.flipY = false;                 /* already flipped when writing v */
    tex.wrapS = src.wrapS; tex.wrapT = src.wrapT;
    tex.magFilter = src.magFilter; tex.minFilter = src.minFilter;
    tex.anisotropy = src.anisotropy;
    if (src.colorSpace) tex.colorSpace = src.colorSpace;
    tex.needsUpdate = true;
    base.map = tex;
    base.needsUpdate = true;
    out.push({ material: base.name, vertsInCleft: touched, trianglesPainted: drawn,
               strength: CLEFT_SHADOW, texture: W + "x" + H });
  });
  return out.length ? out : null;
}

export function setCleftShadowWidth(w) {
  CLEFT_SHADOW_WIDTH = Math.max(0.005, Math.min(0.10, Number(w) || 0.042));
  return CLEFT_SHADOW_WIDTH;
}

export function installGluteBones(vrm) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  const existing = vrm.scene.getObjectByName("J_Sec_L_Glute");
  if (existing) {
    return { L: existing, R: vrm.scene.getObjectByName("J_Sec_R_Glute"),
             reweighted: 0, alreadyInstalled: true };
  }

  const meshes = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton && o.skeleton.bones.indexOf(hips) >= 0) meshes.push(o);
  });
  if (!meshes.length) return null;

  /* One entry per distinct Skeleton instance, and the index of the hips within
   * each. They must all agree on where the new bones land. */
  const skeletons = [];
  for (const mesh of meshes) {
    if (skeletons.some((s) => s.skel === mesh.skeleton)) continue;
    const hipsIdx = mesh.skeleton.bones.indexOf(hips);
    if (hipsIdx < 0) continue;
    skeletons.push({ skel: mesh.skeleton, hipsIdx, meshes: [] });
  }
  for (const mesh of meshes) {
    const g = skeletons.find((s) => s.skel === mesh.skeleton);
    if (g) g.meshes.push(mesh);
  }
  if (!skeletons.length) return null;
  const base = skeletons[0];
  if (skeletons.some((s) => s.skel.bones.length !== base.skel.bones.length)) {
    console.warn("[glutes] skeletons disagree on bone count; refusing to install");
    return null;
  }

  const skel = base.skel;
  const hipsIdx = base.hipsIdx;
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hipsIdx], meshes[0].bindMatrix);

  /* Pass 1: where does each cheek actually sit? Weighted by membership, so the
   * pivot lands in the meat of it and not at the centre of a box. */
  const acc = { L: { w: 0, n: 0, x: 0, y: 0, z: 0 }, R: { w: 0, n: 0, x: 0, y: 0, z: 0 } };
  const p = new THREE.Vector3();
  const geoms = [];
  const seen = new Set();
  for (const mesh of meshes) {
    const geo = mesh.geometry;
    const pos = geo?.attributes?.position;
    const sk = geo?.attributes?.skinIndex;
    const sw = geo?.attributes?.skinWeight;
    if (!pos || !sk || !sw || seen.has(sk)) continue;
    seen.add(sk);
    /* Only geometries that actually hold seat vertices get re-weighted; the
     * face and the hair are listed here purely because they share the joint
     * list. */
    let hasSeat = false;
    for (let i = 0; i < pos.count && !hasSeat; i++) {
      p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
      if (membership(p, GLUTE_REGION) > 0) hasSeat = true;
    }
    if (!hasSeat) continue;
    geoms.push({ pos, sk, sw, mesh: mesh.name });
    for (let i = 0; i < pos.count; i++) {
      p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
      const f = membership(p, GLUTE_REGION);
      if (f <= 0) continue;
      const s = p.x >= 0 ? acc.L : acc.R;
      s.w += f; s.n += 1; s.x += p.x * f; s.y += p.y * f; s.z += p.z * f;
    }
  }
  if (acc.L.w <= 0 || acc.R.w <= 0) return null;

  /* Weight actually carried by each bone index, so a donor is PROVEN inert
   * rather than assumed to be. */
  const carried = new Map();
  const counted = new Set();
  for (const mesh of meshes) {
    const sk = mesh.geometry && mesh.geometry.attributes.skinIndex;
    const sw = mesh.geometry && mesh.geometry.attributes.skinWeight;
    if (!sk || !sw || counted.has(sk)) continue;
    counted.add(sk);
    for (let i = 0; i < sk.count; i++) {
      for (let k = 0; k < 4; k++) {
        const w = sw.getComponent(i, k);
        if (w > 0) {
          const bi = sk.getComponent(i, k);
          carried.set(bi, (carried.get(bi) || 0) + w);
        }
      }
    }
  }
  /* ANY INERT LEAF WILL DO.
   *
   * The donors were hard-coded to the sleeve tips of one outfit, so the
   * day Jasper loaded a model with no clothes the seat silently did not
   * install at all -- no glute bones, no felt seat (measured 2026-08-17).
   * The requirement was never "a sleeve": it is a bone that carries no
   * flesh and ends its chain, so borrowing it moves nothing. Those are
   * searched for by PROPERTY now, with the old sleeve names merely tried
   * first. Bust bones are excluded by name because they are the one
   * secondary chain this body genuinely uses. */
  const takenDonors = new Set();
  const donorFor = (side) => {
    const preferred = ["J_Sec_" + side + "_LowerSleeve_end_01",
                       "J_Sec_" + side + "_TipSleeve_end_01"];
    const usable = (b, idx) => idx >= 0 && !takenDonors.has(idx)
      && !(carried.get(idx) > 0)                      // carries no flesh
      && !b.children.some((c) => c.isBone)            // ends its chain
      && !/Bust/i.test(b.name);
    for (const nm of preferred) {
      const b = vrm.scene.getObjectByName(nm);
      if (!b) continue;
      const idx = skel.bones.indexOf(b);
      if (usable(b, idx)) { takenDonors.add(idx); return { bone: b, index: idx }; }
    }
    for (let idx = 0; idx < skel.bones.length; idx++) {
      const b = skel.bones[idx];
      if (b && usable(b, idx)) { takenDonors.add(idx); return { bone: b, index: idx }; }
    }
    return null;
  };
  const dL = donorFor("L"), dR = donorFor("R");
  if (!dL || !dR) {
    console.warn("[glutes] no inert donor bone available; seat not installed");
    return null;
  }

  /* Off the spring solver first, or it keeps rotating a bone that is about to
   * carry flesh. They drive nothing today -- no vertex is weighted to them. */
  let unsprung = 0;
  const mgr = vrm.springBoneManager;
  if (mgr && mgr.joints) {
    const doomed = [];
    for (const j of mgr.joints) {
      if (j && (j.bone === dL.bone || j.bone === dR.bone)) doomed.push(j);
    }
    for (const j of doomed) {
      if (typeof mgr.joints.delete === "function") mgr.joints.delete(j);
      else if (Array.isArray(mgr.joints)) mgr.joints.splice(mgr.joints.indexOf(j), 1);
      unsprung += 1;
    }
  }

  const hipsBind = skel.boneInverses[hipsIdx].clone().invert();
  const bones = {}, index = {};
  for (const pair of [["L", dL], ["R", dR]]) {
    const side = pair[0], donor = pair[1];
    const a = acc[side];
    const bone = donor.bone;
    bone.name = "J_Sec_" + side + "_Glute";
    hips.add(bone);                                  // reparent, index unchanged
    bone.position.set(a.x / a.w, a.y / a.w, a.z / a.w);
    bone.quaternion.identity();
    bone.scale.set(1, 1, 1);
    bone.updateMatrixWorld(true);
    /* Rewritten to match the new rest pose, from the hips' BIND world rather
     * than the live one, so installing during any pose gives the same answer.
     * An array element write: no reallocation, no texture, no recompile. */
    const inv = hipsBind.clone().multiply(
      new THREE.Matrix4().makeTranslation(bone.position.x, bone.position.y, bone.position.z)
    ).invert();
    index[side] = donor.index;
    for (const g of skeletons) {
      if (g.skel.bones[donor.index] === bone) g.skel.boneInverses[donor.index] = inv.clone();
    }
    bones[side] = bone;
  }

  /* Pass 2: every seat vertex follows the glute bone by EXACTLY
   * membership x K of its total weight, taken proportionally from all its
   * existing influences. The first cut moved only the hips' share
   * (membership x hipsWeight), and authored hips weights vary 0.3..1.0
   * between neighbouring vertices -- so under a volume scale the surface
   * swelled unevenly and TORE (measured 2026-08-17: pale shards through
   * the shorts at 2.2x). A uniform fraction makes the displacement field
   * as smooth as the membership falloff itself. Vertices with all four
   * slots full have their weakest influence evicted rather than being
   * left behind as puckers. */
  let moved = 0, evicted = 0;
  const K = 0.85;
  for (const { pos, sk, sw } of geoms) {
    for (let i = 0; i < pos.count; i++) {
      p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
      const f = membership(p, GLUTE_REGION);
      if (f <= 0) continue;
      const give = Math.min(0.95, f * K);
      if (give <= 1e-5) continue;
      let freeSlot = -1, weakSlot = 0, weakW = 2;
      for (let k = 0; k < 4; k++) {
        const w = sw.getComponent(i, k);
        if (w <= 1e-6 && freeSlot < 0) freeSlot = k;
        if (w < weakW) { weakW = w; weakSlot = k; }
      }
      const slot = freeSlot >= 0 ? freeSlot : weakSlot;
      if (freeSlot < 0) evicted += 1;
      sw.setComponent(i, slot, 0);
      let tot = 0;
      for (let k = 0; k < 4; k++) tot += sw.getComponent(i, k);
      if (tot > 1e-6) {
        const m = (1 - give) / tot;
        for (let k = 0; k < 4; k++)
          sw.setComponent(i, k, sw.getComponent(i, k) * m);
      }
      sk.setComponent(i, slot, index[p.x >= 0 ? "L" : "R"]);
      sw.setComponent(i, slot, give);
      moved += 1;
    }
    sk.needsUpdate = true;
    sw.needsUpdate = true;
  }
  const noSlot = evicted;

  /* NOTHING IS REBUILT. The bone count never changed, so the bone matrices, the
   * bone texture and every compiled shader stay as they were -- which is the
   * entire point of borrowing rather than appending. The renderer recomputes
   * bone.matrixWorld x boneInverse each frame and picks all of this up. */

  return {
    L: bones.L, R: bones.R, index,
    reweighted: moved, skippedNoSlot: noSlot,
    boneCount: skel.bones.length,
    borrowedIndices: index,
    springJointsRemoved: unsprung,
    geometriesReweighted: geoms.map((g) => g.mesh),
    at: { L: bones.L.position.toArray().map((x) => +x.toFixed(4)),
          R: bones.R.position.toArray().map((x) => +x.toFixed(4)) },
  };
}
