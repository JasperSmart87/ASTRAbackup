// Headless tests for ASTRA_VESSEL_HIDDEN_ROBUST (astra_hidden_robust.mjs). Run: node --test Test/test_hidden_robust.mjs
// They emulate document.hidden / visibilitychange and a page whose own timers are throttled (they never fire), with a
// separate worker clock that does keep time. No browser, no three.js, no theme.
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const mod = await import(pathToFileURL(path.join(here, "..", "static", "js", "astra_hidden_robust.mjs")).href);
const { retryFetch, createTimerWorker, createHiddenRobust, stepMode, DEFAULTS, tickerNeedsPageFallback } = mod;

// ---- fakes
class WorkerClock {
  constructor() { this.now = 0; this.jobs = []; this.seq = 0; }
  advance(ms) {
    const end = this.now + ms;
    for (;;) {
      this.jobs.sort((a, b) => a.at - b.at);
      const j = this.jobs[0];
      if (!j || j.at > end) break;
      this.now = j.at; this.jobs.shift(); j.fire();
      if (j.every) { j.at += j.every; this.jobs.push(j); }
    }
    this.now = end;
  }
}
function fakeEnv({ workerClock = new WorkerClock(), hidden = false, workers = true, fetchImpl } = {}) {
  const listeners = [];
  const doc = { hidden, addEventListener: (t, f) => { if (t === "visibilitychange") listeners.push(f); } };
  const pageTimers = [];   // the throttled page: its setTimeout never fires on its own
  class FakeWorker {
    constructor() { this.terminated = false; FakeWorker.last = this; }
    postMessage(d) {
      if (this.terminated) return;
      if (d.every) workerClock.jobs.push({ at: workerClock.now + d.every, every: d.every, fire: () => this.onmessage({ data: { tick: d.id } }) });
      else workerClock.jobs.push({ at: workerClock.now + d.ms, fire: () => this.onmessage({ data: { done: d.id } }) });
    }
    terminate() { this.terminated = true; workerClock.jobs = []; }
  }
  const env = {
    document: doc,
    Worker: workers ? FakeWorker : undefined,
    Blob: class { constructor(p) { this.p = p; } },
    URL: { createObjectURL: () => "blob:fake" },
    setTimeout: (fn, ms) => { pageTimers.push({ fn, ms }); return pageTimers.length; },
    random: () => 0.5,
    log: (e, d) => env.logs.push([e, d]),
    logs: [],
    fetch: fetchImpl,
  };
  return { env, doc, listeners, workerClock, pageTimers, FakeWorker, setHidden(v) { doc.hidden = v; for (const f of listeners) f(); } };
}
const ok = (status = 200) => ({ status, ok: status < 400 });
const tfail = () => Object.assign(new TypeError("Failed to fetch"), {});

// ---- retryFetch
test("a 'Failed to fetch' is retried with backoff and then succeeds", async () => {
  let n = 0; const sleeps = [];
  const f = async () => { n++; if (n < 3) throw tfail(); return ok(); };
  const r = await retryFetch(f, "/x", { method: "POST", body: "{}" }, { sleep: async (ms) => sleeps.push(ms), random: () => 0.5, log: () => {} });
  assert.equal(r.status, 200); assert.equal(n, 3); assert.deepEqual(sleeps, [200, 700]);
});
test("503 and 429 are retried; 500 and 404 are returned as they are", async () => {
  for (const [s, calls] of [[503, 4], [429, 4], [500, 1], [404, 1]]) {
    let n = 0;
    const r = await retryFetch(async () => { n++; return ok(s); }, "/x", {}, { sleep: async () => {}, log: () => {} });
    assert.equal(r.status, s); assert.equal(n, calls, "status " + s);
  }
});
test("gives up after the last delay and throws the error", async () => {
  let n = 0; const logs = [];
  await assert.rejects(retryFetch(async () => { n++; throw tfail(); }, "/x", {}, { sleep: async () => {}, log: (e) => logs.push(e) }), /Failed to fetch/);
  assert.equal(n, 4); assert.ok(logs.includes("fetch_retry_gave_up"));
});
test("an abort is never retried, and an aborted signal stops the retries", async () => {
  let n = 0;
  await assert.rejects(retryFetch(async () => { n++; throw Object.assign(new Error("x"), { name: "AbortError" }); }, "/x", {}, { sleep: async () => {} }));
  assert.equal(n, 1);
  const ac = new AbortController(); n = 0;
  await assert.rejects(retryFetch(async () => { n++; ac.abort(); throw tfail(); }, "/x", { signal: ac.signal }, { sleep: async () => {} }));
  assert.equal(n, 1);
});
test("the same body string is sent on every attempt", async () => {
  const bodies = []; let n = 0;
  await retryFetch(async (u, init) => { bodies.push(init.body); if (++n < 2) throw tfail(); return ok(); }, "/x", { body: '{"a":1}' }, { sleep: async () => {} });
  assert.deepEqual(bodies, ['{"a":1}', '{"a":1}']);
});

// ---- timer worker
test("a worker sleep completes while the page's own timers are throttled (never fire)", async () => {
  const h = fakeEnv();
  const tw = createTimerWorker(h.env);
  assert.equal(tw.ok, true);
  let done = false; const p = tw.sleep(700).then(() => { done = true; });
  h.workerClock.advance(699); await Promise.resolve(); assert.equal(done, false);
  h.workerClock.advance(1); await p; assert.equal(done, true);
  assert.equal(h.pageTimers.length, 0, "the page timer was not used");
});
test("a worker tick repeats every interval", () => {
  const h = fakeEnv(); const tw = createTimerWorker(h.env); let k = 0;
  assert.equal(tw.tick(1000, () => k++), true);
  h.workerClock.advance(5500); assert.equal(k, 5);
});
test("no Worker: sleep falls back to the page timer and tick says so", async () => {
  const h = fakeEnv({ workers: false }); const tw = createTimerWorker(h.env);
  assert.equal(tw.ok, false); assert.equal(tw.tick(1000, () => {}), false);
  tw.sleep(300); assert.deepEqual(h.pageTimers.map((t) => t.ms), [300]);
});
test("a worker that errors hands its pending sleeps to the page timer", () => {
  const h = fakeEnv(); const tw = createTimerWorker(h.env);
  tw.sleep(400); h.FakeWorker.last.onerror(); assert.equal(tw.ok, false);
  assert.deepEqual(h.pageTimers.map((t) => t.ms), [400]);
});

// ---- visibility and policy
test("hidden changes the policy, and visibilitychange reaches the callback", () => {
  const h = fakeEnv(); const hr = createHiddenRobust(h.env); const seen = [];
  assert.equal(hr.watchVisibility((v) => seen.push(v)), true);
  assert.equal(hr.stallMs(), DEFAULTS.stallVisibleMs); assert.equal(hr.pollGapMs(), DEFAULTS.pollGapVisibleMs);
  h.setHidden(true);
  assert.deepEqual(seen, [true]);
  assert.equal(hr.stallMs(), DEFAULTS.stallHiddenMs); assert.equal(hr.pollGapMs(), DEFAULTS.pollGapHiddenMs);
  assert.equal(hr.substeps(60), DEFAULTS.substepsHidden); assert.equal(hr.substeps(0), 1);
  h.setHidden(false); assert.deepEqual(seen, [true, false]); assert.equal(hr.substeps(60), DEFAULTS.substepsVisible);
});

// ---- the physics catch-up, as the page's watchdog uses it (same formula as astra_vessel_glb.mjs _watchdog)
function runHidden(h, hr, realSeconds, tickMs) {
  let bodyTime = 0, lastTick = 0, lastStep = 0, clock = 0;
  const watchdog = () => {
    const gap = clock - lastTick;
    if (gap < hr.stallMs()) { lastStep = clock; return; }
    const real = Math.min(clock - lastStep, 60000) / 1000;
    bodyTime += hr.substeps(real) * 0.05; lastStep = clock;
  };
  for (clock = tickMs; clock <= realSeconds * 1000; clock += tickMs) watchdog();   // rAF never runs: lastTick stays 0
  return bodyTime;
}
test("hidden for two minutes: a one-second worker tick keeps the body at real time", () => {
  const h = fakeEnv({ hidden: true }); const hr = createHiddenRobust(h.env);
  const t = runHidden(h, hr, 120, DEFAULTS.tickMs);
  assert.ok(t >= 114 && t <= 121, "body time " + t);
});
test("the same two minutes on a page timer throttled to once a minute falls far behind", () => {
  const h = fakeEnv({ hidden: false }); const hr = createHiddenRobust(h.env);   // old thresholds, old cadence
  const t = runHidden(h, hr, 120, 60000);
  assert.ok(t < 12, "body time " + t);
});

// ---- honest acks
test("a command arriving while the body is paused hidden is acknowledged as held, not as running", () => {
  const h = fakeEnv({ hidden: true }); const hr = createHiddenRobust(h.env);
  const ops = [{ op: "go", id: "vi1-6", target: "bed", source: "pad" }, { op: "say", id: "s1" }, { op: "stop", id: "x" }, { op: "go" }];
  const info = hr.intakeInfo(ops, 30000);
  assert.equal(info.mode, "paused_hidden"); assert.equal(info.hidden, true); assert.equal(info.n, 4);
  assert.equal(info.acks.length, 1);
  const a = info.acks[0];
  assert.equal(a.op, "go"); assert.equal(a.detail.command_id, "vi1-6"); assert.equal(a.detail.target, "bed"); assert.equal(a.detail.outcome, "requested");
  assert.match(a.detail.reason, /page hidden: the body has not stepped for 30 s/);
});
test("no ack while it is catching up, or while the page is shown", () => {
  const h = fakeEnv({ hidden: true }); const hr = createHiddenRobust(h.env);
  assert.equal(hr.intakeInfo([{ op: "go", id: "a" }], 3000).acks.length, 0);
  assert.equal(hr.intakeInfo([{ op: "go", id: "a" }], 3000).mode, "worker_catchup");
  h.setHidden(false);
  const v = hr.intakeInfo([{ op: "go", id: "a" }], 99999);
  assert.equal(v.mode, "frames"); assert.equal(v.acks.length, 0);
});
test("stepMode is a pure function of hidden and time since the last step", () => {
  assert.equal(stepMode(false, 1e9), "frames");
  assert.equal(stepMode(true, 10000), "worker_catchup");
  assert.equal(stepMode(true, 10001), "paused_hidden");
});

// ---- the report POST while hidden: a failed fetch is retried on the worker clock, not the throttled page timer
test("hr.fetch retries a lost report on the worker clock while hidden", async () => {
  let n = 0;
  const h = fakeEnv({ hidden: true, fetchImpl: async () => { if (++n === 1) throw tfail(); return ok(); } });
  const hr = createHiddenRobust(h.env);
  const p = hr.fetch("/vessel/interoception", { method: "POST", body: "{}" });
  await new Promise((r) => setImmediate(r));
  h.workerClock.advance(200); const r = await p;
  assert.equal(r.status, 200); assert.equal(n, 2);
  assert.equal(h.pageTimers.length, 0);
  assert.ok(h.env.logs.some(([e]) => e === "fetch_retry_ok"));
});
// ---- page fallback when the worker ticker dies or goes silent
test("tickerNeedsPageFallback: a live worker that is ticking does not steal the page timer", () => {
  assert.equal(tickerNeedsPageFallback(true, true, 1000, 4000), false);
  assert.equal(tickerNeedsPageFallback(true, true, 4000, 4000), false);
});
test("tickerNeedsPageFallback: a dead or silent worker, or no ticker, needs the page interval", () => {
  assert.equal(tickerNeedsPageFallback(false, true, 0, 4000), true, "ticker never started");
  assert.equal(tickerNeedsPageFallback(true, false, 0, 4000), true, "worker errored (ok=false)");
  assert.equal(tickerNeedsPageFallback(true, true, 4001, 4000), true, "ticker went silent");
  assert.equal(tickerNeedsPageFallback(true, true, NaN, 4000), true, "no watchdog stamp yet");
});
test("after the timer worker errors, ok is false and the page interval must take over", () => {
  const h = fakeEnv(); const tw = createTimerWorker(h.env); let k = 0;
  assert.equal(tw.tick(1000, () => k++), true);
  h.workerClock.advance(2000); assert.equal(k, 2);
  h.FakeWorker.last.onerror();
  assert.equal(tw.ok, false);
  assert.equal(tickerNeedsPageFallback(true, tw.ok, 0, 4000), true);
});
