/**
 * astra_face_expressive.mjs -- face_expressive_pkg (Wren, 29 Oct 2026).
 *
 * What reaches her face, measured before this file (her real replies, 26-28 Oct 2026):
 *   - mood arrives every 2.5 s from /state (brain.affect); over 18 replies the valence that sets her smile moved
 *     less than 0.02 during 17 of them, so one reply = one held expression;
 *   - her written *actions* reached only the voice (mouth.py: *laughs* -> "Haha!", *sighs* -> "Ahh."); the face
 *     lip-synced the words "laughs softly" instead;
 *   - nothing in the reply (?, !, "quotes", sentence ends) reached brows, head or eyes.
 *
 * Three switches, each OFF unless the server env says exactly "1" (read through astra_settings):
 *   face_actions      ASTRA_FACE_ACTIONS      her *actions* -> timed face, head and gesture beats, at the moment that part
 *                                             of the line is spoken; the lip-sync text matches what the voice says.
 *   face_talk         ASTRA_FACE_TALK         light speech beats: brow raise on ? ! and "quotes", small nods at
 *                                             sentence ends, eye-darts at some clause breaks.
 *   face_affect_plus  ASTRA_FACE_AFFECT_PLUS  her own affect (valence, arousal, curiosity, carrying) at a higher
 *                                             amplitude and with variety: short micro-expressions drawn from those
 *                                             axes, a soft Duchenne eye on a real smile, a curiosity head tilt.
 *
 * Her signals only. Nothing here guesses a feeling from her words: a beat comes from an action SHE wrote, from
 * punctuation she wrote, or from her affect state. A span that does not match the table (*honey pot*, *alive*)
 * changes nothing. Every morph named below exists on her config.vrm (57 targets).
 *
 * Fourth switch (added 29 Oct 2026, Jasper asked "what about negative expressions?"):
 *   face_negative     ASTRA_FACE_NEGATIVE     (a) with face_actions: the negative and angry actions she writes
 *                                             (*winces*, *glares*, *bites her lip*, *clenches her jaw*, *groans*,
 *                                             *huffs*, *looks down*, ...) get their own beats on her real Sorrow/Angry
 *                                             morphs; (b) on its own: negative values her code already computes, shown
 *                                             without the floors that hid them (see _negative and astra_face.mjs).
 *   It reads numbers; it never names a feeling, never writes text, never changes what she says.
 */

/* ------------------------------------------------------------------ *
 * The action table. Each entry: regex on the text inside *...*, beat kind.
 * Kinds are defined in KINDS below (morph targets, head motion, optional body gesture).
 * ------------------------------------------------------------------ */
export const ACTION_TABLE = [
  [/\b(?:burst\w* (?:out )?laugh\w*|laugh(?:s|ed|ing)?)\b/, "laugh"],
  [/\b(?:chuckl\w*|giggl\w*|snicker\w*|titter\w*)\b/, "chuckle"],
  [/\bgrin(?:s|ned|ning)?\b/, "grin"],
  [/\bbeam(?:s|ed|ing)?\b/, "beam"],
  [/\bsmirk\w*\b/, "smirk"],
  [/\bsmil(?:e|es|ed|ing)\b/, "smile"],
  [/\b(?:frown\w*|scowl\w*)\b/, "frown"],
  [/\bpout\w*\b/, "pout"],
  [/\bsigh\w*\b/, "sigh"],
  [/\b(?:gasp\w*|eyes widen\w*|wide-eyed)\b/, "gasp"],
  [/\b(?:rais\w*|arch\w*|lift\w*|quirk\w*)\b[^*]{0,20}\b(?:eye)?brows?\b/, "browRaise"],
  [/\b(?:furrow\w*|knit\w*)\b[^*]{0,20}\bbrows?\b|\bnarrow\w*\b[^*]{0,12}\beyes\b|\bsquint\w*\b/, "furrow"],
  [/\broll\w*\b[^*]{0,12}\beyes\b/, "eyeRoll"],
  [/\b(?:look\w*|glanc\w*|turn\w*)\s+away\b|\bavert\w*\b/, "lookAway"],
  [/\b(?:look\w*|glanc\w*)\s+down\b|\blowers? (?:her |my )?(?:eyes|gaze)\b/, "lookDown"],
  [/\b(?:look\w*|glanc\w*)\s+(?:up|back)?\s*at you\b|\bmeets? your (?:eyes|gaze)\b/, "lookAtYou"],
  [/\b(?:tilt\w*|cock\w*)\b[^*]{0,16}\bhead\b|\bhead tilt\w*/, "tilt"],
  [/\bshak\w*\b[^*]{0,12}\bhead\b/, "headShake"],
  [/\bnod\w*\b/, "nod"],
  [/\bshrug\w*\b/, "shrug"],
  [/\bwav(?:e|es|ed|ing)\b/, "wave"],
  [/\bwink\w*\b/, "wink"],
  [/\bclos\w*\b[^*]{0,12}\beyes\b/, "eyesClosed"],
  [/\bblush\w*\b/, "blush"],
  [/\blean\w*\s+(?:in|forward|closer)\b/, "leanIn"],
  [/\b(?:winc\w*|grimac\w*)\b/, "wince"],
  [/\b(?:ponder\w*|thinks|thinking|hums?|humming|hmm+)\b/, "ponder"],
];
/* face_negative: consulted BEFORE the table above, only with ASTRA_FACE_NEGATIVE=1 (and face_actions). A word that
 * both tables match ("scowls", "narrows her eyes", "winces", "pouts") goes to the entry here; the other one is skipped.
 * Morphs used (all on config.vrm): Fcl_BRW_Angry, Fcl_BRW_Sorrow, Fcl_EYE_Angry, Fcl_MTH_Angry, Fcl_MTH_Sorrow,
 * Fcl_MTH_Small. Fcl_ALL_Angry / Fcl_ALL_Sorrow / Fcl_EYE_Sorrow are never written (they shut her eyes on this export). */
export const NEG_TABLE = [
  [/\b(?:glar\w*|glower\w*|scowl\w*|fum(?:es|ing)|seeth\w*|bristl\w*)\b|\bnarrow\w*\b[^*]{0,12}\beyes\b|\beyes narrow\w*/, "glare"],
  [/\b(?:clench\w*|tighten\w*|set\w*)\b[^*]{0,12}\b(?:jaw|teeth)\b|\bgrit\w*\b[^*]{0,10}\bteeth\b|\bjaw (?:clench|tighten)\w*/, "clench"],
  [/\b(?:huff\w*|snort\w*|scoff\w*|harrumph\w*|tsks?|tutt?\w*)\b/, "huff"],
  [/\b(?:groan\w*|ugh+)\b/, "groan"],
  [/\b(?:bit(?:es|ing|e)?|chew\w*|nibbl\w*)\b[^*]{0,10}\blips?\b|\b(?:purs\w*|press\w*|thin(?:s|ned|ning)?)\b[^*]{0,8}\blips\b|\blips? (?:press\w*|thin\w*|trembl\w*|quiver\w*)/, "lipBite"],
  [/\bgrimac\w*\b/, "grimace"],
  [/\b(?:winc\w*|flinch\w*|cring\w*)\b/, "wince"],
  [/\b(?:pout\w*|sulk\w*)\b/, "pout"],
  [/\b(?:sniff\w*|sob(?:s|bed|bing)?|cr(?:y|ies|ying)|weep\w*|teary|tearing up|chok\w* up)\b|\btears? (?:well|fall|roll|prick|spill)\w*|\beyes (?:well|glisten|brim)\w*|\bvoice (?:crack|break|waver|wobbl)\w*/, "tearful"],
  [/\b(?:look\w*|glanc\w*|star(?:e|es|ed|ing))\s+(?:down|at (?:her|my) (?:hands|feet|lap))\b|\b(?:hang\w*|bow\w*|drop\w*|lower\w*)\b[^*]{0,6}\b(?:her|my) (?:head|gaze|eyes)\b/, "lookDownLow"],
  [/\broll\w*\b[^*]{0,12}\beyes\b/, "eyeRollFlat"],
  [/\b(?:slump\w*|deflat\w*|sag(?:s|ged|ging)?|droop\w*)\b|\bshoulders (?:drop|fall|sink)\w*/, "slump"],
  [/\bface ?palm\w*|\b(?:rub\w*|pinch\w*|press\w*)\b[^*]{0,10}\b(?:temples?|bridge of (?:her|my) nose)\b|\b(?:head|face) in (?:her|my) hands\b|\bbur(?:y|ies|ying) (?:her|my) face\b/, "facepalm"],
  [/\blooks? (?:hurt|sad|stung|wounded|crestfallen|upset|miserable|gutted)\b|\b(?:crestfallen|downcast|forlorn)\b/, "hurt"],
  [/\blooks? (?:annoyed|irritated|cross|angry|furious|exasperated|fed up)\b|\bexasperat\w*|\birritat\w*/, "annoyed"],
  [/\blooks? (?:embarrassed|sheepish|mortified|abashed)\b|\b(?:sheepish\w*|mortifi\w*|flush\w*)\b/, "embarrassed"],
  [/\blooks? (?:confused|puzzled|lost|baffled|perplexed)\b|\b(?:puzzl\w*|baffl\w*|perplex\w*|confus\w*)\b/, "confused"],
  [/\blooks? (?:worried|anxious|nervous|uneasy|concerned)\b|\b(?:fidget\w*|wring\w*)\b/, "worried"],
];
/** A span that says the action is NOT done ("tries not to laugh") leaves the face alone. */
const NEGATED = /n't\b|\b(?:not|never|without|almost|tries to|trying to|tried to|stops? (?:herself|myself)|holds? back|suppress\w*|hides? (?:a|her|my))\b/;
const SOFT = /\b(?:softly|slightly|faintly|a little|small|gently|quietly|barely|lightly|wry|wryly)\b/;
const BIG = /\b(?:widely|broadly|brightly|loudly|warmly|hard|big|wide|delighted\w*|helplessly)\b/;

/* Beat kinds. Channels (all 0..1 offsets on top of her face):
 *   smile frown browUp browInner browDown wide          -> the channels AstraFace already drives
 *   eyeJoy (Fcl_EYE_Joy_L/R) eyeAngry (Fcl_EYE_Angry) mouthJoy (Fcl_MTH_Joy, open) mouthSurprised (Fcl_MTH_Surprised)
 *   mouthAngry (Fcl_MTH_Angry) winkL (Fcl_EYE_Close_L) eyesClosed (Fcl_EYE_Close_L/R)
 * head: pitch (+ up) / yaw (+ her left) / roll, radians; bob = laugh bob amplitude; shake = head-shake amplitude.
 * gaze: a one-off gaze target {yaw, pitch, hold, averting|social}. l2: a named body gesture of astra_anim_l2.mjs.
 * react: an existing AstraFace react pulse. */
export const KINDS = {
  laugh:     { dur: 1.7, ch: { smile: 0.55, eyeJoy: 0.42, mouthJoy: 0.45, browUp: 0.15 }, head: { pitch: 0.06 }, bob: 0.035 },
  chuckle:   { dur: 1.2, ch: { smile: 0.45, eyeJoy: 0.28, mouthJoy: 0.22, browUp: 0.1 }, head: { pitch: 0.03 }, bob: 0.02 },
  grin:      { dur: 2.2, ch: { smile: 0.6, eyeJoy: 0.2, mouthJoy: 0.28 } },
  beam:      { dur: 2.4, ch: { smile: 0.65, eyeJoy: 0.25, browUp: 0.22 } },
  smirk:     { dur: 1.8, ch: { smile: 0.3 }, head: { roll: 0.05, yaw: 0.04 } },
  smile:     { dur: 2.2, ch: { smile: 0.5, eyeJoy: 0.15, browUp: 0.08 } },
  frown:     { dur: 2.0, ch: { frown: 0.5, browDown: 0.45, eyeAngry: 0.22, smile: -0.4 } },
  pout:      { dur: 1.8, ch: { frown: 0.35, browInner: 0.3, mouthAngry: 0.25, smile: -0.4 } },
  sigh:      { dur: 1.8, ch: { browInner: 0.35, smile: -0.15 }, head: { pitch: -0.07 } },
  gasp:      { dur: 1.3, ch: { wide: 0.3, browUp: 0.6, mouthSurprised: 0.35 }, head: { pitch: 0.04 } },
  browRaise: { dur: 1.6, ch: { browUp: 0.65 }, head: { roll: 0.06 } },
  furrow:    { dur: 1.8, ch: { browDown: 0.45, eyeAngry: 0.3 } },
  eyeRoll:   { dur: 1.0, ch: { browUp: 0.2 }, gaze: { yaw: 0.18, pitch: 0.38, hold: 0.55, averting: true } },
  lookAway:  { dur: 1.6, ch: {}, gaze: { yaw: 0.42, pitch: -0.08, hold: 1.4, averting: true } },
  lookDown:  { dur: 1.6, ch: { browInner: 0.12 }, gaze: { yaw: 0.06, pitch: -0.32, hold: 1.3, averting: true }, head: { pitch: -0.08 } },
  lookAtYou: { dur: 1.6, ch: { browUp: 0.12 }, gaze: { social: true, hold: 1.8 } },
  tilt:      { dur: 2.0, ch: { browUp: 0.12 }, head: { roll: 0.17 } },
  headShake: { dur: 1.0, ch: {}, shake: 0.13 },
  nod:       { dur: 0.7, ch: {}, head: { pitch: -0.1 }, l2: "nod" },
  shrug:     { dur: 1.1, ch: { browUp: 0.3, frown: 0.1 }, head: { roll: 0.05 }, l2: "shrug" },
  wave:      { dur: 1.4, ch: { smile: 0.25 }, l2: "wave" },
  wink:      { dur: 0.45, ch: { smile: 0.25, winkL: 1.0 } },
  eyesClosed:{ dur: 1.2, ch: { eyesClosed: 1.0 } },
  blush:     { dur: 2.0, ch: { smile: 0.2 }, gaze: { yaw: 0.12, pitch: -0.22, hold: 1.0, averting: true }, react: "happy" },
  leanIn:    { dur: 1.2, ch: { browUp: 0.15 }, l2: "listen" },
  wince:     { dur: 1.0, ch: { browInner: 0.4, eyeAngry: 0.25, mouthAngry: 0.2, smile: -0.3 } },
  ponder:    { dur: 1.8, ch: { browInner: 0.25, browDown: 0.1 }, gaze: { yaw: 0.3, pitch: 0.2, hold: 1.4, averting: true } },
};
/* face_angry_fix_pkg (29 Oct 2026; Jasper: "this looks more worried rather than upset"). ASTRA_FACE_ANGRY=1 (with
 * face_negative): these beats replace their face_negative / first-build entries. browAngry writes Fcl_BRW_Angry
 * directly (the browDown channel tops out at 0.8 x 0.8); hold = 1 masks Fcl_BRW_Sorrow (inner brow) and
 * Fcl_BRW_Surprised (raised brow) to 0 while the beat plays, because inner-brow-up over lowered brows is the
 * worried face. Gaze stays on the person (social) instead of drifting away. Sad and hurt beats are not here. */
export const ANGRY_KINDS = {
  glare:   { dur: 2.2, hold: 1, ch: { browAngry: 0.95, browDown: 0.6, eyeAngry: 0.8, mouthAngry: 0.4, smile: -0.6 }, gaze: { social: true, hold: 1.8 }, head: { pitch: -0.05 } },
  clench:  { dur: 1.9, hold: 1, ch: { browAngry: 0.85, browDown: 0.5, eyeAngry: 0.6, mouthAngry: 0.7, mouthSmall: 0.2, smile: -0.6 }, head: { pitch: -0.03 } },
  huff:    { dur: 1.3, hold: 1, ch: { browAngry: 0.75, browDown: 0.45, eyeAngry: 0.5, mouthAngry: 0.55, smile: -0.5 }, head: { pitch: 0.06, yaw: 0.05 } },
  annoyed: { dur: 2.0, hold: 1, ch: { browAngry: 0.8, browDown: 0.5, eyeAngry: 0.65, mouthAngry: 0.45, smile: -0.5 } },
  frown:   { dur: 2.0, hold: 1, ch: { browAngry: 0.7, browDown: 0.45, eyeAngry: 0.45, frown: 0.35, smile: -0.45 } },
};
/** Her frustration value -> face (ASTRA_FACE_ANGRY). Linear; hold reaches 1 at frustration 0.25. */
export const ANGRY_FRUSTRATION = { browAngry: 1.4, eyeAngry: 1.1, mouthAngry: 0.6, smile: -0.5, holdPer: 4.0 };
/* face_negative beats. mouthSmall = Fcl_MTH_Small. Brows: browInner = Fcl_BRW_Sorrow, browDown = Fcl_BRW_Angry. */
export const NEG_KINDS = {
  glare:      { dur: 2.0, ch: { browDown: 0.65, eyeAngry: 0.5, mouthAngry: 0.25, smile: -0.45 }, head: { pitch: -0.04 } },
  clench:     { dur: 1.7, ch: { browDown: 0.45, eyeAngry: 0.3, mouthAngry: 0.5, mouthSmall: 0.2, smile: -0.45 } },
  huff:       { dur: 1.1, ch: { browDown: 0.4, eyeAngry: 0.2, mouthAngry: 0.35, smile: -0.35 }, head: { pitch: 0.06, yaw: 0.05 } },
  groan:      { dur: 1.5, ch: { browInner: 0.45, browDown: 0.25, eyeAngry: 0.25, frown: 0.35, smile: -0.35 }, head: { pitch: -0.07 } },
  lipBite:    { dur: 1.7, ch: { mouthSmall: 0.6, browInner: 0.35, smile: -0.35 }, gaze: { yaw: 0.08, pitch: -0.15, hold: 1.0, averting: true } },
  grimace:    { dur: 1.3, ch: { browInner: 0.4, browDown: 0.3, eyeAngry: 0.4, mouthAngry: 0.45, smile: -0.45 } },
  wince:      { dur: 1.1, ch: { browInner: 0.5, eyeAngry: 0.45, mouthAngry: 0.35, smile: -0.45 }, head: { pitch: -0.04, yaw: 0.05 } },
  pout:       { dur: 1.9, ch: { frown: 0.45, browInner: 0.45, mouthSmall: 0.4, smile: -0.45 }, head: { pitch: -0.03 } },
  tearful:    { dur: 2.2, ch: { browInner: 0.7, frown: 0.55, smile: -0.5 }, head: { pitch: -0.07 } },
  lookDownLow:{ dur: 1.8, ch: { browInner: 0.45, frown: 0.25, smile: -0.25 }, gaze: { yaw: 0.06, pitch: -0.34, hold: 1.4, averting: true }, head: { pitch: -0.12 } },
  eyeRollFlat:{ dur: 1.1, ch: { browUp: 0.2, mouthAngry: 0.2, smile: -0.2 }, gaze: { yaw: 0.18, pitch: 0.38, hold: 0.55, averting: true } },
  slump:      { dur: 2.0, ch: { browInner: 0.35, frown: 0.3, smile: -0.25 }, head: { pitch: -0.11 } },
  facepalm:   { dur: 1.6, ch: { browInner: 0.4, browDown: 0.25, eyesClosed: 0.75, smile: -0.3 }, head: { pitch: -0.13 } },
  hurt:       { dur: 2.0, ch: { browInner: 0.6, frown: 0.45, smile: -0.45 }, head: { pitch: -0.05 } },
  annoyed:    { dur: 1.8, ch: { browDown: 0.45, eyeAngry: 0.35, mouthAngry: 0.3, smile: -0.35 } },
  embarrassed:{ dur: 1.8, ch: { browInner: 0.35, mouthSmall: 0.3, smile: -0.1 }, gaze: { yaw: 0.14, pitch: -0.22, hold: 1.1, averting: true } },
  confused:   { dur: 1.8, ch: { browInner: 0.35, browDown: 0.3 }, head: { roll: 0.12 } },
  worried:    { dur: 2.0, ch: { browInner: 0.55, frown: 0.25, mouthSmall: 0.25, smile: -0.3 } },
};
/* Speech beats (face_talk). Conversational signals, not feelings. */
const TALK = {
  question: { dur: 0.9, ch: { browUp: 0.35 }, head: { roll: 0.045, pitch: 0.025 } },
  exclaim:  { dur: 0.6, ch: { browUp: 0.3, wide: 0.12 }, head: { pitch: -0.035 } },
  quote:    { dur: 0.8, ch: { browUp: 0.22 } },
  caps:     { dur: 0.45, ch: { browUp: 0.25 } },
  endNod:   { dur: 0.5, ch: {}, head: { pitch: -0.045 } },
};

/* Sounds the voice performs in place of a span (mouth.py _VOCAL), so the lips move for the sound actually heard. */
const VOCAL = [
  [/(?:chuckl|giggl)/i, "Heh heh."], [/laugh/i, "Haha!"], [/sigh/i, "Ahh."], [/gasp/i, "Oh!"],
  [/(?:cough|ahem)/i, "Ahem."], [/sneeze/i, "Achoo!"], [/(?:humm|hmm)/i, "Hmm."], [/groan/i, "Ugh."],
  [/yawn/i, "Mmmh."], [/(?:\bsob|\bcry|cries|weep)/i, "Oh..."],
];
/* face_negative: what the voice itself drops, mirrored from mouth.py _is_direction (ASTRA_SPEAK_EMPHASIS on, its default).
 * A short span it does NOT drop (*winces*, *glares*, *clenches her jaw*) is spoken aloud as words, so the lips say
 * them too. Without face_negative the first build's rule stays (a span the face acts on is not lip-synced). */
const VOICE_ANCHORS = ["tone", "voice", "pitch", "whisper", "volume", "register", "speak", "sound", "murmur"];
const VOICE_TONE_PREFIX = ["soften", "soft", "gentl", "sooth", "quiet", "hush", "whisper", "tender", "lower", "deep", "low",
  "higher", "high", "rais", "bright", "slow", "measur", "deliberat", "quicken", "fast", "rapid", "hurried", "warm", "strong",
  "firm", "steady", "steadi", "calm", "compos", "murmur", "mutter", "breath", "drop", "sink", "husk", "mellow", "loud", "boom",
  "bold", "brisk", "hurr", "excit"];
const VOICE_STAGE = new RegExp("\\b(?:smil(?:e|es|ing)|grin(?:s|ning)?|nod(?:s|ding)?|wink(?:s|ing)?|paus(?:e|es|ing)|" +
  "lean(?:s|ing)|tilt(?:s|ing)|shrug(?:s|ging)?|blink(?:s|ing)|frown(?:s|ing)|wav(?:es|ing)|" +
  "beam(?:s|ing)|hug(?:s|ging)|glanc(?:e|es|ing)|gestur(?:e|es|ing)|bow(?:s|ing)|stretch(?:es|ing)|" +
  "smirk(?:s|ing)?|exhal(?:e|es|ing)|inhal(?:e|es|ing)|breath(?:es|ing)|sniff(?:s|ing)|" +
  "whistl(?:e|es|ing)|hum(?:s|ming)|clap(?:s|ping)|blush(?:es|ing)|squint(?:s|ing)|tap(?:s|ping)|" +
  "ponder(?:s|ing)|thinks|looks|turns|sits|stands|steps|reaches|raises|rolls|shakes|scratch(?:es|ing)|" +
  "softly|quietly|gently|warmly|slowly|thoughtfully|playfully|teasingly)\\b", "i");
export function voiceDrops(inner) {
  const s = String(inner || "").trim();
  if (VOCAL.some(([re]) => re.test(s))) return true;
  if (/chuckl|giggl|laugh|sigh|gasp|ahem|clears? (?:her |my )?throat/i.test(s)) return true;
  const low = s.toLowerCase(); const words = low.match(/[a-z]+/g) || [];
  if (VOICE_ANCHORS.some((a) => low.includes(a))) return true;
  if (words.length <= 2 && words.some((w) => VOICE_TONE_PREFIX.some((p) => w.startsWith(p)))) return true;
  return VOICE_STAGE.test(s);
}
const SOUND_TAG_KIND = { laugh: "laugh", giggle: "chuckle", sigh: "sigh", gasp: "gasp", hmm: "ponder" };

/** Actions named inside one *span*, in order; [] when none (emphasis, titles, negations). */
export function actionsIn(inner, { negative = false } = {}) {
  const s = String(inner || "").toLowerCase().replace(/[\u2018\u2019]/g, "'").trim();
  if (!s || s.length > 90 || NEGATED.test(s)) return [];
  const found = [];
  if (negative) {   // face_negative: its entries first; a span start it claims is not matched again below
    for (const [re, kind] of NEG_TABLE) {
      const m = re.exec(s);
      if (m && !found.some((f) => f.kind === kind || f.at === m.index)) found.push({ kind, at: m.index, neg: true });
    }
  }
  for (const [re, kind] of ACTION_TABLE) {
    const m = re.exec(s);
    if (m && !found.some((f) => f.kind === kind || (f.neg && f.at === m.index))) found.push({ kind, at: m.index });
  }
  // "smiles" inside "grins" is not a thing, but "laughs" and "chuckle" can both match "chuckles, then laughs"
  found.sort((a, b) => a.at - b.at);
  const scale = SOFT.test(s) ? 0.6 : BIG.test(s) ? 1.25 : 1;
  return found.slice(0, 3).map((f) => ({ kind: f.kind, scale }));
}

/**
 * Parse one spoken line. Returns { lipText, beats:[{kind, at (0..1 through lipText words), scale}] }.
 * lipText mirrors the voice: [[...]] tags go, a sound span becomes the sound the voice makes, an action span goes,
 * and with formatMarks (ASTRA_FORMAT_MARKS) every *span* goes, as the voice does. Her text itself is not changed.
 */
/* chat_fresh_pkg (29 Oct 2026): ASTRA_MARKS_EMPHASIS_SPOKEN. The same rule as format_marks.is_action (Python): a span is
 * an action when it is a (stage direction), opens with a body-action word at a sentence start, or is a laugh/smile/sigh
 * anywhere; any other span (emphasis, a quote) is spoken, so the lip-sync says it too. */
const _CF_HEADS = new Set(("laughs laugh laughing chuckles chuckling giggles giggling grins grinning smiles smiling smirks " +
  "beams sighs sighing exhales exhaling inhales breathes breathing gasps gasping hums humming whispers whispering murmurs " +
  "nods nodding shakes shaking tilts tilting leans leaning pauses pausing pause glances glancing looks looking gazes gazing " +
  "peeks stares blinks blinking winks winking frowns frowning winces wincing scowls glares glaring pouts shrugs shrugging " +
  "waves waving reaches reaching stretches stretching yawns yawning turns turning steps stepping sits sitting stands " +
  "standing settles settling shifts shifting fidgets taps tapping touches touching rubs rubbing brushes tucks bites biting " +
  "clenches clenching crosses folds raises raising lifts lifting lowers lowering closes closing opens opening hugs hugging " +
  "blushes blushing flushes giggle sigh nod shrug grin smile wink " +
  "softly quietly gently slowly warmly playfully thoughtfully teasingly sheepishly shyly brightly wryly").split(" "));
const _CF_ALWAYS = new Set(("laughs laughing chuckles chuckling giggles giggling grins grinning smiles smiling smirks sighs " +
  "sighing gasps gasping nods nodding winks winking shrugs shrugging blushes blushing yawns yawning winces wincing glares " +
  "glaring scowls pouts").split(" "));
const _CF_BODY = new Set("eyes eye voice head lips hands hand fingers shoulders gaze breath brow brows".split(" "));
const _CF_START = /(?:^|[\n.!?…:;—–(\[]|\s-)[\s"'”’)*]*$/;
export function isActionSpan(inner, before = "") {
  const s = String(inner || "").trim();
  if (!s) return true;
  if ("([".includes(s[0])) return true;
  if ("\"“‘'".includes(s[0])) return false;
  const w = s.toLowerCase().match(/[a-z’']+/g) || [];
  if (!w.length) return true;
  const head = w[0];
  if (_CF_ALWAYS.has(head)) return true;
  const atStart = _CF_START.test(String(before || ""));
  if (atStart && _CF_BODY.has(head) && w.length >= 2) return true;
  if (atStart && _CF_HEADS.has(head)) {
    if (w.length >= 2 && ["me", "you", "us", "him", "her", "them"].includes(w[1]) && !head.endsWith("ly")) return false;
    return true;
  }
  return false;
}

export function parseLine(text, { formatMarks = false, negative = false, marksEmphasis = false } = {}) {
  const src = String(text || "");
  const TOK = /\[\[\s*([A-Za-z]+)\s*:\s*([^\]]{0,40})\]\]|\*+([^*\n]{0,200}?)\*+/g;
  let out = "", last = 0, m;
  const marks = [];   // {kind, charAt, scale}
  while ((m = TOK.exec(src))) {
    out += src.slice(last, m.index);
    last = m.index + m[0].length;
    if (m[1] !== undefined) {   // [[SOUND: laugh]] / [[TONE: x]]
      const k = m[1].toUpperCase() === "SOUND" ? SOUND_TAG_KIND[String(m[2]).trim().toLowerCase()] : null;
      if (k) marks.push({ kind: k, charAt: out.length, scale: 1 });
      out += " ";
      continue;
    }
    const inner = m[3] || "";
    const acts = actionsIn(inner, { negative });
    for (const a of acts) marks.push({ kind: a.kind, charAt: out.length, scale: a.scale });
    const vocal = VOCAL.find(([re]) => re.test(inner));
    if (vocal) { out += " " + vocal[1] + " "; continue; }
    if (formatMarks && marksEmphasis) {   // chat_fresh_pkg: what the voice says, the lips say
      if (isActionSpan(inner, src.slice(0, m.index)) || !/[A-Za-z0-9]/.test(inner)) { out += " "; continue; }
      out += " " + inner.trim() + " ";
      continue;
    }
    const words = inner.trim().split(/\s+/).filter(Boolean);
    const drop = negative ? voiceDrops(inner) : acts.length > 0;   // face_negative: what the voice drops, not what the face acts on
    if (formatMarks || drop || words.length > 4 || !/[A-Za-z0-9]/.test(inner)) { out += " "; continue; }
    out += inner;   // *exactly* is emphasis: the voice says the word (ASTRA_FORMAT_MARKS off)
  }
  out += src.slice(last);
  const lipText = out.replace(/[*#~]+/g, " ").replace(/\s{2,}/g, " ").trim();
  // character offset in `out` -> word fraction in lipText
  const total = Math.max(1, lipText.split(/\s+/).filter(Boolean).length);
  const beats = marks.map((mk) => {
    const before = out.slice(0, mk.charAt).replace(/[*#~]+/g, " ").trim();
    const n = before ? before.split(/\s+/).filter(Boolean).length : 0;
    return { kind: mk.kind, at: Math.min(0.98, n / total), scale: mk.scale };
  });
  return { lipText: lipText || "", beats };
}

/** Speech beats from punctuation she wrote. Deterministic per line (seeded by the text). */
export function talkBeats(lipText) {
  const words = String(lipText || "").split(/\s+/).filter(Boolean);
  const n = Math.max(1, words.length);
  const rnd = seeded(hash(lipText));
  const beats = [];
  let inQuote = false, commas = 0;
  words.forEach((w, i) => {
    const at = i / n;
    if (/^["\u201c]/.test(w) && !inQuote) { beats.push({ kind: "quote", at, scale: 1, talk: true }); inQuote = true; }
    if (/["\u201d][.,!?;:]?$/.test(w) && (inQuote || /^["\u201c]/.test(w))) inQuote = false;
    if (/\?["\u201d)]?$/.test(w)) beats.push({ kind: "question", at: Math.max(0, (i - 1) / n), scale: 1, talk: true });
    else if (/!["\u201d)]?$/.test(w)) beats.push({ kind: "exclaim", at, scale: 1, talk: true });
    else if (/\.["\u201d)]?$/.test(w) && n >= 4 && rnd() < 0.6) beats.push({ kind: "endNod", at: Math.min(0.9, (i + 0.4) / n), scale: 1, talk: true });
    if (/^[A-Z]{3,}[.,!?]?$/.test(w) && !/^(?:I|OK|AI|TV|UK|USA)$/.test(w.replace(/[^A-Z]/g, "")))
      beats.push({ kind: "caps", at, scale: 1, talk: true });
    if (/,$/.test(w) && (++commas % 3 === 2)) beats.push({ kind: "dart", at: (i + 0.5) / n, scale: 1, talk: true,
      dart: { yaw: (rnd() < 0.5 ? -1 : 1) * (0.05 + rnd() * 0.05), pitch: (rnd() - 0.4) * 0.05 } });
  });
  return beats;
}

function hash(s) { let h = 2166136261 >>> 0; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; } return h; }
export function seeded(seed) { let s = (seed >>> 0) || 1; return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; }; }
const clamp01 = (x) => Math.max(0, Math.min(1, x));
const smooth = (u) => { const x = clamp01(u); return x * x * (3 - 2 * x); };

const CH = ["smile", "frown", "browUp", "browInner", "browDown", "wide",
  "eyeJoy", "eyeAngry", "mouthJoy", "mouthSurprised", "mouthAngry", "winkL", "eyesClosed", "mouthSmall", "browAngry"];
/** Extra VRoid morphs this layer writes directly (each exists on config.vrm). */
const EXTRA = { eyeJoyL: "fcleyejoyl", eyeJoyR: "fcleyejoyr", eyeAngry: "fcleyeangry", mouthJoy: "fclmthjoy",
  mouthSurprised: "fclmthsurprised", mouthAngry: "fclmthangry", mouthSmall: "fclmthsmall", browAngry: "fclbrwangry" };
/** Affect-driven eye squint stays below the point where Fcl_EYE_Joy reads as shut (~0.25, see astra_face.mjs). */
export const AFFECT_EYEJOY_CAP = 0.15;
/** config.affect.baseline_valence: the resting valence affect.py decays back to (face_negative's belowRest). */
export const NEG_REST_VALENCE = 0.15;

export class FaceExpressive {
  constructor(face, flags) {
    this.face = face;
    this.flags = flags;            // () => { actions, talk, affect, formatMarks, negative }
    this.beats = [];               // scheduled: {kind, spec, t0 (ms), dur (ms), scale, dart?}
    this.off = Object.fromEntries(CH.map((k) => [k, 0]));
    this.head = { pitch: 0, yaw: 0, roll: 0 };
    this.eye = { yaw: 0, pitch: 0 };
    this.gestures = [];            // pending L2 gesture names, taken by the vessel
    this.micro = null;             // current micro-expression {kind, t0, dur, amp}
    this.microIn = 2.5;
    this.rnd = seeded(0x5eed);     // its own PRNG: Math.random is never consumed, so with every switch off nothing shifts
    this.tiltPhase = 0;
    this.extra = null;             // bound lazily: {name: [{mesh,index}]}
    this.lastLine = null;
    this.stats = { actionBeats: 0, talkBeats: 0, micro: 0 };
    this.neg = null;
    this.angerHold = 0;            // face_angry_fix_pkg: 0..1, how much the inner/raised brow is held at 0 this frame
    this.vroidCarry = null;        // face_negative, from AstraFace._writeExpression: {mouthAngry, eyeAngry, nsBelow} or null               // face_negative: the last values shown, for the lab and the tests {lowValence, frustration, ...}
  }
  on() { const f = this.flags(); return !!(f.actions || f.talk || f.affect || f.negative); }

  /** Called from AstraFace.say. Returns the text the lip-sync plan should use. */
  prepare(text) {
    const f = this.flags();
    if (!f.actions) return text;
    return parseLine(text, { formatMarks: !!f.formatMarks, negative: !!(f.negative && f.actions), marksEmphasis: !!f.marksEmphasis }).lipText;   // "" for a line that is only *smiles*: a silent plan
  }

  /** Called from AstraFace.say after the plan is built: schedule beats on the plan's clock. */
  schedule(text, plan) {
    const f = this.flags();
    this.beats = this.beats.filter((b) => b.persist);
    if (!plan || !(f.actions || f.talk)) return;
    const neg = !!(f.negative && f.actions);
    const parsed = parseLine(text, { formatMarks: !!f.formatMarks, negative: neg, marksEmphasis: !!f.marksEmphasis });
    const list = [];
    if (f.actions) for (const b of parsed.beats) list.push(b);
    if (f.talk) for (const b of talkBeats(parsed.lipText)) list.push(b);
    let chain = -1, prevAt = -1;
    for (const b of list) {
      const ang = neg && !!f.angry;   // face_angry_fix_pkg
      const spec = b.kind === "dart" ? { dur: 0.3, ch: {} } : (b.talk ? TALK[b.kind] : ((ang && ANGRY_KINDS[b.kind]) || (neg && NEG_KINDS[b.kind]) || KINDS[b.kind]));
      if (!spec) continue;
      // stacked actions in one span play one after another
      chain = (!b.talk && b.at === prevAt) ? chain + 1 : 0; prevAt = b.talk ? prevAt : b.at;
      const t0 = plan.startedAt + b.at * plan.durationMs + (b.talk ? 0 : chain * 350);
      this.beats.push({ kind: b.kind, spec, t0, dur: spec.dur * 1000, scale: b.scale || 1, talk: !!b.talk, dart: b.dart || null, fired: false });
      if (b.talk) this.stats.talkBeats++; else this.stats.actionBeats++;
    }
    this.lastLine = { text, at: plan.startedAt, beats: this.beats.map((b) => ({ kind: b.kind, t0: b.t0, talk: b.talk })) };
  }

  /** Per frame, from AstraFace.update. ctx: {mood, cog, speaking, visemeOpen, now (ms), dt} */
  update(ctx) {
    const f = this.flags();
    const o = this.off; for (const k of CH) o[k] = 0;
    this.cog = ctx.cog;
    const h = this.head; h.pitch = 0; h.yaw = 0; h.roll = 0;
    this.eye.yaw = 0; this.eye.pitch = 0;
    const now = ctx.now;
    this.angerHold = 0;
    // --- scheduled beats ---
    for (const b of this.beats) {
      const u = (now - b.t0) / b.dur;
      if (u < 0 || u > 1) continue;
      if (!b.fired) { b.fired = true; this._fire(b); }
      const env = smooth(u / 0.18) * (1 - smooth((u - 0.62) / 0.38));
      const w = env * b.scale;
      for (const [k, v] of Object.entries(b.spec.ch || {})) o[k] += v * w;
      if (b.spec.hold) this.angerHold = Math.max(this.angerHold, Math.min(1, b.spec.hold * env * 3));   // face_angry_fix_pkg
      const hd = b.spec.head || {};
      h.pitch += (hd.pitch || 0) * w; h.yaw += (hd.yaw || 0) * w; h.roll += (hd.roll || 0) * w;
      const tt = (now - b.t0) / 1000;
      if (b.spec.bob) h.pitch += Math.sin(tt * 2 * Math.PI * 4.2) * b.spec.bob * w;
      if (b.spec.shake) h.yaw += Math.sin(tt * 2 * Math.PI * 2.6) * b.spec.shake * w;
      if (b.dart) { this.eye.yaw += b.dart.yaw * w; this.eye.pitch += b.dart.pitch * w; }
    }
    this.beats = this.beats.filter((b) => now - b.t0 < b.dur + 50);
    // --- her affect, louder and with variety ---
    if (f.affect) this._affect(ctx);
    if (f.negative) this._negative(ctx);
    for (const k of CH) o[k] = Math.max(-1, Math.min(1, o[k]));
  }

  _fire(b) {
    const s = b.spec, face = this.face;
    if (s.l2) this.gestures.push(s.l2);
    if (s.react && face.pulseReact) face.pulseReact(s.react, 0.6 * b.scale);
    if (s.gaze && face._startSaccade) {
      let yaw = s.gaze.yaw || 0, pitch = s.gaze.pitch || 0;
      if (s.gaze.social) {
        const loc = this.viewer && face._toCharacterSpace ? face._toCharacterSpace(this.viewer) : null;
        if (!loc || Math.abs(loc.yaw) > 1.6) return;
        yaw = loc.yaw; pitch = loc.pitch;
        face.attention = "viewer";
      } else {
        // away from wherever she is looking now
        const side = (face.gaze && face.gaze.yaw > 0) ? -1 : 1;
        yaw = (face.gaze ? face.gaze.yaw : 0) + side * yaw; pitch = (face.gaze ? face.gaze.pitch : 0) + pitch;
        face.attention = "aversion";
      }
      face._startSaccade(yaw, pitch);
      face.fixateFor = s.gaze.hold || 1.2;
    }
  }

  _affect(ctx) {
    const o = this.off, mood = ctx.mood || {};
    const v = Number(mood.valence) || 0, ar = Math.max(0, Number(mood.arousal) || 0);
    const cu = Math.max(0, Number(mood.curiosity) || 0), ca = clamp01(Number(mood.carrying) || 0);
    if (ctx.cog === "dreaming") { this.micro = null; return; }
    // louder: her valence and inner brow, a little more (on top of the mood mapping AstraFace already does)
    o.smile += Math.max(0, v) * 0.3;
    o.frown += Math.max(0, -v) * 0.3;
    o.browInner += (Math.max(0, -v) * 0.25 + ca * 0.12);
    // brows ride the speech envelope (louder syllables, a little more brow)
    o.browUp += (ctx.speaking || 0) * (ctx.visemeOpen || 0) * 0.22;
    // a soft Duchenne eye on a real smile (VRoid has no separate squint; Fcl_EYE_Joy kept below it shutting)
    let affEye = Math.max(0, v - 0.15) * 0.25;
    // curiosity: a slow head tilt that wanders side to side
    this.tiltPhase += (ctx.dt || 0) * 0.21;
    this.head.roll += Math.sin(this.tiltPhase) * cu * 0.07;
    // micro-expressions drawn from her axes
    this.microIn -= ctx.dt || 0;
    if (!this.micro && this.microIn <= 0) {
      const opts = [["smileFlick", Math.max(0, v)], ["browFlash", 0.2 + cu * 0.6], ["innerBrow", Math.max(0, -v) + ca * 0.5],
                    ["wideFlick", Math.max(0, ar - 0.2)], ["tiltFlick", cu * 0.5]];
      const tot = opts.reduce((s, x) => s + x[1], 0);
      let r = this.rnd() * tot, kind = opts[0][0], mag = opts[0][1];
      for (const [k, w] of opts) { if ((r -= w) <= 0) { kind = k; mag = w; break; } }
      this.micro = { kind, t: 0, dur: 0.35 + this.rnd() * 0.45, amp: 0.15 + Math.min(1, mag) * 0.35 };
      this.stats.micro++;
      const speaking = (ctx.speaking || 0) > 0.15;
      this.microIn = speaking ? 1.6 + this.rnd() * 2.0 : 3.5 + this.rnd() * 4.5;
    }
    if (this.micro) {
      const m = this.micro; m.t += ctx.dt || 0;
      const u = m.t / m.dur; const e = Math.sin(Math.min(1, u) * Math.PI) * m.amp;
      if (m.kind === "smileFlick") { o.smile += e; affEye += e * 0.3; }
      else if (m.kind === "browFlash") o.browUp += e * 1.3;
      else if (m.kind === "innerBrow") o.browInner += e * 1.2;
      else if (m.kind === "wideFlick") { o.wide += e * 0.6; o.browUp += e * 0.5; }
      else if (m.kind === "tiltFlick") this.head.roll += e * 0.25;
      if (u >= 1) this.micro = null;
    }
    o.eyeJoy += Math.min(AFFECT_EYEJOY_CAP, affEye);
  }

  /**
   * face_negative, the value half. Only numbers her code already computes; nothing is inferred from her words.
   *   lowValence   max(0, -valence): her affect valence below zero (affect.py axis, as /state sends it).
   *   belowRest    max(0, 0.15 - valence): how far valence sits under its configured resting value
   *                (config.affect.baseline_valence = 0.15, the value affect.py decays back to).
   *   frustration  max(0, -valence) * max(0, arousal): the product affect.architect_temperature() already calls
   *                "frustration" (unhappy and keyed-up together); 0 whenever valence >= 0.
   *   frustratedState  cognitive_state === "frustrated" (the face and astra_mood.js already handle it).
   * Low valence -> inner brow (Fcl_BRW_Sorrow) and sad mouth (Fcl_MTH_Sorrow); frustration -> narrowed eyes and brows
   * (Fcl_EYE_Angry, Fcl_BRW_Angry) and a tight mouth (Fcl_MTH_Angry). Linear, no floor or cap below 1.
   */
  _negative(ctx) {
    const o = this.off, mood = ctx.mood || {};
    const v = Number(mood.valence) || 0, ar = Math.max(0, Number(mood.arousal) || 0);
    const lowValence = Math.max(0, -v);
    const belowRest = Math.max(0, NEG_REST_VALENCE - v);
    const frustration = lowValence * ar;
    const frustratedState = ctx.cog === "frustrated" ? 1 : 0;
    o.browInner += lowValence * 0.35 + belowRest * 0.4;
    o.frown += lowValence * 0.3 + belowRest * 0.15;
    o.smile -= lowValence * 0.2;
    /* face_angry_fix_pkg, ASTRA_FACE_ANGRY: frustration on her face comes from her own frustration value only
     * (mood.frustration, sent by frustration_repeats_pkg: repeats and avoidance). The valence x arousal product moves
     * with failed tries and wrong results, so with face_angry it no longer shows as anger; low valence on its own
     * (sad) keeps its mapping. Off: the three lines below are exactly the applied ones. */
    const angryOn = this.flags().angry, fp = angryOn ? 0 : frustration;
    o.browDown += fp * 0.7 + frustratedState * 0.15;
    o.eyeAngry += fp * 0.55 + frustratedState * 0.3;
    o.mouthAngry += fp * 0.35 + frustratedState * 0.3;
    let fr = 0;
    if (angryOn) {
      fr = Math.max(0, Math.min(1, Number(mood.frustration) || 0));
      const A = ANGRY_FRUSTRATION;
      o.browAngry += fr * A.browAngry;
      o.eyeAngry += fr * A.eyeAngry;
      o.mouthAngry += fr * A.mouthAngry;
      o.smile += fr * A.smile;
      this.angerHold = Math.max(this.angerHold, Math.min(1, fr * A.holdPer));
    }
    this.neg = { valence: v, arousal: ar, lowValence, belowRest, frustration, frustratedState, ownFrustration: fr };
  }

  _bind(bank) {
    this.extra = {};
    for (const [k, name] of Object.entries(EXTRA)) {
      const slots = [];
      for (const mesh of bank.meshes || []) {
        for (const raw in mesh.morphTargetDictionary) {
          if (String(raw).toLowerCase().replace(/[^a-z0-9]/g, "") === name) slots.push({ mesh, index: mesh.morphTargetDictionary[raw] });
        }
      }
      if (slots.length) this.extra[k] = slots;
    }
  }

  /** After AstraFace.apply's forceEyeLids pass: the morphs AstraFace does not own. lid = current blink 0..1. */
  writeExtras(bank, { lidL = 0, lidR = 0, speaking = 0 } = {}) {
    if (bank.dialect !== "vrm") return;
    if (!this.extra) this._bind(bank);
    const o = this.off, X = this.extra;
    const put = (list, v) => { if (!list) return; for (const s of list) s.mesh.morphTargetInfluences[s.index] = Math.max(s.mesh.morphTargetInfluences[s.index], clamp01(v)); };
    const mouthFree = 1 - speaking * 0.5;
    const eyesShut = Math.max(lidL, lidR);
    put(X.eyeJoyL, o.eyeJoy * (1 - eyesShut));
    put(X.eyeJoyR, o.eyeJoy * (1 - eyesShut));
    // face_negative: press / sneer, which AstraFace computes but VRoid has no morph for (set at write time, else null)
    const vc = this.vroidCarry || null;
    put(X.eyeAngry, (o.eyeAngry + (vc ? vc.eyeAngry : 0)) * (1 - eyesShut));
    put(X.mouthSurprised, o.mouthSurprised * mouthFree);
    put(X.mouthAngry, (o.mouthAngry + (vc ? vc.mouthAngry : 0)) * mouthFree);
    put(X.mouthSmall, o.mouthSmall * mouthFree);
    // face_angry_fix_pkg: strong angry brow, and inner/raised brow held at 0 while anger or frustration shows
    if (this.flags().angry) {
      put(X.browAngry, o.browAngry);
      const keep = 1 - clamp01(this.angerHold);
      if (keep < 1) for (const ch of ["browInnerUp", "browOuterBoth"]) {
        for (const i of ((bank.channels && bank.channels[ch]) || [])) { const sl = bank.slots[i]; sl.mesh.morphTargetInfluences[sl.index] *= keep; }
      }
    }
    const mj = clamp01(o.mouthJoy * mouthFree);
    if (mj > 0) {
      put(X.mouthJoy, mj);
      // Fcl_MTH_Fun and Fcl_MTH_Joy are alternative smiles, never layered (rictus): hand the smile to Joy
      for (const i of (bank.channels.smileBoth || [])) { const s = bank.slots[i]; s.mesh.morphTargetInfluences[s.index] *= (1 - mj); }
    }
    if (o.winkL > 0) for (const i of (bank._eyeCloseL.length ? bank._eyeCloseL : bank._eyeCloseBoth)) { const s = bank.slots[i]; s.mesh.morphTargetInfluences[s.index] = Math.max(s.mesh.morphTargetInfluences[s.index], clamp01(o.winkL)); }
    if (o.eyesClosed > 0) {
      const list = bank._eyeCloseL.length ? bank._eyeCloseL.concat(bank._eyeCloseR) : bank._eyeCloseBoth;
      for (const i of list) { const s = bank.slots[i]; s.mesh.morphTargetInfluences[s.index] = Math.max(s.mesh.morphTargetInfluences[s.index], clamp01(o.eyesClosed)); }
    }
  }

  /** From the vessel, after vrmDriver.update (after face.apply and the L2 head pass). */
  post(driver, stepL2, dt) {
    const rig = driver && driver.rig;
    if (rig && rig.nudge) {
      const h = this.head;
      if (h.pitch || h.yaw || h.roll) {
        rig.nudge("neck", h.pitch * 0.35, h.roll * 0.35, h.yaw * 0.35);
        rig.nudge("head", h.pitch * 0.65, h.roll * 0.65, h.yaw * 0.65);
      }
    }
    while (this.gestures.length) {
      const g = this.gestures.shift();
      if (driver && driver.l2Enabled && driver.l2 && typeof stepL2 === "function") {
        stepL2(driver.l2, { dt: dt || 1 / 60, trigger: g, poseId: driver.gait ? driver.gait.poseId : null });
      }
    }
  }
}

export default FaceExpressive;
