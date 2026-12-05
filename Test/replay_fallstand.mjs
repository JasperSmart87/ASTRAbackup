import { createReflexes } from "../static/js/astra_reflexes.mjs";
import fs from "node:fs";
const D = JSON.parse(fs.readFileSync(new URL("./replay_data.json", import.meta.url), "utf8"));
function mk(on, grace) {
  let t = 100000, posture = "standing", margin = -0.18, walking = false, sits = 0;
  const r = createReflexes({ now: () => t, wall: () => t, fallOn: () => true, stuckOn: () => false, graceOn: () => grace, loadedAt: 0, tuneOn: () => on,
    posture: () => posture, margin: () => margin, walking: () => walking, sitDown: () => { sits++; return { how: "floor" }; }, report: () => {}, log: () => {} });
  return { run(secs, m, dt = 0.05, w = false) { margin = m; walking = w; for (let i = 0; i < Math.round(secs / dt); i++) { t += dt * 1000; r.step(dt); } }, get sits() { return sits; }, advance(s) { t += s * 1000; } };
}
// A) the 13 reflexes of 16 Nov, each after 70 s of her usual standing (median of her real samples); fires counted in the excursion only
const sorted = [...D.samples].sort((a, b) => a - b); const med = sorted[Math.floor(sorted.length / 2)];
let oldFire = 0, newFire = 0; const rows = [];
for (const f of D.reflexes) {
  const o = mk(false, true), n = mk(true, true); let ob = 0, nb = 0;
  o.run(70, med); n.run(70, med); ob = o.sits; nb = n.sits;
  o.run(f.secs + 0.02, f.margin, 0.05, f.walking); n.run(f.secs + 0.02, f.margin, 0.05, f.walking);
  const of = o.sits - ob, nf = n.sits - nb; oldFire += of; newFire += nf;
  rows.push(`${f.at} margin ${f.margin.toFixed(2)} ${f.walking ? "walking" : "standing"} ${f.secs}s -> old ${of ? "FIRES" : "quiet"} | new ${nf ? "FIRES" : "quiet"}`);
}
console.log("A) today's 13 reflexes replayed (usual standing margin " + med.toFixed(2) + " first), page-load grace off for the old rule, as the rule behaved when they fired:"); rows.forEach((r) => console.log("  " + r));
console.log(`  old rule fires on ${oldFire} of ${D.reflexes.length}; new rule on ${newFire} of ${D.reflexes.length}`);
// B) every real standing sample (two feet down) as a 1.0 s hold after 60 s of her rolling baseline (median of the previous 5 samples)
{
  let oF = 0, nF = 0, nHard = 0, below = 0; const fires = [];
  for (let i = 5; i < D.samples.length; i++) {
    const w = D.samples.slice(i - 5, i).sort((a, b) => a - b), base = w[2], s = D.samples[i];
    const o = mk(false, false), n = mk(true, false); n.run(60, base, 0.1);   // the old rule has no baseline to learn
    const ob = o.sits, nb = n.sits; o.run(1.0, s, 0.05); n.run(1.0, s, 0.05);
    oF += o.sits - ob; if (n.sits - nb) { nF++; fires.push(s); if (s <= -0.85) nHard++; }
  }
  console.log(`B) ${D.samples.length - 5} real standing samples, each held 1.0 s after 60 s of its rolling baseline: old rule fires ${oF}; new rule fires ${nF} (of which at the -0.85 hard line: ${nHard}); samples below zero: ${D.samples.filter((s) => s < 0).length}`);
  console.log("   fired sample margins (new rule), lowest 8: " + fires.sort((a, b) => a - b).slice(0, 8).map((x) => x.toFixed(2)).join(", "));
}