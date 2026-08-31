/**
 * astra_footstep_gait.mjs — Footstep-first gait sampler: plans foot plants, then solves the body to them.
 *
 * Ported from astra-complete.zip (src/lib/*.ts) by transpiling the
 * TypeScript to ESM and rewriting module specifiers to /static/js/ paths.
 * Behaviour is unchanged from the source package.
 */
import * as THREE from "three";
const TAU = Math.PI * 2;
function sm(t) {
  const x = Math.max(0, Math.min(1, t));
  return x * x * (3 - 2 * x);
}
function pulse(u, t0, w) {
  let d = Math.abs(u - t0);
  if (d > 0.5) d = 1 - d;
  if (d > w) return 0;
  return 0.5 + 0.5 * Math.cos(d / w * Math.PI);
}
function createFootstepState() {
  return {
    plantL: new THREE.Vector3(),
    plantR: new THREE.Vector3(),
    outL: new THREE.Vector3(),
    outR: new THREE.Vector3(),
    haveOut: false,
    nextL: new THREE.Vector3(),
    nextR: new THREE.Vector3(),
    stanceL: true,
    stanceR: true,
    init: false
  };
}
function localPhase(u, half) {
  let s = u - half;
  if (s < 0) s += 1;
  return s;
}
function stanceWeight(s) {
  if (s < 0.06) return sm(s / 0.06);
  if (s < 0.5) return 1;
  if (s < 0.58) return 1 - sm((s - 0.5) / 0.08);
  return 0;
}
function swingWeight(s) {
  if (s < 0.55) return 0;
  if (s < 0.62) return sm((s - 0.55) / 0.07);
  if (s < 0.95) return 1;
  return 1 - sm((s - 0.95) / 0.05);
}
function predictPlant(out, root, forward, right, side, hipWidth, stride, along, floorY) {
  out.copy(root);
  out.addScaledVector(forward, along * stride);
  out.addScaledVector(right, side * hipWidth);
  out.y = floorY;
  return out;
}
function sampleFootstepGait(state, input) {
  const u = (input.phase % TAU + TAU) % TAU / TAU;
  const walk = Math.max(0, Math.min(1, input.walk));
  const sc = input.scales ?? {};
  const stride = (sc.stride ?? 0.26) * (0.4 + 0.6 * walk);
  const hipW = sc.hipWidth ?? 0.085;
  const clear = sc.clearance ?? 0.08;
  const sway = (sc.sway ?? 1.25) * walk;
  const armAmp = (sc.armAmp ?? 1) * walk;
  const bobAmp = (sc.bobAmp ?? 0.028) * walk;
  const floorY = input.floorY;
  const forward = new THREE.Vector3(Math.sin(input.yaw), 0, Math.cos(input.yaw));
  const right = new THREE.Vector3(forward.z, 0, -forward.x);
  const sL = localPhase(u, 0);
  const sR = localPhase(u, 0.5);
  const stL = stanceWeight(sL);
  const stR = stanceWeight(sR);
  const swL = swingWeight(sL);
  const swR = swingWeight(sR);
  if (!state.init) {
    predictPlant(state.plantL, input.root, forward, right, 1, hipW, stride, 0.25, floorY);
    predictPlant(state.plantR, input.root, forward, right, -1, hipW, stride, -0.2, floorY);
    state.nextL.copy(state.plantL);
    state.nextR.copy(state.plantR);
    state.stanceL = true;
    state.stanceR = true;
    state.init = true;
  }
  const nowStanceL = stL > 0.2;
  const nowStanceR = stR > 0.2;
  if (state.stanceL && !nowStanceL) {
    predictPlant(state.nextL, input.root, forward, right, 1, hipW, stride, 0.55, floorY);
  }
  if (state.stanceR && !nowStanceR) {
    predictPlant(state.nextR, input.root, forward, right, -1, hipW, stride, 0.55, floorY);
  }
  if (!state.stanceL && nowStanceL) {
    state.plantL.copy(state.nextL);
    state.plantL.y = floorY;
  }
  if (!state.stanceR && nowStanceR) {
    state.plantR.copy(state.nextR);
    state.plantR.y = floorY;
  }
  const maxDist = Math.max(0.4, stride * 1.6);
  const pullPlant = (plant, side, along) => {
    const dx = plant.x - input.root.x;
    const dz = plant.z - input.root.z;
    const d = Math.hypot(dx, dz);
    if (d > maxDist) {
      predictPlant(plant, input.root, forward, right, side, hipW, stride, along, floorY);
    }
    plant.y = floorY;
  };
  if (nowStanceL) pullPlant(state.plantL, 1, 0.05);
  else pullPlant(state.nextL, 1, 0.55);
  if (nowStanceR) pullPlant(state.plantR, -1, 0.05);
  else pullPlant(state.nextR, -1, 0.55);
  if (nowStanceL && walk > 0.1) {
    const t = Math.min(1, sL / 0.55);
    const back = -0.12 * stride * t;
    const ideal = new THREE.Vector3();
    predictPlant(ideal, input.root, forward, right, 1, hipW, stride, back / Math.max(1e-4, stride), floorY);
    state.plantL.lerp(ideal, 0.08);
    state.plantL.y = floorY;
  }
  if (nowStanceR && walk > 0.1) {
    const t = Math.min(1, sR / 0.55);
    const back = -0.12 * stride * t;
    const ideal = new THREE.Vector3();
    predictPlant(ideal, input.root, forward, right, -1, hipW, stride, back / Math.max(1e-4, stride), floorY);
    state.plantR.lerp(ideal, 0.08);
    state.plantR.y = floorY;
  }
  state.stanceL = nowStanceL;
  state.stanceR = nowStanceR;
  const leftFoot = new THREE.Vector3();
  const rightFoot = new THREE.Vector3();
  if (swL > 0.01) {
    const t = Math.max(0, Math.min(1, (sL - 0.55) / 0.45));
    const ease = sm(t);
    leftFoot.lerpVectors(state.plantL, state.nextL, ease);
    const h = Math.sin(t * Math.PI) * clear * (0.7 + 0.3 * walk);
    leftFoot.y = floorY + h;
    leftFoot.addScaledVector(right, 0.012 * Math.sin(t * Math.PI));
  } else {
    leftFoot.copy(state.plantL);
    leftFoot.y = floorY;
  }
  if (swR > 0.01) {
    const t = Math.max(0, Math.min(1, (sR - 0.55) / 0.45));
    const ease = sm(t);
    rightFoot.lerpVectors(state.plantR, state.nextR, ease);
    const h = Math.sin(t * Math.PI) * clear * (0.7 + 0.3 * walk);
    rightFoot.y = floorY + h;
    rightFoot.addScaledVector(right, -0.012 * Math.sin(t * Math.PI));
  } else {
    rightFoot.copy(state.plantR);
    rightFoot.y = floorY;
  }
  /* NO TARGET MAY TELEPORT. Two discontinuities lived in this sampler, both
   * measured on the real walk (40 spikes over 3000 frames, feet moving 6-17
   * m/s in a single step of the clock):
   *
   *   - pullPlant snaps a PLANTED foot's target forward whenever the root
   *     outruns it past maxDist -- a purely horizontal jump of 0.10-0.21 m,
   *     which is exactly the "walk"-state population of spikes.
   *   - turn-state phase irregularity latches stance mid-swing, so the foot
   *     leaves its lifted lerp position (8-10 cm up, mid-step) and lands ON
   *     the plant in one frame -- the "turn" population, dVert ~ -0.10 every
   *     ~30 frames like clockwork.
   *
   * Rather than chase each producer, the OUTPUT is rate-limited: the foot may
   * move at most SLEW_HV m/s horizontally and SLEW_VV vertically, so every
   * upstream snap becomes a fast glide over 2-4 frames. Real swing feet peak
   * near 2.8 m/s here, so the caps are far above anything honest. A requested
   * jump beyond SLEW_TELEPORT is accepted wholesale -- that is the body being
   * repositioned (pose reset, room teleport), and a foot crawling half a
   * metre after it would be its own artefact. Runs only in this sampler, so
   * held poses and the floor guard never see it; the guard still gets the
   * last word, and it only ever lifts. */
  const SLEW_HV = 4.5, SLEW_VV = 3.0, SLEW_TELEPORT = 0.5;
  const dtStep = Math.max(1e-3, Math.min(0.1, input.dt ?? 1 / 60));
  const slewFoot = (foot, prev) => {
    const dx = foot.x - prev.x, dy = foot.y - prev.y, dz = foot.z - prev.z;
    const jump = Math.sqrt(dx * dx + dy * dy + dz * dz);
    if (jump > SLEW_TELEPORT) return;                 // genuine reposition
    const h = Math.hypot(dx, dz), hMax = SLEW_HV * dtStep;
    if (h > hMax) {
      const k = hMax / h;
      foot.x = prev.x + dx * k;
      foot.z = prev.z + dz * k;
    }
    const vMax = SLEW_VV * dtStep;
    if (dy > vMax) foot.y = prev.y + vMax;
    else if (dy < -vMax) foot.y = prev.y - vMax;
  };
  if (state.haveOut) {
    slewFoot(leftFoot, state.outL);
    slewFoot(rightFoot, state.outR);
  }
  state.outL.copy(leftFoot);
  state.outR.copy(rightFoot);
  state.haveOut = true;

  const heelL = pulse(u, 0, 0.07) + pulse(u, 1, 0.07);
  const heelR = pulse(u, 0.5, 0.07);
  const absorb = (heelL + heelR) * 0.012 * walk;
  const bob = bobAmp * (0.45 - 0.55 * Math.cos(u * TAU * 2)) - absorb;
  const pelvisList = 8.5 * Math.sin(u * TAU) * sway;
  const pelvisYaw = 7.2 * Math.sin(u * TAU) * sway;
  const pelvisShift = 0.024 * Math.sin(u * TAU) * sway;
  const shoulderYaw = -pelvisYaw * 0.7;
  const leftArm = -Math.cos(u * TAU) * armAmp;
  const rightArm = -Math.cos((u + 0.5) * TAU) * armAmp;
  const leftElbow = 0.15 + 0.55 * Math.max(0, -leftArm);
  const rightElbow = 0.15 + 0.55 * Math.max(0, -rightArm);
  const doubleSup = Math.min(stL, stR);
  const pelvisY = bob - doubleSup * 8e-3 * walk;
  return {
    phase: input.phase,
    leftFoot,
    rightFoot,
    stanceL: stL * walk,
    stanceR: stR * walk,
    heelL: Math.min(1, heelL) * walk,
    heelR: Math.min(1, heelR) * walk,
    swingL: swL * walk,
    swingR: swR * walk,
    pelvisY,
    pelvisShift,
    pelvisList,
    pelvisYaw,
    shoulderYaw,
    leftArm,
    rightArm,
    leftElbow,
    rightElbow,
    bob
  };
}
function footstepArmDeltas(plan) {
  const swingL = plan.leftArm * 0.55;
  const swingR = plan.rightArm * 0.55;
  const elL = plan.leftElbow * 0.55;
  const elR = plan.rightElbow * 0.55;
  return {
    leftArm: { x: -swingL * 0.1, y: -swingL * 0.12, z: -swingL * 1.05 },
    rightArm: { x: -swingR * 0.1, y: swingR * 0.12, z: -swingR * 1.05 },
    leftFore: { x: elL, y: 0, z: elL * 0.08 },
    rightFore: { x: elR, y: 0, z: -elR * 0.08 },
    leftShoulder: { x: -0.03, y: plan.shoulderYaw * Math.PI / 180 * 0.15, z: 0.12 - plan.leftArm * 0.08 },
    rightShoulder: { x: -0.03, y: -plan.shoulderYaw * Math.PI / 180 * 0.15, z: -0.12 + plan.rightArm * 0.08 }
  };
}
function footstepBodyDeltas(plan) {
  const list = plan.pelvisList * Math.PI / 180;
  const yaw = plan.pelvisYaw * Math.PI / 180;
  const sh = plan.shoulderYaw * Math.PI / 180;
  return {
    hips: { x: 0.01, y: yaw, z: list },
    spine: { x: 0.02, y: -yaw * 0.4 + sh * 0.3, z: -list * 0.45 },
    spine1: { x: 0.012, y: sh * 0.5, z: -list * 0.2 },
    spine2: { x: 6e-3, y: sh * 0.35, z: 0 }
  };
}
import { twoBoneIK } from "/static/js/astra_vrm_ik.mjs";
export {
  createFootstepState,
  footstepArmDeltas,
  footstepBodyDeltas,
  sampleFootstepGait,
  twoBoneIK
};
