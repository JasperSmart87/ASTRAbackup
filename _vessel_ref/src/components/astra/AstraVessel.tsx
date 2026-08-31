"use client";

/**
 * Astra 3D vessel — realistic Ready Player Me / Wolf3D avatar
 * with research gait, two-bone foot IK, and optional VRoid soft-tissue.
 *
 * Visual identity: baked skin maps (pores/freckles/lips) + iris/hair polish.
 * Soft-tissue (J_Sec_*) only applies when present on anime fallback.
 */

import {
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  type MutableRefObject,
} from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import {
  ContactShadows,
  OrbitControls,
  useGLTF,
} from "@react-three/drei";
import * as THREE from "three";
import {
  paletteFromMood,
  type CognitiveState,
  type MoodState,
} from "@/lib/mood";
import {
  profileFromMood,
  pickWaypoint,
  type VesselAction,
} from "@/lib/vessel-actions";
import { sampleGait, gaitToBoneDeltas } from "@/lib/gait";
import {
  collectJiggleBones,
  stepJiggle,
  createHipSoft,
  stepHipSoft,
} from "@/lib/jiggle";
import { applyFootIK, createFootPlant } from "@/lib/two-bone-ik";
import {
  OUTFITS,
  outfitById,
  isRemovableClothMesh,
  classifyClothMaterial,
  type OutfitId,
  type OutfitPalette,
} from "@/lib/outfits";
import type { SpeechPlan } from "@/lib/speech";
import {
  polishRealisticMaterials,
  tintClothKeepMap,
  ASTRA_IDENTITY,
} from "@/lib/skin-materials";
import {
  skinById,
  identityFromSkin,
  type SkinId,
} from "@/lib/appearance";

const MODEL_URL = "/models/astra-realistic.glb";
/** Anime fallback kept at /models/astra.glb */
const ANIME_MODEL_URL = "/models/astra.glb";

export interface VesselProps {
  mood: MoodState;
  cognitive: CognitiveState;
  speech?: SpeechPlan | null;
  follow?: boolean;
  mode?: "companion" | "room";
  className?: string;
  /** Cloth palette id */
  outfit?: OutfitId | string;
  /** Skin tone id from appearance config */
  skin?: SkinId | string;
  onActionChange?: (action: VesselAction, label: string) => void;
}

/* ─── Soft-tissue / proportion props ────────────────────────────────
 * Anime: J_Sec_* secondary bones for bust/butt.
 * Realistic (RPM/Wolf3D): no secondary bones — hip bone scale with full
 * Spine+UpLeg cancel so only hip-weighted skin (pelvis/butt) gains volume,
 * plus a one-time posterior vertex push on outfit bottoms.
 */
const PROP = {
  bust1: 2.2,
  bust2: 1.4,
  bustForward: 0.015,
  bustOut: 0.0055,
  bustPitch: 0.1,
  hipWidth: 1.0,
  hipDepth: 1.0,
  skirtBack0: 1.65,
  skirtBack1: 1.5,
  skirtBack2: 1.32,
  coatSkirtBack: 1.48,
  skirtSide0: 1.12,
  skirtSide1: 1.06,
} as const;

/** Realistic soft-tissue volume (vertex-first; bone width only on hips). */
const REAL_BUTT = {
  hipWidth: 1.0,
  hipDepth: 1.0,
  hipY: 1.0,
  vertexBack: 0.12,
  vertexOut: 0.07,
  vertexUp: 0.014,
  /** mild uniform hip width via Hips X only — cancelled on Spine+UpLeg */
  hipWidthBone: 1.1,
} as const;

/** Bust volume — vertex push on outfit top / body (no spine scale = no arm balloon). */
const REAL_BUST = {
  /** forward projection (meters) — readable bust volume */
  forward: 0.11,
  /** outward from sternum */
  out: 0.07,
  /** slight drop for natural hang */
  down: 0.014,
  /** breast center Y (bind pose, outfit top) */
  yCenter: 1.33,
  /** half-separation of peaks on X */
  xSep: 0.065,
  /** influence radius — wide enough to hit dense top mesh */
  radius: 0.16,
  /** Y half-band around center */
  yBand: 0.16,
  /** min front Z to count as chest */
  minFrontZ: -0.01,
  bodyYCenter: 1.05,
  bodyYScale: 0.9,
} as const;

/**
 * Upper-arm hang from bind.
 * Wolf3D/RPM: arms sit near A/T hybrid — need +X (down) and ±Y (in to sides).
 * VRoid T-pose: large +X only.
 */
const ARM_HANG_ANIME = 1.05;
const ARM_REAL = {
  hangX: 0.7,
  hangY: 0.95, // strong pull-in from T — mirrored L− / R+
  hangZ: 0.02,
  swingZ: 0.78,
  elbowX: 0.65,
} as const;

function hexColor(hex: string) {
  return new THREE.Color(hex);
}

function setBoneScale(bone: THREE.Bone | undefined, x: number, y: number, z: number) {
  if (!bone) return;
  bone.scale.set(x, y, z);
}

/**
 * Realistic butt volume via Hips scale.
 * Spine + both UpLegs get inverse scale so torso/thighs stay net 1;
 * only hip-weighted mesh (pelvis + seat of bottoms) expands.
 */
function applyRealisticHipVolume(boneMap: Record<string, THREE.Bone | undefined>) {
  // Width-only hip bone scale (uniform on X). Depth/butt comes from vertices
  // so the leg chain stays orthonormal for two-bone IK.
  const w = REAL_BUTT.hipWidthBone ?? 1;
  const inv = 1 / w;
  setBoneScale(boneMap.Hips, w, 1, 1);
  setBoneScale(boneMap.Spine, inv, 1, 1);
  setBoneScale(boneMap.LeftUpLeg, inv, 1, 1);
  setBoneScale(boneMap.RightUpLeg, inv, 1, 1);
  setBoneScale(boneMap.LeftLeg, 1, 1, 1);
  setBoneScale(boneMap.RightLeg, 1, 1, 1);
  setBoneScale(boneMap.LeftFoot, 1, 1, 1);
  setBoneScale(boneMap.RightFoot, 1, 1, 1);
}

/**
 * One-time bind-pose posterior push on bottoms (and body if present).
 * Targets hip-weighted verts behind the pelvis — readable seat volume.
 */
function enhanceButtGeometry(root: THREE.Object3D) {
  root.traverse((obj) => {
    const mesh = obj as THREE.SkinnedMesh;
    if (!mesh.isMesh || !mesh.geometry) return;
    if (!/Wolf3D_Outfit_Bottom|Wolf3D_Body|Bottom|Bottoms/i.test(mesh.name)) return;
    const geo = mesh.geometry;
    if (geo.userData.buttEnhanced === "v3") return;
    // Re-run if older pass already marked geometry (HMR / prop bump)
    if (geo.userData.buttEnhanced && geo.userData.buttBackup) {
      const bak = geo.userData.buttBackup as Float32Array;
      (geo.attributes.position as THREE.BufferAttribute).array.set(bak);
    }

    const pos = geo.attributes.position as THREE.BufferAttribute;
    if (!pos) return;
    const skinIdx = geo.attributes.skinIndex as THREE.BufferAttribute | undefined;
    const skinW = geo.attributes.skinWeight as THREE.BufferAttribute | undefined;
    const sk = mesh.skeleton;
    const hipIdx = sk?.bones.findIndex((b) => b.name === "Hips") ?? -1;
    const lUp = sk?.bones.findIndex((b) => b.name === "LeftUpLeg") ?? -1;
    const rUp = sk?.bones.findIndex((b) => b.name === "RightUpLeg") ?? -1;

    // Backup original once, then rebuild from backup so re-runs are idempotent
    if (!geo.userData.buttBackup) {
      geo.userData.buttBackup = pos.array.slice(0);
    } else {
      pos.array.set(geo.userData.buttBackup as Float32Array);
      pos.needsUpdate = true;
    }
    const next = pos.clone();
    let touched = 0;

    for (let i = 0; i < next.count; i++) {
      const x = next.getX(i);
      const y = next.getY(i);
      const z = next.getZ(i);

      let hipW = 0;
      let upW = 0;
      if (skinIdx && skinW && hipIdx >= 0) {
        for (let k = 0; k < 4; k++) {
          const bi = skinIdx.getComponent(i, k);
          const bw = skinW.getComponent(i, k);
          if (bi === hipIdx) hipW += bw;
          if (bi === lUp || bi === rUp) upW += bw;
        }
      } else {
        // No weights — fall back to spatial hip band
        if (y > 0.92 && y < 1.14 && Math.abs(x) < 0.2) hipW = 0.7;
      }

      // Prefer seat: posterior / side of hip on RPM bottoms
      const posterior = z < 0.05;
      if (!posterior || hipW < 0.12) continue;
      // Reduce influence as thigh weights dominate (avoid ballooning legs)
      const influence = Math.min(1, hipW * 1.35) * (1 - Math.min(1, upW * 0.85));
      if (influence < 0.05) continue;

      // Falloff from seat center — wider band so cheeks read clearly
      const yC = 0.995;
      const yFall = 1 - Math.min(1, Math.abs(y - yC) / 0.18);
      const cheek = Math.min(1, Math.abs(x) / 0.035) * Math.max(0, 1 - Math.abs(x) / 0.2);
      const backness = Math.min(1, Math.max(0, (-z + 0.02) / 0.1 + 0.45));
      const w =
        influence * yFall * Math.max(0.35, backness) * Math.max(0.55, cheek * 0.55 + 0.45);
      if (w < 0.03) continue;

      // Push back (−Z), out (±X), slight up
      const ox = Math.sign(x || 0.001) * REAL_BUTT.vertexOut * w;
      const oy = REAL_BUTT.vertexUp * w * 0.6;
      const oz = -REAL_BUTT.vertexBack * w;
      next.setXYZ(i, x + ox, y + oy, z + oz);
      touched++;
    }

    if (touched > 0) {
      geo.setAttribute("position", next);
      next.needsUpdate = true;
      geo.computeVertexNormals();
    }
    geo.userData.buttEnhanced = "v3";
    geo.userData.buttTouched = touched;
  });
}

/**
 * One-time bust volume: push front chest verts into two rounded peaks.
 * Outfit top carries the silhouette on RPM; body mesh is partial under clothes.
 */
function enhanceBustGeometry(root: THREE.Object3D) {
  root.traverse((obj) => {
    const mesh = obj as THREE.SkinnedMesh;
    if (!mesh.isMesh || !mesh.geometry) return;
    if (!/Wolf3D_Outfit_Top|Wolf3D_Body|Tops|Onepiece/i.test(mesh.name)) return;
    // Don't morph hair/head
    if (/Hair|Head|Eye|Teeth|Glass/i.test(mesh.name)) return;

    const geo = mesh.geometry;
    if (geo.userData.bustEnhanced === "v2") return;
    if (geo.userData.bustEnhanced && geo.userData.bustBackup) {
      const bak = geo.userData.bustBackup as Float32Array;
      (geo.attributes.position as THREE.BufferAttribute).array.set(bak);
    }

    const pos = geo.attributes.position as THREE.BufferAttribute;
    if (!pos) return;
    const skinIdx = geo.attributes.skinIndex as THREE.BufferAttribute | undefined;
    const skinW = geo.attributes.skinWeight as THREE.BufferAttribute | undefined;
    const sk = mesh.skeleton;
    const spineIdx = new Set(
      ["Spine", "Spine1", "Spine2"]
        .map((n) => sk?.bones.findIndex((b) => b.name === n) ?? -1)
        .filter((i) => i >= 0),
    );
    const armIdx = new Set(
      ["LeftArm", "RightArm", "LeftShoulder", "RightShoulder", "LeftForeArm", "RightForeArm"]
        .map((n) => sk?.bones.findIndex((b) => b.name === n) ?? -1)
        .filter((i) => i >= 0),
    );

    if (!geo.userData.bustBackup) {
      geo.userData.bustBackup = pos.array.slice(0);
    } else {
      pos.array.set(geo.userData.bustBackup as Float32Array);
      pos.needsUpdate = true;
    }
    // If butt pass already replaced positions, base bust on current buffer
    const next = pos.clone();
    let touched = 0;
    const isBody = /Wolf3D_Body/i.test(mesh.name);
    const yC = isBody ? REAL_BUST.bodyYCenter : REAL_BUST.yCenter;
    const yBand = (isBody ? REAL_BUST.yBand * REAL_BUST.bodyYScale : REAL_BUST.yBand);
    const amp = isBody ? 0.65 : 1.15;

    for (let i = 0; i < next.count; i++) {
      const x = next.getX(i);
      const y = next.getY(i);
      const z = next.getZ(i);

      // Front / side of chest
      if (z < REAL_BUST.minFrontZ) continue;
      if (Math.abs(y - yC) > yBand) continue;
      if (Math.abs(x) > 0.22) continue;

      let chestW = 0;
      let armW = 0;
      if (skinIdx && skinW && spineIdx.size) {
        for (let k = 0; k < 4; k++) {
          const bi = skinIdx.getComponent(i, k);
          const bw = skinW.getComponent(i, k);
          if (spineIdx.has(bi)) chestW += bw;
          if (armIdx.has(bi)) armW += bw;
        }
      } else {
        chestW = 0.9;
      }
      // Allow verts with low weights — spatial chest is enough on outfit tops
      if (armW > 0.55 && chestW < 0.25) continue;
      const influence = Math.max(0.35, Math.min(1, chestW * 1.1 + 0.35)) * (1 - Math.min(0.7, armW * 0.9));
      if (influence < 0.12) continue;

      // Distance to nearest breast peak (two lobes)
      const peakX = x >= 0 ? REAL_BUST.xSep : -REAL_BUST.xSep;
      const dx = (x - peakX) / REAL_BUST.radius;
      const dy = (y - yC) / yBand;
      // Prefer front verts; side verts get less forward push
      const front = Math.min(1, Math.max(0, (z + 0.02) / 0.14));
      const r = Math.sqrt(dx * dx + dy * dy * 0.85);
      const fall = 1 - Math.min(1, r);
      if (fall < 0.04) continue;
      const dome = fall * fall * (3 - 2 * fall);
      const w = influence * dome * amp * (0.45 + 0.55 * front);
      if (w < 0.04) continue;

      const ox = Math.sign(x || 0.001) * REAL_BUST.out * w;
      const oy = -REAL_BUST.down * w * 0.45;
      const oz = REAL_BUST.forward * w;
      next.setXYZ(i, x + ox, y + oy, z + oz);
      touched++;
    }

    if (touched > 0) {
      geo.setAttribute("position", next);
      next.needsUpdate = true;
      geo.computeVertexNormals();
    }
    geo.userData.bustEnhanced = "v2";
    geo.userData.bustTouched = touched;
  });
}

/**
 * Apply natural soft-tissue: secondary bones + mild hips with full leg cancel.
 * Explicitly resets UpLeg / Leg / Foot scale to inverse-hip so limbs stay normal.
 */
/** Rest local positions captured before first proportion apply */
const restPos = new Map<string, THREE.Vector3>();

function ensureRestPos(bone: THREE.Bone) {
  if (!restPos.has(bone.name)) restPos.set(bone.name, bone.position.clone());
  return restPos.get(bone.name)!;
}

/**
 * Apply natural soft-tissue: secondary bones + mild hips with full leg cancel.
 * Explicitly resets UpLeg / Leg / Foot scale to inverse-hip so limbs stay normal.
 * Position offsets are absolute from rest (safe to re-run).
 */
function applySoftTissueProportions(boneMap: Record<string, THREE.Bone | undefined>) {
  const invW = 1 / PROP.hipWidth;
  const invD = 1 / PROP.hipDepth;

  // Hips: mild width/depth only
  const hips = boneMap.Hips;
  if (hips) {
    hips.scale.set(PROP.hipWidth, 1, PROP.hipDepth);
  }

  // CRITICAL: cancel hip scale on both legs so net limb XZ = 1
  for (const side of ["Left", "Right"] as const) {
    setBoneScale(boneMap[`${side}UpLeg`], invW, 1, invD);
    setBoneScale(boneMap[`${side}Leg`], 1, 1, 1);
    setBoneScale(boneMap[`${side}Foot`], 1, 1, 1);
  }

  // Bust secondary bones
  for (const side of ["L", "R"] as const) {
    const sign = side === "L" ? 1 : -1;
    const b1 = boneMap[`J_Sec_${side}_Bust1`];
    const b2 = boneMap[`J_Sec_${side}_Bust2`];
    if (b1) {
      const rp = ensureRestPos(b1);
      b1.scale.set(PROP.bust1, PROP.bust1 * 0.92, PROP.bust1 * 1.05);
      b1.position.set(rp.x + sign * PROP.bustOut, rp.y, rp.z + PROP.bustForward);
      // pitch baked once into rest via restMap capture after this fn
      b1.rotation.x = b1.rotation.x; // keep current; pitch applied below once flag
    }
    if (b2) {
      const rp = ensureRestPos(b2);
      b2.scale.set(PROP.bust2, PROP.bust2 * 0.95, PROP.bust2);
      b2.position.set(rp.x, rp.y, rp.z + PROP.bustForward * 0.35);
    }
  }

  // Skirt / coat back = buttocks volume (secondary only)
  for (const [name, bone] of Object.entries(boneMap)) {
    if (!bone || name.includes("_end")) continue;
    const rp = ensureRestPos(bone);

    if (/J_Sec_[LR]_SkirtBack0_/.test(name)) {
      bone.scale.set(PROP.skirtBack0, 1.05, PROP.skirtBack0 * 1.08);
      bone.position.set(rp.x, rp.y, rp.z - 0.006);
    } else if (/J_Sec_[LR]_SkirtBack1_/.test(name)) {
      bone.scale.set(PROP.skirtBack1, 1.04, PROP.skirtBack1 * 1.06);
      bone.position.set(rp.x, rp.y, rp.z - 0.004);
    } else if (/J_Sec_[LR]_SkirtBack2_/.test(name)) {
      bone.scale.set(PROP.skirtBack2, 1.02, PROP.skirtBack2);
    } else if (/J_Sec_[LR]_CoatSkirtBack_/.test(name) && !name.includes("end")) {
      bone.scale.set(PROP.coatSkirtBack, 1.04, PROP.coatSkirtBack * 1.05);
      bone.position.set(rp.x, rp.y, rp.z - 0.005);
    } else if (/J_Sec_[LR]_SkirtSide0_/.test(name)) {
      bone.scale.set(PROP.skirtSide0, 1, PROP.skirtSide0 * 0.95);
    } else if (/J_Sec_[LR]_SkirtSide1_/.test(name)) {
      bone.scale.set(PROP.skirtSide1, 1, PROP.skirtSide1);
    }
  }
}

function bakeBustPitch(boneMap: Record<string, THREE.Bone | undefined>) {
  for (const side of ["L", "R"] as const) {
    const b1 = boneMap[`J_Sec_${side}_Bust1`];
    if (b1) b1.rotation.x += PROP.bustPitch;
  }
}

function applyOutfit(
  root: THREE.Object3D,
  palette: OutfitPalette,
  cache: Map<
    string,
    { color: THREE.Color; emissive?: THREE.Color; map: THREE.Texture | null }
  >,
  mode: "realistic" | "anime" = "realistic",
  /** Skin warmth hex — used for N/A bare look (RPM torso lives in outfit meshes). */
  skinHex = "#fff2ea",
) {
  const bare = !!palette.bare || palette.id === "none";

  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh) return;

    // Always restore cloth visibility (RPM body is incomplete without outfit meshes)
    if (isRemovableClothMesh(mesh.name)) {
      mesh.visible = true;
    }

    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];

    // N/A: paint cloth as skin so the full silhouette remains (torso/legs are outfit geo)
    if (bare) {
      for (const mat of mats) {
        if (!mat) continue;
        const m = mat as THREE.MeshPhysicalMaterial;
        if (!m.color || typeof m.color.set !== "function") continue;
        const matName = m.name || "";
        const key = `${mesh.name}|${matName}|${m.uuid}`;
        if (!cache.has(key)) {
          cache.set(key, {
            color: m.color.clone(),
            emissive: m.emissive?.clone(),
            map: m.map ?? null,
          });
        }
        const bucket = classifyClothMaterial(mesh.name, matName);
        if (bucket === "hair" || bucket === "other") continue;

        const saved = cache.get(key)!;
        // Solid skin tone — strip fabric map so it reads as body, not clothes
        m.map = null;
        m.alphaMap = null;
        m.alphaTest = 0;
        m.transparent = false;
        m.opacity = 1;
        m.color.set(skinHex);
        m.metalness = 0;
        m.roughness = 0.72;
        if ("sheen" in m) {
          m.sheen = 0.22;
          m.sheenRoughness = 0.65;
          m.sheenColor = new THREE.Color("#e8b8a4");
        }
        if (m.emissive) {
          m.emissive.set(skinHex).multiplyScalar(0.08);
          m.emissiveIntensity = 0.04;
        }
        m.needsUpdate = true;
      }
      return;
    }

    for (const mat of mats) {
      if (!mat) continue;
      const m = mat as THREE.MeshPhysicalMaterial;
      if (!m.color || typeof m.color.set !== "function") continue;
      const matName = m.name || "";
      const key = `${mesh.name}|${matName}|${m.uuid}`;
      if (!cache.has(key)) {
        cache.set(key, {
          color: m.color.clone(),
          emissive: m.emissive?.clone(),
          map: m.map ?? null,
        });
      }
      const bucket = classifyClothMaterial(mesh.name, matName);
      if (bucket === "other") continue;

      let hex: string | undefined;
      let isAccent = false;
      if (bucket === "dress") {
        isAccent = /CLOTH_02/i.test(matName);
        hex = isAccent ? palette.dressAccent : palette.dress;
      } else if (bucket === "top") {
        isAccent = /CLOTH_02/i.test(matName);
        hex = isAccent ? palette.topAccent : palette.top;
      } else if (bucket === "bottom") {
        isAccent = /CLOTH_02/i.test(matName);
        hex = isAccent ? palette.dressAccent : palette.bottom;
      } else if (bucket === "shoes") {
        hex = palette.shoes;
      } else if (bucket === "hair") {
        hex = palette.hairTint;
      }
      if (!hex) continue;

      const tint = new THREE.Color(hex);
      const saved = cache.get(key)!;

      if (bucket === "hair") {
        // Keep strand map — multiply identity/outfit hair tint lightly
        m.map = saved.map;
        m.color.copy(saved.color).lerp(tint, mode === "realistic" ? 0.35 : 0.55);
        if (m.emissive) {
          m.emissive.setHex(0x000000);
          m.emissiveIntensity = 0;
        }
      } else if (mode === "realistic") {
        // Keep fabric albedo (stitches/wrinkles); multiply outfit color
        m.map = saved.map;
        m.alphaMap = null;
        m.alphaTest = 0;
        tintClothKeepMap(m, hex, {
          metalness: isAccent ? 0.15 : 0.06,
          roughness: isAccent ? 0.5 : 0.72,
          emissive: palette.glow,
          emissiveIntensity: 0.06,
        });
      } else {
        // Anime: solid fashion tint
        m.map = null;
        m.alphaMap = null;
        m.alphaTest = 0;
        m.transparent = false;
        const lit = tint.clone();
        const hsl = { h: 0, s: 0, l: 0 };
        lit.getHSL(hsl);
        lit.setHSL(
          hsl.h,
          Math.min(1, hsl.s * 1.05),
          Math.min(0.72, Math.max(0.28, hsl.l * 1.15 + 0.08)),
        );
        m.color.copy(lit);
        m.metalness = isAccent ? 0.18 : 0.05;
        m.roughness = isAccent ? 0.45 : 0.62;
        if (m.emissive) {
          const glow = new THREE.Color(palette.glow || hex);
          m.emissive.copy(glow).lerp(lit, 0.4);
          m.emissiveIntensity = isAccent ? 0.55 : 0.4;
        }
      }
      m.needsUpdate = true;
    }
  });
}

function collectBones(root: THREE.Object3D) {
  const map: Record<string, THREE.Bone | undefined> = {};
  root.traverse((o) => {
    if ((o as THREE.Bone).isBone) map[o.name] = o as THREE.Bone;
  });
  return map;
}

function restPoseMap(boneMap: Record<string, THREE.Bone | undefined>) {
  const m = new Map<string, THREE.Euler>();
  for (const [n, b] of Object.entries(boneMap)) {
    if (b) m.set(n, b.rotation.clone());
  }
  return m;
}

/* ─── Room environment ──────────────────────────────────────────── */

function VesselRoom() {
  return (
    <group>
      {/* Floor */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 0]} receiveShadow>
        <circleGeometry args={[4.2, 64]} />
        <meshStandardMaterial color="#1a1828" roughness={0.82} metalness={0.04} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.001, 0]} receiveShadow>
        <ringGeometry args={[1.15, 1.22, 64]} />
        <meshStandardMaterial
          color="#6a5acd"
          emissive="#6a5acd"
          emissiveIntensity={0.35}
          transparent
          opacity={0.55}
        />
      </mesh>
      {/* Walls */}
      {[
        [0, 1.6, -3.6, 0],
        [0, 1.6, 3.6, Math.PI],
        [-3.6, 1.6, 0, Math.PI / 2],
        [3.6, 1.6, 0, -Math.PI / 2],
      ].map(([x, y, z, ry], i) => (
        <mesh key={i} position={[x as number, y as number, z as number]} rotation={[0, ry as number, 0]}>
          <planeGeometry args={[7.4, 3.4]} />
          <meshStandardMaterial color="#0c0a14" roughness={0.95} />
        </mesh>
      ))}
      {/* Accent blocks */}
      <mesh position={[-1.8, 0.35, -1.4]} castShadow receiveShadow>
        <boxGeometry args={[0.55, 0.7, 0.55]} />
        <meshStandardMaterial color="#1a1530" roughness={0.7} />
      </mesh>
      <mesh position={[1.6, 0.25, 1.2]} castShadow receiveShadow>
        <boxGeometry args={[0.45, 0.5, 0.45]} />
        <meshStandardMaterial color="#14122a" roughness={0.7} />
      </mesh>
      <mesh position={[1.9, 0.55, -0.8]}>
        <sphereGeometry args={[0.28, 24, 24]} />
        <meshStandardMaterial color="#1a3a32" emissive="#1a4a3c" emissiveIntensity={0.4} />
      </mesh>
    </group>
  );
}

function StudioBackdrop({ moodColor }: { moodColor: string }) {
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 0]} receiveShadow>
        <circleGeometry args={[2.4, 48]} />
        <meshStandardMaterial color="#100e18" roughness={0.9} />
      </mesh>
      <mesh position={[0, 1.4, -1.6]}>
        <planeGeometry args={[4, 3]} />
        <meshStandardMaterial color="#0c0a12" roughness={1} />
      </mesh>
      <pointLight position={[0, 1.8, 0.5]} intensity={0.25} color={moodColor} distance={4} />
    </group>
  );
}

function FollowShadow({
  positionRef,
}: {
  positionRef: MutableRefObject<THREE.Vector3>;
}) {
  const ref = useRef<THREE.Mesh>(null);
  useFrame(() => {
    if (!ref.current) return;
    ref.current.position.x = positionRef.current.x;
    ref.current.position.z = positionRef.current.z;
  });
  return (
    <mesh ref={ref} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.008, 0]}>
      <ringGeometry args={[0.18, 0.28, 40]} />
      <meshBasicMaterial color="#a78bfa" transparent opacity={0.55} />
    </mesh>
  );
}

function PathMarkers({
  from,
  to,
}: {
  from: MutableRefObject<THREE.Vector3>;
  to: MutableRefObject<THREE.Vector3>;
}) {
  const line = useRef<THREE.Line>(null);
  const diamond = useRef<THREE.Mesh>(null);
  const geom = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(6), 3));
    return g;
  }, []);

  useFrame(() => {
    const pos = geom.attributes.position as THREE.BufferAttribute;
    pos.setXYZ(0, from.current.x, 0.02, from.current.z);
    pos.setXYZ(1, to.current.x, 0.02, to.current.z);
    pos.needsUpdate = true;
    if (diamond.current) {
      diamond.current.position.set(to.current.x, 0.03, to.current.z);
    }
  });

  return (
    <group>
      {/* @ts-expect-error line element */}
      <line ref={line} geometry={geom}>
        <lineBasicMaterial color="#8b7ec8" transparent opacity={0.55} />
      </line>
      <mesh ref={diamond} rotation={[-Math.PI / 2, 0, Math.PI / 4]}>
        <planeGeometry args={[0.12, 0.12]} />
        <meshBasicMaterial color="#c4b5fd" transparent opacity={0.85} side={THREE.DoubleSide} />
      </mesh>
    </group>
  );
}

/* ─── Avatar ─────────────────────────────────────────────────────── */

function AstraAvatar({
  mood,
  cognitive,
  speech,
  mode,
  follow,
  outfit,
  skin = "fair",
  onActionChange,
  positionRef,
  targetPosRef,
}: {
  mood: MoodState;
  cognitive: CognitiveState;
  speech?: SpeechPlan | null;
  mode: "companion" | "room";
  follow: boolean;
  outfit?: OutfitId | string;
  skin?: SkinId | string;
  onActionChange?: (action: VesselAction, label: string) => void;
  positionRef: MutableRefObject<THREE.Vector3>;
  targetPosRef?: MutableRefObject<THREE.Vector3>;
}) {
  const gltf = useGLTF(MODEL_URL);
  const root = useMemo(() => {
    // Live scene (single instance). Clone materials only so tints don't leak.
    const c = gltf.scene;
    c.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh) {
        m.castShadow = true;
        m.receiveShadow = true;
        m.frustumCulled = false;
        if (m.material) {
          const mats = Array.isArray(m.material) ? m.material : [m.material];
          const cloned = mats.map((mat) => {
            const cm = mat.clone() as THREE.MeshPhysicalMaterial;
            // Preserve skin/face maps — identity is in the textures
            const isOrganic = /skin|face|head|body|eye|teeth|hair/i.test(cm.name || m.name);
            if ("alphaTest" in cm && !/hair/i.test(cm.name || "")) cm.alphaTest = 0;
            if (
              "transparent" in cm &&
              !isOrganic &&
              !/glass|transparent/i.test(cm.name || "")
            ) {
              cm.transparent = false;
            }
            cm.side = THREE.FrontSide;
            // Color space for albedo maps
            if (cm.map) {
              cm.map.colorSpace = THREE.SRGBColorSpace;
              cm.map.needsUpdate = true;
            }
            cm.needsUpdate = true;
            return cm;
          });
          m.material = cloned.length === 1 ? cloned[0]! : cloned;
        }
      }
      if ((o as THREE.SkinnedMesh).isSkinnedMesh) {
        const sm = o as THREE.SkinnedMesh;
        sm.frustumCulled = false;
        sm.bind(sm.skeleton, sm.bindMatrix);
      }
    });
    // Skin pores / freckles / iris / glasses — realistic identity pass
    polishRealisticMaterials(c, ASTRA_IDENTITY);
    return c;
  }, [gltf.scene]);

  const isRealistic = useMemo(() => {
    let hit = false;
    root.traverse((o) => {
      if (/Wolf3D|EyeLeft|Wolf3D_Skin/i.test(o.name)) hit = true;
    });
    return hit || MODEL_URL.includes("realistic");
  }, [root]);

  const armHang = isRealistic ? ARM_REAL.hangX : ARM_HANG_ANIME;

  const { boneMap, restMap, springs, restPositions } = useMemo(() => {
    // Clear stale module rest-pos cache (HMR / re-clone safety)
    restPos.clear();
    const boneMap = collectBones(root);
    // Capture true bind local positions BEFORE any soft-tissue offsets
    const restPositions = new Map<string, THREE.Vector3>();
    for (const [n, b] of Object.entries(boneMap)) {
      if (b) restPositions.set(n, b.position.clone());
    }
    // Guard: VRoid Hips must sit near y≈1 — fix if clone corrupted it
    const hips = boneMap.Hips;
    if (hips && (hips.position.y < 0.5 || hips.position.y > 1.6)) {
      hips.position.set(0, 1, 0.004166578873991966);
      restPositions.set("Hips", hips.position.clone());
    }
    const hasSoftTissue = Boolean(
      boneMap["J_Sec_L_Bust1"] || boneMap["J_Sec_R_Bust1"],
    );
    if (hasSoftTissue) {
      applySoftTissueProportions(boneMap);
      bakeBustPitch(boneMap);
    } else {
      // Realistic: hip-volume + mesh seat push (no J_Sec skirt bones)
      enhanceButtGeometry(root);
      enhanceBustGeometry(root);
      applyRealisticHipVolume(boneMap);
    }
    const restMap = restPoseMap(boneMap);
    // HMR guard: strip baked hang from arm rests
    const hangGuess = boneMap["J_Sec_L_Bust1"] ? ARM_HANG_ANIME : ARM_REAL.hangX;
    for (const n of ["LeftArm", "RightArm"] as const) {
      const r = restMap.get(n);
      if (r && r.x > hangGuess * 0.6) r.x -= hangGuess;
    }
    const springs = collectJiggleBones(boneMap, restMap);
    return { boneMap, restMap, springs, restPositions };
  }, [root]);
  const hipSoft = useMemo(() => createHipSoft(), []);
  const footL = useMemo(() => createFootPlant(), []);
  const footR = useMemo(() => createFootPlant(), []);
  const _fkFoot = useMemo(() => new THREE.Vector3(), []);
  const _fwd = useMemo(() => new THREE.Vector3(), []);
  const matCache = useMemo(
    () =>
      new Map<
        string,
        { color: THREE.Color; emissive?: THREE.Color; map: THREE.Texture | null }
      >(),
    [],
  );

  useEffect(() => {
    if (typeof window !== "undefined") {
      (window as unknown as { __ASTRA_DEBUG?: unknown }).__ASTRA_DEBUG = {
        boneMap,
        prop: PROP,
        realButt: REAL_BUTT,
        realBust: REAL_BUST,
        footL,
        footR,
        scales: () => {
          const out: Record<string, number[]> = {};
          for (const n of [
            "Hips",
            "LeftUpLeg",
            "RightUpLeg",
            "LeftLeg",
            "J_Sec_L_Bust1",
            "J_Sec_R_Bust1",
            "J_Sec_L_SkirtBack0_01",
            "J_Sec_R_SkirtBack0_01",
          ]) {
            const b = boneMap[n];
            if (b) out[n] = [b.scale.x, b.scale.y, b.scale.z].map((v) => +v.toFixed(3));
          }
          return out;
        },
      };
    }
  }, [boneMap, footL, footR]);

  // Appearance config: skin tone + outfit recolor
  useEffect(() => {
    const tone = skinById(skin);
    if (isRealistic) {
      polishRealisticMaterials(root, identityFromSkin(tone));
    }
    const skinTone = skinById(skin);
    applyOutfit(
      root,
      outfitById(outfit),
      matCache,
      isRealistic ? "realistic" : "anime",
      skinTone.warmth,
    );
  }, [root, outfit, skin, matCache, isRealistic]);

  const group = useRef<THREE.Group>(null);
  const phase = useRef(0);
  const pos = useRef(new THREE.Vector3(0, 0, 0));
  const yaw = useRef(0);
  const targetYaw = useRef(0);
  const waypoint = useRef<[number, number]>([1.2, 0.8]);
  const nextWpAt = useRef(0);
  const prevPos = useRef(new THREE.Vector3());
  const vel = useRef(new THREE.Vector3());
  const lastAction = useRef("");
  const targetPos = useRef(new THREE.Vector3(1.2, 0, 0.8));
  const lookT = useRef(0);

  const pal = paletteFromMood(mood, cognitive);
  const profile = profileFromMood(mood, cognitive);
  const palRef = useRef(pal);
  const profRef = useRef(profile);
  const speechRef = useRef(speech);
  const moodRef = useRef(mood);
  const cogRef = useRef(cognitive);
  palRef.current = pal;
  profRef.current = profile;
  speechRef.current = speech;
  moodRef.current = mood;
  cogRef.current = cognitive;

  useEffect(() => {
    const label = profile.label;
    if (label !== lastAction.current) {
      lastAction.current = label;
      onActionChange?.(profile.action, label);
    }
  }, [profile.action, profile.label, onActionChange]);

  useFrame((state, dt) => {
    const g = group.current;
    if (!g) return;
    const t = state.clock.elapsedTime;
    const prof = profRef.current;
    const p = palRef.current;
    const clampedDt = Math.min(0.05, dt);

    // ── locomotion ──
    let moving = 0;
    if (mode === "room" && prof.moveSpeed > 0.05) {
      if (t > nextWpAt.current) {
        const cur: [number, number] = [pos.current.x, pos.current.z];
        waypoint.current = pickWaypoint(cur);
        targetPos.current.set(waypoint.current[0], 0, waypoint.current[1]);
        if (targetPosRef) targetPosRef.current.copy(targetPos.current);
        const [lo, hi] = prof.wanderInterval;
        nextWpAt.current = t + lo + Math.random() * (hi - lo);
      }
      const dx = targetPos.current.x - pos.current.x;
      const dz = targetPos.current.z - pos.current.z;
      const dist = Math.hypot(dx, dz);
      if (dist > 0.08) {
        const speed = 0.55 * prof.moveSpeed;
        const step = Math.min(dist, speed * clampedDt);
        pos.current.x += (dx / dist) * step;
        pos.current.z += (dz / dist) * step;
        targetYaw.current = Math.atan2(dx, dz);
        moving = Math.min(1, step / (speed * clampedDt + 1e-6));
      } else {
        moving = 0;
      }
    } else if (mode === "companion") {
      pos.current.set(0, 0, 0);
      targetYaw.current = 0;
      // Walk-in-place so the female cycle is always readable in companion frame
      moving = cogRef.current === "thinking" ? 0 : 0.85;
    }

    // Smooth yaw
    let dyaw = targetYaw.current - yaw.current;
    while (dyaw > Math.PI) dyaw -= Math.PI * 2;
    while (dyaw < -Math.PI) dyaw += Math.PI * 2;
    const yawRate = dyaw * 6;
    yaw.current += dyaw * Math.min(1, 8 * clampedDt);

    vel.current.copy(pos.current).sub(prevPos.current).divideScalar(Math.max(1e-4, clampedDt));
    prevPos.current.copy(pos.current);

    // Bob + ground
    const walkAmt = Math.min(1, Math.max(0, moving));
    // ~1.05 strides/sec at base — readable female cadence from reference timing
    const cadence = 2.15 + prof.moveSpeed * 1.35;
    phase.current += clampedDt * cadence * Math.max(0.2, walkAmt || 0.25);
    if (cogRef.current === "dreaming") {
      phase.current += clampedDt * 0.5;
    }

    // No stacked trunk lean — upright corrector handles posture (was listing forward)
    const gait = sampleGait(phase.current, {
      hipScale: prof.stride / 0.34,
      kneeScale: prof.knee / 0.45,
      armScale: prof.armSwing / 0.35,
      bobScale: prof.stepBob / 0.018,
      leanDeg: 0,
      hipSway: 1.05,
    });
    const deltas = gaitToBoneDeltas(gait);

    // Blend walk amount (idle reduces gait). Companion uses in-place walk.
    const w = walkAmt > 0.05 ? walkAmt : mode === "companion" && moving > 0.1 ? moving : 0;
    const idleBreath = Math.sin(t * p.breathRate * Math.PI * 2) * 0.015;

    // Keep skeletal bind positions stable (never let Hips drift)
    const hipsRest = restPositions.get("Hips");
    if (boneMap.Hips && hipsRest) {
      boneMap.Hips.position.copy(hipsRest);
    }

    const applyDelta = (
      name: string,
      d: { x: number; y: number; z: number },
      scale = 1,
    ) => {
      const b = boneMap[name];
      const rest = restMap.get(name);
      if (!b || !rest) return;
      b.rotation.x = rest.x + d.x * scale;
      b.rotation.y = rest.y + d.y * scale;
      b.rotation.z = rest.z + d.z * scale;
    };

    // ── FK gait (style layer) ──
    applyDelta("Hips", deltas.hips, w);
    applyDelta("Spine", deltas.spine, 0.5 + w * 0.5);
    applyDelta("Spine1", deltas.spine1, 0.5 + w * 0.5);
    applyDelta("Spine2", deltas.spine2, 0.4 + w * 0.6);
    applyDelta("LeftUpLeg", deltas.leftUpLeg, w);
    applyDelta("RightUpLeg", deltas.rightUpLeg, w);
    applyDelta("LeftLeg", deltas.leftLeg, w);
    applyDelta("RightLeg", deltas.rightLeg, w);
    applyDelta("LeftFoot", deltas.leftFoot, w);
    applyDelta("RightFoot", deltas.rightFoot, w);
    applyDelta("LeftShoulder", deltas.leftShoulder, 0.4 + w * 0.6);
    applyDelta("RightShoulder", deltas.rightShoulder, 0.4 + w * 0.6);
    // Arms: hang + contralateral swing (always hang even idle)
    const armW = 0.55 + w * 0.45;
    if (isRealistic) {
      // Wolf3D: +X drops arm, ±Y pulls in from T, Z swings sagittal
      const applyRealArm = (
        name: "LeftArm" | "RightArm",
        d: { x: number; y: number; z: number },
        side: 1 | -1,
      ) => {
        const b = boneMap[name];
        const rest = restMap.get(name);
        if (!b || !rest) return;
        b.rotation.x = rest.x + ARM_REAL.hangX + d.x * armW * 0.35;
        b.rotation.y = rest.y - side * ARM_REAL.hangY + d.y * armW * 0.4;
        b.rotation.z = rest.z + side * ARM_REAL.hangZ + d.z * armW * ARM_REAL.swingZ;
      };
      applyRealArm("LeftArm", deltas.leftArm, 1);
      applyRealArm("RightArm", deltas.rightArm, -1);
      // Elbow flex primarily local X on RPM
      const applyElbow = (name: string, d: { x: number; y: number; z: number }) => {
        const b = boneMap[name];
        const rest = restMap.get(name);
        if (!b || !rest) return;
        b.rotation.x = rest.x + d.x * armW * ARM_REAL.elbowX;
        b.rotation.y = rest.y + d.y * armW * 0.2;
        b.rotation.z = rest.z + d.z * armW * 0.15;
      };
      applyElbow("LeftForeArm", deltas.leftForeArm);
      applyElbow("RightForeArm", deltas.rightForeArm);
      applyDelta("LeftHand", deltas.leftHand, armW * 0.6);
      applyDelta("RightHand", deltas.rightHand, armW * 0.6);
      // Soften shoulder shrug — less winging
      const ls = boneMap.LeftShoulder;
      const rs = boneMap.RightShoulder;
      const lsRest = restMap.get("LeftShoulder");
      const rsRest = restMap.get("RightShoulder");
      if (ls && lsRest) {
        // +Z on left shoulder drops arm toward body on RPM
        ls.rotation.x = lsRest.x + deltas.leftShoulder.x * armW * 0.4;
        ls.rotation.y = lsRest.y + deltas.leftShoulder.y * armW * 0.4;
        ls.rotation.z = lsRest.z + 0.18 + deltas.leftShoulder.z * armW * 0.4;
      }
      if (rs && rsRest) {
        rs.rotation.x = rsRest.x + deltas.rightShoulder.x * armW * 0.4;
        rs.rotation.y = rsRest.y + deltas.rightShoulder.y * armW * 0.4;
        rs.rotation.z = rsRest.z - 0.18 + deltas.rightShoulder.z * armW * 0.4;
      }
    } else {
      const applyArm = (
        name: string,
        d: { x: number; y: number; z: number },
        hangX: number,
      ) => {
        const b = boneMap[name];
        const rest = restMap.get(name);
        if (!b || !rest) return;
        b.rotation.x = rest.x + hangX + d.x * armW;
        b.rotation.y = rest.y + d.y * armW;
        b.rotation.z = rest.z + d.z * armW;
      };
      applyArm("LeftArm", deltas.leftArm, armHang);
      applyArm("RightArm", deltas.rightArm, armHang);
      applyDelta("LeftForeArm", deltas.leftForeArm, armW);
      applyDelta("RightForeArm", deltas.rightForeArm, armW);
      applyDelta("LeftHand", deltas.leftHand, armW);
      applyDelta("RightHand", deltas.rightHand, armW);
      const ls = boneMap.LeftShoulder;
      const rs = boneMap.RightShoulder;
      const lsRest = restMap.get("LeftShoulder");
      const rsRest = restMap.get("RightShoulder");
      if (ls && lsRest) {
        ls.rotation.x = lsRest.x + deltas.leftShoulder.x * armW;
        ls.rotation.y = lsRest.y + deltas.leftShoulder.y * armW;
        ls.rotation.z = lsRest.z + 0.12 + deltas.leftShoulder.z * armW;
      }
      if (rs && rsRest) {
        rs.rotation.x = rsRest.x + deltas.rightShoulder.x * armW;
        rs.rotation.y = rsRest.y + deltas.rightShoulder.y * armW;
        rs.rotation.z = rsRest.z - 0.12 + deltas.rightShoulder.z * armW;
      }
    }

    // Breath only on spine — no mood lean stack (caused forward list)
    const spine = boneMap.Spine;
    const spine1 = boneMap.Spine1;
    const head = boneMap.Head;
    const neck = boneMap.Neck;
    if (spine) spine.rotation.x += idleBreath;
    if (spine1) spine1.rotation.x += idleBreath * 0.55;

    // Head look / mood — keep chin near bind (no extra down-pitch)
    lookT.current += clampedDt;
    const look = Math.sin(lookT.current * 0.35) * 0.12 * moodRef.current.curiosity;
    if (neck) {
      const rest = restMap.get("Neck");
      if (rest) {
        // RPM neck bind looks down; small counter so chin stays level
        const neckUp = isRealistic ? -0.08 : 0;
        neck.rotation.x =
          rest.x + neckUp + Math.max(-0.04, Math.min(0.05, prof.headPitch * 0.25));
        neck.rotation.y = rest.y + look;
      }
    }
    if (head) {
      const rest = restMap.get("Head");
      if (rest) {
        const headUp = isRealistic ? 0.03 : 0;
        head.rotation.x = rest.x + headUp + p.smile * -0.015;
        head.rotation.y = rest.y + look * 0.5;
      }
    }

    // Speech gestures / mouth
    const sp = speechRef.current;
    if (sp && cogRef.current === "speaking") {
      const u = Math.min(1, (Date.now() - sp.startedAt) / sp.durationMs);
      let open = 0;
      for (let i = sp.frames.length - 1; i >= 0; i--) {
        if (u >= sp.frames[i]!.at) {
          open = sp.frames[i]!.open;
          break;
        }
      }
      if (head) head.rotation.x += open * 0.06;
      const arm = boneMap.LeftArm;
      if (arm) arm.rotation.z += Math.sin(u * Math.PI * 8) * 0.12 * open;
    }

    // Re-assert proportion scales every frame (walk/IK must not wipe them)
    if (boneMap["J_Sec_L_Bust1"]) {
      // anime path: legs net 1, secondary bones keep their scales from init
      if (boneMap.Hips) boneMap.Hips.scale.set(1, 1, 1);
      setBoneScale(boneMap.LeftUpLeg, 1, 1, 1);
      setBoneScale(boneMap.RightUpLeg, 1, 1, 1);
      setBoneScale(boneMap.LeftLeg, 1, 1, 1);
      setBoneScale(boneMap.RightLeg, 1, 1, 1);
      setBoneScale(boneMap.LeftFoot, 1, 1, 1);
      setBoneScale(boneMap.RightFoot, 1, 1, 1);
    } else {
      applyRealisticHipVolume(boneMap);
    }

    // Place root BEFORE IK so foot world targets are valid
    const bobY = gait.bob * w + (cogRef.current === "dreaming" ? Math.sin(t * 1.2) * 0.03 : 0);
    const sideShift = (gait.pelvisShift || 0) * w;
    const lx = Math.cos(yaw.current) * sideShift;
    const lz = -Math.sin(yaw.current) * sideShift;
    g.position.set(pos.current.x + lx, bobY, pos.current.z + lz);
    g.rotation.y = yaw.current;
    g.updateWorldMatrix(true, true);

    // ── World-space upright corrector ──
    // Measure hip→chest vs world up in the character sagittal plane and
    // pitch Hips so the torso stands tall (tiny walk lean only). Fixes list-forward.
    {
      const hipsB = boneMap.Hips;
      const chestB = boneMap.Spine2 || boneMap.Spine1 || boneMap.Spine;
      if (hipsB && chestB) {
        hipsB.updateWorldMatrix(true, false);
        chestB.updateWorldMatrix(true, false);
        const hipW = hipsB.getWorldPosition(new THREE.Vector3());
        const chestW = chestB.getWorldPosition(new THREE.Vector3());
        const chain = chestW.sub(hipW);
        if (chain.lengthSq() > 1e-6) {
          chain.normalize();
          // Character forward from root yaw
          const forward = new THREE.Vector3(Math.sin(yaw.current), 0, Math.cos(yaw.current));
          // Sagittal pitch: how much chain leans along forward (positive = head forward)
          const up = new THREE.Vector3(0, 1, 0);
          // Project chain onto sagittal plane (up × right, right = up × forward)
          const right = new THREE.Vector3().crossVectors(up, forward).normalize();
          const sag = new THREE.Vector3().copy(chain).addScaledVector(right, -chain.dot(right));
          if (sag.lengthSq() > 1e-6) {
            sag.normalize();
            // signed angle from up toward forward
            const cross = new THREE.Vector3().crossVectors(up, sag);
            const signed = Math.atan2(cross.dot(right), up.dot(sag));
            // Target: ~2° forward while walking, ~0° idle
            const target = (w > 0.08 ? 0.035 : 0.01) + Math.max(-0.02, Math.min(0.03, prof.lean * 0.15));
            let err = signed - target;
            // Clamp correction per frame so gait stays stable
            err = Math.max(-0.35, Math.min(0.35, err));
            // Hips local +X on RPM increases forward world pitch — subtract err
            hipsB.rotation.x -= err * 0.85;
            // Share a little with lower spine so it doesn't all sit in pelvis
            if (spine) spine.rotation.x -= err * 0.25;
            if (spine1) spine1.rotation.x -= err * 0.12;
            hipsB.updateWorldMatrix(true, true);
          }
        }
      }
    }

    // ── Two-bone foot IK (plant stance feet on floor) ──
    // Foot bone ≈ ankle. Sole sits ~0.05 below; plant ankles at ankleFloorY.
    const ankleFloorY = 0.035;
    _fwd.set(Math.sin(yaw.current), 0, Math.cos(yaw.current));
    const upLegL = boneMap.LeftUpLeg;
    const legL = boneMap.LeftLeg;
    const footLBone = boneMap.LeftFoot;
    const upLegR = boneMap.RightUpLeg;
    const legR = boneMap.RightLeg;
    const footRBone = boneMap.RightFoot;

    // Pelvis height: lower root so stance leg can reach the floor (leg length clamp)
    if (upLegL && legL && footLBone && upLegR && legR && footRBone && w > 0.05) {
      const hipW = boneMap.Hips!.getWorldPosition(_fkFoot.clone());
      const knL = legL.getWorldPosition(new THREE.Vector3());
      const ftL = footLBone.getWorldPosition(new THREE.Vector3());
      const hipL = upLegL.getWorldPosition(new THREE.Vector3());
      const lenL =
        hipL.distanceTo(knL) + knL.distanceTo(ftL);
      const knR = legR.getWorldPosition(new THREE.Vector3());
      const ftR = footRBone.getWorldPosition(new THREE.Vector3());
      const hipR = upLegR.getWorldPosition(new THREE.Vector3());
      const lenR =
        hipR.distanceTo(knR) + knR.distanceTo(ftR);
      const maxLeg = Math.max(lenL, lenR);
      // Desired hip height so almost-straight stance leg reaches ankleFloorY
      const desiredHipY = ankleFloorY + maxLeg * 0.935;
      const stanceAmt = Math.max(gait.stanceL, gait.stanceR) * w;
      if (stanceAmt > 0.15 && hipW.y > desiredHipY) {
        const sink = (hipW.y - desiredHipY) * Math.min(1, stanceAmt * 0.9);
        g.position.y -= sink;
        g.updateWorldMatrix(true, true);
      }
    }

    if (upLegL && legL && footLBone && w > 0.05) {
      footLBone.getWorldPosition(_fkFoot);
      applyFootIK({
        root: upLegL,
        mid: legL,
        tip: footLBone,
        fkFoot: _fkFoot.clone(),
        stance: Math.max(gait.stanceL, gait.heelL) * w,
        floorY: ankleFloorY,
        forward: _fwd,
        side: 1,
        plant: footL,
        maxWeight: mode === "companion" ? 0.88 : 0.97,
        clearance: 0.012,
      });
    }
    if (upLegR && legR && footRBone && w > 0.05) {
      footRBone.getWorldPosition(_fkFoot);
      applyFootIK({
        root: upLegR,
        mid: legR,
        tip: footRBone,
        fkFoot: _fkFoot.clone(),
        stance: Math.max(gait.stanceR, gait.heelR) * w,
        floorY: ankleFloorY,
        forward: _fwd,
        side: -1,
        plant: footR,
        maxWeight: mode === "companion" ? 0.88 : 0.97,
        clearance: 0.012,
      });
    }

    positionRef.current.set(pos.current.x, 0, pos.current.z);

    // Soft tissue jiggle AFTER IK so cloth follows corrected legs
    const ax = vel.current.x;
    const az = vel.current.z;
    const ay = gait.bob * 40 * w;
    stepJiggle(springs, {
      ax,
      az,
      ay,
      walk: w,
      phase: phase.current,
      yawRate,
      heelL: gait.heelL * w,
      heelR: gait.heelR * w,
      hipList: gait.pelvisList * w,
      dt: clampedDt,
    });

    // Subtle hip soft lag (rotation only)
    const soft = stepHipSoft(hipSoft, {
      ay,
      az,
      heel: Math.max(gait.heelL, gait.heelR) * w,
      walk: w,
      hipList: gait.pelvisList,
      dt: clampedDt,
    });
    if (boneMap.Hips) {
      boneMap.Hips.rotation.y += soft.dy;
      boneMap.Hips.rotation.z += soft.dz;
    }

    // Mood emissive on eyes if materials match
    root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const mat of mats) {
        const m = mat as THREE.MeshStandardMaterial;
        if (!m?.name) continue;
        if (/EyeIris|EyeHighlight/i.test(m.name) && m.emissive) {
          m.emissive.set(p.primary);
          m.emissiveIntensity = 0.15 + p.eyeGlow * 0.55;
        }
      }
    });
  });

  // VRoid models are typically Y-up, ~1.5–1.7m; slight ground adjust
  const yOff = 0;

  return (
    <group ref={group} position={[0, yOff, 0]}>
      <primitive object={root} scale={1} />
    </group>
  );
}

/* ─── Scene + export ─────────────────────────────────────────────── */

function Scene({
  mood,
  cognitive,
  speech,
  follow,
  mode,
  outfit,
  skin,
  onActionChange,
}: {
  mood: MoodState;
  cognitive: CognitiveState;
  speech?: SpeechPlan | null;
  follow: boolean;
  mode: "companion" | "room";
  outfit?: OutfitId | string;
  skin?: SkinId | string;
  onActionChange?: (action: VesselAction, label: string) => void;
}) {
  const pal = paletteFromMood(mood, cognitive);
  const key = useRef<THREE.PointLight>(null);
  const fill = useRef<THREE.PointLight>(null);
  const rim = useRef<THREE.PointLight>(null);
  const palRef = useRef(pal);
  palRef.current = pal;
  const avatarPos = useRef(new THREE.Vector3());
  const targetPos = useRef(new THREE.Vector3(1.2, 0, 0.8));
  const controls = useRef<any>(null);
  const camLook = useRef(new THREE.Vector3(0, 1.0, 0));

  useFrame(() => {
    if (key.current) {
      key.current.color.lerp(hexColor(palRef.current.primary), 0.08);
      key.current.intensity =
        (mode === "room" ? 1.35 : 1.4) + palRef.current.eyeGlow * 0.55;
    }
    if (fill.current) {
      fill.current.color.lerp(hexColor(palRef.current.secondary), 0.08);
      fill.current.intensity = mode === "room" ? 0.9 : 0.85;
    }
    if (rim.current) {
      rim.current.color.lerp(hexColor(palRef.current.rim), 0.08);
      rim.current.intensity = 0.75 + palRef.current.eyeGlow * 0.35;
    }
    // Keep orbit target on her so she never walks out of frame
    if (mode === "room" && follow && controls.current) {
      camLook.current.x += (avatarPos.current.x - camLook.current.x) * 0.08;
      camLook.current.z += (avatarPos.current.z - camLook.current.z) * 0.08;
      camLook.current.y = 1.0;
      controls.current.target.copy(camLook.current);
      controls.current.update();
    }
  });

  const bg = mode === "companion" ? "#0e0b16" : "#09080f";
  const camTargetY = mode === "companion" ? 0.9 : 1.0;

  return (
    <>
      <color attach="background" args={[bg]} />
      <fog
        attach="fog"
        args={[bg, mode === "companion" ? 4 : 8, mode === "companion" ? 10 : 22]}
      />
      <ambientLight intensity={mode === "room" ? 0.72 : 0.78} color="#f0e6dc" />
      <hemisphereLight args={["#ffe8d8", "#1a1828", mode === "room" ? 0.7 : 0.75]} />
      {/* Warm key — flatters skin albedo */}
      <directionalLight
        position={[2.4, 4.6, 2.8]}
        intensity={mode === "room" ? 1.55 : 1.6}
        color="#fff1e6"
        castShadow
        shadow-mapSize-width={1024}
        shadow-mapSize-height={1024}
      />
      {/* Cool fill for iris/hair separation */}
      <directionalLight position={[-2.4, 2.8, -1.2]} intensity={0.55} color="#b8c8e8" />
      <pointLight ref={key} position={[1.0, 2.0, 1.6]} intensity={1.1} color={pal.primary} distance={10} />
      <pointLight ref={fill} position={[-1.5, 1.4, 1.2]} intensity={0.7} color="#f0c8b0" distance={9} />
      <pointLight position={[0, 1.6, 2.2]} intensity={0.55} color="#fff8f2" distance={7} />
      <pointLight ref={rim} position={[0.3, 1.6, -1.8]} intensity={0.95} color={pal.rim} distance={8} />

      {mode === "room" ? <VesselRoom /> : <StudioBackdrop moodColor={pal.primary} />}

      <Suspense fallback={null}>
        <AstraAvatar
          mood={mood}
          cognitive={cognitive}
          speech={speech}
          mode={mode}
          follow={follow}
          outfit={outfit}
          skin={skin}
          onActionChange={onActionChange}
          positionRef={avatarPos}
          targetPosRef={targetPos}
        />
      </Suspense>

      {mode === "room" ? (
        <>
          <FollowShadow positionRef={avatarPos} />
          <PathMarkers from={avatarPos} to={targetPos} />
        </>
      ) : (
        <ContactShadows
          position={[0, 0.002, 0]}
          opacity={0.42}
          scale={3.2}
          blur={2.5}
          far={2.5}
          color="#000000"
        />
      )}

      <OrbitControls
        ref={controls}
        enablePan={mode === "room"}
        enableZoom
        minPolarAngle={mode === "companion" ? Math.PI * 0.28 : Math.PI * 0.12}
        maxPolarAngle={mode === "companion" ? Math.PI * 0.55 : Math.PI * 0.52}
        minDistance={mode === "companion" ? 1.6 : 1.6}
        maxDistance={mode === "companion" ? 3.6 : 7.0}
        target={[0, camTargetY, 0]}
        autoRotate={mode === "companion" && follow && cognitive !== "thinking"}
        autoRotateSpeed={cognitive === "dreaming" ? 0.55 : 0.35}
        makeDefault
      />
    </>
  );
}

export function AstraVessel({
  mood,
  cognitive,
  speech = null,
  follow = true,
  mode = "room",
  className,
  outfit = "midnight",
  skin = "fair",
  onActionChange,
}: VesselProps) {
  return (
    <div className={className ?? "h-full w-full"} style={{ touchAction: "none" }}>
      <Canvas
        shadows
        dpr={[1, 1.6]}
        camera={{
          position: mode === "companion" ? [0.55, 0.95, 2.65] : [2.6, 1.85, 3.4],
          fov: mode === "companion" ? 36 : 40,
          near: 0.08,
          far: 50,
        }}
        gl={{
          antialias: true,
          alpha: false,
          powerPreference: "high-performance",
          failIfMajorPerformanceCaveat: false,
          preserveDrawingBuffer: true,
        }}
        onCreated={({ gl }) => {
          gl.toneMapping = THREE.ACESFilmicToneMapping;
          gl.toneMappingExposure = mode === "room" ? 1.12 : 1.08;
          gl.outputColorSpace = THREE.SRGBColorSpace;
          gl.shadowMap.enabled = true;
          gl.shadowMap.type = THREE.PCFShadowMap;
          gl.setClearColor(mode === "companion" ? "#0e0b16" : "#09080f");
        }}
      >
        <Suspense fallback={null}>
          <Scene
            mood={mood}
            cognitive={cognitive}
            speech={speech}
            follow={follow}
            mode={mode}
            outfit={outfit}
            skin={skin}
            onActionChange={onActionChange}
          />
        </Suspense>
      </Canvas>
    </div>
  );
}

useGLTF.preload(MODEL_URL);

export { OUTFITS };
export type { OutfitId };
export type { SkinId };
