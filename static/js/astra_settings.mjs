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
 *
 * Wren, 27 Oct 2026 (tired_choice_pkg). Same rule: OFF unless the server env says ASTRA_TIRED_CHOICE=1:
 *   tired_choice        ASTRA_TIRED_CHOICE        the settle urge no longer walks her to bed when she is tired
 *                                                 (the exhaustion takedown at 0.78 is unchanged)
 *
 * Room batch (astra_room_stage). OFF unless the server env says =1:
 *   room_materials      ASTRA_ROOM_MATERIALS      things are made of materials: touch, heat, wetness, breakage, a vase
 *   room_pain           ASTRA_ROOM_PAIN           very hot / broken things may use the pain channel
 *   room_moon           ASTRA_ROOM_MOON           real moon phase and position
 *   room_weather        ASTRA_ROOM_WEATHER        real local weather (cloud, rain) and her real place for the sun
 *   room_wind           ASTRA_ROOM_WIND           real wind in the grass and the leaves
 *   room_location       ASTRA_ROOM_LOCATION       her real place for the sun and moon, without the weather
 *   room_fixes          ASTRA_ROOM_FIXES          room_fix_pkg: diary always kept, paper dries, plain facts, contact from felt warmth/softness
 *   room_normalized_bones ASTRA_ROOM_NORMALIZED_BONES  pose the VRM through three-vrm normalised humanoid bones (Blender rest-orientation safe)
 *
 * object_touch_pkg (29 Oct 2026). OFF unless the server env says =1:
 *   hand_contact        ASTRA_HAND_CONTACT        hand_contact verb: her hand on a thing nearby, felt as plain facts (astra_object_touch.mjs)
 *   object_profiles     ASTRA_OBJECT_PROFILES     the page loads astra_object_profiles.json for feel words
 *
 * affective_touch_pkg (30 Oct 2026). OFF unless the server env says =1:
 *   touch_stroke        ASTRA_TOUCH_STROKE        a slow held stroke across her body (and a gentle head pat) soothes; awake only
 *   self_stroke         ASTRA_SELF_STROKE         "X self <part> stroke|pat": her own stroke soothes at self-touch strength
 *   mirror_plain        ASTRA_MIRROR_PLAIN        a look in the mirror is not being looked at; its words are plain facts
 *
 * touch_needs_split_pkg (29 Oct 2026). OFF unless the server env says =1:
 *   touch_needs_split   ASTRA_TOUCH_NEEDS_SPLIT   touch_self eases the touch need; her hand on things feeds object use instead
 *
 * body_controller_pkg (29 Oct 2026). OFF unless the server env says =1:
 *   body_pad            ASTRA_BODY_PAD            her own game controller: "pad <inputs>" (astra_body_pad.mjs)
 *   body_pad_hud        ASTRA_BODY_PAD_HUD        HUD in her own-eyes view while she holds it (astra_hud.mjs); needs body_pad
 *   auto_take_once      ASTRA_AUTO_TAKE_ONCE      an automatic arrival reach gets one step closer, then stops for that thing
 *   body_pad_motion     ASTRA_BODY_PAD_MOTION     v2: crouch-walk, back/side steps, leg-flex jump (astra_pad_motion.mjs)
 *   body_pad_vision     ASTRA_BODY_PAD_VISION     v2: TOUCHPAD sends one own-eyes picture to her own llama-server
 *   body_pad_first_person ASTRA_BODY_PAD_FIRST_PERSON v2: own-eyes renders leave out her own head (VRM first-person layers)
 *
 * face_legible_pkg (29 Oct 2026). OFF unless the server env says =1:
 *   face_legible        ASTRA_FACE_LEGIBLE        stronger, longer-held expression weights; lighter speech mask (astra_face.mjs)
 *   face_closeup        ASTRA_FACE_CLOSEUP        a small close-up of her face, bottom right of the page; needs face_legible
 *
 * face_expressive_pkg (29 Oct 2026). OFF unless the server env says =1 (astra_face_expressive.mjs):
 *   face_actions        ASTRA_FACE_ACTIONS        her *actions* show on face, head and body when that part is spoken
 *   face_talk           ASTRA_FACE_TALK           brow raises on ? ! "quotes", small nods, eye-darts while she speaks
 *   face_affect_plus    ASTRA_FACE_AFFECT_PLUS    her affect at higher amplitude, with micro-expressions from it
 *   face_negative       ASTRA_FACE_NEGATIVE       negative/angry actions she writes + her negative values her code already has
 *   face_angry          ASTRA_FACE_ANGRY          (face_angry_fix_pkg) anger reads as upset, not worried: strong Fcl_BRW_Angry +
 *                                                 Fcl_EYE_Angry, inner brow (Fcl_BRW_Sorrow) and raised brow held at 0
 *   format_marks        ASTRA_FORMAT_MARKS        (read only) the voice drops every *span*, so the lip-sync does too
 */
export const FLAG_NAMES = ["posture_settle", "room_report", "energy_retune",
  "anim_fade_once", "anim_handover_fade", "anim_clip_speed", "anim_clip_trim", "pixel_cap", "glb_crossfade",
  "room_zone_fix", "report_timer",
  "look_before_walk", "touch_glow", "energy_blink", "sun_patches", "activity_label",
  "clip_smooth", "skirt_drape", "underskirt_visible", "hand_clear", "skirt_hands", "sleeve_follow", "cloth_lining", "cuff_deform",
  "room_route_unstick", "bed_dblclick", "energy_event_rescale", "neck_support_rest",
  "fatigue_mvc_scale", "fatigue_mean_all", "tired_choice",
  "room_materials", "room_pain", "room_moon", "room_weather", "room_wind", "room_location",
  "bed_is_sleep", "room_fixes", "room_normalized_bones", "vessel_autoreload", "touch_self", "body_obeys",
  "hand_contact", "object_profiles", "touch_needs_split",
  "body_pad", "body_pad_hud", "auto_take_once", "body_pad_motion", "body_pad_vision", "body_pad_first_person",
  "face_legible", "face_closeup", "face_actions", "face_talk", "face_affect_plus", "face_negative", "face_angry", "face_express_lead", "format_marks",
  "pad_primary", "auto_movers_ask", "body_labels",
  "marks_emphasis_spoken", "pad_said_kept", "pad_route_end", "pad_reach_one", "hand_feel_kept",
  "touch_stroke", "self_stroke", "mirror_plain",
  "worker_wake", "pad_seen_names", "pad_use_facts", "pad_true_use", "pad_close_stop", "pad_stance_fix", "pad_face_turn", "pad_arm_aim", "pad_look_no_hud", "pad_look_reply"];  // repeat_fix_r13b (31 Oct 2026): ASTRA_VESSEL_WORKER_WAKE, the body watchdog on a worker timer  // affective_touch_pkg  // pad_reach_pkg  // pad_route_end_pkg  // pad_said_pkg  // chat_fresh_pkg  // controller_primary_pkg  // bed_is_sleep was sent by the server but never copied (fixed 28 Oct 2026)
// selfmap_r26 (3 Nov 2026), OFF unless the server env says =1: self_map_log ASTRA_SELF_MAP_LOG, mirror_contingency
// ASTRA_MIRROR_CONTINGENCY, touch_predict ASTRA_TOUCH_PREDICT, tool_reach ASTRA_TOOL_REACH, self_map_debug
// ASTRA_SELF_MAP_DEBUG; r25_page_flags
// ASTRA_R25_PAGE_FLAGS copies fix_r25's mirror_pad_look / mirror_eyes_render / mirror_pose, which were never in this list.
FLAG_NAMES.push("self_map_log", "mirror_contingency", "touch_predict", "tool_reach", "r25_page_flags", "self_map_debug");
FLAG_NAMES.push("limb_hold_limit_guard");  // ASTRA_LIMB_HOLD_LIMIT_GUARD (default on, 0 = off): a named-held arm that stays at a joint limit for 20 s is let go and she is told
FLAG_NAMES.push("eye_hand_fix");  // ASTRA_EYE_HAND_FIX=1: iris occluded by hair; hands rest on this model's chest surface
FLAG_NAMES.push("pad_hold");  // ASTRA_PAD_HOLD=1: R1 lifts a catalogue thing (weight <= 5 kg) into the hand
FLAG_NAMES.push("skin_sense");  // ASTRA_SKIN_SENSE=1: per-region wetness, temperature, pressure, texture on the body snapshot
FLAG_NAMES.push("route_snap");  // ASTRA_ROUTE_SNAP=1: a walk from or to just past the floor edge starts/ends at the nearest standable spot
FLAG_NAMES.push("reach_facts");
FLAG_NAMES.push("goal_keep");  // ASTRA_GOAL_KEEP=1: the same go goal sent again while walking to it carries on instead of restarting
FLAG_NAMES.push("reach_recall");  // ASTRA_REACH_RECALL=1: a reach that loses sight of its thing goes on for up to 3 s from where it was last seen  // ASTRA_REACH_FACTS=1: a short reach says which way and how low; sit says the real seat or ground
FLAG_NAMES.push("touch_felt");  // ASTRA_PAD_TOUCH_FELT=1: a finished touch says what the hand felt and stays a palm contact while the hand is there
FLAG_NAMES.push("seat_keep");  // ASTRA_PAD_SEAT_KEEP=1: a go-and-sit goal for the seat she is already on, in that pose, changes nothing
FLAG_NAMES.push("hand_any");
// 16 Nov 2026: ASTRA_BODY_MIDCORRECT (unit 2, was served but never copied), ASTRA_ENERGY_CAPACITY, ASTRA_ENERGY_REST_BOOST, ASTRA_MOVE_NEEDS_ENERGY
FLAG_NAMES.push("body_midcorrect", "energy_capacity", "energy_rest_boost", "move_needs_energy");
FLAG_NAMES.push("door_swing_fix", "stop_log", "stop_why_plain");
FLAG_NAMES.push("reflex_stuck_release", "reflex_sit_if_falling", "hands_empty_unless_asked");  // reflex unit (16 Nov 2026)  // 16 Nov 2026: ASTRA_DOOR_SWING_FIX, ASTRA_STOP_LOG, ASTRA_STOP_WHY_PLAIN
FLAG_NAMES.push("hold_yield_rehold", "fall_reload_grace");  // 16 Nov 2026: ASTRA_HOLD_YIELD_REHOLD, ASTRA_FALL_RELOAD_GRACE
FLAG_NAMES.push("pad_over_speech", "fall_stand_tune", "walk_fall_capture", "self_support_log");  // 16 Nov 2026: ASTRA_PAD_OVER_SPEECH (was served but never copied to the page) and ASTRA_FALL_STAND_TUNE
FLAG_NAMES.push("getup_arm_ease", "pose_arm_ease");  // ASTRA_GETUP_ARM_EASE / ASTRA_POSE_ARM_EASE (17 Nov 2026, Wren): speed-limited arm hand-back after the get-up clip is cut; arms travel on every pose change
FLAG_NAMES.push("sleep_slack", "sleep_soft_pose", "wake_arms");  // ASTRA_SLEEP_SLACK / ASTRA_SLEEP_SOFT_POSE / ASTRA_WAKE_ARMS (17 Nov 2026, Wren): asleep she is carried whole; soft supported sleep arms; arms ease down before a get-up
FLAG_NAMES.push("stop_jumps_queue");  // ASTRA_STOP_JUMPS_QUEUE (16 Nov 2026)  // ASTRA_PAD_HAND_ANY=1: touch, pick and look find any real thing by name (the door), not only a thing with that use
FLAG_NAMES.push("ub_stall_escape");  // ASTRA_UB_STALL_ESCAPE=1 (build 79, off by default): the learned body escapes a stall with a std-scaled noise burst and logs it (body_escape rows)
FLAG_NAMES.push("ub_goal_close_off");  // ASTRA_UB_GOAL_CLOSE=0 (ubturnlook75): restores the build 74 slot hand-off and supersede
FLAG_NAMES.push("unified_body", "body_laws");  // ASTRA_UNIFIED_BODY / ASTRA_BODY_LAWS: served by /vessel/settings since 19 Nov 2026 but never copied onto the page (same class as bed_is_sleep / pad_over_speech)
FLAG_NAMES.push("unified_stage13", "reach_taper", "general_settle", "bodytweaks_debug");  // build 80 (WAK-35): ASTRA_UNIFIED_STAGE13 / ASTRA_REACH_TAPER / ASTRA_GENERAL_SETTLE / ASTRA_BODYTWEAKS_DEBUG (default on)
const _settingsInit = { posture_settle: false, room_report: false, energy_retune: false,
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
  bed_is_sleep: false,  // ASTRA_BED_IS_SLEEP=1: only her own bed choice becomes a sleep
  tired_choice: false,  // ASTRA_TIRED_CHOICE=1: tiredness does not walk her to bed (tired_choice_pkg)
  // Room batch (astra_room_stage). All OFF unless the server env says =1:
  room_materials: false,  // ASTRA_ROOM_MATERIALS=1: things are made of something (astra_materials.mjs): touch, heat, wet, breakage, a vase
  room_pain: false,       // ASTRA_ROOM_PAIN=1: very hot or broken things may reach the pain channel (off: strong touch only)
  room_moon: false,       // ASTRA_ROOM_MOON=1: the real moon phase and position
  room_weather: false,    // ASTRA_ROOM_WEATHER=1: real local weather from /vessel/weather: cloud, rain, wet things; real site for the sun
  room_wind: false,       // ASTRA_ROOM_WIND=1: grass and leaves move with the real wind; air from the window scales with it
  room_location: false,   // ASTRA_ROOM_LOCATION=1: the sun and moon use her real place (IP lookup, server-side)
  room_fixes: false,      // ASTRA_ROOM_FIXES=1: room_fix_pkg (astra_materials.setFixes; diary stays where it falls)
  room_normalized_bones: false,  // ASTRA_ROOM_NORMALIZED_BONES=1: pose through three-vrm normalised bones (default off = raw bones, as today)
  eye_hand_fix: false,          // ASTRA_EYE_HAND_FIX=1: hair occludes iris; chest-hand contacts measured on this mesh
  vessel_autoreload: false,  // ASTRA_VESSEL_AUTORELOAD=1: a page reloaded in a bed night lies back down, no new "went to bed"
  touch_self: false,      // ASTRA_TOUCH_SELF=1: touch_self verb, self-touch felt on both sides (astra_self_touch.mjs)
  body_obeys: false,      // ASTRA_BODY_OBEYS=1: her reach is never refused by the body layer; receipts and gaze reasons are plain
  hand_contact: false,    // ASTRA_HAND_CONTACT=1: hand_contact verb (object_touch_pkg)
  object_profiles: false, // ASTRA_OBJECT_PROFILES=1: object catalogue loaded for feel words (object_touch_pkg)
  touch_needs_split: false, // ASTRA_TOUCH_NEEDS_SPLIT=1: touch_self eases the touch need; things feed object use (touch_needs_split_pkg)
  body_pad: false,        // ASTRA_BODY_PAD=1: her game controller (body_controller_pkg)
  pad_primary: false,     // ASTRA_PAD_PRIMARY=1: the pad is her first movement option (controller_primary_pkg)
  auto_movers_ask: false, // ASTRA_AUTO_MOVERS_ASK=1: automatic movers ask through a body check-in (controller_primary_pkg)
  body_labels: false,     // ASTRA_BODY_LABELS=1: pad, pad_goal, pointer, checkin_yield kept as labels (controller_primary_pkg)
  pad_said_kept: false,   // ASTRA_PAD_SAID_KEPT=1: a pad receipt's own words ride on its action record (pad_said_pkg)
  pad_reach_one: false,   // ASTRA_PAD_REACH_ONE=1: a pad goal at a thing arrives within REACH_M (0.8 m), and says the distance (pad_reach_pkg)
  hand_feel_kept: false,   // ASTRA_HAND_FEEL_KEPT=1: a short hand_contact ended by another action is recorded, not lost (pad_reach_pkg)
  pad_route_end: false,   // ASTRA_PAD_ROUTE_END=1: a pad goal beside a solid thing arrives where the walk ends (pad_route_end_pkg)
  body_pad_hud: false,    // ASTRA_BODY_PAD_HUD=1: own-eyes HUD while she holds it (body_controller_pkg)
  auto_take_once: false,  // ASTRA_AUTO_TAKE_ONCE=1: automatic reach stops after one step closer (body_controller_pkg)
  body_pad_motion: false, // ASTRA_BODY_PAD_MOTION=1: crouch-walk, steps, leg-flex jump (body_controller_pkg v2)
  body_pad_vision: false, // ASTRA_BODY_PAD_VISION=1: TOUCHPAD -> her own vision model (body_controller_pkg v2)
  body_pad_first_person: false, // ASTRA_BODY_PAD_FIRST_PERSON=1: own-eyes view without her own head (body_controller_pkg v2)
  face_legible: false,    // ASTRA_FACE_LEGIBLE=1: stronger, longer-held expressions, lighter speech mask (face_legible_pkg)
  face_closeup: false,    // ASTRA_FACE_CLOSEUP=1: face close-up picture-in-picture, needs face_legible (face_legible_pkg)
  face_actions: false,    // ASTRA_FACE_ACTIONS=1: *actions* -> timed face/head/gesture beats (face_expressive_pkg)
  face_talk: false,       // ASTRA_FACE_TALK=1: speech beats from ? ! "quotes" and sentence ends (face_expressive_pkg)
  face_affect_plus: false, // ASTRA_FACE_AFFECT_PLUS=1: her affect louder, with micro-expressions (face_expressive_pkg)
  face_negative: false,   // ASTRA_FACE_NEGATIVE=1: negative/angry actions + her negative values, unfloored (face_expressive_pkg)
  face_angry: false,      // ASTRA_FACE_ANGRY=1: angry beats + frustration read as upset, no inner brow (face_angry_fix_pkg)
  face_express_lead: false, // ASTRA_FACE_EXPRESS_LEAD=1: a named emotion's face pose replaces the valence smile; idle follows it while it lasts (Wren, 17 Nov 2026)
  format_marks: false,    // ASTRA_FORMAT_MARKS (read only here): lip-sync drops every *span* as the voice does
  marks_emphasis_spoken: false, // ASTRA_MARKS_EMPHASIS_SPOKEN (read only): a non-action *span* is said, lips too (chat_fresh_pkg)
  touch_stroke: false,    // ASTRA_TOUCH_STROKE=1: a slow held stroke across her body, and a gentle head pat, soothe; awake only (affective_touch_pkg)
  self_stroke: false,     // ASTRA_SELF_STROKE=1: touch_self may stroke or pat; her own stroke soothes at self strength (affective_touch_pkg)
  mirror_plain: false,    // ASTRA_MIRROR_PLAIN=1: the mirror is not being looked at; its words are plain facts (affective_touch_pkg)
  worker_wake: false,     // ASTRA_VESSEL_WORKER_WAKE=1: the body watchdog is woken by a worker timer (repeat_fix_r13b)
  pad_seen_names: false,  // ASTRA_PAD_SEEN_NAMES=1: ball, palette and crystals are room things and pad goal names (repeat_fix_r14)
  pad_true_use: false,   // ASTRA_PAD_TRUE_USE=1: a use walks its real route on its own time; reach, self touch, route end and degrees said true (repeat_fix_r18)
  pad_stance_fix: false,  // ASTRA_PAD_STANCE_FIX=1: a touch/pick walk ends where her own arm reaches the thing's surface (pad_stance_fix_pkg)
  pad_close_stop: false,  // ASTRA_PAD_CLOSE_STOP=1: a goal to a thing walks on to near its own surface, never farther than the old 0.8 m (body_fix_r20)
  pad_look_reply: false,  // ASTRA_PAD_LOOK_REPLY=1: look closely says the server's own reply (sent, or not and why) as a body event (fix_r23)
  pad_face_turn: false,   // ASTRA_PAD_FACE_TURN=1: on arrival at a thing she turns in place to face it before the action, short deadline (body_fix_r20)
  pad_arm_aim: false,     // ASTRA_PAD_ARM_AIM=1: a reach keeps going while the thing is in sight without sharp depth; aims at its own surface; a touch counts only on contact (body_fix_r20)
  pad_look_no_hud: false, // ASTRA_PAD_LOOK_NO_HUD=1: the room report carries her heading (degrees, as the HUD shows it) when the HUD is off, so look <thing> can turn (body_fix_r20)
  pad_use_facts: false,   // ASTRA_PAD_USE_FACTS=1: pad facts when a furniture use starts, ends or does not happen (repeat_fix_r15)
  pad_hold: false,        // ASTRA_PAD_HOLD=1: R1 picks up a liftable thing and holds it (body_pad / vessel_glb)
  skin_sense: false,      // ASTRA_SKIN_SENSE=1: world.skin on the snapshot (wet, temperature, pressure, texture)
  route_snap: false,      // ASTRA_ROUTE_SNAP=1: walk planner snaps off-floor start/end points to the nearest standable spot
  goal_keep: false,       // ASTRA_GOAL_KEEP=1
  hand_any: false,        // ASTRA_PAD_HAND_ANY=1
  touch_felt: false,      // ASTRA_PAD_TOUCH_FELT=1
  seat_keep: false,       // ASTRA_PAD_SEAT_KEEP=1
  reach_recall: false,    // ASTRA_REACH_RECALL=1
  reach_facts: false,     // ASTRA_REACH_FACTS=1: short-reach direction/height facts; L3 names the real seat or ground
  self_map_log: false, mirror_contingency: false, touch_predict: false, tool_reach: false, self_map_debug: false,   // selfmap_r26
  r25_page_flags: false, mirror_pad_look: false, mirror_eyes_render: false, mirror_pose: false,   // selfmap_r26: fix_r25's page switches
  hold_yield_rehold: false,  // ASTRA_HOLD_YIELD_REHOLD=1: a held limb yields to a push and re-holds where it ends up, if stable
  limb_hold_limit_guard: false,  // ASTRA_LIMB_HOLD_LIMIT_GUARD (served default on)
  fall_reload_grace: false,  // ASTRA_FALL_RELOAD_GRACE=1: fall reflex ignores balance for 1 s after page load and until the reading is not the leftover -1.00
  sleep_slack: false, sleep_soft_pose: false, wake_arms: false, getup_arm_ease: false, pose_arm_ease: false,
  unified_body: false,  // ASTRA_UNIFIED_BODY=1: the learned intent slot (go/touch/pick/hold/put)
  ub_stall_escape: false,  // ASTRA_UB_STALL_ESCAPE=1 (build 79): stall-escape bursts for the learned slot
  body_laws: false,     // ASTRA_BODY_LAWS=1: grip/weight/slip/balance laws while she carries
  unified_stage13: true,  // ASTRA_UNIFIED_STAGE13 (build 80, default on): trainer-accurate hook (route/rays/goRadius)
  reach_taper: true,      // ASTRA_REACH_TAPER (build 80, default on): 0.20 rad reach falloff past the aim cone
  general_settle: true,   // ASTRA_GENERAL_SETTLE (build 80, default on): unheld movables settle onto support, bounded
  bodytweaks_debug: true, // ASTRA_BODYTWEAKS_DEBUG (build 80, default on): [BODYTWEAK] traces
  loaded: false };

/* ONE settings object per page, whatever URL this file is imported under (Wren, 17 Nov 2026).
 *
 * The page imported this file as ?v=eh2 from the motion modules and ?v=eh3 from astra_vessel_glb.mjs. A browser makes a
 * separate module, and so a separate `settings`, per URL: the one the page loaded was not the one the Rig read, so the Rig
 * was built with room_normalized_bones false (it bound to the raw bones) and the flag turned on afterwards, and every
 * frame syncNormalizedHumanoid copied the identity (bind) normalized bones over her posed arms and legs. Keeping the
 * object and the load promise on globalThis makes every copy of this file the same state. */
if (globalThis.__astraVesselSettings) { try { console.warn("[SETTINGS] astra_settings.mjs imported under a second URL; sharing the one settings object"); } catch (_) {} }
export const settings = globalThis.__astraVesselSettings || (globalThis.__astraVesselSettings = _settingsInit);
const _ps = globalThis.__astraVesselSettingsLoad || (globalThis.__astraVesselSettingsLoad = { pending: null });
export function loadSettings(fetchFn = (typeof fetch === "function" ? fetch : null)) {
  if (_ps.pending) return _ps.pending;
  if (!fetchFn) return (_ps.pending = Promise.resolve(settings));
  _ps.pending = fetchFn("/vessel/settings", { cache: "no-store" })
    .then((r) => (r && r.ok ? r.json() : Promise.reject(new Error(`settings HTTP ${r && r.status}`))))
    .then((j) => {
      const flags = (j && j.flags) || {};
      settings._vesselFlags = flags;   // same payload for _balFlags (avoid a second fetch race)
      for (const k of FLAG_NAMES) settings[k] = flags[k] === true;
      if (settings.r25_page_flags) for (const k of ["mirror_pad_look", "mirror_eyes_render", "mirror_pose"]) settings[k] = flags[k] === true;   // selfmap_r26 ASTRA_R25_PAGE_FLAGS
      settings.loaded = true;
      try { console.info(`[SETTINGS] vessel settings loaded: energy_retune=${settings.energy_retune} energy_event_rescale=${settings.energy_event_rescale} neck_support_rest=${settings.neck_support_rest}`); } catch (_) {}
      return settings;
    })
    .catch((e) => {
      console.warn("[SETTINGS] vessel settings unavailable; the old behaviour stays on:", e && e.message);
      return settings;
    });
  return _ps.pending;
}
