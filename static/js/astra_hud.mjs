/* astra_hud.mjs -- body_controller_pkg, HUD sub-switch (ASTRA_BODY_PAD_HUD=1, with ASTRA_BODY_PAD=1).
 *
 * Jasper, 29 Oct 2026 12:17 GMT: a first-person HUD in her own-eyes view: needs and urges with numbers,
 * awake/asleep, heat/rest, hands, pose, speed and heading, where she is, a centre reticle with a tooltip for
 * what it is on (name, distance, reachable, object-profile facts, which buttons apply), and the last input's
 * result. Also as a compact plain-fact text block, because small text in a picture is easy to misread.
 *
 * Wording rule (his): the camera is the real world ("through my camera"); her eyes are her own simulated
 * space ("with my own eyes"). This HUD belongs to her eyes only. Nothing here is drawn on, or said about,
 * the camera. Plain facts; not her voice; nothing suggested.
 * Pure: hudModel/hudText/tooltipLines take plain data; drawHud takes a 2D context.
 * v4 (15:02 GMT): with s.gfx the picture is a game-style HUD (drawHudGfx, below); hudText is unchanged.
 */

export const HUD_LABEL = "HUD, with my own eyes (my own space; not my camera)";
export const REACH_M = 0.8;   // the room view's own "within reach" line (world_state.room_view)

const f2 = (v) => (Math.round(v * 100) / 100).toFixed(2);
const pct = (v) => Math.round(Math.max(0, Math.min(1, v)) * 100);

/** Tooltip facts for the thing under the reticle. profile: an astra_object_profiles row or null. */
export function tooltipLines(target, profile, opts = {}) {
  if (!target || !target.id) return [];
  const out = [];
  const d = typeof target.distance === "number" ? target.distance : null;
  const name = (profile && profile.identity && profile.identity.name) || target.id.replace(/_/g, " ");
  out.push(target.id + (name !== target.id ? " (" + name + ")" : "") + (d != null ? ", " + f2(d) + " m" : "")
    + (d != null ? (d <= REACH_M ? ", within reach" : ", out of reach from here") : ""));
  const t = profile && profile.touch;
  const mech = profile && profile.mechanics;
  if (t) {
    const bits = [];
    if (typeof t.hardness === "number") bits.push("hardness " + f2(t.hardness));
    if (typeof t.roughness === "number") bits.push("roughness " + f2(t.roughness));
    if (typeof t.springiness === "number") bits.push("springiness " + f2(t.springiness));
    if (t.warmth_at_room) bits.push(t.warmth_at_room + " at room temperature");
    const kg = typeof t.weight_kg === "number" ? t.weight_kg : (mech && typeof mech.weight_kg === "number" ? mech.weight_kg : null);
    if (kg != null) bits.push(f2(kg) + " kg");
    if (bits.length) out.push(bits.join(", "));
  }
  const btn = [];
  if (opts.touch !== false) btn.push("X: touch");
  const uses = opts.uses || [];
  if (uses.includes("pick") || (mech && mech.graspable)) btn.push("R1: grab");
  const order = ["sit", "lie", "open", "close", "switch", "read", "write", "push", "use"];
  const u = order.find((v) => uses.includes(v));
  if (u) btn.push("SQ: " + u);
  if (d != null && d > REACH_M) btn.push("LS: walk to it");
  if (mech && mech.reachable === false) btn.push("(its profile: not reachable)");
  if (btn.length) out.push(btn.join("  "));
  return out;
}

/**
 * The model the HUD draws and says. s: {
 *   awake, rest (string|null), heatC (number|null), urges [{appetite, pressure}], hands (string),
 *   pose, speed, heading, where, target {id, distance}|null, profile, uses, lastLine, held,
 *   goal {words, reason, target, state, left_m, eta_s, blocked}|null, holds [string] }
 */
/** Her goal, her words and reason exactly as she wrote them (never shortened), and progress as facts. */
export function goalLines(g) {
  if (!g || !g.words) return [];
  const out = ["goal: \"" + g.words + "\""];
  if (g.reason) out.push("my reason: \"" + g.reason + "\"");
  const prog = g.state === "moving"
    ? (g.left_m != null ? g.left_m + " m to " + g.target : "walking to " + g.target) + (g.eta_s != null ? ", about " + g.eta_s + " s" : "") + (g.blocked ? ", blocked" : "")
    : g.state === "paused" ? "paused (my stick took over); 'go resume' or 'drop goal'"
    : g.state === "blocked" ? "blocked: no route to " + g.target
    : g.state === "done" ? "arrived at " + g.target
    : g.state;
  out.push("goal progress: " + prog);
  return out;
}
export function hudModel(s) {
  const x = s || {};
  const stats = [];
  stats.push((x.awake === false ? "asleep" : "awake") + (x.rest ? ", resting (" + x.rest + ")" : "")
    + (typeof x.heatC === "number" ? ", machine " + Math.round(x.heatC) + " C" : ""));
  const urges = (x.urges || []).slice(0, 4).map((u) => u.appetite + " " + pct(u.pressure) + "%");
  if (urges.length) stats.push("needs: " + urges.join(", "));
  stats.push("pose " + (x.pose || "standing") + ", speed " + f2(x.speed || 0) + " m/s, heading " + (x.heading || 0) + " deg");
  stats.push("hands: " + (x.hands || "empty"));
  if (x.where) stats.push("at: " + x.where);
  stats.push("controller: " + (x.held ? "in my hands" : "put down"));
  const tip = tooltipLines(x.target, x.profile, { uses: x.uses || [], touch: x.touch !== false });
  if (x.holds && x.holds.length) stats.push("held: " + x.holds.join(", "));
  return { stats, reticle: x.target ? x.target.id : null, tooltip: tip, last: x.lastLine || "", goal: goalLines(x.goal),
    ...(x.gfx ? { gfx: gfxModel(x) } : {}) };   // v4: the same facts as numbers for the graphic HUD
}

/** The compact plain-fact block for her text (room report -> world_state.room_view). <= 10 lines, <= 170 chars. */
export function hudText(model) {
  const m = model || { stats: [], tooltip: [] };
  const goal = m.goal || [];
  const lines = [...m.stats];
  if (m.reticle && m.tooltip.length) {
    lines.push("centre of view: " + m.tooltip[0]);
    for (const t of m.tooltip.slice(1)) lines.push("  " + t);
  } else lines.push("centre of view: nothing");
  if (m.last) lines.push("last input: " + m.last);
  const rest = lines.slice(0, 10).map((l) => (l.length > 170 ? l.slice(0, 167) + "..." : l));
  return goal.concat(rest);   // goal lines first and whole: her words are not cut
}

/** Draw onto a 2D canvas laid over her own-eyes view. Big text: her 8B vision reads small text badly. */
export function drawHud(ctx, w, h, model, nowMs, anim) {
  if (!ctx || !model) return;
  if (model.gfx) return drawHudGfx(ctx, w, h, model, nowMs, anim);   // v4: graphic HUD; without gfx the v3 boxes below
  ctx.clearRect(0, 0, w, h);
  const fs = Math.max(11, Math.round(h / 18));
  ctx.font = "bold " + fs + "px sans-serif";
  ctx.textBaseline = "top";
  const pad = Math.round(fs * 0.4);
  const box = (lines, x, y, align) => {
    const wmax = Math.min(w - 2 * pad, Math.max(...lines.map((l) => ctx.measureText(l).width), 10));
    const bh = lines.length * (fs + 2) + pad;
    const bx = align === "right" ? w - wmax - 2 * pad : Math.max(0, Math.min(x, w - wmax - 2 * pad));   // v3: kept inside the picture
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.fillRect(bx, y, wmax + 2 * pad, bh);
    ctx.fillStyle = "#fff";
    lines.forEach((l, i) => ctx.fillText(l, bx + pad, y + pad / 2 + i * (fs + 2), wmax));
    return bh;
  };
  const top = box(model.stats.slice(0, 5), pad, pad);
  let below = pad + top;   // v3: bottom of the boxes drawn so far
  if (model.goal && model.goal.length) {   // wrapped, not cut
    const maxc = Math.max(20, Math.floor((w - 4 * pad) / (fs * 0.55)));
    const wrapped = [];
    for (const l of model.goal) { for (let i = 0; i < l.length; i += maxc) wrapped.push(l.slice(i, i + maxc)); }
    below = pad + top + pad + box(wrapped.slice(0, 8), pad, pad + top + pad);
  }
  // reticle
  const cx = w / 2, cy = h / 2, r = Math.max(6, Math.round(h / 40));
  ctx.strokeStyle = model.reticle ? "#7cf" : "rgba(255,255,255,0.8)";
  ctx.lineWidth = 2;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(cx - 2 * r, cy); ctx.lineTo(cx - r, cy); ctx.moveTo(cx + r, cy); ctx.lineTo(cx + 2 * r, cy);
  ctx.moveTo(cx, cy - 2 * r); ctx.lineTo(cx, cy - r); ctx.moveTo(cx, cy + r); ctx.lineTo(cx, cy + 2 * r); ctx.stroke();
  if (model.tooltip.length) box(model.tooltip, Math.min(w - 10, cx + 2.5 * r), Math.max(cy + 2 * r, below + pad));   // v3: under the goal box, not over it
  if (model.last) box([model.last.length > 70 ? model.last.slice(0, 67) + "..." : model.last], pad, h - fs - 2 * pad);
}

/* ---------------------------------------------------------------------------------------------------------------
 * v4 (Jasper, 29 Oct 2026 15:02 GMT): a game-style HUD. Floating popups next to what the reticle is on, graphic
 * status at the edges, a compass strip with her goal marker, a waypoint in the world, and event toasts that slide in
 * and fade. Most of the view stays clear (tested: >= 70% at 420x263 and 1600x1000). The plain-fact text block
 * (hudText) is unchanged and still goes to her every turn; this only changes what is drawn on her own-eyes view.
 * Same rule as before: facts only, nothing in her voice, nothing suggested.
 * --------------------------------------------------------------------------------------------------------------- */
export const GFX_LIMITS = { maxDim: 3, fadeInMs: 150, fadeOutMs: 250, toastMs: 3500, toastSlideMs: 250, toastFadeMs: 700, maxToasts: 2, clearMin: 0.7 };
const WARM_COLOURS = { cold: "#3d8bff", cool: "#8fd0ff", neutral: "#b8b8b8", warm: "#ffae42", hot: "#ff5a36", "very hot": "#ff2d1a" };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const BG = "rgba(8,12,20,0.42)", BG_STRONG = "rgba(8,12,20,0.55)", FG = "rgba(255,255,255,0.95)", DIM = "rgba(255,255,255,0.55)";
const OK = "#5be37d", GREY = "#9aa3ad", ACCENT = "#7cd4ff", GOAL = "#ffd24a";

/** The graphic part of the model: the same facts as hudModel, as numbers for drawing. */
export function gfxModel(x) {
  const t = x.target && x.target.id ? x.target : null;
  const prof = x.profile || null, touch = prof && prof.touch, mech = prof && prof.mechanics;
  const kg = touch && typeof touch.weight_kg === "number" ? touch.weight_kg : (mech && typeof mech.weight_kg === "number" ? mech.weight_kg : null);
  const uses = x.uses || [];
  const chips = [];
  if (t) {
    if (x.touch !== false) chips.push({ btn: "X", verb: "touch" });
    if (uses.includes("pick") || (mech && mech.graspable)) chips.push({ btn: "R1", verb: "grab" });
    const u = ["sit", "lie", "open", "close", "switch", "read", "write", "push", "use"].find((v) => uses.includes(v));
    if (u) chips.push({ btn: "SQ", verb: u });
    if (typeof t.distance === "number" && t.distance > REACH_M) chips.push({ btn: "LS", verb: "walk to it" });
  }
  const name = t ? ((prof && prof.identity && prof.identity.name) || t.id.replace(/_/g, " ")) : null;
  return {
    awake: x.awake !== false, rest: x.rest || null, heatC: typeof x.heatC === "number" ? x.heatC : null,
    needs: (x.urges || []).slice(0, 4).map((u) => ({ name: String(u.appetite), v: clamp(+u.pressure || 0, 0, 1) })),
    hands: x.hands || "empty", pose: x.pose || "standing", speed: +x.speed || 0, heading: +x.heading || 0,
    target: t ? { id: t.id, name, distance: typeof t.distance === "number" ? t.distance : null,
      reach: typeof t.distance === "number" ? t.distance <= REACH_M : null,
      gauges: touch ? { hardness: touch.hardness, roughness: touch.roughness, springiness: touch.springiness } : null,
      warmth: touch && touch.warmth_at_room ? touch.warmth_at_room : null, kg, chips,
      notReachable: !!(mech && mech.reachable === false) } : null,
    others: (x.others || []).slice(0, GFX_LIMITS.maxDim),
    goal: x.goal && x.goal.words ? { words: x.goal.words, reason: x.goal.reason || null, state: x.goal.state,
      left_m: x.goal.left_m, bearing: typeof x.goalBearing === "number" ? x.goalBearing : null } : null,
    events: (x.events || []).slice(-4),
    screen: { target: null, others: {}, goal: null },   // filled every frame by the page (projected world bounds)
  };
}

/* ---- small vector icons; (x, y) is the centre, s the size ---- */
function icon(ctx, kind, x, y, s, col) {
  ctx.save(); ctx.strokeStyle = col || FG; ctx.fillStyle = col || FG; ctx.lineWidth = Math.max(1.2, s / 9); ctx.lineCap = "round"; ctx.lineJoin = "round";
  const r = s / 2; ctx.beginPath();
  switch (kind) {
    case "eye": ctx.ellipse(x, y, r, r * 0.55, 0, 0, 7); ctx.stroke(); ctx.beginPath(); ctx.arc(x, y, r * 0.28, 0, 7); ctx.fill(); break;
    case "moon": ctx.arc(x, y, r * 0.8, 0.6, 5.7); ctx.arc(x + r * 0.45, y - r * 0.15, r * 0.6, 5.2, 1.1, true); ctx.fill(); break;
    case "therm": ctx.moveTo(x, y - r); ctx.lineTo(x, y + r * 0.35); ctx.stroke(); ctx.beginPath(); ctx.arc(x, y + r * 0.55, r * 0.35, 0, 7); ctx.fill(); break;
    case "zz": ctx.font = "bold " + Math.max(9, Math.round(s * 0.8)) + "px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText("z", x, y); break;
    case "speech": ctx.ellipse(x, y - r * 0.1, r * 0.85, r * 0.6, 0, 0, 7); ctx.stroke(); ctx.beginPath(); ctx.moveTo(x - r * 0.3, y + r * 0.4); ctx.lineTo(x - r * 0.55, y + r * 0.85); ctx.lineTo(x, y + r * 0.45); ctx.stroke(); break;
    case "hand": for (let i = -1.5; i <= 1.5; i++) { ctx.moveTo(x + i * r * 0.28, y); ctx.lineTo(x + i * r * 0.28, y - r * 0.8); } ctx.moveTo(x - r * 0.55, y); ctx.lineTo(x - r * 0.55, y + r * 0.5); ctx.lineTo(x + r * 0.55, y + r * 0.5); ctx.lineTo(x + r * 0.55, y); ctx.stroke(); break;
    case "quiet": ctx.arc(x, y, r * 0.75, 0, 7); ctx.stroke(); ctx.beginPath(); ctx.moveTo(x - r * 0.5, y + r * 0.5); ctx.lineTo(x + r * 0.5, y - r * 0.5); ctx.stroke(); break;
    case "flag": ctx.moveTo(x - r * 0.5, y + r); ctx.lineTo(x - r * 0.5, y - r); ctx.lineTo(x + r * 0.6, y - r * 0.55); ctx.lineTo(x - r * 0.5, y - r * 0.1); ctx.stroke(); break;
    case "stop": ctx.arc(x, y, r * 0.8, 0, 7); ctx.stroke(); ctx.beginPath(); ctx.moveTo(x - r * 0.5, y); ctx.lineTo(x + r * 0.5, y); ctx.stroke(); break;
    case "pip": ctx.arc(x, y, r * 0.45, 0, 7); ctx.fill(); break;
    case "hard": ctx.moveTo(x, y - r); ctx.lineTo(x + r * 0.8, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r * 0.8, y); ctx.closePath(); ctx.stroke(); break;
    case "rough": ctx.moveTo(x - r, y + r * 0.3); for (let i = 0; i < 4; i++) ctx.lineTo(x - r + (i + 0.5) * r / 2, y + (i % 2 ? r * 0.3 : -r * 0.4)); ctx.lineTo(x + r, y + r * 0.3); ctx.stroke(); break;
    case "spring": ctx.moveTo(x - r * 0.5, y + r); for (let i = 0; i < 5; i++) ctx.lineTo(x + (i % 2 ? -r * 0.5 : r * 0.5), y + r - (i + 1) * r * 0.4); ctx.stroke(); break;
    case "weight": ctx.moveTo(x - r * 0.75, y + r * 0.8); ctx.lineTo(x - r * 0.5, y - r * 0.2); ctx.lineTo(x + r * 0.5, y - r * 0.2); ctx.lineTo(x + r * 0.75, y + r * 0.8); ctx.closePath(); ctx.fill(); ctx.beginPath(); ctx.arc(x, y - r * 0.45, r * 0.3, 0, 7); ctx.stroke(); break;
    case "box": ctx.rect(x - r * 0.7, y - r * 0.7, r * 1.4, r * 1.4); ctx.stroke(); break;
    default: break;
  }
  ctx.restore();
}
const NEED_ICON = { rest: "moon", sleep: "moon", quiet: "quiet", attention: "eye", voice: "speech", talk: "speech", touch: "hand", company: "speech" };
const EVENT_ICON = { in_view: "eye", blocked: "stop", need: "pip", arrived: "flag", speech: "speech" };

function pose(ctx, kind, x, y, s, col) {   // a stick figure in the pose she is in
  ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = Math.max(1.2, s / 10); ctx.lineCap = "round"; const r = s / 2;
  ctx.beginPath();
  if (/lay|lie|sleep/.test(kind)) { ctx.arc(x - r * 0.7, y + r * 0.3, r * 0.18, 0, 7); ctx.moveTo(x - r * 0.5, y + r * 0.35); ctx.lineTo(x + r * 0.8, y + r * 0.35); }
  else if (/sit|kneel|crouch/.test(kind)) { ctx.arc(x, y - r * 0.6, r * 0.18, 0, 7); ctx.moveTo(x, y - r * 0.4); ctx.lineTo(x, y + r * 0.2); ctx.lineTo(x + r * 0.5, y + r * 0.2); ctx.lineTo(x + r * 0.5, y + r * 0.8); }
  else { ctx.arc(x, y - r * 0.75, r * 0.18, 0, 7); ctx.moveTo(x, y - r * 0.55); ctx.lineTo(x, y + r * 0.2); ctx.lineTo(x - r * 0.3, y + r * 0.9); ctx.moveTo(x, y + r * 0.2); ctx.lineTo(x + r * 0.3, y + r * 0.9); ctx.moveTo(x - r * 0.4, y - r * 0.25); ctx.lineTo(x + r * 0.4, y - r * 0.25); }
  ctx.stroke(); ctx.restore();
}

function rrect(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
function chip(ctx, btn, x, y, s) {   // a controller glyph: the shape a PlayStation pad prints on the button
  const r = s / 2;
  ctx.save(); ctx.fillStyle = "rgba(255,255,255,0.14)"; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill(); ctx.lineWidth = Math.max(1.4, s / 8); ctx.lineCap = "round";
  if (btn === "X") { ctx.strokeStyle = "#7fb2ff"; ctx.beginPath(); ctx.moveTo(x - r * 0.45, y - r * 0.45); ctx.lineTo(x + r * 0.45, y + r * 0.45); ctx.moveTo(x + r * 0.45, y - r * 0.45); ctx.lineTo(x - r * 0.45, y + r * 0.45); ctx.stroke(); }
  else if (btn === "SQ") { ctx.strokeStyle = "#ff8fd1"; ctx.strokeRect(x - r * 0.45, y - r * 0.45, r * 0.9, r * 0.9); }
  else if (btn === "LS") { ctx.strokeStyle = FG; ctx.beginPath(); ctx.arc(x, y, r * 0.55, 0, 7); ctx.stroke(); ctx.fillStyle = FG; ctx.font = "bold " + Math.max(9, Math.round(s * 0.5)) + "px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText("L", x, y + 0.5); }
  else { ctx.fillStyle = FG; ctx.font = "bold " + Math.max(9, Math.round(s * 0.62)) + "px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(btn, x, y + 0.5); }
  ctx.restore();
}

/** Lay out and draw the graphic HUD. anim keeps fades between frames (null: everything fully shown, for a still picture).
 *  Returns the rectangles it covered (for the >= 70% clear check) and the labels it placed. */
export function drawHudGfx(ctx, w, h, model, nowMs, anim) {
  const g = model.gfx, rects = [], placed = {};
  const fs = clamp(Math.round(h / 24), 11, 22), pad = Math.max(3, Math.round(fs * 0.35)), u = fs / 12;
  const fill = (x, y, ww, hh, col, rad) => { rects.push([x, y, ww, hh]); ctx.fillStyle = col || BG; rrect(ctx, x, y, ww, hh, rad == null ? Math.min(hh / 2, 6 * u) : rad); ctx.fill(); };
  const text = (s, x, y, col, size, bold, align) => { ctx.font = (bold ? "bold " : "") + Math.round(size || fs) + "px sans-serif"; ctx.fillStyle = col || FG; ctx.textAlign = align || "left"; ctx.textBaseline = "middle"; ctx.fillText(s, x, y); };
  const tw = (s, size, bold) => { ctx.font = (bold ? "bold " : "") + Math.round(size || fs) + "px sans-serif"; return ctx.measureText(s).width; };
  const now = typeof nowMs === "number" ? nowMs : 0;
  const dt = anim && anim.last != null ? clamp(now - anim.last, 0, 500) : 16;   // first frame of a fade: one frame in
  if (anim) anim.last = now;
  const fade = (key, present, data) => {   // per-label alpha, eased in/out; returns {a, data}
    if (!anim) return present ? { a: 1, data } : null;
    const m = anim.labels || (anim.labels = {});
    const e = m[key] || (m[key] = { a: 0, data });
    if (present) { e.data = data; e.a = Math.min(1, e.a + dt / GFX_LIMITS.fadeInMs); } else e.a -= dt / GFX_LIMITS.fadeOutMs;
    if (e.a <= 0) { delete m[key]; return null; }
    return e;
  };
  ctx.clearRect(0, 0, w, h);
  ctx.save();

  // 1) compass strip, top centre: heading under the centre tick, N/E/S/W, her goal as a gold marker
  const cw = Math.round(w * 0.46), ch = Math.round(fs * 1.25), cx0 = Math.round((w - cw) / 2), cy0 = pad;
  fill(cx0, cy0, cw, ch, BG);
  const span = 120;   // degrees shown across the strip
  const hx = (deg) => cx0 + cw / 2 + (((deg - g.heading + 540) % 360) - 180) / span * cw;
  ctx.save(); ctx.beginPath(); ctx.rect(cx0, cy0, cw, ch); ctx.clip();
  for (let d = 0; d < 360; d += 15) {
    const x = hx(d); if (x < cx0 - 2 || x > cx0 + cw + 2) continue;
    const card = { 0: "N", 90: "E", 180: "S", 270: "W" }[d];   // her room's frame: 0 deg = +z
    ctx.strokeStyle = DIM; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, cy0 + ch - (card ? ch * 0.35 : ch * 0.2)); ctx.lineTo(x, cy0 + ch); ctx.stroke();
    if (card) text(card, x, cy0 + ch * 0.38, FG, Math.max(9, fs * 0.8), true, "center");
  }
  if (g.goal && g.goal.bearing != null) {
    const x = clamp(hx(g.goal.bearing), cx0 + 4 * u, cx0 + cw - 4 * u), y = cy0 + ch * 0.45, s = 4 * u;
    ctx.fillStyle = GOAL; ctx.beginPath(); ctx.moveTo(x, y - s); ctx.lineTo(x + s, y); ctx.lineTo(x, y + s); ctx.lineTo(x - s, y); ctx.closePath(); ctx.fill();
  }
  ctx.restore();
  ctx.fillStyle = ACCENT; ctx.beginPath(); ctx.moveTo(w / 2 - 3 * u, cy0 + ch + 4 * u); ctx.lineTo(w / 2 + 3 * u, cy0 + ch + 4 * u); ctx.lineTo(w / 2, cy0 + ch); ctx.fill();
  let topBand = cy0 + ch + 4 * u;

  // 2) her goal and reason: ONE short translucent line under the compass, quoted verbatim. Too long for the line at 9 px:
  //    it scrolls through the whole quote (a ticker: holds 1.5 s at the start, then 40 px/s, then starts again); never cut
  //    or reworded. A still picture (no clock) shows the start; the whole quote is always in her text block.
  if (g.goal) {
    const s = "\u201C" + g.goal.words + "\u201D" + (g.goal.reason ? " \u2014 \u201C" + g.goal.reason + "\u201D" : "");
    const maxW = Math.round(w * 0.9 - 2 * pad - 12 * u);
    let size = fs * 0.9; while (size > 9 && tw(s, size) > maxW) size -= 0.5;
    const full = tw(s, size), lh = size * 1.3, bw = Math.min(maxW, full) + 2 * pad + 12 * u, bh = lh + pad / 2;
    const bx = Math.round((w - bw) / 2), by = topBand + 2 * u;
    fill(bx, by, bw, bh, BG, 5 * u);
    icon(ctx, g.goal.state === "done" ? "flag" : "pip", bx + pad + 4 * u, by + bh / 2, 8 * u, GOAL);
    let off = 0;
    if (full > maxW && typeof nowMs === "number") {
      const run = full - maxW + 2 * size, period = 1500 + run / 0.04 + 1500;
      const ph = ((now % period) + period) % period;
      off = ph < 1500 ? 0 : Math.min(run, (ph - 1500) * 0.04);
    }
    ctx.save(); ctx.beginPath(); ctx.rect(bx + pad + 10 * u, by, maxW, bh); ctx.clip();
    text(s, bx + pad + 10 * u - off, by + bh / 2, FG, size, false);
    ctx.restore();
    placed.goalLine = { text: s, size, ticker: full > maxW, offset: off, run: Math.max(0, full - maxW) };
    topBand = by + bh;
  }

  // 3) status, top left: awake/asleep, machine heat, resting
  const sz = Math.round(fs * 1.35);
  let sx = pad;
  const badge = (fn) => { fill(sx, pad, sz, sz, BG, sz / 2); fn(sx + sz / 2, pad + sz / 2); sx += sz + 3 * u; };
  badge((x, y) => icon(ctx, g.awake ? "eye" : "moon", x, y, sz * 0.62, g.awake ? "#ffe680" : "#b9c4ff"));
  if (g.heatC != null) badge((x, y) => { const t = clamp((g.heatC - 40) / 50, 0, 1); icon(ctx, "therm", x, y, sz * 0.62, t > 0.7 ? "#ff6a4a" : t > 0.4 ? "#ffb04a" : "#7fd08a"); });
  if (g.rest) badge((x, y) => icon(ctx, "zz", x, y, sz * 0.62, "#b9c4ff"));

  // 4) needs and urges, bottom left: radial pips, the ring fills with the pressure; amber over 0.55
  const pr = Math.round(fs * 0.85);
  g.needs.forEach((n, i) => {
    const x = pad + pr + i * (2 * pr + 4 * u), y = h - pad - pr;
    fill(x - pr, y - pr, 2 * pr, 2 * pr, BG, pr);
    ctx.lineWidth = Math.max(2, 2.4 * u); ctx.strokeStyle = "rgba(255,255,255,0.18)"; ctx.beginPath(); ctx.arc(x, y, pr - 2 * u, 0, 7); ctx.stroke();
    ctx.strokeStyle = n.v >= 0.55 ? "#ffb04a" : "#7fd08a"; ctx.beginPath(); ctx.arc(x, y, pr - 2 * u, -Math.PI / 2, -Math.PI / 2 + n.v * 2 * Math.PI); ctx.stroke();
    const ic = NEED_ICON[n.name];
    if (ic) icon(ctx, ic, x, y, pr * 0.9, FG); else text(n.name.slice(0, 1).toUpperCase(), x, y + 0.5, FG, pr * 0.9, true, "center");
  });

  // 5) hands and pose, bottom right: hand slot (dashed when empty), pose figure, speed chevrons
  const hs = Math.round(fs * 1.6), hy = h - pad - hs;
  let hx0 = w - pad - hs;
  fill(hx0, hy, hs, hs, BG, 4 * u);
  pose(ctx, g.pose, hx0 + hs / 2, hy + hs / 2, hs * 0.8, FG);
  const chev = g.speed > 2 ? 3 : g.speed > 1 ? 2 : g.speed > 0.1 ? 1 : 0;
  for (let i = 0; i < chev; i++) { ctx.strokeStyle = ACCENT; ctx.lineWidth = 1.5 * u; ctx.beginPath(); ctx.moveTo(hx0 + hs - 5 * u, hy + 3 * u + i * 3 * u); ctx.lineTo(hx0 + hs - 3 * u, hy + 5 * u + i * 3 * u); ctx.lineTo(hx0 + hs - 1 * u, hy + 3 * u + i * 3 * u); ctx.stroke(); }
  hx0 -= hs + 3 * u;
  fill(hx0, hy, hs, hs, BG, 4 * u);
  const held = /^holding the (.+)$/.exec(g.hands), touching = /^touching (.+)$/.exec(g.hands), reaching = /^reaching for (.+)$/.exec(g.hands);
  if (held) { ctx.fillStyle = "rgba(124,212,255,0.35)"; rrect(ctx, hx0 + 3 * u, hy + 3 * u, hs - 6 * u, hs - 6 * u, 3 * u); ctx.fill(); text(held[1].slice(0, 1).toUpperCase(), hx0 + hs / 2, hy + hs / 2 + 0.5, FG, hs * 0.5, true, "center"); }
  else { ctx.save(); ctx.setLineDash([3 * u, 2 * u]); ctx.strokeStyle = DIM; ctx.lineWidth = 1.2 * u; rrect(ctx, hx0 + 3 * u, hy + 3 * u, hs - 6 * u, hs - 6 * u, 3 * u); ctx.stroke(); ctx.restore(); icon(ctx, "hand", hx0 + hs / 2, hy + hs / 2 + 2 * u, hs * 0.45, touching ? OK : reaching ? ACCENT : DIM); }
  const botBand = hy - 2 * u;

  // 6) reticle, small
  const rcx = w / 2, rcy = h / 2, rr = Math.max(4, Math.round(h / 60));
  ctx.strokeStyle = g.target ? (g.target.reach ? OK : ACCENT) : "rgba(255,255,255,0.7)"; ctx.lineWidth = 1.5 * u;
  ctx.beginPath(); ctx.arc(rcx, rcy, rr, 0, 7); ctx.stroke();

  // 7) dim labels for other nearby things (fade), then the target popup (fade)
  const scr = g.screen || { others: {} };
  const seen = new Set();
  for (const o of g.others) {
    const rc = scr.others && scr.others[o.id]; if (!rc) continue;
    seen.add("o:" + o.id);
    const e = fade("o:" + o.id, true, { o, rc });
    if (e) dimLabel(e.data.o, e.data.rc, e.a);
  }
  if (anim && anim.labels) for (const k of Object.keys(anim.labels)) if (k.startsWith("o:") && !seen.has(k)) { const e = fade(k, false); if (e) dimLabel(e.data.o, e.data.rc, e.a); }
  function dimLabel(o, rc, a) {
    const s = o.name + (typeof o.distance === "number" ? " " + o.distance.toFixed(1) + " m" : "");
    const size = Math.max(9, fs * 0.75), bw = tw(s, size) + 2 * pad, bh = size * 1.4;
    const x = clamp(rc.cx - bw / 2, pad, w - pad - bw), y = clamp(rc.y0 - bh - 3 * u, topBand + 2 * u, botBand - bh);
    ctx.globalAlpha = 0.65 * a; fill(x, y, bw, bh, "rgba(8,12,20,0.32)", bh / 2); text(s, x + pad, y + bh / 2, DIM, size, false); ctx.globalAlpha = 1;
  }
  const tKey = g.target ? "t:" + g.target.id : null;
  if (anim && anim.labels) for (const k of Object.keys(anim.labels)) if (k.startsWith("t:") && k !== tKey) { const e = fade(k, false); if (e) popup(e.data.t, e.data.rc, e.a); }
  if (g.target) { const e = fade(tKey, true, { t: g.target, rc: scr.target }); if (e) popup(e.data.t, e.data.rc, e.a); }
  function popup(t, rc, a) {
    ctx.globalAlpha = a;
    const reachCol = t.reach ? OK : GREY;
    // brackets on its projected bounds
    if (rc && rc.w > 4 && rc.h > 4) {
      const L = Math.max(4, Math.min(rc.w, rc.h) * 0.22);
      ctx.strokeStyle = reachCol; ctx.lineWidth = 1.6 * u; ctx.beginPath();
      for (const [x, y, dx, dy] of [[rc.x0, rc.y0, 1, 1], [rc.x1, rc.y0, -1, 1], [rc.x0, rc.y1, 1, -1], [rc.x1, rc.y1, -1, -1]]) { ctx.moveTo(x + dx * L, y); ctx.lineTo(x, y); ctx.lineTo(x, y + dy * L); }
      ctx.stroke();
    }
    const nameS = t.name + (typeof t.distance === "number" ? "  " + t.distance.toFixed(1) + " m" : "");
    const isz = Math.round(fs * 1.05), gap = 4 * u;
    const gauges = [];
    if (t.gauges) for (const [k, ic] of [["hardness", "hard"], ["roughness", "rough"], ["springiness", "spring"]]) if (typeof t.gauges[k] === "number") gauges.push({ ic, v: clamp(t.gauges[k], 0, 1) });
    const row1 = isz + tw(nameS, fs, true) + gap;
    const gW = gauges.length * (isz + 12 * u + gap) + (t.warmth ? isz + gap : 0) + (t.kg != null ? isz + tw(Math.round(t.kg * 10) / 10 + " kg", Math.max(9, fs * 0.8)) + gap : 0);
    const cW = t.chips.reduce((s, c) => s + isz + 2 * u + tw(c.verb, Math.max(9, fs * 0.8)) + gap * 2, 0);
    const bw = Math.min(w * 0.6, Math.max(row1, gW, cW) + 2 * pad);
    const rows = 1 + (gW > 0 ? 1 : 0) + (cW > 0 ? 1 : 0), rh = isz + 3 * u, bh = rows * rh + pad;
    // anchor: right of the bounds, else left; clamped inside the view and off the top/bottom bands
    const ax = rc ? rc.x1 : w / 2 + 3 * rr, ay = rc ? rc.y0 : h / 2 - bh / 2;
    let x = ax + 6 * u; if (x + bw > w - pad) x = (rc ? rc.x0 : w / 2 - 3 * rr) - 6 * u - bw;
    x = clamp(x, pad, w - pad - bw);
    const y = clamp(ay, topBand + 2 * u, botBand - bh);
    if (rc) { ctx.strokeStyle = "rgba(255,255,255,0.45)"; ctx.lineWidth = 1 * u; ctx.beginPath(); ctx.moveTo(x < rc.x0 ? x + bw : x, y + rh / 2 + pad / 2); ctx.lineTo(clamp(x < rc.x0 ? rc.x0 : rc.x1, 0, w), clamp(rc.y0 + Math.min(rc.h, 12 * u), 0, h)); ctx.stroke(); }
    fill(x, y, bw, bh, BG_STRONG, 5 * u);
    let ry = y + pad / 2 + rh / 2, rx = x + pad;
    // row 1: reach ring (green tick within reach, grey ring out of reach), name, distance
    ctx.strokeStyle = reachCol; ctx.lineWidth = 1.6 * u; ctx.beginPath(); ctx.arc(rx + isz / 2, ry, isz * 0.38, 0, 7); ctx.stroke();
    if (t.reach) { ctx.beginPath(); ctx.moveTo(rx + isz * 0.3, ry); ctx.lineTo(rx + isz * 0.45, ry + isz * 0.15); ctx.lineTo(rx + isz * 0.72, ry - isz * 0.17); ctx.stroke(); }
    text(nameS, rx + isz + gap, ry, FG, fs, true);
    placed.popup = { x, y, w: bw, h: bh, name: nameS, reach: t.reach };
    // row 2: gauges (icon + bar), warmth colour chip, weight
    if (gW > 0) {
      ry += rh; rx = x + pad;
      for (const gg of gauges) {
        icon(ctx, gg.ic, rx + isz / 2, ry, isz * 0.7, FG); rx += isz;
        ctx.fillStyle = "rgba(255,255,255,0.2)"; ctx.fillRect(rx, ry - 2 * u, 12 * u, 4 * u); ctx.fillStyle = ACCENT; ctx.fillRect(rx, ry - 2 * u, 12 * u * gg.v, 4 * u); rx += 12 * u + gap;
      }
      if (t.warmth) { ctx.fillStyle = WARM_COLOURS[t.warmth] || GREY; rrect(ctx, rx + 1, ry - isz * 0.35, isz * 0.7, isz * 0.7, 2 * u); ctx.fill(); icon(ctx, "therm", rx + isz * 0.35 + 1, ry, isz * 0.5, "rgba(0,0,0,0.6)"); rx += isz + gap; }
      if (t.kg != null) { icon(ctx, "weight", rx + isz / 2, ry, isz * 0.7, FG); text(Math.round(t.kg * 10) / 10 + " kg", rx + isz, ry, FG, Math.max(9, fs * 0.8)); }
    }
    // row 3: button glyph chips
    if (cW > 0) {
      ry += rh; rx = x + pad;
      for (const c of t.chips) { chip(ctx, c.btn, rx + isz / 2, ry, isz); rx += isz + 2 * u; text(c.verb, rx, ry, FG, Math.max(9, fs * 0.8)); rx += tw(c.verb, Math.max(9, fs * 0.8)) + gap * 2; }
    }
    ctx.globalAlpha = 1;
  }

  // 8) goal waypoint in the world: a gold diamond with the distance; off screen it waits at the edge with an arrow
  if (g.goal && scr.goal && g.goal.state !== "done") {
    const gp = scr.goal, s = 6 * u;
    let x = gp.x, y = gp.y; const off = gp.behind || x < pad || x > w - pad || y < topBand || y > botBand;
    x = clamp(x, pad + s, w - pad - s); y = clamp(y, topBand + s + 2 * u, botBand - s - fs * 1.3);
    if (gp.behind) { x = gp.x < w / 2 ? pad + s : w - pad - s; }
    ctx.fillStyle = GOAL; ctx.strokeStyle = "rgba(0,0,0,0.5)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, y - s); ctx.lineTo(x + s * 0.75, y); ctx.lineTo(x, y + s); ctx.lineTo(x - s * 0.75, y); ctx.closePath(); ctx.fill(); ctx.stroke();
    if (off) { const dir = x < w / 2 ? -1 : 1; ctx.beginPath(); ctx.moveTo(x + dir * s * 1.8, y); ctx.lineTo(x + dir * s * 1.1, y - s * 0.5); ctx.lineTo(x + dir * s * 1.1, y + s * 0.5); ctx.fill(); }
    if (typeof g.goal.left_m === "number") { const ds = g.goal.left_m.toFixed(1) + " m", dw = tw(ds, Math.max(9, fs * 0.8)) + 2 * pad, dh = fs * 1.2, dx = clamp(x - dw / 2, pad, w - pad - dw); fill(dx, y + s + 2 * u, dw, dh, BG, dh / 2); text(ds, dx + pad, y + s + 2 * u + dh / 2, GOAL, Math.max(9, fs * 0.8), true); }
    placed.waypoint = { x, y, off };
  }

  // 9) toasts: events slide in from the right under the top band and fade out
  const live = g.events.filter((e) => typeof e.ageMs === "number" && e.ageMs >= 0 && e.ageMs < GFX_LIMITS.toastMs).slice(-GFX_LIMITS.maxToasts);
  placed.toasts = [];
  live.forEach((e, i) => {
    const size = Math.max(9, fs * 0.8), maxW = w * 0.38;
    let s = e.text || e.kind; while (tw(s, size) > maxW - 2 * pad - 12 * u && s.length > 8) s = s.slice(0, -2);
    if (s !== (e.text || e.kind)) s = s.replace(/\s*\S*$/, "") + "\u2026";
    const bw = tw(s, size) + 2 * pad + 12 * u, bh = size * 1.5;
    const slide = 1 - clamp(e.ageMs / GFX_LIMITS.toastSlideMs, 0, 1), fadeA = clamp((GFX_LIMITS.toastMs - e.ageMs) / GFX_LIMITS.toastFadeMs, 0, 1);
    const x = w - pad - bw + slide * (bw + pad), y = topBand + 4 * u + i * (bh + 3 * u);
    ctx.globalAlpha = fadeA; fill(x, y, bw, bh, BG_STRONG, bh / 2);
    icon(ctx, EVENT_ICON[e.kind] || "pip", x + pad + 4 * u, y + bh / 2, 8 * u, e.kind === "blocked" ? "#ff8a6a" : e.kind === "arrived" ? GOAL : ACCENT);
    text(s, x + pad + 11 * u, y + bh / 2, FG, size); ctx.globalAlpha = 1;
    placed.toasts.push({ kind: e.kind, text: s, x, alpha: fadeA });
  });
  ctx.restore();
  return { rects, placed };
}

/** Fraction of the view the HUD's backgrounds cover (union, on a coarse grid). The HUD keeps this <= 0.30. */
export function coverage(rects, w, h, cell = 2) {
  const cols = Math.ceil(w / cell), rows = Math.ceil(h / cell), hit = new Uint8Array(cols * rows);
  for (const [x, y, rw, rh] of rects) {
    const c0 = clamp(Math.floor(x / cell), 0, cols), c1 = clamp(Math.ceil((x + rw) / cell), 0, cols);
    const r0 = clamp(Math.floor(y / cell), 0, rows), r1 = clamp(Math.ceil((y + rh) / cell), 0, rows);
    for (let r = r0; r < r1; r++) hit.fill(1, r * cols + c0, r * cols + c1);
  }
  let n = 0; for (const v of hit) n += v;
  return n / hit.length;
}
