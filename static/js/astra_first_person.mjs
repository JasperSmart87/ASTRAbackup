/* astra_first_person.mjs -- body_controller_pkg v2 (Wren, 29 Oct 2026). ASTRA_BODY_PAD_FIRST_PERSON=1 only
 * (with ASTRA_BODY_PAD and ASTRA_BODY_PAD_HUD). Off: nothing here is called.
 *
 * Her own-eyes view uses the VRM's own first-person data (three-vrm VRMFirstPerson) so her head does not
 * clip into the view. three-vrm's setup() puts "thirdPersonOnly" meshes on layer 10 only and builds a
 * head-less copy of "auto" meshes on layer 9 only. A camera that sees layer 0 alone (every camera on her
 * page today) would then lose the head. So after setup():
 *   - every object that is on layer 10 is put back on layer 0 too (main view, PiPs, room cameras unchanged);
 *   - the own-eyes render hides exactly those objects for the one render, and sees layer 9 (the head-less
 *     copies), then everything is put back.
 * When her model has no first-person annotations this does nothing and says so (fp.empty).
 */

/** Set up once per loaded VRM. Returns a handle, or null when the model has no first-person data. */
export function setupFirstPerson(vrm) {
  const fp = vrm && vrm.firstPerson;
  if (!fp || typeof fp.setup !== "function") return null;
  try { fp.setup(); } catch (_) { return null; }
  const L1 = typeof fp.firstPersonOnlyLayer === "number" ? fp.firstPersonOnlyLayer : 9;
  const L3 = typeof fp.thirdPersonOnlyLayer === "number" ? fp.thirdPersonOnlyLayer : 10;
  const third = [], first = [];
  const root = vrm.scene || null;
  if (root && root.traverse) root.traverse((o) => {
    if (!o.layers) return;
    if (o.layers.isEnabled(L3) && !o.layers.isEnabled(L1)) { if (!o.layers.isEnabled(0)) o.layers.enable(0); third.push(o); }
    else if (o.layers.isEnabled(L1) && !o.layers.isEnabled(0)) first.push(o);
  });
  return { L1, L3, third, first, empty: !third.length && !first.length };
}

/** Run render() with the first-person view: third-person-only parts hidden, head-less copies shown. */
export function withFirstPerson(h, cam, render) {
  if (!h || h.empty || !cam) return render();
  const was = h.third.map((o) => o.visible);
  const had = cam.layers.isEnabled(h.L1);
  for (const o of h.third) o.visible = false;
  cam.layers.enable(h.L1);
  try { return render(); }
  finally {
    h.third.forEach((o, i) => { o.visible = was[i]; });
    if (!had) cam.layers.disable(h.L1);
  }
}
