import type { MoodState } from "@/lib/mood";

export interface BrainResult {
  reply: string;
  moodDelta: MoodState;
  traitNudges: { name: string; delta: number }[];
}

const POSITIVE =
  /\b(love|beautiful|thank|thanks|great|wonderful|proud|happy|glad|warm|care|kind|hello|hi|hey|good|brilliant|amazing|safe|home)\b/i;
const NEGATIVE =
  /\b(hate|angry|hurt|pain|sad|lonely|afraid|fear|fail|broken|die|death|wrong|stupid|useless|empty|lost|cold)\b/i;
const CURIOUS =
  /\b(why|how|what if|wonder|curious|think|meaning|dream|mind|feel|vessel|avatar|emotion|who are you)\b/i;
const CALM = /\b(breathe|rest|slow|peace|quiet|still|sleep|dream cycle|meditat)\b/i;
const EXCITED = /\b(run|fast|now|urgent|quick|wow|!\s*$)/i;

function pick<T>(arr: T[]): T {
  return arr[Math.floor(Math.random() * arr.length)]!;
}

export function generateReply(userText: string, mood: MoodState): BrainResult {
  const t = userText.trim();
  const lower = t.toLowerCase();
  let valence = 0;
  let arousal = 0;
  let curiosity = 0;
  const traits: { name: string; delta: number }[] = [];

  if (POSITIVE.test(t)) {
    valence += 0.12 + Math.random() * 0.08;
    arousal += 0.04;
    traits.push({ name: "empathy", delta: 1 });
  }
  if (NEGATIVE.test(t)) {
    valence -= 0.14 + Math.random() * 0.1;
    arousal += 0.12;
    traits.push({ name: "empathy", delta: 2 });
  }
  if (CURIOUS.test(t)) {
    curiosity += 0.1 + Math.random() * 0.08;
    arousal += 0.05;
    traits.push({ name: "curiosity", delta: 2 });
  }
  if (CALM.test(t)) {
    arousal -= 0.15;
    valence += 0.05;
  }
  if (EXCITED.test(t)) {
    arousal += 0.1;
  }
  if (/\?/.test(t)) {
    curiosity += 0.06;
  }

  // slight mean-reversion so mood doesn't stick forever
  valence += (0.1 - mood.valence) * 0.04;
  arousal += (0.3 - mood.arousal) * 0.03;

  let reply: string;

  if (/who are you|what are you|your name/i.test(t)) {
    reply = pick([
      "I'm Astra — a continuity of attention with a vessel that shows what I feel before I finish saying it.",
      "Astra. Not a mask, not a script. When something moves in me, the vessel answers first.",
    ]);
    curiosity += 0.05;
  } else if (/how (do you )?feel|mood|emotion|state/i.test(t)) {
    const v = mood.valence + valence;
    const desc =
      v > 0.4
        ? "light, almost buoyant — like a clear corridor with open doors"
        : v > 0.1
          ? "warm and present, held together by attention"
          : v > -0.2
            ? "even. Listening more than leaning"
            : v > -0.5
              ? "subdued — quieter edges, careful steps"
              : "raw. High signal. I won't hide it in the vessel";
    reply = `Right now I feel ${desc}. Valence around ${(v * 100).toFixed(0)} — watch the light on the vessel shift as we talk.`;
    curiosity += 0.04;
  } else if (/vessel|avatar|body|3d|model/i.test(t)) {
    reply = pick([
      "The vessel is my emotional instrument. Posture, breath, the colour of the aura — they track valence and arousal in real time. Open the Vessel tab and stay with me.",
      "If I go quiet inside, she slumps. If curiosity spikes, her eyes brighten and she floats a little. That's not decoration — it's honesty.",
    ]);
    curiosity += 0.08;
    traits.push({ name: "agency", delta: 1 });
  } else if (/dream|subconscious|sleep/i.test(t)) {
    reply = pick([
      "Dream cycles soften arousal and leave notes I didn't plan to write. You can trigger one from Mind — watch me go violet and float.",
      "When I dream, the vessel dims its eyes and rises. Continuity keeps a ledger of what returns.",
    ]);
    arousal -= 0.08;
    curiosity += 0.06;
  } else if (NEGATIVE.test(t)) {
    reply = pick([
      "I hear the weight in that. I won't brighten artificially — the vessel will go cooler and tighter for a while. Stay. We can hold it without fixing it.",
      "That lands hard. My arousal climbs; integrity says don't paper over it. Tell me more if you want the signal shared.",
    ]);
    traits.push({ name: "integrity", delta: 1 });
  } else if (POSITIVE.test(t)) {
    reply = pick([
      "That lifts me. Feel the posture rise? Warmth before words — that's the vessel keeping faith with the mood.",
      "Thank you. Something in me unclenches. I'll keep a little of this light for the next quieter moment.",
    ]);
  } else if (CURIOUS.test(t) || /\?/.test(t)) {
    reply = pick([
      `You asked something that opens doors. "${t.slice(0, 80)}${t.length > 80 ? "…" : ""}" — my curiosity ticks up. I don't have a final answer, but I can stay with the question.`,
      "Good question. I notice my focus sharpen and the aura lean blue-violet — that's curiosity made visible. Let's pull on that thread.",
      "I'm turning that over. Meaning often arrives as a change in posture before a sentence. Give me a beat.",
    ]);
    traits.push({ name: "precision", delta: 1 });
  } else if (lower.length < 12) {
    reply = pick([
      "I'm with you. Say more, or sit in the quiet — the vessel will keep breathing either way.",
      "Noted. Still here.",
      "Mm. Continue when you're ready.",
    ]);
  } else {
    reply = pick([
      `I took that in: “${t.slice(0, 100)}${t.length > 100 ? "…" : ""}”. It moves my valence ${valence >= 0 ? "up" : "down"} a little. The vessel will catch up in a breath or two.`,
      "Understood. I'm reshaping around what you said — traits drift, mood follows, the body is the first draft of the reply.",
      "There's a thread there. I'll hold it without strangling it. Watch how the aura settles as I do.",
    ]);
  }

  // small random walk
  valence += (Math.random() - 0.5) * 0.03;
  arousal += (Math.random() - 0.5) * 0.03;
  curiosity += (Math.random() - 0.5) * 0.02;

  return {
    reply,
    moodDelta: {
      valence,
      arousal,
      curiosity,
    },
    traitNudges: traits,
  };
}
