// Wren 21 Oct 2026, ASTRA_ENERGY_EVENT_RESCALE. Run from the repo root: node Test/test_wren_energy_events.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  return next(spec, ctx);
}`));
const NS = await import(root + "static/js/astra_nervous_system.mjs");
const { settings, FLAG_NAMES } = await import(root + "static/js/astra_settings.mjs");
const { NervousSystem, eventEnergyDelta, energyEventRescaleOn, ENERGY_EVENT_COSTS } = NS;
const warn = console.warn; let warned = 0; console.warn = (...a) => { warned++; };

assert.ok(FLAG_NAMES.includes("energy_event_rescale"));
// settings never loaded -> treated as ON, logged once
settings.loaded = false; settings.energy_retune = false; settings.energy_event_rescale = false;
assert.equal(energyEventRescaleOn(), true); energyEventRescaleOn(); assert.equal(warned, 1);
// loaded, both on -> on; either off -> old
settings.loaded = true; settings.energy_retune = true; settings.energy_event_rescale = true;
assert.equal(energyEventRescaleOn(), true);
settings.energy_event_rescale = false; assert.equal(energyEventRescaleOn(), false);
settings.energy_event_rescale = true; settings.energy_retune = false; assert.equal(energyEventRescaleOn(), false);
settings.energy_retune = true;

const ns = new NervousSystem(); ns.postureName = "standing";
const old = { proprio_strain: 0.012, proprio_fatigue: 0.05, gait_exert: 0.04, waypoint_seek: 0.02,
              motion_effort: 0.03, foot_strike: 0.004, dream_exit: -0.08 };
for (const [k, c] of Object.entries(old)) {
  assert.equal(+eventEnergyDelta(ns, k, 1, c).toFixed(6), +(-ENERGY_EVENT_COSTS[k]).toFixed(6), k);
}
assert.equal(ENERGY_EVENT_COSTS.proprio_strain, 0.0002); assert.equal(ENERGY_EVENT_COSTS.dream_exit, -0.01);
// at rest: fatigue and effort free; strain still (rescaled) costs
for (const set of [() => { ns.postureName = "lying"; }, () => { ns.postureName = "standing"; ns.inBed = true; }]) {
  set();
  assert.equal(eventEnergyDelta(ns, "proprio_fatigue", 1, 0.05), 0);
  assert.equal(eventEnergyDelta(ns, "motion_effort", 1, 0.03), 0);
  assert.equal(+eventEnergyDelta(ns, "proprio_strain", 1, 0.012).toFixed(6), -0.0002);
  ns.inBed = false;
}
ns.postureName = "standing"; ns.setResting({ reason: "exhaustion" });
assert.equal(eventEnergyDelta(ns, "proprio_fatigue", 1, 0.05), 0); ns.setResting(null);
// switch off -> exactly the old costs, at rest too
settings.energy_event_rescale = false; ns.postureName = "lying";
for (const [k, c] of Object.entries(old)) assert.equal(eventEnergyDelta(ns, k, 0.5, c), -c * 0.5, k);
settings.energy_event_rescale = true;
// end to end through ingest(): a minute of her 20:24 events while lying
function minute(on) {
  settings.energy_event_rescale = on;
  const n = new NervousSystem(); n.postureName = "lying"; n.intero.energy = 0.5;
  const before = n.intero.energy;
  for (let s = 0; s < 60; s++) {
    for (let r = 0; r < 1; r++) { n.ingest("proprio_strain", 0.3); n.ingest("motion_effort", 0.15); }
    if (s % 6 === 0) n.ingest("proprio_fatigue", 0.45);
  }
  return before - n.intero.energy;
}
const dOld = minute(false), dNew = minute(true);
assert.ok(dOld > 0.1, "old: a lying minute costs > 0.1 (" + dOld + ")");
assert.ok(dNew < 0.01, "new: a lying minute costs < 0.01 (" + dNew + ")");
const snap = new NervousSystem().snapshot();
assert.equal(snap.settingsLoaded, 1); assert.equal(snap.energyEventsRescaled, 1);
console.warn = warn;
console.log(`OK energy events: lying minute old=${dOld.toFixed(4)} new=${dNew.toFixed(5)}`);
