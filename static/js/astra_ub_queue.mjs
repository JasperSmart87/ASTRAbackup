/**
 * Pure helpers for the unified-slot / pad-queue handoff.
 * The slot must never accept a command and then go silent: every start that
 * cannot progress posts an honest receipt and releases the queue. A failure
 * is a negative signal. Not applied until approved.
 */

/** Postures from which the learned walk/reach policy cannot make progress. */
export const SLOT_REST_POSTURES = new Set(["lying", "asleep"]);

/** Seconds with no movement, still far from the goal, before the slot fails. */
export const SLOT_NO_MOVE_S = 1.5;

export function slotBlockedByPosture(posture) {
  return SLOT_REST_POSTURES.has(String(posture || ""));
}

/**
 * Whether this intentFromPad result should be offered to the slot.
 * {skip:true} (go and sit/lie/sleep) and null must not be passed to start().
 */
export function offerSlotIntent(ui) {
  if (!ui || ui.skip) return null;
  if (!ui.intent) return null;
  return ui;
}

/**
 * How _ubStart should treat a slot.start() result.
 *  - started: take the slot, publish "starting:" as started (in progress, not done).
 *    Never use outcome "unseen" here: that word already means "not in view", and
 *    command_outcome treats any other outcome as terminal, so the wait would stop
 *    and the outbox would stay running even after a later done.
 *  - refused: take it, publish refused, do not run the usual path
 *  - fellBack / done without started: already handled (fallback posted the words)
 *  - otherwise: usual path answers (not found, no route, no policy yet)
 */
export function classifyStart(result) {
  if (!result) return { take: false, usual: true, handled: false };
  if (result.started) {
    return { take: true, usual: false, handled: true, outcome: "started", said: result.said || ("starting: " + (result.intent || "it")) };
  }
  if (result.refused) {
    return { take: true, usual: false, handled: true, outcome: "refused", said: result.said || "I cannot do that" };
  }
  if (result.fellBack || (result.done && result.ok === false)) {
    return { take: false, usual: false, handled: true, outcome: null, said: result.said || null };
  }
  return { take: false, usual: true, handled: false, said: result.said || null };
}

/** Fail the slot if she has not begun to move and is still far from the goal. */
export function noMoveFail({ t, speed, left, startLeft, radius, noMoveS }) {
  const win = Number(noMoveS) > 0 ? Number(noMoveS) : SLOT_NO_MOVE_S;
  const t0 = Number(t) || 0;
  if (t0 < win) return false;
  const r = Number(radius) > 0 ? Number(radius) : 0.3;
  const leftNow = Number(left);
  const left0 = Number(startLeft);
  if (!Number.isFinite(leftNow) || leftNow <= r + 0.05) return false;
  const moved = Number.isFinite(left0) ? (left0 - leftNow) : 0;
  const spd = Number(speed) || 0;
  return spd < 0.04 && moved < 0.05;
}

export function busyCancelSaid(prevWords) {
  const w = String(prevWords || "the last command").slice(0, 80);
  return "stopped: " + w + " did not finish before a new command arrived";
}

/**
 * Following goals attached to a pad item (goal.following, else item.following).
 * The unified slot only runs the first intent; the page must stash this and
 * start the next item when the slot finishes successfully.
 */
export function followingFromPadItem(item) {
  if (!item || typeof item !== "object") return null;
  const g = item.goal;
  const f = (g && Array.isArray(g.following) && g.following.length) ? g.following
    : (Array.isArray(item.following) && item.following.length) ? item.following
    : null;
  return f ? f.slice() : null;
}

/** Next pad item from a following list, with the remainder queued on goal.following. */
export function nextFollowingPadItem(following, origin) {
  if (!following || !following.length) return null;
  const nxt = following[0];
  if (!nxt || nxt.control) return nextFollowingPadItem(following.slice(1), origin);
  const rest = following.slice(1);
  const goal = { ...nxt, following: rest, _fromQueue: true };
  return {
    goal,
    words: nxt.words || "",
    inputs: [],
    source: (origin && origin.source) || "pad",
    id: (origin && origin.id) || null,
    _fromQueue: true,
  };
}

/**
 * Whether an automatic take may start when loco becomes idle.
 * A pad-goal walk's arrival is owned by pad arrive()/drop/take: lastPlace may
 * still name a previous take target (the ball) after a walk to the desk.
 */
export function arrivalAutoTakeOk({ intended, padWalk, lastPlace, isThing, padHolding, padTakeFor, hcFor }) {
  if (intended) return false;
  if (padWalk) return false;
  if (!lastPlace) return false;
  if (!isThing && !hcFor) return false;
  if (padHolding && !hcFor && padTakeFor !== lastPlace) return false;
  return true;
}

/* ---- ubturnlook75: a pad goal closes once its receipt shows done (any object, any action) ---- */

/** Wall-clock cap (s) on one learned-slot run. Frames are throttled in a hidden pane, so the
 * slot's own frame timer (tmax) can take minutes to fire (wr_ubs74_place1: "starting: take ball"
 * at 13:58:50 never ended until a new command cancelled it at 14:01:48). */
export const UB_SLOT_WALL_MAX_S = 45;

export function slotOverdue({ startedMs, nowMs, maxS } = {}) {
  const t0 = Number(startedMs), t1 = Number(nowMs);
  if (!Number.isFinite(t0) || !Number.isFinite(t1)) return false;
  const cap = Number(maxS) > 0 ? Number(maxS) : UB_SLOT_WALL_MAX_S;
  return (t1 - t0) / 1000 > cap;
}

/** The same command handed to the usual reach. It keeps its id, so the usual path's own
 * take/place receipts close it; a hand-off posts no failure receipt of its own. */
export function handoffItem(padItem) {
  if (!padItem || typeof padItem !== "object") return null;
  return { ...padItem, _ubFallback: true };
}

/** The words for cancelling a slot when a new command arrives, or null when the slot already
 * posted its done (then it is closed: cancelling it quietly is not a "did not finish"). */
export function supersedeSaid(slot, words) {
  if (!slot) return null;
  if (slot._closed) return null;
  return busyCancelSaid(words);
}

/** The object verb a finished slot intent completes; sent as goalDone on its done receipt. */
export function intentVerb(intent) {
  const k = String(intent || "");
  return k === "pick_up" ? "take" : k === "put_down" ? "place" : "";
}
