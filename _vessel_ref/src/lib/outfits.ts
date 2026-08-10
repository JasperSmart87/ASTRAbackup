/**
 * Outfit palettes for cloth materials (recolor, not mesh swap).
 * `none` = N/A bare look — hide cloth meshes, keep skin/hair/eyes.
 */

export type OutfitId =
  | "none"
  | "midnight"
  | "rose"
  | "emerald"
  | "crimson"
  | "ivory"
  | "sakura";

export interface OutfitPalette {
  id: OutfitId;
  label: string;
  /** When true, cloth is painted as skin (RPM torso/legs are outfit meshes). */
  bare?: boolean;
  /** Dress / onepiece base */
  dress: string;
  /** Dress accent / trim */
  dressAccent: string;
  /** Jacket / tops */
  top: string;
  topAccent: string;
  /** Bottoms if separate */
  bottom: string;
  shoes: string;
  /** Soft hair tint multiply */
  hairTint?: string;
  /** Emissive accent on cloth */
  glow?: string;
}

/** Bare / N/A — cloth meshes recolored as skin (full silhouette). */
export const OUTFIT_NONE: OutfitPalette = {
  id: "none",
  label: "N/A",
  bare: true,
  dress: "#888888",
  dressAccent: "#aaaaaa",
  top: "#888888",
  topAccent: "#aaaaaa",
  bottom: "#888888",
  shoes: "#444444",
};

export const OUTFITS: OutfitPalette[] = [
  OUTFIT_NONE,
  {
    id: "midnight",
    label: "Midnight",
    dress: "#1a1830",
    dressAccent: "#c9a84c",
    top: "#12101c",
    topAccent: "#8b7ec8",
    bottom: "#16122a",
    shoes: "#0e0c14",
    hairTint: "#d4a574",
    glow: "#6a5acd",
  },
  {
    id: "rose",
    label: "Rose",
    dress: "#c45c7a",
    dressAccent: "#f2d4c8",
    top: "#8b3a52",
    topAccent: "#f0b8c8",
    bottom: "#6e2f42",
    shoes: "#3a1a24",
    hairTint: "#e8b896",
    glow: "#e87898",
  },
  {
    id: "emerald",
    label: "Emerald",
    dress: "#1a4a3c",
    dressAccent: "#7dcea0",
    top: "#0f2e28",
    topAccent: "#a8e6cf",
    bottom: "#16382e",
    shoes: "#0a1c18",
    hairTint: "#c9a06a",
    glow: "#3dd68c",
  },
  {
    id: "crimson",
    label: "Crimson",
    dress: "#6b1c28",
    dressAccent: "#e8a090",
    top: "#4a1218",
    topAccent: "#d4605a",
    bottom: "#3a1018",
    shoes: "#1a080c",
    hairTint: "#c89870",
    glow: "#e04040",
  },
  {
    id: "ivory",
    label: "Ivory",
    dress: "#e8e0d4",
    dressAccent: "#8aa8c8",
    top: "#f4efe6",
    topAccent: "#b8c8d8",
    bottom: "#d8d0c4",
    shoes: "#4a4038",
    hairTint: "#e0b888",
    glow: "#90b0d0",
  },
  {
    id: "sakura",
    label: "Sakura",
    dress: "#e8b4c8",
    dressAccent: "#fff0f5",
    top: "#d494b0",
    topAccent: "#c8b0e0",
    bottom: "#c888a8",
    shoes: "#6a4058",
    hairTint: "#f0c8a0",
    glow: "#e8a0c0",
  },
];

export function outfitById(id: OutfitId | string | undefined): OutfitPalette {
  return OUTFITS.find((o) => o.id === id) ?? OUTFITS[1]!; // default midnight
}

export type ClothBucket = "dress" | "top" | "bottom" | "shoes" | "hair" | "other";

/** True for removable clothing meshes (not body/hair/eyes/glasses). */
export function isRemovableClothMesh(meshName: string): boolean {
  const n = meshName.toLowerCase();
  if (/hair|head|eye|teeth|body|skin|glass|beard|lash/i.test(n) && !/outfit/i.test(n))
    return false;
  return (
    /outfit_top|outfit_bottom|outfit_footwear|outfit_footwear|onepiece|tops|bottoms|shoes|footwear|jacket|skirt|pants|dress/i.test(
      n,
    ) || /wolf3d_outfit/i.test(n)
  );
}

export function classifyClothMaterial(meshName: string, matName: string): ClothBucket {
  const n = `${meshName} ${matName}`.toLowerCase();
  // Identity / organic — never recolor as cloth
  if (/hair/i.test(n)) return "hair";
  if (/skin|face|head|eye|mouth|brow|iris|highlight|white|teeth|tooth/i.test(n))
    return "other";
  // Wolf3D body mesh is skin — not cloth (outfit is separate)
  if (/wolf3d_body|\bbody\b/i.test(n) && !/outfit/i.test(n)) return "other";
  if (/glass/i.test(n)) return "other";
  if (/shoe|footwear/i.test(n)) return "shoes";
  if (/onepiece|dress/i.test(n)) return "dress";
  if (/bottom|skirt|pants|outfit_bottom/i.test(n)) return "bottom";
  if (/top|jacket|coat|cloth|outfit_top/i.test(n)) return "top";
  if (/wolf3d_outfit_bottom/i.test(n)) return "bottom";
  if (/wolf3d_outfit_top/i.test(n)) return "top";
  if (/wolf3d_outfit_footwear/i.test(n)) return "shoes";
  if (/body/i.test(n)) return "other";
  return "other";
}
