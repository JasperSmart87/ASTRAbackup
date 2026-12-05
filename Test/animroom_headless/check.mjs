// Headless: load config.vrm with three-vrm, drive the (before|after) motion code, snapshot physics/layers.
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import fs from "node:fs";
import { resolveObjectURL } from "node:buffer";
const ROOT = pathToFileURL(process.argv[2] + "/").href;
process.env.HL_ROOT = ROOT;
register(pathToFileURL("./hook.mjs").href);
globalThis.self = globalThis; globalThis.window = globalThis;
globalThis.document = { createElementNS: () => ({ style: {}, getContext: () => null }), createElement: () => ({ style: {}, getContext: () => null }) };
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
globalThis.ProgressEvent = class { constructor(t, o = {}) { this.type = t; Object.assign(this, o); } };
globalThis.Request = class { constructor(url, opts = {}) { this.url = String(url); Object.assign(this, opts); } };
globalThis.fetch = async (url, opts) => {
  const u = typeof url === "object" && url.url ? url.url : String(url);
  if (u.startsWith("blob:")) { const b = resolveObjectURL(u); return new Response(await b.arrayBuffer()); }
  if (u.startsWith("/vessel/settings")) return new Response(JSON.stringify({ flags: Object.fromEntries(FLAGS.map((k) => [k, ON])) }));
  if (u.startsWith("/static/")) return new Response(fs.readFileSync(new URL(u.slice(1), ROOT)));
  throw new Error("no fetch " + u);
};
const ON = process.argv[3] !== "off";
const FLAGS = ["posture_settle","room_report","energy_retune","anim_fade_once","anim_handover_fade","anim_clip_speed","anim_clip_trim","pixel_cap","glb_crossfade","room_zone_fix"];
const THREE = await import(ROOT + "static/js/vendor/three.module.min.js");
const { GLTFLoader } = await import(ROOT + "static/js/vendor/jsm/loaders/GLTFLoader.js");
const { VRMLoaderPlugin } = await import(ROOT + "static/js/vendor/three-vrm.module.min.js");
const st = await import(ROOT + "static/js/astra_settings.mjs");
await st.loadSettings();

const buf = fs.readFileSync(new URL("static/config.vrm", ROOT));
const loader = new GLTFLoader(); loader.register((p) => new VRMLoaderPlugin(p));
const gltf = await new Promise((res, rej) => loader.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length), "", res, rej));
const vrm = gltf.userData.vrm;

function snapshot() {
  const out = {};
  const sb = vrm.springBoneManager;
  out.springJoints = [...sb.joints].map((j) => ({ bone: j.bone.name, child: j.child && j.child.name,
    s: [j.settings.stiffness, j.settings.dragForce, j.settings.hitRadius, ...j.settings.gravityDir.toArray(), j.settings.gravityPower],
    groups: (j.colliderGroups || []).length })).sort((a, b) => a.bone.localeCompare(b.bone));
  out.colliders = [...sb.colliders].map((c) => ({ parent: c.parent && c.parent.name, shape: c.shape.type, r: c.shape.radius,
    off: c.shape.offset && c.shape.offset.toArray(), tail: c.shape.tail && c.shape.tail.toArray() })).sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
  const em = vrm.expressionManager;
  out.expressions = em.expressions.map((e) => ({ name: e.expressionName, binds: (e._binds || []).length, binary: e.isBinary,
    ob: [e.overrideBlink, e.overrideLookAt, e.overrideMouth] }));
  out.meshes = []; out.materials = [];
  vrm.scene.traverse((o) => {
    if (o.isMesh) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      out.meshes.push({ name: o.name, renderOrder: o.renderOrder, layers: o.layers.mask, visible: o.visible, frustumCulled: o.frustumCulled,
        morphs: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary).length : 0,
        morphNames: o.morphTargetDictionary ? Object.keys(o.morphTargetDictionary).join(",").length : 0,
        groups: o.geometry.groups.length, verts: o.geometry.attributes.position.count, mats: mats.map((m) => m.name) });
      for (const m of mats) out.materials.push({ name: m.name, type: m.type, transparent: m.transparent, depthWrite: m.depthWrite,
        side: m.side, alphaTest: m.alphaTest, outline: !!m.isOutline, outlineMode: m.outlineWidthMode, outlineFactor: m.outlineWidthFactor,
        renderOrder: m.renderOrder ?? null });
    }
  });
  out.meshes.sort((a, b) => (a.name + a.groups).localeCompare(b.name + b.groups));
  out.materials.sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
  out.humanBones = Object.keys(vrm.humanoid.humanBones).length;
  return out;
}

const before = snapshot();
// Drive the motion code: the Mixamo loco layer through idle -> start -> walk -> stop -> idle -> get-up, 30 fps.
const { MixamoLocoLayer } = await import(ROOT + "static/js/astra_mixamo_loco.mjs");
const layer = new MixamoLocoLayer(vrm);
await layer.ensureLoaded();
const plan = [["idle", 2], ["turnRight", 1], ["start", 1.9], ["walk", 2], ["stop", 1.6], ["idle", 2], ["turnLeft", 1]];
let frames = 0, owned = 0, speeds = [];
for (const [state, secs] of plan) for (let t = 0; t < secs; t += 1 / 30) {
  owned += layer.update(1 / 30, state, state === "turnLeft" ? -1 : 1, state === "idle" ? 0 : 1) ? 1 : 0;
  if (layer.clipSpeed) { const s = layer.clipSpeed(); if (s != null) speeds.push(+s.toFixed(2)); }
  vrm.update(1 / 30);                     // three-vrm: humanoid + springs + expressions, as the page does
  frames++;
}
for (let i = 0; i < 20; i++) layer.updateGetUp(1 / 30, i / 25);
const after = snapshot();
const loaded = Object.keys(layer.actions).sort();
const uniqueActions = new Set(Object.values(layer.actions)).size;
console.log(JSON.stringify({ root: process.argv[2], flags: ON ? "on" : "off", frames, owned, loaded, uniqueActions,
  speedSamples: speeds.length, speedRange: speeds.length ? [Math.min(...speeds), Math.max(...speeds)] : null,
  identicalAfterDriving: JSON.stringify(before) === JSON.stringify(after),
  counts: { springJoints: before.springJoints.length, colliders: before.colliders.length, expressions: before.expressions.length,
            meshes: before.meshes.length, materials: before.materials.length, morphsPerMesh: before.meshes.map((m) => m.morphs),
            outlineMaterials: before.materials.filter((m) => m.outline).length, humanBones: before.humanBones } }));
fs.writeFileSync(`snap_${process.argv[2].replace(/\W/g, "")}_${ON ? "on" : "off"}.json`, JSON.stringify(after, null, 1));
