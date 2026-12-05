/** Page self-update: reload once when the served vessel build gen is newer.
 * Does not wake her or touch cognition. At most one reload per gen, with a
 * 30 s backoff so a stuck cache cannot loop.
 */
export const PAGE_BUILD_GEN = 80;
export const BUILD_RELOAD_BACKOFF_MS = 30000;
export const BUILD_RELOAD_STORE_KEY = "astra_build_reload";
export const INFLIGHT_INTENT_KEY = "astra_inflight_intent_v1";

export function servedGenFrom(payload) {
  if (!payload || typeof payload !== "object") return null;
  const feed = payload.body_feed && typeof payload.body_feed === "object" ? payload.body_feed : null;
  const stale = payload.stale_build && typeof payload.stale_build === "object" ? payload.stale_build : null;
  const vessel = payload.vessel && typeof payload.vessel === "object" ? payload.vessel : null;
  const raw = payload.serving_vessel_build_gen
    ?? (feed && (feed.serving_vessel_build_gen ?? feed.serving))
    ?? (stale && (stale.serving_vessel_build_gen ?? stale.serving))
    ?? (vessel && vessel.serving_vessel_build_gen)
    ?? payload.serving;
  const n = typeof raw === "number" ? raw : (typeof raw === "string" && raw.trim() ? Number(raw) : NaN);
  return Number.isFinite(n) ? n : null;
}

export function readRecord(storage) {
  try {
    const raw = storage && storage.getItem(BUILD_RELOAD_STORE_KEY);
    const rec = raw ? JSON.parse(raw) : null;
    return rec && typeof rec === "object" ? rec : null;
  } catch (_) {
    return null;
  }
}

export function writeRecord(storage, rec) {
  try { if (storage) storage.setItem(BUILD_RELOAD_STORE_KEY, JSON.stringify(rec)); } catch (_) {}
}

export function shouldReloadForGen(ownGen, servedGen, now, record) {
  if (!Number.isFinite(ownGen) || !Number.isFinite(servedGen)) return false;
  if (servedGen <= ownGen) return false;
  if (record && record.reloadedFor === servedGen) return false;
  if (record && Number.isFinite(record.at) && Number.isFinite(now) && (now - record.at) < BUILD_RELOAD_BACKOFF_MS) return false;
  return true;
}

export function reloadMessage(ownGen, servedGen) {
  return "[BUILD_RELOAD] " + ownGen + "->" + servedGen;
}

/**
 * If the payload carries a newer served gen, persist the guard, save any
 * in-flight intent, log, and reload. Returns the log line if a reload was
 * started, otherwise null.
 */
export function consider(payload, opts = {}) {
  const ownGen = opts.ownGen;
  const now = opts.now != null ? opts.now : Date.now();
  const storage = opts.storage !== undefined ? opts.storage : (typeof sessionStorage !== "undefined" ? sessionStorage : null);
  const servedGen = servedGenFrom(payload);
  const record = readRecord(storage);
  if (!shouldReloadForGen(ownGen, servedGen, now, record)) return null;
  const line = reloadMessage(ownGen, servedGen);
  writeRecord(storage, { reloadedFor: servedGen, from: ownGen, at: now });
  try { if (typeof opts.save === "function") opts.save(); } catch (_) {}
  try { console.info(line); } catch (_) {}
  try { if (typeof opts.log === "function") opts.log(line, ownGen, servedGen); } catch (_) {}
  const reload = opts.reload || (typeof location !== "undefined" ? () => location.reload() : null);
  if (typeof reload === "function") reload();
  return line;
}

/**
 * Queued / in-flight body commands from a previous boot or gen must not
 * run after a wake or self-update. Returns a {ok, reason} decision.
 */
export function inflightIntentCurrent(payload, { gen, boot } = {}) {
  if (!payload || typeof payload !== "object") {
    return { ok: false, reason: "no inflight payload" };
  }
  const payloadGen = payload.vessel_build_gen ?? payload.gen ?? payload.page_build_gen;
  if (Number.isFinite(gen) && payloadGen == null) {
    return { ok: false, reason: "previous boot or gen unspecified; queued commands expired at wake" };
  }
  if (Number.isFinite(gen) && Number.isFinite(Number(payloadGen)) && Number(payloadGen) !== Number(gen)) {
    return { ok: false, reason: "queued commands from gen " + payloadGen + " expired at wake (now " + gen + ")" };
  }
  const payloadBoot = payload.boot ?? payload.boot_id;
  if (boot && payloadBoot && String(payloadBoot) !== String(boot)) {
    return { ok: false, reason: "queued commands from previous boot expired at wake" };
  }
  return { ok: true, reason: null };
}
