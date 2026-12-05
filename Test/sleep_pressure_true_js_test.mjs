// sleep_pressure_train_pkg (Wren, 27 Oct 2026): node checks for ASTRA_SLEEP_PRESSURE_TRUE (nervous system) and
// ASTRA_DARK_ROOM_FACTS (impulse). Run from the repo root: node Test/sleep_pressure_true_js_test.mjs
// Prints one JSON line of results; Test/test_sleep_pressure_train.py asserts on it.
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  return next(spec, ctx);
}`));
const { NervousSystem } = await import(root + "static/js/astra_nervous_system.mjs");
const { createImpulses, stepImpulses } = await import(root + "static/js/astra_impulse.mjs");

function run(rest, inBed, seconds) {
  const ns = new NervousSystem();
  ns.sleepPressure = 0.6;
  ns.awakeSeconds = 1000;
  ns.inBed = !!inBed;
  ns.setResting(rest);
  for (let i = 0; i < seconds; i++) ns.tick(1.0, null);
  return { S: +ns.sleepPressure.toFixed(4), awake: Math.round(ns.awakeSeconds) };
}
const out = {};
const H = 600;  // ten minutes of 1 s ticks
out.awake = run(null, false, H);
out.thermal_old = run({ reason: "thermal", since: 1 }, false, H);
out.thermal_held = run({ reason: "thermal", since: 1, discharges: false }, false, H);
out.chosen_held = run({ reason: "chosen_rest", since: 1, until: Date.now() / 1000 + 3600, discharges: false }, false, H);
out.env_held = run({ reason: "environment", since: 1, discharges: false }, false, H);
out.bed_drains = run({ reason: "bed", since: 1, discharges: true }, true, H);
out.exhaustion_drains = run({ reason: "exhaustion", since: 1, discharges: true }, false, H);
out.held_but_in_bed = run({ reason: "thermal", since: 1, discharges: false }, true, H);

function quiet(quietRoom, world) {
  const ns = new NervousSystem();
  ns._loadEma = 0.6;   // her own processing load, well over the 0.28 floor
  if (quietRoom !== undefined) ns.quietRoom = quietRoom;
  const st = createImpulses();
  st.levels.quiet = 0.5;
  for (let i = 0; i < 100; i++) stepImpulses(st, ns, 0.05, world);
  return +st.levels.quiet.toFixed(4);
}
out.quiet_no_percept_old = quiet(undefined, undefined);
out.quiet_no_percept_false = quiet(false, undefined);
out.quiet_no_percept_room = quiet(true, undefined);
const w = { things: 4, alone: true, watched: false, nearestSocial: 0, looming: 0 };
out.quiet_percept_old = quiet(undefined, w);
out.quiet_percept_room = quiet(true, w);
console.log(JSON.stringify(out));
