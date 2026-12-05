/**
 * astra_vrm_springs.mjs — VRoid spring-bone tuning: hair smoothstep, skirt/bust feel, body colliders.
 *
 * Ported from astra-complete.zip (src/lib/*.ts) by transpiling the
 * TypeScript to ESM and rewriting module specifiers to /static/js/ paths.
 * Behaviour is unchanged from the source package.
 */
import * as THREE from "three";
import {
  COVER_EXTRA,
  clothKindAllowed,
  occupantSide,
  occupantSpec,
} from "/static/js/flesh_law.mjs";
import { settings as vesselSettings, loadSettings as loadVesselSettings } from "/static/js/astra_settings.mjs?v=eh2";
import {
  VRMSpringBoneCollider,
  VRMSpringBoneColliderShapeSphere,
  VRMSpringBoneColliderShapeCapsule,
} from "/static/js/vendor/three-vrm.module.min.js";
const SPRING_PROFILES = {
  soft: {
    id: "soft",
    label: "Soft",
    stiffMul: 0.82,
    dragMul: 0.88,
    gravMul: 1.15
  },
  natural: {
    id: "natural",
    label: "Natural",
    stiffMul: 1,
    dragMul: 1,
    gravMul: 1
  },
  firm: {
    id: "firm",
    label: "Firm",
    stiffMul: 1.28,
    dragMul: 1.18,
    gravMul: 0.7
  },
  off: {
    id: "off",
    label: "Off",
    stiffMul: 2.2,
    dragMul: 2.4,
    gravMul: 0
  }
};
const KIND_BASE = {
  // Soft tissue — visible hang + bounce (matched to glute mass).
  bust: {
    // hit 0.03 (2026-09-09; was 0.085 "so palm/pointer reach the surface").
    // The tail (Bust2) sits ~2 cm inside the breast surface, so 0.03 fires
    // as a real arm surface reaches the breast. At 0.085 an arm 6 cm clear
    // of the breast already shoved it: measured 117 mm of chest-relative
    // swing at shy's hold, with the surface left behind and the arm inside
    // it. The surface is now astra_soft_tissue's bustTissue vertex pass;
    // the spring carries the mass, not the outline.
    stiff: 0.32,
    drag: 0.20,
    grav: 0.24,
    hit: 0.015,
    stiffFalloff: 0.065,
    dragRise: 0.035,
    gravRise: 0.02,
    hitFalloff: 3e-3
  },
  // Long hair — root holds shape, tips sway + hang
  hair: {
    stiff: 0.52,
    drag: 0.4,
    grav: 0.12,
    hit: 0.018,
    stiffFalloff: 0.055,
    dragRise: 0.035,
    gravRise: 0.025,
    hitFalloff: 15e-4
  },
  // Cloth — heavier than hair, less tip whip
  skirt: {
    stiff: 0.40,
    drag: 0.36,
    grav: 0.16,
    hit: 0.022,
    stiffFalloff: 0.06,
    dragRise: 0.03,
    gravRise: 0.02,
    hitFalloff: 2e-3
  },
  other: {
    stiff: 0.55,
    drag: 0.4,
    grav: 0.1,
    hit: 0.02,
    stiffFalloff: 0.05,
    dragRise: 0.03,
    gravRise: 0.02,
    hitFalloff: 2e-3
  }
};
function classify(j) {
  const n = j.bone?.name ?? "";
  if (/Bust/i.test(n)) return "bust";
  if (/Hair/i.test(n)) return "hair";
  if (/Skirt|CoatSkirt|Ribbon|Cloak|Sleeve/i.test(n)) return "skirt";
  return "other";
}
function treeDepth(j) {
  let d = 0;
  let p = j.bone?.parent ?? null;
  while (p && /J_Sec_/i.test(p.name)) {
    d++;
    p = p.parent;
  }
  return d;
}
function nameDepth(j) {
  const n = j.bone?.name ?? "";
  let m = n.match(/Hair(\d+)/i);
  if (m) return Math.max(0, parseInt(m[1], 10) - 1);
  m = n.match(/Bust(\d+)/i);
  if (m) return Math.max(0, parseInt(m[1], 10) - 1);
  if (/Skirt(?:Back|Front|Side)\d+_end/i.test(n)) {
    m = n.match(/Skirt(?:Back|Front|Side)(\d+)_end/i);
    if (m) return parseInt(m[1], 10) + 1;
  }
  m = n.match(/Skirt(?:Back|Front|Side)(\d+)/i);
  if (m) return Math.max(0, parseInt(m[1], 10));
  if (/_end/i.test(n)) return 3;
  return 0;
}
function chainDepth(j) {
  const td = treeDepth(j);
  if (td > 0 || /J_Sec_/i.test(j.bone?.parent?.name ?? "")) return td;
  return nameDepth(j);
}
/** How many joints the chain this joint belongs to has. */
function chainLen(j, all) {
  let root = j.bone;
  while (root?.parent && /J_Sec_/i.test(root.parent.name)) root = root.parent;
  const rootName = root?.name ?? j.bone?.name ?? "";
  let n = 0;
  for (const other of all) {
    let r = other.bone;
    while (r?.parent && /J_Sec_/i.test(r.parent.name)) r = r.parent;
    if ((r?.name ?? other.bone?.name) === rootName) n++;
  }
  return n;
}
function chainT(j, all) {
  const d = chainDepth(j);
  let root = j.bone;
  while (root?.parent && /J_Sec_/i.test(root.parent.name)) {
    root = root.parent;
  }
  const rootName = root?.name ?? j.bone?.name ?? "";
  let maxD = d;
  for (const other of all) {
    let r = other.bone;
    while (r?.parent && /J_Sec_/i.test(r.parent.name)) r = r.parent;
    if ((r?.name ?? other.bone?.name) === rootName) {
      maxD = Math.max(maxD, chainDepth(other));
    }
  }
  if (maxD <= 0) return 0;
  return Math.min(1, d / maxD);
}
function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}
function smoothstep01(t) {
  const x = clamp(t, 0, 1);
  return x * x * (3 - 2 * x);
}
function hairStiffFalloffT(t) {
  const outer = clamp((t - 0.55) / 0.45, 0, 1);
  return smoothstep01(outer);
}
function hairDragRiseT(t) {
  const outer = clamp((t - 0.4) / 0.6, 0, 1);
  return smoothstep01(outer);
}
/**
 * A synthetic spring profile from a continuous 0..1 softness.
 *
 * `springSoftness` comes out of the nervous system every frame and had nowhere
 * to go, because applySpringFeel took a preset name. The three presets are a
 * monotone ramp on all three multipliers, so softness rides the axis that was
 * already authored rather than needing numbers invented for it:
 *
 *   0.0  firm     braced -- hair held tight to the head, light, little sway
 *   0.5  natural
 *   1.0  soft     settled -- hair hangs heavy and swings
 *
 * Returns a profile object, which applySpringFeel now accepts in place of a
 * key. `id` stays "auto" so the "off" clamps never catch it.
 */
function springFeelFromSoftness(softness) {
  const t = Math.max(0, Math.min(1, Number(softness) || 0));
  const a = t < 0.5 ? SPRING_PROFILES.firm : SPRING_PROFILES.natural;
  const b = t < 0.5 ? SPRING_PROFILES.natural : SPRING_PROFILES.soft;
  const k = t < 0.5 ? t * 2 : (t - 0.5) * 2;
  const mix = (x, y) => x + (y - x) * k;
  return {
    id: "auto",
    label: `Auto ${t.toFixed(2)}`,
    stiffMul: mix(a.stiffMul, b.stiffMul),
    dragMul: mix(a.dragMul, b.dragMul),
    gravMul: mix(a.gravMul, b.gravMul),
  };
}

/**
 * Skirt drape (batch skirtdrape, ASTRA_SKIRT_DRAPE; 0 = the styled numbers
 * below, exactly). Jasper 2026-10-14: the skirt "sticks out and doesn't
 * follow flow or gravity". With stiff 0.40 / grav 0.16 the panels held their
 * modelled A-line flare at rest, so stiffness is now only a faint memory of
 * the pleats and gravity does the hanging, rising toward the hem; the hips,
 * thigh, knee and shin colliders and the cloth-on-skin pass keep the fabric
 * outside her. Sleeves (also "skirt" kind) are not touched.
 */
function isSkirtPanel(j) {
  return /Skirt/i.test(j.bone?.name ?? "");
}
function skirtDrapeOn() {
  return !!(vesselSettings && vesselSettings.skirt_drape);
}
function skirtDrapeValues(t, p) {
  return {
    stiff: clamp((0.24 - t * 0.12) * p.stiffMul, 0.10, 0.95),
    drag: clamp((0.42 + t * 0.10) * p.dragMul, 0.22, 0.78),
    grav: clamp((0.34 + t * 0.22) * p.gravMul, 0, 0.62),
  };
}
let _skirtDrapeDeferred = false;
/**
 * @param feel a SPRING_PROFILES key, or a profile object (see
 *        springFeelFromSoftness). An unknown key falls back to natural rather
 *        than throwing on p.stiffMul.
 */
function applySpringFeel(vrm, feel = "natural") {
  const mgr = vrm.springBoneManager;
  if (!mgr) return 0;
  const p = (feel && typeof feel === "object")
    ? feel
    : (SPRING_PROFILES[feel] || SPRING_PROFILES.natural);
  let n = 0;
  const kindMax = { hair: 1, bust: 1, skirt: 1, other: 1 };
  for (const j of mgr.joints) {
    const k = classify(j);
    kindMax[k] = Math.max(kindMax[k], chainDepth(j));
  }
  for (const j of mgr.joints) {
    const kind = classify(j);
    const depth = chainDepth(j);
    const t = chainT(j, mgr.joints);
    const base = KIND_BASE[kind];
    let stiff;
    let drag;
    let grav;
    let hit;
    if (kind === "hair") {
      /* Hair as fabric (2026-09-04). The tips hang: gravity rises to ~0.42
       * along the outer third and stiffness falls to the floor, so a lock
       * follows the ground when she tilts or lies down instead of holding
       * the rest direction of the scalp. The hit radius GROWS toward the
       * tips -- it used to shrink to 0.010 exactly where the strand is
       * thickest and lands on the shoulders, so the joint slipped between
       * the body's spheres and the lock sank in. 0.040 is the strand's own
       * half-thickness plus a little air. */
      const fStiff = hairStiffFalloffT(t);
      const fDrag = hairDragRiseT(t);
      const len = chainLen(j, mgr.joints);
      const fringe = !!(j.settings && j.settings.__fringe);
      if (!fringe && len >= 5) {
        /* A lock of five joints or more hangs as fabric: measured live
         * 2026-09-04, with the styled numbers the long locks settled at
         * 40-52 degrees from vertical; gravity 1.0 and stiffness 0.15 took
         * 8 off, the colliders the rest. Stiffness is a faint memory of
         * the style, gravity does the hanging. */
        stiff = (0.35 - t * 0.20) * p.stiffMul;
        drag = (base.drag + fDrag * 0.15) * p.dragMul;
        grav = (0.35 + t * 0.35) * p.gravMul;
      } else if (!fringe && len >= 3) {
        /* The short side locks under the jaw are modelled as a 52-degree
         * outward flick and the styled numbers held it (measured live
         * 2026-09-04: 83 degrees). Fabric too, a little firmer than the
         * long locks; only the fringe keeps its shape. */
        stiff = (0.40 - t * 0.22) * p.stiffMul;
        drag = (base.drag + fDrag * 0.15) * p.dragMul;
        grav = (0.30 + t * 0.30) * p.gravMul;
      } else {
        const tipDrop = 0.34;
        const tipDrag = 0.2;
        const tipGrav = 0.30;
        stiff = (base.stiff - fStiff * tipDrop) * p.stiffMul;
        drag = (base.drag + fDrag * tipDrag) * p.dragMul;
        grav = (base.grav + fStiff * tipGrav) * p.gravMul;
      }
      hit = base.hit + fStiff * 0.014;
      /* The per-strand profiles (astra_hair_strands) compose from a cached
       * base; a new feel is a new base, so the cache goes and the driver
       * re-applies them on top. */
      if (j.settings && j.settings.__hairBase !== undefined) delete j.settings.__hairBase;
    } else {
      const depthEff = depth * 0.55 + t * Math.max(kindMax[kind], 1) * 0.45;
      stiff = (base.stiff - depthEff * base.stiffFalloff) * p.stiffMul;
      drag = (base.drag + depthEff * base.dragRise) * p.dragMul;
      grav = (base.grav + depthEff * base.gravRise) * p.gravMul;
      hit = Math.max(8e-3, base.hit - depthEff * base.hitFalloff);
    }
    if (p.id === "off") {
      stiff = clamp(stiff, 0.95, 1.2);
      drag = clamp(drag, 0.9, 1);
      grav = 0;
    } else {
      stiff = clamp(stiff, kind === "hair" ? 0.15 : 0.18, 0.95);
      drag = clamp(drag, 0.22, 0.78);
      grav = clamp(grav, 0, kind === "hair" ? 0.75 : 0.45);
    }
    if (kind === "skirt" && p.id !== "off" && isSkirtPanel(j) && skirtDrapeOn()) {
      ({ stiff, drag, grav } = skirtDrapeValues(t, p));
    }
    j.settings.stiffness = stiff;
    j.settings.dragForce = drag;
    j.settings.gravityPower = grav;
    j.settings.gravityDir.set(0, -1, 0);
    j.settings.hitRadius = hit;
    // pulseSpringsFromGait/impulseSprings cache resting gravity per joint and
    // relax back toward it every frame. Without this the walk pulse would drag
    // gravity back to the PREVIOUS profile's value and the new feel would only
    // half-apply -- latently true of setSpringFeel() already, and load-bearing
    // now that her autonomic state re-applies at runtime.
    _baseGrav.set(j, grav);
    _baseDrag.set(j, drag);
    n++;
  }
  /* The settings fetch can land after the model loads; when it does, the
   * skirt panels alone take the drape (hair strand profiles are not reset). */
  if (!vesselSettings.loaded && !_skirtDrapeDeferred && p.id !== "off") {
    _skirtDrapeDeferred = true;
    loadVesselSettings().then(() => {
      if (!skirtDrapeOn() || !vrm.springBoneManager) return;
      const joints = vrm.springBoneManager.joints;
      for (const j of joints) {
        if (classify(j) !== "skirt" || !isSkirtPanel(j)) continue;
        const v = skirtDrapeValues(chainT(j, joints), p);
        j.settings.stiffness = v.stiff; j.settings.dragForce = v.drag; j.settings.gravityPower = v.grav;
        _baseGrav.set(j, v.grav); _baseDrag.set(j, v.drag);
      }
    }).catch(() => {});
  }
  return n;
}
function assignSpringCenters(vrm) {
  const mgr = vrm.springBoneManager;
  if (!mgr) return;
  const raw = (name) => vrm.humanoid?.getRawBoneNode(name) ?? null;
  const head = raw("head") || vrm.scene.getObjectByName("J_Bip_C_Head");
  const hips = raw("hips") || vrm.scene.getObjectByName("J_Bip_C_Hips");
  const chest = raw("upperChest") || raw("chest") || vrm.scene.getObjectByName("J_Bip_C_UpperChest") || vrm.scene.getObjectByName("J_Bip_C_Chest");
  for (const j of mgr.joints) {
    const kind = classify(j);
    try {
      if (kind === "hair" && head) j.center = head;
      else if (kind === "skirt" && hips) j.center = hips;
      else if (kind === "bust" && chest) j.center = chest;
      else if (chest) j.center = chest;
    } catch {
    }
  }
}
/**
 * The body UNDER the hair (2026-09-04). config.vrm ships colliders on the
 * spine, chest, neck, head, arms and legs -- all spheres -- and none on the
 * shoulders or the upper back. Measured on the rest pose: the shoulders sit
 * at y 1.877 with the upper-arm roots 0.119 out; the chest sphere (r 0.128)
 * is centred 0.148 below that line and has thinned to nothing by it; the
 * neck sphere (r 0.064) covers the neck. The three long locks run ~0.52 m
 * from the scalp, straight through that gap and into the back.
 *
 * Three capsules, hair joints only:
 *   shoulder L/R  along J_Bip_L/R_Shoulder to its upper arm, r 0.055
 *   upper back    across J_Bip_C_UpperChest at shoulder height, behind the
 *                 spine line, r 0.07
 *   back          down from there to the chest sphere, r 0.085
 * Group "astra-hair-body". Idempotent.
 */
function attachHairBodyColliders(vrm) {
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr || mgr.joints.size === 0) return 0;
  for (const j of mgr.joints) {
    if (j.colliderGroups?.some((g) => g.name === "astra-hair-body")) return 0;
  }
  /* In the MODEL'S units, like the VRoid colliders and the bust spheres,
   * with no scene-scale multiplier: these were placed from the model's own
   * rest pose. Measured 2026-09-04 with the multiplier on offsets and tails
   * too (1.31 here): the back capsule became an 11 cm cylinder held 6 cm
   * behind her spine and the upper-back bar sat at neck height, and the
   * long locks settled at 40-52 degrees from vertical, 28-32 cm off her
   * spine. Without it they came down to 26-36. */
  const raw = (name) => vrm.humanoid?.getRawBoneNode(name) ?? null;
  const byName = (n) => vrm.scene.getObjectByName(n);
  const added = [];
  const capsule = (bone, name, offset, tail, radius) => {
    const c = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeCapsule({
        radius,
        offset: new THREE.Vector3(offset[0], offset[1], offset[2]),
        tail: new THREE.Vector3(tail[0], tail[1], tail[2]),
      })
    );
    c.name = name;
    bone.add(c);
    added.push(c);
  };
  for (const side of ["L", "R"]) {
    const sh = raw(side === "L" ? "leftShoulder" : "rightShoulder") || byName(`J_Bip_${side}_Shoulder`);
    const arm = raw(side === "L" ? "leftUpperArm" : "rightUpperArm") || byName(`J_Bip_${side}_UpperArm`);
    if (!sh) continue;
    // the capsule runs along the shoulder bone from the joint to just
    // short of the arm root -- past it, the end cap held the lock out
    // beyond the shoulder (measured: the outer lock at 36 degrees)
    const t = (arm && arm.parent === sh) ? arm.position.clone() : new THREE.Vector3(side === "L" ? 0.09 : -0.09, 0, 0);
    const tail = t.clone().multiplyScalar(0.85);
    capsule(sh, `astra-collider-shoulder-${side}`, [0, 0, 0], [tail.x, tail.y, tail.z], 0.03);
  }
  const chest = raw("upperChest") || byName("J_Bip_C_UpperChest") || raw("chest") || byName("J_Bip_C_Chest");
  if (chest) {
    // across the upper back at shoulder height (0.148 above the upper chest
    // node on this model), just behind the spine line
    capsule(chest, "astra-collider-upper-back", [-0.07, 0.14, -0.035], [0.07, 0.14, -0.035], 0.045);
    // and down the back to where the chest sphere takes over
    capsule(chest, "astra-collider-back", [0, 0.13, -0.03], [0, -0.02, -0.03], 0.06);
    /* THE FRONT, FOR THE HAIR. The port's chest sphere (r 0.10 x rMul) and
     * the VRoid one (r 0.128) are the bust, and their tops reach the
     * collarbones; the two short locks under the jaw landed on that top
     * and stepped out 8 cm. Hair gets a slim capsule across the collarbones
     * and a smaller centre sphere below them instead; the bust spheres and
     * the hips (from attachBodyColliders) stay with it, below. */
    capsule(chest, "astra-collider-collarbone", [-0.08, 0.12, 0.03], [0.08, 0.12, 0.03], 0.035);
    const centre = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({ radius: 0.085, offset: new THREE.Vector3(0, -0.01, 0.03) })
    );
    centre.name = "astra-collider-chest-hair";
    chest.add(centre);
    added.push(centre);
    for (const c of chest.children) {
      if (/^astra-collider-bust-/.test(c.name || "")) added.push(c);
    }
    const hipsBone = raw("hips") || byName("J_Bip_C_Hips");
    for (const c of (hipsBone ? hipsBone.children : [])) {
      if (c.name === "astra-collider-hips") added.push(c);
    }
  }
  /* THE NECK, FOR THE HAIR. The VRoid neck sphere is r 0.064 for a neck of
   * about 5 cm; the two short locks under the jaw root 5 cm from the axis,
   * inside it, and were expelled outward to 83 degrees (measured live
   * 2026-09-04). r 0.045 at the same place. */
  const neck = raw("neck") || byName("J_Bip_C_Neck");
  if (neck) {
    const n = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({ radius: 0.045, offset: new THREE.Vector3(0, 0.038, 0.017) })
    );
    n.name = "astra-collider-neck-hair";
    neck.add(n);
    added.push(n);
  }
  if (!added.length) return 0;
  const group = { name: "astra-hair-body", colliders: added };
  /* The arms and hands carry the hair. Jasper's recording (2026-09-04),
   * sliced: every time an arm came up the long locks lay along it at
   * shoulder height. A sphere sweeping up through a lock lifts it and
   * holds it -- a shelf, where hair slides off an arm. The VRoid export
   * gives the hair every arm and hand collider; they go. An arm passing
   * through the hair reads as an arm passing through hair, which is what
   * it is in every VRM viewer that does this. */
  /* The lower arms and hands sweep up through the hair in a wave or a
   * think and carried it; they go. The upper arms stay: a turn swung the
   * locks through them (Jasper, 23:0x). And the two fat chest spheres --
   * the port's and the VRoid one -- are the bust, tuned for the bust and
   * the skirt; for the hair the front is the collarbone capsule, the centre
   * sphere and the bust spheres above. */
  const lowerArmOrHand = (g) => {
    const n = String(g && g.name || "");
    if (/LowerArm|Hand|astra-hands/i.test(n)) return true;
    return (g.colliders || []).some((c) => /LowerArm|Hand/i.test(String(c.parent && c.parent.name || "")));
  };
  const fatChest = (g) => {
    const n = String(g && g.name || "");
    return n === "J_Bip_C_UpperChest" || n === "astra-body" || n === "J_Bip_C_Neck";
  };
  for (const j of mgr.joints) {
    if (classify(j) !== "hair") continue;
    if (!j.colliderGroups) j.colliderGroups = [];
    j.colliderGroups = j.colliderGroups.filter((g) => !lowerArmOrHand(g) && !fatChest(g));
    if (!j.colliderGroups.some((g) => g.name === "astra-hair-body")) j.colliderGroups.push(group);
  }
  return added.length;
}

function attachBodyColliders(vrm) {
  const mgr = vrm.springBoneManager;
  if (!mgr || mgr.joints.size === 0) return 0;
  for (const j of mgr.joints) {
    if (j.colliderGroups?.some((g) => g.name === "astra-body" || g.name === "astra-head")) {
      return 0;
    }
  }
  const raw = (name) => vrm.humanoid?.getRawBoneNode(name) ?? null;
  // Compensate for stature scale on the scene so collider radii stay body-sized.
  // UniVRM can export radii that ignore parent scale; we keep authored sizes in
  // local bone space and only grow them slightly if the model was shrunk hard.
  const sceneScale = vrm.scene?.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? 1 / sceneScale * 0.92 : 1;

  const colliders = [];
  const bodyColliders = [];
  const headColliders = [];

  const head = raw("head") || vrm.scene.getObjectByName("J_Bip_C_Head");
  /* The MODEL already ships a skull sphere: an unnamed collider of r=0.1112 on
   * this same bone, applied to the hair by the VRM's own groups. Adding ours
   * unconditionally put TWO near-identical spheres on every hair joint, so the
   * skull pushed twice as hard -- half of why the fringe stood off the brow
   * (the other half is unpinFringe below). Only add ours when the model has
   * none of its own. */
  const modelHasSkull = (() => {
    if (!head) return false;
    for (const c of head.children) {
      const r = c?.shape?.radius;
      if (typeof r === "number" && r >= 0.07) return true;
    }
    return false;
  })();
  if (head) {
    /* Skull only if the model lacks one; the TEMPLES below are always ours --
     * the model ships no lateral spheres and the twin-tails need them. */
    if (!modelHasSkull) {
      const headSphere = new VRMSpringBoneCollider(
        new VRMSpringBoneColliderShapeSphere({
          radius: 0.09 * rMul,
          offset: new THREE.Vector3(0, 0.04, 0.02)
        })
      );
      headSphere.name = "astra-collider-head";
      head.add(headSphere);
      colliders.push(headSphere);
      headColliders.push(headSphere);
    }
    for (const side of [-1, 1]) {
      /* Measured 2026-09-04 on config.vrm: at r 0.055 x rMul (6.9 cm),
       * centred 7 cm out at jaw level, the surface sat 14 cm from the
       * head's axis, 3 cm OUTSIDE the side locks' roots, and the locks
       * stepped out 6 then 9 cm over their first two segments -- the bell
       * around her face. Cheek level, inside the roots, still catching a
       * swing into the face. Model units, no multiplier. */
      const s = new VRMSpringBoneCollider(
        new VRMSpringBoneColliderShapeSphere({
          radius: 0.036,
          offset: new THREE.Vector3(side * 0.06, 0.04, 0.0)
        })
      );
      s.name = side < 0 ? "astra-collider-temple-L" : "astra-collider-temple-R";
      head.add(s);
      colliders.push(s);
      headColliders.push(s);
    }
  }

  const chest = raw("upperChest") || raw("chest") || vrm.scene.getObjectByName("J_Bip_C_UpperChest") || vrm.scene.getObjectByName("J_Bip_C_Chest");
  if (chest) {
    const chestSphere = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({
        radius: 0.1 * rMul,
        offset: new THREE.Vector3(0, 0.015, 0.035)
      })
    );
    chestSphere.name = "astra-collider-chest";
    chest.add(chestSphere);
    colliders.push(chestSphere);
    bodyColliders.push(chestSphere);
    for (const side of [-1, 1]) {
      const s = new VRMSpringBoneCollider(
        new VRMSpringBoneColliderShapeSphere({
          radius: 0.05 * rMul,
          /* REVIEWED AND LEFT ALONE (2026-08-16): unlike every other offset in
           * this file, these are NOT multiplied by rMul. That began as an
           * oversight, but the positions were then tuned live against measured
           * bust behaviour with the oversight in place -- so these numbers are
           * correct AS BONE-LOCAL VALUES, and "fixing" the consistency would
           * move both spheres ~23% outboard and untune the chest. If you
           * retune the bust, either keep them bone-local or convert and
           * remeasure; do not just add the multiplier. */
          offset: new THREE.Vector3(side * 0.055, -0.015, 0.065)
        })
      );
      s.name = side < 0 ? "astra-collider-bust-L" : "astra-collider-bust-R";
      chest.add(s);
      colliders.push(s);
      bodyColliders.push(s);
    }
  }
  const hips = raw("hips") || vrm.scene.getObjectByName("J_Bip_C_Hips");
  if (hips) {
    const hipSphere = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({
        radius: 0.11 * rMul,
        offset: new THREE.Vector3(0, 0.01, 0.01)
      })
    );
    hipSphere.name = "astra-collider-hips";
    hips.add(hipSphere);
    colliders.push(hipSphere);
    bodyColliders.push(hipSphere);
  }
  /* THE LEGS, for the skirt (2026-09-12). The model ships thigh spheres and
   * nothing below them, so a knee lifted to kneel or sit came straight
   * through the skirt's front. A thigh capsule, a knee sphere and a shin
   * capsule per leg, in the model's units, joined to the body group the
   * skirt already collides with. */
  for (const side of ["left", "right"]) {
    const up = raw(side + "UpperLeg"), lo = raw(side + "LowerLeg"), ft = raw(side + "Foot");
    if (!up || !lo) continue;
    const tag = side === "left" ? "L" : "R";
    const tailOf = (bone, child) => {
      const p = new THREE.Vector3();
      if (child) { child.updateMatrixWorld(true); bone.updateMatrixWorld(true); bone.worldToLocal(child.getWorldPosition(p)); }
      return p;
    };
    const thighTail = tailOf(up, lo);
    const thigh = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapeCapsule({
      radius: 0.075 * rMul, offset: new THREE.Vector3(0, 0, 0), tail: thighTail,
    }));
    thigh.name = "astra-collider-thigh-" + tag; up.add(thigh); colliders.push(thigh); bodyColliders.push(thigh);
    const knee = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapeSphere({
      radius: 0.068 * rMul, offset: new THREE.Vector3(0, 0, 0.005),
    }));
    knee.name = "astra-collider-knee-" + tag; lo.add(knee); colliders.push(knee); bodyColliders.push(knee);
    if (ft) {
      const shin = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapeCapsule({
        radius: 0.055 * rMul, offset: new THREE.Vector3(0, 0, 0), tail: tailOf(lo, ft),
      }));
      shin.name = "astra-collider-shin-" + tag; lo.add(shin); colliders.push(shin); bodyColliders.push(shin);
    }
  }
  if (!colliders.length) return 0;

  const bodyGroup = { name: "astra-body", colliders: bodyColliders };
  const headGroup = { name: "astra-head", colliders: headColliders };

  for (const j of mgr.joints) {
    const kind = classify(j);
    if (!j.colliderGroups) j.colliderGroups = [];
    if ((kind === "bust" || kind === "skirt") && bodyColliders.length) {
      if (!j.colliderGroups.some((g) => g.name === "astra-body")) {
        j.colliderGroups.push(bodyGroup);
      }
    }
    // Hair must collide with the head (and lightly with chest) so twin-tails
    // do not sink through the skull during turns and walks.
    if (kind === "hair" && headColliders.length) {
      if (!j.colliderGroups.some((g) => g.name === "astra-head")) {
        j.colliderGroups.push(headGroup);
      }
      if (bodyColliders.length && !j.colliderGroups.some((g) => g.name === "astra-body")) {
        j.colliderGroups.push(bodyGroup);
      }
    }
  }
  return colliders.length;
}

const _occV = new THREE.Vector3();
const _occM = new THREE.Matrix4();

function skinBoundRadius(vrm, bone) {
  if (!vrm || !bone) return 0;
  let maxR = 0;
  vrm.scene.traverse((mesh) => {
    if (!mesh.isSkinnedMesh || !mesh.skeleton) return;
    const idx = mesh.skeleton.bones.indexOf(bone);
    if (idx < 0) return;
    const geo = mesh.geometry;
    const pos = geo && geo.attributes && geo.attributes.position;
    const si = geo && geo.attributes && geo.attributes.skinIndex;
    const sw = geo && geo.attributes && geo.attributes.skinWeight;
    if (!pos || !si || !sw) return;
    _occM.multiplyMatrices(mesh.skeleton.boneInverses[idx], mesh.bindMatrix);
    for (let i = 0; i < pos.count; i++) {
      let w = 0;
      for (let k = 0; k < 4; k++) {
        if ((si.getComponent(i, k) | 0) === idx) w += sw.getComponent(i, k);
      }
      if (w < 0.25) continue;
      _occV.fromBufferAttribute(pos, i).applyMatrix4(_occM);
      const r = _occV.length();
      if (r > maxR) maxR = r;
    }
  });
  return maxR;
}

/**
 * Colliders on occupying volumes (flesh_law.mjs). Sit fold = glute + hamstring.
 * Radius must contain the skinned mesh plus jiggle or the body punches out.
 */
function attachFleshColliders(vrm) {
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr || !mgr.joints || mgr.joints.size === 0) return 0;
  const scene = vrm.scene;
  if (!scene) return 0;

  const sceneScale = scene.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? (1 / sceneScale) * 0.92 : 1;
  const added = [];
  const bones = [];
  scene.traverse((o) => {
    if (o && o.isBone && occupantSpec(o.name)) bones.push(o);
  });
  for (const bone of bones) {
    if (bone.userData._fleshOccupied) continue;
    const spec = occupantSpec(bone.name);
    if (!spec) continue;
    const lat = occupantSide(bone.name) === "L" ? 1 : -1;
    if (spec.shape === "capsule") {
      let tail = new THREE.Vector3(
        spec.tail[0] * rMul,
        spec.tail[1] * rMul,
        spec.tail[2] * rMul
      );
      const child = bone.children.find((c) => c && c.isBone);
      if (child && child.position.lengthSq() > 1e-6) {
        tail = child.position.clone().multiplyScalar(0.88);
        tail.z += spec.tail[2] * rMul;
      }
      const cap = new VRMSpringBoneCollider(
        new VRMSpringBoneColliderShapeCapsule({
          radius: spec.radius * rMul,
          offset: new THREE.Vector3(
            spec.offset[0] * rMul,
            spec.offset[1] * rMul,
            spec.offset[2] * rMul
          ),
          tail,
        })
      );
      cap.name = "astra-collider-occupant";
      bone.add(cap);
      added.push(cap);
    } else {
      const spheres = spec.spheres || [];
      const bound = skinBoundRadius(vrm, bone);
      spheres.forEach((sp, i) => {
        const x = (sp.lat ? lat * Math.abs(sp.o[0]) * (sp.lat > 0 ? 1 : -1) : sp.o[0]);
        let rad = sp.r;
        if (i === 0 && bound > rad) rad = bound;
        rad = rad + COVER_EXTRA;
        const s = new VRMSpringBoneCollider(
          new VRMSpringBoneColliderShapeSphere({
            radius: rad * rMul,
            offset: new THREE.Vector3(x * rMul, sp.o[1] * rMul, sp.o[2] * rMul),
          })
        );
        s.name = "astra-collider-occupant-" + i;
        bone.add(s);
        added.push(s);
      });
    }
    bone.userData._fleshOccupied = true;
  }
  if (!added.length) return 0;

  let group = null;
  for (const j of mgr.joints) {
    const g = (j.colliderGroups || []).find((x) => x.name === "astra-flesh");
    if (g) { group = g; break; }
  }
  if (group && Array.isArray(group.colliders)) {
    for (const c of added) {
      if (group.colliders.indexOf(c) < 0) group.colliders.push(c);
    }
  } else {
    group = { name: "astra-flesh", colliders: added };
  }
  for (const j of mgr.joints) {
    if (!clothKindAllowed(classify(j))) continue;
    if (!j.colliderGroups) j.colliderGroups = [];
    if (!j.colliderGroups.some((g) => g.name === "astra-flesh")) {
      j.colliderGroups.push(group);
    }
  }
  try {
    if (Array.isArray(mgr.colliders)) {
      for (const c of added) {
        if (!mgr.colliders.includes(c)) mgr.colliders.push(c);
      }
    }
  } catch {
    /* optional */
  }
  return added.length;
}

function attachGluteColliders(vrm) {
  return attachFleshColliders(vrm);
}

/**
 * Take the SKULL out of the fringe.
 *
 * Every hair joint is given the "astra-head" group so twin-tails cannot sink
 * through the head during turns. That is right for hair that swings AROUND
 * the skull and wrong for the fringe, which lies flat against the brow: those
 * roots sit INSIDE the head sphere and are shoved out of it, permanently.
 *
 * Measured on Astra.vrm, 2026-08-16: the head collider has radius 0.111 and
 * the fringe roots sit 0.079-0.088 m from its centre, so 69 fringe joints were
 * penetrating by up to 0.05 m and being pushed forward off the forehead every
 * frame. The sphere is also applied TWICE -- once from the model's own group,
 * once as astra-collider-head -- so the push was doubled.
 *
 * Live A/B with only these colliders removed from the fringe:
 *
 *   chain    before   after
 *   Hair1    -0.42    -0.69       (-1.0 is straight down)
 *   Hair2    -0.70    -0.85
 *   Hair3    -0.92    -0.94
 *
 * AND WHAT NOT TO DO, because it was tried first and measured worse: softening
 * fringe stiffness (0.65 -> 0.26) and raising gravity made Hair1 go -0.63 ->
 * -0.42. A softer spring does not fall further when the thing holding it out
 * is a collider -- it yields to it more easily. Removing the push is the fix;
 * the spring was never the cause. A follow-up sweep of five stiffness/gravity
 * pairs moved the settled result by less than 0.02 once each trial was
 * re-settled from neutral, which is the noise floor.
 *
 * Chosen by GEOMETRY rather than chain name -- root forward of the head origin
 * and at or above brow height, in head-local space -- so a differently-named
 * model gets the same treatment.
 */
function unpinFringe(vrm) {
  const mgr = vrm.springBoneManager;
  const head = vrm.scene.getObjectByName("J_Bip_C_Head")
    || (vrm.humanoid && vrm.humanoid.getRawBoneNode
        && vrm.humanoid.getRawBoneNode("head"));
  if (!mgr || !head) return 0;
  head.updateWorldMatrix(true, false);
  const inv = head.matrixWorld.clone().invert();
  const v = new THREE.Vector3();
  /* Anything at least this big is the skull or a temple, not a hair clip. */
  const SKULL_R = 0.055;
  let touched = 0;
  for (const j of mgr.joints) {
    const name = j?.bone?.name || "";
    if (!/Hair/i.test(name) || !Array.isArray(j.colliderGroups)) continue;
    let root = j.bone;
    while (root.parent && /Hair/i.test(root.parent.name || "")) root = root.parent;
    v.setFromMatrixPosition(root.matrixWorld).applyMatrix4(inv);
    if (!(v.z > 0.06 && v.y > 0.02)) continue;      // not a fringe chain
    if (j.settings) j.settings.__fringe = true;     // applySpringFeel keeps the fringe styled
    const kept = [];
    for (const g of j.colliderGroups) {
      const cs = (g.colliders || []).filter((c) => {
        const r = c?.shape?.radius;
        const big = typeof r === "number" && r >= SKULL_R;
        return !(big || /head|temple/i.test(c?.name || ""));
      });
      if (cs.length) kept.push({ name: g.name + "-fringe", colliders: cs });
    }
    if (kept.length !== j.colliderGroups.length
        || kept.some((g, i) => g.colliders.length !== (j.colliderGroups[i]?.colliders || []).length)) {
      touched += 1;
    }
    j.colliderGroups = kept;
  }
  return touched;
}

/**
 * Hand + forearm colliders so bust spring bones get pushed aside on contact.
 * Body colliders only keep soft tissue off the torso; arms need their own
 * collision volumes or breasts clip through hands during think / fistBump / hug.
 *
 * Capsules on lower arms + spheres on hands/wrists → group "astra-hands"
 * assigned only to bust joints (hair/skirt ignore hands to avoid weird hair).
 */
function attachHandCollidersForBust(vrm) {
  const mgr = vrm.springBoneManager;
  if (!mgr || mgr.joints.size === 0) return 0;

  // Idempotent: skip if already wired
  for (const j of mgr.joints) {
    if (j.colliderGroups?.some((g) => g.name === "astra-hands")) {
      return 0;
    }
  }

  const raw = (name) => vrm.humanoid?.getRawBoneNode(name) ?? null;
  const sceneScale = vrm.scene?.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? (1 / sceneScale) * 0.92 : 1;

  const handColliders = [];

  for (const side of ["left", "right"]) {
    const hand =
      raw(side + "Hand") ||
      vrm.scene.getObjectByName(`J_Bip_${side === "left" ? "L" : "R"}_Hand`);
    const lower =
      raw(side + "LowerArm") ||
      vrm.scene.getObjectByName(`J_Bip_${side === "left" ? "L" : "R"}_LowerArm`);
    const upper =
      raw(side + "UpperArm") ||
      vrm.scene.getObjectByName(`J_Bip_${side === "left" ? "L" : "R"}_UpperArm`);

    // Palm / knuckle spheres — volume that parts the bust (generous radius).
    // VRoid hand bones usually aim local −X or +X toward fingers; sprinkle
    // spheres along a few axes so contact is robust.
    if (hand) {
      /* Radii raised 2026-08-05. Measured closest approach of any arm collider
       * to a bust bone, per pose, as (centre distance − r_collider − r_bust);
       * negative means the volumes overlap and the collider can actually push:
       *
       *   walk      +0.0129    arms swung straight past, never touched
       *   idle      +0.0015    grazing at best
       *   celebrate +0.0046    missed
       *   fistBump  -0.0005    grazing
       *   shy       -0.0195    slight
       *   think     -0.0791    real contact
       *
       * So in the two states she is in almost all the time — standing and
       * walking — the arms passed through with no interaction at all. These
       * are the volumes of an arm INSIDE the sleeve; what has to collide is
       * the outside of it. */
      /* Back to the REAL hand (2026-09-09): 0.049 listed is 0.045 m in the
       * world, a palm. The raised radii above were faking surface contact
       * by swinging the bone -- what the bustTissue vertex pass now renders
       * on the surface itself -- and cost 117 mm of breast swing at shy. */
      const handSpheres = [
        { r: 0.049, o: [0.05, 0, 0.02] },
        { r: 0.049, o: [0.09, 0, 0.03] },
        { r: 0.049, o: [0.06, 0.03, 0.02] },
        { r: 0.049, o: [0.06, -0.03, 0.02] },
        { r: 0.049, o: [-0.04, 0, 0.02] },
      ];
      handSpheres.forEach((spec, i) => {
        const s = new VRMSpringBoneCollider(
          new VRMSpringBoneColliderShapeSphere({
            radius: spec.r * rMul,
            offset: new THREE.Vector3(
              spec.o[0] * rMul,
              spec.o[1] * rMul,
              spec.o[2] * rMul
            ),
          })
        );
        s.name = `astra-collider-hand-${side === "left" ? "L" : "R"}-${i}`;
        hand.add(s);
        handColliders.push(s);
      });
    }

    // Forearm: capsule + mid sphere (think / crossed-arm contact)
    if (lower) {
      let tail = new THREE.Vector3(0.2 * rMul, 0, 0);
      if (hand && hand.parent === lower) {
        const hp = hand.position.clone();
        if (hp.lengthSq() > 1e-6) tail = hp;
      }
      try {
        const cap = new VRMSpringBoneCollider(
          new VRMSpringBoneColliderShapeCapsule({
            radius: 0.060 * rMul,   // the sleeve (55-60 mm), not a fattened arm (2026-09-09)
            offset: new THREE.Vector3(0, 0, 0),
            tail,
          })
        );
        cap.name = `astra-collider-forearm-${side === "left" ? "L" : "R"}`;
        lower.add(cap);
        handColliders.push(cap);
      } catch {
        // Capsule unsupported — fall back to chain of spheres
        for (const t of [0.05, 0.1, 0.15]) {
          const s = new VRMSpringBoneCollider(
            new VRMSpringBoneColliderShapeSphere({
              radius: 0.072 * rMul,
              offset: new THREE.Vector3(t * rMul, 0, 0.01 * rMul),
            })
          );
          s.name = `astra-collider-forearm-s-${side === "left" ? "L" : "R"}-${t}`;
          lower.add(s);
          handColliders.push(s);
        }
      }
    }

    // Upper arm: elbow plus a mid-humerus volume. The single elbow sphere left
    // the length of the upper arm hollow, which is the part that actually
    // brushes the chest during an arm swing.
    if (upper) {
      const upperSpheres = [
        { r: 0.065, o: [0.14, 0, 0.025], tag: "" },
        { r: 0.062, o: [0.07, 0, 0.02], tag: "-mid" },
      ];
      for (const spec of upperSpheres) {
        const s = new VRMSpringBoneCollider(
          new VRMSpringBoneColliderShapeSphere({
            radius: spec.r * rMul,
            offset: new THREE.Vector3(spec.o[0] * rMul, spec.o[1] * rMul, spec.o[2] * rMul),
          })
        );
        s.name = `astra-collider-upperarm${spec.tag}-${side === "left" ? "L" : "R"}`;
        upper.add(s);
        handColliders.push(s);
      }
    }
  }

  if (!handColliders.length) return 0;

  // Slightly stronger chest “shelf” so tissue can’t sink into torso when pushed
  const chest =
    raw("upperChest") ||
    raw("chest") ||
    vrm.scene.getObjectByName("J_Bip_C_UpperChest") ||
    vrm.scene.getObjectByName("J_Bip_C_Chest");
  if (chest && !chest.getObjectByName("astra-collider-chest-front")) {
    const shelf = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({
        radius: 0.12 * rMul,
        offset: new THREE.Vector3(0, -0.02, 0.08),
      })
    );
    shelf.name = "astra-collider-chest-front";
    chest.add(shelf);
    // attach to body group if present on joints
    for (const j of mgr.joints) {
      if (classify(j) !== "bust") continue;
      const body = j.colliderGroups?.find((g) => g.name === "astra-body");
      if (body && Array.isArray(body.colliders) && !body.colliders.includes(shelf)) {
        body.colliders.push(shelf);
      }
    }
  }

  const handGroup = { name: "astra-hands", colliders: handColliders };

  let bustCount = 0;
  for (const j of mgr.joints) {
    if (classify(j) !== "bust") continue;
    if (!j.colliderGroups) j.colliderGroups = [];
    if (!j.colliderGroups.some((g) => g.name === "astra-hands")) {
      j.colliderGroups.push(handGroup);
      bustCount++;
    }
  }

  // Register with manager if it tracks colliders globally
  try {
    if (Array.isArray(mgr.colliders)) {
      for (const c of handColliders) {
        if (!mgr.colliders.includes(c)) mgr.colliders.push(c);
      }
    }
  } catch {
    /* optional */
  }

  return bustCount > 0 ? handColliders.length : 0;
}

/* ASTRA_SKIRT_HANDS (batch clipfix2): the skirt panels deflect around her hands.
 * Live 14 Oct, low front: standing idle, the hem and panels cut through her fingers. astra-hands stays
 * bust-only; this is a separate, hand-SIZED group (palm, fingers, wrist + bell cuff) given to the skirt
 * panel joints only. No forearm or upper-arm capsules (the 12 Sep sleeve tear came from limb capsules
 * on cloth). Model units, like the VRoid colliders. Off: nothing added. */
function attachSkirtHandColliders(vrm) {
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr || mgr.joints.size === 0) return 0;
  for (const j of mgr.joints) if (j.colliderGroups?.some((g) => g.name === "astra-skirt-hands")) return 0;
  const raw = (name) => vrm.humanoid?.getRawBoneNode(name) ?? null;
  const sceneScale = vrm.scene?.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? (1 / sceneScale) * 0.92 : 1;
  const cols = [];
  for (const side of ["left", "right"]) {
    const hand = raw(side + "Hand"); if (!hand) continue;
    const sx = side === "left" ? 1 : -1, tag = side === "left" ? "L" : "R";
    for (const [r, x, z, n] of [[0.040, -0.01, 0.0, "wrist-cuff"], [0.042, 0.05, 0.01, "palm"], [0.030, 0.10, 0.01, "fingers"], [0.024, 0.14, 0.01, "tips"]]) {
      const c = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapeSphere({ radius: r * rMul, offset: new THREE.Vector3(sx * x * rMul, 0, z * rMul) }));
      c.name = `astra-skirt-hand-${tag}-${n}`; hand.add(c); cols.push(c);
    }
  }
  if (!cols.length) return 0;
  const g = { name: "astra-skirt-hands", colliders: cols };
  let n = 0;
  for (const j of mgr.joints) {
    if (!isSkirtPanel(j)) continue;
    if (!j.colliderGroups) j.colliderGroups = [];
    j.colliderGroups.push(g); n++;
  }
  try { if (Array.isArray(mgr.colliders)) for (const c of cols) if (!mgr.colliders.includes(c)) mgr.colliders.push(c); } catch (e) { console.warn("[springs] skirt hands: collider list not extendable", e); }
  return n ? cols.length : 0;
}

function setupVrmSprings(vrm, feel = "natural") {
  const notes = [];
  const mgr = vrm.springBoneManager;
  if (!mgr) {
    return {
      feel,
      collidersAttached: false,
      jointCount: 0,
      colliderCount: 0,
      notes: ["No springBoneManager on this VRM"]
    };
  }
  const jointCount = mgr.joints.size;
  if (jointCount === 0) {
    notes.push("Zero spring joints \u2014 enable springs in VRoid before export");
  } else {
    const counts = {};
    for (const j of mgr.joints) {
      const k = classify(j);
      counts[k] = (counts[k] ?? 0) + 1;
    }
    notes.push(
      `Joints: ${jointCount} (${Object.entries(counts).map(([k, v]) => `${k}:${v}`).join(", ")})`
    );
  }
  assignSpringCenters(vrm);
  notes.push("Centers: hair\u2192head, skirt\u2192hips, bust\u2192upperChest");
  const added = attachBodyColliders(vrm);
  notes.push(
    added > 0 ? `Added ${added} soft-tissue colliders` : "Body colliders already present / skipped"
  );
  const underHair = attachHairBodyColliders(vrm);
  notes.push(
    underHair > 0 ? `Shoulders and back under the hair: ${underHair} capsules` : "Hair body colliders already present"
  );
  const flesh = attachFleshColliders(vrm);
  notes.push(
    flesh > 0
      ? `Flesh colliders on occupying bones: ${flesh}`
      : "Flesh colliders already present / no flesh bones yet"
  );
  /* The fringe must not be pushed off the forehead by the skull sphere it
   * sits inside. Runs AFTER attachBodyColliders, which is what hands the
   * head group to every hair joint in the first place. */
  const unpinned = unpinFringe(vrm);
  notes.push(
    unpinned > 0
      ? `Unpinned ${unpinned} fringe joint(s) from the skull collider`
      : "No fringe chains found to unpin"
  );
  // Hands/forearms push bust springs aside (think, hug, fistBump, arms cross)
  const hands = attachHandCollidersForBust(vrm);
  /* ASTRA_SKIRT_HANDS: settings may still be in flight; attach once they say on. */
  loadVesselSettings().then(() => { if (vesselSettings.skirt_hands) { try { const k = attachSkirtHandColliders(vrm); if (k) console.info(`[springs] skirt hands: ${k} colliders on the skirt panels`); } catch (e) { console.warn("[springs] skirt hands", e); } } });
  notes.push(
    hands > 0
      ? `Hand/forearm colliders for bust: ${hands} volumes → astra-hands`
      : "Hand colliders already present / no bust joints"
  );
  applySpringFeel(vrm, feel);
  notes.push(`Feel: ${SPRING_PROFILES[feel].label} (depth falloff on)`);
  try {
    mgr.setInitState();
  } catch {
  }
  return {
    feel,
    collidersAttached: added > 0 || hands > 0 || mgr.colliders.length > 0,
    jointCount,
    colliderCount: mgr.colliders?.length ?? 0,
    notes
  };
}
const _baseGrav = /* @__PURE__ */ new WeakMap();
/* Resting drag per joint. The gait pulse used to RAISE drag on every turn
 * and never lower it: measured live 2026-09-04, every hair joint sat at the
 * 0.78 cap, root to tip, 78% damped, hanging wherever the last walk left
 * it, until a softness change re-applied the feel and it all dropped at
 * once. Drag relaxes here the way gravity does. */
const _baseDrag = /* @__PURE__ */ new WeakMap();
/**
 * Drive secondary motion from gait. Bust/skirt get heel impact on gravity.
 * Hair gets a light gravity + drag pulse from walk and yaw rate so tips lag
 * on turns instead of looking frozen.
 * @param impact 0..1 heel energy
 * @param walk walk blend 0..1
 * @param yawRate optional rad/s (absolute magnitude used)
 */
function pulseSpringsFromGait(vrm, impact, walk, yawRate = 0) {
  const mgr = vrm.springBoneManager;
  if (!mgr) return;
  const yaw = Math.min(2.5, Math.abs(yawRate || 0));
  for (const j of mgr.joints) {
    const kind = classify(j);
    if (!_baseGrav.has(j)) {
      _baseGrav.set(j, j.settings.gravityPower);
    }
    const base = _baseGrav.get(j);
    if (kind === "hair") {
      if (!_baseDrag.has(j)) _baseDrag.set(j, j.settings.dragForce);
      const baseDrag = _baseDrag.get(j);
      // Settle when still; while moving, tips hang a little more and drag rises
      // with yaw so twin-tails trail the turn instead of locking to the head.
      if (walk < 0.04 && yaw < 0.08) {
        j.settings.gravityPower += (base - j.settings.gravityPower) * 0.1;
        if (j.settings.dragForce != null) {
          j.settings.dragForce += (baseDrag - j.settings.dragForce) * 0.1;
        }
        continue;
      }
      const boost = Math.min(0.1, impact * 0.08 + walk * 0.04 + yaw * 0.035);
      const target = base + boost;
      j.settings.gravityPower += (target - j.settings.gravityPower) * 0.28;
      // Slight drag rise on hard yaw so tips do not whip forever -- bounded
      // above the resting drag, and it comes back down when she is still.
      if (j.settings.dragForce != null) {
        if (yaw > 0.4) {
          j.settings.dragForce = Math.min(Math.min(0.78, baseDrag + 0.12), j.settings.dragForce + yaw * 0.004);
        } else {
          j.settings.dragForce += (baseDrag - j.settings.dragForce) * 0.06;
        }
      }
      continue;
    }
    if (walk < 0.05) {
      j.settings.gravityPower += (base - j.settings.gravityPower) * 0.12;
      continue;
    }
    const boost = kind === "bust" ? Math.min(0.38, impact * 0.55 + walk * 0.08) : Math.min(0.14, impact * 0.2 + walk * 0.025);
    const target = base + boost;
    j.settings.gravityPower += (target - j.settings.gravityPower) * 0.35;
  }
}

/**
 * A collider the POINTER drives, so the cursor can push her around.
 *
 * PARENTED TO THE CHEST BONE, not to the scene, and that is not a detail.
 *
 * The obvious construction is a node in world space that follows the cursor,
 * since the pointer is not attached to her. It does not work: measured, a
 * scene-parented collider of radius 0.30 m driven straight through the bust
 * moved it 2.46 mm — i.e. it was never evaluated at all. The joints carry a
 * `center` (see assignSpringCenters), so collision is resolved in centre space,
 * and a collider sitting outside that hierarchy does not land where the solver
 * looks for it. Every collider that DOES work here hangs off a bone.
 *
 * So this hangs off the chest and `set()` converts the cursor's world point
 * into chest-local space each time. Same hierarchy as the hand and forearm
 * volumes, same space as the joints it has to push.
 *
 * Assigned to bust joints only. Hair and skirt are deliberately excluded — a
 * cursor dragging hair around reads as a glitch rather than as contact.
 *
 * @returns {{node: THREE.Object3D, set(x,y,z): void, hide(): void, radius: number}|null}
 */
function attachPointerCollider(vrm, radius = 0.075) {
  const mgr = vrm.springBoneManager;
  if (!mgr || !vrm.scene) return null;
  const joints = Array.from(mgr.joints || []);
  if (!joints.length) return null;

  const raw = (n) => vrm.humanoid?.getRawBoneNode(n) ?? null;
  const host =
    raw("upperChest") || raw("chest") || raw("spine") ||
    vrm.scene.getObjectByName("J_Bip_C_UpperChest") ||
    vrm.scene.getObjectByName("J_Bip_C_Chest") ||
    vrm.scene;

  const existing = host.getObjectByName && host.getObjectByName("astra-pointer-node");
  const node = existing || new THREE.Object3D();
  if (!existing) {
    node.name = "astra-pointer-node";
    host.add(node);
  }
  const _wp = new THREE.Vector3();

  const sceneScale = vrm.scene.scale?.x || 1;
  const rMul = sceneScale > 0.05 && sceneScale < 0.95 ? (1 / sceneScale) * 0.92 : 1;
  const r = radius * rMul;

  let collider = node.getObjectByName("astra-collider-pointer");
  if (!collider) {
    collider = new VRMSpringBoneCollider(
      new VRMSpringBoneColliderShapeSphere({ radius: r, offset: new THREE.Vector3(0, 0, 0) })
    );
    collider.name = "astra-collider-pointer";
    node.add(collider);
  }

  const group = { name: "astra-pointer", colliders: [collider] };
  for (const j of joints) {
    if (classify(j) !== "bust") continue;
    if (!j.colliderGroups) j.colliderGroups = [];
    if (!j.colliderGroups.some((g) => g.name === "astra-pointer")) {
      j.colliderGroups.push(group);
    }
  }

  // Parked far away when the cursor is not on her, so a stale position cannot
  // sit inside her chest pressing outward forever.
  const PARKED = -1000;
  node.position.set(0, PARKED, 0);
  node.updateMatrixWorld(true);

  return {
    node,
    host,
    radius: r,
    /** @param x,y,z WORLD position of the cursor hit. */
    set(x, y, z) {
      _wp.set(x, y, z);
      if (host.isObject3D && host !== vrm.scene) {
        host.updateWorldMatrix(true, false);
        host.worldToLocal(_wp);
      }
      node.position.copy(_wp);
      node.updateMatrixWorld(true);
    },
    hide() {
      node.position.set(0, PARKED, 0);
      node.updateMatrixWorld(true);
    },
  };
}

/** One-shot soft impulse for contact gestures (fist bump, high-five). */
/**
 * The resting gravity the gait pulse and the impulses relax toward, taken
 * from the joints as they are NOW. applySpringFeel caches it before the
 * per-strand hair profiles multiply gravity, so after every walk the hair
 * drained back to the un-profiled value (2026-09-04, seen live as the walk
 * "resetting" the hair). Called after the profiles go on.
 */
function rebaseGravity(vrm, kind = "hair") {
  const mgr = vrm && vrm.springBoneManager;
  if (!mgr) return 0;
  let n = 0;
  for (const j of mgr.joints) {
    if (kind && classify(j) !== kind) continue;
    _baseGrav.set(j, j.settings.gravityPower);
    _baseDrag.set(j, j.settings.dragForce);
    n++;
  }
  return n;
}

function impulseSprings(vrm, amount = 0.12) {
  const mgr = vrm.springBoneManager;
  if (!mgr) return;
  const a = Math.max(0, Math.min(0.35, amount));
  for (const j of mgr.joints) {
    const kind = classify(j);
    if (kind === "other") continue;
    if (!_baseGrav.has(j)) _baseGrav.set(j, j.settings.gravityPower);
    const base = _baseGrav.get(j);
    const mul = kind === "bust" ? 1.2 : kind === "hair" ? 0.7 : 1;
    j.settings.gravityPower = Math.min(0.72, base + a * mul);
  }
}
export {
  attachHairBodyColliders,
  rebaseGravity,
  SPRING_PROFILES,
  applySpringFeel,
  springFeelFromSoftness,
  assignSpringCenters,
  attachBodyColliders,
  attachFleshColliders,
  attachGluteColliders,
  attachHandCollidersForBust,
  attachPointerCollider,
  impulseSprings,
  pulseSpringsFromGait,
  setupVrmSprings
};
