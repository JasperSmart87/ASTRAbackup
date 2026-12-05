// Unified body actor as plain JS: obs[48] -> {stick:[side,forward,turn], bend, reach, grip}. tanh MLP, weights from unified_body_weights.json.
export function makeUnifiedBody(weights) {
  const L = weights.weights.map(([w, b]) => ({ w: w.map((r) => Float32Array.from(r)), b: Float32Array.from(b) }));
  const bufs = L.map((l) => new Float32Array(l.b.length));
  function raw(obs) {
    let v = obs;
    for (let i = 0; i < L.length; i++) {
      const { w, b } = L[i], o = bufs[i];
      for (let j = 0; j < b.length; j++) { let s = b[j]; const r = w[j]; for (let k = 0; k < r.length; k++) s += r[k] * v[k]; o[j] = i < L.length - 1 ? Math.tanh(s) : s; }
      v = o;
    }
    return v;
  }
  function act(obs) {
    const v = raw(obs); const c = (x, a, b) => Math.max(a, Math.min(b, x));
    return { stick: stick(v[0], v[1], v[2]), bend: c(v[3], 0, 1), reach: c(v[4], 0, 1), grip: c(v[5], 0, 1) };
  }
  return { act, raw };
}
export function stick(x, y, t) {
  x = Math.max(-1, Math.min(1, x)); y = Math.max(-1, Math.min(1, y)); t = Math.max(-1, Math.min(1, t));
  const m = Math.hypot(x, y);
  if (m < 0.2) { x = 0; y = 0; } else { const k = (Math.min(m, 1) - 0.2) / 0.8 / m; x *= k; y *= k; }
  t = Math.abs(t) < 0.1 ? 0 : Math.sign(t) * (Math.abs(t) - 0.1) / 0.9;
  return [x, y, t];
}
