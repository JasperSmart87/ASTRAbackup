// astra_unified_body.mjs -- STAGED, pure (no DOM, no THREE). Wren, 19 Nov 2026. Switch: ASTRA_UNIFIED_BODY (off by default).
// The intent slot: Astra says "go to / touch / pick up / hold / put down [thing]"; the slot runs the exported unified policy (a tanh MLP, weights
// in static/data/unified_body_weights.json) and tells her the result in plain words with a reason. On ANY error, timeout or missing dependency it
// calls deps.fallback(item) once, which hands the request to her CURRENT scripted reach, unchanged. It never starts by itself: no unprompted
// moves, sits or lie-downs (it can only be started by start(), which her own words trigger).
import { LAWS, REACH, gripNeed, comOffset, handGap, newLawsState, stepLaws, feedbackLine } from "/static/js/astra_body_laws.mjs";
import { noMoveFail } from "/static/js/astra_ub_queue.mjs";
import { createStallRule, stallProgress, seedFrom, UB_STALL, UB_STALL_NO_MOVE_S, UB_A13_STD } from "/static/js/astra_ub_stall.mjs";   // ASTRA_UB_STALL_ESCAPE (build 79): unused unless deps.stallEscape === true

export const INTENTS = ["go_to", "touch", "pick_up", "hold", "put_down"];
export const NRAY = 8, H_MID = 1.05, SLIP_WINDOW = LAWS.SLIP_WINDOW_S;
const DEAD_MOVE = 0.2, DEAD_TURN = 0.1, DT_STEP = 0.05;   // trainer step = 3 sub-steps of 1/60 s

/** "touch crystal2", "pick up the ball", "go to the desk", "hold the cup", "put down the book" -> {intent, words, thing} or null. */
export function parseUnifiedIntent(text) {
  const s = String(text == null ? "" : text).trim().replace(/[.!?]+$/, "");
  const m = /^(?:please\s+)?(go to|go|walk to|touch|pick up|pick|grab|take|hold|keep holding|put down|put|set down|place)\s*(?:the\s+|a\s+|an\s+|my\s+)?(.*)$/i.exec(s);
  if (!m) return null;
  const v = m[1].toLowerCase(), rest = m[2].trim().replace(/\s+/g, "_").toLowerCase();
  const intent = /^(go to|go|walk to)$/.test(v) ? "go_to" : v === "touch" ? "touch" : /^(pick up|pick|grab|take)$/.test(v) ? "pick_up"
    : /^(hold|keep holding)$/.test(v) ? "hold" : "put_down";
  if (!rest && intent !== "hold" && intent !== "put_down") return null;
  return { intent, thing: rest || null, words: s };
}

/** Offer the learned slot the same intent from a pad item: her words if they
 *  parse, or a single compiled press (X touch, R1 pick up, PUTDOWN put down).
 *  parseUnifiedIntent itself is unchanged. Never throws. */
/** Pad often compiles a touch or walk as "go <thing> and touch it".
 *  parseUnifiedIntent would then take the thing as "desk_and_touch_it", which
 *  is not a room id, so _ubStart fails not-found without refused=true and
 *  _padStart silently falls through to the scripted goal. Intercept here.
 *  Leave parseUnifiedIntent unchanged. Sit/lie after go are not slot intents. */
function intentFromGoAndAct(raw) {
  const s = String(raw == null ? "" : raw).trim().replace(/[.!?]+$/, "");
  const m = /^(?:please\s+)?(?:go(?:\s+to)?|walk(?:\s+to)?)\s+(?:the\s+|a\s+|an\s+|my\s+)?([a-z][a-z0-9_-]*)\s+and\s+(touch(?:\s+it)?|pick(?:\s+it)?(?:\s+up)?|grab(?:\s+it)?|take(?:\s+it)?|hold(?:\s+it)?|put(?:\s+it)?(?:\s+down)?|sit|lie|sleep)\s*$/i.exec(s);
  if (!m) return null;
  const thing = m[1].toLowerCase();
  const act = m[2].toLowerCase();
  const intent = /^touch/.test(act) ? "touch"
    : /^(pick|grab|take)/.test(act) ? "pick_up"
    : /^hold/.test(act) ? "hold"
    : /^put/.test(act) ? "put_down"
    : null;
  if (!intent) return { skip: true };   // sit/lie/sleep: not a slot intent; do not glue the thing name
  return { intent, thing, words: String(raw).trim() };
}

export function intentFromPad(item) {
  if (!item || typeof item !== "object") return null;
  const raw = (typeof item.inputs === "string" ? item.inputs
    : (item.goal && typeof item.goal.words === "string" ? item.goal.words
      : (typeof item.words === "string" ? item.words : ""))).trim();
  const compound = raw ? intentFromGoAndAct(raw) : null;
  if (compound) return compound.skip ? null : compound;
  const fromWords = raw ? parseUnifiedIntent(raw) : null;
  if (fromWords) return fromWords;
  const m = /^(?:x|cross)\s+(?:the\s+|a\s+|an\s+|my\s+)?([a-z][a-z0-9_-]*)$/i.exec(raw);
  if (m) return { intent: "touch", thing: m[1].toLowerCase(), words: raw };
  const p = /^(?:r1|grab)\s+(?:the\s+|a\s+|an\s+|my\s+)?([a-z][a-z0-9_-]*)$/i.exec(raw);
  if (p) return { intent: "pick_up", thing: p[1].toLowerCase(), words: raw };
  const d = /^(?:put_down|putdown)\s*(?:the\s+|a\s+|an\s+|my\s+)?([a-z][a-z0-9_-]*)?$/i.exec(raw);
  if (d) return { intent: "put_down", thing: d[1] ? d[1].toLowerCase() : null, words: raw };
  const inputs = Array.isArray(item.inputs) ? item.inputs.filter((x) => x && x.c) : [];
  if (inputs.length === 1) {
    const c = inputs[0], arg = c.arg ? String(c.arg).toLowerCase() : null;
    if (c.c === "X" && arg && !c.self) return { intent: "touch", thing: arg, words: raw || ("touch " + arg) };
    if (c.c === "R1" && arg) return { intent: "pick_up", thing: arg, words: raw || ("pick up " + arg) };
    if (c.c === "PUTDOWN") return { intent: "put_down", thing: arg, words: raw || "put down" };
  }
  return null;
}

export function stickOut(x, y, t) {   // the trainer's output stage: clip, 0.2 move deadzone, 0.1 turn deadzone, rescaled
  const cl = (v) => Math.max(-1, Math.min(1, v)); x = cl(x); y = cl(y); t = cl(t);
  const m = Math.hypot(x, y);
  if (m < DEAD_MOVE) { x = 0; y = 0; } else { const k = (Math.min(m, 1) - DEAD_MOVE) / (1 - DEAD_MOVE) / m; x *= k; y *= k; }
  t = Math.abs(t) < DEAD_TURN ? 0 : Math.sign(t) * (Math.abs(t) - DEAD_TURN) / (1 - DEAD_TURN);
  return [x, y, t];
}
/* ASTRA_UNIFIED_STAGE13 (20 Nov 2026): the trainer's route handling for the stage-13a policy. Used only when deps.stage13 is true; every use below is guarded, so with it off nothing changes.
 * trimVia = trainer FastBodyEnv._left under ROUTE_POP_VIS=1, ROUTE_ARRIVE_R=0.22: while the first waypoint is within 0.45 m, drop it if the next node (the goal for the last one) is in clear
 * line from the body, or if it is closer than arriveR. clear(a,b) -> bool is ground.clearSegment. */
export function trimVia(via, x, z, gx, gz, clear, arriveR = 0.22) {
  const v = via.slice();
  while (v.length) {
    const d = Math.hypot(v[0][0] - x, v[0][1] - z); if (!(d < 0.45)) break;
    const nxt = v.length > 1 ? v[1] : [gx, gz];
    if (!(d < arriveR) && !clear({ x, z }, { x: nxt[0], z: nxt[1] })) break;
    v.shift();
  }
  return v;
}
export function routeLen(x, z, via, gx, gz) { let L = 0, px = x, pz = z; for (const w of via) { L += Math.hypot(w[0] - px, w[1] - pz); px = w[0]; pz = w[1]; } return L + Math.hypot(gx - px, gz - pz); }
/** stop rule (trainer UnifiedBodyEnv.stop_rule, UB_STOP_RULE=1; policy only): go_to with a thing to face, inside the arrival radius, speed < 0.3, facing off by more than 25 deg ->
 * zero the move stick, turn toward the thing with 0.35 + 0.5 x |angle| (cap 1). raw = policy.raw output (copied, never mutated). c = {intent, face, x, z, yaw, speed, gx, gz, R, cx, cz}. */
export function stopRule(raw, c) {
  const a = Float32Array.from(raw); for (let i = 0; i < 6; i++) a[i] = Math.max(-1, Math.min(1, a[i]));
  if (c.intent !== "go_to" || !c.face) return a;
  if (Math.hypot(c.gx - c.x, c.gz - c.z) > c.R || c.speed >= 0.3) return a;
  const dc = Math.hypot(c.cx - c.x, c.cz - c.z); if (dc < 1e-3) return a;
  const d = Math.atan2(Math.sin(Math.atan2(c.cx - c.x, c.cz - c.z) - c.yaw), Math.cos(Math.atan2(c.cx - c.x, c.cz - c.z) - c.yaw));
  if (Math.abs(d) <= 0.4363323129985824) return a;      // 25 deg
  const cb = bodyFrame(c.yaw, c.cx - c.x, c.cz - c.z), fa = Math.atan2(cb[0], cb[1]);
  a[0] = 0; a[1] = 0; a[2] = Math.sign(fa || 1) * Math.min(1, 0.35 + 0.5 * Math.abs(fa));
  return a;
}
const bodyFrame = (yaw, dx, dz) => { const fx = Math.sin(yaw), fz = Math.cos(yaw), rx = Math.cos(yaw), rz = -Math.sin(yaw); return [dx * rx + dz * rz, dx * fx + dz * fz]; };

function handGapTaper(deps, body, b, e, pt) {
  return handGap(body, b, e, pt, { taper: !(deps && deps.reachTaper === false) });
}

/** Observation[48] from a plain percept (see tools/gen_golden.py for the exact fields). Parity-tested against the trainer's own obs. */
export function buildObs(p) {
  const y = p.yaw, c = (u, s = 3.0) => Math.max(-s, Math.min(s, u));
  const w1 = p.via.length ? p.via[0] : [p.gx, p.gz], w2 = p.via.length > 1 ? p.via[1] : [p.gx, p.gz];
  const a = bodyFrame(y, w1[0] - p.x, w1[1] - p.z), b = bodyFrame(y, w2[0] - p.x, w2[1] - p.z), g = bodyFrame(y, p.gx - p.x, p.gz - p.z);
  const dg = Math.hypot(p.gx - p.x, p.gz - p.z);
  const v = bodyFrame(y, p.dir[0] * p.speed, p.dir[1] * p.speed);
  const cb = bodyFrame(y, p.cx - p.x, p.cz - p.z);
  const o = [c(a[0] / 2), c(a[1] / 2), c(b[0] / 2), c(b[1] / 2), c(g[0] / 2), c(g[1] / 2), Math.min(dg, 10) / 5,
    Math.min(p.prevLeft, 30) / 10, p.R, v[0] / 1.85, v[1] / 1.85, p.speed / p.cruise, p.cruise / 1.85,
    c(p.yawRate / 3), Math.min(1, dg / Math.max(p.R, 0.05)) - 0.5, p.via.length === 0 ? 1.0 : 0.0,
    p.aPrev[0], p.aPrev[1], p.aPrev[2], Math.min(p.t / p.tmax, 1.0), p.noroute ? 1.0 : 0.0, Math.log(Math.max(dg, 0.01)) / 3,
    c(cb[0] / 2), c(cb[1] / 2), p.face ? 1.0 : 0.0, ...p.rays, p.h - H_MID];
  const oh = INTENTS.map((i) => (p.intent === i ? 1.0 : 0.0));
  let gap = 1.0, dist3 = 3.0;
  if (p.intent !== "go_to" && p.intent !== "hold") { const hg = handGap({ x: p.x, z: p.z, yaw: p.yaw }, p.b, p.e, { x: p.contactPt[0], z: p.contactPt[1], h: p.contactPt[2] }); gap = hg.gap; dist3 = hg.dist3; }
  const com = comOffset(p.b, p.e, p.massHeld, p.speed);
  return Float32Array.from([...o, ...oh, p.b, p.e, p.g, p.held ? 1.0 : 0.0, gap <= LAWS.TOUCH_GAP ? 1.0 : 0.0,
    Math.min(gap, 1.5) / 0.6, Math.min(dist3, 3.0) / 1.5, Math.min(p.mass / 5.0, 3.0), (0.17 - com) * 10]);
}

/** her rule, copied verbatim from astra_body_pad.mjs holdLift (kept as the refusal gate, rooted included). */
export function liftVerdict(thing) {
  if (!thing) return null;
  if (thing.rooted || !(Number(thing.weightKg) <= LAWS.LIFT_MAX_KG)) return "too heavy";
  return true;
}
function whyTooHeavy(th) { return th.rooted ? "too heavy (" + th.id + " is rooted)" : "too heavy (" + Number(th.weightKg).toFixed(1) + " kg, limit " + LAWS.LIFT_MAX_KG + " kg)"; }

/**
 * deps (all from the page; any missing required one -> fallback with a plain reason):
 *   thing(id) -> {id, weightKg, rooted, center:{x,z}, topH, contactPoint(bodyX, bodyZ) -> [x,z,h]} | null
 *   body() -> {x,z,yaw,speed,yawRate,dir:[dx,dz]}            route(gx,gz) -> [[x,z],...] ([] = direct, null = no route)
 *   rays() -> number[NRAY] in 0..1                            drive({x,y,turn}) ; stopDrive()
 *   setBend(v), setReach(v)  (v in 0..1)                      attach(id) -> bool, release(id)
 *   fallback(item, reason) -> void                            now() -> ms
 */
export function createUnifiedSlot(policy, deps) {
  const st = { active: null };
  const wrap = (fn) => { try { return fn(); } catch (err) { return fail("error: " + (err && err.message ? err.message : err)); } };
  function fail(reason) {
    const it = st.active; st.active = null;
    if (it && it.stall) it.stall.finish(false, it.t, reason);   // build 79: an open stall episode gets its honest verdict (a no-op unless the switch built a rule)
    try { deps.stopDrive && deps.stopDrive(); deps.setBend && deps.setBend(0); deps.setReach && deps.setReach(0); } catch (_) {}
    try { deps.fallback && deps.fallback(it && it.item, reason); } catch (_) {}
    return { done: true, fellBack: true, ok: false, said: "the learned body could not do it (" + reason + "); handing it to my usual reach" };
  }
  function done(ok, said, extra) { const it = st.active; st.active = null; if (it && it.stall) it.stall.finish(!!ok, it.t, said); try { deps.stopDrive && deps.stopDrive(); } catch (_) {} return { done: true, ok, said, ...(extra || {}), intent: it && it.intent, thing: it && it.thingId }; }

  function start(item) {   // item: {intent, thing, words}
    return wrap(() => {
      if (st.active) return { ok: false, said: "already doing something (" + st.active.words + ")" };
      const need = ["thing", "body", "route", "rays", "drive", "setBend", "setReach", "attach", "release"].concat(deps.stage13 ? ["clear"] : []).filter((k) => typeof deps[k] !== "function");
      if (need.length) return fail("page hooks missing: " + need.join(", "));
      const intent = item.intent, th = item.thing ? deps.thing(item.thing) : null;
      if (item.thing && !th) return { ok: false, said: "I can't find '" + item.thing + "' here" };   // her usual path would also fail: not a fallback case
      if (intent === "pick_up") {   // the refuse decision runs BEFORE any reach or grip
        const v = liftVerdict(th);
        if (v !== true) return { ok: false, refused: true, said: v === "too heavy" ? whyTooHeavy(th) : "no profile for it: reaching instead", ...(v === null ? { fellBack: true } : {}) };
      }
      const L = newLawsState(); const goal = th ? th.center : null;
      const s = { intent, thingId: th ? th.id : null, th, words: item.words || "", item, laws: L, t: 0, aPrev: [0, 0, 0], held: false, touched: false, contactT: 0, heldT: 0,
        mass: th ? Number(th.weightKg) || 0.3 : 0.3, cruise: item.cruise != null ? item.cruise : 1.3, R: intent === "go_to" ? 0.6 : 0.3, face: intent === "go_to", step: 0, accT: 0 };
      if (intent === "hold" || intent === "put_down") {   // starts with the thing already in the hand
        const carried = deps.carrying ? deps.carrying() : null;
        if (!carried) return { ok: false, said: intent === "hold" ? "I am not holding anything" : "I have nothing in my hand to put down" };
        s.thingId = carried.id; s.mass = Number(carried.weightKg) || 0.3; L.massHeld = s.mass; s.held = true; L.g = Math.min(1, gripNeed(s.mass) + 0.1); L.e = 0.25;
      }
      const b0 = deps.body();
      s.gx = goal ? goal.x : b0.x; s.gz = goal ? goal.z : b0.z;
      if (deps.stage13 && deps.clamp && goal) { const c = deps.clamp(goal.x, goal.z); s.gx = c.x; s.gz = c.z; }   // stage 13/14: the trainer's goal is the floor point nearest the thing's centre (a standable point, not the centre inside its footprint)
      if (deps.stage13 && intent === "go_to" && goal && deps.goRadius === "gap") s.R = Math.max(0.15, 0.65 - Math.hypot(s.gx - goal.x, s.gz - goal.z));   // 5n: Astra chose 0.6 m; the trainer now uses UB_GO_R=0.6 too, so the default is her 0.6 (set above); deps.goRadius = "gap" = the old trainer formula max(0.15, 0.8 - 0.15 - gap)
      if (deps.stage13 && item.goal) { s.gx = item.goal[0]; s.gz = item.goal[1]; } if (deps.stage13 && item.R != null) s.R = item.R;   // test hooks (the trainer's floor goal and radius); the page never passes them
      if (intent === "hold") { const sp = deps.holdSpot ? deps.holdSpot() : null; if (!sp) return fail("no spot to hold it at"); const c = deps.stage13 && deps.clamp ? deps.clamp(sp.x, sp.z) : sp; s.gx = c.x; s.gz = c.z; }
      const via = deps.route(s.gx, s.gz); if (via === null) return { ok: false, said: "no route to it" };
      s.s13 = !!deps.stage13; if (s.s13) s.face = item.face != null ? !!item.face : intent !== "hold"; s.via = s.s13 ? trimVia(via, b0.x, b0.z, s.gx, s.gz, deps.clear) : via; const Lr = s.s13 ? routeLen(b0.x, b0.z, s.via, s.gx, s.gz) : Math.hypot(s.gx - b0.x, s.gz - b0.z); s.tmax = Lr / s.cruise * 1.8 + 6.0 + (intent === "go_to" || intent === "hold" ? 0 : 8.0);
      s.prevLeft = Lr; s.startLeft = Lr; s.h = th ? (item.h != null ? item.h : th.topH != null ? Math.min(th.topH - 0.02, 1.85) : H_MID) : H_MID;
      if (s.s13 && deps.stallEscape === true) {   // build 79 (ASTRA_UB_STALL_ESCAPE): the stall rule needs the stage-13 route/obs it was validated with; off = no rule object, no new call anywhere
        const seed = deps.stallSeed ? deps.stallSeed(item) : seedFrom([intent, s.thingId, b0.x.toFixed(2), b0.z.toFixed(2), s.words].join("|"));
        s.stall = createStallRule(seed, deps.stallStd || UB_A13_STD, deps.stallCfg || UB_STALL, (ev) => { if (typeof deps.stallEvent === "function") deps.stallEvent({ ...ev, intent, thing: s.thingId, words: s.words, left: s.stallLeft, gap: s.stallGap }); }, deps.stallGauss || null);   // stallGauss: test hook only (absent on the page)
      }
      st.active = s; return { ok: true, started: true, said: "starting: " + (s.words || intent) };
    });
  }

  function frame(dt) {
    const s = st.active; if (!s) return null;
    return wrap(() => {
      s.accT += dt; if (s.accT < DT_STEP) return null; const h = s.accT; s.accT = 0;     // policy runs at the trainer's 20 Hz
      const b = deps.body(); s.t += h; s.step++;
      if (s.s13 ? (s.step > 1 && (s.step - 1) % 10 === 0) : s.step % 10 === 0) { const v = deps.route(s.gx, s.gz); if (v === null) s.noroute = true; else { s.via = v; s.noroute = false; } }
      const pt = s.th && s.intent !== "hold" && s.intent !== "go_to" ? s.th.contactPoint(b.x, b.z) : [0, 0, 0];
      const L = s.laws;
      if (s.s13) s.via = trimVia(s.via, b.x, b.z, s.gx, s.gz, deps.clear);
      if (s.s13 && s.intent === "touch" && s.step > 1) {   // stage 13/14: the trainer's contact timer runs on the post-move pose inside step(); same shift as the grab below
        const g0 = handGapTaper(deps, { x: b.x, z: b.z, yaw: b.yaw }, L.b, L.e, { x: pt[0], z: pt[1], h: pt[2] });
        if (g0.gap <= LAWS.TOUCH_GAP) { s.contactT += h; if (s.contactT >= 0.3) return done(true, feedbackLine(L, { touched: true, gapCm: g0.gap * 100 })); } else s.contactT = 0;
      }
      if (s.s13 && s.intent === "pick_up" && !s.held && s.step > 1) {   // stage 13/14: the trainer closes the hand on the post-move pose inside step(), so held is already 1 in the NEXT observation; test it here, on the new pose, before the observation is built
        const g0 = handGapTaper(deps, { x: b.x, z: b.z, yaw: b.yaw }, L.b, L.e, { x: pt[0], z: pt[1], h: pt[2] });
        if (g0.gap <= LAWS.TOUCH_GAP && L.g >= gripNeed(s.mass)) { if (!deps.attach(s.thingId)) return fail("could not close the hand on it"); s.held = true; L.massHeld = s.mass; s.lowT0 = 0; s.heldT = 0; }
      }
      const left = Math.hypot(s.gx - b.x, s.gz - b.z), leftR = s.s13 ? routeLen(b.x, b.z, s.via, s.gx, s.gz) : left;
      if (noMoveFail({ t: s.t, speed: b.speed, left: leftR, startLeft: s.startLeft, radius: s.R, noMoveS: s.stall ? UB_STALL_NO_MOVE_S : undefined })) return fail("could not start moving");
      const percept = { x: b.x, z: b.z, yaw: b.yaw, speed: b.speed, yawRate: b.yawRate, dir: b.dir, via: s.via, gx: s.gx, gz: s.gz, prevLeft: s.s13 ? leftR : s.prevLeft, R: s.R,
        cruise: s.cruise, aPrev: s.aPrev, t: s.s13 ? s.t - h : s.t, tmax: s.tmax, noroute: !!s.noroute, cx: s.th ? s.th.center.x : s.gx, cz: s.th ? s.th.center.z : s.gz, face: s.face,
        rays: deps.rays(), h: s.h, intent: s.intent, b: L.b, e: L.e, g: L.g, held: s.held, mass: s.mass, massHeld: L.massHeld, contactPt: pt };
      s.prevLeft = s.s13 ? leftR : left;
      const _obs = buildObs(percept), _rawP = policy.raw(_obs);
      let _raw = _rawP;
      if (s.stall) {   // build 79: progress = the simulator's -(route left + hand gap); noise goes on the CLIPPED mean, before the stop rule, as in eval_stall.py
        const hgS = s.intent !== "go_to" && s.intent !== "hold" ? handGapTaper(deps, { x: b.x, z: b.z, yaw: b.yaw }, L.b, L.e, { x: pt[0], z: pt[1], h: pt[2] }) : null;
        const pS = stallProgress({ intent: s.intent, via: s.via, x: b.x, z: b.z, gx: s.gx, gz: s.gz, gap: hgS ? hgS.gap : 0 }), tPrev = s.t - h;
        s.stallGap = hgS ? hgS.gap : null; s.stallLeft = -pS - (hgS ? hgS.gap : 0);
        if (!s.stallInit) { s.stall.reset(pS, tPrev); s.stallInit = true; } else s.stall.observe(pS, tPrev);
        _raw = Float32Array.from(s.stall.act(Array.from(_rawP, (v) => Math.max(-1, Math.min(1, v))), tPrev));
      }
      const raw = s.s13 ? stopRule(_raw, { intent: s.intent, face: s.face, x: b.x, z: b.z, yaw: b.yaw, speed: b.speed, gx: s.gx, gz: s.gz, R: s.R, cx: percept.cx, cz: percept.cz }) : _raw;
      if (deps.trace) deps.trace({ step: s.step, obs: _obs, raw: _raw, rawS: raw, via: s.via });   // test hook only (absent on the page)
      const [sx, sy, tn] = stickOut(raw[0], raw[1], raw[2]); s.aPrev = [sx, sy, tn];
      const clip01 = (v) => Math.max(0, Math.min(1, v));
      const bend = clip01(raw[3]), reach = clip01(raw[4]), grip = clip01(raw[5]);
      const cruise = s.cruise * (1 - 0.5 * L.b);
      deps.drive({ x: sx, y: sy, turn: tn, maxSpeed: cruise });
      stepLaws(L, { bend, reach, grip }, h, b.speed);
      deps.setBend(L.b); deps.setReach(L.e);
      if (L.fell) return done(false, feedbackLine(L, { thing: s.thingId }), { why: L.why });
      const hg = s.intent !== "go_to" && s.intent !== "hold" ? handGapTaper(deps, { x: b.x, z: b.z, yaw: b.yaw }, L.b, L.e, { x: pt[0], z: pt[1], h: pt[2] }) : { gap: 9, dist3: 9 };
      const contact = hg.gap <= LAWS.TOUCH_GAP, need = gripNeed(s.mass);
      if (s.intent === "touch") {
        if (!s.s13) { if (contact) { s.contactT += h; if (s.contactT >= 0.3) return done(true, feedbackLine(L, { touched: true, thing: s.thingId, gapCm: hg.gap * 100 })); } else s.contactT = 0; }
      } else if (s.intent === "pick_up") {
        if (contact && L.g >= need && !s.held && !s.s13) { if (!deps.attach(s.thingId)) return fail("could not close the hand on it"); s.held = true; L.massHeld = s.mass; s.lowT0 = 0; }
        if (s.held) {
          s.heldT += h;
          if (L.slipped) { s.held = false; deps.release(s.thingId); return done(false, feedbackLine(L, { thing: s.thingId }), { why: L.why }); }
          if (s.heldT >= 1.0 && L.e <= 0.6 && L.b <= 0.5 && L.lowT === 0) return done(true, feedbackLine(L, { held: true, thing: s.thingId }));
        }
      } else if (s.intent === "hold") {
        if (L.slipped) { s.held = false; deps.release(s.thingId); return done(false, feedbackLine(L, { thing: s.thingId }), { why: L.why }); }
        if (left <= s.R && b.speed < 0.05 && L.lowT === 0) return done(true, feedbackLine(L, { held: true, thing: s.thingId }));
      } else if (s.intent === "put_down") {
        if (L.g < need - LAWS.SLIP_MARGIN && contact) { s.held = false; deps.release(s.thingId); L.massHeld = 0; return done(true, "put it down on the surface (hand gap " + (hg.gap * 100).toFixed(1) + " cm)"); }
        if (L.slipped) { s.held = false; deps.release(s.thingId); return done(false, hg.gap > 0.3 ? "failed to put it down: dropped from " + (hg.gap * 100).toFixed(0) + " cm above the place" : feedbackLine(L, { thing: s.thingId }), { why: L.why }); }
      } else if (s.intent === "go_to") {
        const fx = s.s13 && s.th ? s.th.center.x : s.gx, fz = s.s13 && s.th ? s.th.center.z : s.gz;    // stage 13: face the thing's centre (trainer face_err), not the goal point
        const ferr = Math.abs(Math.atan2(Math.sin(Math.atan2(fx - b.x, fz - b.z) - b.yaw), Math.cos(Math.atan2(fx - b.x, fz - b.z) - b.yaw)));
        if (left <= s.R && b.speed < 0.05 && ferr <= 0.4363) return done(true, "arrived at " + (s.thingId || "the spot") + " (" + left.toFixed(2) + " m)");
      }
      if (s.t >= s.tmax) return fail("no outcome in time: " + (s.intent === "go_to" ? "did not arrive" : "never got the hand to it"));
      return null;
    });
  }
  return { start, frame, active: () => st.active, cancel: (why) => { const it = st.active; if (it && it.stall) it.stall.finish(false, it.t, why || "cancelled"); st.active = null; } };
}
