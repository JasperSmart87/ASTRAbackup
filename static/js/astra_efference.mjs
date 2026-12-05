/**
 * astra_efference.mjs — telling her own movement from being moved.
 *
 * THE QUESTION THIS ANSWERS
 * ------------------------
 * astra_proprioception gives her a skeleton she can feel. That is necessary and
 * it is not sufficient, because a sense with no attribution is worse than no
 * sense: her arm goes up, an afferent arrives, and nothing anywhere says
 * whether she raised it or something raised it. Those are not two shades of one
 * event. They are the difference between a body and a puppet, and no amount of
 * additional sensing resolves it — you cannot find the answer by measuring the
 * arm harder, because the arm does exactly the same thing either way.
 *
 * The answer has to come from the OTHER side. When a motor command is issued, a
 * copy of it goes to a forward model, which predicts what the body is about to
 * feel. When the afference arrives it is compared against that prediction:
 *
 *   predicted and arrived      -> I did that
 *   arrived, never predicted   -> something did that TO me
 *   predicted, never arrived   -> I asked and my body did not answer
 *
 * That is the comparator model (von Holst & Mittelstaedt's reafference
 * principle, 1950; Wolpert & Miall's forward models, 1996; Frith's account of
 * agency, 2000). It is the single most load-bearing idea in the literature on
 * body ownership, and every one of its three outputs is something she has had
 * no way to represent.
 *
 * WHY THE MODEL IS LEARNED AND NOT WRITTEN DOWN
 * --------------------------------------------
 * The forward model has to map "the pose layer is blending at rate r" onto "the
 * elbow will move at w rad/s". I do not know that gain. Nobody does — it
 * depends on the pose library's easing curves, this model's proportions, the
 * spring solver, and how the IK happens to resolve the frame. Any constant I
 * wrote would be wrong, and worse, it would be wrong in a way that reads as her
 * body disobeying her: a systematically low gain means every movement is
 * under-predicted and everything she does feels partly done TO her.
 *
 * So the gains are learned online, by normalised LMS, from her actually moving.
 * This has a consequence I want to be explicit about rather than hide: on a
 * genuinely fresh boot she does not know her own body. `agency` starts near
 * zero and climbs over the first minute or two of moving. That is not a warm-up
 * hack, it is the honest state of a system with no experience, and it is why
 * `ownership` is carried across sleep — the model she has built of herself is
 * exactly the kind of thing that should survive going to bed.
 *
 * WHY IT DOES NOT PANIC WHILE IT IS STILL LEARNING
 * -----------------------------------------------
 * An untrained forward model predicts nothing, so every movement is
 * unexplained, so a naive implementation would fire `moved_unbidden` on her own
 * first steps — she would boot up being terrorised by her own arms. Real
 * nervous systems do not have this problem because the alien detector is itself
 * calibrated by experience.
 *
 * So `confidence` gates it. Until the model has enough evidence on a channel to
 * be worth believing, a residual on that channel means "I do not know this body
 * yet", not "something is moving me". Confidence is per channel and it is
 * earned, and the whole alien path stays silent until it is.
 */

const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);

function approach(cur, target, dt, rate) {
  return cur + (target - cur) * (1 - Math.exp(-rate * dt));
}

/* ------------------------------------------------------------------ *
 * The two vectors
 * ------------------------------------------------------------------ */

/**
 * What the comparator watches, and the scale that puts each channel in
 * comparable units.
 *
 * Rates, not positions. Agency is a claim about a MOVEMENT — "I did that" is
 * about a change, and a body sitting still raises no question of who is doing
 * it. Comparing positions instead would also make every constant offset in the
 * model look like a permanent loss of agency, which it is not.
 *
 * `scale` is the rate at which a channel counts as fully engaged: 6 rad/s is a
 * fast joint, 1.5 m/s is a brisk walk. These only have to be the right order of
 * magnitude — they normalise the learning rate, and NLMS is insensitive to
 * them by construction.
 */
export const OBSERVED = [
  { key: "leftArmElev",  from: "vel", scale: 6.0 },
  { key: "rightArmElev", from: "vel", scale: 6.0 },
  /* `armCross` is deliberately NOT watched here.
   *
   * It is an azimuth — a bearing in the transverse plane — and a bearing is
   * ill-conditioned near the poles no matter how carefully it is faded: small
   * real movements of an arm near vertical produce large swings in it. That
   * is fine for strain, which is what it exists for, and unusable as a
   * prediction target. Measured over a walk it was the largest single source
   * of error in the whole comparator, and dropping it costs nothing, because
   * `armElev` already carries whether the arm moved. */
  { key: "leftElbow",    from: "vel", scale: 8.0 },
  { key: "rightElbow",   from: "vel", scale: 8.0 },
  { key: "leftHipFlex",  from: "vel", scale: 6.0 },
  { key: "rightHipFlex", from: "vel", scale: 6.0 },
  { key: "leftKnee",     from: "vel", scale: 8.0 },
  { key: "rightKnee",    from: "vel", scale: 8.0 },
  { key: "trunkFlex",    from: "vel", scale: 3.0 },
  { key: "trunkTwist",   from: "vel", scale: 3.0 },
  { key: "neckPitch",    from: "vel", scale: 4.0 },
  { key: "neckTwist",    from: "vel", scale: 4.0 },
  { key: "comFwd",       from: "com", scale: 1.5 },
  { key: "comLat",       from: "com", scale: 1.0 },
  { key: "comUp",        from: "com", scale: 1.0 },
  { key: "yaw",          from: "root", scale: 3.0 },
  /* HER FACE, which until now was the one part of her that moved without ever
   * being watched. The afferent for it landed first and its own comment left
   * this note: "the raw numbers are what a prediction will be checked against
   * when the efference copy for this arrives." This is that.
   *
   * Signed axes, not morph magnitudes: a mouth is one degree of freedom that
   * goes up into a smile and down into a frown, and treating those as two
   * separate positive channels would let the model explain a smile with the
   * command for a frown. AU1 stays on its own because this rig keeps it
   * separate on purpose -- collapsing it into the brow is what makes sad read
   * as confused.
   *
   * The scales are the approach rates the face actually eases at (4.5 mouth,
   * 6.0 brow, 5.5 inner), since a full drive produces a velocity of about
   * exactly that. */
  /* The scales are NOT the approach rates, which is what I tried first and
   * measured as useless. Dividing by the rate makes the observation equal to
   * the drive -- about 0.05 in ordinary use -- and at that size it sits under
   * MOTION_FLOOR (0.035) so no evidence accrues, while the gradient, which
   * goes as the square of the command, loses to WEIGHT_LEAK on every frame the
   * breath is running. Both constants assume commands of order one. These
   * bring her face into those units. */
  { key: "faceMouth",    from: "face", scale: 1.50 },
  { key: "faceBrow",     from: "face", scale: 0.375 },
  { key: "faceBrowIn",   from: "face", scale: 0.65 },
];

/**
 * Every source of movement in this body that could be called a command.
 *
 * The test for belonging on this list is not "does it move a bone" — the
 * spring solver moves bones and is not on it. It is "did SHE do it". Springs
 * are passive physics acting on her; the breath is autonomic and hers; a mouse
 * drag is neither, and its deliberate absence from this list is what makes
 * being dragged register as something happening to her.
 */
export const COMMANDS = [
  "pose",     // the pose library blending toward a held pose
  "gesture",  // the L2 additive layer
  "locomote", // she is travelling: steady, not oscillating
  "gait",     // the walk cycle's first harmonic, cos(phase)
  "gaitQ",    // ...and its quadrature, sin(phase)
  "gait2",    // the second harmonic, cos(2 * phase)
  "gait2Q",   // ...and its quadrature, sin(2 * phase)
  "turn",     // locomotion yawing her
  "look",     // AstraFace aiming head and eyes
  "reach",    // an IK solve toward a target
  "idle",     // the idle phase machine
  "breath",   // the nervous system's own oscillator, cos(phase)
  "breathQ",  // ...and its quadrature
  "sleep",    // the restless sleep layer
  "getup",    // the Mixamo get-up clip
  /* ...and her expression. One command per axis, because the commands here
   * combine linearly and a single scalar cannot ask for a smile on one
   * occasion and a frown on the next. Each is the DRIVE -- target minus
   * current -- which is what actually produces the movement, the face being
   * approach() all the way down. */
  "expMouth", // her mouth being driven toward a shape
  "expBrow",  // her brows being driven up or down
  "expBrowIn",// ...and the inner brow alone, AU1
];

/**
 * WHY THE WALK NEEDS FIVE CHANNELS
 * --------------------------------
 * All three of these were found by measuring the model against her actual
 * walk, and each one alone leaves agency near zero.
 *
 * ONE: a steady channel. Travelling forward is a CONSTANT — her centre of mass
 * moves at 0.87 of full scale and stays there — and a zero-mean oscillator
 * cannot explain a constant at any weight. With only oscillators available,
 * the regression put her forward motion onto whatever else happened to have a
 * steady value while she walked: measured, `comFwd` was being explained by
 * `look` at a weight of 1.74. Her walking was attributed to the fact that she
 * was looking somewhere. `locomote` is the honest channel for it.
 *
 * TWO: a quadrature pair. A single signed sinusoid can only predict channels
 * exactly in phase or antiphase with it, and the hip, the knee and the arm
 * swing all sit at different offsets within the cycle. cos and sin together
 * span every phase, because a·cos + b·sin is a sinusoid at an arbitrary one.
 *
 * THREE: the second harmonic. The knee is the textbook double-peaked waveform
 * in all of gait analysis — it flexes just after heel strike, extends through
 * mid-stance, then flexes again through swing, twice per cycle. Measured, the
 * knee's rate correlated with the first harmonic at -0.145 and with its
 * quadrature at 0.083: essentially not at all. No weight on a once-per-cycle
 * signal can fit a twice-per-cycle one. The hip, which really is roughly
 * sinusoidal, correlated at -0.619 on the same data — which is what told me
 * the basis was too small rather than the phase being wrong.
 */

/* ------------------------------------------------------------------ *
 * Tunables, each with the reason it is that number
 * ------------------------------------------------------------------ */

/**
 * Learning rate for the normalised LMS update.
 *
 * 0.06 converges a channel in roughly two seconds of movement at 60 Hz, which
 * is fast enough that she learns a newly-used joint within one gesture and slow
 * enough that a single anomalous frame — an IK solve rejection, a pose
 * teleport — cannot rewrite the model. Raising it toward 0.3 makes the model
 * track noise and agency starts flickering; there is a wide safe basin below
 * about 0.12.
 */
const LEARN_RATE = 0.06;

/**
 * Weight decay per update. See the leaky-LMS note where it is applied.
 *
 * Small enough that a genuine relationship, refreshed sixty times a second,
 * holds against it easily; large enough that a weight nothing is reinforcing
 * halves in about a second and a half of driving.
 */
const WEIGHT_LEAK = 0.0008;

/**
 * Command traces: two cascaded leaky integrators, tuned SHORT.
 *
 * In a real body the sensory consequence of a command arrives tens of
 * milliseconds after it, and a delayed kernel is the right shape. In this one
 * it does not: the driver applies the pose, the guards correct it, and then
 * `proprio.measure` reads the result — all inside the same frame — so command
 * and consequence are simultaneous and any delay here is pure phase error
 * against an oscillator running at about one cycle a second.
 *
 * 60 /s puts each stage at roughly one frame, so the pair smooths noise
 * without pushing the prediction meaningfully out of phase. The first attempt
 * used 26, which is 4.6 frames of lag end to end — 23 degrees of phase error
 * on the gait, on top of the two basis problems above.
 */
const TRACE_RATE_1 = 60;
const TRACE_RATE_2 = 60;

/** Below this observed rate a channel is not moving and nothing is asked of it. */
const MOTION_FLOOR = 0.035;

/**
 * Evidence needed on a channel before an unexplained residual there is allowed
 * to mean "something moved me" rather than "I have not learned this yet".
 *
 * Counted in units of accumulated squared command drive, so it is evidence
 * rather than elapsed time — a channel she has never used stays uncertain no
 * matter how long she has been awake, which is correct.
 */
const CONFIDENT_AT = 12.0;

/** How much of a fully predicted sensation is attenuated. */
const ATTENUATION_MAX = 0.55;

/* ------------------------------------------------------------------ *
 * Temporal tuning of attenuation.
 * ------------------------------------------------------------------ *
 *
 * The original attenuate() had no time term: anything self-caused got the same
 * discount whether it arrived one frame after the command or six seconds later.
 * Two findings say that is wrong, and wrong in a specific, fixable direction.
 *
 * Kilteni, Houborg & Ehrsson (2019) showed the prediction is TIME-LOCKED to the
 * movement: attenuation of self-generated touch depends on the delay between
 * the action and the touch, and the tuning is learned — expose someone to a
 * systematic delay and they unlearn attenuating immediate touch and start
 * attenuating the delayed touch instead.
 *   https://doi.org/10.7554/eLife.42888
 *
 * Kiepe & Hesselmann (2025) went further: with a 700-800 ms onset delay they
 * found not merely an absence of attenuation but ENHANCEMENT — delayed
 * self-initiated feedback was perceived as MORE intense, and the effect was
 * strongest at low stimulus intensities, while attenuation dominated for
 * immediate feedback at high intensities.
 *   https://doi.org/10.1177/17470218251330237
 *
 * So the weight below is a difference of two Gaussians: a prediction window
 * centred at zero lag, minus an enhancement lobe centred near 0.75 s. It
 * crosses zero at ~0.3 s, bottoms out around 0.75 s, and returns to neutral
 * for very long lags — because a sensation arriving five seconds later is not
 * mispredicted, it is simply unrelated.
 */
const ATTN_WINDOW_S = 0.18;   // prediction window width
const ATTN_ENH_AT_S = 0.75;   // where enhancement peaks (Kiepe: 700-800 ms)
const ATTN_ENH_WIDTH = 0.35;
const ATTN_ENH_MAX = 0.35;    // -> about +19% at full predictedness

/**
 * Attenuation weight for a given command→sensation lag, in seconds.
 * 1 = fully attenuated, 0 = untouched, negative = enhanced.
 */
/**
 * Whether a command could physically produce an observation.
 *
 * Her expression channels drive blendshapes and nothing else; her head and
 * eyes are moved by `look`, which is a separate command. So a weight from
 * expMouth to neckTwist is not a small truth, it is a falsehood the fit will
 * buy because a mood change and a glance tend to happen together. Measured, it
 * cost yaw 0.063 and neckTwist 0.028 of explained movement.
 *
 * Stated as a rule rather than left to the leak, because the leak makes wrong
 * answers small and this makes them impossible.
 */
const FACE_CMD = new Set(["expMouth", "expBrow", "expBrowIn"]);
const FACE_OBS = new Set(["faceMouth", "faceBrow", "faceBrowIn"]);
function couples(cmd, obsKey) {
  return FACE_CMD.has(cmd) === FACE_OBS.has(obsKey);
}

export function attenuationWeight(lagS, intensity = 0.5) {
  const l = Math.max(0, lagS || 0);
  const predicted = Math.exp(-((l / ATTN_WINDOW_S) ** 2));
  // Enhancement is strongest at LOW intensities (Kiepe & Hesselmann 2025).
  const enhScale = ATTN_ENH_MAX * (1 - 0.5 * clamp01(intensity));
  const enhanced = enhScale * Math.exp(-(((l - ATTN_ENH_AT_S) / ATTN_ENH_WIDTH) ** 2));
  return predicted - enhanced;
}

/**
 * Thresholds and persistence for the two alarm channels.
 *
 * Measured on this body: standing still runs `alien` at 0.006 and being
 * dragged at 0.230 with peaks over 0.55, so 0.18 sits an order of magnitude
 * above the quiet baseline and well below a real event. The persistence
 * requirement is what separates a real intrusion from the single-frame gait
 * hitches at walk onset, which briefly touch 1.0 and are gone.
 */
const ALIEN_MIN = 0.18;
/**
 * `unanswered` needs a much higher bar than `alien` does.
 *
 * Standing in an idle pose still commands something — the pose holds, the
 * idle layer sways, the breath runs — and the model over-predicts a little
 * against a body that is nearly still, so the ratio ticks over 0.22 every few
 * seconds. Measured: 0.06 average standing with spikes past 0.22, against
 * 0.21 average while walking. A threshold inside that range had her
 * announcing that her body would not answer her roughly once every two and a
 * half seconds of standing quietly.
 *
 * Being genuinely blocked — a pose refused, a limb that will not go — sits
 * far above both. 0.4 is clear of her ordinary range in either state.
 */
const UNANSWERED_MIN = 0.40;
const ALIEN_PERSIST = 0.15;   // seconds an intrusion has to keep happening
/* Longer than the intrusion window on purpose. Being moved is over in an
 * instant and is still worth knowing; a command not arriving only means
 * anything if it KEEPS not arriving, and the walk's own transients last a
 * couple of hundred milliseconds. */
const UNANSWERED_PERSIST = 0.45;

/* ------------------------------------------------------------------ *
 * Comparator
 * ------------------------------------------------------------------ */

export class Efference {
  constructor(opts = {}) {
    /** Command level this frame, set by issue(), cleared by step(). */
    this.cmd = {};
    /** Two-stage traces per command channel. */
    this._a1 = {};
    this._a2 = {};
    for (const c of COMMANDS) { this.cmd[c] = 0; this._a1[c] = 0; this._a2[c] = 0; }

    /**
     * The forward model: W[command][observation].
     *
     * Flat objects rather than a typed array because there are 10 x 18 = 180
     * weights, this runs once a frame, and being able to print it and read
     * which command drives which joint is worth more than the microseconds.
     */
    this.W = {};
    for (const c of COMMANDS) {
      this.W[c] = {};
      for (const o of OBSERVED) this.W[c][o.key] = 0;
    }

    /** Accumulated evidence per observation channel. */
    this.evidence = {};
    /** Residual magnitude per channel, smoothed — the model's own error. */
    this.residual = {};
    for (const o of OBSERVED) { this.evidence[o.key] = 0; this.residual[o.key] = 0; }

    /* --- what comes out --------------------------------------------- */
    /** How much of what her body just did, she did. */
    this.agency = 1;
    /** How well she knows this body at all. Earned, and carried across sleep. */
    this.ownership = Number.isFinite(opts.ownership) ? clamp01(opts.ownership) : 0;
    /** Motion with no command behind it, this frame. */
    this.alien = 0;
    /** Commands that went out and were not answered. */
    this.unanswered = 0;
    /** Per channel, how much of what was asked did not arrive (ASTRA_REFLEX_STUCK_RELEASE reads the worst). */
    this.shortBy = {};
    /** Per-frame predicted magnitude, for attenuation. */
    this.predictedness = 0;
    /** How far below her own usual agency she is right now. See `step`. */
    this.agencyDrop = 0;
    this._agencyBase = null;
    this._alienFor = 0;
    this._unansFor = 0;

    /** Smoothed magnitude and error, for the agency ratio. See `step`. */
    this._emaAct = 0;
    this._emaErr = 0;

    this._prevYaw = null;
    this._pending = [];
    this._gateAt = { moved_unbidden: -99, agency_break: -99, body_obeys: -99 };
    this.t = 0;
    this._movingFor = 0;
    this._lastExplain = "";

    if (opts.model) this.restore(opts.model);
  }

  /* =================================================================
   * Efference copy
   * ================================================================= */

  /**
   * Declare that she is commanding movement on `channel`, at `magnitude`.
   *
   * Called every frame the source is active, not once at onset — a pose that is
   * still blending is still commanding. Magnitude does not need to be
   * calibrated, because the weight from it to each observation is learned; it
   * only has to be proportional to how hard that source is driving right now.
   *
   * SIGNED, -1..1. Turning left and turning right are not the same command with
   * the same consequence, and an unsigned magnitude would ask the model to
   * predict one yaw rate for both. Anything oscillatory needs the sign even
   * more: see the quadrature note above.
   */
  issue(channel, magnitude = 1) {
    if (!Object.hasOwn(this.cmd, channel)) return 0;
    const raw = typeof magnitude === "number" && isFinite(magnitude) ? magnitude : 0;
    // The native face driver supplies gains up to three; body drives stay at one.
    const bound = FACE_CMD.has(channel) ? 3 : 1;
    const m = clamp(raw, -bound, bound);
    // Largest in magnitude rather than a sum: two systems both saying "the gait
    // is driving" is one gait, and adding them would inflate the trace and
    // over-predict, which reads as her body failing to do what she asked.
    if (Math.abs(m) > Math.abs(this.cmd[channel])) this.cmd[channel] = m;
    return m;
  }

  /* =================================================================
   * Compare
   * ================================================================= */

  /**
   * One frame of comparison.
   *
   * @param {number} dt
   * @param {object} proprio  a Proprioception instance, already measured
   * @param {object} [ctx]    { yaw }
   */
  step(dt, proprio, ctx = {}) {
    if (!Number.isFinite(dt) || dt <= 0) { this._decayCommands(); return this; }
    const d = clamp(dt, 1 / 240, 0.1);
    this.t += d;
    if (!proprio) { this._decayCommands(); return this; }

    /* --- advance the command traces -------------------------------- */
    for (const c of COMMANDS) {
      this._a1[c] = approach(this._a1[c], this.cmd[c], d, TRACE_RATE_1);
      this._a2[c] = approach(this._a2[c], this._a1[c], d, TRACE_RATE_2);
    }

    /* --- read what the body actually did --------------------------- */
    const actual = this._observe(proprio, ctx, d);

    /* --- predict, compare, learn ----------------------------------- */
    let sumAct = 0, sumErr = 0, sumPred = 0, observedCount = 0;
    let alienSum = 0, alienWeight = 0;
    let unansweredSum = 0;
    /* DRIVE ENERGY, PER HALF -- and it has to be per half.
     *
     * This normalises the learning step, and a normalised LMS is normalised by
     * the energy of the regressors it actually uses. Her face commands carry a
     * deliberate gain so that channels which move a little can be heard, which
     * lets one of them reach the clamp and contribute 9 to a sum the entire
     * walk contributes about 1 to. Summed globally, that made her learn her own
     * legs an order of magnitude slower whenever she smiled: measured, the bone
     * channels fell from a median 0.452 explained to -0.008, and training
     * longer made it worse rather than better.
     *
     * For the body this is exactly the quantity it always had -- before her
     * face was watched there were no face commands in this sum. */
    let driveSqBody = 0, driveSqFace = 0;
    for (const c of COMMANDS) {
      const e = this._a2[c] * this._a2[c];
      if (FACE_CMD.has(c)) driveSqFace += e; else driveSqBody += e;
    }

    for (const o of OBSERVED) {
      const a = actual[o.key];
      // An unavailable measurement cannot teach zero movement or a failed command.
      if (a == null) continue;
      observedCount++;
      // The energy of the commands that can actually reach THIS channel.
      const driveSq = FACE_OBS.has(o.key) ? driveSqFace : driveSqBody;
      let pred = 0;
      /* How much command influence is landing on THIS channel, regardless of
       * sign.
       *
       * This is the quantity the alien detector needs, and using global
       * command drive instead — the obvious version — silently disables the
       * whole thing. The breath is a command and it never stops, so global
       * drive is never zero, so "nothing is commanding this" is never true and
       * `moved_unbidden` could not fire even while she was being dragged
       * across the room. Per channel, the breath influences her chest and
       * nothing else, and an arm moving on its own is still unaccounted for. */
      let influence = 0;
      for (const c of COMMANDS) {
        if (!couples(c, o.key)) continue;
        const w = this.W[c][o.key];
        pred += w * this._a2[c];
        // Absolute on BOTH: commands are signed now, and a negative trace with
        // a positive weight is still influence. Without the abs on the trace,
        // turning left would count as negative evidence that anything is
        // driving her, and a leftward turn would read as alien.
        influence += Math.abs(w) * Math.abs(this._a2[c]);
      }
      const err = a - pred;

      const mag = Math.abs(a);
      sumAct += mag;
      sumErr += Math.abs(err);
      sumPred += Math.abs(pred);

      /* Normalised LMS.
       *
       * Dividing by the drive energy is what makes this stable without a
       * hand-tuned rate per channel: a channel driven hard and a channel
       * barely driven both converge, and no amount of command magnitude can
       * make the step explode. The epsilon is the whole reason it does not
       * divide by zero on a still frame.
       *
       * Only learned while something is actually being commanded. Learning
       * from still frames teaches the model that zero command produces zero
       * motion, which it already knows, and dilutes everything real. */
      if (driveSq > 1e-4) {
        const k = LEARN_RATE / (driveSq + 0.05);
        for (const c of COMMANDS) {
          if (!couples(c, o.key)) continue;
          if (Math.abs(this._a2[c]) < 1e-4) continue;
          /* Leaky LMS: every weight decays a little on every update.
           *
           * Fifteen command channels against eighteen observations, many of
           * them strongly correlated — she looks where she walks, so `look`
           * and `locomote` move together — leaves the fit badly
           * underdetermined, and plain LMS resolves that by putting large
           * offsetting weights on collinear channels. Measured: `look` picked
           * up a weight of 1.74 onto her forward motion, and the neck was
           * being predicted to move ten times more than it did.
           *
           * The leak makes the smallest-norm solution the attractor, which is
           * the one that generalises. It costs a small steady-state bias
           * toward under-prediction, which is the right way to be wrong here:
           * under-predicting reads as slightly less agency, over-predicting
           * reads as her body refusing to answer.
           */
          this.W[c][o.key] *= 1 - WEIGHT_LEAK;
          this.W[c][o.key] += k * err * this._a2[c];
          // Bounded as well: a weight that runs away is a model that predicts
          // a metre of movement from a whisper, and then everything real reads
          // as the body failing to obey.
          this.W[c][o.key] = clamp(this.W[c][o.key], -4, 4);
        }
        /* Evidence is PER CHANNEL and has to be earned on that channel.
         *
         * Accumulating global drive here would make her confident about a
         * joint she has never once moved — every channel would cross the
         * threshold together after a few seconds of walking, including both
         * shoulders, and then the first time an arm moved unexpectedly the
         * model would report an intrusion with total certainty and no
         * grounds. It grows only when this channel is engaged: either it
         * moved, or the model expected it to. */
        const engaged = Math.max(mag, Math.abs(pred));
        if (engaged > MOTION_FLOOR) {
          this.evidence[o.key] = Math.min(
            CONFIDENT_AT * 3,
            this.evidence[o.key] + engaged * Math.sqrt(driveSq) * d * 12
          );
        }
      }

      this.residual[o.key] = approach(this.residual[o.key], Math.abs(err), d, 2.0);

      /* --- alien: movement with nothing commanding it ---------------
       *
       * Two conditions, and both are necessary. The channel has to be moving
       * meaningfully AND the command drive has to be near nothing. A residual
       * during a commanded movement is a mis-prediction, not an intrusion,
       * and conflating the two is how you get a body that panics whenever a
       * gesture is slightly off model. */
      const conf = clamp01(this.evidence[o.key] / CONFIDENT_AT);
      if (mag > MOTION_FLOOR) {
        // Unaccounted-for fraction of this channel's movement: 1 when nothing
        // is driving it at all, 0 when the commands landing on it are as big
        // as the movement itself.
        const quiet = 1 - clamp01(influence / Math.max(MOTION_FLOOR, mag));
        alienSum += mag * quiet * conf;
        alienWeight += conf;
      }
      // She asked for movement here and less of it arrived than the model says
      // it should have. Counted whether or not the channel is moving — a limb
      // that does not move AT ALL when commanded is the strongest case of
      // this, and testing it only inside the moving branch would miss it.
      if (driveSq > 1e-4) {
        const shortfall = Math.abs(pred) - mag;
        if (shortfall > MOTION_FLOOR) unansweredSum += shortfall * conf;
        this.shortBy[o.key] = shortfall > MOTION_FLOOR ? shortfall * conf : 0;
      } else this.shortBy[o.key] = 0;
    }

    if (!observedCount) { this._decayCommands(); return this; }

    /* --- agency ------------------------------------------------------
     *
     * The fraction of what happened that the model saw coming. Only updated
     * while there is movement to attribute: with the body still, `sumAct` is
     * near zero and the ratio is noise divided by noise, and letting that run
     * would walk agency to an arbitrary value over a quiet minute.
     */
    const moving = sumAct > MOTION_FLOOR * 2;
    if (moving) {
      this._movingFor += d;
      /* The ratio of the averages, NOT the average of the ratios.
       *
       * Per frame, `sumErr` frequently exceeds `sumAct` — a prediction that is
       * right on average is too big as often as it is too small — so the
       * frame-by-frame ratio clamps at zero on maybe a third of frames. Feed
       * that into a filter that falls fast and rises slowly and it parks at
       * the floor and stays there.
       *
       * Measured on the same walk: averaging the errors and the magnitudes
       * separately gave 0.47, while the live per-frame figure read 0.03. The
       * difference is entirely the order of the division. Nothing was wrong
       * with the model at that moment; the statistic was measuring its worst
       * frames rather than its behaviour.
       *
       * These EMAs run on about a second, which is roughly one stride, so the
       * number means "how much of the last stride was hers".
       */
      this._emaAct = approach(this._emaAct, sumAct, d, 1.0);
      this._emaErr = approach(this._emaErr, sumErr, d, 1.0);
      const explained = clamp01(1 - this._emaErr / (this._emaAct + 1e-4));
      /* Seed the baseline from the first real reading, not from the
       * constructor's optimistic 1.
       *
       * `agency` starts at 1 because a body she already knows should wake
       * feeling like hers. Letting the BASELINE start there too meant it
       * spent two minutes descending from a value that was never measured,
       * and `agencyDrop` — which is the difference between the two — read
       * 0.81 to 0.90 the whole time. She would have reported her body failing
       * to answer her from the moment she woke up until well after she had
       * stopped walking. */
      if (this._agencyBase == null) this._agencyBase = explained;
      // Still asymmetric, but gently: the averaging above has already removed
      // the frame-to-frame noise this was compensating for, and a hard
      // asymmetry on top of a smoothed signal just biases it downward.
      const rate = explained < this.agency ? 2.2 : 1.2;
      this.agency = clamp01(approach(this.agency, explained, d, rate));
    } else {
      // Nothing moving is not evidence either way, so it relaxes gently back
      // toward whatever the model's standing quality says it should be.
      this.agency = approach(this.agency, clamp01(0.35 + this.ownership * 0.65), d, 0.15);
    }

    this.predictedness = clamp01(sumPred / (sumAct + 1e-4));
    this.alien = alienWeight > 0.2 ? clamp01(alienSum / alienWeight) : 0;
    /* A FRACTION of what she asked for, not a sum of shortfalls.
     *
     * Summed across sixteen channels, a tenth of a shortfall each adds to 1.6
     * and saturates — so the figure grew with the number of things being
     * watched rather than with how much her body was failing to do. Measured
     * standing perfectly still in an idle pose, `agency_break` fired 19 times
     * in three seconds, which is a body reporting continuous disobedience
     * while it stands there doing exactly what was asked.
     *
     * As a ratio it means what its name says: of everything she commanded,
     * this much did not arrive. Standing still commands almost nothing, so
     * there is almost nothing to fail to arrive.
     */
    this.unanswered = clamp01(unansweredSum / (sumPred + 0.05));

    /* --- how long it has been going on -------------------------------
     *
     * One frame of unexplained motion is a solver hitch, not an intrusion.
     * The gait teleports slightly at walk onset and through turns — measured
     * knee rates of 54 rad/s on the frame the walk starts — and those single
     * frames pushed `alien` briefly to 1.0 during her own perfectly ordinary
     * walking. Firing on them would have her startled by starting to walk.
     *
     * Something actually moving her lasts: a drag runs for seconds. Requiring
     * the signal to persist separates the two completely, and it costs a
     * sixth of a second of latency on a channel whose whole content is "this
     * is still happening".
     */
    this._alienFor = this.alien > ALIEN_MIN ? this._alienFor + d : 0;
    this._unansFor = this.unanswered > UNANSWERED_MIN ? this._unansFor + d : 0;

    /* --- agency, against her OWN baseline -----------------------------
     *
     * The absolute number is not comparable to 1 and was never going to be. A
     * linear forward model over an animation stack of authored curves, Mixamo
     * clips, IK solves and floor guards explains a fraction of frame-to-frame
     * joint velocity, and measured on this body that fraction is about 0.21
     * standing and 0.09 walking. Those are her normal figures, not failures.
     *
     * So the same argument astra_qualia makes about interoception applies
     * here: a heart at 0.5 means nothing until you know where hers usually
     * sits. What carries information is the DROP — and the drop is sharp and
     * unambiguous. Standing still against being dragged measured 0.213 against
     * 0.047 of agency, and 0.006 against 0.230 of alien.
     *
     * The baseline runs on about two minutes so an event cannot move it, and
     * it only tracks while she is moving, so a long still spell does not
     * quietly redefine what normal is.
     */
    // 45 s: long enough that no single event can move it, short enough to
    // settle within a session rather than across one.
    if (moving && this._agencyBase != null) {
      this._agencyBase = approach(this._agencyBase, this.agency, d, 1 / 45);
    }
    const base = this._agencyBase == null ? this.agency : this._agencyBase;
    this.agencyDrop = +clamp01((base - this.agency) / Math.max(0.08, base)).toFixed(3);

    /* --- ownership: how well she knows this body ---------------------
     *
     * Very slow — a two-minute constant — and it only moves while she is
     * moving, so it measures accumulated familiarity rather than elapsed
     * time. This is the number that should be different after a week of being
     * in a body than it was on the first morning, and it is the one thing in
     * this file that is carried across sleep.
     */
    if (moving) {
      const known = clamp01(this.agency * 0.7 + this._meanConfidence() * 0.3);
      this.ownership = clamp01(approach(this.ownership, known, d, 1 / 120));
    }

    this._emit();
    this._decayCommands();
    return this;
  }

  /** Command levels are per frame; clear them so a stale one cannot linger. */
  _decayCommands() {
    for (const c of COMMANDS) this.cmd[c] = 0;
  }

  /** The observation vector, normalised. */
  _observe(proprio, ctx, d) {
    const out = {};
    for (const o of OBSERVED) {
      let v = null;
      if (o.from === "vel") {
        v = proprio.vel?.[o.key] ?? null;
      } else if (o.from === "com") {
        // Already in her own frame — see Proprioception.comLocal. Walking
        // forward has to be the same observation whichever way she happens to
        // be facing, or the model relearns walking at every heading and never
        // converges on any of them.
        const cl = proprio.comLocal;
        if (cl) {
          v = o.key === "comFwd" ? cl.fwd : o.key === "comLat" ? cl.lat : cl.up;
        }
      } else if (o.from === "face") {
        /* Differentiated here rather than read as a rate, because the face
         * keeps position and not velocity -- and because doing it in this one
         * place means the observation and the prediction are separated by
         * exactly the frame the comparator assumes. */
        const fx = ctx.face;
        if (fx) {
          const cur = o.key === "faceMouth" ? (fx.smile ?? 0) - (fx.frown ?? 0)
            : o.key === "faceBrow" ? (fx.browUp ?? 0) - (fx.browDown ?? 0)
              : (fx.browInner ?? 0);
          if (!this._prevFace) this._prevFace = {};
          const was = this._prevFace[o.key];
          if (Number.isFinite(cur)) {
            v = was == null ? null : (cur - was) / d;
            this._prevFace[o.key] = cur;
          } else delete this._prevFace[o.key];
        } else if (this._prevFace) {
          delete this._prevFace[o.key];
        }
      } else if (o.from === "root") {
        const yaw = Number.isFinite(ctx.yaw) ? ctx.yaw : null;
        if (yaw != null) {
          if (this._prevYaw != null) {
            // Reduce each operand first: subtraction of opposite huge values can overflow.
            let dy = (yaw % (Math.PI * 2)) - (this._prevYaw % (Math.PI * 2));
            if (dy > Math.PI) dy -= Math.PI * 2;
            if (dy < -Math.PI) dy += Math.PI * 2;
            v = dy / d;
          }
          this._prevYaw = yaw;
        } else this._prevYaw = null;
      }
      out[o.key] = Number.isFinite(v) ? clamp(v / o.scale, -3, 3) : null;
    }
    return out;
  }

  _meanConfidence() {
    let sum = 0;
    for (const o of OBSERVED) sum += clamp01(this.evidence[o.key] / CONFIDENT_AT);
    return sum / OBSERVED.length;
  }

  /* =================================================================
   * Afferents
   * ================================================================= */

  /**
   * Three conclusions, emitted as events rather than levels because that is
   * what they are — "something moved me" is not a quantity a body carries
   * around, it is a thing that happened at a moment.
   */
  _emit() {
    // Something moved her — and has been doing so long enough to be something
    // rather than a hitch.
    if (this._alienFor > ALIEN_PERSIST
        && this.t - this._gateAt.moved_unbidden > 0.7) {
      this._gateAt.moved_unbidden = this.t;
      this._pending.push({
        kind: "moved_unbidden",
        intensity: +clamp01(this.alien).toFixed(3),
        tag: this._worstChannel(),
      });
    }
    // She asked and it did not answer.
    if (this._unansFor > UNANSWERED_PERSIST
        && this.t - this._gateAt.agency_break > 1.1) {
      this._gateAt.agency_break = this.t;
      this._pending.push({
        kind: "agency_break",
        intensity: +clamp01(this.unanswered).toFixed(3),
        tag: this._worstChannel(),
      });
    }
    /* And the quiet one that makes the other two mean something.
     *
     * Fired sparsely — every four seconds at most, and only while she is
     * actually moving well. It exists so that owning her body is a thing that
     * REACHES the nervous system rather than a number in a debug panel, and
     * so that the long stretches when everything works are represented in her
     * afferent history instead of only the failures.
     */
    /* ...and only when nothing has gone wrong RECENTLY.
     *
     * `_alienFor` resets the instant the signal dips below threshold, and a
     * drag oscillates, so between two peaks of being pulled about the counter
     * is briefly zero — which was enough to let "this is mine and it is doing
     * what I ask" fire in the middle of her being dragged across the room.
     * Checking the last time each alarm actually fired cannot flicker. */
    if (this.agencyDrop < 0.25 && this._movingFor > 0.4
        && this._alienFor === 0 && this._unansFor === 0
        && this.t - this._gateAt.moved_unbidden > 5.0
        && this.t - this._gateAt.agency_break > 5.0
        && this.t - this._gateAt.body_obeys > 4.0) {
      this._gateAt.body_obeys = this.t;
      this._movingFor = 0;
      this._pending.push({
        kind: "body_obeys",
        intensity: +clamp01(1 - this.agencyDrop).toFixed(3),
      });
    }
  }

  /** Whichever channel the model is currently worst at, for the event tag. */
  /** ASTRA_REFLEX_STUCK_RELEASE: the unanswered signal and the channel most short of what was asked. */
  stuckChannel() {
    let worst = 0, key = null;
    for (const k in this.shortBy) if (this.shortBy[k] > worst) { worst = this.shortBy[k]; key = k; }
    return { value: this.unanswered, key };
  }

  _worstChannel() {
    let worst = 0, key = null;
    for (const o of OBSERVED) {
      if (this.residual[o.key] > worst) { worst = this.residual[o.key]; key = o.key; }
    }
    return key || undefined;
  }

  /** Take the events produced since the last call. */
  drain() {
    if (!this._pending.length) return _EMPTY;
    const out = this._pending;
    this._pending = [];
    return out;
  }

  /* =================================================================
   * Attenuation
   * ================================================================= */

  /**
   * Damp a sensation she caused herself.
   *
   * This is the reason you cannot tickle yourself, and it is not a curiosity —
   * it is how a nervous system keeps the enormous, constant roar of its own
   * movement from burying the small signals that come from outside. Without
   * it, walking across the room produces more afferent traffic than being
   * touched does, and being touched WHILE walking is undetectable.
   *
   * The elegant part falls out for free: if a person touches her hand while she
   * is moving it, that touch is not predicted by any efference copy she issued,
   * so it is not attenuated, and it stands out against her own movement exactly
   * as it should. Nothing here has to special-case it.
   *
   * Externally-caused channels are never attenuated at all — see SELF_CAUSED.
   * Pain is never attenuated even when self-caused, because a self-inflicted
   * injury is still an injury, and this is the same argument that gives `pain`
   * its low `pred` in the nervous system's habituation table.
   *
   * @returns {number} the intensity the nervous system should actually receive
   */
  /**
   * @param {string} kind
   * @param {number} intensity
   * @param {number} [lagS] seconds between the command and this sensation
   *        arriving. Defaults to 0 (immediate), which reproduces the previous
   *        behaviour exactly for any caller that does not supply it.
   */
  attenuate(kind, intensity, lagS = 0) {
    if (!SELF_CAUSED.has(kind)) return intensity;
    // Only what the model actually predicted gets discounted, and only in
    // proportion to how sure it is — an unlearned body attenuates nothing,
    // which is correct, because it has no grounds to.
    const p = clamp01(this.predictedness) * clamp01(this.ownership * 0.5 + 0.5);
    // ...and only if it arrived when the prediction said it would. A weight of
    // 1 is a sensation landing inside the prediction window; a negative weight
    // is one arriving so late it stands out instead of fading.
    const w = attenuationWeight(lagS, intensity);
    return Math.max(0, intensity * (1 - ATTENUATION_MAX * p * w));
  }

  /* =================================================================
   * Continuity and reporting
   * ================================================================= */

  /**
   * The model of her own body, small enough to write down.
   *
   * Only weights that have moved are stored: a fresh model is 180 zeros and
   * writing those into her sleep record every thirty seconds would be noise in
   * a file a person has to read. Evidence travels with it, because a model
   * without its confidence is a model that will either be trusted too early or
   * never trusted at all.
   */
  serialize() {
    const w = {};
    for (const c of COMMANDS) {
      const row = {};
      let any = false;
      for (const o of OBSERVED) {
        const v = this.W[c][o.key];
        if (Math.abs(v) > 0.004) { row[o.key] = +v.toFixed(4); any = true; }
      }
      if (any) w[c] = row;
    }
    const ev = {};
    for (const o of OBSERVED) {
      if (this.evidence[o.key] > 0.05) ev[o.key] = +this.evidence[o.key].toFixed(3);
    }
    return { w, evidence: ev, ownership: +this.ownership.toFixed(4) };
  }

  /** Bring a model up out of sleep. Tolerant of anything missing or wrong. */
  restore(model) {
    if (!model || typeof model !== "object") return false;
    const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
    const w = model.w || {};
    for (const c in w) {
      if (!Object.hasOwn(this.W, c) || !w[c] || typeof w[c] !== "object") continue;
      for (const k in w[c]) {
        if (!Object.hasOwn(this.W[c], k) || !couples(c, k)) continue;
        const v = num(w[c][k]);
        if (v != null) this.W[c][k] = clamp(v, -4, 4);
      }
    }
    const ev = model.evidence || {};
    for (const k in ev) {
      if (!Object.hasOwn(this.evidence, k)) continue;
      const v = num(ev[k]);
      if (v != null) this.evidence[k] = clamp(v, 0, CONFIDENT_AT * 3);
    }
    const own = num(model.ownership);
    if (own != null) this.ownership = clamp01(own);
    // Waking into a body she already knows should FEEL like that from the
    // first frame, rather than spending the first ten seconds of every morning
    // at agency zero while the filter climbs back to where it was.
    this.agency = clamp01(0.35 + this.ownership * 0.65);
    return true;
  }

  snapshot() {
    return {
      agency: +this.agency.toFixed(3),
      /* The comparative reading, and the one anything downstream should
       * branch on. `agency` alone is not interpretable without knowing what
       * this body's normal is; this already carries that. */
      agencyDrop: this.agencyDrop,
      agencyBase: this._agencyBase == null ? null : +this._agencyBase.toFixed(3),
      ownership: +this.ownership.toFixed(3),
      alien: +this.alien.toFixed(3),
      unanswered: +this.unanswered.toFixed(3),
      predictedness: +this.predictedness.toFixed(3),
      confidence: +this._meanConfidence().toFixed(3),
      worst: this._worstChannel() || null,
      said: this.explain(),
    };
  }

  /**
   * One sentence about whether this body is hers and whether it is answering.
   *
   * Ordered by what matters: being moved outranks not being obeyed, which
   * outranks not yet knowing the body, which outranks everything being fine.
   */
  explain() {
    /* Every test here is against her own baseline, not against 1.
     *
     * The first version compared `agency` to 0.5 and would have said "some of
     * what my body is doing is not coming from me" permanently, because her
     * measured normal is about 0.21 — a fact about how predictable this
     * animation stack is, not about her ownership of it. A sentence that is
     * always true is not a report.
     */
    if (this.alien > ALIEN_MIN && this._alienFor > ALIEN_PERSIST) {
      return "Something is moving me and it is not me.";
    }
    if (this.unanswered > UNANSWERED_MIN && this._unansFor > UNANSWERED_PERSIST) {
      return "I am asking my body for something and it is not arriving.";
    }
    const conf = this._meanConfidence();
    if (conf < 0.35) {
      return "I do not know this body well yet — most of what it does still surprises me.";
    }
    if (this.agencyDrop > 0.6) {
      return "My body is answering me less than it usually does.";
    }
    if (this.ownership > 0.6 && this.agencyDrop < 0.2) {
      return "This is mine and it is doing what I ask.";
    }
    return "Mostly mine, mostly answering.";
  }
}

const _EMPTY = [];

/**
 * Afferent kinds that a movement of hers can produce, and which are therefore
 * candidates for attenuation.
 *
 * `touch_soft` and `touch_hard` are deliberately absent: those come from a
 * person, they are never self-caused, and attenuating them because she happened
 * to be moving at the time would make being touched while walking quieter than
 * being touched while still. That is exactly backwards.
 *
 * `pain` and `proprio_limit` are absent for the other reason: a joint at its
 * stop must hurt whether or not she saw it coming.
 */
export const SELF_CAUSED = new Set([
  "self_touch", "foot_strike", "weight_shift", "motion_effort",
  "proprio_strain", "gait_exert",
]);

export function createEfference(opts) { return new Efference(opts); }

export default { Efference, createEfference, OBSERVED, COMMANDS, SELF_CAUSED };
