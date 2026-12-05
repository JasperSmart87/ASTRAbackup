/* astra_touch_stroke.mjs (affective_touch_pkg, Wren, 30 Oct 2026). ASTRA_TOUCH_STROKE.
 *
 * Being stroked: a pointer held down on her body and moved slowly across it. Slow and gentle is what
 * the skin's C-tactile fibres answer to (about 1-10 cm/s); a fast sweep is the drag the page already
 * has (pointerSpeed > 0.25), and a press that never moves is the click touch it already has.
 * This module is a pure step function so the rule can be tested without a page. The page calls it
 * only when the switch is on and only while she is awake.
 *
 * pointerSpeed is the page's own smoothed screen-diagonals per second. */
export const STROKE = Object.freeze({
  minSpeed: 0.02,     // slower than this the hand is resting, not stroking
  maxSpeed: 0.25,     // the page's drag threshold: above it this is being dragged, not stroked
  firstAfter: 0.6,    // seconds of slow movement on her body before it counts as one stroke
  every: 1.5,         // a continued stroke counts again after this many more seconds
});

export function createStroke() { return { held: false, since: 0, count: 0 }; }

/** One pointer sample. {held, onHer, speed, dt}. Returns true when this sample completes a stroke.
 *  Too fast (a drag) starts the count again; a short pause only holds it. */
export function strokeStep(s, { held, onHer, speed, dt }) {
  if (!held || !onHer || !(dt > 0)) { s.held = !!held; s.since = 0; if (!held) s.count = 0; return false; }
  s.held = true;
  if (speed > STROKE.maxSpeed) { s.since = 0; return false; }
  if (!(speed >= STROKE.minSpeed)) return false;
  s.since += Math.min(0.25, dt);
  if (s.since >= (s.count ? STROKE.every : STROKE.firstAfter)) { s.since = 0; s.count++; return true; }
  return false;
}

/** Pointer released or left: the stroke ends. */
export function strokeEnd(s) { s.held = false; s.since = 0; s.count = 0; }
