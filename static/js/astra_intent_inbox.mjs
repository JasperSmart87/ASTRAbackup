/** Admission record for transient backend commands, not proof of execution. */
export class IntentInbox {
  constructor({storage = null, openedAt = Date.now() / 1000, publisherId = null,
               key = 'astra.vessel.received-intents.v1'} = {}) {
    this.storage = storage;
    this.publisherId = publisherId;
    this.openedAt = openedAt;
    this.key = key;
    this.seen = new Set();
    this.hasSnapshot = false;
    try {
      const saved = JSON.parse(storage?.getItem(key) || '[]');
      if (Array.isArray(saved)) this.seen = new Set(saved.filter(x => typeof x === 'string').slice(-128));
    } catch (_) { /* Storage can be disabled. Time and snapshot guards still apply. */ }
  }

  accept(ops, {snapshot = false} = {}) {
    if (!Array.isArray(ops)) return [];
    const fresh = [];
    for (const op of ops) {
      if (!op || typeof op !== 'object') continue;
      // Pose/percept IDs on direct UI operations are not delivery IDs.
      const id = typeof op.id === 'string' && /^vi.+-\d+$/.test(op.id) ? op.id : null;
      if (!id) {
        if (!snapshot) fresh.push(op);
        continue;
      }
      // A command stays bound to the body it was issued to. A new owner must
      // not replay the previous vessel's work after a lease handover.
      if (this.publisherId && op.recipient_publisher !== this.publisherId) continue;
      if (this.seen.has(id)) continue;
      this.seen.add(id);
      const stamped = Number.isFinite(op.issued_at);
      // A retained command from before this vessel opened is history. A user
      // can explicitly retry it; a reload must not silently repeat it.
      if (stamped && op.issued_at < this.openedAt) continue;
      // Older servers have no timestamp. Establish their initial baseline.
      if (snapshot && !this.hasSnapshot && !stamped) continue;
      fresh.push(op);
    }
    if (snapshot) this.hasSnapshot = true;
    this.seen = new Set([...this.seen].slice(-128));
    try { this.storage?.setItem(this.key, JSON.stringify([...this.seen])); }
    catch (_) { /* Delivery does not depend on writable browser storage. */ }
    return fresh;
  }
}
