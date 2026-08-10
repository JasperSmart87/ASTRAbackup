import { chromium } from "playwright";

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage();
await page.setContent(`<!DOCTYPE html><html><body>
<script type="importmap">
{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
const url = "https://cdn.jsdelivr.net/gh/met4citizen/talkinghead@master/avatars/brunette.glb";
const loader = new GLTFLoader();
const gltf = await new Promise((res, rej) => loader.load(url, res, undefined, rej));
const out = { animations: gltf.animations.map(a => ({ name: a.name, duration: a.duration, tracks: a.tracks.length })), meshes: [], bones: [] };
gltf.scene.traverse((o) => {
  if (o.isMesh || o.isSkinnedMesh) {
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    out.meshes.push({
      name: o.name, type: o.type,
      morphDict: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary) : null,
      morphCount: o.morphTargetInfluences?.length,
      mats: mats.map(m => ({ name: m?.name, type: m?.type, hasMap: !!m?.map, color: m?.color?.getHexString?.() })),
    });
  }
  if (o.isBone) out.bones.push(o.name);
});
const box = new THREE.Box3().setFromObject(gltf.scene);
const size = box.getSize(new THREE.Vector3());
const center = box.getCenter(new THREE.Vector3());
out.bounds = { size: size.toArray(), center: center.toArray(), min: box.min.toArray(), max: box.max.toArray() };
window.__RESULT = out;
</script></body></html>`);
await page.waitForFunction(() => window.__RESULT, null, { timeout: 60000 });
const result = await page.evaluate(() => window.__RESULT);
console.log(JSON.stringify(result, null, 2));
await browser.close();
