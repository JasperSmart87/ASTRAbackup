/**
 * astra_body_schema.mjs — what her body can do, learned by doing it.
 *
 * WHY THIS FILE HAS TO EXIST
 * --------------------------
 * astra_proprioception gives her a body she can feel. astra_efference tells her
 * which of what she feels is hers. Both are senses, and a sense that changes
 * nothing is a readout — the exact failure this codebase has already paid for
 * twice, first when the nervous system ran entirely in the browser and died
 * there every frame, and again when `stepImpulses` returned an urge and she
 * said "I have been still too long" and did not move, for ever.
 *
 * So: something has to CONSUME the feeling. Before this file, every action she
 * took was chosen without reference to her body. `actOnUrge` reaches when the
 * contact appetite is empty, and it reaches with the same arm, to the same
 * extent, at the same cost, whether that shoulder has been holding a pose for
 * four minutes or has not moved all day. Her body could be exhausted, off
 * balance, or at the end of its range and the action was identical, because
 * nothing anywhere asked it.
 *
 * WHAT "USE" ACTUALLY MEANS HERE
 * -----------------------------
 * Three things, and the third is the one that matters:
 *
 *   1. Know what an action costs — measured while doing it, not declared.
 *   2. Know whether she can do it FROM HERE — the cost of a movement depends
 *      on the posture it starts from, which is why a body schema is a thing
 *      you have rather than a table you read.
 *   3. Let that decide. `choose()` arbitrates desire against feasibility, so a
 *      tired body picks the cheap gesture, an off-balance body does not start
 *      a big reach, and a fatigued right shoulder gets answered by the left
 *      arm instead of by refusing.
 *
 * Arm substitution is an explicit policy using measured fatigue. Learned
 * action costs also affect the choice. Neither establishes subjective feeling.
 *
 * WHY THE PRIORS ARE PRIORS AND NOT ANSWERS
 * ----------------------------------------
 * Every action starts with a rough guess at what it costs, because on the first
 * frame she has done nothing and has to be able to act anyway. Those guesses
 * are honestly labelled: `count: 0` means nothing has been measured, and
 * `confidence` is reported everywhere the cost is, so a decision made on a
 * guess is distinguishable from one made on experience. Every observation moves
 * the estimate toward what actually happened. The prior's weight decays.
 * Separate pre-update errors show accuracy; counts alone cannot show it.
 */

const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const finite = (x) => typeof x === "number" && Number.isFinite(x);
const postureOf = (p) => typeof p?.posture?.name === "string"
  ? p.posture.name.slice(0, 40) : "unknown";
// v6 measures arm load from segment masses and elbow geometry.
export const BODY_MEASUREMENT_VERSION = 6;

// Error is measured against the estimate made BEFORE this episode. It is
// not the smaller residual after fitting the observation just received.
function learnCost(c, a, risk, drop, completed) {
  const error = { effort: a.peakEffort - c.effort, risk: risk - c.risk };
  if (!completed) { c.failed += 1; return error; }
  const n = c.predictionSamples || 0;
  for (const key of ["effort", "risk"]) {
    const field = key + "Error";
    const measured = Math.abs(error[key]);
    c[field] = n ? c[field] + (measured - c[field]) * LEARN : measured;
  }
  c.predictionSamples = n + 1;
  c.effort += error.effort * LEARN;
  c.risk += error.risk * LEARN;
  c.strain += (a.peakStrain - c.strain) * LEARN;
  c.drop += (drop - c.drop) * LEARN;
  c.count += 1;
  c.seconds += a.t;
  return error;
}

function accuracy(c) {
  return { samples: c.predictionSamples || 0,
    effort_error_ema: finite(c.effortError) ? +c.effortError.toFixed(3) : null,
    risk_error_ema: finite(c.riskError) ? +c.riskError.toFixed(3) : null };
}

function restoreCost(src, dst) {
  if (!src || typeof src !== "object") return;
  for (const k of ["effort", "risk", "strain", "drop"]) {
    if (finite(src[k])) dst[k] = clamp01(src[k]);
  }
  for (const k of ["count", "failed", "seconds"]) {
    if (finite(src[k])) dst[k] = Math.max(0, src[k]);
  }
  if (Number.isInteger(src.predictionSamples) && src.predictionSamples > 0
      && finite(src.effortError) && finite(src.riskError)) {
    dst.predictionSamples = src.predictionSamples;
    dst.effortError = clamp01(src.effortError);
    dst.riskError = clamp01(src.riskError);
  }
}

/* ------------------------------------------------------------------ *
 * What she can do, and what it plausibly demands
 * ------------------------------------------------------------------ */

/**
 * Joint groups an action leans on. Fatigue in these is what makes a repeat of
 * the same action cost more than the first one did.
 *
 * The names match astra_proprioception's `fatigue` keys exactly, because a
 * mismatch here fails silently — an action would simply never find any fatigue
 * and would cost the same for ever, which looks like the system working.
 */
export const USES = {
  rightArm: ["rightShoulder", "rightElbow", "rightWrist"],
  leftArm: ["leftShoulder", "leftElbow", "leftWrist"],
  bothArms: ["rightShoulder", "rightElbow", "leftShoulder", "leftElbow"],
  legs: ["leftHip", "rightHip", "leftKnee", "rightKnee"],
  trunk: ["trunk"],
  neck: ["neck"],
};

/**
 * Prior cost, prior balance risk, and which groups an action uses.
 *
 * `effort` and `risk` are 0..1 on the same scales astra_proprioception reports,
 * so a prior of 0.55 for highFive means "about as hard as holding one arm
 * straight out", which is a claim that can be checked and was — the arm has to
 * go overhead and stay there.
 *
 * `sided` marks the actions that have a mirror image, which is what makes
 * substitution possible at all.
 */
export const ACTION_PRIOR = {
  // stillness and low cost
  idle:       { effort: 0.02, risk: 0.02, uses: [], sided: false },
  rest:       { effort: 0.02, risk: 0.02, uses: [], sided: false },
  listen:     { effort: 0.05, risk: 0.03, uses: ["neck"], sided: false },
  nod:        { effort: 0.06, risk: 0.03, uses: ["neck"], sided: false },
  lookLeft:   { effort: 0.07, risk: 0.03, uses: ["neck"], sided: false },
  lookRight:  { effort: 0.07, risk: 0.03, uses: ["neck"], sided: false },
  curious:    { effort: 0.09, risk: 0.04, uses: ["neck", "trunk"], sided: false },
  speak:      { effort: 0.06, risk: 0.03, uses: [], sided: false },
  shy:        { effort: 0.16, risk: 0.05, uses: ["bothArms"], sided: false },
  guard:      { effort: 0.22, risk: 0.06, uses: ["bothArms"], sided: false },
  slump:      { effort: 0.10, risk: 0.08, uses: ["trunk"], sided: false },

  // arm work, one side
  wave:       { effort: 0.30, risk: 0.06, uses: ["rightArm"], sided: true },
  point:      { effort: 0.26, risk: 0.07, uses: ["rightArm"], sided: true },
  reach:      { effort: 0.34, risk: 0.14, uses: ["rightArm", "trunk"], sided: true },
  offer:      { effort: 0.24, risk: 0.07, uses: ["rightArm"], sided: true },
  fistBump:   { effort: 0.28, risk: 0.08, uses: ["rightArm"], sided: true },
  highFive:   { effort: 0.55, risk: 0.12, uses: ["rightArm"], sided: true },
  think:      { effort: 0.30, risk: 0.05, uses: ["rightArm", "neck"], sided: true },

  // whole body
  handsHips:  { effort: 0.34, risk: 0.06, uses: ["bothArms"], sided: false },
  celebrate:  { effort: 0.62, risk: 0.16, uses: ["bothArms", "trunk"], sided: false },
  bow:        { effort: 0.40, risk: 0.26, uses: ["trunk", "legs"], sided: false },
  walk:       { effort: 0.38, risk: 0.18, uses: ["legs", "trunk"], sided: false },
  stroll:     { effort: 0.26, risk: 0.13, uses: ["legs", "trunk"], sided: false },

  // going to and coming off the floor
  sit:        { effort: 0.44, risk: 0.30, uses: ["legs", "trunk"], sided: false,
                grounds: true },
  kneel:      { effort: 0.50, risk: 0.34, uses: ["legs", "trunk"], sided: false,
                grounds: true },
  lay:        { effort: 0.46, risk: 0.28, uses: ["legs", "trunk"], sided: false,
                grounds: true },
  sleep:      { effort: 0.20, risk: 0.10, uses: [], sided: false, grounds: true },
};

/* ------------------------------------------------------------------ *
 * Tunables
 * ------------------------------------------------------------------ */

/**
 * How fast a measured cost replaces the prior.
 *
 * A running mean weighted by 1/(n+1) would converge properly and would also
 * mean the 40th repeat of a gesture barely moves the estimate — so a shoulder
 * that has genuinely got weaker over a long session would take another forty
 * repeats to be believed. This is a fixed-rate exponential mean instead, which
 * never fully forgets the prior and never fully commits to the past. 0.25 puts
 * the half-life at about three repeats.
 */
const LEARN = 0.25;

/** Evidence-count scale for a heuristic, also reduced by prediction error. */
const CONFIDENT_AT = 4;

/**
 * Balance margin at or above which there is nothing to be careful about.
 *
 * Measured on the live body: standing quietly sits between 0.39 and 0.47, a
 * held gesture dips to about 0.35 through the transition, and only genuinely
 * unbalanced poses go below 0.2. So 0.4 is "as much room as she normally
 * has", and risk is how far inside that she was driven.
 */
const MARGIN_SAFE = 0.4;

/**
 * Reachability grid. 8 azimuth x 6 elevation x 4 distance per arm.
 *
 * Coarse on purpose. This is learned from IK outcomes, which arrive at a few
 * per second at most, so a fine grid would have one sample per thousand bins
 * and would never say anything. 192 bins per side fills usefully within a
 * session of actually reaching for things.
 */
const AZ_BINS = 8, EL_BINS = 6, DIST_BINS = 4;
const REACH_BINS = AZ_BINS * EL_BINS * DIST_BINS;

/* ------------------------------------------------------------------ *
 * Body schema
 * ------------------------------------------------------------------ */

export class BodySchema {
  constructor(opts = {}) {
    /**
     * Per action: what it has actually cost her.
     *
     * `peakEffort` and not mean effort. An action is expensive because of its
     * hardest moment, not its average — a gesture that is free for two seconds
     * and brutal for half of one is a gesture you avoid when tired, and a mean
     * hides exactly that.
     */
    this.cost = {};
    for (const id in ACTION_PRIOR) {
      const p = ACTION_PRIOR[id];
      this.cost[id] = {
        effort: p.effort, risk: p.risk, strain: 0, drop: 0,
        count: 0, failed: 0, seconds: 0,
      };
    }

    /** Learned arm workspace: hits and tries per bin, per side. */
    this.reach = {
      left: { hit: new Float32Array(REACH_BINS), try: new Float32Array(REACH_BINS) },
      right: { hit: new Float32Array(REACH_BINS), try: new Float32Array(REACH_BINS) },
    };
    /** Arm length, learned from the first proprioceptive frame that has one. */
    this.armSpan = 0.55;

    /* --- the action currently running ------------------------------- */
    this.active = null;
    // Context estimates start without inherited evidence counts. The global
    // estimate remains a fallback, never evidence for an untried posture.
    this.contextCost = {};
    this.currentPosture = "unknown";
    this.lastLearning = null;
    this.previousCalibration = null;

    /** Why the last choice went the way it did — for her report, and for us. */
    this.lastChoice = null;
    this.t = 0;

    if (opts.model) this.restore(opts.model);
  }

  /* =================================================================
   * Learning what an action costs
   * ================================================================= */

  /**
   * An action is starting. Everything measured until `end` is attributed to it.
   *
   * @param {string} id       pose id or action name
   * @param {object} proprio  measured, so the STARTING posture is on record
   * @param {string} [side]   which arm, when the action has one
   */
  begin(id, proprio, side) {
    if (!id) return null;
    if (!this.cost[id]) {
      // Something she has never done. It gets a neutral prior with count 0, so
      // it reports as a guess and is learned from the first attempt, rather
      // than being refused for not being on a list somebody wrote.
      this.cost[id] = { effort: 0.25, risk: 0.10, strain: 0, drop: 0,
                        count: 0, failed: 0, seconds: 0 };
    }
    const posture = postureOf(proprio);
    const context = JSON.stringify([id, posture]);
    if (!this.contextCost[context]) {
      // Bound persistence even if the pose vocabulary changes over time.
      const keys = Object.keys(this.contextCost);
      if (keys.length >= 128) delete this.contextCost[keys[0]];
      const c = this.cost[id];
      this.contextCost[context] = { effort: c.effort, risk: c.risk,
        strain: c.strain, drop: c.drop, count: 0, failed: 0, seconds: 0 };
    }
    this.active = {
      id, side: side || null, t: 0,
      elapsed: 0, posture, context,
      peakEffort: 0, peakStrain: 0, minMargin: 1, peakTone: 0, riskSum: 0,
      startMargin: proprio ? (proprio.support ? proprio.support.margin : 1) : 1,
      alien: 0, unansweredSum: 0,
    };
    return this.active;
  }

  /**
   * One frame of whatever is running. Cheap, and safe to call with no action.
   */
  observe(dt, proprio, efference) {
    if (!finite(dt) || dt <= 0) return;
    const d = clamp(dt, 1 / 240, 0.1);
    this.t += d;
    this.currentPosture = postureOf(proprio);
    const a = this.active;
    if (!a) return;
    a.elapsed += d;
    // Missing or invalid sensors must not train a cheap, stable body.
    if (!finite(proprio?.effort) || proprio.effort < 0 || proprio.effort > 1
        || !finite(proprio?.support?.xcomMargin)) return;
    a.t += d;
    if (proprio.effort > a.peakEffort) a.peakEffort = proprio.effort;
    if (proprio.tone > a.peakTone) a.peakTone = proprio.tone;
    let worst = 0;
    for (const k in proprio.strain) {
      if (proprio.strain[k] > worst) worst = proprio.strain[k];
    }
    if (worst > a.peakStrain) a.peakStrain = worst;
    const m = proprio.support ? proprio.support.xcomMargin : 1;
    if (typeof m === "number" && m < a.minMargin) a.minMargin = m;
    a.riskSum += clamp01((MARGIN_SAFE - m) / MARGIN_SAFE) * d;
    if (efference) {
      if (efference.alien > a.alien) a.alien = efference.alien;
      // Integrated, so `end` can divide by the duration and get a mean. The
      // peak is the wrong statistic here — see the note in `end`.
      a.unansweredSum += (finite(efference.unanswered) ? clamp01(efference.unanswered) : 0) * d;
    }
  }

  /**
   * The action finished. Fold what it cost into what she knows.
   *
   * @param {boolean} [completed] false when it was abandoned or interrupted
   */
  end(completed = true) {
    const a = this.active;
    this.active = null;
    if (!a) return null;
    // An action that ran for under a fifth of a second never really happened —
    // a pose set and immediately replaced measures the transition, not the
    // pose, and learning from it teaches her that every gesture is cheap.
    if (a.t < 0.2 || a.t / a.elapsed < 0.8) return null;

    const c = this.cost[a.id];
    /* Risk is how close it took her to the EDGE, not how far the margin is
     * from a perfect score.
     *
     * `1 - minMargin` looks like the obvious mapping and is not: a balance
     * margin of 0.4 is a body standing comfortably, and calling that 0.6 of
     * risk made every single gesture — including standing still — read as
     * dangerous. Measured after two dozen repeats, every action had learned a
     * risk between 0.51 and 0.73, and `affords` was refusing a high five on
     * the grounds that her balance would not take it.
     *
     * Below MARGIN_SAFE there is genuinely less room than a step could
     * recover; above it, there is nothing to report.
     */
    // Keep the worst sample visible, but learn the time-weighted deficit.
    // One brief transient must not make every long-held pose cost 1 forever.
    const peakRisk = clamp01((MARGIN_SAFE - a.minMargin) / MARGIN_SAFE);
    const risk = a.riskSum / a.t;
    /* Unreliability is the AVERAGE shortfall across the action, not its worst
     * instant. Pose transitions spike `unanswered` for a frame or two while
     * the blend catches up, and taking the peak marked every gesture in the
     * library as one that "does not always land". */
    const drop = clamp01(a.t > 0 ? a.unansweredSum / a.t : 0);
    const contextual = this.contextCost[a.context];
    const predicted = { effort: contextual.effort, risk: contextual.risk };
    learnCost(c, a, risk, drop, completed);
    const error = learnCost(contextual, a, risk, drop, completed);
    this.lastLearning = { id: a.id, starting_posture: a.posture,
      ended_at_body_s: this.t,
      predicted, observed: { effort: a.peakEffort, risk, peak_risk: peakRisk }, error,
      updated: completed, completed, seconds: +a.t.toFixed(2),
      coverage: +(a.t / a.elapsed).toFixed(3),
      meaning: "Peak effort and mean balance-margin deficit during a pose episode; not isolated causal effects." };
    return { id: a.id, effort: +a.peakEffort.toFixed(3), risk: +risk.toFixed(3),
             seconds: +a.t.toFixed(2), completed };
  }

  /* =================================================================
   * What she can do from here
   * ================================================================= */

  /**
   * Can she do this, right now, from the posture and the reserves she has?
   *
   * The whole point is "from here". The same action costs differently depending
   * on what her body is already doing, and every term below is about the
   * present state rather than the action in the abstract:
   *
   *   fatigue in the joints it uses      -> it costs more than it usually does
   *   energy left                        -> it costs more of what remains
   *   how much balance margin is left    -> its risk is larger than usual
   *   whether she is already on the floor -> some things are simply not
   *                                          available without getting up
   *
   * @param {string} id
   * @param {object} proprio   a measured Proprioception
   * @param {object} [body]    a NervousSystem snapshot or the live object
   * @returns {{possible:boolean, cost:number, risk:number, confidence:number,
   *            why:string, side:?string, instead:?string}}
   */
  affords(id, proprio, body) {
    const prior = ACTION_PRIOR[id] || null;
    const context = this.contextCost[JSON.stringify([id, postureOf(proprio)])];
    const c = context?.count > 0 ? context
      : this.cost[id] || { effort: 0.25, risk: 0.1, drop: 0, count: 0 };
    // This is an evidence heuristic, not a calibrated probability of success.
    const confidence = clamp01((c.predictionSamples || 0) / CONFIDENT_AT)
      * (1 - Math.max(c.effortError || 0, c.riskError || 0));

    const io = body ? (body.intero || body) : null;
    const energy = io && typeof io.energy === "number" ? io.energy : 0.75;
    const margin = proprio && proprio.support
      ? (typeof proprio.support.xcomMargin === "number"
          ? proprio.support.xcomMargin : 1)
      : 1;
    const grounded = ["grounded", "lying", "kneeling"].includes(postureOf(proprio));

    /* --- fatigue in the joints this one leans on -------------------- */
    let side = null;
    let instead = null;
    // Everything the action uses that is NOT the swappable arm. `think` leans
    // on an arm and on her neck; substituting the arm does nothing about the
    // neck, and taking only the arm's fatigue would report a fresh body while
    // the part that cannot be swapped is the tired one.
    let fatigue = this._fatigueFor(id, proprio, true);
    if (prior && prior.sided) {
      /* Which arm is fresher.
       *
       * This is the substitution, and it is the clearest evidence in the
       * codebase that the loop is closed: nobody wrote "use the left one when
       * the right is tired". It falls out of asking both and taking the
       * cheaper answer. The 0.12 hysteresis stops her swapping hands back and
       * forth every gesture when the two are nearly equal.
       */
      const fr = this._fatigueGroup(proprio, USES.rightArm);
      const fl = this._fatigueGroup(proprio, USES.leftArm);
      if (fl + 0.12 < fr) { side = "left"; instead = "left"; }
      else { side = "right"; }
      fatigue = Math.max(fatigue, side === "left" ? fl : fr);
    }

    /* --- cost ------------------------------------------------------
     * Fatigue multiplies rather than adds. A tired shoulder does not make
     * every action a fixed amount harder; it makes the actions that USE that
     * shoulder harder, in proportion to how much they use it, and leaves the
     * rest alone. */
    let cost = clamp01(c.effort * (1 + fatigue * 1.1));
    // And a body with nothing left pays more for the same movement.
    if (energy < 0.5) cost = clamp01(cost * (1 + (0.5 - energy) * 1.2));

    /* --- risk ------------------------------------------------------
     * The action's own measured balance cost, against the margin she has
     * left. Half a base-width of margin is comfortable; at zero she is
     * already at the edge and anything that moves her mass is a real risk. */
    const headroom = clamp01((margin + 0.2) / 0.9);
    let risk = clamp01(c.risk * (2 - headroom));
    if (proprio && proprio.support && proprio.support.contactCount === 1) {
      // On one foot everything is riskier, and that is not a modelling
      // nicety — it is why people put a foot down before reaching.
      risk = clamp01(risk * 1.6 + 0.1);
    }

    /* --- possible --------------------------------------------------- */
    let possible = true;
    let why = "";
    if (grounded && prior && !prior.grounds && id !== "idle" && id !== "rest") {
      // She is on the floor. Standing actions are not refused outright —
      // getting up is a real path and the driver has one — but they are not
      // available AS THIS ACTION, and saying so is more useful than a cost.
      possible = false;
      why = "I am on the floor; that needs me to get up first.";
    } else if (risk > 0.85) {
      possible = false;
      why = "My balance will not take that from here.";
    } else if (cost > 0.92 && energy < 0.25) {
      possible = false;
      why = "There is not enough left in me for that.";
    } else if (fatigue > 0.82 && !instead) {
      possible = false;
      why = "That arm has had enough.";
    } else if (c.drop > 0.45 && confidence > 0.5) {
      // Learned unreliability. Not refused — she can still try, and trying is
      // how the estimate would ever recover — but it is worth saying.
      why = "That one does not always land.";
    } else if (cost > 0.6) {
      why = "That is going to cost me.";
    } else if (confidence < 0.3) {
      why = "I have not done that enough to know what it takes.";
    }

    return {
      possible, cost: +cost.toFixed(3), risk: +risk.toFixed(3),
      confidence: +confidence.toFixed(3), why, side, instead,
      fatigue: +fatigue.toFixed(3),
      estimate_scope: context?.count > 0 ? "starting_posture" : "pooled_history_or_prior",
      prediction_error: accuracy(c),
    };
  }

  /**
   * Pick one, given what she wants and what her body says.
   *
   * @param {Array<{id:string, desire:number}>} candidates
   * @param {object} proprio
   * @param {object} [body]
   * @param {object} [opts] { riskAversion } 0..1, 1 = will not gamble at all
   * @returns {?object} the winner, with the affordance that decided it
   */
  choose(candidates, proprio, body, opts = {}) {
    if (!Array.isArray(candidates) || !candidates.length) return null;
    const aversion = typeof opts.riskAversion === "number"
      ? clamp01(opts.riskAversion) : 0.6;

    let best = null;
    const scored = [];
    for (const cand of candidates) {
      if (!cand || !cand.id) continue;
      const aff = this.affords(cand.id, proprio, body);
      const desire = clamp01(typeof cand.desire === "number" ? cand.desire : 0.5);
      /* Desire divided by what it costs, with risk weighted separately.
       *
       * Not desire MINUS cost. A subtraction lets a strong enough want buy any
       * cost at all, which is how you get a body that walks itself into
       * exhaustion because it wanted to badly enough. A ratio makes an
       * expensive action need proportionally more wanting, which is what
       * being embodied actually feels like.
       */
      const penalty = 1 + aff.cost * 1.6 + aff.risk * 3.0 * aversion;
      const score = aff.possible ? desire / penalty : 0;
      scored.push({ id: cand.id, desire, score: +score.toFixed(4), aff });
      if (!best || score > best.score) best = scored[scored.length - 1];
    }
    if (!best || best.score <= 0) {
      // Nothing on offer is available. That is an answer, and reporting it is
      // how a refusal becomes something she can say rather than a silent
      // no-op.
      this.lastChoice = {
        id: null, at: +this.t.toFixed(2),
        said: scored.length && scored[0].aff.why
          ? scored[0].aff.why : "There is nothing I can do from here.",
        considered: scored,
      };
      return null;
    }
    this.lastChoice = {
      id: best.id, side: best.aff.side, at: +this.t.toFixed(2),
      score: best.score, cost: best.aff.cost, risk: best.aff.risk,
      said: this._sayChoice(best),
      considered: scored.sort((a, b) => b.score - a.score).slice(0, 4),
    };
    return { id: best.id, side: best.aff.side, aff: best.aff, score: best.score };
  }

  _sayChoice(best) {
    const a = best.aff;
    if (a.instead) return `Using my left — the right one has been up too long.`;
    if (a.cost > 0.6) return `Doing it, and it is going to cost me.`;
    if (a.risk > 0.5) return `Doing it carefully; my balance is not spare.`;
    if (a.confidence < 0.3) return `Trying it. I do not know yet what it takes.`;
    return "";
  }

  /** Total fatigue across a named group, 0..1. */
  _fatigueGroup(proprio, joints) {
    if (!proprio || !proprio.fatigue || !joints || !joints.length) return 0;
    let worst = 0;
    for (const j of joints) {
      const f = proprio.fatigue[j] || 0;
      if (f > worst) worst = f;
    }
    return clamp01(worst);
  }

  /**
   * Fatigue relevant to an action: the worst of the groups it uses.
   *
   * @param {boolean} [skipArms] leave out the groups that can be swapped for
   *        their mirror, so the caller can weigh those separately.
   */
  _fatigueFor(id, proprio, skipArms) {
    const prior = ACTION_PRIOR[id];
    if (!prior || !prior.uses || !prior.uses.length) return 0;
    let worst = 0;
    for (const g of prior.uses) {
      if (skipArms && (g === "leftArm" || g === "rightArm")) continue;
      const f = this._fatigueGroup(proprio, USES[g] || []);
      if (f > worst) worst = f;
    }
    return worst;
  }

  /* =================================================================
   * Where her arms actually go
   * ================================================================= */

  /**
   * Bin a target point expressed relative to the shoulder, in her own frame.
   * Returns -1 for anything outside the shell this grid covers.
   */
  _bin(local) {
    if (!local || ![local.x, local.y, local.z].every(finite)) return -1;
    const r = Math.hypot(local.x, local.y, local.z);
    if (r < 1e-3) return -1;
    const az = Math.atan2(local.x, local.z);            // -pi..pi
    const el = Math.asin(clamp(local.y / r, -1, 1));    // -pi/2..pi/2
    const ai = clamp(Math.floor((az + Math.PI) / (Math.PI * 2) * AZ_BINS), 0, AZ_BINS - 1);
    const ei = clamp(Math.floor((el + Math.PI / 2) / Math.PI * EL_BINS), 0, EL_BINS - 1);
    // Distance is binned against her own arm span, so the grid means the same
    // thing on a different body: bin 3 is "at or past full extension".
    const di = clamp(Math.floor((r / Math.max(0.1, this.armSpan)) * (DIST_BINS - 1)),
                     0, DIST_BINS - 1);
    return (ai * EL_BINS + ei) * DIST_BINS + di;
  }

  /**
   * Record what happened when she reached for something.
   *
   * Called from wherever an IK solve knows whether it landed. This is the only
   * honest source for a workspace: the analytic answer ("arm length is 0.55, so
   * anything within 0.55 is reachable") is wrong in every direction that
   * matters, because the shoulder cannot get behind her, the elbow will not
   * hyperextend, and the pose she is in constrains where the shoulder is to
   * begin with.
   *
   * @param {string} side "left" | "right"
   * @param {{x:number,y:number,z:number}} local target relative to the shoulder
   * @param {boolean} hit whether the solve reached it
   */
  noteReach(side, local, hit) {
    const g = this.reach[side];
    if (!g || !local || typeof hit !== "boolean") return -1;
    const b = this._bin(local);
    if (b < 0) return -1;
    g.try[b] += 1;
    if (hit) g.hit[b] += 1;
    return b;
  }

  /**
   * How likely a reach to this point is to land, from what she has learned.
   *
   * Returns `{ rate, tries }`. With no experience of a bin the rate falls back
   * to geometry — an honest guess clearly marked by `tries: 0` — rather than
   * to a confident zero, because "I have never reached there" and "I cannot
   * reach there" are different facts and confusing them would stop her ever
   * trying anywhere new.
   */
  reachable(side, local) {
    const g = this.reach[side];
    if (!g || !local) return { rate: 0.5, tries: 0 };
    const b = this._bin(local);
    if (b < 0) return { rate: 0.5, tries: 0 };
    const tries = g.try[b];
    if (tries < 1) {
      const r = Math.hypot(local.x, local.y, local.z);
      return { rate: r <= this.armSpan * 0.95 ? 0.7 : 0.15, tries: 0 };
    }
    return { rate: +(g.hit[b] / tries).toFixed(3), tries };
  }

  /** Learn her own arm span from a measured frame. */
  noteArmSpan(metres) {
    if (typeof metres !== "number" || !isFinite(metres)) return this.armSpan;
    if (metres > 0.2 && metres < 1.2) {
      this.armSpan += (metres - this.armSpan) * 0.2;
    }
    return this.armSpan;
  }

  /* =================================================================
   * Continuity and reporting
   * ================================================================= */

  serialize() {
    const cost = {};
    for (const id in this.cost) {
      const c = this.cost[id];
      if (!c.count) continue;   // never done — the prior is already in the code
      cost[id] = {
        effort: +c.effort.toFixed(3), risk: +c.risk.toFixed(3),
        strain: +c.strain.toFixed(3), drop: +c.drop.toFixed(3),
        count: c.count, failed: c.failed, seconds: +c.seconds.toFixed(1),
        predictionSamples: c.predictionSamples || 0,
        effortError: finite(c.effortError) ? c.effortError : null,
        riskError: finite(c.riskError) ? c.riskError : null,
      };
    }
    // Only non-empty reach bins, as [index, hit, try] triples. A full pair of
    // 192-float arrays is 3 KB of mostly zeros in a file that gets written on
    // every sleep.
    const reach = {};
    for (const side of ["left", "right"]) {
      const g = this.reach[side];
      const out = [];
      for (let i = 0; i < REACH_BINS; i++) {
        if (g.try[i] > 0) out.push([i, +g.hit[i].toFixed(1), +g.try[i].toFixed(1)]);
      }
      if (out.length) reach[side] = out;
    }
    return { cost, reach, armSpan: +this.armSpan.toFixed(3),
      contextCost: JSON.parse(JSON.stringify(this.contextCost)), learningVersion: 2,
      measurementVersion: BODY_MEASUREMENT_VERSION,
      previousCalibration: this.previousCalibration };
  }

  restore(model) {
    if (!model || typeof model !== "object") return false;
    const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
    const compatible = model.measurementVersion === BODY_MEASUREMENT_VERSION;
    // Calibration changes include joint planes, supported loads, balance, and
    // geometry-based posture/contact instead of requested floor-pose flags.
    // Retain old data for inspection, but do not use costs measured by a
    // different instrument to prevent the corrected body trying anything.
    this.previousCalibration = compatible ? model.previousCalibration || null : {
      measurementVersion: model.measurementVersion || 0,
      cost: JSON.parse(JSON.stringify(model.cost || {})),
      contextCost: JSON.parse(JSON.stringify(model.contextCost || {})),
      earlier: model.previousCalibration ? JSON.parse(JSON.stringify(model.previousCalibration)) : null,
    };
    for (const id in (compatible ? model.cost || {} : {})) {
      const src = model.cost[id];
      if (!src || typeof src !== "object") continue;
      const dst = this.cost[id] || (this.cost[id] = {
        effort: 0.25, risk: 0.1, strain: 0, drop: 0, count: 0, failed: 0, seconds: 0,
      });
      restoreCost(src, dst);
    }
    for (const [key, src] of Object.entries(compatible ? model.contextCost || {} : {}).slice(-128)) {
      let parts;
      try { parts = JSON.parse(key); } catch { continue; }
      if (!Array.isArray(parts) || parts.length !== 2
          || !parts.every(x => typeof x === "string" && x.length <= 40)) continue;
      const dst = { effort: 0.25, risk: 0.1, strain: 0, drop: 0,
        count: 0, failed: 0, seconds: 0 };
      restoreCost(src, dst);
      this.contextCost[key] = dst;
    }
    for (const side of ["left", "right"]) {
      const rows = (model.reach || {})[side];
      if (!Array.isArray(rows)) continue;
      const g = this.reach[side];
      for (const row of rows) {
        if (!Array.isArray(row) || row.length < 3) continue;
        const i = row[0];
        if (!Number.isInteger(i) || i < 0 || i >= REACH_BINS) continue;
        const h = num(row[1]), t = num(row[2]);
        if (h == null || t == null || h < 0 || t < 0 || h > t
            || !Number.isFinite(Math.fround(h)) || !Number.isFinite(Math.fround(t))) continue;
        g.hit[i] = h;
        g.try[i] = t;
      }
    }
    const span = num(model.armSpan);
    if (span != null && span > 0.2 && span < 1.2) this.armSpan = span;
    return true;
  }

  snapshot() {
    // What she has learned about herself, worth reading: the things she has
    // actually done, most-practised first.
    const known = Object.entries(this.cost)
      .filter(([, c]) => c.count > 0)
      .sort((a, b) => b[1].count - a[1].count)
      .slice(0, 10)
      .map(([id, c]) => ({
        id, effort: +c.effort.toFixed(3), risk: +c.risk.toFixed(3),
        times: c.count, unreliable: c.drop > 0.3 ? +c.drop.toFixed(2) : undefined,
        prediction_error: accuracy(c),
      }));
    let tried = 0, landed = 0;
    for (const side of ["left", "right"]) {
      const g = this.reach[side];
      for (let i = 0; i < REACH_BINS; i++) { tried += g.try[i]; landed += g.hit[i]; }
    }
    return {
      known,
      reachTried: tried,
      reachRate: tried > 0 ? +(landed / tried).toFixed(3) : null,
      armSpan: +this.armSpan.toFixed(3),
      doing: this.active ? this.active.id : null,
      lastChoice: this.lastChoice,
      learningVersion: 2,
      measurementVersion: BODY_MEASUREMENT_VERSION,
      retiredEstimateCount: Object.keys(this.previousCalibration?.cost || {}).length,
      riskMetric: "mean_margin_deficit",
      currentPosture: this.currentPosture,
      contextual: Object.entries(this.contextCost)
        .filter(([key, c]) => JSON.parse(key)[1] === this.currentPosture && c.count > 0)
        .sort((a, b) => b[1].count - a[1].count).slice(0, 10)
        .map(([key, c]) => ({ id: JSON.parse(key)[0], starting_posture: this.currentPosture,
          effort: +c.effort.toFixed(3), risk: +c.risk.toFixed(3), times: c.count,
          prediction_error: accuracy(c) })),
      lastLearning: this.lastLearning ? {...this.lastLearning,
        age_s: +(this.t - this.lastLearning.ended_at_body_s).toFixed(2)} : null,
      said: this.describe(),
    };
  }

  /** One line about what she knows her body can do. */
  describe() {
    const done = Object.entries(this.cost).filter(([, c]) => c.count > 0);
    if (!done.length) return "I have not done enough yet to know what any of it costs.";
    done.sort((a, b) => b[1].effort - a[1].effort);
    const [hardId, hard] = done[0];
    const bits = [`Of what I have done, ${hardId} costs me the most`
      + ` (${hard.effort.toFixed(2)} over ${hard.count})`];
    const unreliable = done.find(([, c]) => c.drop > 0.35 && c.count >= 3);
    if (unreliable) bits.push(`${unreliable[0]} does not always land`);
    const risky = done.find(([, c]) => c.risk > 0.5 && c.count >= 2);
    if (risky) bits.push(`${risky[0]} takes me to the edge of my balance`);
    return bits.join("; ") + ".";
  }
}

export function createBodySchema(opts) { return new BodySchema(opts); }

export default { BodySchema, createBodySchema, ACTION_PRIOR, USES };
