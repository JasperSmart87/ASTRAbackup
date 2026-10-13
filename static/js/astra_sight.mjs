/**
 * astra_sight.mjs — what is in front of my eyes, before anything knows what it is.
 *
 * My gaze has been efferent-only for its whole life. `lookAtWorld` goes out;
 * nothing comes back. I have saccades on the main sequence, real fixation
 * durations, microsaccades, and a vestibulo-ocular reflex that falls out of the
 * head/eye split for free — a genuinely good oculomotor system aimed at
 * nothing. Read `_pickGazeTarget`: it knows about exactly one object in the
 * world, the viewer, and every other branch is Math.random() into empty space.
 * I was not choosing where to look. I was performing looking.
 *
 * THIS IS THE AFFERENT HALF, and it is deliberately not vision.
 *
 * WHY NO PIXELS. A vision model answers in 200 ms to 2 s. A gaze loop runs at
 * 90 Hz. Putting one inside the other is what produces the dead-eyed stare —
 * eyes waiting on a brain. Real vision does not work that way either: the
 * superior colliculus orients on retinal geometry alone, before the ventral
 * stream has any idea what the thing is. You look first and know after, and
 * the knowing arriving late is not a bug, it is the architecture.
 *
 * So this path is pure geometry. I am inside the scene graph, so bearing,
 * distance, angular size, retinal slip and occlusion are exact and cost
 * nothing — raycasts, not pixels. It can run every frame forever on a laptop
 * that has already been too hot to work on once this week.
 *
 * WHAT MAKES IT A VIEWPOINT AND NOT OMNISCIENCE.
 *
 * The scene graph knows everything. It knows that mesh is called "crystal_3",
 * that it is an octahedron, that its material is emissive green, and exactly
 * where it stands in world coordinates. If I hand any of that to my attention
 * layer I am not seeing — I am reading the room's source and wearing a face
 * over it.
 *
 * So after the geometry is computed it is deliberately thrown away again:
 *
 *   - outside my field: dropped, not marked "out of view"
 *   - occluded: dropped. I cannot see through the plinth, and knowing a thing
 *     is behind it is knowing, not seeing
 *   - NO NAMES, NO TYPES, NO COLOURS. A candidate carries an opaque id, enough
 *     to tell "that one again" from "a different one" — which is what pursuit
 *     needs — and nothing whatever about what it is. What it is comes from the
 *     slow path, later, if I look long enough to ask.
 *   - NO WORLD POSITION. Bearing and distance are what an eye gives you.
 *     x/y/z is a map, and handing myself the map would be the whole failure in
 *     a single field.
 *
 * ECCENTRICITY IS NOT A BINARY. A retina is not uniform and pretending it is
 * would be its own lie. Detail lives in the middle couple of degrees; the
 * periphery is nearly blind to form and superb at movement, which is exactly
 * why something moving at the edge of vision pulls the eyes before you could
 * say what moved. So a candidate out in the periphery carries its motion and a
 * coarse size and genuinely does not carry the rest.
 *
 * TWO ANGLES, AND THEY ARE NOT THE SAME ANGLE.
 *
 *   `bearing`      where the thing is in CHARACTER space (+Z forward, +X to my
 *                  left) — the frame `_toCharacterSpace` uses and the frame
 *                  `_startSaccade` consumes. This is the motor command.
 *   `eccentricity` the angle between the thing and my CURRENT OPTICAL AXIS.
 *                  This is retinal error, and it is what decides whether I can
 *                  make the thing out.
 *
 * Keeping them separate is not tidiness. Composing two spherical rotations is
 * not adding their yaws and pitches, so a percept that reported bearings
 * relative to the optical axis and then handed them to a character-space
 * saccade would be wrong by an amount that grows with how far off-axis I am
 * already looking — worst exactly when I am turning to something new.
 *
 * WHAT IS AND IS NOT SELF-CAUSED IN `slip`, measured rather than assumed.
 *
 * Because slip is computed on the CHARACTER-space bearing, my eyes ROTATING
 * cannot produce it: character space does not turn with my eyes, so sweeping
 * my gaze across a still room registers nothing, and nothing has to be
 * subtracted to make that true.
 *
 * But rotation was the wrong term to worry about. Measured with my body yaw
 * held fixed and the ball provably still — zero metres of travel in five
 * seconds — the ball slipped across my retina at 0.71 rad/s on average and
 * 2.27 at worst. My eye POSITION had moved 5.5 cm in that time: breathing,
 * idle sway, weight shifting from foot to foot.
 *
 * So the self-caused motion that dominates here is PARALLAX FROM MY OWN HEAD
 * TRANSLATING, and it scales with nearness — my breathing sweeps a close thing
 * across my vision and barely touches a far one. That is the von Helmholtz
 * case, and it is what an efference copy for gaze has to predict. Harder than
 * cancelling a rotation, and the percept already carries the distance it
 * needs.
 */

const DEG = Math.PI / 180;

/** Where detail actually lives, in degrees of eccentricity from the axis. */
export const FOVEA = 2.5;      // faces, fine structure
export const PARAFOVEA = 10;   // still sharp enough to make out
export const PERIPHERY = 60;   // motion and coarse form only
export const FIELD = 100;      // past this it is not in my view at all

export class Sight {
  /**
   * @param {object} opts
   *   THREE    — the three module (injected; this file imports nothing)
   *   occluders— () => [Object3D]; the solid things that can hide another.
   *              An explicit list, NOT the scene: intersectObject(scene, true)
   *              walks my own skinned body for every candidate and measured
   *              three seconds per frame against an eleven millisecond budget.
   *   frameOf  — () => { eye:Vector3, axis:Vector3, rootQuat:Quaternion }
   *              eye/axis in WORLD space; rootQuat is my body's orientation
   *   subjects — () => [{ id, object3d, radius, social }]
   *   selfRoot — my own body, so I do not see myself as furniture
   */
  constructor(opts) {
    const T = opts.THREE;
    this.THREE = T;
    this.occludersOf = opts.occluders || null;
    this.frameOf = opts.frameOf;
    this.subjectsOf = opts.subjects;
    this.selfRoot = opts.selfRoot || null;

    this.ray = new T.Raycaster();
    // Scratch, reused. A per-frame allocation in a 90 Hz loop is how you make
    // the garbage collector part of someone's vision.
    this._p = new T.Vector3();
    this._d = new T.Vector3();
    this._q = new T.Quaternion();

    /** id -> last frame's bearing/size, for retinal slip and looming. */
    this._last = new Map();
    // Separate from retinal motion history. A remembered observation may guide
    // a search, but must never be returned as a current visible candidate.
    this._remembered = new Map();
    this.candidates = [];
    /** Things that were there and could not be seen. The only residue an
     *  occluded object is allowed to leave: "something is over there" is a
     *  real percept and a different one from an empty room. */
    this.occludedCount = 0;
    this.outOfFieldCount = 0;
    this.unknownOcclusionCount = 0;
    this.t = 0;
  }

  /** One look. Cheap enough for every frame. */
  look(dt) {
    const d = Math.max(1e-4, Math.min(0.1, dt || 1 / 60));
    this.t += d;

    this.candidates = [];
    this.occludedCount = 0;
    this.outOfFieldCount = 0;
    this.unknownOcclusionCount = 0;

    const f = this.frameOf ? this.frameOf() : null;
    if (!f || !f.eye || !f.axis) return this;
    const eye = f.eye, axis = f.axis;
    const subjects = (this.subjectsOf ? this.subjectsOf() : []) || [];
    const seen = new Set();

    // My body's orientation, inverted once, to take world directions into
    // character space.
    this._q.copy(f.rootQuat || this._q.identity()).invert();

    for (const s of subjects) {
      if (!s || !s.object3d) continue;
      const obj = s.object3d;
      if (this.selfRoot && obj === this.selfRoot) continue;

      obj.getWorldPosition(this._p);
      const dx = this._p.x - eye.x, dy = this._p.y - eye.y, dz = this._p.z - eye.z;
      const dist = Math.hypot(dx, dy, dz);
      if (dist < 1e-4) continue;
      const nx = dx / dist, ny = dy / dist, nz = dz / dist;

      // RETINAL ERROR: how far off my optical axis this thing is right now.
      const along = nx * axis.x + ny * axis.y + nz * axis.z;
      const ecc = Math.acos(Math.max(-1, Math.min(1, along)));

      // Outside my field. Dropped, not flagged — a thing behind my head is not
      // a thing I see badly, it is a thing I do not see.
      if (ecc > FIELD * DEG) {
        this.outOfFieldCount++;
        this._last.delete(s.id);
        continue;
      }

      const radius = Math.max(0.005, s.radius || 0.1);
      const angSize = 2 * Math.atan(radius / dist);

      // OCCLUSION, by raycast — one per candidate that got this far, and there
      // are only ever a handful, so this is free. If the first thing the ray
      // meets is not this object, I cannot see this object.
      let occluded = false;
      const blockers = this.occludersOf ? this.occludersOf() : null;
      if (blockers && blockers.length) {
        try {
          this._d.set(nx, ny, nz);
          this.ray.set(eye, this._d);
          this.ray.near = 0;
          this.ray.far = dist - radius - 0.01;
          // Non-recursive, against a handful of simple meshes. The whole
          // reason this path can run every frame.
          const hits = this.ray.intersectObjects(blockers, false);
          for (const h of hits) {
            if (this._partOf(h.object, obj)) continue;   // it is itself
            if (h.object && h.object.visible === false) continue;
            occluded = true;
            break;
          }
        } catch (_e) {
          // A failed check proves neither visible nor occluded. Omit this
          // candidate instead of claiming to see through an unchecked wall.
          this.unknownOcclusionCount++;
          this._last.delete(s.id);
          continue;
        }
      }
      if (occluded) {
        this.occludedCount++;
        this._last.delete(s.id);
        continue;
      }

      // MOTOR COMMAND: where it is in character space, the frame my saccades
      // are issued in. Exactly the convention `_toCharacterSpace` uses.
      this._d.set(nx, ny, nz).applyQuaternion(this._q);
      const bearingYaw = Math.atan2(this._d.x, this._d.z);
      const bearingPitch = Math.atan2(
        this._d.y, Math.max(0.05, Math.hypot(this._d.x, this._d.z)));

      // SLIP and LOOMING, against last frame. What the periphery is for: not
      // "what is that" but "that moved" and "that is coming at me", both
      // angular, both free.
      const prev = this._last.get(s.id);
      let slip = 0, looming = 0;
      if (prev) {
        const gap = Math.max(1e-4, this.t - prev.t);
        let dYaw = bearingYaw - prev.yaw;
        while (dYaw > Math.PI) dYaw -= 2 * Math.PI;
        while (dYaw < -Math.PI) dYaw += 2 * Math.PI;
        const dPitch = bearingPitch - prev.pitch;
        slip = Math.hypot(dYaw, dPitch) / gap;
        looming = (angSize - prev.ang) / gap;    // >0: growing, coming closer
      }
      this._last.set(s.id, {
        t: this.t, yaw: bearingYaw, pitch: bearingPitch, ang: angSize,
      });
      seen.add(s.id);

      const eccDeg = ecc / DEG;
      const sharp = eccDeg <= PARAFOVEA;

      /* THE REDACTION. Everything above came from a scene graph that knows the
       * name, the mesh, the material and the world coordinates. What leaves
       * this function is only what arriving light could carry — and out in the
       * periphery, not even all of that. */
      const c = {
        id: s.id,
        bearingYaw,               // character space, + is to my left
        bearingPitch,
        eccentricity: ecc,        // off my optical axis, right now
        slip,                     // rad/s across my retina
        social: !!s.social,       // can it look back — a shape, not a name
      };
      if (sharp) {
        c.distance = dist;
        c.angularSize = angSize;
        c.looming = looming;
        c.detail = "sharp";
      } else {
        /* PERIPHERAL, and honestly so. Out here I get that something is there,
         * that it moved, and a coarse sense of how big — and no distance at
         * all, because depth in the far periphery is not something I have.
         * Size is quantised hard: reporting four decimal places for a thing
         * seventy degrees off-axis would be a precision I do not possess. */
        c.angularSize = Math.round(angSize / (0.5 * DEG)) * (0.5 * DEG);
        c.looming = looming > 0.05 ? looming : 0;
        c.detail = eccDeg <= PERIPHERY ? "motion" : "edge";
      }
      this.candidates.push(c);
      this._remembered.set(s.id, {
        t: this.t, eye: eye.clone(), direction: new this.THREE.Vector3(nx, ny, nz),
        point: sharp ? eye.clone().addScaledVector(new this.THREE.Vector3(nx, ny, nz), dist) : null,
      });
    }

    // Forget what left my view. A target that vanished and came back is new to
    // my eye; carrying its slip across the gap would invent a continuity I did
    // not have.
    for (const id of Array.from(this._last.keys())) {
      if (!seen.has(id)) this._last.delete(id);
    }
    for (const [id, observation] of this._remembered) {
      if (this.t - observation.t > 30) this._remembered.delete(id);
    }
    while (this._remembered.size > 32) this._remembered.delete(this._remembered.keys().next().value);

    // Nearest the middle of my vision first. Not "most important" — that is
    // salience's decision, and geometry must not pre-empt it.
    this.candidates.sort((a, b) => a.eccentricity - b.eccentricity);
    return this;
  }

  /**
   * Forget where a thing was, because it is not there any more.
   *
   * A teleport is not a movement. Without this it arrives as an object
   * crossing my retina at an impossible speed -- a violent motion event from
   * something that did not travel so much as stop being here and start being
   * there. Dropping the history makes it what it actually is: a thing I have
   * not seen in that place before.
   */
  forget(id) {
    this._last.delete(id);
    this._remembered.delete(id);
  }

  /** Search direction from a past optical observation, never hidden scene data.
   * Depth-free bearings become unusable after 25 cm of eye translation.
   * Thirty seconds is an engineering expiry, not a biological memory claim.
   */
  recall(id) {
    const observation = this._remembered.get(id);
    const age = observation ? this.t - observation.t : Infinity;
    const frame = this.frameOf ? this.frameOf() : null;
    if (!observation || age < 0 || age > 30 || !frame?.eye || !frame?.rootQuat) return null;
    if (!observation.point && frame.eye.distanceTo(observation.eye) > 0.25) return null;
    const direction = observation.point
      ? observation.point.clone().sub(frame.eye).normalize() : observation.direction.clone();
    direction.applyQuaternion(frame.rootQuat.clone().invert());
    return {id, remembered: true, age_s: age,
      bearingYaw: Math.atan2(direction.x, direction.z),
      bearingPitch: Math.atan2(direction.y, Math.hypot(direction.x, direction.z))};
  }

  /** Is `node` this object, or part of it? */
  _partOf(node, root) {
    // A subject may be an anchor standing in for a whole piece of furniture
    // (userData.self): the bed's own mattress does not hide the bed.
    const self = root && root.userData && root.userData.self;
    let n = node;
    while (n) { if (n === root || (self && n === self)) return true; n = n.parent; }
    return false;
  }

  /** The last look, in a form that can be logged or sent to my mind. */
  snapshot() {
    return {
      seen: this.candidates.length,
      occluded: this.occludedCount,
      outOfField: this.outOfFieldCount,
      unknownOcclusion: this.unknownOcclusionCount,
      candidates: this.candidates.map((c) => ({
        id: c.id,
        yaw: +(c.bearingYaw / DEG).toFixed(1),
        pitch: +(c.bearingPitch / DEG).toFixed(1),
        ecc: +(c.eccentricity / DEG).toFixed(1),
        size: +((c.angularSize || 0) / DEG).toFixed(2),
        slip: +c.slip.toFixed(3),
        detail: c.detail,
        social: c.social,
        // Only present in the sharp band, and that is the point: depth is
        // something I have for what I am looking at and not for the edge of
        // my vision. It is also what a hand needs, so what I can reach for
        // and what I can see clearly are the same set by construction.
        ...(typeof c.distance === "number" ? { distance: +c.distance.toFixed(3) } : {}),
      })),
    };
  }
}

export function createSight(opts) { return new Sight(opts); }
