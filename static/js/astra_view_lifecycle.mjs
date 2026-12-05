/** A dashboard pane supplies a body only while that pane is selected.
 * Browser tab visibility is deliberately unrelated: the selected body can
 * keep its existing background watchdog when its browser is minimised.
 *
 * Hidden panes must not hold long-lived HTTP connections. Chrome allows
 * six HTTP/1.1 sockets per host; EventSources left open in unused rail
 * and body iframes filled that cap, so /vessel/interoception queued in
 * the browser and aborted at 25 s without reaching the server.
 */
export function createBodyViewActivity(surface = window) {
  let enabled = true;
  let closed = false;
  let lastActive;
  const listeners = [];
  function isActive() {
    // Same-origin frames can inspect their own embedding element. Geometry
    // also covers late iframe/module loads which missed the parent's message.
    const frame = surface.frameElement;
    const active = enabled && !closed && (!frame || frame.getClientRects().length > 0);
    if (active !== lastActive) {
      surface.document?.documentElement?.setAttribute('data-vessel-active', String(active));
      lastActive = active;
      for (const fn of listeners) {
        try { fn(active); } catch (_e) { /* a listener must not block the others */ }
      }
    }
    return active;
  }
  surface.addEventListener('message', (event) => {
    if (event.origin !== surface.location.origin || event.source !== surface.parent) return;
    if (event.data?.type === 'astra-view-activity') {
      enabled = event.data.active === true;
      isActive();
    }
  });
  surface.addEventListener('pagehide', () => { closed = true; isActive(); });
  surface.addEventListener('pageshow', () => { closed = false; isActive(); });
  isActive();
  return {
    isActive,
    onChange(fn) {
      if (typeof fn !== "function") return () => {};
      listeners.push(fn);
      try { fn(isActive()); } catch (_e) { /* first notify is best-effort */ }
      return () => {
        const i = listeners.indexOf(fn);
        if (i >= 0) listeners.splice(i, 1);
      };
    },
  };
}

/** Open a resource only while the view is the selected pane; close it otherwise. */
export function bindActiveResource(viewActivity, hooks) {
  const open = hooks && hooks.open;
  const close = hooks && hooks.close;
  let held = false;
  function sync(active) {
    const want = !!active;
    if (want && !held) {
      held = true;
      try { if (typeof open === "function") open(); } catch (_e) { held = false; }
    } else if (!want && held) {
      held = false;
      try { if (typeof close === "function") close(); } catch (_e) { /* already dropped */ }
    }
  }
  if (viewActivity && typeof viewActivity.onChange === "function") viewActivity.onChange(sync);
  else if (viewActivity && typeof viewActivity.isActive === "function") sync(viewActivity.isActive());
  return sync;
}
