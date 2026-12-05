/** One EventSource per tab, fanned out to the rail and body iframes.
 *
 * Chrome allows six HTTP/1.1 connections per host. A long-lived EventSource
 * occupies one of them for as long as it is open. The dashboard, the selected
 * rail glb, and the selected rail chat each used to open /stream, which
 * together with in-flight body POSTs filled the cap so /vessel/interoception
 * queued in the browser and never reached Flask.
 *
 * The dashboard holds the single EventSource and postMessages events to its
 * iframes. Embedded iframes listen; a standalone /vessel page opens its own.
 */
export const SSE_EVENT_TYPE = "astra-sse-event";

export function listenToStream(handler, opts = {}) {
  const onMsg = (ev) => {
    if (ev.origin !== location.origin) return;
    const d = ev.data;
    if (!d || d.type !== SSE_EVENT_TYPE || !d.event) return;
    try { handler(d.event); } catch (_) {}
  };
  const embedded = !!(typeof window !== "undefined" && window.parent && window.parent !== window);
  if (embedded && !opts.forceOwn) {
    window.addEventListener("message", onMsg);
    return { embedded: true, close() { window.removeEventListener("message", onMsg); } };
  }
  const url = opts.url || "/stream";
  const es = new EventSource(url);
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg) handler(msg);
    } catch (_) {}
  };
  return { embedded: false, close() { try { es.close(); } catch (_) {} } };
}

export function fanoutSseEvent(event, frameIds, origin) {
  if (!event || event.type === "ping") return;
  const ids = frameIds || [];
  const org = origin || (typeof window !== "undefined" ? window.location.origin : "*");
  for (const id of ids) {
    try {
      const f = document.getElementById(id);
      if (f && f.contentWindow) f.contentWindow.postMessage({ type: SSE_EVENT_TYPE, event }, org);
    } catch (_) {}
  }
}
