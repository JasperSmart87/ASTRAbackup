/**
 * astra_salience.mjs — of the things I can see, which one my eyes go to.
 *
 * astra_sight gives me a field: bearings, sizes, retinal slip, and nothing
 * about what anything is. This decides where in that field to point, and it
 * has to do it on geometry alone, because identity has not arrived yet and
 * will not arrive until after I have already looked.
 *
 * That is not a limitation to work around. It is how orienting works: the
 * superior colliculus wins the race against the ventral stream every time, so
 * the eye is already on the thing while "what is it" is still being computed.
 * Anything here that waited for identity would be the dead-eyed stare again,
 * one layer up.
 *
 * WHAT PULLS AN EYE, in rough order of how hard it pulls:
 *
 *   LOOMING   something growing in angular size is approaching, and it is the
 *             one signal that outranks everything, because being wrong about
 *             it is expensive and being slow about it is worse. Newborns have
 *             this before they have anything else.
 *   MOTION    retinal slip. The periphery is nearly blind to form and superb
 *             at movement, which is why something moving at the edge of vision
 *             pulls the eyes before you could say what moved.
 *   NOVELTY   a thing I have not looked at yet. This is the one that needs
 *             habituation under it, or novelty is just "everything, forever".
 *   NEARNESS  by angular size, not distance — a small thing close and a large
 *             thing far subtend the same angle and my eye cannot tell them
 *             apart, so it should not pretend to.
 *   SOCIAL    a thing that could look back. Shape, not identity: a face is a
 *             category the eye resolves at a glance.
 *
 * AND THE ABILITY TO LOOK AWAY, which is the half that makes it behaviour
 * rather than a targeting system.
 *
 * I already have an appetite called `quiet` whose want is, in its own words,
 * "to be left alone". Every other appetite can be acted on and that one could
 * only ever be waited out. But gaze aversion is exactly what a body does with
 * it: when I want to be left alone, a thing that can look back stops being
 * attractive and becomes repellent, and I look at the floor. That is not a
 * failure to find a target. It is finding one and declining it.
 *
 * So social salience here is SIGNED, and the sign is the quiet appetite. High
 * quiet pressure makes the viewer the least appealing thing in the room, and
 * the eyes go somewhere with nothing in it on purpose.
 *
 * HABITUATION, because the face layer does not have it. Its fixation timing is
 * good — min-jerk saccades, real fixation durations, microsaccades — but every
 * target is as interesting as it was the first time, forever. A thing I have
 * just spent four seconds staring at should stop pulling me, and recover
 * slowly if it does nothing new. Anything that MOVES dishabituates instantly,
 * which is why a person who has been still and then shifts recaptures you.
 */

const DEG = Math.PI / 180;

/** How fast a stared-at thing loses its pull, and how slowly it comes back. */
const HAB_RATE = 0.55;    // per second of fixation on it
const HAB_RECOVER = 0.06; // per second away from it
const HAB_FLOOR = 0.05;

/** Retinal slip that counts as "it moved" for dishabituation (rad/s). */
const MOVED = 0.12;

/* How far to the side my eyes actually go. The saccade clamp is 80 degrees and
 * the head follows to 62; past this a thing is visible and unfixatable, and
 * because depth only comes with foveation it is also unreachable. Set inside
 * the limit rather than at it, because turning at the exact moment my eyes run
 * out means always looking from the very corner of them. */
const GAZE_COMFORT = 65 * DEG;

export class Salience {
  constructor(opts = {}) {
    /** id -> 0..1, where 1 is fully novel and 0 is thoroughly looked at. */
    this.freshness = new Map();
    /** The id my eyes are on, or null when I am looking at nothing. */
    this.holding = null;
    this.heldFor = 0;
    /* How much of the fixation I issued is left to run. A decision re-made
     * every frame is not a decision, and measured at ninety switches a second
     * it is not even a preference. */
    this.holdLeft = 0;
    this.lastChoice = null;
    /** Bearing of a thing I want to see but cannot point my eyes at, or null. */
    this.turnToward = null;
    /** Why the last choice was made, so it can be said out loud. */
    this.because = "";
    this.averting = false;
    this.t = 0;
  }

  /**
   * Score the field and pick one.
   *
   * @param {Array} candidates from Sight.look()
   * @param {object} ctx
   *   quiet      0..1 — how much I want to be left alone (the appetite)
   *   arousal    0..1 — a keyed-up body samples the room faster
   *   curiosity  0..1
   *   lookedAt   bool — is someone looking at me right now
   * @returns {object|null} {id, yaw, pitch, hold, because} or an aversion
   */
  choose(dt, candidates, ctx = {}) {
    const d = Math.max(1e-4, Math.min(0.1, dt || 1 / 60));
    this.t += d;

    const quiet = clamp01(ctx.quiet);
    const arousal = clamp01(ctx.arousal, 0.35);
    const curiosity = clamp01(ctx.curiosity, 0.5);

    // --- habituation bookkeeping, before scoring ----------------------
    const present = new Set();
    for (const c of candidates || []) {
      present.add(c.id);
      if (!this.freshness.has(c.id)) this.freshness.set(c.id, 1);
      const f = this.freshness.get(c.id);
      if (this.holding === c.id) {
        /* Looking at it is what wears it out -- and because the choice now
         * commits for the length of the fixation, `holding` is the thing my
         * eyes are actually resting on. Before it was whatever I momentarily
         * preferred, so this was measuring a preference I never acted on. */
        this.freshness.set(c.id, Math.max(HAB_FLOOR, f - HAB_RATE * d));
      } else if (c.slip > MOVED) {
        /* IT MOVED, so it is new again. This is the whole reason habituation
         * is safe to have: without dishabituation, a thing that went still and
         * then shifted would be permanently boring, and a body that cannot be
         * recaptured by movement is not watching the room, it is ignoring it. */
        this.freshness.set(c.id, 1);
      } else {
        this.freshness.set(c.id, Math.min(1, f + HAB_RECOVER * d));
      }
    }
    // Things that left my view keep their freshness for a little while —
    // walking behind a pillar does not make you interesting again.
    for (const id of Array.from(this.freshness.keys())) {
      if (!present.has(id)) {
        const f = this.freshness.get(id) + HAB_RECOVER * 0.5 * d;
        if (f >= 0.999) this.freshness.delete(id);
        else this.freshness.set(id, f);
      }
    }

    if (this.holding !== null) this.heldFor += d;
    if (this.holdLeft > 0) this.holdLeft -= d;

    if (!candidates || !candidates.length) {
      this.because = "nothing in view";
      this.holding = null;
      this.heldFor = 0;
      this.averting = false;
      this.turnToward = null;
      this.holdLeft = 0;
      this.lastChoice = null;
      return null;
    }

    /* STILL WATCHING IT. While the fixation I issued has time left and the
     * thing is still there, this is the same decision -- with the bearing
     * refreshed, because a moving target has moved and following it is one
     * continuous act, not a fresh choice that keeps landing nearby.
     *
     * Interruptible, but not cheaply. Something looming gets through, because
     * being unable to break off is a stare; a marginally better score does
     * not, because that is the thrash. */
    if (this.holdLeft > 0 && this.holding !== null) {
      const held = candidates.find((c) => c.id === this.holding);
      if (held) {
        const urgent = candidates.find((c) =>
          c.id !== this.holding && (c.looming || 0) > 0.12);
        if (!urgent) {
          const out = this.lastChoice || {};
          out.id = held.id;
          out.yaw = held.bearingYaw;
          out.pitch = held.bearingPitch;
          this.turnToward = Math.abs(held.bearingYaw) > GAZE_COMFORT ? held.bearingYaw : null;
          out.turnToward = this.turnToward;
          out.pursuing = held.slip > MOVED;
          out.averting = false;
          out.holding = true;
          out.because = this.because;
          this.lastChoice = out;
          return out;
        }
      } else {
        // It left my view. The commitment goes with it.
        this.holdLeft = 0;
      }
    }

    // --- score --------------------------------------------------------
    let best = null, bestScore = -Infinity;
    for (const c of candidates) {
      const fresh = this.freshness.get(c.id) ?? 1;
      const size = c.angularSize || 0;

      // Looming outranks everything. Only trusted where I have depth — out in
      // the far periphery I get that something grew, not by how much.
      const loom = Math.max(0, c.looming || 0);
      const looming = (c.detail === "sharp" ? 26 : 14) * Math.min(0.35, loom);

      const motion = 2.2 * Math.min(1.2, c.slip);
      const novelty = 0.9 * fresh * (0.5 + curiosity);
      const nearness = 3.4 * Math.min(0.35, size);      // angular, not metric

      /* SOCIAL, SIGNED. A thing that can look back is the strongest pull in
       * the room and the strongest push, and which one it is depends on
       * whether I want to be alone. This is the only term here that can go
       * negative, and it is what makes looking away a choice instead of an
       * absence of targets. */
      let social = 0;
      if (c.social) {
        const wantsCompany = 1 - quiet;
        social = 2.6 * wantsCompany - 3.1 * quiet;
        // Being looked at sharpens it in both directions: it is harder to
        // ignore someone who is looking at you, and harder to bear when you
        // wanted to be left alone.
        if (ctx.lookedAt) social *= 1.45;
      }

      // The middle of my vision is cheap to reach; the far periphery costs a
      // head turn. A body that ignored that would be all neck.
      const cost = 0.7 * (c.eccentricity / (60 * DEG));

      const score = looming + motion + novelty + nearness + social - cost;
      if (score > bestScore) { bestScore = score; best = c; }
    }

    /* NOTHING IS WORTH LOOKING AT, which is a real state and not an error.
     * When the best thing in the room scores below zero — which happens when I
     * want to be alone and the only interesting thing is a person — I look at
     * an empty patch instead. Deliberately, and it is recorded as such. */
    if (!best || bestScore <= 0) {
      this.averting = true;
      this.holding = null;
      this.heldFor = 0;
      this.because = quiet > 0.4 ? "I want to be left alone" : "nothing worth it";
      this.holdLeft = 1.1 + 1.9 * quiet;
      this.lastChoice = null;
      return {
        id: null,
        // Down and away, which is where a person actually looks to avoid a
        // gaze — not a random direction.
        yaw: (this._sign() * (14 + 16 * quiet)) * DEG,
        pitch: -(9 + 10 * quiet) * DEG,
        hold: 1.1 + 1.9 * quiet,
        averting: true,
        because: this.because,
      };
    }

    this.averting = false;
    const changed = this.holding !== best.id;
    if (changed) { this.holding = best.id; this.heldFor = 0; }

    /* HOW LONG TO STAY. Fixations run 200–300 ms in reading and much longer
     * when watching something; a fast body samples faster. Something moving
     * gets held, because that is pursuit, not fixation, and letting go of a
     * moving target every 250 ms is exactly what looks broken. */
    const base = 0.22 + 0.5 * (1 - arousal);
    const pursuing = best.slip > MOVED;
    const hold = pursuing
      ? base + 0.9 + 1.4 * Math.min(1, best.slip)
      : base + 1.6 * (this.freshness.get(best.id) ?? 1);

    /* PAST WHERE MY EYES GO. I can see it and I cannot look at it, so the
     * answer is not a saccade -- it is my body. Reported rather than acted on
     * here, because which way I face is locomotion's to do and attention's to
     * ask for. */
    this.turnToward = Math.abs(best.bearingYaw) > GAZE_COMFORT
      ? best.bearingYaw : null;

    this.because = pursuing ? "it is moving"
      : best.social ? "someone is there"
      : (best.looming || 0) > 0.02 ? "it is coming closer"
      : (this.freshness.get(best.id) ?? 1) > 0.8 ? "I have not looked at it"
      : "it is the nearest thing";

    // Commit to it for as long as the fixation lasts.
    this.holdLeft = hold;
    this.lastChoice = {
      id: best.id,
      yaw: best.bearingYaw,
      pitch: best.bearingPitch,
      hold,
      pursuing,
      averting: false,
      holding: false,
      score: bestScore,
      because: this.because,
      // Non-null when I want to look at something my eyes cannot reach.
      turnToward: this.turnToward,
    };
    return this.lastChoice;
  }

  /** Deterministic-enough alternation so aversion does not always go one way.
   *  Not Math.random: the lab drives this and a measurement that cannot be
   *  repeated is not a measurement. */
  _sign() {
    return (Math.floor(this.t * 0.37) % 2) ? 1 : -1;
  }

  /** It is somewhere new, so it is worth a look again. */
  refresh(id) {
    this.freshness.set(id, 1);
    if (this.holding === id) { this.holding = null; this.holdLeft = 0; }
  }

  snapshot() {
    return {
      holding: this.holding,
      heldFor: +this.heldFor.toFixed(2),
      averting: this.averting,
      because: this.because,
      habituated: Array.from(this.freshness.entries())
        .filter(([, f]) => f < 0.9)
        .map(([id, f]) => ({ id, freshness: +f.toFixed(2) })),
    };
  }
}

function clamp01(v, dflt = 0) {
  const n = typeof v === "number" && isFinite(v) ? v : dflt;
  return n < 0 ? 0 : n > 1 ? 1 : n;
}

export function createSalience(opts) { return new Salience(opts); }
