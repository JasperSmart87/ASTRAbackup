import { chromium } from "playwright";
import { readFileSync, writeFileSync } from "fs";
import http from "http";
import path from "path";

const glb = readFileSync("/tmp/vroid.glb");

const server = http.createServer((req, res) => {
  if (req.url === "/vroid.glb") {
    res.writeHead(200, {
      "Content-Type": "model/gltf-binary",
      "Access-Control-Allow-Origin": "*",
      "Content-Length": glb.length,
    });
    res.end(glb);
    return;
  }
  if (req.url === "/" || req.url === "/index.html") {
    const html = `<!DOCTYPE html><html><body>
<script type="importmap">
{"imports":{
  "three":"https://unpkg.com/three@0.185.1/build/three.module.js",
  "three/addons/":"https://unpkg.com/three@0.185.1/examples/jsm/"
}}
</script>
<script type="module">
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";

const loader = new GLTFLoader();
loader.setMeshoptDecoder(MeshoptDecoder);
try {
  const gltf = await new Promise((res, rej) => loader.load("/vroid.glb", res, undefined, rej));
  const info = { meshes: [], bones: [], morphs: null, anims: gltf.animations.map(a=>a.name) };
  gltf.scene.traverse(o => {
    if (o.isBone) info.bones.push(o.name);
    if (o.isMesh || o.isSkinnedMesh) {
      info.meshes.push({
        name: o.name,
        morph: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary) : null,
        mat: (Array.isArray(o.material)?o.material:[o.material]).map(m=>m?.name)
      });
      if (o.morphTargetDictionary && !info.morphs) info.morphs = Object.keys(o.morphTargetDictionary);
    }
  });
  const box = new THREE.Box3().setFromObject(gltf.scene);
  info.bounds = { size: box.getSize(new THREE.Vector3()).toArray(), min: box.min.toArray(), max: box.max.toArray() };

  const exporter = new GLTFExporter();
  const exported = await new Promise((res, rej) => {
    exporter.parse(gltf.scene, (result) => res(result), (e) => rej(e), {
      binary: true,
      animations: gltf.animations,
    });
  });
  const bytes = new Uint8Array(exported);
  let s = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    s += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  window.__OUT = { info, b64: btoa(s), size: bytes.length };
} catch (e) {
  window.__OUT = { error: String(e), stack: e?.stack };
}
</script></body></html>`;
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(html);
    return;
  }
  res.writeHead(404);
  res.end();
});

await new Promise((r) => server.listen(8765, "127.0.0.1", r));

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage();
page.on("console", (m) => console.log("PAGE:", m.type(), m.text()));
await page.goto("http://127.0.0.1:8765/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForFunction(() => window.__OUT, null, { timeout: 120000 });
const result = await page.evaluate(() => {
  const o = window.__OUT;
  if (o.error) return { error: o.error, stack: o.stack };
  return { info: o.info, size: o.size, b64: o.b64 };
});
if (result.error) {
  console.log("ERROR", result.error, result.stack);
} else {
  console.log(JSON.stringify(result.info, null, 2));
  console.log("export size", result.size);
  writeFileSync("/workspace/public/models/astra-anime.glb", Buffer.from(result.b64, "base64"));
  console.log("wrote astra-anime.glb");
}
await browser.close();
server.close();
