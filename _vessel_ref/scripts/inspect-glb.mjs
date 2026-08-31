import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { readFileSync } from "fs";
import * as THREE from "three";

// Use FileLoader polyfill via arraybuffer
const buf = readFileSync("./public/models/astra.glb");
const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);

const loader = new GLTFLoader();
loader.parse(ab, "", (gltf) => {
  console.log("animations:", gltf.animations.map(a => a.name));
  const names = [];
  gltf.scene.traverse((o) => {
    if (o.isMesh || o.isSkinnedMesh) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      names.push({
        name: o.name,
        type: o.type,
        morph: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary) : null,
        mats: mats.map(m => ({ name: m?.name, type: m?.type, map: !!m?.map, color: m?.color?.getHexString?.() })),
      });
    }
    if (o.isBone) names.push({ bone: o.name });
  });
  console.log(JSON.stringify(names, null, 2).slice(0, 8000));
  console.log("scene children", gltf.scene.children.map(c => c.name));
}, (err) => console.error(err));
