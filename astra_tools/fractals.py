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
    "sierpinski_carpet",
    "helix_3d",
    "SIERPINSKI_CARPET_THEORY_DIM",
    "helix",
    "menger_sponge",
    "MENGER_SPONGE_THEORY_DIM",
]

# Hausdorff / box dimension of the Sierpinski gasket
SIERPINSKI_THEORY_DIM = float(np.log(3.0) / np.log(2.0))  # ≈ 1.58496
SIERPINSKI_CARPET_THEORY_DIM = float(np.log(8.0) / np.log(3.0))  # 1.8928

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


def _largest_k(n_pts: int) -> int:
    """Largest k_max with 8 * 2**k_max <= n_pts (the sampling rule below)."""
    k = 0
    while 8 * (2 ** (k + 1)) <= n_pts:
        k += 1
    return k


class _KMaxDefault(int):
    """The k_max default. Reads as 7, the old default; see box_count_dimension."""

    def __repr__(self) -> str:
        return "7"


_K_MAX_DEFAULT = _KMaxDefault(7)
# ASTRA_BOXCOUNT_OCCUPANCY (staged 26 Oct 2026 by Wren; opt-in, unset/0 = the body below exactly as it was).
# With it on, "under-sampled" is judged from the boxes the points actually fill (at least
# _BOXCOUNT_MIN_PER_BOX points per filled box at the finest scale), not from 8 * 2**k_max, and
# leaving k_max out measures over every scale the points can support.
_BOXCOUNT_MIN_PER_BOX = 4
_BOXCOUNT_K_CAP = 16


def _boxcount_occupancy_on() -> bool:
    import os as _bc_os

    return _bc_os.environ.get("ASTRA_BOXCOUNT_OCCUPANCY", "0").strip() == "1"


def _box_counts(norm: np.ndarray, k: int) -> int:
    nbox = 2 ** int(k)
    bins = np.clip((norm * nbox).astype(np.int64), 0, nbox - 1)
    return int(len(np.unique(bins[:, 0] * nbox + bins[:, 1])))


def _box_count_by_occupancy(pts: np.ndarray, norm: np.ndarray, k_min, k_max) -> float:
    n_pts = int(pts.shape[0])
    k_min = int(k_min)
    auto = k_max is None or isinstance(k_max, _KMaxDefault)
    top = _BOXCOUNT_K_CAP if auto else int(k_max)
    if top <= k_min:
        raise ValueError(f"box_count_dimension needs k_max > k_min, got k_min={k_min}, k_max={top}.")
    counts = {}
    supported = None
    for k in range(k_min, top + 1):
        counts[k] = _box_counts(norm, k)
        if n_pts / counts[k] >= _BOXCOUNT_MIN_PER_BOX:
            supported = k
        else:
            break
    if auto:
        k_hi = supported
    else:
        k_hi = top if supported is not None and supported >= top else None
    if k_hi is None or k_hi <= k_min:
        k_bad = max(counts)
        per = n_pts / counts[k_bad]
        seen = ", ".join(f"k={k}: {c}" for k, c in sorted(counts.items()))
        msg = (
            f"under-sampled: at k={k_bad} ({2 ** k_bad}x{2 ** k_bad} boxes) the {n_pts} points fill "
            f"{counts[k_bad]} boxes, about {per:.1f} points per box; below {_BOXCOUNT_MIN_PER_BOX} per box "
            f"most boxes hold one point, finer boxes stop finding new cells and the slope bends down, "
            f"so the number would read too low. Boxes filled: {seen}. "
        )
        if supported is not None and supported > k_min:
            msg += (
                f"With these {n_pts} points k_max={supported} is the finest scale that still measures "
                f"(box_count_dimension(points, k_max={supported}), or leave k_max out); more points "
                f"let finer scales in."
            )
        else:
            msg += (
                f"{n_pts} points are too few to fit a slope from k_min={k_min}: generate more points "
                f"or pass a smaller k_min."
            )
        raise ValueError(msg)
    ks = np.arange(k_min, k_hi + 1)
    x = ks * np.log(2.0)
    y = np.log(np.maximum([counts[k] for k in ks], 1.0))
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def box_count_dimension(points: np.ndarray, k_min: int = 2, k_max: int | None = _K_MAX_DEFAULT) -> float:
    """Minkowski–Bouligand box-count dimension estimate for 2D point clouds.

    Validity: raise ValueError with a reason she can act on.
    Under-sampled clouds return a confident wrong number if allowed to run.

    Boxes are 2**k per side for k = k_min .. k_max. With ASTRA_BOXCOUNT_OCCUPANCY=1 a scale is
    under-sampled when its filled boxes hold fewer than 4 points each on average, and leaving
    k_max out (or k_max=None) uses every scale from k_min up to the finest one the points support.
    """
    pts = np.asarray(points, dtype=float)
    if _boxcount_occupancy_on():
        k_min = int(k_min)
        if pts.ndim != 2 or pts.shape[1] < 2:
            raise ValueError(
                f"box_count_dimension needs shape (n,2), got {getattr(pts, 'shape', None)}"
            )
        lo = pts.min(axis=0)
        hi = pts.max(axis=0)
        span = np.maximum(hi - lo, 1e-12)
        return _box_count_by_occupancy(pts, (pts - lo) / span, k_min, k_max)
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
            f"under-sampled: n={n_pts} needs n>={n_need} for k_max={k_max}. "
            f"Either generate at least {n_need} points, or pass a smaller k_max: "
            + (f"with {n_pts} points k_max={_largest_k(n_pts)} is the most this cloud supports "
               f"(box_count_dimension(points, k_max={_largest_k(n_pts)}))."
               if _largest_k(n_pts) > k_min else
               f"{n_pts} points are too few for any box count (need >= {8 * 2 ** (k_min + 1)} for k_min={k_min}).")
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


# ASTRA_TOOLS_CARPET_FIX (staged 17 Oct by Wren; opt-in, unset/0 = the carpet body below exactly as it was).
# ASTRA_TOOLS_MENGER_FIX is no longer read: menger_sponge itself is fixed (21 Oct). Shared noise reader.
def _fx_noise_list(name, value):
    """A number or a list of numbers -> list of finite floats >= 0 (zeros dropped)."""
    if value is None:
        return []
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        items = [value]
    else:
        try:
            items = list(value)
        except TypeError:
            raise TypeError(f"{name} must be a number or a list of numbers, "
                            f"got {type(value).__name__}") from None
    out = []
    for s in items:
        if isinstance(s, bool) or not isinstance(s, (int, float, np.integer, np.floating)):
            raise TypeError(f"{name}: each noise scale must be a number, got {s!r}")
        s = float(s)
        if not np.isfinite(s) or s < 0:
            raise ValueError(f"{name}: noise scales must be finite and >= 0, got {s}")
        if s > 0:
            out.append(s)
    return out


def _fx_order(fname, order, cap):
    if isinstance(order, bool) or not isinstance(order, (int, np.integer)):
        raise TypeError(f"{fname}: order must be an int, got {type(order).__name__}")
    order = int(order)
    if order < 0:
        raise ValueError(f"{fname}: order must be >= 0, got {order}")
    if order > cap:
        raise ValueError(f"{fname}: order {order} is above the cap of {cap} (it grows too fast "
                         f"to stay quick); use order {cap} or lower.")
    return order


_CARPET_MAX_ORDER = 6      # 8**6 = 262144 squares
_MENGER_MAX_ORDER = 4      # 20**4 = 160000 cubes; order 5 would be 3.2 million


def _sierpinski_carpet_fixed(order=3, noise_scale=0.0):
    """Corners of the kept squares of a true Sierpinski carpet in the unit square.
    Each level splits every kept square into 3x3 and keeps the 8 outer ones (each 1/3 the
    size), so it is self-similar with dimension log 8 / log 3 = 1.8928. Shared corners
    appear once. noise_scale: a number or a list of numbers, applied in turn."""
    import itertools
    order = _fx_order("sierpinski_carpet", order, _CARPET_MAX_ORDER)
    scales = _fx_noise_list("sierpinski_carpet: noise_scale", noise_scale)
    keep = np.array([c for c in itertools.product(range(3), repeat=2) if c != (1, 1)], dtype=float)
    corners = np.array(list(itertools.product((0.0, 1.0), repeat=2)))
    origins = np.zeros((1, 2))
    size = 1.0
    for _ in range(order):
        size /= 3.0
        origins = (origins[:, None, :] + keep[None, :, :] * size).reshape(-1, 2)
    points = (origins[:, None, :] + corners[None, :, :] * size).reshape(-1, 2)
    points = np.unique(np.round(points, 12), axis=0).astype(float)
    for s in scales:
        points = points + np.random.normal(0.0, s, size=points.shape)
    return points


def _menger_sponge_fixed(order=2, noise_scale=0.0, noise_scales=None):
    """Kept for any caller from 17 Oct; the construction now lives in menger_sponge (one copy).
    All corner points (no n_points limit); noise_scale and noise_scales are applied in turn."""
    scales = (_fx_noise_list("menger_sponge: noise_scale", noise_scale)
              + _fx_noise_list("menger_sponge: noise_scales", noise_scales))
    return menger_sponge(order, n_points=None, noise_scale=scales)


def sierpinski_carpet(order=3, noise_scale=0.0):
    """
    Generate Sierpinski carpet fractal points with optional Gaussian noise.
    
    Args:
        order (int): Iteration order (default: 3).
        noise_scale (float): Noise scale for coordinates (default: 0.0, no noise).

    Returns:
        np.ndarray: Points of the Sierpinski carpet with noise applied.
    """
    import os as _os
    if _os.environ.get("ASTRA_TOOLS_CARPET_FIX", "0").strip() == "1":
        return _sierpinski_carpet_fixed(order, noise_scale)
    # Initialize points at the corners of a unit square
    points = np.array([
        [0, 0], [1, 0], [1, 1], [0, 1]
    ])
    
    for _ in range(order):
        new_points = []
        # Split each segment into smaller squares
        for i in range(len(points)):
            x, y = points[i]
            # Create 8 sub-squares (remove center square and 6 face centers)
            for dx in [0, 1/3, 2/3]:
                for dy in [0, 1/3, 2/3]:
                    if not (dx == 1/3 and dy == 1/3):
                        new_x = x + dx / 3
                        new_y = y + dy / 3
                        new_points.append([new_x, new_y])
        points = np.array(new_points)
    
    # Apply Gaussian noise to coordinates if noise_scale > 0
    if noise_scale > 0:
        points += noise_scale * np.random.randn(len(points), 2)
    
    return points


def helix(n_points=1000, radius=1.0):
    """
    Generate a uniform sampling of points along a 3D helix.
    Args:
        n_points: Number of points to generate.
        radius: Radius of the helix.
    Returns:
        np.ndarray: (n_points, 3) array of (x,y,z) coordinates.
    """
    import numpy as np
    theta = np.linspace(0, 4 * np.pi, n_points)
    x = radius * np.cos(theta)
    y = radius * np.sin(theta)
    z = theta / (2 * np.pi) * 5.0  # Vertical scaling for 3D effect
    return np.column_stack((x, y, z))


import numpy as np

def helix_3d(n_points=500, radius=1.0):
    """
    Generate a 3D helix with n_points points around a cylinder of given radius.
    Returns (n_points, 3) numpy array of coordinates.
    """
    theta = linspace(0, 4 * 3.141592653589793, n_points)
    x = radius * cos(theta)
    y = radius * sin(theta)
    z = theta
    return np.column_stack((x, y, z))


from numpy import linspace, sin, cos, random


import numpy as np

# menger_sponge -- Astra's tool, her signature and intent (her FORGE self-edit, 21 Oct 2026 12:43: "Generate a
# Menger sponge fractal with optional Gaussian noise", order / n_points / noise_scale, noise added to the
# coordinates). Wren (21 Oct 2026, Jasper approved 18:15 BST) fixed the construction in place, folding in the
# logic of _menger_sponge_fixed (17 Oct) so there is one copy: her version kept 26 of 27 sub-cubes (only the
# centre went), never scaled the pieces by 1/3 (so they overlapped), ignored n_points, and crashed at order 0
# with noise (float noise added to an int array). No switch: ASTRA_TOOLS_MENGER_FIX is no longer read.
MENGER_SPONGE_THEORY_DIM = float(np.log(20.0) / np.log(3.0))  # 2.7268
MENGER_SPONGE_MAX_POINTS_DEFAULT = 10000


def _menger_cube_origins(order):
    """(origins, side) of the 20**order kept cubes: the lower corner of each, and their common side 3**-order."""
    import itertools
    order = _fx_order("menger_sponge", order, _MENGER_MAX_ORDER)
    keep = np.array([c for c in itertools.product(range(3), repeat=3)
                     if sum(1 for x in c if x == 1) <= 1], dtype=float)          # the 20 kept sub-cubes
    origins = np.zeros((1, 3))
    size = 1.0
    for _ in range(order):
        size /= 3.0                                                              # 1/3 per level
        origins = (origins[:, None, :] + keep[None, :, :] * size).reshape(-1, 3)
    return origins, size


def menger_sponge(order=3, n_points=10000, noise_scale=0.1):
    """
    Generate a Menger sponge point cloud with optional Gaussian noise.

    Construction: start from the unit cube; at each level split every kept cube into 3x3x3 cubes of 1/3 the
    side and keep the 20 that have at most one middle coordinate (the centre cube and the six face centres go).
    After `order` levels there are 20**order cubes of side 3**-order. The points are the corners of those cubes,
    each shared corner once: 8, 64, 896, 15616, 295808 points for orders 0-4. With no noise the shape is one
    connected piece at every order (Betti-0 = 1); its tunnels (Betti-1) grow with the order.
    Box dimension of the limit: log(20)/log(3) = 2.7268 (MENGER_SPONGE_THEORY_DIM).

    Parameters:
        order (int): levels of subdivision, 0..4 (default 3). 0 is the plain cube (8 corners).
        n_points (int or None): the most points returned (default 10000). When the sponge has more corner
            points, an evenly random subset of n_points is returned (fixed seed, so the same call gives the
            same points); fewer corners are all returned, nothing is invented. None or 0 = all corner points.
        noise_scale (float or list of floats): standard deviation of Gaussian noise added to every coordinate
            (default 0.1, as in her version); a list applies each in turn; 0 = no noise. Must be finite, >= 0.
            The noise uses numpy's global random state, so np.random.seed(...) makes it repeatable.
    Returns:
        np.ndarray: float array of shape (N, 3).
    """
    import itertools
    order = _fx_order("menger_sponge", order, _MENGER_MAX_ORDER)
    scales = _fx_noise_list("menger_sponge: noise_scale", noise_scale)
    if n_points is not None and (isinstance(n_points, bool) or not isinstance(n_points, (int, np.integer))
                                 or int(n_points) < 0):
        raise ValueError(f"menger_sponge: n_points must be None or an int >= 0, got {n_points!r}")
    origins, size = _menger_cube_origins(order)
    corners = np.array(list(itertools.product((0.0, 1.0), repeat=3)))
    points = (origins[:, None, :] + corners[None, :, :] * size).reshape(-1, 3)
    points = np.unique(np.round(points, 12), axis=0).astype(float)
    if n_points and len(points) > int(n_points):
        idx = np.sort(np.random.default_rng(0).choice(len(points), size=int(n_points), replace=False))
        points = points[idx]
    for s in scales:
        points = points + np.random.normal(0.0, s, size=points.shape)
    return points


import numpy as np

def project_to_unit_circle(points):
    """
    Project a 3D point cloud onto the unit circle by normalizing coordinates.
    Args:
        points: (N, 3) array of 3D coordinates.
    Returns:
        (N, 2) array of projected 2D coordinates on the unit circle.
    """
    # Normalize to unit sphere first
    norms = np.linalg.norm(points, axis=1, keepdims=True)
    points_normalized = points / (norms + 1e-8)  # Avoid division by zero
    
    # Project onto the xy-plane (unit circle)
    projected = points_normalized[:, :2]  # Take only x and y coordinates
    return projected


import numpy as np


import numpy as np


import numpy as np


import numpy as np


import numpy as np


import numpy as np


import random

import math

def generate_random_numbers(count=10):
    """Generate a list of random numbers between 1 and 100."""
    return [random.randint(1, 100) for _ in range(count)]

def calculate_average(numbers):
    """Calculate the average of a list of numbers."""
    if not numbers:
        return 0
    return sum(numbers) / len(numbers)

def calculate_variance(numbers, mean):
    """Calculate the variance of a list of numbers given their mean."""
    squared_diffs = [(x - mean) ** 2 for x in numbers]
    return sum(squared_diffs) / len(numbers)

def main():
    # Generate random numbers
    random_numbers = generate_random_numbers()

    # Print generated numbers
    print("Generated random numbers:", random_numbers)

    # Calculate and print average
    avg = calculate_average(random_numbers)
    print(f"Average: {avg:.2f}")

    # Calculate and print variance
    var = calculate_variance(random_numbers, avg)
    print(f"Variance: {var:.2f}")

if __name__ == "__main__":
    main()


import numpy as np

from scipy.spatial import KDTree


import numpy as np

from scipy.spatial import Delaunay


import random

import math

if __name__ == "__main__":
    main()