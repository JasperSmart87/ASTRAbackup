/**
 * astra_hair_strands.mjs — per-strand hair spring character.
 *
 * Ported from the grok workspace (`src/lib/vrm-hair-strands.ts`). The region
 * taxonomy and the multiplier values are theirs.
 *
 * WHY THIS DOES NOT COPY THEIR TABLE. The source ships an explicit map from
 * strand INDEX to profile — strand 1-4 are fringe, 8-12 are temple, 17-18 are
 * the long back locks — with the header "Probed Astra (config.vrm): 18 strands,
 * 73 joints". That is a fingerprint of exactly one hairstyle. Change the hair
 * in VRoid and every index means something different, so every strand silently
 * falls back to `default` and the whole module quietly stops doing anything.
 *
 * Regions are therefore MEASURED, from two things the rig actually knows:
 *
 *   how long the strand is   — segment count, which separates a 3-segment
 *                              fringe from a 6-segment back lock
 *   where its root sits      — forward or behind the head centre, and how far
 *                              down, which separates fringe from nape
 *
 * Same profiles, same feel, but it holds on any VRoid head.
 *
 * Astra's existing spring tuning (astra_vrm_springs.mjs) already applies a
 * depth-based smoothstep along each chain — firm roots, free outer third. This
 * sits on top of that: it says a fringe and a back lock should not share one
 * curve. A fringe has to keep its shape and stay off her face; a long lock
 * should swing.
 */

/** Region profiles. Values carried over from the source's per-strand table. */
import * as THREE from "three";
import {
  VRMSpringBoneCollider,
  VRMSpringBoneColliderShapeSphere,
} from "/static/js/vendor/three-vrm.module.min.js";

export const HAIR_REGIONS = {
  //                    stiff  drag  grav  hit   freeFrom tipDrop tipDrag
  fringe:     { stiffMul: 1.19, dragMul: 1.09, gravMul: 0.70, hitMul: 0.95, freeFrom: 0.71, tipDropExtra: -0.045, tipDragExtra: 0.02 },
  frontSide:  { stiffMul: 1.08, dragMul: 1.04, gravMul: 0.88, hitMul: 1.00, freeFrom: 0.60, tipDropExtra: -0.015, tipDragExtra: 0.01 },
  temple:     { stiffMul: 1.00, dragMul: 1.00, gravMul: 1.00, hitMul: 1.00, freeFrom: 0.55, tipDropExtra: 0.000, tipDragExtra: 0.00 },
  crownSide:  { stiffMul: 0.96, dragMul: 0.99, gravMul: 1.05, hitMul: 1.00, freeFrom: 0.52, tipDropExtra: 0.010, tipDragExtra: 0.00 },
  rearSide:   { stiffMul: 0.92, dragMul: 0.98, gravMul: 1.08, hitMul: 1.02, freeFrom: 0.48, tipDropExtra: 0.020, tipDragExtra: -0.01 },
  nape:       { stiffMul: 1.05, dragMul: 1.02, gravMul: 0.92, hitMul: 1.00, freeFrom: 0.62, tipDropExtra: -0.010, tipDragExtra: 0.01 },
  longBack:   { stiffMul: 0.86, dragMul: 0.96, gravMul: 1.14, hitMul: 1.05, freeFrom: 0.42, tipDropExtra: 0.035, tipDragExtra: -0.02 },
  default:    { stiffMul: 1.00, dragMul: 1.00, gravMul: 1.00, hitMul: 1.00, freeFrom: 0.55, tipDropExtra: 0.000, tipDragExtra: 0.00 },
};

/** Strand id out of a VRoid hair bone name: J_Sec_Hair{seg}_{strand}. */
export function strandIdOf(name) {
  const m = /Hair(\d+)_(\d+)/i.exec(String(name || ""));
  if (m) return m[2];
  const m2 = /Hair[_-]?(\d+)/i.exec(String(name || ""));
  return m2 ? m2[1] : null;
}

/** Segment index within the strand, 1-based, from the same naming. */
export function segmentOf(name) {
  const m = /Hair(\d+)_(\d+)/i.exec(String(name || ""));
  return m ? parseInt(m[1], 10) : 1;
}

/**
 * Classify a strand from its measured shape.
 *
 * @param segs  how many segments the strand has
 * @param dz    root position ahead of (+) or behind (-) the head centre
 * @param dy    root height relative to the head centre
 */
export function regionFor(segs, dz, dy) {
  const front = dz > 0.02;
  const back = dz < -0.03;
  if (segs <= 3) {
    if (front) return dy > -0.02 ? "fringe" : "frontSide";
    if (back) return "nape";
    return "frontSide";
  }
  // Six or more segments is a long lock by definition. Only call it a crown
  // side strand if its root is clearly FORWARD — a root sitting on the centre
  // line (measured dz -0.001 on strand 18) is still a back lock, and a strict
  // `back` test mis-filed it as crownSide.
  if (segs >= 6) return front ? "crownSide" : "longBack";
  if (segs === 2) return "nape";
  // 4-5 segments: sides, split front/back
  if (front) return "temple";
  return back ? "rearSide" : "crownSide";
}

/**
 * Group a VRM's hair spring joints into strands and classify each.
 *
 * @returns {{strands: Map<string,object>, count: number}}
 */
export function analyseHairStrands(vrm, headBone) {
  const out = { strands: new Map(), count: 0, joints: 0 };
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr) return out;
  const joints = mgr.joints ? Array.from(mgr.joints) : [];
  if (!joints.length) return out;

  // Measure strand roots in HEAD-LOCAL space, not world.
  //
  // Regions are decided by whether a root sits in front of or behind the head
  // and how high it is. In world axes both of those move the moment she turns
  // her head or the body is repositioned, so the same rig classified
  // differently depending on WHEN the pass ran — fringe 8 on the first frame
  // against fringe 3 two seconds later, with the front/back borderline strands
  // migrating. Head-local is invariant to all of it: the fringe is in front of
  // the head whichever way she is facing.
  if (vrm.scene) vrm.scene.updateMatrixWorld(true);
  let headInv = null;
  if (headBone) {
    headBone.updateWorldMatrix(true, false);
    headInv = headBone.matrixWorld.clone().invert();
  }

  for (const j of joints) {
    const bone = j.bone || j.node;
    const name = (bone && bone.name) || "";
    if (!/hair/i.test(name)) continue;
    const id = strandIdOf(name);
    if (!id) continue;
    out.joints++;
    let s = out.strands.get(id);
    if (!s) {
      s = { id, segs: 0, rootSeg: Infinity, dz: 0, dy: 0, joints: [] };
      out.strands.set(id, s);
      out.count++;
    }
    const seg = segmentOf(name);
    s.segs = Math.max(s.segs, seg);
    s.joints.push(j);
    if (seg < s.rootSeg && bone) {
      s.rootSeg = seg;
      bone.updateWorldMatrix(true, false);
      const m = bone.matrixWorld;
      if (headInv) {
        const e = m.clone().premultiply(headInv).elements;
        s.dz = e[14];
        s.dy = e[13];
      } else {
        const e = m.elements;
        s.dz = e[14];
        s.dy = e[13];
      }
    }
  }
  for (const s of out.strands.values()) {
    s.region = regionFor(s.segs, s.dz, s.dy);
    s.profile = HAIR_REGIONS[s.region] || HAIR_REGIONS.default;
  }
  return out;
}

/** Regions whose locks are long enough to lie on the body and on each other. */
const SELF_REGIONS = new Set(["longBack", "rearSide", "crownSide", "temple"]);

/**
 * Hair that does not pass through itself (2026-09-04).
 *
 * three-vrm springs collide with colliders and never with one another, so
 * the long locks went through each other whenever she turned. The engine
 * cannot be told to collide joints; it can be given colliders ON the joints.
 * Every joint of every long or side lock gets a small sphere, half-way along
 * its segment; one collider group per strand; and every OTHER such strand
 * is given that group. A lock is pushed by its neighbours and never by its
 * own spheres. The fringe is left out: fringe strands overlap by design.
 *
 * A collider parented to a spring bone is moved by the solver's own child
 * update after that joint steps, so a strand solved later in the frame sees
 * its neighbour where it is now, and one solved earlier sees it where it was
 * a frame ago. Idempotent.
 */
export function attachHairSelfColliders(vrm, headBone, radius = 0.024) {
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr) return { ok: false, strands: 0, colliders: 0 };
  for (const j of mgr.joints) {
    if (j.colliderGroups?.some((g) => String(g.name || "").startsWith("astra-hair-self-"))) {
      return { ok: true, strands: 0, colliders: 0, already: true };
    }
  }
  const info = analyseHairStrands(vrm, headBone);
  if (!info.count) return { ok: false, strands: 0, colliders: 0 };
  const sceneScale = vrm.scene?.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? 1 / sceneScale * 0.92 : 1;
  const groups = new Map();
  let colliders = 0;
  for (const s of info.strands.values()) {
    if (!SELF_REGIONS.has(s.region)) continue;
    const list = [];
    for (const j of s.joints) {
      const bone = j.bone || j.node;
      if (!bone) continue;
      const child = bone.children.find((c) => c && c.isBone);
      const off = child ? child.position.clone().multiplyScalar(0.5) : new THREE.Vector3();
      const c = new VRMSpringBoneCollider(
        new VRMSpringBoneColliderShapeSphere({ radius: radius * rMul, offset: off })
      );
      c.name = `astra-collider-hair-${s.id}`;
      bone.add(c);
      list.push(c);
      colliders++;
    }
    if (list.length) groups.set(s.id, { name: "astra-hair-self-" + s.id, colliders: list });
  }
  if (!groups.size) return { ok: false, strands: 0, colliders: 0 };
  for (const s of info.strands.values()) {
    if (!SELF_REGIONS.has(s.region)) continue;
    for (const j of s.joints) {
      if (!j.colliderGroups) j.colliderGroups = [];
      for (const [id, g] of groups) {
        if (id === s.id) continue;
        if (!j.colliderGroups.includes(g)) j.colliderGroups.push(g);
      }
    }
  }
  return { ok: true, strands: groups.size, colliders };
}

/**
 * Apply per-strand character on top of whatever the base spring tuning left.
 *
 * Multiplicative and idempotent: the joint's post-base values are captured once
 * into userData so re-running (a feel change, a model reload) composes from the
 * base rather than compounding on itself. Compounding is the obvious failure
 * here — call it three times and the fringe would be twice as stiff as
 * intended, which is invisible until someone changes spring feel twice.
 */
export function applyHairStrandProfiles(vrm, headBone) {
  const info = analyseHairStrands(vrm, headBone);
  if (!info.count) return { ok: false, strands: 0, joints: 0, regions: {} };

  const regions = {};
  for (const s of info.strands.values()) {
    regions[s.region] = (regions[s.region] || 0) + 1;
    const p = s.profile;
    for (const j of s.joints) {
      const st = j.settings || j;
      if (st.__hairBase === undefined) {
        st.__hairBase = {
          stiffness: st.stiffness,
          dragForce: st.dragForce,
          gravityPower: st.gravityPower,
          hitRadius: st.hitRadius,
        };
      }
      const b = st.__hairBase;
      if (typeof b.stiffness === "number") st.stiffness = b.stiffness * p.stiffMul;
      if (typeof b.dragForce === "number") st.dragForce = Math.min(1, b.dragForce * p.dragMul);
      if (typeof b.gravityPower === "number") st.gravityPower = b.gravityPower * p.gravMul;
      if (typeof b.hitRadius === "number") st.hitRadius = b.hitRadius * p.hitMul;
    }
  }
  return { ok: true, strands: info.count, joints: info.joints, regions };
}
