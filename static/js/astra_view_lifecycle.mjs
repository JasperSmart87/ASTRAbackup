/** A dashboard pane supplies a body only while that pane is selected.
 * Browser tab visibility is deliberately unrelated: the selected body can
 * keep its existing background watchdog when its browser is minimised.
 */
export function createBodyViewActivity(surface = window) {
  let enabled = true;
  let closed = false;
  let lastActive;
  function isActive() {
    // Same-origin frames can inspect their own embedding element. Geometry
    // also covers late iframe/module loads which missed the parent's message.
    const frame = surface.frameElement;
    const active = enabled && !closed && (!frame || frame.getClientRects().length > 0);
    if (active !== lastActive) {
      surface.document?.documentElement?.setAttribute('data-vessel-active', String(active));
      lastActive = active;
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
  return {isActive};
}
