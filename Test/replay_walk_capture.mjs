import { register } from "node:module"; import { pathToFileURL } from "node:url"; import { readFileSync } from "node:fs";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`export async function resolve(s,c,n){ if(s.startsWith("/static/js/")) return n(${JSON.stringify(root)}+s.slice(1),c); if(s==="three") return n(${JSON.stringify(root)}+"static/js/vendor/three.module.min.js",c); return n(s,c);}`));
const { walkCaptureMargin } = await import(root + "static/js/astra_proprioception.mjs");
const D = JSON.parse(readFileSync(new URL("./replay_walk_data.json", import.meta.url), "utf8"));
const W0 = 3.2;
// Stance as the log reports it: one foot down (cc 1) or two feet 0.2 m apart, ankle + toe each, facing +z; CoM 5 cm ahead of the ankle line.
const stance = (cc) => cc === 1 ? new Float64Array([0.1, 0, 0.1, 0.14]) : new Float64Array([0.1, 0, 0.1, 0.14, -0.1, 0, -0.1, 0.14]);
const mk = (v, cc) => { const pts = stance(cc), n = cc === 1 ? 2 : 4; return walkCaptureMargin(0.0, 0.05 + v / W0, 0, v, 0, 1, pts, n); };
let oldLow = 0, newLow = 0, oldExact = 0; const rows = [];
for (const s of D.walk) { const v = s.speed || 0; const nm = mk(v, s.cc === 1 ? 1 : 2); if (s.old <= -0.85) oldLow++; if (s.old <= -0.999) oldExact++; if (nm <= -0.85) newLow++; rows.push(`  speed ${v.toFixed(2)} m/s, ${s.cc === 1 ? "one foot" : "two feet"}: old ${s.old.toFixed(2)} -> new ${nm.toFixed(2)}`); }
console.log(`A) ${D.walk.length} logged walking samples (forward travel, centred; lateral drift not in the log):`);
rows.forEach((r) => console.log(r));
console.log(`   at or below -0.85: old ${oldLow} (exactly -1.00: ${oldExact}); new ${newLow}`);
console.log(`B) the ${D.reflexes.length} walking reflexes fired today (margin -1.00 each, at ${D.reflexes.map((r) => r.at.slice(11, 19)).join(", ")} GMT):`);
const near = (st) => D.reflexes.some((r) => Math.abs(Date.parse(r.at) - Date.parse(st.at)) < 12000);
D.stops.filter(near).forEach((st) => { const nm = mk(st.speed, 2); console.log(`   safety stop at ${st.at.slice(11, 19)} at ${st.speed} m/s -> new margin ${nm.toFixed(2)} (${nm <= -0.85 ? "WOULD STILL FIRE" : "quiet"})`); });
// C) real walking falls still caught
const pts = stance(2);
const cases = [["sideways shove 0.9 m/s while walking 1.1", walkCaptureMargin(0.28, 0.05 + 1.1 / W0, 0.9, 1.1, 0, 1, pts, 4)],
  ["sideways shove 0.7 m/s from standing", walkCaptureMargin(0.22, 0.05, 0.7, 0, 0, 1, pts, 4)],
  ["backwards 1.0 m/s", walkCaptureMargin(0, 0.05 - 1.0 / W0, 0, -1.0, 0, 1, pts, 4)],
  ["forward 3.8 m/s (past her range)", walkCaptureMargin(0, 0.05 + 3.8 / W0, 0, 3.8, 0, 1, pts, 4)],
  ["forward 3.0 m/s (her fastest run)", walkCaptureMargin(0, 0.05 + 3.0 / W0, 0, 3.0, 0, 1, pts, 4)],
  ["forward 2.3 m/s trip (a shove while walking)", walkCaptureMargin(0, 0.05 + 2.3 / W0, 0, 2.3, 0, 1, pts, 4)]];
console.log("C) synthetic falls:"); cases.forEach(([k, m]) => console.log(`   ${k}: ${m.toFixed(2)} ${m <= -0.85 ? "FIRES" : "quiet"}`));
