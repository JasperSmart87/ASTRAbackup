/* astra_self_map.mjs -- the page side of her self-map (selfmap_r26, Wren, 3 Nov 2026).
 *
 * Pure functions over state the page already has; nothing here moves a bone, starts an action or changes a choice.
 * The page calls in only when the matching switch is "1" on the server (settings flags):
 *   self_map_log        ASTRA_SELF_MAP_LOG        efference rows: per channel, what moved, what her forward model
 *                                                 predicted, the miss, and how sure the model is
 *   touch_predict       ASTRA_TOUCH_PREDICT       touch rows: a touch_self prediction when it starts, whether it arrived,
 *                                                 and every felt contact with whether it was expected and by whom
 *   mirror_contingency  ASTRA_MIRROR_CONTINGENCY  her own movement against movement in a small glass picture while she
 *                                                 looks into the mirror: moved with her / moved on its own / still
 *   tool_reach          ASTRA_TOOL_REACH          the reach map read for a point also from the tip of what she holds
 *   self_map_debug      ASTRA_SELF_MAP_DEBUG      one tagged line per stage ("[SM touch pred] ...") to the console and,
 *                                                 drained into the next body report, to self_map/debug.log on the server
 * Row shape: {part, stream, value, predicted, error, uncertainty, source, command_id, detail?}; the server stamps the
 * time. Every string is a plain fact. "own_eyes" and "mirror" are her simulated space; this page never writes "camera".
 */
import { OBSERVED } from "./astra_efference.mjs";
import { canonical } from "./astra_body_parts.mjs";

export const MOTION_FLOOR = 0.035;      // astra_efference.mjs: below this a channel is not engaged
export const CONFIDENT_AT = 12.0;       // astra_efference.mjs: evidence at which a channel is fully trusted
export const MAX_ROWS = 60;
export const CONT_MIN = 16;             // samples before the mirror check says anything (4 s at 4 Hz)
export const CONT_KEEP = 24;
export const CONT_GAP_S = 1.0;          // a longer gap starts a new look
export const CONT_SELF_R = 0.5;         // correlation at or above this: moved with her
export const VIS_STILL = 0.004;         // mean frame difference (0..1) below this: the glass picture did not move
export const SELF_STILL = 0.05;         // her own summed movement below this: she was still

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const r4 = (v) => (Number.isFinite(v) ? Math.round(v * 10000) / 10000 : null);

export function createSelfMap() {
  return { intentObj: null, intentArrived: false, cont: { samples: [], last: -1, prev: null, posted: false, result: null } };
}

/** The forward model's prediction for one observed channel: sum over commands of W[c][o] * a2[c]. */
export function predictedFor(eff, key) {
  let p = 0;
  const W = (eff && eff.W) || {}, a2 = (eff && eff._a2) || {};
  for (const c of Object.keys(W)) {
    const w = W[c] && W[c][key];
    const a = a2[c];
    if (Number.isFinite(w) && Number.isFinite(a)) p += w * a;
  }
  return p;
}

/** What the body actually did on a vel/com channel, in the comparator's units (the same scale and clamp). */
export function actualFor(proprio, o) {
  let v = null;
  if (!proprio) return null;
  if (o.from === "vel") v = proprio.vel ? proprio.vel[o.key] : null;
  else if (o.from === "com") {
    const cl = proprio.comLocal;
    if (cl) v = o.key === "comFwd" ? cl.fwd : o.key === "comLat" ? cl.lat : cl.up;
  } else return null;
  return Number.isFinite(v) ? clamp(v / o.scale, -3, 3) : null;
}

/** ASTRA_SELF_MAP_LOG: one row per engaged channel. Face and heading channels carry the model's smoothed miss
 *  (residual) only, because their actual value is a difference the comparator takes once per frame. */
export function efferenceRows(eff, proprio, commandId = null) {
  const out = [];
  if (!eff) return out;
  for (const o of OBSERVED) {
    const p = predictedFor(eff, o.key);
    const a = actualFor(proprio, o);
    const ev = eff.evidence ? eff.evidence[o.key] : 0;
    const unc = 1 - clamp((Number(ev) || 0) / CONFIDENT_AT, 0, 1);
    const res = eff.residual ? eff.residual[o.key] : null;
    const engaged = Math.max(Math.abs(a || 0), Math.abs(p), o.from === "face" || o.from === "root" ? Math.abs(res || 0) : 0) > MOTION_FLOOR;
    if (!engaged) continue;
    const src = Math.abs(p) > MOTION_FLOOR ? "self" : "unknown";
    out.push({ part: canonical(o.key, "eff"), stream: "proprio", value: a == null ? null : r4(a), predicted: r4(p),
               error: a == null ? null : r4(a - p), uncertainty: r4(unc), source: src, command_id: commandId,
               detail: { channel: o.key, residual: r4(res) } });
  }
  return out;
}

/** ASTRA_TOUCH_PREDICT: touch_self predictions and outcomes, and every felt contact with whether it was expected. */
export function touchRows(st, selfSt, selfTouch, touch, commandId = null) {
  const out = [];
  const it = selfSt ? selfSt.intent : null;
  if (st.intentObj && it !== st.intentObj) {
    const io = st.intentObj;
    if (!st.intentArrived && io.arrived) out.push({ part: canonical(io.part, "self"), stream: "touch_self", value: 1, predicted: 1,
      error: 0, uncertainty: null, source: "self", command_id: commandId,
      detail: { kind: "predicted contact arrived", hand: io.side, after_s: r4(io.t) } });
    else if (!st.intentArrived) out.push({ part: canonical(st.intentObj.part, "self"), stream: "touch_self", value: 0, predicted: 1,
      error: -1, uncertainty: null, source: "self", command_id: commandId,
      detail: { kind: "predicted contact did not arrive", hand: st.intentObj.side } });
    st.intentObj = null; st.intentArrived = false;
  }
  if (it && it !== st.intentObj) {
    st.intentObj = it; st.intentArrived = false;
    out.push({ part: canonical(it.part, "self"), stream: "touch_self", value: null, predicted: 1, error: null,
               uncertainty: null, source: "self", command_id: commandId,
               detail: { kind: "prediction", hand: it.side, seconds: r4(it.left) } });
  }
  if (it && it === st.intentObj && it.arrived && !st.intentArrived) {
    st.intentArrived = true;
    out.push({ part: canonical(it.part, "self"), stream: "touch_self", value: 1, predicted: 1, error: 0,
               uncertainty: null, source: "self", command_id: commandId,
               detail: { kind: "predicted contact arrived", hand: it.side, after_s: r4(it.t) } });
  }
  for (const e of (selfTouch && selfTouch.events) || []) {
    const zone = e.side === "hand" ? e.zone : e.zone;
    const pr = e.expected ? 1 : 0;
    out.push({ part: canonical(zone, "self") || canonical(zone), stream: "touch_self", value: 1, predicted: pr, error: 1 - pr,
               uncertainty: null, source: "self", command_id: commandId,
               detail: { kind: e.kind, side: e.side, touching: e.touching, intensity: e.intensity, seconds: e.seconds } });
  }
  for (const e of (touch && touch.events) || []) {
    const pr = e.expected ? 1 : 0;
    const by = e.by === "self" || e.by === "other" ? e.by : "unknown";
    out.push({ part: canonical(e.zone, "felt") || canonical(e.zone), stream: "touch_skin", value: 1, predicted: pr, error: 1 - pr,
               uncertainty: null, source: by, command_id: null,
               detail: { kind: e.kind, intensity: e.intensity, seconds: e.seconds } });
  }
  return out;
}

/** All rows for one body report, capped. ctx: {log, touch, eff, proprio, selfSt, selfTouch, touch_, commandId}. */
export function pageRows(st, ctx) {
  let rows = [];
  if (ctx.log) {
    const er = efferenceRows(ctx.eff, ctx.proprio, ctx.commandId || null);
    rows = rows.concat(er);
    dbg("evidence", "page efference rows=" + er.length + (ctx.eff ? "" : " (no efference model on the page)"), 10);
  }
  if (ctx.touchPredict) {
    const tr = touchRows(st, ctx.selfSt, ctx.selfTouch, ctx.feltTouch, ctx.commandId || null);
    rows = rows.concat(tr);
    if (tr.length) dbg("touch pred", "rows=" + tr.length + " " + tr.slice(0, 3).map((r) => r.part + ":" + r.source + ":pred=" + r.predicted + ":val=" + r.value).join(" "), 2);
  }
  return rows.slice(0, MAX_ROWS);
}

/* ---- mirror contingency (Gold & Scassellati's test, numerically: does the thing in the glass move when I move?) ---- */

/** Mean absolute RGB difference between two RGBA frames, 0..1. */
export function frameMotion(prev, cur) {
  if (!prev || !cur || prev.length !== cur.length || cur.length < 4) return null;
  let s = 0, n = 0;
  for (let i = 0; i < cur.length; i += 4) {
    s += Math.abs(cur[i] - prev[i]) + Math.abs(cur[i + 1] - prev[i + 1]) + Math.abs(cur[i + 2] - prev[i + 2]);
    n += 3;
  }
  return n ? s / (n * 255) : null;
}

/** Her own summed movement right now, from proprioception (the comparator's vel channels, scaled). */
export function selfMotion(proprio) {
  let s = 0;
  for (const o of OBSERVED) {
    if (o.from !== "vel") continue;
    const a = actualFor(proprio, o);
    if (a != null) s += Math.abs(a);
  }
  return s;
}

function pearson(x, y) {
  const n = Math.min(x.length, y.length);
  if (n < 3) return null;
  let mx = 0, my = 0;
  for (let i = 0; i < n; i++) { mx += x[i]; my += y[i]; }
  mx /= n; my /= n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) { const a = x[i] - mx, b = y[i] - my; sxy += a * b; sxx += a * a; syy += b * b; }
  if (sxx < 1e-12 || syy < 1e-12) return null;
  return sxy / Math.sqrt(sxx * syy);
}

/** samples: [{t, self, vis}] -> {kind: self|other|still|unknown, r, samples, seconds}. Lag 0 and 1 sample are tried
 *  (the glass picture can trail her movement by one frame). */
export function classifyContingency(samples) {
  const n = samples.length;
  const seconds = n > 1 ? +(samples[n - 1].t - samples[0].t).toFixed(2) : 0;
  if (n < CONT_MIN) return { kind: "unknown", r: null, samples: n, seconds };
  const S = samples.map((s) => s.self), V = samples.map((s) => s.vis);
  const vMean = V.reduce((a, b) => a + b, 0) / n, sMean = S.reduce((a, b) => a + b, 0) / n;
  if (Math.max(...V) < VIS_STILL) return { kind: "still", r: null, samples: n, seconds };
  const r0 = pearson(S, V), r1 = pearson(S.slice(0, n - 1), V.slice(1));
  const r = Math.max(r0 == null ? -1 : r0, r1 == null ? -1 : r1);
  if (sMean < SELF_STILL) return { kind: "other", r: r > -1 ? +r.toFixed(3) : null, samples: n, seconds, note: "she was still" };
  return { kind: r >= CONT_SELF_R ? "self" : "other", r: r > -1 ? +r.toFixed(3) : null, samples: n, seconds,
           vis: +vMean.toFixed(4), self: +sMean.toFixed(4) };
}

/** One sample while she looks. Returns the classification once per look, when it is first ready; else null. */
export function contPush(st, t, self, vis) {
  const c = st.cont;
  if (c.last >= 0 && t - c.last > CONT_GAP_S) { c.samples = []; c.posted = false; c.result = null; }
  c.last = t;
  if (!Number.isFinite(self) || !Number.isFinite(vis)) return null;
  c.samples.push({ t, self, vis });
  while (c.samples.length > CONT_KEEP) c.samples.shift();
  if (c.posted || c.samples.length < CONT_MIN) return null;
  c.result = classifyContingency(c.samples);
  c.posted = true;
  dbg("contingency", "page result kind=" + c.result.kind + " r=" + c.result.r + " samples=" + c.result.samples + " seconds=" + c.result.seconds, 0);
  return c.result;
}

/* ---- tool reach ---- */

/** The longest distance from the hand to the corners of what it holds, metres; 0 when nothing usable. */
export function toolLengthFromCorners(hand, corners) {
  if (!hand || !corners || !corners.length) return 0;
  let m = 0;
  for (const p of corners) {
    const d = Math.hypot(p.x - hand.x, p.y - hand.y, p.z - hand.z);
    if (Number.isFinite(d)) m = Math.max(m, d);
  }
  return m;
}

/** The reach map read for a point with the hand, and from the tip of a held thing of length toolLen: the hand only has
 *  to get within toolLen of the point. The better of the two is returned, with both numbers. */
export function reachWithTool(schema, side, local, toolLen, kind = null) {
  const base = schema.reachable(side, local);
  if (!(toolLen > 0.02) || !local) return base;
  const r = Math.hypot(local.x, local.y, local.z);
  const k = r > 1e-6 ? Math.max(0, r - toolLen) / r : 0;
  const near = { x: local.x * k, y: local.y * k, z: local.z * k };
  const viaTip = schema.reachable(side, near);
  const useTip = viaTip.rate > base.rate;
  const best = useTip ? viaTip : base;
  dbg("tool reach", side + " " + (kind || "held thing") + " len=" + toolLen.toFixed(3) + " hand=" + base.rate + "/" + base.tries +
      " tip=" + viaTip.rate + "/" + viaTip.tries + " via=" + (useTip ? "tip" : "hand"), 5);
  return { rate: best.rate, tries: best.tries, via: useTip ? "the tip of the " + (kind || "held thing") : "the hand",
           tool: { kind, length_m: +toolLen.toFixed(3), hand_rate: base.rate, hand_tries: base.tries,
                   tip_rate: viaTip.rate, tip_tries: viaTip.tries } };
}

/* ---- debug (ASTRA_SELF_MAP_DEBUG) ---- */
/* One line per stage, tagged like the server's ("[SM touch pred] ..."). Off: nothing is logged or queued. Lines are
 * throttled per tag (every N s, with how many were skipped) and queued (at most 80) until the next body report carries
 * them to the server. Errors are always shown in the console (at most once per 10 s per tag), and queued when on. */
export const DBG_MAX = 80;
let _dbgOn = false;
const _dbgQ = [];
const _dbgLast = {};
const _dbgSkip = {};
let _dbgDropped = 0;
export function setDebug(on) { _dbgOn = !!on; if (!_dbgOn) { _dbgQ.length = 0; _dbgDropped = 0; } }
export function debugOn() { return _dbgOn; }
function _q(line) {
  _dbgQ.push(line.slice(0, 300));
  while (_dbgQ.length > DBG_MAX) { _dbgQ.shift(); _dbgDropped++; }
}
export function dbg(tag, msg, everyS = 0, nowS = null) {
  if (!_dbgOn) return false;
  const t = nowS == null ? Date.now() / 1000 : nowS;
  if (everyS > 0 && _dbgLast[tag] != null && t - _dbgLast[tag] < everyS) { _dbgSkip[tag] = (_dbgSkip[tag] || 0) + 1; return false; }
  _dbgLast[tag] = t;
  const sk = _dbgSkip[tag] || 0; _dbgSkip[tag] = 0;
  const line = "[SM " + tag + "] " + msg + (sk ? " (+" + sk + " similar skipped)" : "");
  try { console.log(line); } catch (_) {}
  _q(line);
  return true;
}
const _errLast = {};
export function dbgErr(tag, err, nowS = null) {
  const t = nowS == null ? Date.now() / 1000 : nowS;
  const msg = (err && (err.name || "Error")) + ": " + String((err && err.message) || err).slice(0, 160);
  const stack = String((err && err.stack) || "").split("\n").slice(1, 4).map((s) => s.trim()).join(" | ");
  if (_errLast[tag] == null || t - _errLast[tag] >= 10) {
    _errLast[tag] = t;
    try { console.warn("[SM error] " + tag + ": " + msg + (stack ? " @ " + stack : "")); } catch (_) {}
  }
  if (_dbgOn) _q("[SM error] " + tag + ": " + msg + (stack ? " @ " + stack : ""));
}
/** The queued lines for the body report (and empties the queue). */
export function drainDebug() {
  if (!_dbgQ.length && !_dbgDropped) return [];
  const out = _dbgQ.splice(0, _dbgQ.length);
  if (_dbgDropped) { out.push("[SM page->server] " + _dbgDropped + " page lines dropped (queue full)"); _dbgDropped = 0; }
  return out;
}
