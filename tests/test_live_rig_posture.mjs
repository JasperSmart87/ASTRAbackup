import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { pathToFileURL } from "node:url";
let THREE, GLTFLoader, VRMLoaderPlugin;
try {   // needs three, @pixiv/three-vrm and her rig file: skip (exit 0) where they are not installed, e.g. her own PC
  THREE = await import("three");
  ({ GLTFLoader } = await import("three/examples/jsm/loaders/GLTFLoader.js"));
  ({ VRMLoaderPlugin } = await import("@pixiv/three-vrm"));
} catch (e) {
  console.log("SKIP live rig test: " + (e && e.code) + " (three / @pixiv/three-vrm not installed here)");
  process.exit(0);
}
import {
  posturePlan, canReachFromStance, isAlreadyClose, walkStop,
  POSTURE_SPINE_DROP_M, POSTURE_CROUCH_DROP_M, MAX_POSTURE_DROP_M,
} from "../static/js/approach_unseen.mjs";

const VRM = process.env.ASTRA_VRM || "/workspace/wr_ub/live/config.vrm";

test("live config.vrm still exists for the rig test", () => {
  assert.equal(existsSync(VRM), true, VRM);
  assert.ok(readFileSync(VRM).length > 1e6);
});

async function loadVrm() {
  globalThis.self = globalThis;
  const data = readFileSync(VRM);
  const loader = new GLTFLoader();
  loader.register((parser) => {
    parser.loadImageSource = async () => new THREE.Texture();
    parser.loadTexture = async () => new THREE.Texture();
    parser.loadTextureImage = async () => new THREE.Texture();
    return new VRMLoaderPlugin(parser);
  });
  const gltf = await loader.parseAsync(
    data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength),
    pathToFileURL(VRM).href,
  );
  const vrm = gltf.userData.vrm;
  if (!vrm) throw new Error("no vrm");
  vrm.scene.updateMatrixWorld(true);
  return vrm;
}

function bone(vrm, names) {
  const hu = vrm.humanoid;
  for (const n of names) {
    const b = hu.getRawBoneNode?.(n) || hu.getNormalizedBoneNode?.(n);
    if (b) return b;
  }
  return null;
}

test("live rig: spine bend, squat geometry, and floor already-close", async () => {
  const vrm = await loadVrm();
  function Y(node) {
    node.updateWorldMatrix(true, false);
    const v = new THREE.Vector3();
    node.getWorldPosition(v);
    return v.y;
  }
  const sh = bone(vrm, ["leftUpperArm"]);
  const spine = bone(vrm, ["spine"]);
  const chest = bone(vrm, ["chest"]);
  const upper = bone(vrm, ["upperChest"]);
  const upLeg = bone(vrm, ["leftUpperLeg"]);
  const loLeg = bone(vrm, ["leftLowerLeg"]);
  const foot = bone(vrm, ["leftFoot"]);
  assert.ok(sh && spine && chest && upper && upLeg && loLeg && foot, "live humanoid bones must be found by VRM name");
  const sh0 = Y(sh);
  assert.ok(sh0 > 1.25 && sh0 < 1.55, "standing shoulder Y=" + sh0);

  const FULL = 70 * Math.PI / 180;
  for (const [b, w] of [[spine, 0.50], [chest, 0.33], [upper, 0.17]]) {
    b.quaternion.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), FULL * w));
  }
  vrm.scene.updateMatrixWorld(true);
  const spineDrop = sh0 - Y(sh);
  assert.ok(spineDrop > 0.07 && spineDrop < 0.15, "driver +X 70° spine drop should be ~0.10 m, got " + spineDrop);
  assert.ok(Math.abs(POSTURE_SPINE_DROP_M - spineDrop) < 0.03, "planned spine drop " + POSTURE_SPINE_DROP_M + " vs measured " + spineDrop);

  const a = new THREE.Vector3(), c = new THREE.Vector3();
  upLeg.updateWorldMatrix(true, false);
  foot.updateWorldMatrix(true, false);
  upLeg.getWorldPosition(a);
  foot.getWorldPosition(c);
  const vert = a.y - c.y;
  assert.ok(vert > 0.80 && vert < 0.95, "hip-to-ankle vertical=" + vert);
  assert.ok(POSTURE_CROUCH_DROP_M < vert - 0.08, "squat " + POSTURE_CROUCH_DROP_M + " must leave a folded remainder on vert " + vert);

  const opts = { armReach: 0.53, shoulderY: sh0, radius: 0.08, bendDrop: MAX_POSTURE_DROP_M };
  const loco = { x: 0, z: 0 };
  assert.equal(isAlreadyClose(loco, { x: 0, y: 0.05, z: 1.00 }, opts), false);
  assert.ok(walkStop(loco, { x: 0, y: 0.05, z: 1.00 }, undefined, opts));
  assert.equal(canReachFromStance(loco, { x: 0, y: 0.05, z: 0.20 }, opts), true);
  const plan = posturePlan({ armReach: 0.53, shoulderY: sh0, targetY: 0.05, horiz: 0.20, radius: 0.08 });
  assert.equal(plan.reachable, true);
  assert.ok(plan.crouch > 0.9);
  assert.equal(canReachFromStance(loco, { x: 0, y: 0.70, z: 0.27 }, opts), true);
});
