/**
 * astra_phonemes.mjs — real grapheme-to-phoneme lipsync.
 *
 * Ported from the grok workspace (`src/lib/phoneme-viseme.ts`). The ARPAbet
 * classification and the compact rules G2P are theirs.
 *
 * WHAT THIS REPLACES. Astra's existing `buildSpeechPlan` guesses syllables from
 * SPELLING: leading consonant plus vowel runs, straight off the letters. English
 * does not cooperate. "though" gets t-h-o-u-g-h and comes out as three syllables
 * with a /g/ in it; "knight" opens on a /k/ her mouth should never make; "one"
 * starts with a rounded /w/ that is not in the spelling at all. This runs the
 * text through actual pronunciations instead.
 *
 * TWO DEPARTURES FROM THE SOURCE:
 *
 * 1. IT MAPS TO ASTRA'S VISEME SET, NOT THEIRS. The source collapses everything
 *    into five vowels plus silence, because the VRM it was written against only
 *    had `aa ih ou ee oh`. Astra has fifteen articulatory classes including a
 *    true bilabial closure, and that closure is load-bearing — without it her
 *    mouth cannot shut on /p/ /b/ /m/ and hangs open through speech. Collapsing
 *    to five would have thrown that away.
 *
 * 2. THE DICTIONARY IS LAZY AND OPTIONAL. The npm package is 4.7 MB of JS. It
 *    is repacked here to 1.9 MB / ~740 KB gzipped (stress digits dropped —
 *    nothing downstream reads them — and one character per bare phone instead
 *    of two-to-three plus a space). It is fetched in the background and the
 *    rules G2P answers until it lands, so she can speak correctly at t=0 and
 *    simply gets more accurate a second later. Nothing blocks on it.
 */

/** ARPAbet → Astra viseme class + aperture + relative duration. */
const ARPA = {
  // --- vowels: aperture only -------------------------------------
  AA: ["aa", 0.78, 1.15], AE: ["aa", 0.74, 1.15], AH: ["aa", 0.55, 1.00],
  AO: ["O",  0.62, 1.15], AW: ["aa", 0.66, 1.20], AY: ["aa", 0.68, 1.20],
  EH: ["E",  0.52, 1.05], EY: ["E",  0.55, 1.10], ER: ["E",  0.44, 1.05],
  IH: ["I",  0.42, 1.00], IY: ["I",  0.46, 1.05],
  OW: ["O",  0.60, 1.15], OY: ["O",  0.62, 1.20],
  UH: ["U",  0.40, 1.00], UW: ["U",  0.44, 1.05],
  // --- consonants: the closure classes are the ones that matter ---
  B: ["PP", 0.00, 0.55], P: ["PP", 0.00, 0.55], M: ["PP", 0.00, 0.60],
  F: ["FF", 0.14, 0.65], V: ["FF", 0.14, 0.65],
  TH: ["TH", 0.16, 0.60], DH: ["TH", 0.16, 0.55],
  D: ["DD", 0.10, 0.50], T: ["DD", 0.10, 0.50],
  N: ["nn", 0.08, 0.55], L: ["nn", 0.14, 0.55], NG: ["nn", 0.08, 0.55],
  K: ["kk", 0.20, 0.55], G: ["kk", 0.20, 0.55],
  S: ["SS", 0.18, 0.70], Z: ["SS", 0.18, 0.70],
  SH: ["CH", 0.20, 0.75], ZH: ["CH", 0.20, 0.70],
  CH: ["CH", 0.22, 0.75], JH: ["CH", 0.22, 0.70],
  R: ["RR", 0.20, 0.60], W: ["RR", 0.24, 0.55],
  Y: ["I", 0.24, 0.50], HH: ["aa", 0.22, 0.45],
};

export function arpaToViseme(phone) {
  const p = String(phone || "").replace(/[0-9]/g, "").toUpperCase();
  const e = ARPA[p];
  return e ? { viseme: e[0], open: e[1], dur: e[2] } : { viseme: "sil", open: 0, dur: 0.45 };
}

/* ------------------------------------------------------------------ *
 * Compact rules G2P — the fallback, and the answer before the dict lands
 * ------------------------------------------------------------------ */

const DIGRAPHS = [
  ["ough", ["AO", "F"]], ["augh", ["AE", "F"]], ["tion", ["SH", "AH", "N"]],
  ["sion", ["ZH", "AH", "N"]], ["ture", ["CH", "ER"]],
  ["ee", ["IY"]], ["ea", ["IY"]], ["oo", ["UW"]], ["ou", ["AW"]],
  ["ow", ["AW"]], ["oi", ["OY"]], ["oy", ["OY"]], ["ai", ["EY"]],
  ["ay", ["EY"]], ["au", ["AO"]], ["aw", ["AO"]], ["oa", ["OW"]],
  ["oe", ["OW"]], ["ue", ["UW"]], ["ui", ["UW"]],
  ["ph", ["F"]], ["th", ["TH"]], ["sh", ["SH"]], ["ch", ["CH"]],
  ["ng", ["NG"]], ["ck", ["K"]], ["qu", ["K", "W"]], ["wh", ["W"]],
  ["kn", ["N"]], ["wr", ["R"]], ["gh", []],
];

const MONO = {
  a: ["AE"], e: ["EH"], i: ["IH"], o: ["AA"], u: ["AH"], y: ["IY"],
  b: ["B"], c: ["K"], d: ["D"], f: ["F"], g: ["G"], h: ["HH"], j: ["JH"],
  k: ["K"], l: ["L"], m: ["M"], n: ["N"], p: ["P"], q: ["K"], r: ["R"],
  s: ["S"], t: ["T"], v: ["V"], w: ["W"], x: ["K", "S"], z: ["Z"],
};

export function rulesToPhones(word) {
  const w = String(word || "").toLowerCase().replace(/[^a-z']/g, "");
  if (!w) return [];
  const out = [];
  let i = 0;
  while (i < w.length) {
    let hit = false;
    for (const [dg, phones] of DIGRAPHS) {
      if (w.startsWith(dg, i)) { out.push(...phones); i += dg.length; hit = true; break; }
    }
    if (hit) continue;
    const ch = w[i];
    if (MONO[ch]) out.push(...MONO[ch]);
    i += 1;
  }
  // Silent terminal e.
  if (w.endsWith("e") && w.length > 2 && out.length >= 2 && out[out.length - 1] === "EH") out.pop();
  return out.length ? out : ["AH"];
}

/* ------------------------------------------------------------------ *
 * The dictionary
 * ------------------------------------------------------------------ */

const DICT_URL = "/static/data/astra_cmudict.txt";
let _dict = null;
let _loading = null;
export function dictReady() { return !!_dict; }
export function dictSize() { return _dict ? _dict.size : 0; }

/**
 * Fetch and decode the packed dictionary. Safe to call repeatedly; never
 * throws — a failure just leaves the rules path in charge permanently.
 */
export function loadDict() {
  if (_dict) return Promise.resolve(_dict);
  if (_loading) return _loading;
  _loading = fetch(DICT_URL)
    .then((r) => (r.ok ? r.text() : Promise.reject(new Error("HTTP " + r.status))))
    .then((text) => {
      const nl = text.indexOf("\n");
      const head = JSON.parse(text.slice(0, nl));
      const phones = head.phones;
      const decode = {};
      for (let i = 0; i < head.alpha.length; i++) decode[head.alpha[i]] = phones[i];
      const map = new Map();
      let pos = nl + 1;
      while (pos < text.length) {
        let end = text.indexOf("\n", pos);
        if (end < 0) end = text.length;
        const sp = text.indexOf(" ", pos);
        if (sp > pos && sp < end) map.set(text.slice(pos, sp), text.slice(sp + 1, end));
        pos = end + 1;
      }
      _dict = map;
      _dict._decode = decode;
      return map;
    })
    .catch(() => { _dict = null; return null; });
  return _loading;
}

/** ARPAbet phone list for one word, from the dictionary if it has it. */
export function lookupWordPhones(rawWord) {
  const w = String(rawWord || "").toLowerCase().replace(/[^a-z']/g, "");
  if (!w) return { word: rawWord, phones: [], source: "rules" };
  if (_dict) {
    // Plural/possessive fallbacks catch a lot of real text for free.
    let packed = _dict.get(w) || _dict.get(w.replace(/'/g, ""));
    if (!packed && w.endsWith("s") && w.length > 3) packed = _dict.get(w.slice(0, -1));
    if (packed) {
      const dec = _dict._decode;
      const phones = [];
      for (const c of packed) if (dec[c]) phones.push(dec[c]);
      return { word: rawWord, phones, source: "cmu" };
    }
  }
  return { word: rawWord, phones: rulesToPhones(w), source: "rules" };
}

/* ------------------------------------------------------------------ *
 * Timeline
 * ------------------------------------------------------------------ */

const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const WPM = 145;

/**
 * Build a speech plan in the same shape AstraFace already consumes, so this is
 * a drop-in for `buildSpeechPlan`.
 *
 * Each phone gets an onset / hold / decay triple rather than a single key, so
 * the mouth moves THROUGH a shape instead of snapping to it, and a silence is
 * inserted between words so the jaw actually closes between them.
 */
export function buildPhonemeSpeechPlan(text, startedAt) {
  const raw = String(text || "").trim();
  const wordsRaw = raw.split(/\s+/).filter(Boolean).slice(0, 120);
  const durationMs = clamp((wordsRaw.length / WPM) * 60000 + 550, 1600, 16000);
  const frames = [{ at: 0, viseme: "sil", open: 0 }];
  if (!wordsRaw.length) return { text, startedAt, durationMs, frames, stats: { cmu: 0, rules: 0, phones: 0 } };

  const words = wordsRaw.map(lookupWordPhones);
  const GAP = 0.35;
  let total = 0;
  let budget = 320;
  for (const w of words) {
    if (w.phones.length > budget) w.phones = w.phones.slice(0, Math.max(0, budget));
    budget -= w.phones.length;
    for (const p of w.phones) total += arpaToViseme(p).dur;
    total += GAP;
  }
  total = Math.max(total, 1e-4);

  let t = 0.02, cmu = 0, rules = 0, phoneCount = 0;
  for (let wi = 0; wi < words.length; wi++) {
    const w = words[wi];
    if (w.source === "cmu") cmu++; else rules++;
    // Emphasis from the original token's punctuation, as before.
    const tok = wordsRaw[wi];
    const emphasis = /!$/.test(tok) ? 1 : /[,;:.]$/.test(tok) ? 0.55 : 0.62;
    for (const p of w.phones) {
      phoneCount++;
      const v = arpaToViseme(p);
      const span = v.dur / total;
      const peak = v.open * (0.55 + emphasis * 0.55);
      frames.push({ at: clamp(t, 0.01, 0.96), viseme: v.viseme, open: peak * 0.4 });
      frames.push({ at: clamp(t + span * 0.35, 0.01, 0.97), viseme: v.viseme, open: Math.min(0.95, peak) });
      frames.push({ at: clamp(t + span * 0.85, 0.01, 0.98), viseme: v.viseme, open: peak * 0.35 });
      t += span;
    }
    const g = GAP / total;
    frames.push({ at: clamp(t + g * 0.2, 0.01, 0.985), viseme: "sil", open: 0 });
    t += g;
  }
  frames.push({ at: 1, viseme: "sil", open: 0 });
  frames.sort((a, b) => a.at - b.at);
  return { text, startedAt, durationMs, frames, stats: { cmu, rules, phones: phoneCount } };
}

/** Debug: how a sentence is actually being pronounced. */
export function explainPhonemes(text, n = 6) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean).slice(0, n).map(lookupWordPhones);
  return words
    .map((w) => `${w.word}[${w.source}]: ${w.phones.map((p) => p + "→" + arpaToViseme(p).viseme).join(" ")}`)
    .join(" · ");
}
