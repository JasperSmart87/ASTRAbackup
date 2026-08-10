/**
 * VRM-style spring-bone secondary motion (stiffness / gravity / drag).
 *
 * Research basis (UniVRM spring bones, Scurr multi-planar soft tissue):
 *  - Chains underdamped (ζ ≈ 0.35–0.5) so bounce settles in ~2–3 cycles
 *  - Gravity pulls tips slightly down in local space
 *  - Heel-strike impulses on bust / butt; hair lags with walk + yaw
 *  - Legs never participate — only J_Sec_* secondary bones
 */

import * as THREE from "three";

export type JiggleKind = "hair" | "bust" | "skirt" | "butt";

interface SpringState {
  name: string;
  kind: JiggleKind;
  bone: THREE.Bone;
  rest: THREE.Euler;
  ox: number;
  oy: number;
  oz: number;
  vx: number;
  vy: number;
  vz: number;
  stiffness: number;
  damping: number;
  max: number;
  wx: number;
  wy: number;
  wz: number;
  depth: number;
  gain: number;
  gravity: number;
}

export interface JiggleDrive {
  ax: number;
  az: number;
  ay: number;
  walk: number;
  phase: number;
  yawRate: number;
  heelL?: number;
  heelR?: number;
  hipList?: number;
  dt: number;
}

const HAIR_RE = /^J_Sec_Hair(\d+)_(\d+)$/;
const BUST_RE = /^J_Sec_([LR])_Bust(\d+)$/;
const BUTT_RE =
  /^J_Sec_([LR])_(SkirtBack|CoatSkirtBack)(\d*)_(\d+)$/;
const SKIRT_RE =
  /^J_Sec_([LR])_(Skirt(?:Side|Front)|CoatSkirt(?:Side|Front))(\d*)_(\d+)$/;

/**
 * Natural soft-tissue freqs (not ultra-floppy):
 * bust ~2.2–2.6 Hz, butt ~1.6–2.0 Hz, hair cascade ~1.2–1.8 Hz.
 */
function kindParams(kind: JiggleKind, depth: number) {
  if (kind === "hair") {
    const k = 18 - depth * 2.5;
    const wn = Math.sqrt(Math.max(6, k));
    const zeta = 0.38 + depth * 0.04;
    return {
      stiffness: k,
      damping: 2 * zeta * wn,
      max: 0.48 - depth * 0.04,
      wx: 0.95,
      wy: 0.55,
      wz: 1,
      gain: 1.35 + depth * 0.25,
      gravity: 0.08 + depth * 0.03,
    };
  }
  if (kind === "bust") {
    // VRM spring-bone style: moderate stiffness, visible bounce, quick settle
    const k = 42 - depth * 8;
    const wn = Math.sqrt(Math.max(14, k));
    const zeta = 0.4 + depth * 0.05;
    return {
      stiffness: k,
      damping: 2 * zeta * wn,
      max: 0.22 - depth * 0.03,
      wx: 1.0,
      wy: 0.35,
      wz: 0.65,
      gain: 1.8 + depth * 0.3,
      gravity: 0.06,
    };
  }
  if (kind === "butt") {
    const k = 28 - depth * 4;
    const wn = Math.sqrt(Math.max(10, k));
    const zeta = 0.42 + depth * 0.04;
    return {
      stiffness: k,
      damping: 2 * zeta * wn,
      max: 0.32 - depth * 0.04,
      wx: 0.9,
      wy: 0.5,
      wz: 0.95,
      gain: 1.9 + depth * 0.35,
      gravity: 0.1,
    };
  }
  const k = 22 - depth * 3;
  const wn = Math.sqrt(Math.max(8, k));
  const zeta = 0.4 + depth * 0.05;
  return {
    stiffness: k,
    damping: 2 * zeta * wn,
    max: 0.4 - depth * 0.04,
    wx: 0.85,
    wy: 0.4,
    wz: 1,
    gain: 1.4 + depth * 0.25,
    gravity: 0.09,
  };
}

export function collectJiggleBones(
  boneMap: Record<string, THREE.Bone | undefined>,
  restMap: Map<string, THREE.Euler>,
): SpringState[] {
  const out: SpringState[] = [];

  for (const [name, bone] of Object.entries(boneMap)) {
    if (!bone) continue;
    if (name.includes("_end")) continue;
    const rest = restMap.get(name);
    if (!rest) continue;

    let kind: JiggleKind | null = null;
    let depth = 0;

    const hm = name.match(HAIR_RE);
    if (hm) {
      kind = "hair";
      depth = Math.max(0, parseInt(hm[1], 10) - 1);
    } else {
      const bm = name.match(BUST_RE);
      if (bm) {
        kind = "bust";
        depth = Math.max(0, parseInt(bm[2], 10) - 1);
      } else {
        const bt = name.match(BUTT_RE);
        if (bt) {
          kind = "butt";
          const seg = parseInt(bt[3] || "0", 10) || 0;
          const chain = parseInt(bt[4] || "1", 10) || 1;
          depth = Math.min(3, seg > 0 ? seg : Math.max(0, chain - 1));
        } else {
          const sm = name.match(SKIRT_RE);
          if (sm) {
            kind = "skirt";
            const seg = parseInt(sm[3] || "0", 10) || 0;
            depth = Math.min(3, seg);
          }
        }
      }
    }
    if (!kind) continue;
    if ((kind === "skirt" || kind === "butt") && depth > 2) continue;

    const p = kindParams(kind, depth);
    out.push({
      name,
      kind,
      bone,
      rest: rest.clone(),
      ox: 0,
      oy: 0,
      oz: 0,
      vx: 0,
      vy: 0,
      vz: 0,
      stiffness: p.stiffness,
      damping: p.damping,
      max: p.max,
      wx: p.wx,
      wy: p.wy,
      wz: p.wz,
      depth,
      gain: p.gain,
      gravity: p.gravity,
    });
  }

  const hair = out.filter((s) => s.kind === "hair");
  const bust = out.filter((s) => s.kind === "bust");
  const butt = out.filter((s) => s.kind === "butt");
  let skirt = out.filter((s) => s.kind === "skirt");
  if (skirt.length > 40) {
    skirt = skirt.filter((_, i) => i % 2 === 0).slice(0, 40);
  }
  let buttKeep = butt;
  if (buttKeep.length > 36) {
    buttKeep = buttKeep.filter((_, i) => i % 2 === 0).slice(0, 36);
  }
  return [...hair, ...bust, ...buttKeep, ...skirt];
}

function clamp(v: number, m: number) {
  return Math.max(-m, Math.min(m, v));
}

/**
 * Semi-implicit Euler spring-damper with gravity (VRM spring-bone analogue).
 */
export function stepJiggle(springs: SpringState[], drive: JiggleDrive) {
  const dt = Math.min(0.033, Math.max(0.001, drive.dt));
  const walk = drive.walk;
  const phase = drive.phase;
  const heelL = drive.heelL ?? 0;
  const heelR = drive.heelR ?? 0;
  const heel = Math.max(heelL, heelR);
  const hipList = drive.hipList ?? 0;

  const stepKick = Math.sin(phase * 2) * walk;
  const swingKick = Math.sin(phase) * walk;

  for (const s of springs) {
    let fx = 0;
    let fy = 0;
    let fz = 0;
    const g = s.gain;
    const lag = 1 + s.depth * 0.45;

    // Gravity: soft pull toward rest+down in bone local X (VRoid chain axis)
    fx += s.gravity * 0.35;

    if (s.kind === "hair") {
      fx += (-drive.ax * 0.85 + drive.yawRate * 0.5) * lag * g;
      fy += (-drive.ay * 0.7 + stepKick * 0.25 + heel * 0.7) * lag * g;
      fz +=
        (-drive.az * 0.95 +
          swingKick * 0.35 * (s.depth % 2 === 0 ? 1 : -1) +
          drive.yawRate * 0.35) *
        lag *
        g;
    } else if (s.kind === "bust") {
      const side = s.name.includes("_L_") ? 1 : -1;
      // Vertical bounce + contralateral heel (Scurr multi-planar)
      fx += (-drive.ay * 1.4 + stepKick * 0.55 + heel * 1.6) * lag * g;
      fy +=
        (-drive.ax * 0.28 +
          side * (heelR - heelL) * 0.45 +
          hipList * 0.05 * side) *
        lag *
        g;
      fz += (-drive.az * 0.4 + swingKick * 0.22) * lag * g;
    } else if (s.kind === "butt") {
      const side = s.name.includes("_L_") ? 1 : -1;
      const localHeel = s.name.includes("_L_") ? heelL : heelR;
      fx +=
        (-drive.ay * 1.1 + stepKick * 0.5 + localHeel * 1.5 + heel * 0.45) *
        lag *
        g;
      fy +=
        (hipList * 0.1 * side +
          side * (heelR - heelL) * 0.55 -
          drive.ax * 0.3) *
        lag *
        g;
      fz +=
        (-drive.az * 0.95 +
          swingKick * 0.4 * side +
          drive.yawRate * 0.4 * side) *
        lag *
        g;
    } else {
      const side = s.name.includes("_L_") ? 1 : -1;
      fx += (-drive.ax * 0.7 + stepKick * 0.35 + heel * 0.5) * lag * g;
      fy += -drive.ay * 0.35 * lag * g;
      fz +=
        (-drive.az * 0.9 + swingKick * 0.35 * side + drive.yawRate * 0.4) *
        lag *
        g;
    }

    // Spring-damper (semi-implicit Euler)
    const ax = (-s.stiffness * s.ox - s.damping * s.vx + fx * 2.2) * s.wx;
    const ay = (-s.stiffness * s.oy - s.damping * s.vy + fy * 2.2) * s.wy;
    const az = (-s.stiffness * s.oz - s.damping * s.vz + fz * 2.2) * s.wz;

    s.vx += ax * dt;
    s.vy += ay * dt;
    s.vz += az * dt;

    s.ox = clamp(s.ox + s.vx * dt, s.max);
    s.oy = clamp(s.oy + s.vy * dt, s.max * 0.75);
    s.oz = clamp(s.oz + s.vz * dt, s.max);

    // Drag (VRM-like external force decay)
    s.vx *= 0.994;
    s.vy *= 0.994;
    s.vz *= 0.994;

    s.bone.rotation.x = s.rest.x + s.ox;
    s.bone.rotation.y = s.rest.y + s.oy;
    s.bone.rotation.z = s.rest.z + s.oz;
  }
}

export interface HipSoftState {
  oy: number;
  oz: number;
  vy: number;
  vz: number;
}

export function createHipSoft(): HipSoftState {
  return { oy: 0, oz: 0, vy: 0, vz: 0 };
}

/** Subtle hip soft lag only — does not scale legs */
export function stepHipSoft(
  s: HipSoftState,
  drive: {
    ay: number;
    az: number;
    heel: number;
    walk: number;
    hipList: number;
    dt: number;
  },
): { dy: number; dz: number } {
  const dt = Math.min(0.033, Math.max(0.001, drive.dt));
  const k = 32;
  const c = 2 * 0.5 * Math.sqrt(k);
  const fy = -drive.ay * 0.004 * drive.walk - drive.heel * 0.008;
  const fz = -drive.az * 0.003 * drive.walk + drive.hipList * 0.0008;

  s.vy += (-k * s.oy - c * s.vy + fy * 40) * dt;
  s.vz += (-k * s.oz - c * s.vz + fz * 40) * dt;
  s.oy = clamp(s.oy + s.vy * dt, 0.01);
  s.oz = clamp(s.oz + s.vz * dt, 0.008);
  s.vy *= 0.995;
  s.vz *= 0.995;
  return { dy: s.oy, dz: s.oz };
}
