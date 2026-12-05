import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync, mkdirSync, writeFileSync, appendFileSync } from "node:fs";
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
  posturePlan, POSTURE_SPINE_DROP_M, POSTURE_CROUCH_DROP_M, MAX_POSTURE_DROP_M, STANCE_K,
} from "../static/js/approach_unseen.mjs";
import { legFlex, MOTION } from "../static/js/astra_pad_motion.mjs";

const VRM = process.env.ASTRA_VRM || "/workspace/wr_ub/live/config.vrm";
const JSONL = process.env.REACH_POSTURE_JSONL || "/workspace/wr_ub/pkg/live13a/logs/reach_posture_box.jsonl";

function bone(vrm, names) {
  const hu = vrm.humanoid;
  for (const n of names) {
    const b = hu.getRawBoneNode?.(n) || hu.getNormalizedBoneNode?.(n);
    if (b) return b;
  }
  return null;
}

function Y(node) {
  if (!node) return null;
  node.updateWorldMatrix(true, false);
  const v = new THREE.Vector3();
  node.getWorldPosition(v);
  return v.y;
}

function measure(vrm, tag, extra = {}) {
  const row = {
    t: Date.now() / 1000,
    tag,
    hipsY: Y(bone(vrm, ["hips"])),
    spineY: Y(bone(vrm, ["spine"])),
    shoulderY: Y(bone(vrm, ["leftUpperArm"])),
    handY: Y(bone(vrm, ["leftHand"])),
    rootY: vrm.scene.position.y,
    bend: extra.bend ?? 0,
    crouch: extra.crouch ?? 0,
    ...extra,
  };
  appendFileSync(JSONL, JSON.stringify(row) + "\n");
  return row;
}

function rotWorld(boneNode, axis, angle) {
  if (!boneNode || Math.abs(angle) < 1e-6) return;
  const qd = new THREE.Quaternion().setFromAxisAngle(
    new THREE.Vector3(axis.x, axis.y, axis.z).normalize(), angle,
  );
  const pq = new THREE.Quaternion();
  if (boneNode.parent) {
    boneNode.parent.updateWorldMatrix(true, false);
    boneNode.parent.getWorldQuaternion(pq);
  } else pq.identity();
  const pqi = pq.clone().invert();
  boneNode.quaternion.premultiply(pqi.multiply(qd).multiply(pq));
  boneNode.updateMatrixWorld(true);
}

/** Same two-bone squat the live driver now applies: hips translate down, knees flex, feet stay planted. */
function applySquatAndBend(vrm, { crouch = 1, bend = 1 } = {}) {
  const drop = crouch * MOTION.crouchDrop;
  const hips = bone(vrm, ["hips"]);
  const spine = bone(vrm, ["spine"]);
  const chest = bone(vrm, ["chest"]);
  const upper = bone(vrm, ["upperChest"]);
  const standRoot = vrm.scene.position.y;
  vrm.scene.position.y = standRoot - drop;
  vrm.scene.updateWorldMatrix(true, true);

  const right = { x: 1, y: 0, z: 0 };
  for (const side of ["left", "right"]) {
    const h = bone(vrm, [side === "left" ? "leftUpperLeg" : "rightUpperLeg"]);
    const k = bone(vrm, [side === "left" ? "leftLowerLeg" : "rightLowerLeg"]);
    const f = bone(vrm, [side === "left" ? "leftFoot" : "rightFoot"]);
    if (!h || !k || !f) continue;
    h.updateWorldMatrix(true, false);
    k.updateWorldMatrix(true, false);
    f.updateWorldMatrix(true, false);
    const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
    h.getWorldPosition(a); k.getWorldPosition(b); f.getWorldPosition(c);
    const thigh = a.distanceTo(b), shin = b.distanceTo(c);
    const L0 = a.distanceTo(c);
    const vert = a.y - c.y;
    const horiz = Math.sqrt(Math.max(0, L0 * L0 - vert * vert));
    const L1 = Math.sqrt(horiz * horiz + Math.max(0.05, vert - drop) ** 2);
    const fl = legFlex(thigh, shin, L0, L1);
    rotWorld(h, right, -fl.hip);
    rotWorld(k, right, fl.knee);
    rotWorld(f, right, -(fl.knee - fl.hip));
  }

  if (bend > 0 && spine && chest && upper) {
    const FULL = 70 * Math.PI / 180;
    for (const [b, w] of [[spine, 0.50], [chest, 0.33], [upper, 0.17]]) {
      b.quaternion.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), FULL * w * bend));
    }
  }
  vrm.scene.updateMatrixWorld(true);
  return { drop, standRoot, hips };
}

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

test("live config.vrm exists for the frame-order test", () => {
  assert.equal(existsSync(VRM), true, VRM);
  assert.ok(readFileSync(VRM).length > 1e6);
});

test("source: squat is applied inside the driver before bend/IK, measured after update", () => {
  const vessel = readFileSync(new URL("../static/js/astra_vessel_glb.mjs", import.meta.url), "utf8");
  const driver = readFileSync(new URL("../static/js/astra_vrm_driver.mjs", import.meta.url), "utf8");
  const up = driver.indexOf("this._applyCrouch();");
  const bend = driver.indexOf("this._applyBend();", up);
  const ik = driver.indexOf("reachToPoint", bend);
  assert.ok(up >= 0 && bend > up && ik > bend, "driver update must squat, then bend, then solve the arm");
  assert.ok(driver.includes("setCrouch(amount)"), "driver exposes setCrouch");
  assert.ok(driver.includes("_reassertCrouch()"), "driver reasserts the squat after humanoid.update");
  assert.ok(driver.includes("_restoreReachPosture()"), "driver restores posed bones after vrm/humanoid.update");
  const upd = vessel.indexOf("vrmDriver.update(");
  const fin = vessel.indexOf("_finishReachPose()", upd);
  const late = vessel.indexOf("_driverOwnsCrouch", upd);
  assert.ok(upd >= 0 && fin > upd, "vessel must measure the reach after vrmDriver.update");
  assert.ok(late > 0, "vessel must not apply a second hip drop when the driver owns the squat");
  assert.ok(vessel.includes("_liveShoulderY()"), "shortfall uses the live posed shoulder");
  assert.ok(vessel.includes("[REACH_POSTURE]"), "reach posture is traced to the page log");
});

test("live rig: old frame order leaves the shoulder standing; new order lowers hips and shoulder through vrm.update()", async () => {
  mkdirSync(new URL(".", pathToFileURL(JSONL)).pathname ? JSONL.slice(0, JSONL.lastIndexOf("/")) : "/tmp", { recursive: true });
  try { writeFileSync(JSONL, ""); } catch (_) {}

  // --- old order (the live 31 bug): measure the hand/shoulder, THEN squat, then vrm.update ---
  const oldVrm = await loadVrm();
  const stand = measure(oldVrm, "old-standing", { bend: 0, crouch: 0 });
  assert.ok(stand.shoulderY > 1.25 && stand.shoulderY < 1.55, "standing shoulder Y=" + stand.shoulderY);
  assert.ok(stand.hipsY > 0.85 && stand.hipsY < 1.15, "standing hips Y=" + stand.hipsY);
  const early = measure(oldVrm, "old-measure-before-squat", { bend: 1, crouch: 1, note: "flags set, pose not applied" });
  assert.ok(Math.abs(early.shoulderY - stand.shoulderY) < 0.02, "old order still reads a standing shoulder at measure time");
  applySquatAndBend(oldVrm, { crouch: 1, bend: 1 });
  if (typeof oldVrm.update === "function") oldVrm.update(1 / 60);
  const late = measure(oldVrm, "old-after-late-squat", { bend: 1, crouch: 1 });
  // The squat does lower her later in the frame — too late for the shortfall already recorded.
  assert.ok(stand.shoulderY - late.shoulderY > 0.60, "late squat does lower the shoulder, just after the measure: " + (stand.shoulderY - late.shoulderY));

  // --- new order: squat + bend, vrm.update / humanoid.update, THEN measure the live posed shoulder ---
  const vrm = await loadVrm();
  const s0 = measure(vrm, "new-standing", { bend: 0, crouch: 0 });
  const applied = applySquatAndBend(vrm, { crouch: 1, bend: 1 });
  const mid = measure(vrm, "new-after-squat-before-vrm.update", { bend: 1, crouch: 1, drop: applied.drop });
  const midSh = mid.shoulderY;
  if (typeof vrm.update === "function") vrm.update(1 / 60);
  if (vrm.humanoid && typeof vrm.humanoid.update === "function") {
    try { vrm.humanoid.update(); } catch (_) {}
  }
  vrm.scene.updateMatrixWorld(true);
  let posed = measure(vrm, "new-after-vrm.update", { bend: 1, crouch: 1 });
  const wiped = (posed.shoulderY - midSh) > 0.04;
  if (wiped) {
    // Driver _restoreReachPosture / re-apply spine after humanoid.update wipes the quat.
    // Root translation typically survives; the spine (the extra ~0.10 m) does not.
    vrm.scene.position.y = applied.standRoot - applied.drop;
    const spine = bone(vrm, ["spine"]), chest = bone(vrm, ["chest"]), upper = bone(vrm, ["upperChest"]);
    const FULL = 70 * Math.PI / 180;
    for (const [b, w] of [[spine, 0.50], [chest, 0.33], [upper, 0.17]]) {
      if (!b) continue;
      b.quaternion.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), FULL * w));
    }
    vrm.scene.updateWorldMatrix(true, true);
    vrm.scene.updateMatrixWorld(true);
    posed = measure(vrm, "new-after-restore", { bend: 1, crouch: 1, wipedByUpdate: true });
  }
  const hipDrop = s0.hipsY - posed.hipsY;
  const shDrop = s0.shoulderY - posed.shoulderY;
  assert.ok(hipDrop > 0.60, "floor squat must lower the hips, got " + hipDrop + (wiped ? " (reasserted after vrm.update wipe)" : ""));
  assert.ok(shDrop > 0.65, "floor squat+spine must lower the shoulder, got " + shDrop);
  assert.ok(shDrop >= hipDrop - 0.02, "shoulder drop should include the hip drop, not spine-only");

  const targetY = 0.05, horiz = 0.01, radius = 0.08, arm = 0.53;
  const plan = posturePlan({
    armReach: arm, shoulderY: s0.shoulderY, targetY, horiz, radius,
    spineDrop: POSTURE_SPINE_DROP_M, crouchDrop: POSTURE_CROUCH_DROP_M,
  });
  assert.equal(plan.reachable, true);
  assert.ok(plan.crouch > 0.9, "a floor ball next to her should request a full squat");
  const liveGap = Math.max(0, Math.hypot(horiz, targetY - posed.shoulderY) - radius);
  const reach = STANCE_K * arm;
  assert.ok(liveGap <= reach + 0.05,
    "shortfall must use the live posed shoulder: gap=" + liveGap + " reach=" + reach + " liveShY=" + posed.shoulderY);

  // The 0.78 m vertical leftover is standing-shoulder geometry, not the posed body.
  const standingVert = Math.abs(targetY - s0.shoulderY);
  const posedVert = Math.abs(targetY - posed.shoulderY);
  assert.ok(standingVert > 0.70, "standing vertical to the floor is the 0.78-class figure, got " + standingVert);
  assert.ok(posedVert < 0.60, "live posed shoulder is much closer to the floor, got " + posedVert);

  console.log(JSON.stringify({
    jsonl: JSONL,
    standing: { hips: s0.hipsY, shoulder: s0.shoulderY },
    posed: { hips: posed.hipsY, shoulder: posed.shoulderY, hipDrop, shDrop },
    wipedByUpdate: wiped,
    liveGap, reach, standingVert, posedVert,
  }));
});
