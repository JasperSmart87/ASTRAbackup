/* astra_body_pad.mjs -- body_controller_pkg (Wren, 29 Oct 2026). ASTRA_BODY_PAD=1 only.
 *
 * Jasper, 29 Oct 2026 12:11 GMT: "treat it like a video game where she has a game pad that moves / turns
 * her body and button x is to touch ... give her a full controller with inputs (like hold L1 make her
 * crouch)". 12:13 GMT: continuous movement she drives herself (walk or run at a chosen speed and
 * direction, turn, strafe, look up/down, stop), not point-and-click.
 *
 * This module is pure: the input grammar, the timeline that plays a pad op frame by frame, and the
 * body-side mapping written against injected functions (deps) so node tests drive it without a page.
 * Nothing here decides for her. Every input is hers; the body carries it out and says what happened
 * in plain facts. Nothing here refuses an input except where a body truly cannot do it, and then it
 * says the fact (touch while asleep: the existing awake-only rule; walking while kneeling: the pose
 * has no walk).
 *
 * v2 (29 Oct 2026 12:51 GMT, Jasper: "We need to also finish the later list"):
 *   look x y [s] / r3+rs x y [s]  head and eyes look left/right/up/down; the body does not turn (ASTRA_BODY_PAD).
 *   ASTRA_BODY_PAD_MOTION=1       crouch-walk while L1 is held, back-step and side-step that follow the stick,
 *                                 a leg-flex jump (astra_pad_motion.mjs). Off: the v1 kneel / hop / forward cycle.
 *   ASTRA_BODY_PAD_VISION=1       TOUCHPAD (look_closely): one own-eyes picture to her own llama-server (body_pad_vision.py).
 */
import { jumpProfile, jumpSeconds, MOTION } from "./astra_pad_motion.mjs";
import { aimPlan, graspFromReticle, shouldAimAtArrived, LOOK_PITCH_CAP, NEAR_M } from "./look_aim_near.mjs";
import { alreadyAtByLiveDistance, arriveRadiusFor, liveBedTopFace, liveDeskTopFace } from "./approach_unseen.mjs";
export { aimPlan, graspFromReticle, LOOK_PITCH_CAP };

export const PAD_LIMITS = Object.freeze({ maxInputs: 12, maxSeconds: 10, maxHoldSeconds: 10,
  walk: 1.4, run: 3.0, turnRate: 2.1, lookYaw: 60, lookPitch: LOOK_PITCH_CAP, heldIdleMs: 120000,
  nearM: 1.0, eventGapMs: 3000, cruise: 1.1, stallMs: 3000, needAt: 0.55, needClear: 0.45 });

export const AWAKE_ONLY_FACT = "Touch is available while awake.";

/* Control names, as written. PlayStation names (Jasper wrote "button x" and "L1"). */
const ALIAS = {
  ls: "LS", left_stick: "LS", lstick: "LS", move: "LS",
  rs: "RS", right_stick: "RS", rstick: "RS",
  x: "X", cross: "X", o: "O", circle: "O", stop: "O", sq: "SQ", square: "SQ", tri: "TRI", triangle: "TRI",
  l1: "L1", r1: "R1", l2: "L2", r2: "R2", l3: "L3", r3: "R3",
  up: "UP", down: "DOWN", left: "LEFT", right: "RIGHT",
  dpad_up: "UP", dpad_down: "DOWN", dpad_left: "LEFT", dpad_right: "RIGHT",
  du: "UP", dd: "DOWN", dl: "LEFT", dr: "RIGHT",
  start: "START", options: "START", select: "SELECT", share: "SELECT",
  put_down: "PUTDOWN", putdown: "PUTDOWN",
  touchpad: "TOUCHPAD", tp: "TOUCHPAD", look_closely: "TOUCHPAD",
};
/* 'look' is written for r3+rs (head and eyes, not the body). */
const SHORTHAND = { look: "r3+rs" };
const STICKS = new Set(["LS", "RS"]);
const TRIGGERS = new Set(["L2", "R2"]);
const TARGETED = new Set(["X", "R1", "SQ"]);
/* Verb echoes after X/R1/SQ ("R1 grab", "X touch", "SQ use") are not thing names.
 * "R1 grab ball" names the ball; "R1 grab" has no name and uses the reticle. */
const BUTTON_VERBS = Object.freeze({
  R1: Object.freeze(["grab", "pick", "take", "reach", "lift", "carry"]),
  X: Object.freeze(["touch"]),
  SQ: Object.freeze(["use"]),
});
export function isButtonVerb(main, withs, word) {
  return isActionVerb(main, withs, word);
}

/* Action verbs are derived from the pad's own vocabulary: BUTTON_VERBS,
 * mode words, underscored verb-like aliases (put_down -> "put down"),
 * and CONTROL_FACTS (e.g. "release r1: let go (drop)" yields "let go"
 * and "drop" as release verbs for R1). Phrases are not hand-listed. */
const MODES = Object.freeze(["hold", "press", "tap", "release"]);
const VERB_PARTICLES = Object.freeze(["of", "the", "a", "an", "my"]);
const LOCATIVE = Object.freeze(["on", "onto", "in", "into", "at"]);
const OFFSET_PREPS = Object.freeze(["near", "beside", "by", "alongside"]);
const FLOOR_SURFACES = new Set(["floor", "ground", "grass"]);
const SURFACE_WORDS = new Set(["floor", "ground", "grass", "desk", "table", "shelf", "shelves", "counter", "nightstand", "bedside", "dresser", "cabinet", "cupboard", "worktop", "windowsill", "sill", "bed", "sofa", "couch", "bench", "stool", "chair"]);

function offsetAt(words) {
  for (let i = 0; i < words.length; i++) {
    if (words[i] === "next" && words[i + 1] === "to") return { i, prep: "next to" };
    if (OFFSET_PREPS.includes(words[i])) return { i, prep: words[i] };
  }
  return { i: -1, prep: "" };
}

export function parseLocativeDest(text, heldId) {
  // Strip a held object from a dest, then a surface plus a landmark offset
  // ('floor near the bed', 'by the bed', 'ball near bed' when holding the ball).
  const raw = stripDet(String(text || "").replace(/_/g, " "));
  let words = raw.split(/\s+/).filter((w) => w && w !== "the" && w !== "a" && w !== "an" && w !== "my");
  const held = stripDet(String(heldId || "").replace(/_/g, " ")).split(/\s+/).filter(Boolean);
  if (held.length) words = words.filter((w) => !held.includes(w));
  const off = offsetAt(words);
  let surface = "", landmark = "", offset = "", obj = "";
  if (off.i >= 0) {
    offset = off.prep;
    const skip = off.prep === "next to" ? 2 : 1;
    const pre = stripDet(words.slice(0, off.i).join(" "));
    landmark = stripDet(words.slice(off.i + skip).join(" "));
    if (!pre || PRONOUNS.has(pre) || pre === "this" || pre === "that") surface = "floor";
    else if (FLOOR_SURFACES.has(pre) || FLOOR_SURFACES.has(pre.split(/\s+/)[0])) surface = "floor";
    else if (SURFACE_WORDS.has(pre) || pre.split(/\s+/).some((w) => SURFACE_WORDS.has(w))) surface = pre;
    else { surface = "floor"; obj = pre; }
    if (!surface && landmark) surface = "floor";
  } else {
    surface = stripDet(words.join(" "));
    if (PRONOUNS.has(surface) || surface === "this" || surface === "that") surface = "";
  }
  if (FLOOR_SURFACES.has(surface)) surface = "floor";
  let target = "";
  if (surface && landmark && offset) target = surface + " " + offset + " " + landmark;
  else if (surface) target = surface;
  else if (landmark) target = landmark;
  const out = { surface, landmark, offset, target };
  if (obj) out.object = obj;
  return out;
}

let _takeVerbs = null, _releaseVerbs = null;

function addPhrase(store, key, phrase) {
  const ph = String(phrase || "").toLowerCase().replace(/_/g, " ").trim().replace(/\s+/g, " ");
  if (!ph) return;
  if (!store[key]) store[key] = new Set();
  store[key].add(ph);
}

function deriveActionVerbs() {
  const take = {}, rel = {};
  for (const [k, vs] of Object.entries(BUTTON_VERBS)) {
    for (const v of vs) addPhrase(take, k, v);
  }
  for (const m of MODES) addPhrase(take, "*", m);
  addPhrase(rel, "*", "release");
  for (const [alias, dest] of Object.entries(ALIAS)) {
    if (!alias.includes("_") || alias.startsWith("dpad_") || alias.includes("stick")) continue;
    const phrase = alias.replace(/_/g, " ");
    addPhrase(take, "*", phrase);
    if (dest === "PUTDOWN") {
      addPhrase(rel, "*", phrase);
      addPhrase(rel, "R1", phrase);
      addPhrase(take, "R1", phrase);
    }
  }
  const releasePat = /\brelease\s+([a-z0-9+]+)\s*:\s*([a-z]+(?:\s+[a-z]+){0,2})(?:\s*\(([a-z]+(?:\s+[a-z]+){0,2})\))?/gi;
  const usePat = /\bfirst use:\s*([a-z][a-z, ]+)/i;
  for (const line of CONTROL_FACTS) {
    const head = /^([A-Za-z0-9]+)\b/.exec(line);
    let ctrl = null;
    if (head) {
      const tok = head[1];
      ctrl = ALIAS[tok.toLowerCase()] || ((["X", "R1", "SQ", "L1", "O", "TRI"].includes(tok.toUpperCase())) ? tok.toUpperCase() : null);
    }
    releasePat.lastIndex = 0;
    let m;
    while ((m = releasePat.exec(line))) {
      const c = ALIAS[m[1].toLowerCase()] || m[1].toUpperCase();
      for (const ph of [m[2], m[3]]) {
        if (ph) {
          addPhrase(take, c, ph);
          addPhrase(rel, c, ph);
          addPhrase(take, "*", ph);
          addPhrase(rel, "*", ph);
        }
      }
    }
    const um = usePat.exec(line);
    if (ctrl && um) {
      for (const part of um[1].split(",")) {
        const ph = part.trim();
        if (ph) addPhrase(take, ctrl, ph);
      }
    }
  }
  return { take, rel };
}

function actionVerbSets() {
  if (!_takeVerbs) {
    const d = deriveActionVerbs();
    _takeVerbs = d.take;
    _releaseVerbs = d.rel;
  }
  return { take: _takeVerbs, rel: _releaseVerbs };
}

function phrasesFor(store, main, withs) {
  const out = new Set();
  for (const k of [main, "*", ...(withs || [])]) {
    for (const ph of (store[k] || [])) out.add(ph);
  }
  return out;
}

export function isActionVerb(main, withs, word) {
  const w = String(word || "").toLowerCase().replace(/_/g, " ").trim().replace(/\s+/g, " ");
  if (!w) return false;
  const phrases = phrasesFor(actionVerbSets().take, main, withs);
  if (phrases.has(w)) return true;
  for (const ph of phrases) {
    if (ph.includes(" ") && ph.split(" ").includes(w)) return true;
  }
  return false;
}

function longestVerbPrefix(words, phrases) {
  const maxn = Math.min(3, words.length);
  for (let n = maxn; n >= 1; n--) {
    const cand = words.slice(0, n).join(" ");
    if (phrases.has(cand)) return { phrase: cand, n };
  }
  return null;
}

function isIdentToken(word) {
  return /^[a-z][a-z0-9_]{0,39}$/i.test(String(word || ""));
}

function placementOrVerbHead(words, takePh) {
  if (!words.length) return false;
  const head = words[0];
  const rest = words.slice(1);
  while (rest.length && VERB_PARTICLES.includes(rest[0])) rest.shift();
  const heads = new Set();
  for (const ph of takePh) if (ph.includes(" ")) heads.add(ph.split(" ")[0]);
  if (heads.has(head) && rest.length) return true;
  if (rest.length >= 2 && isIdentToken(rest[0]) && LOCATIVE.includes(rest[1])) {
    let k = 2;
    while (k < rest.length && VERB_PARTICLES.includes(rest[k])) k++;
    if (k < rest.length && isIdentToken(rest[k])) return true;
  }
  return false;
}

function stripLocativeTail(words) {
  if (words.length >= 2 && LOCATIVE.includes(words[1])) return words.slice(0, 1);
  return words;
}

export function stripActionVerbs(words, main, withs) {
  const { take, rel } = actionVerbSets();
  const takePh = phrasesFor(take, main, withs);
  const relPh = phrasesFor(rel, main, withs);
  const out = (words || []).map((x) => String(x).toLowerCase());
  let released = false;
  while (out.length) {
    const hit = longestVerbPrefix(out, takePh);
    if (hit) {
      if (relPh.has(hit.phrase)) released = true;
      out.splice(0, hit.n);
      while (out.length && VERB_PARTICLES.includes(out[0])) out.shift();
      continue;
    }
    const relHeads = new Set();
    for (const r of relPh) if (r.includes(" ")) relHeads.add(r.split(" ")[0]);
    if (relHeads.has(out[0])) {
      const rest = out.slice(1);
      while (rest.length && VERB_PARTICLES.includes(rest[0])) rest.shift();
      if (!rest.length) {
        released = true;
        out.splice(0, out.length);
        break;
      }
    }
    if (placementOrVerbHead(out, takePh)) {
      out.splice(0, 1);
      while (out.length && VERB_PARTICLES.includes(out[0])) out.shift();
      continue;
    }
    break;
  }
  const left = stripLocativeTail(out);
  return { words: left, release: released };
}
export const CONTROLS = Object.freeze(Object.keys(ALIAS).reduce((s, k) => s.add(ALIAS[k]), new Set()));

/** The controls as plain facts, for her prompt and the HUD. Not in her voice; nothing suggested. */
export const CONTROL_FACTS = Object.freeze([
  "LS x y | LS forward|back|left|right [amount]: left stick. y forward (+) or back (-), x strafe right (+) or left (-), -1 to 1; the size is the speed (1 = 1.4 m/s walk). It stays held until I change it, release ls, O, or another body action; 'for N s' holds it N seconds; 'until near <thing>' lets go within 1 m of it.",
  "R2 amount: right trigger, 0 to 1, held until release r2 ('for N s' to time it). Held with the left stick (r2+ls) it raises top speed toward 3.0 m/s (a run).",
  "RS x y | RS left|right [N degrees]: right stick. x turns the body right (+) or left (-), 1 = 120 degrees a second; y looks up (+) or down (-). Held until changed or released; with N degrees it lets go after turning that far.",
  "look x y (or r3+rs x y | r3+rs left 30 degrees): head and eyes look right (+) or left (-) up to 60 degrees and up (+) or down (-) up to 75 degrees, 1 = 90 degrees a second; with degrees it goes straight to that angle. The body does not turn. The look stays until R3 or O.",
  "X [thing | self part] [left|right]: touch. With no name, the thing at the centre of my view. Through hand_contact / touch_self; awake only.",
  "R1 [thing]: grab. Picks the thing up if it can be carried, otherwise reaches for it. release r1: let go (drop).",
  "SQ [thing]: use the thing (its first use: sit, lie, open, close, switch, read, write, push, use).",
  "TRI: jump (a small hop, about 16 cm, standing only).",
  "O (or stop): stop. Movement stops, every held stick and trigger lets go, a goal ends, the current reach or walk ends, look and bend reset.",
  "hold L1 [seconds]: crouch low (the kneel pose) until release l1. Sticks only turn while low.",
  "L2 amount: lean and bend down toward the floor, 0 to 1 (0 straightens).",
  "UP wave, DOWN nod, LEFT point, RIGHT bow (d-pad).",
  "L3: sit down on the floor. START: stand up. R3: look straight ahead.",
  "SELECT: save one picture of my own-eyes view with its HUD.",
  "Combos with +: l1+x thing (crouch, then touch low), r2+ls x y s (run), l2+x thing (bend, then touch).",
  "TOUCHPAD (or look_closely): one own-eyes picture to my own vision model, when that switch is on.",
  "go|walk|head|run <thing or place> [to|because|so ... reason] [and pick|touch|sit|open... it]: a goal. The body walks there by itself (around furniture, through the door), slows, stops, then does the action. The goal and my reason stay shown, in my own words, with metres left, until arrival or until I drop it. Any stick input takes over at once ('go resume' continues, 'drop goal' ends it). Places: outside, garden, door, bedroom, or any thing's name. Things noticed on the way are told without stopping.",
  "Inputs run in order, separated by commas or 'then'; up to 12 inputs and 10 s of timed inputs per pad command. Held inputs are set at once and stay.",
  "While I hold the controller (from my first input until put_down, or 2 minutes without an input) my body moves only on my inputs, and any other body action I choose takes over from it at once; only the idle animation runs by itself.",
]);

/** Lines that change with ASTRA_BODY_PAD_MOTION / ASTRA_BODY_PAD_VISION (same text in body_pad.py). */
export const MOTION_FACTS = Object.freeze({
  TRI: "TRI: jump: knees bend, push off, about 20 cm up, land on bent knees (standing only).",
  L1: "hold L1 [seconds]: crouch low until release l1. With the left stick while low: crouch-walk, up to 0.6 m/s.",
  STEPS: "Steps follow the left stick: back (y -) steps backwards, x steps sideways.",
});
export const VISION_FACT = "TOUCHPAD (or look_closely): one own-eyes picture goes to my own vision model (my llama-server); its plain description comes back as a fact a few seconds later, at most one every 20 s.";

/** The control facts for the switches on now. flags: {motion, vision}. */
export function controlFacts(flags) {
  const f = flags || {};
  const out = [];
  for (const line of CONTROL_FACTS) {
    if (f.motion && line.startsWith("TRI:")) out.push(MOTION_FACTS.TRI);
    else if (f.motion && line.startsWith("hold L1")) out.push(MOTION_FACTS.L1);
    else if (f.vision && line.startsWith("TOUCHPAD")) out.push(VISION_FACT);
    else out.push(line);
    if (f.motion && line.startsWith("LS ")) out.push(MOTION_FACTS.STEPS);
  }
  return out;
}

const num = (s) => { const v = Number(s); return Number.isFinite(v) ? v : null; };
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const ident = (s) => typeof s === "string" && /^[a-z][a-z0-9_]{0,39}$/i.test(s);

/** The verb her page declares when ASTRA_BODY_PAD is on (the server reads her actions from the page). */
export const PAD_ACTION = Object.freeze({
  name: "pad", aliases: ["controller", "gamepad"],
  desc: "my game controller: comma-separated inputs, e.g. 'ls 0 1 2, x crystal5, hold l1 1.5' (controls: the world tool's pad description)",
  params: { inputs: { type: "text" } }, op: "pad", hold: 10.0,
});

/* ---------------------------------------------------------------- goals (v2, Jasper 13:04-13:07 GMT)
 * "go outside to look at the sky", "walk to the crystal and pick it up": one goal and her reason, once.
 * The page plans and steers; she is not asked again per step. Her words are kept exactly as written. */
const GOAL_HEAD = /^(?:go|walk|head|run|move)\b\s*/i;
const GOAL_LEAD = /^(?:(?:over|out|back|up|down|across)\s+)?(?:to|towards|toward|into|onto|at)\s+/i;
const GOAL_REASON = /\s(?:because|so|to|for|in order to)\s/i;
const GOAL_STOP = /\s(?:and|then)\s|,/i;
export const GOAL_CONTROL = Object.freeze(["resume", "drop"]);
const PRONOUNS = new Set(["it", "them", "that", "this"]);
const DEST_DEICTICS = new Set(["here", "there"]);
const GO_WORDS = new Set(["go", "walk", "head", "run", "move"]);
const TAKE_STEMS = new Set(BUTTON_VERBS.R1 || []);
const TRAIL_PARTICLES = new Set(["up", "down", "off"]);
const CHAIN_SPLIT = /\s*(?:,|;|\bthen\b|\band\b)\s*/i;

function commandVerbPhrases() {
  const { take, rel } = actionVerbSets();
  const out = new Set();
  for (const store of [take, rel]) {
    for (const k of Object.keys(store)) for (const ph of store[k]) out.add(ph);
  }
  for (const ph of [...out]) {
    if (!ph.includes(" ") && ["pick", "lift", "take", "grab"].includes(ph)) out.add(ph + " up");
  }
  // Placement verbs already canonicalized by normalizeCommandAction.
  // They must also match as a verb prefix, or "place it there" fails as
  // "not a pad or goal action".
  for (const ph of ["place", "put"]) out.add(ph);
  return out;
}

function phraseList() {
  return [...commandVerbPhrases()].sort((a, b) => b.split(" ").length - a.split(" ").length || b.length - a.length);
}

function inVerbStore(store, phrase) {
  for (const k of Object.keys(store)) if (store[k].has(phrase)) return true;
  return false;
}

function dropFactPhrases() {
  const out = new Set(["release"]);
  const releasePat = /\brelease\s+([a-z0-9+]+)\s*:\s*([a-z]+(?:\s+[a-z]+){0,2})(?:\s*\(([a-z]+(?:\s+[a-z]+){0,2})\))?/gi;
  for (const line of CONTROL_FACTS) {
    releasePat.lastIndex = 0;
    let m;
    while ((m = releasePat.exec(line))) {
      for (const ph of [m[2], m[3]]) {
        if (ph) out.add(String(ph).toLowerCase().replace(/_/g, " ").trim());
      }
    }
  }
  return out;
}

function canonPhrase(phrase) {
  return String(phrase || "").toLowerCase().replace(/_/g, " ").trim().replace(/\s+/g, " ");
}

/** Drop / let-go wording derived from CONTROL_FACTS, not a hand list. */
export function isCanonicalDropPhrase(phrase) {
  const ph = canonPhrase(phrase);
  return !!ph && dropFactPhrases().has(ph);
}

/** A put/place or trail-down release that can mean locative place when the
 *  destination is a placeable surface. Derived from the pad vocabulary
 *  (PUTDOWN aliases, "put"/"place", a down-particle on a head that is not a
 *  drop-fact and not a take-only verb). No per-phrase list. */
export function isPlacementReleasePhrase(phrase) {
  const ph = canonPhrase(phrase);
  if (!ph || isCanonicalDropPhrase(ph)) return false;
  if (ph === "put" || ph === "place") return true;
  const { take, rel } = actionVerbSets();
  if (ph.endsWith(" down")) {
    const head = ph.slice(0, -5).trim();
    if (!head || isCanonicalDropPhrase(head)) return false;
    if (inVerbStore(take, head) && !inVerbStore(rel, head) && head !== "put" && head !== "place") return false;
    return true;
  }
  if (inVerbStore(rel, ph)) return true;
  return false;
}

/** Whether a resolved destination can receive a locative place. Kind-driven:
 *  furniture, or a non-handheld thing with a raised top. Named floor places
 *  and portable objects do not. No per-name list. */
export function destKindAllowsPlace(info) {
  if (!info || typeof info !== "object") return false;
  if (info.namedFloor === true) return false;
  if (info.kind === "furniture") return true;
  const top = Number(info.topH);
  const hasTop = info.hasTop === true || (Number.isFinite(top) && top > 0.2);
  const kg = Number(info.weightKg);
  const handheld = Number.isFinite(kg) && kg <= 5 && !info.rooted && info.kind !== "furniture";
  if (handheld) return false;
  return hasTop;
}

/** Keep a parsed place only when the destination's kind allows it. Missing
 *  kind fields leave the parsed action unchanged (the hook was not given). */
export function arrivalPlaceAction(parsedAction, destInfo) {
  if (parsedAction !== "place") return parsedAction;
  if (!destInfo || typeof destInfo !== "object") return "place";
  const known = destInfo.namedFloor === true || destInfo.kind != null || destInfo.hasTop != null
    || destInfo.topH != null || destInfo.weightKg != null || destInfo.rooted != null;
  if (!known) return "place";
  return destKindAllowsPlace(destInfo) ? "place" : "drop";
}

/** Word the arrival from the body's place outcome, not from a hoped-for
 *  success. A refused / unseen / out-of-reach / impossible place must not
 *  be reported as "placed X on Y". */
export function arrivalPlaceFailed(outcome, said) {
  const o = String(outcome || "");
  if (o === "refused" || o === "unseen" || o === "out-of-reach" || o === "impossible") return true;
  const t = String(said || "").toLowerCase();
  if (!t) return false;
  // The body's own refusal wording, even if an outcome string was not attached.
  if (/(?:nothing is in the hands|not holding|empty[- ]handed)/.test(t) && !/\bplaced\b/.test(t)) return true;
  return false;
}

function _plainName(s) {
  return String(s || "").replace(/_/g, " ").replace(/^(?:the|a|an)\s+/i, "").trim();
}

/** World thing ID in the hand slot, or "". Not a speech name, not a 0-1 brow load. */
export function heldSlotId(carrying) {
  if (carrying == null || typeof carrying === "number" || typeof carrying === "boolean") return "";
  if (typeof carrying === "object") {
    const id = carrying.id || carrying.heldId || "";
    return String(id || "").trim();
  }
  const s = String(carrying).trim();
  if (!s || /^(?:null|none|nothing|undefined)$/i.test(s)) return "";
  return s;
}

/** Plain true or false: is the hand holding a world thing ID? */

/** A put_down or drop always names the held-slot ID, never the controller or a body part. */

/** put_down / putdown tokens become the words 'put down', so they parse as a drop. */
export function expandPutDownWords(text) {
  return String(text || "").replace(/_/g, " ").split(/\s+/).filter(Boolean).map((w) => (
    ALIAS[w.toLowerCase()] === "PUTDOWN" ? "put down" : w
  )).join(" ");
}


export function isControllerOrBodyPart(named) {
  const n = _plainName(named).toLowerCase();
  if (!n) return false;
  return /^(?:it|this|that|them|one|controller|pad|gamepad|hand|hands|arm|arms|head|body|myself|me|right hand|left hand|right arm|left arm)$/i.test(n) || /\b(?:controller|gamepad)\b/i.test(n);
}

export function dropHeldId(named, heldId) {
  const slot = heldSlotId(heldId);
  const n = _plainName(named).toLowerCase();
  if (!n || /^(?:it|this|that|them|one|controller|pad|gamepad|hand|hands|arm|arms|head|body|myself|me|right hand|left hand|right arm|left arm)$/i.test(n) || /\b(?:controller|gamepad)\b/i.test(n)) return slot;
  return slot || n;
}

export function isHolding(carrying) {
  return !!heldSlotId(carrying);
}

/** Speech name from a thing ID. Resolve only when speaking; never store this as the slot. */
export function speechName(id) {
  const s = heldSlotId(id) || String(id || "").trim();
  if (!s) return "";
  return s.replace(/_/g, " ").replace(/^tree(\d)/, "tree $1");
}

/** Felt properties of the held ID, or air when the slot is empty. */
export function handFeel(carrying, contact) {
  const id = heldSlotId(carrying);
  if (!id) {
    return { held: false, id: null, air: true, weightKg: 0, pressure: null, texture: "air", heat: null };
  }
  const c = contact || {};
  const fromSlot = (carrying && typeof carrying === "object") ? carrying : {};
  const kg = (typeof c.weightKg === "number") ? c.weightKg
    : (typeof fromSlot.weightKg === "number" ? fromSlot.weightKg : null);
  const pressure = (c.pressure != null) ? c.pressure : (c.effusivity != null ? c.effusivity : null);
  const texture = (c.texture != null) ? c.texture : (fromSlot.texture != null ? fromSlot.texture : null);
  const heat = (c.heat != null) ? c.heat : (c.tempC != null ? c.tempC : (fromSlot.heat != null ? fromSlot.heat : null));
  return { held: true, id, air: false, weightKg: kg, pressure, texture, heat };
}

/** The thing actually held or placed, never the destination. Prefers the hand slot ID. */
export function arrivalHeldName(object, destLabel, said, grabbed, heldId) {
  const dest = _plainName(destLabel).toLowerCase();
  const slot = heldSlotId(heldId != null && heldId !== "" ? heldId : grabbed);
  if (slot) return speechName(slot);
  const fromSaid = (() => {
    const m = String(said || "").match(/\bplaced(?: the)? ([a-z0-9][a-z0-9_ ]*?)\s+on(?:to)?(?: the)? /i);
    return m ? _plainName(m[1]) : "";
  })();
  for (const cand of [fromSaid, grabbed, object]) {
    const n = _plainName(cand);
    if (n && n.toLowerCase() !== dest) return n;
  }
  return "";
}

export function arrivalPlaceReceipt(object, destLabel, said, outcome, grabbed, heldId, opts = {}) {
  if (arrivalPlaceFailed(outcome, said)) return said || "place did not happen";
  const hasHeldOpt = !!(opts && Object.prototype.hasOwnProperty.call(opts, "heldBefore"));
  const inReach = (opts && Object.prototype.hasOwnProperty.call(opts, "inReach")) ? opts.inReach : undefined;
  const landingOk = (opts && Object.prototype.hasOwnProperty.call(opts, "landingOk")) ? opts.landingOk : undefined;
  /* Tighten only when the caller (the live pad) passes the opts. Legacy
   * unit tests that only pass said/outcome keep the previous wording. */
  if (hasHeldOpt && !opts.heldBefore) return "nothing is in the hands";
  if (inReach === false) return "I cannot reach that surface to place";
  if (landingOk === false) {
    const text = String(said || "").trim();
    if (text && !/\bplaced\b/i.test(text)) return text;
    return "the object did not come to rest on " + (_plainName(destLabel) || "that surface");
  }
  const dest = _plainName(destLabel) || "it";
  const thing = arrivalHeldName(object, destLabel, said, grabbed, heldId);
  const text = String(said || "").trim();
  if (text && /\bplaced\b/i.test(text)) {
    if (!thing) return text;
    const m = text.match(/\bplaced(?: the)? ([a-z0-9][a-z0-9_ ]*?)\s+on(?:to)?(?: the)? /i);
    const named = m ? _plainName(m[1]).toLowerCase() : "";
    if (!named || named === thing.toLowerCase()) return text;
    return "placed " + thing + " on " + dest;
  }
  return "placed " + (thing || "what I was holding") + " on " + dest;
}


export function arrivalDropFailed(outcome, said) {
  return arrivalPlaceFailed(outcome, said);
}

export function arrivalDropReceipt(object, said, outcome, grabbed, heldId) {
  if (arrivalDropFailed(outcome, said)) return said || "drop did not happen";
  const thing = arrivalHeldName(object, "", said, grabbed, heldId);
  const text = String(said || "").trim();
  if (text && /\b(?:dropped|let go)\b/i.test(text)) {
    if (!thing) return text;
    const m = text.match(/\b(?:dropped|let go of)(?: the)? ([a-z0-9][a-z0-9_ ]+)/i);
    const named = m ? _plainName(m[1]).toLowerCase() : "";
    if (!named || named === thing.toLowerCase()) return text;
    return "dropped " + thing;
  }
  return "dropped " + (thing || "what I was holding");
}

function matchTrailPlacement(words) {
  if (!words || !words.length) return null;
  const last = words[words.length - 1];
  if (words.length >= 2 && words[1] === "down") {
    const ph = words[0] + " down";
    if (isPlacementReleasePhrase(ph)) return { ph, n: 2 };
  }
  if (last === "down") {
    const head = words[0];
    if (isPlacementReleasePhrase(head + " down")) return { ph: head, n: 1 };
  }
  return null;
}

export function normalizeCommandAction(phrase, locative) {
  let ph = String(phrase || "").toLowerCase().replace(/_/g, " ").trim().replace(/\s+/g, " ");
  if (locative || ph === "put" || ph === "place") return "place";
  // A placement-release phrase with no dest is a floor drop; with a dest,
  // locative is already set above and this stays place.
  if (isPlacementReleasePhrase(ph) && !locative) return "drop";
  const { take, rel } = actionVerbSets();
  const stem = ph.endsWith(" up") ? ph.slice(0, -3) : ph;
  if ((inVerbStore(rel, ph) || inVerbStore(rel, stem)) && !locative) return "drop";
  if (ph === "touch" || ph === "feel") return "touch";
  if (ph === "look") return "look";
  if (TAKE_STEMS.has(stem) || TAKE_STEMS.has(ph)) return "pick";
  return ph;
}

export function splitCommandSegments(text) {
  const src = String(text == null ? "" : text).trim().replace(/^\s*(?:pad|controller|gamepad)\b[:\s]*/i, "");
  return src.split(CHAIN_SPLIT).map((s) => s.trim()).filter(Boolean);
}

function stripDet(name) {
  return String(name || "").toLowerCase().replace(/^(?:the|my|a|an)\s+/, "").replace(/[.!?]+$/, "").trim();
}

function matchVerbPrefix(words) {
  if (!words || !words.length) return { ph: null, n: 0 };
  for (const ph of phraseList()) {
    const n = ph.split(" ").length;
    if (words.slice(0, n).join(" ") === ph) return { ph, n };
  }
  return { ph: null, n: 0 };
}

/** Her goal words -> {words, target, action, reason} | {control: "resume"|"drop"} | null. Never throws. */
export function parseGoal(text) {
  let src = String(text == null ? "" : text).trim().replace(/^\s*(?:pad|controller|gamepad)\b[:\s]*/i, "");
  if (/^(?:go\s+)?resume\b/i.test(src)) return { control: "resume" };
  if (/^(?:drop|forget|cancel)\s+(?:the\s+|my\s+)?goal\b/i.test(src)) return { control: "drop" };
  if (!GOAL_HEAD.test(src)) return null;
  const words = src;
  let rest = src.replace(GOAL_HEAD, "").replace(GOAL_LEAD, "");
  let reason = null;
  const rm = GOAL_REASON.exec(" " + rest);
  if (rm) { reason = (" " + rest).slice(rm.index + 1).trim(); rest = (" " + rest).slice(0, rm.index).trim(); }
  let action = null, object_ = null, destForPlace = null, locFields = null;
  const andM = /\b(?:and|then)\s+(.+)$/i.exec(rest + " " + (reason || ""));
  const sm = GOAL_STOP.exec(rest);
  const goRest = (sm ? rest.slice(0, sm.index) : rest).toLowerCase().replace(/^(?:the|my|a|an)\s+/, "").replace(/[.!?]+$/, "").trim();
  if (andM) {
    const parsed = parseVerbSegment(andM[1].trim(), null, goRest || null);
    if (parsed.action === "failed" || parsed.error) {
      action = "failed";
      object_ = parsed.error || ("parse failed: '" + andM[1].trim() + "' is not a pad or goal action");
    } else {
      action = parsed.action || null;
      object_ = parsed.object || null;
      if (action === "place" || action === "drop") {
        destForPlace = parsed.target || goRest || null;
        locFields = {};
        if (parsed.surface) locFields.surface = parsed.surface;
        if (parsed.landmark) locFields.landmark = parsed.landmark;
        if (parsed.offset) locFields.offset = parsed.offset;
      }
    }
  }
  if (sm) rest = rest.slice(0, sm.index);
  let target = rest.toLowerCase().replace(/^(?:the|my|a|an)\s+/, "").replace(/[.!?]+$/, "").trim();
  if ((action === "place" || action === "drop") && destForPlace) {
    if (!object_ && target && target !== destForPlace) object_ = target;
    else if (!object_) object_ = null;
    target = destForPlace;
  }
  if (!target) return null;
  if (action === "grab" || action === "take" || action === "pick up" || action === "lift" || action === "carry" || action === "reach") action = "pick";
  const out = { words, target, action, reason };
  if (object_ && action !== "failed") out.object = object_;
  if (action === "failed") out.error = object_ || "parse failed";
  if (locFields) Object.assign(out, locFields);
  return out;
}

export function parseVerbSegment(seg, lastTarget, lastDest) {
  const raw = String(seg || "").trim();
  // Underscored and glued verbs (put_down, putdown) are the same words as "put down".
  let words = expandPutDownWords(raw).replace(/[.!?]+$/, "").split(/\s+/).map((w) => w.toLowerCase()).filter(Boolean);
  while (words.length && VERB_PARTICLES.includes(words[0])) words = words.slice(1);
  if (!words.length) return { words: raw, error: "parse failed: empty command segment", action: "failed" };
  if (GO_WORDS.has(words[0])) {
    const g = parseGoal(raw);
    if (!g) return { words: raw, error: "parse failed: '" + raw + "' is not a goal", action: "failed" };
    return g;
  }
  let { ph, n } = matchVerbPrefix(words);
  if (!ph) {
    const trail = matchTrailPlacement(words);
    if (trail) { ph = trail.ph; n = trail.n; }
  }
  let locative = false, dest = null, objWords;
  if (ph) {
    objWords = words.slice(n);
    while (objWords.length && VERB_PARTICLES.includes(objWords[0])) objWords = objWords.slice(1);
  } else if (words.length >= 3 && words.some((w) => LOCATIVE.includes(w))) {
    ph = words[0];
    objWords = words.slice(1);
    locative = true;
  } else {
    return { words: raw, error: "parse failed: '" + words[0] + "' is not a pad or goal action", action: "failed", target: null };
  }
  if (objWords.length && TRAIL_PARTICLES.has(objWords[objWords.length - 1])) {
    const trail = objWords[objWords.length - 1];
    if (ph && ph.split(" ").pop() !== trail) ph = (ph + " " + trail).trim();
    objWords = objWords.slice(0, -1);
  }
  let obj = null;
  dest = null;
  for (let i = 0; i < objWords.length; i++) {
    if (LOCATIVE.includes(objWords[i])) {
      obj = stripDet(objWords.slice(0, i).join(" "));
      dest = stripDet(objWords.slice(i + 1).join(" "));
      locative = true;
      break;
    }
  }
  if (dest == null) {
    const deic = objWords.findIndex((w) => DEST_DEICTICS.has(w));
    if (deic >= 0) {
      obj = stripDet(objWords.slice(0, deic).join(" "));
      dest = lastDest || lastTarget;
    } else {
      obj = stripDet(objWords.join(" "));
    }
  }
  if (PRONOUNS.has(obj)) obj = lastTarget || "";
  const destHint = lastDest || lastTarget;
  if (PRONOUNS.has(dest) || DEST_DEICTICS.has(dest)) dest = destHint;
  let loc = null;
  const destSrc = dest || (objWords && objWords.length ? objWords.join(" ") : "");
  if (destSrc) {
    loc = parseLocativeDest(destSrc, lastTarget || obj);
    if (loc && loc.offset && loc.target) {
      dest = loc.target;
      locative = true;
      if (loc.object && (!obj || PRONOUNS.has(obj) || (dest && obj.includes(dest)))) obj = loc.object;
      if (obj && (obj.includes(dest) || obj.split(/\s+/).includes(loc.offset) || (loc.offset === "next to" && /\bnext\s+to\b/.test(obj)))) {
        let head = obj;
        for (const marker of [" next to ", " alongside ", " beside ", " near ", " by "]) {
          if ((" " + head + " ").includes(marker)) { head = head.split(marker.trim())[0].trim(); break; }
        }
        obj = (!head || PRONOUNS.has(head)) ? (lastTarget || "") : stripDet(head);
      }
    }
  }
  // A placement-release phrase ("put down", "set down") at a known go-target
  // or last place is locative place onto that destination, like "place it there".
  // A bare drop / let go stays a drop. lastTarget (a held object) is not a dest.
  if (!dest && lastDest && isPlacementReleasePhrase(ph) && !isCanonicalDropPhrase(ph)) dest = lastDest;
  if (dest && isPlacementReleasePhrase(ph) && !isCanonicalDropPhrase(ph)) locative = true;
  // A go-target like "near bed" is already a floor offset. Re-parse it so a
  // following bare "place" stays on the floor, not on the landmark furniture.
  // Bare furniture names ("bed", "window_right") are not offset phrases.
  const destWords = String(dest || "").replace(/_/g, " ").split(/\s+/).filter(Boolean);
  if (dest && (!loc || !loc.offset) && offsetAt(destWords).i >= 0) {
    const loc2 = parseLocativeDest(dest, lastTarget || obj);
    if (loc2 && loc2.offset && loc2.target) {
      loc = loc2;
      dest = loc2.target;
      locative = true;
    }
  }
  const action = normalizeCommandAction(ph, locative);
  if (locative && dest) {
    const out = { words: raw, target: dest, action: "place", object: obj || lastTarget, reason: null };
    if (loc) {
      if (loc.surface) out.surface = loc.surface;
      if (loc.landmark) out.landmark = loc.landmark;
      if (loc.offset) out.offset = loc.offset;
      if (loc.surface === "floor" || FLOOR_SURFACES.has(loc.surface)) out.action = "drop";
    }
    return out;
  }
  // A bare drop has no target of its own; the go-goal keeps the destination.
  // "drop it" / "drop the ball" still names the held object.
  let target = obj || (action === "drop" ? "" : (lastTarget || ""));
  if (!obj && action !== "drop" && ["pick", "touch", "look"].includes(action) && lastTarget) target = lastTarget;
  if (action === "drop" && isControllerOrBodyPart(target)) target = "";
  if (action === "place" && dest) return { words: raw, target: dest, action: "place", object: target, reason: null };
  return { words: raw, target, action, reason: null };
}

export function parseCommandChain(text) {
  const src = String(text == null ? "" : text).trim();
  const segs = splitCommandSegments(src);
  const goals = [], errors = [], failed = [];
  let last = "", lastPlace = "";
  let i = 0;
  while (i < segs.length) {
    const seg = segs[i];
    // put_down / putdown is a drop of the held slot, never the PUTDOWN control.
    // A leading pad control (R1, X, ...) stays a pad input.
    const canon = expandPutDownWords(seg);
    const head = (canon.split(/\s+/)[0] || "").toLowerCase();
    const isGo = GO_WORDS.has(head);
    const { ph } = matchVerbPrefix(canon.split(/\s+/).map((w) => w.toLowerCase()));
    const isVerb = !!ph || (canon.split(/\s+/).length >= 3 && canon.split(/\s+/).some((w) => LOCATIVE.includes(w.toLowerCase())));
    const origHead = (seg.split(/\s+/)[0] || "").toLowerCase();
    const alias = ALIAS[origHead] || null;
    if (alias && alias !== "PUTDOWN" && !isGo && !isVerb) { i += 1; continue; }
    let g = parseVerbSegment(seg, last || null, lastPlace || null);
    if (g.control) { goals.push(g); i += 1; continue; }
    if (g.action === "failed" || g.error) {
      errors.push(g.error || ("parse failed: '" + seg + "'"));
      failed.push(g);
      i += 1;
      continue;
    }
    if (isGo && g.target && !PRONOUNS.has(g.target)) lastPlace = g.target;
    else if (g.action === "place" && g.target && !PRONOUNS.has(g.target)) lastPlace = g.target;
    if (g.action === "pick" && g.target && !PRONOUNS.has(g.target)) last = g.target;
    else if (g.object && !PRONOUNS.has(g.object)) last = g.object;
    else if (g.target && !PRONOUNS.has(g.target) && g.action && g.action !== "place" && !isGo) last = g.target;
    if (g.target && (g.action == null || g.action === undefined) && i + 1 < segs.length) {
      // last is the held thing; the go-target is the dest for a place, the
      // thing only for pick/touch/look. Do not pass the dest as lastTarget.
      let nxt = parseVerbSegment(segs[i + 1], last || null, lastPlace || g.target);
      if (nxt.action && ["pick", "touch", "look"].includes(nxt.action) && (!nxt.target || PRONOUNS.has(nxt.target))) {
        nxt = parseVerbSegment(segs[i + 1], last || g.target, lastPlace || g.target);
      }
      if (nxt.action === "place") {
        const destN = String(nxt.target || "").replace(/_/g, " ").trim().toLowerCase();
        const objN = String(nxt.object || "").replace(/_/g, " ").trim().toLowerCase();
        if (!objN || objN === destN) nxt = { ...nxt, object: last || null };
      }
      if (nxt.action && nxt.action !== "failed" && !nxt.control) {
        if (nxt.action === "place" && nxt.target && nxt.target !== g.target) {
          goals.push(g);
          last = nxt.object || g.target;
          goals.push(nxt);
          if (nxt.target) last = nxt.target;
          i += 2;
          continue;
        }
        const same = !nxt.target || PRONOUNS.has(nxt.target) || nxt.target === g.target || nxt.object === g.target;
        if (same || (["drop", "pick", "touch", "look"].includes(nxt.action) && (!nxt.target || PRONOUNS.has(nxt.target) || nxt.target === g.target))) {
          g = { ...g, action: nxt.action, words: (g.words || seg) + " and " + segs[i + 1] };
          if (nxt.object) g.object = nxt.object;
          if (nxt.action === "place") { g.target = nxt.target; g.object = nxt.object || g.object || last || null; }
          goals.push(g);
          if (g.action === "place") { if (g.object && !PRONOUNS.has(g.object)) last = g.object; }
          else if (g.target && !PRONOUNS.has(g.target)) last = g.target;
          i += 2;
          continue;
        }
      } else if (nxt.action === "failed" || nxt.error) {
        errors.push(nxt.error || ("parse failed: '" + segs[i + 1] + "'"));
        g = { ...g, action: "failed", error: nxt.error };
        goals.push(g);
        failed.push(nxt);
        i += 2;
        continue;
      }
    }
    if (!isGo && g.action && g.action !== "failed") {
      if (!g.target && last) g = { ...g, target: last };
      if (g.target) last = g.object || g.target;
    }
    goals.push(g);
    i += 1;
  }
  return { goals, errors, failed, segments: segs, words: src };
}

const UNITS = new Set(["s", "sec", "secs", "second", "seconds"]);
const DEGW = new Set(["\u00b0", "deg", "degs", "degree", "degrees"]);
const DIRS = { forward: [0, 1], fwd: [0, 1], ahead: [0, 1], back: [0, -1], backward: [0, -1], backwards: [0, -1],
  left: [-1, 0], right: [1, 0], up: [0, 1], down: [0, -1] };
/** Tail words of a stick or trigger: numbers, 'for N s', 'until near X', angles '30\u00b0', direction words. */
function readTail(rest) {
  const out = { nums: [], words: [], forT: null, until: null, angle: null, dirs: [] };
  for (let i = 0; i < rest.length; i++) {
    const t = rest[i].toLowerCase();
    const n = num(t);
    if (t === "for" && i + 1 < rest.length && num(rest[i + 1]) !== null) {
      out.forT = num(rest[i + 1]); i++;
      if (i + 1 < rest.length && UNITS.has(rest[i + 1].toLowerCase())) i++;
      continue;
    }
    if (t === "until") {
      const ws = rest.slice(i + 1).map((x) => x.toLowerCase()).filter((x) => !["near", "at", "reach", "reaching", "the", "my", "i", "am", "i'm", "to"].includes(x));
      if (ws[0]) out.until = { near: ws[0] };
      break;
    }
    const dm = /^(-?\d+(?:\.\d+)?)(\u00b0|deg|degs|degrees)$/.exec(t);
    if (dm) { out.angle = Number(dm[1]); continue; }
    if (n !== null && i + 1 < rest.length && DEGW.has(rest[i + 1].toLowerCase())) { out.angle = n; i++; continue; }
    if (n !== null) { out.nums.push(n); continue; }
    if (DIRS[t]) { out.dirs.push(t); continue; }
    if (UNITS.has(t)) continue;
    out.words.push(t);
  }
  return out;
}

/** Parse her pad words into structured inputs. Returns {inputs, errors}. Never throws. */
/* ASTRA_SELF_STROKE (affective_touch_pkg): "X self <part> stroke|pat" carries the motion word. Off until the page
 * says the switch is "1" (setPadSelfStroke(true)); off, the parse is exactly as before. */
let _selfStroke = false;
export function setPadSelfStroke(on) { _selfStroke = on === true; }

/* ASTRA_TOUCH_PART_ROUTE (Wren, 18 Nov 2026, planned with Astra): the page's own parse sends "x chest" / "x left palm" to
 * her own body (touch_self), the same words the server reads. Body part wins over a room thing of the same name; a part
 * with no side takes the default side; said once. Off until the page says the switch is "1" (setPadPartRoute(true)). */
let _partRoute = false, _routeTold = false;
export function setPadPartRoute(on) { _partRoute = on === true; }
const ROUTE_PARTS = ["forehead", "cheek_left", "cheek_right", "chin", "neck", "chest", "belly", "hip_left", "hip_right", "thigh_left", "thigh_right", "knee_left", "knee_right", "upper_arm_left", "upper_arm_right", "forearm_left", "forearm_right", "hand_left", "hand_right", "palm_left", "palm_right"];
const ROUTE_ALIAS = { face: "cheek_right", cheek: "cheek_right", head: "forehead", throat: "neck", breast: "chest", stomach: "belly", tummy: "belly", gut: "belly", abdomen: "belly", hip: "hip_right", thigh: "thigh_right", knee: "knee_right", arm: "forearm_left", forearm: "forearm_left", hand: "hand_left", palm: "palm_left", upper_arm: "upper_arm_left", back_of_hand: "hand_left" };
/** Her word (and a left/right she wrote) -> a SELF_PARTS key, or null. A side she wrote picks the part's side. */
export function routePartKey(word, side) {
  let b = String(word || "").toLowerCase().replace(/[\s-]+/g, "_");
  if (!b) return null;
  if (ROUTE_PARTS.indexOf(b) < 0 && !(b in ROUTE_ALIAS) && b.endsWith("s") && (ROUTE_PARTS.indexOf(b.slice(0, -1)) >= 0 || (b.slice(0, -1) in ROUTE_ALIAS))) b = b.slice(0, -1);
  const sd = side === "left" || side === "right" ? side : null;
  if (sd && ROUTE_PARTS.indexOf(b + "_" + sd) >= 0) return b + "_" + sd;
  if (ROUTE_PARTS.indexOf(b) >= 0) return b;
  if (b in ROUTE_ALIAS) { const k = ROUTE_ALIAS[b]; return sd && /_(left|right)$/.test(k) ? k.replace(/_(left|right)$/, "_" + sd) : k; }
  return null;
}
/** The one plain line, once per page session; "" afterwards. */
export function routeNote(inp) {
  if (!inp || !inp.routed || _routeTold) return "";
  _routeTold = true;
  return "; '" + inp.routed + "' was sent to my own body, as a touch of my " + String(inp.part).replace(/_/g, " ") + ": a body-part word goes to my own body first ('touch my <part>' says the same); a room thing with that name is reached with hand_contact <id>";
}

/** ASTRA_PAD_HOLD: whether a catalogue thing can be lifted (!rooted && weightKg <= 5).
 *  null = no profile (reach instead); "too heavy"; true = lift. */
export function holdLift(thing) {
  if (!thing) return null;
  if (thing.rooted || !(Number(thing.weightKg) <= 5)) return "too heavy";
  return true;
}

/** ASTRA_PAD_HOLD branch for R1: flower pick first; else lift / too-heavy / reach. */
export function grabHoldDecision(uses, padHold, lift) {
  if ((uses || []).includes("pick")) return { path: "pick" };
  if (padHold) {
    if (lift === "too heavy") return { path: "too-heavy" };
    if (lift === true) return { path: "carry" };
    return { path: "reach-why" };
  }
  return { path: "reach" };
}

/** A take on a liftable thing with pad_hold closes the grip on contact.
 *  A feel-only hand_contact / touch does not. holdIntent is a pick-up
 *  request (world.take, or a touch issued when this turn asked to pick
 *  that thing up): the grip still closes even if the motor verb was touch. */
export function takeShouldCarry(padHold, lift, isHandContact, holdIntent) {
  if (!padHold) return false;
  if (lift !== true) return false;
  if (holdIntent) return true;
  if (isHandContact) return false;
  return true;
}

export function parsePad(text) {
  const inputs = [], errors = [];
  let src = String(text == null ? "" : text).trim();
  src = src.replace(/^\s*(?:pad|controller|gamepad)\b[:\s]*/i, "");
  const segs = src.split(/\s*(?:,|;|\bthen\b)\s*/i).filter(Boolean);
  for (const seg of segs) {
    if (inputs.length >= PAD_LIMITS.maxInputs) { errors.push("more than " + PAD_LIMITS.maxInputs + " inputs; the rest were not read"); break; }
    const r = parseSegment(seg);
    if (r.error) errors.push(r.error); else inputs.push(r.input);
  }
  if (!segs.length) errors.push("no input given");
  return { inputs, errors };
}

function parseSegment(seg) {
  const w = seg.trim().split(/\s+/);
  let mode = "press";
  const head0 = w[0].toLowerCase();
  if (["hold", "press", "tap", "release"].includes(head0)) { mode = head0 === "tap" ? "press" : head0; w.shift(); }
  if (!w.length) return { error: "'" + seg + "': no control named" };
  const tok = w[0].toLowerCase();
  const parts = (SHORTHAND[tok] || tok).split("+");
  const ctrls = parts.map((p) => ALIAS[p] || null);
  if (ctrls.some((c) => !c)) return { error: "'" + w[0] + "' is not a control on the pad" };
  const main = ctrls[ctrls.length - 1];
  const withs = ctrls.slice(0, -1);
  const rest = w.slice(1);
  const input = { c: main, mode, with: withs };
  // numbers in the order written
  const nums = [];
  const words = [];
  for (const t of rest) { const v = num(t); if (v !== null) nums.push(v); else words.push(t.toLowerCase()); }
  /* v2: a stick or trigger with no time stays HELD (60 fps on the page) until she changes or releases it,
   * O, put_down, a condition ('until near door'), an angle ('rs left 30\u00b0') or her next body action. */
  if (STICKS.has(main)) {
    if (mode === "release") { input.mode = "release"; return { input }; }
    const tl = readTail(rest);
    input.mode = "axis";
    if (tl.dirs.length) {
      const mag = clamp(Math.abs(tl.nums[0] ?? 1), 0, 1);
      let x = 0, y = 0;
      for (const d of tl.dirs) { x += DIRS[d][0]; y += DIRS[d][1]; }
      input.x = clamp(x * mag, -1, 1); input.y = clamp(y * mag, -1, 1);
    } else {
      input.x = clamp(tl.nums[0] ?? 0, -1, 1);
      input.y = clamp(tl.nums[1] ?? 0, -1, 1);
    }
    if (tl.angle !== null && main === "RS") {
      if (!tl.dirs.length && input.x === 0 && input.y === 0) input.x = tl.angle < 0 ? -1 : 1;
      input.angle = Math.min(360, Math.abs(tl.angle));
    }
    const t = tl.forT ?? (tl.dirs.length ? null : (tl.nums[2] ?? null));
    input.t = t === null ? null : clamp(t, 0.1, PAD_LIMITS.maxSeconds);
    if (tl.until && ident(tl.until.near)) input.until = { near: tl.until.near };
  } else if (TRIGGERS.has(main)) {
    const tl = readTail(rest);
    input.mode = mode === "release" ? "release" : "axis";
    input.v = mode === "release" ? 0 : clamp(tl.nums[0] ?? 1, 0, 1);
    const t = tl.forT ?? (tl.nums[1] ?? null);
    input.t = mode === "release" || t === null ? null : clamp(t, 0.1, PAD_LIMITS.maxSeconds);
  } else {
    if (nums.length) input.t = clamp(nums[0], 0.1, PAD_LIMITS.maxHoldSeconds);
    if (TARGETED.has(main) || withs.some((c) => TARGETED.has(c))) {
      const hand = words.find((x) => x === "left" || x === "right");
      if (hand) input.hand = hand;
      const stripped = stripActionVerbs(words.filter((x) => x !== "left" && x !== "right" && x !== "either"), main, withs);
      const others = stripped.words;
      if (stripped.release) input.mode = "release";
      if (others[0] === "self") {
        input.self = true;
        if (others[1] && ident(others[1])) input.part = others[1];
        else return { error: "'" + seg + "': self needs a body part" };
        if (_selfStroke && (others[2] === "stroke" || others[2] === "pat")) input.motion = others[2];   // ASTRA_SELF_STROKE
      } else if (others[0]) {
        const _rk = _partRoute ? routePartKey(others[0], hand) : null;   // ASTRA_TOUCH_PART_ROUTE
        if (_rk) {
          input.self = true; input.part = _rk; input.routed = others[0];
          if (hand && /_(left|right)$/.test(_rk)) delete input.hand;
        } else {
          if (!ident(others[0])) return { error: "'" + others[0] + "' is not a thing name" };
          input.arg = others[0];
        }
      }
    }
  }
  // combos of a trigger with a stick: r2+ls x y s carries the trigger amount at 1
  return { input };
}

/** Seconds an input occupies in the sequence. */
export function inputSeconds(inp) {
  if (!inp) return 0;
  if (inp.mode === "axis") return inp.t == null ? 0 : inp.t;   // held: set, then the sequence moves on
  if (inp.mode === "release") return 0.25;
  if (inp.with && inp.with.length) {
    if (inp.t) return inp.t;
    return inp.with.includes("L1") ? 5.5 : (inp.with.includes("L2") ? 5 : 1);
  }
  if (inp.mode === "hold") return inp.t || 0.3;   // a hold with no time stays held after the op; the op itself moves on
  if (inp.c === "X" || inp.c === "R1" || inp.c === "SQ") return 0.4;
  if (inp.c === "TRI") return 0.9;
  if (["UP", "DOWN", "LEFT", "RIGHT"].includes(inp.c)) return 1.6;
  return 0.3;
}

/** Validate structured inputs (from the server) and lay them on a timeline capped at maxSeconds. */
export function planPad(inputs) {
  const steps = [];
  const notes = [];
  let t = 0;
  for (const raw of (Array.isArray(inputs) ? inputs : []).slice(0, PAD_LIMITS.maxInputs)) {
    if (!raw || !CONTROLS.has(raw.c)) { notes.push("an input with no known control was skipped"); continue; }
    const inp = { ...raw, with: Array.isArray(raw.with) ? raw.with.filter((c) => CONTROLS.has(c)) : [] };
    let d = inputSeconds(inp);
    if (t + d > PAD_LIMITS.maxSeconds) {
      d = Math.max(0, PAD_LIMITS.maxSeconds - t);
      notes.push("the sequence was cut at " + PAD_LIMITS.maxSeconds + " s");
      if (d <= 0) break;
    }
    steps.push({ start: t, dur: d, inp });
    t += d;
  }
  return { steps, total: t, notes };
}

/**
 * Plays a plan. Each frame: step(dt) -> {axes, begin:[step], end:[step], done}.
 * axes: {lx, ly, rx, ry, l2, r2} from the inputs active now (sticks/triggers/combos).
 */
export class PadRunner {
  constructor(plan) { this.plan = plan; this.t = 0; this.done = !plan.steps.length; this._begun = new Set(); this._ended = new Set(); }
  step(dt) {
    const out = { axes: { lx: 0, ly: 0, rx: 0, ry: 0, l2: 0, r2: 0, kx: 0, ky: 0 }, begin: [], end: [], done: false };
    if (this.done) { out.done = true; return out; }
    this.t += Math.max(0, dt);
    this.plan.steps.forEach((s, i) => {
      if (this.t >= s.start && !this._begun.has(i)) { this._begun.add(i); out.begin.push(s); }
      const active = this.t >= s.start && this.t < s.start + s.dur;
      if (active) {
        const p = s.inp;
        if (p.mode === "axis") {
          if (p.c === "LS") { out.axes.lx = p.x; out.axes.ly = p.y; }
          if (p.c === "RS" && p.with.includes("R3")) { out.axes.kx = p.x; out.axes.ky = p.y; }   // look: head and eyes
          else if (p.c === "RS") { out.axes.rx = p.x; out.axes.ry = p.y; }
          if (p.c === "L2") out.axes.l2 = p.v;
          if (p.c === "R2") out.axes.r2 = p.v;
          if (p.with.includes("R2")) out.axes.r2 = 1;
          if (p.with.includes("L2")) out.axes.l2 = Math.max(out.axes.l2, 0.6);
        }
      }
      if (this.t >= s.start + s.dur && !this._ended.has(i)) { this._ended.add(i); out.end.push(s); }
    });
    if (this.t >= this.plan.total) { this.done = true; out.done = true; }
    return out;
  }
}

/** Ground speed from a left stick and the right trigger. */
export function stickSpeed(lx, ly, r2) {
  const mag = Math.min(1, Math.hypot(lx || 0, ly || 0));
  const top = PAD_LIMITS.walk + (PAD_LIMITS.run - PAD_LIMITS.walk) * clamp(r2 || 0, 0, 1);
  return mag * top;
}

function deg(rad) { return Math.round(((rad * 180 / Math.PI) % 360 + 360) % 360); }
function m(v) { return (Math.round(v * 100) / 100).toFixed(2); }

/**
 * The body side. deps (all optional except loco):
 *   loco            Locomotion (setPad, pos, yaw, speed, goTo)
 *   setPose(id|null), poseId(), setBend(v), clearBend()
 *   look(yawDeg, pitchDeg) / lookCentre()
 *   reticle() -> {id, distance} | null       what is at the centre of her own-eyes view
 *   handContact(id, hand, origin) -> bool    the hand_contact path (awake-only rule lives there and on the server)
 *   touchSelf(part, hand, origin) -> bool
 *   take(id, origin) -> bool, usesOf(id) -> [verb], useThing(verb, id, origin) -> bool, drop(origin)
 *   place(id, origin) -> said, destKind(id) -> {kind, topH, ...}   locative place onto a surface
 *   cancel()        ends the current reach / walk intent
 *   endUse()        stands up from furniture
 *   awake() -> bool canStandJump() -> bool
 *   where() -> string   plain position fact
 *   eyesSnapshot() -> string fact
 *   lookClosely() -> string fact             TOUCHPAD (ASTRA_BODY_PAD_VISION; the page checks the switch)
 *   motion() -> bool                         ASTRA_BODY_PAD_MOTION is on
 *   now() -> ms
 * v2 goals and interrupts (all optional; without them goals say they cannot be placed):
 *   resolvePlace(words) -> {id|null, label, x, z, r} | null   a thing id or a named place (outside, door, bedroom)
 *   knownPlaces() -> [names]
 *   navTo(x, z) -> bool          the page's own walk planner (routes through the door), false = no route
 *   routeLeft(x, z) -> metres    along the planned route
 *   distanceTo(id) -> metres | null
 *   urges() -> [{appetite, insistence}]   speaking() -> {who, at} | null
 */
/* ASTRA_STOP_JUMPS_QUEUE (Wren, 16 Nov 2026; Astra's design): which pad ops jump the page queue, and who a stop
 * is from. "stop" = O / stop / circle / drop goal; "goal" = a go goal (a change of course when one is running). */
export function padJumpKind(item) {
  const inp = item ? item.inputs : null;
  if (Array.isArray(inp)) { if (inp.some((i) => i && String(i.c || "").toUpperCase() === "O")) return "stop"; }
  else if (typeof inp === "string" && /^\s*(?:o|stop|circle)\s*$/i.test(inp)) return "stop";
  const g = item && item.goal && typeof item.goal === "object" ? item.goal : typeof inp === "string" ? parseGoal(inp) : null;
  if (g && g.control === "drop") return "stop";
  if (g && !g.control) return "goal";
  return null;
}
/* Jasper, Astra herself, and unknown or system stops land at once (a safety stop is never delayed). */
export function stopAtOnce(item) {
  const by = String((item && item.by) || ""), src = String((item && item.source) || "");
  if (by) return /^(?:jasper|astra|system|safety)\b/i.test(by);   // a named sender: Jasper or Astra at once, anyone else buffered
  return !src || /^(?:astra|system|safety|unknown|external_command|jasper)|astra_choice|mind_beat/i.test(src);
}
export function stopSourceLabel(item) {
  const by = item && item.by ? String(item.by) : "";
  if (by) return by;
  const src = String((item && item.source) || "");
  if (/astra_choice|beat|astra/i.test(src)) return "me (my own choice)";
  if (/wren/i.test(src)) return "Wren";
  if (/jasper/i.test(src)) return "Jasper";
  if (/external_command/i.test(src)) return "an outside command";
  return "the system";
}

/** Whether a go-and-pick (or touch) that is waiting in state "acting" may
 *  release the next following goal. The wait polls seekBusy; a settled hold
 *  of the goal target (classic take or a unified-slot / carried grip) also
 *  counts as finished, as does the 20 s safety timeout for a touch. Pure.
 *  For a pick (requireHold), only a settled hold, or an explicit finished
 *  failed take with no live seek, releases the wait. A timeout or a quiet
 *  seek must not start a following place with empty hands (19:28: the 20 s
 *  clock released "go desk and place", which cancelled the still-running
 *  take and then refused). */
export function actingPickDone({ seekBusy, holdingTarget, actStarted, now, timeoutMs, requireHold, takeFailed }) {
  if (holdingTarget) return true;
  if (requireHold) {
    if (takeFailed && !seekBusy) return true;
    return false;
  }
  if (!seekBusy) return true;
  const t = Number(timeoutMs) > 0 ? Number(timeoutMs) : 20000;
  if (actStarted != null && now - actStarted > t) return true;
  return false;
}


/** Whether a step needs the hand to already hold its target (drop, place, put_down). */
export function stepNeedsHeld(action) {
  const a = String(action || "").toLowerCase().replace(/\s+/g, "_");
  return a === "drop" || a === "place" || a === "put_down" || a === "putdown";
}

/**
 * One hand-dependency gate for every path (pad follower, vessel intents,
 * ActionQueue, world_pad). A step that needs the target in the hand:
 *   - runs when the slot actually holds it,
 *   - waits while a take/pick/mount is still pending,
 *   - honestly fails if the take gave up or never started, and never
 *     reports "done" with empty hands.
 * heldId must be the live slot (carried kind), never a "pick started" flag.
 */
export function handDependencyGate({ want, heldId, takePending, takeGivenUp } = {}) {
  const held = heldSlotId(heldId);
  const raw = want == null ? "" : String(want).trim();
  const need = (!raw || raw === "it" || /^(?:this|that|them|one)$/i.test(raw))
    ? (held || raw)
    : raw.replace(/^(?:the|a|an)\s+/i, "").replace(/\s+/g, "_");
  if (held && (!need || need === "it" || held === need || held === raw
      || held.replace(/_/g, " ") === raw.replace(/_/g, " "))) {
    return { run: true, wait: false, fail: false, reason: "holding", heldId: held };
  }
  if (takePending && !takeGivenUp) {
    return { run: false, wait: true, fail: false, reason: "taking first", heldId: held || "" };
  }
  const why = takeGivenUp
    ? "the take did not leave it in the hands; nothing is in the hands"
    : "nothing is in the hands";
  return { run: false, wait: false, fail: true, reason: why, heldId: held || "" };
}

export function createPadBody(deps) {
  const d = deps || {};
  const now = () => (d.now ? d.now() : Date.now());
  const st = { runner: null, origin: {}, lines: [], heldUntil: 0, crouched: false, sitting: false, gesture: null,
    jump: null, lift: 0, look: { yaw: 0, pitch: 0, on: false }, lastLine: "", lastAt: 0, driving: false, bend: 0,
    grabbed: null, lastPlanNotes: [],
    hold: { LS: null, RS: null, LOOK: null, L2: null, R2: null }, goal: null, lastGoal: null, lastArrived: null,
    stops: [], stopRec: null,   // ASTRA_STOP_LOG
    events: [], evSeq: 0, lastEvAt: -1e12, seen: new Set(), urgeOver: new Set(), heardAt: 0, wasMoving: false, stick: { x: 0, y: 0 } };

  const pose = () => (d.poseId ? d.poseId() : null);
  const motionOn = () => !!(d.motion && d.motion());
  const say = (line) => { st.lines.push(line); st.lastLine = line; st.lastAt = now(); };
  const label = (inp) => {
    const w = inp.with && inp.with.length ? inp.with.join("+") + "+" : "";
    const pre = inp.mode === "hold" ? "hold " : inp.mode === "release" ? "release " : "";
    return pre + w + inp.c;
  };
  function arrivalDistance(id) {
    if (!id || !d.distanceTo) return null;
    const n = d.distanceTo(id);
    return (n != null && isFinite(n)) ? n : null;
  }
  function markArrived(g) {
    const id = (g && g.place && (g.place.label || g.place.id)) || (g && g.target);
    if (!id) return;
    const dist = arrivalDistance((g.place && g.place.id) || id);
    st.lastArrived = { id, distance: dist, at: now() };
  }
  function aimAtNearId(id) {
    // Always log the angle and the result at the source (ran, skipped, or failed).
    if (!id) {
      event("look", "automatic look-down: skipped (no target)", true);
      return null;
    }
    try {
      const dist = arrivalDistance(id);
      const arrived = { id, distance: dist };
      const r = d.reticle ? d.reticle() : null;
      if (!shouldAimAtArrived(r, arrived)) {
        let why;
        if (dist == null || !isFinite(dist)) why = "skipped (no distance to " + id + ")";
        else if (dist > NEAR_M || dist < 0) why = "skipped (" + id + " is " + Number(dist).toFixed(2) + " m, too far)";
        else if (r && r.id && String(r.id) === String(id)) why = "skipped (" + id + " already in the reticle)";
        else why = "skipped at " + id;
        event("look", "automatic look-down: " + why, true);
        return null;
      }
      const plan = aimPlan(dist, { lookPitchCap: PAD_LIMITS.lookPitch });
      if (!plan || !plan.ok) {
        const need = plan && plan.needDeg != null ? plan.needDeg + " degrees needed" : "no angle";
        const reason = (plan && plan.reason) || "no plan";
        event("look", "automatic look-down: failed at " + id + " (" + reason + ", " + need + ")", true);
        return plan;
      }
      st.look.pitch = -plan.lookPitch;
      st.look.on = true;
      if (d.look) d.look(st.look.yaw, st.look.pitch);
      else event("look", "automatic look-down: " + plan.lookPitch + " degrees at " + id + " (d.look missing)", true);
      if (plan.lean && d.setBend) d.setBend(Math.min(1, 0.3 + plan.eyeDrop));
      if (d.look) event("look", "automatic look-down: " + plan.lookPitch + " degrees at " + id + " (d.look)", true);
      return plan;
    } catch (err) {
      const msg = (err && err.message) ? err.message : "error";
      event("look", "automatic look-down: failed at " + id + " (" + msg + ")", true);
      return null;
    }
  }
  const targetOf = (inp) => {
    const arg = inp.arg && isActionVerb(inp.c, inp.with, inp.arg) ? "" : inp.arg;
    if (arg) {
      aimAtNearId(arg);
      return { id: arg, named: true };
    }
    let r = d.reticle ? d.reticle() : null;
    const arrived = st.lastArrived && {
      id: st.lastArrived.id,
      distance: st.lastArrived.distance != null ? st.lastArrived.distance : arrivalDistance(st.lastArrived.id),
    };
    // Aim at a near leftover arrival when the reticle is empty or already
    // names a different thing (23:21 wardrobe vs the ball at her feet).
    if (shouldAimAtArrived(r, arrived)) {
      const plan = aimAtNearId(arrived.id);
      if (plan && plan.ok) r = d.reticle ? d.reticle() : null;
    }
    return graspFromReticle(r && r.id ? r : null, arrived && arrived.id);
  };

  const anyHold = () => Object.values(st.hold).some(Boolean);
  const goalLive = () => !!(st.goal && (st.goal.state === "moving" || st.goal.state === "paused" || st.goal.state === "blocked" || st.goal.state === "acting"));
  function held() { return now() < st.heldUntil || anyHold() || goalLive(); }
  function putDown() { st.heldUntil = 0; clearHolds(); if (goalLive()) endGoal("dropped", "the controller was put down"); }
  function clearHolds() { for (const k of Object.keys(st.hold)) st.hold[k] = null; }

  /* Plain-fact prompts raised while she moves. Not her words; nothing here stops her. */
  function event(kind, text, force) {
    const t = now();
    if (!force && t - st.lastEvAt < PAD_LIMITS.eventGapMs) return false;
    st.lastEvAt = t; st.evSeq += 1;
    st.events.push({ seq: st.evSeq, kind, text, at: t });
    if (st.events.length > 12) st.events.shift();
    st.lastLine = text; st.lastAt = t;
    return true;
  }
  function eventsSince(seq) { return st.events.filter((e) => e.seq > (seq || 0)).map((e) => ({ ...e })); }

  /* ---------------- goals ---------------- */
  const quoteReason = (g) => (g.reason ? "your reason was: " + g.reason : "no reason was given; your goal was: " + g.words);
  /* repeat_fix_r18 (ASTRA_PAD_TRUE_USE, only "1"; Jasper t1021u): a goal with a use walks straight to that use's spot; a
   * place that is also a thing with that use (the door) does it; a route that ends where the floor ends says so with the
   * straight distance; blocked lines give the straight distance too. Off: tu() is false and nothing here runs. */
  const tu = () => !!(d.trueUse && d.trueUse());
  function tuPlace(place, action, words) {
    let p = place;
    if (!p.id && d.thingFor) { const t = d.thingFor(words, action); if (t) p = { ...t, label: place.label }; }
    if (!p.id || !action || ["touch", "pick", "look", "fill"].indexOf(action) >= 0 || !d.useSpot) return p;
    const sp = d.useSpot(action, p.id);
    return sp ? { ...p, x: sp.x, z: sp.z, r: 0.35, centre: { x: p.x, z: p.z }, spotFor: action, spotOff: sp.offFloorM || 0 } : p;
  }
  /* body_fix_r20 (Jasper t1035u; each only "1"). ASTRA_PAD_CLOSE_STOP: a goal to a thing (no use spot) arrives when she is
   * within 0.35 m of its own surface on the floor (a lamp or the chair: its radius + 0.15 m from its centre) and
   * within the old 0.8 m of its centre, so never farther than before; the route-end rule still ends a walk where the floor ends. ASTRA_PAD_FACE_TURN: on arrival at a thing, if
   * she is more than 6 degrees off facing it, she turns in place toward it (stopped first, then up to 120 degrees a
   * second) with its own short deadline; then the action runs unchanged. A turn that runs out of time is said as a fact
   * and the action still runs; her stick still takes over at once. Off: both false and goalFrame runs as before. */
  const FACE = { startDeg: 6, doneDeg: 3, baseS: 0.8, rateDeg: 90, maxS: 3 };
  const closeOn = () => !!(d.closeStop && d.closeStop());
  const stanceOn = () => !!(d.stanceFix && d.stanceFix());   // pad_stance_fix_pkg (ASTRA_PAD_STANCE_FIX)
  const faceOn = () => !!(d.faceTurn && d.faceTurn());
  function faceErr(g) {   // degrees to turn (+ right) to face the thing's centre, or null
    const lo = d.loco; if (!lo || !lo.pos || !g.place.id) return null;
    const p = d.resolvePlace ? d.resolvePlace(g.place.id) : null; const c = p || g.place.centre || g.place;
    if (Math.hypot(c.x - lo.pos.x, c.z - lo.pos.z) < 0.05) return null;
    let e = Math.atan2(c.x - lo.pos.x, c.z - lo.pos.z) - (lo.yaw || 0);
    while (e > Math.PI) e -= 2 * Math.PI;
    while (e < -Math.PI) e += 2 * Math.PI;
    return e * 180 / Math.PI;
  }
  function arriveFace(g) {
    const lo = d.loco;
    if (!faceOn() || !g.place.id || g.place.spotFor || !lo || !lo.setPad) return arrive(g);
    const e = faceErr(g);
    if (e == null || Math.abs(e) <= FACE.startDeg) return arrive(g);
    if (lo.goTo) lo.goTo(lo.pos.x, lo.pos.z);
    g.facing = { t: 0, e0: e, max: Math.min(FACE.maxS, FACE.baseS + Math.abs(e) / FACE.rateDeg) };
  }
  function faceFrame(g, dt) {
    const lo = d.loco, f = g.facing;
    f.t += dt;
    const e = faceErr(g);
    if (e == null || Math.abs(e) <= FACE.doneDeg || f.t >= f.max) {
      if (lo.setPad) lo.setPad(null);
      if (lo.goTo) lo.goTo(lo.pos.x, lo.pos.z);
      g.facing = null;
      if (e != null && Math.abs(e) > FACE.doneDeg)
        g.faceNote = "the turn to face " + g.place.label + " stopped after " + f.t.toFixed(1) + " s, " + Math.round(Math.abs(e)) + " degrees off (it was " + Math.round(Math.abs(f.e0)) + ")";
      return arrive(g);
    }
    if (!lo.pad) {
      if (lo.state === "walk" || lo.state === "start") return;   // still walking: the turn starts once her feet have stopped
      lo.speed = 0;   // stopped where she stands (the stop step's speed is only its animation): no slide when the stick layer takes over
    }
    lo.setPad({ x: 0, y: 0, turn: Math.sign(e) * Math.max(0.25, Math.min(1, Math.abs(e) / 40)), maxSpeed: 0 });
  }
  function holdingNow(id) {
    const want = heldSlotId(id);
    const slot = _slotIdNow();
    if (want && slot && (slot === want
        || slot.replace(/_/g, " ") === String(id || "").replace(/_/g, " "))) return true;
    if (!want) return false;
    try { if (d.holding && (d.holding(want) || d.holding(id))) return true; } catch (_) {}
    return false;
  }
  function finishAlreadyHeldTake(goal, place) {
    const held = _slotIdNow() || heldSlotId(goal.object || goal.target);
    const sameTake = goalLive() && (st.goal.action === "pick" || st.goal.action === "take")
      && heldSlotId(st.goal.target || st.goal.object) === heldSlotId(goal.object || goal.target);
    say("already holding the " + speechName(held) + "; no walk, the take is done");
    if (sameTake) { endGoal("done", "already holding"); return; }
    if (goalLive()) endGoal("replaced", "already holding; a new goal was set");
    st.goal = { words: goal.words, target: goal.target, action: goal.action || "pick",
      object: held || goal.object || goal.target, reason: goal.reason || null,
      place: place || { id: held, label: held || "it", x: 0, z: 0 },
      state: "acting", started: now(), actStarted: now(), best: 0, bestAt: now(),
      blocked: false, left: 0, eta: 0, reT: 0, seen: new Set() };
    endGoal("done", "already holding");
  }
  function startGoal(goal) {
    if (goal.control === "drop") {
      if (!goalLive()) { say("drop goal: there is no goal set"); return; }
      endGoal("dropped", "dropped with 'drop goal'"); say("drop goal: dropped");
      return;
    }
    if (goal.control === "resume") {
      const g = st.goal;
      if (!g || !(g.state === "paused" || g.state === "blocked")) { say("resume: no paused goal"); return; }
      st.hold.LS = null; st.hold.RS = null;
      if (d.loco && d.loco.setPad) d.loco.setPad(null);
      g.facing = null;   // body_fix_r20
      const ok = d.navTo ? d.navTo(g.place.x, g.place.z, g.place.id) : false;
      g.state = ok ? "moving" : "blocked"; g.bestAt = now(); g.bestT = g.bodyT || 0; g.best = Infinity; g.blocked = !ok;
      say("resume: " + (ok ? "going on to " + g.place.label : "still no route to " + g.place.label));
      return;
    }
    if (goal.action === "drop" && !String(goal.target || "").trim()) {
      const heldId = dropHeldId(goal.object, _slotIdNow());
      if (!heldId) { say("drop: nothing in the hands"); return; }
      goal.object = heldId;
      const r = d.drop ? d.drop(Object.assign({}, st.origin || {}, { object: heldId })) : null;
      const outcome = d.lastOutcome ? d.lastOutcome() : "";
      const res = arrivalDropReceipt(heldId, r, outcome, st.grabbed, heldId);
      if (!arrivalDropFailed(outcome)) st.grabbed = null;
      say(res || ("dropped " + speechName(heldId)));
      return;
    }
    if ((goal.action === "pick" || goal.action === "take") && holdingNow(goal.object || goal.target)) {
      const heldPlace = d.resolvePlace ? d.resolvePlace(goal.target) : null;
      finishAlreadyHeldTake(goal, heldPlace);
      return;
    }
    let place = d.resolvePlace ? d.resolvePlace(goal.target) : null;
    if (place && tu() && goal.action) place = tuPlace(place, goal.action, goal.target);   // repeat_fix_r18
    if (!place) {
      const known = d.knownPlaces ? d.knownPlaces().slice(0, 10).join(", ") : "";
      say("go: no thing or place called '" + goal.target + "' is known here" + (known ? " (known: " + known + ")" : "") + "; nothing moved");
      return;
    }
    /* A place or drop with empty hands and a pending or named pick-up must
     * take first. Starting the place walk calls cancel(), which stops a
     * leftover take (19:28). */
    if (stepNeedsHeld(goal.action) && !_slotIdNow()) {
      const liveTake = !!(d.seekBusy && d.seekBusy()) || !!(d.pendingPick && d.pendingPick());
      const obj = goal.object || (st.lastGoal && (st.lastGoal.action === "pick" || st.lastGoal.action === "take")
        && (st.lastGoal.target || (st.lastGoal.place && st.lastGoal.place.id))) || null;
      if (obj || liveTake) {
        const placeGoal = Object.assign({}, goal, { _fromQueue: true, object: obj || goal.object || null });
        if (goalLive() && st.goal && (st.goal.action === "pick" || st.goal.action === "take")
            && (st.goal.state === "acting" || st.goal.state === "moving")) {
          const q = st.goalQueue || [];
          if (!q.some((x) => x && x.action === goal.action && x.target === goal.target)) st.goalQueue = q.concat([placeGoal]);
          return;
        }
        const q = st.goalQueue || [];
        if (!q.some((x) => x && x.action === goal.action && x.target === goal.target)) st.goalQueue = [placeGoal].concat(q);
        if (liveTake) {
          const pickId = obj || (st.goal && st.goal.target) || null;
          const pickPlace = pickId && d.resolvePlace ? d.resolvePlace(pickId) : null;
          st.goal = { words: "pick up " + (pickId || "it"), target: pickId, action: "pick", object: pickId,
            reason: goal.reason || null, place: pickPlace || { id: pickId, label: pickId || "it", x: place.x, z: place.z },
            state: "acting", started: now(), actStarted: now(), best: Infinity, bestAt: now(), blocked: false,
            left: null, eta: null, reT: 0, seen: new Set() };
          event("goal", "waiting for pick to finish before the next goal", true);
          return;
        }
        if (obj) { startGoal({ words: "pick up " + obj, target: obj, action: "pick", object: obj, reason: goal.reason || null }); return; }
      }
    }
    /* ASTRA_GOAL_KEEP (11 Nov 2026): the same goal again while walking to it carries on (09:24-09:32 GMT she re-sent
     * "go crystal2 and pick" about every 20 s and each one restarted the walk: 1.6 m took 81 s). Off: unchanged. */
    if (goalLive() && d.goalKeep && d.goalKeep() && st.goal.state === "moving" && st.goal.target === goal.target
        && (st.goal.action || null) === (goal.action || null)) {
      const kl = d.routeLeft ? d.routeLeft(st.goal.place.x, st.goal.place.z) : null;
      say("goal kept: already on the way to " + st.goal.place.label + (kl != null ? ", " + m(kl) + " m left" : "")
        + (st.goal.action ? ", then " + st.goal.action : "") + "; nothing restarted. 'drop goal' ends it");
      return;
    }
    /* ASTRA_PAD_SEAT_KEEP (Wren, 11 Nov 2026, Jasper yes). 19:46-20:05 GMT "go bed sit" was sent about 50 times while
     * she sat on the bed; each one stood her up and sat her down again. Already on that seat in that pose: said, nothing moves. */
    { const s0 = d.seatKeep && d.seatKeep() && d.seatNow ? d.seatNow() : null;
      const same = s0 && goal.action && String(goal.action) === String(s0.verb)
        && (String(s0.id) === String(goal.target) || (place && place.id != null && String(place.id) === String(s0.id)));
      if (same && !(goalLive() && st.goal.state === "moving")) {
        say("already at " + String(s0.id).replace(/_/g, " ") + ": " + seatWord() + " already; nothing moved, the body stays as it is. A different goal or START stands it up");
        return;
      } }
    const lo0 = d.loco;
    const liveM0 = (place.id && d.distanceTo) ? d.distanceTo(place.id) : (lo0 && lo0.pos && place
      ? Math.hypot(place.x - lo0.pos.x, place.z - lo0.pos.z) : null);
    const left0 = d.routeLeft ? d.routeLeft(place.x, place.z) : null;
    /* Already-there is a live distance inside the arrive radius only.
     * routeLeft is not used: _padRouteLeft used to read loco.target, so a
     * standstill left ~0 while she was 4.06 m from the bed (wr_ubs63_place1
     * 18:51:41 "arrived at bed after 0 s (4.06 m from its centre)"). */
    const alreadyFace = (place && place.id === "bed") ? (typeof liveBedTopFace === "function" ? liveBedTopFace() : null)
      : (place && place.id === "desk") ? (typeof liveDeskTopFace === "function" ? liveDeskTopFace() : null)
      : (place && place.face) || null;
    const arriveR = arriveRadiusFor(place || {}, alreadyFace);
    const alreadyThere = alreadyAtByLiveDistance(liveM0, arriveR);
    const alreadyM = (liveM0 != null) ? liveM0 : left0;
    if (alreadyThere && !goal.action) {
      if (goalLive()) endGoal("replaced", "already at " + place.label);
      say("already at " + place.label + (alreadyM != null ? ", " + m(alreadyM) + " m" : "") + "; no walk was started");
      st.goal = { words: goal.words, target: goal.target, action: null, reason: goal.reason || null, object: goal.object || null, place,
        state: "moving", started: now(), best: 0, bestAt: now(), blocked: false, left: left0, eta: 0, reT: 0, liveM: liveM0, seen: new Set() };
      endGoal("done", "already at");
      return;
    }
    if (goalLive()) endGoal("replaced", "a new goal was set" + (st.origin && st.origin.label ? " by " + st.origin.label : ""));
    const keepHold = stepNeedsHeld(goal.action) && !!_slotIdNow();
    if (d.cancel && !keepHold) d.cancel();   // a new walk must not leave a previous take reaching; never drop a live hold to start a place
    if (st.sitting) { standUp(); }
    st.hold.LS = null; st.hold.RS = null;
    const lo = d.loco;
    if (lo && lo.setPad) lo.setPad(null);
    st.driving = false;
    const r0 = d.reticle ? d.reticle() : null;
    const g = { words: goal.words, target: goal.target, action: goal.action || null, reason: goal.reason || null, object: goal.object || null, place,
      state: "moving", started: now(), best: Infinity, bestAt: now(), blocked: false, left: null, eta: null, reT: 0,
      seen: new Set(r0 && r0.id ? [r0.id] : []) };
    st.goal = g;
    if (alreadyThere) {
      g.left = left0; g.liveM = (liveM0 != null && Number.isFinite(liveM0)) ? liveM0 : null;
      say("already at " + place.label + (alreadyM != null ? ", " + m(alreadyM) + " m" : "")
        + (g.action ? ", then " + g.action : "") + "; no walk was started");
      return arrive(g);
    }
    const ok = d.navTo ? d.navTo(place.x, place.z, place.id) : false;
    g.end = ok && d.routeEnd && d.routeEnd() ? routeEndOf(lo) : null;   // pad_route_end2_pkg
    const left = d.routeLeft ? d.routeLeft(place.x, place.z) : null;
    g.left = left;
    const liveM = (place.id && d.distanceTo) ? d.distanceTo(place.id) : (d.loco && d.loco.pos && place
      ? Math.hypot(place.x - d.loco.pos.x, place.z - d.loco.pos.z) : null);
    g.liveM = (liveM != null && Number.isFinite(liveM)) ? liveM : null;
    if (!ok) {
      g.state = "blocked"; g.blocked = true;
      say("goal set: \"" + g.words + "\"; no route to " + place.label + " from " + (d.where ? d.where() : "here") + ". 'go resume' tries again, 'drop goal' ends it");
      event("blocked", "no route to " + place.label + "; " + quoteReason(g), true);
      return;
    }
    const reportM = (g.liveM != null) ? g.liveM : left;
    const etaM = (left != null) ? left : reportM;
    say("goal set: \"" + g.words + "\" -> " + place.label + (reportM != null ? ", " + m(reportM) + " m" + (left != null && g.liveM != null && Math.abs(g.liveM - left) > 0.15 ? " (" + m(left) + " m of floor route to a stand)" : "") + ", about " + Math.round(etaM / PAD_LIMITS.cruise) + " s" : "")
      + (place.spotFor ? " (to its " + place.spotFor + " spot, by the floor route)" : "")
      + (g.action ? ", then " + g.action : "") + ". The body walks there by itself; a stick input takes over at once");
  }
  /** pad_route_end2_pkg: where the walker's planned route for this goal ends (its last waypoint), or null. */
  function routeEndOf(lo) {
    if (!lo) return null;
    const r = lo._route && lo._route.length ? lo._route[lo._route.length - 1] : lo.target;
    return r && Number.isFinite(r.x) && Number.isFinite(r.z) ? { x: r.x, z: r.z } : null;
  }
  /* ASTRA_BODY_MIDCORRECT (Astra, 16 Nov 2026): a mid-walk stop or redirect is a gentle, deliberate nudge, never a
   * dead halt: the walk eases out over a short step ahead (at most 0.35 m), and the receipt says why it stopped, where,
   * and what to do next, in unit 1's words ("not done"). The page passes midCorrect(); without it, as before. */
  const midOn = () => !!(d.midCorrect && d.midCorrect());
  function easeStop(lo) {
    if (!lo || !lo.goTo || !lo.pos) return;
    const sp = lo.speed || 0;
    if (midOn() && sp > 0.05) {
      const ahead = Math.min(0.35, sp * 0.4), yaw = lo.yaw || 0;
      lo.goTo(lo.pos.x + Math.sin(yaw) * ahead, lo.pos.z + Math.cos(yaw) * ahead);
    } else lo.goTo(lo.pos.x, lo.pos.z);
  }
  function correctionReceipt(g, state, why) {
    const where = d.where ? d.where() : "";
    const to = (g.place && g.place.label) || g.target || g.words;
    const next = state === "replaced" ? "now heading for the new goal"
      : state === "stopped" ? "try \"go " + to + "\" again, or choose another way"
      : "\"go resume\" walks on to " + to + ", or give a new goal";
    return "goal not done, " + state + " on the way: \"" + g.words + "\". Why: " + why + ". Where: " + (where || "where I stand") + (state === "dropped" ? shortOf(g) : "") + ". Next: " + next + ".";
  }
  /* After go-and-pick (or touch) arrives and starts the hand, wait for that
   * seek to finish before the next following goal. Starting "go desk" in the
   * same tick walked her off the ball while look-for-depth was still running.
   * Off when d.seekBusy is missing: same as before.
   * The wait is polled from goalFrame, which must also run while state is
   * "acting" (not only "moving"), or a finished pick never releases the next
   * goal. A settled hold of the goal target, by either path, also ends it. */
  function _slotIdNow() {
    try {
      const c = d && d.carrying && d.carrying();
      const id = heldSlotId(c);
      if (id) return id;
    } catch (_) {}
    return heldSlotId(st.grabbed);
  }
  function startArrivalPick(id) {
    const uses = d.usesOf ? d.usesOf(id) : [];
    const branch = grabHoldDecision(uses, !!(d.padHold && d.padHold()), d.canLift ? d.canLift(id) : null);
    if (branch.path === "pick" && d.useThing) return { ok: !!d.useThing("pick", id, st.origin), how: "pick" };
    if (branch.path === "too-heavy") return { ok: false, how: "pick", said: "too heavy" };
    if (branch.path === "carry" && d.carryThing) {
      const r = d.carryThing(id, st.origin) || {};
      /* A started take is not a hold. st.grabbed must follow the live slot
       * only, or a following place sees a false hold, calls cancel(), and
       * walks off with empty hands (wr_ubs47_place1 09:59:20–09:59:28). */
      if (r.ok && d.holding && d.holding(id)) st.grabbed = id;
      return { ok: !!r.ok, how: "pick", said: r.said };
    }
    const ok = d.take ? !!d.take(id, st.origin) : false;
    return { ok, how: "reach" };
  }
  function waitForSeek(g) {
    if (!g) return false;
    const busy = !!(d.seekBusy && d.seekBusy()) || !!(d.pendingPick && d.pendingPick());
    if (stepNeedsHeld(g.action)) {
      /* A verified place or drop leaves the hands empty on purpose; that is
       * not a failed place (wr_ubs63_place1 goal failed "nothing is in the
       * hands" after a place receipt). */
      const pr = d.lastPlaceResult ? d.lastPlaceResult() : null;
      if ((g.action === "place" && (g._placeOk || (pr && pr.landingOk))) ||
          (g.action === "drop" && g._placeOk)) return false;
      const givenUp = !!(d.takeGivenUp && d.takeGivenUp(g.object || g.target));
      const gate = handDependencyGate({
        want: g.object || g.target,
        heldId: _slotIdNow(),
        takePending: busy && !givenUp,
        takeGivenUp: givenUp,
      });
      if (gate.wait) {
        g.state = "acting";
        g.actStarted = g.actStarted || now();
        event("goal", "waiting for pick to finish before the next goal", true);
        return true;
      }
      if (gate.fail) {
        g._handGateFail = gate.reason;
        return false;
      }
      return false;
    }
    if (g.action !== "pick" && g.action !== "touch") return false;
    // A pick waits for a hold, even if the seek is not busy on this tick
    // (a take can start on the next frame). A touch still waits only while the seek is live.
    if (g.action === "touch" && !busy) return false;
    if (g.action === "pick" && !busy && !g.pickStarted) return false;
    g.state = "acting";
    g.actStarted = g.actStarted || now();
    event("goal", "waiting for " + g.action + " to finish before the next goal", true);
    return true;
  }
  function endGoal(state, why) {
    const g = st.goal;
    if (!g) return;
    const was = g.state;
    if (g.facing) { g.facing = null; if (d.loco && d.loco.setPad && !st.driving) d.loco.setPad(null); }   // body_fix_r20
    g.state = state; g.ended = now();
    if ((was === "moving" || was === "paused" || was === "blocked") && state !== "done") {
      event("goal", midOn() ? correctionReceipt(g, state, why) : "goal " + state + " (" + why + "): \"" + g.words + "\"", true);
      const lo = d.loco;
      if (lo && lo.goTo && !st.hold.LS) { if (midOn()) easeStop(lo); else lo.goTo(lo.pos.x, lo.pos.z); }
    }
    st.lastGoal = g; st.goal = null;
    if (state === "done") {
      markArrived(g);
      const nxt = (st.goalQueue || []).shift();
      if (nxt && !nxt.control) {
        if (stepNeedsHeld(nxt.action)) {
          const liveTake = !!(d.seekBusy && d.seekBusy()) || !!(d.pendingPick && d.pendingPick());
          const givenUp = !!(d.takeGivenUp && d.takeGivenUp(nxt.object || nxt.target));
          const gate = handDependencyGate({
            want: nxt.object || nxt.target,
            heldId: _slotIdNow(),
            takePending: liveTake && !givenUp,
            takeGivenUp: givenUp || (!liveTake && !!(g && (g.action === "pick" || g.action === "take") && state !== "done")),
          });
          if (gate.fail) {
            event("goal", "did not start " + nxt.action + ": " + gate.reason + (liveTake ? "" : " and the pick did not finish"), true);
            st.goalQueue = [];
          } else startGoal(Object.assign({}, nxt, { _fromQueue: true }));
        } else startGoal(Object.assign({}, nxt, { _fromQueue: true }));
      }
    } else if (state === "replaced") {
      /* a new startGoal already set the queue it wants */
    } else {
      st.goalQueue = [];
    }
  }
  function arriveTU(g) {   // repeat_fix_r18: what happened on arrival, each part measured or reported, nothing dropped
    const lo = d.loco;
    const id = g.place.id;
    const c = g.place.centre || g.place;
    const liveNow = (id && d.distanceTo) ? d.distanceTo(id) : null;
    const cM = (liveNow != null && Number.isFinite(liveNow)) ? liveNow
      : (g.liveM != null ? g.liveM
      : (lo && lo.pos && id ? Math.hypot(c.x - lo.pos.x, c.z - lo.pos.z) : null));
    const spotM = g.action && id && d.useSpotM ? d.useSpotM(g.action, id) : null;
    if (lo && lo.goTo && id) lo.goTo(lo.pos.x, lo.pos.z);
    let res = "";
    if (g.action && id) {
      if (g.action === "touch" || g.action === "pick") { try { aimAtNearId(id); } catch (e) { event("look", "automatic look-down: failed at " + id + " (" + ((e && e.message) || "error") + ")", true); } }
      const uses = d.usesOf ? d.usesOf(id) : [];
      let ok = false;
      if (g.action === "touch") ok = d.handContact ? d.handContact(id, "either", st.origin) : false;
      else if (g.action === "pick") {
        const p = startArrivalPick(id);
        ok = p.ok;
        g.pickStarted = !!p.ok;
        if (!ok && p.said) res = "pick " + id + " did not start: " + p.said;
      }
      else if (g.action === "drop") {
        const heldId = dropHeldId(g.object, _slotIdNow());
        const r = d.drop ? d.drop(Object.assign({}, st.origin || {}, { object: heldId || undefined })) : null;
        const outcome = d.lastOutcome ? d.lastOutcome() : "";
        res = arrivalDropReceipt(heldId, r, outcome, st.grabbed, heldId);
        ok = !arrivalDropFailed(outcome);
        if (ok) st.grabbed = null;
      } else if (g.action === "place") {
        const destId = (g.place && g.place.id) || id;
        const info = d.destKind && destId ? d.destKind(destId) : null;
        const act = arrivalPlaceAction("place", info);
        const heldId = _slotIdNow();
        if (act === "place" && d.place && destId) {
          const r = d.place(destId, Object.assign({}, st.origin || {}, { object: g.object || null }));
          const outcome = d.lastOutcome ? d.lastOutcome() : "";
          const pr = d.lastPlaceResult ? d.lastPlaceResult() : null;
          const heldBefore = !!heldId || !!st.grabbed;
          const inReach = pr && Object.prototype.hasOwnProperty.call(pr, "inReach") ? pr.inReach : undefined;
          const landingOk = pr && Object.prototype.hasOwnProperty.call(pr, "landingOk") ? pr.landingOk : undefined;
          res = arrivalPlaceReceipt(g.object, (g.place && g.place.label) || destId, r, outcome, st.grabbed, heldId, { heldBefore, inReach, landingOk });
          ok = !arrivalPlaceFailed(outcome, r) && heldBefore && inReach !== false && landingOk !== false;
          if (ok) { g._placeOk = true; st.grabbed = null; }
        } else {
          const r = d.drop ? d.drop(st.origin) : null;
          const outcome = d.lastOutcome ? d.lastOutcome() : "";
          if (act === "place") res = arrivalPlaceReceipt(g.object, (g.place && g.place.label) || id, r, outcome, st.grabbed, heldId);
          else res = arrivalDropReceipt(g.object, r, outcome, st.grabbed, heldId);
          ok = act === "place" ? !arrivalPlaceFailed(outcome, r) : !arrivalDropFailed(outcome, r);
          if (ok) st.grabbed = null;
        }
      }
      else if (g.action === "look") res = d.lookClosely ? d.lookClosely() : "look closely is not switched on";
      else if (g.action === "fill") ok = uses.includes("fill") && d.fill ? d.fill(id, st.origin) : false;
      else ok = uses.includes(g.action) && d.useThing ? d.useThing(g.action, id, st.origin) : false;
      if (!res) {
        const can = uses.includes(g.action) || g.action === "touch" || g.action === "pick";
        if (ok) res = g.action + " " + id + " started" + (spotM != null && spotM > 0.4 && g.action !== "fill" ? ": a separate " + m(spotM) + " m walk to its " + g.action + " spot, by the floor route, then the " + g.action : "") + (d.useThen ? d.useThen(g.action, id) : "");
        else if (can) { const why = d.lastSaid ? d.lastSaid() : ""; res = g.action + " " + id + " did not start" + (why ? ": " + why : " (see the body result)"); }
        else res = g.action + " " + id + " was not done: it is not a use of " + id + " (uses: " + (uses.join(", ") || "none") + ")";
      }
    } else if (g.action === "look") res = d.lookClosely ? d.lookClosely() : "look closely is not switched on";
    else if (g.action) res = g.action + " was not done: " + g.place.label + " is a place, not a thing that can be " + g.action + (/e$/.test(g.action) ? "d" : "ed");
    const secs = Math.round((now() - g.started) / 1000);
    const at = (cM != null ? " (" + m(cM) + " m from its centre)" : "")
      + (g.place.spotFor ? (g.short != null ? ", at the end of its floor route, " + m(g.short) + " m from its " + g.place.spotFor + " spot" : g.place.spotOff > 0.05 ? ", at the floor's edge, " + m(g.place.spotOff) + " m short of its " + g.place.spotFor + " spot" : ", at its " + g.place.spotFor + " spot")
        : g.short != null ? ", at the end of its floor route" : "");
    event("arrived", "arrived at " + g.place.label + " after " + secs + " s" + at + (g.faceNote ? "; " + g.faceNote : "") + (res ? "; " + res : "") + "; " + (g.reason ? "your reason was: " + g.reason : "your goal was: " + g.words), true);
    if (!waitForSeek(g)) endGoal(g._handGateFail ? "failed" : "done", g._handGateFail || "arrived");
  }
  function arrive(g) {
    if (tu()) return arriveTU(g);   // repeat_fix_r18
    const lo = d.loco;
    // repeat_fix_r15 (ASTRA_PAD_USE_FACTS): measured before the action runs, from where the walk ended; null when off
    const spotM = g.action && g.place.id && d.useSpotM ? d.useSpotM(g.action, g.place.id) : null;
    if (lo && lo.goTo && g.place.id) lo.goTo(lo.pos.x, lo.pos.z);   // a thing: stop short, the action reaches
    let res = "";
    const id = g.place.id;
    if (g.action && id) {
      if (g.action === "touch" || g.action === "pick") { try { aimAtNearId(id); } catch (e) { event("look", "automatic look-down: failed at " + id + " (" + ((e && e.message) || "error") + ")", true); } }
      const uses = d.usesOf ? d.usesOf(id) : [];
      let ok = false;
      if (g.action === "touch") ok = d.handContact ? d.handContact(id, "either", st.origin) : false;
      else if (g.action === "pick") {
        const p = startArrivalPick(id);
        ok = p.ok;
        g.pickStarted = !!p.ok;
        if (!ok && p.said) res = "pick " + id + " did not start: " + p.said;
      }
      else if (g.action === "drop") {
        const heldId = dropHeldId(g.object, _slotIdNow());
        const r = d.drop ? d.drop(Object.assign({}, st.origin || {}, { object: heldId || undefined })) : null;
        const outcome = d.lastOutcome ? d.lastOutcome() : "";
        res = arrivalDropReceipt(heldId, r, outcome, st.grabbed, heldId);
        ok = !arrivalDropFailed(outcome);
        if (ok) st.grabbed = null;
      } else if (g.action === "place") {
        const destId = (g.place && g.place.id) || id;
        const info = d.destKind && destId ? d.destKind(destId) : null;
        const act = arrivalPlaceAction("place", info);
        const heldId = _slotIdNow();
        if (act === "place" && d.place && destId) {
          const r = d.place(destId, Object.assign({}, st.origin || {}, { object: g.object || null }));
          const outcome = d.lastOutcome ? d.lastOutcome() : "";
          const pr = d.lastPlaceResult ? d.lastPlaceResult() : null;
          const heldBefore = !!heldId || !!st.grabbed;
          const inReach = pr && Object.prototype.hasOwnProperty.call(pr, "inReach") ? pr.inReach : undefined;
          const landingOk = pr && Object.prototype.hasOwnProperty.call(pr, "landingOk") ? pr.landingOk : undefined;
          res = arrivalPlaceReceipt(g.object, (g.place && g.place.label) || destId, r, outcome, st.grabbed, heldId, { heldBefore, inReach, landingOk });
          ok = !arrivalPlaceFailed(outcome, r) && heldBefore && inReach !== false && landingOk !== false;
          if (ok) { g._placeOk = true; st.grabbed = null; }
        } else {
          const r = d.drop ? d.drop(st.origin) : null;
          const outcome = d.lastOutcome ? d.lastOutcome() : "";
          if (act === "place") res = arrivalPlaceReceipt(g.object, (g.place && g.place.label) || id, r, outcome, st.grabbed, heldId);
          else res = arrivalDropReceipt(g.object, r, outcome, st.grabbed, heldId);
          ok = act === "place" ? !arrivalPlaceFailed(outcome, r) : !arrivalDropFailed(outcome, r);
          if (ok) st.grabbed = null;
        }
      }
      else if (g.action === "look") res = d.lookClosely ? d.lookClosely() : "look closely is not switched on";
      else ok = uses.includes(g.action) && d.useThing ? d.useThing(g.action, id, st.origin) : false;
      if (!res) res = g.action + " " + id + (ok ? " started" : uses.includes(g.action) || g.action === "touch" || g.action === "pick" ? " did not start (see the body result)" : " is not a use of " + id + " (uses: " + (uses.join(", ") || "none") + ")");
    } else if (g.action === "look") res = d.lookClosely ? d.lookClosely() : "look closely is not switched on";
    const secs = Math.round((now() - g.started) / 1000);
    let short = g.short != null ? "; the walk stopped " + m(g.short) + " m from " + g.place.label + ", at the end of its floor route" : "";   // pad_route_end_pkg
    const fnote = g.faceNote ? "; " + g.faceNote : "";   // body_fix_r20
    if (!short && d.reachOne && d.reachOne() && lo && lo.pos && g.place.id)   // pad_reach_pkg (ASTRA_PAD_REACH_ONE): the distance, said
      short = "; " + m(Math.hypot(g.place.x - lo.pos.x, g.place.z - lo.pos.z)) + " m from " + g.place.label;
    if (seatWord() !== undefined) {   // repeat_fix_r15: where the route ends is the arrival; a use is its own short walk
      const at = g.short != null ? ", at the end of its floor route (" + m(g.short) + " m from its centre)" : short;
      if (spotM != null && res.endsWith(" started")) res = res + ": a separate " + m(spotM) + " m walk to its " + g.action + " spot, then the " + g.action;
      event("arrived", "arrived at " + g.place.label + " after " + secs + " s" + at + fnote + (res ? "; " + res : "") + "; " + quoteReason(g), true);
    } else
    event("arrived", "arrived at " + g.place.label + " after " + secs + " s" + short + fnote + "; " + quoteReason(g) + (res ? "; " + res : ""), true);
    if (!waitForSeek(g)) endGoal(g._handGateFail ? "failed" : "done", g._handGateFail || "arrived");
  }
  function goalFrame(dt) {
    const g0 = st.goal;
    if (g0 && g0.state === "acting") {
      const id = g0.target || (g0.place && g0.place.id);
      const holding = !!(id && holdingNow(id));
      const seekBusy = !!(d.seekBusy && d.seekBusy()) || !!(d.pendingPick && d.pendingPick());
      const outcome = d.lastOutcome ? String(d.lastOutcome() || "") : "";
      const takeFailed = /^(refused|unseen|short|never-saw-it|lost|unreachable|out-of-reach)$/.test(outcome) && !seekBusy;
      if (g0.action === "pick") {
        if (holding) { endGoal("done", "arrived"); return; }
        if (takeFailed && g0.retried) { endGoal("failed", "pick did not finish"); return; }
        const timedOut = g0.actStarted != null && now() - g0.actStarted > 20000;
        if ((timedOut || (!seekBusy && !holding) || takeFailed) && !g0.retried) {
          g0.retried = true;
          g0.actStarted = now();
          if (id) startArrivalPick(id);
          event("goal", "waiting for pick to finish before the next goal", true);
          return;
        }
        if (timedOut && g0.retried) { endGoal("failed", "pick did not finish"); return; }
        return;
      }
      if (stepNeedsHeld(g0.action)) {
        const gate = handDependencyGate({
          want: g0.object || g0.target,
          heldId: _slotIdNow(),
          takePending: seekBusy,
          takeGivenUp: takeFailed,
        });
        if (gate.wait) return;
        if (gate.fail) { endGoal("failed", gate.reason); return; }
        /* Held: run the arrival drop/place now. */
        return arrive(g0);
      }
      if (!actingPickDone({ seekBusy, holdingTarget: holding, actStarted: g0.actStarted, now: now(), timeoutMs: 20000, requireHold: true, takeFailed })) return;
      endGoal("done", "arrived");
      return;
    }
    /* fall through to the moving-goal path below */
    const g = st.goal;
    if (!g || g.state !== "moving") return;
    const lo = d.loco;
    if (g.facing) return faceFrame(g, dt);   // body_fix_r20 ASTRA_PAD_FACE_TURN
    g.reT += dt;
    g.bodyT = (g.bodyT || 0) + dt;   // v3: her body's time while moving to the goal
    if (g.place.id && g.reT > 1 && d.resolvePlace) {   // a thing may move: follow it
      g.reT = 0;
      const p = d.resolvePlace(g.place.id);
      if (p && g.place.centre && tu()) {   // repeat_fix_r18: the thing moved, so its use spot did
        if (Math.hypot(p.x - g.place.centre.x, p.z - g.place.centre.z) > 0.3) {
          g.place = { ...tuPlace(p, g.action, g.target), label: g.place.label };
          const ok3 = d.navTo ? d.navTo(g.place.x, g.place.z, g.place.id) : false;
          if (d.routeEnd && d.routeEnd()) g.end = ok3 ? routeEndOf(lo) : null;
        }
      } else
      if (p && Math.hypot(p.x - g.place.x, p.z - g.place.z) > 0.3) {
        g.place = { ...p, label: g.place.label };
        const ok2 = d.navTo ? d.navTo(p.x, p.z, (p.id || g.place.id)) : false;
        if (d.routeEnd && d.routeEnd()) g.end = ok2 ? routeEndOf(lo) : null;   // pad_route_end2_pkg
      }
    }
    const straight = lo ? Math.hypot(g.place.x - lo.pos.x, g.place.z - lo.pos.z) : 0;
    if ((g.action === "touch" || g.action === "pick") && g.place && g.place.id && straight <= NEAR_M && !g.aimedNear) {
      try { aimAtNearId(g.place.id); } catch (e) { event("look", "automatic look-down: failed at " + g.place.id + " (" + ((e && e.message) || "error") + ")", true); }
      g.aimedNear = true;
    }
    const left = d.routeLeft ? d.routeLeft(g.place.x, g.place.z) : straight;
    g.left = left;
    const sp = lo ? lo.speed || 0 : 0;
    g.eta = left / (sp > 0.3 ? sp : PAD_LIMITS.cruise);
    const cr = closeOn() && g.place.id && !g.place.spotFor && d.closeR ? d.closeR(g.place.id) : null;   // body_fix_r20 ASTRA_PAD_CLOSE_STOP
    const sfr = stanceOn() && g.place.id && !g.place.spotFor && (g.action === "touch" || g.action === "pick") && d.stanceR ? d.stanceR(g.place.id) : null;   // pad_stance_fix_pkg
    if (sfr) {
      if (straight <= (g.place.r || 0.5) || g.sfIn) {   // inside the old radius: on until her arm reaches its surface, or the floor ends
        g.sfIn = true;
        if (sfr.gap <= sfr.at) return arriveFace(g);
        if (g.sfBest == null || sfr.gap < g.sfBest - 0.01) { g.sfBest = sfr.gap; g.sfT = g.bodyT; }
        else if (g.bodyT - (g.sfT || 0) > 1.2 && sp < 0.02) { g.stanceShort = +(sfr.gap - sfr.at).toFixed(3); return arriveFace(g); }
        if (lo && sp < 0.02 && !lo.hasTarget && d.navTo) d.navTo(g.place.x, g.place.z, g.place.id);
        return;
      }
    } else
    if (straight <= (g.place.r || 0.5) && (!cr || cr.gap <= cr.at)) return arriveFace(g);   // close stop: nearer, never farther than before
    // pad_route_end_pkg (ASTRA_PAD_ROUTE_END): beside a solid thing the walk ends where the floor ends; when it has ended
    // within 2 m, that is the arrival, and the arrived fact gives the distance.
    // pad_route_end2_pkg: the end is the one the planner chose for THIS goal (g.end), not wherever the walker was last
    // sent (a touch or a halt parks her at her own spot, which reads as 0 m left); stopped within 0.3 m of it, with no
    // route progress for 1 s.
    if (d.routeEnd && d.routeEnd() && g.end && lo && straight <= 2 && sp < 0.02
        && Math.hypot(g.end.x - lo.pos.x, g.end.z - lo.pos.z) <= 0.3 && g.bodyT - (g.bestT || 0) > 1) {
      g.short = straight; return arriveFace(g);
    }
    if (tu() && d.routeEnd && d.routeEnd() && g.end && lo && straight > 2 && sp < 0.02   // repeat_fix_r18: the floor ends short of it
        && Math.hypot(g.end.x - lo.pos.x, g.end.z - lo.pos.z) <= 0.3 && g.bodyT - (g.bestT || 0) > 1) {
      event("blocked", "the walk stopped at the end of its floor route, " + m(straight) + " m from " + g.place.label + " in a straight line; the floor goes no nearer"
        + (g.action ? "; " + g.action + " was not done" : "") + "; " + quoteReason(g), true);
      return endGoal("stopped", "the floor goes no nearer");
    }
    if (left < g.best - 0.15) {
      g.best = left; g.bestAt = now(); g.bestT = g.bodyT;
      if (g.blocked) { g.blocked = false; event("clear", "path clear again: " + m(left) + " m to " + g.place.label, true); }
    } else if ((g.bodyT - (g.bestT || 0)) * 1000 > PAD_LIMITS.stallMs && !g.blocked) {
      g.blocked = true;
      event("blocked", "path blocked: no progress for " + Math.round(PAD_LIMITS.stallMs / 1000) + " s, " + (tu() ? m(straight) + " m from " + g.place.label + " in a straight line (" + m(left) + " m of route left)" : m(left) + " m from " + g.place.label) + ", " + (d.where ? d.where() : "") + "; still trying", true);
      if (d.navTo) d.navTo(g.place.x, g.place.z, g.place.id);
    }
    if (lo && sp < 0.02 && !lo.hasTarget && d.navTo && g.bodyT - (g.bestT || 0) > 1) d.navTo(g.place.x, g.place.z, g.place.id);   // something parked her: steer again
  }
  function watch() {
    const lo = d.loco;
    const moving = (st.goal && st.goal.state === "moving") || (lo && (lo.speed || 0) > 0.05);
    if (moving && !st.wasMoving && !st.goal) { st.seen = new Set(); const r0 = d.reticle ? d.reticle() : null; if (r0 && r0.id) st.seen.add(r0.id); }
    st.wasMoving = !!moving;
    if (!moving) return;
    const seen = st.goal ? st.goal.seen : st.seen;
    const r = d.reticle ? d.reticle() : null;
    if (r && r.id && !seen.has(r.id)) {
      seen.add(r.id);
      event("in_view", "in view: " + r.id + (r.distance != null ? ", " + m(r.distance) + " m" : "") + "; still moving");
    }
    for (const u of (d.urges ? d.urges() : []) || []) {
      if (!u || !u.appetite) continue;
      const ins = Number(u.insistence) || 0;
      if (ins >= PAD_LIMITS.needAt && !st.urgeOver.has(u.appetite)) { st.urgeOver.add(u.appetite); event("need", "need over its threshold: " + u.appetite + " (insistence " + ins.toFixed(2) + "); still moving", true); }
      else if (ins < PAD_LIMITS.needClear) st.urgeOver.delete(u.appetite);
    }
    const sp = d.speaking ? d.speaking() : null;
    if (sp && sp.at > st.heardAt) { st.heardAt = sp.at; event("speech", (sp.who || "someone") + " is speaking; still moving", true); }
  }

  function start(inputs, origin, goal) {
    st.before = seatWord();   // repeat_fix_r15: what she was on when this command arrived (undefined when off)
    if (goal) {
      st.runner = new PadRunner({ steps: [], total: 0, notes: [] });
      st.origin = origin || {}; st.lines = []; st.lastPlanNotes = [];
      st.heldUntil = now() + PAD_LIMITS.heldIdleMs;
      if (goal.following && goal.following.length) st.goalQueue = goal.following.slice();
      else if (!goal._fromQueue) st.goalQueue = [];
      startGoal(goal);
      return { steps: [], total: 0, notes: [] };
    }
    const plan = planPad(inputs);
    st.runner = new PadRunner(plan);
    st.origin = origin || {};
    st.lines = [];
    st.lastPlanNotes = plan.notes.slice();
    st.heldUntil = now() + PAD_LIMITS.heldIdleMs;
    return plan;
  }

  function press(s) {
    const inp = s.inp;
    const L = label(inp);
    const c = inp.c;
    // combo modifiers go down first
    for (const w of inp.with) {
      if (w === "L1") crouch(true);
      if (w === "L2") { st.bend = 0.6; if (d.setBend) d.setBend(0.6); }
    }
    if (inp.mode === "release") return release(c, L);
    if (inp.mode === "axis" && inp.t == null) return holdAxis(inp, L);
    if (inp.mode === "axis") st.hold[c === "RS" && inp.with.includes("R3") ? "LOOK" : c] = null;   // a timed input replaces a held one
    if (inp.mode === "axis") {
      if (c === "LS") say(L + " " + m(inp.x) + " " + m(inp.y) + " for " + inp.t.toFixed(1) + " s" + (inp.with.includes("R2") ? " with R2" : "")
        + (st.crouched && motionOn() ? ": started (crouch-walk, up to " + MOTION.crouchWalkSpeed + " m/s)" : st.crouched || st.sitting ? ": started (low: the stick turns only)" : ": started"));
      else if (c === "RS" && inp.with.includes("R3")) say(L + " " + m(inp.x) + " " + m(inp.y) + " for " + inp.t.toFixed(1) + " s: head and eyes looking, the body does not turn");
      else if (c === "RS") say(L + " " + m(inp.x) + " " + m(inp.y) + " for " + inp.t.toFixed(1) + " s: started");
      else if (c === "L2") { st.bend = inp.v; if (inp.v > 0.02 && d.setBend) d.setBend(inp.v); else if (d.clearBend) d.clearBend(); say(L + " " + m(inp.v) + ": bend " + Math.round(inp.v * 100) + "%"); }
      else if (c === "R2") say(L + " " + m(inp.v) + ": run amount " + Math.round(inp.v * 100) + "% (applies with the left stick)");
      return;
    }
    if (c === "PUTDOWN") {
      const heldId = dropHeldId(inp && inp.arg, _slotIdNow());
      if (heldId) {
        startGoal({ words: "drop", target: "", action: "drop", object: heldId, reason: null });
        return;
      }
      say("put_down: nothing in the hands to drop");
      return;
    }
    if (c === "X") return touch(inp, L);
    if (c === "R1") return grab(inp, L);
    if (c === "SQ") return use(inp, L);
    if (c === "TRI") return jump(L);
    if (c === "O") return stop(L);
    if (c === "L1") { crouch(true); say(L + ": crouched low" + (motionOn() ? "" : " (kneel pose)") + (inp.t ? " for " + inp.t.toFixed(1) + " s" : " until release l1")); return; }
    if (c === "L3") { st.sitting = true; st.crouched = false; if (d.setPose) d.setPose("sit");
      /* ASTRA_REACH_FACTS (11 Nov 2026): say where I am actually sitting -- the seat I am on, or the ground under me --
       * instead of a fixed "on the floor" (it said floor while she sat on the bed). Off: the old words. */
      const gw = d.groundWord ? d.groundWord() : undefined;
      if (gw === undefined) { say(L + ": sitting on the floor"); return; }
      const sw = seatWord();
      say(L + ": " + (sw && sw.indexOf("on the floor") < 0 ? sw : "sitting " + gw)); return; }
    if (c === "START") { standUp(); say(L + ": standing"); return; }
    if (c === "R3") { st.look = { yaw: 0, pitch: 0, on: false }; if (d.lookCentre) d.lookCentre(); say(L + ": looking straight ahead"); return; }
    if (c === "TOUCHPAD") { say(L + ": " + (d.lookClosely ? d.lookClosely() : "look closely is not switched on; nothing was sent")); return; }
    if (c === "SELECT") { say(L + ": " + (d.eyesSnapshot ? d.eyesSnapshot() : "no own-eyes picture (HUD switch off)")); return; }
    const G = { UP: ["wave", 1.6], DOWN: ["nod", 1.2], LEFT: ["point", 1.6], RIGHT: ["bow", 1.6] }[c];
    if (G) {
      if (st.crouched || st.sitting) { say(L + ": " + G[0] + " is a standing gesture; I am " + (st.sitting ? "sitting" : "crouched") + ", nothing moved"); return; }
      if (d.setPose) d.setPose(G[0]);
      st.gesture = { id: G[0], until: now() + G[1] * 1000 };
      say(L + ": " + G[0]);
    }
  }

  function holdAxis(inp, L) {
    const c = inp.c, look = c === "RS" && inp.with.includes("R3");
    const lo = d.loco;
    if (look && inp.angle != null) {
      const sgnX = inp.x < 0 ? -1 : inp.x > 0 ? 1 : 0, sgnY = inp.y < 0 ? -1 : inp.y > 0 ? 1 : 0;
      if (sgnX) st.look.yaw = clamp(sgnX * inp.angle, -PAD_LIMITS.lookYaw, PAD_LIMITS.lookYaw);
      if (sgnY) st.look.pitch = clamp(sgnY * inp.angle, -PAD_LIMITS.lookPitch, PAD_LIMITS.lookPitch);
      st.look.on = true;
      say(L + ": head and eyes to " + Math.round(Math.abs(st.look.yaw)) + " degrees " + (st.look.yaw >= 0 ? "right" : "left") + ", " + Math.round(Math.abs(st.look.pitch)) + " degrees " + (st.look.pitch >= 0 ? "up" : "down") + "; the body does not turn");
      return;
    }
    const key = look ? "LOOK" : c;
    st.hold[key] = { inp, turned: 0, prevYaw: lo ? lo.yaw || 0 : 0 };
    if (c === "L2") { st.bend = inp.v; if (inp.v > 0.02 && d.setBend) d.setBend(inp.v); else if (d.clearBend) d.clearBend(); }
    let tail = "";
    if (inp.until) {
      const dist = d.distanceTo ? d.distanceTo(inp.until.near) : null;
      tail = dist == null ? " until near " + inp.until.near + " (" + inp.until.near + " is not known here, so it stays held until changed)" : " until near " + inp.until.near + " (" + m(dist) + " m now)";
      if (dist == null) st.hold[key].inp = { ...inp, until: undefined };
    }
    if (inp.angle != null) tail += " until turned " + Math.round(inp.angle) + " degrees";
    const val = c === "L2" || c === "R2" ? m(inp.v) : m(inp.x) + " " + m(inp.y);
    say(L + " " + val + ": held" + (tail || " until changed or released")
      + (c === "LS" && st.crouched && motionOn() ? " (crouch-walk, up to " + MOTION.crouchWalkSpeed + " m/s)" : c === "LS" && (st.crouched || st.sitting) ? " (low: the stick turns only)" : ""));
  }
  function holdFrame(dt) {
    const lo = d.loco;
    const H = st.hold;
    if (H.LS && H.LS.inp.until && d.distanceTo) {
      const dist = d.distanceTo(H.LS.inp.until.near);
      if (dist != null && dist <= PAD_LIMITS.nearM) {
        const id = H.LS.inp.until.near;
        H.LS = null;
        event("released", "LS released: near " + id + " (" + m(dist) + " m), as you set", true);
      }
    }
    if (H.RS && H.RS.inp.angle != null && lo) {
      let dy = (lo.yaw || 0) - H.RS.prevYaw;
      while (dy > Math.PI) dy -= 2 * Math.PI;
      while (dy < -Math.PI) dy += 2 * Math.PI;
      H.RS.turned += Math.abs(dy) * 180 / Math.PI; H.RS.prevYaw = lo.yaw || 0;
      if (H.RS.turned >= H.RS.inp.angle) {
        const want = H.RS.inp.angle;
        H.RS = null;
        event("released", "RS released: turned " + Math.round(want) + " degrees, as you set", true);
      }
    }
  }

  function finish(s) {
    const inp = s.inp;
    if (inp.mode === "axis" && inp.t == null) return;   // held: nothing ends here
    if (inp.mode === "axis" && inp.c === "RS" && inp.with.includes("R3")) {
      say(label(inp) + ": let go; looking " + Math.round(Math.abs(st.look.yaw)) + " degrees " + (st.look.yaw >= 0 ? "right" : "left")
        + ", " + Math.round(Math.abs(st.look.pitch)) + " degrees " + (st.look.pitch >= 0 ? "up" : "down"));
    } else if (inp.mode === "axis" && (inp.c === "LS" || inp.c === "RS")) {
      say(label(inp) + ": let go; " + (d.where ? d.where() : ""));
    }
    if (inp.mode === "axis" && inp.c === "RS") { /* the look stays where she put it until R3 or O */ }
    if (inp.mode === "hold" && inp.t && inp.c === "L1") { crouch(false); say("L1 released: standing"); }
    for (const w of inp.with) {
      if (w === "L1" && st.crouched) { crouch(false); }
      if (w === "L2") { st.bend = 0; if (d.clearBend) d.clearBend(); }
    }
  }

  function release(c, L) {
    if (c === "L1") { crouch(false); say(L + ": standing"); return; }
    if (c === "R1") { const r = d.drop ? d.drop(st.origin) : null; say(L + ": let go" + (r ? "; " + r : "")); st.grabbed = null; return; }
    if (c === "L2") { st.hold.L2 = null; st.bend = 0; if (d.clearBend) d.clearBend(); say(L + ": straight"); return; }
    if (c === "LS" || c === "RS" || c === "R2") {
      const key = c === "RS" && st.hold.LOOK && !st.hold.RS ? "LOOK" : c;
      const had = !!st.hold[key];
      st.hold[key] = null;
      say(L + (had ? ": released" : ": nothing was held on " + c));
      return;
    }
    say(L + ": nothing was held on " + c);
  }

  function crouch(on) {
    // ASTRA_BODY_PAD_MOTION: the crouch is the procedural overlay (it can walk); off: the kneel pose (it cannot)
    if (on) { st.crouched = true; st.sitting = false; if (d.setPose) d.setPose(motionOn() ? null : "kneel"); }
    else if (st.crouched) { st.crouched = false; if (d.setPose) d.setPose(null); }
  }
  /** repeat_fix_r15 (ASTRA_PAD_USE_FACTS): her pose in words when it is a seat, null when not, undefined when the switch is off. */
  function seatWord() {
    const s = d.seatNow ? d.seatNow() : undefined;
    if (s === undefined) return undefined;
    if (s) return (s.verb === "lie" || s.verb === "sleep" ? "lying on the " : s.verb === "use" ? "sitting at the " : "sitting on the ") + String(s.id).replace(/_/g, " ");
    return st.sitting ? "sitting on the floor" : null;
  }
  /** repeat_fix_r15: said once in the reply when this command stood her up from a seat (the HUD line is read after it). */
  function stoodNote() {
    const b = st.before; st.before = undefined;
    if (!b) return "";
    return seatWord() ? "" : "When this command arrived the body was " + b + "; this command stood it up";
  }
  function standUp() {
    st.crouched = false; st.sitting = false; st.gesture = null;
    if (d.endUse) d.endUse();
    if (d.setPose) d.setPose(null);
  }

  function touch(inp, L) {
    const failWhy = (tg) => {   // ASTRA_TOUCH_PART_ROUTE: the real reason where the page has one; off: the old words
      if (!_partRoute) return " (see the body result)";
      const why = d.hcSaid ? d.hcSaid() : "";
      return why ? ": " + why : tg && tg.named ? ": no thing named " + tg.id + " in view; for your own body use touch my <part>" : " (see the body result)";
    };
    if (d.awake && !d.awake()) { say(L + ": " + AWAKE_ONLY_FACT + " Nothing moved."); return; }
    if (inp.self) {
      const _rn = routeNote(inp);   // ASTRA_TOUCH_PART_ROUTE: "" unless this was routed and not yet said
      const ok = d.touchSelf ? d.touchSelf(inp.part, inp.hand || "either", inp.motion ? { ...st.origin, motion: inp.motion, hold: inp.t || 4 } : st.origin) : false;   // ASTRA_SELF_STROKE: motion only when on
      say(L + " self " + inp.part + ": " + (ok ? "hand moving to my " + inp.part.replace(/_/g, " ") + (inp.motion ? ", " + inp.motion + " motion" : "") + " (touch_self; the feel follows)" : "touch_self did not start (see the body result)") + _rn);
      return;
    }
    const tg = targetOf(inp);
    if (!tg) { say(L + ": nothing is at the centre of my view; nothing moved"); return; }
    const ok = d.handContact ? d.handContact(tg.id, inp.hand || "either", st.origin) : false;
    say(L + " " + tg.id + ": " + (ok ? "reaching for " + tg.id + (tg.distance != null ? " (" + m(tg.distance) + " m)" : "") + " with the " + (inp.hand || "nearer") + " hand (hand_contact; the feel follows)" : "hand_contact did not start" + failWhy(tg)));
  }
  function grab(inp, L) {
    const tg = targetOf(inp);
    if (!tg) { say(L + ": nothing is at the centre of my view; nothing moved"); return; }
    const uses = d.usesOf ? d.usesOf(tg.id) : [];
    let ok = false, how = "";
    const branch = grabHoldDecision(uses, !!(d.padHold && d.padHold()), d.canLift ? d.canLift(tg.id) : null);
    if (branch.path === "pick" && d.useThing) { ok = d.useThing("pick", tg.id, st.origin); how = "pick up"; }
    else if (branch.path === "too-heavy") { say(L + " " + tg.id + ": too heavy"); return; }
    else if (branch.path === "carry" && d.carryThing) {
      const r = d.carryThing(tg.id, st.origin) || {};
      ok = !!r.ok;
      if (ok) st.grabbed = tg.id;
      say(L + " " + tg.id + ": " + (ok ? "pick up started" : "pick up did not start (" + (r.said || "see the body result") + ")"));
      return;
    }
    else if (d.take) { ok = d.take(tg.id, st.origin); how = "reach"; }
    if (branch.path === "reach-why") {
      if (ok) st.grabbed = tg.id;
      const why = !ok && d.intentSaid ? d.intentSaid() : "";
      say(L + " " + tg.id + ": " + (ok ? how + " started" : how + " did not start (" + (why || "see the body result") + ")"));
      return;
    }
    if (ok) st.grabbed = tg.id;
    say(L + " " + tg.id + ": " + (ok ? how + " started" : how + " did not start (see the body result)"));
  }
  function use(inp, L) {
    const tg = targetOf(inp);
    if (!tg) { say(L + ": nothing is at the centre of my view; nothing moved"); return; }
    const order = ["sit", "lie", "open", "close", "switch", "read", "write", "push", "use"];
    const uses = d.usesOf ? d.usesOf(tg.id) : [];
    const verb = order.find((v) => uses.includes(v));
    if (!verb) { say(L + " " + tg.id + ": " + tg.id + " has no use on the pad (uses: " + (uses.join(", ") || "none") + ")"); return; }
    const ok = d.useThing ? d.useThing(verb, tg.id, st.origin) : false;
    say(L + " " + tg.id + ": " + verb + (ok ? " started" : " did not start (see the body result)"));
  }
  function jump(L) {
    if (st.crouched || st.sitting || (d.canStandJump && !d.canStandJump())) { say(L + ": the hop needs standing on the floor; nothing moved"); return; }
    if (motionOn()) { st.jump = { t: 0, dur: jumpSeconds(), flex: true }; say(L + ": jump: knees bend, push off, about " + Math.round(MOTION.jump.h * 100) + " cm up, land"); return; }
    st.jump = { t: 0, dur: 0.45, h: 0.16 };
    say(L + ": hop, about 16 cm");
  }
  /* ASTRA_STOP_WHY_PLAIN (Wren, 16 Nov 2026; wording checked with Astra). The Why line says plainly who or what
   * stopped her, apart from the goal, with the time; whether anything blocked the walk; and Where adds how far
   * short of arriving she was, measured to the goal's own point (the "m from <thing>" there is the nearest thing). */
  const whyOn = () => !!(d.whyPlain && d.whyPlain());
  const wall = () => (d.wallNow ? d.wallNow() : Date.now());
  const gmt = (ms) => new Date(ms).toISOString().slice(11, 19) + " GMT";
  function plainWhy(g) {
    const lab = st.origin && st.origin.label ? String(st.origin.label) : "";
    const mine = /^me\b/.test(lab), sys = !lab || /system|outside command/.test(lab), rfx = /reflex/.test(lab);
    const who = mine ? "I pressed stop myself" : rfx ? "my safety reflex stopped the walk" : (lab || "the system") + " pressed stop";
    const kind = mine ? "my own stop" : rfx ? "a safety reflex" : sys ? "a system stop" : "a person's stop";
    let to = String((g.place && g.place.label) || g.target || g.words || "");
    if (to && !/^the\b|\s/.test(to)) to = "the " + to.replace(/_/g, " ");
    const blk = g.blocked ? "; before that the path was blocked: no progress for " + Math.round(PAD_LIMITS.stallMs / 1000) + " s"
      : "; nothing blocked the walk" + (to ? ", not " + to : "");
    return who + " at " + gmt(wall()) + " (" + kind + blk + ")";   // Astra approved this wording, 15:05 GMT
  }
  function shortOf(g) {
    const lo = d.loco;
    if (!whyOn() || !g || !g.place || !lo || !lo.pos || !Number.isFinite(g.place.x)) return "";
    const left = Math.hypot(g.place.x - lo.pos.x, g.place.z - lo.pos.z) - (g.place.r || 0);
    const to = g.place.label || g.words;
    return left > 0.05 ? "; " + m(left) + " m short of arriving at " + to : "; already within arriving distance of " + to;
  }
  /* ASTRA_STOP_LOG (Wren, 16 Nov 2026): every stop, from any path, measured on the page: when the page got it, the
   * buffer, when the ease began, the speed it met, the planned and the measured ease, and when she was still. */
  const logOn = () => !!(d.stopLog && d.stopLog());
  function stopRecord(lo, sp, goalWords) {
    const o = st.origin || {}, t = wall();
    const ahead = midOn() && sp > 0.05 ? Math.min(0.35, sp * 0.4) : 0;
    st.stopRec = { id: o.id || null, by: o.label || o.source || "unknown", got_ms: o.rxWall || null, buffer_ms: o.bufMs || 0,
      start_ms: t, waited_ms: o.rxWall ? t - o.rxWall : null, speed: +sp.toFixed(3), ease_planned_m: +ahead.toFixed(3),
      from: { x: +lo.pos.x.toFixed(3), z: +lo.pos.z.toFixed(3) }, goal: goalWords || null, t0: now() };
    if (sp <= 0.05) stopDone(lo, "already still");
  }
  function stopDone(lo, how) {
    const r = st.stopRec; if (!r) return;
    st.stopRec = null;
    const t = wall();
    r.still_ms = t; r.ease_ms = t - r.start_ms;
    r.ease_m = +Math.hypot(lo.pos.x - r.from.x, lo.pos.z - r.from.z).toFixed(3);
    r.to = { x: +lo.pos.x.toFixed(3), z: +lo.pos.z.toFixed(3) }; r.how = how; delete r.t0;
    st.stops.push(r); if (st.stops.length > 6) st.stops.shift();
  }
  function stopWatch() {
    const r = st.stopRec, lo = d.loco; if (!r || !lo || !lo.pos) return;
    const el = now() - r.t0;
    if (el > 150 && (lo.speed || 0) < 0.03) stopDone(lo, "came to rest");
    else if (el > 5000) stopDone(lo, "still moving after 5 s");
  }
  function stopsLog() { return st.stops.map((r) => ({ ...r })); }
  function stop(L) {
    if (st.runner) { /* the rest of this op still plays; stop ends motion now */ }
    const lo = d.loco;
    const wasLive = goalLive(), wasSp = lo ? lo.speed || 0 : 0;   // ASTRA_BODY_MIDCORRECT: what the stop met
    if (lo && midOn()) { if (lo.setPad) lo.setPad(null); easeStop(lo); }   // ASTRA_BODY_MIDCORRECT: ease out, no dead halt
    else if (lo) { if (lo.setPad) lo.setPad(null); lo.speed = 0; if (lo.goTo) lo.goTo(lo.pos.x, lo.pos.z); }
    st.driving = false;
    clearHolds();
    const goalWords = goalLive() ? st.goal.words : null;
    if (goalLive()) endGoal("dropped", whyOn() ? plainWhy(st.goal) : "O was pressed" + (st.origin && st.origin.label ? " by " + st.origin.label : ""));   // ASTRA_STOP_JUMPS_QUEUE: who; ASTRA_STOP_WHY_PLAIN
    if (logOn() && lo && lo.pos) stopRecord(lo, wasSp, goalWords);   // ASTRA_STOP_LOG
    if (d.cancel) d.cancel();
    st.bend = 0; if (d.clearBend) d.clearBend();
    st.look = { yaw: 0, pitch: 0, on: false }; if (d.lookCentre) d.lookCentre();
    let note = "";
    if (midOn()) {   // ASTRA_BODY_MIDCORRECT: say what the stop met, so an arrival is not taken for an overshoot
      const lg = st.lastGoal;
      if (wasSp > 0.05) note = "; eased to a stop over about " + Math.min(0.35, wasSp * 0.4).toFixed(2) + " m";
      else if (!wasLive && lg && lg.state === "done" && lg.ended != null && now() - lg.ended < 120000)
        note = "; nothing was walking: \"" + lg.words + "\" had already arrived " + Math.round((now() - lg.ended) / 1000) + " s before, and the body was standing still";
    }
    say(L + ": stopped; " + (d.where ? d.where() : "") + note + (st.origin && st.origin.label ? "; stop from " + st.origin.label : ""));
  }

  /** Per frame, before locomotion. Returns {done, receipt} when an op ends. */
  function frame(dt) {
    const lo = d.loco;
    if (logOn()) stopWatch();   // ASTRA_STOP_LOG
    const uf = d.useFacts ? d.useFacts() : null;   // repeat_fix_r15: furniture use started / hold ended / did not happen / stood up
    if (uf) for (const f of uf) event(f.kind, f.text, true);
    // gestures hand back to whatever pose she held
    if (st.gesture && now() >= st.gesture.until) {
      st.gesture = null;
      if (d.setPose) d.setPose(st.crouched && !motionOn() ? "kneel" : st.sitting ? "sit" : null);
    }
    if (st.jump && st.jump.flex) {
      st.jump.t += dt;
      st.jumpNow = jumpProfile(st.jump.t);
      st.lift = st.jumpNow.lift;
      if (st.jumpNow.done) { st.jump = null; st.jumpNow = null; st.lift = 0; }
    } else if (st.jump) {
      st.jump.t += dt;
      const s = Math.min(1, st.jump.t / st.jump.dur);
      st.lift = 4 * st.jump.h * s * (1 - s);
      if (s >= 1) { st.jump = null; st.lift = 0; }
    }
    const r = st.runner ? st.runner.step(dt) : null;
    if (r) for (const s of r.begin) press(s);
    const a = r ? { ...r.axes } : { lx: 0, ly: 0, rx: 0, ry: 0, kx: 0, ky: 0, l2: 0, r2: 0 };
    // v2 held layer: what she set stays set every frame until she changes it, releases it, or a condition is met
    holdFrame(dt);
    const H = st.hold;
    if (H.LS && Math.abs(a.lx) < 0.02 && Math.abs(a.ly) < 0.02) { a.lx = H.LS.inp.x; a.ly = H.LS.inp.y; if (H.LS.inp.with.includes("R2")) a.r2 = 1; }
    if (H.RS && Math.abs(a.rx) < 0.02 && Math.abs(a.ry) < 0.02) { a.rx = H.RS.inp.x; a.ry = H.RS.inp.y; }
    if (H.LOOK && Math.abs(a.kx) < 0.02 && Math.abs(a.ky) < 0.02) { a.kx = H.LOOK.inp.x; a.ky = H.LOOK.inp.y; }
    if (H.R2) a.r2 = Math.max(a.r2 || 0, H.R2.inp.v);
    if (H.L2) a.l2 = Math.max(a.l2 || 0, H.L2.inp.v);
    // left stick: continuous drive in her own frame; sitting turns only; crouched turns only unless
    // ASTRA_BODY_PAD_MOTION is on (crouch-walk, capped)
    const mo = motionOn();
    const low = st.sitting || (st.crouched && !mo);
    const turn = a.rx;
    const moving = Math.hypot(a.lx, a.ly) > 0.02 && !low;
    // her stick wins at once over a goal walk; the goal waits ('go resume' / 'drop goal')
    if (st.goal && st.goal.state === "moving" && (moving || Math.abs(turn) > 0.02)) {
      st.goal.state = "paused";
      event("goal", "goal paused: your stick took over. Goal: \"" + st.goal.words + "\". 'go resume' continues it, 'drop goal' ends it", true);
    }
    st.stick = { x: moving ? a.lx : 0, y: moving ? a.ly : 0 };
    if (lo && lo.setPad) {
      if (moving || Math.abs(turn) > 0.02) {
        const top = st.crouched && mo ? Math.min(MOTION.crouchWalkSpeed, stickSpeed(1, 0, a.r2)) : stickSpeed(1, 0, a.r2);
        lo.setPad({ x: moving ? a.lx : 0, y: moving ? a.ly : 0, turn, maxSpeed: top, backStep: mo });
        st.driving = true;
      } else if (st.driving) {
        lo.setPad(null);
        if (lo.goTo) lo.goTo(lo.pos.x, lo.pos.z);
        st.driving = false;
      }
    }
    if (st.goal && (st.goal.state === "moving" || st.goal.state === "acting") && !st.driving) {
      if (st.goal.state === "moving") st.stick = { x: 0, y: (lo && (lo.speed || 0) > 0.05) ? 1 : 0 };   // the overlay sees a forward walk
      goalFrame(dt);
    }
    if (Math.abs(a.kx) > 0.02 || Math.abs(a.ky) > 0.02) {   // look: head and eyes, 90 degrees a second
      st.look.yaw = clamp(st.look.yaw + a.kx * 90 * dt, -PAD_LIMITS.lookYaw, PAD_LIMITS.lookYaw);
      st.look.pitch = clamp(st.look.pitch + a.ky * 90 * dt, -PAD_LIMITS.lookPitch, PAD_LIMITS.lookPitch);
      st.look.on = true;
    }
    if (Math.abs(a.ry) > 0.02) {
      st.look.pitch = clamp(st.look.pitch + a.ry * 60 * dt, -PAD_LIMITS.lookPitch, PAD_LIMITS.lookPitch);
      st.look.on = true;
    }
    if (st.look.on && d.look) d.look(st.look.yaw, st.look.pitch);
    watch();
    if (!r) return null;
    for (const s of r.end) finish(s);
    if (r.done) {
      const notes = st.lastPlanNotes;
      const stood = stoodNote();   // repeat_fix_r15: '' when off or when nothing stood her up
      const said = st.lines.concat(notes, stood ? [stood] : []).join(". ");
      st.runner = null;
      return { done: true, said, lines: st.lines.slice() };
    }
    return null;
  }

  /** The body went down (sleep or rest) or the switch went off: motion ends now, the op reports what ran. */
  function halt(why) {
    const lo = d.loco;
    if (lo && lo.setPad) lo.setPad(null);
    st.driving = false; st.jump = null; st.jumpNow = null; st.lift = 0; st.gesture = null; st.stick = { x: 0, y: 0 };
    const had = !!st.runner;
    st.runner = null;
    if (goalLive()) endGoal("stopped", why);
    putDown();
    if (!had) return null;
    say("stopped: " + why);
    return { done: true, said: st.lines.join(". "), lines: st.lines.slice() };
  }

  function lift() { return st.lift; }
  /** For astra_pad_motion (ASTRA_BODY_PAD_MOTION): what the overlay should show this frame. */
  function motionState() {
    const lo = d.loco;
    return { crouch: st.crouched, moving: !!(lo && (lo.speed || 0) > 0.05), stick: st.stick || { x: 0, y: 0 },
      jump: st.jump && st.jump.flex ? (st.jumpNow || jumpProfile(0)) : null, yaw: lo ? lo.yaw || 0 : 0 };
  }
  function active() { return !!st.runner; }
  function poseWord() {
    if (st.sitting) return "sitting";
    if (st.crouched) return "crouched";
    const p = pose();
    if (p === "sit") return "sitting";
    if (p === "kneel") return "crouched";
    if (p === "lay" || p === "sleep") return "lying";
    return "standing";
  }
  function state() {
    const lo = d.loco;
    return { held: held(), active: active(), pose: poseWord(), speed: lo ? +(lo.speed || 0).toFixed(2) : 0,
      heading: lo ? deg(lo.yaw || 0) : 0, look: { ...st.look }, bend: st.bend, lastLine: st.lastLine,
      lastAt: st.lastAt, jumping: !!st.jump, holds: holdWords(), goal: goalView(), events: st.events.slice(-4) };
  }
  function holdWords() {
    const out = [];
    for (const [k, h] of Object.entries(st.hold)) {
      if (!h) continue;
      const i = h.inp;
      const v = k === "L2" || k === "R2" ? m(i.v) : m(i.x) + " " + m(i.y);
      out.push((k === "LOOK" ? "R3+RS" : k) + " " + v + (i.until ? " until near " + i.until.near : "") + (i.angle != null ? " until " + Math.round(i.angle) + " deg (" + Math.round(h.turned) + " so far)" : ""));
    }
    return out;
  }
  /** Her goal as she set it: words and reason verbatim, progress as facts. Stays 60 s after it ends. */
  function goalView() {
    const g = st.goal || (st.lastGoal && now() - (st.lastGoal.ended || 0) < 60000 ? st.lastGoal : null);
    if (!g) return null;
    return { words: g.words, reason: g.reason, target: g.place.label, action: g.action, state: g.state,
      left_m: g.left == null ? null : +g.left.toFixed(1), eta_s: g.eta == null || g.state !== "moving" ? null : Math.round(g.eta),
      blocked: !!g.blocked, for_s: Math.round(((g.ended || now()) - g.started) / 1000) };
  }
  return { start, frame, halt, held, putDown, lift, active, state, motionState, eventsSince, goalView, event, stopsLog, _st: st };   // event: fix_r23 ASTRA_PAD_LOOK_REPLY
}


/** Provenance for a hold. A take from her own pad goal, a speaker or turn
 *  request, a pointer click, or her own reach is never "unknown". Only a
 *  hold with truly no origin is unsolicited; that case asks her, and does
 *  not drop on the spot. "unknown" is not itself the auto/unasked family
 *  (the old /auto/ test would not have matched it, but auto:true plus a
 *  missing source produced source "unknown" and asked=false). */
const ASKED_HOLD_SOURCE = /^(pad_goal|pad|external_command|pointer|checkin_yield|astra_choice|her_choice|chat|turn|speaker|wren|jasper|hand_contact)$/i;
const UNASKED_HOLD_SOURCE = /^(auto|auto_take|auto_take_once|body_automatic|idle|wander|impulse|hands_rule)$/i;

export function sourceLooksUnasked(source) {
  const s = String(source || "").trim().toLowerCase();
  if (!s || s === "unknown") return false;
  return UNASKED_HOLD_SOURCE.test(s);
}

export function sourceLooksAsked(source) {
  const s = String(source || "").trim().toLowerCase();
  if (!s || s === "unknown") return false;
  return ASKED_HOLD_SOURCE.test(s);
}

/**
 * Build hold provenance from the pad command, take receipt, and live
 * goal context. A concurrent pad pick/take/place goal or _padTakeFor
 * wins over origin.auto === true.
 */
export function holdProvenance(input = {}) {
  const origin = input.origin || {};
  const id = input.id != null ? String(input.id) : (origin.id != null ? String(origin.id) : null);
  const sourceRaw = String(input.source || origin.source || "");
  const command_id = input.command_id || origin.command_id || origin.id || null;
  const turnKey = input.turnKey || origin.turnKey || input.turn_id || origin.turn_id || null;
  const autoFlag = origin.auto === true || input.auto === true;
  const goal = input.goal || null;
  const goalId = goal && (goal.target || goal.object || goal.id);
  const goalAsked = !!(goal && /^(pick|take|place|drop)$/i.test(String(goal.action || ""))
    && (!id || !goalId || String(goalId) === String(id)));
  const padTake = input.padTakeFor != null && id && String(input.padTakeFor) === String(id);
  const ownTake = input.ownTakeFor && id && String(input.ownTakeFor.id || input.ownTakeFor) === String(id);
  const hc = !!(input.hcFor && id && (input.hcFor === true || String(input.hcFor) === String(id) || input.hcFor.id === id));
  const askedByContext = !!(goalAsked || padTake || ownTake || hc || sourceLooksAsked(sourceRaw) || turnKey);
  const unaskedSource = sourceLooksUnasked(sourceRaw);
  const hasNamedOrigin = !!(sourceLooksAsked(sourceRaw) || (sourceRaw && sourceRaw !== "unknown") || command_id);
  const asked = askedByContext || (hasNamedOrigin && !unaskedSource && !autoFlag);
  let source = sourceRaw;
  if (!source || source === "unknown") {
    if (padTake || goalAsked) source = "pad_goal";
    else if (ownTake || hc) source = "her_choice";
    else if (turnKey) source = "turn";
    else source = "unknown";
  }
  return {
    asked: !!asked,
    unsolicited: !asked,
    source: String(source),
    command_id: command_id || null,
    turnKey: turnKey || null,
    id: id || null,
  };
}

/** Unsolicited holds go to a decision, never an instant drop. Asked holds stay. */
export function unsolicitedHoldPlan(prov) {
  if (prov && prov.asked) return { action: "keep", decide: false, drop: false };
  return { action: "decide", decide: true, drop: false };
}
