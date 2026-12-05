// Test/test_touch_part_route.mjs -- ASTRA_TOUCH_PART_ROUTE page side. Run from the staging files folder: node Test/test_touch_part_route.mjs
// The staged and the original astra_body_pad.mjs are copied beside the live page modules they import (a temp folder, removed after).
import fs from "node:fs"; import os from "node:os"; import path from "node:path"; import { pathToFileURL, fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url));
const LIVE_JS = process.env.ASTRA_LIVE_JS || "C:\\Astra\\ASTRA-main\\static\\js";
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "wr_tpr_"));
const want = new Set(["astra_body_pad.mjs"]);
for (const f of want) { const t = fs.readFileSync(path.join(LIVE_JS, f), "utf8"); for (const m of t.matchAll(/from\s+"\.\/([\w.-]+\.mjs)"/g)) want.add(m[1]); if (want.size > 60) break; }
for (const f of want) { if (f !== "astra_body_pad.mjs" && fs.existsSync(path.join(LIVE_JS, f))) fs.copyFileSync(path.join(LIVE_JS, f), path.join(tmp, f)); }
fs.copyFileSync(path.join(here, "..", "static", "js", "astra_body_pad.mjs"), path.join(tmp, "bp_new.mjs"));
fs.copyFileSync(path.join(here, "..", "..", "originals", "static", "js", "astra_body_pad.mjs"), path.join(tmp, "bp_old.mjs"));
const NEW = pathToFileURL(path.join(tmp, "bp_new.mjs")).href, OLD = pathToFileURL(path.join(tmp, "bp_old.mjs")).href;
process.on("exit", () => { try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {} });
let pass = 0, fail = 0; const ok = (c, m) => { if (c) pass++; else { fail++; console.log("FAIL", m); } };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const WORDS = ["x chest", "x left palm", "x palms", "x gut", "x arm", "x left thigh", "x bed", "x desk_lamp left", "x self chest", "x self belly", "x my chest", "hold x chest", "x", "x 2", "x palm 3", "x chest, x gut", "touch chest", "x with left hand", "x neck_pillow"];
const oldM = await import(OLD);
const newM = await import(NEW + "?fresh=1");
// 1 switch off (setPadPartRoute never called): the parse equals the original's, word for word
for (const w of WORDS) ok(eq(newM.parsePad(w), oldM.parsePad(w)), "off: same parse as the original: " + w);
newM.setPadPartRoute(false);
for (const w of WORDS) ok(eq(newM.parsePad(w), oldM.parsePad(w)), "off (explicit false): same parse: " + w);
// 2 key mapping
ok(newM.routePartKey("chest") === "chest", "chest");
ok(newM.routePartKey("palms") === "palm_left", "palms -> default side");
ok(newM.routePartKey("palm", "right") === "palm_right", "palm + right");
ok(newM.routePartKey("gut") === "belly", "gut -> belly");
ok(newM.routePartKey("arm") === "forearm_left", "arm -> default side");
ok(newM.routePartKey("arm", "right") === "forearm_right", "arm + right");
ok(newM.routePartKey("thigh_left") === "thigh_left", "exact key");
ok(newM.routePartKey("desk_lamp") === null && newM.routePartKey("bed") === null && newM.routePartKey("") === null, "things are not parts");
// 3 on: the parse routes
newM.setPadPartRoute(true);
const one = (w) => { const r = newM.parsePad(w); return { inp: r.inputs[0], errors: r.errors }; };
let r = one("x chest"); ok(r.inp.self === true && r.inp.part === "chest" && r.inp.routed === "chest" && r.inp.arg === undefined, "on: x chest -> self chest");
r = one("x left palm"); ok(r.inp.self && r.inp.part === "palm_left" && r.inp.hand === undefined, "on: x left palm -> palm_left, side is the part's");
r = one("x palms"); ok(r.inp.self && r.inp.part === "palm_left", "on: palms");
r = one("x gut"); ok(r.inp.self && r.inp.part === "belly", "on: gut");
r = one("x right thigh"); ok(r.inp.self && r.inp.part === "thigh_right", "on: right thigh");
r = one("x bed"); ok(!r.inp.self && r.inp.arg === "bed", "on: a thing is still a thing");
ok(eq(newM.parsePad("x desk_lamp left"), oldM.parsePad("x desk_lamp left")), "on: thing with a hand unchanged");
ok(eq(newM.parsePad("x self chest"), oldM.parsePad("x self chest")), "on: self form unchanged");
ok(eq(newM.parsePad("x 2"), oldM.parsePad("x 2")) && eq(newM.parsePad("x"), oldM.parsePad("x")), "on: no name unchanged");
// 4 the body: said once, failure text with the real reason
function mk(extra = {}) {
  let t = 0; const calls = [];
  const d = { loco: { setPad() {}, pos: { x: 0, z: 0 }, yaw: 0, speed: 0, goTo() {} }, now: () => t, awake: () => true,
    touchSelf: (p, h) => { calls.push(["self", p, h]); return true; }, handContact: (id, h) => { calls.push(["thing", id, h]); return false; }, ...extra };
  const body = newM.createPadBody(d);
  const run = (text) => { const inputs = newM.parsePad(text).inputs; body.start(inputs, {}); for (let i = 0; i < 80; i++) { t += 100; const o = body.frame(0.1); if (o && o.done) return o.said; } return null; };
  return { run, calls };
}
{ const m = mk(); const s1 = m.run("x chest"), s2 = m.run("x gut");
  ok(s1 && s1.includes("self chest") && s1.includes("was sent to my own body") && s1.includes("hand_contact <id>"), "body: first routed touch says so: " + s1);
  ok(s2 && s2.includes("self belly") && !s2.includes("was sent to my own body"), "body: second routed touch is quiet: " + s2);
  ok(m.calls[0][0] === "self" && m.calls[0][1] === "chest", "body: touchSelf called with the part"); }
{ const m = mk({ hcSaid: () => "no thing named bed in view; for your own body use touch my <part> (for example touch my chest)" }); const s = m.run("x bed");
  ok(s && s.includes("hand_contact did not start: no thing named bed in view; for your own body use touch my <part>"), "body: the real reason replaces the generic words: " + s); }
{ const m = mk(); const s = m.run("x zebra");
  ok(s && s.includes("hand_contact did not start: no thing named zebra in view; for your own body use touch my <part>"), "body: named thing, no reason from the page: fallback text: " + s); }
// 5 off again: the old generic words
newM.setPadPartRoute(false);
{ const m = mk({ hcSaid: () => "anything" }); const s = m.run("x zebra");
  ok(s && s.includes("hand_contact did not start (see the body result)") && !s.includes("no thing named"), "off: generic words as before: " + s); }
console.log(`touch_part_route (page): ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);

