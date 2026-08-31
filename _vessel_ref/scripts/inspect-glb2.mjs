import { chromium } from "playwright";
import { readFileSync, writeFileSync } from "fs";
import { pathToFileURL } from "url";

// Serve model via data or local file through page
const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage();

// Write a tiny static server page that loads from base64 is too big - use file path via http from vite
// Instead use fetch of absolute file - better: copy to public and load from running server
const models = [
  { name: "vroid", url: "http://127.0.0.1:8080/models/vroid-test.glb" },
];

// First ensure files are in public
import { copyFileSync } from "fs";
copyFileSync("/tmp/vroid.glb", "/workspace/public/models/vroid-test.glb");

await page.setContent(`<!DOCTYPE html><html><body>
<script type="importmap">
{"imports":{"three":"https://unpkg.com/three@0.185.1/build/three.module.js","three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"}}
</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
const url = "http://127.0.0.1:8080/models/vroid-test.glb";
const loader = new GLTFLoader();
try {
  const gltf = await new Promise((res, rej) => loader.load(url, res, undefined, rej));
  const out = { animations: gltf.animations.map(a => a.name), meshes: [], bones: [] };
  gltf.scene.traverse((o) => {
    if (o.isMesh || o.isSkinnedMesh) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      out.meshes.push({
        name: o.name, type: o.type,
        morphDict: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary).slice(0, 40) : null,
        morphCount: o.morphTargetInfluences?.length,
        mats: mats.map(m => ({ name: m?.name, type: m?.type, hasMap: !!m?.map })),
      });
    }
    if (o.isBone) out.bones.push(o.name);
  });
  const box = new THREE.Box3().setFromObject(gltf.scene);
  out.bounds = { size: box.getSize(new THREE.Vector3()).toArray(), min: box.min.toArray(), max: box.max.toArray() };
  window.__RESULT = out;
} catch (e) {
  window.__RESULT = { error: String(e) };
}
</script></body></html>`);
await page.waitForFunction(() => window.__RESULT, null, { timeout: 60000 });
console.log(JSON.stringify(await page.evaluate(() => window.__RESULT), null, 2));
await browser.close();
