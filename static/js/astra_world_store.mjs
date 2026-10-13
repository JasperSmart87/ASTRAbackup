/** Saved object materials plus measured body feedback. No pose control. */
export function bindWorldStore(objects, body) {
  let busy = false;
  const rendered = {};
  async function sync() {
    // Not gated on document.hidden any more: a hidden tab still has timers,
    // and the body report must not stop because another tab is in front.
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/world', {cache: 'no-store'});
      if (!response.ok) throw new Error('World state unavailable');
      const world = await response.json();
      const colours = world.objects.find(o => o.id === 'palette')?.colours || {};
      for (const item of world.objects) {
        const mesh = objects[item.id];
        if (mesh && item.colour && colours[item.colour]) {
          mesh.material.color.set(colours[item.colour]);
        }
        if (mesh) rendered[item.id] = item.revision;
      }
      const observation = body();
      if (observation) {
        const acknowledged=await fetch('/api/world/body', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...observation, rendered})});
        if (!acknowledged.ok) throw new Error('World observation was not accepted');
      }
    } catch (error) {
      // No acknowledgement means no live body access on the server.
      console.warn('World state sync:', error.message);
    } finally { busy = false; }
  }
  sync();
  const timer = setInterval(sync, 1000);
  window.addEventListener('pagehide', () => clearInterval(timer), {once: true});
}
