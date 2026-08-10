"use client";

import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import type { VesselProps } from "./AstraVessel";

const AstraVesselLazy = lazy(() =>
  import("./AstraVessel").then((m) => ({ default: m.AstraVessel })),
);

function VesselFallback({
  mode,
  label = "Linking vessel…",
}: {
  mode?: "companion" | "room";
  label?: string;
}) {
  return (
    <div
      className="flex h-full w-full items-center justify-center"
      style={{
        background:
          mode === "companion"
            ? "radial-gradient(ellipse at 50% 40%, rgba(88,166,255,0.12), #0c1018 70%)"
            : "radial-gradient(ellipse at 50% 45%, rgba(88,166,255,0.08), #07090f 65%)",
      }}
    >
      <div
        className="font-mono text-[11px] uppercase tracking-[0.14em]"
        style={{ color: "var(--color-text-dim)" }}
      >
        {label}
      </div>
    </div>
  );
}

class VesselErrorBoundary extends Component<
  { children: ReactNode; mode?: "companion" | "room" },
  { err: string | null }
> {
  state = { err: null as string | null };
  static getDerivedStateFromError(e: Error) {
    return { err: e?.message || "WebGL error" };
  }
  render() {
    if (this.state.err) {
      return <VesselFallback mode={this.props.mode} label="Vessel unavailable" />;
    }
    return this.props.children;
  }
}

/** Client-only vessel — lazy-loads three.js/R3F after mount. */
export function VesselCanvas(props: VesselProps) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    setReady(true);
  }, []);

  if (!ready) return <VesselFallback mode={props.mode} />;

  return (
    <VesselErrorBoundary mode={props.mode}>
      <Suspense fallback={<VesselFallback mode={props.mode} />}>
        <AstraVesselLazy {...props} />
      </Suspense>
    </VesselErrorBoundary>
  );
}
