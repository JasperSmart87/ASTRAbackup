import assert from 'node:assert/strict';
import {readFile, mkdtemp, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join, resolve, sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import test, {after} from 'node:test';

// Execute the native controller with its browser imports mapped; no renderer,
// pronunciation download, model, material manager or live avatar is started.
const sourceURL = new URL('../static/js/astra_face.mjs', import.meta.url);
const threeURL = new URL('../static/js/vendor/three.module.min.js', import.meta.url);
const THREE = await import(threeURL.href);
const folder = await mkdtemp(join(tmpdir(), 'astra-face-test-'));
assert.ok(resolve(folder).startsWith(resolve(tmpdir()) + sep));
let source = await readFile(sourceURL, 'utf8');
source = source.replace('from "three"', 'from ' + JSON.stringify(threeURL.href));
source = source.replace(/import \{\s*setupRuntimeMaterialBinds,\s*applyMaterialBindWeights,\s*\} from "\/static\/js\/astra_material_binds\.mjs";/,
  'const setupRuntimeMaterialBinds = () => ({ok:false}); const applyMaterialBindWeights = () => {};');
source = source.replace(/import \{\s*buildPhonemeSpeechPlan,\s*loadDict,\s*dictReady,\s*\} from "\/static\/js\/astra_phonemes\.mjs";/,
  'const loadDict = () => {}; const dictReady = () => false; const buildPhonemeSpeechPlan = () => {throw new Error("unused");};');
const modulePath = join(folder, 'face.mjs');
await writeFile(modulePath, source);
const {AstraFace} = await import(pathToFileURL(modulePath).href);
after(async () => { await rm(folder, {recursive:true, force:true}); });

function face(names) {
  const root = new THREE.Group();
  const mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial());
  mesh.morphTargetDictionary = Object.fromEntries(names.map((name, index) => [name,index]));
  mesh.morphTargetInfluences = names.map(() => .8);
  root.add(mesh);
  const controller = new AstraFace({model:root,root,bones:{}});
  controller.lidL = .7; controller.lidR = .3;
  controller.apply();
  return {controller, value:name=>mesh.morphTargetInfluences[mesh.morphTargetDictionary[name]]};
}

test('the final blink pass respects the selected ARKit dialect on a mixed export', () => {
  const f = face(['eyeBlinkLeft','eyeBlinkRight','Fcl_EYE_Close_L','Fcl_EYE_Close_R','Fcl_EYE_Close']);
  assert.equal(f.controller.bank.dialect, 'arkit');
  assert.equal(f.value('eyeBlinkLeft'), .7);
  assert.equal(f.value('eyeBlinkRight'), .3);
  for (const name of ['Fcl_EYE_Close_L','Fcl_EYE_Close_R','Fcl_EYE_Close']) assert.equal(f.value(name),0,name);
});

test('equivalent eyelid aliases cannot add two displacements to the same lid', () => {
  const f = face(['eyeBlinkLeft','eyeBlinkL','eyeBlinkRight','eyeBlinkR','blink']);
  assert.equal(f.value('eyeBlinkLeft'), .7);
  assert.equal(f.value('eyeBlinkRight'), .3);
  for (const name of ['eyeBlinkL','eyeBlinkR','blink']) assert.equal(f.value(name),0,name);
});

test('VRoid per-side lids retain asymmetry and suppress the combined duplicate', () => {
  const f = face(['Fcl_EYE_Close_L','Fcl_EYE_Close_R','Fcl_EYE_Close','Fcl_EYE_Joy']);
  assert.equal(f.value('Fcl_EYE_Close_L'), .7);
  assert.equal(f.value('Fcl_EYE_Close_R'), .3);
  assert.equal(f.value('Fcl_EYE_Close'),0);
  assert.equal(f.value('Fcl_EYE_Joy'),0);
});

test('a rig with only a combined eyelid keeps its working fallback', () => {
  const f = face(['Fcl_EYE_Close','Fcl_EYE_Joy']);
  assert.equal(f.value('Fcl_EYE_Close'), .7);
  assert.equal(f.value('Fcl_EYE_Joy'),0);
});

test('selected alternate per-side spellings are driven while duplicate combined lids stay zero', () => {
  const f = face(['eyesClosedL','eyesClosedR','eyesClosed']);
  assert.ok(Math.abs(f.value('eyesClosedL') - .7) < 1e-6);
  assert.ok(Math.abs(f.value('eyesClosedR') - .3) < 1e-6);
  assert.equal(f.value('eyesClosed'),0);
});
