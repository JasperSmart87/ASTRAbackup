/**
 * Female walk cycle — grounded in classic animation phases +
 * reference: Endless Reference “Female Walk Cycle” (front/side, grid).
 *
 * Phase u ∈ [0,1] over one full stride (left contact → left contact):
 *   0.00 contact L   — left heel plant, right toe still
 *   0.12 down L      — weight accept, slight stance knee flex, body low
 *   0.25 passing     — right swing mid, L stance, body rising
 *   0.38 up L        — L mid-stance high point
 *   0.50 contact R   — mirror
 *   …
 *
 * Female traits vs neutral:
 *  - stronger pelvis list (hip sway) + pelvis yaw
 *  - stance knee stays near-straight after absorb (not bent strut)
 *  - swing knee peaks mid-swing
 *  - contralateral arm swing, moderate amplitude
 *  - vertical bob 2× per cycle (low at contact/down, high at mid-stance)
 *
 * VRoid local axes: hip/knee flexion −X; arm sagittal Z (L +Z fwd, R −Z fwd).
 */

export interface GaitSample {
  phase: number;
  leftHipFlex: number;
  rightHipFlex: number;
  leftKneeFlex: number;
  rightKneeFlex: number;
  leftAnkle: number;
  rightAnkle: number;
  leftArmFlex: number;
  rightArmFlex: number;
  leftElbow: number;
  rightElbow: number;
  pelvisList: number;
  pelvisRot: number;
  pelvisShift: number;
  shoulderYaw: number;
  trunkLean: number;
  bob: number;
  heelL: number;
  heelR: number;
  /** 0..1 continuous stance support (not just heel spike) */
  stanceL: number;
  stanceR: number;
}

export interface GaitScales {
  hipScale?: number;
  kneeScale?: number;
  armScale?: number;
  bobScale?: number;
  leanDeg?: number;
  /** 1 = female reference sway; lower = subtler */
  hipSway?: number;
}

const TAU = Math.PI * 2;
const deg = (d: number) => (d * Math.PI) / 180;

function pulse(u: number, t0: number, w: number) {
  let d = Math.abs(u - t0);
  if (d > 0.5) d = 1 - d;
  if (d > w) return 0;
  return 0.5 + 0.5 * Math.cos((d / w) * Math.PI);
}

/** Smoothstep 0..1 */
function sm(t: number) {
  const x = Math.max(0, Math.min(1, t));
  return x * x * (3 - 2 * x);
}

/**
 * Stance knee: small absorb flex just after contact, then nearly locked.
 * Swing knee: rises through mid-swing then extends toward next contact.
 * half = 0 for left (contact at 0), 0.5 for right (contact at 0.5).
 */
function stanceSwingKnee(u: number, half: number, kneeS: number) {
  // local phase 0..1 relative to this foot's contact
  let s = u - half;
  if (s < 0) s += 1;

  // Stance ~0..0.60, swing ~0.60..1.0 (Perry ~60/40)
  if (s < 0.12) {
    // contact → down: absorb
    const t = s / 0.12;
    return (6 + 10 * Math.sin(t * Math.PI)) * kneeS;
  }
  if (s < 0.55) {
    // mid-stance → terminal stance: nearly straight
    const t = (s - 0.12) / 0.43;
    return (8 - 4 * sm(t)) * kneeS;
  }
  // swing: flex then extend for heel strike
  const t = (s - 0.55) / 0.45; // 0..1 through swing
  // peak flex ~ mid swing (t≈0.45)
  const peak = Math.sin(Math.min(1, t / 0.45) * (Math.PI / 2));
  const extend = t > 0.45 ? sm((t - 0.45) / 0.55) : 0;
  const flex = 8 + 42 * peak * (1 - extend * 0.92);
  return flex * kneeS;
}

function hipFlex(u: number, half: number, hipS: number) {
  // Contact: hip flexed ~+22° (thigh forward), extends through stance to ~−18°
  // then flexes in swing to prepare next contact.
  let s = u - half;
  if (s < 0.0) s += 1;
  // map through cosine with slight asymmetry (more time extending in stance)
  // at s=0 (contact): −22 (our sign: negative X = flexion forward in VRoid)
  // at s=0.5 (toe-off-ish): +12
  // smooth via cos shifted
  const ang = -18 * Math.cos(s * TAU) * hipS;
  // mild push-off bump near s=0.5
  const push = pulse(s, 0.48, 0.08) * 4 * hipS;
  return ang - push;
}

function ankleFlex(u: number, half: number, hipS: number) {
  let s = u - half;
  if (s < 0) s += 1;
  // plantarflex push-off near end of stance, dorsiflex in swing for clearance
  if (s < 0.55) {
    // stance: slight dorsiflex early, plantarflex late
    return (-4 + 10 * pulse(s, 0.48, 0.1)) * hipS;
  }
  // swing: dorsiflex for toe clearance
  return (-10 * Math.sin(((s - 0.55) / 0.45) * Math.PI)) * hipS;
}

export function sampleGait(phase: number, scales: GaitScales = {}): GaitSample {
  const u = (((phase % TAU) + TAU) % TAU) / TAU;
  const hipS = scales.hipScale ?? 1;
  const kneeS = scales.kneeScale ?? 1;
  const armS = scales.armScale ?? 1;
  const bobS = scales.bobScale ?? 1;
  const sway = scales.hipSway ?? 1.15; // female default slightly stronger
  // Keep tiny — large lean stacks on spine and reads as listing forward
  const lean = scales.leanDeg ?? 1.2;

  const leftHip = hipFlex(u, 0, hipS);
  const rightHip = hipFlex(u, 0.5, hipS);
  const leftKnee = stanceSwingKnee(u, 0, kneeS);
  const rightKnee = stanceSwingKnee(u, 0.5, kneeS);
  const leftAnkle = ankleFlex(u, 0, hipS);
  const rightAnkle = ankleFlex(u, 0.5, hipS);

  // Arms: contralateral — left arm BACK when left leg forward (contact L)
  // cos(u*TAU): at u=0 → +1 → left arm back
  // Moderate contralateral swing (deg) — large values read as flapping on RPM
  const leftArm = 26 * Math.cos(u * TAU) * armS;
  const rightArm = 26 * Math.cos((u + 0.5) * TAU) * armS;
  // Elbow: more flexed when arm swings forward
  const leftElbow = 12 + 18 * Math.max(0, -Math.cos(u * TAU)) * armS;
  const rightElbow = 12 + 18 * Math.max(0, -Math.cos((u + 0.5) * TAU)) * armS;

  // Female pelvis: list toward stance side, yaw leads swing hip
  // At u=0 left contact → weight shifts onto left → list positive-L
  const pelvisList = 5.2 * Math.sin(u * TAU) * sway; // deg
  const pelvisRot = 5.5 * Math.sin(u * TAU) * sway; // yaw deg
  // lateral shift (m) toward stance — applied as hip position in vessel
  const pelvisShift = 0.02 * Math.sin(u * TAU) * sway;

  // Shoulders counter-rotate to pelvis
  const shoulderYaw = -pelvisRot * 0.55;

  // Vertical bob: low near contacts (0, 0.5), high near mid-stance (0.25, 0.75)
  // 2 cycles per stride
  const bob =
    (0.01 + 0.014 * (0.5 - 0.5 * Math.cos(u * TAU * 2))) * bobS;

  const heelL = pulse(u, 0.0, 0.07) + pulse(u, 1.0, 0.07);
  const heelR = pulse(u, 0.5, 0.07);

  // Continuous stance ~0..0.58 of each half-cycle (Perry 60%)
  const stanceOf = (half: number) => {
    let s = u - half;
    if (s < 0) s += 1;
    if (s < 0.08) return sm(s / 0.08); // load
    if (s < 0.5) return 1;
    if (s < 0.6) return 1 - sm((s - 0.5) / 0.1); // unload
    return 0;
  };

  return {
    phase,
    leftHipFlex: leftHip,
    rightHipFlex: rightHip,
    leftKneeFlex: leftKnee,
    rightKneeFlex: rightKnee,
    leftAnkle,
    rightAnkle,
    leftArmFlex: leftArm,
    rightArmFlex: rightArm,
    leftElbow,
    rightElbow,
    pelvisList,
    pelvisRot,
    pelvisShift,
    shoulderYaw,
    trunkLean: lean,
    bob,
    heelL: Math.min(1, heelL),
    heelR: Math.min(1, heelR),
    stanceL: stanceOf(0),
    stanceR: stanceOf(0.5),
  };
}

export interface BoneDelta {
  x: number;
  y: number;
  z: number;
}

export interface GaitBoneDeltas {
  hips: BoneDelta;
  spine: BoneDelta;
  spine1: BoneDelta;
  spine2: BoneDelta;
  leftUpLeg: BoneDelta;
  rightUpLeg: BoneDelta;
  leftLeg: BoneDelta;
  rightLeg: BoneDelta;
  leftFoot: BoneDelta;
  rightFoot: BoneDelta;
  leftShoulder: BoneDelta;
  rightShoulder: BoneDelta;
  leftArm: BoneDelta;
  rightArm: BoneDelta;
  leftForeArm: BoneDelta;
  rightForeArm: BoneDelta;
  leftHand: BoneDelta;
  rightHand: BoneDelta;
}

/**
 * Map gait sample → VRoid local bone rotation deltas (radians).
 *
 * VRoid arm chain is +Y local. Bind is near T-pose; hang uses +X on both
 * upper arms (~60°). Sagittal swing is primarily local Z (mirrored on right).
 * leftArmFlex > 0 at left contact → left arm back, right arm forward.
 */
export function gaitToBoneDeltas(g: GaitSample): GaitBoneDeltas {
  // Hang is applied in the vessel as a constant offset on X (not in deltas)
  // Swing: flex degrees → radians on Z. Left +Z = forward after hang.
  const swingL = deg(g.leftArmFlex); // + at left contact
  const swingR = deg(g.rightArmFlex);
  const elbowL = deg(g.leftElbow);
  const elbowR = deg(g.rightElbow);

  // leftArmFlex + → arm BACK → −Z on left; rightArmFlex + → −Z world-mirrored via +Z local
  const leftArm: BoneDelta = {
    x: 0,
    y: -swingL * 0.08,
    z: -swingL * 1.05, // +flex → back
  };
  const rightArm: BoneDelta = {
    x: 0,
    y: swingR * 0.08,
    z: -swingR * 1.05, // mirrored: +flex on right sample is opposite phase
  };

  // Elbow flex on local X (both sides)
  const leftFore: BoneDelta = { x: elbowL * 0.85, y: 0, z: 0 };
  const rightFore: BoneDelta = { x: elbowR * 0.85, y: 0, z: 0 };

  // Slight hip abduction from list (stance side)
  const list = g.pelvisList;

  return {
    // Hip pitch kept near 0 — forward list was stacking hips+spine+mood lean
    hips: {
      x: deg(g.trunkLean * 0.08),
      y: deg(g.pelvisRot),
      z: deg(g.pelvisList),
    },
    spine: {
      x: deg(g.trunkLean * 0.22),
      y: deg(-g.pelvisRot * 0.4 + g.shoulderYaw * 0.3),
      z: deg(-g.pelvisList * 0.45),
    },
    spine1: {
      x: deg(g.trunkLean * 0.12),
      y: deg(g.shoulderYaw * 0.5),
      z: deg(-g.pelvisList * 0.2),
    },
    spine2: {
      x: deg(g.trunkLean * 0.06),
      y: deg(g.shoulderYaw * 0.35),
      z: 0,
    },
    leftUpLeg: {
      x: deg(g.leftHipFlex),
      y: deg(-list * 0.15),
      z: deg(-list * 0.35),
    },
    rightUpLeg: {
      x: deg(g.rightHipFlex),
      y: deg(list * 0.15),
      z: deg(list * 0.35),
    },
    leftLeg: { x: deg(-g.leftKneeFlex), y: 0, z: 0 },
    rightLeg: { x: deg(-g.rightKneeFlex), y: 0, z: 0 },
    leftFoot: { x: deg(g.leftAnkle), y: 0, z: 0 },
    rightFoot: { x: deg(g.rightAnkle), y: 0, z: 0 },
    leftShoulder: {
      x: 0,
      y: deg(g.shoulderYaw * 0.12),
      z: deg(-g.leftArmFlex * 0.12),
    },
    rightShoulder: {
      x: 0,
      y: deg(-g.shoulderYaw * 0.12),
      z: deg(g.rightArmFlex * 0.12),
    },
    leftArm,
    rightArm,
    leftForeArm: leftFore,
    rightForeArm: rightFore,
    leftHand: { x: deg(3), y: 0, z: deg(g.leftArmFlex > 0 ? -4 : 2) },
    rightHand: { x: deg(3), y: 0, z: deg(g.rightArmFlex > 0 ? 4 : -2) },
  };
}
