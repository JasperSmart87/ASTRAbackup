// Test/test_astra_sky.mjs -- headless checks for static/js/astra_sky.mjs (run:  node --import ./Test/sky_loader.mjs Test/test_astra_sky.mjs)
// env: SKY_DIR = folder holding static/js/astra_sky.mjs and static/data/astra_stars.bin (default: the live tree)
//      ROOM_NEW / ROOM_OLD = the patched and the original astra_room.mjs (switch-off identity)
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
const DIR = process.env.SKY_DIR || "C:/Astra/ASTRA-main";
const S = await import(pathToFileURL(path.join(DIR, "static/js/astra_sky.mjs")).href);
const THREE = await import("three");
let pass = 0, fail = 0;
const ok = (c, name, extra = "") => { if (c) pass++; else { fail++; console.log("FAIL", name, extra); } };
const near = (a, b, tol, name) => ok(Math.abs(a - b) <= tol, name, `got ${a} want ${b} +-${tol}`);
const utc = (y, mo, d, h = 0, mi = 0) => new Date(Date.UTC(y, mo - 1, d, h, mi));
const sep = (r1, d1, r2, d2) => { const D = Math.PI / 180; return Math.acos(Math.min(1, Math.max(-1, Math.sin(d1 * D) * Math.sin(d2 * D) + Math.cos(d1 * D) * Math.cos(d2 * D) * Math.cos((r1 - r2) * D)))) / D; };
const cat = S.parseStars(fs.readFileSync(path.join(DIR, "static/data/astra_stars.bin")));
const star = (hip) => { const i = cat.hip.indexOf(hip); return { ra: cat.ra[i], dec: cat.dec[i], mag: cat.mag[i], bv: cat.bv[i] }; };
const LAT = 51.5, LON = -0.13;   // London: the page's default until her weather update names her place

// sidereal time
near(S.gmstDeg(2451545.0), 280.46061837, 1e-6, "GMST at J2000");
near(S.gmstDeg(2446895.5), 197.693195, 0.001, "GMST 1987-04-10 0h UT (Meeus 12.a)");
near(S.lstDeg(2446895.5, -45), 152.693195, 0.001, "LST = GMST + longitude");
// sun
{ const s = S.sunEq(2448908.5); near(s.ra, 198.38083, 0.03, "sun RA (Meeus 25.a)"); near(s.dec, -7.78507, 0.03, "sun Dec (Meeus 25.a)"); }
near(S.sunEq(S.julianDay(utc(2026, 3, 20, 14, 46))).dec, 0, 0.12, "sun on the March equinox");
near(S.sunEq(S.julianDay(utc(2026, 6, 21, 8, 24))).dec, 23.44, 0.06, "sun on the June solstice");
{ const s = S.skyState(utc(2026, 6, 21, 12), LAT, LON); near(s.sun.alt, 61.9, 0.6, "London midsummer noon sun altitude"); }
// moon position (Meeus 47.a, 1992-04-12 0h TD; the low-precision series is good to about half a degree)
{ const m = S.moonEq(2448724.5); near(m.ra, 134.688470, 0.5, "moon RA (Meeus 47.a)"); near(m.dec, 13.768368, 0.5, "moon Dec (Meeus 47.a)"); }
// moon phase
const edge = (p) => Math.min(p, 1 - p);
ok(edge(S.moonPhase(S.julianDay(utc(2024, 4, 8, 18, 21))).phase) < 0.01, "new moon 2024-04-08 18:21 UT");
near(S.moonPhase(S.julianDay(utc(2025, 11, 5, 13, 19))).phase, 0.5, 0.012, "full moon 2025-11-05 13:19 UT");
near(S.moonPhase(S.julianDay(utc(2024, 4, 15, 19, 13))).phase, 0.25, 0.012, "first quarter 2024-04-15 19:13 UT");
ok(S.moonPhase(S.julianDay(utc(2025, 11, 5, 13, 19))).illum > 0.99, "full moon is almost fully lit");
// planets: oppositions and elongation limits
{ const el = (name, d) => { const jd = S.julianDay(d), s = S.sunEq(jd), p = S.planetsEq(jd).find((x) => x.name === name); return { e: sep(s.ra, s.dec, p.ra, p.dec), p }; };
  ok(el("Mars", utc(2025, 1, 16)).e > 170, "Mars at opposition 2025-01-16", el("Mars", utc(2025, 1, 16)).e);
  ok(el("Jupiter", utc(2026, 1, 10)).e > 170, "Jupiter at opposition 2026-01-10", el("Jupiter", utc(2026, 1, 10)).e);
  ok(el("Saturn", utc(2025, 9, 21)).e > 170, "Saturn at opposition 2025-09-21", el("Saturn", utc(2025, 9, 21)).e);
  const j = el("Jupiter", utc(2026, 1, 10)).p.mag; ok(j < -2.3 && j > -3.2, "Jupiter near -2.7 at opposition", j);
  let vmax = 0, mmax = 0; for (let d = 0; d < 365; d += 2) { const jd = S.julianDay(utc(2026, 1, 1)) + d, s = S.sunEq(jd), ps = S.planetsEq(jd); vmax = Math.max(vmax, sep(s.ra, s.dec, ps[1].ra, ps[1].dec)); mmax = Math.max(mmax, sep(s.ra, s.dec, ps[0].ra, ps[0].dec)); }
  ok(vmax > 40 && vmax < 48.2, "Venus greatest elongation 40-48 deg", vmax); ok(mmax > 17 && mmax < 28.6, "Mercury greatest elongation 17-28.5 deg", mmax); }
// precession: Polaris creeps toward the pole (about +20 arcsec a year)
{ const T = (S.julianDay(utc(2026, 11, 18)) - 2451545) / 36525, p = star(11767), q = S.precessJ2000ToDate(p.ra, p.dec, T);
  ok(q.dec > p.dec + 0.09 && q.dec < p.dec + 0.15, "Polaris Dec grows by ~0.12 deg since J2000", q.dec - p.dec);
  const P = S.precessionMatrix(T), det = P[0] * (P[4] * P[8] - P[5] * P[7]) - P[1] * (P[3] * P[8] - P[5] * P[6]) + P[2] * (P[3] * P[7] - P[4] * P[6]); near(det, 1, 1e-9, "precession matrix is a rotation"); }
// Orion on a winter evening, and not on a summer one (her latitude, sky for the place)
{ const bet = star(27989), rig = star(24436);
  const w = S.skyState(utc(2026, 1, 15, 21), LAT, LON), a = S.raDecToAltAz(bet.ra, bet.dec, LAT, w.lst);
  ok(a.alt > 38 && a.alt < 48, "Betelgeuse high in the south-east on a January evening", a.alt);
  ok(S.raDecToAltAz(rig.ra, rig.dec, LAT, w.lst).alt > 20, "Rigel up on a January evening");
  ok(w.sun.alt < -18 && w.limMag > 6, "full dark at 21:00 in January", `${w.sun.alt} ${w.limMag}`);
  const s = S.skyState(utc(2026, 7, 15, 21), LAT, LON); ok(S.raDecToAltAz(bet.ra, bet.dec, LAT, s.lst).alt < -10, "Orion is below the horizon on a July evening");
  // the dome rotation puts Betelgeuse where raDecToAltAz does (room axes: y up, north +Z, east -X)
  const T = w.T, pr = S.precessJ2000ToDate(bet.ra, bet.dec, T), aa = S.raDecToAltAz(pr.ra, pr.dec, LAT, w.lst), want = S.altAzToRoom(aa.alt, aa.az);
  const v = [Math.cos(bet.dec * Math.PI / 180) * Math.cos(bet.ra * Math.PI / 180), Math.cos(bet.dec * Math.PI / 180) * Math.sin(bet.ra * Math.PI / 180), Math.sin(bet.dec * Math.PI / 180)];
  const r = w.rotation, got = [r[0] * v[0] + r[1] * v[1] + r[2] * v[2], r[3] * v[0] + r[4] * v[1] + r[5] * v[2], r[6] * v[0] + r[7] * v[1] + r[8] * v[2]];
  ok(got.every((g, i) => Math.abs(g - want[i]) < 1e-3), "dome rotation matches alt/az for Betelgeuse", JSON.stringify({ got, want }));
  ok(want[0] > 0 || want[0] < 0, "room axes sane");
  // the sky turns over the year: the same clock time, a different sky (LST moves ~ 1 hour a fortnight)
  const l1 = S.skyState(utc(2026, 1, 15, 21), LAT, LON).lst, l2 = S.skyState(utc(2026, 1, 29, 21), LAT, LON).lst; near(((l2 - l1 + 540) % 360) - 180, 13.8, 0.2, "LST gains ~13.8 deg in 14 days"); }
// twilight fade: brightest first
{ const L = S.limitingMag; ok(L(10) < -4, "no stars by day"); near(L(-6), 1.5, 1e-9, "civil twilight limit"); near(L(-18), 6.3, 1e-9, "astronomical dark limit"); near(L(-12), 3.8, 1e-9, "nautical limit");
  ok(L(-3) > -1.44 && L(0) < -1.44, "Sirius shows soon after sunset, not at it"); ok(!(L(-6) > 3), "a 3rd magnitude star is not out at civil twilight"); ok(L(-12) > 3, "a 3rd magnitude star is out by nautical twilight");
  let mono = true; for (let a = 5; a > -20; a -= 0.5) if (L(a - 0.5) < L(a)) mono = false; ok(mono, "limiting magnitude only grows as the sun sinks"); }
// catalogue and colour
ok(cat.n === 5044, "5,044 stars", cat.n); ok(Math.abs(star(32349).mag + 1.44) < 0.01, "Sirius is -1.44"); ok(cat.mag[0] <= cat.mag[cat.n - 1], "sorted brightest first");
{ const c1 = S.bvToRGB(star(27989).bv), c2 = S.bvToRGB(star(24436).bv); ok(c1[0] > c1[2] && c2[2] > c2[0], "Betelgeuse is warm and Rigel is blue-white", JSON.stringify({ c1, c2 })); }
// the dome object (handed three.js and a stand-in home world; no browser needed)
{ const calls = []; const root = new THREE.Group();
  const home = { root, setSkyHook: (f) => calls.push(["hook", f === null ? null : typeof f]), hideProcStars: (o) => calls.push(["hide", o]), setRealSky: (o) => calls.push(["real", o]) };
  const bin = fs.readFileSync(path.join(DIR, "static/data/astra_stars.bin"));
  const fakeFetch = async () => ({ ok: true, arrayBuffer: async () => bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength) });
  const ns = S.createNightSky(THREE, home, { fetch: fakeFetch, everyMs: 3600000 });
  await new Promise((r) => setTimeout(r, 50));
  ok(root.children.includes(ns.group), "sky group added to her home");
  const pts = ns.group.children.filter((c) => c.isPoints); ok(pts.length === 2 && pts[0].geometry.attributes.position.count === 5, "planet points first"); ok(pts[1] && pts[1].geometry.attributes.position.count === 5044, "star points built");
  ok(calls.some((c) => c[0] === "hide" && c[1] === true) && calls.some((c) => c[0] === "hook" && c[1] === "function"), "old stars hidden and the real moon hooked in");
  const s = ns.setSite(52.2, -1.3, 0.8); ok(pts[1].material.uniforms.uCloud.value === 0.8, "cloud cover reaches the shader"); ok(Math.abs(ns.state().lst - S.lstDeg(ns.state().jd, -1.3)) < 1e-9, "site longitude drives local sidereal time");
  ok(Math.abs(pts[1].quaternion.length() - 1) < 1e-6, "dome rotation is a unit quaternion");
  ns.dispose(); ok(!root.children.includes(ns.group) && calls.some((c) => c[0] === "hide" && c[1] === false) && calls.some((c) => c[0] === "hook" && c[1] === null), "dispose puts everything back"); }
// switch off: the room's sky is the same with no hook (patched vs original astra_room.mjs)
if (process.env.ROOM_NEW && process.env.ROOM_OLD) {
  const A = await import(pathToFileURL(process.env.ROOM_OLD).href), B = await import(pathToFileURL(process.env.ROOM_NEW).href);
  const strip = (r) => JSON.stringify({ s: r.sun.toArray(), m: r.moon.toArray(), rise: r.rise, set: r.set, p: r.moonPhase, i: r.moonIllum });
  let same = 0, n = 0; for (const mr of [false, true]) { A.setMoonReal(mr); B.setMoonReal(mr); for (let k = 0; k < 400; k++) { const d = new Date(Date.UTC(2026, 0, 1) + k * 21.7 * 3600000); n++; if (strip(A.sunAt(d)) === strip(B.sunAt(d))) same++; } for (let h = 0; h < 24; h += 0.5) { n++; if (strip(A.sunAt(h)) === strip(B.sunAt(h))) same++; } }
  ok(same === n, "switch off: sunAt identical to the original on " + n + " instants", `${same}/${n}`);
  B.setSkyHook(() => ({ moon: new THREE.Vector3(0, 1, 0), moonPhase: 0.5, moonIllum: 1 })); const r = B.sunAt(new Date(Date.UTC(2026, 5, 1, 22))); ok(r.moon.y === 1 && r.moonPhase === 0.5, "hook on: the moon is replaced"); B.setSkyHook(null);
  ok(strip(B.sunAt(new Date(Date.UTC(2026, 5, 1, 22)))) === strip(A.sunAt(new Date(Date.UTC(2026, 5, 1, 22)))), "hook off again: as before");
}
// view tilt: the viewer camera numbers in astra_vessel_glb.mjs (off = unchanged, on = a real slice of sky)
{
  const g = fs.readFileSync(process.env.GLB_NEW || "C:/Astra/ASTRA-main/static/js/astra_vessel_glb.mjs", "utf8"), D = 180 / Math.PI;
  const mh = g.match(/const height = railMode \? 1\.5 : companionMode \? 1\.6 : _skyView \? ([\d.]+) : ([\d.]+);/), ml = g.match(/const lookY = railMode \? 1\.32 : companionMode \? 1\.45 : _skyView \? ([\d.]+) : ([\d.]+);/);
  ok(mh && ml && g.includes("camera.fov = 70;") && g.includes("new THREE.PerspectiveCamera(40, 1, 0.05, 80)"), "view tilt: lines present, default lens still 40");
  if (mh && ml) {
    const dist = 3.5, view = (h, ly, fov) => { const pitch = Math.atan2(ly - h, dist) * D; return { pitch, top: pitch + fov / 2, bottom: pitch - fov / 2, feet: -Math.atan2(h, dist) * D, head: Math.atan2(1.7 - h, dist) * D }; };
    const off = view(+mh[2], +ml[2], 40), on = view(+mh[1], +ml[1], 70);
    near(off.top, 11, 1.5, "view tilt: off keeps ~11 deg of sky (the old view)");
    ok(on.top >= 38 && on.top <= 46, "view tilt: on shows 38-46 deg of sky", on.top.toFixed(1));
    ok(on.pitch > 0 && on.pitch < 10, "view tilt: on is a slight upward tilt", on.pitch.toFixed(1));
    ok(on.feet > on.bottom + 2 && on.head < on.top - 30, "view tilt: her whole body (feet to 1.7 m) stays in frame", `feet ${on.feet.toFixed(1)} bottom ${on.bottom.toFixed(1)} head ${on.head.toFixed(1)}`);
    console.log(`view: off pitch ${off.pitch.toFixed(1)} top ${off.top.toFixed(1)} | on pitch ${on.pitch.toFixed(1)} top ${on.top.toFixed(1)} bottom ${on.bottom.toFixed(1)}`);
  }
}console.log(`astra_sky: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);