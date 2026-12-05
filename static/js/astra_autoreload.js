/* astra_autoreload.js (Wren, 28 Oct 2026) -- ASTRA_VESSEL_AUTORELOAD. Served only when that switch is "1"
 * (app.py adds the tag; the templates are not edited). Polls /vessel/boot every 12 s. While she is down the
 * fetch fails and nothing happens. When the boot id differs from the one this page first saw, the page
 * reloads itself once; a second change inside 60 s waits until the 60 s are up (sessionStorage, per tab).
 * In the dashboard the vessel iframes leave the reload to the top page, which reloads them with it. */
(function () {
  "use strict";
  var w = window;
  if (w.__astraAutoreload) return;
  w.__astraAutoreload = true;
  var KEY = "astra_autoreload_last", DEBOUNCE_MS = 60000, PERIOD_MS = 12000;
  var seen = null, busy = false;
  function topOwns() {
    try { return w.top !== w && !!w.top.__astraAutoreload; } catch (e) { return false; }
  }
  function reload() {
    var now = Date.now(), last = 0;
    try { last = +(w.sessionStorage.getItem(KEY) || 0); } catch (e) { last = 0; }
    if (now - last < DEBOUNCE_MS) return;          // keep the old id: the next poll after the 60 s reloads
    try { w.sessionStorage.setItem(KEY, String(now)); } catch (e) { /* private mode: still reload once */ }
    w.location.reload();
  }
  function poll() {
    if (busy || topOwns()) return;
    busy = true;
    var ctl = typeof AbortController === "function" ? new AbortController() : null;
    var timer = ctl ? setTimeout(function () { ctl.abort(); }, 5000) : null;
    fetch("/vessel/boot", { cache: "no-store", signal: ctl ? ctl.signal : undefined })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || typeof j.boot !== "string") return;
        if (seen === null) { seen = j.boot; return; }
        if (j.boot !== seen) reload();
      })
      .catch(function () { /* she is down or restarting: stay quiet */ })
      .then(function () { busy = false; if (timer) clearTimeout(timer); });
  }
  setTimeout(poll, 1500);
  setInterval(poll, PERIOD_MS);
})();
