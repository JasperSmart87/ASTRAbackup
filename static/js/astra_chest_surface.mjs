/* astra_chest_surface.mjs -- ASTRA_EYE_HAND_FIX (chest-hand half).
 *
 * Hand targets authored in absolute metres (or as Eulers on one model's rest)
 * miss the body once the VRM is stature-scaled or the bust rests change.
 * Contacts are measured on the loaded mesh, in a pose bone's local space, and
 * re-applied from that bone's current matrix so the hand rests on this model's
 * chest surface.
 */
import * as THREE from "three";
import { settings } from "/static/js/astra_settings.mjs?v=eh2";

const GAP = 0.012;
const WEIGHT_FLOOR = 0.22;
const _v = new THREE.Vector3();
const _n = new THREE.Vector3();
const _inv = new THREE.Matrix4();
const _byRig = new WeakMap();

function poseChest(rig, which) {
  if (!rig || !rig.bones) return null;
  if (which === "upperChest") return rig.bones.chestUpper || rig.bones.chest || null;
  return rig.bones.chest || rig.bones.chestUpper || null;
}

function boneIndex(mesh, bone) {
  const bones = mesh.skeleton && mesh.skeleton.bones;
  if (!bones) return -1;
  return bones.indexOf(bone);
}

function collectFront(mesh, bone, cloud) {
  const geo = mesh.geometry;
  const pos = geo && geo.attributes && geo.attributes.position;
  const sk = geo && geo.attributes && geo.attributes.skinIndex;
  const sw = geo && geo.attributes && geo.attributes.skinWeight;
  if (!pos || !sk || !sw) return;
  const bi = boneIndex(mesh, bone);
  if (bi < 0) return;
  mesh.updateWorldMatrix(true);
  bone.updateWorldMatrix(true, false);
  _inv.copy(bone.matrixWorld).invert();
  for (let i = 0; i < pos.count; i++) {
    let w = 0;
    for (let k = 0; k < 4; k++) if (sk.getComponent(i, k) === bi) w += sw.getComponent(i, k);
    if (w < WEIGHT_FLOOR) continue;
    _v.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld).applyMatrix4(_inv);
    if (_v.z <= 0) continue;
    cloud.push(_v.clone());
  }
}

function pick(cloud, pred) {
  const hits = cloud.filter(pred);
  if (!hits.length) return null;
  hits.sort((a, b) => b.z - a.z);
  return hits[0].clone();
}

function estimateNormal(local) {
  _n.set(local.x * 0.15, 0, 1).normalize();
  return _n.clone();
}

/** Measure surface contacts on this model at rest. Safe to call more than once. */
export function setupChestSurface(vrm, rig) {
  if (!settings.eye_hand_fix || !vrm || !rig) return null;
  const chest = poseChest(rig, "chest");
  const upper = poseChest(rig, "upperChest") || chest;
  if (!chest) return null;

  const chestCloud = [];
  const upperCloud = [];
  const scene = vrm.scene || vrm;
  scene.traverse((obj) => {
    if (!obj.isSkinnedMesh || !obj.skeleton || !obj.geometry) return;
    const n = (obj.name || "").toLowerCase();
    if (/hair|eye|iris|lash|brow|tooth|mouth/.test(n)) return;
    collectFront(obj, chest, chestCloud);
    if (upper && upper !== chest) collectFront(obj, upper, upperCloud);
  });

  const cYs = chestCloud.map((p) => p.y).sort((a, b) => a - b);
  const midY = cYs.length ? cYs[Math.floor(cYs.length * 0.45)] : 0;
  const uCloud = upperCloud.length ? upperCloud : chestCloud;
  const uYs = uCloud.map((p) => p.y).sort((a, b) => a - b);
  const uMid = uYs.length ? uYs[Math.floor(uYs.length * 0.55)] : 0;

  const under = pick(chestCloud, (p) => p.y <= midY && Math.abs(p.x) < 0.08)
    || pick(chestCloud, (p) => Math.abs(p.x) < 0.12);
  const across = pick(uCloud, (p) => p.y >= uMid && p.x > 0.02)
    || pick(uCloud, (p) => p.x > 0)
    || pick(uCloud, (p) => p.y >= uMid);
  const leftUnder = pick(chestCloud, (p) => p.y <= midY && p.x > 0.01) || under;
  const rightUnder = pick(chestCloud, (p) => p.y <= midY && p.x < -0.01) || under;

  const rec = {
    underBust: under && { bone: chest, local: under, normal: estimateNormal(under) },
    underLeft: leftUnder && { bone: chest, local: leftUnder, normal: estimateNormal(leftUnder) },
    underRight: rightUnder && { bone: chest, local: rightUnder, normal: estimateNormal(rightUnder) },
    upperAcross: across && { bone: upper, local: across, normal: estimateNormal(across) },
  };
  _byRig.set(rig, rec);
  return rec;
}

function worldContact(spec, gap) {
  if (!spec || !spec.bone || !spec.local) return null;
  spec.bone.updateWorldMatrix(true, false);
  const p = spec.local.clone().applyMatrix4(spec.bone.matrixWorld);
  _n.copy(spec.normal || _n.set(0, 0, 1));
  _n.transformDirection(spec.bone.matrixWorld).normalize();
  p.addScaledVector(_n, gap);
  return p;
}

/**
 * World point a short gap in front of the measured chest surface, or null
 * if the switch is off or this model has no usable front vertices.
 */
export function chestContactWorld(rig, side, region, gap = GAP) {
  if (!settings.eye_hand_fix || !rig) return null;
  const rec = _byRig.get(rig);
  if (!rec) return null;
  let spec = null;
  if (region === "upperChest" || region === "upperAcross") spec = rec.upperAcross;
  else if (region === "underBust") {
    spec = side === "right" ? (rec.underRight || rec.underBust) : (rec.underLeft || rec.underBust);
  } else {
    spec = rec.underBust;
  }
  return worldContact(spec, gap);
}

export default { setupChestSurface, chestContactWorld };
