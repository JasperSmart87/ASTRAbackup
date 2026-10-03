/**
 * astra_vessel.js — full-figure 3D presence for the dashboard Vessel tab.
 * Procedural humanoid (silver-haired) that walks a small chamber.
 * Mood from /state drives glow, walk pace, and posture.
 *
 * Right-handed Y-up. Walk faces +Z of character group; yaw rotates around Y.
 */
import * as THREE from "three";
import { OrbitControls } from "/static/js/OrbitControls.js";

const ROOM = 10;
const HALF = ROOM / 2 - 0.6;

const moodState = {
  valence: 0,
  arousal: 0.15,
  curiosity: 0.2,
  tone: "even",
  cog: null, // thinking | dreaming | null
};

const tmp = {
  v: new THREE.Vector3(),
  v2: new THREE.Vector3(),
};

function toneFromValence(v) {
  if (v > 0.45) return "buoyant";
  if (v > 0.15) return "warm";
  if (v > -0.15) return "even";
  if (v > -0.45) return "subdued";
  return "raw";
}

function moodColor(tone) {
  const map = {
    buoyant: 0x7ddea8,  // mint happy
    warm: 0xffc48a,     // peach
    even: 0xffb7d5,     // pink default waifu
    subdued: 0xa8b4d8,  // soft periwinkle
    raw: 0xff7a9a,      // candy rose upset
  };
  return map[tone] || map.even;
}

function makeMat(color, opts = {}) {
  return new THREE.MeshStandardMaterial({
    color,
    roughness: opts.roughness ?? 0.55,
    metalness: opts.metalness ?? 0.15,
    emissive: opts.emissive ?? 0x000000,
    emissiveIntensity: opts.emissiveIntensity ?? 0,
  });
}


/** Outfit catalog — recolors core clothes + toggles accessory layers. */
const OUTFITS = {
  sailor: {
    label: "Sailor",
    primary: 0x2a2040,
    trim: 0xf2a8c0,
    accent: 0xffb7d5,
    boots: 0x2a2040,
    skirtScale: 1,
    layers: { sailor: true, lab: false, hoodie: false, mage: false, cyber: false, casual: false },
  },
  lab: {
    label: "Lab coat",
    primary: 0xf4f0ea,
    trim: 0x6a8caf,
    accent: 0x7eb6ff,
    boots: 0x3a3548,
    skirtScale: 0.85,
    layers: { sailor: false, lab: true, hoodie: false, mage: false, cyber: false, casual: false },
  },
  hoodie: {
    label: "Comfy hoodie",
    primary: 0x3d2a4a,
    trim: 0xc9a0dc,
    accent: 0xe0b0ff,
    boots: 0x2a2438,
    skirtScale: 0.55,
    layers: { sailor: false, lab: false, hoodie: true, mage: false, cyber: false, casual: true },
  },
  mage: {
    label: "Magical girl",
    primary: 0xff6b9d,
    trim: 0xffe08a,
    accent: 0xffd6ef,
    boots: 0xffffff,
    skirtScale: 1.15,
    layers: { sailor: true, lab: false, hoodie: false, mage: true, cyber: false, casual: false },
  },
  cyber: {
    label: "Cyber Astra",
    primary: 0x121820,
    trim: 0x3dffe8,
    accent: 0x7af0ff,
    boots: 0x0a0e14,
    skirtScale: 0.7,
    layers: { sailor: false, lab: false, hoodie: false, mage: false, cyber: true, casual: false },
  },
  gothic: {
    label: "Gothic",
    primary: 0x1a1018,
    trim: 0x8b2040,
    accent: 0xc04060,
    boots: 0x0a0608,
    skirtScale: 1.2,
    layers: { sailor: true, lab: false, hoodie: false, mage: false, cyber: false, casual: false },
  },
  summer: {
    label: "Summer",
    primary: 0x7ec8e3,
    trim: 0xfff3b0,
    accent: 0xffb4a2,
    boots: 0xffffff,
    skirtScale: 1.05,
    layers: { sailor: true, lab: false, hoodie: false, mage: false, cyber: false, casual: false },
  },
  midnight: {
    label: "Midnight",
    primary: 0x1a1a40,
    trim: 0x9b7ed9,
    accent: 0xc4b5fd,
    boots: 0x12122a,
    skirtScale: 1.0,
    layers: { sailor: true, lab: false, hoodie: false, mage: true, cyber: false, casual: false },
  },
};

function applyOutfit(figure, outfitId) {
  const o = OUTFITS[outfitId] || OUTFITS.sailor;
  const mats = figure.userData.outfitMats;
  const layers = figure.userData.outfitLayers;
  if (!mats) return;

  const setCol = (mat, hex, emissive) => {
    if (!mat) return;
    mat.color.setHex(hex);
    if (emissive != null) {
      mat.emissive.setHex(emissive);
      mat.emissiveIntensity = 0.2;
    }
  };

  setCol(mats.primary, o.primary);
  setCol(mats.trim, o.trim);
  setCol(mats.accent, o.accent, o.accent);
  setCol(mats.boots, o.boots);
  // keep mood accent mesh in sync base color (tick may override emissive)
  if (figure.userData.accent) {
    figure.userData.accent.color.setHex(o.accent);
    figure.userData.accent.emissive.setHex(o.accent);
  }

  if (figure.userData.skirt) {
    figure.userData.skirt.scale.set(o.skirtScale, 1, o.skirtScale);
  }
  if (figure.userData.skirtRim) {
    figure.userData.skirtRim.scale.set(o.skirtScale, o.skirtScale, 1);
  }

  if (layers) {
    for (const [key, group] of Object.entries(layers)) {
      if (!group) continue;
      const on = !!(o.layers && o.layers[key]);
      group.visible = on;
    }
  }
  if (figure.userData.cyberVisor) {
    figure.userData.cyberVisor.visible = !!(o.layers && o.layers.cyber);
  }
  // casual: hide big skirt, show shorts layer
  if (figure.userData.skirt) {
    figure.userData.skirt.visible = !(o.layers && o.layers.casual);
  }
  if (figure.userData.skirtRim) {
    figure.userData.skirtRim.visible = !(o.layers && o.layers.casual);
  }

  figure.userData.outfitId = outfitId;
  try {
    localStorage.setItem("astra_vessel_outfit", outfitId);
  } catch (_) {}
  return o;
}

function listOutfits() {
  return Object.entries(OUTFITS).map(([id, o]) => ({ id, label: o.label }));
}

/** Build a cute anime-proportioned full-body figure (jointed). */
function createAstraFigure() {
  const root = new THREE.Group();
  root.name = "astra";

  // Soft anime palette
  const skin = makeMat(0xffe4d6, { roughness: 0.75, metalness: 0.02 });
  const blush = makeMat(0xff9aaf, { roughness: 0.8, metalness: 0, emissive: 0xff6b8a, emissiveIntensity: 0.15 });
  const hair = makeMat(0xe8f0ff, { roughness: 0.28, metalness: 0.25 });
  const hairTip = makeMat(0xb8c8f0, { roughness: 0.35, metalness: 0.2 });
  const dress = makeMat(0x2a2040, { roughness: 0.55, metalness: 0.12 });
  const dressTrim = makeMat(0xf2a8c0, { roughness: 0.45, metalness: 0.15 });
  const bootMat = makeMat(0x2a2040, { roughness: 0.55, metalness: 0.15 });
  const accent = makeMat(0xffb7d5, {
    roughness: 0.35,
    metalness: 0.35,
    emissive: 0xff8fb8,
    emissiveIntensity: 0.25,
  });
  root.userData.outfitMats = {
    primary: dress,
    trim: dressTrim,
    accent,
    boots: bootMat,
  };
  const eyeWhite = makeMat(0xfff8fc, { roughness: 0.4, metalness: 0.05 });
  const iris = makeMat(0x7eb6ff, { roughness: 0.25, metalness: 0.2, emissive: 0x4a90e2, emissiveIntensity: 0.2 });
  const pupil = makeMat(0x1a1a28, { roughness: 0.3, metalness: 0.1 });
  const highlight = makeMat(0xffffff, { roughness: 0.2, metalness: 0, emissive: 0xffffff, emissiveIntensity: 0.4 });

  // Hips higher for shorter legs / bigger head (anime scale ~0.9 body)
  const hips = new THREE.Group();
  hips.position.y = 0.88;
  root.add(hips);

  // Skirt (cute pleated-ish cone)
  const skirt = new THREE.Mesh(
    new THREE.CylinderGeometry(0.14, 0.38, 0.32, 16, 1, true),
    dress
  );
  skirt.position.y = -0.02;
  hips.add(skirt);
  const skirtRim = new THREE.Mesh(
    new THREE.TorusGeometry(0.36, 0.025, 8, 24),
    dressTrim
  );
  skirtRim.rotation.x = Math.PI / 2;
  skirtRim.position.y = -0.16;
  hips.add(skirtRim);
  root.userData.skirt = skirt;
  root.userData.skirtRim = skirtRim;

  const pelvis = new THREE.Mesh(new THREE.SphereGeometry(0.14, 12, 10), dress);
  pelvis.scale.set(1.15, 0.7, 0.9);
  pelvis.position.y = 0.06;
  hips.add(pelvis);

  // Torso — slim
  const torso = new THREE.Group();
  torso.position.y = 0.12;
  hips.add(torso);
  const chest = new THREE.Mesh(new THREE.CapsuleGeometry(0.12, 0.22, 6, 12), dress);
  chest.position.y = 0.22;
  chest.scale.set(1.15, 1, 0.85);
  torso.add(chest);
  // collar/bow live on sailor outfit layer (see below)
  const glow = new THREE.Mesh(new THREE.SphereGeometry(0.045, 12, 12), accent);
  glow.position.set(0, 0.2, 0.14);
  torso.add(glow);
  root.userData.glow = glow;
  root.userData.accent = accent;

  // Neck + oversized anime head
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.05, 0.08, 10), skin);
  neck.position.y = 0.42;
  torso.add(neck);

  const head = new THREE.Group();
  head.position.y = 0.62;
  torso.add(head);
  // bigger head
  const skull = new THREE.Mesh(new THREE.SphereGeometry(0.2, 24, 20), skin);
  skull.scale.set(1, 1.05, 0.95);
  head.add(skull);

  // Blush
  const blushL = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), blush);
  blushL.scale.set(1.2, 0.7, 0.4);
  blushL.position.set(-0.1, -0.02, 0.15);
  head.add(blushL);
  const blushR = blushL.clone();
  blushR.position.x = 0.1;
  head.add(blushR);

  // Soft smile (thin torus segment-ish via box)
  const smile = new THREE.Mesh(
    new THREE.TorusGeometry(0.04, 0.008, 6, 12, Math.PI),
    makeMat(0xd4788a, { roughness: 0.6 })
  );
  smile.position.set(0, -0.08, 0.17);
  smile.rotation.set(0.2, 0, Math.PI);
  head.add(smile);
  root.userData.smile = smile;

  // Big anime eyes
  function makeEye(sx) {
    const g = new THREE.Group();
    g.position.set(sx * 0.075, 0.03, 0.155);
    const white = new THREE.Mesh(new THREE.SphereGeometry(0.055, 14, 12), eyeWhite);
    white.scale.set(0.85, 1.15, 0.5);
    g.add(white);
    const ir = new THREE.Mesh(new THREE.SphereGeometry(0.035, 14, 12), iris);
    ir.position.z = 0.02;
    ir.scale.set(0.9, 1.1, 0.6);
    g.add(ir);
    const pu = new THREE.Mesh(new THREE.SphereGeometry(0.016, 10, 8), pupil);
    pu.position.z = 0.04;
    g.add(pu);
    const hi = new THREE.Mesh(new THREE.SphereGeometry(0.012, 8, 6), highlight);
    hi.position.set(-0.012, 0.015, 0.05);
    g.add(hi);
    const hi2 = new THREE.Mesh(new THREE.SphereGeometry(0.007, 8, 6), highlight);
    hi2.position.set(0.01, -0.01, 0.048);
    g.add(hi2);
    // lash top
    const lash = new THREE.Mesh(
      new THREE.BoxGeometry(0.1, 0.012, 0.02),
      makeMat(0x2a2038, { roughness: 0.5 })
    );
    lash.position.set(0, 0.055, 0.02);
    lash.rotation.z = sx * -0.12;
    g.add(lash);
    return { g, pu, ir };
  }
  const eyeL = makeEye(-1);
  const eyeR = makeEye(1);
  head.add(eyeL.g);
  head.add(eyeR.g);
  root.userData.pupils = [eyeL.pu, eyeR.pu];
  root.userData.irises = [eyeL.ir, eyeR.ir];

  // Hair: big volume + twin tails
  const hairCap = new THREE.Mesh(new THREE.SphereGeometry(0.22, 20, 16), hair);
  hairCap.position.y = 0.06;
  hairCap.scale.set(1.08, 1.12, 1.05);
  head.add(hairCap);
  // bangs
  for (let i = -2; i <= 2; i++) {
    const bang = new THREE.Mesh(new THREE.CapsuleGeometry(0.035, 0.1, 4, 8), hair);
    bang.position.set(i * 0.055, 0.02, 0.18);
    bang.rotation.x = 0.5;
    bang.rotation.z = i * -0.08;
    head.add(bang);
  }
  // side hair
  const sideL = new THREE.Mesh(new THREE.CapsuleGeometry(0.05, 0.18, 4, 8), hair);
  sideL.position.set(-0.18, -0.05, 0.02);
  sideL.rotation.z = 0.25;
  head.add(sideL);
  const sideR = sideL.clone();
  sideR.position.x = 0.18;
  sideR.rotation.z = -0.25;
  head.add(sideR);

  // Twin tails
  function makeTail(side) {
    const s = side === "L" ? -1 : 1;
    const anchor = new THREE.Group();
    anchor.position.set(s * 0.16, 0.08, -0.02);
    head.add(anchor);
    const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.055, 0.2, 4, 8), hair);
    upper.position.set(s * 0.06, -0.12, -0.04);
    upper.rotation.z = s * 0.35;
    upper.rotation.x = 0.2;
    anchor.add(upper);
    const mid = new THREE.Mesh(new THREE.CapsuleGeometry(0.045, 0.28, 4, 8), hairTip);
    mid.position.set(s * 0.14, -0.38, -0.06);
    mid.rotation.z = s * 0.15;
    anchor.add(mid);
    const tip = new THREE.Mesh(new THREE.SphereGeometry(0.06, 10, 8), hairTip);
    tip.position.set(s * 0.16, -0.55, -0.05);
    tip.scale.set(1.1, 0.85, 1);
    anchor.add(tip);
    // ribbon
    const rib = new THREE.Mesh(new THREE.SphereGeometry(0.04, 10, 8), accent);
    rib.scale.set(1.4, 0.6, 0.5);
    rib.position.set(s * 0.04, -0.02, 0);
    anchor.add(rib);
    return anchor;
  }
  root.userData.tailL = makeTail("L");
  root.userData.tailR = makeTail("R");

  // Ahoge (cute antenna hair)
  const ahoge = new THREE.Mesh(new THREE.CapsuleGeometry(0.02, 0.14, 4, 6), hair);
  ahoge.position.set(0.02, 0.28, 0);
  ahoge.rotation.z = -0.4;
  head.add(ahoge);
  root.userData.ahoge = ahoge;

  root.userData.head = head;

  // Slim arms
  function makeArm(side) {
    const s = side === "L" ? -1 : 1;
    const shoulder = new THREE.Group();
    shoulder.position.set(s * 0.18, 0.34, 0);
    torso.add(shoulder);
    const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.035, 0.18, 4, 8), skin);
    upper.position.y = -0.12;
    shoulder.add(upper);
    const elbow = new THREE.Group();
    elbow.position.y = -0.24;
    shoulder.add(elbow);
    const lower = new THREE.Mesh(new THREE.CapsuleGeometry(0.03, 0.16, 4, 8), skin);
    lower.position.y = -0.1;
    elbow.add(lower);
    const hand = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), skin);
    hand.position.y = -0.2;
    elbow.add(hand);
    // sleeve puff
    const sleeve = new THREE.Mesh(new THREE.SphereGeometry(0.055, 10, 8), dress);
    sleeve.position.y = -0.02;
    sleeve.scale.set(1.1, 0.7, 1.1);
    shoulder.add(sleeve);
    return { shoulder, elbow };
  }
  root.userData.armL = makeArm("L");
  root.userData.armR = makeArm("R");

  // Legs + cute boots
  function makeLeg(side) {
    const s = side === "L" ? -1 : 1;
    const hip = new THREE.Group();
    hip.position.set(s * 0.08, -0.08, 0);
    hips.add(hip);
    const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.04, 0.22, 4, 8), skin);
    upper.position.y = -0.14;
    hip.add(upper);
    const knee = new THREE.Group();
    knee.position.y = -0.28;
    hip.add(knee);
    const lower = new THREE.Mesh(new THREE.CapsuleGeometry(0.035, 0.22, 4, 8), skin);
    lower.position.y = -0.12;
    knee.add(lower);
    const boot = new THREE.Mesh(new THREE.CapsuleGeometry(0.042, 0.12, 4, 8), bootMat);
    boot.position.y = -0.28;
    knee.add(boot);
    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.035, 0.12), bootMat);
    foot.position.set(0, -0.36, 0.025);
    knee.add(foot);
    return { hip, knee };
  }
  root.userData.legL = makeLeg("L");
  root.userData.legR = makeLeg("R");
  root.userData.torso = torso;
  root.userData.hips = hips;

  // Shadow
  const shadow = new THREE.Mesh(
    new THREE.CircleGeometry(0.32, 24),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.22, depthWrite: false })
  );
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.01;
  root.add(shadow);


  // ── Outfit accessory layers (toggled by applyOutfit) ─────────────
  const layerSailor = new THREE.Group();
  layerSailor.name = "layer-sailor";
  torso.add(layerSailor);
  // re-parent collar + bow into sailor layer if they exist as direct children — clone visuals
  const sailorCollar = new THREE.Mesh(new THREE.TorusGeometry(0.13, 0.02, 8, 20), dressTrim);
  sailorCollar.rotation.x = Math.PI / 2.4;
  sailorCollar.position.set(0, 0.38, 0.02);
  layerSailor.add(sailorCollar);
  const sailorBow = new THREE.Mesh(new THREE.SphereGeometry(0.05, 10, 8), accent);
  sailorBow.scale.set(1.6, 0.7, 0.5);
  sailorBow.position.set(0, 0.28, 0.13);
  layerSailor.add(sailorBow);

  const layerLab = new THREE.Group();
  layerLab.name = "layer-lab";
  layerLab.visible = false;
  torso.add(layerLab);
  const coat = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.55, 0.28), makeMat(0xf4f0ea, { roughness: 0.7 }));
  coat.position.set(0, 0.18, 0);
  layerLab.add(coat);
  const coatTrim = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.5, 0.02), dressTrim);
  coatTrim.position.set(0, 0.18, 0.145);
  layerLab.add(coatTrim);
  const badge = new THREE.Mesh(new THREE.CircleGeometry(0.04, 12), accent);
  badge.position.set(0.12, 0.28, 0.15);
  layerLab.add(badge);

  const layerHoodie = new THREE.Group();
  layerHoodie.name = "layer-hoodie";
  layerHoodie.visible = false;
  torso.add(layerHoodie);
  const hoodBody = new THREE.Mesh(new THREE.CapsuleGeometry(0.16, 0.2, 6, 12), dress);
  hoodBody.position.y = 0.22;
  hoodBody.scale.set(1.2, 1, 1.05);
  layerHoodie.add(hoodBody);
  const hood = new THREE.Mesh(new THREE.SphereGeometry(0.14, 12, 10), dress);
  hood.position.set(0, 0.42, -0.06);
  hood.scale.set(1.1, 0.7, 1.0);
  layerHoodie.add(hood);
  const pouch = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.1, 0.06), dressTrim);
  pouch.position.set(0, 0.12, 0.14);
  layerHoodie.add(pouch);

  const layerMage = new THREE.Group();
  layerMage.name = "layer-mage";
  layerMage.visible = false;
  torso.add(layerMage);
  // wing-ish fins
  for (const s of [-1, 1]) {
    const wing = new THREE.Mesh(
      new THREE.ConeGeometry(0.12, 0.35, 6),
      makeMat(0xffd6ef, { roughness: 0.4, metalness: 0.2, emissive: 0xffb7d5, emissiveIntensity: 0.15 })
    );
    wing.position.set(s * 0.22, 0.25, -0.1);
    wing.rotation.z = s * 0.9;
    wing.rotation.x = 0.4;
    layerMage.add(wing);
  }
  // star wand (right hand-ish parented to torso for simplicity)
  const wand = new THREE.Group();
  wand.position.set(0.28, 0.05, 0.1);
  const stick = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.35, 6), makeMat(0xffe08a, { metalness: 0.4 }));
  stick.position.y = -0.1;
  wand.add(stick);
  const star = new THREE.Mesh(new THREE.OctahedronGeometry(0.07, 0), accent);
  star.position.y = 0.12;
  wand.add(star);
  layerMage.add(wand);
  root.userData.mageWand = wand;

  const layerCyber = new THREE.Group();
  layerCyber.name = "layer-cyber";
  layerCyber.visible = false;
  torso.add(layerCyber);
  const visor = new THREE.Mesh(
    new THREE.BoxGeometry(0.22, 0.05, 0.06),
    makeMat(0x3dffe8, { emissive: 0x3dffe8, emissiveIntensity: 0.5, metalness: 0.7, roughness: 0.25 })
  );
  // attach visor to head later
  const visorHold = visor;
  const chestPlate = new THREE.Mesh(
    new THREE.BoxGeometry(0.3, 0.2, 0.16),
    makeMat(0x121820, { metalness: 0.6, roughness: 0.35 })
  );
  chestPlate.position.set(0, 0.22, 0.06);
  layerCyber.add(chestPlate);
  const led = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.02, 0.02), accent);
  led.position.set(0, 0.28, 0.15);
  layerCyber.add(led);
  // shoulder pads
  for (const s of [-1, 1]) {
    const pad = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.08, 0.12), makeMat(0x1a2430, { metalness: 0.5 }));
    pad.position.set(s * 0.2, 0.36, 0);
    layerCyber.add(pad);
  }

  const layerCasual = new THREE.Group();
  layerCasual.name = "layer-casual";
  layerCasual.visible = false;
  hips.add(layerCasual);
  // shorts instead of big skirt visual (hides via scale on skirt when casual)
  const shorts = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.16, 12), dress);
  shorts.position.y = -0.02;
  layerCasual.add(shorts);

  root.userData.outfitLayers = {
    sailor: layerSailor,
    lab: layerLab,
    hoodie: layerHoodie,
    mage: layerMage,
    cyber: layerCyber,
    casual: layerCasual,
  };

  // cyber visor on head
  visorHold.position.set(0, 0.04, 0.18);
  visorHold.visible = false;
  head.add(visorHold);
  root.userData.cyberVisor = visorHold;
  // tie visor visibility to cyber layer via userData hook in applyOutfit — patch below

  // floating hearts (curiosity particles)
  const hearts = [];
  const hMat = new THREE.MeshStandardMaterial({
    color: 0xff8fb8,
    emissive: 0xff6b9d,
    emissiveIntensity: 0.4,
    transparent: true,
    opacity: 0,
    roughness: 0.4,
  });
  for (let i = 0; i < 3; i++) {
    const h = new THREE.Mesh(new THREE.SphereGeometry(0.04, 8, 8), hMat.clone());
    h.scale.set(1.1, 0.9, 0.7);
    h.visible = false;
    head.add(h);
    hearts.push(h);
  }
  root.userData.hearts = hearts;

  root.userData.phase = 0;
  root.userData.yaw = 0;
  root.userData.speed = 0;
  root.userData.target = new THREE.Vector3(0, 0, 0);
  root.userData.waypointT = 0;

  let initialOutfit = "sailor";
  try {
    initialOutfit = localStorage.getItem("astra_vessel_outfit") || "sailor";
  } catch (_) {}
  applyOutfit(root, initialOutfit);

  return root;
}

function createRoom(scene) {
  const floorMat = new THREE.MeshStandardMaterial({
    color: 0x12161e,
    roughness: 0.9,
    metalness: 0.05,
  });
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(ROOM, ROOM), floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  // soft grid
  const grid = new THREE.GridHelper(ROOM, 20, 0x3a4558, 0x1e2530);
  grid.position.y = 0.01;
  scene.add(grid);

  const wallMat = new THREE.MeshStandardMaterial({
    color: 0x0c1018,
    roughness: 0.85,
    metalness: 0.1,
    side: THREE.BackSide,
  });
  const shell = new THREE.Mesh(new THREE.BoxGeometry(ROOM, 4.5, ROOM), wallMat);
  shell.position.y = 2.25;
  scene.add(shell);

  // pedestals / props for a lived-in chamber
  const pillarMat = new THREE.MeshStandardMaterial({ color: 0x1a2230, roughness: 0.6, metalness: 0.25 });
  for (const [x, z] of [
    [-3.5, -3.5],
    [3.5, -3.5],
    [-3.5, 3.5],
    [3.5, 3.5],
  ]) {
    const p = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 1.4, 12), pillarMat);
    p.position.set(x, 0.7, z);
    p.castShadow = true;
    scene.add(p);
  }

  // center dais
  const dais = new THREE.Mesh(
    new THREE.CylinderGeometry(1.2, 1.4, 0.12, 32),
    new THREE.MeshStandardMaterial({ color: 0x182030, roughness: 0.5, metalness: 0.3 })
  );
  dais.position.y = 0.06;
  scene.add(dais);

  // ambient crystals that react to mood (refs stored)
  const crystals = [];
  const cGeo = new THREE.OctahedronGeometry(0.18, 0);
  for (let i = 0; i < 5; i++) {
    const m = new THREE.MeshStandardMaterial({
      color: 0x9eb0c8,
      emissive: 0x9eb0c8,
      emissiveIntensity: 0.35,
      roughness: 0.25,
      metalness: 0.6,
      transparent: true,
      opacity: 0.85,
    });
    const c = new THREE.Mesh(cGeo, m);
    const ang = (i / 5) * Math.PI * 2;
    c.position.set(Math.cos(ang) * 2.4, 0.35, Math.sin(ang) * 2.4);
    c.userData.baseY = 0.35;
    c.userData.phase = i;
    scene.add(c);
    crystals.push(c);
  }
  return { crystals };
}

function pickWaypoint(from) {
  // wander: random point on floor, prefer not too close
  for (let i = 0; i < 8; i++) {
    const x = (Math.random() * 2 - 1) * HALF;
    const z = (Math.random() * 2 - 1) * HALF;
    if (from.distanceTo(tmp.v.set(x, 0, z)) > 1.5) {
      return new THREE.Vector3(x, 0, z);
    }
  }
  return new THREE.Vector3(
    (Math.random() * 2 - 1) * HALF * 0.6,
    0,
    (Math.random() * 2 - 1) * HALF * 0.6
  );
}

function applyWalkPose(figure, phase, speed, dt) {
  const swing = Math.sin(phase) * Math.min(1, speed * 2.2);
  const swingOpp = Math.sin(phase + Math.PI) * Math.min(1, speed * 2.2);
  const { legL, legR, armL, armR, torso, head } = figure.userData;

  legL.hip.rotation.x = swing * 0.55;
  legR.hip.rotation.x = swingOpp * 0.55;
  legL.knee.rotation.x = Math.max(0, -swing) * 0.7;
  legR.knee.rotation.x = Math.max(0, -swingOpp) * 0.7;

  armL.shoulder.rotation.x = swingOpp * 0.4;
  armR.shoulder.rotation.x = swing * 0.4;
  armL.elbow.rotation.x = -0.25 - Math.max(0, swingOpp) * 0.3;
  armR.elbow.rotation.x = -0.25 - Math.max(0, swing) * 0.3;

  // subtle bob + torso sway
  figure.userData.hips.position.y = 0.95 + Math.abs(Math.sin(phase * 2)) * 0.03 * Math.min(1, speed * 3);
  torso.rotation.y = swing * 0.06;
  torso.rotation.z = swing * 0.04;

  // mood posture
  const v = moodState.valence;
  head.rotation.x = THREE.MathUtils.lerp(head.rotation.x, v < -0.3 ? 0.12 : v > 0.3 ? -0.08 : 0, 1 - Math.exp(-4 * dt));
  torso.rotation.x = THREE.MathUtils.lerp(torso.rotation.x, v < -0.4 ? 0.08 : 0, 1 - Math.exp(-3 * dt));

  // thinking: hand to chin-ish
  if (moodState.cog === "thinking") {
    armR.shoulder.rotation.x = -1.1;
    armR.elbow.rotation.x = -1.4;
    head.rotation.y = Math.sin(performance.now() * 0.002) * 0.15;
  } else if (moodState.cog === "dreaming") {
    armL.shoulder.rotation.z = 0.35;
    armR.shoulder.rotation.z = -0.35;
    head.rotation.x = 0.05;
  } else {
    head.rotation.y = THREE.MathUtils.lerp(head.rotation.y, 0, 1 - Math.exp(-3 * dt));
  }

  // twin-tail physics-lite
  if (figure.userData.tailL && figure.userData.tailR) {
    const sway = Math.sin(phase * 0.9) * 0.12 * Math.min(1, speed * 2 + 0.3);
    figure.userData.tailL.rotation.z = 0.15 + sway;
    figure.userData.tailR.rotation.z = -0.15 - sway;
    figure.userData.tailL.rotation.x = Math.sin(phase) * 0.08 * speed;
    figure.userData.tailR.rotation.x = Math.sin(phase + Math.PI) * 0.08 * speed;
  }
  if (figure.userData.ahoge) {
    figure.userData.ahoge.rotation.z = -0.4 + Math.sin(performance.now() * 0.004) * 0.15;
  }
  if (figure.userData.skirt) {
    figure.userData.skirt.rotation.z = swing * 0.04;
    figure.userData.skirt.scale.x = 1 + Math.abs(swing) * 0.03;
  }
  // curiosity hearts
  const hearts = figure.userData.hearts || [];
  const showH = moodState.curiosity > 0.55 || moodState.valence > 0.4;
  hearts.forEach((h, i) => {
    h.visible = showH;
    if (!showH) return;
    const t = performance.now() * 0.001 + i * 1.7;
    h.position.set(Math.sin(t + i) * 0.15, 0.25 + (t * 0.15 + i * 0.1) % 0.35, 0.2);
    h.material.opacity = 0.35 + 0.35 * Math.sin(t * 2);
  });
}

export function mountVessel(canvas, hud) {
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: false,
    powerPreference: "high-performance",
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x080a0e, 1);
  renderer.shadowMap.enabled = true;

  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(0x080a0e, 8, 22);

  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 80);
  camera.position.set(4.5, 3.2, 6.5);

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.06;
  controls.target.set(0, 1.0, 0);
  controls.maxPolarAngle = Math.PI * 0.48;
  controls.minDistance = 2.5;
  controls.maxDistance = 14;

  const hemi = new THREE.HemisphereLight(0xffd6e8, 0x1a1528, 0.9);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xe8eef6, 1.1);
  key.position.set(4, 8, 3);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  scene.add(key);
  const rim = new THREE.DirectionalLight(0xff9ec4, 0.4);
  rim.position.set(-3, 2, -4);
  scene.add(rim);
  const fill = new THREE.PointLight(0x9eb0c8, 0.5, 16);
  fill.position.set(0, 2.5, 0);
  scene.add(fill);

  const { crystals } = createRoom(scene);
  const astra = createAstraFigure();
  astra.position.set(0, 0, 1.5);
  astra.userData.target.copy(astra.position);
  scene.add(astra);

  // cast shadows on body meshes
  astra.traverse((o) => {
    if (o.isMesh) {
      o.castShadow = true;
      o.receiveShadow = true;
    }
  });

  let followCam = true;
  let last = performance.now();
  let disposed = false;
  let wanderTimer = 0;

  function resize() {
    const w = canvas.clientWidth || canvas.parentElement?.clientWidth || 640;
    const h = canvas.clientHeight || canvas.parentElement?.clientHeight || 400;
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(1, h);
    camera.updateProjectionMatrix();
  }
  resize();
  window.addEventListener("resize", resize);

  // click floor to walk
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  const floorPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);

  function onPointerDown(e) {
    if (e.button !== 0) return;
    // only set waypoint on double-click so orbit drag still works
  }
  function onDblClick(e) {
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hit = new THREE.Vector3();
    if (raycaster.ray.intersectPlane(floorPlane, hit)) {
      hit.x = THREE.MathUtils.clamp(hit.x, -HALF, HALF);
      hit.z = THREE.MathUtils.clamp(hit.z, -HALF, HALF);
      hit.y = 0;
      astra.userData.target.copy(hit);
      wanderTimer = 6 + Math.random() * 4;
    }
  }
  canvas.addEventListener("dblclick", onDblClick);

  async function pollMood() {
    try {
      const r = await fetch("/state");
      const d = await r.json();
      const m = d.mood || {};
      if (typeof m.valence === "number") {
        moodState.valence = m.valence;
        moodState.arousal = m.arousal || 0;
        moodState.curiosity = m.curiosity || 0;
        moodState.tone = toneFromValence(m.valence);
      }
      // listen parent messages for cognitive state
    } catch (_) {
      /* offline ok */
    }
  }
  pollMood();
  const moodIv = setInterval(pollMood, 4000);

  window.addEventListener("message", (ev) => {
    if (!ev.data || ev.data.type !== "astra-mood") return;
    const m = ev.data.mood || {};
    if (typeof m.valence === "number") {
      moodState.valence = m.valence;
      moodState.arousal = m.arousal || 0;
      moodState.curiosity = m.curiosity || 0;
      moodState.tone = toneFromValence(m.valence);
    }
    if ("cog" in ev.data) moodState.cog = ev.data.cog;
  });

  function updateHud() {
    if (!hud) return;
    const energy =
      moodState.arousal > 0.35 ? "energised" : moodState.arousal > 0.1 ? "restless" : "settled";
    hud.textContent = `${moodState.tone} · ${energy}${moodState.curiosity > 0.55 ? " · curious" : ""}${
      moodState.cog ? " · " + moodState.cog : ""
    }`;
  }

  function tick(now) {
    if (disposed) return;
    const rawDt = (now - last) / 1000;
    last = now;
    const dt = Math.min(rawDt, 0.1);

    // mood materials
    const col = moodColor(moodState.tone);
    astra.userData.accent.color.setHex(col);
    astra.userData.accent.emissive.setHex(col);
    astra.userData.accent.emissiveIntensity =
      0.15 + Math.max(0, moodState.valence) * 0.25 + (moodState.cog === "dreaming" ? 0.35 : 0);
    fill.color.setHex(col);
    fill.intensity = 0.35 + moodState.curiosity * 0.5;

    crystals.forEach((c, i) => {
      c.material.emissive.setHex(col);
      c.material.color.setHex(col);
      c.position.y = c.userData.baseY + Math.sin(now * 0.0015 + c.userData.phase) * 0.08;
      c.rotation.y += dt * (0.4 + moodState.arousal);
    });

    // wander AI
    wanderTimer -= dt;
    const to = tmp.v.copy(astra.userData.target).sub(astra.position);
    to.y = 0;
    const dist = to.length();
    const baseSpeed = 0.55 + moodState.arousal * 0.9 + Math.max(0, moodState.curiosity - 0.3) * 0.4;
    const walkSpeed = moodState.cog === "dreaming" ? baseSpeed * 0.35 : baseSpeed;

    if (dist > 0.12) {
      to.normalize();
      // face movement direction: character forward is local +Z; yaw around Y
      const desiredYaw = Math.atan2(to.x, to.z);
      let dy = desiredYaw - astra.userData.yaw;
      while (dy > Math.PI) dy -= Math.PI * 2;
      while (dy < -Math.PI) dy += Math.PI * 2;
      astra.userData.yaw += dy * Math.min(1, 6 * dt);
      astra.rotation.y = astra.userData.yaw;

      const step = walkSpeed * dt;
      if (step >= dist) {
        astra.position.x = astra.userData.target.x;
        astra.position.z = astra.userData.target.z;
        astra.userData.speed = 0;
      } else {
        astra.position.x += to.x * step;
        astra.position.z += to.z * step;
        astra.userData.speed = walkSpeed;
      }
      astra.userData.phase += dt * (5.5 + walkSpeed * 4);
    } else {
      astra.userData.speed = THREE.MathUtils.lerp(astra.userData.speed, 0, 1 - Math.exp(-6 * dt));
      astra.userData.phase += dt * 1.2;
      if (wanderTimer <= 0 && moodState.cog !== "thinking") {
        astra.userData.target.copy(pickWaypoint(astra.position));
        wanderTimer = 3 + Math.random() * 5;
      }
    }

    applyWalkPose(astra, astra.userData.phase, astra.userData.speed, dt);

    // breathing idle on glow
    const breathe = 0.5 + 0.5 * Math.sin(now * 0.0025);
    astra.userData.glow.scale.setScalar(0.9 + breathe * 0.15);

    if (followCam) {
      const behind = tmp.v2.set(
        Math.sin(astra.userData.yaw) * 4.2,
        2.6,
        Math.cos(astra.userData.yaw) * 4.2
      );
      const desired = tmp.v.copy(astra.position).add(behind);
      camera.position.lerp(desired, 1 - Math.exp(-1.8 * dt));
      controls.target.lerp(
        tmp.v2.set(astra.position.x, 1.1, astra.position.z),
        1 - Math.exp(-2.2 * dt)
      );
    }
    controls.update();
    updateHud();
    renderer.render(scene, camera);
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);

  return {
    setFollow(v) {
      followCam = !!v;
    },
    setCognitive(state) {
      moodState.cog = state || null;
    },
    setOutfit(id) {
      return applyOutfit(astra, id);
    },
    getOutfit() {
      return astra.userData.outfitId || "sailor";
    },
    listOutfits,
    goTo(x, z) {
      astra.userData.target.set(
        THREE.MathUtils.clamp(x, -HALF, HALF),
        0,
        THREE.MathUtils.clamp(z, -HALF, HALF)
      );
    },
    dispose() {
      disposed = true;
      clearInterval(moodIv);
      window.removeEventListener("resize", resize);
      canvas.removeEventListener("dblclick", onDblClick);
      controls.dispose();
      renderer.dispose();
    },
  };
}

// Auto-boot when canvas present
const canvas = document.getElementById("vessel-canvas");
const hud = document.getElementById("vessel-hud");
if (canvas) {
  const api = mountVessel(canvas, hud);
  window.__astraVessel = api;
  document.getElementById("vessel-follow")?.addEventListener("click", () => {
    const btn = document.getElementById("vessel-follow");
    const on = btn.dataset.on !== "1";
    btn.dataset.on = on ? "1" : "0";
    btn.textContent = on ? "Follow: on" : "Follow: off";
    api.setFollow(on);
  });
  document.getElementById("vessel-wander")?.addEventListener("click", () => {
    api.goTo((Math.random() * 2 - 1) * HALF, (Math.random() * 2 - 1) * HALF);
  });

  // Outfit picker
  const strip = document.getElementById("outfit-strip");
  if (strip) {
    const current = api.getOutfit();
    for (const { id, label } of api.listOutfits()) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn outfit-btn";
      b.dataset.outfit = id;
      b.textContent = label;
      if (id === current) b.dataset.on = "1";
      b.addEventListener("click", () => {
        api.setOutfit(id);
        strip.querySelectorAll(".outfit-btn").forEach((el) => {
          el.dataset.on = el.dataset.outfit === id ? "1" : "0";
        });
        const name = document.getElementById("outfit-name");
        if (name) name.textContent = label;
      });
      strip.appendChild(b);
    }
    const name = document.getElementById("outfit-name");
    if (name) {
      const cur = OUTFITS[current];
      name.textContent = cur ? cur.label : current;
    }
  }
}
