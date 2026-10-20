/* astra_hand_clear.mjs -- ASTRA_HAND_CLEAR (batch clipfix): hands and sleeve cuffs stay outside the skirt.
 *
 * Seen live 14 Oct (Jasper's screenshots): standing idle, arms at her sides, the hands and the bell cuffs
 * sink into the skirt at the hips. The skirt springs never collide with hands (astra-hands is bust-only,
 * deliberately: hands pushing skirt panels made them jump), and the Mixamo idle authors the arms at her
 * sides of a slimmer body, so nothing keeps the hand out.
 *
 * Every frame, after pose/reach/lean and before the spring solver: the skirt surface is read off its own
 * spring joints (world positions last frame) in the hand's direction and height. If the wrist (with the
 * cuff's radius) or the fingertips are inside it, the upper arm is swung outward about her forward axis
 * by the smallest angle that clears it (capped, eased in and out). Nothing else is touched; when the hand
 * is above the waist, below the hem, or clear of the skirt, the angle eases back to zero.
 */
import * as THREE from "three";

export const HAND_CLEAR = {
  cuffR: 0.075,     // world m: bell cuff around the wrist (the sleeve hangs wider than the forearm)
  tipR: 0.03,       // world m: fingers
  margin: 0.012,    // world m: air between cloth and cuff/fingers
  maxDeg: 7,   // clipfix3 had 12; with ASTRA_CUFF_DEFORM the cuffs squash instead       // most the arm is swung out
  ease: 8,          // 1/s: how fast the swing follows (no snapping)
  sector: 0.55,     // rad: skirt joints within this azimuth of the hand count
  band: 0.09,       // world m: and within this height of the probe point
};

const _v = new THREE.Vector3(), _w = new THREE.Vector3(), _h = new THREE.Vector3(), _s = new THREE.Vector3(),
  _l = new THREE.Vector3(), _hp = new THREE.Vector3(), _ax = new THREE.Vector3(), _q = new THREE.Quaternion(),
  _pq = new THREE.Quaternion(), _wq = new THREE.Quaternion(), _fw = new THREE.Vector3();

function skirtJoints(vrm, st) {
  if (st.segs) return st.segs;
  const mgr = vrm.springBoneManager; const segs = [];
  if (mgr) for (const j of mgr.joints) {
    const b = j.bone; if (!/Skirt/i.test(b?.name || "")) continue;
    for (const c of b.children) if (/Skirt/i.test(c.name || "")) segs.push([b, c]);
  }
  st.segs = segs; return segs;
}

/* (clipfix2) The skirt as a VOLUME, not a ring at wrist height: every panel segment (joint -> child joint,
 * last frame's world positions), extended HEM_EXT past the tip so the jagged hem counts, is sampled at the
 * probe's height. The radius there, in the probe's direction, is how far out the cloth is; a probe inside
 * that radius anywhere between waist and hem is inside the skirt (outside face, inner face or hem ring). */
const HEM_EXT = 0.04;
const _a = new THREE.Vector3(), _b = new THREE.Vector3();
function skirtR(segs, hips, az, y) {
  let r = 0;
  for (const [b, c] of segs) {
    b.getWorldPosition(_a); c.getWorldPosition(_b);
    let y0 = _a.y, y1 = _b.y;
    const top = Math.max(y0, y1), bot = Math.min(y0, y1) - (c.children.length ? 0 : HEM_EXT);
    if (y > top + 0.01 || y < bot) continue;
    const dy = _b.y - _a.y;
    let t = Math.abs(dy) > 1e-5 ? (y - _a.y) / dy : 0.5; t = Math.max(0, Math.min(1.6, t));
    const px = _a.x + (_b.x - _a.x) * t, pz = _a.z + (_b.z - _a.z) * t;
    const dx = px - hips.x, dz = pz - hips.z;
    let da = Math.atan2(dz, dx) - az; da = Math.atan2(Math.sin(da), Math.cos(da));
    if (Math.abs(da) > HAND_CLEAR.sector) continue;
    const d = Math.hypot(dx, dz) * Math.cos(da);
    if (d > r) r = d;
  }
  return r;
}

export function stepHandClear(vrm, dt, st) {
  const h = vrm && vrm.humanoid; if (!h) return;
  const joints = skirtJoints(vrm, st); if (!joints.length) return;
  const hipsN = h.getRawBoneNode("hips"); if (!hipsN) return;
  vrm.scene.updateMatrixWorld(true);
  hipsN.getWorldPosition(_hp);
  // her forward (VRM faces +Z in her own frame)
  _fw.set(0, 0, 1).applyQuaternion(vrm.scene.getWorldQuaternion(_wq)); _fw.y = 0; _fw.normalize();
  st.out = st.out || {};
  for (const side of ["left", "right"]) {
    const up = h.getRawBoneNode(side + "UpperArm"), lo = h.getRawBoneNode(side + "LowerArm"), hand = h.getRawBoneNode(side + "Hand");
    if (!up || !lo || !hand) continue;
    up.getWorldPosition(_s); hand.getWorldPosition(_h); lo.getWorldPosition(_l);
    const dir = _w.subVectors(_h, _l).normalize();
    let need = 0;   // world m the hand must move outward
    const probe = (px, py, pz, rad) => {
      const dx = px - _hp.x, dz = pz - _hp.z, d = Math.hypot(dx, dz);
      const R = skirtR(joints, _hp, Math.atan2(dz, dx), py); if (!R) return;
      const deficit = R + rad + HAND_CLEAR.margin - d;
      if (deficit > need) need = deficit;
    };
    probe(_l.x + (_h.x - _l.x) * 0.8, _l.y + (_h.y - _l.y) * 0.8, _l.z + (_h.z - _l.z) * 0.8, HAND_CLEAR.cuffR); // cuff bell, above the wrist
    probe(_h.x, _h.y, _h.z, HAND_CLEAR.cuffR);                                                  // wrist + cuff
    for (const [k, r] of [[0.05, 0.04], [0.10, 0.03], [0.15, 0.025]])                           // palm, fingers, tips
      probe(_h.x + dir.x * k, _h.y + dir.y * k, _h.z + dir.z * k, r);
    const L = _s.distanceTo(_h) || 0.5;
    let want = need > 0 ? Math.min(Math.atan2(need, L), HAND_CLEAR.maxDeg * Math.PI / 180) : 0;
    const prev = st.out[side] || 0;
    const a = prev + (want - prev) * Math.min(1, HAND_CLEAR.ease * dt);
    st.out[side] = a;
    if (a < 1e-4) continue;
    // swing outward: rotate about her forward axis, sign so the hand moves away from her midline
    const sgn = side === "left" ? 1 : -1;
    // her left is +X in her own frame -> the hand moves along +right(left side) ; axis = forward, angle sign by side
    _ax.copy(_fw);
    _q.setFromAxisAngle(_ax, sgn * a);
    // test direction: does this move the hand away from hips? if not, flip
    const rel = _v.subVectors(_h, _s).applyQuaternion(_q).add(_s);
    const dBefore = Math.hypot(_h.x - _hp.x, _h.z - _hp.z), dAfter = Math.hypot(rel.x - _hp.x, rel.z - _hp.z);
    if (dAfter < dBefore) _q.setFromAxisAngle(_ax, -sgn * a);
    // world-space rotation into the bone's local: q_local' = parentWorld^-1 * q * parentWorld * q_local
    up.parent.getWorldQuaternion(_pq);
    const inv = _wq.copy(_pq).invert();
    up.quaternion.premultiply(_pq).premultiply(_q).premultiply(inv);
    up.updateMatrixWorld(true);
  }
}

/* ASTRA_SLEEVE_FOLLOW (batch clipfix3): the bell cuffs follow the forearm.
 * The cuff vertices are ~20% weighted to the sleeve spring bones (J_Sec_*_LowerSleeve_01 / TipSleeve_01).
 * When the arm moves (hand-clear swings it out a few degrees, a gesture, a turn) those springs lag and
 * hang, so the cuff wall stays where the wrist was and the hand leaves through its side. After the spring
 * solver, each sleeve bone is eased back toward its rest rotation relative to its parent by `follow`
 * (0 = free spring, 1 = rigid). Only the sleeve bones; skirt, hair and bust springs are untouched. */
export const SLEEVE_FOLLOW = { follow: 0.8 };
const _rq = new THREE.Quaternion();
export function stepSleeveFollow(vrm, st) {
  if (!st.sleeves) {
    st.sleeves = [];
    vrm.scene.traverse((o) => { if (/^J_Sec_[LR]_(Lower|Tip)Sleeve/.test(o.name || "")) st.sleeves.push([o, o.quaternion.clone()]); });
  }
  const k = SLEEVE_FOLLOW.follow;
  for (const [b, rest] of st.sleeves) { b.quaternion.slerp(rest, k); }
  if (st.sleeves.length) for (const [b] of st.sleeves) b.updateMatrixWorld(true);
}

/* ASTRA_CLOTH_LINING (batch clipfix3): inside faces of the sweater and skirt read as the inside.
 * Both are double-sided, and MToon lights the back faces exactly like the front, so looking up into a
 * bell cuff (or under the skirt) the far INNER wall looks like a see-through OUTER wall, and the hand
 * seems to pass through it. Back faces are shaded down to `shade` so an opening reads as an opening. */
export const CLOTH_LINING = { shade: 0.6 };
export function applyClothLining(root) {
  let n = 0;
  root.traverse((o) => {
    if (!o.isMesh || !o.material) return;
    for (const m of (Array.isArray(o.material) ? o.material : [o.material])) {
      if (!m || m.isOutline || m.userData.astraLining || !/(Tops|Bottoms)_\d+_CLOTH/i.test(m.name || "")) continue;
      const prev = m.onBeforeCompile;
      m.onBeforeCompile = (sh, r) => {
        if (prev) prev.call(m, sh, r);
        const f = sh.fragmentShader, i = f.lastIndexOf("}");
        if (i > 0) sh.fragmentShader = f.slice(0, i) + `  if (!gl_FrontFacing) gl_FragColor.rgb *= ${CLOTH_LINING.shade.toFixed(3)};\n` + f.slice(i);
      };
      const key = m.customProgramCacheKey ? m.customProgramCacheKey.bind(m) : () => "";
      m.customProgramCacheKey = () => key() + "|astraLining";
      m.userData.astraLining = 1; m.needsUpdate = true; n++;
    }
  });
  return n;
}
