/* astra_self_touch.mjs -- ASTRA_TOUCH_SELF (staged 28 Oct 2026; only "1" turns it on).
 *
 * Her hand to a named part of her own body, and what both sides of that contact register.
 *
 *   * SELF_PARTS: each part is a point on the skin (a bone in her VRM plus an offset in her own
 *     character frame, scaled by her measured hips-to-head length) and an outward normal.
 *   * selfTouchAim(): the wrist target that puts the palm centre on that point. The arm solve is
 *     the existing reachToPoint (vrmDriver.setReach); this module never moves a bone itself. The
 *     aim is corrected every frame from where the palm actually is (closed loop), so the error of
 *     a straight wrist-to-palm guess does not stay in the result.
 *   * stepSelfTouch(): palm and fingertip of each hand against every part, both sides reported:
 *     the hand side ("left palm on right cheek: skin, ...") and the touched side ("right cheek
 *     pressed by the left hand"). Touched-side events are produced only for zones the soft-tissue
 *     instrument does not already cover (it covers chest-left/right, upper arms, forearms, thighs,
 *     calves); the hand side is produced for every contact.
 *
 * Wording: every string here is a plain fact. No first person, no feeling words, no choice words.
 * This module never starts an action; the page calls it only for a touch_self she issued.
 */
import * as THREE from "three";

export const SKIN = { name: "skin", hardness: 0.12, roughness: 0.10, friction: 0.62, springiness: 0.65,
                      effusivity: 0.30, tempC: 33.5 };
/* What covers each part. Unverified against her outfit in the live model (open question in the
   README): face, neck and hands are bare; the rest is the cover named here. */
export const COVER = {
  forehead: "skin", cheek_left: "skin", cheek_right: "skin", chin: "skin", neck: "skin",
  chest: "cloth", belly: "skin", hip_left: "cloth", hip_right: "cloth",
  thigh_left: "cloth", thigh_right: "cloth", knee_left: "skin", knee_right: "skin",
  upper_arm_left: "skin", upper_arm_right: "skin", forearm_left: "skin", forearm_right: "skin",
  hand_left: "skin", hand_right: "skin", palm_left: "skin", palm_right: "skin",
};
const COVER_WORDS = {
  skin: "skin: smooth, warm (about 33 C), gives slightly",
  cloth: "cloth: soft weave over the body, gives",
};
/* Parts. Face/neck/chest/belly/hips: a bone plus an offset in her character frame (+X her left,
 * +Y up, +Z forward; metres at scale 1) and an outward normal. Limbs: a point along the bone, pushed
 * out along the preferred side made perpendicular to the limb (`pref`, `alt`), by `d` metres.
 * `limb` names the arm a part belongs to (that hand cannot touch it). `soft`: the soft-tissue
 * instrument already reports the touched side of this zone. Offsets are unverified on the live model. */
export const SELF_PARTS = {
  forehead:    { zone: "forehead",     side: "right", bone: "head", off: [0, 0.11, 0.085], n: [0, 0.3, 1], r: 0.04 },
  cheek_left:  { zone: "left-cheek",   side: "left",  bone: "head", off: [0.045, 0.05, 0.075], n: [0.6, 0, 0.8], r: 0.03 },
  cheek_right: { zone: "right-cheek",  side: "right", bone: "head", off: [-0.045, 0.05, 0.075], n: [-0.6, 0, 0.8], r: 0.03 },
  chin:        { zone: "chin",         side: "right", bone: "head", off: [0, -0.01, 0.08], n: [0, -0.3, 1], r: 0.025 },
  neck:        { zone: "neck",         side: "right", bone: "neck", off: [0, 0.03, 0.05], n: [0, 0, 1], r: 0.035 },
  chest:       { zone: "chest-centre", side: "right", bone: "upperChest", altBone: "chest", off: [0, 0, 0.11], n: [0, 0, 1], r: 0.05 },
  belly:       { zone: "belly",        side: "right", bone: "spine", off: [0, 0, 0.1], n: [0, 0, 1], r: 0.06 },
  hip_left:    { zone: "left-hip",     side: "left",  bone: "hips", off: [0.14, -0.02, 0], n: [1, 0, 0], r: 0.05 },
  hip_right:   { zone: "right-hip",    side: "right", bone: "hips", off: [-0.14, -0.02, 0], n: [-1, 0, 0], r: 0.05 },
  thigh_left:      { zone: "left-thigh",      side: "left",  bone: "leftUpperLeg",  to: "leftLowerLeg",  at: 0.3, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.07, r: 0.06, soft: true },
  thigh_right:     { zone: "right-thigh",     side: "right", bone: "rightUpperLeg", to: "rightLowerLeg", at: 0.3, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.07, r: 0.06, soft: true },
  knee_left:       { zone: "left-knee",       side: "left",  bone: "leftLowerLeg",  to: "leftFoot",  at: 0.0, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.05, r: 0.04 },
  knee_right:      { zone: "right-knee",      side: "right", bone: "rightLowerLeg", to: "rightFoot", at: 0.0, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.05, r: 0.04 },
  upper_arm_left:  { zone: "left-upper-arm",  side: "left",  bone: "leftUpperArm",  to: "leftLowerArm",  at: 0.5, pref: [1, 0, 0], alt: [0, 0, 1], d: 0.045, r: 0.045, soft: true, limb: "left" },
  upper_arm_right: { zone: "right-upper-arm", side: "right", bone: "rightUpperArm", to: "rightLowerArm", at: 0.5, pref: [-1, 0, 0], alt: [0, 0, 1], d: 0.045, r: 0.045, soft: true, limb: "right" },
  forearm_left:    { zone: "left-forearm",    side: "left",  bone: "leftLowerArm",  to: "leftHand",  at: 0.5, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.035, r: 0.04, soft: true, limb: "left" },
  forearm_right:   { zone: "right-forearm",   side: "right", bone: "rightLowerArm", to: "rightHand", at: 0.5, pref: [0, 0, 1], alt: [0, 1, 0], d: 0.035, r: 0.04, soft: true, limb: "right" },
  hand_left:       { zone: "back of the left hand",  side: "left",  bone: "leftHand",  to: "leftMiddleProximal",  at: 0.6, hand: "back", pref: [1, 0, 0], alt: [0, 0, 1], d: 0.02, r: 0.035, limb: "left" },
  hand_right:      { zone: "back of the right hand", side: "right", bone: "rightHand", to: "rightMiddleProximal", at: 0.6, hand: "back", pref: [-1, 0, 0], alt: [0, 0, 1], d: 0.02, r: 0.035, limb: "right" },
  palm_left:       { zone: "left-palm",       side: "left",  bone: "leftHand",  to: "leftMiddleProximal",  at: 0.6, hand: "palm", pref: [-1, 0, 0], alt: [0, 0, 1], d: 0.02, r: 0.035, limb: "left" },
  palm_right:      { zone: "right-palm",      side: "right", bone: "rightHand", to: "rightMiddleProximal", at: 0.6, hand: "palm", pref: [1, 0, 0], alt: [0, 0, 1], d: 0.02, r: 0.035, limb: "right" },
};
/* Words she may use for a part (the move param is an enum of the keys above; these are aliases). */
export const PART_ALIASES = { face: "cheek_right", cheek: "cheek_right", head: "forehead", throat: "neck",
  breast: "chest", stomach: "belly", tummy: "belly", hip: "hip_right", thigh: "thigh_right",
  knee: "knee_right", arm: "forearm_left", forearm: "forearm_left", hand: "hand_left", palm: "palm_left" };
export const PART_NAMES = Object.keys(SELF_PARTS);

export function partOf(name) {
  const k = String(name || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (SELF_PARTS[k]) return k;
  return PART_ALIASES[k] || null;
}

const _v = new THREE.Vector3(), _w = new THREE.Vector3(), _q = new THREE.Quaternion();
const PALM_ALONG = 0.075;       // wrist to palm centre along the hand, metres at scale 1
const PALM_R = 0.03, TIP_R = 0.012;

/** Body scale: hips-to-head length against 0.52 m. Bounded, so one bad bone cannot blow it up. */
export function bodyScale(bone) {
  const h = bone("hips"), hd = bone("head");
  if (!h || !hd) return 1;
  h.getWorldPosition(_v); hd.getWorldPosition(_w);
  const d = _v.distanceTo(_w);
  return Number.isFinite(d) && d > 0 ? Math.max(0.5, Math.min(1.8, d / 0.52)) : 1;
}

/** Skin point and outward normal of a part, in world space. Returns false when a bone is missing. */
export function partPoint(bone, rootQ, part, outP, outN, scale = 1) {
  const P = SELF_PARTS[part];
  if (!P) return false;
  const b = bone(P.bone) || (P.altBone ? bone(P.altBone) : null);
  if (!b) return false;
  b.updateWorldMatrix(true, false);
  b.getWorldPosition(outP);
  if (P.to) {
    const t = bone(P.to);
    if (t) { t.updateWorldMatrix(true, false); t.getWorldPosition(_w); outP.lerp(_w, P.at); }
  }
  if (P.pref) {
    /* A limb: the outward side is the preferred direction made perpendicular to the limb's own
     * axis, so a seated thigh (along the floor) is felt on top and a standing one in front. */
    const t = P.to ? bone(P.to) : null;
    const axis = new THREE.Vector3(0, -1, 0);
    if (t) { t.getWorldPosition(_w); b.getWorldPosition(_v); if (_w.distanceTo(_v) > 1e-4) axis.copy(_w).sub(_v).normalize(); }
    let pn = null;
    if (P.hand) {
      const tmpP = new THREE.Vector3(), tmpT = new THREE.Vector3(), n2 = new THREE.Vector3();
      if (handPoints(bone, P.limb, tmpP, tmpT, n2, scale) && n2.lengthSq() > 0.5) pn = P.hand === "palm" ? n2 : n2.negate();
    }
    if (pn) outN.copy(pn);
    else {
      outN.set(P.pref[0], P.pref[1], P.pref[2]).applyQuaternion(rootQ);
      outN.addScaledVector(axis, -outN.dot(axis));
      if (outN.length() < 0.35) {
        outN.set(P.alt[0], P.alt[1], P.alt[2]).applyQuaternion(rootQ);
        outN.addScaledVector(axis, -outN.dot(axis));
      }
      outN.normalize();
    }
    outP.addScaledVector(outN, P.d * scale);
    return true;
  }
  _v.set(P.off[0], P.off[1], P.off[2]).multiplyScalar(scale).applyQuaternion(rootQ);
  outP.add(_v);
  outN.set(P.n[0], P.n[1], P.n[2]).normalize().applyQuaternion(rootQ);
  return true;
}

/** Which hand. A named hand is used if it can physically get there; a part on the left arm or left
 *  hand cannot be touched by the left hand (same limb) -- that comes back as a plain fact. */
export function chooseHand(part, hand) {
  const P = SELF_PARTS[part];
  if (!P) return { side: null, fact: "touch_self: no such part" };
  const h = hand === "left" || hand === "right" ? hand : null;
  if (P.limb) {
    const other = P.limb === "left" ? "right" : "left";
    if (h && h === P.limb) return { side: null, fact: `touch_self: the ${h} hand is on the same arm as the ${P.zone}` };
    return { side: other, fact: null };
  }
  if (h) return { side: h, fact: null };
  return { side: P.side === "left" ? "left" : "right", fact: null };
}

/** Palm centre and fingertip of a hand, and the palm normal (null when the fingers are missing). */
export function handPoints(bone, side, palm, tip, palmN, scale = 1) {
  const hb = bone(side + "Hand");
  if (!hb) return false;
  hb.updateWorldMatrix(true, false); hb.getWorldPosition(palm);
  const mp = bone(side + "MiddleProximal"), md = bone(side + "MiddleDistal"), mi = bone(side + "MiddleIntermediate");
  const ip = bone(side + "IndexProximal"), lp = bone(side + "LittleProximal");
  if (mp) {
    mp.updateWorldMatrix(true, false); mp.getWorldPosition(_w);
    const along = _w.clone().sub(palm);
    if (md && mi) {
      md.updateWorldMatrix(true, false); mi.updateWorldMatrix(true, false);
      md.getWorldPosition(tip); mi.getWorldPosition(_v);
      tip.add(tip.clone().sub(_v).multiplyScalar(0.9));
    } else tip.copy(palm).addScaledVector(along, 2.0);
    if (palmN) {
      if (ip && lp) {
        ip.updateWorldMatrix(true, false); lp.updateWorldMatrix(true, false);
        ip.getWorldPosition(_v); lp.getWorldPosition(_w);
        const across = _v.clone().sub(_w);   // toward the thumb
        palmN.copy(side === "left" ? along.clone().cross(across) : across.clone().cross(along)).normalize();
      } else palmN.set(0, 0, 0);
    }
    palm.addScaledVector(along, 0.6);
    return true;
  }
  const fa = bone(side + "LowerArm");
  if (!fa) return false;
  fa.updateWorldMatrix(true, false); fa.getWorldPosition(_v);
  const dir = palm.clone().sub(_v).normalize();
  tip.copy(palm).addScaledVector(dir, 0.17 * scale);
  palm.addScaledVector(dir, PALM_ALONG * scale);
  if (palmN) palmN.set(0, 0, 0);
  return true;
}

/** Create the per-page state. */
export function createSelfTouch() {
  return { intent: null, contacts: {}, events: [], aim: new THREE.Vector3(), _skin: new THREE.Vector3(),
           _n: new THREE.Vector3(), _palm: new THREE.Vector3(), _tip: new THREE.Vector3(), _pn: new THREE.Vector3(),
           _sh: new THREE.Vector3(), started: false };
}

/** Start a touch: returns {ok, side, fact}. `press` is "light" (default) or "firm". */
export function startSelfTouch(st, bone, rootQ, part, hand, seconds = 3, press = "light") {
  const p = partOf(part);
  if (!p) return { ok: false, side: null, fact: "touch_self: no such part: " + String(part || "").slice(0, 24) };
  const ch = chooseHand(p, hand);
  if (!ch.side) return { ok: false, side: null, fact: ch.fact };
  const scale = bodyScale(bone);
  if (!partPoint(bone, rootQ, p, st._skin, st._n, scale)) return { ok: false, side: ch.side, fact: "touch_self: part not found on this body" };
  st.intent = { part: p, side: ch.side, left: Math.max(0.6, Math.min(20, +seconds || 3)), press: press === "firm" ? "firm" : "light",
                scale, t: 0, arrived: false, minGap: 9 };
  selfTouchAim(st, bone, rootQ, true);
  return { ok: true, side: ch.side, fact: null };
}

/* ASTRA_SELF_STROKE (affective_touch_pkg, 30 Oct 2026). A motion she may add to a touch_self: "stroke"
 * moves the target slowly back and forth along the part (about 4-8 cm/s, the gentle-stroke range), "pat"
 * lifts it off the part and lands it again, about once a second. The page sets intent.motion only when
 * the switch is on; without it nothing below runs and the aim is exactly as before. */
export const SELF_MOTIONS = Object.freeze({ stroke: { period: 1.0, arc: 0.4, depth: -0.004 }, pat: { period: 0.9 } });
function _motionOffset(it, bone, rootQ, want, n, s) {
  const P = SELF_PARTS[it.part];
  if (!P) return;
  const ph = Math.PI * 2 * (it.t || 0);
  if (it.motion === "pat") {
    const lift = (P.r + PALM_R + 0.025) * s;
    want.addScaledVector(n, lift * 0.5 * (1 - Math.cos(ph / SELF_MOTIONS.pat.period)));
    return;
  }
  /* Stroke: the palm slides over the part's surface. Her body feels a part as a round patch around one
   * skin point (radius P.r + palm), so the palm centre swings in an arc on that patch, aimed a few millimetres
   * out (the closed loop settles it just onto the patch: a light touch), along the part's length: a light moving touch, the kind the body reads as stroked. */
  const along = new THREE.Vector3(), a = new THREE.Vector3(), b2 = new THREE.Vector3();
  const b = bone(P.bone) || (P.altBone ? bone(P.altBone) : null);
  const to = P.to ? bone(P.to) : null;
  if (b && to) { b.getWorldPosition(a); to.getWorldPosition(b2); along.copy(b2).sub(a); }
  else along.set(0, 1, 0).applyQuaternion(rootQ);
  along.addScaledVector(n, -along.dot(n));
  if (along.lengthSq() < 1e-8) return;
  along.normalize();
  const th = SELF_MOTIONS.stroke.arc * Math.sin(ph / SELF_MOTIONS.stroke.period);
  const dir = n.clone().multiplyScalar(Math.cos(th)).addScaledVector(along, Math.sin(th));
  const skin = want.clone().addScaledVector(n, -(it.press === "firm" ? 0.0 : 0.012) * s);
  want.copy(skin).addScaledVector(dir, (P.r + PALM_R - SELF_MOTIONS.stroke.depth) * s);
}

/** ASTRA_MIRROR_PLAIN: what her hands are on now, read without draining (for the mirror's hand fact). */
export function handsNow(st) {
  const out = [];
  for (const [key, c] of Object.entries((st && st.contacts) || {})) {
    if (!c || !c.on) continue;
    const [side, part] = key.split(":");
    const P = SELF_PARTS[part];
    if (!P) continue;
    const it = st.intent;
    out.push({ hand: side, touching: P.zone, contact: c.via,
               ...(it && it.motion && it.side === side && it.part === part ? { motion: it.motion } : {}) });
  }
  return out.slice(0, 4);
}

/** Recompute the wrist target. First call: a straight guess from the shoulder; then closed loop on the
 *  measured palm. Returns st.aim (live Vector3, pass it to vrmDriver.setReach once). */
export function selfTouchAim(st, bone, rootQ, first = false) {
  const it = st.intent;
  if (!it) return null;
  const s = it.scale;
  if (!partPoint(bone, rootQ, it.part, st._skin, st._n, s)) return null;
  const stand = (it.press === "firm" ? 0.0 : 0.012) * s;
  const want = st._skin.clone().addScaledVector(st._n, stand);   // where the palm centre should be
  if (it.motion === "stroke" || it.motion === "pat") _motionOffset(it, bone, rootQ, want, st._n, s);   // ASTRA_SELF_STROKE; absent when off
  const sh = bone(it.side + "UpperArm");
  if (first || !st.started) {
    if (sh) { sh.updateWorldMatrix(true, false); sh.getWorldPosition(st._sh); } else st._sh.copy(want).add(new THREE.Vector3(0, 0.2, 0));
    const d = want.clone().sub(st._sh).normalize();
    st.aim.copy(want).addScaledVector(d, -PALM_ALONG * s);
    st._base = st.aim.clone();
    st.started = true;
    return st.aim;
  }
  if (handPoints(bone, it.side, st._palm, st._tip, null, s)) {
    const err = want.clone().sub(st._palm);
    const m = err.length();
    if (m > 1e-4) st.aim.addScaledVector(err, Math.min(1, 0.6 * Math.min(1, 0.08 / m)));
    /* No wind-up: when the part is out of the arm's range the error never closes, and an aim that
     * keeps integrating it would run off. The correction stays within 12 cm of the first guess
     * (re-based on the moving part), and the shortfall is what reachToPoint reports. */
    if (st._base) {
      const base = want.clone().sub(st._sh).normalize().multiplyScalar(-PALM_ALONG * s).add(want);
      const off = st.aim.clone().sub(base);
      if (off.length() > 0.12 * s) off.setLength(0.12 * s);
      st.aim.copy(base).add(off);
    }
  }
  return st.aim;
}

function _feelWords(part) { return COVER_WORDS[COVER[part] || "skin"] || COVER_WORDS.skin; }

/** One frame. `dt` seconds, `nowS` wall seconds. Emits events into st.events. */
export function stepSelfTouch(st, bone, rootQ, dt, nowS) {
  if (!(dt > 0)) return;
  const scale = bodyScale(bone);
  const seen = {};
  for (const side of ["left", "right"]) {
    if (!handPoints(bone, side, st._palm, st._tip, st._pn, scale)) continue;
    const palm = st._palm.clone(), tip = st._tip.clone(), pn = st._pn.clone();
    for (const part of PART_NAMES) {
      const P = SELF_PARTS[part];
      if (P.limb === side) continue;                       // a hand does not touch its own arm
      if (!partPoint(bone, rootQ, part, st._skin, st._n, scale)) continue;
      const rr = P.r * scale;
      const dPalm = palm.distanceTo(st._skin), dTip = tip.distanceTo(st._skin);
      const gP = dPalm - (rr + PALM_R * scale), gT = dTip - (rr + TIP_R * scale);
      const g = Math.min(gP, gT);
      const key = side + ":" + part;
      let c = st.contacts[key];
      const on = c && c.on ? g < 0.006 * scale : g < 0;
      if (!on) {
        if (c) { if (c.on) _emit(st, c, side, part, nowS); delete st.contacts[key]; }
        continue;
      }
      seen[key] = true;
      if (!c) c = st.contacts[key] = { on: false, frames: 0, seconds: 0, peak: 0, path: 0, last: null, via: "palm" };
      c.frames++;
      const viaTip = gT < gP;
      let via = viaTip ? "fingertips" : "palm";
      if (!viaTip && pn.lengthSq() > 0.5) {
        const toward = st._skin.clone().sub(palm).normalize();
        const dd = pn.dot(toward);
        via = dd > 0.3 ? "palm" : (dd < -0.3 ? "back of the hand" : "side of the hand");
      } else if (!viaTip) via = "hand";
      const at = viaTip ? tip : palm;
      const inten = Math.max(0.05, Math.min(1, -g / (rr * 0.8) + 0.15));
      if (c.frames >= 4) c.on = true;
      if (c.on) {
        c.seconds += dt; c.peak = Math.max(c.peak, inten); c.via = via;
        if (c.last) c.path += c.last.distanceTo(at);
        c.last = at.clone();
      }
    }
  }
  for (const key of Object.keys(st.contacts)) if (!seen[key] && st.contacts[key] && !st.contacts[key].on) delete st.contacts[key];
  if (st.intent) {
    st.intent.left -= dt; st.intent.t += dt;
  }
}

function _expected(st, side, part) {
  return !!(st.intent && st.intent.side === side && st.intent.part === part);
}

function _emit(st, c, side, part, nowS) {
  if (c.seconds < 0.15) return;
  const P = SELF_PARTS[part];
  const speed = c.seconds > 0.2 ? c.path / c.seconds : 0;
  const kind = speed > 0.045 && c.peak < 0.3 ? "stroked" : "pressed";
  const expected = _expected(st, side, part) || !!c.expected;
  const base = { kind, seconds: +c.seconds.toFixed(2), travel: +c.path.toFixed(3), by: "self", expected, at: nowS };
  st.events.push({ ...base, side: "hand", zone: side + "-" + (c.via === "fingertips" ? "fingertips" : "palm"), hand: side,
                   contact: c.via, touching: P.zone, intensity: +(c.peak * (expected ? 0.5 : 1)).toFixed(3),
                   feel: { material: COVER[part] || "skin", words: _feelWords(part) } });
  if (!P.soft) {
    st.events.push({ ...base, side: "skin", zone: P.zone, hand: side, contact: c.via,
                     intensity: +(c.peak * (expected ? 0.5 : 1)).toFixed(3),
                     feel: { material: "skin", words: "a hand: " + _feelWords(side === "left" ? "palm_left" : "palm_right") } });
  }
  while (st.events.length > 12) st.events.shift();
}

/** Mark live contacts that belong to the running intent, so their release is filed as foreseen. */
export function noteIntent(st) {
  if (!st.intent) return;
  const c = st.contacts[st.intent.side + ":" + st.intent.part];
  if (c && c.on) { c.expected = true; st.intent.arrived = true; }
}

/** Drain for the body report: live contacts (both sides) and finished events. Null when empty. */
export function drainSelfTouch(st) {
  const touching = [];
  for (const [key, c] of Object.entries(st.contacts)) {
    if (!c.on) continue;
    const [side, part] = key.split(":");
    const P = SELF_PARTS[part];
    touching.push({ hand: side, contact: c.via, touching: P.zone, seconds: +c.seconds.toFixed(1),
                    intensity: +c.peak.toFixed(3), expected: _expected(st, side, part) || !!c.expected,
                    feel: { material: COVER[part] || "skin", words: _feelWords(part) }, touchedSide: !P.soft });
  }
  const events = st.events.splice(0);
  if (!touching.length && !events.length) return null;
  return { touching: touching.slice(0, 4), events };
}

/** Distance from the palm centre to the part's skin point, metres (for the receipt and the probe). */
export function palmGap(st, bone, rootQ) {
  const it = st.intent;
  if (!it) return null;
  if (!partPoint(bone, rootQ, it.part, st._skin, st._n, it.scale)) return null;
  if (!handPoints(bone, it.side, st._palm, st._tip, null, it.scale)) return null;
  return st._palm.distanceTo(st._skin);
}
