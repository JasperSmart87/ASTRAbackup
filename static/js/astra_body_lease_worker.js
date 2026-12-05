/* Same-origin worker: refresh the body telemetry lease when the page thread
 * has gone quiet. A blob worker cannot fetch (opaque origin); this file is
 * served from /static/js/ so the POST is same-origin.
 *
 * The page sends its last valid interoception snapshot. If no successful
 * report or beat (HTTP 200) arrives for GAP_MS, this worker POSTs that
 * snapshot with view_stale=true and lease_heartbeat=true. It does not invent
 * pose or sensations. A "snap" message updates the payload only; lastTouch
 * (the freshness timestamp) refreshes only after a report ("posted") or this
 * worker's own beat gets HTTP 200. Aborted report attempts therefore do not
 * postpone the heartbeat. When the pane is not the active body, the page
 * sends {type:"active", active:false} and this worker stops.
 *
 * staged_fixes14: each timer fire is noted (beat_tick / beat_summary) and
 * each skip, attempt, or failure is logged through /vessel/page_log. Logging
 * does not change when a heartbeat is posted.
 * staged_fixes16: lastTouch is not refreshed when a snap arrives.
 * staged_fixes17: at most one in-flight heartbeat POST at a time.
 * ubturnlook45: that in-flight POST has an 8 s timeout (HUNG_POST_TIMEOUT_S).
 * A hung fetch is aborted and the next beat may post, so a stuck request
 * cannot lapse the lease or miss observe().
 */
const GAP_MS = 3500;
const TICK_MS = 2000;
const SUMMARY_MS = 30000;
const DRIFT_SLACK_MS = 500;
const POST_TIMEOUT_MS = 8000;

let snap = null;
let active = false;
let lastTouch = Date.now();
let iframe = "body";
let bodyOrigin = "";
let lastTickAt = 0;
let tickCount = 0;
let fetchInflight = 0;
let fetchStartedAt = 0;
let fetchAbort = null;
let _logAt = 0;
let _logKey = "";

function pageLog(event, detail) {
  try {
    fetch("/vessel/page_log", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        src: "lease_worker",
        event: event,
        detail: detail == null ? null : String(detail).slice(0, 200),
        iframe: iframe,
        isActive: !!active,
      }),
    });
  } catch (_) {}
}
pageLog("hello", "script_start");

function snapAgeMs(now) {
  return snap ? (now - lastTouch) : null;
}

function allowLog(kind, key, inGap) {
  const now = Date.now();
  const changed = key !== _logKey;
  if (inGap && (kind === "skip" || kind === "fail" || kind === "attempt" || kind === "result" || kind === "tick")) {
    _logKey = key;
    _logAt = now;
    return true;
  }
  if (changed) {
    _logKey = key;
    _logAt = now;
    return true;
  }
  if (kind === "summary" && now - _logAt >= SUMMARY_MS) {
    _logAt = now;
    return true;
  }
  return false;
}

function onTick() {
  const now = Date.now();
  const drift = lastTickAt ? (now - lastTickAt - TICK_MS) : 0;
  lastTickAt = now;
  tickCount += 1;
  const late = drift > DRIFT_SLACK_MS;
  const age = snapAgeMs(now);
  const due = !!active && !!snap && (now - lastTouch >= GAP_MS);
  const inGap = !active || !snap || due || late;
  let reason = null;
  if (!active) reason = "inactive";
  else if (!snap) reason = "no_snap";
  else if (now - lastTouch < GAP_MS) reason = "not_due";

  if (late && allowLog("tick", "timer_not_fired", true)) {
    pageLog("beat_tick", "reason=timer_not_fired drift_ms=" + Math.round(drift) + " snap_age_ms=" + age + " ticks=" + tickCount);
  } else if (inGap && allowLog("tick", "tick_gap", true)) {
    pageLog("beat_tick", "drift_ms=" + Math.round(drift) + " snap_age_ms=" + age + " ticks=" + tickCount);
  } else if (allowLog("summary", "healthy", false)) {
    pageLog("beat_summary", "ticks=" + tickCount + " last_tick=" + now + " last_reason=" + reason + " snap_age_ms=" + age + " drift_ms=" + Math.round(drift));
  }

  beat(now, reason, age, due);
}

async function beat(now, reason, age, due) {
  now = now || Date.now();
  if (reason === undefined) {
    if (!active) reason = "inactive";
    else if (!snap) reason = "no_snap";
    else if (Date.now() - lastTouch < GAP_MS) reason = "not_due";
    else reason = null;
    age = snapAgeMs(now);
    due = !reason;
  }
  if (reason) {
    const skipKey = reason === "not_due" ? "healthy" : reason;
    if (allowLog("skip", skipKey, reason !== "not_due")) {
      pageLog("beat_skip", "reason=" + reason + " snap_age_ms=" + age + " inflight=" + fetchInflight);
    }
    return;
  }
  if (fetchInflight) {
    const hung = fetchStartedAt && (now - fetchStartedAt >= POST_TIMEOUT_MS);
    if (!hung) {
      if (allowLog("skip", "already_inflight", true)) {
        pageLog("beat_skip", "reason=already_inflight snap_age_ms=" + age + " inflight=" + fetchInflight);
      }
      return;
    }
    try { if (fetchAbort) fetchAbort.abort(); } catch (_) {}
    pageLog("beat_retry", "reason=hung_post snap_age_ms=" + age + " inflight_ms=" + Math.round(now - fetchStartedAt));
    fetchInflight = 0;
    fetchAbort = null;
  }
  if (allowLog("attempt", "post", true)) {
    pageLog("beat_attempt", "snap_age_ms=" + age + " inflight=" + fetchInflight);
  }
  const body = Object.assign({}, snap, {view_stale: true, lease_heartbeat: true});
  const ac = (typeof AbortController === "function") ? new AbortController() : null;
  let abortTimer = null;
  if (ac) {
    fetchAbort = ac;
    abortTimer = setTimeout(function () { try { ac.abort(); } catch (_) {} }, POST_TIMEOUT_MS);
  }
  fetchInflight += 1;
  fetchStartedAt = now;
  try {
    let signal = ac ? ac.signal : undefined;
    try {
      if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") {
        const timed = AbortSignal.timeout(POST_TIMEOUT_MS);
        signal = (ac && typeof AbortSignal.any === "function") ? AbortSignal.any([ac.signal, timed]) : timed;
      }
    } catch (_) {}
    const url = (bodyOrigin || "") + "/vessel/interoception";
    const res = await fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
      ...(signal ? { signal: signal } : {}),
    });
    const st = res && res.status;
    if (st === 200) {
      lastTouch = Date.now();
    }
    if (allowLog("result", "status_" + st, true)) {
      pageLog("beat_result", "status=" + st + " snap_age_ms=" + age);
    }
  } catch (err) {
    pageLog("worker_fetch_error", err && err.message);
    pageLog("beat_result", "error=" + (err && err.message) + " snap_age_ms=" + age);
  } finally {
    if (abortTimer) clearTimeout(abortTimer);
    if (fetchAbort === ac) fetchAbort = null;
    fetchInflight = Math.max(0, fetchInflight - 1);
  }
}

setInterval(onTick, TICK_MS);

onmessage = function (ev) {
  const d = ev.data || {};
  if (d.type === "snap" && d.snap) {
    let next = d.snap;
    if (typeof next === "string") {
      try { next = JSON.parse(next); } catch (_) { next = null; }
    }
    if (!next || typeof next !== "object") return;
    snap = next;
    if (d.active === true) active = true;
    if (d.iframe === "rail" || d.iframe === "body") iframe = d.iframe;
  } else if (d.type === "posted") {
    lastTouch = Date.now();
  } else if (d.type === "active") {
    active = d.active === true;
    if (d.iframe === "rail" || d.iframe === "body") iframe = d.iframe;
  } else if (d.type === "origin") {
    if (typeof d.origin === "string") bodyOrigin = d.origin;
  } else if (d.type === "iframe") {
    if (d.iframe === "rail" || d.iframe === "body") iframe = d.iframe;
  }
};
