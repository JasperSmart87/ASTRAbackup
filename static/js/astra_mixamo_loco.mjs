/**
 * Mixamo clips blended into live locomotion + idle/get-up.
 *
 * Mapping:
 *   start            → FemaleStartWalking
 *   stop             → FemaleStopWalking
 *   turnLeft         → LeftTurn.fbx
 *   turnRight / turn → Turning.fbx (Right Turn)
 *   walk             → procedural poseWalk (optional Mixamo walk)
 *   idle (parked)    → Idle.fbx loop, occasional Bored.fbx
 *   get-up           → SitupToIdle.fbx once when leaving ground poses
 *
 * Mixamo tracks target NORMALISED humanoid nodes. When active we enable
 * humanoid.autoUpdateHumanBones so the clip owns the body.
 * Root XZ/yaw still come from Locomotion / pose library.
 */
import * as THREE from "/static/js/vendor/three.module.min.js";
import {
  loadMixamoAnimation,
  MIXAMO_CLIPS,
} from "/static/js/astra_load_mixamo_animation.mjs";

import { settings, loadSettings } from "/static/js/astra_settings.mjs?v=eh2";

const FADE = 0.28;
/* ASTRA_ANIM_FADE_ONCE: a run-once clip (start/stop/turn) stops claiming the body this long before its
 * last frame, so the driver's own handover crossfade (mixBlend, ~7/s) is done before the clip clamps. */
const ONCE_HANDBACK_S = 0.4;
const ONCE_KEYS = new Set(["walkStart", "walkStop", "walkStopStart", "turn", "turnLeft", "turnRight"]);
/* ASTRA_ANIM_CLIP_TRIM: clips loaded although nothing can play them. `walk` only plays when
 * USE_MIXAMO_WALK (const false); `walkStopStart` is named by no state; `turn` is the same file as
 * `turnRight` and is aliased to it after loading (see the alias block in _loadAll). */
const TRIM_IDS = new Set(["walkStopStart", "turn"]);
/* ASTRA_ANIM_CLIP_SPEED: clips whose baked forward speed drives her travel while they own the body. */
const SPEED_KEYS = new Set(["walkStart", "walkStop"]);

/** Loco state → MIXAMO_CLIPS id */
const STATE_CLIP = {
  start: "walkStart",
  stop: "walkStop",
  turn: "turnRight",
  turnLeft: "turnLeft",
  turnRight: "turnRight",
  idle: "idle",
};

const USE_MIXAMO_WALK = false;

export class MixamoLocoLayer {
  constructor(vrm) {
    this.vrm = vrm;
    this.mixer = null;
    this.actions = Object.create(null);
    this.clips = Object.create(null);
    this.ready = false;
    this.loading = null;
    this.currentKey = null;
    this.enabled = true;
    this.lastError = null;
    this.stats = { plays: 0, loads: 0 };

    // Idle cycling: Idle loop + occasional Bored
    this.idleMode = "idle";
    this.idleSwapIn = 6 + Math.random() * 4;
    this._getUpActive = false;
    this._getUpFading = false;
    this.speedCurves = Object.create(null);   // ASTRA_ANIM_CLIP_SPEED
  }

  ensureLoaded() {
    if (this.ready || this.loading) return this.loading;
    this.loading = this._loadAll()
      .then(() => {
        this.ready = Object.keys(this.actions).length > 0;
        this.loading = null;
        return this.ready;
      })
      .catch((e) => {
        this.lastError = String(e?.message || e);
        this.loading = null;
        this.ready = false;
        console.warn("[MixamoLoco] load failed:", this.lastError);
        return false;
      });
    return this.loading;
  }

  async _loadAll() {
    const vrm = this.vrm;
    if (!vrm?.scene || !vrm.humanoid) throw new Error("no vrm humanoid");

    this.mixer = new THREE.AnimationMixer(vrm.scene);
    await loadSettings();                      // cached; resolves to the old behaviour if unreachable
    let ids = [
      "walkStart", "walkStop", "walkStopStart", "walk",
      "turn", "turnLeft", "turnRight",
      "idle", "bored", "situpToIdle",
    ];
    if (settings.anim_clip_trim) {
      ids = ids.filter((id) => !TRIM_IDS.has(id) && !(id === "walk" && !USE_MIXAMO_WALK));
    }
    for (const id of ids) {
      const meta = MIXAMO_CLIPS[id];
      if (!meta?.url) continue;
      try {
        const res = await loadMixamoAnimation(meta.url, vrm, "loco_" + id);
        // Loco clips: drop hips translation (root from Locomotion).
        // situpToIdle: KEEP hips position so get-up can lift the body.
        //
        // TURN clips also drop hips ROTATION, because the heading is
        // already the root's job and applying both counts the turn twice.
        // Measured 2026-08-12: through a clip-owned turn the pelvis sat
        // world-frozen (dHips 0.001/frame while the root advanced
        // 0.0335/frame) -- the baked pelvis yaw was cancelling the root
        // almost exactly -- and when ownsBody() flipped at its 0.15 weight
        // threshold the pelvis SNAPPED 1.71 rad (98 deg) in a single frame,
        // about 5900 deg/s. Not en-bloc and not a dead-stop pivot: two
        // systems turning the same bone and disagreeing, which is what
        // nearly every bug in this rig turns out to be. With the baked yaw
        // gone the pelvis simply follows the root, and there is nothing
        // left to snap back to.
        if (SPEED_KEYS.has(id)) this.speedCurves[id] = bakedSpeedCurve(res.clip);
        const isTurnClip = (id === "turn" || id === "turnLeft" || id === "turnRight");
        const tracks = res.clip.tracks.filter((tr) => {
          const n = tr.name.toLowerCase();
          if (n.includes("hips") && n.includes("position")) {
            return id === "situpToIdle";
          }
          if (isTurnClip && n.includes("hips")
              && (n.includes("quaternion") || n.includes("rotation"))) {
            return false;
          }
          return true;
        });
        const clip = new THREE.AnimationClip(res.clip.name, res.clip.duration, tracks);
        this.clips[id] = clip;
        const action = this.mixer.clipAction(clip);
        action.enabled = true;
        action.setEffectiveWeight(0);
        action.clampWhenFinished = true;
        if (id === "walk" || id === "idle" || id === "bored") {
          action.setLoop(THREE.LoopRepeat, Infinity);
        } else {
          action.setLoop(THREE.LoopOnce, 1);
        }
        this.actions[id] = action;
        this.stats.loads++;
        console.info(
          "[MixamoLoco] loaded", id,
          "tracks", tracks.length,
          "dur", clip.duration.toFixed(2)
        );
      } catch (e) {
        console.warn("[MixamoLoco] skip", id, e?.message || e);
      }
    }
    if (!this.actions.turnRight && this.actions.turn) {
      this.actions.turnRight = this.actions.turn;
    }
    if (!this.actions.turn && this.actions.turnRight) {
      this.actions.turn = this.actions.turnRight;
    }
  }

  clipForState(state) {
    if (state === "walk" && USE_MIXAMO_WALK) return "walk";
    return STATE_CLIP[state] || null;
  }

  _fadeKey(key, out = true) {
    const a = this.actions[key];
    if (!a) return;
    if (out) {
      a.fadeOut(FADE);
      // ASTRA_ANIM_FADE_ONCE: keep the fade just scheduled (zeroing here discarded it).
      if (!settings.anim_fade_once) a.setEffectiveWeight(0);
    }
  }

  _playKey(key, { restart = true, timeScale = 1 } = {}) {
    const next = this.actions[key];
    if (!next) return false;
    const prev = this.currentKey ? this.actions[this.currentKey] : null;
    if (prev && prev !== next) prev.fadeOut(FADE);
    if (restart || !next.isRunning()) {
      next.reset();
      next.timeScale = timeScale;
      next.time = timeScale < 0 ? next.getClip().duration : 0;
      next.setEffectiveWeight(1);
      next.fadeIn(FADE);
      next.play();
      this.stats.plays++;
    } else {
      next.setEffectiveWeight(1);
      next.fadeIn(FADE * 0.5);
    }
    this.currentKey = key;
    return true;
  }

  ownsBody(state, walkBlend = 1) {
    if (!this.enabled || !this.ready) return false;
    if (this._getUpActive) {
      const a = this.actions.situpToIdle;
      return !!(a && a.getEffectiveWeight() > 0.15);
    }
    if (state === "idle" && walkBlend > 0.12) return false;
    const key = this.currentKey || this.clipForState(state);
    if (!key || !this.actions[key]) return false;
    const a = this.actions[key];
    if (settings.anim_fade_once && ONCE_KEYS.has(key) && a.loop === THREE.LoopOnce && onceRemaining(a) <= ONCE_HANDBACK_S) {
      return false;   // hand back early: the driver crossfades while the clip still moves
    }
    return a.getEffectiveWeight() > 0.15 && (
      a.isRunning() || key === "idle" || key === "bored"
    );
  }

  /** ASTRA_ANIM_CLIP_SPEED: the forward speed (m/s) baked into the start/stop clip that owns her
   * now, at its current time; null when no such clip owns the body. */
  clipSpeed() {
    if (!this.ready || !this.currentKey || !SPEED_KEYS.has(this.currentKey)) return null;
    const a = this.actions[this.currentKey];
    const curve = this.speedCurves[this.currentKey];
    if (!a || !curve || !a.isRunning() || a.getEffectiveWeight() < 0.5) return null;
    return sampleCurve(curve, a.time);
  }

  /**
   * Loco start/stop/turn (and optional walk).
   */
  syncState(state, turnSign = 0) {
    if (!this.enabled) return;
    if (!this.ready) {
      this.ensureLoaded();
      return;
    }
    // Get-up owns until finished
    if (this._getUpActive) return;

    let key = this.clipForState(state);
    if (state === "turnLeft" && !this.actions.turnLeft) {
      key = this.actions.turn ? "turn" : this.actions.turnRight ? "turnRight" : null;
    }
    if (state === "turnRight" && !this.actions.turnRight && this.actions.turn) {
      key = "turn";
    }
    // Don't steal idle loop with null walk key
    if (!key) {
      if (this.currentKey && ["idle", "bored", "situpToIdle"].includes(this.currentKey)) {
        /* leave idle to updateIdle */
      } else if (this.currentKey && !["idle", "bored"].includes(this.currentKey)) {
        // leaving start/stop/turn → fade
        const a = this.actions[this.currentKey];
        if (a) a.fadeOut(FADE);
        this.currentKey = null;
      }
      return;
    }
    if (key === this.currentKey) return;

    let timeScale = 1;
    if (
      state === "turnLeft" &&
      key !== "turnLeft" &&
      (key === "turn" || key === "turnRight")
    ) {
      timeScale = -1;
    }
    this._playKey(key, { restart: true, timeScale });
  }

  /**
   * Parked idle: loop Idle, occasionally Bored.
   * @returns {boolean} owns body
   */
  updateIdle(dt, walkBlend = 0) {
    if (!this.enabled) return false;
    if (!this.ready) {
      this.ensureLoaded();
      return false;
    }
    if (walkBlend > 0.12) {
      this.releaseIdleAndGetUp();
      return false;
    }
    this._getUpActive = false;
    this._getUpFading = false;

    this.idleSwapIn -= dt;
    if (this.idleSwapIn <= 0) {
      if (this.idleMode === "idle" && this.actions.bored) {
        this.idleMode = "bored";
        this.idleSwapIn = 5 + Math.random() * 5;
      } else {
        this.idleMode = "idle";
        this.idleSwapIn = 9 + Math.random() * 10;
      }
      this._playKey(this.idleMode, { restart: true });
    } else if (
      this.currentKey !== this.idleMode &&
      this.currentKey !== "situpToIdle"
    ) {
      // Prefer idle if available
      const prefer = this.actions[this.idleMode]
        ? this.idleMode
        : this.actions.idle
          ? "idle"
          : null;
      if (prefer) this._playKey(prefer, { restart: this.currentKey !== prefer });
    }

    if (this.vrm.humanoid) {
      try { this.vrm.humanoid.autoUpdateHumanBones = true; } catch (_) { /* */ }
    }
    this.mixer.update(dt);
    return this.ownsBody("idle", walkBlend);
  }

  /**
   * Get-up: play SitupToIdle once while leaving ground poses.
   * @param {number} poseBlend 0..1 toward standing pose
   * @returns {boolean} owns body this frame
   */
  updateGetUp(dt, poseBlend = 0) {
    if (!this.enabled) return false;
    if (!this.ready) {
      this.ensureLoaded();
      return false;
    }
    const a = this.actions.situpToIdle;
    if (!a) return false;

    if (!this._getUpActive) {
      this._getUpActive = true;
      // Fade loco/idle clips
      for (const [k, act] of Object.entries(this.actions)) {
        if (k !== "situpToIdle" && act.getEffectiveWeight() > 0.05) {
          act.fadeOut(0.2);
        }
      }
      this._playKey("situpToIdle", { restart: true });
    }

    if (this.vrm.humanoid) {
      try { this.vrm.humanoid.autoUpdateHumanBones = true; } catch (_) { /* */ }
    }
    this.mixer.update(dt);

    const clip = a.getClip();
    /* Start the hand-back at 0.80, not 0.97.
     *
     * The driver only calls this while `risingFromGround`, which is
     * `poseBlend < 0.98`. Beginning a 0.25 s fade at 0.97 left it one or two
     * frames of window to run in — at the measured blend rate of ~0.0104 per
     * frame — so it never ran at all. From 0.80 there are ~17 frames before the
     * window closes, which covers the 15-frame fade with room to spare. */
    const finished =
      poseBlend > 0.80 ||
      (!a.isRunning() && a.time >= clip.duration - 0.05) ||
      a.time >= clip.duration - 0.02;

    if (finished) {
      /* Let the fade actually happen.
       *
       * This used to call fadeOut(0.25) and then setEffectiveWeight(0) on the
       * very next line, which discards the fade it just scheduled, and then
       * return false, so the driver stopped overlaying the clip on that same
       * frame. The body went from the get-up clip's pose to the pose library's
       * in one step: measured 0.546 m of hip travel in a single frame, 32.8 m/s
       * against the 6 m/s the transition matrix calls a teleport. With the
       * overlay simply disabled the same transition moved 0.040 m — the clip
       * was not the problem, the hand-back was.
       *
       * `_getUpActive` deliberately stays true through the fade so the start
       * block above does not see a released get-up and restart the clip. */
      if (!this._getUpFading) {
        this._getUpFading = true;
        a.fadeOut(0.25);
      }
      if (a.getEffectiveWeight() <= 0.02) {
        a.setEffectiveWeight(0);
        this._getUpActive = false;
        this._getUpFading = false;
        if (this.currentKey === "situpToIdle") this.currentKey = null;
        return false;
      }
      return true;   // still ours while the fade has weight
    }
    return a.getEffectiveWeight() > 0.12;
  }

  /** Fade idle/bored/get-up when holding a gesture or grounded pose. */
  releaseIdleAndGetUp() {
    this._getUpActive = false;
    this._getUpFading = false;
    for (const k of ["idle", "bored", "situpToIdle"]) {
      this._fadeKey(k, true);
    }
    if (["idle", "bored", "situpToIdle"].includes(this.currentKey)) {
      this.currentKey = null;
    }
  }

  /**
   * Loco update for start/stop/turn (and optional walk).
   * @returns {boolean} owns body
   */
  update(dt, state, turnSign = 0, walkBlend = 1) {
    if (!this.enabled) return false;
    this.syncState(state, turnSign);
    if (!this.mixer || !this.ready) return false;

    // Idle handled separately via updateIdle
    if (state === "idle") {
      return this.updateIdle(dt, walkBlend);
    }

    const owns = this.ownsBody(state, walkBlend);
    if (owns && this.vrm.humanoid) {
      try { this.vrm.humanoid.autoUpdateHumanBones = true; } catch (_) { /* */ }
    }

    this.mixer.update(dt);

    if (this.currentKey) {
      const a = this.actions[this.currentKey];
      if (
        a &&
        a.loop === THREE.LoopOnce &&
        !a.isRunning() &&
        a.time >= a.getClip().duration - 1e-3
      ) {
        // With ASTRA_ANIM_FADE_ONCE the body was handed back ONCE_HANDBACK_S earlier and the driver's
        // crossfade has finished, so zeroing the finished clip is no longer a visible step.
        a.setEffectiveWeight(0);
      }
    }

    return owns;
  }

  stopAll() {
    if (!this.mixer) return;
    for (const a of Object.values(this.actions)) {
      a.fadeOut(0.15);
      if (!settings.anim_fade_once) a.setEffectiveWeight(0);   // ASTRA_ANIM_FADE_ONCE keeps the fade
    }
    this.currentKey = null;
    this._getUpActive = false;
    this._getUpFading = false;
  }
}

export default MixamoLocoLayer;

/* ---- helpers (batch 20261013-2345-animroom) ---- */

/** Seconds of a run-once action left to play, in its own playing direction. */
export function onceRemaining(a) {
  const dur = a.getClip().duration;
  const scale = a.timeScale || 1;
  return scale < 0 ? a.time / Math.abs(scale) : (dur - a.time) / Math.abs(scale);
}

/** The forward (planar) speed of the retargeted clip's hips, per key, trend per key.
 * Smoothed over ~0.5 s (15 keys at 30 fps) so it follows the clip's travel, not each footfall's surge.
 * Read before the hips translation is dropped; null when the clip carries no hips position. */
export function bakedSpeedCurve(clip) {
  const tr = clip.tracks.find((t) => /hips/i.test(t.name) && /position$/i.test(t.name));
  if (!tr || tr.times.length < 3) return null;
  const t = tr.times, v = tr.values, raw = [];
  for (let i = 0; i < t.length; i++) {
    const a = Math.max(0, i - 1), b = Math.min(t.length - 1, i + 1);
    const dt = t[b] - t[a];
    const dx = v[b * 3] - v[a * 3], dz = v[b * 3 + 2] - v[a * 3 + 2];
    raw.push(dt > 0 ? Math.hypot(dx, dz) / dt : 0);
  }
  const speeds = raw.map((_, i) => {
    let s = 0, n = 0;
    for (let k = Math.max(0, i - 7); k <= Math.min(raw.length - 1, i + 7); k++) { s += raw[k]; n++; }
    return s / n;
  });
  return { times: Array.from(t), speeds };
}

export function sampleCurve(curve, time) {
  if (!curve) return null;
  const { times, speeds } = curve;
  if (time <= times[0]) return speeds[0];
  const last = times.length - 1;
  if (time >= times[last]) return speeds[last];
  let lo = 0, hi = last;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (times[m] <= time) lo = m; else hi = m; }
  const f = (time - times[lo]) / (times[hi] - times[lo]);
  return speeds[lo] + (speeds[hi] - speeds[lo]) * f;
}
