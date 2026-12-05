/**
 * THE COMPLETE HUMAN SKELETON, MAPPED (Jasper, 2026-08-17: "there are 206 to
 * 213 in the body -- map them all, leave no room for error, no skipping
 * stuff because it looks hard").
 *
 * Every bone of the adult human skeleton -- the standard 206, plus the
 * commonly-counted variants that take the census to 213 -- with where each
 * one lives on HER rig. A VRM rig has ~154 joints, not 206 bones: many human
 * bones are FUSED into one rig bone (eight carpals ride inside the hand
 * bone; twelve ribs breathe through the chest), and that fusion is recorded
 * per bone rather than skipped. `via` says which limit system bounds the
 * bone's articulation, or names the owner when limits are deliberately
 * absent (AstraFace owns the head and neck; locomotion owns the pelvis).
 *
 * auditSkeleton() is the no-room-for-error part: it walks the census against
 * the LIVE rig and reports any human bone whose rig target is missing, and
 * any articulating map entry with neither a limit row nor a documented
 * owner. An empty `gaps` array is the claim "every bone is accounted for",
 * checked by machine, every time someone asks.
 */

const E = [];
const add = (bone, n, region, type, rig, via, rom) =>
  E.push({ bone, n, region, type, rig, via, rom });

/* ----------------------------------------------------------- skull: 28 -- */
for (const b of ["frontal", "occipital", "sphenoid", "ethmoid"])
  add(b, 1, "cranium", "flat/irregular", "head", "fused:head (sutures do not move)", "none");
for (const b of ["parietal", "temporal"])
  add(b, 2, "cranium", "flat", "head", "fused:head (sutures do not move)", "none");
add("maxilla", 2, "face", "irregular", "head", "fused:head", "none");
for (const b of ["zygomatic", "nasal", "lacrimal", "palatine", "inferior nasal concha"])
  add(b, 2, "face", "irregular", "head", "fused:head", "none");
add("vomer", 1, "face", "flat", "head", "fused:head", "none");
add("mandible", 1, "face", "irregular", "head", "owner:AstraFace (jaw = mouth morphs)", "TMJ open ~50mm");
for (const b of ["malleus", "incus", "stapes"])
  add(b, 2, "middle ear", "ossicle", "head", "fused:head (no rig articulation)", "micro");
/* ----------------------------------------------------------- hyoid: 1 --- */
add("hyoid", 1, "throat", "sesamoid-like", "neck", "fused:neck (owner:AstraFace)", "none");
/* ------------------------------------------------------- vertebrae: 26 -- */
for (let i = 1; i <= 7; i++)
  add("C" + i, 1, "cervical spine", "irregular",
    "neck/head", "owner:AstraFace (head+neck aim; limits deliberately absent)",
    "flex 45 ext 45 rot 80 lat 45 (whole cervical)");
for (let i = 1; i <= 12; i++)
  add("T" + i, 1, "thoracic spine", "irregular",
    i <= 6 ? "chest" : "chestUpper",
    "limits:JOINT_LIMITS." + (i <= 6 ? "chest" : "chestUpper"),
    "flex 35 ext 25 rot 35 lat 25 (segment share)");
for (let i = 1; i <= 5; i++)
  add("L" + i, 1, "lumbar spine", "irregular", "spine",
    "limits:JOINT_LIMITS.spine", "flex 50 ext 30 rot 15 lat 25 (segment share)");
add("sacrum", 1, "pelvis", "fused(5)", "hips", "owner:locomotion (root orientation)", "SI joint: micro");
add("coccyx", 1, "pelvis", "fused(4)", "hips", "fused:hips", "micro");
/* ------------------------------------------------------ thorax: 25 ------ */
add("sternum", 1, "thorax", "flat", "chest", "fused:chest (breath system animates)", "costal micro");
add("rib (true, 1-7)", 14, "thorax", "flat/curved", "chest", "fused:chest (breath system animates)", "pump/bucket-handle micro");
add("rib (false, 8-10)", 6, "thorax", "flat/curved", "chest", "fused:chest", "micro");
add("rib (floating, 11-12)", 4, "thorax", "flat/curved", "spine", "fused:spine", "micro");
/* --------------------------------------------- pectoral girdle: 4 ------- */
add("clavicle", 2, "shoulder girdle", "long-S",
  "leftShoulder/rightShoulder", "limits:JOINT_LIMITS.leftShoulder/rightShoulder (measured envelope)",
  "elev/dep ~20 pro/retract ~15");
add("scapula", 2, "shoulder girdle", "flat",
  "leftShoulder/rightShoulder", "fused:shoulder bones (scapulothoracic rides the clavicle rows)",
  "rot 60 (fused share)");
/* ----------------------------------------------------------- arms: 6 --- */
add("humerus", 2, "upper arm", "long / ball-and-socket",
  "leftArm/rightArm", "limits:BALL_LIMITS (swing cone per quadrant + roll range)",
  "flex 180 ext 60 abd 180 rot 90/90");
add("radius", 2, "forearm", "long / pivot",
  "leftForeArm/rightForeArm", "limits:BALL_LIMITS twist (pronation catcher) + JOINT_LIMITS hinge row",
  "pronation 80 supination 80");
add("ulna", 2, "forearm", "long / ginglymus",
  "leftForeArm/rightForeArm", "limits:JOINT_LIMITS.leftForeArm/rightForeArm (flexion axis)",
  "elbow flex 150 ext 0");
/* ---------------------------------------------------------- hands: 54 -- */
add("carpal (scaphoid, lunate, triquetrum, pisiform, trapezium, trapezoid, capitate, hamate)",
  16, "wrist", "short / ellipsoid",
  "leftHand/rightHand", "limits:JOINT_LIMITS hand rows (flex/ext, deviation) + BALL_LIMITS roll wall",
  "wrist flex 80 ext 70 rad 20 uln 30 roll ~0");
add("metacarpal I (thumb)", 2, "hand", "long / saddle",
  "leftThumbMetacarpal/rightThumbMetacarpal", "limits:FINGER_LIMITS (measured saddle envelope)",
  "CMC flex/ext 50 abd 40 opposition");
add("metacarpal II-V", 8, "hand", "long",
  "leftHand/rightHand", "fused:hand (CMC II-V near-immobile)", "micro (CMC V ~15)");
add("proximal phalanx (fingers II-V)", 8, "fingers", "long / condyloid MCP",
  "left/right{Index,Middle,Ring,Little}Proximal", "limits:FINGER_LIMITS (curl fwd, hyperext cap 15)",
  "MCP flex 90 hyperext 30 abd 20");
add("middle phalanx (fingers II-V)", 8, "fingers", "long / ginglymus PIP",
  "left/right{Index,Middle,Ring,Little}Intermediate", "limits:FINGER_LIMITS (hyperext cap 5)",
  "PIP flex 110 ext 0");
add("distal phalanx (fingers II-V)", 8, "fingers", "long / ginglymus DIP",
  "left/right{Index,Middle,Ring,Little}Distal", "limits:FINGER_LIMITS (hyperext cap 5)",
  "DIP flex 90 ext 10");
add("proximal phalanx (thumb)", 2, "thumb", "long / ginglymus MCP",
  "leftThumbProximal/rightThumbProximal", "limits:FINGER_LIMITS", "MCP flex 60");
add("distal phalanx (thumb)", 2, "thumb", "long / ginglymus IP",
  "leftThumbDistal/rightThumbDistal", "limits:FINGER_LIMITS", "IP flex 80 hyperext 20");
/* --------------------------------------------------------- pelvis: 2 --- */
add("hip bone (ilium+ischium+pubis)", 2, "pelvis", "fused(3) / socket",
  "hips", "owner:locomotion (pelvis IS the root; its motion is gait)", "none (socket side of hip)");
/* ----------------------------------------------------------- legs: 8 --- */
add("femur", 2, "thigh", "long / ball-and-socket",
  "leftUpLeg/rightUpLeg", "limits:JOINT_LIMITS (flex to measured sit 156, ext 20, rot 45/45, ab/add)",
  "hip flex 120 ext 20 abd 45 add 30 rot 45/45");
add("patella", 2, "knee", "sesamoid",
  "leftLeg/rightLeg", "fused:knee mechanism (rides the knee's hinge row)", "tracks knee");
add("tibia", 2, "shank", "long / ginglymus",
  "leftLeg/rightLeg", "limits:JOINT_LIMITS (wrap-aware hinge, hyperext 8)",
  "knee flex 135 (hers folds to 212, authored) ext 0-8");
add("fibula", 2, "shank", "long",
  "leftLeg/rightLeg", "fused:leg bone", "micro");
/* ----------------------------------------------------------- feet: 52 -- */
add("tarsal (talus, calcaneus, navicular, cuboid, 3 cuneiforms)", 14, "ankle/foot", "short",
  "leftFoot/rightFoot", "limits:JOINT_LIMITS foot rows (dorsi/plantar to measured rollover, inv/ev)",
  "dorsi 20 plantar 50 (hers rolls to 120, authored) inv 30 ev 20");
add("metatarsal I-V", 10, "foot", "long",
  "leftFoot/rightFoot", "fused:foot", "micro");
add("proximal phalanx (toes)", 10, "toes", "long / MTP",
  "leftToe/rightToe", "limits:JOINT_LIMITS toe rows (all five share the rig's one toe bone)",
  "MTP flex 45 ext 70");
add("middle phalanx (toes II-V)", 8, "toes", "long", "leftToe/rightToe", "fused:toe bone", "small");
add("distal phalanx (toes)", 10, "toes", "long", "leftToe/rightToe", "fused:toe bone", "small");

export const HUMAN_SKELETON = E;

/* The census beyond 206: bones some bodies have and some counts include --
 * the honest reading of "206 to 213". */
export const OPTIONAL_BONES = [
  { bone: "thumb MCP sesamoids", n: 2, rig: "leftThumbProximal/rightThumbProximal", via: "fused" },
  { bone: "hallux MTP sesamoids", n: 2, rig: "leftToe/rightToe", via: "fused" },
  { bone: "fabella", n: 1, rig: "leftLeg", via: "fused" },
  { bone: "cervical rib (variant)", n: 2, rig: "neck", via: "fused (owner:AstraFace)" },
];

/**
 * Machine check: every bone accounted for against the LIVE rig.
 * Empty `gaps` = the claim holds. Read in the console as v.skeleton().
 */
export function auditSkeleton(driver) {
  const gaps = [];
  let total = 0;
  const rig = driver && driver.rig && driver.rig.bones;
  const K = driver && driver.constructor;
  const hasHumanoidBone = (name) =>
    driver && driver.vrm && driver.vrm.humanoid
    && !!(driver.vrm.humanoid.getRawBoneNode?.(name)
      || driver.vrm.humanoid.getNormalizedBoneNode?.(name));
  const targetsFor = (target) => {
    if (target.includes("{")) {
      const m = target.match(/^left\/right\{(.+)\}(\w+)$/);
      if (!m) return [];
      return m[1].split(",").flatMap(digit =>
        ["left", "right"].map(side => side + digit.trim() + m[2]));
    }
    return target.split("/").map(part => part.trim());
  };
  const rangeValid = range => Array.isArray(range) && range.length >= 2
    && Number.isFinite(range[0]) && Number.isFinite(range[1]) && range[0] <= range[1];
  const limitValid = (row, table) => {
    if (!row || typeof row !== "object") return false;
    if (table === "BALL_LIMITS") {
      return rangeValid(row.twist) && Array.isArray(row.axis)
        && row.axis.length === 3 && row.axis.every(Number.isFinite)
        && row.axis.some(value => value !== 0)
        && (row.quad === null || (row.quad && ["nn", "np", "pn", "pp"].every(
          key => Number.isFinite(row.quad[key]) && row.quad[key] >= 0)));
    }
    const ranges = [row.x, row.y, row.z];
    return ranges.some(rangeValid) && ranges.every(range => range == null || rangeValid(range));
  };
  const rigHas = (target) => {
    const targets = targetsFor(target);
    if (!targets.length) return false;
    for (const t of targets) {
      if (rig && rig[t]) continue;
      if (hasHumanoidBone(t)) continue;
      return false;
    }
    return true;
  };
  for (const e of HUMAN_SKELETON) {
    total += e.n;
    if (!rigHas(e.rig)) gaps.push(e.bone + " -> rig target missing: " + e.rig);
    const bounded = e.via.startsWith("limits:") || e.via.startsWith("fused:")
      || e.via.startsWith("owner:");
    if (!bounded) gaps.push(e.bone + " -> unaccounted articulation: " + e.via);
    if (e.via.startsWith("limits:")) {
      const tables = new Set(e.via.match(/\b(?:JOINT_LIMITS|BALL_LIMITS|FINGER_LIMITS)\b/g) || []);
      for (const table of tables) {
        for (const target of targetsFor(e.rig)) {
          if (!limitValid(K?.[table]?.[target], table))
            gaps.push(e.bone + " -> limit missing or invalid: " + table + "." + target);
        }
      }
    }
  }
  let optional = 0;
  for (const o of OPTIONAL_BONES) optional += o.n;
  return {
    humanBones: total,
    withVariants: total + optional,
    entries: HUMAN_SKELETON.length,
    gaps,
    verdict: gaps.length === 0 && total === 206
      ? "all 206 accounted for (213 with variants); no gaps"
      : "GAPS: " + (total !== 206 ? "count is " + total + " not 206; " : "") + gaps.join("; "),
  };
}
