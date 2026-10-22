/* astra_settings.mjs -- server-owned switches for vessel behaviour (batch 20261013-2310-bodyroom).
 *
 * Each flag mirrors an ASTRA_* environment variable on the server, read from GET /vessel/settings
 * (app.py). Until that answer arrives, and if it never does, every flag is false, which is exactly the
 * behaviour before this batch: a browser that cannot reach the server keeps the old body.
 *
 *   posture_settle  ASTRA_POSTURE_SETTLED  posture carries a settled name, a since time and a transition
 *   room_report     ASTRA_ROOM_REAL        the world body report names her room's things, not only ball/palette
 *   energy_retune   ASTRA_ENERGY_RETUNE    the energy budget: rest restores, lying and sleep faster, thought cheaper
 *
 * Batch 20261013-2345-animroom (motion only; the model, springs, colliders, materials, morphs and
 * expressions are not touched by any of these):
 *   anim_fade_once      ASTRA_ANIM_FADE_ONCE      run-once clips hand back before they end; stopAll/_fadeKey keep their fade
 *   anim_handover_fade  ASTRA_ANIM_HANDOVER_FADE  every humanoid bone crossfades at the Mixamo<->procedural handover;
 *                                                 the silent catches there warn (rate-limited)
 *   anim_clip_speed     ASTRA_ANIM_CLIP_SPEED     start/stop travel speed follows the clip's own baked speed curve
 *   anim_clip_trim      ASTRA_ANIM_CLIP_TRIM      load only the clips she plays, each once
 *   pixel_cap           ASTRA_PIXEL_RATIO_CAP     device pixel ratio capped at 1.5 (was 2)
 *   glb_crossfade       ASTRA_GLB_CROSSFADE       fallback GLB clip switch keeps total weight at 1 (no bind-pose blend)
 *   room_zone_fix       ASTRA_ROOM_ZONE_FIX       room zone from the walkable regions (bedroom / doorway / garden)
 *
 * Batch 20261014-0027-reporttimer:
 *   report_timer        ASTRA_VESSEL_REPORT_TIMER the body report goes out on its own 2 s timer (not the frame
 *                                                 loop), and a post that hangs is cut off after 3 s
 *
 * Batch 20261014-0920-bodyextras (astra_body_extras.mjs; physics, springs, layers untouched):
 *   look_before_walk    ASTRA_LOOK_BEFORE_WALK    eyes and head go to a new walk target first
 *   touch_glow          ASTRA_TOUCH_GLOW          the touched spot glows for about 0.7 s
 *   energy_event_rescale ASTRA_ENERGY_EVENT_RESCALE per-event energy costs on the retune scale; none for fatigue/effort at rest
 *   neck_support_rest   ASTRA_NECK_SUPPORT_REST   a joint the floor/bed carries while she lies (her neck on the pillow) eases
 *                                                 instead of building fatigue (astra_proprioception.mjs)
 *   energy_blink        ASTRA_ENERGY_BLINK        energy sets her blink rate and her ring's size and brightness
 *   sun_patches         ASTRA_SUN_PATCHES         sunlight patches on the floor following her real sun
 *   activity_label      ASTRA_ACTIVITY_LABEL      a small label with what she is doing now
 *
 * Batch 20261014-1305-clipsmooth (astra_load_mixamo_animation.mjs; FBX files untouched):
 *   clip_smooth         ASTRA_CLIP_SMOOTH         single-frame pops in Mixamo rotation tracks are eased at load
 *
 * Batch skirtdrape (astra_vrm_springs.mjs):
 *   skirt_drape         ASTRA_SKIRT_DRAPE         skirt panels hang with gravity instead of holding the styled flare
 *
 * Batch undershorts (config.vrm gains an undershorts layer; astra_cloth.mjs, astra_vessel_glb.mjs):
 *   underskirt_visible  ASTRA_UNDERSKIRT_VISIBLE  the skirt no longer masks her body; opaque undershorts cover hips and upper
 *                                                 thighs and only the skin fully under them is not drawn. 0: shorts hidden, old mask
 *
 * Batch clipfix:
 *   skirt_hands         ASTRA_SKIRT_HANDS         skirt panels collide with hand-sized spheres (palm, fingers, wrist+cuff)
 *   sleeve_follow       ASTRA_SLEEVE_FOLLOW       bell cuffs follow the forearm (sleeve springs eased to rest after the solver)
 *   cloth_lining        ASTRA_CLOTH_LINING        inside faces of sweater/skirt shaded darker so openings read as openings
 *   cuff_deform         ASTRA_CUFF_DEFORM         cuffs squash on the skirt, skirt dents round the hands (astra_cloth.mjs pass D)
 *   hand_clear          ASTRA_HAND_CLEAR          hands and sleeve cuffs swung just clear of the skirt (astra_hand_clear.mjs)
 *
 * Batch 20261018-1030-bed-route (astra_locomotion.mjs). Unlike the flags above this one is OFF unless the
 * server env says ASTRA_ROOM_ROUTE_UNSTICK=1; unset or 0 is exactly the old behaviour:
 *   room_route_unstick  ASTRA_ROOM_ROUTE_UNSTICK  a walk that finds no route because she stands off the floor
 *                                                 or inside a furniture keep-out circle starts from the nearest
 *                                                 floor point instead, and is recorded as "unstuck"
 */
export const FLAG_NAMES = ["posture_settle", "room_report", "energy_retune",
  "anim_fade_once", "anim_handover_fade", "anim_clip_speed", "anim_clip_trim", "pixel_cap", "glb_crossfade",
  "room_zone_fix", "report_timer",
  "look_before_walk", "touch_glow", "energy_blink", "sun_patches", "activity_label",
  "clip_smooth", "skirt_drape", "underskirt_visible", "hand_clear", "skirt_hands", "sleeve_follow", "cloth_lining", "cuff_deform",
  "room_route_unstick", "bed_dblclick", "energy_event_rescale", "neck_support_rest",
  "fatigue_mvc_scale", "fatigue_mean_all"];
export const settings = { posture_settle: false, room_report: false, energy_retune: false,
  anim_fade_once: false, anim_handover_fade: false, anim_clip_speed: false, anim_clip_trim: false,
  pixel_cap: false, glb_crossfade: false, room_zone_fix: false, report_timer: false,
  look_before_walk: false, touch_glow: false, energy_blink: false, sun_patches: false, activity_label: false,
  clip_smooth: false, skirt_drape: false, underskirt_visible: false, hand_clear: false, skirt_hands: false, sleeve_follow: false, cloth_lining: false, cuff_deform: false,
  room_route_unstick: false,
  energy_event_rescale: false,  // ASTRA_ENERGY_EVENT_RESCALE (read through energyEventRescaleOn: ON when settings never load)
  neck_support_rest: false,  // ASTRA_NECK_SUPPORT_REST (read through neckSupportRestOn: ON when settings never load)
  fatigue_mvc_scale: false,  // ASTRA_FATIGUE_MVC_SCALE (read through fatigueMvcScaleOn: ON when settings never load)
  fatigue_mean_all: false,   // ASTRA_FATIGUE_MEAN_ALL (read through fatigueMeanAllOn: ON when settings never load)
  bed_dblclick: false,  // ASTRA_BED_DBLCLICK=1: double-click ON the bed = lie on it (batch 20261018-bed-dblclick)
  loaded: false };

let _pending = null;
export function loadSettings(fetchFn = (typeof fetch === "function" ? fetch : null)) {
  if (_pending) return _pending;
  if (!fetchFn) return (_pending = Promise.resolve(settings));
  _pending = fetchFn("/vessel/settings", { cache: "no-store" })
    .then((r) => (r && r.ok ? r.json() : Promise.reject(new Error(`settings HTTP ${r && r.status}`))))
    .then((j) => {
      const flags = (j && j.flags) || {};
      for (const k of FLAG_NAMES) settings[k] = flags[k] === true;
      settings.loaded = true;
      try { console.info(`[SETTINGS] vessel settings loaded: energy_retune=${settings.energy_retune} energy_event_rescale=${settings.energy_event_rescale} neck_support_rest=${settings.neck_support_rest}`); } catch (_) {}
      return settings;
    })
    .catch((e) => {
      console.warn("[SETTINGS] vessel settings unavailable; the old behaviour stays on:", e && e.message);
      return settings;
    });
  return _pending;
}
