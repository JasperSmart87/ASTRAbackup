// ASTRA_BODY_SIGNAL_PLAIN checks for the browser side (node >= 18, no browser needed).
// usage: node body_signal_plain_check.mjs <impulse.mjs> <vessel_glb.mjs> [<old impulse.mjs> <old vessel_glb.mjs>]
// Prints one JSON object: {name: {ok, ...detail}}. Exit code 1 if any check fails.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [impPath, vesPath, oldImpPath, oldVesPath] = process.argv.slice(2);
const imp = await import(pathToFileURL(impPath).href);
const oldImp = oldImpPath ? await import(pathToFileURL(oldImpPath).href + "?old") : null;
const vesSrc = readFileSync(vesPath, "utf8");
const oldVesSrc = oldVesPath ? readFileSync(oldVesPath, "utf8") : null;

function worldFn(src) {
  const s = src.indexOf("let _world;");
  const e = src.indexOf("// Her own deliberate action holds an offer off");
  if (s < 0 || e < 0) throw new Error("world block not found");
  return new Function("ctx", "let {_sight,_impulses,_peoplePresent,_lastTouchWall,vrmDriver,_lookedAt} = ctx;\n"
    + src.slice(s, e) + "\nctx._lastTouchWall = _lastTouchWall; return _world;");
}
function actFn(src) {
  const s = src.indexOf("function actOnUrge(urge) {");
  let i = src.indexOf("{", s), depth = 0;
  for (; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") { depth--; if (depth === 0) break; }
  }
  const body = src.slice(s, i + 1);
  return new Function("ctx", "let {vrmDriver,_intended,activeFace,actionQueue,loco,goTo,settings,homeWorld,_useHeld,"
    + "bodyChoose,showCaption,_impulses,_useThing,_nightAckTake,fetch} = ctx;\n" + body + "\nreturn actOnUrge;");
}
const SIGHT_ALONE = { candidates: [
  { id: "viewer", social: true, angularSize: 0.6 },   // ~34 degrees: the camera, close
  { id: "mirror", social: true, angularSize: 0.3 },   // her reflection
  { id: "tree6", social: false, angularSize: 0.2 },
] };
const SIGHT_PERSON = SIGHT_ALONE;   // same picture: whether the viewer is a person is the server's evidence

function ns0() { return { events: [], _loadEma: 0.25, breathPhase: 0, resting: null, t: 0 }; }
function run(mod, src, { plain, people = false, touchAgo = null, seconds = 300, start = 0.85, sight = SIGHT_ALONE,
                         onStep = null, st = null } = {}) {
  const state = st || mod.createImpulses();
  if (plain) state.plain = true;
  state.levels.quiet = start;
  // keep every other appetite sated so quiet is the one speaking
  const ns = ns0();
  const wf = worldFn(src);
  const ctx = { _sight: sight, _impulses: state, _peoplePresent: people,
                _lastTouchWall: 0, vrmDriver: { ns }, _lookedAt: true };
  if (touchAgo != null) ns.events.push({ kind: "touch_soft", intensity: 0.01, at: 0, wall: Date.now() / 1000 - touchAgo });
  const urges = [];
  const dt = 0.05;
  for (let k = 0; k < seconds / dt; k++) {
    for (const n of Object.keys(state.levels)) if (n !== "quiet") state.levels[n] = 1;
    ns.t += dt;
    const w = wf(ctx);
    const u = mod.stepImpulses(state, ns, dt, w);
    if (u) urges.push({ t: +state.t.toFixed(2), ...u });
    if (onStep) onStep(state, u, ctx);
  }
  return { state, urges };
}

const out = {};
const check = (name, ok, detail = {}) => { out[name] = { ok: !!ok, ...detail }; };

// 1. switch off: the patched module and vessel world block behave exactly as the originals
if (oldImp) {
  const traceOf = (mod, src) => {
    const r = run(mod, src, { plain: false, seconds: 400, start: 0.9, people: true });
    let st = r.state; imp.answerOffer && null;
    return JSON.stringify({ urges: r.urges, levels: st.levels, since: st.since, said: r.urges.map((u) => mod.describeUrge(u)) });
  };
  const a = traceOf(imp, vesSrc), b = traceOf(oldImp, oldVesSrc);
  // and the yield path, switch off
  const yieldTrace = (mod, src) => {
    const r = run(mod, src, { plain: false, seconds: 300, start: 0.05 });
    const st = r.state;
    const offer = st.offer;
    const ok = offer && mod.answerOffer(st, { seq: offer.id, choice: "yield" });
    const r2 = run(mod, src, { plain: false, seconds: 120, start: st.levels.quiet, st });
    return JSON.stringify({ ok, urges: r.urges.concat(r2.urges).map((u) => ({ ...u, said: mod.describeUrge(u) })) });
  };
  const ya = yieldTrace(imp, vesSrc), yb = yieldTrace(oldImp, oldVesSrc);
  check("switch_off_identical_trace", a === b && ya === yb, { bytes: a.length + ya.length });
}

// 2. alone on screen (viewer + mirror in view, no person): quiet is not depleted
{
  const on = run(imp, vesSrc, { plain: true, seconds: 300, start: 0.5 });
  const off = run(imp, vesSrc, { plain: false, seconds: 300, start: 0.5 });
  check("alone_viewer_mirror_do_not_deplete", on.state.levels.quiet > 0.5 && off.state.levels.quiet < 0.5,
        { on_quiet_after_300s: +on.state.levels.quiet.toFixed(3), off_quiet_after_300s: +off.state.levels.quiet.toFixed(3) });
}
// 3. a real person present (server evidence), or a recent touch: the viewer counts, quiet depletes
{
  const p = run(imp, vesSrc, { plain: true, people: true, seconds: 120, start: 0.85 });
  const t = run(imp, vesSrc, { plain: true, touchAgo: 5, seconds: 20, start: 0.85 });
  const old = run(imp, vesSrc, { plain: true, touchAgo: 120, seconds: 20, start: 0.85 });
  check("real_person_still_depletes", p.state.levels.quiet < 0.85 && t.state.levels.quiet < 0.85 && old.state.levels.quiet >= 0.85,
        { person_quiet_after_120s: +p.state.levels.quiet.toFixed(3), touch5s_quiet_after_20s: +t.state.levels.quiet.toFixed(3),
          touch120s_quiet_after_20s: +old.state.levels.quiet.toFixed(3) });
  // mirror alone never counts, even with a person
  const wf = worldFn(vesSrc);
  const w = wf({ _sight: { candidates: [{ id: "mirror", social: true, angularSize: 0.5 }] }, _impulses: { plain: true },
                 _peoplePresent: true, _lastTouchWall: 0, vrmDriver: { ns: ns0() }, _lookedAt: false });
  check("mirror_never_company", w.alone === true && w.nearestSocial === 0, { world: w });
}
// 4. the quiet timer resets when quiet recovers
{
  const st = imp.createImpulses();
  run(imp, vesSrc, { plain: true, people: true, seconds: 200, start: 0.4, st });
  const sinceDepleted = st.since.quiet;
  run(imp, vesSrc, { plain: true, people: false, seconds: 200, start: st.levels.quiet, st });
  const sinceAfter = st.since.quiet;
  const st2 = imp.createImpulses();
  run(imp, vesSrc, { plain: false, people: true, seconds: 200, start: 0.4, st: st2 });
  run(imp, vesSrc, { plain: false, people: false, seconds: 200, start: st2.levels.quiet, st: st2 });
  check("quiet_timer_resets", sinceDepleted > 150 && sinceAfter < 200 && st2.since.quiet >= 399,
        { on_since_while_depleted: Math.round(sinceDepleted), on_since_after_recovering: Math.round(sinceAfter),
          on_quiet_level: +st.levels.quiet.toFixed(3), off_since_after_same: Math.round(st2.since.quiet) });
}
// 5. yield: the chosen action is raised, quiet is fed, and the offer does not come straight back
function yieldScenario(mod, src, plain) {
  const st = mod.createImpulses();
  const r1 = run(mod, src, { plain, people: true, seconds: 120, start: 0.05, st });
  const offer = st.offer;
  const answered = !!offer && mod.answerOffer(st, { seq: offer.id, choice: "yield" });
  const qAtYield = st.levels.quiet;
  let acted = 0;
  const after = [];
  // the body is busy with her own intention for the first 8 s, then acts
  const r2 = run(mod, src, { plain, people: true, seconds: 700, start: st.levels.quiet, st, onStep: (s, u) => {
    if (u && u.chosen) {
      if (s.t - (s.forceYieldT || 0) > 8 || !plain) { acted++; if (plain) { s.forceYield = null; s.forceYieldT = 0; } }
    }
  } });
  for (const u of r2.urges) after.push({ t: u.t, offered: !!u.offered, chosen: !!u.chosen, involuntary: !!u.involuntary, said: mod.describeUrge(u) });
  const firstReoffer = after.find((u) => u.offered);
  const t0 = r1.urges.length ? r1.state.t : 0;
  return { answered, qAtYield: +qAtYield.toFixed(3), chosen: after.filter((u) => u.chosen).length, acted,
           firstChosen: after.find((u) => u.chosen), reofferAfterS: firstReoffer ? +(firstReoffer.t - 120).toFixed(1) : null,
           quietMax90s: null, st };
}
{
  const on = yieldScenario(imp, vesSrc, true);
  const off = yieldScenario(imp, vesSrc, false);
  // quiet fed during the solitude window (people present the whole time)
  const st = imp.createImpulses();
  run(imp, vesSrc, { plain: true, people: true, seconds: 120, start: 0.05, st });
  imp.answerOffer(st, { seq: st.offer.id, choice: "yield" });
  const q0 = st.levels.quiet;
  run(imp, vesSrc, { plain: true, people: true, seconds: 60, start: st.levels.quiet, st });
  const q60 = st.levels.quiet;
  check("yield_acts_feeds_quiet_no_immediate_reoffer",
        on.answered && on.chosen >= 2 && on.acted === 1 && q60 > q0 + 0.5 && (on.reofferAfterS === null || on.reofferAfterS >= 600)
        && off.reofferAfterS !== null && off.reofferAfterS < 60,
        { on_chosen_raised: on.chosen, on_acted: on.acted, on_first_chosen_said: on.firstChosen && on.firstChosen.said,
          on_quiet_at_yield: +q0.toFixed(3), on_quiet_60s_later: +q60.toFixed(3),
          on_reoffer_after_s: on.reofferAfterS, off_reoffer_after_s: off.reofferAfterS });
}
// 6. actOnUrge: her yield runs the full action; her own intention or speech still goes first
{
  const mk = (src, extra = {}) => {
    const calls = [];
    const ctx = { vrmDriver: { ns: { resting: null, io: { breathDepth: 0.5 } } }, _intended: null, activeFace: () => null,
                  actionQueue: { current: null, enqueue() {} }, loco: { yaw: 0, pos: { x: 0, z: 0 } },
                  goTo: (x, z) => calls.push(Math.hypot(x, z)), settings: {}, homeWorld: null, _useHeld: false,
                  bodyChoose: () => null, showCaption() {}, _impulses: { plain: true }, _useThing: () => false,
                  _nightAckTake() {}, fetch: () => Promise.resolve(null), ...extra };
    return { act: actFn(src)(ctx), calls, ctx };
  };
  const u = { appetite: "quiet", kind: "settle", chosen: true, involuntary: false, insistence: 1 };
  const a = mk(vesSrc); const r1 = a.act(u);
  const b = mk(vesSrc, { _intended: { verb: "approach", id: "tree6" } }); const r2 = b.act(u);
  const c = mk(vesSrc, { vrmDriver: { ns: { resting: { reason: "chosen_rest" }, io: {} } } }); const r3 = c.act(u);
  const d = mk(vesSrc, { _impulses: {} }); const r4 = d.act({ ...u, involuntary: true });   // switch off: old chosen urge
  check("act_on_yield", r1 === "turned away" && Math.abs(a.calls[0] - 1.2) < 1e-9 && r2 === null && r3 === null
        && r4 === "turned away" && Math.abs(d.calls[0] - 1.2) < 1e-9,
        { plain_chosen: [r1, a.calls[0]], while_her_intention: r2, while_resting: r3, off_old_chosen: [r4, d.calls[0]] });
}
// 7. no first person in any body-signal string the browser makes when on
{
  const lines = [];
  for (const appetite of Object.keys(imp.APPETITES)) {
    for (const v of [{}, { insistence: 0.7 }, { offered: true, insistence: 1 }, { involuntary: true, insistence: 1 },
                     { chosen: true, insistence: 1 }]) {
      const u = { appetite, kind: imp.APPETITES[appetite].urge, want: imp.APPETITES[appetite].want, without: 725,
                  pressure: 1.1, plain: true, insistence: 0.2, ...v };
      lines.push(imp.describeUrge(u));
    }
  }
  const bad = lines.filter((l) => /\b(I|my|me|mine|myself|I'm|I am)\b/.test(l) || !l.startsWith("Body: "));
  check("no_first_person_js", bad.length === 0 && lines.length === 30, { bad, sample: lines.filter((_, i) => i % 5 === 0 || i === 27) });
}
console.log(JSON.stringify(out, null, 1));
process.exit(Object.values(out).every((c) => c.ok) ? 0 : 1);
