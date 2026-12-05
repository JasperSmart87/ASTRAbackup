/* astra_pad_motion.mjs -- body_controller_pkg v2 (Wren, 29 Oct 2026). ASTRA_BODY_PAD_MOTION=1 only
 * (and ASTRA_BODY_PAD=1). Off: nothing here is called.
 *
 * Jasper, 29 Oct 2026 12:51 GMT: "We need to also finish the later list": crouch-walk, a real back-step and
 * side-step, a leg-flex jump. There are no clips for these in her rig, so this is a procedural overlay that
 * runs after the VRM driver has posed her for the frame and before the frame is drawn:
 *   - crouch (and crouch-walk): hips lowered, both knees bent by two-bone leg geometry so the feet stay
 *     where the driver put them, soles kept level, torso tipped forward a little for balance;
 *   - side-step: the driver's forward thigh swing is turned into a sideways swing toward the stick;
 *   - jump: crouch, push off, flight (about 20 cm), land on bent knees (jumpProfile, pure).
 * The back-step is not here: locomotion plays the walk cycle in reverse while the stick points back.
 *
 * Every bone write is undone at the start of the next frame (undo()) if the driver did not rewrite the
 * bone itself, so nothing accumulates. Rotations are applied about world axes (her right and forward), so
 * this does not depend on how the rig's bone axes are oriented. This changes how she moves, never what she
 * chose: it only follows the stick and buttons she pressed.
 */

export const MOTION = Object.freeze({
  crouchDrop: 0.76,        // metres the hips come down when crouched (live rig squat for a floor reach)
  crouchWalkSpeed: 0.6,    // m/s top speed while crouched
  crouchRate: 5,           // 1/s blend toward crouched / standing
  leanPerHip: 0.5,         // torso forward per radian of thigh flex
  sideSwing: 0.65,         // sideways swing per radian of the driver's forward swing
  jump: Object.freeze({ crouch: 0.18, launch: 0.08, flight: 0.38, land: 0.22, h: 0.2, dip: 0.12, tuck: 0.07, landDip: 0.1 }),
});

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const smooth = (s) => { s = clamp(s, 0, 1); return s * s * (3 - 2 * s); };

export function jumpSeconds() { const j = MOTION.jump; return j.crouch + j.launch + j.flight + j.land; }

/** Pure. t seconds since TRI -> {phase, lift (root up, m), drop (hips down with feet planted, m), tuck (knee
 *  bend in the air, m of leg shortening), done}. */
export function jumpProfile(t) {
  const j = MOTION.jump;
  let a = j.crouch, b = a + j.launch, c = b + j.flight, e = c + j.land;
  if (!(t >= 0)) t = 0;
  if (t < a) return { phase: "crouch", lift: 0, drop: j.dip * smooth(t / j.crouch), tuck: 0, done: false };
  if (t < b) return { phase: "launch", lift: 0, drop: j.dip * (1 - smooth((t - a) / j.launch)), tuck: 0, done: false };
  if (t < c) { const s = (t - b) / j.flight; return { phase: "flight", lift: 4 * j.h * s * (1 - s), drop: 0, tuck: j.tuck * Math.sin(Math.PI * s), done: false }; }
  if (t < e) { const s = (t - c) / j.land; return { phase: "land", lift: 0, drop: j.landDip * (s < 0.3 ? s / 0.3 : 1 - smooth((s - 0.3) / 0.7)), tuck: 0, done: false }; }
  return { phase: "done", lift: 0, drop: 0, tuck: 0, done: true };
}

/** Pure. Two-bone leg: thigh a, shin b, hip-to-ankle now L0, wanted L1 -> {hip, knee} extra flex (rad, >= 0). */
export function legFlex(a, b, L0, L1) {
  const lo = Math.abs(a - b) + 1e-3, hi = a + b - 1e-4;
  L0 = clamp(L0, lo, hi); L1 = clamp(L1, lo, hi);
  const knee = (L) => Math.acos(clamp((a * a + b * b - L * L) / (2 * a * b), -1, 1));   // interior angle at the knee
  const hip = (L) => Math.acos(clamp((a * a + L * L - b * b) / (2 * a * L), -1, 1));    // thigh off the hip-ankle line
  return { knee: Math.max(0, knee(L0) - knee(L1)), hip: Math.max(0, hip(L1) - hip(L0)) };
}

/** Pure. Her stick in her own frame -> {f, r, side} with side = sideways share 0..1. */
export function stickLocal(x, y) {
  const f = Number(y) || 0, r = Number(x) || 0, m = Math.abs(f) + Math.abs(r);
  return { f, r, side: m > 1e-6 ? Math.abs(r) / m : 0 };
}

/** Her right and forward axes for a yaw (she faces (sin yaw, 0, cos yaw)). */
export function axesFor(yaw) {
  return { right: { x: Math.cos(yaw), y: 0, z: -Math.sin(yaw) }, fwd: { x: Math.sin(yaw), y: 0, z: Math.cos(yaw) } };
}

/**
 * The overlay. THREE is passed in (the page's copy) so node tests can use a stub-free three build.
 * bones: the driver's raw bones by rig name (leftUpLeg, leftLeg, leftFoot, rightUpLeg, rightLeg, rightFoot, spine).
 */
export function createPadMotion(THREE) {
  const st = { crouch: 0, undo: [], lens: null };
  const qd = new THREE.Quaternion(), pq = new THREE.Quaternion(), pqi = new THREE.Quaternion();
  const ax = new THREE.Vector3(), va = new THREE.Vector3(), vb = new THREE.Vector3(), vc = new THREE.Vector3();

  function rotWorld(bone, axis, angle) {
    if (!bone || !Number.isFinite(angle) || Math.abs(angle) < 1e-5) return;
    if (!st.undo.some((u) => u.bone === bone)) st.undo.push({ bone, before: bone.quaternion.clone(), after: null });
    ax.set(axis.x, axis.y, axis.z).normalize();
    qd.setFromAxisAngle(ax, angle);
    if (bone.parent) { bone.parent.updateWorldMatrix(true, false); bone.parent.getWorldQuaternion(pq); } else pq.identity();
    pqi.copy(pq).invert();
    bone.quaternion.premultiply(pqi.multiply(qd).multiply(pq));   // = pq^-1 * qd * pq, applied in parent space
    bone.updateMatrixWorld(true);
  }

  /** Put back what the last frame added, unless the driver already wrote the bone again this frame. */
  function undo() {
    for (const u of st.undo) if (u.after && u.bone.quaternion.angleTo(u.after) < 1e-6) u.bone.quaternion.copy(u.before);
    st.undo = [];
  }

  function legLens(bones) {
    if (st.lens) return st.lens;
    const out = {};
    for (const s of ["left", "right"]) {
      const h = bones[s + "UpLeg"], k = bones[s + "Leg"], f = bones[s + "Foot"];
      if (!h || !k || !f) return null;
      h.getWorldPosition(va); k.getWorldPosition(vb); f.getWorldPosition(vc);
      out[s] = { a: va.distanceTo(vb), b: vb.distanceTo(vc) };
    }
    st.lens = out;
    return out;
  }

  /**
   * Per frame, after the driver. s: {dt, yaw, crouch (bool or 0..1), moving (bool), stick {x,y}, jump (profile|null)}.
   * Returns {drop, lift} for the root (the page applies them to root.position.y).
   */
  function apply(bones, s) {
    const dt = Math.max(0, Math.min(0.1, s.dt || 0));
    const want = (typeof s.crouch === "number") ? Math.max(0, Math.min(1, s.crouch)) : (s.crouch ? 1 : 0);
    st.crouch += (want - st.crouch) * Math.min(1, MOTION.crouchRate * dt);
    if (st.crouch < 1e-3) st.crouch = 0;
    const jp = s.jump || null;
    const drop = st.crouch * MOTION.crouchDrop + (jp ? jp.drop : 0);
    const tuck = jp ? jp.tuck : 0;
    const out = { drop, lift: jp ? jp.lift : 0, crouch: st.crouch };
    if (!bones) return out;
    const lens = legLens(bones);
    const { right, fwd } = axesFor(s.yaw || 0);
    const up = { x: 0, y: 1, z: 0 };
    const loc = stickLocal(s.stick && s.stick.x, s.stick && s.stick.y);
    let hipMax = 0;
    for (const side of ["left", "right"]) {
      const h = bones[side + "UpLeg"], k = bones[side + "Leg"], f = bones[side + "Foot"];
      if (!h || !k || !f || !lens) continue;
      // side-step: the driver's forward swing becomes a swing toward the stick
      if (s.moving && loc.side > 0.05) {
        h.getWorldPosition(va); k.getWorldPosition(vb);
        vb.sub(va).normalize();
        const sw = Math.atan2(vb.x * fwd.x + vb.z * fwd.z, -vb.y);
        const w = loc.side;
        rotWorld(h, right, sw * w);                                            // take that much forward swing out
        rotWorld(h, fwd, sw * w * MOTION.sideSwing * Math.sign(loc.r));        // and swing it sideways instead
      }
      // crouch / jump: shorten the hip-to-ankle line by the drop (feet planted) or the tuck (feet lifted)
      const shorten = drop + tuck;
      if (shorten > 1e-4) {
        h.getWorldPosition(va); f.getWorldPosition(vc);
        const L0 = va.distanceTo(vc);
        const vert = va.y - vc.y, horiz = Math.sqrt(Math.max(0, L0 * L0 - vert * vert));
        const L1 = drop > 1e-4 ? Math.sqrt(horiz * horiz + Math.max(0.05, vert - drop) ** 2) - tuck : L0 - tuck;
        const fl = legFlex(lens[side].a, lens[side].b, L0, L1);
        rotWorld(h, right, -fl.hip);              // thigh forward
        rotWorld(k, right, fl.knee);              // knee bends, foot goes back under her
        rotWorld(f, right, -(fl.knee - fl.hip));  // sole stays level
        hipMax = Math.max(hipMax, fl.hip);
      }
    }
    if (hipMax > 0 && bones.spine) rotWorld(bones.spine, right, hipMax * MOTION.leanPerHip);
    for (const u of st.undo) u.after = u.bone.quaternion.clone();
    return out;
  }

  return { apply, undo, _st: st };
}
