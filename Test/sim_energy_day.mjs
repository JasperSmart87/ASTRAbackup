// Batch 20261013-2310-bodyroom, ASTRA_ENERGY_RETUNE: simulate one 24 h day of her nervous system, before and
// after the retune, and print the energy distribution. CPU only, no browser.
// Run from the repo root:  node Test/sim_energy_day.mjs [body_minutes.csv]
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  return next(spec, ctx);
}`));
const { NervousSystem } = await import(root + "static/js/astra_nervous_system.mjs");
const { settings } = await import(root + "static/js/astra_settings.mjs");
const { energyRates } = await import(root + "static/js/astra_nervous_system.mjs");

// A plain day: awake 07:00-23:00, each hour 15 min talking, 10 walking, 15 standing, 10 lying, 10 sitting;
// asleep in bed 23:00-07:00. Times are minutes from 07:00.
function phase(min) {
  if (min >= 16 * 60) return { posture: "lying", spend: 0.0, vest: 0.0, cog: 0.0, asleep: true };
  const m = min % 60;
  if (m < 15) return { posture: "standing", spend: 0.05, vest: 0.02, cog: 0.5 };
  if (m < 25) return { posture: "walking", spend: 0.4, vest: 0.3, cog: 0.1 };
  if (m < 40) return { posture: "standing", spend: 0.05, vest: 0.02, cog: 0.1 };
  if (m < 50) return { posture: "lying", spend: 0.01, vest: 0.0, cog: 0.05 };
  return { posture: "sitting", spend: 0.02, vest: 0.0, cog: 0.2 };
}

function day(retune) {
  settings.energy_retune = retune;
  const ns = new NervousSystem();
  const dt = 0.1, samples = [], byPhase = {}, perMin = Math.round(60 / dt);
  for (let i = 0; i < 86400 / dt; i++) {
    const s = i * dt, min = s / 60, p = phase(min);
    ns.setProprioception({ spend: p.spend, vestibular: p.vest, effort: p.spend, tone: 0.3, unstable: 0 });
    ns.postureName = p.posture;
    ns.inBed = !!p.asleep;
    ns.setResting(p.asleep ? { reason: "night", since: 0 } : null);
    ns.cognitiveLoad = Math.max(ns.cognitiveLoad, p.cog);
    ns.tick(dt, null);
    if (i % perMin === 0) {
      const e = ns.intero.energy;
      samples.push(e);
      const k = p.asleep ? "asleep" : p.posture;
      (byPhase[k] = byPhase[k] || []).push(e);
    }
  }
  return { samples, byPhase };
}

function summary(xs) {
  const v = [...xs].sort((a, b) => a - b), q = (f) => v[Math.min(v.length - 1, Math.floor(f * v.length))];
  const bins = [0, 0, 0, 0, 0];
  for (const x of v) bins[Math.min(4, Math.floor(x * 5))]++;
  return { n: v.length, min: +v[0].toFixed(3), p10: +q(0.1).toFixed(3), median: +q(0.5).toFixed(3),
           p90: +q(0.9).toFixed(3), max: +v[v.length - 1].toFixed(3),
           share_below_0_1: +(v.filter((x) => x < 0.1).length / v.length).toFixed(2),
           fifths: bins.map((b) => +(b / v.length).toFixed(2)) };
}

// A replay of her own logged minutes (body_log export: sympathetic, parasympathetic, vestibular, effortEma,
// posture, sleepPressure; one row per logged minute), integrated second by second under both budgets.
// The old budget is the expression from astra_nervous_system.mjs before this batch, kept here for the comparison.
import { readFileSync, existsSync } from "node:fs";
function replay(csvPath) {
  const [head, ...lines] = readFileSync(csvPath, "utf-8").trim().split(/\r?\n/);
  const cols = head.split(",");
  const rows = lines.map((l) => Object.fromEntries(l.split(",").map((v, i) => [cols[i], v])));
  const res = {};
  for (const name of ["before", "after"]) {
    let e = 0.75; const xs = [];
    for (const r of rows) {
      const ns = { sympathetic: +r.sympathetic, parasympathetic: +r.parasympathetic, cognitiveLoad: 0.2,
                   proprio: { spend: +r.effortEma }, postureName: r.posture, resting: null, inBed: false };
      const io = { vestibular: +r.vestibular };
      const ceiling = Math.min(1, Math.max(0, 1 - 0.55 * (+r.sleepPressure || 0)));
      for (let t = 0; t < 60; t++) {
        let net;
        if (name === "before") {
          const spend = ns.sympathetic * 0.04 + ns.cognitiveLoad * 0.03 + io.vestibular * 0.02 + ns.proprio.spend * 0.055;
          const rest = ns.parasympathetic * 0.05 + (1 - ns.sympathetic) * 0.02;
          net = rest - spend;
        } else { const k = energyRates(ns, io); net = k.rest - k.spend; }
        e = Math.min(ceiling, Math.max(0, e + net));
      }
      xs.push(e);
    }
    res[name] = summary(xs);
  }
  return { minutes: rows.length, ...res };
}

const out = {};
for (const [name, on] of [["before", false], ["after", true]]) {
  const r = day(on);
  out[name] = { all: summary(r.samples),
    mean_by_phase: Object.fromEntries(Object.entries(r.byPhase).map(([k, xs]) => [k, +(xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(3)])) };
}
const csv = process.argv[2];
if (csv && existsSync(csv)) out.replay_of_logged_minutes = replay(csv);
console.log(JSON.stringify(out, null, 1));
settings.energy_retune = false;
