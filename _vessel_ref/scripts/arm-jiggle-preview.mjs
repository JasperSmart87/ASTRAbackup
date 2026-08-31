import { chromium } from "playwright";
import { readFileSync, writeFileSync } from "fs";
import http from "http";

const glb = readFileSync("/workspace/public/models/astra.glb");
const html = `<!DOCTYPE html><html><body style="margin:0;background:#111">
<canvas id="c" width="1200" height="500"></canvas>
<script type="importmap">{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
const renderer = new THREE.WebGLRenderer({ canvas: document.getElementById("c"), antialias: true, preserveDrawingBuffer: true });
renderer.setSize(1200,500);
const scene = new THREE.Scene(); scene.background = new THREE.Color(0x121018);
const cam = new THREE.PerspectiveCamera(30, 1200/500, 0.1, 50);
scene.add(new THREE.AmbientLight(0xffffff, 0.95));
const dl = new THREE.DirectionalLight(0xffffff, 1.2); dl.position.set(2,3,2); scene.add(dl);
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
  });
  return clone;
}
const rest = {};
cloneAvatar(gltf.scene).traverse(o => { if (o.isBone) rest[o.name] = {x:o.rotation.x,y:o.rotation.y,z:o.rotation.z}; });
const IDLE = { sh:[0.02,0.02,0.1], arm:[1.55,0.1,0.06], fore:[0.28,0.06,0.08] };
const views = [
  { rot: 0.15, swing: 0 },
  { rot: 0.6, swing: 0 },
  { rot: -Math.PI/2, swing: 0 },
  { rot: 0.4, swing: 1 },
  { rot: 0.4, swing: -1 },
];
const d = x => x*Math.PI/180;
for (let i=0;i<views.length;i++) {
  const v = views[i];
  const avatar = cloneAvatar(gltf.scene);
  const bones = {};
  avatar.traverse(o => { if (o.isSkinnedMesh && o.skeleton) o.skeleton.bones.forEach(b => bones[b.name]=b); });
  const set = (n, dx, dy, dz) => {
    const r=rest[n]; if(!bones[n]||!r) return;
    bones[n].rotation.set(r.x+dx, r.y+dy, r.z+dz);
  };
  set("LeftShoulder", IDLE.sh[0], IDLE.sh[1], IDLE.sh[2]);
  set("RightShoulder", IDLE.sh[0], -IDLE.sh[1], -IDLE.sh[2]);
  const Larm = -18 * v.swing;
  const Rarm = 18 * v.swing;
  set("LeftArm", IDLE.arm[0] - d(Larm)*0.35, IDLE.arm[1] + d(Larm)*0.55, IDLE.arm[2] + d(Larm)*0.08);
  set("RightArm", IDLE.arm[0] - d(Rarm)*0.35, -IDLE.arm[1] + d(Rarm)*0.55, -IDLE.arm[2] + d(Rarm)*0.08);
  set("LeftForeArm", IDLE.fore[0] + Math.max(0,-d(Larm))*0.35, IDLE.fore[1], IDLE.fore[2]);
  set("RightForeArm", IDLE.fore[0] + Math.max(0,-d(Rarm))*0.35, -IDLE.fore[1], -IDLE.fore[2]);
  set("LeftUpLeg", -d(20*(v.swing||0.2)),0,0);
  set("RightUpLeg", d(20*(v.swing||0.2)),0,0);
  set("LeftLeg", -d(v.swing>0?25:8),0,0);
  set("RightLeg", -d(v.swing<0?25:8),0,0);
  for (let h=1;h<=13;h++) {
    const pad = String(h).padStart(2,"0");
    for (const [pref, amp] of [["J_Sec_Hair1_",0.08],["J_Sec_Hair2_",0.14],["J_Sec_Hair3_",0.2]]) {
      const k = pref + pad;
      if (rest[k]) set(k, amp*v.swing, 0, amp*1.2*Math.sin(h));
    }
  }
  if (rest.J_Sec_L_Bust1) set("J_Sec_L_Bust1", 0.06, 0, 0.03);
  if (rest.J_Sec_R_Bust1) set("J_Sec_R_Bust1", 0.06, 0, -0.03);
  const box = new THREE.Box3().setFromObject(avatar);
  const c = box.getCenter(new THREE.Vector3());
  avatar.position.set(-c.x, -box.min.y, -c.z);
  const hh = box.max.y-box.min.y; avatar.scale.setScalar(1.5/hh);
  const box2 = new THREE.Box3().setFromObject(avatar); avatar.position.y -= box2.min.y;
  avatar.position.x += (i-2)*1.15;
  avatar.rotation.y = v.rot;
  scene.add(avatar);
}
cam.position.set(0,1.15,5.2); cam.lookAt(0,0.85,0);
renderer.render(scene, cam);
window.__PNG = document.getElementById("c").toDataURL("image/png");
</script></body></html>`;

const server = http.createServer((req, res) => {
  if (req.url === "/m.glb") {
    res.writeHead(200, { "Content-Type": "model/gltf-binary", "Content-Length": glb.length });
    res.end(glb);
    return;
  }
  res.writeHead(200, { "Content-Type": "text/html" });
  res.end(html);
});

await new Promise((r) => server.listen(8789, "127.0.0.1", r));
const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 500 } });
await page.goto("http://127.0.0.1:8789/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForFunction(() => window.__PNG, null, { timeout: 60000 });
const png = await page.evaluate(() => window.__PNG);
writeFileSync("/workspace/screenshots/arms-jiggle-preview.png", Buffer.from(png.split(",")[1], "base64"));
console.log("ok");
await browser.close();
server.close();
