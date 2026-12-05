/* ASTRA_VESSEL_HIDDEN_ROBUST (Wren for Jasper, 29 Nov 2026; settings.hidden_robust from GET /vessel/settings).
 *
 * The body page keeps answering commands while it is hidden or in a background tab. Browsers stop rAF there and slow the
 * page's own timers (once a minute after 5 min hidden); a dedicated worker's timer is not slowed that way. Seen in 7 days:
 * 30 pad commands got no answer inside 120 s while the page was open, and about 4% of the page's report POSTs failed
 * with "Failed to fetch" and were simply lost.
 *
 * Pure helpers only (no DOM, no three.js), loaded by dynamic import when the flag is on, so a failure to load leaves the
 * page exactly as it was. Everything the environment provides is passed in, so it runs headless in tests.
 */
export const DEFAULTS = Object.freeze({
  retryDelaysMs: [200, 700, 1800],
  stallVisibleMs: 4000, stallHiddenMs: 1200,
  substepsVisible: 40, substepsHidden: 100,
  pollGapVisibleMs: 1500, pollGapHiddenMs: 900,
  tickMs: 1000,
  pausedAfterMs: 10000,
  stepS: 0.05,
});

const NO_ACK_OPS = new Set(["say", "wait", "clearPose", "stop"]);

export function isRetryableStatus(s) { return s === 429 || s === 502 || s === 503 || s === 504; }
function isAbort(e) { return !!(e && (e.name === "AbortError" || e.name === "TimeoutError")); }

/* fetch with a few retries and a backoff. A network error (TypeError "Failed to fetch") or a 429/502/503/504 is retried;
 * an abort (the caller's own cut-off) never is. Bodies are strings, so the same init is safe to send again. */
export async function retryFetch(fetchFn, url, init, o = {}) {
  const delays = o.delays || DEFAULTS.retryDelaysMs;
  const sleep = o.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const log = o.log || (() => {});
  const rnd = o.random || Math.random;
  const signal = init && init.signal;
  const wait = (i) => sleep(Math.round(delays[i] * (0.8 + 0.4 * rnd())));
  let attempt = 0;
  for (;;) {
    try {
      const r = await fetchFn(url, init);
      if (r && isRetryableStatus(r.status) && attempt < delays.length && !(signal && signal.aborted)) {
        log("fetch_retry", "status=" + r.status + " attempt=" + (attempt + 1));
        await wait(attempt); attempt++; continue;
      }
      if (attempt > 0) log("fetch_retry_ok", "after=" + attempt + " status=" + (r && r.status));
      return r;
    } catch (e) {
      if (isAbort(e) || (signal && signal.aborted) || attempt >= delays.length) {
        if (attempt > 0) log("fetch_retry_gave_up", "after=" + attempt + " error=" + ((e && e.name) || "fetch"));
        throw e;
      }
      log("fetch_retry", "error=" + ((e && e.name) || "fetch") + " attempt=" + (attempt + 1));
      await wait(attempt); attempt++;
    }
  }
}

/* A sleep and a repeating tick that run on a dedicated worker's timer, which a hidden page does not slow. */
export function createTimerWorker(env) {
  let w = null;
  let seq = 0;
  const pending = new Map();
  const ticks = new Map();
  const fallback = (ms, fn) => env.setTimeout(fn, ms);
  const flush = () => { for (const [, p] of pending) fallback(p.ms, p.res); pending.clear(); };
  try {
    if (env.Worker && env.Blob && env.URL && env.URL.createObjectURL) {
      const src = "onmessage=function(e){var d=e.data;if(d.every){setInterval(function(){postMessage({tick:d.id});},d.every);}"
        + "else{setTimeout(function(){postMessage({done:d.id});},d.ms);}};";
      w = new env.Worker(env.URL.createObjectURL(new env.Blob([src], { type: "text/javascript" })));
      w.onmessage = (e) => {
        const d = e.data || {};
        if (d.done != null) { const p = pending.get(d.done); if (p) { pending.delete(d.done); p.res(); } }
        else if (d.tick != null && ticks.has(d.tick)) { try { ticks.get(d.tick)(); } catch (_) {} }
      };
      w.onerror = () => { w = null; flush(); };
    }
  } catch (_) { w = null; }
  return {
    get ok() { return !!w; },
    sleep(ms) {
      return new Promise((res) => {
        if (!w) { fallback(ms, res); return; }
        const id = ++seq;
        pending.set(id, { ms, res });
        try { w.postMessage({ id, ms }); } catch (_) { pending.delete(id); fallback(ms, res); }
      });
    },
    /* true when a worker now calls cb every `ms`; false means the caller's own timer must carry on */
    tick(ms, cb) {
      if (!w) return false;
      const id = ++seq;
      ticks.set(id, cb);
      try { w.postMessage({ id, every: ms }); return true; } catch (_) { ticks.delete(id); return false; }
    },
    dispose() { try { if (w) w.terminate(); } catch (_) {} w = null; flush(); ticks.clear(); },
  };
}

/* hidden + no step for a while = the body is paused; hidden and stepping = worker catch-up; shown = frames */
/* True when the page's own interval must run the watchdog.
 * startTicker() returning true sets a flag that used to mute the page timer
 * forever. If the worker later errors (ok becomes false) or goes silent,
 * that flag would leave command polling dead while interoception (its own
 * timer) kept going. 30 Nov 2026, after the 20:51 restart. */
export function tickerNeedsPageFallback(ticking, timersOk, sinceWatchdogMs, silenceMs = 4000) {
  if (!ticking) return true;
  if (!timersOk) return true;
  return !Number.isFinite(sinceWatchdogMs) || sinceWatchdogMs > silenceMs;
}

export function stepMode(hidden, sinceStepMs, pausedAfterMs = DEFAULTS.pausedAfterMs) {
  if (!hidden) return "frames";
  return sinceStepMs > pausedAfterMs ? "paused_hidden" : "worker_catchup";
}

export function createHiddenRobust(env) {
  const D = DEFAULTS;
  const doc = env.document;
  const hidden = () => !!(doc && doc.hidden);
  const timers = createTimerWorker(env);
  const log = env.log || (() => {});
  return {
    timers,
    hidden,
    fetch: (url, init) => retryFetch(env.fetch, url, init, { sleep: timers.sleep, log, random: env.random }),
    stallMs: () => (hidden() ? D.stallHiddenMs : D.stallVisibleMs),
    pollGapMs: () => (hidden() ? D.pollGapHiddenMs : D.pollGapVisibleMs),
    /* body steps owed for `realS` seconds of real time, in bounded 50 ms sub-steps */
    substeps: (realS) => Math.min(hidden() ? D.substepsHidden : D.substepsVisible, Math.max(1, Math.round(realS / D.stepS))),
    stepMode: (sinceStepMs) => stepMode(hidden(), sinceStepMs, D.pausedAfterMs),
    /* what one batch of commands arriving now should log, and the honest acks owed when the body is paused */
    intakeInfo(ops, sinceStepMs) {
      const list = Array.isArray(ops) ? ops : [];
      const mode = stepMode(hidden(), sinceStepMs, D.pausedAfterMs);
      const acks = [];
      if (mode === "paused_hidden") {
        const why = "page hidden: the body has not stepped for " + Math.round(sinceStepMs / 1000)
          + " s; this command is held and runs when the page runs again";
        for (const op of list) {
          if (!op || !op.id || NO_ACK_OPS.has(op.op)) continue;
          acks.push({ op: op.op, detail: { source: op.source, reason: why, command_id: op.id,
            target: op.target || op.pose || op.kind || null, outcome: "requested" } });
        }
      }
      return { n: list.length, ids: list.map((o) => (o && o.id) || "-").join(",").slice(0, 80), hidden: hidden(), mode, acks };
    },
    watchVisibility(cb) {
      if (!doc || !doc.addEventListener) return false;
      doc.addEventListener("visibilitychange", () => { try { cb(hidden()); } catch (_) {} });
      return true;
    },
    startTicker: (cb) => timers.tick(D.tickMs, cb),
  };
}