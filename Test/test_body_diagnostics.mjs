import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {runInNewContext} from 'node:vm';
import {analyseGait} from '../static/js/astra_gait_probe.mjs';
import {auditSkeleton, HUMAN_SKELETON} from '../static/js/astra_skeleton_census.mjs';

function frames(bones = {}) {
  return Array.from({length:60}, () => ({bones, loco:{state:'walk', speed:.4, yaw:0, x:0, z:0}}));
}
const check = (report, name) => report.checks.find(row => row.name === name);

test('absent toes, head and stride observations cannot pass gait checks', () => {
  const report = analyseGait(frames(), {floorY:.03, stature:1.6});
  for (const name of ['toe clearance', 'ground penetration', 'stride symmetry', 'head lateral sway']) {
    assert.equal(check(report,name).got, null, name);
    assert.equal(check(report,name).ok, false, name);
  }
});

test('one observed foot cannot stand in for the missing foot', () => {
  const report = analyseGait(frames({leftToe:[0,.05,0]}), {floorY:.03, stature:1.6});
  assert.equal(check(report,'ground penetration').got, null);
  assert.equal(check(report,'toe clearance').got, null);
});

test('nonfinite bone coordinates remain unknown instead of entering gait verdicts', () => {
  const report = analyseGait(frames({leftToe:[0,NaN,0],rightToe:[0,Infinity,0],head:[NaN,1,0]}), {floorY:.03,stature:1.6});
  assert.equal(check(report,'head lateral sway').got, null);
  assert.equal(check(report,'ground penetration').ok, false);
});

test('real finite toe and head samples retain measured diagnostics', () => {
  const report = analyseGait(frames({leftToe:[0,-.01,0], rightToe:[0,.05,0], head:[0,1.6,0]}), {floorY:.03,stature:1.6});
  assert.equal(check(report,'ground penetration').got, -.01);
  assert.equal(check(report,'ground penetration').ok, false);
  assert.equal(check(report,'toe clearance').got, .02);
  assert.equal(check(report,'head lateral sway').got, 0);
});

// Read the actual driver tables without loading renderers, models or a browser.
const driverSource = await readFile(new URL('../static/js/astra_vrm_driver.mjs', import.meta.url), 'utf8');
const start = driverSource.indexOf('  static JOINT_LIMITS = {');
const end = driverSource.indexOf('  _applyJointLimits()', start);
assert.ok(start > 0 && end > start);
const NativeLimits = runInNewContext('(class NativeLimits {\n' + driverSource.slice(start,end) + '\n})');
function driver() {
  const bones = {};
  for (const table of [NativeLimits.JOINT_LIMITS, NativeLimits.FINGER_LIMITS, NativeLimits.BALL_LIMITS]) {
    for (const name of Object.keys(table)) bones[name] = {};
  }
  bones.hips = {}; bones.head = {}; bones.neck = {};
  class Limits {}
  for (const name of ['JOINT_LIMITS','FINGER_LIMITS','BALL_LIMITS']) Limits[name] = structuredClone(NativeLimits[name]);
  return {rig:{bones},constructor:Limits, vrm:{humanoid:{getRawBoneNode:name=>bones[name]}}};
}

test('the native complete mapping and actual limit tables still account for the census', () => {
  assert.equal(HUMAN_SKELETON.reduce((sum,row)=>sum+row.n,0),206);
  assert.deepEqual(auditSkeleton(driver()).gaps, []);
});

test('ownership comments cannot hide absent pelvis, head or neck bones', () => {
  for (const name of ['hips','head','neck']) {
    const d = driver(); delete d.rig.bones[name];
    assert.ok(auditSkeleton(d).gaps.some(gap => gap.includes('rig target missing')), name);
  }
});

test('an unrelated surviving limit row cannot cover a missing joint or finger row', () => {
  for (const [table,name] of [['JOINT_LIMITS','leftLeg'],['BALL_LIMITS','rightArm'],['FINGER_LIMITS','leftIndexDistal']]) {
    const d = driver(); delete d.constructor[table][name];
    assert.ok(auditSkeleton(d).gaps.some(gap=>gap.includes(table+'.'+name)), table+'.'+name);
  }
});

test('malformed ranges cannot count as a joint limit', () => {
  const d = driver(); d.constructor.JOINT_LIMITS.leftLeg = {x:[0,Infinity]};
  assert.ok(auditSkeleton(d).gaps.some(gap=>gap.includes('JOINT_LIMITS.leftLeg')));
});
