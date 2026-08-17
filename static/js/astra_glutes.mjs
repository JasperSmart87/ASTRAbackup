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
export const GLUTE_VOLUME_DEFAULT = 1.0;  /* neutral bones; the sculpt leads */

export function setGluteVolume(vrm, volume) {
  /* Each seat vert follows the glute bone only by its MOVED weight
   * fraction (membership x hips share, ~0.4-0.6), so the rendered swell is
   * roughly half the nominal scale -- 1.5 nominal reads ~1.2 on skin. The
   * range runs high to compensate; the eye owns the number. */
  /* Ceiling 1.9: the shorts are low-poly, and past this the cloth tears no
   * matter how soft the gradients are. Reference-level volume beyond it is
   * a MESH job (a sculpt in Blender/VRoid), not a runtime one -- said
   * honestly rather than shredding her. */
  const s = Math.max(0.8, Math.min(1.9, Number(volume) || 1));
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
export const SEAT_DEPTH_DEFAULT = 0.04;
const _sculptCache = new WeakMap();

export function sculptSeat(vrm, depthMeters) {
  const hips = vrm?.scene?.getObjectByName("J_Bip_C_Hips");
  if (!hips) return null;
  const d = Math.max(0, Math.min(0.06, Number(depthMeters) || 0));
  const meshes = [];
  vrm.scene.traverse((o) => {
    if (o.isSkinnedMesh && o.skeleton && o.skeleton.bones.indexOf(hips) >= 0) meshes.push(o);
  });
  if (!meshes.length) return null;
  const skel = meshes[0].skeleton;
  const hipsIdx = skel.bones.indexOf(hips);
  const toHips = new THREE.Matrix4()
    .multiplyMatrices(skel.boneInverses[hipsIdx], meshes[0].bindMatrix);
  /* mesh units: world metres arrive via the scene scale in the matrices */
  const sceneScale = 0.74863;
  const dLocal = d / sceneScale;
  const p = new THREE.Vector3();
  const dir = new THREE.Vector3();
  const fromHipsRot = new THREE.Matrix3().setFromMatrix4(
    toHips.clone().invert());
  const seen = new Set();
  let moved = 0;
  for (const mesh of meshes) {
    const geo = mesh.geometry;
    const pos = geo?.attributes?.position;
    if (!pos || seen.has(pos)) continue;
    seen.add(pos);
    let cache = _sculptCache.get(pos);
    if (!cache) {
      /* First touch: remember the authored seat AND a COMMON displacement
       * direction per vertex -- radial from its cheek's centre, not the
       * vertex normal. Normals diverge where cloth meets skin (waistband,
       * hem), and displacing along them let the skin outrun the shorts and
       * poke through at 5 cm (measured). Radial-from-the-cheek moves the
       * skin and the cloth above it identically, so layering survives any
       * depth. Every later call rebuilds from this cache rather than
       * compounding. */
      const idx = [];
      for (let i = 0; i < pos.count; i++) {
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        const f = membership(p, GLUTE_REGION);
        if (f > 0) idx.push(i, f);
      }
      const n = idx.length / 2;
      const base = new Float32Array(n * 3);
      const dirs = new Float32Array(n * 3);
      /* cheek centres in hips-local, membership-weighted */
      const c = { L: { w: 0, x: 0, y: 0, z: 0 }, R: { w: 0, x: 0, y: 0, z: 0 } };
      for (let k = 0; k < idx.length; k += 2) {
        const i = idx[k], f = idx[k + 1];
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        const side = p.x >= 0 ? c.L : c.R;
        side.w += f; side.x += p.x * f; side.y += p.y * f; side.z += p.z * f;
      }
      for (const side of [c.L, c.R]) {
        if (side.w > 0) { side.x /= side.w; side.y /= side.w; side.z /= side.w; }
      }
      for (let k = 0; k < idx.length; k += 2) {
        const i = idx[k];
        const off = (k / 2) * 3;
        base[off] = pos.getX(i);
        base[off + 1] = pos.getY(i);
        base[off + 2] = pos.getZ(i);
        p.fromBufferAttribute(pos, i).applyMatrix4(toHips);
        const side = p.x >= 0 ? c.L : c.R;
        dir.set(p.x - side.x, p.y - side.y, p.z - side.z);
        if (dir.lengthSq() < 1e-8) dir.set(0, 0, -1);
        dir.normalize();
        /* The shape language, from Jasper's reference (2026-08-17):
         * - a seat swells back, out and DOWN -- never up. The raw radial
         *   direction gave upper verts an upward component and a point
         *   protruded at the top of the seat; clamped away.
         * - the two cheeks CROWD the anchored cleft strip: verts near the
         *   midline gain an inward push, so the forms converge and a
         *   natural centerline appears instead of two separate bulges. */
        dir.y = Math.min(dir.y, 0.12);
        /* The crowd toward the midline lives MID-CHEEK only, and gently:
         * at 0.45 strength reaching the hem it crushed the shorts' sparse
         * lower triangles into shreds (measured from the true rear at
         * 0.05). The centerline the reference shows is a mid-height
         * feature; the hem moves purely radially. */
        const inner = (1 - smoothstep(GLUTE_REGION.xFull, 0.12, Math.abs(p.x)))
          * (1 - smoothstep(0.10, 0.15, -p.y));
        dir.x += -Math.sign(p.x) * 0.25 * inner;
        dir.normalize().applyMatrix3(fromHipsRot).normalize();
        dirs[off] = dir.x; dirs[off + 1] = dir.y; dirs[off + 2] = dir.z;
      }
      cache = { idx, base, dirs };
      _sculptCache.set(pos, cache);
    }
    for (let k = 0; k < cache.idx.length; k += 2) {
      const i = cache.idx[k], f = cache.idx[k + 1];
      const off = (k / 2) * 3;
      pos.setXYZ(i,
        cache.base[off] + cache.dirs[off] * f * dLocal,
        cache.base[off + 1] + cache.dirs[off + 1] * f * dLocal,
        cache.base[off + 2] + cache.dirs[off + 2] * f * dLocal);
      moved += 1;
    }
    pos.needsUpdate = true;
    geo.computeBoundingSphere?.();
  }
  return { sculpted: moved, depthMeters: d };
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
 * Create J_Sec_L/R_Glute and move the seat's hip weight onto them.
 * Idempotent. Returns null rather than leaving a half-applied skeleton.
 */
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
  const donorFor = (side) => {
    const names = ["J_Sec_" + side + "_LowerSleeve_end_01",
                   "J_Sec_" + side + "_TipSleeve_end_01"];
    for (const nm of names) {
      const b = vrm.scene.getObjectByName(nm);
      if (!b) continue;
      const idx = skel.bones.indexOf(b);
      if (idx < 0) continue;
      if (carried.get(idx) > 0) continue;                  // carries flesh
      if (b.children.some((c) => c.isBone)) continue;      // not a leaf
      return { bone: b, index: idx };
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
