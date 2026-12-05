/* test_face_express_lead.mjs -- ASTRA_FACE_EXPRESS_LEAD (Wren, 17 Nov 2026).
 * Run from the repo root:  node Test/test_face_express_lead.mjs
 * Proves, on the real modules: setMood's hook (copyEmotion) keeps express and emotion (her base numbers stay) and names an idle only while an
 * emotion leads; _updateExpression in astra_face.mjs makes the emotion's pose REPLACE the valence smile (not max-blend
 * over it), moves fast in and out, and with the switch off is the old face; and astra_vessel_glb.mjs is wired to it. */
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { readFileSync } from "node:fs";
const root = pathToFileURL(process.cwd() + "/").href;
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith("/static/js/")) return next(${JSON.stringify(root)} + spec.slice(1), ctx);
  if (spec === "three") return next(${JSON.stringify(root)} + "static/js/vendor/three.module.min.js", ctx);
  return next(spec, ctx);
}
export async function load(url, ctx, next) {
  if (url.endsWith("three.module.min.js")) {
    const { readFile } = await import("node:fs/promises");
    return { format: "module", shortCircuit: true, source: await readFile(new URL(url)) };
  }
  return next(url, ctx);
}`));
console.warn = () => {};
const text = (p) => readFileSync(new URL(p, root), "utf8");
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; console.log("ok   " + m); };

const L = await import(root + "static/js/astra_express_lead.mjs");
const S = await import(root + "static/js/astra_settings.mjs?v=eh2");
const settings = S.settings;
const ANGER = { smile: 0, frown: 0.22, browInner: 0, browUp: 0, browDown: 0.55, wide: 0, squint: 0.12, press: 0.28, browAngry: 0.55, eyeAngry: 0.4, mouthAngry: 0.28 };
const JOY = { smile: 0.3, frown: 0, browInner: 0, browUp: 0, browDown: 0, wide: 0, squint: 0.12, press: 0 };
const NEUTRAL = { smile: 0, frown: 0, browInner: 0, browUp: 0, browDown: 0, wide: 0, squint: 0, press: 0 };

// ---- setMood hook: the page's moodState keeps what /state sends ----------------------------------------------
{
  const st = { valence: 0.6, arousal: 0.3, curiosity: 0.4, emotion: "", express: null, idle: null };
  const m = { valence: 0.6, emotion: "anger", express: ANGER, idle: "tense" };
  ok(L.copyEmotion(st, m, false) === false && st.express === null && st.emotion === "", "switch off: setMood keeps nothing (the old page)");
  ok(L.copyEmotion(st, m, true) === true && st.express === ANGER && st.emotion === "anger" && st.valence === 0.6, "setMood keeps express and emotion and leaves her base numbers alone");
  ok(st.idle === "tense", "a leading emotion names her idle");
  ok(L.copyEmotion(st, { valence: 0.1 }, true) === false && st.express === ANGER, "a partial update with no emotion fields leaves them alone");
  L.copyEmotion(st, { emotion: "neutral", express: NEUTRAL, idle: "even" }, true);
  ok(st.emotion === "neutral" && st.idle === null, "neutral: no emotion idle, so idle follows the base mood (Astra 20:40)");
  ok(L.copyEmotion(st, st, true) === true && st.emotion === "neutral", "setMood(moodState) on itself is stable");
  ok(L.expressLeads({ emotion: "anger", express: ANGER }) && !L.expressLeads({ emotion: "neutral", express: NEUTRAL }), "anger leads, neutral does not");
  ok(!L.expressLeads({ emotion: "anger", express: ANGER }, false), "off: nothing leads");
  ok(L.expressLeads({ express: JOY }) && !L.expressLeads({ express: NEUTRAL }), "no name: a non-empty pose still leads, a zero pose does not");
ok(!L.expressLeads({ emotion: "joy", express: JOY }) && L.expressLeads({ emotion: "amusement", express: JOY }), "joy does not lead (Astra 21:03), other named emotions do");
  const pk = L.leadPack({ valence: 0.6, arousal: 0.3, tone: "warm", cog: "idle" }, { emotion: "anger", express: ANGER, idle: "tense" }, true);
  ok(pk.valence === 0.6 && pk.arousal === 0.3 && pk.tone === "warm" && pk.emotion === "anger" && pk.idle === "tense", "pack keeps her CURRENT valence/arousal/tone (Astra 20:51) and only carries the emotion's name and idle");
  const base = { valence: 0.6, arousal: 0.3, tone: "warm" };
  ok(L.leadPack(base, { emotion: "neutral", express: NEUTRAL }, true) === base && base.valence === 0.6, "neutral or off: the pack is the base mood untouched");
}

// ---- the real face: _updateExpression -------------------------------------------------------------------------
const THREE = await import(root + "static/js/vendor/three.module.min.js");
let source = text("static/js/astra_face.mjs");
const stub = (re, rep) => { assert.ok(re.test(source), "import pattern still present: " + re); source = source.replace(re, rep); };
stub(/import \{\s*setupRuntimeMaterialBinds,\s*applyMaterialBindWeights,\s*\} from "\/static\/js\/astra_material_binds\.mjs";/, "const setupRuntimeMaterialBinds = () => ({ok:false}); const applyMaterialBindWeights = () => {};");
stub(/import \{\s*buildPhonemeSpeechPlan,\s*loadDict,\s*dictReady,\s*\} from "\/static\/js\/astra_phonemes\.mjs";/, "const loadDict = () => {}; const dictReady = () => false; const buildPhonemeSpeechPlan = () => {throw new Error(\"unused\");};");
const { mkdtemp, writeFile, rm } = await import("node:fs/promises");
const { tmpdir } = await import("node:os");
const { join } = await import("node:path");
const dir = await mkdtemp(join(tmpdir(), "wr-face-lead-"));
await writeFile(join(dir, "face.mjs"), source);
const { AstraFace } = await import(pathToFileURL(join(dir, "face.mjs")).href);
function newFace() {
  const g = new THREE.Group();
  const mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial());
  const names = ["Fcl_MTH_Joy", "Fcl_MTH_Sorrow", "Fcl_BRW_Angry", "Fcl_EYE_Close_L", "Fcl_EYE_Close_R"];
  mesh.morphTargetDictionary = Object.fromEntries(names.map((x, i) => [x, i]));
  mesh.morphTargetInfluences = names.map(() => 0);
  g.add(mesh);
  return new AstraFace({ model: g, root: g, bones: {} });
}
function run(face, mood, seconds, pal = { smile: mood.valence }) {
  const dt = 1 / 60; let t = face._t0 || 100;
  for (let i = 0; i < Math.round(seconds * 60); i++, t += dt) face._updateExpression(dt, t, mood, pal, "idle");
  face._t0 = t;
  return face.expr;
}
const angry = (v = 0.8) => ({ valence: v, arousal: 0.3, curiosity: 0.2, emotion: "anger", express: ANGER, idle: "tense" });
{
  settings.face_express_lead = false;
  const f = newFace(); const e = run(f, angry(), 3);
  ok(e.smile > 0.5, `off: the valence smile runs the face as before (smile ${e.smile.toFixed(2)}, anger pose max-blended under it)`);
  ok(e.browDown >= 0.5 && e.smile > 0.5, "off: the anger brow is added on top of the smile, a half-smile with it (the old behaviour)");
}
{
  settings.face_express_lead = true;
  const f = newFace(); const e = run(f, angry(), 3);
  ok(e.smile < 0.1, `on: anger replaces the valence smile (smile ${e.smile.toFixed(2)}, base valence 0.8)`);
  ok(e.browDown > 0.5 && e.frown > 0.18 && e.press > 0.2 && e.squint > 0.08, `on: the anger pose is what shows (browDown ${e.browDown.toFixed(2)} frown ${e.frown.toFixed(2)} press ${e.press.toFixed(2)})`);
  ok(f._exprLeading === true, "the face knows an emotion leads");
  const e2 = run(f, { valence: 0.8, arousal: 0.3, curiosity: 0.2, emotion: "neutral", express: NEUTRAL, idle: "even" }, 1.0);
  ok(e2.browDown < 0.05 && e2.frown < 0.05, `neutral: the anger pose is gone within a second (browDown ${e2.browDown.toFixed(3)} frown ${e2.frown.toFixed(3)})`);
  ok(e2.smile > 0.3, `neutral: the base mood runs the face again (smile ${e2.smile.toFixed(2)})`);
  ok(f._exprLeading === false, "the face knows the emotion ended");
}
{
  const fastOn = (() => { settings.face_express_lead = true; const f = newFace(); return run(f, angry(0), 0.15).browDown; })();
  const slowOff = (() => { settings.face_express_lead = false; const f = newFace(); return run(f, angry(0), 0.15).browDown; })();
  ok(fastOn > 0.45 && fastOn > slowOff * 1.3, `the shift is fast: browDown after 0.15 s is ${fastOn.toFixed(2)} of 0.55 (${slowOff.toFixed(2)} with the switch off)`);
  settings.face_express_lead = true;
  const f = newFace(); run(f, angry(0), 2);
  const frames = []; let t = f._t0; const dt = 1 / 60;
  const mood = { valence: 0, arousal: 0.3, curiosity: 0.2, emotion: "neutral", express: NEUTRAL };
  for (let i = 0; i < 40; i++, t += dt) { f._updateExpression(dt, t, mood, { smile: 0 }, "idle"); frames.push(f.expr.browDown); }
  let maxJump = 0; for (let i = 1; i < frames.length; i++) maxJump = Math.max(maxJump, Math.abs(frames[i] - frames[i - 1]));
  ok(maxJump < 0.2 && frames[39] < 0.02, `the way out is fast but is no jump: largest one-frame step ${maxJump.toFixed(3)}, gone by 0.67 s`);
}
{
  settings.face_express_lead = true;
  const mj = { valence: 0.8, arousal: 0.3, curiosity: 0.2, emotion: "joy", express: JOY, idle: "content" };
  const f = newFace(); const e = run(f, mj, 3);
  settings.face_express_lead = false; const f0 = newFace(); const e0 = run(f0, { ...mj }, 3); settings.face_express_lead = true;
  ok(e.smile > 0.5 && Math.abs(e.smile - e0.smile) < 0.05, `joy stays on the old valence smile (the old max-blend path): ${e.smile.toFixed(2)} with the switch on, ${e0.smile.toFixed(2)} off`);
}
await rm(dir, { recursive: true, force: true });

// ---- the page is wired to it ----------------------------------------------------------------------------------
const glb = text("static/js/astra_vessel_glb.mjs"), face = text("static/js/astra_face.mjs");
ok(glb.includes("copyEmotion(moodState, m, settings.face_express_lead)"), "setMood calls the hook");
ok(/\.\.\.\(settings\.face_express_lead \? \{ emotion: m\.emotion/.test(glb) && glb.includes("express: m.express || null") && glb.includes("idle: m.idle"), "the /state poll passes emotion, express and idle to setMood");
ok((glb.match(/moodPack\(/g) || []).length >= 4, "the palette pack, the speaking pack and the idle pack all come from moodPack");
ok(glb.includes("bits.push(String(moodState.emotion))"), "the HUD names the leading emotion");
ok(face.includes("this._expressNow = express;") && face.includes("if (express && leading)"), "the face has the leading branch and keeps the old max-blend branch");
ok(text("static/js/astra_settings.mjs").includes('"face_express_lead"') && text("app.py").includes('("face_express_lead", "ASTRA_FACE_EXPRESS_LEAD")'), "the switch is served to the page from ASTRA_FACE_EXPRESS_LEAD");
console.log("DONE " + n + " checks");
