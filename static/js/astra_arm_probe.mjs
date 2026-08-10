/**
 * astra_arm_probe.mjs — measure shoulder→elbow→wrist→fingers after a pose.
 *
 * Usage (vessel console):
 *   const p = await import('/static/js/astra_arm_probe.mjs');
 *   console.log(p.probeArmChain(window.__astraVessel.vrm().vrm, 'right'));
 */

function bone(vrm, name) {
  if (!vrm?.humanoid) return null;
  return (
    vrm.humanoid.getRawBoneNode?.(name) ||
    vrm.humanoid.getNormalizedBoneNode?.(name) ||
    null
  );
}

function eulers(node) {
  if (!node) return null;
  return {
    x: +node.rotation.x.toFixed(3),
    y: +node.rotation.y.toFixed(3),
    z: +node.rotation.z.toFixed(3),
  };
}

const FINGERS = {
  thumb: ["ThumbMetacarpal", "ThumbProximal", "ThumbDistal"],
  index: ["IndexProximal", "IndexIntermediate", "IndexDistal"],
  middle: ["MiddleProximal", "MiddleIntermediate", "MiddleDistal"],
  ring: ["RingProximal", "RingIntermediate", "RingDistal"],
  little: ["LittleProximal", "LittleIntermediate", "LittleDistal"],
};

export function probeArmChain(vrm, side = "right") {
  const s = side === "left" ? "left" : "right";
  const out = {
    side: s,
    shoulder: eulers(bone(vrm, s + "Shoulder")),
    upperArm: eulers(bone(vrm, s + "UpperArm")),
    lowerArm: eulers(bone(vrm, s + "LowerArm")),
    hand: eulers(bone(vrm, s + "Hand")),
    fingers: {},
  };
  for (const [digit, chain] of Object.entries(FINGERS)) {
    out.fingers[digit] = chain.map((part) => eulers(bone(vrm, s + part)));
  }
  // Elbow flex estimate: |lowerArm.x|
  out.elbowFlexAbs = out.lowerArm ? Math.abs(out.lowerArm.x) : null;
  out.indexCurl =
    out.fingers.index && out.fingers.index[0]
      ? Math.abs(out.fingers.index[0].x)
      : null;
  return out;
}

export function probeBoth(vrm) {
  return {
    left: probeArmChain(vrm, "left"),
    right: probeArmChain(vrm, "right"),
    pose: null,
  };
}

if (typeof window !== "undefined") {
  window.__armProbe = { probeArmChain, probeBoth };
}

export default { probeArmChain, probeBoth };
