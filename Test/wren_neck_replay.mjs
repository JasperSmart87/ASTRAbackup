// Wren 21 Oct 2026, ASTRA_NECK_SUPPORT_REST replay. node Test/wren_neck_replay.mjs <body_log.jsonl> [HH:MM] [HH:MM]  (times BST)
// Replays the neck's fatigue integrator over logged minute samples (hold_neck, neckTwist strain; unlogged strain = 0),
// at 60 Hz, old (rest 0) vs new (rest 1 = reclined on floor/bed), with the proprio_fatigue gate (min .35, hold 6 s, rise .15).
import fs from "node:fs";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`export async function resolve(s,c,n){ if(s.startsWith("/static/js/")) return n(${JSON.stringify(root)}+s.slice(1),c); return n(s,c); }`));
const { stepJointFatigue, feltFatigue } = await import(root + "static/js/astra_proprioception.mjs");
const [file, from = "20:02", to = "20:48"] = process.argv.slice(2);
const bst = (ts) => new Date((ts + 3600) * 1000).toISOString().slice(11, 16);
const rows = fs.readFileSync(file, "utf8").split(/\r?\n/).filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } })
  .filter(r => r && r.ts && bst(r.ts) >= from && bst(r.ts) <= to);
function sim(rest, relief) {
  let f = 0, t = 0, last = null, lastV = 0, n = 0, peak = 0, sum = 0, steps = 0;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i], dur = i + 1 < rows.length ? Math.min(120, rows[i + 1].ts - r.ts) : 60;
    const hl = (r.hold_neck || 0) * relief, st = r.joint_neckTwist_strain || 0;
    for (let s = 0; s < dur * 60; s++) {
      t += 1 / 60; f = stepJointFatigue(f, hl, st, 0.33, 1 / 60, rest);
      const v = feltFatigue(f, rest); peak = Math.max(peak, f); sum += f; steps++;
      if (v >= 0.35 && (last == null || t - last >= 6 || (Math.abs(v - lastV) >= 0.15 && t - last >= 1.5))) { n++; last = t; lastV = v; }
    }
  }
  return { events: n, peak: +peak.toFixed(3), mean: +(sum / steps).toFixed(3) };
}
const logged = rows.reduce((a, r) => a + ((r.eventCounts || {}).proprio_fatigue || 0), 0);
const lying = rows.filter(r => r.posture === "lying").length;
console.log(`${rows.length} rows ${from}-${to} BST (${lying} lying); logged proprio_fatigue (all joints, as recorded): ${logged}`);
console.log("lying, old  (strain charged in full):", JSON.stringify(sim(0, 0.08)));
console.log("lying, new  (head supported, rest 1):", JSON.stringify(sim(1, 0.08)));
console.log("sitting/standing same neck, unsupported (rest 0, no relief):", JSON.stringify(sim(0, 1)));
