/* astra_body_extras.mjs -- small body and room touches (batch 20261014-0920-bodyextras).
 *
 * Each part has its own server switch, read from GET /vessel/settings (astra_settings.mjs). Until the
 * answer arrives, or if it never does, every flag is false and nothing here runs: the old body exactly.
 *
 *   look_before_walk  ASTRA_LOOK_BEFORE_WALK  when she picks a new place to walk to, her eyes and head go
 *                                             there first (AstraFace.lookAtWorld; locomotion is untouched)
 *   touch_glow        ASTRA_TOUCH_GLOW        where she is touched glows softly for about 0.7 s
 *   energy_blink      ASTRA_ENERGY_BLINK      tired: she blinks more often and her ring sits smaller and
 *                                             dimmer; rested: fewer blinks, a fuller ring
 *   sun_patches       ASTRA_SUN_PATCHES       patches of sunlight on the floor from the windows and doors,
 *                                             following her real sun (no extra shadow maps, no lights)
 *   activity_label    ASTRA_ACTIVITY_LABEL    a small label with what she is doing right now
 *
 * Cost on a laptop GPU: three unlit additive quads (12 vertices, rebuilt every 2 s), one pooled sprite,
 * one DOM label updated twice a second. No shadow casters, no new lights, no render targets.
 * Physics, springs, layers, materials and render order of her body are never touched.
 */
export function createBodyExtras({ THREE, scene, settings, room, ROOM, aura }) {
  const out = { frame() {}, onTouch() {}, dispose() {} };
  if (!THREE || !scene || !settings) return out;
  const warned = {};
  const warn = (site, e) => {
    const now = Date.now();
    if (!warned[site] || now - warned[site] > 10000) {
      warned[site] = now;
      console.warn(`[EXTRAS] ${site}:`, e && e.message ? e.message : e);
    }
  };

  /* ---- a) look before walking ---- */
  const _lastTarget = new THREE.Vector3(NaN, 0, NaN);
  const _look = new THREE.Vector3();
  function lookBeforeWalk(ctx) {
    const loco = ctx.loco, face = ctx.face;
    if (!loco || !face || typeof face.lookAtWorld !== "function" || !loco.target) return;
    const t = loco.target;
    if (Number.isNaN(_lastTarget.x)) { _lastTarget.copy(t); return; }
    if (Math.hypot(t.x - _lastTarget.x, t.z - _lastTarget.z) < 0.25) return;
    _lastTarget.copy(t);
    if (Math.hypot(t.x - loco.pos.x, t.z - loco.pos.z) < 0.6) return;   // a step, not a walk
    _look.set(t.x, 1.25, t.z);
    face.lookAtWorld(_look, 1.1);
  }

  /* ---- b) touch glow ---- */
  let glow = null, glowT = -1;
  function makeGlow() {
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d");
    const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grad.addColorStop(0, "rgba(255,230,240,1)"); grad.addColorStop(0.4, "rgba(255,190,215,0.55)");
    grad.addColorStop(1, "rgba(255,180,210,0)");
    g.fillStyle = grad; g.fillRect(0, 0, 64, 64);
    const tex = new THREE.CanvasTexture(c);
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false,
      depthTest: false, blending: THREE.AdditiveBlending, opacity: 0 }));
    s.scale.setScalar(0.16); s.visible = false; s.renderOrder = 999;
    s.userData.extras = "touch_glow";
    scene.add(s);
    return s;
  }
  out.onTouch = (point, force = 0.5) => {
    if (!settings.touch_glow || !point) return;
    try {
      if (!glow) glow = makeGlow();
      glow.position.copy(point);
      glow.userData.peak = 0.55 + Math.min(1, Math.max(0, force)) * 0.45;
      glow.visible = true; glowT = 0;
    } catch (e) { warn("touch_glow", e); }
  };
  function stepGlow(dt) {
    if (!glow || glowT < 0) return;
    glowT += dt;
    const life = 0.7, k = glowT / life;
    if (k >= 1) { glow.visible = false; glow.material.opacity = 0; glowT = -1; return; }
    glow.material.opacity = glow.userData.peak * (k < 0.15 ? k / 0.15 : 1 - (k - 0.15) / 0.85);
    glow.scale.setScalar(0.16 + 0.08 * k);
  }

  /* ---- c) energy: blink rate and ring ---- */
  function energyOf(ctx) {
    const e = ctx.ns && ctx.ns.intero ? Number(ctx.ns.intero.energy) : NaN;
    return Number.isFinite(e) ? Math.min(1, Math.max(0, e)) : null;
  }
  function stepEnergy(ctx) {
    const e = energyOf(ctx);
    const face = ctx.face;
    if (e == null) { if (face) face.blinkScale = 1; return; }
    // Tired eyes blink more: mean interval x0.65 at empty, x1.15 when full.
    if (face) face.blinkScale = 0.65 + 0.5 * e;
    if (aura) {
      aura.scale.multiplyScalar(0.82 + 0.3 * e);            // step() set the pulse scale this frame
      if (aura.material) {
        const base = aura.userData.extrasBaseOpacity;
        if (aura.material.opacity !== aura.userData.extrasLastOpacity) aura.userData.extrasBaseOpacity = aura.material.opacity;
        const b = aura.userData.extrasBaseOpacity != null ? aura.userData.extrasBaseOpacity : base;
        aura.material.opacity = b * (0.55 + 0.45 * e);
        aura.userData.extrasLastOpacity = aura.material.opacity;
      }
    }
  }

  /* ---- d) sunlight patches ---- */
  let patches = null, patchAcc = 99;
  function openingsList() {
    const o = room && room.opening;
    if (!o) return [];
    return [
      { x0: -o.winC - o.winW / 2, x1: -o.winC + o.winW / 2, y0: o.sill, y1: o.head },
      { x0: o.winC - o.winW / 2, x1: o.winC + o.winW / 2, y0: o.sill, y1: o.head },
      { x0: -o.doorW / 2, x1: o.doorW / 2, y0: 0.02, y1: o.head },
    ];
  }
  function makePatches() {
    const list = openingsList();
    const mat = new THREE.MeshBasicMaterial({ color: 0xfff1c8, transparent: true, opacity: 0, depthWrite: false,
      blending: THREE.AdditiveBlending, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2 });
    const group = new THREE.Group(); group.userData.extras = "sun_patches";
    for (let i = 0; i < list.length; i++) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(12), 3));
      geo.setIndex([0, 1, 2, 0, 2, 3]);
      const m = new THREE.Mesh(geo, mat);
      m.castShadow = false; m.receiveShadow = false; m.frustumCulled = false; m.renderOrder = 1;
      m.userData.opening = list[i];
      group.add(m);
    }
    scene.add(group);
    return group;
  }
  function stepPatches(dt) {
    patchAcc += dt;
    if (patchAcc < 2) return;
    patchAcc = 0;
    if (!room || !room.state || !room.state.sunDir) return;
    if (!patches) patches = makePatches();
    const sd = room.state.sunDir, day = Number(room.state.day) || 0;
    const wallZ = -ROOM / 2 + 0.02;
    // Light comes in through the -Z wall only when the sun is up on that side.
    const lit = sd.y > 0.03 && sd.z < -0.05 && day > 0.05;
    // a very low sun throws long, faint patches
    const lowFade = Math.min(1, Math.max(0, (sd.y - 0.03) / 0.17));
    patches.children[0].material.opacity = lit ? Math.min(0.32, 0.32 * day) * (0.35 + 0.65 * lowFade) : 0;
    patches.visible = lit;
    if (!lit) return;
    const half = ROOM / 2 - 0.05;
    for (const m of patches.children) {
      const o = m.userData.opening, p = m.geometry.attributes.position;
      const corners = [[o.x0, o.y0], [o.x1, o.y0], [o.x1, o.y1], [o.x0, o.y1]];
      corners.forEach(([x, y], k) => {
        const s = y / sd.y;                       // travel down to the floor along the sunbeam
        let fx = x - sd.x * s, fz = wallZ - sd.z * s;
        fx = Math.max(-half, Math.min(half, fx)); fz = Math.max(wallZ, Math.min(half, fz));
        p.setXYZ(k, fx, 0.006, fz);
      });
      p.needsUpdate = true;
      m.geometry.computeBoundingSphere();
    }
  }

  /* ---- e) activity label ---- */
  let label = null, labelAcc = 99, labelText = "";
  function describe(ctx) {
    const loco = ctx.loco || {};
    if (ctx.resting) return "resting";
    if (ctx.watching) return "watching with you";
    const held = ctx.useHeld;
    if (held && held.id) {
      const verb = held.verb === "lie" ? "lying on" : held.verb === "sit" ? "sitting at" : (held.verb || "using");
      return `${verb} the ${String(held.id).replace(/_/g, " ")}`;
    }
    const want = ctx.intended;
    if (want && want.verb) {
      const what = want.id ? ` ${String(want.id).replace(/_/g, " ")}` : "";
      if (loco.state === "walk" || loco.state === "start") return `going to ${want.verb}${what}`;
      return `${want.verb}${what}`;
    }
    if (ctx.cog === "speaking") return "talking";
    if (ctx.cog === "thinking") return "thinking";
    if (ctx.cog === "dreaming") return "dreaming";
    if (loco.state === "walk" || loco.state === "start") return "walking";
    if (loco.state && String(loco.state).startsWith("turn")) return "turning";
    return "standing";
  }
  function stepLabel(dt, ctx) {
    labelAcc += dt;
    if (labelAcc < 0.5) return;
    labelAcc = 0;
    if (!label) {
      label = document.createElement("div");
      label.id = "astraActivity";
      label.setAttribute("aria-live", "polite");
      label.style.cssText = "position:fixed;left:12px;bottom:12px;padding:3px 9px;border-radius:10px;"
        + "font:12px/1.4 system-ui,sans-serif;color:#fde;background:rgba(30,20,40,0.55);"
        + "pointer-events:none;z-index:20;letter-spacing:0.02em";
      document.body.appendChild(label);
    }
    const t = describe(ctx);
    if (t !== labelText) { labelText = t; label.textContent = t; }
    label.style.display = "";
  }

  out.frame = (dt, ctx = {}) => {
    try { if (settings.look_before_walk) lookBeforeWalk(ctx); } catch (e) { warn("look_before_walk", e); }
    try { if (settings.touch_glow) stepGlow(dt); } catch (e) { warn("touch_glow", e); }
    try { if (settings.energy_blink) stepEnergy(ctx); } catch (e) { warn("energy_blink", e); }
    try { if (settings.sun_patches) stepPatches(dt); } catch (e) { warn("sun_patches", e); }
    try { if (settings.activity_label) stepLabel(dt, ctx); } catch (e) { warn("activity_label", e); }
  };
  out._describe = describe;      // for tests
  out._patches = () => patches;
  out._glow = () => glow;
  return out;
}
