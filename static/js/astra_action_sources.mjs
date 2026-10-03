/** Action origin records. Prediction scores never assign authorship. */
const SOURCES = new Set(['astra_choice', 'body_automatic', 'external_command', 'unknown']);
export class ActionSources {
  constructor() { this.events = []; this.context = null; this.session = globalThis.crypto.randomUUID(); this.seq = 0; }
  run(source, reason, fn) {
    const previous = this.context;
    this.context = {source, reason};
    try { return fn(); } finally { this.context = previous; }
  }
  add(action, detail = {}) {
    const context = {...(this.context || {}), ...detail};
    const event = {event_id: this.session + ':' + (++this.seq), at: Date.now() / 1000,
      action, source: SOURCES.has(context.source) ? context.source : 'unknown',
      reason: context.reason || '', target: context.target || null,
      command_id: context.command_id || null, outcome: context.outcome || 'requested'};
    this.events.push(event);
    this.events = this.events.slice(-40);
    return event;
  }
  snapshot() { return this.events.map(e => ({...e})); }
}
