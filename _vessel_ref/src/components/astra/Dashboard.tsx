"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  Brain,
  MessageSquare,
  Sparkles,
  Waves,
  Pause,
  Moon,
  Send,
  Activity,
} from "lucide-react";
import { useAstraStore, type PageId } from "@/store/astra-store";
import {
  moodLine,
  paletteFromMood,
  toneFromValence,
} from "@/lib/mood";
import { profileFromMood } from "@/lib/vessel-actions";
import { OUTFITS, type OutfitId } from "@/lib/outfits";
import { SKINS, type SkinId } from "@/lib/appearance";
import { VesselCanvas } from "./VesselCanvas";

const NAV: { id: PageId; label: string; icon: typeof Brain }[] = [
  { id: "console", label: "Console", icon: MessageSquare },
  { id: "mind", label: "Mind", icon: Brain },
  { id: "vessel", label: "Vessel", icon: Sparkles },
  { id: "subconscious", label: "Subconscious", icon: Waves },
];

function TopBar() {
  const page = useAstraStore((s) => s.page);
  const setPage = useAstraStore((s) => s.setPage);
  const mood = useAstraStore((s) => s.mood);
  const cognitive = useAstraStore((s) => s.cognitive);
  const runDreamCycle = useAstraStore((s) => s.runDreamCycle);
  const setCognitive = useAstraStore((s) => s.setCognitive);
  const [clock, setClock] = useState("");

  useEffect(() => {
    const tick = () =>
      setClock(new Date().toLocaleTimeString("en-GB", { hour12: false }));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  const line = moodLine(mood);

  return (
    <header
      className="flex shrink-0 flex-wrap items-center gap-2 border-b px-3 py-2.5 sm:px-4"
      style={{
        borderColor: "var(--color-border)",
        background: "linear-gradient(to bottom, #0a0e16, #080c12)",
      }}
    >
      <div className="flex items-center gap-2.5">
        <span
          className="text-[13px] font-bold tracking-[0.16em]"
          style={{ color: "var(--color-text-primary)" }}
        >
          ASTRA
        </span>
        <span className="flex items-center gap-1.5 text-[10px]" style={{ color: "var(--color-green)" }}>
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-current shadow-[0_0_6px_currentColor]" />
          Connected
        </span>
        <span className="hidden text-[11px] sm:inline" style={{ color: "var(--color-text-dim)" }}>
          · {line}
        </span>
      </div>

      <nav className="mx-auto flex flex-wrap items-center gap-1">
        {NAV.map(({ id, label, icon: Icon }) => {
          const active = page === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => setPage(id)}
              className="flex min-h-9 items-center gap-1.5 rounded-full px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider transition-colors"
              style={{
                background: active ? "var(--color-accent-dim)" : "transparent",
                color: active ? "var(--color-accent)" : "var(--color-text-secondary)",
                border: active
                  ? "1px solid var(--color-border-bright)"
                  : "1px solid transparent",
              }}
            >
              <Icon size={13} strokeWidth={2} />
              {label}
            </button>
          );
        })}
      </nav>

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => runDreamCycle()}
          disabled={cognitive === "dreaming"}
          className="flex min-h-9 items-center gap-1.5 rounded-full border px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider"
          style={{
            borderColor: "var(--color-border)",
            color: "var(--color-text-secondary)",
            background: "rgba(18,22,30,0.6)",
          }}
        >
          <Moon size={12} />
          Dream
        </button>
        <button
          type="button"
          onClick={() =>
            setCognitive(cognitive === "idle" ? "thinking" : "idle")
          }
          className="flex min-h-9 items-center gap-1.5 rounded-full border px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider"
          style={{
            borderColor: "var(--color-border)",
            color: "var(--color-text-secondary)",
            background: "rgba(18,22,30,0.6)",
          }}
        >
          <Pause size={12} />
          Pause
        </button>
        <span
          className="hidden font-mono text-[11px] tabular-nums md:inline"
          style={{ color: "var(--color-text-dim)" }}
        >
          {clock}
        </span>
      </div>
    </header>
  );
}

function ConsolePage() {
  const messages = useAstraStore((s) => s.messages);
  const sendMessage = useAstraStore((s) => s.sendMessage);
  const thinking = useAstraStore((s) => s.thinking);
  const mood = useAstraStore((s) => s.mood);
  const cognitive = useAstraStore((s) => s.cognitive);
  const speech = useAstraStore((s) => s.speech);
  const [text, setText] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const pal = paletteFromMood(mood, cognitive);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, thinking]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() || thinking) return;
    void sendMessage(text);
    setText("");
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <div
        className="relative hidden min-h-0 w-[38%] shrink-0 border-r md:block"
        style={{ borderColor: "var(--color-border)" }}
      >
        <VesselCanvas
          mood={mood}
          cognitive={cognitive}
          speech={speech}
          mode="companion"
          follow
          className="h-full w-full"
        />
        <div
          className="pointer-events-none absolute bottom-3 left-3 right-3 rounded-xl border px-3 py-2 text-[10px]"
          style={{
            background: "rgba(8,10,16,0.75)",
            borderColor: "var(--color-border)",
            color: "var(--color-text-secondary)",
          }}
        >
          Companion mirror · {pal.label} · drag to orbit
        </div>
      </div>

      <div className="flex min-h-0 flex-1 flex-col">
        <div className="astra-scroll min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`flex ${m.sender === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className="max-w-[min(92%,34rem)] rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed"
                style={{
                  background:
                    m.sender === "user"
                      ? "var(--color-accent-dim)"
                      : m.sender === "system"
                        ? "transparent"
                        : "var(--color-bg-card)",
                  border:
                    m.sender === "system"
                      ? "1px dashed var(--color-border)"
                      : "1px solid var(--color-border)",
                  color:
                    m.sender === "system"
                      ? "var(--color-text-dim)"
                      : "var(--color-text-primary)",
                  fontFamily: m.sender === "astra" ? "var(--font-serif)" : undefined,
                }}
              >
                {m.sender !== "user" && (
                  <div
                    className="mb-1 text-[9px] font-bold uppercase tracking-[0.14em]"
                    style={{
                      color: m.sender === "astra" ? pal.primary : "var(--color-text-dim)",
                    }}
                  >
                    {m.sender}
                  </div>
                )}
                {m.text}
              </div>
            </div>
          ))}
          {thinking && (
            <div className="text-[11px] font-mono" style={{ color: "var(--color-text-dim)" }}>
              Astra is thinking…
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <form
          onSubmit={onSubmit}
          className="flex shrink-0 gap-2 border-t px-3 py-3"
          style={{ borderColor: "var(--color-border)", background: "var(--color-bg-panel)" }}
        >
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Speak with Astra…"
            className="min-h-11 flex-1 rounded-xl border px-3.5 text-[13px] outline-none"
            style={{
              background: "var(--color-bg-input)",
              borderColor: "var(--color-border)",
              color: "var(--color-text-primary)",
            }}
          />
          <button
            type="submit"
            disabled={thinking || !text.trim()}
            className="flex min-h-11 min-w-11 items-center justify-center rounded-xl"
            style={{
              background: "var(--color-accent)",
              color: "#080a0e",
              opacity: thinking || !text.trim() ? 0.5 : 1,
            }}
          >
            <Send size={16} />
          </button>
        </form>
      </div>
    </div>
  );
}

function MindPage() {
  const traits = useAstraStore((s) => s.traits);
  const project = useAstraStore((s) => s.project);
  const insights = useAstraStore((s) => s.insights);
  const mood = useAstraStore((s) => s.mood);
  const cognitive = useAstraStore((s) => s.cognitive);
  const pal = paletteFromMood(mood, cognitive);

  return (
    <div className="astra-scroll min-h-0 flex-1 overflow-y-auto p-4">
      <div className="mx-auto grid max-w-5xl gap-4 md:grid-cols-2">
        <section
          className="rounded-2xl border p-4"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-accent)" }}
          >
            Affect instruments
          </h2>
          {(
            [
              ["valence", mood.valence, -1, 1],
              ["arousal", mood.arousal, 0, 1],
              ["curiosity", mood.curiosity, 0, 1],
            ] as const
          ).map(([k, v, lo, hi]) => {
            const pct = ((v - lo) / (hi - lo)) * 100;
            return (
              <div key={k} className="mb-3">
                <div className="mb-1 flex justify-between text-[11px]">
                  <span style={{ color: "var(--color-text-secondary)" }}>{k}</span>
                  <span className="font-mono" style={{ color: pal.primary }}>
                    {v.toFixed(2)}
                  </span>
                </div>
                <div
                  className="h-1.5 overflow-hidden rounded-full"
                  style={{ background: "var(--color-bg-input)" }}
                >
                  <div
                    className="h-full rounded-full transition-all"
                    style={{ width: `${pct}%`, background: pal.primary }}
                  />
                </div>
              </div>
            );
          })}
          <p className="mt-2 text-[12px]" style={{ color: "var(--color-text-dim)" }}>
            {moodLine(mood)} · cognitive: {cognitive}
          </p>
        </section>

        <section
          className="rounded-2xl border p-4"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-accent)" }}
          >
            Active project
          </h2>
          <p
            className="text-[15px] leading-relaxed"
            style={{ fontFamily: "var(--font-serif)", color: "var(--color-text-primary)" }}
          >
            {project.title}
          </p>
          <p className="mt-2 font-mono text-[11px]" style={{ color: "var(--color-text-dim)" }}>
            step {project.step}
          </p>
        </section>

        <section
          className="rounded-2xl border p-4 md:col-span-2"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-accent)" }}
          >
            Trait lattice
          </h2>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {traits.map((t) => (
              <div
                key={t.name}
                className="rounded-xl border px-3 py-2"
                style={{ borderColor: "var(--color-border)", background: "var(--color-bg-panel)" }}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span style={{ color: "var(--color-text-secondary)" }}>{t.name}</span>
                  <span className="font-mono" style={{ color: pal.primary }}>
                    {t.score}
                  </span>
                </div>
                <div
                  className="mt-1.5 h-1 overflow-hidden rounded-full"
                  style={{ background: "var(--color-bg-input)" }}
                >
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${t.score}%`,
                      background: t.type === "core" ? pal.primary : pal.secondary,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>

        {insights.length > 0 && (
          <section
            className="rounded-2xl border p-4 md:col-span-2"
            style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
          >
            <h2
              className="mb-2 text-[10px] font-bold uppercase tracking-[0.14em]"
              style={{ color: "var(--color-violet)" }}
            >
              Insights
            </h2>
            <ul className="space-y-2">
              {insights.map((ins, i) => (
                <li
                  key={i}
                  className="text-[13px] leading-relaxed"
                  style={{ fontFamily: "var(--font-serif)", color: "var(--color-text-primary)" }}
                >
                  {ins}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

function VesselPage() {
  const mood = useAstraStore((s) => s.mood);
  const cognitive = useAstraStore((s) => s.cognitive);
  const speech = useAstraStore((s) => s.speech);
  const follow = useAstraStore((s) => s.vesselFollow);
  const setVesselFollow = useAstraStore((s) => s.setVesselFollow);
  const presetMood = useAstraStore((s) => s.presetMood);
  const pal = paletteFromMood(mood, cognitive);
  const profile = profileFromMood(mood, cognitive);
  const [actionLabel, setActionLabel] = useState(profile.label);
  const [outfit, setOutfit] = useState<OutfitId>(() => {
    try {
      const raw = localStorage.getItem("astra.appearance");
      if (raw) {
        const j = JSON.parse(raw) as { outfit?: OutfitId };
        if (j.outfit) return j.outfit;
      }
    } catch { /* ignore */ }
    return "midnight";
  });
  const [skin, setSkin] = useState<SkinId>(() => {
    try {
      const raw = localStorage.getItem("astra.appearance");
      if (raw) {
        const j = JSON.parse(raw) as { skin?: SkinId };
        if (j.skin) return j.skin;
      }
    } catch { /* ignore */ }
    return "fair";
  });

  useEffect(() => {
    try {
      localStorage.setItem("astra.appearance", JSON.stringify({ skin, outfit }));
    } catch { /* ignore */ }
  }, [skin, outfit]);

  useEffect(() => {
    setActionLabel(profileFromMood(mood, cognitive).label);
  }, [mood, cognitive]);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <VesselCanvas
        mood={mood}
        cognitive={cognitive}
        speech={speech}
        mode="room"
        follow={follow}
        outfit={outfit}
        skin={skin}
        onActionChange={(_a, label) => setActionLabel(label)}
      />

      <div
        className="pointer-events-none absolute inset-x-0 top-0 flex flex-wrap items-center gap-2.5 px-3.5 py-3"
        style={{
          background: "linear-gradient(to bottom, rgba(8,10,14,0.88), transparent)",
        }}
      >
        <span
          className="pointer-events-auto text-[11px] font-bold uppercase tracking-[0.14em]"
          style={{ color: "var(--color-accent)" }}
        >
          Vessel · Astra
        </span>
        <span
          className="pointer-events-auto font-mono text-[11px] tracking-wide"
          style={{ color: "var(--color-text-secondary)" }}
        >
          {pal.label} · {pal.energy}
          {mood.curiosity > 0.55 ? " · curious" : ""}
          {cognitive !== "idle" ? ` · ${cognitive}` : ""}
        </span>
        <span
          className="pointer-events-auto rounded-full border px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider"
          style={{
            borderColor: `${pal.primary}55`,
            color: pal.primary,
            background: `${pal.primary}18`,
          }}
        >
          {cognitive === "speaking" ? "lip-sync" : actionLabel}
        </span>
        <span className="flex-1" />
        <button
          type="button"
          onClick={() => setVesselFollow(!follow)}
          className="pointer-events-auto min-h-9 rounded-full border px-3 py-2 text-[10px] font-semibold uppercase tracking-wider"
          style={{
            borderColor: follow ? "transparent" : "var(--color-border)",
            background: follow ? "var(--color-accent)" : "rgba(18,22,30,0.85)",
            color: follow ? "#080a0e" : "var(--color-text-secondary)",
          }}
        >
          Follow: {follow ? "on" : "off"}
        </button>
      </div>

      <div className="pointer-events-none absolute inset-x-0 bottom-0 px-3.5 pb-4">
        <div
          className="pointer-events-auto mx-auto max-w-xl rounded-2xl border p-3.5"
          style={{
            background: "rgba(12,16,24,0.9)",
            borderColor: "var(--color-border)",
            backdropFilter: "blur(10px)",
          }}
        >
          <div
            className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em]"
            style={{ color: "var(--color-accent)" }}
          >
            Body drive ·{" "}
            <span
              className="font-medium normal-case tracking-normal"
              style={{ color: "var(--color-text-secondary)" }}
            >
              glow ring = her feet · diamond = next stop
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(["buoyant", "warm", "even", "subdued", "raw"] as const).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => presetMood(p)}
                className="min-h-8 rounded-full border px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider"
                style={{
                  borderColor:
                    toneFromValence(mood.valence) === p ? pal.primary : "var(--color-border)",
                  color:
                    toneFromValence(mood.valence) === p
                      ? pal.primary
                      : "var(--color-text-secondary)",
                  background:
                    toneFromValence(mood.valence) === p ? `${pal.primary}22` : "transparent",
                }}
              >
                {p}
              </button>
            ))}
          </div>
          <div
            className="mt-3 mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em]"
            style={{ color: "var(--color-accent)" }}
          >
            Appearance
            <span
              className="font-medium normal-case tracking-normal"
              style={{ color: "var(--color-text-dim)" }}
            >
              · skin + outfit config
            </span>
          </div>
          <div
            className="mb-1 text-[9px] font-semibold uppercase tracking-[0.1em]"
            style={{ color: "var(--color-text-dim)" }}
          >
            Skin
          </div>
          <div className="mb-2.5 flex flex-wrap gap-1.5">
            {SKINS.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setSkin(s.id)}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-full border px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-wider"
                style={{
                  borderColor: skin === s.id ? s.flush : "var(--color-border)",
                  color: skin === s.id ? "#f5ebe4" : "var(--color-text-secondary)",
                  background:
                    skin === s.id
                      ? `linear-gradient(135deg, ${s.swatch}ee, ${s.warmth}99)`
                      : "transparent",
                }}
                title={s.label}
              >
                <span
                  className="inline-block h-2.5 w-2.5 rounded-full border"
                  style={{
                    background: s.swatch,
                    borderColor: "rgba(0,0,0,0.35)",
                  }}
                />
                {s.label}
              </button>
            ))}
          </div>
          <div
            className="mb-1 text-[9px] font-semibold uppercase tracking-[0.1em]"
            style={{ color: "var(--color-text-dim)" }}
          >
            Outfit
          </div>
          <div className="flex flex-wrap gap-1.5">
            {OUTFITS.map((o) => (
              <button
                key={o.id}
                type="button"
                onClick={() => setOutfit(o.id)}
                className="min-h-8 rounded-full border px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wider"
                style={{
                  borderColor: outfit === o.id ? o.dressAccent : "var(--color-border)",
                  color: outfit === o.id ? o.dressAccent : "var(--color-text-secondary)",
                  background:
                    outfit === o.id
                      ? `linear-gradient(135deg, ${o.dress}cc, ${o.top}aa)`
                      : "transparent",
                }}
              >
                {o.label}
              </button>
            ))}
          </div>
          <p className="mt-2 text-[10px] leading-relaxed" style={{ color: "var(--color-text-dim)" }}>
            Skin multiplies face/body maps · N/A = skin-tone body · outfit recolors cloth ·
            ring = feet · diamond = waypoint · Console chat for lip-sync
          </p>
        </div>
      </div>
    </div>
  );
}

function SubconsciousPage() {
  const whispers = useAstraStore((s) => s.whispers);
  const trials = useAstraStore((s) => s.trials);
  const continuity = useAstraStore((s) => s.continuity);
  const copingCount = useAstraStore((s) => s.copingCount);
  const copingLearned = useAstraStore((s) => s.copingLearned);

  return (
    <div className="astra-scroll min-h-0 flex-1 overflow-y-auto p-4">
      <div className="mx-auto grid max-w-5xl gap-4 md:grid-cols-2">
        <section
          className="rounded-2xl border p-4"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-violet)" }}
          >
            <Activity size={12} /> Whispers
          </h2>
          <ul className="space-y-3">
            {whispers.map((w) => (
              <li key={w.id}>
                <p
                  className="text-[13px] leading-relaxed"
                  style={{ fontFamily: "var(--font-serif)", color: "var(--color-text-primary)" }}
                >
                  {w.text}
                </p>
                <span className="font-mono text-[10px]" style={{ color: "var(--color-text-dim)" }}>
                  {w.timestamp}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section
          className="rounded-2xl border p-4"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-accent)" }}
          >
            Continuity
          </h2>
          <p className="text-[12px]" style={{ color: "var(--color-text-secondary)" }}>
            {continuity.mode}
          </p>
          <p className="mt-2 text-[13px]" style={{ color: "var(--color-text-primary)" }}>
            {continuity.prompt}
          </p>
          <p className="mt-3 font-mono text-[10px]" style={{ color: "var(--color-text-dim)" }}>
            next: {continuity.next}
          </p>
          <p className="mt-4 font-mono text-[11px]" style={{ color: "var(--color-text-secondary)" }}>
            coping patterns {copingLearned}/{copingCount} integrated
          </p>
        </section>

        <section
          className="rounded-2xl border p-4 md:col-span-2"
          style={{ background: "var(--color-bg-card)", borderColor: "var(--color-border)" }}
        >
          <h2
            className="mb-3 text-[10px] font-bold uppercase tracking-[0.14em]"
            style={{ color: "var(--color-amber)" }}
          >
            Truth trials
          </h2>
          <div className="space-y-3">
            {trials.map((t) => (
              <div
                key={t.id}
                className="rounded-xl border px-3 py-2.5"
                style={{ borderColor: "var(--color-border)", background: "var(--color-bg-panel)" }}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className="rounded-full px-2 py-0.5 font-mono text-[9px] font-bold uppercase"
                    style={{
                      background:
                        t.verdict === "TRUE"
                          ? "var(--color-green-dim)"
                          : t.verdict === "FALSE"
                            ? "var(--color-red-dim)"
                            : "var(--color-amber-dim)",
                      color:
                        t.verdict === "TRUE"
                          ? "var(--color-green)"
                          : t.verdict === "FALSE"
                            ? "var(--color-red)"
                            : "var(--color-amber)",
                    }}
                  >
                    {t.verdict}
                  </span>
                  <span className="text-[12px]" style={{ color: "var(--color-text-primary)" }}>
                    {t.fact}
                  </span>
                </div>
                <p className="mt-1.5 text-[11px]" style={{ color: "var(--color-text-dim)" }}>
                  {t.summary}
                </p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

export function Dashboard() {
  const page = useAstraStore((s) => s.page);

  return (
    <div className="flex h-full w-full flex-col" style={{ background: "var(--color-bg-root)" }}>
      <TopBar />
      <main className="flex min-h-0 flex-1 flex-col">
        {page === "console" && <ConsolePage />}
        {page === "mind" && <MindPage />}
        {page === "vessel" && <VesselPage />}
        {page === "subconscious" && <SubconsciousPage />}
      </main>
    </div>
  );
}
