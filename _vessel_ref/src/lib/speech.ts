/** Lightweight dialogue → viseme / gesture timeline for the vessel. */

export type VisemeKey = "sil" | "A" | "I" | "U" | "E" | "O" | "smile";

export interface VisemeFrame {
  /** 0..1 progress through utterance */
  at: number;
  viseme: VisemeKey;
  open: number;
}

export interface GestureCue {
  at: number;
  name: "talkHand" | "emphasis" | "nod" | "wave" | "openArms";
  dur: number;
}

export interface SpeechPlan {
  text: string;
  startedAt: number;
  durationMs: number;
  frames: VisemeFrame[];
  gestures: GestureCue[];
}

const VOWEL_MAP: Record<string, VisemeKey> = {
  a: "A",
  e: "E",
  i: "I",
  o: "O",
  u: "U",
  y: "I",
};

/** ~ words per minute for companion speech. */
const WPM = 145;

export function estimateSpeechMs(text: string): number {
  const words = text.trim().split(/\s+/).filter(Boolean).length;
  const ms = (words / WPM) * 60_000;
  return Math.max(1400, Math.min(14_000, ms + 400));
}

function dominantVowel(word: string): VisemeKey {
  const w = word.toLowerCase().replace(/[^a-z]/g, "");
  if (!w) return "sil";
  for (let i = 0; i < w.length; i++) {
    const v = VOWEL_MAP[w[i]!];
    if (v) return v;
  }
  return "A";
}

export function buildSpeechPlan(text: string, startedAt = Date.now()): SpeechPlan {
  const durationMs = estimateSpeechMs(text);
  const words = text.trim().split(/\s+/).filter(Boolean);
  const frames: VisemeFrame[] = [{ at: 0, viseme: "sil", open: 0 }];
  const gestures: GestureCue[] = [];

  if (words.length === 0) {
    return { text, startedAt, durationMs, frames, gestures };
  }

  // Open with a small nod / hand raise
  gestures.push({ at: 0.04, name: "talkHand", dur: 0.55 });

  words.forEach((word, i) => {
    const at = (i + 0.5) / words.length;
    const viseme = dominantVowel(word);
    const emphasis =
      /!$/.test(word) || word === word.toUpperCase() && word.length > 2
        ? 1
        : /[,;:]$/.test(word)
          ? 0.55
          : 0.35;
    const open =
      viseme === "sil" ? 0.05 : 0.25 + emphasis * 0.45 + (i % 3 === 0 ? 0.1 : 0);

    frames.push({ at: Math.max(0.02, at - 0.03), viseme: "sil", open: 0.05 });
    frames.push({ at, viseme, open });
    frames.push({
      at: Math.min(0.98, at + 0.04),
      viseme,
      open: open * 0.55,
    });

    // Gesture on clauses / emphasis
    if (/[.!?]$/.test(word) && i < words.length - 1) {
      gestures.push({
        at: Math.min(0.95, at + 0.02),
        name: "nod",
        dur: 0.4,
      });
    } else if (/!$/.test(word) || emphasis > 0.8) {
      gestures.push({ at, name: "emphasis", dur: 0.5 });
    } else if (i > 0 && i % 5 === 0) {
      gestures.push({ at, name: "talkHand", dur: 0.7 });
    } else if (/\?$/.test(word)) {
      gestures.push({ at, name: "openArms", dur: 0.65 });
    }
  });

  // Warm smile at end of positive-looking lines
  if (/(!|\b(love|glad|happy|warm|thank|yes|good)\b)/i.test(text)) {
    frames.push({ at: 0.92, viseme: "smile", open: 0.15 });
    gestures.push({ at: 0.9, name: "wave", dur: 0.8 });
  }

  frames.push({ at: 1, viseme: "sil", open: 0 });
  frames.sort((a, b) => a.at - b.at);
  gestures.sort((a, b) => a.at - b.at);

  return { text, startedAt, durationMs, frames, gestures };
}

/** Sample plan at elapsed ms → current mouth + active gesture. */
export function sampleSpeech(
  plan: SpeechPlan | null | undefined,
  now = Date.now(),
): {
  active: boolean;
  progress: number;
  viseme: VisemeKey;
  open: number;
  gesture: GestureCue | null;
} {
  if (!plan) {
    return { active: false, progress: 0, viseme: "sil", open: 0, gesture: null };
  }
  const elapsed = now - plan.startedAt;
  const progress = Math.max(0, Math.min(1, elapsed / plan.durationMs));
  if (progress >= 1) {
    return { active: false, progress: 1, viseme: "sil", open: 0, gesture: null };
  }

  // Find surrounding viseme frames
  let a = plan.frames[0]!;
  let b = plan.frames[plan.frames.length - 1]!;
  for (let i = 0; i < plan.frames.length - 1; i++) {
    if (progress >= plan.frames[i]!.at && progress <= plan.frames[i + 1]!.at) {
      a = plan.frames[i]!;
      b = plan.frames[i + 1]!;
      break;
    }
  }
  const span = Math.max(1e-4, b.at - a.at);
  const t = (progress - a.at) / span;
  const open = a.open + (b.open - a.open) * t;
  // flicker for liveliness
  const flicker = 0.85 + 0.15 * Math.sin(elapsed * 0.045);
  const viseme = t < 0.5 ? a.viseme : b.viseme;

  let gesture: GestureCue | null = null;
  for (const g of plan.gestures) {
    const gStart = g.at;
    const gEnd = g.at + g.dur * (1000 / plan.durationMs);
    if (progress >= gStart && progress <= gEnd) {
      gesture = g;
      break;
    }
  }

  return {
    active: true,
    progress,
    viseme,
    open: open * flicker,
    gesture,
  };
}
