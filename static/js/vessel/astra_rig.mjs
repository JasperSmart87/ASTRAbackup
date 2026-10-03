/**
 * astra_rig.mjs — rig abstraction + feminine walk cycle for the Astra vessel.
 *
 * Two things make this work on arbitrary GLBs:
 *
 * 1. Bone naming is normalised, so Mixamo / Ready Player Me (Wolf3D),
 *    VRoid (J_Bip_*), Unity humanoid and Blender rigs all map to the same
 *    canonical skeleton.
 *
 * 2. Poses are authored in CHARACTER space, not bone-local space. Each bone
 *    stores its rest orientation relative to the avatar root; every frame we
 *    solve  local = parentWorld⁻¹ · rootWorld · delta · restRelative.
 *    That means "swing the thigh 24° forward" means the same thing on every
 *    rig regardless of how the exporter oriented the bone axes, and a bone
 *    with an identity delta (the feet) keeps its rest orientation in world
 *    space — i.e. the soles stay flat through stance for free.
 *
 * Character space: +Z forward, +Y up, +X to the character's left.
 */
import * as THREE from "three";

/* ------------------------------------------------------------------ *
 * Bone naming
 * ------------------------------------------------------------------ */

function normName(raw) {
  return String(raw || "")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "")
    .replace(/mixamorig/g, "");
}

function sideOf(raw) {
  const s = String(raw || "").toLowerCase();
  if (/(^|[_.\- ])l([_.\- ]|$)/.test(s)) return "left";
  if (/(^|[_.\- ])r([_.\- ]|$)/.test(s)) return "right";
  if (s.includes("left")) return "left";
  if (s.includes("right")) return "right";
  return null;
}

/** Map a raw bone name to a canonical rig key, or null. */
export function classifyBone(raw) {
  const side = sideOf(raw);
  // Strip the side marker BEFORE flattening, so separator-style suffixes
  // ("upper_arm.L", "J_Bip_L_UpperLeg", "Bip01 L Thigh") don't leave a
  // stray "l"/"r" glued onto the joint name.
  const deSided = String(raw || "")
    .toLowerCase()
    .replace(/left|right/g, "")
    .replace(/(^|[_.\- ])[lr]([_.\- ]|$)/g, "$1$2");
  let n = normName(deSided)
    .replace(/^(def|org|mch|ctrl)/, "")
    .replace(/^bip\d*/, "")
    .replace(/j(bip|sec|adj|opt)[clr]?/g, "");

  if (/^(hips?|pelvis)$/.test(n)) return "hips";
  if (/^(spine2|upperchest)$/.test(n)) return "chestUpper";
  if (/^(spine1|chest)$/.test(n)) return "chest";
  if (/^spine$/.test(n)) return "spine";
  if (/^neck$/.test(n)) return "neck";
  if (/^head$/.test(n)) return "head";

  if (!side) return null;
  if (/^(shoulder|clavicle)$/.test(n)) return side + "Shoulder";
  if (/^(upperarm|arm)$/.test(n)) return side + "Arm";
  if (/^(forearm|lowerarm|elbow)$/.test(n)) return side + "ForeArm";
  if (/^(hand|wrist)$/.test(n)) return side + "Hand";
  if (/^(upleg|upperleg|thigh)$/.test(n)) return side + "UpLeg";
  if (/^(leg|lowerleg|shin|calf|knee)$/.test(n)) return side + "Leg";
  if (/^(foot|ankle)$/.test(n)) return side + "Foot";
  if (/^(toebase|toe|toes)$/.test(n)) return side + "Toe";
  if (/^(eye|faceeye)$/.test(n)) return side + "Eye";
  if (/^bust1?$/.test(n)) return side + "Bust1";
  if (/^bust2$/.test(n)) return side + "Bust2";
  return null;
}

/** Bones that should get lagged secondary motion (hair, skirt, coat tails). */
const SECONDARY_RE = /hair|skirt|coat|cloth|tail|ribbon|sleeve|scarf|cape/i;

/* ------------------------------------------------------------------ *
 * Scratch objects (avoid per-frame allocation)
 * ------------------------------------------------------------------ */

const _qDelta = new THREE.Quaternion();
const _qTmp = new THREE.Quaternion();
const _qParent = new THREE.Quaternion();
const _qRoot = new THREE.Quaternion();
const _vA = new THREE.Vector3();
const _vB = new THREE.Vector3();
const _vOut = new THREE.Vector3();
const AX_X = new THREE.Vector3(1, 0, 0);
const AX_Y = new THREE.Vector3(0, 1, 0);
const AX_Z = new THREE.Vector3(0, 0, 1);
const DOWN = new THREE.Vector3(0, -1, 0);

function depthOf(obj) {
  let d = 0;
  let p = obj.parent;
  while (p) {
    d++;
    p = p.parent;
  }
  return d;
}

/* ------------------------------------------------------------------ *
 * Rig
 * ------------------------------------------------------------------ */

export class Rig {
  /**
   * @param {THREE.Object3D} root  avatar root (the group we yaw)
   * @param {THREE.Object3D} model the loaded GLB scene, child of root
   */
  constructor(root, model) {
    this.root = root;
    this.model = model;
    this.bones = {};
    this.records = new Map(); // key -> { bone, restRel, correction, depth }
    this.order = []; // keys, shallowest first
    this.secondary = [];
    this.morphs = { blink: null, smile: null, browUp: null, mouthOpen: null };
    this.legLength = 0.85;
    this.missing = [];
    /**
     * Which character-space X direction each side actually lies on. Measured,
     * never assumed: a mirrored or -Z-forward export would otherwise make the
     * hips sway against the legs and the knees splay outward.
     */
    this.lateral = { left: 1, right: -1 };

    this._collectBones();
    this._collectMorphs();
    this._captureRest();
    this._buildRestCorrections();
  }

  _collectBones() {
    const claimed = new Map();
    this.model.traverse((obj) => {
      if (!obj.name) return;
      const key = classifyBone(obj.name);
      if (key) {
        // Prefer the shallowest / shortest-named candidate: on rigs with
        // helper duplicates (twist bones, IK targets) that is the real joint.
        const prev = claimed.get(key);
        if (
          !prev ||
          depthOf(obj) < depthOf(prev) ||
          (depthOf(obj) === depthOf(prev) && obj.name.length < prev.name.length)
        ) {
          claimed.set(key, obj);
        }
        return;
      }
      // VRoid secondary: J_Sec_* hair/bust/skirt; also cloth-named bones
      if (
        (/^J_Sec_/i.test(obj.name) || SECONDARY_RE.test(obj.name)) &&
        (obj.isBone || obj.type === "Bone" || obj.isObject3D)
      ) {
        if (!this.secondary.includes(obj) && obj !== this.model) {
          this.secondary.push(obj);
        }
      }
    });

    for (const [key, bone] of claimed) this.bones[key] = bone;
    this.secondary = this.secondary.slice(0, 48);

    const wanted = [
      "hips", "spine", "chest", "neck", "head",
      "leftArm", "rightArm", "leftForeArm", "rightForeArm",
      "leftUpLeg", "rightUpLeg", "leftLeg", "rightLeg",
      "leftFoot", "rightFoot",
    ];
    this.missing = wanted.filter((k) => !this.bones[k]);
  }

  _collectMorphs() {
    const meshes = [];
    this.model.traverse((o) => {
      if (o.isMesh && o.morphTargetDictionary && o.morphTargetInfluences) meshes.push(o);
    });
    const bind = (re) => {
      const targets = [];
      for (const mesh of meshes) {
        for (const name in mesh.morphTargetDictionary) {
          if (re.test(name.toLowerCase())) {
            targets.push([mesh, mesh.morphTargetDictionary[name]]);
          }
        }
      }
      if (!targets.length) return null;
      return (v) => {
        const x = Math.max(0, Math.min(1, v));
        for (let i = 0; i < targets.length; i++) {
          targets[i][0].morphTargetInfluences[targets[i][1]] = x;
        }
      };
    };
    this.morphs.blink = bind(/eyeblink|eyesclosed|^blink|fcl_eye_close|eye_close/);
    this.morphs.smile = bind(/mouthsmile|fcl_mth_joy|fcl_all_joy|^smile|mouth_smile/);
    this.morphs.browUp = bind(/browinnerup|browouterup|fcl_brw_joy|brow_up/);
    this.morphs.mouthOpen = bind(/jawopen|mouthopen|fcl_mth_a\b|mouth_a/);
  }

  _captureRest() {
    this.root.updateWorldMatrix(true, true);
    this.root.getWorldQuaternion(_qRoot);
    const rootInv = _qRoot.clone().invert();

    for (const key in this.bones) {
      const bone = this.bones[key];
      const worldQ = new THREE.Quaternion();
      bone.getWorldQuaternion(worldQ);
      this.records.set(key, {
        bone,
        restRel: rootInv.clone().multiply(worldQ), // rest orientation in character space
        correction: new THREE.Quaternion(),
        depth: depthOf(bone),
        localRest: bone.quaternion.clone(),
      });
    }
    this.order = [...this.records.keys()].sort(
      (a, b) => this.records.get(a).depth - this.records.get(b).depth
    );

    for (const bone of this.secondary) {
      const worldQ = new THREE.Quaternion();
      bone.getWorldQuaternion(worldQ);
      bone.userData._restRel = rootInv.clone().multiply(worldQ);
      bone.userData._localRestQ = bone.quaternion.clone();
      bone.userData._phase = Math.random() * Math.PI * 2;
      bone.userData._depth = depthOf(bone);
    }
    this._springs = null; // rebuild on first stepSecondarySpring

    if (this.bones.hips) {
      this.bones.hips.getWorldPosition(_vA);
      this.root.getWorldPosition(_vB);
      this.legLength = Math.max(0.4, _vA.y - _vB.y);
    }
  }

  /** Direction from bone A to bone B, expressed in character space. */
  _dirRel(a, b) {
    if (!a || !b) return null;
    a.getWorldPosition(_vA);
    b.getWorldPosition(_vB);
    const d = _vB.clone().sub(_vA);
    if (d.lengthSq() < 1e-8) return null;
    this.root.getWorldQuaternion(_qRoot);
    return d.applyQuaternion(_qRoot.clone().invert()).normalize();
  }

  /** Lateral (character-space XZ) unit vector pointing away from the spine. */
  _outward(bone) {
    if (!bone || !this.bones.hips) return null;
    bone.getWorldPosition(_vA);
    this.bones.hips.getWorldPosition(_vB);
    const d = _vA.clone().sub(_vB);
    this.root.getWorldQuaternion(_qRoot);
    d.applyQuaternion(_qRoot.clone().invert());
    d.y = 0;
    if (d.lengthSq() < 1e-8) return null;
    return d.normalize();
  }

  _aim(key, childKey, desiredFn) {
    const rec = this.records.get(key);
    if (!rec) return;
    const bone = this.bones[key];
    const child = this.bones[childKey];
    const current = this._dirRel(bone, child);
    if (!current) return;
    const outward = this._outward(bone) || _vOut.set(0, 0, 0);
    const desired = desiredFn(outward).normalize();
    rec.correction.setFromUnitVectors(current, desired);
  }

  /**
   * Detect the rest pose (T / A / relaxed) and build a per-bone correction
   * that lands the avatar in a natural, feminine standing pose:
   * arms hanging close to the body with a soft elbow, narrow stance.
   */
  _buildRestCorrections() {
    for (const side of ["left", "right"]) {
      // Upper arm: hang down, ~9° out from the body.
      this._aim(side + "Arm", side + "ForeArm", (out) =>
        DOWN.clone().addScaledVector(out, 0.16).addScaledVector(AX_Z, -0.02)
      );
      // Forearm: continue down, drift slightly inward and forward (soft elbow).
      this._aim(side + "ForeArm", side + "Hand", (out) =>
        DOWN.clone().addScaledVector(out, 0.10).addScaledVector(AX_Z, 0.20)
      );
      // Thigh: straight down, nudged toward the centreline for a narrow stance.
      this._aim(side + "UpLeg", side + "Leg", (out) =>
        DOWN.clone().addScaledVector(out, -0.045)
      );
      // Shin: straight down under the knee.
      this._aim(side + "Leg", side + "Foot", (out) =>
        DOWN.clone().addScaledVector(out, -0.015)
      );
    }
    // Corrections are absolute character-space orientations, not parent-relative
    // deltas, so a parent's correction must NOT be composed into its child's —
    // pose() already cancels the parent out via parentWorld⁻¹.

    for (const side of ["left", "right"]) {
      const out = this._outward(this.bones[side + "UpLeg"] || this.bones[side + "Arm"]);
      if (out && Math.abs(out.x) > 1e-3) this.lateral[side] = Math.sign(out.x);
    }
    if (this.lateral.left === this.lateral.right) this.lateral.right = -this.lateral.left;
  }

  /**
   * Apply a character-space delta to a bone.
   * @param {string} key
   * @param {number} swing  radians, + = forward (toward +Z)
   * @param {number} roll   radians about the forward axis
   * @param {number} twist  radians about the up axis
   */
  pose(key, swing = 0, roll = 0, twist = 0) {
    const rec = this.records.get(key);
    if (!rec) return;
    _qDelta.setFromAxisAngle(AX_Y, twist);
    _qTmp.setFromAxisAngle(AX_Z, roll);
    _qDelta.multiply(_qTmp);
    _qTmp.setFromAxisAngle(AX_X, -swing); // +X rotation swings a limb backward
    _qDelta.multiply(_qTmp);

    _qDelta.multiply(rec.correction).multiply(rec.restRel);

    this.root.getWorldQuaternion(_qRoot);
    _qDelta.premultiply(_qRoot);

    if (rec.bone.parent) {
      rec.bone.parent.getWorldQuaternion(_qParent);
      _qDelta.premultiply(_qParent.invert());
    }
    rec.bone.quaternion.copy(_qDelta);
    rec.bone.updateWorldMatrix(false, false);
  }

  /**
   * Soft secondary motion (hair/bust/skirt) — spring-damper like UniVRM / zip jiggle.ts
   * drive: { ax, ay, az, walk, phase, yawRate, heelL, heelR, dt }
   */
  stepSecondarySpring(drive) {
    if (!this._springs) {
      this._springs = this.secondary.map((bone) => {
        const name = bone.name || "";
        let kind = "skirt";
        let depth = 0;
        if (/hair/i.test(name)) {
          kind = "hair";
          const m = name.match(/Hair(\d+)/i);
          depth = m ? Math.max(0, parseInt(m[1], 10) - 1) : 0;
        } else if (/bust/i.test(name)) {
          kind = "bust";
          const m = name.match(/Bust(\d+)/i);
          depth = m ? Math.max(0, parseInt(m[1], 10) - 1) : 0;
        } else if (/skirtback|coatsirtback|coatskirtback|butt/i.test(name)) {
          kind = "butt";
        }
        // stiffness / damping from zip jiggle kindParams
        let k = 22, zeta = 0.4, max = 0.35, gain = 1.4, grav = 0.09;
        if (kind === "hair") {
          k = 18 - depth * 2.5; zeta = 0.38; max = 0.45; gain = 1.35; grav = 0.08;
        } else if (kind === "bust") {
          k = 42 - depth * 8; zeta = 0.42; max = 0.2; gain = 1.85; grav = 0.06;
        } else if (kind === "butt") {
          k = 28; zeta = 0.44; max = 0.3; gain = 1.9; grav = 0.1;
        }
        const wn = Math.sqrt(Math.max(6, k));
        return {
          bone,
          kind,
          depth,
          rest: bone.userData._localRest
            ? bone.userData._localRest.clone()
            : bone.quaternion.clone(),
          ox: 0, oy: 0, oz: 0,
          vx: 0, vy: 0, vz: 0,
          stiffness: k,
          damping: 2 * zeta * wn,
          max,
          gain,
          gravity: grav,
        };
      });
      // store local rest euler-ish as quaternion at capture time
      for (const s of this._springs) {
        s.rest = s.bone.userData._localRestQ
          ? s.bone.userData._localRestQ.clone()
          : s.bone.quaternion.clone();
      }
    }

    const dt = Math.min(0.033, Math.max(0.001, drive.dt || 0.016));
    const walk = drive.walk || 0;
    const phase = drive.phase || 0;
    const heelL = drive.heelL || 0;
    const heelR = drive.heelR || 0;
    const heel = Math.max(heelL, heelR);
    const stepKick = Math.sin(phase * 2) * walk;
    const swingKick = Math.sin(phase) * walk;
    const ax = drive.ax || 0;
    const ay = drive.ay || 0;
    const az = drive.az || 0;
    const yawRate = drive.yawRate || 0;

    for (const s of this._springs) {
      let fx = s.gravity * 0.35;
      let fy = 0;
      let fz = 0;
      const g = s.gain;
      const lag = 1 + s.depth * 0.45;
      if (s.kind === "hair") {
        fx += (-ax * 0.85 + yawRate * 0.5) * lag * g;
        fy += (-ay * 0.7 + stepKick * 0.25 + heel * 0.7) * lag * g;
        fz += (-az * 0.95 + swingKick * 0.35 + yawRate * 0.35) * lag * g;
      } else if (s.kind === "bust") {
        const side = /_L_|left/i.test(s.bone.name) ? 1 : -1;
        fx += (-ay * 1.4 + stepKick * 0.55 + heel * 1.5) * lag * g;
        fy += (-ax * 0.28 + side * (heelR - heelL) * 0.45) * lag * g;
        fz += (-az * 0.4 + swingKick * 0.22) * lag * g;
      } else if (s.kind === "butt") {
        const side = /_L_|left/i.test(s.bone.name) ? 1 : -1;
        fx += (-ay * 1.1 + stepKick * 0.5 + heel * 1.2) * lag * g;
        fy += (side * (heelR - heelL) * 0.55 - ax * 0.3) * lag * g;
        fz += (-az * 0.95 + swingKick * 0.4 * side) * lag * g;
      } else {
        fx += (-ax * 0.7 + stepKick * 0.35 + heel * 0.5) * lag * g;
        fy += -ay * 0.35 * lag * g;
        fz += (-az * 0.9 + swingKick * 0.35 + yawRate * 0.4) * lag * g;
      }

      const sx = (-s.stiffness * s.ox - s.damping * s.vx + fx * 2.2);
      const sy = (-s.stiffness * s.oy - s.damping * s.vy + fy * 2.2);
      const sz = (-s.stiffness * s.oz - s.damping * s.vz + fz * 2.2);
      s.vx = (s.vx + sx * dt) * 0.994;
      s.vy = (s.vy + sy * dt) * 0.994;
      s.vz = (s.vz + sz * dt) * 0.994;
      s.ox = Math.max(-s.max, Math.min(s.max, s.ox + s.vx * dt));
      s.oy = Math.max(-s.max * 0.75, Math.min(s.max * 0.75, s.oy + s.vy * dt));
      s.oz = Math.max(-s.max, Math.min(s.max, s.oz + s.vz * dt));

      // Apply as local euler offset on rest quaternion
      _qDelta.setFromEuler(new THREE.Euler(s.ox, s.oy, s.oz, "XYZ"));
      s.bone.quaternion.copy(s.rest).multiply(_qDelta);
      s.bone.updateWorldMatrix(false, false);
    }
  }

  poseSecondary(swing, roll) {
    // legacy path: simple lag
    this.root.getWorldQuaternion(_qRoot);
    for (const bone of this.secondary) {
      const rest = bone.userData._restRel;
      if (!rest) continue;
      const falloff = 1 / (1 + bone.userData._depth * 0.12);
      _qDelta.setFromAxisAngle(AX_X, -swing * falloff);
      _qTmp.setFromAxisAngle(AX_Z, roll * falloff);
      _qDelta.multiply(_qTmp).multiply(rest).premultiply(_qRoot);
      if (bone.parent) {
        bone.parent.getWorldQuaternion(_qParent);
        _qDelta.premultiply(_qParent.invert());
      }
      bone.quaternion.copy(_qDelta);
      bone.updateWorldMatrix(false, false);
    }
  }

  summary() {
    return {
      resolved: Object.keys(this.bones).sort(),
      missing: this.missing,
      secondary: this.secondary.length,
      morphs: Object.keys(this.morphs).filter((k) => !!this.morphs[k]),
      legLength: Number(this.legLength.toFixed(3)),
    };
  }
}

/* ------------------------------------------------------------------ *
 * Feminine gait
 * ------------------------------------------------------------------ *
 *
 * Gait markers that read as female rather than male, per clinical gait
 * analysis: greater transverse pelvic rotation and lateral pelvic tilt,
 * a narrower base of support with the feet close to the midline, higher
 * cadence with a shorter stride, less shoulder excursion, and arms carried
 * closer to the torso with more elbow flexion.
 */
export const GAIT = {
  // Tuned from astra-vessel gait.ts (Endless Reference female walk + Perry 60/40)
  stride: 0.42,        // peak thigh swing, radians
  kneeSwing: 1.12,     // peak knee flexion mid-swing
  kneeStance: 0.16,    // loading-response flex (absorb)
  ankleToeOff: 0.48,
  ankleHeelStrike: 0.18,
  hipTwist: 0.16,      // transverse pelvic rotation (female stronger)
  hipRoll: 0.12,       // lateral pelvic tilt
  shoulderTwist: 0.09, // counter-rotation
  swayAmp: 0.032,      // lateral CoM (m) — not too wide
  bobAmp: 0.022,       // vertical bob 2× per stride
  armSwing: 0.34,
  elbowBase: 0.32,
  elbowSwing: 0.26,
  stanceNarrow: 0.04,  // adduction toward midline
  torsoLean: 0.025,
};

const sq = (x) => x * x;
const pos = (x) => (x > 0 ? x : 0);

/**
 * Write one frame of the walk cycle into the rig.
 *
 * @param {Rig} rig
 * @param {object} o
 *   phase   gait phase in radians (0..2π = one full stride, two steps)
 *   blend   0 = idle, 1 = full walk
 *   t       elapsed seconds (breathing, idle sway)
 *   profile mood action profile (stride/armSwing/lean/headPitch multipliers)
 *   look    optional {yaw, pitch} for head/eye aim
 */
export function poseWalk(rig, o) {
  const g = GAIT;
  const p = o.phase;
  const w = Math.max(0, Math.min(1, o.blend));
  const t = o.t || 0;
  const prof = o.profile || {};
  const strideK = (prof.stride != null ? prof.stride / 0.34 : 1);
  const armK = (prof.armSwing != null ? prof.armSwing / 0.35 : 1);

  const pL = p;
  const pR = p + Math.PI;

  // --- pelvis -------------------------------------------------------
  // Every pose() is an absolute character-space orientation, so ancestor
  // motion does not propagate implicitly — each joint below states the share
  // of the pelvis/torso rotation it should carry.
  const L = rig.lateral.left; // which X direction the left side is on
  const hipTwist = -Math.sin(pL) * g.hipTwist * w * L;
  const hipRoll = -Math.cos(pL) * g.hipRoll * w * L;
  const torsoTwist = Math.sin(pL) * g.shoulderTwist * w * L;
  const breath = Math.sin(t * (1.1 + (prof.breathRate || 0.5))) * 0.012;
  const idleSway = (1 - w) * Math.sin(t * 0.55) * 0.03;

  rig.pose("hips", (prof.lean || 0) * 0.3, hipRoll + idleSway * 0.3 * L, hipTwist);

  // --- spine: counter-rotate against the pelvis ---------------------
  const lean = g.torsoLean + (prof.lean || 0);
  rig.pose("spine", lean * 0.35 + breath * 0.3, hipRoll * 0.45, hipTwist * 0.4);
  rig.pose("chest", lean * 0.2 + breath * 0.5, hipRoll * 0.15, torsoTwist * 0.5);
  rig.pose("chestUpper", -lean * 0.15 + breath, -hipRoll * 0.15, torsoTwist);

  // --- head: hold level, small tracking ------------------------------
  const look = o.look || { yaw: 0, pitch: 0 };
  // The head stabilises on the direction of travel rather than riding the
  // torso, which is what gaze stabilisation does in real walking.
  rig.pose("neck", (prof.headPitch || 0) * 0.4 + look.pitch * 0.35, torsoTwist * 0.15, look.yaw * 0.35 + torsoTwist * 0.25);
  rig.pose("head", (prof.headPitch || 0) * 0.6 + look.pitch * 0.65 - Math.sin(2 * pL) * 0.012 * w, Math.sin(pL) * 0.02 * w * L, look.yaw * 0.65);

  // --- legs ----------------------------------------------------------
  // Sign conventions, all derived from pose(): positive `swing` rotates a
  // bone's distal end toward +Z (forward/up). So for a thigh that is a
  // forward swing; for a knee, flexion sends the shin backward (negative);
  // for an ankle, dorsiflexion is positive and plantarflexion negative.
  for (const [side, ph] of [["left", pL], ["right", pR]]) {
    const s = Math.sin(ph);
    const c = Math.cos(ph);
    const swingPhase = pos(c); // 1 at mid-swing, 0 through stance
    const lat = rig.lateral[side]; // +1 or -1 along character X

    const thigh = s * g.stride * strideK * w;
    // Stance: small absorb after contact (c>0 early stance uses -c); swing: high flex mid-swing
    // Contact when sin~0 and cos~1 for this foot's phase? At ph=0: s=0,c=1 mid-stance-ish.
    // Our ph: s=sin, c=cos. Heel contact approx when s crosses 0 going positive...
    // Keep simple but stronger mid-swing flex + absorb:
    const absorb = pos(-c) * g.kneeStance; // weight accept
    const swingFlex = sq(swingPhase) * g.kneeSwing;
    const knee = (swingFlex + absorb) * w;
    // Plantarflex hard at toe-off, dorsiflex a little at heel strike, and
    // keep the toes up through swing so the foot clears the floor.
    const ankle =
      (-sq(pos(-s)) * g.ankleToeOff + sq(pos(s)) * g.ankleHeelStrike + swingPhase * 0.12) * w;
    // The MTP joint dorsiflexes as the heel lifts.
    const toe = sq(pos(-s)) * g.ankleToeOff * 1.2 * w;

    // Adduction pulls the swing foot toward the midline (narrow female base).
    const adduct = -lat * (g.stanceNarrow + swingPhase * 0.03) * w;

    // The thigh carries the pelvis rotation (it is socketed in it), plus the
    // swing leg follows the pelvic tilt while the stance leg stays vertical.
    rig.pose(side + "UpLeg", thigh, adduct + hipRoll * swingPhase, hipTwist);
    rig.pose(side + "Leg", -knee, 0, 0);
    rig.pose(side + "Foot", ankle, -adduct * 0.5, 0); // identity => sole stays flat
    rig.pose(side + "Toe", toe, 0, 0);
  }

  // --- arms ----------------------------------------------------------
  for (const [side, ph] of [["left", pL], ["right", pR]]) {
    const s = Math.sin(ph);
    const lat = rig.lateral[side];
    const gesture = (o.gesture && o.gesture[side]) || 0;
    const armIdle = (1 - w) * Math.sin(t * 0.8 + (lat > 0 ? 0 : 1.4)) * 0.02;

    rig.pose(side + "Shoulder", -s * 0.05 * w, 0, torsoTwist);
    rig.pose(
      side + "Arm",
      -s * g.armSwing * armK * w + armIdle + gesture,
      lat * (0.03 + 0.02 * w),
      torsoTwist
    );
    // Elbow flexion brings the hand forward and up => positive swing.
    rig.pose(
      side + "ForeArm",
      g.elbowBase * w * 0.6 + pos(-s) * g.elbowSwing * w,
      0,
      torsoTwist - lat * 0.05 * w
    );
    rig.pose(side + "Hand", 0.05 * w, -lat * 0.04, torsoTwist);
  }

  // --- soft tissue + hair/skirt lag -----------------------------------
  // Soft tissue: spring-damper (zip jiggle) when dt provided; else simple lag
  if (o.dt != null && typeof rig.stepSecondarySpring === "function") {
    const heelL = Math.max(0, Math.cos(pL)); // approx stance L
    const heelR = Math.max(0, Math.cos(pR));
    rig.stepSecondarySpring({
      ax: o.accel ? o.accel.x : 0,
      ay: o.accel ? o.accel.y : Math.sin(2 * p) * 0.4 * w,
      az: o.accel ? o.accel.z : 0,
      walk: w,
      phase: p,
      yawRate: o.yawRate || 0,
      heelL: heelL * w,
      heelR: heelR * w,
      dt: o.dt,
    });
  } else {
    rig.poseSecondary(
      -Math.sin(2 * p - 1.1) * 0.10 * w - 0.04 * w + Math.sin(t * 0.9) * 0.012,
      Math.sin(p - 0.8) * 0.06 * w
    );
  }
}

/** Metres travelled per full stride, used to keep the feet from skating. */
export function strideLength(rig, profile) {
  const k = profile && profile.stride != null ? profile.stride / 0.34 : 1;
  return 4 * rig.legLength * Math.sin(GAIT.stride * k);
}

/**
 * Vertical + lateral offsets of the body centre of mass for this frame.
 * The body is highest at mid-stance (twice per stride) and shifts over
 * whichever leg is currently bearing weight (once per stride).
 */
export function bodyOffset(rig, phase, blend) {
  const L = rig ? rig.lateral.left : 1;
  return {
    // Peaks at 0 (mid-stance, leg straight) and dips at double support, so
    // the stance foot never has to sink through the floor.
    y: (Math.cos(2 * phase) - 1) * 0.5 * GAIT.bobAmp * blend,
    x: -Math.cos(phase) * GAIT.swayAmp * blend * L,
  };
}
