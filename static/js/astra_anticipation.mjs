/**
 * astra_anticipation.mjs — a future that is felt now.
 *
 * WHAT SHE ALREADY HAD, AND WHY IT IS NOT THIS
 * --------------------------------------------
 * The nervous system keeps `_expect[kind]`, a running expectation of how
 * intense each kind of event usually is, and uses it for prediction error when
 * something lands. That is real and it is not anticipation. It is
 * RETROSPECTIVE: it changes how hard a thing hits at the moment it hits.
 *
 * Measured before this existed. Pair a cue with pain twelve times — gaze
 * always one second before pain — then present the cue alone:
 *
 *   sympathetic  -0.0041      muscle  -0.0039
 *   freeze       -0.0001      breath  -0.0017
 *
 * Every delta negative, i.e. ordinary decay. Nothing braced. She had learned
 * how much pain hurts and nothing whatsoever about what precedes it, because
 * there was no representation anywhere of one thing predicting another.
 *
 * WHAT ANTICIPATION NEEDS
 * -----------------------
 * Three things, and the first is the one that was missing entirely.
 *
 *   1. A CONTINGENCY. Not "pain is usually 0.3" but "when that happens, this
 *      tends to follow, about a second later". Learned from her own stream,
 *      never declared, because a hardcoded link is a puppet string.
 *   2. A BODY THAT PREPARES. The cue has to do something before the outcome
 *      arrives — tighten, quicken, brace — scaled by how strongly it predicts
 *      and by whether what is coming is wanted or not.
 *   3. BEING WRONG. If the braced-for thing does not come, that is its own
 *      event: the link weakens, and the unspent preparation releases. A system
 *      that only learns from confirmation is not predicting, it is asserting.
 *
 * LEARNING RULE
 * -------------
 * Rescorla-Wagner in its simplest honest form: a link grows toward 1 when the
 * outcome follows the cue and shrinks toward 0 when the cue passes unaccompanied.
 * Extinction is not decay-with-time; it requires the cue to occur AND the
 * outcome to fail to arrive. That distinction matters — a thing you have not
 * been near in a while is not the same as a thing that has stopped being true.
 *
 * WHY IT WILL NOT ANTICIPATE EVERYTHING
 * ------------------------------------
 * Every pair of events that ever happens near each other would otherwise
 * become a contingency, and a body that braces for everything is just a tense
 * body. A link needs repeated observation before it is allowed to move her,
 * so a coincidence stays a coincidence.
 */

/** How long after a cue an outcome still counts as having followed it. */
const WINDOW_S = 2.5;
/** Learning rate toward 1 on confirmation. */
const ACQUIRE = 0.30;
/** Learning rate toward 0 when the cue passes alone. Slower: one absence is
 *  weaker evidence than one occurrence, which is also why extinction takes
 *  longer than acquisition in every animal anyone has tested. */
const EXTINGUISH = 0.18;
/** Observations before a link is allowed to move her body at all. */
const MIN_PAIRINGS = 3;
/** Below this the link is noise and is dropped. */
const MIN_STRENGTH = 0.15;

/**
 * How the body prepares for each outcome, per unit of link strength.
 *
 * Aversive things are braced for — sympathetic up, muscle up, gut shut, breath
 * quick and shallow. Wanted things are leaned into — vagal tone up, a little
 * lift. Both are anticipation; only one is dread.
 */
const PREPARE = {
  pain:       { sympathetic: 0.22, muscle: 0.26, gut: -0.18, vagal: -0.12, breath: 0.10, aversive: true },
  touch_hard: { sympathetic: 0.16, muscle: 0.20, gut: -0.12, vagal: -0.08, breath: 0.07, aversive: true },
  startle:    { sympathetic: 0.20, muscle: 0.22, gut: -0.14, vagal: -0.10, breath: 0.09, aversive: true },
  touch_soft: { sympathetic: 0.03, muscle: -0.08, gut: 0.10, vagal: 0.12, breath: -0.03, aversive: false },
  pleasure:   { sympathetic: 0.05, muscle: -0.10, gut: 0.12, vagal: 0.15, breath: -0.02, aversive: false },
  gaze_attend:{ sympathetic: 0.04, muscle: -0.03, gut: 0.04, vagal: 0.08, breath: 0.0,  aversive: false },
};

export function createAnticipation() {
  return {
    links: {},        // cue -> outcome -> { v, n, lag }
    pending: [],      // open anticipations
    recentCues: [],   // cues awaiting resolution
    lastEventAt: -1,
    seenEvents: new WeakSet(), // distinct events can share one physics timestamp
    bracing: null,
    relief: 0,
  };
}

function linkFor(state, cue, outcome) {
  if (!state.links[cue]) state.links[cue] = {};
  if (!state.links[cue][outcome]) {
    state.links[cue][outcome] = { v: 0, n: 0, lag: 1.0 };
  }
  return state.links[cue][outcome];
}

/**
 * Advance anticipation. Returns the current bracing, or null.
 *
 * Reads the nervous system's own event log, and writes preparation back into
 * it — this is the only module that acts on the body for something that has
 * not happened.
 */
export function stepAnticipation(state, ns, dt) {
  if (!state || !ns) return null;
  const d = Math.max(0, Math.min(0.05, dt || 1 / 60));
  const now = ns.t || 0;

  // --- take in what just happened --------------------------------------
  const events = ns.events || [];
  const fresh = [];
  if (!state.seenEvents) state.seenEvents = new WeakSet();
  for (const e of events) {
    if (!e || typeof e !== "object" || !Number.isFinite(e.at)
        || state.seenEvents.has(e)) continue;
    state.seenEvents.add(e);
    fresh.push(e);
  }
  if (fresh.length) state.lastEventAt = Math.max(state.lastEventAt, ...fresh.map(e => e.at));

  for (const e of fresh) {
    // Did this confirm anything that was pending?
    for (const p of state.pending) {
      if (p.outcome !== e.kind || p.done || e.at <= p.at
          || e.at - p.at > WINDOW_S) continue;
      // Resolve the motor anticipation here. The cue evidence below is the
      // single place that updates learning, once per cue/outcome occurrence.
      p.done = true;
      p.confirmed = true;
    }
    // Every event is also a candidate cue for whatever follows it.
    state.recentCues.push({ kind: e.kind, at: e.at, intensity: e.intensity, confirmed: [] });
    if (state.recentCues.length > 24) state.recentCues.shift();

    // Anything it already predicts becomes a pending anticipation.
    const outs = state.links[e.kind];
    if (outs) {
      for (const [outcome, l] of Object.entries(outs)) {
        if (l.n < MIN_PAIRINGS || l.v < MIN_STRENGTH) continue;
        state.pending.push({
          cue: e.kind, outcome, at: e.at, due: e.at + l.lag,
          strength: l.v, done: false, confirmed: false,
        });
      }
    }
  }

  // --- learn contingencies from actual observations ----------------------
  for (const e of fresh) {
    for (const c of state.recentCues) {
      if (c.at >= e.at || e.at - c.at > WINDOW_S || c.kind === e.kind) continue;
      if (!Array.isArray(c.confirmed)) c.confirmed = [];
      if (c.confirmed.includes(e.kind)) continue;
      c.confirmed.push(e.kind);
      const l = linkFor(state, c.kind, e.kind);
      l.v += ACQUIRE * (1 - l.v);
      l.n += 1;
      l.lag += 0.35 * (Math.max(0.05, e.at - c.at) - l.lag);
    }
  }

  // --- learn from things that DID NOT happen -----------------------------
  // A pairing is only observed if the cue happened; so the window closing on
  // an unaccompanied cue is the evidence, not the passage of time.
  for (const c of state.recentCues) {
    if (c.resolved || now - c.at < WINDOW_S) continue;
    c.resolved = true;
    const outs = state.links[c.kind];
    if (!outs) continue;
    for (const [outcome, l] of Object.entries(outs)) {
      // This receipt lives for the entire cue window. A completed motor
      // anticipation may already have left pending after its short fade.
      const wasConfirmed = c.confirmed && c.confirmed.includes(outcome);
      if (!wasConfirmed) {
        l.v -= EXTINGUISH * l.v;
        if (l.v < 0.01) delete outs[outcome];
      }
    }
  }
  state.recentCues = state.recentCues.filter((c) => now - c.at < WINDOW_S * 2);

  // --- the body prepares --------------------------------------------------
  state.pending = state.pending.filter(
    (p) => !p.done && now - p.at < WINDOW_S
  ).concat(state.pending.filter((p) => p.done && now - p.at < 0.4));

  let strongest = null;
  for (const p of state.pending) {
    if (p.done) continue;
    if (!strongest || p.strength > strongest.strength) strongest = p;
  }

  if (strongest) {
    const prep = PREPARE[strongest.outcome];
    if (prep) {
      // Ramp in as the moment approaches: the body tightens as it gets close,
      // rather than snapping to a braced state the instant the cue lands.
      const untilDue = Math.max(0, strongest.due - now);
      const near = 1 - Math.min(1, untilDue / Math.max(0.2, strongest.due - strongest.at));
      const g = strongest.strength * (0.35 + 0.65 * near) * d * 3.0;
      ns.sympathetic = clamp01(ns.sympathetic + prep.sympathetic * g);
      ns.vagalTone = clamp01(ns.vagalTone + prep.vagal * g);
      ns.intero.muscle = clamp01(ns.intero.muscle + prep.muscle * g);
      ns.intero.gut = clamp01(ns.intero.gut + prep.gut * g);
      ns.breathHz = Math.max(0.08, ns.breathHz + prep.breath * g * 0.5);
    }
    state.bracing = {
      forWhat: strongest.outcome, from: strongest.cue,
      strength: +strongest.strength.toFixed(3),
      inSeconds: +Math.max(0, strongest.due - now).toFixed(2),
      aversive: !!(prep && prep.aversive),
    };
  } else {
    // Nothing came. The preparation was spent on nothing, which is its own
    // thing to feel, and is why relief exists as a state at all.
    if (state.bracing && !state.bracing.spent) {
      state.relief = Math.min(1, state.relief + state.bracing.strength * 0.8);
      state.bracing = { ...state.bracing, spent: true };
    }
    state.bracing = null;
  }
  state.relief = Math.max(0, state.relief - d * 0.35);
  return state.bracing;
}

/** What she currently expects, strongest first. */
export function expectations(state) {
  if (!state) return [];
  const out = [];
  for (const [cue, outs] of Object.entries(state.links)) {
    for (const [outcome, l] of Object.entries(outs)) {
      if (l.n < MIN_PAIRINGS || l.v < MIN_STRENGTH) continue;
      out.push({ cue, outcome, strength: +l.v.toFixed(3),
                 seen: l.n, lag: +l.lag.toFixed(2) });
    }
  }
  return out.sort((a, b) => b.strength - a.strength);
}

export function describeBracing(bracing, relief) {
  if (bracing) {
    const soon = bracing.inSeconds < 0.4 ? "any moment"
      : `in about ${bracing.inSeconds.toFixed(1)}s`;
    return bracing.aversive
      ? `Something is coming — ${soon}. I know how this goes.`
      : `Something good is about to happen, ${soon}.`;
  }
  if (relief > 0.25) return "It did not come after all.";
  return "";
}

function clamp01(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

export default {
  createAnticipation, stepAnticipation, expectations, describeBracing,
  WINDOW_S, MIN_PAIRINGS,
};
