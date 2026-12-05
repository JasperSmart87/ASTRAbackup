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
import { normalizedBonesOn } from "/static/js/astra_vrm_humanoid.mjs";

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
  // Bust bones are deliberately NOT classified. They used to map to
  // leftBust1/rightBust2, which claimed them as canonical joints — and nothing
  // ever poses those keys, so on VRoid rigs (J_Sec_L_Bust1/2) the chest was
  // rigid while the spring solver had a "bust" profile sitting unused. Leaving
  // them unclassified lets them fall through to the secondary list, which is
  // where the soft-tissue simulation actually runs.
  return null;
}

/** Bones that should get lagged secondary motion (hair, skirt, coat tails). */
const SECONDARY_RE = /hair|skirt|coat|cloth|tail|ribbon|sleeve|scarf|cape/i;

/**
 * Max secondary bones simulated per frame. VRoid long/twin-tail hairstyles
 * routinely export 120+ hair bones; the old cap of 48 left most of the hair
 * frozen. The spring step is a handful of scalar ops per bone, so this is
 * cheap — it is the bone-matrix upload that costs, and that happens anyway.
 */
const SECONDARY_LIMIT = 256;

/* ------------------------------------------------------------------ *
 * Scratch objects (avoid per-frame allocation)
 * ------------------------------------------------------------------ */

const _qDelta = new THREE.Quaternion();
const _qTmp = new THREE.Quaternion();
const _qParent = new THREE.Quaternion();
const _qRoot = new THREE.Quaternion();
const _qFollow = new THREE.Quaternion();
const _qFollowB = new THREE.Quaternion();
const _qN1 = new THREE.Quaternion();
const _qN2 = new THREE.Quaternion();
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
   * @param {object} [opts]
   * @param {Object<string,THREE.Object3D>} [opts.boneMap]
   *        Explicit canonical-key → bone mapping, bypassing name matching.
   *        A VRM carries an authoritative humanoid map in its extension, so
   *        there is no reason to guess from bone names when one is available.
   */
  constructor(root, model, opts = {}) {
    this.root = root;
    this.model = model;
    this._boneMap = opts.boneMap || null;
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
    // An explicit map wins outright, but secondary (hair/skirt/cloth) bones are
    // still collected by traversal below — no rig format enumerates those.
    if (this._boneMap) {
      for (const key in this._boneMap) {
        if (this._boneMap[key]) claimed.set(key, this._boneMap[key]);
      }
    }
    const mapped = new Set(claimed.values());
    this.model.traverse((obj) => {
      if (!obj.name) return;
      if (mapped.has(obj)) return;
      const key = this._boneMap ? null : classifyBone(obj.name);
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
      // VRoid secondary: J_Sec_* hair/bust/skirt; also cloth-named bones.
      // BONES ONLY. The old test ended in `|| obj.isObject3D`, which is true
      // for literally every node — so on Ready Player Me the `Wolf3D_Hair`
      // SkinnedMesh itself was being fed to the spring solver and having its
      // object transform rotated every frame. Harmless on a skinned mesh
      // (skinning ignores it) but it would swing a rigid hair mesh bodily off
      // the head, and it wasted a slot in the budget.
      if (
        (obj.isBone || obj.type === "Bone") &&
        (/^J_Sec_/i.test(obj.name) || SECONDARY_RE.test(obj.name))
      ) {
        if (!this.secondary.includes(obj) && obj !== this.model) {
          this.secondary.push(obj);
        }
      }
    });

    for (const [key, bone] of claimed) this.bones[key] = bone;
    // Keep the shallowest bones when we have to truncate: those are the roots
    // of each hair strand / skirt panel, so a long VRoid hairstyle still swings
    // from the scalp instead of going rigid. The old flat slice(0,48) took
    // traversal order, which on twin-tails spent the whole budget on one strand
    // and left the rest of the head static.
    this.secondary.sort((a, b) => depthOf(a) - depthOf(b));
    this.secondary = this.secondary.slice(0, SECONDARY_LIMIT);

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

    // Length of the leg chain that actually swings: hip joint -> knee -> ankle.
    //
    // This used to be `hipsWorldY - rootWorldY`, i.e. PELVIS HEIGHT above the
    // floor. That is not the same thing -- it includes the ankle's own height
    // and the pelvis-to-hip-joint drop, and on this model it overestimates the
    // swinging chain by 16% (0.9645 m against a measured 0.829 m).
    //
    // `strideLength()` is 4 * legLength * sin(thigh swing), and locomotion
    // advances the gait phase by ground travelled divided by that. Inflating it
    // by 16% means the body covers 16% more ground per cycle than the legs
    // actually sweep, and the planted foot has to slide forward to make up the
    // difference -- which is precisely the "walking but dragged" look.
    const _hipJ = this.bones.leftUpLeg || this.bones.rightUpLeg;
    const _kneeJ = this.bones.leftLeg || this.bones.rightLeg;
    const _ankJ = this.bones.leftFoot || this.bones.rightFoot;
    if (_hipJ && _kneeJ && _ankJ) {
      _hipJ.getWorldPosition(_vA);
      _kneeJ.getWorldPosition(_vB);
      _ankJ.getWorldPosition(_vOut);
      this.legLength = Math.max(0.4, _vA.distanceTo(_vB) + _vB.distanceTo(_vOut));
    } else if (this.bones.hips) {
      this.bones.hips.getWorldPosition(_vA);
      this.root.getWorldPosition(_vB);
      this.legLength = Math.max(0.4, _vA.y - _vB.y);
    }

    /**
     * Height of the ankle above the root when the sole is flat on the floor.
     * The foot IK plants the ANKLE bone, not the sole, so targeting y=0 drags
     * the whole foot ~1.5 cm through the ground on every stance phase
     * (measured: rest ankle sits at 0.12 m, stance bottomed out at 0.107 m).
     * Targeting this value instead keeps the sole on the floor.
     */
    this.ankleRestY = 0.0;
    const feet = [this.bones.leftFoot, this.bones.rightFoot].filter(Boolean);
    if (feet.length) {
      this.root.getWorldPosition(_vB);
      this.ankleRestY = Math.min(
        ...feet.map((f) => {
          f.getWorldPosition(_vA);
          return _vA.y - _vB.y;
        })
      );
    }
  }

  /**
   * A point defining the hand's long axis: the middle finger's first joint if
   * the rig has named fingers, otherwise the mean of the wrist's direct
   * children. Finger bones are not classified as rig joints (see
   * `classifyBone`), so this cannot be looked up in `this.bones`.
   */
  _handAxisRef(handBone) {
    if (!handBone) return null;
    let mid = null;
    handBone.traverse((o) => {
      if (!mid && o !== handBone && /middle/i.test(o.name || "")) mid = o;
    });
    if (mid) return mid;
    const kids = handBone.children || [];
    if (!kids.length) return null;
    const mean = new THREE.Vector3();
    for (const k of kids) {
      k.getWorldPosition(_vA);
      mean.add(_vA);
    }
    mean.multiplyScalar(1 / kids.length);
    return { getWorldPosition: (v) => v.copy(mean) };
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

  /**
   * @param {string} key
   * @param {string|THREE.Object3D|{getWorldPosition:Function}} childRef
   *        A rig key, or any object that can report a world position — finger
   *        bones are deliberately unclassified, so the hand aim cannot go
   *        through `this.bones`.
   */
  _aim(key, childRef, desiredFn) {
    const rec = this.records.get(key);
    if (!rec) return;
    const bone = this.bones[key];
    const child = typeof childRef === "string" ? this.bones[childRef] : childRef;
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
    // ASTRA_ROOM_NORMALIZED_BONES: identity rest is VRM 1.0 T-pose (left arm
    // along +X, right along -X). Measuring bone-to-child at construction can
    // see a hanging *position* (copied from the raw bind) with an identity
    // *rotation*, so _aim writes an identity correction and pose(0) is a
    // T-pose. Hang is a fixed roll about character forward (Z): 75 deg leaves
    // ~15 deg of easy abduction. Right-hand rule: -75 takes +X toward -Y.
    // Off: keep the measured _aim from the raw rest, as today.
    const nbHang = normalizedBonesOn();
    const NB_ARM_HANG_ROLL = 75 * Math.PI / 180;
    for (const side of ["left", "right"]) {
      if (nbHang) {
        const roll = side === "left" ? -NB_ARM_HANG_ROLL : NB_ARM_HANG_ROLL;
        for (const suffix of ["Arm", "ForeArm", "Hand"]) {
          const rec = this.records.get(side + suffix);
          if (rec) rec.correction.setFromAxisAngle(AX_Z, roll);
        }
      } else {
      // Upper arm: hang down, ~9° out from the body.
      this._aim(side + "Arm", side + "ForeArm", (out) =>
        DOWN.clone().addScaledVector(out, 0.16).addScaledVector(AX_Z, -0.02)
      );
      // Forearm: continue down, drift slightly inward and forward (soft elbow).
      this._aim(side + "ForeArm", side + "Hand", (out) =>
        DOWN.clone().addScaledVector(out, 0.10).addScaledVector(AX_Z, 0.20)
      );
      // Hand: continue the forearm's line.
      //
      // Every other limb bone gets a rest correction here; the hand did not,
      // so its `correction` stayed identity while the forearm was aimed DOWN.
      // pose() is a delta from (correction * restRel), so `pose(hand, 0,0,0)`
      // left the hand at its raw A-pose orientation hanging off a forearm that
      // had been rotated to vertical -- a measured 89 deg wrist break in EVERY
      // pose (idle 89.0, walk 87.7, wave 92.6, point 84.3). The same desired
      // direction as the forearm above is deliberate: it makes a zero-delta
      // hand pose mean "straight wrist".
      this._aim(side + "Hand", this._handAxisRef(this.bones[side + "Hand"]), (out) =>
        DOWN.clone().addScaledVector(out, 0.10).addScaledVector(AX_Z, 0.20)
      );
      } // end !nbHang measured arm/hand aim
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
   * Pose a bone as a deviation from its parent's CURRENT direction, instead of
   * from a fixed character-space rest.
   *
   * pose() writes an absolute character-space orientation. That is correct for
   * proximal joints -- a shoulder's "swing 0.3" means the same thing wherever
   * the spine happens to be -- but it is wrong for the wrist, because where the
   * hand should point depends entirely on where the forearm ended up. When a
   * recipe runs two-bone IK to put the hand at the chin and then poses the hand
   * absolutely, the hand keeps pointing down the body while the forearm points
   * up at the face. Measured on the recipe poses: think 106.7 deg, guard 102.2,
   * shy 97.0, handsHips 95.7 -- against ~15 deg for a relaxed human wrist.
   *
   * Base orientation here is parentWorld * localRest, i.e. "continue the chain
   * exactly as the artist rigged it". The delta keeps its character-space
   * meaning (+swing = forward) so authored recipe values still read the same.
   */
  poseFollow(key, swing = 0, roll = 0, twist = 0) {
    const rec = this.records.get(key);
    if (!rec) return;
    _qDelta.setFromAxisAngle(AX_Y, twist);
    _qTmp.setFromAxisAngle(AX_Z, roll);
    _qDelta.multiply(_qTmp);
    _qTmp.setFromAxisAngle(AX_X, -swing);
    _qDelta.multiply(_qTmp);

    this.root.getWorldQuaternion(_qRoot);
    if (rec.bone.parent) rec.bone.parent.getWorldQuaternion(_qParent);
    else _qParent.identity();

    // local = parent⁻¹ · root · delta · root⁻¹ · parent · localRest
    _qFollow.copy(_qParent).invert().multiply(_qRoot).multiply(_qDelta);
    _qFollowB.copy(_qRoot).invert().multiply(_qParent).multiply(rec.localRest);
    rec.bone.quaternion.copy(_qFollow.multiply(_qFollowB));
    rec.bone.updateWorldMatrix(false, false);
  }

  /**
   * Add a character-space rotation ON TOP of whatever this bone already holds
   * this frame.
   *
   * pose() and poseFollow() both REPLACE a bone's orientation, which is right
   * for a pose but fatal for an additive layer -- a gesture that wrote through
   * pose() would erase the walk or the held pose underneath it. nudge()
   * composes instead, so L2 gestures ride on top of whatever L0 produced.
   */
  nudge(key, swing = 0, roll = 0, twist = 0) {
    const rec = this.records.get(key);
    if (!rec) return;
    if (!swing && !roll && !twist) return;
    _qDelta.setFromAxisAngle(AX_Y, twist);
    _qTmp.setFromAxisAngle(AX_Z, roll);
    _qDelta.multiply(_qTmp);
    _qTmp.setFromAxisAngle(AX_X, -swing);
    _qDelta.multiply(_qTmp);

    this.root.getWorldQuaternion(_qRoot);
    // worldNew = root · delta · root⁻¹ · worldCurrent
    _qN1.copy(_qRoot).multiply(_qDelta);
    _qN2.copy(_qRoot).invert();
    _qN1.multiply(_qN2);
    rec.bone.getWorldQuaternion(_qN2);
    _qN2.premultiply(_qN1);
    if (rec.bone.parent) {
      rec.bone.parent.getWorldQuaternion(_qParent);
      _qN2.premultiply(_qParent.invert());
    }
    rec.bone.quaternion.copy(_qN2).normalize();
    rec.bone.updateWorldMatrix(false, false);
  }

  /**
   * Rotate a bone about its own long axis (its direction toward `childRef`).
   *
   * Turning the palm over is pronation/supination, and that happens in the
   * FOREARM -- the radius crosses over the ulna -- not at the wrist. A recipe
   * that asks for palm-up by twisting the hand bone gets a visibly broken
   * wrist instead of an open palm (`offer` measured 60.8 deg with the rest of
   * the chain already correct). Routing the twist here turns the whole forearm
   * and leaves the wrist straight, which is what a real arm does.
   */
  twistAxial(key, childRef, radians) {
    const rec = this.records.get(key);
    if (!rec || !radians) return;
    const child = typeof childRef === "string" ? this.bones[childRef] : childRef;
    if (!child) return;
    rec.bone.getWorldPosition(_vA);
    child.getWorldPosition(_vB);
    _vOut.subVectors(_vB, _vA);
    if (_vOut.lengthSq() < 1e-8) return;
    _vOut.normalize();
    _qTmp.setFromAxisAngle(_vOut, radians); // world-space long axis
    rec.bone.getWorldQuaternion(_qDelta);
    _qDelta.premultiply(_qTmp);
    if (rec.bone.parent) {
      rec.bone.parent.getWorldQuaternion(_qParent);
      _qDelta.premultiply(_qParent.invert());
    }
    rec.bone.quaternion.copy(_qDelta).normalize();
    rec.bone.updateWorldMatrix(false, true);
  }

  /**
   * Like pose(), but skips hang correction. Used for high-five forearm so the
   * soft-elbow rest aim does not fold the hand into the face on side view.
   */
  poseNoCorrection(key, swing = 0, roll = 0, twist = 0) {
    const rec = this.records.get(key);
    if (!rec) return;
    _qDelta.setFromAxisAngle(AX_Y, twist);
    _qTmp.setFromAxisAngle(AX_Z, roll);
    _qDelta.multiply(_qTmp);
    _qTmp.setFromAxisAngle(AX_X, -swing);
    _qDelta.multiply(_qTmp);

    _qDelta.multiply(rec.restRel);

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
      ankleRestY: Number(this.ankleRestY.toFixed(3)),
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
  // Female walk (Perry 60/40 + readable web avatar amplitudes).
  // Prior values were too small on VRoid: looked like a stiff shuffle.
  // Peak thigh swing. 0.52 rad put the geometric stride at 2.16 m on a 1.58 m
  // avatar — a stride two thirds of her own height again. Clinical stride is
  // ~0.75 x stature, so 1.19 m here; 0.32 rad lands there.
  // Peak thigh swing. Reducing this to chase a "clinical" stride length was a
  // mistake: what actually matters is that the feet SWEEP as far relative to
  // the hips as the body travels per cycle, and shrinking the thigh shrinks the
  // sweep. Measured foot-sweep / distance-per-cycle must be 1.0; at 0.32 rad it
  // was 0.63, i.e. the planted foot slid 37% of every stride.
  // ...and 0.52 was still short, which showed up as CADENCE rather than as
  // stride: 161 steps/min against a clinical 110-125. Cadence is speed over
  // stride, so a stride 25% short of what her legs can cover is a scurry at
  // any speed. 0.62 puts travel-per-cycle at 1.14 m — step length 0.57 m —
  // and cadence at 139.
  //
  // Measured over three probe runs each, after the foot-plant fixes (before
  // them the IK noise was larger than the effect being measured):
  //
  //             cadence  step len  step/stature  plant slip  penetration
  //     0.52      161     0.486       0.31         0.191      -0.0057
  //     0.62      139     0.569       0.37         0.002      -0.0040
  //     0.66      131     0.601       0.39        -0.031       0.0000
  //     0.70      123     0.631       0.41         0.009      -0.0059
  //     0.74      119     0.660       0.43         0.052      -0.0084
  //
  // Above 0.8 it breaks down: cruise is no longer sustainable (0.91 m/s
  // against a commanded 1.21) and the foot starts dipping through the floor.
  //
  // WHY 0.62 AND NOT 0.70. 0.70 is what the numbers want — step length lands
  // on 0.41 x stature, the figure the literature gives, and cadence 123 sits
  // inside the clinical 110-125. Jasper watched both and called 0.70 REACHING.
  // He is right and the table is not wrong: 0.41 x stature comes from adult
  // human proportions, and this is a stylised VRoid body whose legs are long
  // for its height, so matching the ratio overshoots what the silhouette can
  // carry. The cost is honest and accepted: cadence 139 is above the clinical
  // band. If you are tempted to "correct" this back toward 0.70 on the
  // strength of the numbers, watch a side strip at 1x first — that is the
  // gate that chose this value, and it outranks the table.
  //
  // Plant slip is flat across 0.62-0.74 (0.002 / -0.031 / 0.009), so this is
  // purely a look-versus-cadence trade and not a stability one. 0.66 is the
  // middle if the cadence ever needs pulling back toward the band.
  //
  // NOTE the gait probe's own `strideLength` and `dutyFactor` DISAGREE with
  // this and get worse as the stride grows. They are artifacts: its contact
  // test requires vertical speed < 0.25 m/s, a longer stride moves the foot
  // faster at heel strike and toe-off, and a single stance is split into
  // several "plants" — 2.4x at 0.52 and 3.5x at 0.70, with 34-36% of
  // genuinely-low frames rejected on velocity in both. Its stanceSlip is
  // measured between consecutive contact frames and is far less affected;
  // that improved 25%. Fix the detector before trusting those two numbers.
  stride: 0.62,        // peak thigh swing, radians

  /* --- gait cycle convention -------------------------------------------
   * Everything below is expressed as a fraction of ONE STRIDE measured from
   * the left heel strike, because that is the only frame of reference the
   * foot IK and the FK cycle can share. They previously each had their own
   * idea of when a foot was down — `stanceWeights` declared left stance over
   * cycle fraction 0.00-0.60 while the FK foot was actually on the floor over
   * 0.15-0.80. The IK therefore grabbed the foot mid-swing, pinned it to a
   * world point it could not reach, and dragged it: measured stance slip
   * 0.61 m/s against a 1.27 m/s walk, i.e. the planted foot skating at half
   * body speed. Both sides now derive from these two numbers.
   */
  heelStrike: 0.25,    // left heel strike, cycle fraction (= peak hip flexion)
  duty: 0.62,          // stance fraction (Perry: 0.60-0.62 at comfortable speed)

  /* Knee flexion is three overlapping events, not one sinusoid. The old
   * `sq(pos(cos p))` peaked with the thigh VERTICAL, which lifts the foot
   * straight up underneath her — a goose step, measured at 0.27 m of ankle
   * clearance. Peak flexion belongs just after toe-off, while the thigh is
   * still behind, so the heel flicks up behind her and the knee is already
   * extending by the time the foot passes the stance leg. */
  kneeLoad: 0.30,      // loading response, peaks ~15% of cycle
  kneePreSwing: 0.60,  // knee unloads and folds before toe-off
  kneeSwing: 0.80,     // peak swing flexion, ~73% of cycle (tuned to clearance)
  kneeStance: 0.18,    // retained: idle/legacy callers
  ankleToeOff: 0.52,
  ankleHeelStrike: 0.2,
  hipTwist: 0.18,      // transverse pelvic rotation (female stronger)
  /**
   * Trunk flexion/extension amplitude over the stride, radians, at TWICE step
   * frequency. Sized against Mixamo by the animation vet — see the note in
   * poseWalk. 0 restores the old constant-lean behaviour.
   *
   * Swept with the vet reading trunk pitch range against the same mocap clip
   * on this skeleton (target 4.4 deg):
   *
   *     amp   0     0.05   0.09   0.13   0.18
   *     range 0.8   1.7    2.7    3.6    4.9   deg
   *
   * Linear, so 0.16 lands on 4.4. Nothing else moved across the sweep — floor
   * contact, hip bob and plant slip were flat to three decimals, and the
   * spine-snap figure rose only 0.02 -> 0.20 deg against a limit of 8.
   */
  torsoPitchAmp: 0.16,
  hipRoll: 0.13,       // lateral pelvic tilt
  shoulderTwist: 0.11, // counter-rotation
  swayAmp: 0.036,      // lateral CoM (m)
  // Clinical vertical COM excursion is ~0.03 x stature (~0.047 m here);
  // measured 0.020 with 0.026. Rollover now gives the legs the length margin
  // to carry a deeper bob without the feet having to leave the floor.
  bobAmp: 0.040,       // vertical bob 2× per stride
  armSwing: 0.42,
  elbowBase: 0.36,
  elbowSwing: 0.32,
  // Adduction toward the midline. A feminine walk is narrower than a male one,
  // but 0.035 rad collapsed the base of support to a measured 3 mm -- both feet
  // on one line, which reads as a catwalk strut, not a walk. Clinical step
  // width is 0.08-0.10 m (~0.075 m at this stature); 0.010 lands near that.
  stanceNarrow: 0.010, // adduction toward midline
  torsoLean: 0.03,
  /* Standing height is hips = leg length exactly, so a straight leg reaches the
   * floor with ZERO slack. Any step at all then puts the planted foot further
   * from the hip than the leg can reach, the IK solves short, and the foot is
   * dragged along with the body -- measured ankle slip 1.17 m/s against a
   * 1.25 m/s walk, i.e. the plant barely holding at all. Real walkers carry a
   * few centimetres of knee flexion through stance for exactly this reason. */
  walkCrouch: 0.045,   // metres the pelvis rides low while walking
  // Ratio of real foot sweep to the straight-leg prediction, from measurement.
  kneeFlexSweep: 0.59,
};

const sq = (x) => x * x;
const pos = (x) => (x > 0 ? x : 0);

/**
 * Smooth bump on the gait cycle: 1 at `c`, falling off over `w`, wrapping
 * across the 0/1 seam so a swing event straddling heel strike stays C-infinity
 * continuous. A piecewise curve here would put a corner in the knee angle and
 * the hips would take a measurable jolt through it.
 */
function cbump(f, c, w) {
  let d = Math.abs(f - c);
  if (d > 0.5) d = 1 - d;
  const x = d / w;
  return Math.exp(-x * x);
}

/** Cycle fraction (0..1) of a gait phase in radians. */
export function cycleFraction(phase) {
  const TAU2 = Math.PI * 2;
  return (((phase % TAU2) + TAU2) % TAU2) / TAU2;
}

/**
 * Progress through this leg's stance: 0 at heel strike, 1 at toe-off,
 * -1 while the leg is swinging. Drives foot rollover.
 */
export function stanceProgress(f, start) {
  let s = f - start;
  if (s < 0) s += 1;
  if (s > GAIT.duty) return -1;
  return s / GAIT.duty;
}

/**
 * Stance weight for one leg at cycle fraction `f`.
 * `start` is that leg's heel strike as a cycle fraction.
 * Shared by poseWalk and the foot IK so the two can never disagree again.
 */
export function stanceAt(f, start) {
  let s = f - start;
  if (s < 0) s += 1;
  const d = GAIT.duty;
  const ramp = 0.06;
  const sm3 = (t) => { const x = Math.max(0, Math.min(1, t)); return x * x * (3 - 2 * x); };
  if (s < ramp) return sm3(s / ramp);
  if (s < d - ramp) return 1;
  if (s < d) return 1 - sm3((s - (d - ramp)) / ramp);
  return 0;
}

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

  // --- idle weight shift ---------------------------------------------
  // Standing still is not one pose. A person at rest parks their weight on
  // one leg, holds it, then swaps: the loaded hip hikes, the spine counters
  // to keep the head over the base, and the free knee softens. `idleShift`
  // is +1 for weight on the character's left, -1 for the right.
  const idleW = 1 - w;
  const shift = (o.idleShift || 0) * idleW;
  const idleSway = idleW * Math.sin(t * 0.55) * 0.02;

  rig.pose(
    "hips",
    (prof.lean || 0) * 0.3,
    hipRoll + (idleSway * 0.3 + shift * 0.07) * L,
    hipTwist + shift * 0.02 * L
  );

  // --- spine: counter-rotate against the pelvis ---------------------
  /* Trunk pitch through the stride.
   *
   * `lean` is a CONSTANT — the trunk held one forward angle for the whole
   * cycle and the only thing moving it was the breath. The vet measured the
   * consequence against the same Mixamo walk retargeted onto this skeleton:
   * 0.8 deg of trunk pitch range against the mocap's 4.4, a fifth of the
   * motion, which is a large part of why she reads as stiff from the side.
   *
   * A real trunk pitches TWICE per stride, not once: it flexes slightly into
   * each double-support as the leading heel takes the load, and extends again
   * over midstance. Hence cos(2 * phase) rather than cos(phase). Scaled by `w`
   * so a standing pose is unaffected.
   */
  const lean = g.torsoLean + (prof.lean || 0)
    + Math.cos(2 * pL) * g.torsoPitchAmp * w;
  // The spine counter-rolls against the weight shift, otherwise she leans
  // over like a falling tree instead of settling onto the hip.
  const counter = -shift * 0.05 * L;
  rig.pose("spine", lean * 0.35 + breath * 0.3, hipRoll * 0.45 + counter * 0.6, hipTwist * 0.4);
  rig.pose("chest", lean * 0.2 + breath * 0.5, hipRoll * 0.15 + counter * 0.3, torsoTwist * 0.5);
  rig.pose("chestUpper", -lean * 0.15 + breath, -hipRoll * 0.15 + counter * 0.1, torsoTwist);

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
  // Cycle fraction of this frame, and each leg's heel strike within it. Every
  // leg event below is placed against Perry's normalised gait cycle, so the
  // curves stay right when cadence or stride change.
  const fCycle = cycleFraction(p);
  const HS = { left: g.heelStrike, right: (g.heelStrike + 0.5) % 1 };

  for (const [side, ph] of [["left", pL], ["right", pR]]) {
    const s = Math.sin(ph);
    const c = Math.cos(ph);
    const lat = rig.lateral[side]; // +1 or -1 along character X

    // f = fraction of the stride since THIS leg's heel strike.
    let f = fCycle - HS[side];
    if (f < 0) f += 1;
    const stance = stanceAt(fCycle, HS[side]);
    const swingPhase = 1 - stance; // 0 through stance, 1 through swing

    const thigh = s * g.stride * strideK * w;

    // Knee: three overlapping events on the cycle (see GAIT).
    //   loading response  ~15%  absorb the landing
    //   pre-swing         ~60%  knee folds as the limb unloads
    //   peak swing        ~73%  heel flicks up BEHIND her, then extends
    const kneeCycle =
      g.kneeLoad * cbump(f, 0.15, 0.09) +
      g.kneePreSwing * cbump(f, g.duty - 0.03, 0.07) +
      g.kneeSwing * cbump(f, 0.73, 0.115);
    // While idling, the leg NOT carrying the weight softens at the knee.
    // sideSign is +1 on the character's left, -1 on the right, so a positive
    // `shift` (weight left) unloads the right leg.
    const sideSign = lat * L;
    const idleKnee = pos(-shift * sideSign) * 0.14;
    const knee = kneeCycle * w + idleKnee;

    // Ankle: dorsiflex at contact so the heel lands first, roll flat, then
    // plantarflex hard through push-off, and hold the toes up through swing.
    const ankle =
      (g.ankleHeelStrike * cbump(f, 0.02, 0.07) -
       g.ankleToeOff * cbump(f, g.duty - 0.01, 0.075) +
       0.14 * cbump(f, 0.80, 0.14)) * w;
    // The MTP joint dorsiflexes as the heel lifts.
    const toe = g.ankleToeOff * 1.2 * cbump(f, g.duty - 0.02, 0.07) * w;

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
    // Wrist follows the forearm the arm swing just placed.
    rig.poseFollow(side + "Hand", 0.05 * w, -lat * 0.04, torsoTwist);
  }

  // --- turnLeft / turnRight step-turn body (after base walk) ----------
  // turnSign from loco: +1 yaw→right, −1 yaw→left (+Z forward convention).
  // Plant outside foot, step inside around the plant.
  // Without this, turns were pure root yaw with a weak shuffle — read as broken.
  const turnSign = o.turnSign || 0;
  const locoState = o.locoState || "";
  const isTurn =
    locoState === "turn" ||
    locoState === "turnLeft" ||
    locoState === "turnRight" ||
    (Math.abs(turnSign) > 0.5 && locoState === "start");

  /* THE TURN CHOREOGRAPHY MUST FADE, NOT SWITCH.
   *
   * rig.pose REPLACES a bone's rotation, and this block replaces the legs the
   * walk cycle just wrote. Applied behind a boolean, that replacement was a
   * teleport machine, and it was measured three ways before it was found:
   * feet moving 9-21 m/s in a single frame (~20 events per 3000 frames of
   * real wandering), thigh locals stepping 19-38 degrees at once, and the
   * events surviving every other bisection -- both IK systems disabled, the
   * Mixamo layer nulled, the plan targets slew-limited -- because the snap
   * happens HERE, upstream of them all, each time isTurn flips or the
   * locomotion flaps between turn and start mid-pivot (which it does about
   * once a step).
   *
   * So the block now runs whenever its influence is nonzero, the cycle's own
   * pose is snapshotted first, the full recipe is applied, and every touched
   * bone is slerped back toward the snapshot by a blend that CHASES the
   * boolean at ~7/s instead of being it. Entry, exit, and every state flap
   * become a ~150 ms cross-fade of exactly the same two poses that used to be
   * switched between. The recipe itself is untouched.
   *
   * The sign is latched while fading out, or a turn that ended would fade
   * back through a signless recipe. */
  const turnTarget = (isTurn && Math.abs(turnSign) > 0.1 && w > 0.08) ? 1 : 0;
  const dtb = Math.max(1e-3, Math.min(0.1, o.dt || 1 / 60));
  rig._turnBlend = (rig._turnBlend || 0)
    + (turnTarget - (rig._turnBlend || 0)) * Math.min(1, dtb * 7);
  if (turnTarget > 0) rig._turnSignHeld = turnSign > 0 ? 1 : -1;
  const turnBlend = rig._turnBlend;

  if (turnBlend > 0.01 && rig._turnSignHeld) {
    const ts = rig._turnSignHeld; // +1 right turn, −1 left turn
    const TURN_BONES = [
      "hips", "spine", "chest", "neck", "head",
      "leftUpLeg", "leftLeg", "leftFoot", "rightUpLeg", "rightLeg", "rightFoot",
      "leftArm", "leftForeArm", "rightArm", "rightForeArm",
    ];
    const _preTurn = rig._preTurnQuats || (rig._preTurnQuats = {});
    for (const bn of TURN_BONES) {
      const b = rig.bones[bn];
      if (!b) continue;
      (_preTurn[bn] || (_preTurn[bn] = b.quaternion.clone())).copy(b.quaternion);
    }
    // Left turn (ts=-1): plant right, step left. Right turn (ts=+1): plant left, step right.
    const plantSide = ts > 0 ? "left" : "right";
    const stepSide = ts > 0 ? "right" : "left";
    const turnAmt = Math.min(1, w * 1.15);
    const phTurn = Math.sin(p * 2); // double-time step-around

    // Hips lead into the turn; spine counters so head stays level.
    // hipYaw matches turn direction in character space.
    const hipYaw = ts * 0.22 * turnAmt;
    const hipRollT = -ts * 0.12 * turnAmt * L;
    rig.pose(
      "hips",
      (prof.lean || 0) * 0.25 + 0.04 * turnAmt,
      hipRoll + hipRollT + (idleSway * 0.3 + shift * 0.07) * L,
      hipTwist + hipYaw + shift * 0.02 * L
    );
    rig.pose(
      "spine",
      lean * 0.35 + breath * 0.3 + 0.05 * turnAmt,
      hipRoll * 0.45 + counter * 0.6 - hipRollT * 0.5,
      hipTwist * 0.4 + hipYaw * 0.55
    );
    rig.pose(
      "chest",
      lean * 0.2 + breath * 0.5,
      hipRoll * 0.15 + counter * 0.3,
      torsoTwist * 0.5 + hipYaw * 0.85
    );
    // Head anticipates (more than chest) — cranio-caudal lead.
    rig.pose(
      "neck",
      (prof.headPitch || 0) * 0.4 + look.pitch * 0.35,
      torsoTwist * 0.15 + hipYaw * 0.35,
      look.yaw * 0.35 + torsoTwist * 0.25 + hipYaw * 1.1
    );
    rig.pose(
      "head",
      (prof.headPitch || 0) * 0.6 + look.pitch * 0.65,
      Math.sin(pL) * 0.02 * w * L,
      look.yaw * 0.65 + hipYaw * 1.25
    );

    // Plant leg: nearly vertical, soft knee, weight.
    const plantLat = rig.lateral[plantSide];
    rig.pose(plantSide + "UpLeg", 0.06 * turnAmt, -plantLat * 0.04 * turnAmt, -hipYaw * 0.3);
    rig.pose(plantSide + "Leg", -0.18 * turnAmt, 0, 0);
    rig.pose(plantSide + "Foot", 0.05 * turnAmt, 0, 0);

    // Step leg: lift and swing around the plant.
    const stepLat = rig.lateral[stepSide];
    const stepSwing = 0.35 * turnAmt + phTurn * 0.12 * turnAmt;
    const stepKnee = 0.55 * turnAmt + Math.max(0, phTurn) * 0.25 * turnAmt;
    rig.pose(stepSide + "UpLeg", stepSwing, -stepLat * 0.08 * turnAmt, hipYaw * 0.4);
    rig.pose(stepSide + "Leg", -stepKnee, 0, 0);
    rig.pose(stepSide + "Foot", 0.12 * turnAmt, 0, 0);

    // Arms: outside arm back, inside arm opens slightly (balance).
    const outArm = plantSide;
    const inArm = stepSide;
    const outLat = rig.lateral[outArm];
    const inLat = rig.lateral[inArm];
    rig.pose(outArm + "Arm", -0.35 * turnAmt, outLat * 0.08 * turnAmt, -hipYaw * 0.4);
    rig.pose(outArm + "ForeArm", 0.45 * turnAmt, 0, 0);
    rig.pose(inArm + "Arm", 0.15 * turnAmt, inLat * 0.12 * turnAmt, hipYaw * 0.5);
    rig.pose(inArm + "ForeArm", 0.35 * turnAmt, 0, 0);

    /* Cross-fade: full recipe above, eased toward the cycle's own pose by how
     * established the turn actually is. slerp(recipe -> cycle, 1 - blend). */
    if (turnBlend < 0.999) {
      for (const bn of TURN_BONES) {
        const b = rig.bones[bn];
        const q0 = rig._preTurnQuats[bn];
        if (!b || !q0) continue;
        b.quaternion.slerp(q0, 1 - turnBlend);
        b.updateMatrix();
      }
    }
  }

  // --- stop: damp swing, both feet down, arms quiet -------------------
  // Same disease as the turn block, same cure: rig.pose REPLACES the cycle's
  // legs, and doing that behind `locoState === "stop"` snapped them on the
  // entry frame (stopK starts at 0 but the PHASE terms it replaces do not).
  // The recipe fades in over its first ~150 ms instead.
  if (locoState === "stop" && w > 0.05) {
    const stopK = Math.min(1, (o.stateFor || 0.3) / 0.4);
    const stopBlend = Math.min(1, (o.stateFor || 0) / 0.15);
    const STOP_BONES = ["leftUpLeg", "leftLeg", "leftFoot", "leftArm", "leftForeArm",
                        "rightUpLeg", "rightLeg", "rightFoot", "rightArm", "rightForeArm"];
    const _pre = rig._preStopQuats || (rig._preStopQuats = {});
    for (const bn of STOP_BONES) {
      const b = rig.bones[bn];
      if (!b) continue;
      (_pre[bn] || (_pre[bn] = b.quaternion.clone())).copy(b.quaternion);
    }
    // Soften remaining stride toward a plant
    for (const side of ["left", "right"]) {
      const lat = rig.lateral[side];
      rig.pose(side + "UpLeg", 0.04 * (1 - stopK) * w, -lat * 0.02 * w, 0);
      rig.pose(side + "Leg", -0.12 * w - 0.05 * stopK, 0, 0);
      rig.pose(side + "Foot", 0.04 * w, 0, 0);
      rig.pose(side + "Arm", 0.05 * (1 - stopK) * w, lat * 0.04 * w, 0);
      rig.pose(side + "ForeArm", 0.25 * w * (1 - 0.4 * stopK), 0, 0);
    }
    if (stopBlend < 0.999) {
      for (const bn of STOP_BONES) {
        const b = rig.bones[bn];
        const q0 = rig._preStopQuats[bn];
        if (!b || !q0) continue;
        b.quaternion.slerp(q0, 1 - stopBlend);
        b.updateMatrix();
      }
    }
  }

  // --- soft tissue + hair/skirt lag -----------------------------------
  // VRM path: UniVRM springBoneManager owns J_Sec_* — do NOT also Euler-jiggle
  // those bones here (double write = mushy / broken-looking secondary + legs
  // that fight the plant). GLB path keeps the custom spring-damper.
  if (o.skipSecondary) {
    /* springs handled outside */
  } else if (o.dt != null && typeof rig.stepSecondarySpring === "function") {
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
  // 4 * L * sin(theta) is the excursion of a STRAIGHT leg. The knee flexes
  // through swing, so the foot actually sweeps far less -- measured 0.617 m
  // against a predicted 1.043 m, a factor of 0.59. Locomotion divides ground
  // travelled by this to advance the phase, so an overestimate makes the body
  // outrun its own legs and the planted foot slides the surplus.
  //
  // Deliberately a FIXED factor, not a measured one: feeding the observed sweep
  // back in is a closed loop and it runs away (note in astra_vessel_glb.mjs).
  return 4 * rig.legLength * Math.sin(GAIT.stride * k) * GAIT.kneeFlexSweep;
}

/**
 * Vertical + lateral offsets of the body centre of mass for this frame.
 * The body is highest at mid-stance (twice per stride) and shifts over
 * whichever leg is currently bearing weight (once per stride).
 */
export function bodyOffset(rig, phase, blend, idleShift = 0) {
  const L = rig ? rig.lateral.left : 1;
  const idleW = 1 - blend;
  return {
    // Peaks at 0 (mid-stance, leg straight) and dips at double support, so
    // the stance foot never has to sink through the floor.
    y: (Math.cos(2 * phase) - 1) * 0.5 * GAIT.bobAmp * blend
      // Settling onto one hip drops the body a few millimetres.
      - Math.abs(idleShift) * idleW * 0.008,
    // Walking sway, plus the standing weight shift: the centre of mass has to
    // travel over the loaded foot or the pose reads as a lean, not a stance.
    x: -Math.cos(phase) * GAIT.swayAmp * blend * L + idleShift * idleW * 0.038 * L,
  };
}
