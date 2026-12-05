/* astra_sky.mjs -- ASTRA_NIGHT_SKY (Wren, 18 Nov 2026; Jasper t1564u/t1565u).
 *
 * A real night sky over her room: a star dome that turns with latitude and local sidereal time (so it is the
 * sky for HER place, changing over the night and over the year), fades in as the sun sinks (brightest stars
 * first, by the sun's altitude through civil, nautical and astronomical twilight), the Moon with its real
 * phase and position, the bright planets, and her weather's cloud cover drifting across it.
 *
 * Her place and the cloud cover come from the weather update she already has (GET /vessel/weather ->
 * {location:{lat,lon}, weather:{cloud_pct}}, room_weather.py); the page passes them to setSite().
 *
 * Nothing here imports three.js or the settings module: createNightSky() is handed THREE and her home world
 * (so there is no second copy of either), and everything is off unless the page asks for it (ASTRA_NIGHT_SKY).
 *
 * Maths: GMST (IAU 1982), low-precision sun (Meeus ch. 25), moon (Astronomical Almanac low-precision series,
 * about 0.3 deg), planets from the JPL/Standish Keplerian elements for 1800-2050 (ssd.jpl.nasa.gov/planets/approx_pos.html,
 * arc-minute level for the inner planets and a few arc-minutes for Jupiter and Saturn), precession J2000 -> date (Meeus 21.4).
 * Stars: Hipparcos positions, V magnitudes and B-V down to magnitude 6.0 (5,044 stars), taken from d3-celestial's
 * stars.6.json (Olaf Frohn, BSD-3-Clause; data (c) ESA Hipparcos catalogue 1997); credit in static/data/astra_stars_CREDITS.txt.
 */
const D2R = Math.PI / 180, R2D = 180 / Math.PI;
const norm360 = (x) => ((x % 360) + 360) % 360;
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const sind = (x) => Math.sin(x * D2R), cosd = (x) => Math.cos(x * D2R);

/* ---------------------------------------------------------------- time and the sidereal clock */
export function julianDay(date) { return date.getTime() / 86400000 + 2440587.5; }
export function gmstDeg(jd) {
  const T = (jd - 2451545.0) / 36525;
  return norm360(280.46061837 + 360.98564736629 * (jd - 2451545.0) + 0.000387933 * T * T - T * T * T / 38710000);
}
export function lstDeg(jd, lonDeg) { return norm360(gmstDeg(jd) + lonDeg); }

/** RA/Dec (deg) -> altitude and azimuth (deg, azimuth from north through east) for latitude lat and local sidereal time lst. */
export function raDecToAltAz(raDeg, decDeg, latDeg, lstDegV) {
  const H = (lstDegV - raDeg) * D2R, d = decDeg * D2R, p = latDeg * D2R;
  const sinAlt = Math.sin(d) * Math.sin(p) + Math.cos(d) * Math.cos(p) * Math.cos(H);
  const alt = Math.asin(clamp(sinAlt, -1, 1));
  const east = -Math.sin(H) * Math.cos(d);
  const north = Math.sin(d) * Math.cos(p) - Math.cos(d) * Math.sin(p) * Math.cos(H);
  return { alt: alt * R2D, az: norm360(Math.atan2(east, north) * R2D) };
}
/** altitude/azimuth (deg) -> the room's axes: y up, north +Z, east -X (the same as astra_room.mjs sunAt). */
export function altAzToRoom(altDeg, azDeg) {
  const c = cosd(altDeg);
  return [-sind(azDeg) * c, sind(altDeg), cosd(azDeg) * c];
}

/* ---------------------------------------------------------------- precession (J2000 -> the date) */
export function precessJ2000ToDate(raDeg, decDeg, T) {
  const zeta = (2306.2181 * T + 0.30188 * T * T + 0.017998 * T * T * T) / 3600;
  const z = (2306.2181 * T + 1.09468 * T * T + 0.018203 * T * T * T) / 3600;
  const th = (2004.3109 * T - 0.42665 * T * T - 0.041833 * T * T * T) / 3600;
  const a = raDeg + zeta, d = decDeg;
  const A = cosd(d) * sind(a);
  const B = cosd(th) * cosd(d) * cosd(a) - sind(th) * sind(d);
  const C = sind(th) * cosd(d) * cosd(a) + cosd(th) * sind(d);
  return { ra: norm360(Math.atan2(A, B) * R2D + z), dec: Math.asin(clamp(C, -1, 1)) * R2D };
}
const eqVec = (ra, dec) => [cosd(dec) * cosd(ra), cosd(dec) * sind(ra), sind(dec)];
/** 3x3 (row-major, 9 numbers): maps a J2000 equatorial vector to the equator of the date. */
export function precessionMatrix(T) {
  const cols = [[0, 0], [90, 0], [0, 90]].map(([r, d]) => { const p = precessJ2000ToDate(r, d, T); return eqVec(p.ra, p.dec); });
  return [cols[0][0], cols[1][0], cols[2][0], cols[0][1], cols[1][1], cols[2][1], cols[0][2], cols[1][2], cols[2][2]];
}
/** Rows that take a J2000 equatorial vector to the room: x = -east, y = up, z = north (precession included). */
export function domeRotation(latDeg, lstDegV, T) {
  const th = lstDegV * D2R, ph = latDeg * D2R;
  const east = [-Math.sin(th), Math.cos(th), 0];
  const up = [Math.cos(ph) * Math.cos(th), Math.cos(ph) * Math.sin(th), Math.sin(ph)];
  const north = [-Math.sin(ph) * Math.cos(th), -Math.sin(ph) * Math.sin(th), Math.cos(ph)];
  const P = precessionMatrix(T);
  const rowTimesP = (r) => [r[0] * P[0] + r[1] * P[3] + r[2] * P[6], r[0] * P[1] + r[1] * P[4] + r[2] * P[7], r[0] * P[2] + r[1] * P[5] + r[2] * P[8]];
  const ex = rowTimesP(east).map((v) => -v), uy = rowTimesP(up), nz = rowTimesP(north);
  return [...ex, ...uy, ...nz];
}

/* ---------------------------------------------------------------- sun and moon */
export function sunEq(jd) {
  const T = (jd - 2451545.0) / 36525;
  const L0 = norm360(280.46646 + 36000.76983 * T + 0.0003032 * T * T);
  const M = norm360(357.52911 + 35999.05029 * T - 0.0001537 * T * T);
  const C = (1.914602 - 0.004817 * T) * sind(M) + (0.019993 - 0.000101 * T) * sind(2 * M) + 0.000289 * sind(3 * M);
  const om = 125.04 - 1934.136 * T;
  const lam = L0 + C - 0.00569 - 0.00478 * sind(om);
  const eps = 23.439291 - 0.0130042 * T + 0.00256 * cosd(om);
  const ra = Math.atan2(cosd(eps) * sind(lam), cosd(lam)) * R2D;
  const dec = Math.asin(sind(eps) * sind(lam)) * R2D;
  return { ra: norm360(ra), dec, lon: norm360(lam) };
}
export function moonEq(jd) {
  const T = (jd - 2451545.0) / 36525;
  const lon = 218.32 + 481267.881 * T + 6.29 * sind(135.0 + 477198.87 * T) - 1.27 * sind(259.3 - 413335.36 * T)
    + 0.66 * sind(235.7 + 890534.22 * T) + 0.21 * sind(269.9 + 954397.74 * T) - 0.19 * sind(357.5 + 35999.05 * T)
    - 0.11 * sind(186.5 + 966404.03 * T);
  const lat = 5.13 * sind(93.3 + 483202.02 * T) + 0.28 * sind(228.2 + 960400.89 * T) - 0.28 * sind(318.3 + 6003.15 * T)
    - 0.17 * sind(217.6 - 407332.21 * T);
  const par = 0.9508 + 0.0518 * cosd(135.0 + 477198.87 * T) + 0.0095 * cosd(259.3 - 413335.36 * T)
    + 0.0078 * cosd(235.7 + 890534.22 * T) + 0.0028 * cosd(269.9 + 954397.74 * T);
  const eps = 23.439291 - 0.0130042 * T;
  const l = cosd(lat) * cosd(lon), m = cosd(lat) * sind(lon), n = sind(lat);
  const x = l, y = m * cosd(eps) - n * sind(eps), z = m * sind(eps) + n * cosd(eps);
  return { ra: norm360(Math.atan2(y, x) * R2D), dec: Math.asin(clamp(z, -1, 1)) * R2D, lon: norm360(lon), lat, parallax: par };
}
/** phase 0..1 (0 new, 0.25 first quarter, 0.5 full, 0.75 last), the lit fraction and the elongation in degrees. */
export function moonPhase(jd) {
  const el = norm360(moonEq(jd).lon - sunEq(jd).lon);
  return { phase: el / 360, illum: (1 - cosd(el)) / 2, elongation: el };
}

/* ---------------------------------------------------------------- planets (JPL Table 1, 1800-2050) */
const ELEMENTS = {
  Mercury: [0.38709927, 0.00000037, 0.20563593, 0.00001906, 7.00497902, -0.00594749, 252.25032350, 149472.67411175, 77.45779628, 0.16047689, 48.33076593, -0.12534081],
  Venus: [0.72333566, 0.00000390, 0.00677672, -0.00004107, 3.39467605, -0.00078890, 181.97909950, 58517.81538729, 131.60246718, 0.00268329, 76.67984255, -0.27769418],
  Earth: [1.00000261, 0.00000562, 0.01671123, -0.00004392, -0.00001531, -0.01294668, 100.46457166, 35999.37244981, 102.93768193, 0.32327364, 0.0, 0.0],
  Mars: [1.52371034, 0.00001847, 0.09339410, 0.00007882, 1.84969142, -0.00813131, -4.55343205, 19140.30268499, -23.94362959, 0.44441088, 49.55953891, -0.29257343],
  Jupiter: [5.20288700, -0.00011607, 0.04838624, -0.00013253, 1.30439695, -0.00183714, 34.39644051, 3034.74612775, 14.72847983, 0.21252668, 100.47390909, 0.20469106],
  Saturn: [9.53667594, -0.00125060, 0.05386179, -0.00050991, 2.48599187, 0.00193609, 49.95424423, 1222.49362201, 92.59887831, -0.41897216, 113.66242448, -0.28867794],
};
/* visual magnitude at 1 au from both (V(1,0)); the phase term is left out: good to about half a magnitude */
const PLANET_H = { Mercury: -0.42, Venus: -4.40, Mars: -1.52, Jupiter: -9.40, Saturn: -8.88 };
const PLANET_RGB = { Mercury: [0.78, 0.76, 0.72], Venus: [1.0, 0.97, 0.88], Mars: [1.0, 0.55, 0.38], Jupiter: [1.0, 0.92, 0.78], Saturn: [1.0, 0.88, 0.62] };
function helio(name, T) {
  const e = ELEMENTS[name];
  const a = e[0] + e[1] * T, ecc = e[2] + e[3] * T, I = e[4] + e[5] * T, L = e[6] + e[7] * T, wbar = e[8] + e[9] * T, Om = e[10] + e[11] * T;
  const w = wbar - Om;
  let M = norm360(L - wbar); if (M > 180) M -= 360;
  const es = R2D * ecc;
  let E = M + es * sind(M);
  for (let k = 0; k < 12; k++) { const dM = M - (E - es * sind(E)); const dE = dM / (1 - ecc * cosd(E)); E += dE; if (Math.abs(dE) < 1e-7) break; }
  const xp = a * (cosd(E) - ecc), yp = a * Math.sqrt(1 - ecc * ecc) * sind(E);
  const cw = cosd(w), sw = sind(w), cO = cosd(Om), sO = sind(Om), cI = cosd(I), sI = sind(I);
  return [(cw * cO - sw * sO * cI) * xp + (-sw * cO - cw * sO * cI) * yp, (cw * sO + sw * cO * cI) * xp + (-sw * sO + cw * cO * cI) * yp, (sw * sI) * xp + (cw * sI) * yp];
}
/** [{name, ra, dec, mag, r, dist}] for the equator of the date. */
export function planetsEq(jd) {
  const T = (jd - 2451545.0) / 36525;
  const earth = helio("Earth", T), eps = 23.43928;
  const out = [];
  for (const name of ["Mercury", "Venus", "Mars", "Jupiter", "Saturn"]) {
    const p = helio(name, T);
    const gx = p[0] - earth[0], gy = p[1] - earth[1], gz = p[2] - earth[2];
    const x = gx, y = cosd(eps) * gy - sind(eps) * gz, z = sind(eps) * gy + cosd(eps) * gz;
    const dist = Math.hypot(x, y, z), r = Math.hypot(p[0], p[1], p[2]);
    const j2000 = { ra: norm360(Math.atan2(y, x) * R2D), dec: Math.asin(z / dist) * R2D };
    const d = precessJ2000ToDate(j2000.ra, j2000.dec, T);
    out.push({ name, ra: d.ra, dec: d.dec, mag: PLANET_H[name] + 5 * Math.log10(r * dist), r, dist, rgb: PLANET_RGB[name] });
  }
  return out;
}

/* ---------------------------------------------------------------- twilight: which stars can be seen */
/** The faintest magnitude that shows for a given sun altitude (deg): none by day, the brightest at sunset,
 *  ~1.5 at civil (-6), ~3.8 at nautical (-12) and the full catalogue at astronomical (-18) twilight. */
export function limitingMag(sunAltDeg) {
  const pts = [[2, -5.0], [0, -3.0], [-6, 1.5], [-12, 3.8], [-18, 6.3]];
  if (sunAltDeg >= pts[0][0]) return pts[0][1];
  if (sunAltDeg <= pts[pts.length - 1][0]) return pts[pts.length - 1][1];
  for (let i = 0; i < pts.length - 1; i++) {
    const [a0, m0] = pts[i], [a1, m1] = pts[i + 1];
    if (sunAltDeg <= a0 && sunAltDeg >= a1) return m0 + (m1 - m0) * (a0 - sunAltDeg) / (a0 - a1);
  }
  return 6.3;
}

/** Everything the dome needs for one instant and place. */
export function skyState(date, latDeg, lonDeg) {
  const jd = julianDay(date), T = (jd - 2451545.0) / 36525, lst = lstDeg(jd, lonDeg);
  const s = sunEq(jd), sunAA = raDecToAltAz(s.ra, s.dec, latDeg, lst);
  const m = moonEq(jd), moonAA = raDecToAltAz(m.ra, m.dec, latDeg, lst);
  moonAA.alt -= m.parallax * cosd(moonAA.alt);   // topocentric: the moon is near enough to matter
  const ph = moonPhase(jd);
  const planets = planetsEq(jd).map((p) => ({ ...p, ...raDecToAltAz(p.ra, p.dec, latDeg, lst) }));
  return { jd, T, lst, sun: sunAA, moon: { ...moonAA, ...ph }, planets, limMag: limitingMag(sunAA.alt), rotation: domeRotation(latDeg, lst, T) };
}

/* ---------------------------------------------------------------- the catalogue and star colour */
/** static/data/astra_stars.bin: 'ASK1', uint32 n, then n x (uint32 HIP, uint16 RA*100 deg, int16 Dec*100, int16 V*100, int16 B-V*100). */
export function parseStars(buf) {
  const dv = new DataView(buf.buffer ? buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) : buf);
  if (dv.getUint32(0, false) !== 0x41534b31) throw new Error("not a star file");
  const n = dv.getUint32(4, true);
  const hip = new Uint32Array(n), ra = new Float32Array(n), dec = new Float32Array(n), mag = new Float32Array(n), bv = new Float32Array(n);
  for (let i = 0, o = 8; i < n; i++, o += 12) {
    hip[i] = dv.getUint32(o, true); ra[i] = dv.getUint16(o + 4, true) / 100; dec[i] = dv.getInt16(o + 6, true) / 100;
    mag[i] = dv.getInt16(o + 8, true) / 100; bv[i] = dv.getInt16(o + 10, true) / 100;
  }
  return { n, hip, ra, dec, mag, bv };
}
/** B-V -> a pale sRGB colour (Ballesteros temperature, then a blackbody fit, then 35% toward white as a night eye sees it). */
export function bvToRGB(bv) {
  const T = 4600 * (1 / (0.92 * bv + 1.7) + 1 / (0.92 * bv + 0.62)), t = T / 100;
  const r = t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592);
  const g = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492);
  const b = t >= 66 ? 255 : (t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307);
  const c = [r, g, b].map((v) => clamp(v, 0, 255) / 255);
  return c.map((v) => v + (1 - v) * 0.35);
}

/* ---------------------------------------------------------------- the dome (three.js, handed in) */
const VERT = `
attribute float aMag; attribute vec3 aCol;
uniform float uTime, uLim, uCloud, uPx;
varying vec3 vCol; varying float vA;
float h1(vec3 p){ return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
float vn(vec3 p){ vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(h1(i), h1(i + vec3(1,0,0)), f.x), mix(h1(i + vec3(0,1,0)), h1(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(h1(i + vec3(0,0,1)), h1(i + vec3(1,0,1)), f.x), mix(h1(i + vec3(0,1,1)), h1(i + vec3(1,1,1)), f.x), f.y), f.z); }
void main() {
  vec4 w = modelMatrix * vec4(position, 1.0);
  vec3 dir = normalize(w.xyz);
  float alt = dir.y;
  float vis = clamp((uLim - aMag) / 0.9 + 0.1, 0.0, 1.0);
  vis *= smoothstep(-0.01, 0.17, alt) * (0.55 + 0.45 * smoothstep(0.05, 0.45, alt));
  float seed = h1(position * 0.37);
  float tw = 1.0 + (0.08 + 0.22 * (1.0 - clamp(alt * 2.5, 0.0, 1.0))) * sin(uTime * (2.5 + seed * 4.0) + seed * 60.0);
  float n = vn(dir * 3.5 + vec3(uTime * 0.004, 0.0, uTime * 0.003));
  float cov = smoothstep(1.0 - uCloud * 1.3, 1.3 - uCloud * 1.3, n);
  vis *= 1.0 - 0.92 * cov;
  float br = clamp(0.30 + 0.10 * (6.5 - aMag), 0.0, 1.3);
  vA = vis * tw * br;
  vCol = aCol;
  gl_PointSize = clamp(1.1 + 0.42 * (6.5 - aMag), 1.1, 8.0) * uPx;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;
const FRAG = `
varying vec3 vCol; varying float vA;
void main() {
  float d = length(gl_PointCoord - 0.5);
  float a = smoothstep(0.5, 0.04, d);
  gl_FragColor = vec4(vCol, a * vA);
}`;

/** Add the night sky to her home world. `home` is the object astra_room.mjs buildHome() returns. Returns a handle:
 *  { setSite(lat, lon, cloud01), update(date), state(), dispose() }. Off by default: the page calls this only for ASTRA_NIGHT_SKY. */
export function createNightSky(THREE, home, opts = {}) {
  const R = opts.radius || 48;
  const site = { lat: 51.5, lon: -0.13, cloud: 0 };    // London until the weather update says where she is
  const group = new THREE.Group(); group.name = "astra-night-sky";
  const uniforms = () => ({ uTime: { value: 0 }, uLim: { value: -5 }, uCloud: { value: 0 }, uPx: { value: Math.min(2, (typeof devicePixelRatio === "number" ? devicePixelRatio : 1)) } });
  const mat = (u) => new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false });
  const starU = uniforms(), planU = uniforms();
  let stars = null, planets = null, timer = null, disposed = false, last = null;
  const t0 = (typeof performance !== "undefined" ? performance.now() : Date.now());
  const tick = () => { const t = ((typeof performance !== "undefined" ? performance.now() : Date.now()) - t0) / 1000; starU.uTime.value = t; planU.uTime.value = t; };

  // the planets: five points whose room positions are rewritten on every update
  {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(15), 3));
    g.setAttribute("aMag", new THREE.BufferAttribute(new Float32Array(5).fill(9), 1));
    const col = new Float32Array(15); g.setAttribute("aCol", new THREE.BufferAttribute(col, 3));
    planets = new THREE.Points(g, mat(planU)); planets.frustumCulled = false; planets.renderOrder = 2; planets.onBeforeRender = tick;
    group.add(planets);
  }
  function build(cat) {
    const n = cat.n, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const v = eqVec(cat.ra[i], cat.dec[i]); pos[i * 3] = v[0] * R; pos[i * 3 + 1] = v[1] * R; pos[i * 3 + 2] = v[2] * R;
      const c = bvToRGB(cat.bv[i]); col[i * 3] = c[0]; col[i * 3 + 1] = c[1]; col[i * 3 + 2] = c[2];
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("aMag", new THREE.BufferAttribute(cat.mag, 1));
    g.setAttribute("aCol", new THREE.BufferAttribute(col, 3));
    stars = new THREE.Points(g, mat(starU)); stars.frustumCulled = false; stars.renderOrder = 1; stars.onBeforeRender = tick;
    group.add(stars);
    update(last || new Date());
  }
  function update(date) {
    last = date || new Date();
    const s = skyState(last, site.lat, site.lon);
    if (stars) {
      const r = s.rotation, m = new THREE.Matrix4().set(r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, 0, 0, 0, 1);
      stars.quaternion.setFromRotationMatrix(m);
    }
    starU.uLim.value = planU.uLim.value = s.limMag;
    starU.uCloud.value = planU.uCloud.value = site.cloud;
    const pa = planets.geometry.attributes;
    s.planets.forEach((p, i) => {
      const v = altAzToRoom(p.alt, p.az);
      pa.position.setXYZ(i, v[0] * (R - 0.5), v[1] * (R - 0.5), v[2] * (R - 0.5));
      pa.aMag.setX(i, p.mag); pa.aCol.setXYZ(i, p.rgb[0], p.rgb[1], p.rgb[2]);
    });
    pa.position.needsUpdate = pa.aMag.needsUpdate = pa.aCol.needsUpdate = true;
    return s;
  }
  // the room's own sun/moon shader: the Moon at its real place and phase
  const toDate = (x) => { if (x instanceof Date) return x; const d = new Date(); const h = Number(x); if (Number.isFinite(h)) d.setHours(Math.floor(h), Math.round((h % 1) * 60), 0, 0); return d; };
  const hookFn = (x) => {
    const s = skyState(toDate(x), site.lat, site.lon), v = altAzToRoom(s.moon.alt, s.moon.az);
    return { moon: new THREE.Vector3(v[0], v[1], v[2]).normalize(), moonPhase: s.moon.phase, moonIllum: s.moon.illum };
  };
  if (home && home.setSkyHook) home.setSkyHook(hookFn);
  if (home && home.hideProcStars) home.hideProcStars(true);
  if (home && home.setRealSky) home.setRealSky(true);
  (home && home.root ? home.root : opts.parent).add(group);
  update(new Date());
  timer = setInterval(() => { if (!disposed) update(new Date()); }, opts.everyMs || 20000);
  const url = opts.starsUrl || "/static/data/astra_stars.bin?v=sky1";
  (opts.fetch || fetch)(url).then((r) => (r && r.ok ? r.arrayBuffer() : Promise.reject(new Error("stars HTTP " + (r && r.status)))))
    .then((b) => { if (!disposed) build(parseStars(new Uint8Array(b))); })
    .catch((e) => { try { console.warn("[NIGHT_SKY] star catalogue unavailable:", e && e.message); } catch (_) {} });
  return {
    group,
    /** where she is and how cloudy it is (0..1), from the weather update */
    setSite(lat, lon, cloud) {
      if (Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 89 && Math.abs(lon) <= 180) { site.lat = lat; site.lon = lon; }
      if (Number.isFinite(cloud)) site.cloud = clamp(cloud, 0, 1);
      const s = update(new Date()); if (home && home.setSkyHook) home.setSkyHook(hookFn); return s;
    },
    update, state: () => skyState(last || new Date(), site.lat, site.lon),
    dispose() { disposed = true; clearInterval(timer); if (group.parent) group.parent.remove(group); if (home && home.setSkyHook) home.setSkyHook(null); if (home && home.hideProcStars) home.hideProcStars(false); },
  };
}