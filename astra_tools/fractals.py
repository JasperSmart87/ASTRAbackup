"""Fractal generators + box-count dimension (numpy-only).

Repaired 2026-08-01: workspace copy was a broken FORGE (matrix tile +
module-level side effects). Project-root instrument restored everywhere.
Theory for the gasket: log(3)/log(2) ≈ 1.58496 — not 1.2618.
"""
from __future__ import annotations

import numpy as np

__all__ = [
    "sierpinski",
    "sierpinski_point_cloud",
    "mandelbrot",
    "mandelbrot_interior",
    "koch_curve",
    "box_count_dimension",
    "SIERPINSKI_THEORY_DIM",
]

# Hausdorff / box dimension of the Sierpinski gasket
SIERPINSKI_THEORY_DIM = float(np.log(3.0) / np.log(2.0))  # ≈ 1.58496

# Architect often invents this name; keep as alias (live 2026-08-02 night).
sierpinski_point_cloud = None  # set after def sierpinski


def sierpinski(n_points: int = 10000, seed: int = 0, n: int | None = None) -> np.ndarray:
    """Chaos-game Sierpinski triangle points, shape (n, 2).

    Accepts ``n`` as an alias for ``n_points`` (Architect EXPERIMENT habit).
    """
    if n is not None:
        n_points = n
    n_points = max(1, int(n_points))
    rng = np.random.default_rng(int(seed))
    verts = np.array([[0.0, 0.0], [1.0, 0.0], [0.5, np.sqrt(3) / 2.0]], dtype=float)
    p = np.array([0.5, 0.25], dtype=float)
    # short burn-in
    for _ in range(32):
        p = (p + verts[int(rng.integers(0, 3))]) * 0.5
    out = np.empty((n_points, 2), dtype=float)
    for i in range(n_points):
        p = (p + verts[int(rng.integers(0, 3))]) * 0.5
        out[i] = p
    return out


# Alias: model invents this name in EXPERIMENT dumps.
sierpinski_point_cloud = sierpinski


def mandelbrot(n_points: int = 8000, seed: int = 0, max_iter: int = 40) -> np.ndarray:
    """Sample a finite-iteration approximation of the filled Mandelbrot set.

    Uniform candidates that have not escaped after max_iter are retained.
    This includes interior area and may include slow-escaping exterior
    points; it is not a boundary sampler or an exact set-membership proof.
    """
    rng = np.random.default_rng(seed)
    pts = []
    while len(pts) < int(n_points):
        batch = 4 * int(n_points)
        re = rng.uniform(-2.0, 0.5, size=batch)
        im = rng.uniform(-1.2, 1.2, size=batch)
        c = re + 1j * im
        z = np.zeros_like(c)
        alive = np.ones(batch, dtype=bool)
        for _ in range(max_iter):
            z[alive] = z[alive] * z[alive] + c[alive]
            alive &= np.abs(z) < 4.0
        inside = alive
        sel = np.column_stack([re[inside], im[inside]])
        for row in sel:
            pts.append(row)
            if len(pts) >= int(n_points):
                break
    return np.asarray(pts[: int(n_points)], dtype=float)


# Descriptive alias; the original public name and numerical behavior remain.
mandelbrot_interior = mandelbrot


def box_count_dimension(points: np.ndarray, k_min: int = 2, k_max: int = 7) -> float:
    """Minkowski–Bouligand box-count dimension estimate for 2D point clouds.

    Validity: raise ValueError with a reason she can act on.
    Under-sampled clouds return a confident wrong number if allowed to run.
    """
    pts = np.asarray(points, dtype=float)
    k_max = int(k_max)
    k_min = int(k_min)
    if pts.ndim != 2 or pts.shape[1] < 2:
        raise ValueError(
            f"box_count_dimension needs shape (n,2), got {getattr(pts, 'shape', None)}"
        )
    n_pts = int(pts.shape[0])
    n_need = 8 * (2 ** k_max)
    if n_pts < n_need:
        raise ValueError(
            f"under-sampled: n={n_pts} needs n>={n_need} for k_max={k_max}"
        )
    lo = pts.min(axis=0)
    hi = pts.max(axis=0)
    span = np.maximum(hi - lo, 1e-12)
    norm = (pts - lo) / span
    sizes, counts = [], []
    for k in range(int(k_min), int(k_max) + 1):
        nbox = 2 ** k
        bins = np.clip((norm * nbox).astype(int), 0, nbox - 1)
        keys = bins[:, 0] * nbox + bins[:, 1]
        counts.append(len(np.unique(keys)))
        sizes.append(1.0 / nbox)
    sizes = np.asarray(sizes, dtype=float)
    counts = np.asarray(counts, dtype=float)
    x = np.log(1.0 / sizes)
    y = np.log(np.maximum(counts, 1.0))
    if len(x) < 2:
        return float("nan")
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def koch_curve(order: int = 4, scale: float = 1.0, n_points: int = 0) -> np.ndarray:
    """Koch curve point cloud (pure numpy). Densified for box_count validity."""
    order = max(0, int(order))

    def _seg(p1, p2, depth):
        if depth <= 0:
            return [np.asarray(p1, dtype=float)]
        p1 = np.asarray(p1, dtype=float)
        p2 = np.asarray(p2, dtype=float)
        v = p2 - p1
        a = p1 + v / 3.0
        c = p1 + 2.0 * v / 3.0
        ang = np.pi / 3.0
        rot = np.array(
            [[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]],
            dtype=float,
        )
        b = a + rot @ (v / 3.0)
        return (
            _seg(p1, a, depth - 1)
            + _seg(a, b, depth - 1)
            + _seg(b, c, depth - 1)
            + _seg(c, p2, depth - 1)
        )

    p0 = np.array([0.0, 0.0], dtype=float)
    p1 = np.array([float(scale), 0.0], dtype=float)
    pts = _seg(p0, p1, order)
    pts.append(p1)
    arr = np.asarray(pts, dtype=float)
    target = int(n_points) if int(n_points or 0) > 0 else 2048
    if arr.shape[0] < target and arr.shape[0] >= 2:
        d = np.linalg.norm(np.diff(arr, axis=0), axis=1)
        cum = np.concatenate([[0.0], np.cumsum(d)])
        total = float(cum[-1]) if cum[-1] > 0 else 1.0
        samples = np.linspace(0.0, total, target)
        xs = np.interp(samples, cum, arr[:, 0])
        ys = np.interp(samples, cum, arr[:, 1])
        arr = np.column_stack([xs, ys])
    return arr


if __name__ == "__main__":
    pts = sierpinski(20000, seed=1)
    d = box_count_dimension(pts)
    print(f"sierpinski_box_dim={d:.4f} theory={SIERPINSKI_THEORY_DIM:.4f}")
    k = koch_curve(4)
    dk = box_count_dimension(k)
    print(f"koch_curve_n={len(k)} koch_box_dim={dk:.4f}")
