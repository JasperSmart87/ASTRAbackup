import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from '../static/js/vendor/three.module.min.js';
import {createAnticipation, stepAnticipation, expectations} from '../static/js/astra_anticipation.mjs';
import {Sight} from '../static/js/astra_sight.mjs';
import {Salience} from '../static/js/astra_salience.mjs';
import {createImpulses, stepImpulses} from '../static/js/astra_impulse.mjs';

function body() {
  return {t: 0, events: [], sympathetic: 0.28, vagalTone: 0.5,
    intero: {muscle: 0.25, gut: 0.6}, breathHz: 0.2};
}
function observe(state, ns, at, kind) {
  ns.t = at;
  if (kind) ns.events.push({at, kind, intensity: 0.7});
  stepAnticipation(state, ns, 1 / 60);
}
function pair(state, ns, at) {
  observe(state, ns, at, 'gaze_attend');
  observe(state, ns, at + 1, 'pain');
  observe(state, ns, at + 3);
}

test('each observed pairing earns one count, even after anticipation is active', () => {
  const state = createAnticipation(), ns = body();
  pair(state, ns, 0); pair(state, ns, 10); pair(state, ns, 20);
  assert.equal(state.links.gaze_attend.pain.n, 3);
  assert.ok(Math.abs(state.links.gaze_attend.pain.v - 0.657) < 1e-10);
  observe(state, ns, 30, 'gaze_attend');
  assert.equal(state.bracing.forWhat, 'pain');
  observe(state, ns, 31, 'pain');
  assert.equal(state.links.gaze_attend.pain.n, 4);
  assert.ok(Math.abs(state.links.gaze_attend.pain.v - 0.7599) < 1e-10);
});

test('confirmed cue is not extinguished when its motor anticipation has faded', () => {
  const state = createAnticipation(), ns = body();
  for (const at of [0, 10, 20, 30]) pair(state, ns, at);
  const strength = state.links.gaze_attend.pain.v;
  observe(state, ns, 33.5);
  assert.equal(state.pending.length, 0);
  assert.equal(state.links.gaze_attend.pain.v, strength);
});

test('an unaccompanied cue weakens the actual learned prediction', () => {
  const state = createAnticipation(), ns = body();
  for (const at of [0, 10, 20]) pair(state, ns, at);
  const strength = state.links.gaze_attend.pain.v;
  observe(state, ns, 30, 'gaze_attend');
  observe(state, ns, 33);
  assert.ok(Math.abs(state.links.gaze_attend.pain.v - strength * 0.82) < 1e-10);
  assert.equal(state.links.gaze_attend.pain.n, 3);
});

test('one cue followed by repeated copies of the same outcome is one pairing', () => {
  const state = createAnticipation(), ns = body();
  observe(state, ns, 0, 'gaze_attend');
  observe(state, ns, 1, 'pain');
  observe(state, ns, 1.2, 'pain');
  assert.equal(state.links.gaze_attend.pain.n, 1);
  assert.equal(expectations(state).length, 0);
});

test('distinct events on the same physics tick are each admitted once', () => {
  const state = createAnticipation(), ns = body();
  observe(state, ns, 0, 'gaze_attend');
  observe(state, ns, 0, 'touch_soft');
  observe(state, ns, 1, 'pain');
  stepAnticipation(state, ns, 1 / 60);
  assert.equal(state.links.gaze_attend.pain.n, 1);
  assert.equal(state.links.touch_soft.pain.n, 1);
});

test('an outcome beyond the cue window cannot confirm expired anticipation', () => {
  const state = createAnticipation(), ns = body();
  for (const at of [0, 10, 20]) pair(state, ns, at);
  observe(state, ns, 30, 'gaze_attend');
  observe(state, ns, 33, 'pain');
  assert.equal(state.links.gaze_attend.pain.n, 3);
  assert.equal(state.bracing, null);
});

test('failed occlusion check reports unknown and supplies no visible candidate', () => {
  const object = new THREE.Object3D(); object.position.set(0, 0, 2); object.updateMatrixWorld();
  const frame = {eye: new THREE.Vector3(), axis: new THREE.Vector3(0, 0, 1), rootQuat: new THREE.Quaternion()};
  const sight = new Sight({THREE, frameOf: () => frame, occluders: () => [object],
    subjects: () => [{id: 'target', object3d: object, radius: 0.1}]});
  sight.ray.intersectObjects = () => {throw new Error('fixture ray failure');};
  sight.look(1 / 60);
  assert.equal(sight.candidates.length, 0);
  assert.equal(sight.snapshot().unknownOcclusion, 1);
  assert.equal(sight.snapshot().occluded, 0);
  assert.equal(sight.recall('target'), null);
});

function target(yaw = 0) {
  return {id: 'target', bearingYaw: yaw, bearingPitch: 0, eccentricity: 0,
    slip: 0, looming: 0, angularSize: 0.2, detail: 'sharp', social: false};
}
test('empty view clears the current fixation and body-turn request', () => {
  const salience = new Salience();
  salience.choose(1 / 60, [target(1.3)]);
  assert.equal(salience.snapshot().holding, 'target');
  assert.ok(salience.turnToward);
  assert.equal(salience.choose(1 / 60, []), null);
  assert.equal(salience.snapshot().holding, null);
  assert.equal(salience.snapshot().heldFor, 0);
  assert.equal(salience.turnToward, null);
});

test('a held moving target refreshes the turn request at the gaze limit', () => {
  const salience = new Salience();
  salience.choose(1 / 60, [target()]);
  assert.equal(salience.turnToward, null);
  const continued = salience.choose(1 / 60, [target(1.3)]);
  assert.equal(continued.holding, true);
  assert.equal(continued.turnToward, 1.3);
});

function quietBody() {
  return {...body(), _loadEma: 0.25, sleepPressure: 0.25, breathPhase: 0};
}
test('expressing a blocked movement urge does not feed or reset its need', () => {
  const state = createImpulses(), ns = quietBody();
  state.levels.move = 0.1;
  state.since.move = 50;
  const before = state.levels.move;
  const urge = stepImpulses(state, ns, 1 / 60);
  assert.equal(urge.appetite, 'move');
  assert.ok(state.levels.move <= before);
  assert.ok(state.since.move > 50);
  // The actual executed gait event then supplies the missing feedback.
  ns.events.push({at: 1, kind: 'gait_exert', intensity: 0.8});
  stepImpulses(state, ns, 1 / 60);
  assert.ok(state.levels.move > before + 0.4);
  assert.ok(state.since.move < 0.1);
});

test('zero or invalid intensity cannot invent contact satisfaction', () => {
  const state = createImpulses(), ns = quietBody();
  state.levels.contact = 0.5;
  state.since.contact = 40;
  for (const intensity of [0, NaN, undefined]) {
    const before = state.levels.contact;
    ns.events.push({at: ns.t++, kind: 'touch_soft', intensity});
    stepImpulses(state, ns, 1 / 60);
    assert.ok(state.levels.contact <= before);
    assert.ok(state.since.contact > 40);
  }
});

test('new real contact on the same physics tick is admitted once', () => {
  const state = createImpulses(), ns = quietBody();
  state.levels.contact = state.levels.move = 0.5;
  ns.events.push({at: 0, kind: 'touch_soft', intensity: 0.3});
  stepImpulses(state, ns, 1 / 60);
  ns.events.push({at: 0, kind: 'gait_exert', intensity: 0.3});
  stepImpulses(state, ns, 1 / 60);
  assert.ok(state.levels.move > 0.66);
  assert.ok(state.levels.contact > 0.70 && state.levels.contact < 0.72);
  const before = state.levels.contact;
  stepImpulses(state, ns, 1 / 60);
  assert.ok(state.levels.contact <= before);
});
