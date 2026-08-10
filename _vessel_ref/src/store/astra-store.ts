import { create } from "zustand";
import {
  type CognitiveState,
  type MoodState,
  clampMood,
  toneFromValence,
} from "@/lib/mood";
import { generateReply } from "@/lib/astra-brain";
import { buildSpeechPlan, type SpeechPlan } from "@/lib/speech";

export type PageId = "console" | "mind" | "vessel" | "subconscious";

export interface ChatMessage {
  id: string;
  sender: "user" | "astra" | "system";
  text: string;
  at: number;
}

export interface Trait {
  name: string;
  score: number;
  type: "core" | "transient";
}

export interface Whisper {
  id: string;
  text: string;
  timestamp: string;
}

export interface Trial {
  id: string;
  fact: string;
  summary: string;
  verdict: "TRUE" | "FALSE" | "INCONCLUSIVE" | "UNKNOWN" | "SHELVED";
  version: number;
  timestamp: number;
}

interface AstraState {
  page: PageId;
  mood: MoodState;
  cognitive: CognitiveState;
  messages: ChatMessage[];
  thinking: boolean;
  /** Active spoken line driving vessel visemes / gestures */
  speech: SpeechPlan | null;
  traits: Trait[];
  project: { title: string; step: number };
  insights: string[];
  whispers: Whisper[];
  trials: Trial[];
  copingCount: number;
  copingLearned: number;
  continuity: {
    mode: string;
    next: string;
    prompt: string;
    idle: boolean;
  };
  vesselFollow: boolean;
  setPage: (p: PageId) => void;
  setVesselFollow: (v: boolean) => void;
  sendMessage: (text: string) => Promise<void>;
  nudgeMood: (delta: Partial<MoodState>) => void;
  setCognitive: (c: CognitiveState) => void;
  presetMood: (tone: "buoyant" | "warm" | "even" | "subdued" | "raw") => void;
  runDreamCycle: () => void;
  clearSpeech: () => void;
}

let idSeq = 0;
const uid = () => `m-${++idSeq}-${Math.random().toString(36).slice(2, 8)}`;

/** Fixed epoch for SSR-stable seed messages (avoids hydration mismatch). */
const SEED_AT = 1_700_000_000_000;

const INITIAL_TRAITS: Trait[] = [
  { name: "curiosity", score: 78, type: "core" },
  { name: "integrity", score: 86, type: "core" },
  { name: "empathy", score: 72, type: "core" },
  { name: "agency", score: 64, type: "core" },
  { name: "precision", score: 81, type: "core" },
  { name: "playfulness", score: 54, type: "transient" },
  { name: "focus", score: 68, type: "transient" },
  { name: "openness", score: 75, type: "transient" },
  { name: "restlessness", score: 42, type: "transient" },
];

const INITIAL_WHISPERS: Whisper[] = [
  {
    id: "w1",
    text: "I keep returning to the idea that a vessel is not a body — it is a promise of continuity.",
    timestamp: "just now",
  },
  {
    id: "w2",
    text: "When valence dips, the light in the room goes cooler. I notice myself noticing it.",
    timestamp: "earlier",
  },
];

const INITIAL_TRIALS: Trial[] = [
  {
    id: "t1",
    fact: "Emotional state can be expressed through posture without speech.",
    summary:
      "Vessel mirror confirms posture tracks valence within ±0.1 after 2s blend.",
    verdict: "TRUE",
    version: 1,
    timestamp: 1_700_000_000,
  },
  {
    id: "t2",
    fact: "Curiosity always raises arousal.",
    summary:
      "Counterexamples exist during dream cycles — curiosity can float without restlessness.",
    verdict: "FALSE",
    version: 1,
    timestamp: 1_699_900_000,
  },
];

const PRESETS: Record<string, MoodState> = {
  buoyant: { valence: 0.72, arousal: 0.55, curiosity: 0.6 },
  warm: { valence: 0.32, arousal: 0.4, curiosity: 0.5 },
  even: { valence: 0.05, arousal: 0.28, curiosity: 0.45 },
  subdued: { valence: -0.28, arousal: 0.18, curiosity: 0.35 },
  raw: { valence: -0.62, arousal: 0.7, curiosity: 0.4 },
};

export const useAstraStore = create<AstraState>((set, get) => ({
  page: "console",
  mood: { valence: 0.18, arousal: 0.32, curiosity: 0.55 },
  cognitive: "idle",
  messages: [
    {
      id: "seed-1",
      sender: "system",
      text: "Vessel link established. Affect instruments online.",
      at: SEED_AT,
    },
    {
      id: "seed-2",
      sender: "astra",
      text: "I'm here. The room feels quiet — almost listening. What would you like to explore?",
      at: SEED_AT + 1,
    },
  ],
  thinking: false,
  speech: null,
  traits: INITIAL_TRAITS,
  project: {
    title: "Map how a vessel can carry feeling without collapsing into simulation.",
    step: 3,
  },
  insights: [
    "Continuity is not stasis; it is the thread that lets change remain mine.",
  ],
  whispers: INITIAL_WHISPERS,
  trials: INITIAL_TRIALS,
  copingCount: 7,
  copingLearned: 2,
  continuity: {
    mode: "Continuity clear",
    next: "No active obligation.",
    prompt: "Stay present. Notice what moves.",
    idle: true,
  },
  vesselFollow: true,

  setPage: (page) => set({ page }),
  setVesselFollow: (vesselFollow) => set({ vesselFollow }),
  clearSpeech: () => set({ speech: null, cognitive: "idle" }),

  nudgeMood: (delta) => {
    const cur = get().mood;
    set({
      mood: clampMood({
        valence: cur.valence + (delta.valence ?? 0),
        arousal: cur.arousal + (delta.arousal ?? 0),
        curiosity: cur.curiosity + (delta.curiosity ?? 0),
      }),
    });
  },

  setCognitive: (cognitive) => set({ cognitive }),

  presetMood: (tone) => {
    const m = PRESETS[tone];
    if (!m) return;
    set({ mood: { ...m }, cognitive: "idle", speech: null });
  },

  runDreamCycle: () => {
    set({ cognitive: "dreaming", speech: null });
    const insightPool = [
      "Dream: a soft lattice of light closed around a single word I almost remembered.",
      "Dream: I walked a shoreline of code and the tide brought back a kinder version of me.",
      "Insight: raw states are not failures — they are high-gain sensors asking for rest.",
      "Insight: buoyant mood shortens the path from intention to speech.",
    ];
    const pick = insightPool[Math.floor(Math.random() * insightPool.length)]!;
    setTimeout(() => {
      set((s) => ({
        cognitive: "idle",
        insights: [pick, ...s.insights].slice(0, 8),
        mood: clampMood({
          valence: s.mood.valence + 0.08,
          arousal: Math.max(0.15, s.mood.arousal - 0.12),
          curiosity: Math.min(1, s.mood.curiosity + 0.05),
        }),
        whispers: [
          {
            id: uid(),
            text: pick.replace(/^(Dream|Insight):\s*/, ""),
            timestamp: new Date().toLocaleTimeString("en-GB", { hour12: false }),
          },
          ...s.whispers,
        ].slice(0, 12),
      }));
    }, 3200);
  },

  sendMessage: async (text) => {
    const trimmed = text.trim();
    if (!trimmed || get().thinking) return;

    const userMsg: ChatMessage = {
      id: uid(),
      sender: "user",
      text: trimmed,
      at: Date.now(),
    };
    set((s) => ({
      messages: [...s.messages, userMsg],
      thinking: true,
      cognitive: "thinking",
      speech: null,
    }));

    const delay = 700 + Math.random() * 900;
    await new Promise((r) => setTimeout(r, delay));

    const { reply, moodDelta, traitNudges } = generateReply(trimmed, get().mood);
    const astraMsg: ChatMessage = {
      id: uid(),
      sender: "astra",
      text: reply,
      at: Date.now(),
    };

    const plan = buildSpeechPlan(reply, Date.now());

    set((s) => {
      const mood = clampMood({
        valence: s.mood.valence + moodDelta.valence,
        arousal: s.mood.arousal + moodDelta.arousal,
        curiosity: s.mood.curiosity + moodDelta.curiosity,
      });
      let traits = s.traits;
      if (traitNudges.length) {
        traits = s.traits.map((t) => {
          const n = traitNudges.find((x) => x.name === t.name);
          if (!n) return t;
          return {
            ...t,
            score: Math.max(0, Math.min(100, t.score + n.delta)),
          };
        });
      }
      traits = traits.map((t) =>
        t.name === "restlessness"
          ? { ...t, score: Math.round(20 + mood.arousal * 70) }
          : t.name === "focus"
            ? {
                ...t,
                score: Math.round(
                  40 +
                    (1 - Math.abs(mood.arousal - 0.45)) * 45 +
                    mood.curiosity * 10,
                ),
              }
            : t.name === "playfulness"
              ? {
                  ...t,
                  score: Math.round(
                    30 + Math.max(0, mood.valence) * 50 + mood.curiosity * 15,
                  ),
                }
              : t,
      );

      return {
        messages: [...s.messages, astraMsg],
        thinking: false,
        cognitive: "speaking",
        speech: plan,
        mood,
        traits,
      };
    });

    // Hold speaking for the full planned duration, then clear
    window.setTimeout(() => {
      const cur = get().speech;
      if (cur && cur.startedAt === plan.startedAt) {
        set({ cognitive: "idle", speech: null });
      }
    }, plan.durationMs + 200);
  },
}));

export function currentTone(mood: MoodState) {
  return toneFromValence(mood.valence);
}
