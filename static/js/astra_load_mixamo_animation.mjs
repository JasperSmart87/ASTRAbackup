/**
 * Mixamo FBX → VRM retarget (ESM).
 * Ported from workspace_import_45z TAKEAWAYS/load-mixamo-animation.ts
 *
 * Usage:
 *   const r = await loadMixamoAnimation('/static/animations/SambaDancing.fbx', vrm);
 *   const mixer = new THREE.AnimationMixer(vrm.scene);
 *   mixer.clipAction(r.clip).play();
 */
import * as THREE from "/static/js/vendor/three.module.min.js";
// FBXLoader (r15x) expects ColorManagement.colorSpaceToWorking — older/min three lacks it.
if (THREE.ColorManagement) {
  if (typeof THREE.ColorManagement.colorSpaceToWorking !== "function") {
    THREE.ColorManagement.colorSpaceToWorking = (c) => c;
  }
  if (typeof THREE.ColorManagement.workingToColorSpace !== "function") {
    THREE.ColorManagement.workingToColorSpace = (c) => c;
  }
}
import { FBXLoader } from "/static/js/vendor/jsm/loaders/FBXLoader.js";
import { settings, loadSettings } from "/static/js/astra_settings.mjs?v=eh2";  // ASTRA_CLIP_SMOOTH
import {
  resolveMixamoBone,
  normalizeMixamoShortName,
  CORE_BODY_BONES,
  mixamoVRMRigMap,
} from "/static/js/astra_mixamo_vrm_rig_map.mjs";

export {
  mixamoVRMRigMap,
  resolveMixamoBone,
  normalizeMixamoShortName,
  CORE_BODY_BONES,
};

/**
 * Registered Mixamo clips. Drop FBX into /static/animations/ then re-run retarget.
 * See static/animations/README.md for Mixamo search names.
 */
export const MIXAMO_CLIPS = {
  samba: {
    id: "samba",
    label: "Samba Dancing",
    url: "/static/animations/SambaDancing.fbx",
    recipeHint: null,
  },
  mixamoChar: {
    id: "mixamoChar",
    label: "Mixamo character sample (three.js)",
    url: "/static/animations/mixamo_character.fbx",
    recipeHint: null,
  },
  // Gesture pack — place FBX files (see README) then retarget:
  wave: {
    id: "wave",
    label: "Waving",
    url: "/static/animations/Waving.fbx",
    recipeHint: "wave",
  },
  point: {
    id: "point",
    label: "Pointing",
    url: "/static/animations/Pointing.fbx",
    recipeHint: "point",
  },
  highFive: {
    id: "highFive",
    label: "Standing Greeting / High Five",
    url: "/static/animations/StandingGreeting.fbx",
    recipeHint: "highFive",
  },
  fistBump: {
    id: "fistBump",
    label: "Punching (fist-bump proxy)",
    url: "/static/animations/Punching.fbx",
    recipeHint: "fistBump",
  },
  walk: {
    id: "walk",
    label: "Walking",
    url: "/static/animations/Walking.fbx",
    recipeHint: null,
  },
  walkStart: {
    id: "walkStart",
    label: "Female Start Walking",
    url: "/static/animations/FemaleStartWalking.fbx",
    recipeHint: null,
  },
  walkStop: {
    id: "walkStop",
    label: "Female Stop Walking",
    url: "/static/animations/FemaleStopWalking.fbx",
    recipeHint: null,
  },
  walkStopStart: {
    id: "walkStopStart",
    label: "Female Stop And Start Walking",
    url: "/static/animations/FemaleStopAndStartWalking.fbx",
    recipeHint: null,
  },
  idle: {
    id: "idle",
    label: "Idle",
    url: "/static/animations/Idle.fbx",
    recipeHint: null,
  },
  bored: {
    id: "bored",
    label: "Bored",
    url: "/static/animations/Bored.fbx",
    recipeHint: null,
  },
  situpToIdle: {
    id: "situpToIdle",
    label: "Situp To Idle",
    url: "/static/animations/SitupToIdle.fbx",
    recipeHint: null,
  },
  turn: {
    id: "turn",
    label: "Right Turn / Turning",
    url: "/static/animations/Turning.fbx",
    recipeHint: null,
  },
  turnLeft: {
    id: "turnLeft",
    label: "Left Turn",
    url: "/static/animations/LeftTurn.fbx",
    recipeHint: null,
  },
  turnRight: {
    id: "turnRight",
    label: "Right Turn (alias)",
    url: "/static/animations/Turning.fbx",
    recipeHint: null,
  },
};

/** List clip ids whose FBX is expected under /static/animations/ */
export function listMixamoClipIds() {
  return Object.keys(MIXAMO_CLIPS);
}

function findMixamoClip(asset) {
  if (!asset.animations?.length) return null;
  return (
    THREE.AnimationClip.findByName(asset.animations, "mixamo.com") ||
    asset.animations.find((a) => /mixamo/i.test(a.name)) ||
    asset.animations[0] ||
    null
  );
}

function measureMixamoHeight(asset) {
  asset.updateMatrixWorld(true);
  const _v = new THREE.Vector3();
  let hipsY = 0;
  let headY = 0;
  let footY = Infinity;
  let hasHead = false;
  let hasFoot = false;

  asset.traverse((o) => {
    const short = normalizeMixamoShortName(o.name);
    if (!short) return;
    o.getWorldPosition(_v);
    if (short === "Hips") hipsY = _v.y;
    if (short === "Head") {
      headY = _v.y;
      hasHead = true;
    }
    if (short === "LeftFoot" || short === "RightFoot") {
      footY = Math.min(footY, _v.y);
      hasFoot = true;
    }
  });

  let height = 0;
  if (hasHead && hasFoot && Number.isFinite(footY)) {
    height = Math.abs(headY - footY);
  } else if (Math.abs(hipsY) > 1e-4) {
    height = Math.abs(hipsY) / 0.55;
  } else {
    height = 100;
  }
  return { hipsY: Math.abs(hipsY) || height * 0.55, height };
}

function measureVrmHeight(vrm) {
  const h = vrm.humanoid;
  if (!h) return { hipsY: 1, height: 1.6 };

  const rest = h.normalizedRestPose;
  const hipsY = Math.abs(rest?.hips?.position?.[1] ?? 1);

  const head = h.getNormalizedBoneNode("head");
  const foot =
    h.getNormalizedBoneNode("leftFoot") ||
    h.getNormalizedBoneNode("rightFoot");
  const hips = h.getNormalizedBoneNode("hips");

  if (head && foot && hips) {
    vrm.scene.updateMatrixWorld(true);
    const a = new THREE.Vector3();
    const b = new THREE.Vector3();
    head.getWorldPosition(a);
    foot.getWorldPosition(b);
    const height = Math.max(0.5, Math.abs(a.y - b.y));
    hips.getWorldPosition(a);
    return { hipsY: Math.abs(a.y) || hipsY, height };
  }

  return { hipsY, height: hipsY / 0.55 };
}

function buildRestPoseTable(asset, vrm) {
  asset.updateMatrixWorld(true);
  const table = new Map();
  const qRest = new THREE.Quaternion();
  const qParent = new THREE.Quaternion();

  asset.traverse((o) => {
    if (!o.parent) return;
    const bone = resolveMixamoBone(o.name, vrm);
    if (!bone) return;
    if (!vrm.humanoid?.getNormalizedBoneNode(bone)) return;

    o.getWorldQuaternion(qRest);
    o.parent.getWorldQuaternion(qParent);
    const entry = {
      restInverse: qRest.clone().invert(),
      parentRestWorld: qParent.clone(),
    };
    table.set(o.name, entry);
    const short = normalizeMixamoShortName(o.name);
    if (short) {
      table.set("mixamorig" + short, entry);
      table.set("mixamorig:" + short, entry);
    }
  });

  return table;
}

function findRest(table, mixamoName, asset, vrm) {
  if (table.has(mixamoName)) return table.get(mixamoName);
  const node =
    asset.getObjectByName(mixamoName) ||
    asset.getObjectByName(mixamoName.replace(":", "")) ||
    asset.getObjectByName(mixamoName.replace("mixamorig", "mixamorig:"));
  if (!node?.parent) return null;
  const bone = resolveMixamoBone(mixamoName, vrm);
  if (!bone) return null;
  const qRest = new THREE.Quaternion();
  const qParent = new THREE.Quaternion();
  node.getWorldQuaternion(qRest).invert();
  node.parent.getWorldQuaternion(qParent);
  const entry = { restInverse: qRest.clone(), parentRestWorld: qParent.clone() };
  table.set(mixamoName, entry);
  return entry;
}

/**
 * Batch 20261014-1305-clipsmooth (ASTRA_CLIP_SMOOTH, vessel flag clip_smooth; 0 = the old behaviour).
 * Load-time filter for single-frame pops in rotation tracks. A pop is one key-to-key step that is
 * both big (>= minDeg) and many times (>= ratio) the mean of its neighbouring steps (±3 keys), so
 * steady fast motion (a swinging leg, a punch) is never touched. Only the keys strictly inside a
 * ±spread window round the pop are re-eased (slerp between the window's own end keys), so the
 * pose before and after the pop - the intended motion - is kept. The first and last keys are never
 * changed (loop seams stay exact) and position tracks (hips root motion) are never touched.
 * The source FBX files are not modified; this only rewrites the in-memory retargeted values.
 * Dances and punches are left exactly as authored (their sharp hits are the intended motion):
 * see CLIP_SMOOTH_SKIP, matched against the clip name and the FBX URL.
 */
export const CLIP_SMOOTH_SKIP = /samba|danc|punch/i;
export function smoothClipPops(times, values, opts = {}) {
  const minRad = ((opts.minDeg ?? 10) * Math.PI) / 180;
  const ratio = opts.ratio ?? 3;
  const spread = opts.spread ?? 2;
  const n = times.length;
  if (n < 4 || values.length !== n * 4) return { values, fixed: 0, worstBeforeDeg: 0 };
  const qa = new THREE.Quaternion(), qb = new THREE.Quaternion();
  const steps = new Float64Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    qa.fromArray(values, i * 4); qb.fromArray(values, (i + 1) * 4);
    steps[i] = qa.angleTo(qb);
  }
  const out = values.slice();
  let fixed = 0, worst = 0;
  let lastHi = -1;
  for (let k = 0; k < n - 1; k++) {
    const s = steps[k];
    if (s < minRad) continue;
    let sum = 0, cnt = 0;
    for (let j = k - 3; j <= k + 3; j++) {
      if (j === k || j < 0 || j >= n - 1) continue;
      sum += steps[j]; cnt++;
    }
    const local = cnt ? sum / cnt : 0;
    if (s < ratio * Math.max(local, (2 * Math.PI) / 180)) continue;
    const lo = Math.max(0, k - spread + 1), hi = Math.min(n - 1, k + spread);
    if (lo <= lastHi) continue;                 // windows never overlap
    if (hi - lo < 2) continue;                  // nothing strictly inside to re-ease
    const t0 = times[lo], t1 = times[hi];
    qa.fromArray(out, lo * 4); qb.fromArray(out, hi * 4);
    for (let i = lo + 1; i < hi; i++) {
      const u = (times[i] - t0) / Math.max(1e-6, t1 - t0);   // even steps across the window
      const q = qa.clone().slerp(qb, u);
      q.toArray(out, i * 4);
    }
    lastHi = hi;
    fixed++;
    worst = Math.max(worst, (s * 180) / Math.PI);
  }
  return { values: out, fixed, worstBeforeDeg: worst };
}

/**
 * Retarget an already-loaded Mixamo FBX group onto a VRM.
 * @returns {{ clip, duration, trackCount, mappedBones, unmappedTracks, hipsScale, sourceName, coreCoverage, notes }}
 */
export function retargetMixamoToVrm(asset, vrm, clipName = "vrmMixamo", opts = {}) {
  const notes = [];
  const smoothOn = !!settings.clip_smooth &&
    !CLIP_SMOOTH_SKIP.test(String(clipName)) && !CLIP_SMOOTH_SKIP.test(String(opts.sourceUrl || ""));
  const clip = findMixamoClip(asset);
  if (!clip) {
    throw new Error("No AnimationClip found in FBX (expected mixamo.com)");
  }

  asset.updateMatrixWorld(true);
  vrm.scene.updateMatrixWorld(true);

  const mixamoH = measureMixamoHeight(asset);
  const vrmH = measureVrmHeight(vrm);

  let hipsPositionScale = vrmH.hipsY / Math.max(1e-6, mixamoH.hipsY);
  const heightScale = vrmH.height / Math.max(1e-6, mixamoH.height);
  if (
    (mixamoH.height > 10 && vrmH.height < 5) ||
    (mixamoH.hipsY > 10 && vrmH.hipsY < 5)
  ) {
    hipsPositionScale = heightScale;
    notes.push(
      `Unit fix: Mixamo height ${mixamoH.height.toFixed(1)} → VRM ${vrmH.height.toFixed(2)} (scale ${hipsPositionScale.toFixed(4)})`
    );
  } else {
    notes.push(
      `Hips scale ${hipsPositionScale.toFixed(4)} (mixamo hipsY ${mixamoH.hipsY.toFixed(2)}, vrm ${vrmH.hipsY.toFixed(2)})`
    );
  }

  if (hipsPositionScale > 10 || hipsPositionScale < 0.0001) {
    hipsPositionScale = heightScale;
    notes.push(`Scale reclamped to height ratio ${hipsPositionScale.toFixed(4)}`);
  }

  const restTable = buildRestPoseTable(asset, vrm);
  const metaVersion = vrm.meta?.metaVersion;
  const tracks = [];
  const mappedBones = [];
  const unmappedTracks = [];
  const _quatA = new THREE.Quaternion();
  const smoothed = [];

  for (const track of clip.tracks) {
    const dot = track.name.lastIndexOf(".");
    if (dot < 0) continue;
    const mixamoRigName = track.name.slice(0, dot);
    const propertyName = track.name.slice(dot + 1);

    const vrmBoneName = resolveMixamoBone(mixamoRigName, vrm);
    if (!vrmBoneName) {
      unmappedTracks.push(track.name);
      continue;
    }

    const vrmNode = vrm.humanoid?.getNormalizedBoneNode(vrmBoneName);
    if (!vrmNode?.name) {
      unmappedTracks.push(track.name + " (no VRM node)");
      continue;
    }

    if (track instanceof THREE.QuaternionKeyframeTrack) {
      const rest = findRest(restTable, mixamoRigName, asset, vrm);
      if (!rest) {
        unmappedTracks.push(track.name + " (no rest)");
        continue;
      }

      const values = track.values.slice();
      for (let i = 0; i < values.length; i += 4) {
        _quatA.fromArray(values, i);
        _quatA.premultiply(rest.parentRestWorld).multiply(rest.restInverse);
        _quatA.toArray(values, i);
      }

      if (metaVersion === "0") {
        for (let i = 0; i < values.length; i += 4) {
          values[i] = -values[i];
          values[i + 2] = -values[i + 2];
        }
      }

      let qValues = values;
      if (smoothOn) {
        const sm = smoothClipPops(track.times, values);
        if (sm.fixed) {
          qValues = sm.values;
          smoothed.push(`${vrmBoneName} ${sm.fixed}x (worst ${sm.worstBeforeDeg.toFixed(0)}°)`);
        }
      }
      tracks.push(
        new THREE.QuaternionKeyframeTrack(
          `${vrmNode.name}.${propertyName}`,
          track.times,
          qValues
        )
      );
      if (!mappedBones.includes(vrmBoneName)) mappedBones.push(vrmBoneName);
    } else if (track instanceof THREE.VectorKeyframeTrack) {
      if (vrmBoneName !== "hips") {
        unmappedTracks.push(track.name + " (skip non-hips pos)");
        continue;
      }
      if (!/position/i.test(propertyName)) {
        unmappedTracks.push(track.name);
        continue;
      }

      const values = track.values.map((v, i) => {
        let out = v * hipsPositionScale;
        if (metaVersion === "0" && i % 3 !== 1) out = -out;
        return out;
      });

      tracks.push(
        new THREE.VectorKeyframeTrack(
          `${vrmNode.name}.${propertyName}`,
          track.times,
          values
        )
      );
      if (!mappedBones.includes(vrmBoneName)) mappedBones.push(vrmBoneName);
    } else {
      unmappedTracks.push(track.name + " (unsupported track type)");
    }
  }

  if (tracks.length === 0) {
    throw new Error(
      "Retarget produced 0 tracks — bone names may not match Mixamo rig"
    );
  }

  const coreHits = CORE_BODY_BONES.filter((b) => mappedBones.includes(b)).length;
  const coreCoverage = coreHits / CORE_BODY_BONES.length;
  notes.push(
    `Mapped ${mappedBones.length} bones, ${tracks.length} tracks, core ${(coreCoverage * 100).toFixed(0)}%`
  );

  if (smoothed.length) notes.push(`Clip smooth: ${smoothed.join(", ")}`);

  try {
    if (vrm.humanoid && "autoUpdateHumanBones" in vrm.humanoid) {
      vrm.humanoid.autoUpdateHumanBones = true;
    }
  } catch (_) {
    /* optional */
  }

  const out = new THREE.AnimationClip(clipName, clip.duration, tracks);
  return {
    clip: out,
    duration: clip.duration,
    trackCount: tracks.length,
    mappedBones,
    unmappedTracks: unmappedTracks.slice(0, 40),
    hipsScale: hipsPositionScale,
    sourceName: clip.name,
    coreCoverage,
    notes,
  };
}

/**
 * Load Mixamo FBX from URL and retarget onto VRM.
 */
export async function loadMixamoAnimation(url, vrm, clipName) {
  const loader = new FBXLoader();
  const asset = await loader.loadAsync(url);
  await loadSettings();                          // cached; clip_smooth stays off if unreachable
  return retargetMixamoToVrm(asset, vrm, clipName ?? "vrmMixamo", { sourceUrl: url });
}

export async function mixamoLoaderAvailable() {
  try {
    await import("/static/js/vendor/jsm/loaders/FBXLoader.js");
    return true;
  } catch (_) {
    return false;
  }
}

export async function loadMixamoFbx(url) {
  const { FBXLoader: L } = await import(
    "/static/js/vendor/jsm/loaders/FBXLoader.js"
  );
  const loader = new L();
  return new Promise((resolve, reject) => {
    loader.load(url, resolve, undefined, reject);
  });
}

/** Lab probe: await window.__mixamoProbe() */
export async function probeSamba() {
  const ok = await mixamoLoaderAvailable();
  if (!ok) return { ok: false, error: "FBXLoader missing" };
  try {
    const group = await loadMixamoFbx(MIXAMO_CLIPS.samba.url);
    const clips = group.animations || [];
    const bones = [];
    group.traverse((o) => {
      if (o.isBone || (o.name && /mixamo|Hips|Arm|Leg/i.test(o.name))) {
        bones.push(o.name);
      }
    });
    return {
      ok: true,
      clipCount: clips.length,
      clipNames: clips.map((c) => c.name),
      duration: clips[0]?.duration,
      boneSample: bones.slice(0, 40),
      boneCount: bones.length,
    };
  } catch (e) {
    return { ok: false, error: String(e?.message || e) };
  }
}

if (typeof window !== "undefined") {
  window.__mixamoProbe = probeSamba;
}
