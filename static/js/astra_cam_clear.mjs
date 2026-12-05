/**
 * astra_cam_clear.mjs -- ASTRA_CAM_OCCLUSION (batch camclear).
 *
 * The follow camera sits a fixed distance in front of her (camDist along her
 * yaw). Near a wall, wardrobe or bookshelf that spot is behind the solid, so
 * the viewer saw plaster instead of her. This keeps the VIEWER's camera on her
 * side of anything solid: a ray from her (the point the camera looks at) to
 * the camera; if a solid is in the way, the camera comes in to just short of
 * it, straight along the same line, so its bearing to her does not change.
 * Pull-in is immediate (any lag would show the wall); going back out is the
 * follow camera's own smooth lerp, so it eases back as soon as the way is clear.
 *
 * Only the viewer's camera moves. Her own sight (astra_sight.mjs) has its own
 * ray and occluder list and is not touched. No three.js import: THREE is
 * passed in, as astra_body_extras.mjs does.
 *
 * On unless turned off in the browser: localStorage "astra.camOcclusion" = "0",
 * or ?camclip=0 on the URL, or window.__astraVessel.setCamOcclusion(false).
 */

export const CAM_CLEAR = {
  margin: 0.15,    // m kept between the camera and the solid (near plane is 0.05)
  minDist: 0.45,   // m: never closer to her than this, so it cannot go inside her
  minCos: 0.25,    // a grazing hit backs off margin / max(minCos, |cos|)
};

export function camOcclusionDefault(search, storage) {
  try {
    const q = new URLSearchParams(search || "").get("camclip");
    if (q === "0") return false;
    if (q === "1") return true;
    const s = storage && storage.getItem ? storage.getItem("astra.camOcclusion") : null;
    if (s === "0") return false;
  } catch (_) { /* default on */ }
  return true;
}

/* A single-sided open surface (a PlaneGeometry that is not DoubleSide) is
 * drawn only from its front. three's raycast reports only front-facing hits
 * from HER side, which means the camera is behind it and sees straight
 * through: the dollhouse +Z wall in astra_room.mjs is built exactly so. A
 * closed box (every real wall) blocks from either side. */
function seeThroughFromBehind(o, THREE) {
  const g = o.geometry, m = o.material;
  if (!g || g.type !== "PlaneGeometry") return false;
  const mats = Array.isArray(m) ? m : [m];
  return mats.every((x) => x && x.side !== THREE.DoubleSide);
}

function shown(o) {
  for (let p = o; p; p = p.parent) if (p.visible === false) return false;
  return true;
}

/**
 * opts.occluders: () => [Mesh] (or an array) of solids the camera may not be behind.
 * opts.exclude:   () => [Object3D] to skip (small props such as the ball).
 */
export function createCamClear({ THREE, occluders, exclude = null, params = CAM_CLEAR }) {
  const ray = new THREE.Raycaster();
  const dir = new THREE.Vector3();
  const nrm = new THREE.Vector3();
  const hits = [];
  let enabled = true;
  let last = { blocked: false, full: 0, dist: 0, object: null };

  function list() {
    const src = typeof occluders === "function" ? occluders() : occluders;
    if (!src || !src.length) return [];
    const skip = exclude ? (typeof exclude === "function" ? exclude() : exclude) : null;
    if (!skip || !skip.length) return src;
    return src.filter((o) => !skip.includes(o));
  }

  /** How far from `pivot` toward `want` the camera may sit. Leaves `dir` set. */
  function clearDistance(pivot, want) {
    dir.subVectors(want, pivot);
    const full = dir.length();
    if (!(full > 1e-6)) return full;
    dir.multiplyScalar(1 / full);
    const objs = list();
    if (!objs.length) return full;
    const reach = full + params.margin / params.minCos;
    ray.set(pivot, dir);
    ray.near = 0;
    ray.far = reach;
    hits.length = 0;
    ray.intersectObjects(objs, false, hits);
    for (const h of hits) {
      if (!shown(h.object)) continue;
      if (seeThroughFromBehind(h.object, THREE)) continue;
      let cos = 1;
      if (h.face) {
        nrm.copy(h.face.normal).transformDirection(h.object.matrixWorld);
        cos = Math.abs(nrm.dot(dir));
      }
      const back = params.margin / Math.max(params.minCos, cos);
      const allowed = h.distance - back;
      if (allowed >= full) return full;  // the solid is far enough past the camera
      last.object = h.object;
      return Math.max(Math.min(params.minDist, full), allowed);
    }
    return full;
  }

  /** Move `camera` in along pivot->camera if a solid is between. Returns true if moved. */
  function apply(camera, pivot) {
    last.blocked = false;
    last.object = null;
    if (!enabled) return false;
    const want = camera.position;
    const d = clearDistance(pivot, want);
    last.full = pivot.distanceTo(want);
    last.dist = d;
    if (d < last.full - 1e-6) {
      camera.position.copy(pivot).addScaledVector(dir, d);
      last.blocked = true;
      return true;
    }
    return false;
  }

  return {
    apply,
    clearDistance,
    setEnabled(on) { enabled = !!on; return enabled; },
    get enabled() { return enabled; },
    get last() { return { ...last }; },
  };
}
