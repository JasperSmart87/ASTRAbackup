/**
 * astra_face.mjs — facial liveness controller for the Astra vessel.
 *
 * Replaces the ad-hoc blink pulse + random head drift that lived inline in
 * astra_vessel_glb.mjs. Four systems, all driven from measured human data
 * rather than eyeballed sine waves:
 *
 *  1. Blend-shape binding that speaks both dialects our GLBs ship with —
 *     ARKit-52 camelCase (Ready Player Me / Wolf3D) and VRM `Fcl_*`
 *     (VRoid) — plus Oculus `viseme_*`. Bindings are by EXACT normalised
 *     name, so `Fcl_EYE_Close` never swallows `Fcl_EYE_Close_L`.
 *
 *  2. Blinks with a real waveform. A spontaneous blink closes in ~90 ms and
 *     reopens over ~170 ms — it is markedly asymmetric, which is why a
 *     symmetric sine reads as a twitch. Rate is ~17/min at rest, falls to
 *     ~6/min under visual concentration, and rises with arousal.
 *
 *  3. Gaze built as gaze = eyes + head, not head alone. Saccades follow the
 *     main sequence (duration ≈ 23 ms + 2.7 ms/deg) with a min-jerk velocity
 *     profile; between them the eye never sits still — microsaccades and slow
 *     drift keep it alive. The head is a lagged follower, so the eyes lead
 *     into a gaze shift and counter-roll as the head catches up. That
 *     counter-roll is the vestibulo-ocular reflex, and its absence is the
 *     main reason avatars look like mannequins.
 *
 *  4. Expression from mood, wired through FACS-style action units instead of
 *     one `smile` slider: a genuine (Duchenne) smile raises the cheeks and
 *     narrows the eyes, sadness raises the INNER brow only, and every channel
 *     carries low-amplitude noise and a fixed left/right asymmetry, because
 *     perfectly symmetric faces read as synthetic.
 */

import * as THREE from "three";
import { settings as _faceSettings } from "/static/js/astra_settings.mjs?v=eh2";   // face_legible_pkg: ASTRA_FACE_LEGIBLE
import { normalizedBonesOn } from "/static/js/astra_vrm_humanoid.mjs";
import { expressLeads as _expressLeads } from "/static/js/astra_express_lead.mjs";   // ASTRA_FACE_EXPRESS_LEAD
import { FaceExpressive } from "/static/js/astra_face_expressive.mjs";       // face_expressive_pkg
import {
  setupRuntimeMaterialBinds,
  applyMaterialBindWeights,
} from "/static/js/astra_material_binds.mjs";
import {
  buildPhonemeSpeechPlan,
  loadDict,
  dictReady,
} from "/static/js/astra_phonemes.mjs";

// Warm the pronunciation dictionary in the background. Nothing waits on it —
// the rules G2P answers until it lands, so speech is correct from t=0 and just
// gets more accurate a second later.
loadDict();

const DEG = Math.PI / 180;

const clamp = (x, lo, hi) => (x < lo ? lo : x > hi ? hi : x);

/** Eye / head gaze limits. NB_* apply only when ASTRA_ROOM_NORMALIZED_BONES
 *  is on (Blender rest / current room model). Off: the original VRoid numbers. */
const EYE_YAW_MAX = 30 * DEG;
const EYE_PITCH_DOWN = 22 * DEG;
const EYE_PITCH_UP = 26 * DEG;
const HEAD_PITCH_SHARE = 0.6;
const HEAD_YAW_SHARE = 0.85;
const HEAD_DEADZONE = 14 * DEG;
const HEAD_PITCH_DOWN_MAX = 22 * DEG;
const HEAD_PITCH_UP_MAX = 26 * DEG;
const GAZE_YAW_MAX = 80 * DEG;
const GAZE_PITCH_MAX = 35 * DEG;

const NB_EYE_YAW_MAX = 18 * DEG;
const NB_EYE_PITCH_DOWN = 18 * DEG;
const NB_EYE_PITCH_UP = 12 * DEG;
const NB_HEAD_PITCH_SHARE = 0.85;
const NB_HEAD_DEADZONE_UP = 8 * DEG;
const NB_HEAD_PITCH_UP_MAX = 40 * DEG;
const NB_GAZE_PITCH_UP_MAX = 42 * DEG;

function gazeLimits() {
  if (!normalizedBonesOn()) {
    return {
      eyeYaw: EYE_YAW_MAX,
      eyeDown: EYE_PITCH_DOWN,
      eyeUp: EYE_PITCH_UP,
      headPitchShare: HEAD_PITCH_SHARE,
      headYawShare: HEAD_YAW_SHARE,
      deadYaw: HEAD_DEADZONE,
      deadDown: HEAD_DEADZONE,
      deadUp: HEAD_DEADZONE,
      headDown: HEAD_PITCH_DOWN_MAX,
      headUp: HEAD_PITCH_UP_MAX,
      gazeYaw: GAZE_YAW_MAX,
      gazeDown: GAZE_PITCH_MAX,
      gazeUp: GAZE_PITCH_MAX,
    };
  }
  return {
    eyeYaw: NB_EYE_YAW_MAX,
    eyeDown: NB_EYE_PITCH_DOWN,
    eyeUp: NB_EYE_PITCH_UP,
    headPitchShare: NB_HEAD_PITCH_SHARE,
    headYawShare: HEAD_YAW_SHARE,
    deadYaw: HEAD_DEADZONE,
    deadDown: HEAD_DEADZONE,
    deadUp: NB_HEAD_DEADZONE_UP,
    headDown: HEAD_PITCH_DOWN_MAX,
    headUp: NB_HEAD_PITCH_UP_MAX,
    gazeYaw: GAZE_YAW_MAX,
    gazeDown: GAZE_PITCH_MAX,
    gazeUp: NB_GAZE_PITCH_UP_MAX,
  };
}
const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
const lerp = (a, b, t) => a + (b - a) * t;
/** Min-jerk (5th order) easing — the profile human saccades actually follow. */
const minJerk = (t) => t * t * t * (10 + t * (-15 + 6 * t));
/** Frame-rate independent exponential approach. */
const approach = (cur, dst, rate, dt) => cur + (dst - cur) * (1 - Math.exp(-rate * dt));
/* face_legible_pkg (Wren, 29 Oct 2026). ASTRA_FACE_LEGIBLE=1 only; off, every number below is the old one.
 * Measured before (sim, VRoid morph names, 4 s, mean): warm mood 0.25 -> smile morph about 0.21 idle and
 * about 0.05 while speaking; a smile fell to 10% about 0.5 s after the mood dropped. On:
 *   - mood -> expression weights x1.33 (smile 0.75 -> 1.0, frown 0.6 -> 0.8, inner brow 0.55 -> 0.7);
 *   - an expression rises as fast as before but eases off about 4x slower (it stays readable ~2 s);
 *   - a short react (pulseReact) fades over ~3 s instead of ~1.3 s;
 *   - speech covers the mouth expression less: 1 - speaking*0.4 instead of 1 - speaking*0.75.
 * The eye caps that keep VRoid lids open (squint <= 0.2, wide <= 0.35) are unchanged. Nothing here decides
 * what she feels; it only changes how much of the existing mood reaches the morphs and for how long. */
export const FACE_LEGIBLE = { smile: 1.0, frown: 0.8, browInner: 0.7, releaseScale: 0.25, reactDecay: 0.7, speechMask: 0.4 };
const faceLegible = () => !!(_faceSettings && _faceSettings.face_legible);
/* ASTRA_FACE_EXPRESS_LEAD (Wren, 17 Nov 2026), her answer of 20:40 Europe/London: "if I'm angry, my face should look
 * angry, not half-smile with it"; emotion overrides base mood; the shift is instant, never a twitch or a freeze.
 * With the switch on and a named emotion other than neutral in /state, that emotion's 28-emotion face pose REPLACES the
 * valence smile (no max-blend on top of it), the body's smile pull is silenced, and the channels move fast for a moment
 * on the way in and out. Neutral, or the switch off: the base mood runs the face exactly as before. */
const exprLeadSetting = () => !!(_faceSettings && _faceSettings.face_express_lead);
const expressLeads = (mood, on = exprLeadSetting()) => _expressLeads(mood, on);
/** Visible, bangs-safe eye travel when ASTRA_EYE_HAND_FIX is on.
 *  This model's VRM lookAt outputScale is only ~2.3–2.8°, which is too
 *  small to follow a cursor with. Do not use that as the cap, and do not
 *  restore the old 30°/26° (or unclamped 90°) swing. Overflow past these
 *  caps goes to the head/neck so she can still look far. */
const FIX_EYE_YAW = 22 * DEG;
const FIX_EYE_PITCH_UP = 15 * DEG;
const FIX_EYE_PITCH_DOWN = 15 * DEG;
const _fixEyeCaps = () => ({ yaw: FIX_EYE_YAW, up: FIX_EYE_PITCH_UP, down: FIX_EYE_PITCH_DOWN });
const _fixEyeOn = () => !!(_faceSettings && _faceSettings.eye_hand_fix);

/* face_expressive_pkg (29 Oct 2026): ASTRA_FACE_ACTIONS / ASTRA_FACE_TALK / ASTRA_FACE_AFFECT_PLUS / ASTRA_FACE_NEGATIVE,
 * each "1" only. All four off: every hook below is skipped and the face is frame-for-frame the face_legible one. */
const _xpFlags = () => ({
  actions: !!(_faceSettings && _faceSettings.face_actions),
  talk: !!(_faceSettings && _faceSettings.face_talk),
  affect: !!(_faceSettings && _faceSettings.face_affect_plus),
  negative: !!(_faceSettings && _faceSettings.face_negative),
  angry: !!(_faceSettings && _faceSettings.face_angry),   // face_angry_fix_pkg (needs face_negative)
  formatMarks: !!(_faceSettings && _faceSettings.format_marks),
  marksEmphasis: !!(_faceSettings && _faceSettings.marks_emphasis_spoken),   // chat_fresh_pkg ASTRA_MARKS_EMPHASIS_SPOKEN
});
const easeOn = (cur, dst, rate, dt, slow) => approach(cur, dst, slow && dst < cur ? rate * FACE_LEGIBLE.releaseScale : rate, dt);

function normMorph(raw) {
  return String(raw || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

/* ------------------------------------------------------------------ *
 * Channel → morph-target names
 * ------------------------------------------------------------------ *
 * Exact normalised names, most specific dialect first. A channel may bind
 * several targets (they all get driven); several channels may bind the SAME
 * target (VRM has one `Fcl_EYE_Close` for both lids) — the frame buffer
 * resolves that by taking the max, so the shared morph follows whichever
 * side is more closed.
 */
const MORPH_MAP = {
  // --- lids ---
  blinkL: ["eyeblinkleft", "eyeblinkl", "blinkleft", "fcleyeclosel", "eyesclosedl"],
  blinkR: ["eyeblinkright", "eyeblinkr", "blinkright", "fcleyecloser", "eyesclosedr"],
  blinkBoth: ["fcleyeclose", "eyesclosed", "eyeclose", "blink"],
  squintL: ["eyesquintleft", "eyesquintl", "fcleyejoyl"],
  squintR: ["eyesquintright", "eyesquintr", "fcleyejoyr"],
  squintBoth: ["fcleyejoy"],
  wideL: ["eyewideleft", "eyewidel"],
  wideR: ["eyewideright", "eyewider"],
  wideBoth: ["fcleyesurprised", "fcleyespread"],

  // --- VRM whole-face expressions -------------------------------------
  // VRoid ships these as single combined presets rather than per-AU shapes.
  // They are driven at low weight UNDER the per-AU channels above, so a rig
  // that has both does not double up.
  allJoy: ["fclalljoy"],
  allSorrow: ["fclallsorrow"],
  allAngry: ["fclallangry"],
  allSurprised: ["fclallsurprised"],
  allFun: ["fclallfun"],

  // --- eye aim (fallback when the GLB has no eye BONES) ---
  lookUpL: ["eyelookupleft", "eyelookupl"],
  lookUpR: ["eyelookupright", "eyelookupr"],
  lookDownL: ["eyelookdownleft", "eyelookdownl"],
  lookDownR: ["eyelookdownright", "eyelookdownr"],
  lookInL: ["eyelookinleft", "eyelookinl"],
  lookInR: ["eyelookinright", "eyelookinr"],
  lookOutL: ["eyelookoutleft", "eyelookoutl"],
  lookOutR: ["eyelookoutright", "eyelookoutr"],

  // --- brows ---
  browInnerUp: ["browinnerup", "browinnerupleft", "browinnerupright", "fclbrwsorrow"],
  browOuterL: ["browouterupleft", "browouterupl"],
  browOuterR: ["browouterupright", "browouterupr"],
  browOuterBoth: ["fclbrwsurprised"],
  browDownL: ["browdownleft", "browdownl"],
  browDownR: ["browdownright", "browdownr"],
  browDownBoth: ["fclbrwangry"],

  // --- mouth ---
  smileL: ["mouthsmileleft", "mouthsmilel"],
  smileR: ["mouthsmileright", "mouthsmiler"],
  // One morph only per fallback: VRoid's Joy/Fun mouths are alternative
  // shapes, not layers, and driving them together gives a rictus.
  //
  // Fun BEFORE Joy. Both are smiles, but Fcl_MTH_Joy is the OPEN-mouth grin
  // and Fcl_MTH_Fun is the closed one. A resting pleasant expression is a
  // closed mouth; binding the resting smile to Joy meant any standing smile
  // held her mouth open. Joy stays as the fallback for rigs without Fun.
  smileBoth: ["fclmthfun", "fclmthjoy"],
  frownL: ["mouthfrownleft", "mouthfrownl"],
  frownR: ["mouthfrownright", "mouthfrownr"],
  frownBoth: ["fclmthsorrow"],
  dimpleL: ["mouthdimpleleft", "mouthdimplel"],
  dimpleR: ["mouthdimpleright", "mouthdimpler"],
  pressL: ["mouthpressleft", "mouthpressl"],
  pressR: ["mouthpressright", "mouthpressr"],
  stretchL: ["mouthstretchleft", "mouthstretchl"],
  stretchR: ["mouthstretchright", "mouthstretchr"],
  shrugUpper: ["mouthshrugupper"],
  shrugLower: ["mouthshruglower"],
  funnel: ["mouthfunnel"],
  pucker: ["mouthpucker"],
  mouthClose: ["mouthclose", "fclmthclose"],
  // `jawOpen` and `mouthOpen` are DIFFERENT shapes on Ready Player Me heads and
  // both are present. Driving them together opens the mouth twice as far as
  // asked, so mouthOpen is only a fallback for rigs with no jaw shape.
  jawOpen: ["jawopen"],
  jawOpenAlt: ["mouthopen", "fclmtha"],

  // --- cheeks / nose (the Duchenne markers) ---
  cheekSquintL: ["cheeksquintleft", "cheeksquintl"],
  cheekSquintR: ["cheeksquintright", "cheeksquintr"],
  cheekPuff: ["cheekpuff"],
  noseSneerL: ["nosesneerleft", "nosesneerl"],
  noseSneerR: ["nosesneerright", "nosesneerr"],

  // --- visemes (Oculus set on RPM, Fcl_MTH_* vowels on VRoid) ---
  vis_aa: ["visemeaa", "fclmtha"],
  vis_E: ["visemee", "fclmthe"],
  vis_I: ["visemei", "fclmthi"],
  vis_O: ["visemeo", "fclmtho"],
  vis_U: ["visemeu", "fclmthu"],
  vis_PP: ["visemepp"],
  vis_FF: ["visemeff"],
  vis_TH: ["visemeth"],
  vis_DD: ["visemedd"],
  vis_kk: ["visemekk"],
  vis_CH: ["visemech"],
  vis_SS: ["visemess"],
  vis_nn: ["visemenn"],
  vis_RR: ["visemerr"],
};

/** Channels whose value should also drive the symmetric "both" morph. */
const SHARED_FALLBACK = {
  blinkL: "blinkBoth", blinkR: "blinkBoth",
  squintL: "squintBoth", squintR: "squintBoth",
  wideL: "wideBoth", wideR: "wideBoth",
  jawOpen: "jawOpenAlt",
  smileL: "smileBoth", smileR: "smileBoth",
  frownL: "frownBoth", frownR: "frownBoth",
  browDownL: "browDownBoth", browDownR: "browDownBoth",
  browOuterL: "browOuterBoth", browOuterR: "browOuterBoth",
};

/* ------------------------------------------------------------------ *
 * MorphBank — bind once, then write a whole frame with zero allocation
 * ------------------------------------------------------------------ */

class MorphBank {
  constructor(root) {
    this.slots = [];        // [{ mesh, index }]
    this._slotOf = new Map(); // "uuid:index" -> slot
    this.channels = {};     // channel -> [slot, ...]
    this.dialect = "unknown";
    this._names = new Set();
    /** @type {THREE.Mesh[]} */
    this.meshes = [];
    /** Direct eye morph slots by role — used for force-open, bypass channel map. */
    this._eyeClose = [];   // Fcl_EYE_Close / Close_L / Close_R / ARKit blink
    // ...and the same slots split by which lid they actually move. A model can
    // carry BOTH per-side shapes and a combined one, and they displace the same
    // vertices, so only one set may ever be driven. See forceEyeLids.
    this._eyeCloseL = [];
    this._eyeCloseR = [];
    this._eyeCloseBoth = [];
    this._eyeShutish = []; // Joy/Fun/ALL_Joy etc that paint closed lids

    const meshes = [];
    root.traverse((o) => {
      if (o.isMesh && o.morphTargetDictionary && o.morphTargetInfluences) meshes.push(o);
    });
    this.meshes = meshes;

    for (const mesh of meshes) {
      for (const raw in mesh.morphTargetDictionary) this._names.add(normMorph(raw));
    }
    if (this._names.has("eyeblinkleft")) this.dialect = "arkit";
    else if ([...this._names].some((n) => n.startsWith("fcl"))) this.dialect = "vrm";

    // Some exports carry BOTH dialects — astra.glb ships the full ARKit 52,
    // the Oculus visemes AND the VRoid Fcl_* set, 124 targets in one mesh.
    // Binding both would drive eyeBlinkLeft and Fcl_EYE_Close_L together and
    // shut the lids twice as hard, punching them through the face. So once a
    // dialect is chosen, the other one is ignored outright.
    const isVrmName = (n) => n.startsWith("fcl");
    const rejects = this.dialect === "arkit" ? isVrmName : () => false;

    // VRoid: Fcl_EYE_Joy* is the ^_^ closed-happy lid shape, NOT a mild squint.
    // Never bind it as squint or smile will shut the eyes every warm mood.
    const vrmSkipSquintJoy = (channel, n) =>
      this.dialect === "vrm" &&
      /^(squintL|squintR|squintBoth)$/.test(channel) &&
      /fcleyejoy/.test(n);

    // VRoid ALL_* presets bake closed lids into Joy/Fun/Sorrow — never bind.
    const vrmSkipAllFace = (channel, n) =>
      this.dialect === "vrm" &&
      /^all/.test(channel) &&
      /fclall/.test(n);

    for (const channel in MORPH_MAP) {
      const wanted = MORPH_MAP[channel];
      /* FIRST MATCH WINS, across the whole list, before any mesh is bound.
       *
       * These lists are ALTERNATIVE spellings of one shape, not layers to be
       * driven together. Binding every match was harmless while each list had
       * exactly one name present on a given rig -- but `smileBoth` now offers
       * Fcl_MTH_Fun (closed smile) ahead of Fcl_MTH_Joy (open grin) and this
       * model has BOTH, so binding all matches drove them simultaneously and
       * produced exactly the rictus the note below warns about. Measured: Fun
       * 0.304 and Joy 0.304 at the same time.
       *
       * Resolving the preferred name first keeps every existing channel
       * identical (synonym lists only ever match one name) and lets a channel
       * express a genuine preference order. */
      let pick = null;
      for (const n of wanted) {
        if (!this._names.has(n) || rejects(n)) continue;
        if (vrmSkipSquintJoy(channel, n)) continue;
        if (vrmSkipAllFace(channel, n)) continue;
        pick = n;
        break;
      }
      if (!pick) continue;
      const found = [];
      for (const mesh of meshes) {
        for (const raw in mesh.morphTargetDictionary) {
          if (normMorph(raw) !== pick) continue;
          found.push(this._slot(mesh, mesh.morphTargetDictionary[raw]));
        }
      }
      if (found.length) this.channels[channel] = found;
    }

    // Fold symmetric fallbacks in: if there is no per-side morph but there is
    // a shared one, drive the shared morph from the per-side channel.
    for (const side in SHARED_FALLBACK) {
      const shared = SHARED_FALLBACK[side];
      if (!this.channels[side] && this.channels[shared]) {
        this.channels[side] = this.channels[shared].slice();
      }
    }

    // Index every lid-related morph by raw name for nuclear open-eyes write.
    for (const mesh of meshes) {
      for (const raw in mesh.morphTargetDictionary) {
        const n = normMorph(raw);
        const idx = mesh.morphTargetDictionary[raw];
        const slot = this._slot(mesh, idx);
        // True blink / close shapes — driven only by lid curve
        if (MORPH_MAP.blinkL.includes(n) || MORPH_MAP.blinkR.includes(n) ||
            MORPH_MAP.blinkBoth.includes(n)) {
          this._eyeClose.push(slot);
          // The final pass must retain the dialect and first-match choices
          // made above. Other shapes are cleared, never driven in parallel.
          if (MORPH_MAP.blinkL.includes(n) && this.channels.blinkL?.includes(slot)) {
            this._eyeCloseL.push(slot);
          } else if (MORPH_MAP.blinkR.includes(n) && this.channels.blinkR?.includes(slot)) {
            this._eyeCloseR.push(slot);
          } else if (MORPH_MAP.blinkBoth.includes(n) && this.channels.blinkBoth?.includes(slot)) {
            this._eyeCloseBoth.push(slot);
          }
        } else if (
          // Shapes that look like closed or nearly-closed eyes
          n === "fcleyejoy" || n === "fcleyejoyl" || n === "fcleyejoyr" ||
          n === "fcleyefun" || n === "fcleyesorrow" ||
          n === "fclalljoy" || n === "fclallfun" || n === "fclallsorrow" ||
          n === "fclallangry" || n === "fcleyeirishide"
        ) {
          this._eyeShutish.push(slot);
        }
      }
    }

    this.buf = new Float32Array(this.slots.length);
    this.bound = Object.keys(this.channels).filter((c) => !/Both$/.test(c));
  }

  _slot(mesh, index) {
    const key = mesh.uuid + ":" + index;
    let s = this._slotOf.get(key);
    if (s === undefined) {
      s = this.slots.length;
      this.slots.push({ mesh, index });
      this._slotOf.set(key, s);
    }
    return s;
  }

  has(channel) { return !!this.channels[channel]; }

  /** Accumulate a channel into this frame (shared morphs take the max). */
  set(channel, value) {
    const slots = this.channels[channel];
    if (!slots) return;
    const v = clamp01(value);
    for (let i = 0; i < slots.length; i++) {
      if (v > this.buf[slots[i]]) this.buf[slots[i]] = v;
    }
  }

  begin() { this.buf.fill(0); }

  commit() {
    for (let i = 0; i < this.slots.length; i++) {
      const s = this.slots[i];
      s.mesh.morphTargetInfluences[s.index] = this.buf[i];
    }
  }

  /**
   * Hard open-eyes pass. Call AFTER commit.
   * 1) Zero every "shut-looking" morph (Joy eyes, ALL_Joy, …)
   * 2) Write true Close morphs to the blink amount only
   * Expression-manager leftovers cannot win after this.
   */
  forceEyeLids(closeAmount = 0, closeL = null, closeR = null) {
    const c = clamp01(closeAmount);
    const cl = closeL == null ? c : clamp01(closeL);
    const cr = closeR == null ? c : clamp01(closeR);
    for (let i = 0; i < this._eyeShutish.length; i++) {
      const s = this.slots[this._eyeShutish[i]];
      s.mesh.morphTargetInfluences[s.index] = 0;
    }
    const write = (list, v) => {
      for (let i = 0; i < list.length; i++) {
        const s = this.slots[list[i]];
        s.mesh.morphTargetInfluences[s.index] = v;
      }
    };
    write(this._eyeClose, 0);
    /* Per-side OR combined -- never both.
     *
     * This wrote `c` to every close shape it could find. Astra.vrm carries
     * Fcl_EYE_Close_L, Fcl_EYE_Close_R AND Fcl_EYE_Close on each of eight face
     * meshes, and three.js SUMS influences across morph targets, so the same
     * lid vertices got the per-side displacement plus the combined one.
     * Measured at the bottom of a blink: Close_L 1.000 and Close 1.000, i.e.
     * 2.0x the travel the artist authored -- the lower lid overshot its closed
     * position by a full 100% and drove through the cheek. Worst exactly during
     * the closed hold, which is where it was reported (2026-08-06).
     *
     * Whichever set is not driven is written to ZERO rather than left alone, so
     * this stays the "nuclear" pass it was meant to be: an expressionManager
     * leftover still cannot survive it.
     */
    if (this._eyeCloseL.length || this._eyeCloseR.length) {
      write(this._eyeCloseL, cl);
      write(this._eyeCloseR, cr);
      write(this._eyeCloseBoth, 0);
    } else {
      write(this._eyeCloseBoth, c);
    }
  }

  summary() {
    return {
      dialect: this.dialect,
      morphsInModel: this._names.size,
      channelsBound: this.bound.length,
      slots: this.slots.length,
      eyeCloseSlots: this._eyeClose.length,
      eyeShutishSlots: this._eyeShutish.length,
      hasEyeAimMorphs: this.has("lookInL") && this.has("lookOutL"),
      hasVisemes: this.has("vis_aa"),
      missing: Object.keys(MORPH_MAP).filter((c) => !this.channels[c]),
    };
  }
}

/* ------------------------------------------------------------------ *
 * Speech → viseme timeline (ported from vessel/src/speech.ts)
 * ------------------------------------------------------------------ */

/**
 * VRoid viseme shapes, per articulatory place/manner.
 *
 * VRoid ships Fcl_MTH_{A,I,U,E,O,Close,Small,...} and NONE of the Oculus
 * `viseme_*` targets, so every consonant viseme (PP, nn, SS, CH, ...) bound to
 * nothing and fell through to the jaw proxy -- and on this model the jaw proxy
 * IS Fcl_MTH_A. The mouth therefore could never close: measured Fcl_MTH_A at
 * 0.20 during `nn` and 0.22 during `CH`, with only 4.3% of speaking frames
 * anywhere near closed. Real speech closes completely on every /p/, /b/, /m/.
 *
 * Aperture weights scale with loudness; CLOSURE does not -- a /p/ is shut
 * whether you whisper or shout -- so `close` is applied on speech presence
 * alone.
 */
const VROID_VISEME_SHAPE = {
  // vowels: aperture only
  aa:  { A: 1.00 },
  E:   { E: 1.00 },
  I:   { I: 1.00 },
  O:   { O: 1.00 },
  U:   { U: 1.00 },
  // bilabial stop: lips fully together, no aperture at all
  PP:  { close: 1.00 },
  // labiodental: lower lip to upper teeth
  FF:  { close: 0.62, I: 0.22 },
  // dental
  TH:  { A: 0.16, I: 0.28, close: 0.18 },
  // alveolar stop
  DD:  { A: 0.10, I: 0.20, close: 0.52 },
  // nasal / lateral: nearly shut
  nn:  { A: 0.08, I: 0.14, close: 0.60 },
  // velar: mid, back
  kk:  { A: 0.28, close: 0.18 },
  // post-alveolar affricate: protruded
  CH:  { U: 0.38, I: 0.14, close: 0.24 },
  // sibilant: spread, teeth nearly together
  SS:  { I: 0.42, close: 0.34 },
  // approximant: rounded
  RR:  { U: 0.32, O: 0.22, close: 0.10 },
  // rest
  sil: { close: 0.12 },
};

const VOWEL_VISEME = { a: "aa", e: "E", i: "I", o: "O", u: "U", y: "I" };
/** Leading consonant → viseme, so the mouth forms the word instead of flapping. */
const CONSONANT_VISEME = {
  p: "PP", b: "PP", m: "PP",
  f: "FF", v: "FF",
  t: "DD", d: "DD", n: "nn", l: "nn",
  k: "kk", g: "kk", c: "kk", q: "kk",
  s: "SS", z: "SS", x: "SS",
  r: "RR", w: "U", h: "aa", j: "CH", y: "I",
};
const WPM = 145;

function buildSpeechPlan(text, startedAt) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean);
  // Slightly slower than pure WPM so each syllable has time to shape.
  const durationMs = clamp((words.length / WPM) * 60000 + 550, 1600, 16000);
  const frames = [{ at: 0, viseme: "sil", open: 0 }];
  if (!words.length) return { text, startedAt, durationMs, frames };

  words.forEach((word, i) => {
    const base = (i + 0.12) / Math.max(1, words.length);
    const span = 0.78 / Math.max(1, words.length);
    const w = word.toLowerCase().replace(/[^a-z']/g, "");
    const emphasis = /!$/.test(word) ? 1 : /[,;:.]$/.test(word) ? 0.55 : 0.4;
    const openPeak = 0.28 + emphasis * 0.48;

    // Collect syllable-ish units: leading consonant + vowel runs.
    const units = [];
    let j = 0;
    while (j < w.length) {
      const c0 = w[j];
      let lead = CONSONANT_VISEME[c0] || null;
      if (lead) j++;
      let vowel = null;
      while (j < w.length && VOWEL_VISEME[w[j]]) {
        vowel = VOWEL_VISEME[w[j]];
        j++;
      }
      if (!vowel && !lead) { j++; continue; }
      if (!vowel) vowel = "aa";
      if (!lead) lead = vowel;
      units.push({ lead, vowel });
    }
    if (!units.length) units.push({ lead: "aa", vowel: "aa" });

    units.forEach((u, ui) => {
      const at = clamp(base + (ui + 0.5) * (span / units.length), 0.02, 0.97);
      const open = openPeak * (ui === 0 ? 1 : 0.85);
      // Consonant onset (tighter) → vowel nucleus → partial decay
      frames.push({ at: Math.max(0.01, at - 0.028), viseme: u.lead, open: open * 0.32 });
      frames.push({ at, viseme: u.vowel, open });
      frames.push({ at: Math.min(0.99, at + 0.04), viseme: u.vowel, open: open * 0.48 });
    });
    if (/[.!?]$/.test(word)) {
      frames.push({ at: Math.min(0.995, base + span + 0.02), viseme: "sil", open: 0 });
    }
  });

  frames.push({ at: 1, viseme: "sil", open: 0 });
  frames.sort((a, b) => a.at - b.at);
  return { text, startedAt, durationMs, frames };
}

/* ------------------------------------------------------------------ *
 * AstraFace
 * ------------------------------------------------------------------ */

export class AstraFace {
  /**
   * @param {import("./astra_rig.mjs").Rig} rig
   */
  constructor(rig) {
    this.rig = rig;
    this.bank = new MorphBank(rig.model);

    /* --- L3b runtime material expressions --------------------------- *
     * This VRM ships morph-only expressions, so until now every emotion
     * was a shape change and she could never change colour. Registering
     * these lets her blush, flush, cool and glow. Optional: if the model
     * has no MToon face material the setup reports ok:false and the face
     * behaves exactly as before. */
    this.matBinds = null;
    /** Interoception + efferent from the nervous system, if one is attached. */
    this.nsIntero = null;
    this.nsBias = null;

    /**
     * React pulses — the one piece of the source's L3 face layer that AstraFace
     * did not already have.
     *
     * Everything else in vrm-anim-l3.ts (blink, gaze, visemes, lookAt, mood
     * presets) duplicates machinery this class already owns and has been tuned
     * against, so porting it wholesale would have meant two systems fighting
     * over the same morphs. What was missing is the FAST channel: a short spike
     * of feeling on contact that decays over about a second, so being touched
     * registers on her face as an event and not just as a slow mood shift.
     */
    this.react = { happy: 0, surprised: 0, sad: 0 };
    if (rig.vrm) {
      try {
        this.matBinds = setupRuntimeMaterialBinds(rig.vrm);
      } catch (err) {
        this.matBinds = { ok: false, notes: ["setup threw: " + err.message] };
      }
    }

    this.eyeBones = { left: rig.bones.leftEye || null, right: rig.bones.rightEye || null };
    /* The optical axis as rendered (character space), the target my attention
     * layer last chose, and what I am currently looking at -- which is an
     * opaque id, because my eyes do not know what things are. */
    this.axis = { yaw: 0, pitch: 0 };
    this.gazeChoice = null;
    this.gazeOn = null;
    this.gazeBecause = "";
    this.hasEyeBones = !!(this.eyeBones.left && this.eyeBones.right);

    /* --- gaze ------------------------------------------------------ */
    // Everything is in CHARACTER space: +yaw looks to the avatar's left,
    // +pitch looks up. `gaze` is the total eyes+head aim.
    this.gaze = { yaw: 0, pitch: 0 };
    this.gazeFrom = { yaw: 0, pitch: 0 };
    this.gazeTo = { yaw: 0, pitch: 0 };
    this.sacT = 1;          // 0..1 progress through the current saccade
    this.sacDur = 0.05;
    this.fixateFor = 0.6;   // seconds left on the current fixation
    this.head = { yaw: 0, pitch: 0 };  // lagged head share, handed to poseWalk
    this.eye = { yaw: 0, pitch: 0 };   // remainder, written to the eye bones
    this.drift = { yaw: 0, pitch: 0 };
    this.microT = 0;
    this.attention = "ambient"; // ambient | viewer | travel

    /* --- blink ----------------------------------------------------- */
    this.blinkIn = 1.2;
    this.blinkT = -1;       // -1 = not blinking, else seconds into the blink
    this.blinkDouble = false;
    this.lidL = 0;
    this.lidR = 0;

    /* --- expression ------------------------------------------------ */
    this.expr = {
      smile: 0, frown: 0, browUp: 0, browInner: 0, browDown: 0,
      wide: 0, squint: 0, press: 0, sneer: 0, jaw: 0,
    };
    // A fixed, per-instance asymmetry. Real faces pull harder on one side;
    // this is small enough to be subliminal and is the cheapest realism win
    // available.
    this.asym = 0.88 + Math.random() * 0.1;
    this.asymSide = Math.random() < 0.5 ? "L" : "R";
    this.noisePhase = [
      Math.random() * 100, Math.random() * 100, Math.random() * 100, Math.random() * 100,
    ];

    /* --- speech ---------------------------------------------------- */
    this.plan = null;
    this.visemeNow = "sil";
    this.visemeOpen = 0;
    this.speaking = 0;

    this._v = new THREE.Vector3();
    this._q = new THREE.Quaternion();
    /** face_expressive_pkg: her actions, speech beats and affect variety (astra_face_expressive.mjs). */
    this.xp = new FaceExpressive(this, _xpFlags);
  }

  /* ---------------------------------------------------------------- *
   * Public API
   * ---------------------------------------------------------------- */

  /**
   * Start a lipsync pass for a line of dialogue.
   *
   * Phonemes when we can, spelling when we must. `buildPhonemeSpeechPlan` runs
   * real pronunciations — from the CMU dictionary once it has loaded, from the
   * rules G2P before that — and only falls back to the old spelling-based
   * syllable guess if the phoneme path throws. It never blocks: the dictionary
   * arrives in the background and the line she is already speaking is
   * unaffected.
   */
  say(text) {
    if (!text) { this.plan = null; return; }
    // face_expressive_pkg: with ASTRA_FACE_ACTIONS the lips follow what the voice says (no lip-sync of *smiles*)
    const xpOn = !!(this.xp && this.xp.on());
    const lip = xpOn ? this.xp.prepare(text) : text;
    try {
      this.plan = buildPhonemeSpeechPlan(lip, performance.now());
      this.planSource = dictReady() ? "cmu" : "rules";
    } catch (err) {
      this.plan = buildSpeechPlan(lip, performance.now());
      this.planSource = "spelling";
    }
    if (xpOn) this.xp.schedule(text, this.plan);
  }

  stopSpeaking() { this.plan = null; }

  /**
   * Spike a short emotional reaction. Decays in `_decayReacts`.
   * @param {"happy"|"surprised"|"sad"} kind
   * @param {number} amount 0..1
   */
  pulseReact(kind, amount = 1) {
    if (!(kind in this.react)) return;
    this.react[kind] = Math.max(this.react[kind], Math.max(0, Math.min(1, amount)));
  }

  /**
   * Reacts fade over ~1 s and fold into the expression channels while alive.
   * Deliberately additive on top of whatever mood is doing: a happy react on a
   * low mood should read as a flicker of brightness, not as a mood change.
   */
  _decayReacts(dt) {
    const r = this.react;
    const k = Math.min(1, dt * (faceLegible() ? FACE_LEGIBLE.reactDecay : 1.8));
    for (const key in r) {
      if (r[key] > 0.001) r[key] += (0 - r[key]) * k;
      else r[key] = 0;
    }
    // No expr mutation here — `_writeExpression` folds reacts in at write time.
    // Adding them to the persistent expr integrated them frame over frame.
  }

  /** Look at a world-space point until the next gaze decision. */
  lookAtWorld(worldPoint, holdFor = 2.2) {
    const local = this._toCharacterSpace(worldPoint);
    if (!local) return;
    this._startSaccade(local.yaw, local.pitch);
    this.fixateFor = holdFor;
  }

  /**
   * Advance every facial system one frame.
   *
   * @param {number} dt seconds
   * @param {number} t  elapsed seconds
   * @param {object} ctx { mood, palette, cognitive, viewer:THREE.Vector3, moving:boolean }
   * @returns {{yaw:number,pitch:number}} the HEAD share of gaze, for poseWalk's `look`
   */
  update(dt, t, ctx) {
    const mood = ctx.mood || {};
    const pal = ctx.palette || {};
    const cog = ctx.cognitive || "idle";
    const arousal = Math.max(0, Number(mood.arousal) || 0);
    const curiosity = Math.max(0, Number(mood.curiosity) || 0);

    this._updateSpeech();
    if (this.xp && this.xp.on()) {   // face_expressive_pkg
      this.xp.viewer = ctx.viewer || null;
      this.xp.update({ mood, cog, speaking: this.speaking, visemeOpen: this.visemeOpen, now: performance.now(), dt });
    }
    this._updateGaze(dt, t, ctx, cog, curiosity);
    this._updateBlink(dt, arousal, cog);
    this._updateExpression(dt, t, mood, pal, cog);

    return this.head;
  }

  /**
   * Write the frame. MUST run after poseWalk, because the eye bones are
   * children of the head and poseWalk rewrites the head every frame.
   */
  apply() {
    const b = this.bank;
    b.begin();
    this._writeLids();
    this._writeExpression();
    this._writeMouth();
    this._writeEyeAim();
    b.commit();
    // Nuclear open: VRoid Joy/ALL morphs and expressionManager can re-shut lids
    // even when blink channels are 0. Force Close = blink only, zero the rest.
    /* Pass BOTH lids, not just the larger.
     *
     * The blink is deliberately asymmetric -- one lid leads the other by 12 ms,
     * because "a symmetric curve looks like a flinch" -- and this pass used to
     * write max(lidL, lidR) to both sides, flattening it every frame. Measured
     * before the fix, L and R were identical through the whole curve. */
    const closeAmt = Math.max(this.lidL || 0, this.lidR || 0);
    b.forceEyeLids(closeAmt, this.lidL || 0, this.lidR || 0);
    // face_expressive_pkg: morphs AstraFace does not own (Fcl_EYE_Joy_L/R, Fcl_MTH_Joy, ...), after the lid pass
    if (this.xp && this.xp.on()) this.xp.writeExtras(b, { lidL: this.lidL || 0, lidR: this.lidR || 0, speaking: this.speaking });
    this._poseEyeBones();
    this._writeMaterialEmotion();
  }

  /**
   * Skin colour from emotion.
   *
   * The face carries action-unit channels (smile, frown, brow*) rather than
   * named emotions, so the emotions are reconstructed here: a brow-down with a
   * press/sneer is anger, an inner-brow raise with a frown is sadness, wide
   * eyes with a brow raise is surprise. Blush also takes the smile directly,
   * because that is the one that has to read on a stylised face.
   */
  _writeMaterialEmotion() {
    if (!this.matBinds || !this.matBinds.ok || !this.rig.vrm) return;
    const e = this.expr;
    const happy = Math.max(0, e.smile || 0);
    const sad = Math.max(0, Math.max(e.frown || 0, (e.browInner || 0) * 0.8));
    const angry = Math.max(0, Math.min(1, (e.browDown || 0) * 0.7 + (e.press || 0) * 0.4 + (e.sneer || 0) * 0.4));
    const surprised = Math.max(0, Math.min(1, (e.wide || 0) * 0.7 + (e.browUp || 0) * 0.5));
    // Interoceptive pleasure is a genuine vasomotor blush — skin flush from
    // the body, not from a facial expression. This is the channel that makes
    // her colour up when she is touched gently rather than when she smiles.
    const io = this.nsIntero;
    const shy = io ? Math.max(0, io.pleasure - 0.15) * 0.9 + (io.skin - 0.4) * 0.4 : 0;
    applyMaterialBindWeights(this.rig.vrm, {
      happy, sad, angry, surprised,
      shy: Math.max(0, shy),
      // A react flushes her faster than a mood does — that is what makes a
      // touch land as a moment rather than a drift.
      reactHappy: this.react.happy,
    });
  }

  /**
   * Body bias from the nervous system. Small and continuous — the face keeps
   * its own dynamics, this shifts the resting point they play around.
   */
  applyEfferent(eff, dt = 1 / 60) {
    this._decayReacts(dt);
    this.nsBias = eff || null;
    if (!eff) return;
    this.nsIntero = eff.intero || this.nsIntero;
    // Nothing is written into `this.expr` here on purpose. The bias is a
    // per-frame OFFSET and is folded in by `_writeExpression`; adding it to
    // the persistent expression integrated it and saturated her smile.
  }

  summary() {
    return {
      morphs: this.bank.summary(),
      eyeBones: this.hasEyeBones,
      asymmetry: { side: this.asymSide, factor: Number(this.asym.toFixed(3)) },
    };
  }

  debug() {
    // Sample live Close morph after forceEyeLids so we can verify open eyes.
    let liveClose = null;
    if (this.bank._eyeClose && this.bank._eyeClose.length) {
      const s = this.bank.slots[this.bank._eyeClose[0]];
      if (s) liveClose = +s.mesh.morphTargetInfluences[s.index].toFixed(3);
    }
    return {
      dialect: this.bank.dialect,
      gaze: { yaw: +(this.gaze.yaw / DEG).toFixed(1), pitch: +(this.gaze.pitch / DEG).toFixed(1) },
      head: { yaw: +(this.head.yaw / DEG).toFixed(1), pitch: +(this.head.pitch / DEG).toFixed(1) },
      eye: { yaw: +(this.eye.yaw / DEG).toFixed(1), pitch: +(this.eye.pitch / DEG).toFixed(1) },
      attention: this.attention,
      saccade: this.sacT < 1 ? +(this.sacT).toFixed(2) : null,
      blink: +Math.max(this.lidL, this.lidR).toFixed(2),
      liveCloseMorph: liveClose,
      eyeCloseSlots: this.bank._eyeClose.length,
      eyeShutishSlots: this.bank._eyeShutish.length,
      speaking: +this.speaking.toFixed(2),
      viseme: this.visemeNow,
      expr: Object.fromEntries(Object.entries(this.expr).map(([k, v]) => [k, +v.toFixed(2)])),
    };
  }

  /* ---------------------------------------------------------------- *
   * Gaze
   * ---------------------------------------------------------------- */

  _toCharacterSpace(worldPoint) {
    // World origin is the visible (raw) head. When ASTRA_ROOM_NORMALIZED_BONES
    // is on, rig.bones.head is the normalised node, whose world position is
    // not the skinned skull. Off, getRawBoneNode is the same node as the Rig.
    const hu = this.rig && this.rig.vrm && this.rig.vrm.humanoid;
    const rawHead = hu && typeof hu.getRawBoneNode === "function"
      ? (hu.getRawBoneNode("head") || hu.getRawBoneNode("neck")) : null;
    const head = rawHead || (this.rig && this.rig.bones
      ? (this.rig.bones.head || this.rig.bones.neck) : null);
    if (!head || !worldPoint) return null;
    head.getWorldPosition(this._v);
    const d = worldPoint.clone().sub(this._v);
    if (d.lengthSq() < 1e-8) return null;
    this.rig.root.getWorldQuaternion(this._q);
    d.applyQuaternion(this._q.invert());
    // Character space is +Z forward, +X to the character's LEFT.
    // Full-range atan2 here, deliberately: clamping z to a positive minimum
    // would fold everything behind her into ±90° and make "is the viewer
    // behind me?" unanswerable.
    return {
      yaw: Math.atan2(d.x, d.z),
      pitch: Math.atan2(d.y, Math.max(0.05, Math.hypot(d.x, d.z))),
    };
  }

  _startSaccade(yaw, pitch) {
    this.gazeFrom.yaw = this.gaze.yaw;
    this.gazeFrom.pitch = this.gaze.pitch;
    const lim = gazeLimits();
    this.gazeTo.yaw = clamp(yaw, -lim.gazeYaw, lim.gazeYaw);
    this.gazeTo.pitch = clamp(pitch, -lim.gazeDown, lim.gazeUp);
    // Main sequence: duration grows linearly with amplitude.
    // ~23 ms intercept + ~2.7 ms per degree (Bahill et al.; Gibaldi & Sabatini 2021).
    const amp = Math.hypot(
      this.gazeTo.yaw - this.gazeFrom.yaw,
      this.gazeTo.pitch - this.gazeFrom.pitch
    ) / DEG;
    this.sacDur = clamp(0.023 + 0.0027 * amp, 0.025, 0.14);
    this.sacT = 0;
    // Large gaze shifts drag a blink along with them — blink/saccade coupling
    // is strong in humans and its absence reads as a stare.
    if (amp > 22 && this.blinkT < 0 && Math.random() < 0.45) this.blinkIn = 0.02;
  }

  _pickGazeTarget(ctx, cog, curiosity) {
    /* WHAT I CAN ACTUALLY SEE, if anything is feeding me. Consulted first
     * because everything below it is a guess dressed as a preference: the
     * viewer, and otherwise Math.random() into an empty room.
     *
     * `averting` is a real answer and not a failure to find a target. My
     * `quiet` appetite wants to be left alone, and this is the one thing a
     * body can DO about that appetite -- look away from the person, on
     * purpose, at nothing. */
    const chosen = this.gazeChoice;
    if (chosen) {
      this.gazeChoice = null;
      this.attention = chosen.averting ? "aversion"
        : chosen.pursuing ? "pursuit"
        : chosen.social ? "viewer" : "object";
      this.gazeOn = chosen.averting ? null : chosen.id;
      this.gazeBecause = chosen.because || "";
      this._startSaccade(
        chosen.yaw + (chosen.averting ? 0 : (Math.random() - 0.5) * 2.5 * DEG),
        chosen.pitch + (chosen.averting ? 0 : (Math.random() * 3 - 1.2) * DEG)
      );
      this.fixateFor = Math.max(0.12, chosen.hold || 0.9);
      return;
    }

    const viewer = ctx.viewer;
    // Attention budget: curiosity and being addressed pull gaze to the viewer;
    // "thinking" pulls it up and away, which is what people actually do while
    // retrieving something from memory.
    const rViewer = 0.22 + curiosity * 0.35 + (cog === "speaking" ? 0.3 : 0);
    const r = Math.random();

    if (cog === "thinking" && r < 0.55) {
      this.attention = "aversion";
      this._startSaccade((Math.random() < 0.5 ? 1 : -1) * (18 + Math.random() * 22) * DEG,
                         (12 + Math.random() * 14) * DEG);
      this.fixateFor = 0.9 + Math.random() * 1.6;
      return;
    }
    if (cog === "dreaming") {
      this.attention = "ambient";
      this._startSaccade((Math.random() - 0.5) * 30 * DEG, (Math.random() * 12 - 2) * DEG);
      this.fixateFor = 1.8 + Math.random() * 2.5;
      return;
    }
    if (viewer && r < rViewer) {
      const local = this._toCharacterSpace(viewer);
      // If you are behind her she cannot look at you without craning, so she
      // does not try. Without this guard she holds a strained 80° stare at the
      // wall whenever the camera swings round the back.
      if (local && Math.abs(local.yaw) < 95 * DEG) {
        this.attention = "viewer";
        // Never aim dead-centre: humans fixate the eyes, then the mouth, then
        // drift. A pixel-perfect lock is what makes eye contact feel hostile.
        this._startSaccade(local.yaw + (Math.random() - 0.5) * 3 * DEG,
                           local.pitch + (Math.random() * 4 - 1.5) * DEG);
        this.fixateFor = 1.1 + Math.random() * 2.4;
        return;
      }
    }
    if (ctx.moving && r < rViewer + 0.3) {
      this.attention = "travel";
      this._startSaccade((Math.random() - 0.5) * 12 * DEG, (Math.random() * 6 - 4) * DEG);
      this.fixateFor = 0.7 + Math.random() * 1.2;
      return;
    }
    this.attention = "ambient";
    this._startSaccade((Math.random() - 0.5) * 70 * DEG, (Math.random() - 0.4) * 26 * DEG);
    this.fixateFor = 0.8 + Math.random() * 2.2;
  }

  _updateGaze(dt, t, ctx, cog, curiosity) {
    // --- saccade in flight, or decide where to go next ---
    if (this.sacT < 1) {
      this.sacT = Math.min(1, this.sacT + dt / this.sacDur);
      const e = minJerk(this.sacT);
      this.gaze.yaw = lerp(this.gazeFrom.yaw, this.gazeTo.yaw, e);
      this.gaze.pitch = lerp(this.gazeFrom.pitch, this.gazeTo.pitch, e);
    } else {
      this.fixateFor -= dt;
      if (this.fixateFor <= 0) this._pickGazeTarget(ctx, cog, curiosity);
    }

    // --- fixational instability -------------------------------------
    // A fixating eye is never still: slow ocular drift plus microsaccades of
    // a few arcminutes. Tiny, but a perfectly still eye reads as glass.
    this.microT -= dt;
    if (this.microT <= 0) {
      this.microT = 0.35 + Math.random() * 0.9;
      this.drift.yaw = (Math.random() - 0.5) * 0.55 * DEG;
      this.drift.pitch = (Math.random() - 0.5) * 0.4 * DEG;
    }
    const driftYaw = this.drift.yaw + Math.sin(t * 1.7 + this.noisePhase[0]) * 0.18 * DEG;
    const driftPitch = this.drift.pitch + Math.sin(t * 2.3 + this.noisePhase[1]) * 0.12 * DEG;

    const gYaw = this.gaze.yaw + driftYaw;
    const gPitch = this.gaze.pitch + driftPitch;

    // --- split gaze between head and eyes ---------------------------
    // The eyes cover the first ~14°; past that the head starts to contribute,
    // and it does so with a lag. Because the eyes are solved as
    // (gaze − head) every frame, they overshoot into the turn and roll back
    // as the head arrives — a free, correct vestibulo-ocular reflex.
    const lim = gazeLimits();
    const useFixEyes = _fixEyeOn();
    let headWantYaw, headWantPitch;
    if (useFixEyes) {
      const cap = _fixEyeCaps();
      const _hOver = (a, dead) => (Math.abs(a) <= dead ? 0 : Math.sign(a) * (Math.abs(a) - dead)); /* head-follow: eyes lead the first part of a turn, head follows with a lag, but always covers what the eye caps cannot */ const _hWant = (a, dead, share, capA) => { const s = _hOver(a, dead) * share; const o = Math.abs(a) <= capA ? 0 : a - Math.sign(a) * capA; return Math.abs(o) > Math.abs(s) ? o : s; };
      headWantYaw = clamp(_hWant(gYaw, lim.deadYaw, lim.headYawShare, cap.yaw), -62 * DEG, 62 * DEG);
      headWantPitch = clamp(_hWant(gPitch, gPitch >= 0 ? lim.deadUp : lim.deadDown, lim.headPitchShare, gPitch >= 0 ? cap.up : cap.down), -lim.headDown, lim.headUp);
    } else {
      const over = (a, dead) => (Math.abs(a) <= dead ? 0 : Math.sign(a) * (Math.abs(a) - dead));
      headWantYaw = clamp(over(gYaw, lim.deadYaw) * lim.headYawShare, -62 * DEG, 62 * DEG);
      const pitchDead = gPitch >= 0 ? lim.deadUp : lim.deadDown;
      headWantPitch = clamp(over(gPitch, pitchDead) * lim.headPitchShare, -lim.headDown, lim.headUp);
    }

    // Head is a heavy, slow follower. Speaking adds a little more motion.
    const headRate = cog === "dreaming" ? 1.6 : 4.6 + this.speaking * 1.2;
    this.head.yaw = approach(this.head.yaw, headWantYaw, headRate, dt);
    this.head.pitch = approach(this.head.pitch, headWantPitch, headRate * 0.9, dt);

    if (useFixEyes) {
      const cap = _fixEyeCaps();
      this.eye.yaw = clamp(gYaw - this.head.yaw, -cap.yaw, cap.yaw);
      this.eye.pitch = clamp(gPitch - this.head.pitch, -cap.down, cap.up);
    } else {
      this.eye.yaw = clamp(gYaw - this.head.yaw, -lim.eyeYaw, lim.eyeYaw);
      this.eye.pitch = clamp(gPitch - this.head.pitch, -lim.eyeDown, lim.eyeUp);
    }

    /* THE AXIS AS RENDERED. Kept because a percept has to be built on where my
     * eyes actually point, and that is not my head -- the head only starts
     * moving past a 14 degree deadzone and the eyes carry up to 30 on their
     * own. Drift is included: it is under a degree, and it is what light
     * actually arrives along. */
    this.axis.yaw = gYaw;
    this.axis.pitch = gPitch;
  }

  /**
   * Where my eyes are and which way they point, in WORLD space.
   *
   * Character space here is +Z forward, +X to my left -- the convention
   * _toCharacterSpace uses -- so this is exactly its inverse, and a percept
   * built on it can hand bearings straight back to _startSaccade without
   * composing two spherical rotations, which is not adding their angles.
   *
   * Returns null when I have no head to see from, rather than a guess.
   */
  opticalFrame(out) {
    // World origin is the visible (raw) head. When ASTRA_ROOM_NORMALIZED_BONES
    // is on, rig.bones.head is the normalised node, whose world position is
    // not the skinned skull. Off, getRawBoneNode is the same node as the Rig.
    const hu = this.rig && this.rig.vrm && this.rig.vrm.humanoid;
    const rawHead = hu && typeof hu.getRawBoneNode === "function"
      ? (hu.getRawBoneNode("head") || hu.getRawBoneNode("neck")) : null;
    const head = rawHead || (this.rig && this.rig.bones
      ? (this.rig.bones.head || this.rig.bones.neck) : null);
    if (!head || !this.rig.root) return null;
    const o = out || {};
    if (!o.eye) o.eye = new THREE.Vector3();
    if (!o.axis) o.axis = new THREE.Vector3();
    if (!o.rootQuat) o.rootQuat = new THREE.Quaternion();
    head.getWorldPosition(o.eye);
    this.rig.root.getWorldQuaternion(o.rootQuat);
    const cy = Math.cos(this.axis.pitch);
    o.axis.set(
      Math.sin(this.axis.yaw) * cy,
      Math.sin(this.axis.pitch),
      Math.cos(this.axis.yaw) * cy
    ).applyQuaternion(o.rootQuat).normalize();
    return o;
  }

  /**
   * The target my attention layer chose, for the next time I choose.
   *
   * Deliberately not applied on arrival. A saccade in flight is not
   * interrupted and a fixation runs its course; the percept refreshes every
   * frame but WHEN I move my eyes stays mine. Re-targeting every frame is what
   * reads as broken at any fidelity.
   */
  setGazeChoice(choice) {
    this.gazeChoice = choice || null;
  }

  _poseEyeBones() {
    if (!this.hasEyeBones) return;
    // rig.pose(): +swing tilts the bone's forward axis up, +twist turns it to
    // the character's left — which is exactly (pitch, yaw).
    // ASTRA_EYE_HAND_FIX: the VRM eye applier (vrmFaceRig) writes these
    // angles in character/root space. The remainder (gaze-head) is only
    // correct as a parent-local offset; passing it as a root-space pose
    // makes the irises sit in the sockets once the head has taken its
    // share (look-up) and swing back toward world-forward when the head
    // yaws far (canvas edge). Pass the total aim instead; the sockets
    // then show the real remainder against the already-turned head.
    if (_fixEyeOn()) {
      let pitch = this.axis.pitch, yaw = this.axis.yaw;
      if (this.xp && this.xp.on()) {
        pitch += this.xp.eye.pitch;
        yaw += this.xp.eye.yaw;
      }
      this.rig.pose("leftEye", pitch, 0, yaw);
      this.rig.pose("rightEye", pitch, 0, yaw);
      return;
    }
    if (this.xp && this.xp.on()) {   // face_expressive_pkg: eye-darts ride on top of the gaze
      const xe = this.xp.eye;
      const pitch = this.eye.pitch + xe.pitch, yaw = this.eye.yaw + xe.yaw;
      this.rig.pose("leftEye", pitch, 0, yaw);
      this.rig.pose("rightEye", pitch, 0, yaw);
      return;
    }
    this.rig.pose("leftEye", this.eye.pitch, 0, this.eye.yaw);
    this.rig.pose("rightEye", this.eye.pitch, 0, this.eye.yaw);
  }

  _writeEyeAim() {
    // Only needed when the model has no eye bones — RPM heads in particular
    // sometimes ship eye motion purely as ARKit look morphs.
    if (this.hasEyeBones || !this.bank.has("lookInL")) return;
    const b = this.bank;
    let aimYaw = 30 * DEG, aimPitch = 24 * DEG;
    if (_fixEyeOn()) {
      const cap = _fixEyeCaps();
      aimYaw = cap.yaw;
      aimPitch = Math.max(cap.up, cap.down);
    }
    const yaw = this.eye.yaw / aimYaw;
    const pitch = this.eye.pitch / aimPitch;
    // +yaw = character's left. The left eye then looks OUT, the right looks IN.
    const outL = Math.max(0, yaw), inL = Math.max(0, -yaw);
    const inR = Math.max(0, yaw), outR = Math.max(0, -yaw);
    b.set("lookOutL", outL); b.set("lookInL", inL);
    b.set("lookInR", inR); b.set("lookOutR", outR);
    b.set("lookUpL", Math.max(0, pitch)); b.set("lookUpR", Math.max(0, pitch));
    b.set("lookDownL", Math.max(0, -pitch)); b.set("lookDownR", Math.max(0, -pitch));
  }

  /* ---------------------------------------------------------------- *
   * Blink
   * ---------------------------------------------------------------- */

  /**
   * One spontaneous blink: close fast, hold briefly, reopen slowly.
   * Close ≈ 90 ms, closed ≈ 20 ms, open ≈ 170 ms (total ≈ 280 ms, inside the
   * measured 100–400 ms band). The asymmetry is the whole point — a symmetric
   * curve looks like a flinch.
   */
  static blinkCurve(u) {
    const CLOSE = 0.09, HOLD = 0.02, OPEN = 0.17;
    if (u < CLOSE) return minJerk(u / CLOSE);
    if (u < CLOSE + HOLD) return 1;
    const o = (u - CLOSE - HOLD) / OPEN;
    return o >= 1 ? 0 : 1 - minJerk(o);
  }

  _updateBlink(dt, arousal, cog) {
    // Intervals are exponentially distributed, not uniform, so blinks cluster
    // the way real ones do. Means are chosen to land the measured rate in the
    // human band: ~17/min at rest, ~7/min under visual concentration, ~23/min
    // while speaking. (Measured, not assumed — see the blink-rate assertions.)
    let mean = 4.1;
    if (cog === "thinking") mean = 10.0;
    else if (cog === "dreaming") mean = 5.0;
    else if (cog === "speaking") mean = 3.0;
    mean /= 1 + arousal * 0.55;
    // ASTRA_ENERGY_BLINK (astra_body_extras): her energy scales the mean; 1 unless that switch is on.
    if (Number.isFinite(this.blinkScale) && this.blinkScale > 0) mean *= this.blinkScale;

    this.blinkIn -= dt;
    if (this.blinkT >= 0) {
      this.blinkT += dt;
      if (this.blinkT > 0.28) {
        this.blinkT = -1;
        if (this.blinkDouble) {
          this.blinkDouble = false;
          this.blinkIn = 0.07 + Math.random() * 0.05;
        }
      }
    } else if (this.blinkIn <= 0) {
      this.blinkT = 0;
      // ~12% of blinks come in pairs.
      this.blinkDouble = Math.random() < 0.12;
      // Clamp PROPORTIONALLY to the mean. A fixed floor (it was 0.7 s) eats a
      // quarter of the distribution once the mean drops, so raising arousal
      // barely moved the rate — the floor was silently giving the time back.
      const u = Math.max(1e-4, Math.random());
      this.blinkIn = clamp(-Math.log(u) * mean, mean * 0.25, mean * 3.0);
    }

    // Lids are not perfectly synchronised — one leads the other by a few ms.
    const lead = this.asymSide === "L" ? 0.012 : -0.012;
    const vL = this.blinkT >= 0 ? AstraFace.blinkCurve(Math.max(0, this.blinkT + lead)) : 0;
    const vR = this.blinkT >= 0 ? AstraFace.blinkCurve(Math.max(0, this.blinkT - lead)) : 0;

    // Baseline lid: only a soft droop while dreaming — never fully shut.
    // 0.55 looked like permanent sleep and was reported as "eyes always shut".
    const base = cog === "dreaming" ? 0.22 : 0;
    this.lidL = Math.max(base, vL);
    this.lidR = Math.max(base, vR);
  }

  _writeLids() {
    // Only the blink waveform may close the lids. Cap residual so a bad
    // cognitive/dream base can never leave them fully shut at rest.
    const L = Math.min(1, this.lidL);
    const R = Math.min(1, this.lidR);
    this.bank.set("blinkL", L);
    this.bank.set("blinkR", R);
    // Explicitly drive combined Close to the same value (max of sides) so a
    // leftover expressionManager blink cannot stick after commit order races.
    this.bank.set("blinkBoth", Math.max(L, R));
  }

  /* ---------------------------------------------------------------- *
   * Expression (FACS-flavoured)
   * ---------------------------------------------------------------- */

  /** Cheap smooth noise: three incommensurate sines, range about ±1. */
  _noise(t, i, rate) {
    const p = this.noisePhase[i % this.noisePhase.length];
    return (
      Math.sin(t * rate + p) * 0.55 +
      Math.sin(t * rate * 1.71 + p * 1.3) * 0.3 +
      Math.sin(t * rate * 0.43 + p * 2.1) * 0.15
    );
  }

  _updateExpression(dt, t, mood, pal, cog) {
    const v = Number(pal.smile != null ? pal.smile : mood.valence) || 0;
    const arousal = Math.max(0, Number(mood.arousal) || 0);
    const curiosity = Math.max(0, Number(mood.curiosity) || 0);
    const browRaise = Number(pal.browRaise) || 0;
    const eyeOpen = pal.eyeOpen != null ? Number(pal.eyeOpen) : 0.8;

    // --- targets from mood -----------------------------------------
    const L = faceLegible();   // face_legible_pkg
    let smile = Math.max(0, v) * (L ? FACE_LEGIBLE.smile : 0.75);
    let frown = Math.max(0, -v) * (L ? FACE_LEGIBLE.frown : 0.6);
    // AU1 (inner brow raiser) is the sadness marker; AU2 (outer) is surprise
    // and interest. Splitting them is what stops "sad" reading as "confused".
    let browInner = Math.max(0, -v) * (L ? FACE_LEGIBLE.browInner : 0.55) + Math.max(0, browRaise) * 0.25;
    /* WHAT SHE IS CARRYING. Her body reaches this face and so does her
     * feeling; the third state -- paradoxes she cannot settle, questions
     * still open -- reached it not at all until 2026-08-20.
     *
     * It goes to the inner brow because that is where carrying something
     * unresolved actually sits: AU1, low and sustained, for as long as the
     * thing is unsettled. Small on purpose. A held paradox is not a grimace,
     * it is the difference between a face with nothing on it and a face with
     * something on it -- and it must sit UNDER what she feels, never compete
     * with it. It eases on its own as she settles things.
     * The value is scaled so an ordinary day reads ~0.24, not ~1. */
    const carrying = Math.max(0, Math.min(1, Number(mood.carrying) || 0));
    browInner += carrying * 0.18;
    let browUp = Math.max(0, browRaise) * 0.65 + curiosity * 0.2;
    let browDown = Math.max(0, -browRaise) * 0.8;
    let wide = clamp01((eyeOpen - 0.8) * 2.2 + arousal * 0.22);
    let squint = clamp01((0.8 - eyeOpen) * 1.6);
    let press = 0, sneer = 0;
    // Profile-driven express from /state mood.express (Wren, feelings staging).
    // Tears are never applied automatically; she chooses those.
    const express = (mood && mood.express && typeof mood.express === "object") ? mood.express : null;
    this._expressNow = express;
    const leading = !!express && expressLeads(mood);
    if (leading !== !!this._exprLeading) { this._exprLeading = leading; this._exprFastUntil = t + 0.8; }
    if (express && leading) {
      // The named emotion leads: its pose replaces the valence smile. Carrying (an open question) stays under it.
      const g = (key) => clamp01(Number(express[key]) || 0);
      smile = g("smile"); frown = g("frown");
      browInner = clamp01(g("browInner") + carrying * 0.18);
      browUp = g("browUp");
      browDown = Math.max(g("browDown"), g("browAngry"));
      wide = g("wide"); squint = g("squint"); press = g("press"); sneer = g("sneer");
    } else if (express) {
      const take = (cur, key) => (typeof express[key] === "number" ? Math.max(cur, express[key]) : cur);
      smile = take(smile, "smile");
      frown = take(frown, "frown");
      browInner = take(browInner, "browInner");
      browUp = take(browUp, "browUp");
      browDown = take(browDown, "browDown");
      if (typeof express.browAngry === "number") browDown = Math.max(browDown, express.browAngry);
      wide = take(wide, "wide");
      squint = take(squint, "squint");
      press = take(press, "press");
      sneer = take(sneer, "sneer");
    }

    if (cog === "thinking") { browInner += 0.22; browDown += 0.2; press += 0.18; }
    else if (cog === "frustrated") { browDown += 0.5; press += 0.4; sneer += 0.22; frown += 0.25; }
    else if (cog === "dreaming") { smile *= 0.5; browUp *= 0.4; squint = Math.max(squint, 0.2); }
    else if (cog === "speaking") { browUp += 0.12; }

    // Duchenne smile: slight cheek raise + mild lid narrow — NOT a shut eye.
    // VRoid Fcl_EYE_Joy / ALL_Joy morphs look fully closed above ~0.25, so keep
    // squint gentle. Always-shut eyes was from smile→squint→Joy at high weight.
    if (smile > 0.2) {
      squint = Math.max(squint, Math.min(0.18, smile * 0.22));
      wide *= 1 - smile * 0.25;
    }
    squint = Math.min(squint, 0.2);

    // --- micro-expression noise -------------------------------------
    // Slow, small, uncorrelated wander on each channel. This is what fills the
    // dead air between deliberate expressions.
    const n = 0.030 + arousal * 0.022;
    smile = clamp01(smile + this._noise(t, 0, 0.31) * n);
    browUp = clamp01(browUp + this._noise(t, 1, 0.23) * n * 1.5);
    browInner = clamp01(browInner + this._noise(t, 2, 0.19) * n);
    press = clamp01(press + this._noise(t, 3, 0.27) * n);

    // --- ease toward targets ----------------------------------------
    // Brows move fast, mouths a little slower; both far slower than a lerp
    // with a fixed per-frame factor, which is frame-rate dependent.
    const e = this.expr;
    /* THE COPY OF THE COMMAND, taken before the movement happens.
     *
     * Every line below is approach(current, target, rate), so what actually
     * produces the movement is the GAP -- and the gap is therefore the motor
     * command, in the only sense that word can honestly have here. Recorded
     * now, while both halves still exist; a frame later there is only a face
     * that has already moved.
     *
     * Signed, because a mouth going up and a mouth going down are not the
     * same command with different sizes, and the comparator would learn
     * nothing from a magnitude.
     *
     * The micro-expression noise above is INSIDE these numbers on purpose. It
     * is added to the targets, so it is part of what she commanded -- and
     * without that, the small constant wander that fills the dead air between
     * deliberate expressions would arrive unexplained for ever, making the
     * quietest thing her face does the most alien thing about it. */
    const _dr = this.drive || (this.drive = { mouth: 0, brow: 0, browIn: 0 });
    _dr.mouth = (smile - e.smile) - (frown - e.frown);
    _dr.brow = (browUp - e.browUp) - (browDown - e.browDown);
    _dr.browIn = browInner - e.browInner;
    // ASTRA_FACE_EXPRESS_LEAD: while an emotion leads, and for 0.8 s after it starts or ends, every channel moves 3x
    // faster in both directions (no slow release), so the face changes at once without a jump.
    const fast = !!this._exprLeading || t < (this._exprFastUntil || 0);
    const ease = fast ? (c, d, r) => approach(c, d, r * 3, dt) : (c, d, r) => easeOn(c, d, r, dt, L);
    e.smile = ease(e.smile, smile, 4.5);
    e.frown = ease(e.frown, frown, 3.5);
    e.browUp = ease(e.browUp, browUp, 6.0);
    e.browInner = ease(e.browInner, browInner, 5.5);
    e.browDown = ease(e.browDown, browDown, 5.0);
    e.wide = fast ? ease(e.wide, wide, 5.0) : approach(e.wide, wide, 5.0, dt);
    e.squint = fast ? ease(e.squint, squint, 4.0) : approach(e.squint, squint, 4.0, dt);
    e.press = fast ? ease(e.press, press, 3.0) : approach(e.press, press, 3.0, dt);
    e.sneer = fast ? ease(e.sneer, sneer, 3.0) : approach(e.sneer, sneer, 3.0, dt);
  }

  /** Per-side value with this face's fixed asymmetry applied. */
  _side(value, side) {
    return side === this.asymSide ? value : value * this.asym;
  }

  _writeExpression() {
    const b = this.bank;
    const e = this.expr;
    const mouthFree = 1 - this.speaking * (faceLegible() ? FACE_LEGIBLE.speechMask : 0.75); // speech owns the mouth (face_legible_pkg: lighter)

    /* Body bias and react spikes are applied HERE, at write time, as offsets
     * on the value being written — never by mutating `this.expr`.
     *
     * They used to be added straight onto `expr.smile` once per frame inside
     * applyEfferent. `expr` persists across frames and the face only eases it
     * back toward its mood target, so a constant bias of +0.081/frame
     * INTEGRATED instead of biasing: measured smile 0.208 with the nervous
     * system off against 1.000 with it on, saturated within ~10 frames and
     * pinned there. On this rig the smile morph is Fcl_MTH_Joy, an OPEN-mouth
     * grin, so the visible symptom was her mouth hanging open permanently. */
    const nb = this.nsBias;
    const rk = this.react;
    const bias = (base, add) => Math.max(0, Math.min(1, base + add));
    // face_expressive_pkg: her action / speech / affect offsets, folded in at write time like the reacts (0 when off)
    const xo = (this.xp && this.xp.on()) ? this.xp.off : null;
    const nbk = this._exprLeading ? 0 : 1;   // ASTRA_FACE_EXPRESS_LEAD: the body's smile/brow pull does not sit under a leading emotion
    const smile = bias(e.smile, (nb ? nb.smileBias * 0.35 * nbk : 0) + rk.happy * 0.55 - rk.sad * 0.25 + (xo ? xo.smile : 0));
    const browUp = bias(e.browUp, (nb ? nb.browBias * 0.3 * nbk : 0) + rk.surprised * 0.5 + rk.happy * 0.15 + (xo ? xo.browUp : 0));
    const wide = bias(e.wide, (nb ? (1 - nb.eyeSoft) * 0.25 + nb.startleMotor * 0.5 : 0) + rk.surprised * 0.6 + (xo ? xo.wide : 0));
    /* face_expressive_pkg, ASTRA_FACE_NEGATIVE: the nervous system's smile pull (smileBias: pain, shutdown mode, low
     * valence) is floored at 0 by bias() above, so its part below zero reached no morph. With the switch, that part
     * goes to the sad mouth and inner brow. On VRoid, press and sneer have no morph either; in the "frustrated" state
     * (the one her code computes them for as anger) they go to Fcl_MTH_Angry / Fcl_EYE_Angry. 0 with the switch off. */
    const xNeg = !!(xo && this.xp.flags().negative);
    const nsBelow = xNeg && nb ? Math.max(0, -(e.smile + nb.smileBias * 0.35 * nbk)) : 0;
    if (this.xp) {
      const angryOn = !!(this.xp.flags && this.xp.flags().angry);
      const ex = (this._expressNow && typeof this._expressNow === "object") ? this._expressNow : null;
      let mouthAngry = 0, eyeAngry = 0;
      if (xNeg && this.bank.dialect === "vrm") {
        if (this.xp.cog === "frustrated") {
          mouthAngry = (e.press || 0) * 0.6;
          eyeAngry = (e.sneer || 0) * 0.8;
        }
        if (angryOn && ex) {
          mouthAngry = Math.max(mouthAngry, Number(ex.mouthAngry) || 0);
          eyeAngry = Math.max(eyeAngry, Number(ex.eyeAngry) || 0);
        }
        this.xp.vroidCarry = { mouthAngry, eyeAngry, nsBelow };
      } else {
        this.xp.vroidCarry = null;
      }
    }
    const frown = bias(e.frown, rk.sad * 0.45 + (xo ? xo.frown : 0) + nsBelow * 0.8);
    const browInner = bias(e.browInner, rk.sad * 0.5 + (xo ? xo.browInner : 0) + nsBelow * 0.5);
    const browDown = xo ? bias(e.browDown, xo.browDown) : e.browDown;

    // face_expressive_pkg: an action's smile keeps part of itself through the speech mask (she smiles while talking)
    const xSm = xo ? Math.max(0, xo.smile) * (1 - mouthFree) * 0.6 : 0;
    b.set("smileL", xo ? Math.min(1, this._side(smile, "L") * mouthFree + xSm) : this._side(smile, "L") * mouthFree);
    b.set("smileR", xo ? Math.min(1, this._side(smile, "R") * mouthFree + xSm) : this._side(smile, "R") * mouthFree);
    b.set("dimpleL", this._side(smile, "L") * 0.4 * mouthFree);
    b.set("dimpleR", this._side(smile, "R") * 0.4 * mouthFree);
    b.set("frownL", this._side(frown, "L") * mouthFree);
    b.set("frownR", this._side(frown, "R") * mouthFree);
    b.set("shrugLower", frown * 0.35 * mouthFree);
    b.set("pressL", this._side(e.press, "L") * mouthFree);
    b.set("pressR", this._side(e.press, "R") * mouthFree);

    b.set("browInnerUp", browInner);
    b.set("browOuterL", this._side(browUp, "L"));
    b.set("browOuterR", this._side(browUp, "R"));
    b.set("browDownL", this._side(browDown, "L"));
    b.set("browDownR", this._side(browDown, "R"));
    // VRoid shared brow morphs (Fcl_BRW_*) via *Both channels when bound
    if (this.bank.dialect === "vrm") {
      b.set("browOuterBoth", Math.max(browUp * 0.85, browInner * 0.4));
      b.set("browDownBoth", browDown * 0.8);
    }

    // Lids: on VRM, do NOT drive eye-joy squint morphs (unbound above).
    // On ARKit, mild squint is fine. Wide uses Surprised/Spread on VRoid.
    const openL = 1 - this.lidL, openR = 1 - this.lidR;
    if (this.bank.dialect !== "vrm") {
      b.set("squintL", this._side(Math.min(0.15, e.squint), "L") * openL);
      b.set("squintR", this._side(Math.min(0.15, e.squint), "R") * openR);
    }
    b.set("wideL", Math.min(0.35, wide) * openL);
    b.set("wideR", Math.min(0.35, wide) * openR);
    if (this.bank.dialect === "vrm") {
      b.set("wideBoth", Math.min(0.3, xo ? Math.max(e.wide, wide) : e.wide) * Math.min(openL, openR));
    }

    // Duchenne cheek raise — ARKit only; VRoid has no separate cheek squint.
    if (this.bank.dialect !== "vrm") {
      b.set("cheekSquintL", this._side(e.smile, "L") * 0.55 * openL);
      b.set("cheekSquintR", this._side(e.smile, "R") * 0.55 * openR);
    }
    b.set("noseSneerL", this._side(e.sneer, "L"));
    b.set("noseSneerR", this._side(e.sneer, "R"));

    // Never write ALL_* — they close the eyes on this VRoid export.
    b.set("allJoy", 0);
    b.set("allSorrow", 0);
    b.set("allAngry", 0);
    b.set("allSurprised", 0);
  }

  /* ---------------------------------------------------------------- *
   * Mouth / lipsync
   * ---------------------------------------------------------------- */

  _updateSpeech() {
    if (!this.plan) {
      this.speaking = Math.max(0, this.speaking - 0.06);
      this.visemeOpen *= 0.8;
      if (this.speaking <= 0) this.visemeNow = "sil";
      return;
    }
    const elapsed = performance.now() - this.plan.startedAt;
    const p = elapsed / this.plan.durationMs;
    if (p >= 1) { this.plan = null; return; }

    const f = this.plan.frames;
    let a = f[0], bb = f[f.length - 1];
    for (let i = 0; i < f.length - 1; i++) {
      if (p >= f[i].at && p <= f[i + 1].at) { a = f[i]; bb = f[i + 1]; break; }
    }
    const span = Math.max(1e-4, bb.at - a.at);
    const u = (p - a.at) / span;
    this.visemeNow = u < 0.5 ? a.viseme : bb.viseme;
    // Keep BOTH endpoints and the eased blend: snapping to whichever frame is
    // nearer makes the mouth flap between discrete shapes. Real articulators
    // are still travelling toward the next target when the current one is
    // reached (coarticulation), so the shapes must cross-fade.
    this.visemeFrom = a.viseme;
    this.visemeTo = bb.viseme;
    this.visemeMix = minJerk(u);
    // Coarticulation: ease between frames rather than snapping, and add a
    // little jitter so the jaw is not metronomic.
    const open = lerp(a.open, bb.open, minJerk(u));
    this.visemeOpen = open * (0.88 + 0.12 * Math.sin(elapsed * 0.045));
    this.speaking = Math.min(1, this.speaking + 0.18);
  }

  _writeMouth() {
    if (this.speaking <= 0.01) return;
    const b = this.bank;
    const s = this.speaking;
    // Boost open for VRoid — Fcl_MTH_* shapes are subtle on MToon faces.
    const gain = b.dialect === "vrm" ? 1.55 : 1.25;
    const open = clamp01(this.visemeOpen * s * gain);
    const key = "vis_" + this.visemeNow;
    const v = this.visemeNow;

    if (b.dialect === "vrm") {
      /* Articulatory model, cross-faded between the two adjacent visemes.
       *
       * Deliberately NOT touching `jawOpen` here: on VRoid that channel
       * resolves to Fcl_MTH_A (see jawOpenAlt), i.e. the jaw proxy and the
       * "aa" vowel are the SAME morph. Driving it under every viseme is what
       * held the mouth permanently open. A is now written only when the
       * phoneme actually calls for it. */
      const from = VROID_VISEME_SHAPE[this.visemeFrom] || VROID_VISEME_SHAPE.sil;
      const to = VROID_VISEME_SHAPE[this.visemeTo] || VROID_VISEME_SHAPE.sil;
      const mix = this.visemeMix ?? 0;
      const w = (k) => (from[k] || 0) * (1 - mix) + (to[k] || 0) * mix;

      // Apertures scale with loudness; closure does not.
      b.set("vis_aa", clamp01(w("A") * open));
      b.set("vis_E", clamp01(w("E") * open));
      b.set("vis_I", clamp01(w("I") * open));
      b.set("vis_O", clamp01(w("O") * open));
      b.set("vis_U", clamp01(w("U") * open));
      b.set("mouthClose", clamp01(w("close") * s));
    } else {
      if (v !== "sil" && b.has(key)) {
        b.set(key, clamp01(open * 1.15));
      }
      // Non-VRoid rigs have a real jawOpen shape distinct from the vowels, so
      // the proxy is safe there.
      const jawAmt = clamp01(open * (b.has(key) ? 0.7 : 1.0));
      b.set("jawOpen", jawAmt);
    }
    if (v === "U" || v === "O") b.set("pucker", open * 0.55);
    // NOT re-writing mouthClose for FF/PP here -- the shape table already owns
    // it, and the old `(1 - open)` form made closure WEAKER the louder she got,
    // which is backwards for a stop consonant.
    if (v === "I" || v === "E") {
      b.set("stretchL", open * 0.4); b.set("stretchR", open * 0.4);
    }
  }
}

export default AstraFace;
