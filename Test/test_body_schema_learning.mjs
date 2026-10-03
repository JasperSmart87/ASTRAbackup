import assert from 'node:assert/strict';
import { BodySchema } from '../static/js/astra_body_schema.mjs';

const state = (effort = .1, posture = 'standing', margin = .5) => ({
  effort, tone: .1, strain: {}, fatigue: {}, posture: {name: posture},
  support: {xcomMargin: margin, margin, contactCount: 2},
});
function episode(model, id, effort, posture = 'standing', completed = true) {
  const p = state(effort, posture);
  model.begin(id, p);
  for (let i = 0; i < 60; i++) model.observe(1 / 60, p, {unanswered: 0});
  return model.end(completed);
}
const model = new BodySchema();
const p = state();
const options = [{id: 'wave', desire: .8}, {id: 'point', desire: .8}];
const choose = () => model.choose(options, p, {energy: .9})?.id;
const before = choose();
assert.equal(before, 'point');
const errors = [];
for (let i = 0; i < 16; i++) {
  episode(model, 'point', .85);
  errors.push(Math.abs(model.lastLearning.error.effort));
  episode(model, 'wave', .15);
}
assert.equal(choose(), 'wave', 'measured cost must change the later choice');
assert.ok(errors.at(-1) < errors[0] / 20, 'prediction error must fall on unseen repeats');
assert.ok(model.lastLearning.coverage === 1);

// Change the observations without changing the policy or candidate desires.
const changedErrors = [];
for (let i = 0; i < 16; i++) {
  episode(model, 'wave', .95);
  changedErrors.push(Math.abs(model.lastLearning.error.effort));
  episode(model, 'point', .1);
}
assert.equal(choose(), 'point', 'changed body costs must change the choice again');
assert.ok(changedErrors.at(-1) < changedErrors[0] / 20);

// Posture-specific evidence must not be overwritten by another posture.
const contexts = new BodySchema();
for (let i = 0; i < 16; i++) episode(contexts, 'rest', .8, 'standing');
const standing = contexts.affords('rest', state(.1, 'standing'), {energy: .9}).cost;
for (let i = 0; i < 16; i++) episode(contexts, 'rest', .05, 'lying');
assert.equal(contexts.affords('rest', state(.1, 'standing'), {energy: .9}).cost, standing);
assert.ok(contexts.affords('rest', state(.1, 'lying'), {energy: .9}).cost < .1);
for (const posture of ['grounded', 'lying', 'kneeling']) {
  assert.equal(contexts.affords('wave', state(.1, posture), {energy: .9}).possible, false);
  assert.equal(contexts.affords('rest', state(.1, posture), {energy: .9}).possible, true);
}

// Interrupted or missing observations cannot train successful cheap actions.
const invalid = new BodySchema();
episode(invalid, 'wave', .01, 'standing', false);
assert.equal(invalid.cost.wave.count, 0);
assert.equal(invalid.cost.wave.failed, 1);
assert.equal(invalid.lastLearning.updated, false);
invalid.begin('wave', p);
for (let i = 0; i < 60; i++) invalid.observe(1 / 60,
  i < 20 ? p : {effort: NaN, support: {}}, null);
assert.equal(invalid.end(), null);
assert.equal(invalid.cost.wave.count, 0);
for (const bad of [0, -1, NaN, Infinity]) invalid.observe(bad, p, null);
assert.ok(Number.isFinite(invalid.t));

// Practice counts from an old file cannot masquerade as prediction tests.
const legacy = new BodySchema({model: {cost: {wave: {effort: .2, count: 10000}}}});
assert.equal(legacy.affords('wave', p, {energy: .9}).confidence, 0);
assert.equal(legacy.snapshot().known.length, 0);
assert.equal(legacy.snapshot().retiredEstimateCount, 1);
assert.equal(legacy.serialize().previousCalibration.cost.wave.count, 10000);
const versionTwo = {...model.serialize(), measurementVersion:2,
  previousCalibration:legacy.serialize().previousCalibration};
const migrated = new BodySchema({model:versionTwo});
assert.equal(migrated.snapshot().measurementVersion,6);
assert.equal(migrated.snapshot().known.length,0);
assert.equal(migrated.serialize().previousCalibration.measurementVersion,2);
assert.equal(migrated.serialize().previousCalibration.earlier.cost.wave.count,10000);
const versionThree=new BodySchema({model:{...model.serialize(),measurementVersion:3}});
assert.equal(versionThree.snapshot().known.length,0);
assert.equal(versionThree.serialize().previousCalibration.measurementVersion,3);
assert.deepEqual(versionThree.serialize().previousCalibration.cost,model.serialize().cost);
const versionFour=new BodySchema({model:{...model.serialize(),measurementVersion:4}});
assert.equal(versionFour.snapshot().known.length,0);
assert.equal(versionFour.serialize().previousCalibration.measurementVersion,4);
assert.deepEqual(versionFour.serialize().previousCalibration.cost,model.serialize().cost);
const restored = new BodySchema({model: JSON.parse(JSON.stringify(model.serialize()))});
assert.equal(restored.choose(options, p, {energy: .9}).id, choose());
assert.deepEqual(restored.affords('point', p, {energy: .9}).prediction_error,
  model.affords('point', p, {energy: .9}).prediction_error);
// A brief balance excursion stays visible without replacing its duration.
const balance = new BodySchema();
balance.begin('idle', p);
for (let i=0;i<100;i++) balance.observe(.01,state(.1,'standing',i<10 ? -.1 : .5),null);
balance.end();
assert.ok(Math.abs(balance.lastLearning.observed.risk-.1)<1e-10);
assert.equal(balance.lastLearning.observed.peak_risk,1);
console.log(JSON.stringify({passed: true, initial_choice: before,
  after_learning: 'wave', after_changed_costs: choose(),
  first_error: errors[0], final_error: errors.at(-1),
  first_changed_error: changedErrors[0], final_changed_error: changedErrors.at(-1),
  kind: 'Controlled synthetic sensory inputs to the production learner, not a live-body or subjective-experience test.'}, null, 2));

const versionFive=new BodySchema({model:{...model.serialize(),measurementVersion:5}});
assert.equal(versionFive.snapshot().known.length,0);
assert.equal(versionFive.serialize().previousCalibration.measurementVersion,5);
assert.deepEqual(versionFive.serialize().previousCalibration.cost,model.serialize().cost);
