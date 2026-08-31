/**
 * astra_vessel_glb.mjs
 * Live vessel using models from astra-vessel.zip:
 *   /static/models/astra-realistic.glb (Ready Player Me / Wolf3D)  — default
 *   /static/models/astra.glb           (VRoid anime)
 *
 * Rig + gait: astra_rig.mjs (character-space feminine walk).
 * Foot plant IK: astra_ik.mjs (from zip two-bone-ik.ts).
 * Soft tissue: spring jiggle (from zip jiggle.ts).
 * Mood: affect.py via /state + postMessage.
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { MeshoptDecoder } from "/static/js/vendor/jsm/libs/meshopt_decoder.module.js";
import { Rig, poseWalk, strideLength, bodyOffset } from "/static/js/astra_rig.mjs";
import { applyFootIK, createFootPlant, stanceWeights } from "/static/js/astra_ik.mjs";

/** Meshopt must be ready before any meshopt-compressed GLB (astra.glb). */
let _meshoptReady = null;
function ensureMeshopt() {
  if (_meshoptReady) return _meshoptReady;
  _meshoptReady = Promise.resolve(MeshoptDecoder.ready).then(function () {
    return MeshoptDecoder;
  });
  return _meshoptReady;
}

const ROOM = 10;
const HALF = ROOM / 2 - 0.55;
const HEIGHT = 1.66; // adult female reference height, metres
const MODELS = {
  realistic: "/static/models/astra-realistic.glb",
  anime: "/static/models/astra.glb",
};

const moodState = {
  valence: 0.25,
  arousal: 0.35,
  curiosity: 0.4,
  tone: "warm",
  cog: "idle",
  _pal: null,
  _prof: null,
};

function toneFromValence(v) {
  if (window.AstraMood) return window.AstraMood.toneFromValence(v);
  if (v > 0.45) return "buoyant";
  if (v > 0.15) return "warm";
  if (v > -0.15) return "even";
  if (v > -0.45) return "subdued";
  return "raw";
}

function fullPalette(m) {
  if (window.AstraMood) return window.AstraMood.paletteFromMood(m, m.cog || m.cognitive_state);
  return {
    tone: toneFromValence(m.valence || 0),
    rim: 0xffb7d5, glow: 0xe8b4d4, blush: 0xff9ec8,
    smile: (m.valence || 0), browRaise: (m.curiosity || 0) * 0.4,
    eyeOpen: 0.8, eyeGlow: 0.3, posture: (m.valence || 0) * 0.4,
    breathRate: 0.5 + Math.max(0, m.arousal || 0) * 0.5,
    floatAmp: 0.02, energy: "settled", cognitive: m.cog || "idle",
  };
}

function actionProfile(m) {
  if (window.AstraMood) return window.AstraMood.profileFromMood(m, m.cog || m.cognitive_state);
  return {
    action: "walk", label: "steady walk", moveSpeed: 0.9, stepBob: 0.018,
    stride: 0.34, knee: 0.45, armSwing: 0.35, lean: 0.04, headPitch: 0,
  };
}

function polishMaterials(root, kind) {
  root.traverse((obj) => {
    if (!obj.isMesh || !obj.material) return;
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const m of mats) {
      if (!m) continue;
      m.side = THREE.FrontSide;
      const n = `${obj.name} ${m.name || ""}`.toLowerCase();
      if (/eye|iris|cornea|sclera/.test(n) && !/brow|lash/.test(n)) {
        if (m.emissive) {
          m.emissive = new THREE.Color(0x203050);
          m.emissiveIntensity = 0.25;
        }
        m.roughness = Math.min(m.roughness ?? 0.4, 0.25);
      }
      if (/skin|face|body|head/.test(n) && !/outfit|cloth|top|bottom|hair/.test(n)) {
        if (kind === "realistic" && m.color) {
          // zip skin-materials ASTRA_IDENTITY warmth
          m.color.multiply(new THREE.Color(0xfff2ea));
          if (m.emissive) {
            m.emissive.set(0xd49284);
            m.emissiveIntensity = 0.035;
          }
        }
        m.roughness = m.roughness != null ? Math.min(m.roughness, 0.62) : 0.55;
        if ("sheen" in m) {
          m.sheen = 0.2;
          m.sheenRoughness = 0.65;
          if (m.sheenColor) m.sheenColor.set(0xe8b8a4);
        }
      }
      if (/iris|eye/.test(n) && !/brow|lash|line/.test(n) && kind === "realistic") {
        // cool steel-blue iris identity from zip
        if (m.color) m.color.lerp(new THREE.Color(0x2f5f7a), 0.35);
      }
      if (/hair/.test(n)) m.roughness = 0.45;
      m.needsUpdate = true;
    }
  });
}

function buildRoom(scene) {
  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(ROOM, ROOM),
    new THREE.MeshStandardMaterial({ color: 0x12151c, roughness: 0.92 })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);
  const grid = new THREE.GridHelper(ROOM, 20, 0x2a3344, 0x1a2030);
  grid.position.y = 0.01;
  scene.add(grid);

  scene.add(new THREE.AmbientLight(0xc4d0e0, 0.5));
  scene.add(new THREE.HemisphereLight(0xffe8d8, 0x1a2030, 0.4));
  const key = new THREE.DirectionalLight(0xfff2ea, 1.0);
  key.position.set(3.5, 7, 2.5);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.camera.near = 0.5;
  key.shadow.camera.far = 20;
  key.shadow.camera.left = -5;
  key.shadow.camera.right = 5;
  key.shadow.camera.top = 5;
  key.shadow.camera.bottom = -5;
  key.shadow.bias = -0.0012;
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xa8c8ff, 0.3);
  fill.position.set(-4, 2, -1);
  scene.add(fill);
  const rim = new THREE.PointLight(0xffb7d5, 0.45, 12, 2);
  rim.position.set(0, 2.4, 0);
  scene.add(rim);
  scene.userData.rim = rim;

  scene.userData.crystals = [];
  for (let j = 0; j < 6; j++) {
    const c = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.09 + Math.random() * 0.05, 0),
      new THREE.MeshStandardMaterial({
        color: 0x7ddea8, emissive: 0x3a8a60, emissiveIntensity: 0.3, metalness: 0.25, roughness: 0.35,
      })
    );
    c.position.set((Math.random() - 0.5) * 6.5, 0.22, (Math.random() - 0.5) * 6.5);
    c.userData.bob = Math.random() * 6.28;
    c.userData.baseY = c.position.y;
    scene.add(c);
    scene.userData.crystals.push(c);
  }
}

function applyMoodMaterials(root, pal) {
  root.traverse((obj) => {
    if (!obj.isMesh || !obj.material) return;
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const m of mats) {
      if (!m || !m.emissive) continue;
      const n = `${obj.name} ${m.name || ""}`.toLowerCase();
      if (/eye|iris/.test(n) && !/brow|lash/.test(n)) {
        m.emissiveIntensity = 0.2 + (pal.eyeGlow || 0.3) * 0.8;
      }
    }
  });
}

async function mountVessel(canvas, hud) {
  const companionMode = document.body.classList.contains("mode-companion");
  const params = new URLSearchParams(location.search);
  let modelKind = params.get("model") || localStorage.getItem("astra_vessel_model") || "realistic";
  if (!MODELS[modelKind]) modelKind = "realistic";

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(canvas.clientWidth || window.innerWidth, canvas.clientHeight || window.innerHeight, false);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  scene.background = companionMode ? null : new THREE.Color(0x080a0e);
  scene.fog = companionMode ? null : new THREE.Fog(0x080a0e, 8, 18);
  buildRoom(scene);

  const camera = new THREE.PerspectiveCamera(40, 1, 0.05, 80);
  camera.position.set(0, 1.5, 3.2);
  const controls = new OrbitControls(camera, canvas);
  controls.target.set(0, 1.15, 0);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI / 2 - 0.05;
  controls.minDistance = 1.2;
  controls.maxDistance = 9;

  const aura = new THREE.Mesh(
    new THREE.TorusGeometry(0.32, 0.016, 8, 40),
    new THREE.MeshStandardMaterial({
      color: 0xffb7d5, emissive: 0xffb7d5, emissiveIntensity: 0.45, transparent: true, opacity: 0.5,
    })
  );
  aura.rotation.x = Math.PI / 2;
  aura.position.y = 0.03;
  scene.add(aura);

  const clock = new THREE.Clock();
  let followCam = true;
  const avatarRoot = new THREE.Group();
  scene.add(avatarRoot);

  let rig = null;
  let mixer = null;
  let clips = { walk: null, idle: null };
  let activeAction = null;
  let gaitPhase = 0;
  let walkBlend = 0;
  const footPlantL = createFootPlant();
  const footPlantR = createFootPlant();
  let prevBase = new THREE.Vector3(0, 0, 0);
  let yawRate = 0;
  let prevYaw = 0;
  let blinkTimer = 2.4;
  let blinkValue = 0;
  let gazeTimer = 0;
  const gaze = { yaw: 0, pitch: 0 };
  const gazeTarget = { yaw: 0, pitch: 0 };
  const basePos = new THREE.Vector3(0, 0, 0);
  const target = new THREE.Vector3(0, 0, 0);
  let yaw = 0;
  let modelLabel = modelKind;

  function resize() {
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight || 1;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }
  window.addEventListener("resize", resize);
  resize();

  function goTo(x, z) {
    target.set(
      THREE.MathUtils.clamp(x, -HALF, HALF),
      0,
      THREE.MathUtils.clamp(z, -HALF, HALF)
    );
  }
  function pickWander() {
    goTo((Math.random() * 2 - 1) * HALF * 0.75, (Math.random() * 2 - 1) * HALF * 0.75);
  }
  pickWander();

  canvas.addEventListener("dblclick", (e) => {
    const rect = canvas.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const ny = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(nx, ny), camera);
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    const hit = new THREE.Vector3();
    if (ray.ray.intersectPlane(plane, hit)) goTo(hit.x, hit.z);
  });

  if (hud) hud.textContent = "loading " + modelKind + " model…";

  const loader = new GLTFLoader();
  // Wire meshopt for EXT_meshopt_compression (required by astra.glb)
  let meshoptWired = false;
  async function getLoader() {
    if (!meshoptWired) {
      try {
        const dec = await ensureMeshopt();
        if (dec && typeof loader.setMeshoptDecoder === "function") {
          loader.setMeshoptDecoder(dec);
          meshoptWired = true;
          console.info("[Vessel] MeshoptDecoder ready");
        }
      } catch (e) {
        console.warn("[Vessel] MeshoptDecoder failed:", e);
      }
    }
    return loader;
  }

  function pickClips(animations) {
    const found = { walk: null, idle: null };
    for (const clip of animations || []) {
      const n = (clip.name || "").toLowerCase();
      if (!found.walk && /walk|stride|locomotion/.test(n)) found.walk = clip;
      if (!found.idle && /idle|breath|stand/.test(n)) found.idle = clip;
    }
    return found;
  }

  async function loadModel(kind) {
    const url = MODELS[kind] || MODELS.realistic;
    const L = await getLoader();
    let gltf;
    try {
      gltf = await L.loadAsync(url);
    } catch (err) {
      const msg = String(err && err.message ? err.message : err);
      // clear guidance if meshopt still missing
      if (/meshopt/i.test(msg)) {
        throw new Error(
          msg +
          " — Meshopt decoder failed to init. Try Realistic model, or hard-refresh."
        );
      }
      if (/webp|texture/i.test(msg) && kind === "anime") {
        throw new Error(
          msg +
          " — Anime GLB needs WebP textures. Use Realistic, or update the browser."
        );
      }
      throw err;
    }

    if (mixer) { mixer.stopAllAction(); mixer.uncacheRoot(mixer.getRoot()); mixer = null; }
    activeAction = null;
    while (avatarRoot.children.length) avatarRoot.remove(avatarRoot.children[0]);
    avatarRoot.position.set(basePos.x, 0, basePos.z);
    avatarRoot.rotation.set(0, 0, 0);

    const model = gltf.scene;
    model.traverse((o) => {
      if (o.isMesh) {
        o.castShadow = true;
        o.receiveShadow = true;
        o.frustumCulled = false;
      }
    });

    // Normalise to human scale and plant the feet on the floor.
    let box = new THREE.Box3().setFromObject(model);
    const size = new THREE.Vector3();
    box.getSize(size);
    const scale = HEIGHT / Math.max(size.y, 0.01);
    model.scale.setScalar(scale);
    model.updateMatrixWorld(true);
    box = new THREE.Box3().setFromObject(model);
    const center = new THREE.Vector3();
    box.getCenter(center);
    model.position.x -= center.x;
    model.position.z -= center.z;
    model.position.y -= box.min.y;

    polishMaterials(model, kind);
    avatarRoot.add(model);
    avatarRoot.updateMatrixWorld(true);

    rig = new Rig(avatarRoot, model);

    clips = pickClips(gltf.animations);
    if (clips.walk || clips.idle) {
      mixer = new THREE.AnimationMixer(model);
      const first = clips.idle || clips.walk;
      activeAction = mixer.clipAction(first);
      activeAction.play();
    }

    // reset foot plants on new model
    footPlantL.planted = false; footPlantL.hold = 0;
    footPlantR.planted = false; footPlantR.hold = 0;
    gaitPhase = 0;
    walkBlend = 0;

    modelLabel = kind;
    modelKind = kind;
    try { localStorage.setItem("astra_vessel_model", kind); } catch (_) {}

    const info = rig.summary();
    console.info("[Vessel] rig:", info, "clips:", (gltf.animations || []).map((c) => c.name));
    if (info.missing.length) {
      console.warn("[Vessel] unmapped bones:", info.missing);
    }
    if (hud) hud.textContent = kind + " model online";
    return model;
  }

  try {
    await loadModel(modelKind);
  } catch (e1) {
    console.warn("primary model failed, trying the other one", e1);
    try {
      await loadModel(modelKind === "anime" ? "realistic" : "anime");
    } catch (e2) {
      if (hud) hud.textContent = "GLB load failed";
      throw e2;
    }
  }

  function setMood(m) {
    if (!m) return;
    if (typeof m.valence === "number") moodState.valence = m.valence;
    if (typeof m.arousal === "number") moodState.arousal = m.arousal;
    if (typeof m.curiosity === "number") moodState.curiosity = m.curiosity;
    moodState.tone = m.tone || toneFromValence(moodState.valence);
    if (m.cognitive_state != null || m.cog != null) moodState.cog = m.cognitive_state || m.cog;
    const pack = {
      valence: moodState.valence,
      arousal: moodState.arousal,
      curiosity: moodState.curiosity,
      tone: moodState.tone,
      cog: moodState.cog,
      cognitive_state: moodState.cog,
    };
    const pal = fullPalette(pack);
    const prof = actionProfile(pack);
    moodState._pal = pal;
    moodState._prof = prof;

    if (aura.material) {
      aura.material.color.setHex(typeof pal.rim === "number" ? pal.rim : 0xffb7d5);
      aura.material.emissive.setHex(typeof pal.rim === "number" ? pal.rim : 0xffb7d5);
      aura.material.emissiveIntensity = 0.35 + Math.max(0, moodState.arousal) * 0.45;
      aura.material.opacity = 0.35 + Math.max(0, moodState.valence) * 0.3;
    }
    if (scene.userData.rim) {
      scene.userData.rim.color.setHex(typeof pal.rim === "number" ? pal.rim : 0xffb7d5);
      scene.userData.rim.intensity = 0.3 + Math.max(0, moodState.arousal) * 0.4;
    }
    applyMoodMaterials(avatarRoot, pal);
    if (rig && rig.morphs.smile) rig.morphs.smile(Math.max(0, pal.smile || 0) * 0.6);
    if (rig && rig.morphs.browUp) rig.morphs.browUp(Math.max(0, pal.browRaise || 0) * 0.5);

    if (hud) {
      const bits = [modelLabel, moodState.tone];
      if (prof && prof.label) bits.push(prof.label);
      if (moodState.arousal > 0.55) bits.push("energised");
      if (moodState.curiosity > 0.55) bits.push("curious");
      if (moodState.cog && moodState.cog !== "idle") bits.push(String(moodState.cog));
      hud.textContent = bits.join(" · ");
    }
    const actEl = document.getElementById("vessel-action");
    if (actEl && prof) actEl.textContent = prof.label || prof.action || "—";
    const moodEl = document.getElementById("vessel-mood-line");
    if (moodEl && window.AstraMood) moodEl.textContent = window.AstraMood.moodLine(pack);
  }

  function step(dt, t) {
    const prof = moodState._prof || actionProfile(moodState);
    const pal = moodState._pal || fullPalette(moodState);
    const ar = Math.max(0, moodState.arousal);

    const dx = target.x - basePos.x;
    const dz = target.z - basePos.z;
    const dist = Math.hypot(dx, dz);
    const moving = dist > 0.12;

    let speed = 1.05 * (0.6 + ar * 0.45) * (prof.moveSpeed || 0.9);
    if (moodState.cog === "dreaming") speed *= 0.4;
    if (moodState.cog === "thinking") speed *= 0.35;

    if (moving) {
      const stepDist = Math.min(dist, speed * dt);
      basePos.x += (dx / dist) * stepDist;
      basePos.z += (dz / dist) * stepDist;
      const wantYaw = Math.atan2(dx, dz);
      let d = wantYaw - yaw;
      while (d > Math.PI) d -= Math.PI * 2;
      while (d < -Math.PI) d += Math.PI * 2;
      yaw += d * Math.min(1, dt * 6); // ease into turns instead of snapping
    } else {
      let wanderRate = 0.1 + Math.max(0, moodState.curiosity) * 0.22;
      if (moodState.cog === "thinking") wanderRate *= 0.3;
      if (Math.random() < dt * wanderRate) pickWander();
    }

    walkBlend += ((moving ? 1 : 0) - walkBlend) * Math.min(1, dt * 5);

    // Advance the gait so one stride covers exactly the ground travelled:
    // this is what stops the feet skating.
    if (rig) {
      const stride = Math.max(0.25, strideLength(rig, prof));
      gaitPhase += (Math.PI * 2 * speed * walkBlend * dt) / stride;
      if (gaitPhase > Math.PI * 2) gaitPhase -= Math.PI * 2;
    }

    // Blink + gaze
    blinkTimer -= dt;
    if (blinkTimer <= 0) {
      blinkTimer = (moodState.cog === "dreaming" ? 1.4 : 2.6) + Math.random() * 3.2;
      blinkValue = 1;
    }
    blinkValue = Math.max(0, blinkValue - dt * 9);
    const lidClosed = moodState.cog === "dreaming" ? 0.55 : 0;
    if (rig && rig.morphs.blink) {
      rig.morphs.blink(Math.max(lidClosed, Math.sin(Math.min(1, blinkValue) * Math.PI)));
    }

    gazeTimer -= dt;
    if (gazeTimer <= 0) {
      gazeTimer = 1.6 + Math.random() * 3.4;
      const curious = Math.max(0, moodState.curiosity);
      gazeTarget.yaw = (Math.random() - 0.5) * 0.5 * (0.5 + curious);
      gazeTarget.pitch = (Math.random() - 0.5) * 0.2;
    }
    gaze.yaw += (gazeTarget.yaw - gaze.yaw) * Math.min(1, dt * 3);
    gaze.pitch += (gazeTarget.pitch - gaze.pitch) * Math.min(1, dt * 3);

    // Place the body, then solve the skeleton in character space.
    const off = bodyOffset(rig, gaitPhase, walkBlend);
    const floatY = (pal.floatAmp || 0.02) * (moodState.cog === "dreaming" ? 2.2 : 0.35);
    avatarRoot.rotation.y = yaw;
    avatarRoot.position.set(
      basePos.x + Math.cos(yaw) * off.x,
      off.y + Math.sin(t * 1.3) * floatY,
      basePos.z - Math.sin(yaw) * off.x
    );
    avatarRoot.updateMatrixWorld(true);

    if (mixer) {
      const wantWalk = walkBlend > 0.5 && clips.walk;
      const wantClip = wantWalk ? clips.walk : (clips.idle || clips.walk);
      if (wantClip && (!activeAction || activeAction.getClip() !== wantClip)) {
        const next = mixer.clipAction(wantClip);
        next.reset().play();
        if (activeAction) activeAction.crossFadeTo(next, 0.35, false);
        activeAction = next;
      }
      mixer.update(dt * (wantWalk ? Math.max(0.5, speed / 1.1) : 1));
    } else if (rig) {
      // Character-space walk (zip gait + female clinical markers)
      poseWalk(rig, {
        phase: gaitPhase,
        blend: walkBlend,
        t,
        profile: prof,
        look: gaze,
        dt,
        yawRate,
        accel: {
          x: (basePos.x - prevBase.x) / Math.max(dt, 1e-3),
          y: 0,
          z: (basePos.z - prevBase.z) / Math.max(dt, 1e-3),
        },
      });
      avatarRoot.updateMatrixWorld(true);

      // Foot plant IK — stops skating (zip two-bone-ik applyFootIK)
      if (walkBlend > 0.05) {
        const st = stanceWeights(gaitPhase);
        const forward = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
        const floorY = 0.0;
        const tryIK = (sideKey, plant, stance, sideSign) => {
          const rootB = rig.bones[sideKey + "UpLeg"];
          const midB = rig.bones[sideKey + "Leg"];
          const tipB = rig.bones[sideKey + "Foot"];
          if (!rootB || !midB || !tipB) return;
          const fkFoot = tipB.getWorldPosition(new THREE.Vector3());
          applyFootIK({
            root: rootB,
            mid: midB,
            tip: tipB,
            fkFoot,
            stance: stance * walkBlend,
            floorY,
            forward,
            side: sideSign,
            plant,
            maxWeight: 0.9,
            clearance: 0.014,
          });
        };
        tryIK("left", footPlantL, st.L, 1);
        tryIK("right", footPlantR, st.R, -1);
      }
    }
    prevBase.copy(basePos);
    let dyaw = yaw - prevYaw;
    while (dyaw > Math.PI) dyaw -= Math.PI * 2;
    while (dyaw < -Math.PI) dyaw += Math.PI * 2;
    yawRate = dyaw / Math.max(dt, 1e-3);
    prevYaw = yaw;

    const pulse = 1 + Math.sin(t * (2 + ar * 2)) * 0.07;
    aura.scale.setScalar(pulse);
    aura.position.x = basePos.x;
    aura.position.z = basePos.z;
    aura.rotation.z = t * 0.2;
  }

  function tick() {
    const dt = Math.min(0.05, clock.getDelta());
    const t = clock.elapsedTime;
    step(dt, t);
    for (const c of scene.userData.crystals || []) {
      c.position.y = c.userData.baseY + Math.sin(t * 1.4 + c.userData.bob) * 0.07;
      c.rotation.y = t * 0.35 + c.userData.bob;
    }
    if (followCam) {
      const camDist = companionMode ? 2.1 : 3.4;
      const height = companionMode ? 1.55 : 1.85;
      const lookY = companionMode ? 1.4 : 1.2;
      controls.target.lerp(new THREE.Vector3(basePos.x, lookY, basePos.z), 0.08);
      const behind = new THREE.Vector3(
        Math.sin(yaw) * camDist,
        height,
        Math.cos(yaw) * camDist
      ).add(new THREE.Vector3(basePos.x, 0, basePos.z));
      camera.position.lerp(behind, 0.06);
      camera.lookAt(controls.target);
    }
    controls.update();
    renderer.render(scene, camera);
    requestAnimationFrame(tick);
  }

  setMood(moodState);
  requestAnimationFrame(tick);

  window.addEventListener("message", (ev) => {
    const data = ev.data;
    if (!data || data.type !== "astra-mood") return;
    setMood(data.mood || data);
  });

  function pollState() {
    fetch("/state", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        const m = d.mood || {};
        setMood({
          valence: m.valence,
          arousal: m.arousal,
          curiosity: m.curiosity,
          tone: m.tone,
          cognitive_state: d.cognitive_state || m.cognitive_state,
          vessel_action: d.vessel && d.vessel.action,
        });
      })
      .catch(() => {});
  }
  pollState();
  setInterval(pollState, 3500);

  document.querySelectorAll("[data-vessel-model]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const kind = btn.getAttribute("data-vessel-model");
      if (!kind || !MODELS[kind]) return;
      if (hud) hud.textContent = "loading " + kind + "…";
      try {
        await loadModel(kind);
        setMood(moodState);
        document.querySelectorAll("[data-vessel-model]").forEach((b) => {
          b.dataset.on = b.getAttribute("data-vessel-model") === kind ? "1" : "0";
        });
      } catch (e) {
        if (hud) hud.textContent = "load failed: " + e.message;
        console.error(e);
      }
    });
  });
  document.querySelectorAll("[data-vessel-model]").forEach((b) => {
    b.dataset.on = b.getAttribute("data-vessel-model") === modelKind ? "1" : "0";
  });

  window.__astraVessel = {
    setMood,
    setFollow: (on) => { followCam = !!on; },
    goTo,
    loadModel,
    getModel: () => modelLabel,
    getRig: () => (rig ? rig.summary() : null),
    debug: () => ({
      model: modelLabel,
      rig: rig ? rig.summary() : null,
      gaitPhase,
      walkBlend,
      usingClips: !!mixer,
      pos: basePos.toArray(),
      yaw,
    }),
  };
  return window.__astraVessel;
}

function showFatal(msg) {
  const el = document.getElementById("vessel-error");
  if (el) {
    el.style.display = "block";
    el.textContent = msg;
  }
  const hud = document.getElementById("vessel-hud");
  if (hud) hud.textContent = "load failed";
  console.error("[Vessel GLB]", msg);
}

const canvas = document.getElementById("vessel-canvas");
const hud = document.getElementById("vessel-hud");
if (!canvas) {
  showFatal("Missing #vessel-canvas");
} else {
  mountVessel(canvas, hud).catch((e) => {
    showFatal("Vessel GLB crash: " + (e && e.message ? e.message : e));
  });
}

const followBtn = document.getElementById("vessel-follow");
if (followBtn) {
  followBtn.addEventListener("click", () => {
    const on = followBtn.dataset.on !== "1";
    followBtn.dataset.on = on ? "1" : "0";
    followBtn.textContent = on ? "Follow: on" : "Follow: off";
    if (window.__astraVessel) window.__astraVessel.setFollow(on);
  });
}
const wanderBtn = document.getElementById("vessel-wander");
if (wanderBtn) {
  wanderBtn.addEventListener("click", () => {
    if (window.__astraVessel) {
      window.__astraVessel.goTo((Math.random() * 2 - 1) * HALF, (Math.random() * 2 - 1) * HALF);
    }
  });
}
