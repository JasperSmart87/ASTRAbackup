/**
 * Appearance config — skin tones + outfit palettes for the vessel.
 * Skin multiplies face/body albedo (maps stay for freckles/pores).
 * Outfit recolors cloth buckets only.
 */

import type { OutfitId, OutfitPalette } from "@/lib/outfits";
import { OUTFITS, outfitById } from "@/lib/outfits";
import type { IdentityLook } from "@/lib/skin-materials";
import { ASTRA_IDENTITY } from "@/lib/skin-materials";

export type SkinId =
  | "porcelain"
  | "fair"
  | "golden"
  | "olive"
  | "tan"
  | "deep"
  | "blush";

export interface SkinTone {
  id: SkinId;
  label: string;
  /** Multiply on skin/body albedo */
  warmth: string;
  /** Cheek / lip emissive */
  flush: string;
  /** Swatch for UI */
  swatch: string;
}

export const SKINS: SkinTone[] = [
  {
    id: "porcelain",
    label: "Porcelain",
    warmth: "#fff8f4",
    flush: "#e8a8a0",
    swatch: "#f5e6dc",
  },
  {
    id: "fair",
    label: "Fair",
    warmth: "#fff2ea",
    flush: "#d49284",
    swatch: "#e8cfc0",
  },
  {
    id: "golden",
    label: "Golden",
    warmth: "#f5d4bc",
    flush: "#c87868",
    swatch: "#d4a88c",
  },
  {
    id: "olive",
    label: "Olive",
    warmth: "#d4b898",
    flush: "#b07060",
    swatch: "#b89878",
  },
  {
    id: "tan",
    label: "Tan",
    warmth: "#c49870",
    flush: "#a06050",
    swatch: "#a87858",
  },
  {
    id: "deep",
    label: "Deep",
    warmth: "#6b4434",
    flush: "#8a5048",
    swatch: "#5a3428",
  },
  {
    id: "blush",
    label: "Blush",
    warmth: "#f8d0c8",
    flush: "#e07080",
    swatch: "#e8b0a8",
  },
];

export function skinById(id: SkinId | string | undefined): SkinTone {
  return SKINS.find((s) => s.id === id) ?? SKINS.find((s) => s.id === "fair")!;
}

/** Full appearance state used by the vessel. */
export interface AppearanceConfig {
  skin: SkinId;
  outfit: OutfitId | string;
}

export const DEFAULT_APPEARANCE: AppearanceConfig = {
  skin: "fair",
  outfit: "midnight",
};

export function identityFromSkin(skin: SkinTone, base: IdentityLook = ASTRA_IDENTITY): IdentityLook {
  return {
    ...base,
    skinWarmth: skin.warmth,
    flush: skin.flush,
  };
}

export function resolveAppearance(cfg: Partial<AppearanceConfig> | undefined): {
  skin: SkinTone;
  outfit: OutfitPalette;
  identity: IdentityLook;
} {
  const skin = skinById(cfg?.skin);
  const outfit = outfitById(cfg?.outfit);
  return {
    skin,
    outfit,
    identity: identityFromSkin(skin),
  };
}

export { OUTFITS, outfitById, SKINS as SKIN_TONES };
export type { OutfitId, OutfitPalette };
