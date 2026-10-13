import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import * as THREE from '../static/js/vendor/three.module.min.js';

const poseUrl = new URL('../static/js/astra_vrm_poses.mjs', import.meta.url).href;
const source = (await readFile(new URL('../static/js/astra_anim_vet.mjs', import.meta.url), 'utf8'))
  .replace('"/static/js/astra_vrm_poses.mjs"', JSON.stringify(poseUrl));
const { vet, vetRepeat } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

// Deliberately incomplete fixture: only the hips are measurable. It must not
// earn a successful body assessment when wrists, elbows and torso are absent.
function incompleteVessel() {
  const root = new THREE.Object3D();
  const hips = new THREE.Bone();
  root.add(hips);
  const d = { root, bones: { hips }, rig: { root, ankleRestY: 0 }, footOffsetY: 0 };
  return { vrm: () => d, setPose() {}, goTo() {},
    loco: { pos: { x: 0, z: 0 }, state: 'idle', autoWander: false },
    lab: { drive() {}, step() { root.updateMatrixWorld(true); } } };
}

function completeStationaryVessel() {
  const vessel = incompleteVessel(), d = vessel.vrm();
  const points = {
    hips: [0, 1, 0], spine: [0, 1.2, 0], chest: [0, 1.4, 0],
    chestUpper: [0, 1.5, 0], neck: [0, 1.6, 0], head: [0, 1.8, 0],
  };
  const fingers = {};
  for (const [side, sign] of [['left', 1], ['right', -1]]) {
    points[side + 'Shoulder'] = [sign * 0.15, 1.4, 0];
    points[side + 'Arm'] = [sign * 0.15, 1.4, 0];
    points[side + 'ForeArm'] = [sign * 0.2, 1.1, 0];
    points[side + 'Hand'] = [sign * 0.2, 0.85, 0];
    points[side + 'UpLeg'] = [sign * 0.1, 0.9, 0];
    points[side + 'Leg'] = [sign * 0.1, 0.5, 0];
    points[side + 'Foot'] = [sign * 0.1, 0.08, 0];
    points[side + 'Toe'] = [sign * 0.1, 0.02, 0.1];
    const finger = new THREE.Bone();
    finger.position.set(sign * 0.2, 0.8, 0);
    d.root.add(finger);
    fingers[side + 'MiddleProximal'] = finger;
  }
  for (const [key, xyz] of Object.entries(points)) {
    const bone = d.bones[key] || new THREE.Bone();
    bone.position.set(...xyz);
    d.root.add(bone);
    d.bones[key] = bone;
  }
  d.vrm = { humanoid: { getRawBoneNode: (key) => fingers[key] || null } };
  return vessel;
}

test('selecting no real takes cannot report successful animation validation', async () => {
  const report = await vet(incompleteVessel(), {}, { only: ['missing_take'] });
  assert.equal(report.totals.takes, 0);
  assert.equal(report.ok, false);
  assert.equal(report.complete, false);
});

test('unmeasured required body checks leave an assessment incomplete', async () => {
  const report = await vet(incompleteVessel(), {}, { only: ['idle'] });
  assert.ok(report.totals.skipped > 0);
  assert.equal(report.totals.failed, 0, 'unavailable is kept separate from a measured failure');
  assert.equal(report.ok, false);
  assert.equal(report.complete, false);
});

test('repeat assessment retains missing-check evidence across runs', async () => {
  const report = await vetRepeat(incompleteVessel(), {}, { only: ['idle'], times: 2 });
  assert.equal(report.ok, false);
  assert.equal(report.complete, false);
  assert.equal(report.incompleteRuns, 2);
  assert.ok(report.lastReport.totals.skipped > 0);
});

test('measured stationary geometry can still pass its complete idle assessment', async () => {
  const report = await vet(completeStationaryVessel(), {}, { only: ['idle'] });
  assert.equal(report.totals.skipped, 0);
  assert.equal(report.totals.failed, 0);
  assert.equal(report.complete, true);
  assert.equal(report.ok, true);
});
