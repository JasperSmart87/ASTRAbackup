import { chromium } from "playwright";
import { readFileSync, writeFileSync, mkdirSync } from "fs";
import http from "http";

const glb = readFileSync("/workspace/public/models/astra.glb");
const html = `<!DOCTYPE html><html><body style="margin:0;background:#0e0c14">
<canvas id="c" width="1400" height="700"></canvas>
<script type="importmap">{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
const renderer = new THREE.WebGLRenderer({ canvas: document.getElementById("c"), antialias: true, preserveDrawingBuffer: true });
renderer.setSize(1400,700);
const scene = new THREE.Scene(); scene.background = new THREE.Color(0x0e0c14);
const cam = new THREE.PerspectiveCamera(28, 1400/700, 0.05, 50);
scene.add(new THREE.AmbientLight(0xffffff, 0.9));
const dl = new THREE.DirectionalLight(0xffffff, 1.15); dl.position.set(2,3,3); scene.add(dl);
const dl2 = new THREE.DirectionalLight(0xffcce8, 0.45); dl2.position.set(-2,1,-1); scene.add(dl2);
const loader = new GLTFLoader(); loader.setMeshoptDecoder(MeshoptDecoder);
const gltf = await new Promise((r,j)=>loader.load("/m.glb",r,undefined,j));

function cloneAvatar(source) {
  const clone = source.clone(true);
  const cloneBones = new Map();
  clone.traverse(o => { if (o.isBone) cloneBones.set(o.name, o); });
  const srcMeshes = new Map();
  source.traverse(o => { if (o.isSkinnedMesh) srcMeshes.set(o.name, o); });
  clone.traverse(o => {
    if (!o.isSkinnedMesh) return;
    const src = srcMeshes.get(o.name); if (!src?.skeleton) return;
    o.bind(new THREE.Skeleton(src.skeleton.bones.map(b => cloneBones.get(b.name)), src.skeleton.boneInverses), src.bindMatrix.clone());
    o.frustumCulled = false;
  });
  return clone;
}

const PROPS = {
  default: { bust:1, bustTip:1, bustFwd:1, bustSpread:1, bustPitch:0, hipW:1, hipD:1, thigh:1, thighD:1, hipSpread:1, butt:1, buttTip:1, hipSide:1 },
  prev: { bust:3.05, bustTip:1.85, bustFwd:1.85, bustSpread:1.18, bustPitch:0.18, hipW:1.55, hipD:1.7, thigh:1.65, thighD:1.75, hipSpread:1.15, butt:1.95, buttTip:1.8, hipSide:1.2 },
  ultra: { bust:4.6, bustTip:2.75, bustFwd:2.55, bustSpread:1.34, bustPitch:0.26, hipW:2.05, hipD:2.45, thigh:2.15, thighD:2.4, hipSpread:1.3, butt:3.35, buttTip:2.85, hipSide:1.55 },
};

function applySoft(bones, P) {
  for (const side of ["L","R"]) {
    const b1 = bones["J_Sec_"+side+"_Bust1"];
    const b2 = bones["J_Sec_"+side+"_Bust2"];
    if (b1) {
      b1.scale.set(P.bust*1.12, P.bust*1.05, P.bust*1.28);
      b1.position.x *= P.bustSpread;
      b1.position.z *= P.bustFwd;
      b1.position.y -= 0.022 * (P.bust/2);
      b1.rotation.x += P.bustPitch;
    }
    if (b2) b2.scale.set(P.bustTip*1.05, P.bustTip*1.18, P.bustTip*1.12);
  }
  if (bones.Hips) bones.Hips.scale.set(P.hipW, 1, P.hipD);
  if (bones.Spine) bones.Spine.scale.set(1/P.hipW, 1, 1/P.hipD);
  for (const side of ["Left","Right"]) {
    const up = bones[side+"UpLeg"];
    if (!up) continue;
    up.scale.set(P.thigh, 1.04, P.thighD);
    up.position.z -= 0.028;
    up.position.x *= P.hipSpread;
  }
  for (const [name, bone] of Object.entries(bones)) {
    if (!bone || name.includes("_end")) continue;
    if (/SkirtBack0|CoatSkirtBack(_\\d+)?$/.test(name) || /CoatSkirtBack_0?\\d+$/.test(name)) {
      bone.scale.set(P.butt*1.05, P.butt*1.12, P.butt*1.22);
    } else if (/SkirtBack1/.test(name)) {
      bone.scale.set(P.buttTip, P.buttTip*1.08, P.buttTip*1.15);
    } else if (/SkirtBack2/.test(name)) {
      bone.scale.setScalar(P.buttTip*0.88);
    } else if (/SkirtSide0/.test(name)) {
      bone.scale.set(P.hipSide*1.1, P.hipSide, P.hipSide*1.15);
    }
  }
  // idle arms
  const r = (n) => bones[n];
  if (r("LeftArm")) r("LeftArm").rotation.set(1.55,0.08,0.04);
  if (r("RightArm")) r("RightArm").rotation.set(1.55,-0.08,-0.04);
  if (r("LeftForeArm")) r("LeftForeArm").rotation.set(0.32,0.05,0.06);
  if (r("RightForeArm")) r("RightForeArm").rotation.set(0.32,-0.05,-0.06);
}

function measureChestHip(avatar) {
  avatar.updateMatrixWorld(true);
  let chestZmin=Infinity, chestZmax=-Infinity, chestXmin=Infinity, chestXmax=-Infinity;
  let hipZmin=Infinity, hipZmax=-Infinity, hipXmin=Infinity, hipXmax=-Infinity;
  let hipY=0, hipN=0, chestY=0, chestN=0;
  const v = new THREE.Vector3();
  avatar.traverse(o => {
    if (!o.isSkinnedMesh || !o.skeleton) return;
    o.skeleton.update();
    const pos = o.geometry.attributes.position;
    const skinIndex = o.geometry.attributes.skinIndex;
    const skinWeight = o.geometry.attributes.skinWeight;
    // use bone-bound world approx via skeleton.boneMatrices is heavy; sample skinned positions
    const tmp = new THREE.Vector3();
    const boneMats = o.skeleton.bones.map(b => {
      const m = new THREE.Matrix4();
      m.multiplyMatrices(b.matrixWorld, o.skeleton.boneInverses[o.skeleton.bones.indexOf(b)]);
      return m;
    });
    // simpler: bound of transformed bind positions for verts with high Y relative
    for (let i=0;i<pos.count;i+=3) {
      v.fromBufferAttribute(pos, i);
      // approximate skin
      const sk = new THREE.Vector3();
      for (let k=0;k<4;k++) {
        const bi = skinIndex.getComponent(i,k);
        const w = skinWeight.getComponent(i,k);
        if (w===0) continue;
        tmp.copy(v).applyMatrix4(boneMats[bi]);
        sk.addScaledVector(tmp, w);
      }
      sk.applyMatrix4(o.matrixWorld);
      // chest band: y 0.95-1.2 after normalize later - use relative to avatar
      if (sk.y > 0.95 && sk.y < 1.25) {
        chestZmin=Math.min(chestZmin,sk.z); chestZmax=Math.max(chestZmax,sk.z);
        chestXmin=Math.min(chestXmin,sk.x); chestXmax=Math.max(chestXmax,sk.x);
        chestY+=sk.y; chestN++;
      }
      if (sk.y > 0.72 && sk.y < 0.95) {
        hipZmin=Math.min(hipZmin,sk.z); hipZmax=Math.max(hipZmax,sk.z);
        hipXmin=Math.min(hipXmin,sk.x); hipXmax=Math.max(hipXmax,sk.x);
        hipY+=sk.y; hipN++;
      }
    }
  });
  return {
    chestZ: chestZmax-chestZmin,
    chestX: chestXmax-chestXmin,
    hipZ: hipZmax-hipZmin,
    hipX: hipXmax-hipXmin,
    chestN, hipN
  };
}

const labels = ["default","prev","ultra"];
const metrics = {};
const avatars = [];
for (let i=0;i<3;i++) {
  const key = labels[i];
  const avatar = cloneAvatar(gltf.scene);
  const bones = {};
  avatar.traverse(o => { if (o.isBone) bones[o.name]=o; });
  // Also collect from skeleton
  avatar.traverse(o => {
    if (o.isSkinnedMesh && o.skeleton) o.skeleton.bones.forEach(b => bones[b.name]=b);
  });
  applySoft(bones, PROPS[key]);
  const box = new THREE.Box3().setFromObject(avatar);
  const c = box.getCenter(new THREE.Vector3());
  avatar.position.set(-c.x, -box.min.y, -c.z);
  const hh = box.max.y-box.min.y; avatar.scale.setScalar(1.55/hh);
  const box2 = new THREE.Box3().setFromObject(avatar); avatar.position.y -= box2.min.y;
  avatar.position.x += (i-1)*1.35;
  scene.add(avatar);
  avatars.push(avatar);
  // measure after scale
  metrics[key] = measureChestHip(avatar);
  // bone scales
  metrics[key].bust1s = bones.J_Sec_L_Bust1 ? [...bones.J_Sec_L_Bust1.scale.toArray()].map(x=>+x.toFixed(2)) : null;
  metrics[key].hips = bones.Hips ? [...bones.Hips.scale.toArray()].map(x=>+x.toFixed(2)) : null;
  const sb = Object.keys(bones).find(n=>/SkirtBack0/.test(n));
  metrics[key].skirtBack = sb ? [...bones[sb].scale.toArray()].map(x=>+x.toFixed(2)) : null;
}

// front
cam.position.set(0, 0.95, 4.2); cam.lookAt(0, 0.85, 0);
renderer.render(scene, cam);
document.title = "front";
window.__metrics = metrics;
window.__done = "front";
// expose side render later via click
window.__side = () => {
  cam.position.set(4.0, 0.95, 0.2); cam.lookAt(0, 0.85, 0);
  renderer.render(scene, cam);
  window.__done = "side";
};
window.__back = () => {
  cam.position.set(0.3, 0.95, -4.0); cam.lookAt(0, 0.85, 0);
  renderer.render(scene, cam);
  window.__done = "back";
};
</script></body></html>`;

const server = http.createServer((req, res) => {
  if (req.url === "/m.glb") {
    res.writeHead(200, { "Content-Type": "model/gltf-binary" });
    res.end(glb);
  } else {
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(html);
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const port = server.address().port;

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1400, height: 700 } });
page.on("pageerror", (e) => console.error("PAGEERR", e.message));
page.on("console", (m) => { if (m.type()==="error") console.error("CON", m.text()); });
await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "networkidle", timeout: 120000 });
await page.waitForFunction(() => window.__done === "front", { timeout: 120000 });
const metrics = await page.evaluate(() => window.__metrics);
mkdirSync("/workspace/screenshots", { recursive: true });
await page.screenshot({ path: "/workspace/screenshots/bust-hip-compare-front.png" });
await page.evaluate(() => window.__side());
await page.waitForFunction(() => window.__done === "side");
await page.screenshot({ path: "/workspace/screenshots/bust-hip-compare-side.png" });
await page.evaluate(() => window.__back());
await page.waitForFunction(() => window.__done === "back");
await page.screenshot({ path: "/workspace/screenshots/bust-hip-compare-back.png" });
console.log(JSON.stringify(metrics, null, 2));
await browser.close();
server.close();
