import assert from 'node:assert/strict';
import {readFile, writeFile, mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import test,{after} from 'node:test';

const fixtureRoot=await mkdtemp(join(tmpdir(),'astra-proprio-test-'));
assert.ok(resolve(fixtureRoot).startsWith(resolve(tmpdir())+sep));
after(()=>rm(fixtureRoot,{recursive:true,force:true}));
const threeURL=new URL('../static/js/vendor/three.module.min.js',import.meta.url);
const THREE=await import(threeURL);
const raw=await readFile(new URL('../static/js/astra_proprioception.mjs',import.meta.url),'utf8');
assert.equal(raw.split('from "three"').length,2);
const modulePath=join(fixtureRoot,'proprio.mjs');
await writeFile(modulePath,raw.replace('from "three"','from '+JSON.stringify(threeURL.href)));
const {Proprioception}=await import(pathToFileURL(modulePath));
function sensor() {
  const root=new THREE.Group(),bones={};
  for(const [name,xyz] of Object.entries({hips:[0,.9,0],neck:[0,1.4,0],head:[0,1.6,0],
    rightArm:[-.2,1.4,0],rightForeArm:[-.2,1.1,0],rightHand:[-.2,.8,0]})) {
    const b=new THREE.Bone(); b.position.set(...xyz);root.add(b);bones[name]=b;
  }
  const p=new Proprioception({root,bones,rig:{legLength:.9,ankleRestY:.1}});
  return {p,bones};
}

test('an unmeasured sensor does not announce a present body',()=>{
  assert.equal(new Proprioception().snapshot().present,false);
  assert.equal(sensor().p.snapshot().present,false);
});

test('an invalid duration preserves learned state and refuses a fresh measurement',()=>{
  const {p}=sensor();p.calibrate();p.measure(.02);p.fatigue.rightShoulder=.6;
  const time=p.t;
  assert.ok(p.measure(NaN)===null);assert.equal(p.t,time);
  assert.equal(p.fatigue.rightShoulder,.6);assert.equal(p.snapshot().present,false);
});

test('nonfinite world geometry cannot calibrate or create a fresh measurement',()=>{
  const {p,bones}=sensor();bones.head.position.x=Infinity;
  assert.equal(p.calibrate(),false);assert.equal(p.calibrated,false);
  assert.ok(p.measure(.02)===null);assert.equal(p.t,0);
  assert.equal(p.snapshot().present,false);
});

test('a recovered measurement starts new velocity baselines without bridging an unknown gap',()=>{
  const {p,bones}=sensor();p.calibrate();p.measure(.02);
  bones.head.position.x=NaN;assert.ok(p.measure(.02)===null);
  bones.head.position.x=1;assert.ok(p.measure(.02)===p);
  assert.equal(p.snapshot().present,true);
  assert.deepEqual(p.comLocal,{fwd:0,lat:0,up:0});
  assert.equal(p.vestibular.linear,0);
  for(const value of Object.values(p.vel)) assert.equal(value,0);
});
