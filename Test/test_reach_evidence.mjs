import assert from 'node:assert/strict';
import {readFile, writeFile, mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join, resolve, sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import test, {after} from 'node:test';
import {BodySchema} from '../static/js/astra_body_schema.mjs';

// Browser import maps are replaced by the repository's actual Three module.
// Only unused renderer dependencies are omitted; tested methods are unchanged.
const fixtureRoot = await mkdtemp(join(tmpdir(), 'astra-reach-test-'));
assert.ok(resolve(fixtureRoot).startsWith(resolve(tmpdir()) + sep));
after(() => rm(fixtureRoot, {recursive:true, force:true}));
const threePath = join(fixtureRoot, 'three.mjs');
await writeFile(threePath, await readFile(new URL('../static/js/vendor/three.module.min.js', import.meta.url)));
const threeUrl = pathToFileURL(threePath).href;
const THREE = await import(threeUrl);
async function loadSource(file, bindings = '') {
  const raw = await readFile(new URL('../static/js/' + file, import.meta.url), 'utf8');
  const source = raw.replace(/^\s*import\s[\s\S]*?from\s*["'][^"']+["'];/gm, '');
  const path = join(fixtureRoot, file);
  await writeFile(path, 'import * as THREE from ' + JSON.stringify(threeUrl) + ';\nconst fetch = undefined;\n' + bindings + '\n' + source);
  return pathToFileURL(path).href;
}
const ikUrl = await loadSource('astra_ik.mjs');
const armUrl = await loadSource('astra_arm_kinematics.mjs', 'import {twoBoneIK} from ' + JSON.stringify(ikUrl) + ';');
const {reachToPoint} = await import(armUrl);
const driverUrl = await loadSource('astra_vrm_driver.mjs', 'const POSES = {}; const poseFromAction = () => null;\nimport {aimHandToCharOffset} from ' + JSON.stringify(armUrl) + ';');
const {VrmDriver} = await import(driverUrl);

function rig() {
  const root = new THREE.Group(), shoulder = new THREE.Bone(), forearm = new THREE.Bone(), hand = new THREE.Bone();
  root.add(shoulder); shoulder.add(forearm); forearm.add(hand);
  forearm.position.set(0, -.5, 0); hand.position.set(0, -.5, 0);
  root.updateMatrixWorld(true);
  return {root, bones:{rightArm:shoulder, rightForeArm:forearm, rightHand:hand}, lateral:{right:-1}};
}

test('inside the envelope is not reached when a low-weight solve misses', () => {
  const r = rig();
  const result = reachToPoint(r, 'right', new THREE.Vector3(0, 0, .6), {weight:.05});
  assert.equal(result.ok, true);
  assert.equal(result.shortfall, 0);
  assert.ok(result.error > .04);
  assert.equal(result.reached, false);
});

test('a completed accurate solve is still reached and an overlong target stays short', () => {
  assert.equal(reachToPoint(rig(), 'right', new THREE.Vector3(0, 0, .6)).reached, true);
  const result = reachToPoint(rig(), 'right', new THREE.Vector3(0, 0, 2));
  assert.equal(result.reached, false);
  assert.ok(result.shortfall > .9);
});

test('nonfinite geometry cannot mutate the skeleton or claim a solve', () => {
  const r = rig(), before = r.bones.rightArm.quaternion.clone();
  const result = reachToPoint(r, 'right', new THREE.Vector3(NaN, 0, .5));
  assert.equal(result.ok, false);
  assert.deepEqual(r.bones.rightArm.quaternion.toArray(), before.toArray());
});

test('invalid local workspace inputs do not create counts or NaN reports', () => {
  const schema = new BodySchema();
  assert.equal(schema.noteReach('right', {x:NaN, y:0, z:.4}, true), -1);
  assert.deepEqual(schema.reachable('right', {x:NaN, y:0, z:.4}), {rate:.5, tries:0});
  assert.equal(schema.snapshot().reachTried, 0);
  assert.equal(schema.noteReach('right', {x:0,y:0,z:.4}, 'success'), -1);
});

test('malformed historical reach bins cannot report impossible success rates', () => {
  const schema = new BodySchema({model:{reach:{right:[[0,10,1],[1.5,1,1],[2,Infinity,Infinity],[3,1,2]]}}});
  assert.equal(schema.snapshot().reachTried, 2);
  assert.equal(schema.snapshot().reachRate, .5);
});

function bareDriver() {
  const r = rig(), driver = Object.create(VrmDriver.prototype);
  Object.assign(driver, {rig:r, root:r.root, bones:r.bones, proprioEnabled:true,
    schema:new BodySchema(), proprio:{noteReachMiss(){}}, _pendingReaches:new Map(),
    _reachScratch:new THREE.Vector3(), _reachLocal:new THREE.Vector3(), _reachQ:new THREE.Quaternion()});
  return driver;
}

test('workspace learns the final hand after guards, never the provisional solver position', () => {
  const driver = bareDriver(), target = new THREE.Vector3(0, -1, 0);
  driver._onReach('right', target, target, driver.rig);
  assert.equal(driver.schema.snapshot().reachTried, 0);
  // A later body guard moved the hand 20cm from the requested position.
  driver.bones.rightHand.position.x = .2;
  driver._flushReachEvidence();
  assert.equal(driver.schema.snapshot().reachTried, 1);
  assert.equal(driver.schema.snapshot().reachRate, 0);
  driver._flushReachEvidence();
  assert.equal(driver.schema.snapshot().reachTried, 1);
});

test('deliberate reach grading waits for the final guarded skeleton', () => {
  const driver = bareDriver();
  driver._reachCmd = {side:'right', off:{x:0,y:0,z:.6}, pole:{x:-.4,y:-.05,z:.3},
    until:0,w:1,result:null,resolve(){}};
  driver._applyReach(1/60, 0);
  assert.equal(driver._reachCmd.result, null);
  driver.bones.rightArm.quaternion.identity();
  driver.bones.rightForeArm.quaternion.identity();
  driver.root.updateMatrixWorld(true);
  driver._flushReachEvidence();
  assert.equal(driver._reachCmd.result.hit, false);
  assert.ok(driver._reachCmd.result.missM > .5);
});

test('joint report supports twist-only limits with no swing quadrants', () => {
  const driver = Object.create(VrmDriver.prototype);
  driver.rig = {bones:{}};
  const report = driver.jointReport();
  assert.equal(report.ball.leftHand.swingConeDeg, null);
  assert.equal(report.ball.leftForeArm.swingConeDeg, null);
  assert.equal(typeof report.ball.leftArm.swingConeDeg.pp, 'number');
});

test('the production frame learns after its final face writer and before proprioception', () => {
  const driver = bareDriver(), target = new THREE.Vector3(0, -1, 0), measured = [];
  Object.assign(driver, {vrm:{}, ns:{breathPhase:0,intero:{breathDepth:.5}}, nsEnabled:false, l2Enabled:false, bodyMode:'pose',
    gait:{poseId:'idle',prevPoseId:null,poseBlend:1}, mixamoLoco:null,
    sleep:{update(){},apply(){}}, footPlantL:{},footPlantR:{},_legOverrun:{left:0,right:0},
    face:{update(){return {yaw:0,pitch:0};},apply(){driver.bones.rightHand.position.x = .4;}},
    efference:{issue(){},step(){}},
    proprio:{noteReachMiss(){},measure(){measured.push(driver.schema.snapshot().reachRate);}},
    _stepPose(){driver._onReach('right',target,target,driver.rig);},
    _applySeparation(){driver.bones.rightHand.position.x = .2;},
    _floorGuard(){},_groundClamp(){},_trackSchemaPose(){},_noteArmSpan(){}});
  driver.update(1/60, 0, {frame:{state:'idle',blend:0,yaw:0,phase:0},profile:{},loco:{pos:{x:0,z:0}}});
  assert.equal(driver.schema.snapshot().reachTried, 1);
  assert.equal(driver.schema.snapshot().reachRate, 0);
  assert.deepEqual(measured, [0]);
});

test('world-target status uses the final guarded hand and one last observation per arm', () => {
  const driver = bareDriver(), point = new THREE.Vector3(0, -1, 0);
  driver.reachAim = {side:'right',point};
  driver.reachResult = {ok:true,reached:true,shortfall:0,error:0};
  driver._onReach('right',point,point,driver.rig);
  driver._onReach('right',point,point,driver.rig);
  driver.bones.rightHand.position.x = .2;
  driver._flushReachEvidence();
  assert.equal(driver.schema.snapshot().reachTried, 1);
  assert.equal(driver.reachResult.reached, false);
  assert.equal(driver.reachResult.error, .2);
  assert.equal(driver.reachResult.measurement_phase, 'after_body_guards');
});

test('the production frame cannot train costs from an unavailable sensor sample', () => {
  const driver = bareDriver(); let compared, observed = 0;
  Object.assign(driver, {vrm:{},ns:{breathPhase:0,intero:{breathDepth:.5}},nsEnabled:false,l2Enabled:false,
    bodyMode:'pose',gait:{poseId:'idle',prevPoseId:null,poseBlend:1},mixamoLoco:null,
    sleep:{update(){},apply(){}},footPlantL:{},footPlantR:{},_legOverrun:{left:0,right:0},
    face:{update(){return {yaw:0,pitch:0};},apply(){}},
    efference:{issue(){},step(dt,sample){compared=sample;}},
    proprio:{noteReachMiss(){},measure(){return null;}},
    _stepPose(){},_applySeparation(){},_floorGuard(){},_groundClamp(){},
    _trackSchemaPose(){throw new Error('unavailable sample must not open a learned action');},
    _noteArmSpan(){throw new Error('unavailable sample must not teach arm span');}});
  driver.schema.observe = () => {observed++;};
  driver.update(1/60,0,{frame:{state:'idle',blend:0,yaw:0,phase:0},profile:{},loco:{pos:{x:0,z:0}}});
  assert.equal(compared,null);
  assert.equal(observed,0);
});
