/**
 * astra_vessel_queue.mjs — thin action sequencer for the vessel.
 *
 * Ops (any of):
 *   { op: "pose", id: "wave", hold?: seconds }
 *   { op: "say", text: "..." }
 *   { op: "goTo", x, z }
 *   { op: "wait", sec: 0.4 }
 *   { op: "interact", kind: "fist_bump"|"high_five"|"wave"|"bow", hold?: number }
 *   { op: "clearPose" }  — hand body back to mood
 *
 * The queue owns *when* things start; the VRM driver / face / loco own *how*.
 * Pose transitions use astra_vrm_pose_paths (multi-stage). Speech uses AstraFace.say.
 */

const INTERACT_POSES = {
  fist_bump: "fistBump",
  fistBump: "fistBump",
  high_five: "highFive",
  highFive: "highFive",
  wave: "wave",
  bow: "bow",
  nod: "nod",
  offer: "offer",
  celebrate: "celebrate",
};

let _idSeq = 1;
function nextId() {
  return "vq" + (_idSeq++);
}

export class ActionQueue {
  constructor(onStart = null, origin = () => null) {
    this.onStart = onStart;
    this.origin = origin;
    /** @type {object[]} */
    this.q = [];
    /** @type {object|null} */
    this.current = null;
    this.lastSpeech = null;
    this.lastInteract = null;
    this._holdLeft = 0;
    this._waitLeft = 0;
    this._contactFired = false;
    this._startedAt = 0;
  }

  get length() {
    return this.q.length + (this.current ? 1 : 0);
  }

  peek() {
    return this.current || this.q[0] || null;
  }

  clear() {
    this.q.length = 0;
    this.current = null;
    this._holdLeft = 0;
    this._waitLeft = 0;
    this._contactFired = false;
  }

  /** Remove selected work without discarding an ongoing spoken reply. */
  cancelWhere(predicate) {
    const removed = [];
    if (this.current && predicate(this.current)) {
      removed.push(this.current);
      this._finish();
    }
    this.q = this.q.filter(item => {
      if (!predicate(item)) return true;
      removed.push(item);
      return false;
    });
    return removed;
  }

  /**
   * Enqueue one op or an array. Caps soft intents so spam cannot pile up.
   * @param {object|object[]} ops
   * @param {{ max?: number }} opts
   */
  enqueue(ops, opts = {}) {
    const max = opts.max != null ? opts.max : 8;
    const list = Array.isArray(ops) ? ops : [ops];
    for (const raw of list) {
      if (!raw || !raw.op) continue;
      const item = { id: raw.id || nextId(), ...(this.origin() || {}), ...raw };
      this.q.push(item);
    }
    while (this.q.length > max) this.q.shift();
  }

  /**
   * Convenience: build a social contact chain.
   * @param {"fist_bump"|"high_five"|"wave"|"bow"} kind
   */
  enqueueInteract(kind) {
    const pose = INTERACT_POSES[kind] || INTERACT_POSES.fist_bump;
    this.enqueue([
      { op: "interact", kind, pose, hold: kind === "fist_bump" || kind === "high_five" ? 0.85 : 1.1 },
      { op: "wait", sec: 0.15 },
      { op: "clearPose" },
    ]);
  }

  /**
   * Advance the queue one frame.
   * @param {number} dt
   * @param {object} api
   *   setPose(id|null), say(text), goTo(x,z),
   *   isPoseSettled():boolean, isSpeaking():boolean, locoIdle():boolean,
   *   springImpulse(amount), onInteractContact(kind), lookAtViewer()
   */
  update(dt, api) {
    if (!this.current) {
      if (!this.q.length) return;
      this._start(this.q.shift(), api);
    }
    if (!this.current) return;

    const cur = this.current;
    const op = cur.op;

    if (op === "wait") {
      this._waitLeft -= dt;
      if (this._waitLeft <= 0) this._finish();
      return;
    }

    if (op === "say") {
      // Grace: plan may not mark isSpeaking until the first face tick.
      const minHold = 0.12;
      const age = (performance.now() - this._startedAt) / 1000;
      if (age < minHold) return;
      if (!api.isSpeaking || !api.isSpeaking()) this._finish();
      return;
    }

    if (op === "goTo") {
      if (api.locoIdle && api.locoIdle()) this._finish();
      // Safety: abandon after 12 s
      if (performance.now() - this._startedAt > 12000) this._finish();
      return;
    }

    if (op === "pose" || op === "interact" || op === "clearPose") {
      if (op === "clearPose") {
        this._finish();
        return;
      }
      const settled = !api.isPoseSettled || api.isPoseSettled();
      if (settled && !this._contactFired && op === "interact") {
        this._contactFired = true;
        if (api.springImpulse) api.springImpulse(0.14);
        if (api.onInteractContact) api.onInteractContact(cur.kind || cur.pose || "interact");
        this.lastInteract = { kind: cur.kind || cur.pose, at: performance.now() };
      }
      if (settled) {
        this._holdLeft -= dt;
        if (this._holdLeft <= 0) this._finish();
      }
      // Safety timeout
      if (performance.now() - this._startedAt > 8000) this._finish();
      return;
    }

    if (op === "face") {
      /* Slew her facing toward the thing, at a bodily rate. The loco owns
       * yaw; writing it in small steps keeps the idle pose carrying her round
       * rather than teleporting her heading. */
      const yawT = api.faceYawTarget ? api.faceYawTarget(cur.name || "me") : null;
      if (yawT != null && api.loco) {
        let dyaw = yawT - api.loco.yaw;
        while (dyaw > Math.PI) dyaw -= 2 * Math.PI;
        while (dyaw < -Math.PI) dyaw += 2 * Math.PI;
        const stepMax = 1.6 * dt;
        api.loco.yaw += Math.max(-stepMax, Math.min(stepMax, dyaw));
        if (Math.abs(dyaw) < 0.06) { this._finish(); return; }
      }
      this._holdLeft -= dt;
      if (this._holdLeft <= 0) this._finish();
      if (performance.now() - this._startedAt > 12000) this._finish();
      return;
    }
    if (op === "step" || op === "reach" || op === "look" || op === "reachObject"
        || op === "lean" || op === "attend" || op === "approach" || op === "take"
        || op === "sit" || op === "lie" || op === "sleep" || op === "switch" || op === "read"
        || op === "open" || op === "close" || op === "use" || op === "pick" || op === "write") {
      /* Motor ops live for their hold. The step NEEDS this: while it is
       * `current` the driver's stationary-pose parking stands down, so
       * finishing it on the first tick re-parked her before one stride --
       * a commanded 0.35 m step measured 0.000 m. Reach and look ride the
       * same clock so a queued sequence paces like a body, not a script. */
      this._holdLeft -= dt;
      if (this._holdLeft <= 0) this._finish();
      if (performance.now() - this._startedAt > 12000) this._finish();
      return;
    }

    // Unknown op — drop
    this._finish();
  }

  _start(item, api) {
    this.current = item;
    if (this.onStart) this.onStart(item);
    this._startedAt = performance.now();
    this._contactFired = false;
    this._holdLeft = item.hold != null ? item.hold : 0.6;
    this._waitLeft = item.sec != null ? item.sec : 0.3;

    const op = item.op;
    if (op === "pose") {
      if (api.setPose) api.setPose(Object.hasOwn(item, 'pose') ? item.pose : (item.id || null));
      if (api.lookAtViewer) api.lookAtViewer(1.4);
      return;
    }
    if (op === "interact") {
      const pose = item.pose || INTERACT_POSES[item.kind] || "fistBump";
      if (api.setPose) api.setPose(pose);
      if (api.lookAtViewer) api.lookAtViewer(2.0);
      return;
    }
    if (op === "say") {
      const text = item.text || "";
      // Mouth only when lipsync is true or omitted (true). Explicit false = no mouth.
      const doMouth = item.lipsync !== false;
      this.lastSpeech = text;
      if (doMouth && api.say) api.say(text);
      if (doMouth && api.setPose) api.setPose("speak");
      if (api.lookAtViewer) api.lookAtViewer(doMouth ? 2.5 : 1.2);
      // Non-mouth say finishes immediately (no isSpeaking wait).
      if (!doMouth) {
        this.current = null;
      }
      return;
    }
    if (op === "goTo") {
      if (api.goTo) api.goTo(item.x || 0, item.z || 0);
      return;
    }
    if (op === "step") {
      /* One deliberate step, resolved against her live position and facing --
       * the server cannot know either, so it sends a direction and the body
       * answers it here. dx/dz are in HER frame: +z ahead, +x her right.
       *
       * With x/z given instead, the step is ABSOLUTE: walk to that point and
       * STAY. This is the piece a raw goTo cannot give her -- goTo sets a
       * target but nothing authorises the motion, so a held pose parks it,
       * and the walk pose that unparks it wanders on arrival. Measured live:
       * "walk to the plinth" ended in the near-left corner. The step op is
       * already the motion-authorising item; an absolute target under the
       * same authority walks there and stops, wander never invited. */
      const loco = api.loco;
      if (loco && api.goTo && (item.x != null || item.z != null)) {
        api.goTo(item.x != null ? item.x : loco.pos.x,
                 item.z != null ? item.z : loco.pos.z);
        return;
      }
      if (loco && api.goTo) {
        const d = item.d || 0.35;
        const yaw = loco.yaw || 0;
        const fx = Math.sin(yaw), fz = Math.cos(yaw);
        const rx = fz, rz = -fx;
        api.goTo(loco.pos.x + (item.dz || 0) * d * fx + (item.dx || 0) * d * rx,
                 loco.pos.z + (item.dz || 0) * d * fz + (item.dx || 0) * d * rz);
      }
      return;
    }
    if (op === "look") {
      if (item.me && api.lookAtViewer) api.lookAtViewer(2.5);
      return;
    }
    if (op === "reachObject") {
      if (api.reachObject) api.reachObject(item.name || "ball", item.hold || 3.0);
    }
    /* MY OWN VERBS, naming something I can see. The id is all that travels;
     * where that thing IS gets looked up by my body at the moment it acts,
     * because the server does not know and must not guess. */
    if (op === "attend" || op === "approach" || op === "take"
        || op === "sit" || op === "lie" || op === "sleep" || op === "switch" || op === "read"
        || op === "open" || op === "close" || op === "use" || op === "pick" || op === "write") {
      const fn = api[op];
      /* Delivery `id` is viN. The thing I named is `target` (or leftover
       * `id` when the server did not stamp a delivery id). */
      const thing = item.target || item.name || item.id;
      if (!fn) {
        console.warn("[queue] api." + op + " is missing; " + String(thing)
          + " was not " + op);
        this._finish();
        return;
      }
      // Rejected actions have no hold to perform. Free the queue immediately.
      if (fn(thing, item.hold, item) === false) this._finish();
      return;
    }
    if (op === "lean") {
      if (api.motor && api.motor.lean) {
        api.motor.lean(item.pitch || 0, item.roll || 0, item.hold || 2.5);
      }
      return;
    }
    if (op === "face") {
      /* Nothing to fire here: the tick below slews yaw toward the named
       * target every frame, reading item.name directly. (The first cut
       * stashed the name on `cur` -- a variable _start does not have -- and
       * the ReferenceError died in the frame's catch while the op sat
       * looking healthy and timing out. Write to what exists.) */
      return;
    }
    if (op === "reach") {
      /* Fire-and-hold like a pose: the hold keeps the queue on this item for
       * the reach's duration; the driver grades and reports by itself. */
      if (api.motor && api.motor.reach) {
        api.motor.reach(item.side || "right", item.x || 0, item.y || 0,
                        item.z || 0, item.hold || 2.5);
      }
      return;
    }
    if (op === "wait") {
      return;
    }
    if (op === "clearPose") {
      if (api.setPose) api.setPose(null);
      return;
    }
  }

  _finish() {
    this.current = null;
    this._holdLeft = 0;
    this._waitLeft = 0;
    this._contactFired = false;
  }

  debug() {
    return {
      len: this.length,
      current: this.current ? { op: this.current.op, id: this.current.id, kind: this.current.kind || this.current.pose || this.current.id } : null,
      queued: this.q.slice(0, 5).map((o) => o.op + (o.id || o.kind || o.pose ? ":" + (o.id || o.kind || o.pose) : "")),
      lastSpeech: this.lastSpeech ? String(this.lastSpeech).slice(0, 48) : null,
      lastInteract: this.lastInteract,
    };
  }
}

export { INTERACT_POSES };
