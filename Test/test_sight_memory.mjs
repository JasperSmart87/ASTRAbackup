import assert from 'node:assert/strict';
import * as THREE from '../static/js/vendor/three.module.min.js';
import {Sight} from '../static/js/astra_sight.mjs';
const object=new THREE.Object3D();object.position.set(0,0,2);object.updateMatrixWorld();
const frame={eye:new THREE.Vector3(),axis:new THREE.Vector3(0,0,1),rootQuat:new THREE.Quaternion()};
const sight=new Sight({THREE,frameOf:()=>frame,subjects:()=>[{id:'target',object3d:object,radius:0.1}]});
sight.look(1/60);
assert.equal(sight.candidates[0].detail,'sharp');
// Change the hidden object. Recall must use the old optical observation.
frame.axis.set(0,0,-1);object.position.set(1,0,2);object.updateMatrixWorld();sight.look(1/60);
assert.equal(sight.candidates.length,0);
assert.equal(sight.recall('target').bearingYaw,0);
assert.equal(sight.recall('target').remembered,true);
assert.equal(sight.recall('never-seen'),null);
frame.eye.x=1;
assert.ok(Math.abs(sight.recall('target').bearingYaw-Math.atan2(-1,2))<1e-8);
frame.rootQuat.setFromAxisAngle(new THREE.Vector3(0,1,0),0.5);
assert.ok(Math.abs(sight.recall('target').bearingYaw-(Math.atan2(-1,2)-0.5))<1e-8);
sight.t+=31;assert.equal(sight.recall('target'),null);
// Peripheral memory has no depth. Translation makes its bearing unreliable.
frame.eye.set(0,0,0);frame.axis.set(0,0,1);frame.rootQuat.identity();
object.position.set(2,0,2);object.updateMatrixWorld();sight.look(1/60);
assert.notEqual(sight.candidates[0].detail,'sharp');
assert.ok(sight.recall('target'));
frame.eye.x=0.26;assert.equal(sight.recall('target'),null);
frame.eye.x=0;sight.forget('target');assert.equal(sight.recall('target'),null);
console.log('Sight memory: passed');
