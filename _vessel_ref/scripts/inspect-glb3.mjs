import { chromium } from "playwright";
import { readFileSync } from "fs";

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage();
const buf = readFileSync("/workspace/public/models/vroid-test.glb");
const b64 = buf.toString("base64");

await page.setContent(`<!DOCTYPE html><html><body>
<script type="importmap">
{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
const b64 = "${b64}";
const binary = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
const loader = new GLTFLoader();
try {
  const gltf = await new Promise((res, rej) => loader.parse(binary.buffer, "", res, rej));
  const out = { animations: gltf.animations.map(a => a.name), meshes: [], bones: [] };
  gltf.scene.traverse((o) => {
    if (o.isMesh || o.isSkinnedMesh) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      out.meshes.push({
        name: o.name, type: o.type,
        morphDict: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary).slice(0, 50) : null,
        morphCount: o.morphTargetInfluences?.length,
        mats: mats.map(m => ({ name: m?.name, type: m?.type, hasMap: !!m?.map, color: m?.color?.getHexString?.() })),
      });
    }
    if (o.isBone) out.bones.push(o.name);
  });
  const box = new THREE.Box3().setFromObject(gltf.scene);
  out.bounds = { size: box.getSize(new THREE.Vector3()).toArray(), min: box.min.toArray(), max: box.max.toArray() };
  window.__RESULT = out;
} catch (e) {
  window.__RESULT = { error: String(e), stack: e.stack };
}
</script></body></html>`, { waitUntil: "domcontentloaded" });
await page.waitForFunction(() => window.__RESULT, null, { timeout: 90000 });
const r = await page.evaluate(() => window.__RESULT);
console.log(JSON.stringify(r, null, 2).slice(0, 12000));
await browser.close();
