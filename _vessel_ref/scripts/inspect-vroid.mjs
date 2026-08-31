import { chromium } from "playwright";
import { readFileSync } from "fs";
import http from "http";

const glb = readFileSync("/workspace/public/models/astra.glb");
const server = http.createServer((req, res) => {
  if (req.url === "/vroid.glb") {
    res.writeHead(200, { "Content-Type": "model/gltf-binary", "Access-Control-Allow-Origin": "*", "Content-Length": glb.length });
    res.end(glb); return;
  }
  res.writeHead(200, { "Content-Type": "text/html" });
  res.end(`<!DOCTYPE html><html><body>
<script type="importmap">{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
const loader = new GLTFLoader();
loader.setMeshoptDecoder(MeshoptDecoder);
try {
  const gltf = await new Promise((res, rej) => loader.load("/vroid.glb", res, undefined, rej));
  const info = { meshes: [], bones: [], morphs: null, anims: gltf.animations.map(a=>a.name), scene: gltf.scene.children.map(c=>c.name) };
  gltf.scene.traverse(o => {
    if (o.isBone) info.bones.push(o.name);
    if (o.isMesh || o.isSkinnedMesh) {
      const morphs = o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary) : null;
      info.meshes.push({ name: o.name, type: o.type, morphs, mats: (Array.isArray(o.material)?o.material:[o.material]).map(m=>({name:m?.name, type:m?.type, map:!!m?.map})) });
      if (morphs && !info.morphs) info.morphs = morphs;
    }
  });
  const box = new THREE.Box3().setFromObject(gltf.scene);
  info.bounds = { size: box.getSize(new THREE.Vector3()).toArray(), min: box.min.toArray(), max: box.max.toArray() };
  window.__OUT = info;
} catch(e) { window.__OUT = { error: String(e) }; }
</script></body></html>`);
});
await new Promise(r => server.listen(8766, "127.0.0.1", r));
const browser = await chromium.launch({ headless: true, args: ["--use-gl=angle","--use-angle=swiftshader","--enable-webgl","--ignore-gpu-blocklist"] });
const page = await browser.newPage();
await page.goto("http://127.0.0.1:8766/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForFunction(() => window.__OUT, null, { timeout: 60000 });
console.log(JSON.stringify(await page.evaluate(() => window.__OUT), null, 2));
await browser.close();
server.close();
