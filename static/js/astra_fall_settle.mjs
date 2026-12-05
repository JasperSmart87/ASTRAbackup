/**
 * Pure helpers for reload-grace, flag-ready gating, and floor-sit classification.
 * Used by astra_reflexes.mjs / astra_vessel_glb.mjs. Test-only consumers import this file directly.
 *
 * ASTRA_FALL_RELOAD_GRACE is already wired (bornAt / loadedAt, graceOn) but bornAt
 * was never read; this is the missing use. Not applied until approved.
 */

/** Seconds after page load (bornAt) before the fall reflex may sit, once flags are ready. */
export const FALL_RELOAD_SETTLE_S = 8;
/** Seconds after a stand-up or sit-end during which a still-settling pose may not sit her, including the hard line. */
export const FALL_STAND_SETTLE_S = 8;

/**
 * Hold the fall reflex (including the hard line) until the page has settled.
 * flagsReady false: settings / _balFlags have not been applied yet (the
 * {fix:false}-until-settings race). graceOn false with flags ready: the
 * switch is off, no reload hold. bornAt is page-load time on the same clock as now.
 */
export function reloadGraceHolds({ now, bornAt, graceOn, flagsReady, fallValid, realAt, fallGraceS }) {
  if (!flagsReady) return true;
  if (!graceOn) return false;
  const t = Number(now);
  if (bornAt != null && Number.isFinite(bornAt) && Number.isFinite(t) && (t - bornAt) < FALL_RELOAD_SETTLE_S * 1000) return true;
  if (!fallValid) return true;
  const grace = Number(fallGraceS) > 0 ? Number(fallGraceS) : 1;
  if (realAt && Number.isFinite(t) && (t - realAt) < grace * 1000) return true;
  return false;
}

/** Hold through a stand-up / get-up, including the hard line, for FALL_STAND_SETTLE_S (8 s covers the mid-session sit ~6 s after stand-from-bed). */
export function standSettleHolds({ now, riseAt, settleS }) {
  const t = Number(now), ra = Number(riseAt) || 0;
  const win = Number(settleS) > 0 ? Number(settleS) : FALL_STAND_SETTLE_S;
  if (!ra || !Number.isFinite(t)) return false;
  return (t - ra) < win * 1000;
}

/**
 * Why a hip height does or does not count as a supported floor sit.
 * pelvisNearFloor is hipHeight <= leg * 0.28 (astra_proprioception.mjs _measureFloorGeometry).
 * The authored `sit` pose places hips at ~0.44 m (footOffsetY≈0.96 + rootY -0.52),
 * which is above that band, so staged_fixes3 never classified a no-seat L3 sit as rest.
 */
export function floorSitClass({ hipHeight, upright, headHeight, leg }) {
  if (!(leg > 0) || !Number.isFinite(hipHeight)) return { pelvisNearFloor: false, reclined: false, supported: false };
  const pelvisNearFloor = hipHeight <= leg * 0.28;
  const reclined = pelvisNearFloor && Math.abs(upright) <= 0.5 && Number.isFinite(headHeight) && headHeight <= leg * 0.5;
  return { pelvisNearFloor, reclined, supported: pelvisNearFloor || reclined };
}

export function applyBalFlags(f) {
  const src = f || {};
  return {
    fix: src.balance_margin_fix === true,
    resume: src.reflex_resume === true,
    ladder: src.balance_correct === true,
  };
}
