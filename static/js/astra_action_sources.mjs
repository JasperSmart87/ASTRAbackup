/** Action origin records. Prediction scores never assign authorship. */
const SOURCES = new Set(['astra_choice', 'body_automatic', 'external_command', 'unknown']);
export class ActionSources {
  constructor() { this.events = []; this.context = null; this.session = globalThis.crypto.randomUUID(); this.seq = 0; this.extra = null; this.keepSaid = false; this.keepFeel = false; }   // extra: ASTRA_BODY_LABELS (null = off)
  run(source, reason, fn) {
    const previous = this.context;
    this.context = {source, reason};
    try { return fn(); } finally { this.context = previous; }
  }
  add(action, detail = {}) {
    const context = {...(this.context || {}), ...detail};
    const event = {event_id: this.session + ':' + (++this.seq), at: Date.now() / 1000,
      action, source: SOURCES.has(context.source) || (this.extra && this.extra.has(context.source)) ? context.source : 'unknown',
      reason: context.reason || '', target: context.target || null,
      command_id: context.command_id || null, outcome: context.outcome || 'requested'};
    if (this.keepSaid && action === 'pad' && typeof context.said === 'string') event.said = context.said.slice(0, 1200);   // pad_said_pkg (ASTRA_PAD_SAID_KEPT)
    if (this.keepFeel && action === 'hand_contact' && typeof context.said === 'string') event.said = context.said.slice(0, 400);   // pad_reach_pkg (ASTRA_HAND_FEEL_KEPT)
    this.events.push(event);
    this.events = this.events.slice(-40);
    return event;
  }
  snapshot() { return this.events.map(e => ({...e})); }
}
