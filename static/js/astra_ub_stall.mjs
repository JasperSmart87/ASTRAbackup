// astra_ub_stall.mjs -- STAGED (build 79, WAK-6), pure (no DOM, no THREE). Switch: ASTRA_UB_STALL_ESCAPE (page setting ub_stall_escape, off by default).
// The learned body acts on its MEAN action. Its trained Gaussian (UB_A13_STD) escapes every deterministic stall found in the 17-seed gate, so:
// when task progress has not improved by EPS for STALL_S, add std-scaled noise for BURST_S, then give the mean policy STALL_S again; each further
// burst in the same intent scales the noise by (1 + ESC * bursts so far). Times are body time (the slot's s.t), not wall time.
// The rule is the JS twin of /workspace/wr_wak6/eval_stall.py (box gate: 17/17 + held-out 5/5 on 3 noise streams). tests/test_stall79.mjs replays the
// simulator's own recorded steps through it. The std below belongs to the stage-13a weights (unified_body_weights.json sha256 = UB_A13_WEIGHTS_SHA):
// new weights need their own std exported before this rule may be switched on with them.
export const UB_STALL = { STALL_S: 2.0, BURST_S: 1.0, ESC: 1.0, EPS: 0.02 };
export const UB_STALL_NO_MOVE_S = UB_STALL.STALL_S + 3 * (UB_STALL.STALL_S + UB_STALL.BURST_S);   // 11 s: with the rule on, "could not start moving" (1.5 s) waits for the first three bursts
export const UB_A13_STD = [0.069819, 0.113213, 0.104016, 0.143526, 0.14219, 0.187436];
export const UB_A13_WEIGHTS_SHA = "b9bc2dde1b2d8ccea031d7a713e618860a1d37752bd80235ff6581f03f25658f";
export const STALL_ACTION = "body_escape";                       // the body_actions row's action; never a pad verb, never carries a command id
export const STALL_KINDS = ["stalled", "burst", "recovered", "unrecovered"];

export function mulberry32(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
export function seedFrom(text) { let h = 2166136261 >>> 0; for (const c of String(text == null ? "" : text)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619) >>> 0; } return h >>> 0; }

/** Task progress, the simulator's definition (eval_stall.py progress()): -(route left + hand gap), higher is better.
 *  route left: go_to / hold -> remaining route length (empty via = straight line to the goal); touch / pick_up / put_down -> remaining route length
 *  while a waypoint is still ahead, and 0 once the route is used up (the trainer ignores the walk then; only the hand gap counts).
 *  hand gap: only for intents that reach (0 for go_to / hold). c = {intent, via:[[x,z]..] (already trimmed), x, z, gx, gz, gap}. */
export function stallProgress(c) {
  const going = c.intent === "go_to" || c.intent === "hold";
  const via = c.via || [];
  let left = 0;
  if (going || via.length) { let px = c.x, pz = c.z; for (const w of via) { left += Math.hypot(w[0] - px, w[1] - pz); px = w[0]; pz = w[1]; } left += Math.hypot(c.gx - px, c.gz - pz); }
  return -(left + (going ? 0 : (Number(c.gap) || 0)));
}

/** end reason -> a fixed plain phrase (never the raw failure text, which can read as a claim about the pad command). */
export function endKind(ok, why) {
  if (ok) return "the task finished";
  const w = String(why || "").toLowerCase();
  if (/handoff|hand-off|handing|usual reach|wall-clock|overdue/.test(w)) return "the slot was handed to my usual reach";
  if (/cancel|superse|new command/.test(w)) return "a new command replaced it";
  if (/no outcome|time/.test(w)) return "the time ran out";
  return "the slot ended";
}

/** Plain first-person text for one event. Avoids every phrase body_claim_receipts reads as a claim (arrived, hand on, placed, let go, did not start ...). */
export function describeStallEvent(ev) {
  const what = ev.words || [ev.intent, ev.thing].filter(Boolean).join(" ") || "the task";
  const cmd = ev.commandId ? " (command " + ev.commandId + ")" : "";
  const num = (v, d = 1) => (Number.isFinite(v) ? v.toFixed(d) : "?");
  if (ev.kind === "stalled") return "I have made no progress on '" + what + "' for " + num(ev.stalledForS) + " s (" + (ev.left != null ? "route left " + num(ev.left, 2) + " m, " : "") + (ev.gap != null ? "hand gap " + num(ev.gap, 2) + " m, " : "") + "body time " + num(ev.t) + " s)" + cmd + ". I will try small random movements to get free.";
  if (ev.kind === "burst") return "Free-up burst " + ev.n + " on '" + what + "': small random movements for about " + num(UB_STALL.BURST_S) + " s, strength x" + num(ev.scale) + ", body time " + num(ev.t) + " s" + cmd + ".";
  if (ev.kind === "recovered") return (ev.how === "finished" ? "The task finished after " : "I made progress again after ") + ev.n + " free-up burst" + (ev.n === 1 ? "" : "s") + " over " + num(ev.durationS) + " s on '" + what + "'" + cmd + ".";
  if (ev.kind === "unrecovered") return "I did not get free after " + ev.n + " free-up burst" + (ev.n === 1 ? "" : "s") + " over " + num(ev.durationS) + " s on '" + what + "'; " + endKind(false, ev.why) + cmd + ".";
  return "";
}

/** The rule. gauss: optional () => N(0,1) (tests inject the simulator's own draws). onEvent(ev): optional, one structured event per
 *  stalled / burst / recovered / unrecovered; ev = {kind, t, n, scale, stalledForS, durationS, noisySteps, how, why}. */
export function createStallRule(seed = 1, std = UB_A13_STD, cfg = UB_STALL, onEvent = null, gauss = null) {
  const rnd = mulberry32(seed); let spare = null;
  const gaussian = gauss || (() => { if (spare !== null) { const s = spare; spare = null; return s; } let u = 0; while (u === 0) u = rnd(); const v = rnd(); const r = Math.sqrt(-2 * Math.log(u)); spare = r * Math.sin(2 * Math.PI * v); return r * Math.cos(2 * Math.PI * v); });
  let best = null, bestT = 0, bursts = 0, noisySteps = 0, inBurst = false, ep = null;
  const emit = (ev) => { if (typeof onEvent === "function") { try { onEvent(ev); } catch (_) { /* a log hook never stops the body */ } } };
  const close = (kind, t, extra) => { const e = ep; ep = null; emit({ kind, t, n: e.n, noisySteps: e.noisy, durationS: t - e.startT, ...(extra || {}) }); };
  return {
    reset(progress, t = 0) { best = progress; bestT = t; bursts = 0; noisySteps = 0; inBurst = false; ep = null; },
    // meanAction: the policy's 6 outputs this step, ALREADY clipped to [-1, 1] (the simulator adds noise to the clipped mean); t: body time BEFORE the step.
    act(meanAction, t) {
      if (t - bestT < cfg.STALL_S) return meanAction.slice();
      if (!ep) { ep = { startT: t, n: 0, noisy: 0 }; emit({ kind: "stalled", t, stalledForS: t - bestT, n: 0 }); }
      const k = 1 + cfg.ESC * bursts; noisySteps++; ep.noisy++;
      if (!inBurst) { inBurst = true; ep.n++; emit({ kind: "burst", t, n: ep.n, scale: k }); }
      const out = meanAction.map((a, i) => a + k * std[i] * gaussian());
      if (cfg.BURST_S > 0 && t - bestT >= cfg.STALL_S + cfg.BURST_S) { bestT = t; bursts++; inBurst = false; }
      return out;
    },
    // progress after the step (higher is better); t: body time after the step.
    observe(progress, t) { if (best === null || progress > best + cfg.EPS) { best = progress; bestT = t; inBurst = false; if (ep) close("recovered", t, { how: "progress" }); } },
    // the task ended (ok or not): an open stall episode is closed with an honest verdict.
    finish(ok, t, why) { if (ep) close(ok ? "recovered" : "unrecovered", t, ok ? { how: "finished" } : { why: String(why || "") }); },
    stats() { return { bursts, noisySteps, open: !!ep }; },
  };
}
