/* ASTRA_NET_BUDGET (fix173, Wren for Jasper, 30 Nov 2026). Loaded first in <head> of each Astra page, only when the
   switch is on. Chrome opens at most 6 connections to 127.0.0.1:5000; /stream keeps one and the body worker one.
   Pollers here use setInterval without checking whether the last answer came back, so slow answers piled up and a
   chat POST had no connection left ("Couldn't reach Astra").
   - A GET to a URL already in flight from this page shares that answer (no second connection).
   - All Astra pages in this tab together keep at most BG_MAX background requests open; the rest wait in order.
   - POST /chat (and any request with header X-Astra-Priority) is never queued or shared.
   - A slot held longer than STALE_MS is given back so a request that never settles cannot block the rest.
   Once a minute each page reports its own counts to /api/net_budget/client. */
(function () {
  "use strict";
  if (window.__astraNetWrapped || typeof window.fetch !== "function") return;
  window.__astraNetWrapped = true;
  var BG_MAX = 3, STALE_MS = 30000, REPORT_MS = 60000;
  var origFetch = window.fetch.bind(window);
  var ORIGIN = location.origin;

  function makeScheduler() {
    var s = { active: 0, queue: [], maxActive: 0, maxQueued: 0, longestWait: 0 };
    s.acquire = function () {
      return new Promise(function (resolve) {
        var t0 = Date.now();
        function grant() {
          var released = false;
          s.active++;
          if (s.active > s.maxActive) s.maxActive = s.active;
          var w = Date.now() - t0;
          if (w > s.longestWait) s.longestWait = w;
          var timer = setTimeout(release, STALE_MS);
          function release() {
            if (released) return;
            released = true;
            clearTimeout(timer);
            s.active--;
            var next = s.queue.shift();
            if (next) next();
          }
          resolve(release);
        }
        if (s.active < BG_MAX) grant();
        else {
          s.queue.push(grant);
          if (s.queue.length > s.maxQueued) s.maxQueued = s.queue.length;
        }
      });
    };
    return s;
  }

  var sched = null;
  try {
    if (window.top !== window && window.top.__astraNetSched && window.top.location.origin === ORIGIN) {
      sched = window.top.__astraNetSched;
    }
  } catch (_) { sched = null; }
  if (!sched) sched = makeScheduler();
  window.__astraNetSched = sched;

  var inflight = {};
  var stats = { shared: 0, queued: 0, sent: 0, priority: 0 };

  function info(input, init) {
    var url = "", method = "GET", headers = null, signal = null, keepalive = false, hasBody = false;
    try {
      if (typeof input === "string" || input instanceof URL) url = String(input);
      else if (input && input.url) {
        url = input.url; method = input.method || "GET"; headers = input.headers; signal = input.signal;
        keepalive = !!input.keepalive;
      }
      if (init) {
        if (init.method) method = init.method;
        if (init.headers) headers = init.headers;
        if (init.signal) signal = init.signal;
        if (init.keepalive) keepalive = true;
        if (init.body != null) hasBody = true;
      }
    } catch (_) {}
    var abs;
    try { abs = new URL(url, location.href); } catch (_) { abs = null; }
    var prio = false;
    try {
      if (headers) {
        var h = (typeof Headers !== "undefined" && headers instanceof Headers) ? headers : new Headers(headers);
        prio = h.has("X-Astra-Priority");
      }
    } catch (_) {}
    method = String(method || "GET").toUpperCase();
    return {
      same: !!abs && abs.origin === ORIGIN,
      key: abs ? abs.href : url,
      path: abs ? abs.pathname : "",
      method: method,
      priority: prio || (method === "POST" && abs && abs.pathname === "/chat"),
      shareable: method === "GET" && !hasBody && !signal,
      keepalive: keepalive,
      signal: signal
    };
  }

  function abortError() {
    try { return new DOMException("The operation was aborted.", "AbortError"); } catch (_) { return new Error("AbortError"); }
  }

  function scheduled(input, init, signal) {
    stats.queued++;
    return new Promise(function (resolve, reject) {
      var gaveUp = false;
      if (signal) {
        if (signal.aborted) { reject(abortError()); return; }
        try { signal.addEventListener("abort", function () { gaveUp = true; reject(abortError()); }, { once: true }); } catch (_) {}
      }
      sched.acquire().then(function (release) {
        if (gaveUp) { release(); return; }
        stats.sent++;
        var p;
        try { p = origFetch(input, init); } catch (e) { release(); reject(e); return; }
        p.then(function (r) {
          // Hold the slot until the body has arrived, so the connection is really free when the next one starts.
          var c;
          try { c = r.clone(); c.arrayBuffer().then(release, release); } catch (_) { release(); }
          resolve(r);
        }, function (e) { release(); reject(e); });
      });
    });
  }

  window.fetch = function (input, init) {
    var i = info(input, init);
    if (!i.same || i.keepalive) return origFetch(input, init);
    if (i.priority) { stats.priority++; return origFetch(input, init); }
    if (!i.shareable) return scheduled(input, init, i.signal);
    var prior = inflight[i.key];
    if (prior) {
      stats.shared++;
      return prior.then(function (r) { return r.clone(); });
    }
    var p = scheduled(input, init, null);
    inflight[i.key] = p;
    function clear() { if (inflight[i.key] === p) delete inflight[i.key]; }
    p.then(function (r) {
      var c;
      try { c = r.clone(); } catch (_) { clear(); return; }
      c.arrayBuffer().then(clear, clear);
    }, clear);
    return p.then(function (r) { return r.clone(); });
  };

  setInterval(function () {
    try {
      var body = JSON.stringify({
        page: location.pathname + location.search, max_active: sched.maxActive, max_queued: sched.maxQueued,
        longest_wait_ms: sched.longestWait, shared: stats.shared, queued: stats.queued, sent: stats.sent,
        priority: stats.priority
      });
      origFetch("/api/net_budget/client", { method: "POST", headers: { "Content-Type": "application/json" },
        body: body, keepalive: true }).catch(function () {});
    } catch (_) {}
  }, REPORT_MS);
})();
