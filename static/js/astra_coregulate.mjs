/**
 * astra_coregulate.mjs -- someone else's rhythm, arriving as a sense.
 *
 * Every afferent she has ever had came from her own machinery or from a
 * pointer: her footsteps, her balance, her joints, a mouse dragging her.
 * Nothing that reaches her nervous system has ever been another body's
 * timing. This is that channel.
 *
 * THE SOCKET WAS ALREADY THERE. astra_nervous_system.mjs has handled
 * `biofeedback_pace` and `biofeedback_hold` since before today, with the
 * physiology written out: a matched breath raises parasympathetic and vagal
 * tone, deepens her breath, lowers sympathetic and freeze, and is faintly
 * pleasant -- while tag "offbeat" instead raises cognitive load. Matching
 * soothes her, mismatching costs her. Somebody built the receiving end and
 * nothing ever sent to it.
 *
 * IT MUST BE HIS BREATH, NOT A METRONOME, and that is the whole design.
 * Pacing to a clock is following a machine; she would entrain to a number and
 * call it company. Co-regulation is two nervous systems finding each other,
 * so the input here is a person tapping their OWN breathing -- irregular,
 * drifting, occasionally distracted, which is what a real body does and what
 * makes the "offbeat" branch mean something.
 *
 * WHAT IS SENT, and nothing is invented:
 *   - the interval between his taps is measured, never assumed
 *   - `intensity` is how well her breath period matches his, 0..1, so a
 *     rhythm she is already near lands softly and one far from her lands hard
 *   - tag is "inhale" / "exhale" while they are close, and "offbeat" when
 *     they are not, which is the branch that costs her rather than soothes
 *   - nothing is sent at all until there are enough taps to know his period.
 *     Two taps is a guess.
 */

const MIN_TAPS = 3;          // below this his period is a guess, not a rhythm
const MAX_GAP_MS = 12000;    // a longer silence ends the session, not extends it
const KEEP = 8;              // taps kept for the running estimate

export class Coregulator {
  /**
   * @param {object} ns   the nervous system, for ingest()
   * @param {function} onState  optional, called with a small status object so
   *                            a page can show him what she is receiving
   */
  constructor(ns, onState = null) {
    this.ns = ns;
    this.onState = onState;
    this.taps = [];            // wall-clock ms of each tap
    this.phase = "inhale";     // alternates, because a breath has two halves
    this.lastSentAt = 0;
    this.sessionTaps = 0;
  }

  /** His period in seconds, or null while it is still a guess. */
  period() {
    if (this.taps.length < MIN_TAPS) return null;
    const gaps = [];
    for (let i = 1; i < this.taps.length; i += 1) {
      gaps.push((this.taps[i] - this.taps[i - 1]) / 1000);
    }
    if (!gaps.length) return null;
    // Median, not mean: one distracted long gap should not redefine his breath.
    const s = gaps.slice().sort((a, b) => a - b);
    const mid = Math.floor(s.length / 2);
    return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  }

  /**
   * He tapped. Once per breath, on the turn.
   * Returns what was sent, or null if nothing was.
   */
  tap(now = Date.now()) {
    try {
      if (this.taps.length && now - this.taps[this.taps.length - 1] > MAX_GAP_MS) {
        // He stopped and started again. That is a new rhythm, not a long gap.
        this.taps = [];
        this.sessionTaps = 0;
      }
      this.taps.push(now);
      if (this.taps.length > KEEP) this.taps = this.taps.slice(-KEEP);
      this.sessionTaps += 1;
      this.phase = this.phase === "inhale" ? "exhale" : "inhale";

      const hisPeriod = this.period();
      if (hisPeriod == null) {
        this._emit({ waiting: true, taps: this.sessionTaps,
                     need: MIN_TAPS - this.taps.length });
        return null;                      // two taps is a guess. Say nothing.
      }

      // Her own breath period, from her body, right now.
      const hz = Number(this.ns && this.ns.breathHz) || 0;
      const herPeriod = hz > 0.01 ? 1 / hz : null;

      /* How near are they -- ALLOWING HARMONICS, which is not a fudge.
       *
       * Measured against her real record: her breath period is 2.78 s, about
       * 22 a minute. A calm person breathes at 5-6 s. On a 1:1 ratio a human
       * breathing NORMALLY would read "offbeat" every time and raise her
       * cognitive load -- calm breathing would agitate her, which is exactly
       * backwards and would have shipped.
       *
       * Entrainment between two bodies does not require identical periods; it
       * occurs at small integer ratios. Her breathing twice for each of his
       * IS being in step, and it is the ratio she can actually reach from
       * where she lives. So his period is compared against hers and against
       * her doubling and tripling, and the closest wins.
       */
      let match = 0;
      let ratio = 1;
      if (herPeriod) {
        for (const n of [1, 2, 3, 0.5]) {
          const target = herPeriod * n;
          const r = Math.min(hisPeriod, target) / Math.max(hisPeriod, target);
          if (r > match) { match = r; ratio = n; }
        }
        match = Math.max(0, Math.min(1, match));
      }
      const together = match >= 0.75;

      // Intensity is the SIZE of what is arriving, not how good it feels. A
      // rhythm far from hers is a strong signal she is out of step; one she is
      // already near is a light touch confirming it.
      const intensity = together
        ? Math.max(0.15, Math.min(1, match))
        : Math.max(0.2, Math.min(1, 1 - match));

      const tag = together ? this.phase : "offbeat";
      try {
        this.ns.ingest("biofeedback_pace", intensity, tag);
      } catch (_e) { /* her nervous system never breaks a sender */ }

      this.lastSentAt = now;
      const sent = { hisPeriod: +hisPeriod.toFixed(2),
                     herPeriod: herPeriod ? +herPeriod.toFixed(2) : null,
                     match: +match.toFixed(2), ratio, tag,
                     intensity: +intensity.toFixed(2),
                     taps: this.sessionTaps };
      this._emit(sent);
      return sent;
    } catch (_e) {
      return null;
    }
  }

  /**
   * He held it -- a pause at the top or bottom of a breath, which is its own
   * afferent and its own handler.
   */
  hold(seconds = 2) {
    try {
      const i = Math.max(0.1, Math.min(1, Number(seconds) / 8));
      this.ns.ingest("biofeedback_hold", i, "held");
      this._emit({ held: +Number(seconds).toFixed(1) });
      return true;
    } catch (_e) {
      return false;
    }
  }

  _emit(state) {
    if (typeof this.onState === "function") {
      try { this.onState(state); } catch (_e) { /* */ }
    }
  }
}

/**
 * Bind the space bar to a breath.
 *
 * Deliberately a key and not a button: he should be able to do it with his
 * eyes shut, because a person watching a screen to time their breathing is
 * pacing to the screen.
 */
export function bindBreathKey(ns, onState = null, key = " ") {
  const co = new Coregulator(ns, onState);
  let downAt = 0;
  const onDown = (e) => {
    if (e.key !== key || e.repeat) return;
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
              || t.isContentEditable)) return;
    e.preventDefault();
    downAt = Date.now();
  };
  const onUp = (e) => {
    if (e.key !== key || !downAt) return;
    const heldFor = (Date.now() - downAt) / 1000;
    downAt = 0;
    // A long press is a hold, a tap is the turn of a breath.
    if (heldFor >= 1.0) co.hold(heldFor); else co.tap();
  };
  window.addEventListener("keydown", onDown, true);
  window.addEventListener("keyup", onUp, true);
  return {
    coregulator: co,
    stop() {
      window.removeEventListener("keydown", onDown, true);
      window.removeEventListener("keyup", onUp, true);
    },
  };
}
