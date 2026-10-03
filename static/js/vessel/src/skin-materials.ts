/**
 * Realistic skin / identity material polish for Ready Player Me / Wolf3D assets.
 * Keeps albedo maps (pores, freckles, lips, iris) and tunes physical response.
 */

import * as THREE from "three";

export type MaterialRole =
  | "skin"
  | "body"
  | "eye"
  | "teeth"
  | "hair"
  | "cloth"
  | "glasses"
  | "other";

export function classifyMeshMaterial(meshName: string, matName: string): MaterialRole {
  const n = `${meshName} ${matName}`.toLowerCase();
  if (/eye|iris|cornea|sclera/i.test(n) && !/brow|lash|line/i.test(n)) return "eye";
  if (/teeth|tooth|gum/i.test(n)) return "teeth";
  if (/glass|spectac/i.test(n)) return "glasses";
  if (/hair|brow|lash/i.test(n)) return "hair";
  if (/skin|face|head|mouth/i.test(n)) return "skin";
  if (/body/i.test(n) && !/outfit|cloth|top|bottom/i.test(n)) return "body";
  if (/outfit|cloth|top|bottom|footwear|shoe|dress|onepiece/i.test(n)) return "cloth";
  return "other";
}

/** Soft identity palette — warm skin bias, cool iris, dark hair keep. */
export interface IdentityLook {
  /** Multiply on skin albedo (warm life) */
  skinWarmth: string;
  /** Iris tint multiply */
  iris: string;
  /** Subtle cheek/lip life via emissive */
  flush: string;
  /** Hair multiply (keep map) */
  hair: string;
  /** Glasses frame accent */
  glasses: string;
}

export const ASTRA_IDENTITY: IdentityLook = {
  // Near-white multiply preserves freckles/pores in the albedo map
  skinWarmth: "#fff2ea",
  iris: "#2f5f7a", // cool steel-blue eyes — identifying feature
  flush: "#d49284",
  hair: "#1e1612", // dark brown-black, keeps strand map
  glasses: "#121018", // dark frames (model glasses mesh)
};

/**
 * Apply realistic material response + identity features.
 * Never strips skin/face maps — those carry pores, freckles, lips, iris detail.
 */
export function polishRealisticMaterials(
  root: THREE.Object3D,
  identity: IdentityLook = ASTRA_IDENTITY,
) {
  const skinMul = new THREE.Color(identity.skinWarmth);
  const irisMul = new THREE.Color(identity.iris);
  const flush = new THREE.Color(identity.flush);
  const hairMul = new THREE.Color(identity.hair);
  const glassCol = new THREE.Color(identity.glasses);

  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh || !mesh.material) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const mat of mats) {
      if (!mat) continue;
      const m = mat as THREE.MeshPhysicalMaterial;
      if (!m.isMaterial) continue;
      const role = classifyMeshMaterial(mesh.name, m.name || "");

      // Common: no cutout discard on opaque human meshes
      if ("alphaTest" in m && role !== "hair") m.alphaTest = 0;
      m.side = THREE.FrontSide;

      if (role === "skin" || role === "body") {
        // Keep albedo map (skin detail). Warm multiply for life.
        if (m.color) m.color.copy(skinMul);
        m.metalness = 0;
        m.roughness = role === "skin" ? 0.52 : 0.68;
        // Soft sheen ≈ subsurface scatter read without custom shader
        if ("sheen" in m) {
          m.sheen = role === "skin" ? 0.35 : 0.2;
          m.sheenRoughness = 0.62;
          m.sheenColor = new THREE.Color("#e8b8a4");
        }
        if ("clearcoat" in m) {
          m.clearcoat = role === "skin" ? 0.06 : 0.02;
          m.clearcoatRoughness = 0.6;
        }
        if (m.emissive && role === "skin") {
          m.emissive.copy(flush);
          m.emissiveIntensity = 0.028;
        }
        // Prefer map detail over heavy tint
        if (m.map) m.color.lerp(new THREE.Color("#ffffff"), 0.15);
        m.envMapIntensity = 1.0;
      } else if (role === "eye") {
        if (m.color) m.color.copy(irisMul);
        m.metalness = 0.05;
        m.roughness = 0.12;
        if ("clearcoat" in m) {
          m.clearcoat = 0.65;
          m.clearcoatRoughness = 0.08;
        }
        if (m.emissive) {
          m.emissive.copy(irisMul);
          m.emissiveIntensity = 0.12;
        }
        m.envMapIntensity = 1.35;
      } else if (role === "teeth") {
        if (m.color) m.color.set("#f5f0e8");
        m.roughness = 0.35;
        m.metalness = 0;
      } else if (role === "hair") {
        // Keep hair map; dark identity multiply
        if (m.color) m.color.copy(hairMul);
        m.roughness = 0.72;
        m.metalness = 0.02;
        if ("sheen" in m) {
          m.sheen = 0.25;
          m.sheenRoughness = 0.4;
          m.sheenColor = new THREE.Color("#5a4030");
        }
      } else if (role === "glasses") {
        if (m.color) m.color.copy(glassCol);
        m.metalness = 0.55;
        m.roughness = 0.25;
        if ("clearcoat" in m) {
          m.clearcoat = 0.4;
          m.clearcoatRoughness = 0.15;
        }
        // Keep transparent lenses if present
        if (m.transparent || /lens/i.test(m.name || "")) {
          m.transparent = true;
          m.opacity = Math.min(m.opacity ?? 1, 0.85);
        }
      }

      m.needsUpdate = true;
    }
  });
}

/**
 * Outfit recolor for textured realistic cloth — multiply, keep maps.
 */
export function tintClothKeepMap(
  m: THREE.MeshPhysicalMaterial,
  hex: string,
  opts?: { metalness?: number; roughness?: number; emissive?: string; emissiveIntensity?: number },
) {
  const c = new THREE.Color(hex);
  // Lift dark outfit tints so multiply still reads on textured albedo
  const hsl = { h: 0, s: 0, l: 0 };
  c.getHSL(hsl);
  c.setHSL(hsl.h, Math.min(1, hsl.s * 1.05), Math.min(0.75, Math.max(0.22, hsl.l)));
  m.color.copy(c);
  // Keep map if present
  m.metalness = opts?.metalness ?? 0.08;
  m.roughness = opts?.roughness ?? 0.7;
  if (opts?.emissive && m.emissive) {
    m.emissive.set(opts.emissive);
    m.emissiveIntensity = opts.emissiveIntensity ?? 0.08;
  }
  m.needsUpdate = true;
}
