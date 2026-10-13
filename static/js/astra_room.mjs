/* HER ROOM.
 *
 * A bedroom with a bed, a desk, two tall windows and a pair of French doors
 * standing open onto a garden: grass, a stone path, flower beds, trees, and
 * the sun coming in low across the floor. Everything here is built from
 * geometry and canvas-painted textures -- nothing is fetched -- so it loads
 * with her and costs one file.
 *
 * Layout (metres, world): the room is ROOM x ROOM with the floor at y = 0;
 * the garden lies beyond the -Z wall, which is the wall behind her when the
 * default camera looks at her from +Z. The sun is out there too, so its
 * light falls through the doors into the room and the shadows lie toward
 * the viewer.
 *
 * Solid things she should not see through carry userData.occluder, the same
 * flag her sight already reads on the floor and the plinth. */
import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";

/* ---------- canvas textures ---------- */

function canvasTex(w, h, draw, opts = {}) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d");
  draw(g, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  if (opts.repeat) t.repeat.set(opts.repeat[0], opts.repeat[1]);
  t.anisotropy = 8;
  return t;
}

function rnd(seed) {
  // small deterministic generator so the room is the same room every load
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
}

function grain(g, w, h, amount, r) {
  const img = g.getImageData(0, 0, w, h), d = img.data;
  for (let i = 0; i < d.length; i += 4) {
    const n = (r() - 0.5) * amount;
    d[i] += n; d[i + 1] += n; d[i + 2] += n;
  }
  g.putImageData(img, 0, 0);
}

function woodPlanks(seed = 7) {
  const r = rnd(seed);
  return canvasTex(1024, 1024, (g, w, h) => {
    g.fillStyle = "#8a5a35"; g.fillRect(0, 0, w, h);
    const rows = 8, plankH = h / rows;
    for (let i = 0; i < rows; i++) {
      let x = -r() * 300;
      while (x < w) {
        const len = 250 + r() * 400;
        const tone = 0.82 + r() * 0.36;
        const base = [150 * tone, 96 * tone, 56 * tone];
        g.fillStyle = `rgb(${base[0] | 0},${base[1] | 0},${base[2] | 0})`;
        g.fillRect(x, i * plankH, len, plankH);
        // grain lines
        for (let k = 0; k < 26; k++) {
          const y = i * plankH + r() * plankH;
          g.strokeStyle = `rgba(60,30,10,${0.05 + r() * 0.12})`;
          g.lineWidth = 0.6 + r() * 1.4;
          g.beginPath();
          g.moveTo(x, y);
          for (let s = 0; s <= len; s += 40) g.lineTo(x + s, y + Math.sin(s * 0.05 + k) * 2.5 * r());
          g.stroke();
        }
        // plank edge
        g.strokeStyle = "rgba(30,15,5,0.55)"; g.lineWidth = 2;
        g.strokeRect(x + 1, i * plankH + 1, len - 2, plankH - 2);
        x += len;
      }
    }
    grain(g, w, h, 18, r);
  }, { repeat: [3, 3] });
}

function woodGrain(seed = 3, hue = [140, 92, 52]) {
  const r = rnd(seed);
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = `rgb(${hue[0]},${hue[1]},${hue[2]})`; g.fillRect(0, 0, w, h);
    for (let k = 0; k < 90; k++) {
      const y = r() * h;
      g.strokeStyle = `rgba(40,20,8,${0.06 + r() * 0.14})`;
      g.lineWidth = 0.5 + r() * 2;
      g.beginPath(); g.moveTo(0, y);
      for (let x = 0; x <= w; x += 32) g.lineTo(x, y + Math.sin(x * 0.02 + k) * 4);
      g.stroke();
    }
    grain(g, w, h, 14, r);
  }, { repeat: [1, 1] });
}

function plaster(seed = 11) {
  const r = rnd(seed);
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = "#efe9de"; g.fillRect(0, 0, w, h);
    for (let k = 0; k < 2500; k++) {
      g.fillStyle = `rgba(120,110,95,${r() * 0.08})`;
      g.beginPath(); g.arc(r() * w, r() * h, 1 + r() * 4, 0, 6.283); g.fill();
    }
    grain(g, w, h, 10, r);
  }, { repeat: [4, 2] });
}

function linen(seed = 5, base = [236, 232, 224]) {
  const r = rnd(seed);
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = `rgb(${base[0]},${base[1]},${base[2]})`; g.fillRect(0, 0, w, h);
    g.strokeStyle = "rgba(0,0,0,0.05)"; g.lineWidth = 1;
    for (let x = 0; x < w; x += 3) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
    for (let y = 0; y < h; y += 3) { g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
    grain(g, w, h, 12, r);
  }, { repeat: [4, 4] });
}

function rugTex(seed = 9) {
  const r = rnd(seed);
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = "#7a6a58"; g.fillRect(0, 0, w, h);
    g.fillStyle = "#a89684";
    g.fillRect(24, 24, w - 48, h - 48);
    g.fillStyle = "#7a6a58";
    g.fillRect(48, 48, w - 96, h - 96);
    g.fillStyle = "#b8a692";
    g.fillRect(72, 72, w - 144, h - 144);
    g.strokeStyle = "rgba(90,70,50,0.35)";
    for (let i = 0; i < 40; i++) {
      g.beginPath(); g.arc(w / 2, h / 2, 40 + i * 4, 0, 6.283); g.stroke();
    }
    grain(g, w, h, 22, r);
  }, { repeat: [1, 1] });
}

function lawn(seed = 21) {
  const r = rnd(seed);
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = "#4e6e2c"; g.fillRect(0, 0, w, h);
    for (let k = 0; k < 9000; k++) {
      const t = r();
      g.strokeStyle = `rgba(${60 + t * 90 | 0},${110 + t * 70 | 0},${30 + t * 30 | 0},0.5)`;
      g.lineWidth = 1;
      const x = r() * w, y = r() * h;
      g.beginPath(); g.moveTo(x, y); g.lineTo(x + (r() - 0.5) * 6, y - 3 - r() * 8); g.stroke();
    }
    grain(g, w, h, 16, r);
  }, { repeat: [12, 12] });
}

function stoneTex(seed = 33) {
  const r = rnd(seed);
  return canvasTex(256, 256, (g, w, h) => {
    g.fillStyle = "#9a948a"; g.fillRect(0, 0, w, h);
    for (let k = 0; k < 600; k++) {
      g.fillStyle = `rgba(${70 + r() * 60 | 0},${65 + r() * 60 | 0},${60 + r() * 60 | 0},0.25)`;
      g.beginPath(); g.arc(r() * w, r() * h, 1 + r() * 6, 0, 6.283); g.fill();
    }
    grain(g, w, h, 20, r);
  });
}

function barkTex(seed = 41) {
  const r = rnd(seed);
  return canvasTex(256, 512, (g, w, h) => {
    g.fillStyle = "#5a4634"; g.fillRect(0, 0, w, h);
    for (let k = 0; k < 160; k++) {
      g.strokeStyle = `rgba(${20 + r() * 40 | 0},${12 + r() * 30 | 0},${8 + r() * 20 | 0},${0.2 + r() * 0.5})`;
      g.lineWidth = 1 + r() * 4;
      const x = r() * w;
      g.beginPath(); g.moveTo(x, 0);
      for (let y = 0; y <= h; y += 24) g.lineTo(x + Math.sin(y * 0.03 + k) * 6, y);
      g.stroke();
    }
    grain(g, w, h, 18, r);
  }, { repeat: [2, 2] });
}

function leafCluster(seed = 51) {
  // a handful of leaves on a transparent card; alphaTest cuts them out
  const r = rnd(seed);
  const c = document.createElement("canvas");
  c.width = 256; c.height = 256;
  const g = c.getContext("2d");
  g.clearRect(0, 0, 256, 256);
  for (let k = 0; k < 15; k++) {
    const x = 40 + r() * 176, y = 40 + r() * 176, a = r() * 6.28, len = 34 + r() * 30, wid = 12 + r() * 10;
    const tone = 0.75 + r() * 0.5;
    g.save(); g.translate(x, y); g.rotate(a);
    g.fillStyle = `rgb(${50 * tone | 0},${118 * tone | 0},${38 * tone | 0})`;
    g.beginPath();
    g.moveTo(-len / 2, 0);
    g.quadraticCurveTo(0, -wid, len / 2, 0);
    g.quadraticCurveTo(0, wid, -len / 2, 0);
    g.fill();
    g.strokeStyle = `rgba(20,60,15,0.5)`; g.lineWidth = 1.2;
    g.beginPath(); g.moveTo(-len / 2, 0); g.lineTo(len / 2, 0); g.stroke();
    g.restore();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/* ---------- helpers ---------- */

function box(w, h, d, mat, x, y, z, opts = {}) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(x, y, z);
  m.castShadow = opts.cast !== false;
  m.receiveShadow = opts.receive !== false;
  if (opts.occluder) m.userData.occluder = true;
  return m;
}

/* A box whose top edges droop and whose corners round off: cloth over a
 * shape, rather than a crate. */
function softSlab(w, h, d, r) {
  const geo = new THREE.BoxGeometry(w, h, d, 12, 2, 12);
  const p = geo.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    const ex = Math.max(0, Math.abs(x) - (w / 2 - r)) / r;
    const ez = Math.max(0, Math.abs(z) - (d / 2 - r)) / r;
    const edge = Math.min(1, Math.hypot(ex, ez));
    if (y > 0) p.setY(i, y - edge * edge * h * 0.5);
    p.setX(i, x * (1 - edge * edge * 0.04));
    p.setZ(i, z * (1 - edge * edge * 0.04));
  }
  geo.computeVertexNormals();
  return geo;
}

/* ---------- the house ---------- */

function buildWalls(root, ROOM, H, mats) {
  const half = ROOM / 2;
  const T = 0.18; // wall thickness
  // Doors and windows live on the -Z wall: door 1.9 wide in the middle,
  // two windows 1.1 wide either side, sills at 0.6, heads at 2.3.
  const wallZ = -half;
  const doorW = 1.9, winW = 1.1, winGap = 0.55, head = 2.35, sill = 0.65;
  const winC = doorW / 2 + winGap + winW / 2; // window centre x
  const outerEdge = winC + winW / 2;
  const pieces = [];
  // -Z wall pieces: piers, lintel band over openings, panels under windows
  pieces.push(box(half - outerEdge, H, T, mats.wall, -(outerEdge + (half - outerEdge) / 2), H / 2, wallZ, { occluder: true }));
  pieces.push(box(half - outerEdge, H, T, mats.wall, (outerEdge + (half - outerEdge) / 2), H / 2, wallZ, { occluder: true }));
  pieces.push(box(winGap, H, T, mats.wall, -(doorW / 2 + winGap / 2), H / 2, wallZ, { occluder: true }));
  pieces.push(box(winGap, H, T, mats.wall, (doorW / 2 + winGap / 2), H / 2, wallZ, { occluder: true }));
  pieces.push(box(2 * outerEdge, H - head, T, mats.wall, 0, head + (H - head) / 2, wallZ, { occluder: true }));
  pieces.push(box(winW, sill, T, mats.wall, -winC, sill / 2, wallZ, { occluder: true }));
  pieces.push(box(winW, sill, T, mats.wall, winC, sill / 2, wallZ, { occluder: true }));
  // other three walls. The +Z wall is the one the viewer looks through:
  // a single-sided plane facing inward, so it is a wall from inside the room
  // and nothing from the camera's side (the dollhouse wall).
  const front = new THREE.Mesh(new THREE.PlaneGeometry(ROOM, H), mats.wall);
  front.rotation.y = Math.PI; front.position.set(0, H / 2, half - T / 2);
  front.receiveShadow = true; front.castShadow = true; front.userData.occluder = true;
  pieces.push(front);
  pieces.push(box(T, H, ROOM, mats.wall, -half, H / 2, 0, { occluder: true }));
  pieces.push(box(T, H, ROOM, mats.wall, half, H / 2, 0, { occluder: true }));
  // skirting
  const sk = mats.paint;
  const frontSk = new THREE.Mesh(new THREE.PlaneGeometry(ROOM, 0.12), sk);
  frontSk.rotation.y = Math.PI; frontSk.position.set(0, 0.06, half - T / 2 - 0.03);
  pieces.push(frontSk);
  pieces.push(box(0.03, 0.12, ROOM, sk, -half + T / 2 + 0.015, 0.06, 0));
  pieces.push(box(0.03, 0.12, ROOM, sk, half - T / 2 - 0.015, 0.06, 0));
  pieces.push(box(half - outerEdge, 0.12, 0.03, sk, -(outerEdge + (half - outerEdge) / 2), 0.06, wallZ + T / 2 + 0.015));
  pieces.push(box(half - outerEdge, 0.12, 0.03, sk, (outerEdge + (half - outerEdge) / 2), 0.06, wallZ + T / 2 + 0.015));
  // ceiling + beams
  // a slab, not a plane: a plane cast no shadow and the sun came through
  // the roof and striped the far wall with the beams
  pieces.push(box(ROOM + 0.4, 0.2, ROOM + 0.4, mats.ceiling, 0, H + 0.1, 0, { occluder: true }));
  for (let i = -Math.floor((half - 0.4) / 1.3); i * 1.3 < half - 0.4; i++) {
    pieces.push(box(0.16, 0.22, ROOM, mats.beam, i * 1.3, H - 0.11, 0));
  }
  for (const p of pieces) root.add(p);

  // window + door frames and glazing
  const frame = mats.paint;
  const glass = mats.glass;
  const fz = wallZ;
  function glazed(cx, y0, y1, w, panesX, panesY) {
    const g = new THREE.Group();
    const hgt = y1 - y0, cy = (y0 + y1) / 2;
    g.add(box(w + 0.1, 0.05, T + 0.04, frame, cx, y0 - 0.025, fz));
    g.add(box(w + 0.1, 0.05, T + 0.04, frame, cx, y1 + 0.025, fz));
    g.add(box(0.05, hgt + 0.1, T + 0.04, frame, cx - w / 2 - 0.025, cy, fz));
    g.add(box(0.05, hgt + 0.1, T + 0.04, frame, cx + w / 2 + 0.025, cy, fz));
    for (let i = 1; i < panesX; i++) g.add(box(0.03, hgt, 0.04, frame, cx - w / 2 + (w / panesX) * i, cy, fz));
    for (let j = 1; j < panesY; j++) g.add(box(w, 0.03, 0.04, frame, cx, y0 + (hgt / panesY) * j, fz));
    const pane = new THREE.Mesh(new THREE.PlaneGeometry(w, hgt), glass);
    pane.position.set(cx, cy, fz); pane.receiveShadow = false; pane.castShadow = false;
    g.add(pane);
    // top-hung: a pivot at the head rail, so the sash can swing out at the bottom
    const pivot = new THREE.Group();
    pivot.position.set(cx, y1, fz);
    g.position.set(-cx, -y1, -fz);
    pivot.add(g);
    pivot.userData.hinge = { axis: "x", open: 0.38, closed: 0 };
    return pivot;
  }
  const sashL = glazed(-winC, sill, head, winW, 2, 3), sashR = glazed(winC, sill, head, winW, 2, 3);
  root.add(sashL); root.add(sashR);
  // door frame
  root.add(box(doorW + 0.12, 0.06, T + 0.04, frame, 0, head + 0.03, fz));
  root.add(box(0.06, head, T + 0.04, frame, -doorW / 2 - 0.03, head / 2, fz));
  root.add(box(0.06, head, T + 0.04, frame, doorW / 2 + 0.03, head / 2, fz));
  // two doors, hinged at the jambs, swung open outward into the garden
  function leaf(sign) {
    const g = new THREE.Group();
    const w = doorW / 2 - 0.02;
    const cx = sign * w / 2; // relative to hinge
    g.add(box(w, 0.1, 0.045, frame, cx, 0.05, 0));
    g.add(box(w, 0.08, 0.045, frame, cx, head - 0.04, 0));
    g.add(box(0.07, head, 0.045, frame, sign * 0.035, head / 2, 0));
    g.add(box(0.07, head, 0.045, frame, sign * (w - 0.035), head / 2, 0));
    // kick panel and glazing bars
    g.add(box(w, 0.5, 0.04, frame, cx, 0.35, 0));
    for (let j = 1; j < 5; j++) g.add(box(w - 0.14, 0.025, 0.03, frame, cx, 0.6 + (head - 0.7) / 5 * j, 0));
    g.add(box(0.025, head - 0.7, 0.03, frame, cx, 0.6 + (head - 0.7) / 2, 0));
    const pane = new THREE.Mesh(new THREE.PlaneGeometry(w - 0.14, head - 0.7), glass);
    pane.position.set(cx, 0.6 + (head - 0.7) / 2, 0); pane.castShadow = false;
    g.add(pane);
    // handle
    g.add(box(0.02, 0.12, 0.03, mats.brass, sign * (w - 0.12), 1.05, 0.03));
    g.position.set(sign * doorW / 2, 0, fz - T / 2);
    g.rotation.y = -sign * 1.85; // swung out
    g.userData.hinge = { axis: "y", open: -sign * 1.85, closed: 0 };
    return g;
  }
  const leafL = leaf(-1), leafR = leaf(1);
  root.add(leafL); root.add(leafR);
  // threshold step
  root.add(box(doorW + 0.3, 0.05, 0.5, mats.stone, 0, 0.025, fz - T / 2 - 0.2, { cast: false }));
  return { doorW, winC, winW, sill, head, leaves: [leafL, leafR], sashes: [sashL, sashR] };
}

function buildBed(root, mats, x, z) {
  // bed against the -X wall, head to the wall, foot toward the room
  const g = new THREE.Group();
  const W = 1.5, L = 2.05, frameH = 0.32;
  g.add(box(W + 0.1, 0.12, L + 0.1, mats.oak, 0, frameH - 0.06, 0, { occluder: true }));
  for (const [dx, dz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) g.add(box(0.08, frameH, 0.08, mats.oak, dx * (W / 2), frameH / 2, dz * (L / 2)));
  g.add(box(W, 0.9, 0.06, mats.oak, 0, 0.75, -L / 2 - 0.02, { occluder: true })); // headboard
  const mattress = box(W, 0.22, L, mats.mattress, 0, frameH + 0.11, 0, { occluder: true });
  g.add(mattress);
  // duvet: slightly rounded box with a fold at the head
  const duvet = new THREE.Mesh(softSlab(W + 0.14, 0.14, L * 0.68, 0.05), mats.duvet);
  duvet.position.set(0, frameH + 0.29, L * 0.16); duvet.castShadow = true; duvet.receiveShadow = true;
  g.add(duvet);
  const throwB = new THREE.Mesh(softSlab(W + 0.18, 0.05, 0.6, 0.03), mats.throwB);
  throwB.position.set(0, frameH + 0.375, L * 0.32); throwB.castShadow = true; throwB.receiveShadow = true;
  g.add(throwB);
  const fold = new THREE.Mesh(new THREE.BoxGeometry(W + 0.14, 0.05, 0.35), mats.duvetFold);
  fold.position.set(0, frameH + 0.36, -L * 0.18); fold.castShadow = true; fold.receiveShadow = true;
  g.add(fold);
  // pillows
  for (const px of [-0.36, 0.36]) {
    const p = new THREE.Mesh(softSlab(0.62, 0.16, 0.42, 0.06), mats.pillow);
    p.position.set(px, frameH + 0.3, -L / 2 + 0.3); p.castShadow = true; p.receiveShadow = true;
    p.rotation.x = -0.18;
    g.add(p);
  }
  // a bedside table with a lamp on each side: a pair, for balance
  for (const side of [1, -1]) {
    const t = new THREE.Group();
    t.add(box(0.45, 0.55, 0.4, mats.oak, 0, 0.275, 0, { occluder: true }));
    t.add(box(0.36, 0.03, 0.3, mats.oakDark, 0, 0.42, 0.06));
    const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.09, 0.05, 16), mats.brass);
    lampBase.position.set(0, 0.575, 0); t.add(lampBase);
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.3, 8), mats.brass);
    stem.position.set(0, 0.73, 0); t.add(stem);
    const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.17, 0.2, 20, 1, true), mats.shade);
    shade.position.set(0, 0.95, 0); shade.castShadow = false; t.add(shade);
    const bulb = new THREE.PointLight(0xffd9a8, 0.9, 4, 2);
    bulb.position.set(0, 0.92, 0); t.add(bulb);
    t.position.set(side * (W / 2 + 0.35), 0, -L / 2 + 0.25);
    g.add(t);
    // side +1 ends up on the door side of the bed once the bed is turned
    (g.userData.lamps = g.userData.lamps || []).push(bulb);
  }
  g.position.set(x, 0, z);
  root.add(g);
  return g;
}

function buildDesk(root, mats, x, z) {
  const g = new THREE.Group();
  const W = 1.4, D = 0.65, H = 0.75;
  g.add(box(W, 0.04, D, mats.oak, 0, H - 0.02, 0, { occluder: true }));
  for (const [dx, dz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) g.add(box(0.05, H - 0.04, 0.05, mats.oakDark, dx * (W / 2 - 0.05), (H - 0.04) / 2, dz * (D / 2 - 0.05)));
  g.add(box(W - 0.2, 0.05, 0.03, mats.oakDark, 0, H - 0.35, -D / 2 + 0.04)); // back rail
  // drawer block
  g.add(box(0.42, H - 0.12, D - 0.08, mats.oak, -W / 2 + 0.26, (H - 0.12) / 2, 0, { occluder: true }));
  for (let i = 0; i < 3; i++) g.add(box(0.03, 0.02, 0.1, mats.brass, -W / 2 + 0.26, 0.15 + i * 0.2, D / 2 - 0.03));
  // laptop
  g.add(box(0.32, 0.015, 0.22, mats.laptop, 0.15, H + 0.0075, 0.02));
  const lid = box(0.32, 0.21, 0.01, mats.laptop, 0.15, H + 0.11, -0.09);
  lid.rotation.x = -0.25; g.add(lid);
  const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.29, 0.18), mats.screen);
  screen.position.set(0.15, H + 0.112, -0.083); screen.rotation.x = -0.25; g.add(screen);
  // books and a mug
  g.add(box(0.16, 0.03, 0.22, mats.bookA, 0.52, H + 0.015, -0.1));
  g.add(box(0.15, 0.03, 0.2, mats.bookB, 0.53, H + 0.045, -0.09));
  const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.035, 0.09, 16), mats.paint);
  mug.position.set(-0.15, H + 0.045, 0.16); mug.castShadow = true; g.add(mug);
  // desk lamp
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.08, 0.02, 16), mats.iron);
  base.position.set(0.55, H + 0.01, 0.12); g.add(base);
  const arm = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.42, 8), mats.iron);
  arm.position.set(0.5, H + 0.2, 0.06); arm.rotation.z = 0.3; arm.rotation.x = 0.3; g.add(arm);
  const head = new THREE.Mesh(new THREE.ConeGeometry(0.07, 0.12, 16, 1, true), mats.iron);
  head.position.set(0.42, H + 0.4, 0.0); head.rotation.z = 1.1; head.rotation.x = 0.4; g.add(head);
  const lamp = new THREE.PointLight(0xfff0d8, 0.6, 2.5, 2);
  lamp.position.set(0.38, H + 0.34, 0.0); g.add(lamp);
  g.userData.lamp = lamp;
  // chair
  const ch = new THREE.Group();
  ch.add(box(0.44, 0.05, 0.44, mats.oak, 0, 0.45, 0, { occluder: true }));
  for (const [dx, dz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) ch.add(box(0.035, 0.43, 0.035, mats.oakDark, dx * 0.19, 0.215, dz * 0.19));
  ch.add(box(0.44, 0.42, 0.03, mats.oak, 0, 0.7, -0.2, { occluder: true }));
  ch.add(box(0.4, 0.05, 0.4, mats.cushion, 0, 0.5, 0));
  ch.position.set(0.1, 0, 0.55); ch.rotation.y = 0.2;
  g.add(ch);
  g.position.set(x, 0, z);
  root.add(g);
  return g;
}

function buildBookshelf(root, mats, x, z) {
  const g = new THREE.Group();
  const W = 1.0, D = 0.3, H = 1.9, T = 0.03;
  g.add(box(T, H, D, mats.oak, -W / 2 + T / 2, H / 2, 0, { occluder: true }));
  g.add(box(T, H, D, mats.oak, W / 2 - T / 2, H / 2, 0, { occluder: true }));
  g.add(box(W, T, D, mats.oak, 0, H - T / 2, 0, { occluder: true }));
  g.add(box(W - 2 * T, H - T, 0.015, mats.oakDark, 0, (H - T) / 2, -D / 2 + 0.008)); // back panel
  const r = rnd(77);
  const spines = [mats.bookA, mats.bookB, mats.paint, mats.cushion, mats.iron, mats.throwB];
  const shelves = 5;
  for (let s = 0; s < shelves; s++) {
    const y = 0.06 + s * ((H - 0.12) / shelves);
    g.add(box(W - 2 * T, T, D - 0.02, mats.oak, 0, y, 0.01, { occluder: true }));
    // a row of books, leaning a little at the end, with a gap or two
    let bx = -W / 2 + T + 0.03;
    while (bx < W / 2 - T - 0.08) {
      const bw = 0.025 + r() * 0.035, bh = 0.17 + r() * 0.1, bd = 0.16 + r() * 0.06;
      if (r() < 0.12) { bx += 0.06; continue; }
      const b = box(bw, bh, bd, spines[Math.floor(r() * spines.length)], bx + bw / 2, y + T / 2 + bh / 2, 0.02);
      if (r() < 0.1) b.rotation.z = -0.12;
      g.add(b);
      bx += bw + 0.004;
    }
  }
  // a plant on top
  const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.055, 0.12, 14), mats.paint);
  pot.position.set(0.3, H + 0.06, 0); pot.castShadow = true; g.add(pot);
  const leaves = new THREE.Mesh(new THREE.SphereGeometry(0.13, 10, 8), mats.leafA);
  leaves.position.set(0.3, H + 0.2, 0); leaves.scale.set(1, 0.7, 1); leaves.castShadow = true; g.add(leaves);
  g.position.set(x, 0, z);
  root.add(g);
  return g;
}

/* A planar mirror: the scene is rendered again from the camera reflected
 * through the mirror's plane, with the near plane tilted onto the mirror so
 * nothing behind the glass leaks in, and that picture is projected onto the
 * door. The same construction as three's Reflector, which is not vendored
 * here. One extra scene render per frame while the camera can see it. */
function makeMirror(w, h) {
  const rt = new THREE.WebGLRenderTarget(384, 576);
  const mat = new THREE.ShaderMaterial({
    uniforms: {
      tDiffuse: { value: rt.texture },
      textureMatrix: { value: new THREE.Matrix4() },
      tint: { value: new THREE.Color(0xe4ecf0) },
    },
    vertexShader: `uniform mat4 textureMatrix; varying vec4 vUv;
      void main(){ vUv = textureMatrix * modelMatrix * vec4(position, 1.0);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform sampler2D tDiffuse; uniform vec3 tint; varying vec4 vUv;
      void main(){ vec4 c = texture2DProj(tDiffuse, vUv);
        gl_FragColor = vec4(c.rgb * tint, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment> }`,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
  mesh.userData.rt = rt;   // so the vessel can read what the mirror shows
  const plane = new THREE.Plane(), normal = new THREE.Vector3(), mirrorPos = new THREE.Vector3(),
    camPos = new THREE.Vector3(), rot = new THREE.Matrix4(), lookAt = new THREE.Vector3(),
    clip = new THREE.Vector4(), view = new THREE.Vector3(), target = new THREE.Vector3(), q = new THREE.Vector4();
  const vcam = new THREE.PerspectiveCamera();
  mesh.userData.mirror = true;
  mesh.userData.render = function (renderer, scene, camera) {
    mirrorPos.setFromMatrixPosition(mesh.matrixWorld);
    camPos.setFromMatrixPosition(camera.matrixWorld);
    rot.extractRotation(mesh.matrixWorld);
    normal.set(0, 0, 1).applyMatrix4(rot);
    view.subVectors(mirrorPos, camPos);
    if (view.dot(normal) > 0) return;               // the camera is behind the glass
    if (view.length() > 10) return;                  // too far to matter
    view.reflect(normal).negate().add(mirrorPos);
    rot.extractRotation(camera.matrixWorld);
    lookAt.set(0, 0, -1).applyMatrix4(rot).add(camPos);
    target.subVectors(mirrorPos, lookAt).reflect(normal).negate().add(mirrorPos);
    vcam.position.copy(view);
    vcam.up.set(0, 1, 0).applyMatrix4(rot).reflect(normal);
    vcam.lookAt(target);
    vcam.far = camera.far;
    vcam.updateMatrixWorld();
    vcam.projectionMatrix.copy(camera.projectionMatrix);
    const tm = mat.uniforms.textureMatrix.value;
    tm.set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1);
    tm.multiply(vcam.projectionMatrix).multiply(vcam.matrixWorldInverse);
    // oblique near plane on the mirror's surface
    plane.setFromNormalAndCoplanarPoint(normal, mirrorPos).applyMatrix4(vcam.matrixWorldInverse);
    clip.set(plane.normal.x, plane.normal.y, plane.normal.z, plane.constant);
    const pm = vcam.projectionMatrix;
    q.x = (Math.sign(clip.x) + pm.elements[8]) / pm.elements[0];
    q.y = (Math.sign(clip.y) + pm.elements[9]) / pm.elements[5];
    q.z = -1.0;
    q.w = (1.0 + pm.elements[10]) / pm.elements[14];
    clip.multiplyScalar(2.0 / clip.dot(q));
    pm.elements[2] = clip.x; pm.elements[6] = clip.y; pm.elements[10] = clip.z + 1.0 - 0.003; pm.elements[14] = clip.w;
    // render the reflection
    const prevRT = renderer.getRenderTarget();
    const prevXR = renderer.xr.enabled, prevShadow = renderer.shadowMap.autoUpdate;
    const prevVisible = mesh.visible;
    try {
      mesh.visible = false;
      renderer.xr.enabled = false; renderer.shadowMap.autoUpdate = false;
      renderer.setRenderTarget(rt);
      renderer.state.buffers.depth.setMask(true);
      if (renderer.autoClear === false) renderer.clear();
      renderer.render(scene, vcam);
    } finally {
      mesh.visible = prevVisible;
      renderer.xr.enabled = prevXR; renderer.shadowMap.autoUpdate = prevShadow;
      renderer.setRenderTarget(prevRT);
    }
  };
  return mesh;
}

function buildWardrobe(root, mats, x, z, mirrors) {
  const g = new THREE.Group();
  const W = 1.0, D = 0.6, H = 2.0, T = 0.03;
  g.add(box(W, 0.08, D, mats.oakDark, 0, 0.04, 0, { occluder: true }));          // plinth
  g.add(box(T, H, D, mats.oak, -W / 2 + T / 2, H / 2, 0, { occluder: true }));
  g.add(box(T, H, D, mats.oak, W / 2 - T / 2, H / 2, 0, { occluder: true }));
  g.add(box(W, T, D, mats.oak, 0, H - T / 2, 0, { occluder: true }));
  g.add(box(W - 2 * T, H, 0.015, mats.oakDark, 0, H / 2, -D / 2 + 0.008));        // back
  g.add(box(W + 0.06, 0.05, D + 0.04, mats.oak, 0, H + 0.025, 0.01));              // cornice
  // inside: a rail and a few things hanging on it, seen when the doors open
  const rail = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, W - 0.1, 8), mats.brass);
  rail.rotation.z = Math.PI / 2; rail.position.set(0, H - 0.25, 0);
  g.add(rail);
  const cloth = [0x6b7b9c, 0xb9455c, 0xe8e2d0, 0x3a5a3f, 0x5a4a78];
  for (let i = 0; i < 5; i++) {
    const hanger = new THREE.Mesh(new THREE.TorusGeometry(0.03, 0.005, 6, 12), mats.brass);
    hanger.position.set(-0.32 + i * 0.16, H - 0.25, 0); g.add(hanger);
    const top = box(0.2, 0.06, 0.05, new THREE.MeshStandardMaterial({ color: cloth[i], roughness: 0.9 }), -0.32 + i * 0.16, H - 0.33, 0);
    g.add(top);
    g.add(box(0.2, 0.7, 0.04, top.material, -0.32 + i * 0.16, H - 0.7, 0));
  }
  // two doors hinged at the outer edges, a hair proud of the carcass
  const dw = (W - 2 * T) / 2 - 0.005, dh = H - 0.1;
  g.userData.doors = [];
  for (const s of [-1, 1]) {
    const pivot = new THREE.Group();
    pivot.position.set(s * (W / 2 - T), 0, D / 2 - T / 2 + 0.004);
    const cx = -s * dw / 2;
    pivot.add(box(dw, dh, T, mats.oak, cx, 0.08 + dh / 2, 0, { occluder: true }));
    const handle = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.12, 8), mats.brass);
    handle.position.set(-s * (dw - 0.06), 1.0, T / 2 + 0.015); pivot.add(handle);
    if (s === -1) {
      // the mirror on the left door (the one nearer the room's middle)
      const m = makeMirror(dw - 0.08, dh - 0.16);
      m.position.set(cx, 0.08 + dh / 2, T / 2 + 0.006);
      pivot.add(m);
      pivot.add(box(dw - 0.05, dh - 0.13, 0.008, mats.brass, cx, 0.08 + dh / 2, T / 2 + 0.001));
      mirrors.push(m);
    }
    pivot.userData.hinge = { axis: "y", open: -s * 1.75, closed: 0 };
    g.add(pivot);
    g.userData.doors.push(pivot);
  }
  g.position.set(x, 0, z);
  root.add(g);
  return g;
}

/* ---------- the garden ---------- */

function grassField(root, mats, count, area, seed) {
  // tapered blades: a thin triangle-ish strip, 3 segments, coloured base to
  // tip in the shader, swaying on a time uniform
  const r = rnd(seed);
  const geo = new THREE.PlaneGeometry(0.045, 0.32, 1, 3);
  geo.translate(0, 0.16, 0);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const y = pos.getY(i); const t = y / 0.32;
    pos.setX(i, pos.getX(i) * (1 - t * 0.85));
    pos.setZ(i, Math.sin(t * 1.4) * 0.05);
  }
  geo.computeVertexNormals();
  const mat = mats.grassBlade;
  const mesh = new THREE.InstancedMesh(geo, mat, count);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  const e = new THREE.Euler();
  let placed = 0;
  for (let i = 0; i < count; i++) {
    const x = area.x0 + r() * (area.x1 - area.x0);
    const z = area.z0 + r() * (area.z1 - area.z0);
    if (area.skip && area.skip(x, z)) continue;
    p.set(x, 0, z);
    e.set((r() - 0.5) * 0.3, r() * Math.PI * 2, (r() - 0.5) * 0.3);
    q.setFromEuler(e);
    const sc = 0.7 + r() * 0.7;
    s.set(sc, sc, sc);
    m.compose(p, q, s);
    mesh.setMatrixAt(placed++, m);
  }
  mesh.count = placed;
  mesh.instanceMatrix.needsUpdate = true;
  mesh.castShadow = false; mesh.receiveShadow = true;
  mesh.frustumCulled = false;
  root.add(mesh);
  return mesh;
}

function makeGrassMaterial(uniforms) {
  const mat = new THREE.MeshStandardMaterial({ color: 0x6fa63a, roughness: 0.9, side: THREE.DoubleSide });
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = uniforms.time;
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nuniform float uTime;\nvarying float vTip;")
      .replace("#include <begin_vertex>",
        `#include <begin_vertex>
        vTip = clamp(position.y / 0.32, 0.0, 1.0);
        vec4 wp = instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
        float sway = sin(uTime * 1.6 + wp.x * 0.9 + wp.z * 1.3) * 0.5 + sin(uTime * 2.7 + wp.z * 2.1) * 0.25;
        transformed.x += sway * 0.05 * vTip * vTip;
        transformed.z += sway * 0.03 * vTip * vTip;`);
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vTip;")
      .replace("#include <color_fragment>",
        `#include <color_fragment>
        diffuseColor.rgb = mix(vec3(0.16, 0.30, 0.08), vec3(0.55, 0.78, 0.28), vTip);`);
  };
  return mat;
}

function flowerBed(root, mats, count, area, seed) {
  const r = rnd(seed);
  const petals = new THREE.CircleGeometry(0.035, 6);
  petals.rotateX(-Math.PI / 2);
  petals.translate(0, 0.22, 0);
  const stem = new THREE.CylinderGeometry(0.004, 0.006, 0.22, 5);
  stem.translate(0, 0.11, 0);
  const palette = [0xf06f9a, 0xffe066, 0xffffff, 0xff8c5a, 0xc98bff];
  const heads = [];
  for (const c of palette) heads.push(new THREE.InstancedMesh(petals, new THREE.MeshStandardMaterial({ color: c, roughness: 0.7, side: THREE.DoubleSide }), Math.ceil(count / palette.length)));
  const stems = new THREE.InstancedMesh(stem, new THREE.MeshStandardMaterial({ color: 0x3f6a22, roughness: 0.9 }), count);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(1, 1, 1), p = new THREE.Vector3();
  const e = new THREE.Euler();
  const per = new Array(palette.length).fill(0);
  for (let i = 0; i < count; i++) {
    const x = area.x0 + r() * (area.x1 - area.x0), z = area.z0 + r() * (area.z1 - area.z0);
    p.set(x, 0, z); e.set((r() - 0.5) * 0.4, r() * 6.28, (r() - 0.5) * 0.4); q.setFromEuler(e);
    const sc = 0.8 + r() * 0.6; s.set(sc, sc, sc);
    m.compose(p, q, s);
    stems.setMatrixAt(i, m);
    const k = i % palette.length;
    heads[k].setMatrixAt(per[k]++, m);
  }
  stems.instanceMatrix.needsUpdate = true;
  heads.forEach((h, k) => { h.count = per[k]; h.instanceMatrix.needsUpdate = true; h.castShadow = true; root.add(h); });
  stems.castShadow = false;
  root.add(stems);
}

/* A tree grown by recursion: each branch spawns children part-way along
 * itself, shorter and thinner, fanned out and lifted toward the light; the
 * branches merge into one mesh, and the leaves are cards of painted leaf
 * clusters, instanced, hung from the outer branches. */
function tree(root, mats, x, z, seed, size = 1, obstacles = null) {
  const r = rnd(seed);
  const g = new THREE.Group();
  const parts = [];
  const leafAt = [];
  const up = new THREE.Vector3(0, 1, 0);
  function branch(origin, dir, len, rad, depth) {
    const end = origin.clone().addScaledVector(dir, len);
    const geo = new THREE.CylinderGeometry(rad * (depth >= 3 ? 0.15 : 0.55), rad, len, depth === 0 ? 10 : 6, 1);
    geo.translate(0, len / 2, 0);
    const q = new THREE.Quaternion().setFromUnitVectors(up, dir);
    geo.applyQuaternion(q);
    geo.translate(origin.x, origin.y, origin.z);
    parts.push(geo);
    if (depth >= 3 || len < 0.35 * size) {
      const n = 2 + Math.floor(r() * 3);
      for (let k = 0; k < n; k++) leafAt.push(origin.clone().lerp(end, 0.4 + r() * 0.7));
      return;
    }
    const kids = depth === 0 ? 3 + Math.floor(r() * 2) : 2 + Math.floor(r() * 2);
    for (let k = 0; k < kids; k++) {
      const at = depth === 0 ? 0.55 + r() * 0.4 : 0.45 + r() * 0.55;
      const o = origin.clone().lerp(end, at);
      // fan out around the parent, then lift toward the sky
      const side = new THREE.Vector3(r() - 0.5, r() - 0.5, r() - 0.5).cross(dir).normalize();
      const spread = 0.55 + r() * 0.5;
      const d = dir.clone().multiplyScalar(Math.cos(spread)).addScaledVector(side, Math.sin(spread));
      d.y += 0.35 + r() * 0.3; d.normalize();
      branch(o, d, len * (0.58 + r() * 0.14), rad * 0.55, depth + 1);
    }
    if (depth > 0) {
      // the branch itself continues past its children, thinner
      const d = dir.clone(); d.y += 0.25; d.normalize();
      branch(end, d, len * 0.5, rad * 0.5, depth + 1);
    } else {
      // the trunk's own tip
      const d = new THREE.Vector3((r() - 0.5) * 0.4, 1, (r() - 0.5) * 0.4).normalize();
      branch(end, d, len * 0.55, rad * 0.5, 1);
    }
  }
  const trunkH = (1.6 + r() * 0.8) * size;
  const lean = new THREE.Vector3((r() - 0.5) * 0.16, 1, (r() - 0.5) * 0.16).normalize();
  branch(new THREE.Vector3(0, -0.05, 0), lean, trunkH, 0.17 * size, 0);
  const wood = new THREE.Mesh(mergeGeometries(parts, false), mats.bark);
  wood.castShadow = true; wood.receiveShadow = true;
  g.add(wood);
  // leaves
  const card = new THREE.PlaneGeometry(0.55 * size, 0.55 * size);
  const leaves = new THREE.InstancedMesh(card, mats.leafCard, leafAt.length * 2);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), e = new THREE.Euler();
  const col = new THREE.Color();
  let i = 0;
  for (const p of leafAt) {
    for (let k = 0; k < 2; k++) {
      e.set((r() - 0.5) * 1.2, r() * 6.28, (r() - 0.5) * 1.2); q.setFromEuler(e);
      const sc = 0.8 + r() * 0.6; s.set(sc, sc, sc);
      m.compose(p, q, s); leaves.setMatrixAt(i, m);
      col.setHSL(0.26 + (r() - 0.5) * 0.05, 0.5 + r() * 0.2, 0.32 + r() * 0.16);
      leaves.setColorAt(i, col);
      i++;
    }
  }
  leaves.count = i;
  leaves.instanceMatrix.needsUpdate = true;
  if (leaves.instanceColor) leaves.instanceColor.needsUpdate = true;
  leaves.castShadow = true; leaves.receiveShadow = true;
  leaves.frustumCulled = false;
  g.add(leaves);
  g.position.set(x, 0, z);
  g.rotation.y = r() * 6.28;
  root.add(g);
  if (obstacles) obstacles.push({ x, z, r: 0.17 * size + 0.28 });
  return g;
}

function makeLeafMaterial(uniforms) {
  const mat = new THREE.MeshStandardMaterial({ map: leafCluster(), alphaTest: 0.5, side: THREE.DoubleSide, roughness: 0.85 });
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = uniforms.time;
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nuniform float uTime;")
      .replace("#include <begin_vertex>",
        `#include <begin_vertex>
        vec4 wp = instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0);
        float sway = sin(uTime * 1.3 + wp.x * 0.7 + wp.y * 1.1) * 0.02 + sin(uTime * 3.1 + wp.z * 1.7) * 0.01;
        transformed.x += sway; transformed.z += sway * 0.6;`);
  };
  return mat;
}

function hedge(root, mats, x0, x1, z, seed) {
  const r = rnd(seed);
  for (let x = x0; x <= x1; x += 0.55) {
    const geo = new THREE.IcosahedronGeometry(0.45 + r() * 0.15, 1);
    const gp = geo.attributes.position;
    for (let i = 0; i < gp.count; i++) gp.setXYZ(i, gp.getX(i) * (1 + (r() - 0.5) * 0.3), gp.getY(i) * 1.2, gp.getZ(i) * (1 + (r() - 0.5) * 0.3));
    geo.computeVertexNormals();
    const m = new THREE.Mesh(geo, mats.leafB);
    m.position.set(x, 0.45, z + (r() - 0.5) * 0.2); m.castShadow = true; m.receiveShadow = true;
    root.add(m);
  }
}

function skyDome(root) {
  // 50 m: the camera's far plane is 80 m and it can stand 20 m out in the
  // garden; a 70 m dome was clipped to black from there.
  const geo = new THREE.SphereGeometry(50, 32, 16);
  const mat = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: {
      sunDir: { value: new THREE.Vector3(0, 1, 0) },
      moonDir: { value: new THREE.Vector3(0, -1, 0) },
      day: { value: 1 },
    },
    vertexShader: `varying vec3 vDir; void main(){ vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `varying vec3 vDir; uniform vec3 sunDir; uniform vec3 moonDir; uniform float day;
      float hash(vec3 p){ p = fract(p * 0.3183099 + vec3(0.1, 0.2, 0.3)); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
      void main(){
        float h = clamp(vDir.y, -0.1, 1.0);
        vec3 zenithD = vec3(0.30, 0.52, 0.86), horizonD = vec3(0.82, 0.88, 0.94);
        vec3 zenithN = vec3(0.015, 0.02, 0.06), horizonN = vec3(0.05, 0.06, 0.12);
        float t = pow(max(h, 0.0), 0.55);
        vec3 dayCol = mix(horizonD, zenithD, t);
        vec3 nightCol = mix(horizonN, zenithN, t);
        // sunset: the horizon near the sun goes orange while the sun is low
        float s = max(dot(vDir, sunDir), 0.0);
        float low = 1.0 - smoothstep(0.0, 0.35, sunDir.y);
        float dusk = smoothstep(-0.15, 0.1, sunDir.y) * low;
        dayCol = mix(dayCol, vec3(0.98, 0.55, 0.28), dusk * pow(s, 3.0) * (1.0 - t) * 0.9);
        dayCol = mix(dayCol, vec3(0.95, 0.72, 0.5), dusk * (1.0 - t) * 0.35);
        vec3 col = mix(nightCol, dayCol, day);
        // stars
        vec3 sp = vDir * 700.0;
        vec3 cell = floor(sp);
        float st = hash(cell);
        float pt = length(fract(sp) - 0.5);
        float star = step(0.9975, st) * (0.4 + 0.6 * hash(cell + 7.0)) * smoothstep(0.42, 0.08, pt);
        col += vec3(0.9, 0.93, 1.0) * star * (1.0 - day) * smoothstep(0.0, 0.15, vDir.y);
        // sun
        // the sun: a disc about 2.5 degrees wide with a wide glow -- the real
        // half degree is a dot nobody would notice through a doorway
        float sunDisc = smoothstep(0.9988, 0.9993, s);
        // the disc is warmer than the sky around it and the glow is kept
        // narrow, or the whole horizon saturates to white and no disc shows
        col = mix(col, vec3(1.0, 0.88, 0.55), sunDisc * smoothstep(-0.1, 0.02, sunDir.y));
        col += vec3(1.0, 0.85, 0.5) * (pow(s, 60.0) * 0.35 + pow(s, 10.0) * 0.06) * smoothstep(-0.1, 0.02, sunDir.y);
        // moon: a disc with a soft halo
        float mo = max(dot(vDir, moonDir), 0.0);
        float moonDisc = smoothstep(0.99905, 0.99935, mo);
        // a shadowed limb so it reads as a moon and not a coin
        float limb = smoothstep(0.9990, 0.9996, max(dot(vDir, normalize(moonDir + vec3(0.02, 0.006, 0.0))), 0.0));
        col += vec3(0.92, 0.94, 1.0) * (moonDisc * (0.55 + 0.6 * limb) + pow(mo, 120.0) * 0.16) * (1.0 - day * 0.9) * smoothstep(-0.05, 0.03, moonDir.y);
        if (vDir.y < 0.0) col = mix(col, mix(vec3(0.03, 0.04, 0.03), vec3(0.36, 0.46, 0.26), day), clamp(-vDir.y * 8.0, 0.0, 1.0));
        gl_FragColor = vec4(col, 1.0);
      }`,
  });
  const m = new THREE.Mesh(geo, mat);
  m.frustumCulled = false;
  root.add(m);
  return m;
}

/* Where the real sun is. Her house stands in the UK (HOME_LAT/LON); the
 * solar position comes from the date and the local clock by the NOAA
 * equations (declination, equation of time, hour angle), so sunrise and
 * sunset fall at their real times and the sun really does come up in the
 * east and go down in the west. East is -X, south is -Z (the garden side),
 * west is +X.
 *
 * One deliberate lie: the HEIGHT is compressed so that today's noon sun sits
 * at PEAK_ELEV degrees. Her camera rides behind her looking slightly down and
 * frames only ~11 degrees above the horizon; a real 40-degree September sun
 * would never be in anyone's frame. Rise and set are exact (elevation 0 is
 * elevation 0 either way). The moon is kept opposite the sun. */
export const HOME_LAT = 51.5, HOME_LON = -0.13;
const PEAK_ELEV = 9;
export function solar(date) {
  const d = date || new Date();
  const start = new Date(d.getFullYear(), 0, 0);
  const doy = Math.floor((d - start) / 86400000);
  const hours = d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;
  const g = 2 * Math.PI / 365 * (doy - 1 + (hours - 12) / 24);
  const eqtime = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g)
    - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  const decl = 0.006918 - 0.399912 * Math.cos(g) + 0.070257 * Math.sin(g) - 0.006758 * Math.cos(2 * g)
    + 0.000907 * Math.sin(2 * g) - 0.002697 * Math.cos(3 * g) + 0.00148 * Math.sin(3 * g);
  const tz = -d.getTimezoneOffset() / 60;
  const offset = eqtime + 4 * HOME_LON - 60 * tz;
  const tst = hours * 60 + offset;
  const ha = (tst / 4 - 180) * Math.PI / 180;
  const lat = HOME_LAT * Math.PI / 180;
  const cosZen = Math.sin(lat) * Math.sin(decl) + Math.cos(lat) * Math.cos(decl) * Math.cos(ha);
  const zen = Math.acos(Math.max(-1, Math.min(1, cosZen)));
  const elev = Math.PI / 2 - zen;
  // azimuth clockwise from north
  let az = Math.acos(Math.max(-1, Math.min(1, (Math.sin(decl) - Math.sin(lat) * cosZen) / (Math.cos(lat) * Math.sin(zen) || 1e-9))));
  if (ha > 0) az = 2 * Math.PI - az;
  const peak = Math.PI / 2 - Math.abs(lat - decl); // today's noon elevation
  // sunrise/sunset hour angle, then local clock times, for the record
  const cosHa0 = (Math.cos(90.833 * Math.PI / 180) / (Math.cos(lat) * Math.cos(decl))) - Math.tan(lat) * Math.tan(decl);
  const ha0 = Math.acos(Math.max(-1, Math.min(1, cosHa0))) * 180 / Math.PI;
  const rise = (720 - 4 * (HOME_LON + ha0) - eqtime) / 60 + tz;
  const set = (720 - 4 * (HOME_LON - ha0) - eqtime) / 60 + tz;
  return { elev, az, peak, rise, set, hours };
}
export function sunAt(hoursOrDate) {
  let d;
  if (hoursOrDate instanceof Date) d = hoursOrDate;
  else { d = new Date(); const h = Number(hoursOrDate); if (Number.isFinite(h)) { d.setHours(Math.floor(h), Math.round((h % 1) * 60), 0, 0); } }
  const s = solar(d);
  const elev = s.elev * (PEAK_ELEV * Math.PI / 180) / Math.max(0.05, s.peak);
  const hx = -Math.sin(s.az), hz = Math.cos(s.az);
  const c = Math.cos(elev);
  const sun = new THREE.Vector3(hx * c, Math.sin(elev), hz * c).normalize();
  const moon = new THREE.Vector3(-hx * c, -Math.sin(elev) * 0.9 + 0.04, -hz * c).normalize();
  return { sun, moon, rise: s.rise, set: s.set };
}

/* ---------- the ground she can walk on ---------- */

/* Rectangles she may stand in: the clear part of the room (bed to the -X
 * wall, desk to +X), the doorway, and the garden. A route between the room
 * and the garden goes through the door. */
function makeGround(ROOM) {
  const half = ROOM / 2;
  const rects = {
    room: [
      // the front strip by the door and windows, short of the bookshelf
      { x0: -(half - 0.35), x1: half - 0.6, z0: -(half - 0.35), z1: 0.05 },
      // the middle of the room, between the bed's foot and the desk
      { x0: -0.5, x1: 1.62, z0: -0.4, z1: half - 0.35 },
      // the strip past the bed's foot end, along the back wall
      { x0: -(half - 0.35), x1: -0.5, z0: 2.2, z1: half - 0.35 },
    ],
    door: [{ x0: -0.8, x1: 0.8, z0: -(half + 0.75), z1: -(half - 0.35) }],
    garden: [{ x0: -7, x1: 7, z0: -(half + 13), z1: -(half + 0.75) }],
  };
  const all = [...rects.room, ...rects.door, ...rects.garden];
  const inRect = (r, x, z) => x >= r.x0 && x <= r.x1 && z >= r.z0 && z <= r.z1;
  function region(x, z) {
    for (const k of ["room", "door", "garden"]) for (const r of rects[k]) if (inRect(r, x, z)) return k;
    return null;
  }
  /* Solid things: round footprints she may not stand in (trunks, the
   * bedside table, the plinth). Filled by the builders below. */
  const obstacles = [];
  function pushOut(pt) {
    for (let k = 0; k < 3; k++) {
      let moved = false;
      for (const o of obstacles) {
        const dx = pt.x - o.x, dz = pt.z - o.z;
        const d = Math.hypot(dx, dz);
        if (d >= o.r) continue;
        const nx = d > 1e-6 ? dx / d : 1, nz = d > 1e-6 ? dz / d : 0;
        pt.x = o.x + nx * o.r; pt.z = o.z + nz * o.r; moved = true;
      }
      if (!moved) break;
    }
    return pt;
  }
  function clamp(x, z) {
    let best = null, bd = Infinity;
    for (const r of all) {
      const cx = Math.max(r.x0, Math.min(r.x1, x)), cz = Math.max(r.z0, Math.min(r.z1, z));
      const d = Math.hypot(cx - x, cz - z);
      if (d < bd) { bd = d; best = { x: cx, z: cz }; }
    }
    return pushOut(best);
  }
  // A room is a union of floor rectangles, not one convex open space.
  // Check the whole segment against that union and every furniture footprint.
  function clearSegment(a, b) {
    const dx = b.x - a.x, dz = b.z - a.z;
    const spans = [];
    for (const r of all) {
      let lo = 0, hi = 1;
      for (const [v, d, min, max] of [[a.x, dx, r.x0, r.x1], [a.z, dz, r.z0, r.z1]]) {
        if (Math.abs(d) < 1e-10) { if (v < min || v > max) hi = -1; }
        else { const t0 = (min-v)/d, t1 = (max-v)/d;
          lo = Math.max(lo, Math.min(t0,t1)); hi = Math.min(hi, Math.max(t0,t1)); }
      }
      if (lo <= hi) spans.push([lo,hi]);
    }
    spans.sort((x,y)=>x[0]-y[0]);
    let covered = 0;
    for (const [lo,hi] of spans) { if (lo > covered+1e-8) return false; covered = Math.max(covered,hi); }
    if (covered < 1-1e-8) return false;
    const length2 = dx*dx+dz*dz;
    return obstacles.every(o => {
      const t = length2 ? Math.max(0,Math.min(1,((o.x-a.x)*dx+(o.z-a.z)*dz)/length2)) : 0;
      return Math.hypot(a.x+t*dx-o.x,a.z+t*dz-o.z) >= o.r-1e-8;
    });
  }
  function route(from, to) {
    if (clearSegment(from,to)) return [];
    const candidates = [];
    // Interior corners allow the moving body to turn before a floor boundary.
    for (const r of all) for (const x of [r.x0+0.06,r.x1-0.06])
      for (const z of [r.z0+0.06,r.z1-0.06]) candidates.push({x,z});
    for (const o of obstacles) for (let i=0;i<16;i++) {
      const angle=i*Math.PI/8;
      candidates.push({x:o.x+Math.cos(angle)*(o.r+0.12),z:o.z+Math.sin(angle)*(o.r+0.12)});
    }
    const nodes=[from,to,...candidates.filter(p=>region(p.x,p.z)
      && obstacles.every(o=>Math.hypot(p.x-o.x,p.z-o.z)>=o.r))];
    const costs=nodes.map(()=>Infinity), prev=nodes.map(()=>-1), visited=new Set();
    costs[0]=0;
    while (visited.size<nodes.length) {
      let u=-1;
      for(let i=0;i<nodes.length;i++) if(!visited.has(i) && Number.isFinite(costs[i])
        && (u<0 || costs[i]<costs[u])) u=i;
      if(u<0) break;
      if(u===1) {
        const path=[];
        for(let k=prev[1];k>0;k=prev[k]) path.unshift(nodes[k]);
        return path;
      }
      visited.add(u);
      for(let v=0;v<nodes.length;v++) if(!visited.has(v) && clearSegment(nodes[u],nodes[v])) {
        const cost=costs[u]+Math.hypot(nodes[v].x-nodes[u].x,nodes[v].z-nodes[u].z);
        if(cost<costs[v]) { costs[v]=cost; prev[v]=u; }
      }
    }
    // No route was found. Do not invent a direct path through blocked floor.
    return null;
  }
  function _random(kind) {
    const list = rects[kind] || rects.room;
    const r = list[Math.floor(Math.random() * list.length)];
    return { x: r.x0 + Math.random() * (r.x1 - r.x0), z: r.z0 + Math.random() * (r.z1 - r.z0) };
  }
  function random(kind) { return pushOut(_random(kind)); }
  return { rects, region, clamp, route, random, obstacles };
}

/* ---------- entry ---------- */

/**
 * Build her home into `scene`. Returns { update(dt), sun, ceilingHeight }.
 * `ROOM` is the room's inner width in metres (the existing floor size).
 */
export function buildHome(scene, ROOM, opts = {}) {
  const H = 2.75;
  const root = new THREE.Group();
  root.name = "home";
  const uniforms = { time: { value: 0 } };

  const mats = {
    floor: new THREE.MeshStandardMaterial({ map: woodPlanks(), roughness: 0.55, metalness: 0.02 }),
    wall: new THREE.MeshStandardMaterial({ map: plaster(), roughness: 0.95 }),
    ceiling: new THREE.MeshStandardMaterial({ color: 0xf4f0e8, roughness: 0.95 }),
    beam: new THREE.MeshStandardMaterial({ map: woodGrain(4, [110, 74, 44]), roughness: 0.8 }),
    paint: new THREE.MeshStandardMaterial({ color: 0xf6f3ec, roughness: 0.6 }),
    glass: new THREE.MeshPhysicalMaterial({ color: 0xdfeeff, transparent: true, opacity: 0.16, roughness: 0.05, metalness: 0, side: THREE.DoubleSide, depthWrite: false }),
    oak: new THREE.MeshStandardMaterial({ map: woodGrain(3), roughness: 0.6 }),
    oakDark: new THREE.MeshStandardMaterial({ map: woodGrain(8, [96, 62, 36]), roughness: 0.65 }),
    mattress: new THREE.MeshStandardMaterial({ map: linen(5, [228, 224, 214]), roughness: 0.95 }),
    duvet: new THREE.MeshStandardMaterial({ map: linen(6, [236, 233, 226]), roughness: 0.95 }),
    duvetFold: new THREE.MeshStandardMaterial({ map: linen(7, [224, 214, 200]), roughness: 0.95 }),
    pillow: new THREE.MeshStandardMaterial({ map: linen(8, [244, 242, 238]), roughness: 0.95 }),
    throwB: new THREE.MeshStandardMaterial({ map: linen(12, [150, 168, 190]), roughness: 1.0 }),
    cushion: new THREE.MeshStandardMaterial({ color: 0x7d8c6b, roughness: 0.95 }),
    rug: new THREE.MeshStandardMaterial({ map: rugTex(), roughness: 1.0 }),
    brass: new THREE.MeshStandardMaterial({ color: 0xc9a24a, roughness: 0.35, metalness: 0.8 }),
    iron: new THREE.MeshStandardMaterial({ color: 0x2a2a2e, roughness: 0.5, metalness: 0.7 }),
    shade: new THREE.MeshStandardMaterial({ color: 0xf3e2c4, roughness: 0.9, side: THREE.DoubleSide, emissive: 0xffd9a8, emissiveIntensity: 0.35 }),
    laptop: new THREE.MeshStandardMaterial({ color: 0xb9bcc2, roughness: 0.4, metalness: 0.6 }),
    screen: new THREE.MeshStandardMaterial({ color: 0x0a0d16, emissive: 0x233a5c, emissiveIntensity: 0.6, roughness: 0.3 }),
    bookA: new THREE.MeshStandardMaterial({ color: 0x7a3b2e, roughness: 0.8 }),
    bookB: new THREE.MeshStandardMaterial({ color: 0x2f4f6a, roughness: 0.8 }),
    stone: new THREE.MeshStandardMaterial({ map: stoneTex(), roughness: 0.9 }),
    lawn: new THREE.MeshStandardMaterial({ map: lawn(), roughness: 1.0 }),
    grassBlade: makeGrassMaterial(uniforms),
    bark: new THREE.MeshStandardMaterial({ map: barkTex(), roughness: 0.95 }),
    leafA: new THREE.MeshStandardMaterial({ color: 0x4f8a2f, roughness: 0.9 }),
    leafB: new THREE.MeshStandardMaterial({ color: 0x3a6a24, roughness: 0.9 }),
    leafCard: makeLeafMaterial(uniforms),
    roof: new THREE.MeshStandardMaterial({ color: 0x4a3f3a, roughness: 0.95 }),
    soil: new THREE.MeshStandardMaterial({ color: 0x4a3626, roughness: 1.0 }),
  };

  // floor (replaces the dark plane): planks
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(ROOM, ROOM), mats.floor);
  floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; floor.userData.occluder = true;
  root.add(floor);
  const rug = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 1.8), mats.rug);
  rug.rotation.x = -Math.PI / 2; rug.position.set(0.3, 0.006, -0.3); rug.receiveShadow = true;
  root.add(rug);

  const walk = makeGround(ROOM);
  const open = buildWalls(root, ROOM, H, mats);
  /* Feng shui, the practical parts.
   *  - The bed is in the command position: its head on the solid -X wall
   *    (no window there), the door across the room on the diagonal, never in
   *    line with the bed and never behind the head. It sat with its head on
   *    the door-and-window wall before.
   *  - The desk has a solid wall at her back (+X) and the door in view on the
   *    front-left diagonal, so nothing arrives behind her while she works.
   *  - The bookshelf stands on the +X wall toward the door end, so its edges
   *    face across the room and not at the bed, and it is well away from the
   *    sleeping side. */
  const bedX = -ROOM / 2 + 0.09 + 2.05 / 2 + 0.05, bedZ = 1.2;
  const bedG = buildBed(root, mats, bedX, bedZ); bedG.rotation.y = Math.PI / 2; // head to -X
  // the bedside table's footprint (rotated with the bed: 0.775 toward the
  // door, 1.1 toward the head) and the plinth's, from the vessel's room
  walk.obstacles.push({ x: bedX - 0.775, z: bedZ - 1.1, r: 0.42 });
  walk.obstacles.push({ x: bedX - 0.775, z: bedZ + 1.1, r: 0.42 });
  walk.obstacles.push({ x: 1.15, z: 0.75, r: 0.32 });
  const deskX = ROOM / 2 - 0.09 - 0.65 / 2, deskZ = 1.0;
  const deskG = buildDesk(root, mats, deskX, deskZ); deskG.rotation.y = -Math.PI / 2; // desk against the +X wall, chair on the room side facing it
  const shelfX = ROOM / 2 - 0.09 - 0.16, shelfZ = -1.3;
  const shelfG = buildBookshelf(root, mats, shelfX, shelfZ); shelfG.rotation.y = -Math.PI / 2; // on the +X wall, facing the room
  /* A wardrobe in the +X back corner, past the desk, its doors facing -X.
   * The mirror on its left door looks across the room past the foot of the
   * bed, not at the bed: feng shui asks that a mirror never reflect the
   * sleeper. */
  const mirrors = [];
  const wardX = ROOM / 2 - 0.09 - 0.31, wardZ = 2.4;
  const wardG = buildWardrobe(root, mats, wardX, wardZ, mirrors); wardG.rotation.y = -Math.PI / 2;
  walk.obstacles.push({ x: ROOM / 2 - 0.4, z: 2.4, r: 0.75 });

  // ---- garden (beyond -Z) ----
  const garden = new THREE.Group();
  const gz = -ROOM / 2; // the wall line
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), mats.lawn);
  ground.rotation.x = -Math.PI / 2; ground.position.set(0, -0.02, gz - 30); ground.receiveShadow = true;
  garden.add(ground);
  // stone path from the door
  const stones = rnd(77);
  for (let i = 0; i < 9; i++) {
    const s = new THREE.Mesh(new THREE.CylinderGeometry(0.28 + stones() * 0.1, 0.3 + stones() * 0.1, 0.04, 9), mats.stone);
    s.position.set((stones() - 0.5) * 0.35, 0.0, gz - 0.7 - i * 0.62); s.receiveShadow = true; s.castShadow = true;
    s.rotation.y = stones() * 6.28;
    garden.add(s);
  }
  // grass: dense near the doors, thinner further out
  const onPath = (x, z) => Math.abs(x) < 0.45 && z > gz - 6.6 && z < gz - 0.3;
  grassField(garden, mats, 14000, { x0: -9, x1: 9, z0: gz - 9, z1: gz - 0.3, skip: onPath }, 101);
  grassField(garden, mats, 6000, { x0: -18, x1: 18, z0: gz - 22, z1: gz - 9 }, 102);
  // flower beds along the house wall and beside the path
  const bedL = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.08, 0.7), mats.soil);
  bedL.position.set(-2.8, 0.02, gz - 0.75); bedL.receiveShadow = true; garden.add(bedL);
  const bedR = bedL.clone(); bedR.position.x = 2.8; garden.add(bedR);
  flowerBed(garden, mats, 260, { x0: -4.3, x1: -1.3, z0: gz - 1.05, z1: gz - 0.45 }, 201);
  flowerBed(garden, mats, 260, { x0: 1.3, x1: 4.3, z0: gz - 1.05, z1: gz - 0.45 }, 202);
  flowerBed(garden, mats, 160, { x0: -1.3, x1: -0.6, z0: gz - 6.5, z1: gz - 1.2 }, 203);
  flowerBed(garden, mats, 160, { x0: 0.6, x1: 1.3, z0: gz - 6.5, z1: gz - 1.2 }, 204);
  // trees
  const trees = [];
  trees.push(tree(garden, mats, -4.8, gz - 5.5, 301, 1.1, walk.obstacles));
  trees.push(tree(garden, mats, 5.4, gz - 7, 302, 1.3, walk.obstacles));
  trees.push(tree(garden, mats, -2.2, gz - 11, 303, 1.0, walk.obstacles));
  trees.push(tree(garden, mats, 3.2, gz - 12.5, 304, 1.4, walk.obstacles));
  trees.push(tree(garden, mats, -7.5, gz - 11.5, 305, 1.2, walk.obstacles));
  trees.push(tree(garden, mats, 8.5, gz - 14, 306, 1.0, walk.obstacles));
  trees.push(tree(garden, mats, -6.5, gz - 19, 307, 1.5, walk.obstacles));
  trees.push(tree(garden, mats, -10, gz - 20, 308, 1.3, walk.obstacles));
  hedge(garden, mats, -9, 9, gz - 16, 401);
  // a roof, since she can now stand in the garden and look back at the house
  const pitch = 0.6, span = ROOM / 2 + 0.5, slope = Math.hypot(span, span * pitch);
  for (const sgn of [-1, 1]) {
    const r = box(slope + 0.1, 0.12, ROOM + 0.9, mats.roof, sgn * span / 2, H + 0.2 + span * pitch / 2, 0, { occluder: true });
    r.rotation.z = -sgn * Math.atan(pitch);
    root.add(r);
  }
  /* Gable ends: the ridge runs along z, so the triangles stand at the +z and
   * -z ends, in the x-y plane, and fill from the wall top (H) up to the
   * underside of the roof slabs (eaves at H + 0.14 after the slab's own
   * thickness). The +z end faces the viewer, so like the +z wall it is a
   * single-sided face looking inward: a wall from inside, nothing from the
   * camera's side. */
  const shape = new THREE.Shape();
  shape.moveTo(-span, 0); shape.lineTo(span, 0); shape.lineTo(span, 0.14);
  shape.lineTo(0, 0.14 + span * pitch); shape.lineTo(-span, 0.14); shape.lineTo(-span, 0);
  const gableZ = (ROOM + 0.9) / 2;
  const gableBack = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: 0.2, bevelEnabled: false }), mats.wall);
  gableBack.position.set(0, H, -gableZ);
  gableBack.castShadow = true; gableBack.receiveShadow = true;
  root.add(gableBack);
  const gableFront = new THREE.Mesh(new THREE.ShapeGeometry(shape), mats.wall);
  gableFront.rotation.y = Math.PI; gableFront.position.set(0, H, gableZ - 0.2);
  gableFront.receiveShadow = true;
  root.add(gableFront);
  root.add(garden);

  // ---- light ----
  const sky = skyDome(root);
  const sun = new THREE.DirectionalLight(0xfff1dc, 2.6);
  sun.position.set(-4, 7.5, gz - 9);
  sun.target.position.set(0, 0, 0);
  sun.castShadow = true;
  sun.shadow.mapSize.set(4096, 4096);
  sun.shadow.camera.near = 1; sun.shadow.camera.far = 40;
  sun.shadow.camera.left = -14; sun.shadow.camera.right = 14;
  sun.shadow.camera.top = 14; sun.shadow.camera.bottom = -14;
  sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.02;
  root.add(sun); root.add(sun.target);
  const skyLight = new THREE.HemisphereLight(0xcfe3ff, 0x5c6a44, 0.75);
  root.add(skyLight);
  const bounce = new THREE.AmbientLight(0xfff4e6, 0.35);
  root.add(bounce);
  // warm fill from the room side so her face is never in silhouette against the door
  const fill = new THREE.DirectionalLight(0xffe7d0, 0.55);
  fill.position.set(1.5, 3.5, 5);
  root.add(fill);
  sun.shadow.camera.left = -18; sun.shadow.camera.right = 18;
  sun.shadow.camera.top = 18; sun.shadow.camera.bottom = -18;

  scene.add(root);
  scene.background = null;
  scene.fog = new THREE.Fog(0xd6e0ea, 18, 60);

  // the lamps, so night can turn them up -- and she can switch them
  const lamps = [];
  root.traverse((o) => { if (o.isPointLight) lamps.push({ light: o, base: o.intensity }); });
  const lampById = {
    bedside_lamp: bedG.userData.lamps[0],
    far_lamp: bedG.userData.lamps[1],
    desk_lamp: deskG.userData.lamp,
  };

  /* ---- what she can see, and what she can use ----
   *
   * Her sight is handed a list of subjects, not the scene: until now that
   * list was the ball, the palette, the crystals and whoever is watching, so
   * the bed she was drawn beside did not exist for her. Each thing here is an
   * anchor at the height an eye would land on, with `self` naming the group
   * whose own meshes must not count as hiding it. `use` says what her body
   * can do with it: where to stand (spot), where the body goes for the pose
   * (at), which way to face (yaw), how high the surface is (surfaceY), and
   * for a reach, the point to reach (point). */
  const things = [];
  const anchor = (id, x, y, z, radius, extra) => {
    const a = new THREE.Object3D();
    a.position.set(x, y, z);
    if (extra && extra.self) a.userData.self = extra.self;
    root.add(a);
    const th = Object.assign({ id, object3d: a, radius }, extra || {});
    delete th.self;
    things.push(th);
    return th;
  };
  const tableDoor = { x: bedX - 0.775, z: bedZ - 1.1 }, tableFar = { x: bedX - 0.775, z: bedZ + 1.1 };
  anchor("bed", bedX, 0.55, bedZ, 0.9, { self: bedG, kind: "furniture", use: {
    // sit on the edge, facing the doors; lie or sleep along it, head to the pillows
    sit: { spot: { x: bedX, z: bedZ - 1.35 }, at: { x: bedX, z: bedZ - 0.55 }, yaw: Math.PI, surfaceY: 0.14 },
    lie: { spot: { x: bedX, z: bedZ - 1.35 }, at: { x: bedX + 0.05, z: bedZ }, yaw: -Math.PI / 2, surfaceY: 0.52 },
    sleep: { spot: { x: bedX, z: bedZ - 1.35 }, at: { x: bedX + 0.05, z: bedZ }, yaw: -Math.PI / 2, surfaceY: 0.48 },
  } });
  // her diary, on the door-side bedside table: a small closed book with a pen
  const diaryG = new THREE.Group();
  const diaryMat = new THREE.MeshStandardMaterial({ color: 0x5a3a6e, roughness: 0.7 });
  diaryG.add(box(0.15, 0.028, 0.2, diaryMat, 0, 0.014, 0));
  diaryG.add(box(0.14, 0.024, 0.19, new THREE.MeshStandardMaterial({ color: 0xf1ead8, roughness: 0.95 }), 0.006, 0.014, 0));
  const pen = new THREE.Mesh(new THREE.CylinderGeometry(0.004, 0.004, 0.13, 8), mats.brass);
  pen.rotation.z = Math.PI / 2; pen.rotation.y = 0.3; pen.position.set(0.0, 0.034, 0.06); diaryG.add(pen);
  diaryG.position.set(tableDoor.x + 0.02, 0.575, tableDoor.z + 0.1);
  diaryG.rotation.y = 0.35;
  root.add(diaryG);
  things.push({ id: "diary", object3d: diaryG, radius: 0.12, kind: "book", use: {
    // pick it up from the table, then sit on the edge of the bed with it
    read: { spot: { x: tableDoor.x + 0.55, z: tableDoor.z - 0.35 }, yaw: Math.atan2(-0.55, 0.35), point: { x: tableDoor.x + 0.02, y: 0.6, z: tableDoor.z + 0.1 }, mode: "reading" },
    write: { spot: { x: tableDoor.x + 0.55, z: tableDoor.z - 0.35 }, yaw: Math.atan2(-0.55, 0.35), point: { x: tableDoor.x + 0.02, y: 0.6, z: tableDoor.z + 0.1 }, mode: "writing" },
  }, mesh: diaryG, home: { parent: root, position: diaryG.position.clone(), rotation: diaryG.rotation.clone() } });
  anchor("bedside_lamp", tableDoor.x, 0.95, tableDoor.z, 0.17, { self: bedG, kind: "lamp", use: {
    switch: { spot: { x: tableDoor.x + 0.55, z: tableDoor.z - 0.35 }, yaw: Math.atan2(-0.55, 0.35), point: { x: tableDoor.x, y: 0.95, z: tableDoor.z } },
  } });
  anchor("far_lamp", tableFar.x, 0.95, tableFar.z, 0.17, { self: bedG, kind: "lamp", use: {
    switch: { spot: { x: tableFar.x + 0.55, z: tableFar.z + 0.2 }, yaw: Math.atan2(-0.55, -0.2), point: { x: tableFar.x, y: 0.95, z: tableFar.z } },
  } });
  anchor("desk", deskX, 0.75, deskZ, 0.7, { self: deskG, kind: "furniture" });
  const chairAt = { x: deskX - 0.55, z: deskZ + 0.1 };
  anchor("chair", chairAt.x, 0.5, chairAt.z, 0.3, { self: deskG, kind: "furniture", use: {
    sit: { spot: { x: chairAt.x - 0.5, z: chairAt.z }, at: chairAt, yaw: Math.PI / 2, surfaceY: 0.08 },
  } });
  anchor("desk_lamp", deskX, 1.15, deskZ + 0.42, 0.12, { self: deskG, kind: "lamp", use: {
    switch: { spot: { x: deskX - 0.75, z: deskZ + 0.65 }, yaw: Math.PI / 2, point: { x: deskX, y: 1.15, z: deskZ + 0.42 } },
  } });
  anchor("bookshelf", shelfX, 1.0, shelfZ, 0.6, { self: shelfG, kind: "furniture", use: {
    read: { spot: { x: shelfX - 0.65, z: shelfZ }, yaw: Math.PI / 2, point: { x: shelfX - 0.15, y: 1.25, z: shelfZ } },
  } });
  anchor("wardrobe", wardX, 1.0, wardZ, 0.6, { self: wardG, kind: "furniture" });
  if (mirrors[0]) things.push({ id: "mirror", object3d: mirrors[0], radius: 0.3, kind: "mirror",
    // a face that looks back -- honestly a social shape, and it is hers
    social: true });
  anchor("door", 0, 1.2, -ROOM / 2, 0.9, { kind: "opening" });
  anchor("window_left", -2.05, 1.5, -ROOM / 2, 0.5, { kind: "opening" });
  anchor("window_right", 2.05, 1.5, -ROOM / 2, 0.5, { kind: "opening" });
  trees.forEach((tg, i) => anchor("tree" + (i + 1), tg.position.x, 1.9, tg.position.z, 1.2, { self: tg, kind: "tree" }));
  anchor("flowers_left", -2.8, 0.3, gz - 0.75, 1.0, { kind: "plants" });
  anchor("flowers_right", 2.8, 0.3, gz - 0.75, 1.0, { kind: "plants" });
  anchor("path", 0, 0.1, gz - 3, 0.5, { kind: "ground" });
  anchor("garden", 0, 1.0, gz - 7, 3.5, { kind: "place" });
  anchor("hedge", 0, 1.0, gz - 15.5, 5.0, { kind: "plants" });
  const sunT = anchor("sun", 0, 40, 0, 2.0, { kind: "sky" });
  const moonT = anchor("moon", 0, -40, 0, 1.2, { kind: "sky" });
  const thingById = (id) => things.find((x) => x.id === id) || null;

  /* Things that open and close. Each part has a hinge {axis, open, closed}
   * and eases toward its target in update(). The garden doors start open,
   * the windows and the wardrobe shut. */
  const openables = {
    door: { parts: open.leaves, open: true },
    window_left: { parts: [open.sashes[0]], open: false },
    window_right: { parts: [open.sashes[1]], open: false },
    wardrobe: { parts: wardG.userData.doors, open: false },
  };
  for (const k in openables) for (const p of openables[k].parts) p.rotation[p.userData.hinge.axis] = openables[k].open ? p.userData.hinge.open : p.userData.hinge.closed;
  function isOpen(id) { const o = openables[id]; return o ? !!o.open : null; }
  function setOpen(id, on) { const o = openables[id]; if (!o) return null; o.open = !!on; return o.open; }
  function stepOpenables(dt) {
    const k = Math.min(1, (dt || 0) * 2.5);
    for (const id in openables) {
      const o = openables[id];
      for (const p of o.parts) {
        const h = p.userData.hinge, want = o.open ? h.open : h.closed;
        p.rotation[h.axis] += (want - p.rotation[h.axis]) * k;
      }
    }
  }
  let screenOn = false;
  // where to stand for a door, a window, the wardrobe; and the plans on the things
  thingById("door").use = {
    open: { spot: { x: 0, z: -(ROOM / 2) + 0.8 }, yaw: Math.PI, point: { x: 0.85, y: 1.05, z: -(ROOM / 2) } },
    close: { spot: { x: 0, z: -(ROOM / 2) + 0.8 }, yaw: Math.PI, point: { x: 0.85, y: 1.05, z: -(ROOM / 2) } },
  };
  for (const [id, sx] of [["window_left", -2.05], ["window_right", 2.05]]) {
    thingById(id).use = {
      open: { spot: { x: sx, z: -(ROOM / 2) + 0.7 }, yaw: Math.PI, point: { x: sx, y: 1.3, z: -(ROOM / 2) + 0.1 } },
      close: { spot: { x: sx, z: -(ROOM / 2) + 0.7 }, yaw: Math.PI, point: { x: sx, y: 1.3, z: -(ROOM / 2) + 0.1 } },
    };
  }
  thingById("wardrobe").use = {
    open: { spot: { x: wardX - 1.0, z: wardZ }, yaw: Math.PI / 2, point: { x: wardX - 0.32, y: 1.0, z: wardZ - 0.2 } },
    close: { spot: { x: wardX - 1.0, z: wardZ }, yaw: Math.PI / 2, point: { x: wardX - 0.32, y: 1.0, z: wardZ - 0.2 } },
  };
  // the desk is the chair plus the laptop
  thingById("desk").use = { use: Object.assign({ screen: true }, thingById("chair").use.sit) };
  // the flower beds by the house wall
  thingById("flowers_left").use = { pick: { spot: { x: -2.3, z: gz - 1.5 }, yaw: Math.atan2(-0.5, 0.75), point: { x: -2.7, y: 0.35, z: gz - 0.8 } } };
  thingById("flowers_right").use = { pick: { spot: { x: 2.3, z: gz - 1.5 }, yaw: Math.atan2(0.5, 0.75), point: { x: 2.7, y: 0.35, z: gz - 0.8 } } };
  // under a tree: sit on the grass with your back to the trunk, facing the house
  trees.forEach((tg, i) => {
    const th = thingById("tree" + (i + 1));
    const at = { x: tg.position.x, z: tg.position.z + 0.85 };
    th.use = { sit: { spot: at, at, yaw: 0, surfaceY: 0 } };
  });
  const shadeMat = mats.shade, screenMat = mats.screen;

  const state = { hours: null, day: 1, sunDir: new THREE.Vector3(), moonDir: new THREE.Vector3() };
  const _sunCol = new THREE.Color(), _dayCol = new THREE.Color(0xfff1dc), _duskCol = new THREE.Color(0xffb070), _moonCol = new THREE.Color(0x8fa8ff);
  const _skyDay = new THREE.Color(0xcfe3ff), _skyNight = new THREE.Color(0x1a2440), _gndDay = new THREE.Color(0x5c6a44), _gndNight = new THREE.Color(0x0a0c08);
  const _fogDay = new THREE.Color(0xd6e0ea), _fogNight = new THREE.Color(0x0b1020);
  function setSky(hours) {
    const { sun: sd, moon: md, rise, set } = sunAt(hours);
    state.sunDir.copy(sd); state.moonDir.copy(md); state.rise = rise; state.set = set;
    const day = THREE.MathUtils.smoothstep(sd.y, -0.06, 0.16);
    state.day = day;
    sky.material.uniforms.sunDir.value.copy(sd);
    sky.material.uniforms.moonDir.value.copy(md);
    sky.material.uniforms.day.value = day;
    const moonUp = Math.max(0, md.y);
    if (day > 0.02) {
      sun.position.copy(sd).multiplyScalar(25);
      const warm = 1 - THREE.MathUtils.smoothstep(sd.y, 0.02, 0.35);
      _sunCol.copy(_dayCol).lerp(_duskCol, warm);
      sun.color.copy(_sunCol);
      sun.intensity = 2.6 * day;
    } else {
      sun.position.copy(md).multiplyScalar(25);
      sun.color.copy(_moonCol);
      sun.intensity = 0.28 * moonUp;
    }
    skyLight.color.copy(_skyNight).lerp(_skyDay, day);
    skyLight.groundColor.copy(_gndNight).lerp(_gndDay, day);
    skyLight.intensity = 0.1 + 0.65 * day;
    bounce.intensity = 0.05 + 0.3 * day;
    fill.intensity = 0.08 + 0.47 * day;
    scene.fog.color.copy(_fogNight).lerp(_fogDay, day);
    const lampOn = 0.25 + 1.1 * (1 - day);
    for (const l of lamps) {
      const m = l.light.userData.manual;   // she switched it: true on, false off, null = the day decides
      l.light.intensity = l.base * (m == null ? lampOn : (m ? 1.35 : 0));
    }
    // the sun and the moon are things she can see while they are up
    sunT.object3d.position.copy(sd).multiplyScalar(40);
    sunT.visible = sd.y > 0.02;
    moonT.object3d.position.copy(md).multiplyScalar(40);
    moonT.visible = md.y > 0.02 && day < 0.5;
    shadeMat.emissiveIntensity = 0.2 + 0.7 * (1 - day);
    screenMat.emissiveIntensity = screenOn ? 1.4 : 0.4 + 0.6 * (1 - day);
  }
  const localHours = () => { const d = new Date(); return d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600; };
  setSky(localHours());
  let _acc = 0;

  return {
    root, sun, sky, ceilingHeight: H, opening: open, state,
    ground: walk,
    things, thingById,
    /** Is this lamp on, as she would see it. */
    lampOn(id) { const l = lampById[id]; return !!l && l.intensity > 0.05; },
    isOpen, setOpen,
    /** The laptop: lit while she is working at it. */
    setScreen(on) { screenOn = !!on; setSky(state.hours == null ? localHours() : state.hours); },
    /** She switches a lamp: on/off, or null to hand it back to the day. */
    setLamp(id, on) {
      const l = lampById[id]; if (!l) return null;
      l.userData.manual = on;
      setSky(state.hours == null ? localHours() : state.hours);
      return l.intensity > 0.05;
    },
    /** Render the mirrors' reflections; call before the main render. */
    beforeRender(renderer, camera, sceneRef) {
      for (const m of mirrors) { try { m.userData.render(renderer, sceneRef || scene, camera); } catch (_) { /* a mirror is not worth a frame */ } }
    },
    /** Pin the clock (hours, 0-24) for the lab; null returns it to the real one. */
    setTime(hours) { state.hours = (hours == null) ? null : ((hours % 24) + 24) % 24; setSky(state.hours == null ? localHours() : state.hours); },
    update(dt) {
      uniforms.time.value += dt || 0;
      stepOpenables(dt);
      _acc += dt || 0;
      if (_acc > 2 && state.hours == null) { _acc = 0; setSky(localHours()); }
    },
  };
}
