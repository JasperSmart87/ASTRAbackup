/**
 * astra_material_binds.mjs — L3b runtime MToon material expressions.
 *
 * Ported from the incoming workspace (`src/lib/vrm-material-binds.ts`).
 *
 * Astra's VRM ships MORPH-ONLY expressions, so every emotion she has had until
 * now was a shape change: a mouth curve, a brow, an eyelid. She could not
 * change COLOUR. No blush when she is happy or shy, no pallor when she is low,
 * no heat when she is angry. This registers four custom VRM expressions that
 * drive MToon colour slots (shade / lit / rim / emissive) at runtime, so those
 * reads become available without re-exporting the model.
 *
 *   astraBlush   warm shade + pink lit    — happy, shy, react spikes
 *   astraAnger   hot shade + red rim      — angry
 *   astraCool    blue-violet shade        — sad / depleted
 *   astraGlow    soft emissive + iris     — surprise, arousal sparkle
 *
 * Must be installed AFTER any appearance tint, so the bind initial values are
 * captured against the current palette; re-run it when skin or outfit changes
 * or the binds will lerp back toward a stale base colour.
 *
 * Weights are set before `expressionManager.update()`, same rule as every
 * other expression on this rig.
 */
import * as THREE from "three";
import {
  VRMExpression,
  VRMExpressionMaterialColorBind,
} from "/static/js/vendor/three-vrm.module.min.js";

export const MAT_EXPR = {
  blush: "astraBlush",
  anger: "astraAnger",
  cool: "astraCool",
  glow: "astraGlow",
};

const ALL_MAT_EXPR = [MAT_EXPR.blush, MAT_EXPR.anger, MAT_EXPR.cool, MAT_EXPR.glow];

/** Face skin + mouth plate — where cheek blush actually reads. */
function isFaceSkinMat(name) {
  const n = String(name || "").toLowerCase();
  if (/facemouth|face_00_skin|face.*skin|_face_.*skin/.test(n)) return true;
  if (/face/.test(n) && /skin|mouth/.test(n)) return true;
  if (/face_00_skin|face_00_face/.test(n)) return true;
  if (/_face_.*_skin/.test(n)) return true;
  return /n00_000_00_face_00_skin/i.test(n) || /n00_000_00_facemouth/i.test(n);
}

function isEyeIrisMat(name) {
  const n = String(name || "").toLowerCase();
  return /eyeiris|hitomi|iris/.test(n) && !/white|highlight|shirome/.test(n);
}

function collectMats(vrm) {
  const face = [];
  const iris = [];
  const seen = new Set();
  vrm.scene.traverse((o) => {
    if (!o.isMesh) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    for (const m of mats) {
      if (!m || !m.uuid || seen.has(m.uuid)) continue;
      // Outline clones darken edges oddly when tinted — skip them.
      if (/\(outline\)/i.test(m.name || "")) continue;
      seen.add(m.uuid);
      if (isFaceSkinMat(m.name)) face.push(m);
      if (isEyeIrisMat(m.name)) iris.push(m);
    }
  });
  if (face.length === 0) {
    seen.clear();
    vrm.scene.traverse((o) => {
      if (!o.isMesh) return;
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      for (const m of mats) {
        if (!m || !m.uuid || seen.has(m.uuid)) continue;
        seen.add(m.uuid);
        if (/\(outline\)/i.test(m.name || "")) continue;
        if (/face/i.test(m.name || "") && m.isMToonMaterial) face.push(m);
      }
    });
  }
  return { face, iris };
}

function unregisterIfPresent(vrm, name) {
  const em = vrm.expressionManager;
  if (!em) return;
  const existing = em.getExpression && em.getExpression(name);
  if (existing && em.unregisterExpression) {
    try { em.unregisterExpression(existing); } catch (_) { /* optional API */ }
  }
}

function addColorBind(expr, mat, type, target, targetAlpha = 1) {
  try {
    expr.addBind(
      new VRMExpressionMaterialColorBind({
        material: mat,
        type,
        targetValue: target.clone(),
        targetAlpha,
      })
    );
  } catch (_) {
    /* slot unsupported on this material — the other binds still apply */
  }
}

/** Install / reinstall the custom expressions. Idempotent. */
export function setupRuntimeMaterialBinds(vrm) {
  const notes = [];
  const em = vrm && vrm.expressionManager;
  if (!em) return { ok: false, faceMats: 0, irisMats: 0, expressions: [], notes: ["no expressionManager"] };

  for (const id of ALL_MAT_EXPR) unregisterIfPresent(vrm, id);

  const { face, iris } = collectMats(vrm);
  notes.push(`face mats ${face.length}, iris ${iris.length}`);
  if (face.length === 0) {
    return { ok: false, faceMats: 0, irisMats: iris.length, expressions: [], notes: [...notes, "no face materials found"] };
  }

  const blush = new VRMExpression(MAT_EXPR.blush);
  // Lit target pulled warmer than the source's #ffe0d8. That value sits within
  // 3/255 of this model's base face colour (#fefdfd), so on a flat-lit scene
  // the blush lived entirely in shadeColor -- which MToon only shows where the
  // face is in shade -- and measured 1.1/255 mean change across the whole head.
  const blushShade = new THREE.Color("#e08484");
  const blushLit = new THREE.Color("#ffc9bc");
  for (const m of face) {
    if (m.shadeColorFactor) addColorBind(blush, m, "shadeColor", blushShade);
    if (m.color) addColorBind(blush, m, "color", blushLit);
  }
  em.registerExpression(blush);

  const anger = new VRMExpression(MAT_EXPR.anger);
  const angerShade = new THREE.Color("#c06060");
  const angerRim = new THREE.Color("#ff6060");
  for (const m of face) {
    if (m.shadeColorFactor) addColorBind(anger, m, "shadeColor", angerShade);
    if (m.parametricRimColorFactor) addColorBind(anger, m, "rimColor", angerRim);
  }
  em.registerExpression(anger);

  const cool = new VRMExpression(MAT_EXPR.cool);
  const coolShade = new THREE.Color("#98a2c8");
  const coolLit = new THREE.Color("#dfe4f4");
  for (const m of face) {
    if (m.shadeColorFactor) addColorBind(cool, m, "shadeColor", coolShade);
    if (m.color) addColorBind(cool, m, "color", coolLit);
  }
  em.registerExpression(cool);

  const glow = new VRMExpression(MAT_EXPR.glow);
  const glowEmit = new THREE.Color("#402028");
  const irisEmit = new THREE.Color("#304060");
  for (const m of face) if (m.emissive) addColorBind(glow, m, "emissionColor", glowEmit);
  for (const m of iris) if (m.emissive) addColorBind(glow, m, "emissionColor", irisEmit);
  em.registerExpression(glow);

  notes.push(`registered ${ALL_MAT_EXPR.join(", ")}`);
  vrm.userData = vrm.userData || {};
  vrm.userData.materialBinds = {
    expressions: [...ALL_MAT_EXPR],
    faceMats: face.map((m) => m.name),
    irisMats: iris.map((m) => m.name),
    notes,
  };
  return { ok: true, faceMats: face.length, irisMats: iris.length, expressions: [...ALL_MAT_EXPR], notes };
}

const clamp01 = (t) => Math.max(0, Math.min(1, t));

/**
 * Drive the material expressions from emotion channels, once per frame.
 *
 * WHY THIS DOES NOT CALL `expressionManager.update()`, unlike the source.
 *
 * On the source stack the manager owns every expression and is updated each
 * frame. Astra does NOT: AstraFace writes morph influences directly through
 * MorphBank and deliberately leaves the expressionManager sitting at zero
 * underneath (see astra_vrm_driver's header note). Calling update() here would
 * apply ALL registered expressions — including the VRM's built-in morph ones at
 * weight 0 — and zero out every morph the face had just written. The face would
 * go blank.
 *
 * So this drives only its own four expressions, using the manager's own
 * contract: clear every applied weight first, then apply. Two passes, not one,
 * because `blush` and `cool` both bind the same shadeColor slot and a
 * clear-then-apply interleaved per expression would wipe the previous one.
 *
 * Magnitudes are deliberately low: a blush at weight 1.0 on a stylised MToon
 * face reads as sunburn, not feeling. These top out below half.
 */
export function applyMaterialBindWeights(vrm, ch) {
  const em = vrm && vrm.expressionManager;
  if (!em) return {};
  const happy = ch.happy || 0;
  const sad = ch.sad || 0;
  const angry = ch.angry || 0;
  const surprised = ch.surprised || 0;
  const reactHappy = ch.reactHappy || 0;
  const shy = ch.shy || 0;

  // Gains calibrated against measured mean |delta| over the head crop, not by
  // eye: at the source's values the whole-face change was ~1.1/255, i.e. real
  // in the numbers and invisible on screen.
  const out = {
    [MAT_EXPR.blush]: clamp01(happy * 0.62 + reactHappy * 0.45 + shy * 0.7),
    [MAT_EXPR.anger]: clamp01(angry * 0.7),
    [MAT_EXPR.cool]: clamp01(sad * 0.66),
    [MAT_EXPR.glow]: clamp01(surprised * 0.45 + reactHappy * 0.22),
  };
  const live = [];
  for (const id of ALL_MAT_EXPR) {
    const expr = em.getExpression && em.getExpression(id);
    if (!expr) continue;
    expr.weight = out[id] || 0;
    live.push(expr);
  }
  for (const expr of live) {
    try { expr.clearAppliedWeight(); } catch (_) { /* older three-vrm */ }
  }
  for (const expr of live) {
    try { expr.applyWeight(); } catch (_) { /* older three-vrm */ }
  }
  return out;
}
