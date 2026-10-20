/* Cloth on skin.
 *
 * Her clothes are skinned meshes that share the body's geometry and follow
 * the same bones, which is why a bent elbow or a sat-down thigh used to come
 * straight through a sleeve or the skirt: nothing ever compared the cloth to
 * the skin. This pass does, every frame, after every bone has been written.
 *
 * Two instruments, because one is not enough:
 *
 *   A. THE SKIN ITSELF. The body's skin vertices are skinned to world with
 *      their normals and dropped into a grid; every cloth vertex (a vertex
 *      the tops or bottoms reference and the skin does not) is asked how far
 *      it sits outside the nearest skin that faces the same way, and is
 *      pushed out along that normal if it is closer than `gap` -- or, for a
 *      vertex the artist authored inside the body (the top's hem tucked under
 *      the skirt, 37 mm in at the hips), no deeper than it was authored.
 *      Exact, but it only reaches `reach` deep and only sees vertices.
 *
 *   B. THE LIMBS AS CAPSULES. A thigh comes through the middle of a skirt
 *      panel eight centimetres deep, where no skin is within reach of any
 *      skirt vertex and no vertex is inside the leg at all. So the arms and
 *      legs are also tapered capsules, radii measured from her own skin in
 *      the bind pose, and every cloth vertex, edge midpoint and triangle
 *      centroid is pushed out of them radially, the corners carrying a
 *      midpoint's push.
 *
 * Every world push is written back into the shared geometry through the
 * inverse of the vertex's own blended skin matrix, so it survives the skinning
 * that follows. The bust tissue pass (astra_soft_tissue.mjs) owns the
 * vertices around the breasts and rewrites them from bind on the frames it
 * runs; this pass restores them on the frames it does not.
 *
 * Jasper's rule: fabric on skin, and it never enters the skin.
 */
import * as THREE from "three";

export const CLOTH = {
  on: true,
  gap: 0.007,       // world m: fabric sits at least this far off the skin
  reach: 0.055,     // world m: a skin point further than this is not "the skin under this cloth"
  cell: 0.05,       // world m: grid cell for the skin cloud
  maxPush: 0.03,    // world m: a cloth vertex's own step off the skin (pass A)
  ringShare: 0.7,   // a pushed vertex takes its neighbours along at this share, so a push never tears the panel
  maxLift: 0.15,    // world m: how far a panel may be lifted to cover skin or keep its side (B, C)
  iters: 0,         // passes B and C (the per-frame surface fight): off. The skin under the clothes is not drawn (maskBody); only the openings are kept clear by pass A
  maskMargin: 0.05, // world m: skin this close to a garment opening (hem, waist, collar, cuff) stays drawn, so a swinging hem never shows a hole
  rayCell: 0.05,    // world m: grid cell for the garment triangles
  coverDepth: 0.20, // world m: garment this far above the skin, along its normal, is cover
  liftDepth: 0.10,  // world m: garment this far under the skin is the panel to lift (the far side faces away and is not accepted)
  capsules: false,  // the limb capsules tore the sleeves (2026-09-12); the skirt is spring bones with leg colliders instead
  capsuleGap: 0.009,
  capsulePct: 0.6,
  underskirt: false,
  cuffDeform: false, // ASTRA_CUFF_DEFORM: pass D, set by the vessel before setup // ASTRA_UNDERSKIRT_VISIBLE: set by the vessel before setup  // which percentile of her skin's radial distance a limb capsule takes (a limb is not round)
};
// the most a measured limb may claim; the skin pass covers the rest
const LIMB_CAP = { UpperLeg: 0.085, LowerLeg: 0.065, UpperArm: 0.055, LowerArm: 0.045 };

const LIMBS = [
  ["leftUpperLeg", "leftLowerLeg"], ["leftLowerLeg", "leftFoot"],
  ["rightUpperLeg", "rightLowerLeg"], ["rightLowerLeg", "rightFoot"],
  ["leftUpperArm", "leftLowerArm"], ["leftLowerArm", "leftHand"],
  ["rightUpperArm", "rightLowerArm"], ["rightLowerArm", "rightHand"],
];

const _p = new THREE.Vector3(), _n = new THREE.Vector3(), _q = new THREE.Vector3(), _a = new THREE.Vector3(), _b = new THREE.Vector3();
const _M = new THREE.Matrix4(), _A = new THREE.Matrix4(), _M3 = new THREE.Matrix3(), _I3 = new THREE.Matrix3();

function uniqueIndices(mesh) {
  const out = new Set();
  const idx = mesh.geometry.index;
  if (!idx) { for (let i = 0; i < mesh.geometry.attributes.position.count; i++) out.add(i); return out; }
  const a = idx.array;
  for (let i = 0; i < a.length; i++) out.add(a[i]);
  return out;
}

function cellKey(x, y, z, c) {
  return (Math.floor(x / c) * 73856093) ^ (Math.floor(y / c) * 19349663) ^ (Math.floor(z / c) * 83492791);
}

export function setupCloth(vrm) {
  const scene = vrm && vrm.scene;
  if (!scene) return null;
  const skinned = [];
  scene.traverse((o) => { if (o.isSkinnedMesh && o.geometry && o.geometry.getAttribute("skinIndex")) skinned.push(o); });
  const matNames = (m) => (Array.isArray(m.material) ? m.material : [m.material]).map((x) => (x && x.name) || "").join("|");
  const body = skinned.find((m) => /^Body/i.test(m.name || "") && /SKIN/i.test(matNames(m)));
  if (!body) return null;
  const cloths = skinned.filter((m) => m !== body && /CLOTH/i.test(matNames(m)) && m.geometry.attributes.position === body.geometry.attributes.position);
  if (!cloths.length) return null;
  const g = body.geometry;
  const pos = g.attributes.position, nrm = g.attributes.normal;
  const skinSet = uniqueIndices(body);
  const clothSet = new Set();
  for (const c of cloths) for (const i of uniqueIndices(c)) if (!skinSet.has(i)) clothSet.add(i);
  const skinIdx = Uint32Array.from(skinSet);
  const clothIdx = Uint32Array.from(clothSet);
  const n = pos.count;
  // cloth-only triangles and their unique edges, in slot numbers (k) not vertex ids
  const slot = new Int32Array(n).fill(-1);
  for (let k = 0; k < clothIdx.length; k++) slot[clothIdx[k]] = k;
  const tris = [], edgeSet = new Set(), edges = [];
  for (const c of cloths) {
    const a = c.geometry.index ? c.geometry.index.array : null;
    if (!a) continue;
    for (let f = 0; f + 2 < a.length; f += 3) {
      const ka = slot[a[f]], kb = slot[a[f + 1]], kc = slot[a[f + 2]];
      if (ka < 0 || kb < 0 || kc < 0) continue;
      tris.push(ka, kb, kc);
      for (const [u, w] of [[ka, kb], [kb, kc], [kc, ka]]) {
        const key = u < w ? u * 65536 + w : w * 65536 + u;
        if (!edgeSet.has(key)) { edgeSet.add(key); edges.push(u, w); }
      }
    }
  }
  // open edges (an edge of one triangle only) and each slot's neighbours
  const edgeCount = new Map();
  for (let f = 0; f < tris.length; f += 3) {
    const ka = tris[f], kb = tris[f + 1], kc = tris[f + 2];
    for (const [u, w] of [[ka, kb], [kb, kc], [kc, ka]]) {
      const key = u < w ? u * 65536 + w : w * 65536 + u;
      edgeCount.set(key, (edgeCount.get(key) || 0) + 1);
    }
  }
  const boundary = new Uint8Array(clothIdx.length);
  const nbrs = Array.from({ length: clothIdx.length }, () => []);
  for (let e = 0; e < edges.length; e += 2) {
    const u = edges[e], w = edges[e + 1];
    nbrs[u].push(w); nbrs[w].push(u);
    const key = u < w ? u * 65536 + w : w * 65536 + u;
    if (edgeCount.get(key) === 1) { boundary[u] = 1; boundary[w] = 1; }
  }
  /* An OPENING is the waist, the hem, the neckline or a cuff. A pleated
   * skirt is many open strips, so nearly every vertex of it is on the edge
   * of a triangle fan; those are seams, not openings. A boundary vertex
   * counts as an opening only within 3 cm of its garment's top or bottom,
   * or of the ends of the sleeves (the extremes in x at bind). */
  {
    const slotMesh = new Int8Array(clothIdx.length).fill(-1);
    cloths.forEach((c, mi) => { const a = c.geometry.index ? c.geometry.index.array : null; if (!a) return; for (let i = 0; i < a.length; i++) { const k = slot[a[i]]; if (k >= 0) slotMesh[k] = mi; } });
    const ext = cloths.map(() => ({ y0: 1e9, y1: -1e9, x0: 1e9, x1: -1e9 }));
    const bp = pos.array;
    for (let k = 0; k < clothIdx.length; k++) {
      const e = ext[slotMesh[k]]; if (!e) continue;
      const i = clothIdx[k], x = bp[i * 3], y = bp[i * 3 + 1];
      if (y < e.y0) e.y0 = y; if (y > e.y1) e.y1 = y; if (x < e.x0) e.x0 = x; if (x > e.x1) e.x1 = x;
    }
    for (let k = 0; k < clothIdx.length; k++) {
      if (!boundary[k]) continue;
      const e = ext[slotMesh[k]]; if (!e) continue;
      const i = clothIdx[k], x = bp[i * 3], y = bp[i * 3 + 1];
      const opening = (y < e.y0 + 0.03) || (y > e.y1 - 0.03) || (x < e.x0 + 0.03) || (x > e.x1 - 0.03);
      if (!opening) boundary[k] = 0;
    }
  }
  const state = {
    vrm, body, cloths, pos, nrm,
    boundary, nbrs,
    si: g.getAttribute("skinIndex").array, sw: g.getAttribute("skinWeight").array,
    bm: new Float32Array(body.skeleton.bones.length * 16),
    base: Float32Array.from(pos.array), baseN: Float32Array.from(nrm.array),
    skinIdx, clothIdx,
    skinP: new Float32Array(skinIdx.length * 3), skinN: new Float32Array(skinIdx.length * 3),
    grid: new Map(),
    minGap: new Float32Array(clothIdx.length),
    pushK: new Float32Array(clothIdx.length),
    tris: Uint32Array.from(tris), edges: Uint32Array.from(edges),
    cw: new Float32Array(clothIdx.length * 3), cn: new Float32Array(clothIdx.length * 3),
    cinv: new Float32Array(clothIdx.length * 9),
    capsules: [],
    pushed: 0, pushedCap: 0, pushedSkin: 0, pushedCross: 0, maxPush: 0, frames: 0, ms: 0,
    ownedBy: null, tissue: null, _tissueFrames: -1,
    // the authored relations (see authoredRelations)
    coverMask: new Uint8Array(skinIdx.length), inMask: new Uint8Array(clothIdx.length), nearMask: new Uint8Array(clothIdx.length),
    cgrid: new Map(),
    acc: new Float32Array(clothIdx.length), accN: new Float32Array(clothIdx.length * 3),
  };
  authoredClearance(state);
  measureLimbs(state);
  authoredRelations(state);
  /* ASTRA_UNDERSKIRT_VISIBLE (batch undershorts): the old mask still runs, then the undershorts are drawn
   * over every body triangle they cover (from the full authored index, so the hollow the mask left under
   * the skirt is filled), and those skin triangles stay undrawn. Done after the skin cloud is built, so the
   * skirt is still kept 7 mm off the skin underneath the shorts. */
  if (CLOTH.underskirt) {
    maskBody(state);     // the sweater and the rest keep exactly their old mask
    dropCovered(state);  // the pelvis the mask left hollow is drawn again, as the worn shorts
  } else maskBody(state);
  // lab probes: the same rays the pass uses
  state.ray = (m, ox, oy, oz, dx, dy, dz, maxT) => rayHit(state, m, ox, oy, oz, dx, dy, dz, maxT, dx, dy, dz);
  state.rayOuter = (m, ox, oy, oz, dx, dy, dz, maxT, fx, fy, fz) => rayHitOuter(state, m, ox, oy, oz, dx, dy, dz, maxT, fx, fy, fz);
  state.outer = (m, f) => isOuterTri(state, m, f);
  state.exit = (ox, oy, oz, dx, dy, dz, maxT) => exitDepth(state, ox, oy, oz, dx, dy, dz, maxT);
  state.step = (dt) => stepCloth(state, dt || 1 / 60);   // re-run the pass on the same skeleton
  return state;
}

/* What the artist gave each cloth vertex in the bind pose: its signed
 * clearance from the nearest facing skin. */
function authoredClearance(S) {
  const c = CLOTH.cell, base = S.base, bn = S.baseN;
  const grid = new Map();
  for (let k = 0; k < S.skinIdx.length; k++) {
    const i = S.skinIdx[k];
    const key = cellKey(base[i * 3], base[i * 3 + 1], base[i * 3 + 2], c);
    let list = grid.get(key);
    if (!list) { list = []; grid.set(key, list); }
    list.push(i);
  }
  const reach2 = CLOTH.reach * CLOTH.reach;
  for (let k = 0; k < S.clothIdx.length; k++) {
    const i = S.clothIdx[k];
    const px = base[i * 3], py = base[i * 3 + 1], pz = base[i * 3 + 2];
    const nx = bn[i * 3], ny = bn[i * 3 + 1], nz = bn[i * 3 + 2];
    let b0 = -1, d0 = reach2;
    const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const list = grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (let m = 0; m < list.length; m++) {
        const j = list[m];
        if (bn[j * 3] * nx + bn[j * 3 + 1] * ny + bn[j * 3 + 2] * nz < 0.2) continue;
        const ex = base[j * 3] - px, ey = base[j * 3 + 1] - py, ez = base[j * 3 + 2] - pz;
        const d = ex * ex + ey * ey + ez * ez;
        if (d < d0) { b0 = j; d0 = d; }
      }
    }
    if (b0 < 0) { S.minGap[k] = CLOTH.gap; continue; }
    const dist = (px - base[b0 * 3]) * bn[b0 * 3] + (py - base[b0 * 3 + 1]) * bn[b0 * 3 + 1] + (pz - base[b0 * 3 + 2]) * bn[b0 * 3 + 2];
    S.minGap[k] = Math.min(CLOTH.gap, dist);
  }
}

/* THE ARTIST'S LAYERING, read once from the bind pose, by RAY PARITY.
 * A garment is a shell; a point is inside it when a ray from the point
 * along +X crosses the shell an odd number of times. Nearest-point planes
 * lied here (a torso point beside a sleeve read as "outside" the sleeve's
 * plane while it sat under the top); parity does not care which surface
 * is nearest. Openings (neck, hem, cuffs) are roughly horizontal, so a
 * horizontal ray almost never escapes through one.
 *  coverMask[skin k]  = bits of the garments this skin point is inside at bind
 *  inMask[cloth k]    = bits of the OTHER garments this cloth point is inside at bind
 *  nearMask[cloth k]  = bits of the other garments within reach at bind (so a
 *                       sleeve cuff that later enters the skirt can be caught) */
function garmentShell(S, m, X) {
  // triangles of garment m in the coordinates X (base or world), bucketed on (y, z)
  const sm = _slotMeshes(S);
  const T3 = S.tris, cell = 0.04, buckets = new Map(), tris = [];
  for (let f = 0; f < T3.length; f += 3) {
    if (sm[T3[f]] !== m) continue;
    const ia = T3[f], ib = T3[f + 1], ic = T3[f + 2];
    const t = [[X[ia * 3], X[ia * 3 + 1], X[ia * 3 + 2]], [X[ib * 3], X[ib * 3 + 1], X[ib * 3 + 2]], [X[ic * 3], X[ic * 3 + 1], X[ic * 3 + 2]]];
    const ti = tris.push(t) - 1;
    const y0 = Math.min(t[0][1], t[1][1], t[2][1]), y1 = Math.max(t[0][1], t[1][1], t[2][1]);
    const z0 = Math.min(t[0][2], t[1][2], t[2][2]), z1 = Math.max(t[0][2], t[1][2], t[2][2]);
    for (let y = Math.floor(y0 / cell); y <= Math.floor(y1 / cell); y++) for (let z = Math.floor(z0 / cell); z <= Math.floor(z1 / cell); z++) {
      const k = (y * 73856093) ^ (z * 19349663); let l = buckets.get(k); if (!l) { l = []; buckets.set(k, l); } l.push(ti);
    }
  }
  return {
    inside(x, y, z) {
      const list = buckets.get((Math.floor(y / cell) * 73856093) ^ (Math.floor(z / cell) * 19349663));
      if (!list) return false;
      let n = 0;
      for (const ti of list) {
        const [a, b, c] = tris[ti];
        const d = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]);
        if (Math.abs(d) < 1e-12) continue;
        const u = ((y - a[1]) * (c[2] - a[2]) - (z - a[2]) * (c[1] - a[1])) / d;
        const v = ((b[1] - a[1]) * (z - a[2]) - (b[2] - a[2]) * (y - a[1])) / d;
        if (u < 0 || v < 0 || u + v > 1) continue;
        if (a[0] + u * (b[0] - a[0]) + v * (c[0] - a[0]) > x) n++;
      }
      return (n & 1) === 1;
    },
  };
}
/* THE BODY MASK. What games do: the skin under a garment is not drawn, so
 * it cannot show through in any pose. A body triangle is dropped when all
 * three of its vertices were inside a garment at bind AND each is at least
 * `maskMargin` from every opening of that garment (its hem, waist, collar,
 * cuffs), so the strip of skin a hem can swing over stays drawn and pass A
 * keeps the fabric off it. The index is rebuilt, groups kept in order;
 * `S.hidden[k]` marks the skin slots no longer drawn. */
/* The undershorts as worn (batch undershorts). The VRM carries an "Astra_Undershorts" layer and the
 * list of body vertices it covers. At runtime the glute pass has already split and re-weighted her seat
 * skin, so a separate copy would lag it; instead the shorts are drawn ON her live skin: a skinned mesh
 * that shares the body's position, normal, skin index and weight attributes, indexed with every body
 * triangle whose corners are all covered (a split midpoint is covered when both its parents are). Those
 * triangles are then not drawn as skin, so no skin can show through the shorts in any pose or sculpt. */
function refreshShorts(S) {
  const g = S.body.geometry, bp = g.attributes.position.array, bn = g.attributes.normal.array;
  const P = S.shortsWorn.geometry.attributes.position.array, Nr = S.shortsWorn.geometry.attributes.normal.array;
  const lift = S.shortsLift || 0.004, nV = Math.min(bp.length, P.length) / 3;
  for (let i = 0; i < nV; i++) {
    const nx = bn[i * 3], ny = bn[i * 3 + 1], nz = bn[i * 3 + 2];
    const nl = Math.hypot(nx, ny, nz) || 1;
    P[i * 3] = bp[i * 3] + nx / nl * lift; P[i * 3 + 1] = bp[i * 3 + 1] + ny / nl * lift; P[i * 3 + 2] = bp[i * 3 + 2] + nz / nl * lift;
    Nr[i * 3] = nx / nl; Nr[i * 3 + 1] = ny / nl; Nr[i * 3 + 2] = nz / nl;
  }
  S.shortsWorn.geometry.attributes.position.needsUpdate = true;
  S.shortsWorn.geometry.attributes.normal.needsUpdate = true;
}
function dropCovered(S) {
  let src = null;
  S.vrm.scene.traverse((o) => { if (o.isMesh && o.geometry && o.geometry.userData && o.geometry.userData.astraUndershorts) src = o; });
  S.shortsDropped = 0;
  if (!src) return;
  const list = src.geometry.userData.coveredBodyVerts || [];
  const g = S.body.geometry, n = g.attributes.position.count;
  const cov = new Uint8Array(n);
  for (const v of list) if (v < n) cov[v] = 1;
  const N0 = S.body.userData._seatOrigCount, par = S.body.userData._seatParents;
  if (N0 && par) for (let k = 0; k * 2 + 1 < par.length; k++) { const v = N0 + k; if (v < n) cov[v] = cov[par[k * 2]] && cov[par[k * 2 + 1]] ? 1 : 0; }
  const cur = g.index.array, keep = [], worn = [];
  const full = S.bodyIndexFull || cur;
  for (let f = 0; f + 2 < full.length; f += 3) {
    const a = full[f], b = full[f + 1], d = full[f + 2];
    if (cov[a] && cov[b] && cov[d]) worn.push(a, b, d);
  }
  const ranges = g.groups.length ? g.groups.map((r) => ({ start: r.start, count: r.count, materialIndex: r.materialIndex })) : [{ start: 0, count: cur.length, materialIndex: 0 }];
  const groups = [];
  for (const r of ranges) {
    const start = keep.length;
    for (let f = r.start; f + 2 < r.start + r.count; f += 3) {
      const a = cur[f], b = cur[f + 1], c = cur[f + 2];
      if (cov[a] && cov[b] && cov[c]) { S.shortsDropped++; continue; }
      keep.push(a, b, c);
    }
    groups.push({ start, count: keep.length - start, materialIndex: r.materialIndex });
  }
  if (!worn.length) return;
  g.setIndex(new THREE.BufferAttribute(cur.constructor.from(keep), 1));
  if (g.groups.length) { g.clearGroups(); for (const r of groups) g.addGroup(r.start, r.count, r.materialIndex); }
  const sg = new THREE.BufferGeometry();
  const lift = 0.004;
  const bp = g.attributes.position.array, bn = g.attributes.normal.array, nV = g.attributes.position.count;
  const P = new Float32Array(nV * 3), Nr = new Float32Array(nV * 3);
  for (let i = 0; i < nV; i++) {
    const nx = bn[i * 3], ny = bn[i * 3 + 1], nz = bn[i * 3 + 2];
    const nl = Math.hypot(nx, ny, nz) || 1;
    P[i * 3] = bp[i * 3] + nx / nl * lift; P[i * 3 + 1] = bp[i * 3 + 1] + ny / nl * lift; P[i * 3 + 2] = bp[i * 3 + 2] + nz / nl * lift;
    Nr[i * 3] = nx / nl; Nr[i * 3 + 1] = ny / nl; Nr[i * 3 + 2] = nz / nl;
  }
  sg.setAttribute("position", new THREE.BufferAttribute(P, 3));
  sg.setAttribute("normal", new THREE.BufferAttribute(Nr, 3));
  for (const k of ["uv", "skinIndex", "skinWeight"]) if (g.attributes[k]) sg.setAttribute(k, g.attributes[k]);
  sg.setIndex(new THREE.BufferAttribute(Uint32Array.from(worn), 1));
  sg.boundingSphere = g.boundingSphere; sg.boundingBox = g.boundingBox;
  sg.userData.astraUndershortsWorn = 1;
  const mat = Array.isArray(src.material) ? src.material[0] : src.material;
  if (mat) { mat.depthWrite = true; mat.polygonOffset = true; mat.polygonOffsetFactor = -1; mat.polygonOffsetUnits = -1; } // draw above the skin it covers
  const worn3 = new THREE.SkinnedMesh(sg, mat);
  worn3.name = "Astra_Undershorts_worn"; worn3.frustumCulled = false; worn3.renderOrder = 1;
  worn3.bind(S.body.skeleton, S.body.bindMatrix);
  S.body.parent.add(worn3); worn3.position.copy(S.body.position); worn3.quaternion.copy(S.body.quaternion); worn3.scale.copy(S.body.scale);
  src.visible = false;
  S.shortsWorn = worn3; S.shortsWornTris = worn.length / 3; S.shortsLift = lift;
  S.shortsBase = Float32Array.from(bp); S.shortsBaseN = Float32Array.from(bn);
}

function maskBody(S) {
  const g = S.body.geometry, idx = g.index; if (!idx) return;
  const base = S.base, sm = _slotMeshes(S);
  // opening vertices per garment, in bind space
  const open = S.cloths.map(() => []);
  for (let k = 0; k < S.clothIdx.length; k++) if (S.boundary[k] && sm[k] >= 0) { const i = S.clothIdx[k]; open[sm[k]].push(base[i * 3], base[i * 3 + 1], base[i * 3 + 2]); }
  const m2 = CLOTH.maskMargin * CLOTH.maskMargin;
  const slotOf = new Int32Array(S.pos.count).fill(-1);
  for (let k = 0; k < S.skinIdx.length; k++) slotOf[S.skinIdx[k]] = k;
  const hidden = new Uint8Array(S.skinIdx.length);
  for (let k = 0; k < S.skinIdx.length; k++) {
    const bits = S.coverMask[k]; if (!bits) continue;
    const i = S.skinIdx[k], x = base[i * 3], y = base[i * 3 + 1], z = base[i * 3 + 2];
    let ok = false;
    for (let m = 0; m < S.cloths.length && !ok; m++) {
      if (!(bits & (1 << m))) continue;
      const o = open[m]; let near = false;
      for (let q = 0; q < o.length && !near; q += 3) { const ex = o[q] - x, ey = o[q + 1] - y, ez = o[q + 2] - z; if (ex * ex + ey * ey + ez * ez < m2) near = true; }
      if (!near) ok = true;
    }
    hidden[k] = ok ? 1 : 0;
  }
  S.hidden = hidden;
  S.bodyIndexFull = idx.array.slice();
  const src = idx.array, keep = [], groups = [];
  const drop = (a, b, c) => { const ka = slotOf[a], kb = slotOf[b], kc = slotOf[c]; return ka >= 0 && kb >= 0 && kc >= 0 && hidden[ka] && hidden[kb] && hidden[kc]; };
  const ranges = g.groups.length ? g.groups.map((r) => ({ start: r.start, count: r.count, materialIndex: r.materialIndex })) : [{ start: 0, count: src.length, materialIndex: 0 }];
  let dropped = 0;
  for (const r of ranges) {
    const start = keep.length;
    for (let f = r.start; f + 2 < r.start + r.count; f += 3) {
      if (drop(src[f], src[f + 1], src[f + 2])) { dropped++; continue; }
      keep.push(src[f], src[f + 1], src[f + 2]);
    }
    groups.push({ start, count: keep.length - start, materialIndex: r.materialIndex });
  }
  const Arr = src.constructor;
  g.setIndex(new THREE.BufferAttribute(Arr.from(keep), 1));
  if (g.groups.length) { g.clearGroups(); for (const r of groups) g.addGroup(r.start, r.count, r.materialIndex); }
  S.maskedTris = dropped;
  S.hiddenCount = hidden.reduce((a, b) => a + b, 0);
}
function authoredRelations(S) {
  const sm = _slotMeshes(S);
  const base = S.base, c = CLOTH.cell, reach2 = CLOTH.reach * CLOTH.reach;
  // cloth positions in bind space, by slot, for the shells and the reach test
  const X = new Float32Array(S.clothIdx.length * 3);
  for (let k = 0; k < S.clothIdx.length; k++) { const i = S.clothIdx[k]; X[k * 3] = base[i * 3]; X[k * 3 + 1] = base[i * 3 + 1]; X[k * 3 + 2] = base[i * 3 + 2]; }
  const shells = S.cloths.map((_, m) => garmentShell(S, m, X));
  const grid = new Map();
  for (let k = 0; k < S.clothIdx.length; k++) {
    const key = cellKey(X[k * 3], X[k * 3 + 1], X[k * 3 + 2], c);
    let list = grid.get(key); if (!list) { list = []; grid.set(key, list); } list.push(k);
  }
  const nearMeshes = (px, py, pz) => {
    let bits = 0;
    const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const list = grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (const k of list) {
        const ex = X[k * 3] - px, ey = X[k * 3 + 1] - py, ez = X[k * 3 + 2] - pz;
        if (ex * ex + ey * ey + ez * ez < reach2) bits |= 1 << sm[k];
      }
    }
    return bits;
  };
  let covered = 0, crossed = 0;
  for (let k = 0; k < S.skinIdx.length; k++) {
    const i = S.skinIdx[k];
    let bits = 0;
    for (let m = 0; m < shells.length; m++) if (shells[m].inside(base[i * 3], base[i * 3 + 1], base[i * 3 + 2])) bits |= 1 << m;
    S.coverMask[k] = bits; if (bits) covered++;
  }
  for (let k = 0; k < S.clothIdx.length; k++) {
    let bits = 0;
    for (let m = 0; m < shells.length; m++) { if (m === sm[k]) continue; if (shells[m].inside(X[k * 3], X[k * 3 + 1], X[k * 3 + 2])) bits |= 1 << m; }
    S.inMask[k] = bits;
    S.nearMask[k] = nearMeshes(X[k * 3], X[k * 3 + 1], X[k * 3 + 2]) & ~(1 << sm[k]);
    if (bits || S.nearMask[k]) crossed++;
  }
  S.coveredCount = covered; S.crossedCount = crossed;
}


/* The limbs as tapered capsules, radii read off her own skin in the bind
 * pose: skin vertices are assigned to the nearest limb segment, and each
 * end of a segment takes a high percentile of its share's radial distance.
 * A percentile, not the max, so a knee or an elbow bulge does not fatten
 * the whole limb; the skin pass covers what the capsule leaves. */
function measureLimbs(S) {
  const h = S.vrm.humanoid;
  const sk = S.body.skeleton;
  const bindPos = (name) => {
    const node = h && h.getRawBoneNode ? h.getRawBoneNode(name) : null;
    if (!node) return null;
    const b = sk.bones.indexOf(node);
    if (b < 0) return null;
    // the bind-pose world position of a bone is the inverse of its inverse bind matrix
    _M.copy(sk.boneInverses[b]).invert();
    return new THREE.Vector3().setFromMatrixPosition(_M).applyMatrix4(S.body.bindMatrix);
  };
  const segs = [];
  for (const [a, b] of LIMBS) {
    const pa = bindPos(a), pb = bindPos(b);
    if (!pa || !pb) continue;
    const node0 = h.getRawBoneNode(a), node1 = h.getRawBoneNode(b);
    const kind = /UpperLeg|LowerLeg|UpperArm|LowerArm/.exec(a) ? /UpperLeg|LowerLeg|UpperArm|LowerArm/.exec(a)[0] : null;
    segs.push({ a: node0, b: node1, pa, pb, r0: 0.05, r1: 0.04, near: [[], []], cap: LIMB_CAP[kind] || 0.06, hipFade: /UpperLeg|UpperArm/.test(a) });
  }
  const base = S.base;
  for (let k = 0; k < S.skinIdx.length; k++) {
    const i = S.skinIdx[k];
    _p.fromArray(base, i * 3);
    let best = null, bd = 0.2, bt = 0, bdist = 0;
    for (const s of segs) {
      _a.subVectors(s.pb, s.pa);
      const L2 = _a.lengthSq(); if (L2 < 1e-8) continue;
      let t = _b.subVectors(_p, s.pa).dot(_a) / L2;
      if (t < 0.3 || t > 0.9) continue;   // mid-limb only: the pelvis and the joints belong to no segment
      _q.copy(s.pa).addScaledVector(_a, t);
      const d = _p.distanceTo(_q);
      if (d < bd) { bd = d; best = s; bt = t; bdist = d; }
    }
    if (best) best.near[bt < 0.5 ? 0 : 1].push(bdist);
  }
  for (const s of segs) {
    const pick = (arr, fb) => { if (arr.length < 8) return fb; arr.sort((x, y) => x - y); return arr[Math.floor(arr.length * CLOTH.capsulePct)]; };
    s.r0 = Math.min(s.cap, pick(s.near[0], s.r0)); s.r1 = Math.min(s.cap, pick(s.near[1], s.r1));
    delete s.near;
  }
  S.capsules = segs;
}

/* Once per frame: every bone's full geometry->world matrix, so a vertex's
 * blended matrix is a weighted sum and nothing else. */
function boneMatricesThisFrame(S) {
  const sk = S.body.skeleton, BM = sk.boneMatrices, out = S.bm;
  _A.multiplyMatrices(S.body.matrixWorld, S.body.bindMatrixInverse);
  for (let b = 0; b < sk.bones.length; b++) {
    _M.fromArray(BM, b * 16).multiply(S.body.bindMatrix).premultiply(_A);
    out.set(_M.elements, b * 16);
  }
}
function boneMatrixInto(S, i) {
  const e = _M.elements, BM = S.bm, si = S.si, sw = S.sw;
  for (let q = 0; q < 16; q++) e[q] = 0;
  const i4 = i * 4;
  for (let c = 0; c < 4; c++) {
    const w = sw[i4 + c];
    if (!w) continue;
    const o = si[i4 + c] * 16;
    for (let q = 0; q < 16; q++) e[q] += BM[o + q] * w;
  }
}
function skinVertex(S, i, outP, outN) {
  boneMatrixInto(S, i);
  outP.fromArray(S.pos.array, i * 3).applyMatrix4(_M);
  outN.fromArray(S.baseN, i * 3).transformDirection(_M);
}

/* Garment triangles in a coarse grid, rebuilt each frame from CW, and a
 * segment test against them. `rayHit(m, o, d, maxT)` returns the nearest
 * hit distance along d for garment m within maxT, or -1. Cells are walked
 * along the ray one cell at a time; triangles are stamped so each is tested
 * once per ray. */
function buildTriGrid(S) {
  const CW = S.cw, T3 = S.tris, sm = _slotMeshes(S);
  const c = CLOTH.rayCell, grid = S.triGrid || (S.triGrid = new Map());
  grid.clear();
  for (let f = 0; f < T3.length; f += 3) {
    const a = T3[f], b = T3[f + 1], d = T3[f + 2];
    const x0 = Math.min(CW[a * 3], CW[b * 3], CW[d * 3]), x1 = Math.max(CW[a * 3], CW[b * 3], CW[d * 3]);
    const y0 = Math.min(CW[a * 3 + 1], CW[b * 3 + 1], CW[d * 3 + 1]), y1 = Math.max(CW[a * 3 + 1], CW[b * 3 + 1], CW[d * 3 + 1]);
    const z0 = Math.min(CW[a * 3 + 2], CW[b * 3 + 2], CW[d * 3 + 2]), z1 = Math.max(CW[a * 3 + 2], CW[b * 3 + 2], CW[d * 3 + 2]);
    for (let x = Math.floor(x0 / c); x <= Math.floor(x1 / c); x++)
      for (let y = Math.floor(y0 / c); y <= Math.floor(y1 / c); y++)
        for (let z = Math.floor(z0 / c); z <= Math.floor(z1 / c); z++) {
          const k = (x * 73856093) ^ (y * 19349663) ^ (z * 83492791);
          let l = grid.get(k); if (!l) { l = []; grid.set(k, l); } l.push(f);
        }
  }
  if (!S.triStamp || S.triStamp.length < T3.length / 3) S.triStamp = new Uint32Array(T3.length / 3);
  S.stamp = (S.stamp || 0);
  // outer-ness of a triangle holds for this grid; remembered per build
  if (!S.outerStamp) { S.outerStamp = new Uint32Array(T3.length / 3); S.outerVal = new Uint8Array(T3.length / 3); }
  S.gridStamp = (S.gridStamp || 0) + 1;
}
/* `fx,fy,fz` is the skin's normal: only a panel facing the same way counts,
 * so the far side of a garment tube, met from inside, is never "cover" and
 * never "the panel under the skin". Every triangle is registered in every
 * cell its box covers, so one cell per half-step is enough. */
function rayHit(S, m, ox, oy, oz, dx, dy, dz, maxT, fx, fy, fz) {
  const CW = S.cw, T3 = S.tris, sm = _slotMeshes(S), grid = S.triGrid, c = CLOTH.rayCell;
  const stamp = ++S.stamp, st = S.triStamp;
  let best = -1;
  const step = c * 0.5, steps = Math.ceil(maxT / step) + 1;
  let lastKey = null;
  for (let i = 0; i <= steps; i++) {
    const t = Math.min(maxT, i * step);
    const px = ox + dx * t, py = oy + dy * t, pz = oz + dz * t;
    const key = (Math.floor(px / c) * 73856093) ^ (Math.floor(py / c) * 19349663) ^ (Math.floor(pz / c) * 83492791);
    if (key === lastKey) continue;
    lastKey = key;
    const list = grid.get(key);
    if (list) {
      for (const f of list) {
        const fi = f / 3;
        if (st[fi] === stamp) continue; st[fi] = stamp;
        if (sm[T3[f]] !== m) continue;
        const a = T3[f], b = T3[f + 1], d = T3[f + 2];
        // Moller-Trumbore
        const e1x = CW[b * 3] - CW[a * 3], e1y = CW[b * 3 + 1] - CW[a * 3 + 1], e1z = CW[b * 3 + 2] - CW[a * 3 + 2];
        const e2x = CW[d * 3] - CW[a * 3], e2y = CW[d * 3 + 1] - CW[a * 3 + 1], e2z = CW[d * 3 + 2] - CW[a * 3 + 2];
        // the panel's own facing, from its winding
        const Nx = e1y * e2z - e1z * e2y, Ny = e1z * e2x - e1x * e2z, Nz = e1x * e2y - e1y * e2x;
        if (Nx * fx + Ny * fy + Nz * fz <= 0) continue;
        const hx = dy * e2z - dz * e2y, hy = dz * e2x - dx * e2z, hz = dx * e2y - dy * e2x;
        const det = e1x * hx + e1y * hy + e1z * hz;
        if (Math.abs(det) < 1e-12) continue;
        const inv = 1 / det;
        const sx = ox - CW[a * 3], sy = oy - CW[a * 3 + 1], sz = oz - CW[a * 3 + 2];
        const u = (sx * hx + sy * hy + sz * hz) * inv; if (u < 0 || u > 1) continue;
        const qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x;
        const v = (dx * qx + dy * qy + dz * qz) * inv; if (v < 0 || u + v > 1) continue;
        const tt = (e2x * qx + e2y * qy + e2z * qz) * inv;
        if (tt >= 0 && tt <= maxT && (best < 0 || tt < best)) { best = tt; S.hitTri = f; }
      }
    }
    if (best >= 0 && best <= t) break;
  }
  return best;
}
/* Is triangle f the garment's OUTER surface here? From just above its
 * centroid, a ray along its own normal must meet no more of the same
 * garment within 3 cm. A pleat fold the artist buried inside the thigh, or
 * the hem tucked under the skirt, has the garment above it and is not. */
/* The nearest OUTER hit along a ray: buried folds are stepped past. */
function rayHitOuter(S, m, ox, oy, oz, dx, dy, dz, maxT, fx, fy, fz) {
  let from = 0;
  for (let tries = 0; tries < 4; tries++) {
    const t = rayHit(S, m, ox + dx * from, oy + dy * from, oz + dz * from, dx, dy, dz, maxT - from, fx, fy, fz);
    if (t < 0) return -1;
    const f = S.hitTri;
    if (isOuterTri(S, m, f)) { S.hitTri = f; return from + t; }
    from += t + 0.003;
    if (from >= maxT) return -1;
  }
  return -1;
}
/* How far a ray from a skin point travels INSIDE the body before it leaves
 * through the far skin: the first step with a skin point close by whose
 * normal faces along the ray. A garment beyond that is on the far side of
 * the limb (a skirt lying on her lap seen from under the thigh) and is not
 * under this skin. */
function exitDepth(S, ox, oy, oz, dx, dy, dz, maxT) {
  const SP = S.skinP, SN = S.skinN, grid = S.grid, c = CLOTH.cell;
  const near2 = 0.012 * 0.012;
  for (let t = 0.012; t <= maxT; t += 0.008) {
    const px = ox + dx * t, py = oy + dy * t, pz = oz + dz * t;
    const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
    for (let ex = -1; ex <= 1; ex++) for (let ey = -1; ey <= 1; ey++) for (let ez = -1; ez <= 1; ez++) {
      const list = grid.get(((cx + ex) * 73856093) ^ ((cy + ey) * 19349663) ^ ((cz + ez) * 83492791));
      if (!list) continue;
      for (let q = 0; q < list.length; q++) {
        const j = list[q];
        if (SN[j * 3] * dx + SN[j * 3 + 1] * dy + SN[j * 3 + 2] * dz < 0.5) continue;
        const wx = SP[j * 3] - px, wy = SP[j * 3 + 1] - py, wz = SP[j * 3 + 2] - pz;
        if (wx * wx + wy * wy + wz * wz < near2) return t;
      }
    }
  }
  return maxT;
}
function isOuterTri(S, m, f) {
  const fi = f / 3;
  if (S.outerStamp[fi] === S.gridStamp) return S.outerVal[fi] === 1;
  const r = _isOuterTri(S, m, f);
  S.outerStamp[fi] = S.gridStamp; S.outerVal[fi] = r ? 1 : 0;
  return r;
}
function _isOuterTri(S, m, f) {
  const CW = S.cw, T3 = S.tris;
  const a = T3[f], b = T3[f + 1], d = T3[f + 2];
  const cx = (CW[a * 3] + CW[b * 3] + CW[d * 3]) / 3, cy = (CW[a * 3 + 1] + CW[b * 3 + 1] + CW[d * 3 + 1]) / 3, cz = (CW[a * 3 + 2] + CW[b * 3 + 2] + CW[d * 3 + 2]) / 3;
  const e1x = CW[b * 3] - CW[a * 3], e1y = CW[b * 3 + 1] - CW[a * 3 + 1], e1z = CW[b * 3 + 2] - CW[a * 3 + 2];
  const e2x = CW[d * 3] - CW[a * 3], e2y = CW[d * 3 + 1] - CW[a * 3 + 1], e2z = CW[d * 3 + 2] - CW[a * 3 + 2];
  let nx = e1y * e2z - e1z * e2y, ny = e1z * e2x - e1x * e2z, nz = e1x * e2y - e1y * e2x;
  const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
  const keep = S.hitTri;
  const hit = rayHit(S, m, cx + nx * 0.004, cy + ny * 0.004, cz + nz * 0.004, nx, ny, nz, 0.03, nx, ny, nz);
  S.hitTri = keep;
  return hit < 0;
}


export function stepCloth(S, dt) {
  if (!S) return;
  if (S.shortsWorn) refreshShorts(S);
  if (!CLOTH.on) {
    // off means the artist's cloth, not the last frame's pushes
    const P = S.pos.array, base = S.base;
    for (let k = 0; k < S.clothIdx.length; k++) { const i = S.clothIdx[k]; P[i * 3] = base[i * 3]; P[i * 3 + 1] = base[i * 3 + 1]; P[i * 3 + 2] = base[i * 3 + 2]; }
    S.pos.needsUpdate = true;
    return;
  }
  const t0 = performance.now();
  const c = CLOTH.cell;
  S.vrm.scene.updateMatrixWorld(true);
  S.body.skeleton.update();
  boneMatricesThisFrame(S);
  // 1. the skin cloud
  const grid = S.grid; grid.clear();
  const SP = S.skinP, SN = S.skinN;
  for (let k = 0; k < S.skinIdx.length; k++) {
    skinVertex(S, S.skinIdx[k], _p, _n);
    SP[k * 3] = _p.x; SP[k * 3 + 1] = _p.y; SP[k * 3 + 2] = _p.z;
    SN[k * 3] = _n.x; SN[k * 3 + 1] = _n.y; SN[k * 3 + 2] = _n.z;
    const key = cellKey(_p.x, _p.y, _p.z, c);
    let list = grid.get(key);
    if (!list) { list = []; grid.set(key, list); }
    list.push(k);
  }
  S.msSkin = performance.now() - t0;
  // the limbs, this frame
  const caps = S.capsules;
  for (const s of caps) {
    s.wa = s.wa || new THREE.Vector3(); s.wb = s.wb || new THREE.Vector3();
    s.wa.setFromMatrixPosition(s.a.matrixWorld); s.wb.setFromMatrixPosition(s.b.matrixWorld);
  }
  // 2. every cloth vertex against the skin under it
  const P = S.pos.array, base = S.base;
  let owned = S.ownedBy;
  if (owned && S.tissue) {
    const ran = S.tissue.frames !== S._tissueFrames;
    S._tissueFrames = S.tissue.frames;
    if (!ran) owned = null;
  }
  let pushed = 0, pushedCap = 0, maxPush = 0;
  const gap = CLOTH.gap, reach2 = CLOTH.reach * CLOTH.reach;
  const CW = S.cw, CN = S.cn, CI = S.cinv;
  /* A PANEL MOVES, NOT A POINT (2026-09-12). Pushing one vertex 30 mm off
   * the breast while its neighbours stayed tore the top open along a
   * diagonal under the bust, skin showing through the crack. Each push is
   * asked of the vertex AND its neighbours (at `ringShare`), largest wins,
   * applied once after the sweep. */
  const accA = S.acc, accAN = S.accN; accA.fill(0);
  const CM = S.cm || (S.cm = new Float32Array(S.clothIdx.length * 16));
  const askA = (k, amt, nx, ny, nz) => { if (amt > accA[k]) { accA[k] = amt; accAN[k * 3] = nx; accAN[k * 3 + 1] = ny; accAN[k * 3 + 2] = nz; } };
  for (let k = 0; k < S.clothIdx.length; k++) {
    const i = S.clothIdx[k];
    if (!(owned && owned.has(i))) { P[i * 3] = base[i * 3]; P[i * 3 + 1] = base[i * 3 + 1]; P[i * 3 + 2] = base[i * 3 + 2]; }
    skinVertex(S, i, _p, _n);
    _M.toArray(CM, k * 16);                                    // this slot's blended skin matrix, for the apply below
    CW[k * 3] = _p.x; CW[k * 3 + 1] = _p.y; CW[k * 3 + 2] = _p.z;
    CN[k * 3] = _n.x; CN[k * 3 + 1] = _n.y; CN[k * 3 + 2] = _n.z;
    let b0 = -1, d0 = reach2;
    const cx = Math.floor(_p.x / c), cy = Math.floor(_p.y / c), cz = Math.floor(_p.z / c);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const list = grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (let m = 0; m < list.length; m++) {
        const s = list[m];
        if (SN[s * 3] * _n.x + SN[s * 3 + 1] * _n.y + SN[s * 3 + 2] * _n.z < 0.2) continue;
        const ex = SP[s * 3] - _p.x, ey = SP[s * 3 + 1] - _p.y, ez = SP[s * 3 + 2] - _p.z;
        const d = ex * ex + ey * ey + ez * ez;
        if (d < d0) { b0 = s; d0 = d; }
      }
    }
    S.pushK[k] = 0;
    if (b0 < 0) continue;
    const nx = SN[b0 * 3], ny = SN[b0 * 3 + 1], nz = SN[b0 * 3 + 2];
    const dist = (_p.x - SP[b0 * 3]) * nx + (_p.y - SP[b0 * 3 + 1]) * ny + (_p.z - SP[b0 * 3 + 2]) * nz;
    let push = Math.min(gap, S.minGap[k]) - dist;
    if (push <= 0) continue;
    if (push > CLOTH.maxPush) push = CLOTH.maxPush;
    S.pushK[k] = push;
    pushed++;
    if (push > maxPush) maxPush = push;
    askA(k, push, nx, ny, nz);
    const ring = S.nbrs[k];
    for (let q = 0; q < ring.length; q++) askA(ring[q], push * CLOTH.ringShare, nx, ny, nz);
  }
  for (let k = 0; k < S.clothIdx.length; k++) {
    const amt = accA[k]; if (amt <= 0) continue;
    const i = S.clothIdx[k], nx = accAN[k * 3], ny = accAN[k * 3 + 1], nz = accAN[k * 3 + 2];
    _M.fromArray(CM, k * 16); _M3.setFromMatrix4(_M); _I3.copy(_M3).invert();
    _q.set(nx * amt, ny * amt, nz * amt).applyMatrix3(_I3);
    P[i * 3] += _q.x; P[i * 3 + 1] += _q.y; P[i * 3 + 2] += _q.z;
    CW[k * 3] += nx * amt; CW[k * 3 + 1] += ny * amt; CW[k * 3 + 2] += nz * amt;
  }
  S.msA = performance.now() - t0 - S.msSkin;
  if (CLOTH.cuffDeform) { const tD = performance.now(); try { passContact(S, CM); } catch (e) { if (!S._dWarn) { S._dWarn = 1; console.warn("[cloth] pass D", e); } } S.msD = performance.now() - tD; }
  /* A vertex belongs to several tests; it takes the LARGEST push asked of
   * it, once. Summing them tore the skirt into spikes. */
  const acc = S.acc, accN = S.accN;
  acc.fill(0);
  const pushSlot = (k, amt, nx, ny, nz) => {
    if (amt <= acc[k]) return;
    acc[k] = amt; accN[k * 3] = nx; accN[k * 3 + 1] = ny; accN[k * 3 + 2] = nz;
  };
  /* Skin beats cloth order. Pass C (garments keeping their side of each
   * other) writes to its own accumulator and is applied only to vertices
   * pass B did not lift this iteration: one shared "largest push wins" let a
   * cloth-order push in another direction discard the lift that would have
   * covered the skin (80 mm asked, skin still 2 mm out). */
  const accC = S.accC || (S.accC = new Float32Array(S.clothIdx.length));
  const accCN = S.accCN || (S.accCN = new Float32Array(S.clothIdx.length * 3));
  const pushSlotC = (k, amt, nx, ny, nz) => {
    if (amt <= accC[k]) return;
    accC[k] = amt; accCN[k * 3] = nx; accCN[k * 3 + 1] = ny; accCN[k * 3 + 2] = nz;
  };
  // the garments as a cloud, after pass A
  const cgrid = S.cgrid; cgrid.clear();
  for (let k = 0; k < S.clothIdx.length; k++) {
    const key = cellKey(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2], c);
    let list = cgrid.get(key); if (!list) { list = []; cgrid.set(key, list); } list.push(k);
  }
  const sm = _slotMeshes(S);
  const nearestClothNow = (px, py, pz, nx, ny, nz, notMesh, onlyMesh = -1) => {
    let b0 = -1, d0 = reach2;
    const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const list = cgrid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (const k of list) {
        if (notMesh >= 0 && sm[k] === notMesh) continue;
        if (onlyMesh >= 0 && sm[k] !== onlyMesh) continue;
        if (CN[k * 3] * nx + CN[k * 3 + 1] * ny + CN[k * 3 + 2] * nz < 0.2) continue;
        const ex = CW[k * 3] - px, ey = CW[k * 3 + 1] - py, ez = CW[k * 3 + 2] - pz;
        const d = ex * ex + ey * ey + ez * ez;
        if (d < d0) { b0 = k; d0 = d; }
      }
    }
    return b0;
  };
  /* PASS B: THE SKIN UNDER THE CLOTH. For every skin point that was under a
   * garment at bind: a ray outward along the skin's normal that meets the
   * garment within `coverDepth` means it is covered. If it meets nothing,
   * the reverse ray, back into the body, finds the panel that is now under
   * the skin, and that panel's three corners are lifted along the skin's
   * normal until it sits `gap` above the skin. Panels the artist buried
   * inside the body are met by neither ray, so they neither count as cover
   * nor get dragged about. */
  let pushedSkin = 0, pushedCross = 0;
  const applyAcc = () => {
    // every accumulated push, applied once, written back into bind space;
    // the skin lifts first, then cloth order where the skin asked nothing
    for (let k = 0; k < S.clothIdx.length; k++) {
      let amt = acc[k], nx, ny, nz;
      if (amt > 0) { nx = accN[k * 3]; ny = accN[k * 3 + 1]; nz = accN[k * 3 + 2]; }
      else if (accC[k] > 0) { amt = accC[k]; nx = accCN[k * 3]; ny = accCN[k * 3 + 1]; nz = accCN[k * 3 + 2]; }
      else continue;
      const i = S.clothIdx[k];
      if (amt > maxPush) maxPush = amt;
      boneMatrixInto(S, i); _M3.setFromMatrix4(_M); _I3.copy(_M3).invert();
      _q.set(nx * amt, ny * amt, nz * amt).applyMatrix3(_I3);
      P[i * 3] += _q.x; P[i * 3 + 1] += _q.y; P[i * 3 + 2] += _q.z;
      CW[k * 3] += nx * amt; CW[k * 3 + 1] += ny * amt; CW[k * 3 + 2] += nz * amt;
    }
    accC.fill(0);
  };
  const T3 = S.tris;
  const nearestOf = (m, px, py, pz, nx, ny, nz) => nearestClothNow(px, py, pz, nx, ny, nz, -1, m);
  /* a cloth slot leaves the body along the normal of its nearest skin point
   * (no facing test: a vertex buried in a thigh has no honest normal) */
  const liftR = 1;   // one cell each way (up to ~7 cm): the nearest skin to a buried corner is closer than that
  const liftOut = (s, w) => {
    const px = CW[s * 3], py = CW[s * 3 + 1], pz = CW[s * 3 + 2];
    let b0 = -1, d0 = CLOTH.liftDepth * CLOTH.liftDepth;
    const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
    for (let dx = -liftR; dx <= liftR; dx++) for (let dy = -liftR; dy <= liftR; dy++) for (let dz = -liftR; dz <= liftR; dz++) {
      const list = grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (let q = 0; q < list.length; q++) {
        const j = list[q];
        const ex = SP[j * 3] - px, ey = SP[j * 3 + 1] - py, ez = SP[j * 3 + 2] - pz;
        const d = ex * ex + ey * ey + ez * ez;
        if (d < d0) { b0 = j; d0 = d; }
      }
    }
    if (b0 < 0) return;
    const nx = SN[b0 * 3], ny = SN[b0 * 3 + 1], nz = SN[b0 * 3 + 2];
    const dist = (px - SP[b0 * 3]) * nx + (py - SP[b0 * 3 + 1]) * ny + (pz - SP[b0 * 3 + 2]) * nz;
    const amt = Math.min(Math.max(gap - dist, 0) * w, CLOTH.maxLift);
    if (amt > 0) pushSlot(s, amt, nx, ny, nz);
  };
  for (let iter = 0; iter < CLOTH.iters; iter++) {
    acc.fill(0);
    buildTriGrid(S);
    const shells = S.cloths.map((_, m) => garmentShell(S, m, CW));
    S.shells = shells;
    let pushedSkinIt = 0;
    for (let k = 0; k < S.skinIdx.length; k++) {
      const mask = S.coverMask[k];
      if (!mask) continue;
      const px = SP[k * 3], py = SP[k * 3 + 1], pz = SP[k * 3 + 2];
      const nx = SN[k * 3], ny = SN[k * 3 + 1], nz = SN[k * 3 + 2];
      for (let m = 0; m < S.cloths.length; m++) {
        if (!(mask & (1 << m))) continue;
        const up = rayHit(S, m, px, py, pz, nx, ny, nz, CLOTH.coverDepth, nx, ny, nz);
        if (up >= 0) continue;                                   // garment above the skin: covered
        const reach = exitDepth(S, px, py, pz, -nx, -ny, -nz, CLOTH.liftDepth);
        const down = rayHitOuter(S, m, px, py, pz, -nx, -ny, -nz, reach, nx, ny, nz);
        if (down < 0) continue;                                  // no garment either way: beyond an opening
        const f = S.hitTri;
        if (S.debugSkin === k) (S.debugLog = S.debugLog || []).push([iter, f, +(down * 1000).toFixed(1)]);
        /* The panel is under the skin. Each of its corners, and the ring
         * around them, leaves along the normal of the skin point NEAREST TO
         * THAT CORNER, by its own deficit: on a thigh the normals diverge,
         * and lifting the whole panel along this one skin point's normal
         * dragged it across fifty neighbours that then read "through" and
         * lost the max-wins race to this one (9 lifters, 59 losers). */
        for (let q = 0; q < 3; q++) {
          const s = T3[f + q];
          liftOut(s, 1);
          for (const nb of S.nbrs[s]) liftOut(nb, 0.85);
        }
        pushedSkinIt++;
      }
    }

    /* PASS C: CLOTH AGAINST CLOTH, by parity. A garment point inside the other
     * garment at bind stays inside it; one that was outside and near stays
     * outside. */
    let pushedCrossIt = 0;
    for (let k = 0; k < S.clothIdx.length; k++) {
      const inb = S.inMask[k], nearb = S.nearMask[k];
      if (!inb && !nearb) continue;
      const px = CW[k * 3], py = CW[k * 3 + 1], pz = CW[k * 3 + 2];
      for (let m = 0; m < shells.length; m++) {
        if (m === sm[k]) continue;
        const wasIn = !!(inb & (1 << m));
        if (!wasIn && !(nearb & (1 << m))) continue;
        const isIn = shells[m].inside(px, py, pz);
        if (wasIn === isIn) continue;
        const b0 = nearestOf(m, px, py, pz, CN[k * 3], CN[k * 3 + 1], CN[k * 3 + 2]);
        if (b0 < 0) continue;
        if (S.boundary[b0] || S.boundary[k]) continue;   // at an open edge either way: not a clip
        const nx = CN[b0 * 3], ny = CN[b0 * 3 + 1], nz = CN[b0 * 3 + 2];
        const d = (px - CW[b0 * 3]) * nx + (py - CW[b0 * 3 + 1]) * ny + (pz - CW[b0 * 3 + 2]) * nz;
        pushedCrossIt++;
        if (wasIn) pushSlotC(k, Math.min(Math.max(d + gap, gap), CLOTH.maxLift), -nx, -ny, -nz);   // back inside
        else pushSlotC(k, Math.min(Math.max(gap - d, gap), CLOTH.maxLift), nx, ny, nz);            // back outside
      }
    }
  
    pushedSkin += pushedSkinIt; pushedCross += pushedCrossIt;
    if (iter === 0) S.iterLog = []; S.iterLog.push(pushedSkinIt);
    if (!S.lastLift) S.lastLift = new Float32Array(acc.length);
    if (iter === 0) S.lastLift.set(acc); else for (let q = 0; q < acc.length; q++) S.lastLift[q] += acc[q];
    applyAcc();
  }
  acc.fill(0);
  // 3. the limbs as capsules: vertices, then edge midpoints and centroids
  const cgap = CLOTH.capsuleGap;
  /* A point of cloth inside a limb leaves ALONG THE CLOTH'S OWN NORMAL, not
   * radially from the bone: a skirt panel a knee has come through moves
   * forward as a panel and drapes over the knee. Pushing radially tore it
   * open around the leg instead. Returns how far along the normal (left in
   * _n) the point must travel to clear every capsule it is inside. */
  const capPush = (px, py, pz, nx, ny, nz) => {
    const nl = Math.hypot(nx, ny, nz) || 1;
    nx /= nl; ny /= nl; nz /= nl;
    let best = 0;
    for (const s of caps) {
      const ax = s.wb.x - s.wa.x, ay = s.wb.y - s.wa.y, az = s.wb.z - s.wa.z;
      const L2 = ax * ax + ay * ay + az * az; if (L2 < 1e-8) continue;
      let t = ((px - s.wa.x) * ax + (py - s.wa.y) * ay + (pz - s.wa.z) * az) / L2;
      if (t < 0) t = 0; else if (t > 1) t = 1;
      const qx = s.wa.x + ax * t, qy = s.wa.y + ay * t, qz = s.wa.z + az * t;
      const wx = px - qx, wy = py - qy, wz = pz - qz;
      const d = Math.hypot(wx, wy, wz);
      let r = s.r0 + (s.r1 - s.r0) * t + cgap;
      // near the hip or the shoulder the limb is not a tube; let the skin pass own that end
      if (s.hipFade && t < 0.2) r *= t < 0.05 ? 0 : (t - 0.05) / 0.15;
      if (d >= r) continue;
      // exit distance along the normal, through the cylinder |w_perp + n_perp * x| = r
      const L = Math.sqrt(L2), ux = ax / L, uy = ay / L, uz = az / L;
      const na = nx * ux + ny * uy + nz * uz;
      const pnx = nx - na * ux, pny = ny - na * uy, pnz = nz - na * uz;
      const A = pnx * pnx + pny * pny + pnz * pnz;
      let x;
      if (A < 1e-6) x = r - d;                       // normal runs along the bone: radial fallback
      else {
        const B = 2 * (wx * pnx + wy * pny + wz * pnz), C = d * d - r * r;
        const disc = B * B - 4 * A * C;
        x = disc > 0 ? (-B + Math.sqrt(disc)) / (2 * A) : r - d;
      }
      // a normal nearly tangent to the limb would exit a long way off; the
      // drape is worth a little more than the radial deficit, not a lot
      if (x > (r - d) + 0.03) x = (r - d) + 0.03;
      if (x > best) best = x;
    }
    if (best > 0) _n.set(nx, ny, nz);
    return Math.min(best, CLOTH.maxPush);
  };
  const pushSlotN = (k, amt) => pushSlot(k, amt, _n.x, _n.y, _n.z);
  if (caps.length && CLOTH.capsules) {
    for (let k = 0; k < S.clothIdx.length; k++) {
      const amt = capPush(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2], CN[k * 3], CN[k * 3 + 1], CN[k * 3 + 2]);
      if (amt > 0) { pushSlotN(k, amt); pushedCap++; if (amt > maxPush) maxPush = amt; }
    }
    const E = S.edges;
    for (let e = 0; e < E.length; e += 2) {
      const a = E[e], b = E[e + 1];
      const amt = capPush((CW[a * 3] + CW[b * 3]) * 0.5, (CW[a * 3 + 1] + CW[b * 3 + 1]) * 0.5, (CW[a * 3 + 2] + CW[b * 3 + 2]) * 0.5,
        CN[a * 3] + CN[b * 3], CN[a * 3 + 1] + CN[b * 3 + 1], CN[a * 3 + 2] + CN[b * 3 + 2]);
      if (amt > 0) { pushSlotN(a, amt); pushSlotN(b, amt); pushedCap++; if (amt > maxPush) maxPush = amt; }
    }
    const T3 = S.tris;
    for (let f = 0; f < T3.length; f += 3) {
      const a = T3[f], b = T3[f + 1], d = T3[f + 2];
      const amt = capPush((CW[a * 3] + CW[b * 3] + CW[d * 3]) / 3, (CW[a * 3 + 1] + CW[b * 3 + 1] + CW[d * 3 + 1]) / 3, (CW[a * 3 + 2] + CW[b * 3 + 2] + CW[d * 3 + 2]) / 3,
        CN[a * 3] + CN[b * 3] + CN[d * 3], CN[a * 3 + 1] + CN[b * 3 + 1] + CN[d * 3 + 1], CN[a * 3 + 2] + CN[b * 3 + 2] + CN[d * 3 + 2]);
      if (amt > 0) { pushSlotN(a, amt); pushSlotN(b, amt); pushSlotN(d, amt); pushedCap++; if (amt > maxPush) maxPush = amt; }
    }
  }
  applyAcc();
  S.pos.needsUpdate = true;
  S.pushed = pushed; S.pushedCap = pushedCap; S.pushedSkin = pushedSkin; S.pushedCross = pushedCross; S.maxPush = maxPush; S.frames++;
  S.ms = performance.now() - t0;
}

/* PASS D: SOFT CONTACT (batch cuffdeform2, ASTRA_CUFF_DEFORM). Jasper: "the cuff should deform on contact
 * with a surface". v1 pushed each cuff vertex on its own (nearest skirt vertex, up to 60 mm), and the
 * pushes did not match from vertex to vertex, which pinched the hem into a point ("arm is all sorts of
 * wrong"). v2 moves each cuff as one piece:
 *   - per side, the hem vertices are tested against the live skirt surface; only a believable contact is
 *     counted (penetration 0..25 mm, the skirt normal facing away from her hips, so the inside face of a
 *     pleat or the far panel is ignored);
 *   - the side gets ONE offset (pen-weighted mean normal x deepest penetration, capped 12 mm), eased over
 *     frames so it cannot pop;
 *   - that offset is applied to the whole cuff, scaled by how far down the forearm each vertex sits
 *     (smoothstep from mid-forearm to the hem), so the hem ring moves as a rigid ring and the sleeve
 *     bends smoothly into it: no vertex leaves its ring, no point, no pinch;
 *   - skirt vertices dent out of her hand spheres (max 8 mm, two-ring falloff plus one smooth).
 * Written back through each vertex's own skin matrix. */
const CONTACT = { skirtMax: 0.008, skirtDeep: 0.03, contactGap: 0.003, reach: 0.04, maxPen: 0.025, maxOff: 0.012, ease: 0.35, ring1: 0.7, ring2: 0.4, smooth: 0.5 };
const _hS = [], _hv = new THREE.Vector3(), _hl = new THREE.Vector3(), _hp = new THREE.Vector3();
function contactSetup(S) {
  const sm = _slotMeshes(S), si = S.si, sw = S.sw, CW = S.cw;
  const names = S.body.skeleton.bones.map((b) => b.name || "");
  const tops = S.cloths.findIndex((c) => /Tops/i.test((Array.isArray(c.material) ? c.material : [c.material]).map((x) => (x && x.name) || "").join("|")));
  const bots = S.cloths.findIndex((c) => /Bottoms/i.test((Array.isArray(c.material) ? c.material : [c.material]).map((x) => (x && x.name) || "").join("|")));
  const h = S.vrm.humanoid, sides = [];
  for (const side of ["left", "right"]) {
    const lo = h && h.getRawBoneNode(side + "LowerArm"), ha = h && h.getRawBoneNode(side + "Hand");
    if (lo && ha) { lo.getWorldPosition(_hl); ha.getWorldPosition(_hv); sides.push({ lo, ha, a: _hl.clone(), b: _hv.clone(), tag: side === "left" ? "_L_" : "_R_", k: [], f: [], off: new THREE.Vector3() }); }
  }
  const skirt = [];
  for (let k = 0; k < S.clothIdx.length; k++) {
    const i = S.clothIdx[k];
    if (sm[k] === bots) { skirt.push(k); continue; }
    if (sm[k] !== tops) continue;
    let w = 0, L = 0, R = 0;
    for (let q = 0; q < 4; q++) { const nm = names[si[i * 4 + q]] || "", ww = sw[i * 4 + q]; if (/LowerArm|_Hand$|Sleeve/.test(nm)) w += ww; if (/_L_/.test(nm)) L += ww; if (/_R_/.test(nm)) R += ww; }
    if (w <= 0.6) continue;
    const sd = sides.find((s) => s.tag === (L >= R ? "_L_" : "_R_")); if (!sd) continue;
    // where along elbow->wrist this vertex sits (0 elbow, 1 wrist), measured once in the setup frame
    const ax = sd.b.x - sd.a.x, ay = sd.b.y - sd.a.y, az = sd.b.z - sd.a.z, l2 = ax * ax + ay * ay + az * az || 1;
    const t = ((CW[k * 3] - sd.a.x) * ax + (CW[k * 3 + 1] - sd.a.y) * ay + (CW[k * 3 + 2] - sd.a.z) * az) / l2;
    const u = Math.min(1, Math.max(0, (t - 0.45) / 0.45)); sd.k.push(k); sd.f.push(u * u * (3 - 2 * u));
  }
  for (const s of sides) { s.k = Uint32Array.from(s.k); s.f = Float32Array.from(s.f); }
  const ring2 = (list) => { const set = new Set(list); for (const k of list) for (const n of S.nbrs[k]) { set.add(n); for (const m of S.nbrs[n]) set.add(m); } return Uint32Array.from(set); };
  const skirtSet = new Set(skirt);
  S.contact = { sides, skirt: Uint32Array.from(skirt), field: ring2(skirt).filter((k) => skirtSet.has(k)),
    D: new Float32Array(S.clothIdx.length * 3), D2: new Float32Array(S.clothIdx.length * 3), W: new Float32Array(S.clothIdx.length), grid: new Map() };
  S.contactCuff = sides.reduce((n, s) => n + s.k.length, 0); S.contactSkirt = skirt.length;
}
function _contactWrite(S, CM, k, x, y, z) {
  const i = S.clothIdx[k], P = S.pos.array, CW = S.cw;
  _M.fromArray(CM, k * 16); _M3.setFromMatrix4(_M); _I3.copy(_M3).invert();
  _q.set(x, y, z).applyMatrix3(_I3);
  P[i * 3] += _q.x; P[i * 3 + 1] += _q.y; P[i * 3 + 2] += _q.z;
  CW[k * 3] += x; CW[k * 3 + 1] += y; CW[k * 3 + 2] += z;
}
function passContact(S, CM) {
  if (!S.contact) contactSetup(S);
  const C = S.contact, CW = S.cw, CN = S.cn, D = C.D, W = C.W, cell = 0.04;
  const grid = C.grid; grid.clear();
  for (const k of C.skirt) { const key = cellKey(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2], cell); let l = grid.get(key); if (!l) grid.set(key, l = []); l.push(k); }
  const hips = S.vrm.humanoid && S.vrm.humanoid.getRawBoneNode("hips"); if (hips) hips.getWorldPosition(_hp);
  let cuffHits = 0, skirtHits = 0, maxD = 0;
  const r2 = CONTACT.reach * CONTACT.reach;
  // 1. each cuff as one piece against the skirt
  for (const sd of C.sides) {
    let pen = 0, nx = 0, ny = 0, nz = 0;
    for (let j = 0; j < sd.k.length; j++) {
      if (sd.f[j] < 0.5) continue;                       // only the hem end makes contact
      const k = sd.k[j], px = CW[k * 3], py = CW[k * 3 + 1], pz = CW[k * 3 + 2];
      let b = -1, bd = r2;
      const cx = Math.floor(px / cell), cy = Math.floor(py / cell), cz = Math.floor(pz / cell);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        const l = grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791)); if (!l) continue;
        for (const s of l) { const ex = CW[s * 3] - px, ey = CW[s * 3 + 1] - py, ez = CW[s * 3 + 2] - pz, d = ex * ex + ey * ey + ez * ez; if (d < bd) { bd = d; b = s; } }
      }
      if (b < 0) continue;
      const bx = CN[b * 3], by = CN[b * 3 + 1], bz = CN[b * 3 + 2];
      if (hips && (CW[b * 3] - _hp.x) * bx + (CW[b * 3 + 2] - _hp.z) * bz <= 0) continue;   // inner pleat face / far panel
      const p = CONTACT.contactGap - ((px - CW[b * 3]) * bx + (py - CW[b * 3 + 1]) * by + (pz - CW[b * 3 + 2]) * bz);
      if (p <= 0 || p > CONTACT.maxPen) continue;
      cuffHits++; nx += bx * p; ny += by * p; nz += bz * p; if (p > pen) pen = p;
    }
    const nl = Math.hypot(nx, ny, nz), amt = Math.min(pen, CONTACT.maxOff);
    if (nl > 1e-9) _hv.set(nx / nl * amt, ny / nl * amt, nz / nl * amt); else _hv.set(0, 0, 0);
    sd.off.lerp(_hv, CONTACT.ease);
    if (amt > maxD) maxD = amt;
    if (sd.off.lengthSq() < 1e-10) continue;
    for (let j = 0; j < sd.k.length; j++) { const f = sd.f[j]; if (f > 0) _contactWrite(S, CM, sd.k[j], sd.off.x * f, sd.off.y * f, sd.off.z * f); }
  }
  // 2. skirt dents around the hands
  for (const k of C.field) { D[k * 3] = D[k * 3 + 1] = D[k * 3 + 2] = 0; W[k] = 0; }
  const ask = (k, amt, x, y, z) => { if (amt <= W[k]) return; W[k] = amt; D[k * 3] = x * amt; D[k * 3 + 1] = y * amt; D[k * 3 + 2] = z * amt; };
  const spread = (k, amt, x, y, z) => { ask(k, amt, x, y, z); for (const n of S.nbrs[k]) { ask(n, amt * CONTACT.ring1, x, y, z); for (const m of S.nbrs[n]) ask(m, amt * CONTACT.ring2, x, y, z); } };
  _hS.length = 0;
  for (const sd of C.sides) {
    sd.lo.getWorldPosition(_hl); sd.ha.getWorldPosition(_hv);
    const dx = _hv.x - _hl.x, dy = _hv.y - _hl.y, dz = _hv.z - _hl.z, L = Math.hypot(dx, dy, dz) || 1;
    for (const [o, r] of [[-0.01, 0.036], [0.05, 0.038], [0.10, 0.027], [0.14, 0.022]]) _hS.push(_hv.x + dx / L * o, _hv.y + dy / L * o, _hv.z + dz / L * o, r);
  }
  for (const k of C.skirt) {
    const px = CW[k * 3], py = CW[k * 3 + 1], pz = CW[k * 3 + 2];
    for (let q = 0; q < _hS.length; q += 4) {
      const ex = px - _hS[q], ey = py - _hS[q + 1], ez = pz - _hS[q + 2], d = Math.hypot(ex, ey, ez), R = _hS[q + 3] + CONTACT.contactGap;
      if (d >= R || d < 1e-5 || R - d > CONTACT.skirtDeep) continue;
      spread(k, Math.min(R - d, CONTACT.skirtMax), ex / d, ey / d, ez / d); skirtHits++;
    }
  }
  if (skirtHits) {
    const D2 = C.D2;
    for (const k of C.field) {
      let sx = 0, sy = 0, sz = 0, n = 0;
      for (const m of S.nbrs[k]) { if (W[m] === undefined) continue; sx += D[m * 3]; sy += D[m * 3 + 1]; sz += D[m * 3 + 2]; n++; }
      const a = n ? CONTACT.smooth : 0;
      for (let c = 0; c < 3; c++) D2[k * 3 + c] = n ? D[k * 3 + c] * (1 - a) + [sx, sy, sz][c] / n * a : D[k * 3 + c];
      if (W[k] > 0) { const own = W[k] * W[k], nw = D2[k * 3] * D[k * 3] + D2[k * 3 + 1] * D[k * 3 + 1] + D2[k * 3 + 2] * D[k * 3 + 2]; if (nw < own) { D2[k * 3] = D[k * 3]; D2[k * 3 + 1] = D[k * 3 + 1]; D2[k * 3 + 2] = D[k * 3 + 2]; } }
    }
    for (const k of C.field) { const x = D2[k * 3], y = D2[k * 3 + 1], z = D2[k * 3 + 2]; if (x || y || z) _contactWrite(S, CM, k, x, y, z); }
  }
  S.contactHits = cuffHits + skirtHits; S.contactCuffHits = cuffHits; S.contactSkirtHits = skirtHits; S.contactMaxMm = +(maxD * 1000).toFixed(1);
}

/* Lab readout. */
export function clothDebug(S) {
  if (!S) return null;
  return {
    cloth: S.clothIdx.length, skin: S.skinIdx.length, edges: S.edges.length / 2, tris: S.tris.length / 3,
    hiddenSkin: S.hiddenCount, maskedTris: S.maskedTris, msSkin: +(S.msSkin || 0).toFixed(2), msA: +(S.msA || 0).toFixed(2),
    pushed: S.pushed, pushedCap: S.pushedCap, pushedSkin: S.pushedSkin, pushedCross: S.pushedCross, covered: S.coveredCount, crossed: S.crossedCount,
    maxPushMm: +(S.maxPush * 1000).toFixed(1), ms: +S.ms.toFixed(2), frames: S.frames,
    capsules: S.capsules.map((s) => [s.a.name, +(s.r0 * 1000).toFixed(0), +(s.r1 * 1000).toFixed(0)]),
  };
}

/* THE JUDGE (lab). Jasper's rule is that nothing clips, ever, so the pass
 * needs a witness that does not flatter it. Ray parity against the skin
 * mesh: from each cloth point (vertex, edge midpoint, centroid) a ray runs
 * along +X and counts the skin triangles it crosses; odd is inside. And
 * cloth against cloth: every edge of one garment tested against the
 * triangles of the other. Offline cost, honest numbers. */
function _slotMeshes(S) {
  if (S.slotMesh) return S.slotMesh;
  const slot = new Int32Array(S.pos.count).fill(-1);
  for (let k = 0; k < S.clothIdx.length; k++) slot[S.clothIdx[k]] = k;
  const sm = new Int8Array(S.clothIdx.length).fill(-1);
  S.cloths.forEach((c, mi) => {
    const a = c.geometry.index ? c.geometry.index.array : null; if (!a) return;
    for (let i = 0; i < a.length; i++) { const k = slot[a[i]]; if (k >= 0) sm[k] = mi; }
  });
  S.slotMesh = sm;
  S.clothNames = S.cloths.map((c) => (Array.isArray(c.material) ? c.material[0] : c.material).name.replace(/\s.*$/, ""));
  return sm;
}
function _segTri(p0, p1, a, b, c) {
  // Moller-Trumbore, segment p0->p1 against triangle abc; returns t in [0,1] or -1
  const dx = p1[0] - p0[0], dy = p1[1] - p0[1], dz = p1[2] - p0[2];
  const e1x = b[0] - a[0], e1y = b[1] - a[1], e1z = b[2] - a[2];
  const e2x = c[0] - a[0], e2y = c[1] - a[1], e2z = c[2] - a[2];
  const px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x;
  const det = e1x * px + e1y * py + e1z * pz;
  if (Math.abs(det) < 1e-12) return -1;
  const inv = 1 / det;
  const tx = p0[0] - a[0], ty = p0[1] - a[1], tz = p0[2] - a[2];
  const u = (tx * px + ty * py + tz * pz) * inv; if (u < 0 || u > 1) return -1;
  const qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x;
  const v = (dx * qx + dy * qy + dz * qz) * inv; if (v < 0 || u + v > 1) return -1;
  const t = (e2x * qx + e2y * qy + e2z * qz) * inv;
  return (t >= 0 && t <= 1) ? t : -1;
}
export function clothAudit(S) {
  if (!S) return null;
  const sm = _slotMeshes(S);
  buildTriGrid(S);
  const SP = S.skinP, CW = S.cw;
  // skin triangles in world, from the body's own index
  const slotOf = new Int32Array(S.pos.count).fill(-1);
  for (let k = 0; k < S.skinIdx.length; k++) slotOf[S.skinIdx[k]] = k;
  const idx = S.body.geometry.index.array;
  const tris = [];
  for (let f = 0; f + 2 < idx.length; f += 3) {
    const a = slotOf[idx[f]], b = slotOf[idx[f + 1]], c = slotOf[idx[f + 2]];
    if (a < 0 || b < 0 || c < 0) continue;
    tris.push([[SP[a * 3], SP[a * 3 + 1], SP[a * 3 + 2]], [SP[b * 3], SP[b * 3 + 1], SP[b * 3 + 2]], [SP[c * 3], SP[c * 3 + 1], SP[c * 3 + 2]]]);
  }
  // 2D buckets on (y, z) for +X rays
  const cell = 0.04, buckets = new Map();
  const key2 = (y, z) => (Math.floor(y / cell) * 73856093) ^ (Math.floor(z / cell) * 19349663);
  tris.forEach((t, ti) => {
    const y0 = Math.min(t[0][1], t[1][1], t[2][1]), y1 = Math.max(t[0][1], t[1][1], t[2][1]);
    const z0 = Math.min(t[0][2], t[1][2], t[2][2]), z1 = Math.max(t[0][2], t[1][2], t[2][2]);
    for (let y = Math.floor(y0 / cell); y <= Math.floor(y1 / cell); y++) for (let z = Math.floor(z0 / cell); z <= Math.floor(z1 / cell); z++) {
      const k = (y * 73856093) ^ (z * 19349663); let l = buckets.get(k); if (!l) { l = []; buckets.set(k, l); } l.push(ti);
    }
  });
  const insideSkin = (x, y, z) => {
    const list = buckets.get(key2(y, z)); if (!list) return false;
    let n = 0;
    for (const ti of list) {
      const t = tris[ti];
      const [a, b, c] = t;
      const d = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]);
      if (Math.abs(d) < 1e-12) continue;
      const u = ((y - a[1]) * (c[2] - a[2]) - (z - a[2]) * (c[1] - a[1])) / d;
      const v = ((b[1] - a[1]) * (z - a[2]) - (b[2] - a[2]) * (y - a[1])) / d;
      if (u < 0 || v < 0 || u + v > 1) continue;
      const xh = a[0] + u * (b[0] - a[0]) + v * (c[0] - a[0]);
      if (xh > x) n++;
    }
    return (n & 1) === 1;
  };
  S.labInsideSkin = insideSkin; S.labSkinTris = tris;
  const depthAt = (x, y, z) => {
    let best = 1e9;
    const cx = Math.floor(x / CLOTH.cell), cy = Math.floor(y / CLOTH.cell), cz = Math.floor(z / CLOTH.cell);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const list = S.grid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
      if (!list) continue;
      for (const s of list) { const d = Math.hypot(SP[s * 3] - x, SP[s * 3 + 1] - y, SP[s * 3 + 2] - z); if (d < best) best = d; }
    }
    return best;
  };
  const out = { skinThrough: 0, skinThroughMaxMm: 0, sideFlips: 0, sideFlipMaxMm: 0, insideVerts: 0, insideMids: 0, insideCents: 0, maxDepthMm: 0, worst: [], clothCloth: 0, clothPairs: {} };
  // THE LAW, by parity: skin that was inside a garment's shell at bind and
  // is outside it now; garment points that changed shell against the other
  // garment. Depth is the distance to the nearest facing garment point.
  {
    const shells = S.cloths.map((_, m) => garmentShell(S, m, CW));
    const SN = S.skinN, CN = S.cn, c = CLOTH.cell, reach2 = CLOTH.reach * CLOTH.reach;
    const near = (px, py, pz, nx, ny, nz, only) => {
      let b0 = -1, d0 = reach2;
      const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        const list = S.cgrid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
        if (!list) continue;
        for (const k of list) {
          if (sm[k] !== only) continue;
          if (CN[k * 3] * nx + CN[k * 3 + 1] * ny + CN[k * 3 + 2] * nz < 0.2) continue;
          const ex = CW[k * 3] - px, ey = CW[k * 3 + 1] - py, ez = CW[k * 3 + 2] - pz;
          const d = ex * ex + ey * ey + ez * ez;
          if (d < d0) { b0 = k; d0 = d; }
        }
      }
      return b0 < 0 ? -1 : Math.sqrt(d0);
    };
    const nearSlot = (px, py, pz, nx, ny, nz, only) => {
      let b0 = -1, d0 = reach2;
      const cx = Math.floor(px / c), cy = Math.floor(py / c), cz = Math.floor(pz / c);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        const list = S.cgrid.get(((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791));
        if (!list) continue;
        for (const k of list) {
          if (sm[k] !== only) continue;
          if (CN[k * 3] * nx + CN[k * 3 + 1] * ny + CN[k * 3 + 2] * nz < 0.2) continue;
          const ex = CW[k * 3] - px, ey = CW[k * 3 + 1] - py, ez = CW[k * 3 + 2] - pz;
          const d = ex * ex + ey * ey + ez * ez;
          if (d < d0) { b0 = k; d0 = d; }
        }
      }
      return b0;
    };
    for (let k = 0; k < S.skinIdx.length; k++) {
      const mask = S.coverMask[k]; if (!mask) continue;
      if (S.hidden && S.hidden[k]) continue;               // not drawn: cannot show
      for (let m = 0; m < shells.length; m++) {
        if (!(mask & (1 << m))) continue;
        /* covered = a ray from the skin outward along its normal meets the
         * garment within coverDepth; through = it does not, and the reverse
         * ray meets the garment within liftDepth (that is the depth); neither
         * = beyond an opening, bare skin. */
        {
          const px = SP[k * 3], py = SP[k * 3 + 1], pz = SP[k * 3 + 2], nx = SN[k * 3], ny = SN[k * 3 + 1], nz = SN[k * 3 + 2];
          const up = rayHit(S, m, px, py, pz, nx, ny, nz, CLOTH.coverDepth, nx, ny, nz);
          if (up >= 0) { out.covered = (out.covered || 0) + 1; continue; }
          const reach = exitDepth(S, px, py, pz, -nx, -ny, -nz, CLOTH.liftDepth);
          const down = rayHitOuter(S, m, px, py, pz, -nx, -ny, -nz, reach, nx, ny, nz);
          if (down < 0) { out.edgeUncovered = (out.edgeUncovered || 0) + 1; continue; }
          /* a skin point folded inside another part of her own body (thigh
           * into calf at a full knee bend) is not a surface anyone sees */
          if (insideSkin(px + nx * 0.003, py + ny * 0.003, pz + nz * 0.003)) { out.buried = (out.buried || 0) + 1; continue; }
          out.skinThrough++;
          if (down * 1000 > out.skinThroughMaxMm) out.skinThroughMaxMm = +(down * 1000).toFixed(1);
          if (out.worst.length < 12) out.worst.push(["skin", k, S.clothNames[m], +(down * 1000).toFixed(0), +px.toFixed(2), +py.toFixed(2), +pz.toFixed(2)]);
          continue;
        }
      }
    }

    for (let k = 0; k < S.clothIdx.length; k++) {
      const inb = S.inMask[k], nearb = S.nearMask[k]; if (!inb && !nearb) continue;
      for (let m = 0; m < shells.length; m++) {
        if (m === sm[k]) continue;
        const wasIn = !!(inb & (1 << m)); if (!wasIn && !(nearb & (1 << m))) continue;
        if (wasIn === shells[m].inside(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2])) continue;
        const nb = nearSlot(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2], CN[k * 3], CN[k * 3 + 1], CN[k * 3 + 2], m);
        if (nb < 0 || S.boundary[nb] || S.boundary[k]) { out.edgeFlips = (out.edgeFlips || 0) + 1; continue; }
        out.sideFlips++;
        const d = near(CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2], CN[k * 3], CN[k * 3 + 1], CN[k * 3 + 2], m);
        if (d > 0 && d * 1000 > out.sideFlipMaxMm) out.sideFlipMaxMm = +(d * 1000).toFixed(1);
      }
    }
  }

  const seen = (kind, k, x, y, z) => {
    if (!insideSkin(x, y, z)) return;
    if (kind === 0) out.insideVerts++; else if (kind === 1) out.insideMids++; else out.insideCents++;
    const d = depthAt(x, y, z);
    if (d < 1e8 && d * 1000 > out.maxDepthMm) out.maxDepthMm = +(d * 1000).toFixed(1);
  };
  for (let k = 0; k < S.clothIdx.length; k++) seen(0, k, CW[k * 3], CW[k * 3 + 1], CW[k * 3 + 2]);
  const E = S.edges;
  for (let e = 0; e < E.length; e += 2) { const a = E[e], b = E[e + 1]; seen(1, a, (CW[a * 3] + CW[b * 3]) / 2, (CW[a * 3 + 1] + CW[b * 3 + 1]) / 2, (CW[a * 3 + 2] + CW[b * 3 + 2]) / 2); }
  const T3 = S.tris;
  for (let f = 0; f < T3.length; f += 3) { const a = T3[f], b = T3[f + 1], c = T3[f + 2]; seen(2, a, (CW[a * 3] + CW[b * 3] + CW[c * 3]) / 3, (CW[a * 3 + 1] + CW[b * 3 + 1] + CW[c * 3 + 1]) / 3, (CW[a * 3 + 2] + CW[b * 3 + 2] + CW[c * 3 + 2]) / 3); }
  // cloth against cloth: edges of one garment against triangles of another
  const gridT = new Map();
  const c3 = 0.06;
  for (let f = 0; f < T3.length; f += 3) {
    const a = T3[f], b = T3[f + 1], c = T3[f + 2];
    const xs = [CW[a * 3], CW[b * 3], CW[c * 3]], ys = [CW[a * 3 + 1], CW[b * 3 + 1], CW[c * 3 + 1]], zs = [CW[a * 3 + 2], CW[b * 3 + 2], CW[c * 3 + 2]];
    for (let x = Math.floor(Math.min(...xs) / c3); x <= Math.floor(Math.max(...xs) / c3); x++)
      for (let y = Math.floor(Math.min(...ys) / c3); y <= Math.floor(Math.max(...ys) / c3); y++)
        for (let z = Math.floor(Math.min(...zs) / c3); z <= Math.floor(Math.max(...zs) / c3); z++) {
          const k = (x * 73856093) ^ (y * 19349663) ^ (z * 83492791); let l = gridT.get(k); if (!l) { l = []; gridT.set(k, l); } l.push(f);
        }
  }
  for (let e = 0; e < E.length; e += 2) {
    const a = E[e], b = E[e + 1];
    const p0 = [CW[a * 3], CW[a * 3 + 1], CW[a * 3 + 2]], p1 = [CW[b * 3], CW[b * 3 + 1], CW[b * 3 + 2]];
    const tried = new Set();
    for (let x = Math.floor(Math.min(p0[0], p1[0]) / c3); x <= Math.floor(Math.max(p0[0], p1[0]) / c3); x++)
      for (let y = Math.floor(Math.min(p0[1], p1[1]) / c3); y <= Math.floor(Math.max(p0[1], p1[1]) / c3); y++)
        for (let z = Math.floor(Math.min(p0[2], p1[2]) / c3); z <= Math.floor(Math.max(p0[2], p1[2]) / c3); z++) {
          const list = gridT.get((x * 73856093) ^ (y * 19349663) ^ (z * 83492791)); if (!list) continue;
          for (const f of list) {
            if (tried.has(f)) continue; tried.add(f);
            if (sm[T3[f]] === sm[a]) continue;   // the same garment: a fold is not a clip
            const ta = T3[f], tb = T3[f + 1], tc = T3[f + 2];
            const t = _segTri(p0, p1, [CW[ta * 3], CW[ta * 3 + 1], CW[ta * 3 + 2]], [CW[tb * 3], CW[tb * 3 + 1], CW[tb * 3 + 2]], [CW[tc * 3], CW[tc * 3 + 1], CW[tc * 3 + 2]]);
            if (t >= 0) {
              out.clothCloth++;
              const pk = (S.clothNames[sm[a]] || sm[a]) + " edge through " + (S.clothNames[sm[ta]] || sm[ta]);
              out.clothPairs[pk] = (out.clothPairs[pk] || 0) + 1;
            }
          }
        }
  }
  return out;
}
