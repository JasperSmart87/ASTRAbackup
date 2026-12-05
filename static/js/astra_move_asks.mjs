/* astra_move_asks.mjs -- controller_primary_pkg (29 Oct 2026), ASTRA_AUTO_MOVERS_ASK (only "1"; off = never used).
 *
 * Jasper, 29 Oct 2026: "Yes I want the controller to be the primary mode of movement". With the switch on,
 * the automatic movers in astra_vessel_glb.mjs (idle wander, look-then-walk, turn-to-see, ordinary impulse
 * urge moves, the automatic arrival reach, the auto-wave) no longer move the body by themselves. Each one
 * PROPOSES its move here; the proposal becomes one body check-in (snap.move_ask -> body_move_ask.py ->
 * body_choice prompt/tool). Only her yield runs a move; not_now or no answer and nothing moves.
 *
 * Pure: no DOM, no THREE; the clock is passed in (seconds). Rate limit: one check-in open at a time for all
 * kinds together; a new one for a kind at most once per ASK_GAP_S; not_now holds the kinds in it for
 * HOLD_S; no new check-in of any kind within ANY_GAP_S of the last one opening; an unanswered one lapses after ASK_TIMEOUT_S and holds its kinds for LAPSE_HOLD_S.
 */
export const MOVE_ASK_LIMITS = Object.freeze({ ASK_GAP_S: 600, ANY_GAP_S: 300, ASK_TIMEOUT_S: 900, HOLD_S: 2700, LAPSE_HOLD_S: 900, MAX_MOVES: 6 });
export const MOVE_KINDS = Object.freeze({
  wander: "idle wander",
  look_walk: "walk to what is in view",
  turn_to_see: "turn toward something out of view",
  urge_move: "body urge move",
  arrive_take: "reach on arrival",
  wave: "wave at the viewer",
});

export function createMoveAsks(limits = {}) {
  return { L: { ...MOVE_ASK_LIMITS, ...limits }, open: null, seq: 0, lastAt: {}, lastAny: -Infinity, holdUntil: {}, stats: { proposed: 0, opened: 0, merged: 0, held: 0, lapsed: 0, yes: 0, no: 0 } };
}

function _expire(st, t) {
  const o = st.open;
  if (o && t - o.at >= st.L.ASK_TIMEOUT_S) {
    st.open = null;
    st.stats.lapsed++;
    for (const m of o.moves) st.holdUntil[m.kind] = Math.max(st.holdUntil[m.kind] || 0, t + st.L.LAPSE_HOLD_S);
    return o;
  }
  return null;
}

/** A mover wants to move. move = {what, run?, ...}. Returns "opened" | "merged" | "held". Never runs anything. */
export function proposeMove(st, kind, move, t) {
  st.stats.proposed++;
  _expire(st, t);
  const k = MOVE_KINDS[kind] ? kind : "urge_move";
  const what = String((move && move.what) || MOVE_KINDS[k]).slice(0, 120);
  const entry = { ...(move || {}), kind: k, what, t };
  if (t < (st.holdUntil[k] || 0)) { st.stats.held++; return "held"; }   // not_now / a lapse holds this kind
  if (st.open) {
    // one check-in at a time: a kind already in it, or any kind, is folded in; the newest is what a yield does
    st.open.moves = st.open.moves.filter((m) => m.kind !== k).concat([entry]).slice(-st.L.MAX_MOVES);
    st.stats.merged++;
    return "merged";
  }
  if (t - (st.lastAt[k] ?? -Infinity) < st.L.ASK_GAP_S || t - st.lastAny < st.L.ANY_GAP_S) { st.stats.held++; return "held"; }
  st.seq += 1;
  st.open = { id: "move-" + st.seq + "-" + Math.round(t), at: t, moves: [entry] };
  st.lastAt[k] = t;
  st.lastAny = t;
  st.stats.opened++;
  return "opened";
}

/** For snap.move_ask: null when nothing is open (a lapsed one is closed here). Facts only. */
export function askSnapshot(st, t) {
  _expire(st, t);
  const o = st.open;
  if (!o) return null;
  const newest = o.moves[o.moves.length - 1];
  return { seq: o.id, at: o.at, lapses_at: o.at + st.L.ASK_TIMEOUT_S,
    moves: o.moves.map((m) => ({ kind: m.kind, what: m.what, label: MOVE_KINDS[m.kind] })),
    newest: { kind: newest.kind, what: newest.what } };
}

/** Her answer from the server ({seq, choice}). Returns the moves to run (yield: the newest move, plus a wave
 * when one is listed and the newest is not it), [] for not_now, or null when it is not for the open check-in. */
export function answerMoves(st, ans, t) {
  const o = st.open;
  if (!o || !ans || ans.seq !== o.id) return null;
  st.open = null;
  if (ans.choice === "yield") {
    st.stats.yes++;
    const newest = o.moves[o.moves.length - 1];
    const wave = newest.kind !== "wave" ? o.moves.find((m) => m.kind === "wave") : null;
    return wave ? [newest, wave] : [newest];
  }
  st.stats.no++;
  const tt = Number.isFinite(t) ? t : o.at;
  for (const m of o.moves) st.holdUntil[m.kind] = Math.max(st.holdUntil[m.kind] || 0, tt + st.L.HOLD_S);
  return [];
}
