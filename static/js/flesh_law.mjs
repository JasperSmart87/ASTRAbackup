/**
 * Law of flesh vs cloth.
 *
 * Cause of the clips: collision used a volume that does not occupy the
 * space the cloth is in.
 *
 * Standing: hips stood in for the cheeks. The cheeks moved; the skirt
 * still hit the hips and sank through.
 *
 * Sitting: a single cheek sphere is not the occupied space. The pleats
 * fall through the sit fold — glute plus posterior thigh. That volume
 * is real flesh. A carrier hip sphere does not cover it.
 *
 * Law:
 *  1. Occupied space is every volume the cloth can currently rest on.
 *  2. Spring cloth collides with colliders parented to those bones.
 *  3. Flesh pose runs before the cloth solver in the same frame.
 *  4. The occupying bone ORIGIN stays put in the carrier. Translating it
 *     moves only verts weighted to it. Skirt panels skinned to hips do
 *     not follow, so the body punches two holes in the pleats
 *     (standing shot 2026-08-23 15:17).
 *  5. Cover verts that sit in the occupancy must be weighted to the
 *     occupying bone, or they are not a cover.
 *  6. Cover geometry must enclose occupant geometry as a smooth field.
 *     Per-vert snap to a neighbour makes spikes, not a shell. Skin and
 *     cloth often share one buffer; cover is the CLOTH group.
 *  7. Seated flesh compresses into the support. It does not balloon
 *     through the cover.
 */
export const FLESH_BONE_RE = /^J_Sec_[LR]_(Glute|Bust1)$/;

export const FLESH_CLOTH_KINDS = Object.freeze(["skirt"]);

/** Extra collider radius: max glute jiggle + cloth thickness. */
export const COVER_EXTRA = 0.055;

/** Seated jiggle scale. Sit is support, not hang-through-the-pleats. */
export const SEATED_JIGGLE = 0.22;

/** Occupying volumes for spring cloth. Not only jiggle secondaries. */
export const OCCUPANTS = Object.freeze([
  {
    match: "Glute",
    re: /^J_Sec_([LR])_Glute$/,
    shape: "spheres",
    /** Cheek mass + outer + inner sit-fold + lower spread. */
    spheres: Object.freeze([
      Object.freeze({ r: 0.095, o: [0, -0.012, -0.022] }),
      Object.freeze({ r: 0.078, o: [0.032, -0.022, -0.02], lat: 1 }),
      Object.freeze({ r: 0.078, o: [-0.028, -0.032, -0.028], lat: -1 }),
      Object.freeze({ r: 0.074, o: [0, -0.048, -0.012] }),
    ]),
  },
  {
    match: "Bust1",
    re: /^J_Sec_([LR])_Bust1$/,
    shape: "spheres",
    spheres: Object.freeze([
      Object.freeze({ r: 0.058, o: [0, -0.01, 0.02] }),
    ]),
  },
  {
    match: "UpperLeg",
    re: /^J_Bip_([LR])_UpperLeg$/,
    shape: "capsule",
    radius: 0.080,
    /** Posterior hamstring, the sit-fold volume under the pleats. */
    offset: Object.freeze([0, 0.04, -0.042]),
    tail: Object.freeze([0, 0.26, -0.05]),
  },
]);

export const FLESH_RADIUS = Object.freeze({
  Glute: 0.095,
  Bust1: 0.058,
});

export const FLESH_OFFSET = Object.freeze({
  Glute: Object.freeze({ x: 0, y: -0.012, z: -0.022 }),
  Bust1: Object.freeze({ x: 0, y: -0.01, z: 0.02 }),
});

export function fleshKind(name) {
  const m = String(name || "").match(FLESH_BONE_RE);
  return m ? m[1] : "";
}

export function isFleshBone(name) {
  return FLESH_BONE_RE.test(String(name || ""));
}

export function clothKindAllowed(kind) {
  return FLESH_CLOTH_KINDS.indexOf(String(kind || "")) >= 0;
}

export function occupantSpec(name) {
  const n = String(name || "");
  for (const spec of OCCUPANTS) {
    if (spec.re.test(n)) return spec;
  }
  return null;
}

export function occupantSide(name) {
  const m = String(name || "").match(/_([LR])_/);
  return m ? m[1] : "";
}
