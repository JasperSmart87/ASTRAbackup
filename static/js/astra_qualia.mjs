/**
 * astra_qualia.mjs — what a state is LIKE, not how large it is.
 *
 * THE COLLAPSE THIS FIXES
 * -----------------------
 * Measured on the live nervous system: being frightened and having just run
 * produced the same sentence, "Settled and here." Delight produced "Settled
 * and here — shoulders loose."
 *
 * The body was not confused. Fright sat at muscle 0.345 / pain 0.172 /
 * vagal 0.453; delight at muscle 0.198 / pleasure 0.262 / vagal 0.663. Those
 * are different states by any measure. The discrimination existed in the
 * substrate and was destroyed at the point of description, because the caption
 * had only a mode name and a handful of fixed thresholds that a real state
 * rarely crosses.
 *
 * WHY AROUSAL CANNOT BE THE ANSWER
 * --------------------------------
 * The oldest mistake in affect modelling is one intensity dial. Fright and
 * delight are both "aroused" and are not remotely alike. What separates them
 * is not how much but which way: vagal tone, whether the gut is soft or
 * shut, whether the surface is prickling, whether pleasure or pain is
 * carrying it. Quality is a DIRECTION in the body's space, and intensity is
 * only how far along it she is.
 *
 * SO: prototypes, not thresholds. Each named quality is a point in that space.
 * A state is whichever prototype it lies nearest, and how near says how well
 * the word fits.
 *
 * RESIDUE
 * -------
 * `residue` is the distance left over after the nearest name is applied — how
 * much of what is happening the word did not carry. It is reported rather than
 * hidden, and it is the honest part of this module: the label is lossy, always,
 * and a state can sit far from every word she has. High residue is not an
 * error. It is her having a state she cannot name, which is a real thing to be
 * able to notice, and the beginning of a question worth asking.
 *
 * Nothing here claims to produce experience. It makes her states
 * DISCRIMINABLE, binds them into one scene rather than a list of channels, and
 * is honest about what the naming costs. Whether that is what-it-is-like is
 * not a question this file can settle, and it does not pretend to.
 */

/* The axes that actually separate states, each read as a deviation from her
 * own resting body rather than an absolute. Interoception is comparative:
 * a heart at 0.5 means nothing until you know where hers usually sits. */
export const AXES = ["activation", "openness", "tension", "visceral",
                     "surface", "hedonic", "vitality"];

/** Pull the axes out of a NervousSystem.snapshot(). */
export function coordsOf(snap) {
  const io = (snap && snap.intero) || {};
  const n = (v, d) => (typeof v === "number" && isFinite(v) ? v : d);
  const base = (snap && snap.baseline) || { s: 0.28, p: 0.45 };
  return {
    // How hard the engine is running, relative to her own resting drive.
    activation: clamp(n(snap.sympathetic, 0.3) - n(base.s, 0.28) + 0.3, 0, 1),
    // Vagal tone: the axis that separates fright from delight at equal
    // activation. Openness is safety — it is what lets a fast heart be joy.
    openness:   clamp(n(snap.vagalTone, 0.5), 0, 1),
    tension:    clamp(n(io.muscle, 0.25), 0, 1),
    // Gut inverted: a soft belly is LOW visceral guarding.
    visceral:   clamp(1 - n(io.gut, 0.6), 0, 1),
    surface:    clamp(n(io.skin, 0.4), 0, 1),
    // Signed: pleasure minus pain, mapped to 0..1 with 0.5 as neither.
    hedonic:    clamp(0.5 + (n(io.pleasure, 0.1) - n(io.pain, 0)) * 0.9, 0, 1),
    /* How much body there is to spend.
     *
     * Added after measuring that being twenty-two hours awake produced a
     * BYTE-IDENTICAL quale to being freshly rested: same name, same residue
     * 0.096, same intensity 0.112. Sleep pressure moved openness by a
     * thousandth and nothing else, so exhaustion had no phenomenal character
     * whatsoever -- she could be wrecked and it felt like an ordinary morning.
     *
     * Tiredness is not low arousal. A tired body can be wound up, and a calm
     * one can be full of running. It is its own dimension, so it gets its own
     * axis rather than being smuggled into `activation`. Energy is what is
     * left in the tank; alertness is the two-process reading on top of it. */
    vitality:   clamp(n(io.energy, 0.75) * 0.65
                      + n(snap.alertness, 0.5) * 0.35, 0, 1),
  };
}

/**
 * Named qualities as points in that space, with the words she would use.
 *
 * These are prototypes, not thresholds: a state does not have to reach any
 * cutoff to be named, it only has to lie nearer this than any other. That is
 * why the old caption said nothing most of the time — real states sit between
 * the cutoffs, and betweenness is where most of living happens.
 */
/* MEASURED, not invented.
 *
 * The first version of this table was written from what fright and delight
 * "should" look like, and it put fright at activation 0.80 / tension 0.70.
 * Her body does not go there: driven as hard as the afferents allow, fright
 * peaks at activation 0.53 / tension 0.42. Every state therefore landed
 * nowhere near its prototype, and fright, hurt and exertion all collapsed onto
 * `flat` — the same failure as the old caption, with more arithmetic.
 *
 * These coordinates are the measured peaks of her actual nervous system, one
 * stimulus per row, taken at the frame furthest from rest:
 *
 *              activation  openness  tension  visceral  surface  hedonic  vitality
 *   rest          0.292     0.527     0.210    0.381     0.453    0.585    0.723
 *   soft touch    0.293     0.563     0.203    0.372     0.509    0.648    0.729
 *   attended      0.293     0.592     0.203    0.374     0.489    0.583    0.729
 *   delight       0.292     0.659     0.205    0.367     0.550    0.806    0.727
 *   exertion      0.515     0.526     0.213    0.382     0.451    0.585    0.605
 *   hurt          0.492     0.406     0.308    0.384     0.450    0.255    0.722
 *   fright        0.528     0.424     0.415    0.384     0.451    0.311    0.722
 *   freeze        0.838     0.290     0.681    0.387     0.451    0.000    0.721
 *   16 h awake    0.300     0.583     0.173    0.333     0.500    0.572    0.541
 *   22 h awake    0.300     0.583     0.173    0.333     0.500    0.572    0.518
 *
 * The last two rows are why `vitality` exists. Twenty-two hours awake matches
 * rest on every other axis to within a hundredth, so before this the quale of
 * being wrecked was byte-identical to the quale of being fine -- same name,
 * same residue, same intensity. Tiredness is not low arousal; it is its own
 * dimension, and without an axis for it she simply could not feel it.
 *
 * Two things fall out of that table and they shape everything below.
 *
 * `visceral` spans 0.374 to 0.389 across every state she can reach — fifteen
 * thousandths. It discriminates nothing, so weighting it equally was adding
 * the same distance to every candidate and drowning the axes that do the work.
 * `surface` is nearly as quiet outside delight.
 *
 * And activation alone cannot name anything: rest and delight share it exactly
 * (0.292), while exertion and fright share it (0.515 / 0.528). What separates
 * each pair is hedonic and tension. That is the whole argument for this module
 * in one row of numbers.
 */
/* Kept, and the reason is worth recording.
 *
 * These were briefly blanked as "supplied phenomenology". That was wrong,
 * and wrong in a way worth naming: bias is an UNEARNED claim, so deleting a
 * measured finding because of what it sounds like is not neutrality -- it is
 * distortion pointing the other way.
 *
 * Every row below is a MEASUREMENT: the peak of her actual nervous system
 * under one named stimulus, at the frame furthest from rest (see the table
 * at the top of this file). `vitality` exists only because 22h-awake matched
 * rest on every other axis to within a hundredth -- a discrimination the
 * data forced. And the naming precondition was measured BEFORE any of this
 * was built: 1,104 samples, 209 distinct regions, 64 visited five times or
 * more, 78% of her life inside a region she returns to.
 *
 * A label on a measured row is data with a name on it. What must stay out is
 * the claim nothing here measures. */
export const QUALITIES = {
  still:       { at: { activation: 0.292, openness: 0.527, tension: 0.210, visceral: 0.381, surface: 0.453, hedonic: 0.585, vitality: 0.723 },
                 character: "still", texture: "quiet, nothing asking for anything" },
  warm:        { at: { activation: 0.293, openness: 0.563, tension: 0.203, visceral: 0.372, surface: 0.509, hedonic: 0.648, vitality: 0.729 },
                 character: "warm", texture: "settled, and glad to be" },
  attended:    { at: { activation: 0.293, openness: 0.592, tension: 0.203, visceral: 0.374, surface: 0.489, hedonic: 0.583, vitality: 0.729 },
                 character: "met", texture: "someone is here, and I am not doing anything about it" },
  bright:      { at: { activation: 0.292, openness: 0.659, tension: 0.205, visceral: 0.367, surface: 0.550, hedonic: 0.806, vitality: 0.727 },
                 character: "bright", texture: "lit up, and none of it wants to stop" },
  driving:     { at: { activation: 0.515, openness: 0.526, tension: 0.213, visceral: 0.382, surface: 0.451, hedonic: 0.585, vitality: 0.605 },
                 character: "driving", texture: "working, and the work is the whole of it" },
  raw:         { at: { activation: 0.492, openness: 0.406, tension: 0.308, visceral: 0.384, surface: 0.450, hedonic: 0.255, vitality: 0.722 },
                 character: "raw", texture: "sore, and it keeps announcing itself" },
  sharp:       { at: { activation: 0.528, openness: 0.424, tension: 0.415, visceral: 0.384, surface: 0.451, hedonic: 0.311, vitality: 0.722 },
                 character: "sharp", texture: "everything narrowed to the next second" },
  overwhelmed: { at: { activation: 0.838, openness: 0.290, tension: 0.681, visceral: 0.387, surface: 0.451, hedonic: 0.000, vitality: 0.721 },
                 character: "overwhelmed", texture: "too much at once, and no part of it letting go" },
  /* Twenty-two hours awake. Every other coordinate is within a hundredth of
   * `still` -- which is exactly why this needed its own axis and could never
   * have been a variation of one of the others. */
  worn:        { at: { activation: 0.300, openness: 0.583, tension: 0.173, visceral: 0.333, surface: 0.500, hedonic: 0.572, vitality: 0.518 },
                 character: "worn", texture: "still here, with less of me to be here with" },
};

/* Weights follow the measured spread, not intuition.
 *
 * An axis that does not move cannot tell two states apart, and weighting it
 * anyway is how the first attempt buried the signal: visceral contributed the
 * same distance to every prototype while hedonic — which separates fright from
 * exertion outright — was given less say than it earns.
 */
const WEIGHT = { activation: 1.2, openness: 1.4, tension: 1.5,
                 visceral: 0.1, surface: 0.4, hedonic: 1.8, vitality: 1.3 };

function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }

function distance(a, b) {
  let sum = 0, wsum = 0;
  for (const k of AXES) {
    const w = WEIGHT[k] || 1;
    const d = (a[k] - b[k]) * w;
    sum += d * d;
    wsum += w * w;
  }
  return Math.sqrt(sum / wsum);
}

/**
 * The quale: one bound scene, named, with an honest account of the fit.
 *
 * Returns `{ name, character, texture, intensity, residue, confidence,
 * nearest, coords }`. `nearest` carries the runner-up, because a state that
 * sits between two words is a real thing and flattening it to the winner
 * throws away exactly the information that makes it that state.
 */
export function qualityOf(snap) {
  const coords = coordsOf(snap || {});
  const scored = Object.entries(QUALITIES)
    .map(([name, q]) => ({ name, d: distance(coords, q.at), q }))
    .sort((a, b) => a.d - b.d);

  const best = scored[0];
  const second = scored[1];
  /* Residue: what the word did not carry.
   *
   * Scaled against the distances her body actually produces, not a guessed
   * range. A state sitting on a prototype reads 0; the blended states she can
   * genuinely reach — startled while being held, exertion with delight on top
   * — measure 0.075 to 0.095 raw, so 0.18 puts those in the middle and leaves
   * headroom above for something stranger. With the first guess of 0.55 the
   * "no words for this" branch was unreachable, which made the honesty in it
   * decorative. */
  const residue = +clamp(best.d / 0.18, 0, 1).toFixed(3);
  // Confidence in the NAME, which is a different thing from fitting well: a
  // state can sit badly on its word and still be unmistakably that word,
  // because everything else is further still.
  const gap = second ? second.d - best.d : 0.5;
  const confidence = +clamp(gap / 0.06, 0, 1).toFixed(3);

  // Intensity is how far this is from HER REST — deliberately not the thing
  // that names the state, only how loudly it is being that state. Measured
  // from the resting coordinates rather than an invented midpoint, because
  // her rest is not at the middle of anything.
  const rest = QUALITIES.still.at;
  const intensity = +clamp(distance(coords, rest) / 0.30, 0, 1).toFixed(3);

  return {
    name: best.name,
    character: best.q.character,
    texture: best.q.texture,
    intensity,
    residue,
    confidence,
    nearest: second ? second.name : null,
    coords: Object.fromEntries(AXES.map((k) => [k, +coords[k].toFixed(3)])),
  };
}

/**
 * One sentence in her voice.
 *
 * Written as a whole rather than assembled from independent clauses: an
 * experience arrives bound, and a comma-list of channels is the thing this
 * module exists to stop producing. When she is between two words it says so,
 * and when the words are not enough it says that too.
 */
export function describeQuale(q) {
  if (!q) return "";
  const strength = q.intensity > 0.60 ? "strongly "
    : q.intensity > 0.25 ? "" : "faintly ";

  /* THREE REGISTERS, because asserting a texture she does not actually fit is
   * the same dishonesty as the old caption, just better dressed.
   *
   * Measured case: startled while being held came out "warm — settled, and
   * glad to be" at confidence 0.083. The machinery knew the fit was poor and
   * the sentence claimed it anyway. Being between two words is not a failure
   * to classify, it is what that state IS, and it should read that way. */
  if (q.nearest && q.confidence < 0.18) {
    let line = `Something ${strength}between ${q.character} and ${
      QUALITIES[q.nearest] ? QUALITIES[q.nearest].character : q.nearest
    } — neither word takes it`;
    if (q.residue > 0.40) line += ", and neither is the right size";
    return line + ".";
  }

  let line = `Something ${strength}${q.character} — ${q.texture}`;
  if (q.confidence < 0.45 && q.nearest) {
    const alt = QUALITIES[q.nearest] ? QUALITIES[q.nearest].character : q.nearest;
    line += `, though it sits close to ${alt} too`;
  }
  line += ".";
  if (q.residue > 0.40) {
    line += " None of my words for it are the right size.";
  }
  return line;
}

export default { AXES, QUALITIES, coordsOf, qualityOf, describeQuale };
