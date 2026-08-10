/**
 * Mixamo → VRM humanoid bone mapping (ESM).
 * Source: workspace_import_45z TAKEAWAYS/mixamo-vrm-rig-map.ts
 */

export const MIXAMO_SHORT_TO_VRM = {
  Hips: "hips",
  Spine: "spine",
  Spine1: "chest",
  Spine2: "upperChest",
  Neck: "neck",
  Head: "head",
  LeftShoulder: "leftShoulder",
  LeftArm: "leftUpperArm",
  LeftForeArm: "leftLowerArm",
  LeftHand: "leftHand",
  LeftHandThumb1: "leftThumbMetacarpal",
  LeftHandThumb2: "leftThumbProximal",
  LeftHandThumb3: "leftThumbDistal",
  LeftHandIndex1: "leftIndexProximal",
  LeftHandIndex2: "leftIndexIntermediate",
  LeftHandIndex3: "leftIndexDistal",
  LeftHandMiddle1: "leftMiddleProximal",
  LeftHandMiddle2: "leftMiddleIntermediate",
  LeftHandMiddle3: "leftMiddleDistal",
  LeftHandRing1: "leftRingProximal",
  LeftHandRing2: "leftRingIntermediate",
  LeftHandRing3: "leftRingDistal",
  LeftHandPinky1: "leftLittleProximal",
  LeftHandPinky2: "leftLittleIntermediate",
  LeftHandPinky3: "leftLittleDistal",
  RightShoulder: "rightShoulder",
  RightArm: "rightUpperArm",
  RightForeArm: "rightLowerArm",
  RightHand: "rightHand",
  RightHandThumb1: "rightThumbMetacarpal",
  RightHandThumb2: "rightThumbProximal",
  RightHandThumb3: "rightThumbDistal",
  RightHandIndex1: "rightIndexProximal",
  RightHandIndex2: "rightIndexIntermediate",
  RightHandIndex3: "rightIndexDistal",
  RightHandMiddle1: "rightMiddleProximal",
  RightHandMiddle2: "rightMiddleIntermediate",
  RightHandMiddle3: "rightMiddleDistal",
  RightHandRing1: "rightRingProximal",
  RightHandRing2: "rightRingIntermediate",
  RightHandRing3: "rightRingDistal",
  RightHandPinky1: "rightLittleProximal",
  RightHandPinky2: "rightLittleIntermediate",
  RightHandPinky3: "rightLittleDistal",
  LeftUpLeg: "leftUpperLeg",
  LeftLeg: "leftLowerLeg",
  LeftFoot: "leftFoot",
  LeftToeBase: "leftToes",
  RightUpLeg: "rightUpperLeg",
  RightLeg: "rightLowerLeg",
  RightFoot: "rightFoot",
  RightToeBase: "rightToes",
};

const SKIP = new Set(
  [
    "HeadTop_End",
    "LeftEye",
    "RightEye",
    "LeftToe_End",
    "RightToe_End",
    "LeftHandThumb4",
    "LeftHandIndex4",
    "LeftHandMiddle4",
    "LeftHandRing4",
    "LeftHandPinky4",
    "RightHandThumb4",
    "RightHandIndex4",
    "RightHandMiddle4",
    "RightHandRing4",
    "RightHandPinky4",
  ].map((s) => s.toLowerCase())
);

export function normalizeMixamoShortName(name) {
  if (!name) return null;
  let s = name.trim();
  if (s.includes("|")) s = s.split("|").pop() || s;
  if (s.includes("/")) s = s.split("/").pop() || s;
  s = s.replace(/^mixamorig:?/i, "");
  s = s.replace(/^:/, "");
  if (!s) return null;
  if (SKIP.has(s.toLowerCase())) return null;
  if (/(_End|End)$/i.test(s) && !/ToeBase/i.test(s)) return null;
  return s;
}

const FALLBACKS = {
  upperChest: ["chest", "spine"],
  chest: ["spine"],
  leftShoulder: ["leftUpperArm"],
  rightShoulder: ["rightUpperArm"],
  leftToes: ["leftFoot"],
  rightToes: ["rightFoot"],
  leftThumbMetacarpal: ["leftHand"],
  leftThumbProximal: ["leftHand"],
  leftThumbDistal: ["leftHand"],
  leftIndexProximal: ["leftHand"],
  leftIndexIntermediate: ["leftHand"],
  leftIndexDistal: ["leftHand"],
  leftMiddleProximal: ["leftHand"],
  leftMiddleIntermediate: ["leftHand"],
  leftMiddleDistal: ["leftHand"],
  leftRingProximal: ["leftHand"],
  leftRingIntermediate: ["leftHand"],
  leftRingDistal: ["leftHand"],
  leftLittleProximal: ["leftHand"],
  leftLittleIntermediate: ["leftHand"],
  leftLittleDistal: ["leftHand"],
  rightThumbMetacarpal: ["rightHand"],
  rightThumbProximal: ["rightHand"],
  rightThumbDistal: ["rightHand"],
  rightIndexProximal: ["rightHand"],
  rightIndexIntermediate: ["rightHand"],
  rightIndexDistal: ["rightHand"],
  rightMiddleProximal: ["rightHand"],
  rightMiddleIntermediate: ["rightHand"],
  rightMiddleDistal: ["rightHand"],
  rightRingProximal: ["rightHand"],
  rightRingIntermediate: ["rightHand"],
  rightRingDistal: ["rightHand"],
  rightLittleProximal: ["rightHand"],
  rightLittleIntermediate: ["rightHand"],
  rightLittleDistal: ["rightHand"],
};

export function resolveMixamoBone(name, vrm) {
  const short = normalizeMixamoShortName(name);
  if (!short) return undefined;

  let target = MIXAMO_SHORT_TO_VRM[short];
  if (!target) return undefined;

  if (vrm?.humanoid) {
    const has = (b) => !!vrm.humanoid.getNormalizedBoneNode(b);
    if (!has(target)) {
      for (const fb of FALLBACKS[target] || []) {
        if (has(fb)) {
          target = fb;
          break;
        }
      }
      if (!has(target)) return undefined;
    }
  }

  return target;
}

export const mixamoVRMRigMap = {};
for (const [short, vrm] of Object.entries(MIXAMO_SHORT_TO_VRM)) {
  mixamoVRMRigMap["mixamorig" + short] = vrm;
  mixamoVRMRigMap["mixamorig:" + short] = vrm;
}

export const CORE_BODY_BONES = [
  "hips",
  "spine",
  "chest",
  "upperChest",
  "neck",
  "head",
  "leftUpperLeg",
  "leftLowerLeg",
  "leftFoot",
  "rightUpperLeg",
  "rightLowerLeg",
  "rightFoot",
  "leftUpperArm",
  "leftLowerArm",
  "leftHand",
  "rightUpperArm",
  "rightLowerArm",
  "rightHand",
];
