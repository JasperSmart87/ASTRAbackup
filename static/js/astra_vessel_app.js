/**
 * astra_vessel_app.js — Procedural-mesh anime Vessel
 * Techniques: LatheGeometry silhouettes, TubeGeometry hair, toon materials,
 * hierarchical bones, mood-reactive face/FX. three.min.js global (no modules).
 */
(function () {
  "use strict";

  function showFatal(msg) {
    var el = document.getElementById("vessel-error");
    if (el) { el.style.display = "block"; el.textContent = msg; }
    var hud = document.getElementById("vessel-hud");
    if (hud) hud.textContent = "load failed";
    console.error("[Vessel]", msg);
  }

  if (typeof THREE === "undefined") {
    showFatal("THREE.js failed to load (static/js/three.min.js missing).");
    return;
  }

  var ROOM = 10;
  var HALF = ROOM / 2 - 0.55;

  var moodState = { valence: 0.25, arousal: 0.35, curiosity: 0.4, tone: "warm", cog: "idle", action: null, _pal: null, _prof: null };
  var tmp = { v: new THREE.Vector3(), v2: new THREE.Vector3() };

  // ---------- materials ----------
  function toon(color, o) {
    o = o || {};
    var base = {
      color: color,
      transparent: !!o.transparent,
      opacity: o.opacity != null ? o.opacity : 1,
      side: o.side != null ? o.side : THREE.FrontSide,
    };
    // MeshToonMaterial = cel look when present; else standard with low roughness
    if (THREE.MeshToonMaterial) {
      var m = new THREE.MeshToonMaterial(base);
      if (o.emissive != null) {
        m.emissive = new THREE.Color(o.emissive);
        m.emissiveIntensity = o.emissiveIntensity != null ? o.emissiveIntensity : 0.2;
      }
      return m;
    }
    return new THREE.MeshStandardMaterial({
      color: color,
      roughness: o.roughness != null ? o.roughness : 0.55,
      metalness: o.metalness != null ? o.metalness : 0.05,
      emissive: o.emissive != null ? o.emissive : 0x000000,
      emissiveIntensity: o.emissiveIntensity != null ? o.emissiveIntensity : 0,
      transparent: !!o.transparent,
      opacity: o.opacity != null ? o.opacity : 1,
      side: base.side,
    });
  }

  function std(color, o) {
    o = o || {};
    return new THREE.MeshStandardMaterial({
      color: color,
      roughness: o.roughness != null ? o.roughness : 0.4,
      metalness: o.metalness != null ? o.metalness : 0.08,
      emissive: o.emissive != null ? o.emissive : 0x000000,
      emissiveIntensity: o.emissiveIntensity != null ? o.emissiveIntensity : 0,
      transparent: !!o.transparent,
      opacity: o.opacity != null ? o.opacity : 1,
      side: o.side != null ? o.side : THREE.FrontSide,
    });
  }

  // ---------- procedural primitives ----------
  /** Lathe a 2D profile [ [x,y], ... ] around Y (x = radius). */
  function lathe(profile, segments) {
    var pts = profile.map(function (p) {
      return new THREE.Vector2(p[0], p[1]);
    });
    return new THREE.LatheGeometry(pts, segments || 24);
  }

  /** Smooth tube along points (hair strand, sash). */
  function tube(points, radius, tubular, radial) {
    var vecs = points.map(function (p) {
      return new THREE.Vector3(p[0], p[1], p[2]);
    });
    var curve = new THREE.CatmullRomCurve3(vecs);
    return new THREE.TubeGeometry(curve, tubular || 12, radius || 0.02, radial || 6, false);
  }

  function cap(r, len, segs) {
    if (THREE.CapsuleGeometry) return new THREE.CapsuleGeometry(r, len, segs || 6, segs || 10);
    return new THREE.CylinderGeometry(r, r, len + r * 2, segs || 10);
  }

  // ---------- outfits ----------
  var OUTFITS = {
    companion: {
      label: "Companion",
      skin: 0xffe8dc, hair: 0xd8dce8, hairHi: 0xf0f2fa, iris: 0x6a8fd8,
      primary: 0xc8b4dc, trim: 0xf0e8f8, accent: 0xb8a0d0, secondary: 0xe8dcf0, boots: 0xd8c8e0,
      style: "companion",
    },
    sailor: {
      label: "Sailor",
      skin: 0xffe8dc, hair: 0xd8dce8, hairHi: 0xf0f2fa, iris: 0x6a8fd8,
      primary: 0x2c3560, trim: 0xffffff, accent: 0xff6b9d, secondary: 0xffffff, boots: 0x2a2438,
      style: "sailor",
    },
    school: {
      label: "School",
      skin: 0xffe8dc, hair: 0xd8dce8, hairHi: 0xf0f2fa, iris: 0x6a8fd8,
      primary: 0x343d5c, trim: 0xe8b4c8, accent: 0xff8fab, secondary: 0xffffff, boots: 0x2a2438,
      style: "blazer",
    },
    hoodie: {
      label: "Hoodie",
      skin: 0xffe8dc, hair: 0xd8dce8, hairHi: 0xf0f2fa, iris: 0x6a8fd8,
      primary: 0x5b4b7a, trim: 0xffb7d5, accent: 0xff9ec8, secondary: 0x3a3050, boots: 0x2a2438,
      style: "hoodie",
    },
    dress: {
      label: "Party dress",
      skin: 0xffe8dc, hair: 0xf2d28a, hairHi: 0xfff0c8, iris: 0x3db4ff,
      primary: 0x6b3fa0, trim: 0xffd36b, accent: 0xff8fd6, secondary: 0xf5e6ff, boots: 0xffffff,
      style: "dress",
    },
    summer: {
      label: "Summer",
      skin: 0xffe8d8, hair: 0xf5d78e, hairHi: 0xfff6d0, iris: 0x2eb0ff,
      primary: 0x3b6ea5, trim: 0xffffff, accent: 0xffd36b, secondary: 0x5a8fc4, boots: 0xf5d0c5,
      style: "summer",
    },
    gothic: {
      label: "Gothic",
      skin: 0xffe4d6, hair: 0x2a2438, hairHi: 0x6a6088, iris: 0xc9a0ff,
      primary: 0x1a1224, trim: 0xc9a0ff, accent: 0xff6b9d, secondary: 0x2a1838, boots: 0x0e0a14,
      style: "dress",
    },
    cyber: {
      label: "Cyber",
      skin: 0xffe8dc, hair: 0xb8c0e8, hairHi: 0xe8ecff, iris: 0x5eead4,
      primary: 0x12151f, trim: 0x5eead4, accent: 0x7c5cff, secondary: 0x1a2030, boots: 0x0e1018,
      style: "cyber",
    },
    mage: {
      label: "Magical",
      skin: 0xffe8dc, hair: 0xe8d0f0, hairHi: 0xf8e8ff, iris: 0xff8fd6,
      primary: 0x6b3fa0, trim: 0xffd36b, accent: 0xff8fd6, secondary: 0xffffff, boots: 0xffffff,
      style: "mage",
    },
    casual: {
      label: "Casual",
      skin: 0xffe8dc, hair: 0xd8dce8, hairHi: 0xf0f2fa, iris: 0x6a8fd8,
      primary: 0xff8fab, trim: 0xffffff, accent: 0xffd36b, secondary: 0xffc2d4, boots: 0xf5d0c5,
      style: "casual",
    },
    midnight: {
      label: "Midnight",
      skin: 0xffe4d6, hair: 0x1a1a40, hairHi: 0x6a6a9a, iris: 0xc4b5fd,
      primary: 0x1a1a40, trim: 0x9b7ed9, accent: 0xc4b5fd, secondary: 0x2a2050, boots: 0x12122a,
      style: "dress",
    },
  };

  function toneFromValence(v) {
    if (window.AstraMood) return window.AstraMood.toneFromValence(v);
    if (v > 0.45) return "buoyant";
    if (v > 0.15) return "warm";
    if (v > -0.15) return "even";
    if (v > -0.45) return "subdued";
    return "raw";
  }

  function moodPalette(tone) {
    // fallback if astra_mood.js not loaded
    var m = {
      buoyant: { rim: 0x7ddea8, blush: 0xff8fab, glow: 0xa8f0c8 },
      warm: { rim: 0xffc48a, blush: 0xff9a7a, glow: 0xffd4a8 },
      even: { rim: 0xffb7d5, blush: 0xff9ec8, glow: 0xe8b4d4 },
      subdued: { rim: 0xa8b4d8, blush: 0xc4a0b8, glow: 0x8a9ab8 },
      raw: { rim: 0xff7a9a, blush: 0xff5a7a, glow: 0xff90a8 },
    };
    return m[tone] || m.even;
  }

  function fullPalette(mood) {
    if (window.AstraMood) return window.AstraMood.paletteFromMood(mood, mood.cog || mood.cognitive_state);
    var tone = mood.tone || toneFromValence(mood.valence || 0);
    var p = moodPalette(tone);
    return {
      tone: tone, rim: p.rim, blush: p.blush, glow: p.glow,
      smile: Math.max(-1, Math.min(1, (mood.valence || 0) * 1.2)),
      browRaise: (mood.curiosity || 0) * 0.5,
      eyeOpen: 0.8, eyeGlow: 0.3, posture: (mood.valence || 0) * 0.4,
      breathRate: 0.4 + Math.max(0, mood.arousal || 0) * 0.5,
      floatAmp: 0.02, energy: "settled", cognitive: mood.cog || "idle",
    };
  }

  function actionProfile(mood) {
    if (window.AstraMood) return window.AstraMood.profileFromMood(mood, mood.cog || mood.cognitive_state);
    return {
      action: "walk", label: "steady walk", moveSpeed: 0.9, stepBob: 0.018,
      stride: 0.34, knee: 0.45, armSwing: 0.35, lean: 0.04, headPitch: 0,
      wanderInterval: [5, 9], gestureChance: 0.06,
    };
  }

  function applyOutfit(fig, id) {
    var o = OUTFITS[id] || OUTFITS.sailor;
    var m = fig.userData.mats;
    if (!m) return o;
    function set(mm, hex, em) {
      if (!mm) return;
      mm.color.setHex(hex);
      if (em != null && mm.emissive) {
        mm.emissive.setHex(em);
        mm.emissiveIntensity = 0.2;
      }
    }
    set(m.skin, o.skin);
    set(m.skinSoft, o.skin);
    set(m.hair, o.hair);
    set(m.hairHi, o.hairHi, o.hairHi);
    set(m.iris, o.iris, o.iris);
    set(m.primary, o.primary);
    set(m.trim, o.trim);
    set(m.accent, o.accent, o.accent);
    set(m.secondary, o.secondary);
    set(m.boots, o.boots);
    // recolor hair strand materials
    if (fig.userData.hairStrands) {
      fig.userData.hairStrands.forEach(function (mesh) {
        if (mesh.material) mesh.material.color.setHex(o.hair);
      });
    }
    var L = fig.userData.layers;
    if (L) {
      L.sailor.visible = o.style === "sailor";
      L.blazer.visible = o.style === "blazer";
      L.hoodie.visible = o.style === "hoodie";
      L.dressTop.visible = o.style === "dress" || o.style === "mage" || o.style === "companion";
      L.summer.visible = o.style === "summer";
      L.casual.visible = o.style === "casual";
      L.cyber.visible = o.style === "cyber";
      L.mage.visible = o.style === "mage";
      if (L.companion) L.companion.visible = o.style === "companion";
      L.skirt.visible = o.style !== "summer" && o.style !== "casual" && o.style !== "companion";
      L.skirtShort.visible = o.style === "summer" || o.style === "casual";
      L.bodice.visible = o.style !== "companion";
      if (L.longHair) L.longHair.visible = true;
    }
    if (fig.userData.tailL && fig.userData.tailR) {
      var showTails = o.style === "sailor" || o.style === "mage";
      fig.userData.tailL.visible = showTails;
      fig.userData.tailR.visible = showTails;
    }
    fig.userData.outfitId = id;
    try { localStorage.setItem("astra_vessel_outfit", id); } catch (e) {}
    return o;
  }

  /**
   * Procedural anime figure — lathe body, tube hair, toon mats.
   */
  function createAstraFigure() {
    var root = new THREE.Group();

    var mSkin = toon(0xffe8dc);
    var mSoft = toon(0xffdcd0);
    var mHair = toon(0xd8dce8, { emissive: 0x6070a0, emissiveIntensity: 0.08 });
    var mHairHi = std(0xf0f2fa, { roughness: 0.22, metalness: 0.12, emissive: 0xc8d0f0, emissiveIntensity: 0.18 });
    var mIris = std(0x6a8fd8, { roughness: 0.12, metalness: 0.35, emissive: 0x4060b8, emissiveIntensity: 0.55 });
    var mWhite = toon(0xffffff);
    var mPupil = toon(0x1a1028);
    var mMouth = toon(0xe07088);
    var mBlush = std(0xff9ab0, { transparent: true, opacity: 0.48, emissive: 0xff7a98, emissiveIntensity: 0.22, roughness: 1 });
    var mPri = toon(0xc8b4dc);
    var mTrim = toon(0xf0e8f8);
    var mAcc = std(0xb8a0d0, { emissive: 0xb8a0d0, emissiveIntensity: 0.22 });
    var mSec = toon(0xe8dcf0);
    var mBoot = toon(0xd8c8e0);
    var mSock = toon(0xfff8f4);

    // ----- skeleton -----
    var hips = new THREE.Group();
    hips.position.y = 0.92;
    root.add(hips);

    var torso = new THREE.Group();
    hips.add(torso);

    var chest = new THREE.Group();
    chest.position.y = 0.28;
    torso.add(chest);

    // ===== BODY via Lathe (smooth anime silhouette) =====
    // profile: x=radius, y=height relative to hips
    var bodyGeo = lathe([
      [0.02, -0.02],
      [0.1, 0.0],
      [0.12, 0.08],   // waist
      [0.11, 0.16],
      [0.13, 0.26],   // underbust
      [0.145, 0.34],  // bust
      [0.13, 0.42],
      [0.12, 0.5],    // shoulders
      [0.06, 0.54],
      [0.04, 0.56],
    ], 32);
    var bodyMesh = new THREE.Mesh(bodyGeo, mSkin);
    bodyMesh.position.y = 0;
    torso.add(bodyMesh);

    // bodice lathe (clothing shell slightly larger)
    var bodiceGeo = lathe([
      [0.105, 0.1],
      [0.12, 0.18],
      [0.14, 0.3],
      [0.135, 0.4],
      [0.12, 0.48],
      [0.08, 0.52],
    ], 28);
    var bodice = new THREE.Mesh(bodiceGeo, mPri);
    torso.add(bodice);

    // skirt lathe — flared A-line
    var skirtGeo = lathe([
      [0.12, 0.02],
      [0.14, -0.02],
      [0.18, -0.1],
      [0.24, -0.18],
      [0.28, -0.24],
      [0.3, -0.26],
    ], 36);
    var skirt = new THREE.Mesh(skirtGeo, mPri);
    hips.add(skirt);

    var hem = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.012, 8, 32), mTrim);
    hem.rotation.x = Math.PI / 2;
    hem.position.y = -0.26;
    hips.add(hem);

    var skirtShortGeo = lathe([
      [0.11, 0.02],
      [0.14, -0.04],
      [0.18, -0.1],
      [0.2, -0.12],
    ], 28);
    var skirtShort = new THREE.Mesh(skirtShortGeo, mPri);
    skirtShort.visible = false;
    hips.add(skirtShort);

    // layers
    var layers = { bodice: bodice, skirt: skirt, skirtShort: skirtShort };

    // sailor collar (simple but clean)
    var sailor = new THREE.Group();
    var collar = new THREE.Mesh(lathe([[0.02, 0], [0.16, 0.02], [0.18, 0.06], [0.06, 0.08]], 4), mSec);
    collar.position.set(0, 0.42, 0.02);
    collar.scale.set(1, 0.7, 1.15);
    sailor.add(collar);
    var bow = new THREE.Mesh(new THREE.SphereGeometry(0.035, 12, 10), mAcc);
    bow.scale.set(1.5, 0.65, 0.45);
    bow.position.set(0, 0.36, 0.12);
    sailor.add(bow);
    var wingL = new THREE.Mesh(new THREE.ConeGeometry(0.032, 0.065, 4), mAcc);
    wingL.position.set(-0.045, 0.35, 0.11);
    wingL.rotation.z = 0.9;
    sailor.add(wingL);
    var wingR = wingL.clone();
    wingR.position.x = 0.045;
    wingR.rotation.z = -0.9;
    sailor.add(wingR);
    torso.add(sailor);
    layers.sailor = sailor;

    var blazer = new THREE.Group();
    blazer.visible = false;
    var coat = new THREE.Mesh(lathe([[0.12, 0.08], [0.16, 0.2], [0.17, 0.4], [0.15, 0.52], [0.1, 0.56]], 20), mPri);
    blazer.add(coat);
    torso.add(blazer);
    layers.blazer = blazer;

    var hoodie = new THREE.Group();
    hoodie.visible = false;
    var hb = new THREE.Mesh(lathe([[0.12, 0.1], [0.15, 0.25], [0.16, 0.42], [0.14, 0.52]], 18), mPri);
    hoodie.add(hb);
    var hood = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12, 0, Math.PI * 2, 0, Math.PI * 0.55), mPri);
    hood.position.set(0, 0.58, -0.02);
    hoodie.add(hood);
    torso.add(hoodie);
    layers.hoodie = hoodie;

    var summer = new THREE.Group();
    summer.visible = false;
    var top = new THREE.Mesh(lathe([[0.08, 0.28], [0.13, 0.32], [0.14, 0.4], [0.12, 0.48], [0.06, 0.5]], 16), mPri);
    summer.add(top);
    torso.add(summer);
    layers.summer = summer;

    var casual = new THREE.Group();
    casual.visible = false;
    var tee = new THREE.Mesh(lathe([[0.11, 0.12], [0.14, 0.28], [0.13, 0.45], [0.08, 0.5]], 16), mPri);
    casual.add(tee);
    torso.add(casual);
    layers.casual = casual;

    var dressTop = new THREE.Group();
    dressTop.visible = false;
    var dt = new THREE.Mesh(lathe([[0.11, 0.1], [0.14, 0.28], [0.145, 0.4], [0.12, 0.5]], 18), mPri);
    dressTop.add(dt);
    torso.add(dressTop);
    layers.dressTop = dressTop;

    var cyber = new THREE.Group();
    cyber.visible = false;
    var neon = new THREE.Mesh(
      new THREE.TorusGeometry(0.1, 0.01, 6, 24),
      std(0x5eead4, { emissive: 0x5eead4, emissiveIntensity: 0.85, metalness: 0.5 })
    );
    neon.rotation.x = Math.PI / 2.2;
    neon.position.set(0, 0.38, 0.1);
    cyber.add(neon);
    torso.add(cyber);
    layers.cyber = cyber;

    var mage = new THREE.Group();
    mage.visible = false;
    var gem = new THREE.Mesh(new THREE.OctahedronGeometry(0.035, 0), mAcc);
    gem.position.set(0, 0.38, 0.13);
    mage.add(gem);
    torso.add(mage);
    layers.mage = mage;

    // ===== ARMS =====
    function makeArm(side) {
      var armRoot = new THREE.Group();
      armRoot.position.set(side * 0.15, 0.48, 0);
      armRoot.rotation.z = side * 0.1;
      armRoot.rotation.x = 0.06;

      var upper = new THREE.Mesh(cap(0.034, 0.22, 10), mSkin);
      upper.position.y = -0.13;
      armRoot.add(upper);

      var elbow = new THREE.Group();
      elbow.position.y = -0.26;
      elbow.rotation.x = -0.1;
      var lower = new THREE.Mesh(cap(0.028, 0.2, 10), mSkin);
      lower.position.y = -0.12;
      elbow.add(lower);
      var hand = new THREE.Mesh(new THREE.SphereGeometry(0.032, 10, 8), mSkin);
      hand.scale.set(1.0, 0.75, 0.55);
      hand.position.y = -0.24;
      elbow.add(hand);
      var cuff = new THREE.Mesh(new THREE.TorusGeometry(0.034, 0.008, 6, 12), mTrim);
      cuff.rotation.x = Math.PI / 2;
      cuff.position.y = -0.02;
      elbow.add(cuff);
      armRoot.add(elbow);
      armRoot.userData.elbow = elbow;
      torso.add(armRoot);
      return armRoot;
    }
    var leftArm = makeArm(-1);
    var rightArm = makeArm(1);

    // ===== LEGS =====
    function makeLeg(side) {
      var leg = new THREE.Group();
      leg.position.set(side * 0.065, -0.02, 0);
      var thigh = new THREE.Mesh(cap(0.048, 0.28, 10), mSkin);
      thigh.position.y = -0.17;
      leg.add(thigh);
      var knee = new THREE.Group();
      knee.position.y = -0.36;
      var shin = new THREE.Mesh(cap(0.04, 0.28, 10), mSkin);
      shin.position.y = -0.16;
      knee.add(shin);
      var sock = new THREE.Mesh(new THREE.CylinderGeometry(0.042, 0.038, 0.16, 10), mSock);
      sock.position.y = -0.28;
      knee.add(sock);
      var boot = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.065, 0.12), mBoot);
      boot.position.set(0, -0.4, 0.015);
      knee.add(boot);
      var toe = new THREE.Mesh(new THREE.SphereGeometry(0.032, 8, 6), mBoot);
      toe.scale.set(1.15, 0.6, 1.3);
      toe.position.set(0, -0.4, 0.065);
      knee.add(toe);
      leg.add(knee);
      leg.userData.knee = knee;
      hips.add(leg);
      return leg;
    }
    var leftLeg = makeLeg(-1);
    var rightLeg = makeLeg(1);

    // ===== HEAD (lathe skull) =====
    var neck = new THREE.Group();
    neck.position.y = 0.54;
    torso.add(neck);
    var neckM = new THREE.Mesh(cap(0.038, 0.05, 8), mSkin);
    neckM.position.y = 0.03;
    neck.add(neckM);

    var head = new THREE.Group();
    head.position.y = 0.14;
    neck.add(head);

    // anime head lathe — slightly larger cranium, soft chin
    var headGeo = lathe([
      [0.02, -0.13],
      [0.055, -0.12],
      [0.085, -0.09],
      [0.105, -0.03],
      [0.125, 0.03],
      [0.14, 0.09],
      [0.138, 0.15],
      [0.11, 0.2],
      [0.06, 0.225],
      [0.02, 0.235],
    ], 40);
    var skull = new THREE.Mesh(headGeo, mSkin);
    head.add(skull);

    // hair cap lathe
    var hairCap = new THREE.Mesh(lathe([
      [0.02, 0.04],
      [0.1, 0.06],
      [0.14, 0.1],
      [0.145, 0.16],
      [0.12, 0.21],
      [0.06, 0.23],
      [0.02, 0.24],
    ], 28), mHair);
    head.add(hairCap);

    // procedural hair strands (TubeGeometry)
    var hairStrands = [];
    function addStrand(pts, radius, material) {
      var mesh = new THREE.Mesh(tube(pts, radius, 14, 6), material);
      head.add(mesh);
      hairStrands.push(mesh);
      return mesh;
    }

    // bangs — several short strands over forehead
    for (var bi = 0; bi < 7; bi++) {
      var u = (bi - 3) / 3;
      addStrand([
        [u * 0.04, 0.14, 0.08],
        [u * 0.08, 0.08, 0.12],
        [u * 0.1, 0.0, 0.13],
        [u * 0.09, -0.04, 0.11],
      ], 0.018 + Math.abs(u) * 0.004, bi === 2 || bi === 4 ? mHairHi : mHair);
    }

    // twin tails as multi-strand tubes
    function makeTail(side) {
      var g = new THREE.Group();
      g.position.set(side * 0.1, 0.1, -0.04);
      var rib = new THREE.Mesh(new THREE.SphereGeometry(0.032, 10, 8), mAcc);
      rib.scale.set(1.35, 0.7, 0.85);
      g.add(rib);
      var rw = new THREE.Mesh(new THREE.ConeGeometry(0.028, 0.06, 4), mAcc);
      rw.position.set(side * 0.035, 0, 0);
      rw.rotation.z = side * 1.1;
      g.add(rw);

      // 3 strands per tail for volume
      for (var s = 0; s < 3; s++) {
        var ox = (s - 1) * 0.02;
        var oz = (s - 1) * 0.015;
        var strand = new THREE.Mesh(tube([
          [side * 0.02 + ox, 0.0, oz],
          [side * 0.06 + ox, -0.15, -0.02 + oz],
          [side * 0.1 + ox, -0.35, -0.04 + oz],
          [side * 0.12 + ox, -0.55, -0.03 + oz],
          [side * 0.11 + ox, -0.68, -0.02 + oz],
        ], 0.022 - s * 0.003, 16, 6), s === 1 ? mHairHi : mHair);
        g.add(strand);
        hairStrands.push(strand);
      }
      g.userData.baseRotZ = side * 0.08;
      head.add(g);
      return g;
    }
    var tailL = makeTail(-1);
    var tailR = makeTail(1);
    tailL.visible = false;
    tailR.visible = false;

    // long flowing hair (portrait look)
    var longHair = new THREE.Group();
    for (var hi = 0; hi < 12; hi++) {
      var hu = (hi - 5.5) / 5.5;
      var hx = hu * 0.11;
      var hz = -0.02 - Math.abs(hu) * 0.02;
      var strand = new THREE.Mesh(tube([
        [hx * 0.4, 0.12, hz],
        [hx * 0.7, 0.0, hz - 0.02],
        [hx * 0.95, -0.2, hz - 0.03],
        [hx * 1.05, -0.42, hz - 0.02],
        [hx * 0.95, -0.62, hz],
        [hx * 0.85, -0.78, hz + 0.01],
      ], 0.016 + (1 - Math.abs(hu)) * 0.01, 18, 6), hi % 3 === 1 ? mHairHi : mHair);
      longHair.add(strand);
      hairStrands.push(strand);
    }
    // extra back volume
    for (var bj = 0; bj < 5; bj++) {
      var bx = (bj - 2) * 0.035;
      var back = new THREE.Mesh(tube([
        [bx, 0.14, -0.08],
        [bx * 1.1, 0.0, -0.12],
        [bx * 1.2, -0.25, -0.13],
        [bx * 1.1, -0.5, -0.11],
        [bx, -0.72, -0.08],
      ], 0.02, 16, 6), mHair);
      longHair.add(back);
      hairStrands.push(back);
    }
    head.add(longHair);
    layers.longHair = longHair;

    // soft lavender companion blouse layer
    var companion = new THREE.Group();
    var cBlouse = new THREE.Mesh(lathe([
      [0.10, 0.08],
      [0.13, 0.18],
      [0.145, 0.32],
      [0.14, 0.44],
      [0.11, 0.52],
      [0.06, 0.55],
    ], 24), mPri);
    companion.add(cBlouse);
    var cCollar = new THREE.Mesh(lathe([[0.02, 0], [0.1, 0.01], [0.12, 0.04], [0.05, 0.06]], 12), mSec);
    cCollar.position.set(0, 0.48, 0.02);
    companion.add(cCollar);
    var cBow = new THREE.Mesh(new THREE.SphereGeometry(0.02, 10, 8), mAcc);
    cBow.scale.set(1.4, 0.55, 0.4);
    cBow.position.set(0, 0.4, 0.12);
    companion.add(cBow);
    torso.add(companion);
    layers.companion = companion;


    // side face locks
    addStrand([[-0.1, 0.08, 0.04], [-0.12, -0.02, 0.06], [-0.11, -0.12, 0.05]], 0.016, mHair);
    addStrand([[0.1, 0.08, 0.04], [0.12, -0.02, 0.06], [0.11, -0.12, 0.05]], 0.016, mHair);

    // ahoge — single springy strand
    var ahoge = new THREE.Group();
    ahoge.position.set(0.01, 0.18, 0.02);
    var ahogeMesh = new THREE.Mesh(tube([
      [0, 0, 0],
      [-0.02, 0.06, 0.01],
      [0.03, 0.1, 0],
      [0.05, 0.08, -0.01],
    ], 0.01, 10, 5), mHairHi);
    ahoge.add(ahogeMesh);
    head.add(ahoge);

    // eyes
    function makeEye(side) {
      var eye = new THREE.Group();
      eye.position.set(side * 0.048, 0.018, 0.118);
      eye.rotation.y = side * -0.1;

      var white = new THREE.Mesh(new THREE.SphereGeometry(0.036, 22, 16), mWhite);
      white.scale.set(1.25, 1.55, 0.42);
      eye.add(white);

      var iris = new THREE.Mesh(new THREE.SphereGeometry(0.022, 22, 16), mIris);
      iris.position.set(0, -0.003, 0.014);
      iris.scale.set(1.08, 1.28, 0.5);
      eye.add(iris);

      // iris ring (depth)
      var ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.014, 0.003, 6, 16),
        std(0xffffff, { emissive: 0xa0d8ff, emissiveIntensity: 0.3, transparent: true, opacity: 0.5 })
      );
      ring.position.set(0, -0.002, 0.018);
      eye.add(ring);

      var pupil = new THREE.Mesh(new THREE.SphereGeometry(0.008, 12, 10), mPupil);
      pupil.position.set(0, -0.001, 0.022);
      eye.add(pupil);

      var hi1 = new THREE.Mesh(
        new THREE.SphereGeometry(0.008, 8, 6),
        std(0xffffff, { emissive: 0xffffff, emissiveIntensity: 1, roughness: 0.1 })
      );
      hi1.position.set(side * -0.006, 0.009, 0.028);
      eye.add(hi1);
      var hi2 = new THREE.Mesh(
        new THREE.SphereGeometry(0.0045, 6, 6),
        std(0xffffff, { emissive: 0xffffff, emissiveIntensity: 0.9, roughness: 0.1 })
      );
      hi2.position.set(side * 0.008, -0.007, 0.027);
      eye.add(hi2);

      var lid = new THREE.Mesh(new THREE.SphereGeometry(0.031, 10, 8), mSkin);
      lid.scale.set(1.2, 0.2, 0.48);
      lid.position.set(0, 0.026, 0.005);
      eye.add(lid);

      var lash = new THREE.Mesh(
        new THREE.TorusGeometry(0.028, 0.0028, 4, 16, Math.PI),
        toon(0x1a1528)
      );
      lash.position.set(0, 0.005, 0.024);
      lash.rotation.x = Math.PI;
      eye.add(lash);

      eye.userData.iris = iris;
      eye.userData.lid = lid;
      eye.userData.pupil = pupil;
      head.add(eye);
      return eye;
    }
    var eyeL = makeEye(-1);
    var eyeR = makeEye(1);

    function brow(side) {
      var br = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.006, 0.008), mHair);
      br.position.set(side * 0.048, 0.055, 0.118);
      br.rotation.z = side * -0.1;
      head.add(br);
      return br;
    }
    var browL = brow(-1);
    var browR = brow(1);

    var nose = new THREE.Mesh(new THREE.SphereGeometry(0.009, 6, 6), mSoft);
    nose.scale.set(0.55, 0.7, 0.4);
    nose.position.set(0, -0.012, 0.125);
    head.add(nose);

    var mouth = new THREE.Mesh(new THREE.SphereGeometry(0.014, 8, 6), mMouth);
    mouth.scale.set(1.3, 0.26, 0.3);
    mouth.position.set(0, -0.048, 0.12);
    head.add(mouth);

    var blushL = new THREE.Mesh(new THREE.SphereGeometry(0.024, 8, 6), mBlush);
    blushL.scale.set(1.3, 0.65, 0.22);
    blushL.position.set(-0.07, -0.02, 0.1);
    head.add(blushL);
    var blushR = blushL.clone();
    blushR.position.x = 0.07;
    head.add(blushR);

    // soft character light
    var glow = new THREE.PointLight(0xffc8a0, 0.3, 3.2, 2);
    glow.position.set(0, 1.1, 0.4);
    root.add(glow);

    var aura = new THREE.Mesh(
      new THREE.TorusGeometry(0.3, 0.016, 8, 32),
      std(0xffc48a, { emissive: 0xffc48a, emissiveIntensity: 0.45, transparent: true, opacity: 0.48 })
    );
    aura.rotation.x = Math.PI / 2;
    aura.position.y = 0.02;
    root.add(aura);

    var shadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.25, 24),
      std(0x000000, { transparent: true, opacity: 0.28, roughness: 1 })
    );
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.01;
    root.add(shadow);

    var sparks = [];
    var fx = new THREE.Group();
    root.add(fx);
    for (var si = 0; si < 10; si++) {
      var sp = new THREE.Mesh(
        new THREE.SphereGeometry(0.016, 6, 6),
        std(0xffb7d5, { emissive: 0xffb7d5, emissiveIntensity: 0.9, transparent: true, opacity: 0 })
      );
      sp.visible = false;
      fx.add(sp);
      sparks.push({ mesh: sp, phase: Math.random() * 6.28, speed: 0.5 + Math.random() * 0.5, r: 0.2 + Math.random() * 0.28, h: 0.9 + Math.random() * 0.85 });
    }

    root.userData = {
      hips: hips, torso: torso, chest: chest, neck: neck, head: head,
      leftArm: leftArm, rightArm: rightArm, leftLeg: leftLeg, rightLeg: rightLeg,
      skirt: skirt, eyeL: eyeL, eyeR: eyeR, browL: browL, browR: browR,
      mouth: mouth, blushL: blushL, blushR: blushR, ahoge: ahoge,
      tailL: tailL, tailR: tailR, longHair: longHair, aura: aura, glow: glow, sparks: sparks,
      hairStrands: hairStrands, layers: layers,
      mats: {
        skin: mSkin, skinSoft: mSoft, hair: mHair, hairHi: mHairHi, iris: mIris,
        primary: mPri, trim: mTrim, accent: mAcc, secondary: mSec, boots: mBoot,
      },
      walkPhase: 0, blinkT: 2.5, lookT: 0,
      lookTarget: new THREE.Vector2(0, 0),
      breath: 0, yaw: 0,
      target: new THREE.Vector3(0, 0, 0),
      speed: 1.3, outfitId: "companion",
    };

    var saved = null;
    try { saved = localStorage.getItem("astra_vessel_outfit"); } catch (e) {}
    applyOutfit(root, saved && OUTFITS[saved] ? saved : "companion");
    return root;
  }

  function buildRoom(scene) {
    var floor = new THREE.Mesh(new THREE.PlaneGeometry(ROOM, ROOM), std(0x12151c, { roughness: 0.92 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(floor);
    var grid = new THREE.GridHelper(ROOM, 20, 0x2a3344, 0x1a2030);
    grid.position.y = 0.01;
    scene.add(grid);

    var wallMat = std(0x0e1118, { roughness: 0.95 });
    function wall(w, h, x, z, ry) {
      var m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wallMat);
      m.position.set(x, h / 2, z);
      m.rotation.y = ry;
      scene.add(m);
    }
    wall(ROOM, 4, 0, -HALF - 0.3, 0);
    wall(ROOM, 4, 0, HALF + 0.3, Math.PI);
    wall(ROOM, 4, -HALF - 0.3, 0, Math.PI / 2);
    wall(ROOM, 4, HALF + 0.3, 0, -Math.PI / 2);

    var pad = new THREE.Mesh(
      new THREE.CylinderGeometry(1.15, 1.25, 0.05, 32),
      std(0x1a2030, { roughness: 0.7, metalness: 0.15, emissive: 0x101820, emissiveIntensity: 0.12 })
    );
    pad.position.y = 0.025;
    scene.add(pad);

    for (var i = 0; i < 4; i++) {
      var a = (i / 4) * Math.PI * 2 + Math.PI / 4;
      var px = Math.cos(a) * 3.5, pz = Math.sin(a) * 3.5;
      var col = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.16, 2.3, 12), std(0x161b26, { roughness: 0.7 }));
      col.position.set(px, 1.15, pz);
      col.castShadow = true;
      scene.add(col);
      var ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.18, 0.018, 6, 16),
        std(0x7c5cff, { emissive: 0x7c5cff, emissiveIntensity: 0.4 })
      );
      ring.position.set(px, 2.15, pz);
      ring.rotation.x = Math.PI / 2;
      scene.add(ring);
    }

    scene.userData.crystals = [];
    for (var j = 0; j < 6; j++) {
      var c = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.09 + Math.random() * 0.05, 0),
        std(0x7ddea8, { emissive: 0x3a8a60, emissiveIntensity: 0.3, metalness: 0.25, roughness: 0.35 })
      );
      c.position.set((Math.random() - 0.5) * 6.5, 0.22, (Math.random() - 0.5) * 6.5);
      c.userData.bob = Math.random() * 6.28;
      c.userData.baseY = c.position.y;
      scene.add(c);
      scene.userData.crystals.push(c);
    }

    scene.add(new THREE.AmbientLight(0xc4d0e0, 0.55));
    // hemisphere for softer toon fill
    if (THREE.HemisphereLight) {
      scene.add(new THREE.HemisphereLight(0xffe8d8, 0x1a2030, 0.35));
    }
    var key = new THREE.DirectionalLight(0xfff2ea, 0.95);
    key.position.set(3.5, 7, 2.5);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    scene.add(key);
    var fill = new THREE.DirectionalLight(0xa8c8ff, 0.28);
    fill.position.set(-4, 2, -1);
    scene.add(fill);
    var rim = new THREE.PointLight(0xffb7d5, 0.4, 11, 2);
    rim.position.set(0, 2.4, 0);
    scene.add(rim);
    scene.userData.rim = rim;
  }

  function SimpleOrbit(camera, dom) {
    this.camera = camera;
    this.dom = dom;
    this.target = new THREE.Vector3(0, 1.1, 0);
    this.spherical = new THREE.Spherical(4.0, 1.12, 0.35);
    this.dragging = false;
    this.lastX = 0;
    this.lastY = 0;
    this.enabled = true;
    var self = this;
    dom.addEventListener("pointerdown", function (e) {
      if (!self.enabled) return;
      self.dragging = true;
      self.lastX = e.clientX;
      self.lastY = e.clientY;
      try { dom.setPointerCapture(e.pointerId); } catch (err) {}
    });
    dom.addEventListener("pointerup", function () { self.dragging = false; });
    dom.addEventListener("pointermove", function (e) {
      if (!self.dragging || !self.enabled) return;
      var dx = e.clientX - self.lastX, dy = e.clientY - self.lastY;
      self.lastX = e.clientX; self.lastY = e.clientY;
      self.spherical.theta -= dx * 0.005;
      self.spherical.phi = THREE.MathUtils.clamp(self.spherical.phi + dy * 0.005, 0.25, Math.PI / 2 - 0.1);
    });
    dom.addEventListener("wheel", function (e) {
      if (!self.enabled) return;
      e.preventDefault();
      self.spherical.radius = THREE.MathUtils.clamp(self.spherical.radius + e.deltaY * 0.004, 1.8, 9);
    }, { passive: false });
  }
  SimpleOrbit.prototype.update = function () {
    var offset = new THREE.Vector3().setFromSpherical(this.spherical);
    this.camera.position.copy(this.target).add(offset);
    this.camera.lookAt(this.target);
  };

  function mountVessel(canvas, hud) {
    var companionMode = document.body.classList.contains("mode-companion");
    var renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    if (THREE.SRGBColorSpace) renderer.outputColorSpace = THREE.SRGBColorSpace;
    if (THREE.ACESFilmicToneMapping) {
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.18;
    }

    var scene = new THREE.Scene();
    scene.background = companionMode ? null : new THREE.Color(0x080a0e);
    scene.fog = companionMode ? null : new THREE.Fog(0x080a0e, 8, 16);

    var camera = new THREE.PerspectiveCamera(companionMode ? 32 : 44, 1, 0.1, 60);
    buildRoom(scene);
    var astra = createAstraFigure();
    astra.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
    scene.add(astra);

    var controls = new SimpleOrbit(camera, canvas);
    controls.spherical.radius = companionMode ? 2.15 : 3.6;
    controls.target.set(0, companionMode ? 1.35 : 1.1, 0);

    var followCam = true;
    var clock = new THREE.Clock();
    var raycaster = new THREE.Raycaster();
    var pointer = new THREE.Vector2();
    var floorPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);

    function resize() {
      var parent = canvas.parentElement || document.body;
      var w = canvas.clientWidth || parent.clientWidth || window.innerWidth || 640;
      var h = canvas.clientHeight || parent.clientHeight || window.innerHeight || 400;
      if (w < 32) w = Math.max(320, window.innerWidth || 640);
      if (h < 32) h = Math.max(240, window.innerHeight || 400);
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
    resize();
    window.addEventListener("resize", resize);
    setTimeout(resize, 50);
    setTimeout(resize, 300);

    function goTo(x, z) {
      astra.userData.target.set(THREE.MathUtils.clamp(x, -HALF, HALF), 0, THREE.MathUtils.clamp(z, -HALF, HALF));
    }
    canvas.addEventListener("dblclick", function (e) {
      var rect = canvas.getBoundingClientRect();
      pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      var hit = new THREE.Vector3();
      if (raycaster.ray.intersectPlane(floorPlane, hit)) goTo(hit.x, hit.z);
    });
    function pickWander() {
      goTo((Math.random() * 2 - 1) * HALF * 0.8, (Math.random() * 2 - 1) * HALF * 0.8);
    }
    pickWander();

    function setMood(m) {
      if (!m) return;
      if (typeof m.valence === "number") moodState.valence = m.valence;
      if (typeof m.arousal === "number") moodState.arousal = m.arousal;
      if (typeof m.curiosity === "number") moodState.curiosity = m.curiosity;
      moodState.tone = m.tone || toneFromValence(moodState.valence);
      if (m.cognitive_state != null || m.cog != null) {
        moodState.cog = m.cognitive_state || m.cog;
      }
      moodState.action = m.vessel_action || m.action || moodState.action || null;
      var pack = {
        valence: moodState.valence,
        arousal: moodState.arousal,
        curiosity: moodState.curiosity,
        tone: moodState.tone,
        cog: moodState.cog,
        cognitive_state: moodState.cog,
      };
      var pal = fullPalette(pack);
      var prof = actionProfile(pack);
      moodState._pal = pal;
      moodState._prof = prof;
      var ud = astra.userData;
      if (ud.glow) {
        ud.glow.color.setHex(pal.glow);
        ud.glow.intensity = 0.18 + pal.eyeGlow * 0.55 + Math.max(0, moodState.arousal) * 0.2;
      }
      if (ud.aura && ud.aura.material) {
        ud.aura.material.color.setHex(pal.rim);
        ud.aura.material.emissive.setHex(pal.rim);
        ud.aura.material.emissiveIntensity = 0.3 + Math.max(0, moodState.arousal) * 0.45 + pal.eyeGlow * 0.2;
        ud.aura.material.opacity = 0.35 + Math.max(0, moodState.valence) * 0.25;
      }
      if (ud.blushL) {
        var bo = 0.18 + Math.max(0, moodState.valence) * 0.45 + Math.max(0, moodState.arousal) * 0.12;
        if (moodState.tone === "raw") bo = Math.max(bo, 0.35);
        ud.blushL.material.opacity = bo;
        ud.blushR.material.opacity = bo;
        ud.blushL.material.color.setHex(pal.blush);
        ud.blushR.material.color.setHex(pal.blush);
      }
      if (ud.mats && ud.mats.iris) {
        ud.mats.iris.emissiveIntensity = 0.25 + pal.eyeGlow * 0.9;
      }
      if (scene.userData.rim) {
        scene.userData.rim.color.setHex(pal.rim);
        scene.userData.rim.intensity = 0.28 + Math.max(0, moodState.arousal) * 0.4;
      }
      // soft skin tint by mood
      if (ud.mats && ud.mats.skin && pal.skinTint) {
        // keep base skin; slight emissive warmth when buoyant/warm
        if (moodState.tone === "buoyant" || moodState.tone === "warm") {
          ud.mats.skin.emissive = ud.mats.skin.emissive || new THREE.Color(0x000000);
          if (ud.mats.skin.emissive) {
            ud.mats.skin.emissive.setHex(pal.glow);
            ud.mats.skin.emissiveIntensity = 0.04 + Math.max(0, moodState.valence) * 0.06;
          }
        } else if (ud.mats.skin.emissiveIntensity != null) {
          ud.mats.skin.emissiveIntensity = 0.01;
        }
      }
      if (hud) {
        var bits = [moodState.tone];
        if (prof && prof.label) bits.push(prof.label);
        if (moodState.arousal > 0.55) bits.push("energised");
        if (moodState.curiosity > 0.55) bits.push("curious");
        if (moodState.valence < -0.25) bits.push("tender");
        if (moodState.cog && moodState.cog !== "idle") bits.push(String(moodState.cog));
        hud.textContent = bits.join(" · ");
      }
      // update chrome action chip if present
      var actEl = document.getElementById("vessel-action");
      if (actEl && prof) actEl.textContent = prof.label || prof.action || "—";
      var moodEl = document.getElementById("vessel-mood-line");
      if (moodEl && window.AstraMood) moodEl.textContent = window.AstraMood.moodLine(pack);
    }

    function animateFigure(dt, t) {
      var ud = astra.userData;
      var pos = astra.position;
      var target = ud.target;
      var dx = target.x - pos.x, dz = target.z - pos.z;
      var dist = Math.hypot(dx, dz);
      var moving = dist > 0.08;
      var ar = moodState.arousal, val = moodState.valence, cur = moodState.curiosity;
      var pal = moodState._pal || fullPalette(moodState);
      var prof = moodState._prof || actionProfile(moodState);
      var speed = ud.speed * (0.55 + ar * 0.5) * (prof.moveSpeed || 0.9);
      if (moodState.cog === "dreaming") speed *= 0.35;
      if (moodState.cog === "thinking") speed *= 0.4;

      if (moving) {
        var step = Math.min(dist, speed * dt);
        pos.x += (dx / dist) * step;
        pos.z += (dz / dist) * step;
        ud.yaw = Math.atan2(dx, dz);
        astra.rotation.y = ud.yaw;
        ud.walkPhase += dt * (5.5 + ar * 4.0) * (prof.moveSpeed || 1);
      } else {
        ud.walkPhase *= 0.9;
        var wanderRate = 0.08 + cur * 0.2;
        if (moodState.cog === "thinking") wanderRate *= 0.35;
        if (Math.random() < dt * wanderRate) pickWander();
      }

      var phase = ud.walkPhase;
      var stride = prof.stride || 0.34;
      var armS = prof.armSwing || 0.35;
      var kneeA = prof.knee || 0.45;
      var swing = moving ? Math.sin(phase) * stride : Math.sin(t * 1.8) * 0.03;
      var swing2 = moving ? Math.sin(phase + Math.PI) * stride : -swing;

      // posture lean / head from mood profile
      var lean = (prof.lean || 0) + (pal.posture || 0) * -0.06;
      var headPitch = (prof.headPitch || 0) + (pal.posture || 0) * -0.04;

      ud.leftLeg.rotation.x = swing;
      ud.rightLeg.rotation.x = swing2;
      ud.leftLeg.userData.knee.rotation.x = Math.max(0, -Math.sin(phase)) * kneeA;
      ud.rightLeg.userData.knee.rotation.x = Math.max(0, -Math.sin(phase + Math.PI)) * kneeA;

      // celebrate / wave gesture
      var gest = 0;
      if (prof.action === "celebrate") gest = Math.sin(t * 6) * 0.45;
      if (prof.action === "think") gest = 0.15;
      ud.leftArm.rotation.x = 0.06 + swing2 * (moving ? armS : 0.04) - gest * 0.3;
      ud.rightArm.rotation.x = 0.06 + swing * (moving ? armS : 0.04) - gest;
      ud.leftArm.rotation.z = 0.1 + Math.sin(t * 1.2) * 0.02;
      ud.rightArm.rotation.z = -0.1 - Math.sin(t * 1.2) * 0.02 - (prof.action === "think" ? 0.35 : 0);
      ud.leftArm.userData.elbow.rotation.x = -0.15 - (moving ? 0.08 : 0);
      ud.rightArm.userData.elbow.rotation.x = -0.15 - (moving ? 0.08 : 0) - (prof.action === "think" ? 0.5 : 0);

      ud.breath += dt;
      var br = pal.breathRate || (1.5 + ar * 0.7);
      var breath = Math.sin(ud.breath * (1.2 + br)) * (0.007 + Math.max(0, ar) * 0.007);
      ud.chest.position.y = 0.28 + breath;
      ud.torso.rotation.x = breath * 0.5 + lean - Math.max(0, -val) * 0.05;
      ud.hips.rotation.x = lean * 0.35;

      ud.lookT -= dt;
      if (ud.lookT <= 0) {
        ud.lookT = 1.6 + Math.random() * 2.4;
        ud.lookTarget.set((Math.random() - 0.5) * cur * 0.4, (Math.random() - 0.5) * 0.1 + val * 0.05 + headPitch);
      }
      ud.head.rotation.y += (ud.lookTarget.x - ud.head.rotation.y) * Math.min(1, dt * 3);
      ud.head.rotation.x += (ud.lookTarget.y - ud.head.rotation.x) * Math.min(1, dt * 3);

      // smile from palette (-1 frown .. 1 smile)
      var smile = THREE.MathUtils.clamp(0.45 + (pal.smile != null ? pal.smile : val) * 0.55, 0.12, 1.15);
      ud.mouth.scale.set(1.05 + smile * 0.5, 0.18 + smile * 0.22, 0.3);
      ud.mouth.position.y = -0.048 - Math.max(0, -(pal.smile || 0)) * 0.008;
      var brow = (pal.browRaise != null ? pal.browRaise : 0);
      ud.browL.rotation.z = -0.1 - val * 0.06 - brow * 0.12 + (moodState.tone === "raw" ? 0.2 : 0);
      ud.browR.rotation.z = 0.1 + val * 0.06 + brow * 0.12 - (moodState.tone === "raw" ? 0.2 : 0);
      ud.browL.position.y = 0.055 + brow * 0.01;
      ud.browR.position.y = 0.055 + brow * 0.01;

      ud.blinkT -= dt;
      // dreaming: longer blinks / half lids
      var eyeOpen = pal.eyeOpen != null ? pal.eyeOpen : 0.8;
      var lidClosed = ud.blinkT < 0.1;
      if (ud.blinkT < 0) ud.blinkT = (moodState.cog === "dreaming" ? 1.2 : 2.4) + Math.random() * 3.2;
      var lidY = lidClosed ? 1.0 : (1.05 - eyeOpen);
      ud.eyeL.userData.lid.scale.y = lidY;
      ud.eyeR.userData.lid.scale.y = lidY;

      var hs = moving ? swing * 0.12 : Math.sin(t * 1.4) * 0.05;
      ud.tailL.rotation.z = ud.tailL.userData.baseRotZ + hs;
      ud.tailR.rotation.z = ud.tailR.userData.baseRotZ - hs;
      ud.tailL.rotation.x = Math.sin(t * 2 + 0.5) * 0.05;
      ud.tailR.rotation.x = Math.sin(t * 2) * 0.05;
      ud.ahoge.rotation.z = Math.sin(t * 2.8 + ar) * (0.12 + ar * 0.15);

      if (ud.skirt) {
        ud.skirt.rotation.y = swing * 0.05;
        ud.skirt.rotation.z = swing * 0.03;
      }

      if (ud.aura) {
        var pulse = 1 + Math.sin(t * (2 + ar * 2.5)) * 0.06;
        ud.aura.scale.setScalar(pulse);
        ud.aura.rotation.z = t * 0.25;
      }

      var showFx = val > 0.25 || ar > 0.6;
      for (var i = 0; i < ud.sparks.length; i++) {
        var s = ud.sparks[i];
        if (!showFx) { s.mesh.visible = false; continue; }
        s.mesh.visible = true;
        var ang = t * s.speed + s.phase;
        s.mesh.position.set(Math.cos(ang) * s.r, s.h + Math.sin(t * 2 + s.phase) * 0.12, Math.sin(ang) * s.r);
        s.mesh.material.opacity = 0.3 + Math.max(0, val) * 0.45;
      }

      var bob = moving ? Math.abs(Math.sin(phase * 2)) * (prof.stepBob || 0.018) * 1.2 : 0;
      var floatA = (pal.floatAmp || 0.02) * (moodState.cog === "dreaming" ? 2.2 : 1);
      var floatY = Math.sin(t * (1.2 + Math.max(0, cur))) * floatA;
      pos.y = bob + floatY + (prof.action === "bounce" && !moving ? Math.abs(Math.sin(t * 3.2)) * 0.015 : 0);
    }

    function tick() {
      var dt = Math.min(0.05, clock.getDelta());
      var t = clock.elapsedTime;
      animateFigure(dt, t);
      var crystals = scene.userData.crystals || [];
      for (var i = 0; i < crystals.length; i++) {
        var c = crystals[i];
        c.position.y = c.userData.baseY + Math.sin(t * 1.4 + c.userData.bob) * 0.07;
        c.rotation.y = t * 0.35 + c.userData.bob;
      }
      if (followCam) {
        var camDist = companionMode ? 2.0 : 3.5;
        var height = companionMode ? 1.55 : 2.05;
        var behind = tmp.v2.set(Math.sin(astra.userData.yaw) * camDist, height, Math.cos(astra.userData.yaw) * camDist);
        controls.target.lerp(tmp.v.set(astra.position.x, companionMode ? 1.38 : 1.12, astra.position.z), 0.08);
        if (!controls.dragging) {
          camera.position.lerp(behind.add(astra.position), 0.06);
          camera.lookAt(controls.target);
        } else controls.update();
      } else {
        controls.target.y = 1.1;
        controls.update();
      }
      renderer.render(scene, camera);
      requestAnimationFrame(tick);
    }

    setMood(moodState);
    if (hud) hud.textContent = "vessel online · procedural";
    resize();
    requestAnimationFrame(tick);

    window.addEventListener("message", function (ev) {
      var data = ev.data;
      if (!data || data.type !== "astra-mood") return;
      setMood(data.mood || data);
    });

    // Live poll of Flask /state (affect.py mood + cognitive)
    function pollState() {
      fetch("/state", { cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d) return;
          try{ import("/static/js/astra_build_reload.mjs").then(function(m){ m.consider(d,{ownGen:m.PAGE_BUILD_GEN}); }).catch(function(){}); }catch(e){}
          var m = d.mood || {};
          setMood({
            valence: m.valence,
            arousal: m.arousal,
            curiosity: m.curiosity,
            tone: m.tone,
            cognitive_state: d.cognitive_state || m.cognitive_state || d.vessel && d.vessel.cognitive_state,
            vessel_action: d.vessel && d.vessel.action,
          });
        })
        .catch(function () {});
    }
    pollState();
    setInterval(pollState, 3500);

    return {
      setMood: setMood,
      setFollow: function (on) { followCam = !!on; },
      goTo: goTo,
      setOutfit: function (id) { return applyOutfit(astra, id); },
      getOutfit: function () { return astra.userData.outfitId || "companion"; },
      listOutfits: function () {
        return Object.keys(OUTFITS).map(function (id) { return { id: id, label: OUTFITS[id].label }; });
      },
      dispose: function () { window.removeEventListener("resize", resize); renderer.dispose(); },
    };
  }

  var canvas = document.getElementById("vessel-canvas");
  var hud = document.getElementById("vessel-hud");
  if (!canvas) { showFatal("Missing #vessel-canvas"); return; }

  var api;
  try { api = mountVessel(canvas, hud); }
  catch (e) {
    showFatal("Vessel crash: " + (e && e.message ? e.message : e));
    console.error(e);
    return;
  }
  if (!api) return;
  window.__astraVessel = api;

  var followBtn = document.getElementById("vessel-follow");
  if (followBtn) {
    followBtn.addEventListener("click", function () {
      var on = followBtn.dataset.on !== "1";
      followBtn.dataset.on = on ? "1" : "0";
      followBtn.textContent = on ? "Follow: on" : "Follow: off";
      api.setFollow(on);
    });
  }
  var wanderBtn = document.getElementById("vessel-wander");
  if (wanderBtn) {
    wanderBtn.addEventListener("click", function () {
      api.goTo((Math.random() * 2 - 1) * HALF, (Math.random() * 2 - 1) * HALF);
    });
  }
  var strip = document.getElementById("outfit-strip");
  if (strip) {
    var current = api.getOutfit();
    api.listOutfits().forEach(function (item) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "btn outfit-btn";
      b.dataset.outfit = item.id;
      b.textContent = item.label;
      if (item.id === current) b.dataset.on = "1";
      b.addEventListener("click", function () {
        api.setOutfit(item.id);
        strip.querySelectorAll(".outfit-btn").forEach(function (el) {
          el.dataset.on = el.dataset.outfit === item.id ? "1" : "0";
        });
        var name = document.getElementById("outfit-name");
        if (name) name.textContent = item.label;
      });
      strip.appendChild(b);
    });
    var nameEl = document.getElementById("outfit-name");
    if (nameEl && OUTFITS[current]) nameEl.textContent = OUTFITS[current].label;
  }
})();
